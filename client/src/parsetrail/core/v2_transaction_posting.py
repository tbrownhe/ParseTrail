"""Common current accounting queries, receipts and independent projection audit."""

from __future__ import annotations

import hashlib
import json


def _error(code):
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def read_current_consumption(connection):
    return dict(connection.execute("SELECT row_id,amount_minor FROM CurrentSourceConsumption"))


def expected_journal_insert_changes(entry):
    """Exact total_changes for a new entry through mandatory format triggers."""
    return 6 + 2 * len(entry.postings) + 2 * sum(len(posting.allocations) for posting in entry.postings)


def expected_source_allocation_insert_changes(connection, entry, row_id):
    """Exact impact of a new JournalAllocations/LoanSourceUses-style claim.

    Call immediately before the known insert, under the same write lock. This
    includes the immutable authored version/effects/claim/link, current head and
    each transactional revision update; unrelated DML remains detectable.
    """
    draft = connection.execute("SELECT draft_id FROM DraftTransactions WHERE row_id=?", (row_id,)).fetchone()
    if draft is None:
        return 2
    version_id = "journal:" + entry.key + ":" + draft[0]
    existing = connection.execute("SELECT 1 FROM DraftVersions WHERE version_id=?", (version_id,)).fetchone()
    if existing is not None:
        return 4  # new source-use row plus the deliberate current-head update
    return 10 + 2 * len(entry.postings)


