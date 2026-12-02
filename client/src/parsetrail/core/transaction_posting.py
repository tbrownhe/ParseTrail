"""Common current accounting queries, receipts and independent projection audit."""

from __future__ import annotations

import hashlib
import json
import re

from parsetrail.core import financial_bindings as financial_bindings
from parsetrail.core.command_serialization import command_json_default


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def read_current_consumption(connection):
    from parsetrail.core.storage_journals import read_current_consumption as read

    return read(connection)


def expected_journal_insert_changes(connection, entry, *, planned_events=None, existing_events=None):
    """Exact total_changes for a new entry through mandatory format triggers."""
    known = planned_events is not None and entry.event_id in planned_events
    exists = (
        entry.event_id in existing_events
        if existing_events is not None
        else (
            known or bool(connection.execute("SELECT 1 FROM JournalEvents WHERE key=?", (entry.event_id,)).fetchone())
        )
    )
    event_changes = 0 if known or exists else 2
    if planned_events is not None:
        planned_events.add(entry.event_id)
    return 8 + event_changes + 2 * len(entry.postings) + 2 * sum(len(posting.allocations) for posting in entry.postings)


def expected_source_allocation_insert_changes(connection, entry, row_id):
    """Exact impact of a new JournalAllocations/LoanSourceUses-style claim.

    Call immediately before the known insert, under the same write lock. This
    includes the immutable authored version/effects/claim/link, current head and
    each transactional revision update; unrelated DML remains detectable.
    """
    from parsetrail.core.evidence_reference import decode_source_allocation
    from parsetrail.core.storage_ids import observation_ids

    reference = decode_source_allocation(row_id)
    identifier = observation_ids(connection, (reference,))[reference]
    draft = connection.execute("SELECT lower(hex(key)) FROM DraftTransactions WHERE row_id=?", (identifier,)).fetchone()
    if draft is None:
        return 2
    version_id = "journal:v2:" + entry.key + ":" + draft[0]
    existing = connection.execute("SELECT 1 FROM DraftVersions WHERE key=?", (version_id,)).fetchone()
    if existing is not None:
        return 4  # new source-use row plus the deliberate current-head update
    return 10 + 2 * len(entry.postings)


