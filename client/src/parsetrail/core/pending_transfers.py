"""Reviewed transfer intent is an account decision, never a money posting.

An intent may wait indefinitely. Only an explicit, independently confirmed match
consumes evidence and creates journal entries through the existing transfer API.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Literal

from parsetrail.core.cash_source_policy import transfer_review_scope
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.resolution import observation_write_ids, source_reference_sql
from parsetrail.core.settlements import TransferMovement, validate_movement
from parsetrail.core.storage_event_sides import insert_movement, read_movements
from parsetrail.core.storage_ids import digest_bytes, digest_hex, observation_ids


@dataclass(frozen=True)
class PendingTransferReview:
    revision_id: int
    row_id: str
    source_sha256: str
    account_id: str
    movement: TransferMovement
    context_sha256: str
    prior_revision_id: int | None
    action: Literal["pending", "withdrawn"]
    request_basis: str
    reason: str
    version: str
    created_at: str


@dataclass(frozen=True)
class PendingTransferState:
    review: PendingTransferReview
    status: Literal["waiting", "match_available", "stale", "blocked", "consumed", "withdrawn"]
    blockers: tuple[str, ...] = ()
    counterpart_row_ids: tuple[str, ...] = ()

    @property
    def row_id(self):
        return self.review.row_id

    @property
    def revision_id(self):
        return self.review.revision_id

    @property
    def reason(self):
        return self.review.reason

    @property
    def active(self):
        return self.status in {"waiting", "match_available"}


@dataclass(frozen=True)
class PendingTransferSnapshot:
    rows: tuple[PendingTransferState, ...]
    history: tuple[PendingTransferReview, ...]
    basis_sha256: str


@dataclass(frozen=True)
class PendingTransferDraft:
    row_id: str
    movement: TransferMovement
    context_sha256: str
    prior_revision_id: int | None
    action: Literal["pending", "withdrawn"] = "pending"


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def read_history(store, *, row_ids=None):
    """Validate complete revision chains, optionally for an exact selected row set.

    Admission and transfer-wide consumers use the complete default inventory.
    A selected ordinary review needs every version of its selected rows, while
    global overlap and consumption checks retain their separate complete scope.
    """
    from parsetrail.core.profile_store import ProfileFormatError

    query = (
        "SELECT p.revision_id," + source_reference_sql() + ",lower(hex(s.sha256)),a.key,"
        "NULL,p.context_sha256,p.prior_revision_id,p.action,p.request_basis,p.reason,p.record_sha256,p.created_at "
        "FROM PendingTransferReviews p LEFT JOIN SourceFactNodes n ON n.node_id=p.row_id AND n.extraction_id=p.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=p.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN Accounts a ON a.id=p.account_id"
    )
    arguments = ()
    if row_ids is not None:
        if type(row_ids) is not frozenset or any(type(row_id) is not str or not row_id for row_id in row_ids):
            raise _error("pending_transfer_history_scope_invalid")
        if not row_ids:
            return ()
        try:
            identifiers = observation_ids(
                store.connection, tuple(map(decode_source_allocation, row_ids)), current=False
            )
        except ValueError:
            raise _error("pending_transfer_history_scope_invalid") from None
        query += " WHERE p.row_id IN (SELECT value FROM json_each(?))"
        arguments = (json.dumps(sorted(identifiers.values()), separators=(",", ":")),)
    query += " ORDER BY p.revision_id"
    history, latest = [], {}
    source_context = None
    try:
        physical_rows = store.connection.execute(query, arguments).fetchall()
        movements = read_movements(store.connection, "PendingTransferReviews", tuple(row[0] for row in physical_rows))
        for physical in physical_rows:
            movement = movements[physical[0]]
            payload = json.dumps(asdict(movement), sort_keys=True, separators=(",", ":"))
            saved = (
                *physical[:4],
                payload,
                digest_hex(physical[5]),
                *physical[6:10],
                digest_hex(physical[10]),
                physical[11],
            )
            number, row_id, source, account, payload, context, prior, action, basis, reason, version, created = saved
            validate_movement(movement)
            if (
                type(number) is not int
                or number <= 0
                or (row_id, source, account) != (movement.row_id, movement.source_sha256, movement.account_id)
                or action not in {"pending", "withdrawn"}
                or not transfer_review_scope(movement.account_kind, movement.tracking_scope)
                or not movement.date_allowed
                or type(reason) is not str
                or not 0 < len(reason.strip()) <= 500
                or reason != reason.strip()
                or any(
                    type(v) is not str or re.fullmatch(r"[0-9a-f]{64}", v) is None for v in (context, basis, version)
                )
                or prior != (latest[row_id].revision_id if row_id in latest else None)
                or (action == "withdrawn" and (row_id not in latest or latest[row_id].action != "pending"))
                or (
                    action == "withdrawn"
                    and (movement != latest[row_id].movement or context != latest[row_id].context_sha256)
                )
                or version != _digest(["pending-transfer-1", *saved[:10], created])
            ):
                raise ValueError
            date.fromisoformat(movement.posting_date)
            if source_context is None:
                source_context = store._transfer_source_validation_context()
            source_row = source_context["observations"].get(row_id)
            if source_row is None or (source_row[0], source_row[4]) != (source, movement.amount_minor):
                raise ValueError
            # Reuse one bulk relational transaction-claim validation context:
            # exact row amount, source description, date/provenance and admitted
            # account scope. Historical account labels need not equal today's
            # label, and historic assignment decisions are not rewritten.
            store._validate_transfer_movements_source((movement,), _context=source_context, _resolution=True)
            review = PendingTransferReview(
                number, row_id, source, account, movement, context, prior, action, basis, reason, version, created
            )
            latest[row_id] = review
            history.append(review)
    except (ValueError, TypeError, KeyError):
        raise _error("pending_transfer_history_integrity") from None
    except ProfileFormatError as exc:
        if str(exc) in {"transfer_history_integrity", "transfer_side_facts_integrity"}:
            raise _error("pending_transfer_history_integrity") from None
        raise
    return tuple(history)


def _pending_context_inputs(store):
    """Complete row-local digest inputs, shared within one unchanged snapshot."""

    def build():
        accounts = {
            account: (kind, currency, scope)
            for account, kind, currency, scope in store.connection.execute(
                "SELECT key,kind,currency,tracking_scope FROM Accounts"
            )
        }
        allocations, overlaps, corrections = {}, {}, {}
        for row, key, amount in store.connection.execute(
            "SELECT " + source_reference_sql() + ",j.key,a.amount_minor FROM JournalAllocations a "
            "JOIN JournalEntries j ON j.entry_id=a.entry_id JOIN SourceObservations o ON o.row_id=a.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
            "JOIN Sources s ON s.id=x.source_id ORDER BY j.key"
        ):
            allocations.setdefault(row, []).append((key, amount))
        for left, right, revision, decision, retained in store.connection.execute(
            "SELECT "
            + source_reference_sql("ln", "lx", "ls")
            + ","
            + source_reference_sql("rn", "rx", "rs")
            + ",v.revision_id,v.decision,"
            "CASE WHEN v.retained_row_id IS NULL THEN NULL WHEN v.retained_row_id=v.left_row_id THEN "
            + source_reference_sql("ln", "lx", "ls")
            + " ELSE "
            + source_reference_sql("rn", "rx", "rs")
            + " END "
            "FROM SourceOverlapReviews v JOIN SourceFactNodes ln ON ln.node_id=v.left_row_id "
            "JOIN SourceExtractions lx ON lx.id=ln.extraction_id JOIN Sources ls ON ls.id=lx.source_id "
            "JOIN SourceFactNodes rn ON rn.node_id=v.right_row_id JOIN SourceExtractions rx ON rx.id=rn.extraction_id "
            "JOIN Sources rs ON rs.id=rx.source_id ORDER BY v.revision_id"
        ):
            value = revision, decision, retained
            overlaps.setdefault(left, []).append(value)
            if right != left:
                overlaps.setdefault(right, []).append(value)
        for source, correction in store.connection.execute(
            "SELECT lower(hex(s.sha256)),c.correction_id FROM BindingCorrections c JOIN SourceExtractions x ON x.id=c.extraction_id "
            "JOIN Sources s ON s.id=x.source_id ORDER BY c.correction_id"
        ):
            corrections.setdefault(source, []).append((correction,))
        return accounts, allocations, overlaps, corrections

    return store._read_snapshot_cached("pending_transfer_context_inputs", build)


def _context(store, movement, releasing_entry_keys=()):
    """Row-local review facts survive unrelated imports, but never a rebound/repair."""
    row_id = movement.row_id
    accounts, allocations, overlaps, corrections = _pending_context_inputs(store)
    return _digest(
        [
            asdict(movement),
            accounts.get(movement.account_id),
            [r for r in allocations.get(row_id, ()) if r[0] not in releasing_entry_keys],
            overlaps.get(row_id, ()),
            # Corrections are source-scoped: even a later restoration of the original
            # assignment cannot silently revive a prior authored intent.
            corrections.get(movement.source_sha256, ()),
        ]
    )


def _latest(store):
    return {r.row_id: r for r in read_history(store)}


def _all_movements(store, releasing_entry_keys=()):
    from parsetrail.core.preferences import Preferences

    # Date permission governs posting; a no-money designation itself needs none.
    return {
        m.row_id: m
        for m in store._transfer_movements(
            Preferences(allow_assumed_posting_dates=True), releasing_entry_keys, _resolution=True
        )
        if transfer_review_scope(m.account_kind, m.tracking_scope)
    }


def states(store, *, source_sha256=None, include_matches=True, releasing_entry_keys=()):
    latest = _latest(store)
    if not latest:
        return ()
    movements = _all_movements(store, releasing_entry_keys)
    consumed = store._active_consumed()
    for key in releasing_entry_keys:
        for row_id, amount in store.connection.execute(
            "SELECT " + source_reference_sql() + ",a.amount_minor FROM JournalAllocations a "
            "JOIN JournalEntries j ON j.entry_id=a.entry_id JOIN SourceObservations o ON o.row_id=a.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
            "JOIN Sources s ON s.id=x.source_id WHERE j.key=?",
            (key,),
        ):
            consumed[row_id] = consumed.get(row_id, 0) - amount
    result = []
    for review in latest.values():
        if source_sha256 is not None and review.source_sha256 != source_sha256:
            continue
        movement = movements.get(review.row_id)
        if review.action == "withdrawn":
            status, blockers = "withdrawn", ()
        elif consumed.get(review.row_id, 0):
            status, blockers = "consumed", ("pending_transfer_source_consumed",)
        elif movement is None:
            status, blockers = "blocked", ("pending_transfer_source_unavailable_or_overlap",)
        elif _context(store, movement, releasing_entry_keys) != review.context_sha256:
            status, blockers = "stale", ("pending_transfer_context_changed",)
        else:
            status, blockers = "waiting", ()
        result.append(PendingTransferState(review, status, blockers))
    if include_matches:
        from dataclasses import replace

        from parsetrail.core.preferences import Preferences

        active_ids = {s.row_id for s in states(store, include_matches=False) if s.active}
        counterparts = {}
        for pair in store._transfer_candidates(
            preferences=Preferences(allow_assumed_posting_dates=True), max_day_gap=31
        ):
            a, b = pair.outgoing.row_id, pair.incoming.row_id
            if a in active_ids and b in active_ids:
                counterparts.setdefault(a, []).append(b)
                counterparts.setdefault(b, []).append(a)
        result = [
            replace(s, status="match_available", counterpart_row_ids=tuple(counterparts[s.row_id]))
            if s.active and s.row_id in counterparts
            else s
            for s in result
        ]
    return tuple(result)


def draft(store, row_id, *, expected_revision_id, reason, action="pending", _source_context=None):
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise _error("pending_transfer_reason_required")
    latest = _latest(store) if _source_context is None else _source_context.pending_reviews(store)
    prior = latest.get(row_id)
    if expected_revision_id != (prior.revision_id if prior else None):
        raise _error("pending_transfer_changed_since_selection")
    if action == "withdrawn":
        if prior is None or prior.action != "pending":
            raise _error("pending_transfer_not_pending")
        return PendingTransferDraft(row_id, prior.movement, prior.context_sha256, prior.revision_id, action)
    if _source_context is None:
        movement = _all_movements(store).get(row_id)
    else:
        from parsetrail.core.preferences import Preferences

        movement = _source_context.transfer_movements(store, Preferences(allow_assumed_posting_dates=True)).get(row_id)
        if movement is not None and not transfer_review_scope(movement.account_kind, movement.tracking_scope):
            movement = None
    if movement is None:
        raise _error("pending_transfer_source_unavailable_or_overlap")
    return PendingTransferDraft(row_id, movement, _context(store, movement), prior.revision_id if prior else None)


def insert_draft(store, item, *, basis, reason):
    if not store.connection.in_transaction:
        raise _error("pending_transfer_transaction_required")
    row_storage, extraction_storage, accounts = observation_write_ids(
        store, item.row_id, item.movement.source_sha256, (item.movement.account_id,)
    )
    number = store.connection.execute("SELECT coalesce(max(revision_id),0)+1 FROM PendingTransferReviews").fetchone()[0]
    created = store.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
    values = (
        number,
        item.row_id,
        item.movement.source_sha256,
        item.movement.account_id,
        json.dumps(asdict(item.movement), sort_keys=True, separators=(",", ":")),
        item.context_sha256,
        item.prior_revision_id,
        item.action,
        basis,
        reason.strip(),
    )
    version = _digest(["pending-transfer-1", *values, created])
    store.connection.execute(
        "INSERT INTO PendingTransferReviews(revision_id,row_id,extraction_id,account_id,context_sha256,prior_revision_id,action,request_basis,reason,record_sha256,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            number,
            row_storage,
            extraction_storage,
            accounts[item.movement.account_id],
            digest_bytes(item.context_sha256),
            item.prior_revision_id,
            item.action,
            basis,
            reason.strip(),
            digest_bytes(version),
            created,
        ),
    )
    insert_movement(store.connection, "PendingTransferReviews", number, item.movement)
    return number
