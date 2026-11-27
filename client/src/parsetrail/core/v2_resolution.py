"""Posted source legs remain individually unresolved until an explicit link is saved."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date

from parsetrail.core.ledger import Allocation, JournalEntry, Observation, Posting, validate_entry
from parsetrail.core.v2_loan_payments import CLEARING, digest
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_settlements import TransferMovement, validate_movement
from parsetrail.core.v2_transactions import owns_transaction, transaction_scope
from parsetrail.core.v2_transfer_date_index import TransferCandidateBudget, TransferDateIndex, TransferDateLimit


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
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def reason_text(reason):
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise error("resolution_reason_required")
    return reason.strip()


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
    from parsetrail.core.v2_profile_store import _INACTIVE_JOURNAL_SQL

    return {row[0] for row in store.connection.execute(_INACTIVE_JOURNAL_SQL)}


def transfer_legs(store):
    """Validate immutable records, journals, source reconstruction and withdrawal inverses."""
    from parsetrail.core.v2_journal_reads import selected_journal_entries

    records, actions = [], {}
    inactive = _inactive(store)
    for saved in store.connection.execute("SELECT * FROM UnresolvedTransferActions ORDER BY action_id"):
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
        "SELECT * FROM UnresolvedTransferLegs ORDER BY created_at,event_id"
    ).fetchall()
    # Validate the complete unresolved history, including off-period effects,
    # without constructing unrelated account/category journal objects.
    keys = tuple(saved[5] for saved in saved_legs)
    entries = selected_journal_entries(store, keys)
    allocations = {}
    if saved_legs:
        accounts = store._ledger_accounts()
        bindings = {binding.row_id: binding.ledger_account_id for binding in store.current_account_bindings()}
        retirements = dict(store.connection.execute("SELECT original_key,reason FROM JournalRetirements"))
        for entry_key, row_id, amount in store.connection.execute(
            "SELECT entry_key,row_id,amount_minor FROM JournalAllocations "
            "WHERE entry_key IN (SELECT value FROM json_each(?)) ORDER BY entry_key,row_id",
            (json.dumps(keys),),
        ):
            allocations.setdefault(entry_key, []).append((row_id, amount))
    for saved in saved_legs:
        event, row_id, source, account, payload, key, reason, basis, version, created = saved
        try:
            movement = TransferMovement(**json.loads(payload))
            validate_movement(movement)
            if context is None:
                context = store._transfer_source_validation_context()
            store._validate_transfer_movements_source((movement,), _context=context, _resolution=True)
            entry = leg_entry(movement, event, reason)
            active = event not in actions
            if (
                canonical(asdict(movement)) != payload
                or reason != reason_text(reason)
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
            "SELECT entry_key,origin FROM JournalEntryFacts WHERE entry_key LIKE 'review:unresolved:%'"
        ):
            if key not in expected_keys and origin != "reversal":
                raise error("resolution_history_integrity")
    return tuple(records)


def loan_items(store):
    result = []
    for event in store._read_loan_history()[0]:
        if event.manifest.bank is not None:
            continue
        proofs = event.manifest.components
        first = proofs[0]
        dated_legs = tuple(sorted({(proof.effective_date, proof.date_provenance) for proof in proofs}))
        provenance = {qualification for _day, qualification in dated_legs}
        result.append(
            ResolutionItem(
                event.event_id,
                "loan",
                tuple(p.row_id for p in proofs),
                first.source_sha256,
                first.account_id,
                first.account_name,
                min(day for day, _qualification in dated_legs),
                sum(p.gross_minor for p in proofs),
                "incoming",
                "unmatched" if event.status == "active" else "withdrawn",
                event.reason,
                event.version,
                "Loan payment: principal and printed interest",
                event.entry_keys,
                True,
                next(iter(provenance)) if len(provenance) == 1 else "mixed",
                dated_legs,
            )
        )
    return tuple(result)


def links(store, items):
    by_id, result, used, actions = {item.id: item for item in items}, [], set(), {}
    for saved in store.connection.execute("SELECT * FROM TransferResolutionActions ORDER BY action_id"):
        number, link_id, version, reason, checksum, created = saved
        if (
            number <= 0
            or reason != reason_text(reason)
            or checksum != digest(list(saved[:-2]) + [created])
            or link_id in actions
        ):
            raise error("resolution_link_integrity")
        actions[link_id] = saved
    for saved in store.connection.execute("SELECT * FROM TransferResolutionLinks ORDER BY created_at,link_id"):
        link_id, out_id, in_id, out_version, in_version, reason, basis, version, created = saved
        outgoing, incoming = by_id.get(out_id), by_id.get(in_id)
        active = link_id not in actions
        if (
            outgoing is None
            or incoming is None
            or reason != reason_text(reason)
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
    from parsetrail.core.v2_origination import history

    result = []
    for event in history(store):
        if event.mode not in {"funding", "bank_funding"} or event.tangible_allocation_date is not None:
            continue
        name = store.connection.execute("SELECT name FROM Accounts WHERE id=?", (event.account_id,)).fetchone()[0]
        result.append(
            ResolutionItem(
                event.event_id,
                "origination",
                (event.row_id,),
                event.source_sha256,
                event.account_id,
                name,
                event.effective_date.isoformat(),
                event.principal_minor,
                "outgoing",
                "unmatched" if event.status == "active" else "withdrawn",
                event.reason,
                event.version,
                "Loan proceeds: receipt not yet matched",
                event.entry_keys,
                True,
                event.date_provenance,
                ((event.effective_date.isoformat(), event.date_provenance),),
                event.destination_account_id,
            )
        )
    return tuple(result)


def validate_history(store):
    items = transfer_legs(store) + loan_items(store) + origination_items(store)
    return items, links(store, items)


def unmatched_items(store, *, start=None, end=None, as_of=None):
    """Current matching state beside financial postings at their accounting dates."""
    items, history = validate_history(store)
    matched = {
        identity for link in history if link.status == "active" for identity in (link.outgoing_id, link.incoming_id)
    }

    def in_period(item):
        dates = item.source_dates or ((item.posting_date, item.date_provenance),)
        return any(
            (start is None or date.fromisoformat(day) >= start)
            and (end is None or date.fromisoformat(day) < end)
            and (as_of is None or date.fromisoformat(day) <= as_of)
            for day, _provenance in dates
        )

    return tuple(item for item in items if item.status != "withdrawn" and item.id not in matched and in_period(item))


def require_unmatched(store, event_id):
    items, history = validate_history(store)
    if any(link.status == "active" and event_id in (link.outgoing_id, link.incoming_id) for link in history):
        raise error("resolution_unlink_before_correction")
    return next((item for item in items if item.id == event_id), None)


def snapshot(store, *, preferences, max_day_gap=7, cancelled=None):
    from parsetrail.core.v2_ordinary_batch import check_cancelled

    if type(preferences) is not V2Preferences or type(max_day_gap) is not int or not 0 <= max_day_gap <= 31:
        raise error("resolution_preferences_invalid")
    budget = TransferCandidateBudget(check_cancelled=lambda: check_cancelled(cancelled))
    budget.check()
    items, history = validate_history(store)
    matched = {i for link in history if link.status == "active" for i in (link.outgoing_id, link.incoming_id)}
    items = tuple(replace(item, status="matched") if item.id in matched else item for item in items)
    # Raw rows are deliberate manual alternatives. They are never automatic
    # proposals unless the user has explicitly saved a transfer designation.
    from parsetrail.core.v2_pending_transfers import _context, read_history

    latest = {review.row_id: review for review in read_history(store)}
    movements = store._transfer_movements(preferences, _resolution=True)
    # Authored intent must still be the current, row-local decision. An older
    # pending revision cannot override withdrawal or silently revive after a
    # binding/overlap correction. Date consent remains a separate posting gate.
    pending = {
        movement.row_id
        for movement in movements
        if movement.tracking_scope == "account_total"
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
    all_items = items + raw
    # Index before computing dates. Raw archive rows are deliberate manual
    # alternatives, but two raw rows can never resolve each other here. The old
    # Cartesian scan computed every date pair before checking that exclusion.
    incoming_by_amount, posted_incoming_by_amount = defaultdict(list), defaultdict(list)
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
        if item.status not in {"unmatched", "unposted"}:
            continue
        dates = item.source_dates or ((item.posting_date, item.date_provenance),)
        ordinals = tuple(date.fromisoformat(day).toordinal() for day, _provenance in dates)
        date_bounds[item.id] = min(ordinals), max(ordinals)
        if item.direction == "incoming":
            incoming_by_amount[item.gross_minor].append(item)
            if item.kind != "source":
                posted_incoming_by_amount[item.gross_minor].append(item)
    expected_keys = {
        (item.gross_minor, canonical_accounts[item.expected_destination_account_id])
        for item in all_items
        if item.direction == "outgoing"
        and item.status in {"unmatched", "unposted"}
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
    posted_indexes = prepare_indexes(posted_incoming_by_amount)
    candidates = []
    for outgoing in all_items:
        budget.check()
        if outgoing.direction != "outgoing" or outgoing.status not in {"unmatched", "unposted"}:
            continue
        indexes, account_sets, expected_indexes = posted_indexes if outgoing.kind == "source" else incoming_indexes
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
    relevant_items = items + tuple(item for item in raw if item.id in endpoints)
    return ResolutionSnapshot(
        relevant_items,
        tuple(candidates),
        history,
        store._source_overlap_basis(),
        max_day_gap,
        pending_raw_item_ids=pending_raw_item_ids,
    )


def insert_leg(store, movement, *, reason, basis):
    reason = reason_text(reason)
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
    reason = reason_text(reason)
    payload = canonical(asdict(movement))
    event_id = "review:unresolved:" + digest([payload, basis, reason])
    if entry != leg_entry(movement, event_id, reason):
        raise error("ordinary_batch_transfer_changed")
    return _append_leg_records(store, movement, entry, payload=payload, reason=reason, basis=basis)


def _append_leg_records(store, movement, entry, *, payload, reason, basis):
    from parsetrail.core.v2_profile_store import _journal_payload

    event_id = entry.event_id
    store.connection.execute(
        "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
    )
    store.connection.execute(
        "INSERT INTO JournalAllocations VALUES (?,?,?)", (entry.key, movement.row_id, movement.amount_minor)
    )
    created = now(store)
    values = (event_id, movement.row_id, movement.source_sha256, movement.account_id, payload, entry.key, reason, basis)
    store.connection.execute(
        "INSERT INTO UnresolvedTransferLegs VALUES (?,?,?,?,?,?,?,?,?,?)",
        (*values, digest([*values, created]), created),
    )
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
                    "SELECT request_basis FROM UnresolvedTransferLegs WHERE event_id=?", (item.id,)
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
            for index, identity in enumerate(retry_ids):
                if identity.startswith("row:"):
                    saved = store.connection.execute(
                        "SELECT event_id FROM UnresolvedTransferLegs WHERE row_id=? AND request_basis=? AND reason=?",
                        (identity[4:], expected_basis_sha256, reason),
                    ).fetchall()
                    if len(saved) == 1:
                        retry_ids[index] = saved[0][0]
            for link in current.links:
                if (link.outgoing_id, link.incoming_id, link.reason) == (*retry_ids, reason):
                    prior = store.connection.execute(
                        "SELECT request_basis FROM TransferResolutionLinks WHERE link_id=?", (link.link_id,)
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
            created = now(store)
            link_id = "resolution:" + digest([*ids, outgoing.version, incoming.version, expected_basis_sha256, reason])
            values = (link_id, *ids, outgoing.version, incoming.version, reason, expected_basis_sha256)
            store.connection.execute(
                "INSERT INTO TransferResolutionLinks VALUES (?,?,?,?,?,?,?,?,?)",
                (*values, digest([*values, created]), created),
            )
            result = next(link for link in links(store, tuple(by_id.values())) if link.link_id == link_id)
            return result
        except BaseException:
            raise


def withdraw_link(store, link_id, *, expected_version, reason):
    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            _, history = validate_history(store)
            link = next((item for item in history if item.link_id == link_id), None)
            if link is None or link.version != expected_version:
                raise error("resolution_link_changed")
            prior = store.connection.execute(
                "SELECT reason FROM TransferResolutionActions WHERE link_id=?", (link_id,)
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
                store.connection.execute(
                    "INSERT INTO TransferResolutionActions VALUES (?,?,?,?,?,?)",
                    (*values, digest([*values, created]), created),
                )
        except BaseException:
            raise


def withdraw_leg(store, event_id, *, expected_version, reason):
    from parsetrail.core.v2_journal_reads import journal_index

    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            item = require_unmatched(store, event_id)
            if item is None or item.kind != "transfer" or item.version != expected_version:
                raise error("resolution_leg_changed")
            from parsetrail.core.v2_origination import history as origination_history

            if any(
                event.status == "active" and event.mode == "bank_funding" and event.row_id in item.row_ids
                for event in origination_history(store)
            ):
                raise error("loan_setup_withdraw_borrowing_before_receipt")
            prior = store.connection.execute(
                "SELECT reason FROM UnresolvedTransferActions WHERE event_id=?", (event_id,)
            ).fetchone()
            if prior:
                if prior != (reason,):
                    raise error("resolution_leg_changed")
            else:
                basis = store._source_overlap_basis()
                entry = journal_index(store).entries[item.entry_keys[0]]
                store._retire_journal_entry(entry, reason=reason)
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM UnresolvedTransferActions"
                ).fetchone()[0]
                created = now(store)
                values = (number, event_id, expected_version, reason, basis)
                store.connection.execute(
                    "INSERT INTO UnresolvedTransferActions VALUES (?,?,?,?,?,?,?)",
                    (*values, digest([*values, created]), created),
                )
            validate_history(store)
        except BaseException:
            raise