def audit_transaction_records(connection, decode_journal):
    """Independently verify manifests, exact authored inventory and financial heads."""
    from parsetrail.core import financial_bindings as bindings
    from parsetrail.core import storage_journals as journals

    try:
        journals.audit_journal_projections(connection)
        entries = {entry.key: entry for entry in journals.read_journals(connection)}
        sequence = dict(
            connection.execute(
                "SELECT j.key,f.sequence FROM JournalEntryFacts f JOIN JournalEntries j ON j.entry_id=f.entry_id"
            )
        )
        inactive = {
            key
            for key, active in connection.execute(
                "SELECT j.key,c.active FROM CurrentJournalEntries c JOIN JournalEntries j ON j.entry_id=c.entry_id"
            )
            if not active
        }
        drafts = dict(
            connection.execute(
                "SELECT " + bindings.REFERENCE_SQL + ",lower(hex(d.key)) FROM DraftTransactions d "
                "JOIN SourceObservations o ON o.row_id=d.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
                "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
            )
        )
        initial = dict(
            connection.execute(
                "SELECT lower(hex(d.key)),v.key FROM DraftTransactions d JOIN DraftVersions v ON v.draft_id=d.draft_id AND v.version_ordinal=0"
            )
        )
        expected_versions = {key: (draft, "candidate", "", None) for draft, key in initial.items()}
        expected_usage, expected_links = {}, set()
        expected_effects, expected_claims = set(), set()
        currencies = dict(connection.execute("SELECT key,currency FROM Accounts"))
        for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
            for key, row, amount in journals.read_source_uses(connection, table):
                if key not in inactive:
                    expected_usage[row] = expected_usage.get(row, 0) + amount
                draft = drafts.get(row)
                if draft is None:
                    continue
                version = "journal:v2:" + key + ":" + draft
                expected_versions[version] = (draft, "posted", entries[key].reason, key)
                expected_claims.add((version, row, "monetary", amount))
                expected_links.add((key, draft, version))
                entry = entries[key]
                expected_effects.update(
                    (
                        version,
                        index,
                        "posting",
                        p.account_id,
                        p.amount_minor,
                        currencies[p.account_id],
                        entry.posting_date.isoformat(),
                        "posting_date",
                    )
                    for index, p in enumerate(entry.postings)
                )
        if read_current_consumption(connection) != expected_usage:
            raise _error("journal_consumption_integrity")
        reasons = dict(
            connection.execute(
                "SELECT j.key,c.reason FROM JournalCorrections c JOIN JournalEntries j ON j.entry_id=c.original_id "
                "UNION ALL SELECT j.key,r.reason FROM JournalRetirements r JOIN JournalEntries j ON j.entry_id=r.original_id"
            )
        )
        for key, draft, _version in expected_links:
            if key in inactive:
                expected_versions["inactive:v2:" + key + ":" + draft] = (draft, "withdrawn", reasons[key], key)
        zero_order = {}
        for revision, row, action, reason, checksum, amount in connection.execute(
            "SELECT r.revision_id,"
            + bindings.REFERENCE_SQL
            + ",r.action,r.reason,lower(hex(r.record_sha256)),o.amount_minor "
            "FROM ZeroAmountReviews r JOIN SourceObservations o ON o.row_id=r.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id ORDER BY r.revision_id"
        ):
            draft = drafts.get(row)
            if draft is None or amount != 0:
                raise _error("draft_history_integrity")
            version = "zero:v2:" + checksum + ":" + draft
            expected_versions[version] = (
                draft,
                "zero_reviewed" if action == "reviewed" else "zero_withdrawn",
                reason,
                None,
            )
            expected_claims.add((version, row, "supporting", None))
            zero_order[version] = revision
        actual_links = set(
            connection.execute(
                "SELECT j.key,lower(hex(d.key)),v.key FROM DraftJournalLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id "
                "JOIN DraftTransactions d ON d.draft_id=l.draft_id JOIN DraftVersions v ON v.version_id=l.version_id"
            )
        )
        if actual_links != expected_links:
            raise _error("draft_journal_integrity")
        actual_versions = connection.execute(
            "SELECT v.key,lower(hex(d.key)),p.key,v.action,v.reason,j.key,v.version_ordinal "
            "FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id "
            "LEFT JOIN DraftVersions p ON p.version_id=v.prior_version_id LEFT JOIN JournalEntries j ON j.entry_id=v.entry_id "
            "ORDER BY v.draft_id,v.version_ordinal"
        ).fetchall()
        if {
            key: (draft, action, reason, entry)
            for key, draft, _prior, action, reason, entry, _ordinal in actual_versions
        } != expected_versions:
            raise _error("draft_history_integrity")
        actual_effects = set(
            connection.execute(
                "SELECT v.key,f.effect_ordinal,f.effect_role,a.key,f.amount_minor,f.currency,f.effective_date,f.date_role "
                "FROM DraftEffects f JOIN DraftVersions v ON v.version_id=f.version_id LEFT JOIN Accounts a ON a.id=f.account_id WHERE v.version_ordinal>0"
            )
        )
        actual_claims = set(
            connection.execute(
                "SELECT v.key," + bindings.REFERENCE_SQL + ",c.claim_role,c.amount_minor FROM DraftSourceClaims c "
                "JOIN DraftVersions v ON v.version_id=c.version_id JOIN SourceObservations o ON o.row_id=c.row_id "
                "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
                "JOIN Sources s ON s.id=x.source_id WHERE v.version_ordinal>0"
            )
        )
        if (
            actual_effects != expected_effects
            or actual_claims != expected_claims
            or connection.execute(
                "SELECT 1 FROM DraftVersionBlockers b JOIN DraftVersions v ON v.version_id=b.version_id WHERE v.version_ordinal>0 LIMIT 1"
            ).fetchone()
        ):
            raise _error("draft_history_integrity")
        # Chronology and current financial authority are deliberately separate.
        prior_by_draft, ordinals, heads, active_links, last_posted, last_zero = {}, {}, {}, {}, {}, {}
        for version, draft, prior, action, _reason, key, ordinal in actual_versions:
            if prior != prior_by_draft.get(draft) or ordinal != ordinals.get(draft, -1) + 1:
                raise _error("draft_history_integrity")
            prior_by_draft[draft], ordinals[draft] = version, ordinal
            if action == "candidate":
                if ordinal != 0 or draft in heads:
                    raise _error("draft_history_integrity")
                heads[draft] = version
            elif action == "posted":
                if sequence[key] <= last_posted.get(draft, 0):
                    raise _error("draft_history_integrity")
                last_posted[draft] = sequence[key]
                active_links.setdefault(draft, {})[key] = version
                heads[draft] = version
            elif action == "withdrawn":
                if key not in active_links.get(draft, {}):
                    raise _error("draft_history_integrity")
                del active_links[draft][key]
                remaining = active_links[draft]
                heads[draft] = remaining[max(remaining, key=sequence.get)] if remaining else version
            else:
                if zero_order[version] <= last_zero.get(draft, 0):
                    raise _error("draft_history_integrity")
                last_zero[draft] = zero_order[version]
                heads[draft] = version
        actual_heads = dict(
            connection.execute(
                "SELECT lower(hex(d.key)),v.key FROM DraftHeads h JOIN DraftTransactions d ON d.draft_id=h.draft_id JOIN DraftVersions v ON v.version_id=h.version_id"
            )
        )
        if actual_heads != heads:
            raise _error("draft_head_integrity")
        audit_request_receipts(connection, decode_journal, entries=entries)
    except journals.JournalStorageError as exc:
        raise _error(str(exc)) from None


