"""Posted source legs remain individually unresolved until an explicit link is saved."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date

from parsetrail.core.cash_source_policy import transfer_review_scope
from parsetrail.core.ledger import Allocation, JournalEntry, Observation, Posting, validate_entry
from parsetrail.core.loan_payments import CLEARING, digest
from parsetrail.core.preferences import Preferences
from parsetrail.core.settlements import validate_movement
from parsetrail.core.storage_ids import digest_bytes, digest_hex, entity_ids
from parsetrail.core.transactions import owns_transaction, transaction_scope
from parsetrail.core.transfer_date_index import TransferCandidateBudget, TransferDateIndex, TransferDateLimit


@dataclass(frozen=True)
class ResolutionItem:
    id: str
    kind: str
    row_ids: tuple[str, ...]
    source_sha256: str
    account_id: str
    account_name: str
    posting_date: str
    gross_minor: int
    direction: str
    status: str
    reason: str
    version: str
    description: str = ""
    entry_keys: tuple[str, ...] = ()
    posting_allowed: bool = True
    date_provenance: str = "unknown"
    # Effective accounting dates for all evidenced legs, not rewritten raw
    # activity dates. A loan proof keeps its observed activity date separately.
    source_dates: tuple[tuple[str, str], ...] = ()
    expected_destination_account_id: str | None = None


@dataclass(frozen=True)
class ResolutionCandidate:
    outgoing_id: str
    incoming_id: str
    day_gap: int
    posting_allowed: bool
    automatic: bool = True


@dataclass(frozen=True)
class ResolutionLink:
    link_id: str
    outgoing_id: str
    incoming_id: str
    reason: str
    version: str
    status: str
    created_at: str


@dataclass(frozen=True)
class ResolutionSnapshot:
    items: tuple[ResolutionItem, ...]
    candidates: tuple[ResolutionCandidate, ...]
    links: tuple[ResolutionLink, ...]
    basis_sha256: str
    max_day_gap: int = 7
    candidate_limit_reason: str | None = None
    pending_raw_item_ids: tuple[str, ...] = ()


def error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def source_reference_sql(node="n", extraction="x", source="s"):
    """Project a portable extraction-qualified key in the caller's set query."""
    return (
        f"'source:v1:'||lower(hex({source}.sha256))||':'||lower(hex({extraction}.canonical_sha256))"
        f"||':'||lower(hex({node}.logical_id))"
    )


def stored_digest(value, code):
    try:
        return digest_hex(value)
    except ValueError:
        raise error(code) from None


def observation_write_ids(store, row_id, source_sha256, account_keys, *, current=True):
    """Resolve one explicit mutation boundary; callers retain complete logical proofs."""
    from parsetrail.core.evidence_reference import decode_source_allocation
    from parsetrail.core.storage_ids import StorageIdentityError, entity_ids, observation_ids

    try:
        reference = decode_source_allocation(row_id)
        if reference.source_sha256 != source_sha256:
            raise ValueError
        row = observation_ids(store.connection, (reference,), current=current)[reference]
        extraction = store.connection.execute(
            "SELECT extraction_id FROM SourceObservations WHERE row_id=?", (row,)
        ).fetchone()[0]
        return row, extraction, entity_ids(store.connection, "account", account_keys)
    except (ValueError, KeyError, TypeError, StorageIdentityError):
        raise error("source_observation_identity_invalid") from None


_ENDPOINT_JOIN = (
    " FROM ResolutionEndpoints ep LEFT JOIN UnresolvedTransferLegs u ON u.event_id=ep.unresolved_event_id "
    "LEFT JOIN LoanEvents l ON l.event_id=ep.loan_event_id LEFT JOIN LoanOriginationEvents o ON o.event_id=ep.origination_event_id"
)


def endpoint_ids(store, keys, *, create=False):
    """Resolve typed resolution owners in one set, preserving their public keys."""
    if not store.connection.in_transaction:
        raise error("resolution_requires_transaction")
    keys = tuple(dict.fromkeys(keys))
    if any(type(key) is not str or not key for key in keys):
        raise error("resolution_endpoint_invalid")
    rows = store.connection.execute(
        "SELECT ep.id,COALESCE(u.key,l.key,o.key)"
        + _ENDPOINT_JOIN
        + " WHERE COALESCE(u.key,l.key,o.key) IN (SELECT value FROM json_each(?))",
        (json.dumps(keys),),
    ).fetchall()
    result = {key: identifier for identifier, key in rows}
    if len(result) != len(rows):
        raise error("resolution_endpoint_ambiguous")
    missing = set(keys) - result.keys()
    if missing and create:
        owners = store.connection.execute(
            "SELECT 'unresolved_event_id',event_id,key FROM UnresolvedTransferLegs WHERE key IN (SELECT value FROM json_each(?)) "
            "UNION ALL SELECT 'loan_event_id',event_id,key FROM LoanEvents WHERE key IN (SELECT value FROM json_each(?)) "
            "UNION ALL SELECT 'origination_event_id',event_id,key FROM LoanOriginationEvents WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(missing)),) * 3,
        ).fetchall()
        if len(owners) != len(missing) or {row[2] for row in owners} != missing:
            raise error("resolution_endpoint_invalid")
        for field, owner, key in owners:
            result[key] = store.connection.execute(
                f"INSERT INTO ResolutionEndpoints({field}) VALUES (?) RETURNING id", (owner,)
            ).fetchone()[0]
    if result.keys() != set(keys):
        raise error("resolution_endpoint_missing")
    return result


