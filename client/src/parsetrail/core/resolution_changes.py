"""One explicit atomic transfer-group change, including keeping a reviewed choice."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

from parsetrail.core.ordinary_batch import check_cancelled
from parsetrail.core.resolution import (
    ResolutionCandidate,
    ResolutionLink,
    canonical,
    endpoint_ids,
    error,
    insert_link,
    reason_text,
    validate_history,
    withdraw_link,
)
from parsetrail.core.resolution_batch import ResolutionPlan, _movements, _prepare, _validate_plan, pair_key
from parsetrail.core.resolution_decisions import (
    RULE,
    ResolutionDecision,
    append_decision,
    digest,
    read_decisions,
)
from parsetrail.core.settlements import TransferMovement
from parsetrail.core.transactions import authorization_generation, owns_transaction, transaction_scope
from parsetrail.core.transfer_batch import profile_identity


@dataclass(frozen=True)
class ResolutionChangePreview:
    plan: ResolutionPlan
    pairs: tuple[ResolutionCandidate, ...]
    manual_pairs: tuple[tuple[str, str], ...]
    withdraw_links: tuple[ResolutionLink, ...]
    retained_links: tuple[ResolutionLink, ...]
    keep_group_ids: tuple[str, ...]
    pin_link_ids: tuple[str, ...]
    unpin_link_ids: tuple[str, ...]
    added_movements: tuple[TransferMovement, ...]
    waiting_item_ids: tuple[str, ...]
    reason: str
    preview_sha256: str

    @property
    def new_entry_count(self):
        return len(self.added_movements)

    @property
    def link_only_count(self):
        return sum(not any(identifier.startswith("row:") for identifier in pair_key(pair)) for pair in self.pairs)

    @property
    def record_one_count(self):
        return sum(sum(identifier.startswith("row:") for identifier in pair_key(pair)) == 1 for pair in self.pairs)

    @property
    def record_both_count(self):
        return sum(all(identifier.startswith("row:") for identifier in pair_key(pair)) for pair in self.pairs)


@dataclass(frozen=True)
class ResolutionChangeResult:
    links: tuple[ResolutionLink, ...]
    withdrawn_link_ids: tuple[str, ...]
    added_entry_keys: tuple[str, ...]
    decision_revision_ids: tuple[int, ...]
    already_saved: bool = False


def preview_digest(value):
    from parsetrail.core.command_serialization import command_fields

    return digest(["resolution-change-preview-1", command_fields(value, exclude=("preview_sha256",))])


def _identities(values):
    return (
        type(values) is tuple
        and all(type(value) is str and value for value in values)
        and len(set(values)) == len(values)
    )


def affected_groups(preview):
    identifiers = {identifier for pair in preview.pairs for identifier in pair_key(pair)}
    identifiers.update(
        identifier
        for link in (*preview.withdraw_links, *preview.retained_links)
        for identifier in (link.outgoing_id, link.incoming_id)
    )
    return tuple(
        group
        for group in preview.plan.groups
        if set(group.item_ids) & identifiers or group.group_id in preview.keep_group_ids
    )


def _build(
    store, plan, pairs, *, reason, manual_pairs, withdraw_link_ids, keep_group_ids, pin_link_ids, unpin_link_ids
):
    if (
        type(pairs) is not tuple
        or type(manual_pairs) is not tuple
        or len(pairs) > 2000
        or any(
            type(key) is not tuple or len(key) != 2 or any(type(value) is not str for value in key)
            for key in (*pairs, *manual_pairs)
        )
        or len(set(pairs)) != len(pairs)
        or len(set(manual_pairs)) != len(manual_pairs)
        or not set(manual_pairs) <= set(pairs)
        or not all(_identities(values) for values in (withdraw_link_ids, keep_group_ids, pin_link_ids, unpin_link_ids))
        or set(pin_link_ids) & set(unpin_link_ids)
        or not (pairs or withdraw_link_ids or keep_group_ids or pin_link_ids or unpin_link_ids)
    ):
        raise error("resolution_change_selection_invalid")
    if plan.snapshot.candidate_limit_reason is not None and (pairs or withdraw_link_ids):
        raise error("resolution_candidate_preparation_incomplete")
    active = {link.link_id: link for link in plan.snapshot.links if link.status == "active"}
    groups = {group.group_id: group for group in plan.groups}
    available = {pair_key(pair): pair for pair in plan.snapshot.candidates}
    automatic = {key for group in plan.groups for key in group.proposed_keys}
    if (
        not {*withdraw_link_ids, *pin_link_ids, *unpin_link_ids} <= active.keys()
        or not set(keep_group_ids) <= groups.keys()
    ):
        raise error("resolution_change_target_unavailable")
    decisions = {decision.link_id: decision for decision in plan.decisions}
    if any(decisions[link_id].protected for link_id in withdraw_link_ids):
        raise error("resolution_change_unpin_before_replacement")
    if withdraw_link_ids:
        from parsetrail.core.storage_event_sides import read_origination_summaries

        owned = {
            event.event_id
            for event in read_origination_summaries(store.connection)
            if event.status == "active" and event.mode == "bank_funding"
        }
        if any(
            owned.intersection((active[link_id].outgoing_id, active[link_id].incoming_id))
            for link_id in withdraw_link_ids
        ):
            raise error("loan_setup_withdraw_borrowing_before_match")
    if set(withdraw_link_ids) & {*pin_link_ids, *unpin_link_ids}:
        raise error("resolution_change_policy_conflict")
    if any(not groups[group_id].current_link_ids for group_id in keep_group_ids):
        raise error("resolution_change_keep_requires_saved_links")
    keep_links = {link_id for group_id in keep_group_ids for link_id in groups[group_id].current_link_ids}
    if keep_links & set(withdraw_link_ids):
        raise error("resolution_change_keep_withdraw_conflict")
    retained_by_key = {
        (link.outgoing_id, link.incoming_id): link
        for link_id, link in active.items()
        if link_id not in withdraw_link_ids
    }
    occupied = {identifier for key in retained_by_key for identifier in key}
    selected, used = [], set()
    touched = set()
    selected_existing = set()
    for key in pairs:
        pair = available.get(key)
        if pair is None or not pair.posting_allowed:
            raise error("resolution_candidate_unavailable")
        if key not in automatic and key not in manual_pairs and key not in retained_by_key:
            raise error("resolution_candidate_requires_manual_review")
        if set(key) & used:
            raise error("resolution_selection_conflicts")
        used.update(key)
        touched.update(key)
        if key in retained_by_key:
            selected_existing.add(retained_by_key[key].link_id)
            continue
        if set(key) & occupied:
            raise error("resolution_change_explicit_withdrawal_required")
        selected.append(pair)
    for link_id in (*withdraw_link_ids, *pin_link_ids, *unpin_link_ids, *keep_links):
        link = active[link_id]
        touched.update((link.outgoing_id, link.incoming_id))
    affected = tuple(group for group in plan.groups if set(group.item_ids) & touched)
    keep_group_ids = tuple(
        dict.fromkeys(
            (
                *keep_group_ids,
                *(group.group_id for group in affected if selected_existing.intersection(group.current_link_ids)),
            )
        )
    )
    changed_ids = {identifier for pair in selected for identifier in pair_key(pair)}
    changed_ids.update(
        identifier
        for link_id in (*withdraw_link_ids, *pin_link_ids, *unpin_link_ids)
        for identifier in (active[link_id].outgoing_id, active[link_id].incoming_id)
    )
    if any(set(groups[group_id].item_ids) & changed_ids for group_id in keep_group_ids):
        raise error("resolution_change_keep_cannot_modify_group")
    scope = {identifier for group in affected for identifier in group.item_ids}
    retained = tuple(
        link for link_id, link in active.items() if link_id not in withdraw_link_ids and link.outgoing_id in scope
    )
    new_manual = tuple(key for key in manual_pairs if key not in retained_by_key)
    occupied_after = {identifier for link in retained for identifier in (link.outgoing_id, link.incoming_id)} | used
    items = {item.id: item for item in plan.snapshot.items}
    # Existing specialist relationships can intentionally share supporting
    # source rows between their two endpoint representations. Keeping/pinning
    # that already validated relationship grants no new source consumption.
    source_owners = {
        row_id: "retained"
        for link in retained
        for identifier in (link.outgoing_id, link.incoming_id)
        for row_id in items[identifier].row_ids
    }
    for identifier in {identifier for pair in selected for identifier in pair_key(pair)}:
        for row_id in set(items[identifier].row_ids):
            if row_id in source_owners and source_owners[row_id] != identifier:
                raise error("resolution_selection_source_ownership_conflict")
            source_owners[row_id] = identifier
    waiting = tuple(
        item.id
        for item in plan.snapshot.items
        if item.id in scope and item.id not in occupied_after and item.status != "withdrawn"
    )
    result = ResolutionChangePreview(
        plan,
        tuple(selected),
        new_manual,
        tuple(active[link_id] for link_id in withdraw_link_ids),
        retained,
        keep_group_ids,
        pin_link_ids,
        unpin_link_ids,
        _movements(store, plan, selected),
        waiting,
        reason_text(reason),
        "",
    )
    return replace(result, preview_sha256=preview_digest(result))


def preview(
    store,
    plan,
    pairs=(),
    *,
    reason,
    manual_pairs=(),
    withdraw_link_ids=(),
    keep_group_ids=(),
    pin_link_ids=(),
    unpin_link_ids=(),
    cancelled=None,
):
    _validate_plan(plan)
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=False):
        with store._verified_transfer_operation(cancelled), store._verified_source_operation(cancelled):
            current = _prepare(
                store, preferences=plan.preferences, max_day_gap=plan.snapshot.max_day_gap, cancelled=cancelled
            )
            if current != plan:
                raise error("resolution_plan_changed")
            return _build(
                store,
                plan,
                pairs,
                reason=reason,
                manual_pairs=manual_pairs,
                withdraw_link_ids=withdraw_link_ids,
                keep_group_ids=keep_group_ids,
                pin_link_ids=pin_link_ids,
                unpin_link_ids=unpin_link_ids,
            )


def selected_authority(preview):
    """Exact selected authority; retain commitments, never the unselected graph."""
    items = {item.id: item for item in preview.plan.snapshot.items}
    decisions = {decision.link_id: decision for decision in preview.plan.decisions}
    return {
        "format": 1,
        "preview": preview.preview_sha256,
        "plan": preview.plan.plan_sha256,
        "profile": preview.plan.profile_sha256,
        "basis": preview.plan.snapshot.basis_sha256,
        "preferences": digest(preview.plan.preferences),
        "rule": RULE,
        "gap": preview.plan.snapshot.max_day_gap,
        "reason": preview.reason,
        "pairs": [
            (
                pair_key(pair),
                tuple(items[identifier].version for identifier in pair_key(pair)),
                pair.day_gap,
                pair.automatic,
                pair_key(pair) in preview.manual_pairs,
            )
            for pair in preview.pairs
        ],
        "movements": preview.added_movements,
        "withdrawn": [(link.link_id, link.version) for link in preview.withdraw_links],
        "retained": [(link.link_id, link.version) for link in preview.retained_links],
        "controls": [
            *(("keep", group_id, None) for group_id in preview.keep_group_ids),
            *(("pin", link_id, decisions[link_id].version) for link_id in preview.pin_link_ids),
            *(("unpin", link_id, decisions[link_id].version) for link_id in preview.unpin_link_ids),
        ],
        "scopes": sorted(
            (group.group_id, group.evidence_sha256, group.candidate_evidence_sha256)
            for group in affected_groups(preview)
        ),
    }


def saved_reason(preview):
    return f"{preview.reason}\n[Selected authorization {digest(selected_authority(preview))}]\n[Resolution change {preview.preview_sha256}]"


def _prepare_legs(store, preview, reason, *, cancelled=None):
    """One exact consumption/account snapshot for the complete confirmed set."""
    from parsetrail.core.ledger import AccountKind, LedgerAccount, Observation, validate_entry
    from parsetrail.core.loan_payments import CLEARING
    from parsetrail.core.resolution import leg_entry

    if not preview.added_movements:
        return ()
    accounts = dict(store._ledger_accounts())
    accounts.setdefault(CLEARING, LedgerAccount(CLEARING, "Transfer clearing", AccountKind.ASSET, purpose="clearing"))
    consumed, seen, result = dict(store._active_consumed()), set(), []
    for movement in preview.added_movements:
        check_cancelled(cancelled)
        if movement.row_id in seen:
            raise error("resolution_selection_source_ownership_conflict")
        event_id = "review:unresolved:" + digest(
            [canonical(asdict(movement)), preview.plan.snapshot.basis_sha256, reason]
        )
        entry = leg_entry(movement, event_id, reason)
        usage = validate_entry(
            entry,
            accounts,
            {
                movement.row_id: Observation(
                    movement.row_id, movement.account_id, movement.amount_minor, entry.posting_date
                )
            },
            consumed,
        )
        for row_id, amount in usage.items():
            consumed[row_id] = consumed.get(row_id, 0) + amount
        seen.add(movement.row_id)
        result.append((movement, entry, reason, preview.plan.snapshot.basis_sha256))
    return tuple(result)


def post(store, preview, *, cancelled=None):
    from parsetrail.core.resolution_change_receipts import read_receipt, record_receipt, retry_result

    store._require_writable()
    if type(preview) is not ResolutionChangePreview or preview.preview_sha256 != preview_digest(preview):
        raise error("resolution_change_preview_invalid")
    _validate_plan(preview.plan)
    reason_text(preview.reason)
    if profile_identity(store) != preview.plan.profile_sha256:
        raise error("resolution_batch_profile_changed")
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("resolution_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        with store._verified_transfer_operation(cancelled), store._verified_source_operation(cancelled):
            check_cancelled(cancelled)
            authorization = authorization_generation(store.connection) or digest(preview.plan.preferences)
            selected = selected_authority(preview)
            authority_sha256 = digest(selected)
            prior = read_receipt(store, "resolution-change:" + preview.preview_sha256, selected, authorization)
            if prior is not None:
                return retry_result(store, prior, cancelled=cancelled)
            current = _prepare(
                store,
                preferences=preview.plan.preferences,
                max_day_gap=preview.plan.snapshot.max_day_gap,
                cancelled=cancelled,
            )
            if current != preview.plan:
                raise error("resolution_plan_changed")
            rebuilt = _build(
                store,
                current,
                tuple(pair_key(pair) for pair in preview.pairs),
                reason=preview.reason,
                manual_pairs=preview.manual_pairs,
                withdraw_link_ids=tuple(link.link_id for link in preview.withdraw_links),
                keep_group_ids=preview.keep_group_ids,
                pin_link_ids=preview.pin_link_ids,
                unpin_link_ids=preview.unpin_link_ids,
            )
            if rebuilt != preview:
                raise error("resolution_change_effects_changed")
            expected_revision = store.profile_revision()
            request_id = "resolution-change:" + preview.preview_sha256
            reason = saved_reason(preview)
            legs = _prepare_legs(store, preview, reason, cancelled=cancelled)
            for link in preview.withdraw_links:
                check_cancelled(cancelled)
                withdraw_link(
                    store, link.link_id, expected_version=link.version, reason=preview.reason, _saved_reason=reason
                )
            from parsetrail.core.profile_review import _append_transfer_leg_set

            if legs:
                _append_transfer_leg_set(store, legs, cancelled=cancelled)
            resolved = {"row:" + movement.row_id: entry.event_id for movement, entry, _reason, _basis in legs}
            entry_keys = [entry.key for _movement, entry, _reason, _basis in legs]
            items, history = validate_history(store)
            by_id = {item.id: item for item in items}
            endpoints = endpoint_ids(
                store,
                tuple(resolved.get(identifier, identifier) for pair in preview.pairs for identifier in pair_key(pair)),
                create=True,
            )
            added = []
            for pair in preview.pairs:
                check_cancelled(cancelled)
                outgoing, incoming = (resolved.get(identifier, identifier) for identifier in pair_key(pair))
                added.append(
                    insert_link(
                        store,
                        outgoing,
                        incoming,
                        by_id[outgoing].version,
                        by_id[incoming].version,
                        basis=preview.plan.snapshot.basis_sha256,
                        reason=reason,
                        _endpoints=endpoints,
                    )
                )
            items, history = validate_history(store)
            previous = {decision.link_id: decision for decision in read_decisions(store, history)}
            desired = dict(previous)
            for pair, link_id in zip(preview.pairs, added, strict=True):
                origin = "manual" if pair_key(pair) in preview.manual_pairs else "automatic"
                desired[link_id] = ResolutionDecision(link_id, origin, origin != "automatic", None, "", None)
            for link_id in preview.pin_link_ids:
                desired[link_id] = replace(desired[link_id], protected=True)
            for link_id in preview.unpin_link_ids:
                desired[link_id] = replace(desired[link_id], protected=False)
            # Every acknowledgment is captured selected authority, not a hash
            # computed after effects and later trusted on its own.
            input_by_item = {identifier: group for group in preview.plan.groups for identifier in group.item_ids}
            input_by_link = {link_id: group for group in preview.plan.groups for link_id in group.current_link_ids}
            for pair, link_id in zip(preview.pairs, added, strict=True):
                input_by_link[link_id] = input_by_item[pair.outgoing_id]
            policies = []
            for link_id in (*added, *(link.link_id for link in preview.retained_links)):
                check_cancelled(cancelled)
                mode = desired[link_id]
                old = previous[link_id]
                action = (
                    "created"
                    if link_id in added
                    else "pin"
                    if link_id in preview.pin_link_ids
                    else "unpin"
                    if link_id in preview.unpin_link_ids
                    else "keep"
                    if input_by_link[link_id].group_id in preview.keep_group_ids
                    else "reconsider"
                )
                group = input_by_link[link_id]
                policies.append(
                    (
                        append_decision(
                            store,
                            link_id,
                            previous=None if link_id in added else old,
                            origin=mode.origin,
                            protected=mode.protected,
                            action=action,
                            evidence_sha256=group.evidence_sha256
                            if action == "keep"
                            else group.candidate_evidence_sha256,
                            gap=preview.plan.snapshot.max_day_gap,
                            request_id=request_id,
                            reason=preview.reason,
                            authority_sha256=authority_sha256,
                        ),
                        group.group_id,
                    )
                )
            check_cancelled(cancelled)
            result = ResolutionChangeResult(
                tuple(link for link in history if link.link_id in added),
                tuple(link.link_id for link in preview.withdraw_links),
                tuple(entry_keys),
                tuple(decision.revision_id for decision, _group in policies),
            )
            record_receipt(
                store, preview, result, policies, authorization=authorization, expected_revision=expected_revision
            )
            validate_history(store)
            read_decisions(store, history)
            check_cancelled(cancelled)
            return result