def request_digest(payload):
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _canonical_entry(entry):
    """Exact journal JSON bytes without copying its immutable allocation tree."""
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), allow_nan=False, default=command_json_default)


def ordinary_request_digest(payload, *, user_reason=None):
    """Bind an ordinary set before its derived entries/review rows exist."""
    if user_reason is None:
        match = re.fullmatch(r"(.*)\n\[Ordinary review set ([0-9a-f]{64})\]", payload["reason"], flags=re.DOTALL)
        if match is None:
            raise _error("posting_receipt_integrity")
        user_reason, claimed = match.groups()
    else:
        claimed = None
    digest = request_digest(
        [
            "ordinary-review-request-1",
            payload["source_sha256"],
            payload["kind"],
            payload["selections"],
            payload["basis_sha256"],
            payload["profile_sha256"],
            payload["preferences"],
            user_reason,
        ]
    )
    if claimed is not None and claimed != digest:
        raise _error("posting_receipt_integrity")
    return digest


_RECEIPT_COLUMNS = (
    "request_id",
    "request_kind",
    "request_sha256",
    "request_payload",
    "expected_revision",
    "committed_revision",
    "authorization_generation",
    "result_payload",
    "result_sha256",
    "record_sha256",
    "created_at",
)
_RECEIPT_SELECT = ",".join(
    "lower(hex(" + name + "))" if name.endswith("_sha256") else name for name in _RECEIPT_COLUMNS
)


def _checked_receipt(row):
    try:
        (
            request_id,
            kind,
            digest,
            request,
            expected,
            committed,
            generation,
            result,
            result_digest,
            record_digest,
            created,
        ) = row
        request_data, result_data = json.loads(request), json.loads(result)
        fields = [request_id, kind, digest, request, expected, committed, generation, result, result_digest, created]
        if (
            type(request_id) is not str
            or not request_id
            or type(kind) is not str
            or not kind
            or type(expected) is not int
            or type(committed) is not int
            or not 0 <= expected < committed
            or type(generation) is not str
            or not generation
            or not created
            or request != _canonical(request_data)
            or digest != request_digest(request_data)
            or result != _canonical(result_data)
            or result_digest != request_digest(result_data)
            or record_digest != request_digest(fields)
        ):
            raise ValueError
        _verify_request_digests(kind, request_data)
        identities = {
            "profile_review": lambda: "profile-review:" + request_data["request_sha256"],
            "ordinary_review": lambda: "ordinary-review:" + ordinary_request_digest(request_data),
            "category_post": lambda: "category-post:" + request_data["entries"][0]["key"],
            "category_correction": lambda: "category-correction:" + request_data["entries"][1]["key"],
            "resolution_review": lambda: "resolution-review:" + request_data["preview_sha256"],
            "ordinary_change": lambda: "ordinary-change:" + request_data["request_sha256"],
        }
        if kind not in identities or request_id != identities[kind]():
            raise ValueError
        return request_data, result_data
    except (TypeError, ValueError, KeyError, IndexError, RecursionError):
        raise _error("posting_receipt_integrity") from None


def _verify_request_digests(kind, payload):
    """Recompute domain identities from the complete saved selection/plan."""

    def check(prefix, value, field, *, compact):
        values = dict(value)
        claimed = values.pop(field)
        separators = (",", ":") if compact else None
        actual = hashlib.sha256(
            json.dumps([prefix, values], sort_keys=True, separators=separators, default=str).encode()
        ).hexdigest()
        if claimed != actual:
            raise ValueError

    if kind in {"profile_review", "ordinary_review"}:
        children = payload["children"] if kind == "profile_review" else [payload]
        for child in children:
            check("ordinary-category-batch-1", child, "preview_sha256", compact=True)
        if kind == "profile_review":
            groups = [{name: child[name] for name in ("source_sha256", "kind", "selections")} for child in children]
            expected = hashlib.sha256(
                json.dumps(
                    [
                        "profile-review-request-1",
                        groups,
                        payload["basis_sha256"],
                        payload["profile_sha256"],
                        payload["preferences"],
                        payload["reason"],
                    ],
                    sort_keys=True,
                    default=str,
                ).encode()
            ).hexdigest()
            if payload["request_sha256"] != expected:
                raise ValueError
            check("profile-review-1", payload, "preview_sha256", compact=False)
        else:
            ordinary_request_digest(payload)
    elif kind == "resolution_review":
        check("resolution-plan-1", payload["plan"], "plan_sha256", compact=True)
        check("resolution-set-1", payload, "preview_sha256", compact=True)
    elif kind == "ordinary_change":
        from parsetrail.core.ordinary_changes import request_digest

        if (
            type(payload["reason"]) is not str
            or payload["reason"] != payload["reason"].strip()
            or payload["request_sha256"]
            != request_digest(
                [effect["selection"] for effect in payload["effects"]],
                payload["basis_sha256"],
                payload["profile_sha256"],
                payload["preferences"],
                payload["reason"],
            )
        ):
            raise ValueError
        check("ordinary-change-preview-1", payload, "preview_sha256", compact=True)