def insert_link(store, outgoing_id, incoming_id, outgoing_version, incoming_version, *, basis, reason, _endpoints=None):
    if not store.connection.in_transaction:
        raise error("resolution_requires_transaction")
    reason = saved_reason_text(reason)
    endpoints = endpoint_ids(store, (outgoing_id, incoming_id), create=True) if _endpoints is None else _endpoints
    from parsetrail.core.clearing_allocations import require_unallocated_ids

    require_unallocated_ids(store, (endpoints[outgoing_id], endpoints[incoming_id]))
    link_id = "resolution:" + digest([outgoing_id, incoming_id, outgoing_version, incoming_version, basis, reason])
    values = (link_id, outgoing_id, incoming_id, outgoing_version, incoming_version, reason, basis)
    created = now(store)
    store.connection.execute(
        "INSERT INTO TransferResolutionLinks(key,outgoing_id,incoming_id,outgoing_version,incoming_version,reason,request_basis,record_sha256,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            link_id,
            endpoints[outgoing_id],
            endpoints[incoming_id],
            outgoing_version,
            incoming_version,
            reason,
            basis,
            digest_bytes(digest([*values, created])),
            created,
        ),
    )
    return link_id


def matching_legs(store, row_ids, *, basis, reason):
    """Read exact retry owners for an explicit row set in one indexed query."""
    from parsetrail.core.evidence_reference import decode_source_allocation, encode_source_allocation
    from parsetrail.core.storage_ids import observation_ids

    references = tuple(map(decode_source_allocation, row_ids))
    ids = observation_ids(store.connection, references, current=False)
    reverse = {identifier: reference for reference, identifier in ids.items()}
    result = {}
    for row, key in store.connection.execute(
        "SELECT row_id,key FROM UnresolvedTransferLegs WHERE row_id IN (SELECT value FROM json_each(?)) AND request_basis=? AND reason=?",
        (json.dumps(tuple(reverse)), basis, reason),
    ):
        result.setdefault(encode_source_allocation(reverse[row]), []).append(key)
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def reason_text(reason):
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise error("resolution_reason_required")
    return reason.strip()


def saved_reason_text(reason):
    """Bound immutable generated audit notes separately from raw user input."""
    if type(reason) is not str or not reason.strip():
        raise error("resolution_reason_required")
    value = reason.strip()
    if len(value) > 500:
        # Generated audit commitments are bounded metadata, not additional user
        # note capacity. Recognizing their syntax grants no write authority;
        # the format-specific receipt independently proves both commitments.
        anchored = re.fullmatch(
            r"(.{1,500})\n\[Selected authorization [0-9a-f]{64}\]\n\[(?:Resolution set|Resolution change) [0-9a-f]{64}\]",
            value,
            flags=re.DOTALL,
        )
        if anchored is None or anchored[1] != anchored[1].strip():
            raise error("resolution_reason_required")
    return value


def now(store):
    return store.connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]


def leg_entry(movement, event_id, reason):
    validate_movement(movement)
    if not movement.date_allowed:
        raise error("resolution_date_permission_required")
    return JournalEntry(
        event_id + ":leg",
        event_id,
        date.fromisoformat(movement.posting_date),
        "Reviewed transfer side",
        (
            Posting(movement.account_id, movement.amount_minor, (Allocation(movement.row_id, movement.amount_minor),)),
            Posting(CLEARING, -movement.amount_minor),
        ),
        reviewed=True,
        reason=reason,
    )


def _inactive(store):
    return {
        row[0]
        for row in store.connection.execute(
            "SELECT j.key FROM CurrentJournalEntries c JOIN JournalEntries j ON j.entry_id=c.entry_id WHERE c.active=0"
        )
    }


def transfer_legs(store):
    """Validate immutable records, journals, source reconstruction and withdrawal inverses."""
    return store._read_snapshot_cached("validated_unresolved_transfer_legs", lambda: _transfer_legs(store))