def audit_transaction_records(connection, decode_journal):
    """Recompute typed rows from independently validated immutable journals.

    This intentionally reads journal manifests at audit only. Ordinary queries
    read the relational tables, and cannot repair missing data from these blobs.
    """
    expected_facts, expected_postings, expected_allocations = [], [], []
    entries = {}
    for sequence, (key, payload) in enumerate(
        connection.execute("SELECT key,payload FROM JournalEntries ORDER BY rowid"), 1
    ):
        entry = decode_journal(payload)
        if entry.key != key:
            raise _error("journal_projection_integrity")
        entries[key] = entry
        expected_facts.append(
            (
                key,
                entry.event_id,
                entry.posting_date.isoformat(),
                entry.description,
                entry.origin,
                int(entry.reviewed),
                entry.reason,
                sequence,
            )
        )
        for ordinal, posting in enumerate(entry.postings):
            expected_postings.append((key, ordinal, posting.account_id, posting.amount_minor))
            expected_allocations.extend(
                (key, ordinal, index, a.observation_id, a.amount_minor) for index, a in enumerate(posting.allocations)
            )
    for table, expected in (
        ("JournalEntryFacts", expected_facts),
        ("JournalPostings", expected_postings),
        ("JournalPostingAllocations", expected_allocations),
    ):
        actual = connection.execute(f"SELECT * FROM {table}").fetchall()
        if set(actual) != set(expected):
            raise _error("journal_projection_integrity")
    inactive = {
        key
        for original, inverse in connection.execute("SELECT original_key,reversal_key FROM JournalCorrections")
        for key in (original, inverse)
    }
    inactive.update(
        key
        for original, inverse in connection.execute("SELECT original_key,reversal_key FROM JournalRetirements")
        for key in (original, inverse)
    )
    if set(connection.execute("SELECT entry_key,active FROM CurrentJournalEntries")) != {
        (key, int(key not in inactive)) for key in entries
    }:
        raise _error("journal_current_integrity")
    expected_usage = {}
    expected_links = set()
    drafts = dict(connection.execute("SELECT row_id,draft_id FROM DraftTransactions"))
    for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
        for key, row_id, amount in connection.execute(f"SELECT entry_key,row_id,amount_minor FROM {table}"):
            if key not in inactive:
                expected_usage[row_id] = expected_usage.get(row_id, 0) + amount
            if row_id in drafts:
                draft_id = drafts[row_id]
                expected_links.add((key, draft_id, "journal:" + key + ":" + draft_id))
    if read_current_consumption(connection) != expected_usage:
        raise _error("journal_consumption_integrity")
    if set(connection.execute("SELECT * FROM DraftJournalLinks")) != expected_links:
        raise _error("draft_journal_integrity")
    # Derive the complete authored inventory from financial/review histories.
    # Chain well-formedness alone cannot authorize an invented zero/withdrawal.
    currencies = dict(connection.execute("SELECT id,currency FROM Accounts"))
    initial = dict(connection.execute("SELECT draft_id,initial_version_id FROM DraftTransactions"))
    initial_blockers = {}
    for draft_id, code in connection.execute(
        "SELECT d.draft_id,b.code FROM DraftTransactions d JOIN DraftVersionBlockers b ON b.version_id=d.initial_version_id"
    ):
        initial_blockers.setdefault(draft_id, set()).add(code)
    expected_versions = {version_id: (draft_id, "candidate", "", None) for draft_id, version_id in initial.items()}
    expected_effects, expected_claims, expected_blockers = set(), set(), set()
    for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
        for key, row_id, amount in connection.execute(f"SELECT entry_key,row_id,amount_minor FROM {table}"):
            if row_id in drafts:
                version_id = "journal:" + key + ":" + drafts[row_id]
                expected_claims.add((version_id, row_id, "monetary", amount))
    for key, draft_id, version_id in expected_links:
        entry = entries[key]
        expected_versions[version_id] = (draft_id, "posted", entry.reason, key)
        expected_effects.update(
            (
                version_id,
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
        if key in inactive:
            version_id = "inactive:" + key + ":" + draft_id
            reason_row = connection.execute(
                "SELECT reason FROM JournalRetirements WHERE original_key=? UNION ALL "
                "SELECT reason FROM JournalCorrections WHERE original_key=?",
                (key, key),
            ).fetchall()
            if len(reason_row) != 1:
                raise _error("draft_history_integrity")
            expected_versions[version_id] = (draft_id, "withdrawn", reason_row[0][0], key)
            expected_blockers.update((version_id, code) for code in initial_blockers.get(draft_id, ()))
    for revision, row_id, action, reason in connection.execute(
        "SELECT revision_id,row_id,action,reason FROM ZeroAmountReviews ORDER BY revision_id"
    ):
        draft_id = drafts.get(row_id)
        if draft_id is None or connection.execute(
            "SELECT amount_minor FROM SourceObservations WHERE row_id=?", (row_id,)
        ).fetchone() != (0,):
            raise _error("draft_history_integrity")
        version_id = "zero:" + str(revision) + ":" + draft_id
        expected_versions[version_id] = (
            draft_id,
            "zero_reviewed" if action == "reviewed" else "zero_withdrawn",
            reason,
            None,
        )
        expected_claims.add((version_id, row_id, "supporting", None))
        if action == "withdrawn":
            expected_blockers.add((version_id, "zero_review_required"))
    actual_versions = connection.execute(
        "SELECT version_id,draft_id,prior_version_id,action,reason,entry_key FROM DraftVersions ORDER BY rowid"
    ).fetchall()
    if {v: (d, action, reason, key) for v, d, prior, action, reason, key in actual_versions} != expected_versions:
        raise _error("draft_history_integrity")
    for table, expected in (
        ("DraftEffects", expected_effects),
        ("DraftSourceClaims", expected_claims),
        ("DraftVersionBlockers", expected_blockers),
    ):
        actual = connection.execute(
            f"SELECT r.* FROM {table} r JOIN DraftVersions v ON v.version_id=r.version_id WHERE v.action<>'candidate'"
        ).fetchall()
        if set(actual) != expected:
            raise _error("draft_history_integrity")
    # Replay only the distilled draft action order, checking exact predecessor
    # and current heads. Journal money is still independently checked above.
    heads, active_links = {}, {}
    sequence = dict(connection.execute("SELECT entry_key,sequence FROM JournalEntryFacts"))
    last_posted_sequence = {}
    for version_id, draft_id, prior, action, _reason, key in actual_versions:
        if prior != heads.get(draft_id):
            raise _error("draft_history_integrity")
        if action == "candidate":
            if draft_id in heads:
                raise _error("draft_history_integrity")
            heads[draft_id] = version_id
        elif action == "posted":
            if sequence[key] <= last_posted_sequence.get(draft_id, 0):
                raise _error("draft_history_integrity")
            last_posted_sequence[draft_id] = sequence[key]
            active_links.setdefault(draft_id, {})[key] = version_id
            heads[draft_id] = version_id
        elif action == "withdrawn":
            if key not in active_links.get(draft_id, {}):
                raise _error("draft_history_integrity")
            del active_links[draft_id][key]
            remaining = active_links[draft_id]
            heads[draft_id] = remaining[max(remaining, key=sequence.get)] if remaining else version_id
        else:
            heads[draft_id] = version_id
    if dict(connection.execute("SELECT draft_id,version_id FROM DraftHeads")) != heads:
        raise _error("draft_head_integrity")
    for (
        request_id,
        request_kind,
        digest,
        expected_revision,
        committed_revision,
        generation,
        result,
    ) in connection.execute(
        "SELECT request_id,request_kind,request_sha256,expected_revision,committed_revision,authorization_generation,result_payload "
        "FROM PostingRequestReceipts"
    ):
        try:
            if (
                not request_id
                or not request_kind
                or len(digest) != 64
                or not generation
                or expected_revision < 0
                or committed_revision < expected_revision
            ):
                raise ValueError
            json.loads(result)
        except (TypeError, ValueError):
            raise _error("posting_receipt_integrity") from None


def request_digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_request_receipt(connection, request_id, payload, *, authorization_generation):
    """Exact full-set retry identity; callers still verify active result heads."""
    row = connection.execute(
        "SELECT request_sha256,authorization_generation,result_payload FROM PostingRequestReceipts WHERE request_id=?",
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    if row[:2] != (request_digest(payload), authorization_generation):
        raise _error("posting_request_conflict")
    return json.loads(row[2])


def record_request_receipt(
    connection, *, request_id, request_kind, payload, expected_revision, authorization_generation, result
):
    """Record inside the same caller-owned financial transaction, never commit."""
    if not connection.in_transaction:
        raise _error("posting_requires_write_transaction")
    revision = connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
    connection.execute(
        "INSERT INTO PostingRequestReceipts(request_id,request_kind,request_sha256,expected_revision,committed_revision,"
        "authorization_generation,result_payload) VALUES (?,?,?,?,?,?,?)",
        (
            request_id,
            request_kind,
            request_digest(payload),
            expected_revision,
            revision + 1,
            authorization_generation,
            json.dumps(result, sort_keys=True, separators=(",", ":")),
        ),
    )