def _receipt_effects(connection, kind, payload, result, _decode_journal, *, entries=None, receipt_format=1):
    """Independent exact request/result linkage, including nonfinancial reviews."""
    try:
        if kind == "ordinary_change":
            from parsetrail.core.ordinary_change_receipts import validate_receipt_effects

            validate_receipt_effects(connection, payload, result, _decode_journal, entries=entries)
            return
        if kind == "resolution_review":
            _resolution_receipt_effects(connection, payload, result, entries=entries, receipt_format=receipt_format)
            return
        if kind == "profile_review":
            children = payload["children"]
            if type(children) is not list or not children:
                raise ValueError
        elif kind == "ordinary_review":
            children = [payload]
        elif kind in {"category_post", "category_correction"}:
            children = [payload]
        else:
            raise ValueError
        if kind in {"profile_review", "ordinary_review"}:
            if entries is None:
                from parsetrail.core.evidence_reference import decode_source_allocation
                from parsetrail.core.storage_ids import observation_ids

                selected_rows = sorted({selection["row_id"] for child in children for selection in child["selections"]})
                references = tuple(decode_source_allocation(row) for row in selected_rows)
                identifiers = observation_ids(connection, references, current=False)
                source_filter = " WHERE o.row_id IN (SELECT value FROM json_each(?))"
                source_arguments = (_canonical([identifiers[ref] for ref in references]),)
            else:
                # Admission supplies its independent complete journal oracle.
                source_filter, source_arguments = "", ()
            source_rows = {
                row: (source, amount)
                for row, source, amount in connection.execute(
                    "SELECT "
                    + financial_bindings.REFERENCE_SQL
                    + ",lower(hex(s.sha256)),o.amount_minor FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
                    + source_filter,
                    source_arguments,
                )
            }
            categories = {
                account: (account_kind, role)
                for account, account_kind, role in connection.execute("SELECT key,kind,role FROM Accounts")
            }
            seen = set()
            for child in children:
                selected = _ordinary_request_rows(child, source_rows, categories)
                if seen.intersection(selected):
                    raise ValueError
                seen.update(selected)
                if kind == "profile_review" and any(
                    child[name] != payload[name] for name in ("basis_sha256", "profile_sha256", "preferences")
                ):
                    raise ValueError
                if (
                    kind == "profile_review"
                    and child["reason"] != f"{payload['reason'].strip()}\n[Review set {payload['request_sha256']}]"
                ):
                    raise ValueError
        elif kind == "category_post":
            if set(payload) != {"entries"} or len(payload["entries"]) != 1:
                raise ValueError
            entry = payload["entries"][0]
            if (
                not entry["key"].startswith(("review:cash:", "review:card:", "review:register:"))
                or ":correction:" in entry["key"]
                or entry["origin"] != "imported"
            ):
                raise ValueError
        elif kind == "category_correction" and (
            set(payload) != {"entries", "original_key", "reason"}
            or len(payload["entries"]) != 2
            or payload["entries"][0]["origin"] != "reversal"
            or not payload["entries"][1]["key"].startswith(
                ("review:cash:correction:", "review:card:correction:", "review:register:correction:")
            )
        ):
            raise ValueError
        expected_entries = []
        expected_pending = []
        expected_zeros = []
        expected_events = []
        for child in children:
            expected_entries.extend(child.get("entries", ()))
            expected_entries.extend(child.get("transfer_entries", ()))
            expected_events.extend(entry["event_id"] for entry in child.get("transfer_entries", ()))
            expected_pending.extend(
                (draft, child)
                for name in ("pending_transfers", "pending_transfer_withdrawals")
                for draft in child.get(name, ())
            )
            expected_zeros.extend((draft, child) for draft in child.get("zero_reviews", ()))
        allowed = {"entry_keys", "pending_transfer_revision_ids", "resolution_event_ids", "zero_review_revision_ids"}
        if type(result) is not dict or not set(result) <= allowed:
            raise ValueError
        keys = result.get("entry_keys", [])
        if keys != [entry["key"] for entry in expected_entries] or len(set(keys)) != len(keys):
            raise ValueError
        if entries is None:
            from parsetrail.core.journal_reads import read_journal_entries

            entries = {entry.key: entry for entry in read_journal_entries(connection, entry_keys=keys)}
        for requested in expected_entries:
            saved = entries.get(requested["key"])
            if saved is None or _canonical_entry(saved) != _canonical(requested):
                raise ValueError
        if result.get("resolution_event_ids", []) != expected_events:
            raise ValueError
        if expected_events:
            saved_events = {
                event
                for (event,) in connection.execute(
                    "SELECT key FROM UnresolvedTransferLegs WHERE key IN (SELECT value FROM json_each(?))",
                    (_canonical(expected_events),),
                )
            }
            if set(expected_events) != saved_events:
                raise ValueError
        pending_ids = result.get("pending_transfer_revision_ids", [])
        zero_ids = result.get("zero_review_revision_ids", [])
        if len(pending_ids) != len(expected_pending) or len(zero_ids) != len(expected_zeros):
            raise ValueError
        if any(type(identity) is not int or identity <= 0 for identity in (*pending_ids, *zero_ids)):
            raise ValueError
        if len(set(pending_ids)) != len(pending_ids) or len(set(zero_ids)) != len(zero_ids):
            raise ValueError
        # These maps are read independently from authoritative saved rows after
        # the write. They never reuse a preview or preflight source context.
        pending_rows = (
            {
                row[0]: row[1:]
                for row in connection.execute(
                    "SELECT p.revision_id,"
                    + financial_bindings.REFERENCE_SQL
                    + ",lower(hex(s.sha256)),a.key,p.revision_id,p.prior_revision_id,p.action,p.request_basis,p.reason "
                    "FROM PendingTransferReviews p JOIN Accounts a ON a.id=p.account_id JOIN SourceObservations o ON o.row_id=p.row_id AND o.extraction_id=p.extraction_id JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id WHERE p.revision_id IN (SELECT value FROM json_each(?))",
                    (_canonical(pending_ids),),
                )
            }
            if pending_ids
            else {}
        )
        if pending_rows:
            from parsetrail.core.storage_event_sides import canonical_movement_payloads

            movements = canonical_movement_payloads(connection, "PendingTransferReviews", owner_ids=tuple(pending_rows))
            pending_rows = {
                identity: (*values[:3], movements[identity], *values[4:]) for identity, values in pending_rows.items()
            }
        zero_rows = (
            {
                row[0]: row[1:]
                for row in connection.execute(
                    "SELECT z.revision_id,"
                    + financial_bindings.REFERENCE_SQL
                    + ",lower(hex(s.sha256)),a.key,c.key,z.purpose,z.prior_revision_id,z.action,z.request_basis,z.reason "
                    "FROM ZeroAmountReviews z JOIN Accounts a ON a.id=z.account_id LEFT JOIN Accounts c ON c.id=z.category_id JOIN SourceObservations o ON o.row_id=z.row_id AND o.extraction_id=z.extraction_id JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id WHERE z.revision_id IN (SELECT value FROM json_each(?))",
                    (_canonical(zero_ids),),
                )
            }
            if zero_ids
            else {}
        )
        for identity, (draft, child) in zip(pending_ids, expected_pending, strict=True):
            saved = pending_rows.get(identity)
            movement = draft["movement"]
            expected = (
                draft["row_id"],
                movement["source_sha256"],
                movement["account_id"],
                draft["prior_revision_id"],
                draft["action"],
                child["basis_sha256"],
                child["reason"],
            )
            if saved is None or (*saved[:3], *saved[4:]) != expected or json.loads(saved[3]) != movement:
                raise ValueError
        for identity, (draft, child) in zip(zero_ids, expected_zeros, strict=True):
            saved = zero_rows.get(identity)
            if saved != (
                draft["row_id"],
                draft["source_sha256"],
                draft["account_id"],
                draft["category_id"],
                draft["purpose"],
                draft["prior_revision_id"],
                draft["action"],
                child["basis_sha256"],
                child["reason"],
            ):
                raise ValueError
        if kind == "category_correction":
            saved = connection.execute(
                "SELECT r.key,p.key,c.reason FROM JournalCorrections c JOIN JournalEntries o ON o.entry_id=c.original_id JOIN JournalEntries r ON r.entry_id=c.reversal_id JOIN JournalEntries p ON p.entry_id=c.replacement_id WHERE o.key=?",
                (payload["original_key"],),
            ).fetchone()
            if saved != (keys[0], keys[1], payload["reason"]):
                raise ValueError
        if not (expected_entries or expected_pending or expected_zeros):
            raise ValueError
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
        raise _error("posting_receipt_effects_integrity") from None