def _transfer_legs(store):
    from parsetrail.core.storage_event_sides import read_movements
    from parsetrail.core.storage_journals import read_journals

    records, actions = [], {}
    inactive = _inactive(store)
    for physical in store.connection.execute(
        "SELECT a.action_id,l.key,a.expected_version,a.reason,a.request_basis,a.record_sha256,a.created_at FROM UnresolvedTransferActions a LEFT JOIN UnresolvedTransferLegs l ON l.event_id=a.event_id ORDER BY a.action_id"
    ):
        saved = (*physical[:5], stored_digest(physical[5], "resolution_history_integrity"), physical[6])
        number, event, version, reason, basis, checksum, created = saved
        if (
            type(number) is not int
            or number <= 0
            or reason != reason_text(reason)
            or checksum != digest(list(saved[:-2]) + [created])
            or event in actions
        ):
            raise error("resolution_history_integrity")
        actions[event] = saved
    seen, expected_keys = set(), set()
    context = None
    saved_legs = store.connection.execute(
        "SELECT l.key,"
        + source_reference_sql()
        + ",lower(hex(s.sha256)),a.key,NULL,j.key,l.reason,l.request_basis,l.record_sha256,l.created_at,l.event_id "
        "FROM UnresolvedTransferLegs l LEFT JOIN SourceFactNodes n ON n.node_id=l.row_id AND n.extraction_id=l.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=l.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN Accounts a ON a.id=l.account_id LEFT JOIN JournalEntries j ON j.entry_id=l.entry_id ORDER BY l.created_at,l.event_id"
    ).fetchall()
    movements = read_movements(store.connection, "UnresolvedTransferLegs", tuple(row[10] for row in saved_legs))
    movement_by_event = {row[0]: movements[row[10]] for row in saved_legs}
    saved_legs = [
        (
            *row[:4],
            canonical(asdict(movements[row[10]])),
            *row[5:8],
            stored_digest(row[8], "resolution_history_integrity"),
            row[9],
        )
        for row in saved_legs
    ]
    # Validate the complete unresolved history, including off-period effects,
    # without constructing unrelated account/category journal objects.
    keys = tuple(saved[5] for saved in saved_legs)
    entries = store._read_snapshot_cached(
        ("resolution_selected_journals", keys),
        lambda: {entry.key: entry for entry in read_journals(store.connection, entry_keys=keys)},
    )
    allocations = {}
    if saved_legs:
        accounts = store._ledger_accounts()
        bindings = {binding.row_id: binding.ledger_account_id for binding in store.current_account_bindings()}
        retirements = dict(
            store.connection.execute(
                "SELECT j.key,r.reason FROM JournalRetirements r JOIN JournalEntries j ON j.entry_id=r.original_id"
            )
        )
        for entry_key, row_id, amount in store.connection.execute(
            "SELECT j.key," + source_reference_sql() + ",a.amount_minor FROM JournalAllocations a "
            "JOIN JournalEntries j ON j.entry_id=a.entry_id JOIN SourceObservations o ON o.row_id=a.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
            "WHERE j.key IN (SELECT value FROM json_each(?)) ORDER BY j.key,a.row_id",
            (json.dumps(keys),),
        ):
            allocations.setdefault(entry_key, []).append((row_id, amount))
    for saved in saved_legs:
        event, row_id, source, account, payload, key, reason, basis, version, created = saved
        try:
            movement = movement_by_event[event]
            validate_movement(movement)
            if context is None:
                context = store._transfer_source_validation_context()
            store._validate_transfer_movements_source((movement,), _context=context, _resolution=True)
            entry = leg_entry(movement, event, reason)
            active = event not in actions
            if (
                canonical(asdict(movement)) != payload
                or reason != saved_reason_text(reason)
                or re.fullmatch(r"[0-9a-f]{64}", basis) is None
                or version != digest(list(saved[:-2]) + [created])
                or event != "review:unresolved:" + digest([payload, basis, reason])
                or (row_id, source, account, key)
                != (movement.row_id, movement.source_sha256, movement.account_id, entry.key)
                or entries.get(key) != entry
                or allocations.get(key, []) != [(row_id, movement.amount_minor)]
                or (key in inactive) == active
            ):
                raise ValueError
            validate_entry(
                entry, accounts, {row_id: Observation(row_id, account, movement.amount_minor, entry.posting_date)}, {}
            )
            if active:
                if bindings.get(row_id) != account or row_id in seen:
                    raise ValueError
                seen.add(row_id)
            elif actions[event][2] != version or retirements.get(key) != actions[event][3]:
                raise ValueError
            expected_keys.add(key)
            records.append(
                ResolutionItem(
                    event,
                    "transfer",
                    (row_id,),
                    source,
                    account,
                    movement.account_name,
                    movement.posting_date,
                    abs(movement.amount_minor),
                    "outgoing" if movement.amount_minor < 0 else "incoming",
                    "unmatched" if active else "withdrawn",
                    reason,
                    version,
                    movement.description,
                    (key,),
                    movement.date_allowed,
                    movement.date_provenance,
                    ((movement.posting_date, movement.date_provenance),),
                )
            )
        except (ValueError, TypeError, KeyError):
            raise error("resolution_history_integrity") from None
    if set(actions) - {r.id for r in records}:
        raise error("resolution_history_integrity")
    if {
        r[0]
        for r in store.connection.execute(
            "SELECT key FROM JournalEntries WHERE key LIKE 'review:unresolved:%' AND key NOT LIKE '%:retired:%'"
        )
    } - expected_keys:
        # Reversal keys are checked by the common retirement validator.
        for key, origin in store.connection.execute(
            "SELECT j.key,f.origin FROM JournalEntryFacts f JOIN JournalEntries j ON j.entry_id=f.entry_id WHERE j.key LIKE 'review:unresolved:%'"
        ):
            if key not in expected_keys and origin != "reversal":
                raise error("resolution_history_integrity")
    return tuple(records)


