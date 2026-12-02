"""One explicit confirmation of a fully prepared unresolved-transfer scope.

Plans distinguish existing posted sides from raw manual alternatives. They never
use the retained raw-pair planner to repost an already accounted-for payment.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace

from parsetrail.core.command_serialization import command_fields, command_json_default, command_payload
from parsetrail.core.loan_payments import digest as record_digest
from parsetrail.core.ordinary_batch import check_cancelled
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.core.resolution import (
    ResolutionCandidate,
    ResolutionLink,
    ResolutionSnapshot,
    endpoint_ids,
    insert_leg,
    insert_link,
    links,
    matching_legs,
    reason_text,
    saved_reason_text,
    snapshot,
    validate_history,
)
from parsetrail.core.resolution_decisions import (
    ResolutionDecision,
    ResolutionGroup,
    groups_for_snapshot,
    read_decisions,
)
from parsetrail.core.settlements import TransferMovement
from parsetrail.core.transactions import owns_transaction, transaction_scope
from parsetrail.core.transfer_batch import profile_identity


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=command_json_default).encode()
    ).hexdigest()


def pair_key(pair):
    return pair.outgoing_id, pair.incoming_id


@dataclass(frozen=True)
class ResolutionPlan:
    snapshot: ResolutionSnapshot
    ready_pairs: tuple[ResolutionCandidate, ...]
    conflicts: tuple[ResolutionCandidate, ...]
    missing_item_ids: tuple[str, ...]
    profile_sha256: str
    preferences: Preferences
    plan_sha256: str
    groups: tuple[ResolutionGroup, ...] = ()
    proposed_pairs: tuple[ResolutionCandidate, ...] = ()
    decisions: tuple[ResolutionDecision, ...] = ()
    blocked_item_ids: tuple[str, ...] = ()
    profile_revision: int = 0
    waiting_item_ids: tuple[str, ...] = ()

    @property
    def pair_effects(self):
        return tuple(
            (
                pair_key(pair),
                ("link_existing", "record_one", "record_both")[
                    sum(identifier.startswith("row:") for identifier in pair_key(pair))
                ],
            )
            for pair in self.snapshot.candidates
        )

    @property
    def ready_proposed_pairs(self):
        ready_keys = {key for group in self.groups if group.status == "ready" for key in group.proposed_keys}
        active = {
            identifier
            for link in self.snapshot.links
            if link.status == "active"
            for identifier in (link.outgoing_id, link.incoming_id)
        }
        return tuple(
            pair for pair in self.proposed_pairs if pair_key(pair) in ready_keys and not (set(pair_key(pair)) & active)
        )


@dataclass(frozen=True)
class ResolutionBatchPreview:
    plan: ResolutionPlan
    pairs: tuple[ResolutionCandidate, ...]
    manual_pairs: tuple[tuple[str, str], ...]
    added_movements: tuple[TransferMovement, ...]
    reason: str
    preview_sha256: str

    @property
    def new_entry_count(self):
        return len(self.added_movements)

    @property
    def link_only_count(self):
        return sum(
            not (pair.outgoing_id.startswith("row:") or pair.incoming_id.startswith("row:")) for pair in self.pairs
        )


@dataclass(frozen=True)
class ResolutionBatchResult:
    links: tuple[ResolutionLink, ...]
    added_entry_keys: tuple[str, ...]
    already_saved: bool = False


def _plan_digest(plan):
    values = command_fields(plan, exclude=("plan_sha256",))
    return _digest(["resolution-plan-1", values])


def preview_digest(preview):
    values = command_fields(preview, exclude=("preview_sha256",))
    return _digest(["resolution-set-1", values])


def _prepare(store, *, preferences, max_day_gap, cancelled):
    check_cancelled(cancelled)
    current = snapshot(store, preferences=preferences, max_day_gap=max_day_gap, cancelled=cancelled)
    decisions = read_decisions(store, current.links)
    groups = groups_for_snapshot(store, current, preferences, decisions, cancelled=cancelled)
    active = {
        identity
        for link in current.links
        if link.status == "active"
        for identity in (link.outgoing_id, link.incoming_id)
    }
    degrees = Counter(identity for pair in current.candidates for identity in pair_key(pair))
    ready = tuple(
        pair
        for pair in current.candidates
        if pair.automatic
        and pair.posting_allowed
        and degrees[pair.outgoing_id] == degrees[pair.incoming_id] == 1
        and not (set(pair_key(pair)) & active)
    )
    ready_keys = {pair_key(pair) for pair in ready}
    conflicts = tuple(pair for pair in current.candidates if pair_key(pair) not in ready_keys)
    missing = (
        tuple(item.id for item in current.items if item.status in {"unmatched", "unposted"} and not degrees[item.id])
        if current.candidate_limit_reason is None
        else ()
    )
    proposals = {key for group in groups for key in group.proposed_keys}
    saved_keys = {(link.outgoing_id, link.incoming_id) for link in current.links if link.status == "active"}
    proposed = tuple(pair for pair in current.candidates if pair_key(pair) in proposals - saved_keys)
    proposed_ids = {identifier for key in proposals for identifier in key}
    waiting_ids = tuple(
        item.id
        for item in current.items
        if item.status in {"unmatched", "unposted"} and item.id not in active | proposed_ids
    )
    result = ResolutionPlan(
        current,
        ready,
        conflicts,
        missing,
        profile_identity(store),
        preferences,
        "",
        groups,
        proposed,
        decisions,
        tuple(item.id for item in current.items if item.status in {"stale", "blocked"}),
        store.profile_revision(),
        waiting_ids,
    )
    check_cancelled(cancelled)
    return replace(result, plan_sha256=_plan_digest(result))


def prepare(store, *, preferences, max_day_gap=7, cancelled=None):
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=False):
        with store._verified_transfer_operation(cancelled), store._verified_source_operation(cancelled):
            return _prepare(store, preferences=preferences, max_day_gap=max_day_gap, cancelled=cancelled)


def _validate_plan(plan):
    if (
        type(plan) is not ResolutionPlan
        or type(plan.snapshot) is not ResolutionSnapshot
        or type(plan.preferences) is not Preferences
        or plan.plan_sha256 != _plan_digest(plan)
    ):
        raise ProfileFormatError("resolution_plan_invalid")


def _selection(plan, keys, manual_keys):
    if plan.snapshot.candidate_limit_reason is not None:
        raise ProfileFormatError("resolution_candidate_preparation_incomplete")
    if (
        type(keys) is not tuple
        or not 1 <= len(keys) <= 2000
        or type(manual_keys) is not tuple
        or any(
            type(key) is not tuple or len(key) != 2 or any(type(value) is not str for value in key)
            for key in (*keys, *manual_keys)
        )
        or len(set(keys)) != len(keys)
        or len(set(manual_keys)) != len(manual_keys)
        or not set(manual_keys) <= set(keys)
    ):
        raise ProfileFormatError("resolution_selection_invalid")
    available = {pair_key(pair): pair for pair in plan.snapshot.candidates}
    ready = {pair_key(pair) for pair in plan.ready_pairs}
    selected, used = [], set()
    for key in keys:
        pair = available.get(key)
        if pair is None or not pair.posting_allowed or (key not in ready and key not in manual_keys):
            raise ProfileFormatError("resolution_candidate_requires_manual_review")
        if any(identity in used for identity in key):
            raise ProfileFormatError("resolution_selection_conflicts")
        used.update(key)
        selected.append(pair)
    return tuple(selected)


def _movements(store, plan, pairs):
    ids = {identity[4:] for pair in pairs for identity in pair_key(pair) if identity.startswith("row:")}
    if not ids:
        return ()
    movements = {
        movement.row_id: movement for movement in store._transfer_movements(plan.preferences, _resolution=True)
    }
    if not ids <= movements.keys():
        raise ProfileFormatError("resolution_source_unavailable")
    return tuple(movements[row_id] for row_id in sorted(ids))


def preview(store, plan, pairs, *, reason, manual_pairs=(), cancelled=None):
    _validate_plan(plan)
    reason = reason_text(reason)
    if len(reason) > 500:
        raise ProfileFormatError("resolution_batch_reason_too_long")
    selected = _selection(plan, pairs, manual_pairs)
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=False):
        with store._verified_transfer_operation(cancelled), store._verified_source_operation(cancelled):
            current = _prepare(
                store, preferences=plan.preferences, max_day_gap=plan.snapshot.max_day_gap, cancelled=cancelled
            )
            if current != plan:
                raise ProfileFormatError("resolution_plan_changed")
            result = ResolutionBatchPreview(plan, selected, manual_pairs, _movements(store, plan, selected), reason, "")
            return replace(result, preview_sha256=preview_digest(result))


def _saved_reason(preview, *, receipt_format=2):
    from parsetrail.core.compact_receipts import resolution_reason

    if receipt_format == 1:
        return reason_text(f"{preview.reason}\n[Resolution set {preview.preview_sha256}]")
    return saved_reason_text(resolution_reason(command_payload(preview)))


def _retry(store, preview, reason, items, history):
    by_id = {item.id: item for item in items}
    saved = []
    resolved_ids = {}
    matches = matching_legs(
        store,
        tuple(movement.row_id for movement in preview.added_movements),
        basis=preview.plan.snapshot.basis_sha256,
        reason=reason,
    )
    for movement in preview.added_movements:
        found = matches.get(movement.row_id, ())
        if len(found) == 1:
            resolved_ids["row:" + movement.row_id] = found[0]
    bases = dict(
        store.connection.execute(
            "SELECT key,request_basis FROM TransferResolutionLinks WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple(link.link_id for link in history)),),
        )
    )
    for pair in preview.pairs:
        outgoing, incoming = (resolved_ids.get(identity, identity) for identity in pair_key(pair))
        candidates = [
            link
            for link in history
            if (link.outgoing_id, link.incoming_id, link.reason) == (outgoing, incoming, reason)
        ]
        if len(candidates) != 1:
            return None
        link = candidates[0]
        if link.status != "active" or by_id[outgoing].status == "withdrawn" or by_id[incoming].status == "withdrawn":
            raise ProfileFormatError("resolution_batch_retired")
        original = {item.id: item for item in preview.plan.snapshot.items}
        for requested, actual in zip(pair_key(pair), (outgoing, incoming), strict=True):
            if not requested.startswith("row:") and original[requested].version != by_id[actual].version:
                raise ProfileFormatError("resolution_batch_changed")
        basis = bases.get(link.link_id)
        if basis != preview.plan.snapshot.basis_sha256:
            raise ProfileFormatError("resolution_batch_changed")
        saved.append(link)
    return tuple(saved)


def post(store, preview, *, cancelled=None):
    store._require_writable()
    if type(preview) is not ResolutionBatchPreview or preview.preview_sha256 != preview_digest(preview):
        raise ProfileFormatError("resolution_batch_preview_invalid")
    _validate_plan(preview.plan)
    selected = _selection(preview.plan, tuple(pair_key(pair) for pair in preview.pairs), preview.manual_pairs)
    if selected != preview.pairs:
        raise ProfileFormatError("resolution_batch_preview_invalid")
    reason_text(preview.reason)
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            with store._verified_transfer_operation(cancelled), store._verified_source_operation(cancelled):
                if profile_identity(store) != preview.plan.profile_sha256:
                    raise ProfileFormatError("resolution_batch_profile_changed")
                check_cancelled(cancelled)
                from parsetrail.core.transaction_posting import read_request_receipt, record_request_receipt
                from parsetrail.core.transactions import authorization_generation

                receipt_payload = command_payload(preview)
                authorization = authorization_generation(store.connection) or _digest(asdict(preview.plan.preferences))
                request_id = "resolution-review:" + preview.preview_sha256
                expected_revision = store.profile_revision()
                prior_receipt = read_request_receipt(
                    store.connection,
                    request_id,
                    receipt_payload,
                    authorization_generation=authorization,
                )
                historical = (
                    prior_receipt is not None
                    and store.connection.execute(
                        "SELECT 1 FROM PostingRequestReceipts WHERE request_id=?", (request_id,)
                    ).fetchone()
                    is not None
                )
                reason = _saved_reason(preview, receipt_format=1 if historical else 2)
                items, history = validate_history(store)
                retried = _retry(store, preview, reason, items, history)
                if retried is not None:
                    # Saved links and source journals have been fully validated.
                    # No later withdrawal may recreate a retired set via retry.
                    from parsetrail.core.resolution import canonical

                    keys = tuple(
                        "review:unresolved:"
                        + record_digest(
                            [
                                canonical(asdict(movement)),
                                preview.plan.snapshot.basis_sha256,
                                reason,
                            ]
                        )
                        + ":leg"
                        for movement in preview.added_movements
                    )
                    effects = {"entry_keys": list(keys), "resolution_link_ids": [link.link_id for link in retried]}
                    if prior_receipt != effects:
                        raise ProfileFormatError("resolution_batch_receipt_missing_or_changed")
                    check_cancelled(cancelled)
                    return ResolutionBatchResult(retried, keys, True)
                if prior_receipt is not None:
                    raise ProfileFormatError("resolution_batch_receipt_effects_changed")
                current = _prepare(
                    store,
                    preferences=preview.plan.preferences,
                    max_day_gap=preview.plan.snapshot.max_day_gap,
                    cancelled=cancelled,
                )
                if current != preview.plan:
                    raise ProfileFormatError("resolution_plan_changed")
                movements = _movements(store, preview.plan, selected)
                if movements != preview.added_movements:
                    raise ProfileFormatError("resolution_batch_effects_changed")
                # All current competitors, selections and exact new effects are now
                # verified under this lock, before the first new journal or link.
                resolved_ids, added_keys = {}, []
                for movement in movements:
                    check_cancelled(cancelled)
                    event = insert_leg(store, movement, reason=reason, basis=preview.plan.snapshot.basis_sha256)
                    resolved_ids["row:" + movement.row_id] = event
                    added_keys.append(event + ":leg")
                by_id = {item.id: item for item in validate_history(store)[0]}
                endpoints = endpoint_ids(
                    store,
                    tuple(resolved_ids.get(identity, identity) for pair in selected for identity in pair_key(pair)),
                    create=True,
                )
                new_ids = []
                for pair in selected:
                    check_cancelled(cancelled)
                    out_id, in_id = (resolved_ids.get(identity, identity) for identity in pair_key(pair))
                    outgoing, incoming = by_id[out_id], by_id[in_id]
                    basis = preview.plan.snapshot.basis_sha256
                    link_id = insert_link(
                        store,
                        out_id,
                        in_id,
                        outgoing.version,
                        incoming.version,
                        basis=basis,
                        reason=reason,
                        _endpoints=endpoints,
                    )
                    new_ids.append(link_id)
                saved_links = {link.link_id: link for link in links(store, tuple(by_id.values()))}
                check_cancelled(cancelled)
                result = ResolutionBatchResult(tuple(saved_links[identity] for identity in new_ids), tuple(added_keys))
                record_request_receipt(
                    store.connection,
                    request_id=request_id,
                    request_kind="resolution_review",
                    payload=receipt_payload,
                    expected_revision=expected_revision,
                    authorization_generation=authorization,
                    result={"entry_keys": list(added_keys), "resolution_link_ids": new_ids},
                )
                return result
        except BaseException:
            raise