def _ordinary_request_rows(child, source_rows, categories):
    """Verify the request's selected set independently of its result manifest."""
    if (
        child["kind"] not in {"cash", "card", "register"}
        or type(child["selections"]) is not list
        or not child["selections"]
    ):
        raise ValueError
    category_keys = {"row_id", "category_id", "purpose", "accounting_date", "pending_transfer_revision_id"}
    transfer_keys = {"row_id", "expected_revision_id"}
    selected_categories = []
    selected_transfers = []
    selected_rows = set()
    for selected in child["selections"]:
        row = selected["row_id"]
        if row in selected_rows or row not in source_rows or source_rows[row][0] != child["source_sha256"]:
            raise ValueError
        selected_rows.add(row)
        if set(selected) == category_keys:
            selected_categories.append(selected)
        elif set(selected) == transfer_keys:
            selected_transfers.append(selected)
        else:
            raise ValueError
    zeros = {item["row_id"]: item for item in child["zero_reviews"]}
    if len(zeros) != len(child["zero_reviews"]):
        raise ValueError
    monetary = [selected for selected in selected_categories if selected["row_id"] not in zeros]
    if len(monetary) != len(child["entries"]):
        raise ValueError
    for selected, entry in zip(monetary, child["entries"], strict=True):
        row = selected["row_id"]
        amount = source_rows[row][1]
        kind = "expense" if selected["purpose"] in {"expense", "expense_refund"} else "income"
        purposes = ("expense", "income_adjustment") if amount < 0 else ("expense_refund", "income")
        if (
            amount == 0
            or selected["purpose"] not in purposes
            or categories.get(selected["category_id"]) != (kind, "category")
            or not entry["key"].startswith("review:" + child["kind"] + ":")
            or entry["origin"] != "imported"
            or not entry["reviewed"]
            or entry["reason"] != child["reason"]
            or len(entry["postings"]) != 2
            or entry["postings"][0]["amount_minor"] != amount
            or entry["postings"][0]["allocations"] != [{"observation_id": row, "amount_minor": amount}]
            or entry["postings"][1]
            != {"account_id": selected["category_id"], "amount_minor": -amount, "allocations": []}
            or selected["accounting_date"] is not None
            and entry["posting_date"] != selected["accounting_date"]
        ):
            raise ValueError
    for row, draft in zeros.items():
        selected = next((item for item in selected_categories if item["row_id"] == row), None)
        if (
            selected is None
            or source_rows[row][1] != 0
            or draft["source_sha256"] != child["source_sha256"]
            or draft["action"] != "reviewed"
            or any(draft[name] != selected[name] for name in ("category_id", "purpose"))
        ):
            raise ValueError
    withdrawals = [item for item in selected_categories if item["pending_transfer_revision_id"] is not None]
    for selected, drafts, field, action in (
        (selected_transfers, child["pending_transfers"], "expected_revision_id", "pending"),
        (withdrawals, child["pending_transfer_withdrawals"], "pending_transfer_revision_id", "withdrawn"),
    ):
        if len(selected) != len(drafts):
            raise ValueError
        for item, draft in zip(selected, drafts, strict=True):
            if (
                item["row_id"] != draft["row_id"]
                or draft["movement"]["row_id"] != item["row_id"]
                or draft["movement"]["source_sha256"] != child["source_sha256"]
                or draft["prior_revision_id"] != item[field]
                or draft["action"] != action
            ):
                raise ValueError
    if len(child["transfer_entries"]) != len(selected_transfers):
        raise ValueError
    for item, entry in zip(selected_transfers, child["transfer_entries"], strict=True):
        amount = source_rows[item["row_id"]][1]
        if len(entry["postings"]) != 2 or entry["postings"][0]["allocations"] != [
            {"observation_id": item["row_id"], "amount_minor": amount}
        ]:
            raise ValueError
    return selected_rows