def loan_items(store):
    from parsetrail.core.storage_event_sides import read_loan_items

    return store._read_snapshot_cached("typed_loan_transfer_items", lambda: read_loan_items(store.connection))


def links(store, items):
    by_id, result, used, actions = {item.id: item for item in items}, [], set(), {}
    for physical in store.connection.execute(
        "SELECT a.action_id,l.key,a.expected_version,a.reason,a.record_sha256,a.created_at FROM TransferResolutionActions a LEFT JOIN TransferResolutionLinks l ON l.link_id=a.link_id ORDER BY a.action_id"
    ):
        saved = (*physical[:4], stored_digest(physical[4], "resolution_link_integrity"), physical[5])
        number, link_id, version, reason, checksum, created = saved
        if (
            number <= 0
            or reason != saved_reason_text(reason)
            or checksum != digest(list(saved[:-2]) + [created])
            or link_id in actions
        ):
            raise error("resolution_link_integrity")
        actions[link_id] = saved
    for physical in store.connection.execute(
        "SELECT v.key,COALESCE(ou.key,ol.key,oo.key),COALESCE(iu.key,il.key,io.key),v.outgoing_version,v.incoming_version,v.reason,v.request_basis,v.record_sha256,v.created_at "
        "FROM TransferResolutionLinks v LEFT JOIN ResolutionEndpoints oe ON oe.id=v.outgoing_id "
        "LEFT JOIN UnresolvedTransferLegs ou ON ou.event_id=oe.unresolved_event_id LEFT JOIN LoanEvents ol ON ol.event_id=oe.loan_event_id "
        "LEFT JOIN LoanOriginationEvents oo ON oo.event_id=oe.origination_event_id LEFT JOIN ResolutionEndpoints ie ON ie.id=v.incoming_id "
        "LEFT JOIN UnresolvedTransferLegs iu ON iu.event_id=ie.unresolved_event_id LEFT JOIN LoanEvents il ON il.event_id=ie.loan_event_id "
        "LEFT JOIN LoanOriginationEvents io ON io.event_id=ie.origination_event_id ORDER BY v.created_at,v.link_id"
    ):
        saved = (*physical[:7], stored_digest(physical[7], "resolution_link_integrity"), physical[8])
        link_id, out_id, in_id, out_version, in_version, reason, basis, version, created = saved
        outgoing, incoming = by_id.get(out_id), by_id.get(in_id)
        active = link_id not in actions
        if (
            outgoing is None
            or incoming is None
            or reason != saved_reason_text(reason)
            or version != digest(list(saved[:-2]) + [created])
            or link_id != "resolution:" + digest([out_id, in_id, out_version, in_version, basis, reason])
            or (outgoing.version, incoming.version) != (out_version, in_version)
            or outgoing.direction != "outgoing"
            or incoming.direction != "incoming"
            or outgoing.account_id == incoming.account_id
            or outgoing.gross_minor != incoming.gross_minor
            or (
                outgoing.expected_destination_account_id is not None
                and store.canonical_account_id(outgoing.expected_destination_account_id)
                != store.canonical_account_id(incoming.account_id)
            )
            or (
                active
                and (
                    outgoing.status == "withdrawn" or incoming.status == "withdrawn" or out_id in used or in_id in used
                )
            )
            or (not active and actions[link_id][2] != version)
        ):
            raise error("resolution_link_integrity")
        if active:
            used.update((out_id, in_id))
        result.append(
            ResolutionLink(link_id, out_id, in_id, reason, version, "active" if active else "withdrawn", created)
        )
    if set(actions) - {link.link_id for link in result}:
        raise error("resolution_link_integrity")
    return tuple(result)


def origination_items(store):
    from parsetrail.core.storage_event_sides import read_origination_items

    return store._read_snapshot_cached(
        "typed_origination_transfer_items", lambda: read_origination_items(store.connection)
    )


def validate_history(store):
    items = transfer_legs(store) + loan_items(store) + origination_items(store)
    return items, links(store, items)


def unmatched_items(store, *, start=None, end=None, as_of=None):
    """Current matching state beside financial postings at their accounting dates."""
    items, history = validate_history(store)
    matched = {
        identity for link in history if link.status == "active" for identity in (link.outgoing_id, link.incoming_id)
    }
    from parsetrail.core.asset_dispositions import insurer_funded_endpoints

    matched.update(insurer_funded_endpoints(store))

    def in_period(item):
        dates = item.source_dates or ((item.posting_date, item.date_provenance),)
        return any(
            (start is None or date.fromisoformat(day) >= start)
            and (end is None or date.fromisoformat(day) < end)
            and (as_of is None or date.fromisoformat(day) <= as_of)
            for day, _provenance in dates
        )

    from parsetrail.core.clearing_allocations import capacity_map, has_amount_relationships

    capacities = capacity_map(store) if has_amount_relationships(store) else {}
    return tuple(
        replace(item, gross_minor=capacities[item.id].remaining_minor)
        if item.id in capacities and capacities[item.id].allocated_minor
        else item
        for item in items
        if item.status != "withdrawn"
        and item.id not in matched
        and in_period(item)
        and (item.id not in capacities or capacities[item.id].remaining_minor > 0)
    )


