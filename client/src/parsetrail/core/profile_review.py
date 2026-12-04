"""Profile-wide ordinary review, with exact atomic cross-document manifests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace

from parsetrail.core.command_serialization import command_fields, command_json_default, command_payload
from parsetrail.core.ledger import AccountKind, LedgerAccount, LedgerError, Observation, validate_entry
from parsetrail.core.ordinary_batch import (
    OrdinaryBatchPreview,
    OrdinaryBatchResult,
    OrdinarySourceContext,
    check_cancelled,
    preview_digest,
)
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import (
    ProfileFormatError,
)
from parsetrail.core.transactions import owns_transaction, transaction_scope
from parsetrail.core.transfer_batch import profile_identity


@dataclass(frozen=True)
class ProfileReviewItem:
    source_sha256: str
    kind: str
    row: object
    financial_account_id: str | None
    eligible_transfer: bool = False
    owner: object | None = None
    pending_transfer_revision_id: int | None = None
    review_category_ids: tuple[str, ...] = ()
    review_summary: str = ""
    notice_review: object | None = None

    @property
    def row_id(self):
        return self.row.row_id

    @property
    def description(self):
        return self.row.description

    @property
    def amount_minor(self):
        return self.row.amount_minor

    @property
    def financial_account(self):
        return self.row.financial_account

    @property
    def source_date(self):
        return self.row.date if self.kind == "cash" else self.row.source_date

    @property
    def posting_date(self):
        if self.kind == "cash":
            return self.row.date
        return self.row.posting_date if self.kind == "register" else self.row.posting_candidate

    @property
    def status(self):
        return "Reviewed elsewhere" if self.owner is not None else self.row.status

    @property
    def pending(self):
        return (
            self.owner is None
            and self.row.entry_key is None
            and self.row.status != "Reviewed zero amount"
            and self.notice_review is None
        )


@dataclass(frozen=True)
class ProfileReviewSnapshot:
    rows: tuple[ProfileReviewItem, ...]
    categories: tuple
    basis_sha256: str
    profile_sha256: str
    preferences: Preferences
    excluded_row_count: int = 0


@dataclass(frozen=True)
class ProfileReviewGroup:
    source_sha256: str
    kind: str
    selections: tuple


@dataclass(frozen=True)
class ProfileReviewPreview:
    children: tuple[OrdinaryBatchPreview, ...]
    basis_sha256: str
    profile_sha256: str
    preferences: Preferences
    reason: str
    preview_sha256: str
    request_sha256: str = ""

    @property
    def entries(self):
        return tuple(entry for child in self.children for entry in child.entries)

    @property
    def transfer_entries(self):
        return tuple(entry for child in self.children for entry in child.transfer_entries)

    @property
    def zero_reviews(self):
        return tuple(item for child in self.children for item in child.zero_reviews)


def digest(preview):
    value = command_fields(preview, exclude=("preview_sha256",))
    return hashlib.sha256(
        json.dumps(["profile-review-1", value], sort_keys=True, default=command_json_default).encode()
    ).hexdigest()


def _request_digest(groups, basis, profile, preferences, reason):
    return hashlib.sha256(
        json.dumps(
            [
                "profile-review-request-1",
                [command_fields(group) for group in groups],
                basis,
                profile,
                command_fields(preferences),
                reason,
            ],
            sort_keys=True,
            default=command_json_default,
        ).encode()
    ).hexdigest()


def _saved_reason(reason, request):
    if type(reason) is not str or not 0 < len(reason.strip()) <= 410:
        raise ProfileFormatError("profile_review_reason_required")
    return f"{reason.strip()}\n[Review set {request}]"


def snapshot(store, *, preferences, cancelled=None):
    if type(preferences) is not Preferences:
        raise ProfileFormatError("profile_review_preferences_invalid")
    from parsetrail.core.transaction_reads import ordinary_review_rows
    from parsetrail.core.transactions import transaction_scope

    with transaction_scope(store):
        check_cancelled(cancelled)
        rows, excluded = ordinary_review_rows(store, preferences=preferences)
        check_cancelled(cancelled)
        return ProfileReviewSnapshot(
            tuple(ProfileReviewItem(*row) for row in rows),
            store.category_accounts(),
            store._source_overlap_basis(),
            profile_identity(store),
            preferences,
            excluded,
        )


def _validate_groups(store, groups, reason, preferences):
    if type(groups) is not tuple or not groups or type(preferences) is not Preferences:
        raise ProfileFormatError("profile_review_selection_invalid")
    row_ids, source_kinds = [], set()
    for group in groups:
        if type(group) is not ProfileReviewGroup or (group.source_sha256, group.kind) in source_kinds:
            raise ProfileFormatError("profile_review_selection_invalid")
        source_kinds.add((group.source_sha256, group.kind))
        store._ordinary_batch_request(group.source_sha256, group.kind, group.selections, reason, preferences)
        row_ids.extend(item.row_id for item in group.selections)
    if len(row_ids) > 2000 or len(row_ids) != len(set(row_ids)):
        raise ProfileFormatError("profile_review_selection_invalid")


def preview(store, groups, *, reason, expected_basis_sha256, preferences, expected_profile_sha256, cancelled=None):
    _validate_groups(store, groups, reason, preferences)
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
    with transaction_scope(store, write=False):
        try:
            with (
                store._verified_transfer_operation(cancelled),
                store._verified_source_operation(cancelled, retained_sources=frozenset()),
                OrdinarySourceContext(
                    store, pending_row_ids=frozenset(item.row_id for group in groups for item in group.selections)
                ) as source_context,
            ):
                source_context.require_basis(store, expected_basis_sha256)
                profile = profile_identity(store)
                if profile != expected_profile_sha256:
                    raise ProfileFormatError("profile_review_profile_changed")
                request = _request_digest(groups, expected_basis_sha256, profile, preferences, reason.strip())
                saved_reason = _saved_reason(reason, request)
                children = []
                for group in groups:
                    check_cancelled(cancelled)
                    entries = store._ordinary_batch_entries(
                        group.source_sha256,
                        group.kind,
                        group.selections,
                        saved_reason,
                        preferences,
                        cancelled,
                        _source_context=source_context,
                    )
                    pending, withdrawals = store._ordinary_pending_effects(
                        group.source_sha256, group.kind, group.selections, saved_reason, _source_context=source_context
                    )
                    transfers = store._ordinary_transfer_entries(
                        pending,
                        preferences=preferences,
                        reason=saved_reason,
                        basis=expected_basis_sha256,
                        _source_context=source_context,
                    )
                    zeros = store._ordinary_zero_effects(
                        group.source_sha256, group.selections, _source_context=source_context
                    )
                    child = OrdinaryBatchPreview(
                        group.source_sha256,
                        group.kind,
                        group.selections,
                        entries,
                        expected_basis_sha256,
                        profile,
                        preferences,
                        saved_reason,
                        "",
                        pending,
                        withdrawals,
                        transfers,
                        zeros,
                    )
                    children.append(replace(child, preview_sha256=preview_digest(child)))
                result = ProfileReviewPreview(
                    tuple(children), expected_basis_sha256, profile, preferences, reason.strip(), "", request
                )
                return replace(result, preview_sha256=digest(result))
        except LedgerError:
            raise ProfileFormatError("ordinary_batch_refused") from None


def post(store, preview, *, cancelled=None):
    store._require_writable()
    if (
        type(preview) is not ProfileReviewPreview
        or type(preview.children) is not tuple
        or not preview.children
        or any(type(child) is not OrdinaryBatchPreview for child in preview.children)
        or preview.preview_sha256 != digest(preview)
    ):
        raise ProfileFormatError("profile_review_preview_invalid")
    groups = tuple(ProfileReviewGroup(child.source_sha256, child.kind, child.selections) for child in preview.children)
    _validate_groups(store, groups, preview.reason, preview.preferences)
    request = _request_digest(groups, preview.basis_sha256, preview.profile_sha256, preview.preferences, preview.reason)
    if preview.request_sha256 != request:
        raise ProfileFormatError("profile_review_request_changed")
    saved_reason = _saved_reason(preview.reason, request)
    if any(
        (child.basis_sha256, child.profile_sha256, child.preferences, child.reason)
        != (preview.basis_sha256, preview.profile_sha256, preview.preferences, saved_reason)
        for child in preview.children
    ):
        raise ProfileFormatError("profile_review_preview_invalid")
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            from parsetrail.core.transaction_posting import read_request_receipt, record_request_receipt

            receipt_payload = command_payload(preview)
            authorization = hashlib.sha256(
                json.dumps(asdict(preview.preferences), sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            request_id = "profile-review:" + preview.request_sha256
            expected_revision = store.profile_revision()
            prior_receipt = read_request_receipt(
                store.connection, request_id, receipt_payload, authorization_generation=authorization
            )
            with (
                store._verified_transfer_operation(cancelled),
                store._verified_source_operation(cancelled, retained_sources=frozenset()),
            ):
                # Prepare EVERY child before the first write. Subsequent own writes
                # cannot invalidate a sibling's already verified unchanged basis.
                with OrdinarySourceContext(
                    store,
                    pending_row_ids=frozenset(item.row_id for child in preview.children for item in child.selections),
                ) as source_context:
                    prepared = tuple(
                        store._prepare_ordinary_batch(child, cancelled=cancelled, _source_context=source_context)
                        for child in preview.children
                    )
                    legs = _prepare_transfer_leg_set(store, preview.children, prepared, source_context)
                if len({item[0] for item in prepared}) != 1:
                    raise ProfileFormatError("profile_review_partial_retry")
                results = tuple(
                    store._apply_ordinary_batch(child, ready, cancelled=cancelled, _defer_transfer_legs=bool(legs))
                    for child, ready in zip(preview.children, prepared, strict=True)
                )
                if legs:
                    _append_transfer_leg_set(store, legs, cancelled=cancelled)
                check_cancelled(cancelled)
                result = OrdinaryBatchResult(
                    tuple(key for child in results for key in child.entry_keys),
                    all(child.already_posted for child in results),
                    tuple(key for child in results for key in child.pending_transfer_revision_ids),
                    tuple(key for child in results for key in child.resolution_event_ids),
                    tuple(key for child in results for key in child.zero_review_revision_ids),
                )
                effects = asdict(result)
                effects.pop("already_posted")
                effects = json.loads(json.dumps(effects, sort_keys=True))
                if prior_receipt is None:
                    if result.already_posted:
                        raise ProfileFormatError("profile_review_receipt_missing")
                    record_request_receipt(
                        store.connection,
                        request_id=request_id,
                        request_kind="profile_review",
                        payload=receipt_payload,
                        expected_revision=expected_revision,
                        authorization_generation=authorization,
                        result=effects,
                    )
                elif not result.already_posted or prior_receipt != effects:
                    raise ProfileFormatError("profile_review_receipt_effects_changed")
                return result
        except BaseException as exc:
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("ordinary_batch_refused") from None
            raise


def _prepare_transfer_leg_set(store, children, prepared, context):
    """Validate all new transfer allocations before any child can write."""
    from parsetrail.core.loan_payments import CLEARING

    if not any(child.transfer_entries for child in children) or all(ready[0] for ready in prepared):
        return ()
    accounts = dict(context.ledger_accounts(store))
    # The real row is created only during confirmed application. An existing
    # clearing row has already passed _ledger_accounts' exact identity guard.
    accounts.setdefault(CLEARING, LedgerAccount(CLEARING, "Transfer clearing", AccountKind.ASSET, purpose="clearing"))
    consumed = context.active_consumed(store)
    categories = {
        allocation.observation_id
        for child in children
        for entry in child.entries
        for posting in entry.postings
        for allocation in posting.allocations
    }
    legs, seen = [], set()
    for child in children:
        for draft, entry in zip(child.pending_transfers, child.transfer_entries, strict=True):
            movement = draft.movement
            if movement.row_id in seen or movement.row_id in categories:
                raise ProfileFormatError("ordinary_batch_duplicate_source_use")
            validate_entry(
                entry,
                accounts,
                {
                    movement.row_id: Observation(
                        movement.row_id, movement.account_id, movement.amount_minor, entry.posting_date
                    )
                },
                consumed,
            )
            seen.add(movement.row_id)
            consumed[movement.row_id] = movement.amount_minor
            legs.append((movement, entry, child.reason, child.basis_sha256))
    return tuple(legs)


def _append_transfer_leg_set(store, legs, *, cancelled):
    """Append preflighted effects, then independently validate saved history."""
    from parsetrail.core.resolution import _append_prepared_leg
    from parsetrail.core.transaction_posting import (
        expected_journal_insert_changes,
        expected_source_allocation_insert_changes,
    )

    store._ensure_transfer_clearing()
    epoch = store.connection.total_changes
    for movement, entry, reason, basis in legs:
        check_cancelled(cancelled)
        if store.connection.total_changes != epoch:
            raise ProfileFormatError("ordinary_batch_unexpected_write")
        expected = (
            expected_journal_insert_changes(store.connection, entry)
            + expected_source_allocation_insert_changes(store.connection, entry, movement.row_id)
            + 4  # Unresolved header/facts and their mandatory revision triggers.
        )
        _append_prepared_leg(store, movement, entry, reason=reason, basis=basis)
        if store.connection.total_changes != epoch + expected:
            raise ProfileFormatError("ordinary_batch_unexpected_write")
        epoch = store.connection.total_changes
    check_cancelled(cancelled)
    if store.connection.total_changes != epoch:
        raise ProfileFormatError("ordinary_batch_unexpected_write")
    # This is a fresh full mutable-history read after the complete append phase. No preflight
    # consumption/history result is reused across the first write.
    from parsetrail.core.resolution import transfer_legs

    saved = {item.id: item for item in transfer_legs(store)}
    consumed = store._active_consumed()
    for movement, entry, _reason, _basis in legs:
        item = saved.get(entry.event_id)
        if (
            item is None
            or item.status == "withdrawn"
            or item.entry_keys != (entry.key,)
            or item.row_ids != (movement.row_id,)
            or consumed.get(movement.row_id) != movement.amount_minor
        ):
            raise ProfileFormatError("ordinary_batch_transfer_changed")
    check_cancelled(cancelled)
    if store.connection.total_changes != epoch:
        raise ProfileFormatError("ordinary_batch_unexpected_write")