def _resolution_receipt_effects(connection, payload, result, *, entries=None, receipt_format=1):
    from parsetrail.core.loan_payments import digest
    from parsetrail.core.resolution import canonical, leg_entry
    from parsetrail.core.settlements import TransferMovement
    from parsetrail.core.storage_event_sides import canonical_movement_payloads

    if set(result) != {"entry_keys", "resolution_link_ids"} or not payload["pairs"]:
        raise ValueError
    if entries is None:
        from parsetrail.core.journal_reads import read_journal_entries

        entries = {entry.key: entry for entry in read_journal_entries(connection)}
    if receipt_format == 2:
        from parsetrail.core.compact_receipts import resolution_reason

        reason = resolution_reason(payload)
    elif receipt_format == 1:
        reason = f"{payload['reason']}\n[Resolution set {payload['preview_sha256']}]"
    else:
        raise ValueError("posting_receipt_integrity")
    basis = payload["plan"]["snapshot"]["basis_sha256"]
    by_id = {item["id"]: item["version"] for item in payload["plan"]["snapshot"]["items"]}
    added, keys, additions = {}, [], []
    for movement_data in payload["added_movements"]:
        movement = TransferMovement(**movement_data)
        identity = "row:" + movement.row_id
        if identity in added:
            raise ValueError
        event = "review:unresolved:" + digest([canonical(movement_data), basis, reason])
        entry = leg_entry(movement, event, reason)
        if entries.get(entry.key) != entry:
            raise ValueError
        additions.append((event, movement.row_id, canonical(movement_data), entry.key))
        added[identity] = event
        keys.append(entry.key)
    saved_additions = (
        {
            row[0]: row[1:]
            for row in connection.execute(
                "SELECT u.key,"
                + financial_bindings.REFERENCE_SQL
                + ",u.event_id,j.key,u.reason,u.request_basis,lower(hex(u.record_sha256)) "
                "FROM UnresolvedTransferLegs u JOIN JournalEntries j ON j.entry_id=u.entry_id "
                "JOIN SourceObservations o ON o.row_id=u.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
                "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
                "WHERE u.key IN (SELECT value FROM json_each(?))",
                (_canonical(tuple(added.values())),),
            )
        }
        if added
        else {}
    )
    movements = (
        canonical_movement_payloads(
            connection, "UnresolvedTransferLegs", owner_ids=tuple(row[1] for row in saved_additions.values())
        )
        if saved_additions
        else {}
    )
    for event, reference, movement_payload, entry_key in additions:
        saved = saved_additions.get(event)
        if saved is None or (saved[0], movements.get(saved[1]), *saved[2:5]) != (
            reference,
            movement_payload,
            entry_key,
            reason,
            basis,
        ):
            raise ValueError
        by_id[event] = saved[5]
    raw_ids = {
        identity
        for pair in payload["pairs"]
        for identity in (pair["outgoing_id"], pair["incoming_id"])
        if identity.startswith("row:")
    }
    if set(added) != raw_ids or result["entry_keys"] != keys:
        raise ValueError
    link_ids, expected_links, used = [], {}, set()
    for pair in payload["pairs"]:
        outgoing = added.get(pair["outgoing_id"], pair["outgoing_id"])
        incoming = added.get(pair["incoming_id"], pair["incoming_id"])
        if outgoing in used or incoming in used or outgoing == incoming:
            raise ValueError
        used.update((outgoing, incoming))
        out_version, in_version = by_id[outgoing], by_id[incoming]
        link = "resolution:" + digest([outgoing, incoming, out_version, in_version, basis, reason])
        expected_links[link] = (outgoing, incoming, out_version, in_version, reason, basis)
        link_ids.append(link)
    if result["resolution_link_ids"] != link_ids:
        raise ValueError
    actual_links = {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT v.key,COALESCE(ou.key,ol.key,oo.key),COALESCE(iu.key,il.key,io.key),v.outgoing_version,v.incoming_version,v.reason,v.request_basis "
            "FROM TransferResolutionLinks v JOIN ResolutionEndpoints oe ON oe.id=v.outgoing_id "
            "LEFT JOIN UnresolvedTransferLegs ou ON ou.event_id=oe.unresolved_event_id LEFT JOIN LoanEvents ol ON ol.event_id=oe.loan_event_id LEFT JOIN LoanOriginationEvents oo ON oo.event_id=oe.origination_event_id "
            "JOIN ResolutionEndpoints ie ON ie.id=v.incoming_id LEFT JOIN UnresolvedTransferLegs iu ON iu.event_id=ie.unresolved_event_id LEFT JOIN LoanEvents il ON il.event_id=ie.loan_event_id LEFT JOIN LoanOriginationEvents io ON io.event_id=ie.origination_event_id "
            "WHERE v.key IN (SELECT value FROM json_each(?))",
            (_canonical(tuple(link_ids)),),
        )
    }
    if actual_links != expected_links:
        raise ValueError