def require_unmatched(store, event_id):
    from parsetrail.core.asset_dispositions import insurer_funded_endpoints

    if event_id in insurer_funded_endpoints(store):
        raise error("asset_event_requires_reconsideration")
    from parsetrail.core.clearing_allocations import require_unallocated

    require_unallocated(store, event_id)
    items, history = validate_history(store)
    if any(link.status == "active" and event_id in (link.outgoing_id, link.incoming_id) for link in history):
        raise error("resolution_unlink_before_correction")
    return next((item for item in items if item.id == event_id), None)


def _retained_designations(store, raw, latest, pending):
    inactive = tuple(
        review for review in latest.values() if review.action == "pending" and review.row_id not in pending
    )
    if not inactive:
        return raw
    by_id = {item.row_ids[0]: item for item in raw}
    consumed = store._active_consumed()
    for review in inactive:
        if consumed.get(review.row_id, 0):
            continue
        current = by_id.get(review.row_id)
        if current is not None:
            by_id[review.row_id] = replace(
                current,
                status="stale",
                posting_allowed=False,
                reason="Transfer designation context changed; review it again.",
            )
            continue
        m = review.movement
        by_id[review.row_id] = ResolutionItem(
            "row:" + review.row_id,
            "source",
            (review.row_id,),
            review.source_sha256,
            review.account_id,
            m.account_name,
            m.posting_date,
            abs(m.amount_minor),
            "outgoing" if m.amount_minor < 0 else "incoming",
            "blocked",
            "Transfer designation source is unavailable or blocked by overlap/account context.",
            "",
            m.description,
            (),
            False,
            m.date_provenance,
            ((m.posting_date, m.date_provenance),),
        )
    return tuple(by_id.values())


