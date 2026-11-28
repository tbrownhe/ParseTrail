"""Immutable exact previews for explicitly selected ordinary source movements."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from parsetrail.core.ledger import JournalEntry
from parsetrail.core.v2_command_serialization import command_fields, command_json_default
from parsetrail.core.v2_pending_transfers import PendingTransferDraft
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import CategoryPurpose, ProfileFormatError
from parsetrail.core.v2_review_decisions import ZeroReviewDraft
from parsetrail.core.v2_settlements import TransferMovement
from parsetrail.core.v2_transactions import snapshot_generation


class OrdinaryBatchCancelled(ProfileFormatError):
    """Cancellation leaves no batch journal or allocation committed."""


@dataclass(frozen=True)
class OrdinaryCategorySelection:
    row_id: str
    category_id: str
    purpose: CategoryPurpose
    accounting_date: date | None = None
    pending_transfer_revision_id: int | None = None


@dataclass(frozen=True)
class OrdinaryTransferSelection:
    row_id: str
    expected_revision_id: int | None = None


@dataclass(frozen=True)
class OrdinaryBatchPreview:
    source_sha256: str
    kind: Literal["cash", "card", "register"]
    selections: tuple[OrdinaryCategorySelection | OrdinaryTransferSelection, ...]
    entries: tuple[JournalEntry, ...]
    basis_sha256: str
    profile_sha256: str
    preferences: V2Preferences | None
    reason: str
    preview_sha256: str
    pending_transfers: tuple[PendingTransferDraft, ...] = ()
    pending_transfer_withdrawals: tuple[PendingTransferDraft, ...] = ()
    transfer_entries: tuple[JournalEntry, ...] = ()
    zero_reviews: tuple[ZeroReviewDraft, ...] = ()


@dataclass(frozen=True)
class OrdinaryBatchResult:
    entry_keys: tuple[str, ...]
    already_posted: bool = False
    pending_transfer_revision_ids: tuple[int, ...] = ()
    resolution_event_ids: tuple[str, ...] = ()
    zero_review_revision_ids: tuple[int, ...] = ()


class OrdinarySourceContext:
    """Selected-source indexes owned by one unchanged verification transaction.

    These indexes never cross a write, even a rolled-back savepoint. They hold
    finite transaction claims and current bindings, not printed proof graphs. The
    writer releases the context after preflight and before applying any child.
    """

    def __init__(self, store, *, pending_row_ids=None):
        if pending_row_ids is not None and (
            type(pending_row_ids) is not frozenset
            or any(type(row_id) is not str or not row_id for row_id in pending_row_ids)
        ):
            raise ProfileFormatError("pending_transfer_history_scope_invalid")
        self.store = store
        self.connection = store.connection
        self.epoch = self.connection.total_changes
        self.snapshot_token = snapshot_generation(self.connection)
        self.sources = {}
        self.accounts = None
        self.financial = None
        self.basis = None
        self.movements = {}
        self.latest_pending = None
        self.latest_zeros = None
        self.pending_row_ids = pending_row_ids
        self.consumed = self.inactive = self.saved_transfer_legs = None
        self.active = True
        self.check(store)

    def check(self, store):
        if (
            not self.active
            or store is not self.store
            or store.connection is not self.connection
            or not self.connection.in_transaction
            or self.connection.total_changes != self.epoch
            or self.snapshot_token is None
            or snapshot_generation(self.connection) is not self.snapshot_token
            or any(
                (
                    store._source_interpretation_mutating,
                    store._loan_mutating,
                    store._transfer_mutating,
                    store._origination_mutating,
                    store._account_anchors_mutating,
                )
            )
        ):
            raise ProfileFormatError("ordinary_source_context_changed")

    def source(self, store, source_id):
        self.check(store)
        if source_id not in self.sources:
            self.sources[source_id] = store.transaction_source_context(source_id)
        return self.sources[source_id]

    def ledger_accounts(self, store):
        self.check(store)
        if self.accounts is None:
            self.accounts = store._ledger_accounts()
        return self.accounts

    def financial_account(self, store, account_id):
        self.check(store)
        if self.financial is None:
            self.financial = {
                row[0]: row[1:] for row in self.connection.execute("SELECT key,kind,role,tracking_scope FROM Accounts")
            }
        return self.financial.get(account_id)

    def require_basis(self, store, expected):
        self.check(store)
        if type(expected) is not str or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
            raise ProfileFormatError("source_interpretation_version_required")
        if self.basis is None:
            self.basis = store._source_overlap_basis()
        if expected != self.basis:
            raise ProfileFormatError("source_interpretation_changed_since_selection")

    def pending_reviews(self, store):
        self.check(store)
        if self.latest_pending is None:
            from parsetrail.core.v2_pending_transfers import read_history

            self.latest_pending = {
                review.row_id: review for review in read_history(store, row_ids=self.pending_row_ids)
            }
        return self.latest_pending

    def active_consumed(self, store):
        self.check(store)
        if self.consumed is None:
            self.consumed = store._active_consumed()
        return dict(self.consumed)

    def zero_reviews(self, store):
        self.check(store)
        if self.latest_zeros is None:
            from parsetrail.core.v2_review_decisions import zero_history

            self.latest_zeros = {review.row_id: review for review in zero_history(store)}
        return self.latest_zeros

    def inactive_keys(self, store):
        self.check(store)
        if self.inactive is None:
            self.inactive = store._inactive_journal_keys()
        return self.inactive

    def transfer_legs(self, store):
        self.check(store)
        if self.saved_transfer_legs is None:
            from parsetrail.core.v2_resolution import transfer_legs

            self.saved_transfer_legs = {item.row_ids[0]: item for item in transfer_legs(store)}
        return self.saved_transfer_legs

    def transfer_movements(self, store, preferences):
        self.check(store)
        if preferences not in self.movements:
            self.movements[preferences] = {
                movement.row_id: movement for movement in store._transfer_movements(preferences, _resolution=True)
            }
        return self.movements[preferences]

    def __enter__(self):
        self.check(self.store)
        return self

    def __exit__(self, *_args):
        try:
            if _args[0] is None:
                self.check(self.store)
        finally:
            self.active = False
            self.sources = self.movements = {}
            self.accounts = self.financial = self.basis = self.latest_pending = None
            self.latest_zeros = None
            self.consumed = self.inactive = self.saved_transfer_legs = None
            self.pending_row_ids = None
            self.store = self.connection = self.snapshot_token = None


def preview_digest(preview: OrdinaryBatchPreview) -> str:
    """Bind the confirmation to every exact effect and explicit review choice."""
    fields = command_fields(preview, exclude=("preview_sha256",))
    return hashlib.sha256(
        json.dumps(
            ["ordinary-category-batch-1", fields], sort_keys=True, separators=(",", ":"), default=command_json_default
        ).encode()
    ).hexdigest()


def validate_effect_correspondence(preview: OrdinaryBatchPreview) -> None:
    """Bind every selected action to exactly one effect, including saved retries.

    Recomputed preview hashes are consistency checks, not authority. In
    particular, an existing category entry must never make an unrepresented
    transfer selection appear to have been successfully saved.
    """
    categories = tuple(i for i in preview.selections if type(i) is OrdinaryCategorySelection)
    transfers = tuple(i for i in preview.selections if type(i) is OrdinaryTransferSelection)
    withdrawals = tuple(i for i in categories if i.pending_transfer_revision_id is not None)
    valid = (
        len(preview.entries) + len(preview.zero_reviews) == len(categories)
        and len(preview.pending_transfers) == len(transfers)
        and len(preview.transfer_entries) == len(transfers)
        and len(preview.pending_transfer_withdrawals) == len(withdrawals)
    )
    if valid:
        for drafts, selections, action, revision_field in (
            (preview.pending_transfers, transfers, "pending", "expected_revision_id"),
            (preview.pending_transfer_withdrawals, withdrawals, "withdrawn", "pending_transfer_revision_id"),
        ):
            for item, selected in zip(drafts, selections, strict=True):
                valid = valid and (
                    type(item) is PendingTransferDraft
                    and type(item.movement) is TransferMovement
                    and item.row_id == selected.row_id == item.movement.row_id
                    and item.movement.source_sha256 == preview.source_sha256
                    and item.action == action
                    and item.prior_revision_id == getattr(selected, revision_field)
                )
    if not valid:
        raise ProfileFormatError("ordinary_batch_effect_selection_mismatch")
    zero_ids = {item.row_id for item in preview.zero_reviews}
    if (
        len(zero_ids) != len(preview.zero_reviews)
        or not zero_ids <= {item.row_id for item in categories}
        or any(type(item) is not ZeroReviewDraft for item in preview.zero_reviews)
        or any(
            (item.category_id, item.purpose)
            != next((s.category_id, s.purpose) for s in categories if s.row_id == item.row_id)
            for item in preview.zero_reviews
        )
    ):
        raise ProfileFormatError("ordinary_batch_effect_selection_mismatch")


def check_cancelled(cancelled) -> None:
    if cancelled is not None and cancelled():
        raise OrdinaryBatchCancelled("ordinary_batch_cancelled")