def audit_request_receipts(connection, decode_journal, *, entries=None):
    revision = connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
    from parsetrail.core import compact_receipts

    receipts, covered = compact_receipts.audit_request_receipts(connection, decode_journal, entries=entries)
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.resolution_change_receipts import audit_receipts

    # This reader borrows the caller's pinned snapshot, never its connection
    # lifetime. Reuse distilled source/history indexes for this complete audit
    # pass instead of rebuilding the whole profile for every retained source.
    receipt_store = ProfileStore(connection, read_only=True)
    with receipt_store._verified_source_operation(), receipt_store._verified_transfer_operation():
        changed, changed_entries = audit_receipts(receipt_store)
    if receipts & changed:
        raise _error("posting_receipt_inventory_mismatch")
    receipts.update(changed)
    covered.update(changed_entries)
    for row in connection.execute("SELECT " + _RECEIPT_SELECT + " FROM PostingRequestReceipts"):
        if row[0] in receipts:
            raise _error("posting_receipt_inventory_mismatch")
        payload, result = _checked_receipt(row)
        if row[5] > revision:
            raise _error("posting_receipt_integrity")
        _receipt_effects(connection, row[1], payload, result, decode_journal, entries=entries)
        receipts.add(row[0])
        covered.update(result.get("entry_keys", ()))
    required = set()
    for table in (
        "JournalEntryFacts",
        "PendingTransferReviews",
        "ZeroAmountReviews",
        "UnresolvedTransferLegs",
        "TransferResolutionLinks",
        "TransferResolutionActions",
    ):
        for (reason,) in connection.execute(f"SELECT reason FROM {table}"):
            marker = re.search(
                r"\n\[(Ordinary review set|Review set|Resolution set|Resolution change) ([0-9a-f]{64})\]\Z", reason
            )
            if marker is not None:
                prefixes = {
                    "Review set": "profile-review:",
                    "Ordinary review set": "ordinary-review:",
                    "Resolution set": "resolution-review:",
                    "Resolution change": "resolution-change:",
                }
                required.add(prefixes[marker[1]] + marker[2])
    ordinary = {
        key
        for (key,) in connection.execute(
            "SELECT j.key FROM JournalEntryFacts f JOIN JournalEntries j ON j.entry_id=f.entry_id "
            "WHERE f.origin='imported' AND f.reviewed=1 "
            "AND (j.key LIKE 'review:cash:%' OR j.key LIKE 'review:card:%' OR j.key LIKE 'review:register:%')"
        )
    }
    if required - receipts or ordinary - covered:
        raise _error("posting_receipt_inventory_mismatch")