def snapshot(store, *, preferences, max_day_gap=7, cancelled=None):
    from parsetrail.core.ordinary_batch import check_cancelled

    if type(preferences) is not Preferences or type(max_day_gap) is not int or not 0 <= max_day_gap <= 31:
        raise error("resolution_preferences_invalid")
    budget = TransferCandidateBudget(check_cancelled=lambda: check_cancelled(cancelled))
    budget.check()
    items, history = validate_history(store)
    matched = {i for link in history if link.status == "active" for i in (link.outgoing_id, link.incoming_id)}
    from parsetrail.core.asset_dispositions import insurer_funded_endpoints

    matched.update(insurer_funded_endpoints(store))
    items = tuple(replace(item, status="matched") if item.id in matched else item for item in items)
    from parsetrail.core.clearing_allocations import allocation_details, capacity_map, direct_school_uses

    reserved = {
        key for allocation in allocation_details(store) for key in (allocation.outgoing_id, allocation.incoming_id)
    } | {use.endpoint_id for use in direct_school_uses(store)}
    capacities = capacity_map(store) if reserved else {}
    items = tuple(
        replace(
            item,
            status="matched" if capacities[item.id].remaining_minor == 0 else "blocked",
            posting_allowed=False,
            reason=item.reason
            + f"\nLoan allocation: ${capacities[item.id].allocated_minor // 100}.{capacities[item.id].allocated_minor % 100:02d} allocated; "
            f"${capacities[item.id].remaining_minor // 100}.{capacities[item.id].remaining_minor % 100:02d} unexplained. Review the source loan explanation.",
        )
        if item.id in reserved
        else item
        for item in items
    )
    # Raw rows are deliberate manual alternatives. They are never automatic
    # proposals unless the user has explicitly saved a transfer designation.
    from parsetrail.core.pending_transfers import _context, read_history

    latest = {review.row_id: review for review in read_history(store)}
    movements = store._transfer_movements(preferences, _resolution=True)
    # Authored intent must still be the current, row-local decision. An older
    # pending revision cannot override withdrawal or silently revive after a
    # binding/overlap correction. Date consent remains a separate posting gate.
    pending = {
        movement.row_id
        for movement in movements
        if transfer_review_scope(movement.account_kind, movement.tracking_scope)
        and (review := latest.get(movement.row_id)) is not None
        and review.action == "pending"
        and _context(store, replace(movement, date_allowed=True)) == review.context_sha256
    }
    pending_raw_item_ids = tuple(sorted("row:" + identity for identity in pending))
    raw = tuple(
        ResolutionItem(
            "row:" + m.row_id,
            "source",
            (m.row_id,),
            m.source_sha256,
            m.account_id,
            m.account_name,
            m.posting_date,
            abs(m.amount_minor),
            "outgoing" if m.amount_minor < 0 else "incoming",
            "unposted",
            "",
            "",
            m.description,
            (),
            m.date_allowed,
            m.date_provenance,
            ((m.posting_date, m.date_provenance),),
        )
        for m in movements
    )
    raw = _retained_designations(store, raw, latest, pending)
    all_items = items + raw
    # At least one raw endpoint must be a current designation. Keep a smaller
    # index for undesignated outflows instead of visiting raw/raw non-edges.
    incoming_by_amount, designated_or_posted_incoming = defaultdict(list), defaultdict(list)
    accounts, date_bounds, canonical_accounts = {}, {}, {}
    for item in all_items:
        budget.check()
        if item.account_id not in canonical_accounts:
            canonical_accounts[item.account_id] = store.canonical_account_id(item.account_id)
        accounts[item.id] = canonical_accounts[item.account_id]
        if (
            item.expected_destination_account_id is not None
            and item.expected_destination_account_id not in canonical_accounts
        ):
            canonical_accounts[item.expected_destination_account_id] = store.canonical_account_id(
                item.expected_destination_account_id
            )
        if item.id in reserved or item.status not in {"unmatched", "unposted", "matched", "stale"}:
            continue
        dates = item.source_dates or ((item.posting_date, item.date_provenance),)
        ordinals = tuple(date.fromisoformat(day).toordinal() for day, _provenance in dates)
        date_bounds[item.id] = min(ordinals), max(ordinals)
        if item.direction == "incoming":
            incoming_by_amount[item.gross_minor].append(item)
            if item.kind != "source" or item.row_ids[0] in pending:
                designated_or_posted_incoming[item.gross_minor].append(item)
    expected_keys = {
        (item.gross_minor, canonical_accounts[item.expected_destination_account_id])
        for item in all_items
        if item.direction == "outgoing"
        and item.status in {"unmatched", "unposted", "matched", "stale"}
        and item.expected_destination_account_id is not None
    }

    def prepare_indexes(by_amount):
        indexes, account_sets, expected_indexes = {}, {}, {}
        for amount, pool in by_amount.items():
            indexes[amount] = TransferDateIndex.prepare(
                ((item, *date_bounds[item.id]) for item in pool), check_cancelled=budget.check
            )
            account_sets[amount] = frozenset(accounts[item.id] for item in pool)
            expected_pools = defaultdict(list)
            for item in pool:
                budget.check()
                key = amount, accounts[item.id]
                if key in expected_keys:
                    expected_pools[key].append(item)
            for key, members in expected_pools.items():
                expected_indexes[key] = TransferDateIndex.prepare(
                    ((item, *date_bounds[item.id]) for item in members), check_cancelled=budget.check
                )
        return indexes, account_sets, expected_indexes

    incoming_indexes = prepare_indexes(incoming_by_amount)
    designated_indexes = prepare_indexes(designated_or_posted_incoming)
    candidates = []
    for outgoing in all_items:
        budget.check()
        if outgoing.id in reserved:
            continue
        if outgoing.direction != "outgoing" or outgoing.status not in {"unmatched", "unposted", "matched", "stale"}:
            continue
        indexes, account_sets, expected_indexes = (
            designated_indexes if outgoing.kind == "source" and outgoing.row_ids[0] not in pending else incoming_indexes
        )
        expected = (
            canonical_accounts[outgoing.expected_destination_account_id]
            if outgoing.expected_destination_account_id is not None
            else None
        )
        if expected is not None:
            if expected == accounts[outgoing.id]:
                continue
            index = expected_indexes.get((outgoing.gross_minor, expected))
        else:
            if account_sets.get(outgoing.gross_minor) == {accounts[outgoing.id]}:
                continue
            index = indexes.get(outgoing.gross_minor)
        if index is None:
            continue
        out_min, out_max = date_bounds[outgoing.id]
        try:
            peers = index.eligible(out_min, out_max, max_day_gap, budget=budget)
        except TransferDateLimit:
            return ResolutionSnapshot(
                all_items, (), history, store._source_overlap_basis(), max_day_gap, budget.reason, pending_raw_item_ids
            )
        for incoming in peers:
            budget.check()
            if (
                outgoing.kind == incoming.kind == "source"
                and outgoing.row_ids[0] not in pending
                and incoming.row_ids[0] not in pending
            ):
                continue
            if accounts[outgoing.id] == accounts[incoming.id]:
                continue
            # A component bundle can contain several independently dated legs.
            # Every retained date must fit the selected window; row/hash order
            # cannot choose one convenient date and hide an outlying component.
            in_min, in_max = date_bounds[incoming.id]
            gap = max(abs(out_min - in_max), abs(out_max - in_min))
            automatic = all(item.kind != "source" or item.row_ids[0] in pending for item in (outgoing, incoming))
            budget.check()
            candidates.append(
                ResolutionCandidate(
                    outgoing.id, incoming.id, gap, outgoing.posting_allowed and incoming.posting_allowed, automatic
                )
            )
    # Match against the complete scope above, then distill the transport plan.
    # An unposted row without any edge cannot be selected in this workflow.
    # Retain every posted/history side and every raw endpoint, including manual
    # and date-disabled competitors. The basis still covers all source facts:
    # a later import or decision must invalidate this plan even if isolated.
    endpoints = {identity for pair in candidates for identity in (pair.outgoing_id, pair.incoming_id)}
    relevant_items = items + tuple(
        item
        for item in raw
        if item.id in endpoints or item.row_ids[0] in pending or item.status in {"stale", "blocked"}
    )
    return ResolutionSnapshot(
        relevant_items,
        tuple(candidates),
        history,
        store._source_overlap_basis(),
        max_day_gap,
        pending_raw_item_ids=pending_raw_item_ids,
    )


def insert_leg(store, movement, *, reason, basis):
    if not store.connection.in_transaction:
        raise error("resolution_requires_transaction")
    reason = saved_reason_text(reason)
    payload = canonical(asdict(movement))
    event_id = "review:unresolved:" + digest([payload, basis, reason])
    store._ensure_transfer_clearing()
    entry = leg_entry(movement, event_id, reason)
    validate_entry(
        entry,
        store._ledger_accounts(),
        {movement.row_id: Observation(movement.row_id, movement.account_id, movement.amount_minor, entry.posting_date)},
        store._active_consumed(),
    )
    return _append_leg_records(store, movement, entry, payload=payload, reason=reason, basis=basis)


def _append_prepared_leg(store, movement, entry, *, reason, basis):
    """Persist one member of a fully prevalidated atomic set; no history cache.

    The owning service validates the complete allocation set before any write,
    creates code-owned clearing and validates complete saved history afterward.
    """
    reason = saved_reason_text(reason)
    payload = canonical(asdict(movement))
    event_id = "review:unresolved:" + digest([payload, basis, reason])
    if entry != leg_entry(movement, event_id, reason):
        raise error("ordinary_batch_transfer_changed")
    return _append_leg_records(store, movement, entry, payload=payload, reason=reason, basis=basis)


def _append_leg_records(store, movement, entry, *, payload, reason, basis):
    from parsetrail.core.storage_event_sides import insert_movement
    from parsetrail.core.storage_journals import insert_journal

    if not store.connection.in_transaction:
        raise error("resolution_requires_transaction")
    event_id = entry.event_id
    row_storage, extraction_storage, accounts = observation_write_ids(
        store, movement.row_id, movement.source_sha256, (movement.account_id,)
    )
    entry_storage, _inserted = insert_journal(store.connection, entry)
    store.connection.execute(
        "INSERT INTO JournalAllocations VALUES (?,?,?)", (entry_storage, row_storage, movement.amount_minor)
    )
    created = now(store)
    values = (event_id, movement.row_id, movement.source_sha256, movement.account_id, payload, entry.key, reason, basis)
    physical_event = store.connection.execute(
        "INSERT INTO UnresolvedTransferLegs(key,row_id,extraction_id,account_id,entry_id,reason,request_basis,record_sha256,created_at) VALUES (?,?,?,?,?,?,?,?,?) RETURNING event_id",
        (
            event_id,
            row_storage,
            extraction_storage,
            accounts[movement.account_id],
            entry_storage,
            reason,
            basis,
            digest_bytes(digest([*values, created])),
            created,
        ),
    ).fetchone()[0]
    insert_movement(store.connection, "UnresolvedTransferLegs", physical_event, movement)
    return event_id


def post_leg(store, row_id, *, preferences, expected_basis_sha256, reason):
    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            for item in transfer_legs(store):
                prior = store.connection.execute(
                    "SELECT request_basis FROM UnresolvedTransferLegs WHERE key=?", (item.id,)
                ).fetchone()[0]
                if item.row_ids == (row_id,) and prior == expected_basis_sha256 and item.reason == reason:
                    if item.status == "withdrawn":
                        raise error("resolution_leg_retired")
                    return item
            store._require_source_interpretation_basis(expected_basis_sha256, required=True)
            movement = next(
                (m for m in store._transfer_movements(preferences, _resolution=True) if m.row_id == row_id), None
            )
            if movement is None:
                raise error("resolution_source_unavailable")
            event_id = insert_leg(store, movement, reason=reason, basis=expected_basis_sha256)
            result = next(item for item in transfer_legs(store) if item.id == event_id)
            return result
        except BaseException:
            raise