def read_request_receipt(connection, request_id, payload, *, authorization_generation):
    """Exact full-set retry identity; callers still verify active result heads."""
    from parsetrail.core import compact_receipts

    compact = compact_receipts.read_request_receipt(
        connection, request_id, payload, authorization_generation=authorization_generation
    )
    if compact is not None:
        return compact
    row = connection.execute(
        "SELECT " + _RECEIPT_SELECT + " FROM PostingRequestReceipts WHERE request_id=?", (request_id,)
    ).fetchone()
    if row is None:
        return None
    stored, result = _checked_receipt(row)
    if stored != payload or row[2] != request_digest(payload) or row[6] != authorization_generation:
        raise _error("posting_request_conflict")
    return result


def record_request_receipt(
    connection, *, request_id, request_kind, payload, expected_revision, authorization_generation, result
):
    """Record exact canonical request/result inside the owning financial transaction."""
    if not connection.in_transaction:
        raise _error("posting_requires_write_transaction")
    from parsetrail.core import compact_receipts
    from parsetrail.core.profile_store import _decode_journal

    if request_kind in compact_receipts.SUPPORTED_KINDS:
        return compact_receipts.record_request_receipt(
            connection,
            request_id=request_id,
            request_kind=request_kind,
            payload=payload,
            expected_revision=expected_revision,
            authorization_generation=authorization_generation,
            result=result,
        )
    if connection.execute("SELECT 1 FROM CompactPostingReceipts WHERE request_id=?", (request_id,)).fetchone():
        raise _error("posting_receipt_inventory_mismatch")
    _receipt_effects(connection, request_kind, payload, result, _decode_journal)
    revision = connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
    created = connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
    request, result_json = _canonical(payload), _canonical(result)
    digest, result_digest = request_digest(payload), request_digest(result)
    fields = [
        request_id,
        request_kind,
        digest,
        request,
        expected_revision,
        revision + 1,
        authorization_generation,
        result_json,
        result_digest,
        created,
    ]
    row = (*fields[:-1], request_digest(fields), created)
    _checked_receipt(row)
    from parsetrail.core.storage_ids import digest_bytes

    stored_row = tuple(digest_bytes(value) if index in {2, 8, 9} else value for index, value in enumerate(row))
    connection.execute(
        "INSERT INTO PostingRequestReceipts("
        + ",".join(_RECEIPT_COLUMNS)
        + ") VALUES ("
        + ",".join("?" for _ in row)
        + ")",
        stored_row,
    )