def resolve(store, outgoing_id, incoming_id, *, preferences, expected_basis_sha256, reason, max_day_gap=7):
    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            current = snapshot(store, preferences=preferences, max_day_gap=max_day_gap)
            retry_ids = [outgoing_id, incoming_id]
            matches = matching_legs(
                store,
                tuple(identity[4:] for identity in retry_ids if identity.startswith("row:")),
                basis=expected_basis_sha256,
                reason=reason,
            )
            for index, identity in enumerate(retry_ids):
                if identity.startswith("row:"):
                    saved = matches.get(identity[4:], ())
                    if len(saved) == 1:
                        retry_ids[index] = saved[0]
            for link in current.links:
                if (link.outgoing_id, link.incoming_id, link.reason) == (*retry_ids, reason):
                    prior = store.connection.execute(
                        "SELECT request_basis FROM TransferResolutionLinks WHERE key=?", (link.link_id,)
                    ).fetchone()[0]
                    if prior == expected_basis_sha256:
                        if link.status != "active":
                            raise error("resolution_link_retired")
                        return link
            if current.candidate_limit_reason is not None:
                raise error("resolution_candidate_preparation_incomplete")
            store._require_source_interpretation_basis(expected_basis_sha256, required=True)
            candidate = next(
                (c for c in current.candidates if (c.outgoing_id, c.incoming_id) == (outgoing_id, incoming_id)), None
            )
            if candidate is None or not candidate.posting_allowed:
                raise error("resolution_candidate_unavailable")
            ids = [outgoing_id, incoming_id]
            for index, identity in enumerate(ids):
                if identity.startswith("row:"):
                    row_id = identity[4:]
                    movement = next(
                        (m for m in store._transfer_movements(preferences, _resolution=True) if m.row_id == row_id),
                        None,
                    )
                    if movement is None:
                        raise error("resolution_source_unavailable")
                    ids[index] = insert_leg(store, movement, reason=reason, basis=expected_basis_sha256)
            by_id = {item.id: item for item in transfer_legs(store) + loan_items(store) + origination_items(store)}
            outgoing, incoming = (by_id[identity] for identity in ids)
            link_id = insert_link(
                store, *ids, outgoing.version, incoming.version, basis=expected_basis_sha256, reason=reason
            )
            result = next(link for link in links(store, tuple(by_id.values())) if link.link_id == link_id)
            return result
        except BaseException:
            raise


def withdraw_link(store, link_id, *, expected_version, reason, _saved_reason=None):
    reason = reason_text(reason) if _saved_reason is None else saved_reason_text(_saved_reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            _, history = validate_history(store)
            link = next((item for item in history if item.link_id == link_id), None)
            if link is None or link.version != expected_version:
                raise error("resolution_link_changed")
            from parsetrail.core.storage_event_sides import read_origination_summaries

            if any(
                event.status == "active"
                and event.mode == "bank_funding"
                and event.event_id in (link.outgoing_id, link.incoming_id)
                for event in read_origination_summaries(store.connection)
            ):
                raise error("loan_setup_withdraw_borrowing_before_match")
            prior = store.connection.execute(
                "SELECT a.reason FROM TransferResolutionActions a JOIN TransferResolutionLinks l ON l.link_id=a.link_id WHERE l.key=?",
                (link_id,),
            ).fetchone()
            if prior:
                if prior != (reason,):
                    raise error("resolution_link_changed")
            else:
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM TransferResolutionActions"
                ).fetchone()[0]
                created = now(store)
                values = (number, link_id, expected_version, reason)
                storage = entity_ids(store.connection, "transfer_resolution", (link_id,))[link_id]
                store.connection.execute(
                    "INSERT INTO TransferResolutionActions VALUES (?,?,?,?,?,?)",
                    (number, storage, expected_version, reason, digest_bytes(digest([*values, created])), created),
                )
        except BaseException:
            raise


def withdraw_leg(store, event_id, *, expected_version, reason):
    from parsetrail.core.storage_journals import read_journals

    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            item = require_unmatched(store, event_id)
            if item is None or item.kind != "transfer" or item.version != expected_version:
                raise error("resolution_leg_changed")
            from parsetrail.core.storage_event_sides import read_origination_summaries

            if any(
                event.status == "active" and event.mode == "bank_funding" and event.row_id in item.row_ids
                for event in read_origination_summaries(store.connection)
            ):
                raise error("loan_setup_withdraw_borrowing_before_receipt")
            prior = store.connection.execute(
                "SELECT a.reason FROM UnresolvedTransferActions a JOIN UnresolvedTransferLegs l ON l.event_id=a.event_id WHERE l.key=?",
                (event_id,),
            ).fetchone()
            if prior:
                if prior != (reason,):
                    raise error("resolution_leg_changed")
            else:
                basis = store._source_overlap_basis()
                entries = read_journals(store.connection, entry_keys=item.entry_keys)
                if len(entries) != 1:
                    raise error("resolution_history_integrity")
                entry = entries[0]
                store._retire_journal_entry(entry, reason=reason)
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM UnresolvedTransferActions"
                ).fetchone()[0]
                created = now(store)
                values = (number, event_id, expected_version, reason, basis)
                storage = entity_ids(store.connection, "unresolved_transfer", (event_id,))[event_id]
                store.connection.execute(
                    "INSERT INTO UnresolvedTransferActions VALUES (?,?,?,?,?,?,?)",
                    (
                        number,
                        storage,
                        expected_version,
                        reason,
                        basis,
                        digest_bytes(digest([*values, created])),
                        created,
                    ),
                )
            validate_history(store)
        except BaseException:
            raise
