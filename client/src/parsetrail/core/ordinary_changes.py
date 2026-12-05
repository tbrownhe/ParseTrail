"""Explicit, exact-set ordinary review and correction commands.

The immutable public values are shared by statement and profile review. All
financial policy and transaction ownership live here, outside presentation code.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date
from typing import ClassVar, Literal

from parsetrail.core.cash_source_policy import transfer_review_scope
from parsetrail.core.command_serialization import command_fields, command_json_default, command_payload
from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
from parsetrail.core.ledger import Allocation, JournalEntry, LedgerError, Observation, Posting, validate_entry
from parsetrail.core.ordinary_batch import OrdinarySourceContext, check_cancelled
from parsetrail.core.ordinary_change_receipts import selected_observation_ids
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_review import ProfileReviewItem
from parsetrail.core.profile_store import CategoryPurpose, ProfileFormatError
from parsetrail.core.storage_ids import digest_bytes, entity_ids
from parsetrail.core.transactions import invalidate_snapshot, transaction_scope
from parsetrail.core.transfer_batch import profile_identity


@dataclass(frozen=True)
class NewAssetValuation:
    value_date: date
    amount_minor: int
    annual_rate_basis_points: int | None = None
    reason: str = ""


@dataclass(frozen=True)
class OrdinaryChangeSelection:
    row_id: str
    action: Literal["classify", "needs_review"]
    purpose: CategoryPurpose | Literal["transfer"] | None = None
    category_id: str | None = None
    expected_entry_key: str | None = None
    accounting_date: date | None = None
    asset_account_id: str | None = None
    new_asset_name: str | None = None
    return_acquisition_id: str | None = None
    new_asset_valuation: NewAssetValuation | None = None
    __command_optional_defaults__: ClassVar = (
        ("asset_account_id", None),
        ("new_asset_name", None),
        ("return_acquisition_id", None),
        ("new_asset_valuation", None),
    )


@dataclass(frozen=True)
class OrdinaryChangeCapability:
    row_id: str
    state: Literal["pending", "reviewed", "pending_transfer", "reviewed_zero", "blocked"]
    purpose: str | None
    category_id: str | None
    entry_key: str | None
    accounting_date: date | None
    can_classify: bool
    can_return_to_review: bool
    reason: str = ""
    owning_workflow: str | None = None
    allowed_purposes: tuple = ()
    asset_account_id: str | None = None
    return_acquisition_id: str | None = None


@dataclass(frozen=True)
class OrdinaryChangeSnapshot:
    rows: tuple[ProfileReviewItem, ...]
    categories: tuple
    capabilities: tuple[OrdinaryChangeCapability, ...]
    basis_sha256: str
    profile_sha256: str
    preferences: Preferences
    excluded_row_count: int = 0
    assets: tuple = ()
    acquisitions: tuple = ()


@dataclass(frozen=True)
class OrdinaryChangeEffect:
    selection: OrdinaryChangeSelection
    source_sha256: str
    kind: str
    before_purpose: str | None
    before_category_id: str | None
    before_entry_key: str | None
    accounting_date: date | None
    after_purpose: str | None
    after_category_id: str | None
    entries: tuple[JournalEntry, ...]
    transfer_date: date | None = None
    transfer_date_provenance: str | None = None
    before_asset_account_id: str | None = None
    after_asset_account_id: str | None = None
    acquisition_id: str | None = None
    budget_effect_minor: int = 0
    asset_name: str | None = None
    __command_optional_defaults__: ClassVar = (
        ("before_asset_account_id", None),
        ("after_asset_account_id", None),
        ("acquisition_id", None),
        ("budget_effect_minor", 0),
        ("asset_name", None),
    )


@dataclass(frozen=True)
class OrdinaryChangePreview:
    effects: tuple[OrdinaryChangeEffect, ...]
    basis_sha256: str
    profile_sha256: str
    preferences: Preferences
    reason: str
    request_sha256: str
    preview_sha256: str

    @property
    def selections(self):
        return tuple(effect.selection for effect in self.effects)

    @property
    def entries(self):
        return tuple(entry for effect in self.effects for entry in effect.entries)

    @property
    def new_entry_count(self):
        return sum(entry.origin != "reversal" for entry in self.entries)

    @property
    def reversal_count(self):
        return sum(entry.origin == "reversal" for entry in self.entries)


@dataclass(frozen=True)
class OrdinaryChangeResult:
    row_ids: tuple[str, ...]
    entry_keys: tuple[str, ...]
    pending_transfer_revision_ids: tuple[int, ...] = ()
    zero_review_revision_ids: tuple[int, ...] = ()
    source_interpretation_action_ids: tuple[int, ...] = ()
    already_saved: bool = False
    asset_value_revision_ids: tuple[int, ...] = ()
    __command_optional_defaults__: ClassVar = (("asset_value_revision_ids", ()),)


@dataclass(frozen=True)
class SourceOrdinaryChangeFrame:
    source_review: object
    changes: OrdinaryChangeSnapshot


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=command_json_default).encode()
    ).hexdigest()


def request_digest(selections, basis, profile, preferences, reason):
    return _hash(["ordinary-change-request-1", selections, basis, profile, preferences, reason])


def preview_digest(preview):
    return _hash(["ordinary-change-preview-1", command_fields(preview, exclude=("preview_sha256",))])


def _validate_request(selections, reason, preferences):
    from parsetrail.core.profile_store import CATEGORY_PURPOSE_KINDS

    if (
        type(selections) is not tuple
        or not 0 < len(selections) <= 2000
        or any(type(item) is not OrdinaryChangeSelection for item in selections)
        or any(type(item.row_id) is not str or not item.row_id for item in selections)
        or len({item.row_id for item in selections}) != len(selections)
    ):
        raise ProfileFormatError("ordinary_change_selection_invalid")
    if type(preferences) is not Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
        raise ProfileFormatError("ordinary_change_preferences_invalid")
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise ProfileFormatError("ordinary_change_reason_required")
    for item in selections:
        if item.new_asset_valuation is not None:
            from parsetrail.core.origination import _value_request_values

            proposal = item.new_asset_valuation
            if (
                type(proposal) is not NewAssetValuation
                or item.action != "classify"
                or item.purpose != "asset_purchase"
                or item.new_asset_name is None
                or item.asset_account_id is None
            ):
                raise ProfileFormatError("ordinary_change_selection_invalid")
            _value_request_values(
                proposal.value_date, proposal.amount_minor, proposal.annual_rate_basis_points, proposal.reason
            )
        if (
            type(item.action) is not str
            or item.action not in {"classify", "needs_review"}
            or item.purpose is not None
            and type(item.purpose) is not str
            or item.purpose
            not in (*CATEGORY_PURPOSE_KINDS, "transfer", "asset_purchase", "asset_purchase_return", None)
            or item.accounting_date is not None
            and type(item.accounting_date) is not date
            or item.expected_entry_key is not None
            and (type(item.expected_entry_key) is not str or not item.expected_entry_key)
            or item.action == "needs_review"
            and (
                item.purpose is not None
                or item.category_id is not None
                or item.asset_account_id is not None
                or item.new_asset_name is not None
                or item.return_acquisition_id is not None
            )
            or item.action == "classify"
            and (
                item.purpose in {"transfer", "asset_purchase", "asset_purchase_return"}
                and item.category_id is not None
                or item.purpose not in {"transfer", "asset_purchase", "asset_purchase_return", None}
                and (type(item.category_id) is not str or not item.category_id)
            )
            or any(
                value is not None and (type(value) is not str or not value)
                for value in (item.asset_account_id, item.new_asset_name, item.return_acquisition_id)
            )
            or item.purpose not in {"asset_purchase", "asset_purchase_return", None}
            and any(
                value is not None for value in (item.asset_account_id, item.new_asset_name, item.return_acquisition_id)
            )
            or item.purpose == "asset_purchase"
            and (item.asset_account_id is None or item.return_acquisition_id is not None)
            or item.purpose == "asset_purchase_return"
            and (item.return_acquisition_id is None or item.new_asset_name is not None)
            or item.new_asset_name is not None
            and item.asset_account_id is None
        ):
            raise ProfileFormatError("ordinary_change_selection_invalid")
    return reason.strip()


def _ordinary_cache(store, context, rows):
    """Prime the existing exact validator in a fixed number of SQL reads."""
    from parsetrail.core.journal_reads import selected_journal_entries

    keys = tuple(item.row.entry_key for item in rows if item.row.entry_key)
    selected_journal_entries(store, keys)
    allocations = {}
    for key, row, amount in store.connection.execute(
        "SELECT j.key,"
        + REFERENCE_SQL
        + ",a.amount_minor FROM JournalAllocations a JOIN JournalEntries j ON j.entry_id=a.entry_id "
        "JOIN SourceObservations o ON o.row_id=a.row_id"
        + OBSERVATION_JOINS
        + "WHERE j.key IN (SELECT value FROM json_each(?))",
        (json.dumps(keys),),
    ):
        allocations.setdefault(key, []).append((row, amount))
    from parsetrail.core.asset_acquisitions import records

    return {
        "acquisitions": {value.entry_key: value for value in records(store)},
        "allocations": allocations,
        "observation_sources": {item.row_id: item.source_sha256 for item in rows},
        "fact_contexts": {
            source: context.source(store, source) for source in dict.fromkeys(item.source_sha256 for item in rows)
        },
        "accounts": context.ledger_accounts(store),
        "roles": dict(store.connection.execute("SELECT key,role FROM Accounts")),
        "tracking_scopes": dict(store.connection.execute("SELECT key,tracking_scope FROM Accounts")),
        "consumed": context.active_consumed(store),
        "inactive": context.inactive_keys(store),
    }


def _capability(store, item, context, cache):
    """Re-establish target purposes from source policy, including saved rows."""
    from parsetrail.core.profile_store import CATEGORY_PURPOSE_KINDS, _category_purposes
    from parsetrail.core.review_decisions import zero_source

    row = item.row
    values = (item.row_id, "blocked", row.purpose, row.category_id, row.entry_key, None, False, False)
    if item.owner is not None:
        return OrdinaryChangeCapability(*values, item.owner.label, item.owner.owner_kind), None
    state = (
        "reviewed"
        if row.entry_key
        else "reviewed_zero"
        if row.status == "Reviewed zero amount"
        else ("pending_transfer" if item.pending_transfer_revision_id else "pending")
    )
    original = None
    try:
        if row.amount_minor == 0:
            zero_source(store, item.row_id, _source_context=context)
            allowed = tuple(CATEGORY_PURPOSE_KINDS)
        else:
            if item.kind == "cash":
                store._cash_category_source(item.row_id, _source_context=context)
            else:
                store._card_purchase_source(item.row_id, _register=item.kind == "register", _source_context=context)
            allowed = _category_purposes(row.amount_minor)
        if row.entry_key:
            original, actual_row = store._ordinary_category_entry(row.entry_key, active=False, _cache=cache)
            if (
                actual_row != item.row_id
                or row.entry_key in cache["inactive"]
                or cache["consumed"].get(item.row_id) != row.amount_minor
                or original.postings[0].account_id != item.financial_account_id
            ):
                raise ProfileFormatError("source_interpretation_not_active")
        elif row.amount_minor and cache["consumed"].get(item.row_id, 0):
            raise ProfileFormatError("source_interpretation_unsupported")
        # Transfers retain exact source scope; HSA cash activity does not need
        # to establish the whole HSA balance. Never manufacture zero movements.
        metadata = context.financial_account(store, item.financial_account_id)
        if row.amount_minor and metadata is not None:
            if transfer_review_scope(metadata[0], metadata[2]):
                allowed += ("transfer",)
            if metadata[2] == "account_total":
                allowed += ("asset_purchase",) if row.amount_minor < 0 else ("asset_purchase_return",)
        acquisition = cache["acquisitions"].get(row.entry_key)
        return OrdinaryChangeCapability(
            item.row_id,
            state,
            "transfer" if state == "pending_transfer" else row.purpose,
            row.category_id,
            row.entry_key,
            original.posting_date if original else None,
            True,
            state in {"reviewed", "reviewed_zero", "pending_transfer"},
            allowed_purposes=allowed,
            asset_account_id=acquisition.asset_account_id if acquisition else None,
            return_acquisition_id=acquisition.return_acquisition_id if acquisition else None,
        ), original
    except ProfileFormatError as exc:
        from parsetrail.core.loan_activity import MOHELA_PARSERS

        header = cache["fact_contexts"][item.source_sha256][0]
        workflow = "loan_activity" if header.parser_id in MOHELA_PARSERS else "source_review"
        return OrdinaryChangeCapability(*values, str(exc), workflow), None


def _read_state(store, *, preferences, source_sha256=None, selected_ids=None, cancelled=None, context):
    from parsetrail.core.transaction_reads import ordinary_review_rows

    raw, excluded = ordinary_review_rows(
        store, preferences=preferences, source_sha256=source_sha256, row_ids=selected_ids
    )
    rows = tuple(ProfileReviewItem(*item) for item in raw)
    cache = _ordinary_cache(store, context, rows)
    capabilities, originals = [], {}
    blocks = store.source_overlap_posting_blocks(tuple(item.row_id for item in rows))
    for item in rows:
        check_cancelled(cancelled)
        capability, original = _capability(store, item, context, cache)
        if item.row_id in blocks and capability.can_classify:
            capability = replace(
                capability,
                state="blocked",
                can_classify=False,
                can_return_to_review=False,
                reason=blocks[item.row_id],
                owning_workflow="source_overlap",
            )
        capabilities.append(capability)
        if original:
            originals[item.row_id] = original
    return rows, tuple(capabilities), originals, excluded


def snapshot(store, *, preferences, source_sha256=None, cancelled=None):
    from parsetrail.core.ordinary_change_sources import SelectedOrdinarySourceContext

    if type(preferences) is not Preferences:
        raise ProfileFormatError("ordinary_change_preferences_invalid")
    if source_sha256 is not None and (
        type(source_sha256) is not str
        or len(source_sha256) != 64
        or any(character not in "0123456789abcdef" for character in source_sha256)
    ):
        raise ProfileFormatError("ordinary_change_source_invalid")
    with transaction_scope(store):
        with store._verified_source_operation(cancelled, retained_sources=frozenset()):
            check_cancelled(cancelled)
            selected_ids = None
            if source_sha256 is not None:
                if (
                    store.connection.execute(
                        "SELECT 1 FROM Sources s JOIN CurrentExtractions h ON h.source_id=s.id JOIN SourceFacts f ON f.extraction_id=h.extraction_id WHERE s.sha256=?",
                        (digest_bytes(source_sha256),),
                    ).fetchone()
                    is None
                ):
                    raise ProfileFormatError("source_missing")
                selected_ids = frozenset(
                    row[0]
                    for row in store.connection.execute(
                        "SELECT "
                        + REFERENCE_SQL
                        + " FROM SourceObservations o"
                        + OBSERVATION_JOINS
                        + "WHERE s.sha256=?",
                        (digest_bytes(source_sha256),),
                    )
                )
            source_context = (
                OrdinarySourceContext(store)
                if selected_ids is None
                else SelectedOrdinarySourceContext(store, selected_ids)
            )
            with source_context as context:
                rows, capabilities, _originals, excluded = _read_state(
                    store,
                    preferences=preferences,
                    source_sha256=source_sha256,
                    selected_ids=selected_ids,
                    cancelled=cancelled,
                    context=context,
                )
                from parsetrail.core.asset_acquisitions import snapshot as acquisition_snapshot

                acquisition = acquisition_snapshot(store)
                return OrdinaryChangeSnapshot(
                    rows,
                    store.category_accounts(),
                    capabilities,
                    store._source_overlap_basis(),
                    profile_identity(store),
                    preferences,
                    excluded,
                    acquisition.assets,
                    acquisition.acquisitions,
                )


@dataclass(frozen=True)
class _PreparedEffect:
    effect: OrdinaryChangeEffect
    original: JournalEntry | None = None
    correction: bool = False
    action_id: int | None = None
    pending: object | None = None
    zero: object | None = None


def _inverse(original, *, correction, reason):
    return JournalEntry(
        ("reversal:" if correction else "retirement:") + hashlib.sha256(original.key.encode()).hexdigest(),
        original.event_id,
        original.posting_date,
        ("Reversal: " if correction else "Retirement: ") + original.description,
        tuple(Posting(posting.account_id, -posting.amount_minor) for posting in original.postings),
        "reversal",
        True,
        reason,
    )


def _prepare(store, selections, *, reason, basis, profile, preferences, cancelled):
    """Complete all qualifications without DML; returned values own no caches."""
    from parsetrail.core.asset_acquisitions import PURPOSES as ASSET_PURPOSES
    from parsetrail.core.asset_acquisitions import acquisition_key, records
    from parsetrail.core.builtin_categories import builtin_category
    from parsetrail.core.ledger import AccountKind, LedgerAccount
    from parsetrail.core.ordinary_change_sources import SelectedOrdinarySourceContext
    from parsetrail.core.pending_transfers import PendingTransferDraft, _context, draft
    from parsetrail.core.profile_store import (
        CATEGORY_PURPOSE_KINDS,
        FinancialAccount,
        permitted_posting_date,
        register_posting_date,
    )
    from parsetrail.core.review_decisions import zero_draft

    selected_ids = frozenset(item.row_id for item in selections)
    store._validate_current_financial_state()
    with SelectedOrdinarySourceContext(store, selected_ids) as context:
        context.require_basis(store, basis)
        if profile_identity(store) != profile:
            raise ProfileFormatError("ordinary_change_profile_changed")
        rows, capabilities, originals, _excluded = _read_state(
            store, preferences=preferences, selected_ids=selected_ids, cancelled=cancelled, context=context
        )
        items = {item.row_id: item for item in rows}
        from parsetrail.core.asset_dispositions import require_account_change, require_entry_change

        for original in originals.values():
            require_entry_change(store, original.key)
            require_account_change(
                store, tuple(part.account_id for part in original.postings), day=original.posting_date
            )
        for selection in selections:
            if selection.asset_account_id is not None:
                require_account_change(store, (selection.asset_account_id,))
        caps = {capability.row_id: capability for capability in capabilities}
        if reason.casefold() == "initial review" and any(capability.state != "pending" for capability in capabilities):
            raise ProfileFormatError("ordinary_change_new_reason_required")
        # Full-set scope/capability/current-head preflight precedes construction.
        for selection in selections:
            capability = caps.get(selection.row_id)
            if capability is None:
                raise ProfileFormatError("ordinary_change_row_outside_scope:" + selection.row_id)
            if not (capability.can_classify if selection.action == "classify" else capability.can_return_to_review):
                raise ProfileFormatError(
                    "ordinary_change_blocked:"
                    + selection.row_id
                    + ":"
                    + (capability.owning_workflow or "review")
                    + ":"
                    + (capability.reason or "Already needs review")
                )
            if selection.expected_entry_key != capability.entry_key:
                raise ProfileFormatError("ordinary_change_entry_changed_since_selection:" + selection.row_id)
            if capability.entry_key and selection.accounting_date not in (None, capability.accounting_date):
                raise ProfileFormatError("ordinary_change_saved_date_required")
            if capability.state in {"reviewed_zero", "pending_transfer"} and selection.accounting_date is not None:
                raise ProfileFormatError("ordinary_change_saved_date_required")
            if (
                selection.purpose is None
                and selection.action == "classify"
                and capability.state not in {"reviewed", "reviewed_zero"}
            ):
                raise ProfileFormatError("ordinary_change_explicit_purpose_required")
            purpose = selection.purpose or capability.purpose
            if selection.action == "classify" and purpose not in capability.allowed_purposes:
                raise ProfileFormatError("ordinary_change_purpose_invalid")
            if purpose not in ASSET_PURPOSES and any(
                value is not None
                for value in (selection.asset_account_id, selection.new_asset_name, selection.return_acquisition_id)
            ):
                raise ProfileFormatError("asset_purchase_destination_invalid")
            if purpose == "asset_purchase_return" and selection.new_asset_name is not None:
                raise ProfileFormatError("asset_purchase_return_unavailable")
            if purpose == "asset_purchase" and selection.return_acquisition_id is not None:
                raise ProfileFormatError("asset_purchase_destination_invalid")
        releasing = tuple(original.key for original in originals.values())
        movements = None
        if any(item.action == "classify" and item.purpose == "transfer" for item in selections):
            movements = {
                movement.row_id: movement
                for movement in store._transfer_movements(
                    Preferences(allow_assumed_posting_dates=True), releasing, _resolution=True
                )
                if transfer_review_scope(movement.account_kind, movement.tracking_scope)
            }
        pending = context.pending_reviews(store)
        zeros = context.zero_reviews(store)
        accounts = dict(context.ledger_accounts(store))
        acquisitions = records(store)
        acquisition_by_id = {value.acquisition_id: value for value in acquisitions}
        acquisition_by_entry = {value.entry_key: value for value in acquisitions}
        asset_accounts = {
            account.id: account
            for account in store.active_financial_accounts()
            if account.product_type == "tangible_asset"
        }
        new_assets = {}
        for selection in selections:
            if selection.new_asset_name is None:
                continue
            candidate = FinancialAccount(
                selection.asset_account_id, selection.new_asset_name, "asset", None, product_type="tangible_asset"
            )
            store._financial_account_values(candidate)
            if candidate.name != candidate.name.strip() or candidate.id in accounts:
                raise ProfileFormatError("asset_purchase_new_asset_conflict")
            if candidate.id in new_assets and new_assets[candidate.id] != candidate:
                raise ProfileFormatError("asset_purchase_new_asset_conflict")
            new_assets[candidate.id] = candidate
        draft_metadata = {}
        for selection in selections:
            if selection.new_asset_name is None:
                continue
            metadata = (selection.new_asset_name, selection.new_asset_valuation)
            prior_metadata = draft_metadata.setdefault(selection.asset_account_id, metadata)
            if metadata != prior_metadata:
                raise ProfileFormatError("asset_purchase_new_asset_conflict")
        asset_accounts.update(new_assets)
        for account in new_assets.values():
            accounts[account.id] = LedgerAccount(account.id, account.name, AccountKind.ASSET)
        returning = {}
        for acquisition in acquisitions:
            if (
                acquisition.kind == "return"
                and acquisition.status == "active"
                and acquisition.entry_key not in releasing
            ):
                returning[acquisition.return_acquisition_id] = (
                    returning.get(acquisition.return_acquisition_id, 0) - acquisition.amount_minor
                )
        remaining = {
            key: value.amount_minor - returning.get(key, 0)
            for key, value in acquisition_by_id.items()
            if value.kind != "return"
        }
        consumed = context.active_consumed(store)
        for row_id in originals:
            consumed.pop(row_id, None)
        saved_keys = store._journal_entry_keys()
        action_number = store.connection.execute(
            "SELECT COALESCE(MAX(action_id),0) FROM SourceInterpretationActions"
        ).fetchone()[0]
        action_heads = dict(
            store.connection.execute(
                "SELECT "
                + REFERENCE_SQL
                + ",MAX(a.action_id) FROM SourceInterpretationActions a JOIN SourceObservations o ON o.row_id=a.row_id"
                + OBSERVATION_JOINS
                + "GROUP BY a.row_id"
            )
        )
        request = request_digest(selections, basis, profile, preferences, reason)
        prepared = []
        for selection in selections:
            check_cancelled(cancelled)
            row_id = selection.row_id
            item, capability = items[row_id], caps[row_id]
            original = originals.get(row_id)
            purpose = (selection.purpose or capability.purpose) if selection.action == "classify" else None
            category_id = (
                selection.category_id
                if selection.action == "classify" and purpose not in ("transfer", *ASSET_PURPOSES)
                else None
            )
            asset_id = None
            parent_id = selection.return_acquisition_id
            asset_name = None
            if purpose in ASSET_PURPOSES:
                asset_id = selection.asset_account_id or capability.asset_account_id
                if purpose == "asset_purchase_return":
                    parent = acquisition_by_id.get(parent_id)
                    if (
                        parent is None
                        or parent.status != "active"
                        or parent.kind == "return"
                        or parent.entry_key in releasing
                        or item.amount_minor <= 0
                        or item.amount_minor != remaining[parent_id]
                        or asset_id is not None
                        and asset_id != parent.asset_account_id
                    ):
                        raise ProfileFormatError("asset_purchase_return_unavailable")
                    asset_id = parent.asset_account_id
                    remaining[parent_id] -= item.amount_minor
                elif item.amount_minor >= 0:
                    raise ProfileFormatError("asset_purchase_outlay_required")
                if asset_id not in asset_accounts:
                    raise ProfileFormatError("asset_purchase_destination_required")
                asset_name = asset_accounts[asset_id].name
            prior_acquisition = acquisition_by_entry.get(original.key) if original else None
            if (
                prior_acquisition
                and prior_acquisition.kind != "return"
                and returning.get(prior_acquisition.acquisition_id, 0)
            ):
                raise ProfileFormatError("asset_purchase_has_active_returns")
            if selection.action == "classify" and (purpose, category_id, asset_id, parent_id) == (
                capability.purpose,
                capability.category_id,
                capability.asset_account_id,
                capability.return_acquisition_id,
            ):
                raise ProfileFormatError("ordinary_change_no_change:" + row_id)
            correction = bool(original and purpose == capability.purpose and selection.action == "classify")
            action_id = None
            entries = []
            if original:
                entries.append(_inverse(original, correction=correction, reason=reason))
                if not correction:
                    action_number += 1
                    action_id = action_number
            pending_draft = zero = None
            prior_pending = pending.get(row_id)
            if capability.state == "pending_transfer":
                pending_draft = draft(
                    store,
                    row_id,
                    expected_revision_id=prior_pending.revision_id,
                    reason=reason,
                    action="withdrawn",
                    _source_context=context,
                )
            if item.amount_minor == 0:
                prior_zero = zeros.get(row_id)
                zero = zero_draft(
                    store,
                    row_id,
                    category_id,
                    purpose,
                    expected_revision_id=prior_zero.revision_id if prior_zero else None,
                    action="withdrawn" if selection.action == "needs_review" else "reviewed",
                    _source_context=context,
                )
            elif purpose == "transfer":
                movement = movements.get(row_id)
                if movement is None:
                    raise ProfileFormatError("ordinary_change_transfer_source_unavailable")
                if (
                    selection.accounting_date is not None
                    and not original
                    and selection.accounting_date.isoformat() != movement.posting_date
                ):
                    raise ProfileFormatError("ordinary_change_transfer_source_date_required")
                pending_draft = PendingTransferDraft(
                    row_id, movement, _context(store, movement), prior_pending.revision_id if prior_pending else None
                )
            elif selection.action == "classify":
                destination = asset_id if purpose in ASSET_PURPOSES else category_id
                if purpose not in ASSET_PURPOSES:
                    metadata = context.financial_account(store, category_id)
                    category = metadata[:2] if metadata else None
                    builtin = builtin_category(category_id)
                    if category is None and builtin:
                        category = (builtin.kind, "category")
                        accounts[category_id] = LedgerAccount(
                            category_id, builtin.name, AccountKind(builtin.kind), "USD"
                        )
                    if category != (CATEGORY_PURPOSE_KINDS.get(purpose), "category"):
                        raise ProfileFormatError("ordinary_change_category_invalid")
                if original:
                    financial_id, amount = original.postings[0].account_id, original.postings[0].amount_minor
                    posting_date, description = original.posting_date, original.description
                elif item.kind == "cash":
                    claim, financial_id, _accounts, description = store._cash_category_source(
                        row_id, _source_context=context
                    )
                    posting_date, amount = date.fromisoformat(claim.date.iso), claim.amount.minor
                    if selection.accounting_date not in (None, posting_date):
                        raise ProfileFormatError("ordinary_change_source_date_required")
                else:
                    claim, financial_id, _accounts, candidate = store._card_purchase_source(
                        row_id, _register=item.kind == "register", _source_context=context
                    )
                    permitted = (
                        register_posting_date(claim)
                        if item.kind == "register"
                        else permitted_posting_date(claim, preferences)
                    )
                    if (
                        item.kind == "register"
                        and selection.accounting_date is not None
                        and (permitted is None or selection.accounting_date.isoformat() != permitted.iso)
                    ):
                        raise ProfileFormatError("ordinary_change_source_date_required")
                    if selection.accounting_date is None:
                        if permitted is None:
                            raise ProfileFormatError("card_purchase_assumed_date_disabled")
                        posting_date = date.fromisoformat(permitted.iso)
                    else:
                        if permitted is None and selection.accounting_date.isoformat() == candidate.iso:
                            raise ProfileFormatError("card_purchase_assumed_date_disabled")
                        posting_date = selection.accounting_date
                    amount, description = claim.amount.minor, claim.description.text
                if correction:
                    key = f"review:{item.kind}:correction:" + _hash([original.key, destination, reason, request])
                else:
                    key = f"review:{item.kind}:{purpose}:{row_id}"
                    generation = action_id or action_heads.get(row_id)
                    if original or key in saved_keys:
                        if generation is None:
                            raise ProfileFormatError("ordinary_change_entry_conflict")
                        key += f":repost:{generation}"
                replacement = JournalEntry(
                    key,
                    f"source:{row_id}",
                    posting_date,
                    description,
                    (Posting(financial_id, amount, (Allocation(row_id, amount),)), Posting(destination, -amount)),
                    reviewed=True,
                    reason=reason,
                )
                validate_entry(
                    replacement, accounts, {row_id: Observation(row_id, financial_id, amount, posting_date)}, consumed
                )
                consumed[row_id] = amount
                entries.append(replacement)
                if purpose == "asset_purchase_return" and posting_date < acquisition_by_id[parent_id].accounting_date:
                    raise ProfileFormatError("asset_purchase_return_precedes_purchase")
            if any(entry.key in saved_keys for entry in entries):
                raise ProfileFormatError("ordinary_change_entry_conflict")
            effect = OrdinaryChangeEffect(
                selection,
                item.source_sha256,
                item.kind,
                capability.purpose,
                capability.category_id,
                capability.entry_key,
                original.posting_date
                if original
                else (
                    entries[-1].posting_date
                    if entries
                    else date.fromisoformat(item.posting_date)
                    if item.posting_date
                    else None
                ),
                purpose,
                category_id,
                tuple(entries),
                date.fromisoformat(pending_draft.movement.posting_date) if purpose == "transfer" else None,
                pending_draft.movement.date_provenance if purpose == "transfer" else None,
                capability.asset_account_id,
                asset_id,
                acquisition_key(entries[-1].key) if purpose in ASSET_PURPOSES else None,
                (entries[-1].postings[1].amount_minor if purpose in ASSET_PURPOSES else 0)
                - (prior_acquisition.amount_minor if prior_acquisition else 0),
                asset_name,
            )
            prepared.append(_PreparedEffect(effect, original, correction, action_id, pending_draft, zero))
        store._require_source_overlap_postable(tuple(item.row_id for item in selections))
        check_cancelled(cancelled)
        return tuple(prepared)


def preview(store, selections, *, reason, expected_basis_sha256, expected_profile_sha256, preferences, cancelled=None):
    reason = _validate_request(selections, reason, preferences)
    with transaction_scope(store):
        with store._verified_source_operation(cancelled, retained_sources=frozenset()):
            try:
                prepared = _prepare(
                    store,
                    selections,
                    reason=reason,
                    basis=expected_basis_sha256,
                    profile=expected_profile_sha256,
                    preferences=preferences,
                    cancelled=cancelled,
                )
                value = OrdinaryChangePreview(
                    tuple(item.effect for item in prepared),
                    expected_basis_sha256,
                    expected_profile_sha256,
                    preferences,
                    reason,
                    request_digest(selections, expected_basis_sha256, expected_profile_sha256, preferences, reason),
                    "",
                )
                return replace(value, preview_sha256=preview_digest(value))
            except LedgerError:
                raise ProfileFormatError("ordinary_change_refused") from None


def _insert_initial_values(store, proposals, cancelled):
    """Append prevalidated points for accounts created in this atomic review set.

    New accounts have no prior estimates or returns to acknowledge. Match the
    existing independent-value record format without rescanning global history
    after each point. The selected receipt independently proves these records.
    """
    if not proposals:
        return ()
    from parsetrail.core.loan_payments import digest
    from parsetrail.core.resolution import now

    number = store.connection.execute("SELECT COALESCE(MAX(revision_id),0) FROM TangibleAssetValues").fetchone()[0]
    accounts = entity_ids(store.connection, "account", tuple(proposals))
    created = now(store)
    records, revision_ids = [], []
    for account, proposal in proposals.items():
        check_cancelled(cancelled)
        number += 1
        record = (
            number,
            account,
            proposal.value_date.isoformat(),
            proposal.amount_minor,
            proposal.annual_rate_basis_points,
            proposal.reason.strip(),
        )
        records.append((number, accounts[account], *record[2:], digest_bytes(digest([*record, created])), created))
        revision_ids.append(number)
    store.connection.executemany("INSERT INTO TangibleAssetValues VALUES (?,?,?,?,?,?,?,?)", records)
    return tuple(revision_ids)


def _append_prepared(store, prepared, *, basis, reason, cancelled):
    from parsetrail.core.pending_transfers import insert_draft
    from parsetrail.core.profile_store import _journal_payload, _transfer_record_digest
    from parsetrail.core.review_decisions import insert_zero
    from parsetrail.core.transaction_posting import expected_journal_insert_changes

    if not store.connection.in_transaction:
        raise ProfileFormatError("ordinary_change_transaction_required")

    # Every mandatory authored/projection mutation has a revision trigger. Count
    # the exact code-owned work so unexpected trigger writes cannot escape with
    # an otherwise valid selected receipt. Compute relational inputs once.
    row_ids = tuple(item.effect.selection.row_id for item in prepared)
    identifiers = selected_observation_ids(store.connection, row_ids, current=True)
    from parsetrail.core.evidence_reference import decode_source_allocation

    storage_rows = {row: identifiers[decode_source_allocation(row)] for row in row_ids}
    draft_rows = {
        row
        for (row,) in store.connection.execute(
            "SELECT row_id FROM DraftTransactions WHERE row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple(storage_rows.values())),),
        )
    }
    originals = tuple(item.original.key for item in prepared if item.original)
    original_ids = entity_ids(store.connection, "journal", originals)
    linked_drafts = dict(
        store.connection.execute(
            "SELECT entry_id,count(*) FROM DraftJournalLinks WHERE entry_id IN (SELECT value FROM json_each(?)) GROUP BY entry_id",
            (json.dumps(tuple(original_ids.values())),),
        )
    )
    existing_accounts = {row[0] for row in store.connection.execute("SELECT key FROM Accounts")}
    missing_categories = {
        item.effect.after_category_id
        for item in prepared
        if item.effect.after_category_id and item.effect.after_category_id not in existing_accounts
    }
    new_assets = {}
    new_values = {}
    for item in prepared:
        selection = item.effect.selection
        if selection.new_asset_name is not None:
            new_assets[selection.asset_account_id] = selection.new_asset_name
            if selection.new_asset_valuation is not None:
                new_values[selection.asset_account_id] = selection.new_asset_valuation
    expected_changes = 2 * (len(missing_categories) + len(new_assets) + len(new_values))
    existing_events = {
        key
        for (key,) in store.connection.execute(
            "SELECT key FROM JournalEvents WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple({entry.event_id for item in prepared for entry in item.effect.entries})),),
        )
    }
    planned_events = set()
    for item in prepared:
        row_id = item.effect.selection.row_id
        for entry in item.effect.entries:
            expected_changes += expected_journal_insert_changes(
                store.connection, entry, planned_events=planned_events, existing_events=existing_events
            )
            if entry.origin != "reversal":
                expected_changes += 10 + 2 * len(entry.postings) if storage_rows[row_id] in draft_rows else 2
        if item.original:
            expected_changes += 6 + 4 * linked_drafts.get(original_ids[item.original.key], 0)
            if not item.correction:
                expected_changes += 2
        if item.pending:
            expected_changes += 4
        if item.zero:
            expected_changes += 8 if storage_rows[row_id] in draft_rows else 2
        if item.effect.after_purpose in {"asset_purchase", "asset_purchase_return"}:
            expected_changes += 2
    epoch = store.connection.total_changes
    from parsetrail.core.profile_store import FinancialAccount

    for account_id, name in new_assets.items():
        store.add_financial_account(FinancialAccount(account_id, name, "asset", None, product_type="tangible_asset"))
    value_ids = _insert_initial_values(store, new_values, cancelled)
    for category_id in dict.fromkeys(
        item.effect.after_category_id for item in prepared if item.effect.after_category_id
    ):
        store._category_for_posting(category_id)
    pending_ids, zero_ids, action_ids = [], [], []
    journal_ids = dict(original_ids)
    from parsetrail.core.storage_journals import prepare_journal_inserts

    journal_plan = prepare_journal_inserts(
        store.connection, tuple(entry for item in prepared for entry in item.effect.entries)
    )
    for item in prepared:
        check_cancelled(cancelled)
        effect, original = item.effect, item.original
        # Retire before the fresh type-changing allocation; same-class corrections
        # insert the replacement first, as required by the existing history shape.
        inverse = effect.entries[0] if original else None
        for entry in effect.entries:
            from parsetrail.core.storage_journals import insert_journal

            journal_ids[entry.key] = insert_journal(store.connection, entry, prepared=journal_plan)[0]
            if entry.origin != "reversal":
                store.connection.execute(
                    "INSERT INTO JournalAllocations VALUES (?,?,?)",
                    (journal_ids[entry.key], storage_rows[effect.selection.row_id], entry.postings[0].amount_minor),
                )
            if original and not item.correction and entry is inverse:
                store.connection.execute(
                    "INSERT INTO JournalRetirements(original_id,reversal_id,reason) VALUES (?,?,?)",
                    (journal_ids[original.key], journal_ids[inverse.key], reason),
                )
                fields = (
                    item.action_id,
                    effect.selection.row_id,
                    original.key,
                    inverse.key,
                    "withdraw",
                    basis,
                    hashlib.sha256(_journal_payload(original).encode()).hexdigest(),
                    hashlib.sha256(_journal_payload(inverse).encode()).hexdigest(),
                    reason,
                )
                store.connection.execute(
                    "INSERT INTO SourceInterpretationActions(action_id,row_id,entry_id,reversal_id,kind,request_basis,"
                    "original_sha256,inverse_sha256,reason,record_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        fields[0],
                        storage_rows[fields[1]],
                        journal_ids[fields[2]],
                        journal_ids[fields[3]],
                        fields[4],
                        fields[5],
                        digest_bytes(fields[6]),
                        digest_bytes(fields[7]),
                        fields[8],
                        digest_bytes(_transfer_record_digest(*fields)),
                    ),
                )
                action_ids.append(item.action_id)
        if item.correction:
            store.connection.execute(
                "INSERT INTO JournalCorrections(original_id,reversal_id,replacement_id,reason) VALUES (?,?,?,?)",
                (journal_ids[original.key], journal_ids[inverse.key], journal_ids[effect.entries[1].key], reason),
            )
        if item.pending:
            pending_ids.append(insert_draft(store, item.pending, basis=basis, reason=reason))
        if item.zero:
            zero_ids.append(insert_zero(store, item.zero, basis=basis, reason=reason))
    from parsetrail.core.asset_acquisitions import insert_ordinary_records

    insert_ordinary_records(store, tuple(item.effect for item in prepared), journal_ids, storage_rows)
    check_cancelled(cancelled)
    if store.connection.total_changes - epoch != expected_changes:
        raise ProfileFormatError("ordinary_change_unexpected_write")
    return OrdinaryChangeResult(
        tuple(item.effect.selection.row_id for item in prepared),
        tuple(entry.key for item in prepared for entry in item.effect.entries),
        tuple(pending_ids),
        tuple(zero_ids),
        tuple(action_ids),
        asset_value_revision_ids=tuple(value_ids),
    )


def post(store, preview, *, cancelled=None):
    from parsetrail.core.ordinary_change_receipts import validate_receipt_effects
    from parsetrail.core.profile_store import _decode_journal
    from parsetrail.core.transaction_posting import read_request_receipt, record_request_receipt

    store._require_writable()
    if (
        type(preview) is not OrdinaryChangePreview
        or type(preview.effects) is not tuple
        or not preview.effects
        or any(type(effect) is not OrdinaryChangeEffect for effect in preview.effects)
        or preview.preview_sha256 != preview_digest(preview)
    ):
        raise ProfileFormatError("ordinary_change_preview_invalid")
    reason = _validate_request(preview.selections, preview.reason, preview.preferences)
    if preview.reason != reason or preview.request_sha256 != request_digest(
        preview.selections, preview.basis_sha256, preview.profile_sha256, preview.preferences, reason
    ):
        raise ProfileFormatError("ordinary_change_request_changed")
    with transaction_scope(store, write=True):
        with store._verified_source_operation(cancelled, retained_sources=frozenset()):
            check_cancelled(cancelled)
            if preview.profile_sha256 != profile_identity(store):
                raise ProfileFormatError("ordinary_change_profile_changed")
            payload = command_payload(preview)
            authorization = _hash(command_fields(preview.preferences))
            request_id = "ordinary-change:" + preview.request_sha256
            prior = read_request_receipt(store.connection, request_id, payload, authorization_generation=authorization)
            if prior is not None:
                validate_receipt_effects(store.connection, payload, prior, _decode_journal)
                _require_current_result(store, preview, prior)
                check_cancelled(cancelled)
                return OrdinaryChangeResult(**{key: tuple(value) for key, value in prior.items()}, already_saved=True)
            try:
                expected_revision = store.profile_revision()
                prepared = _prepare(
                    store,
                    preview.selections,
                    reason=reason,
                    basis=preview.basis_sha256,
                    profile=preview.profile_sha256,
                    preferences=preview.preferences,
                    cancelled=cancelled,
                )
                if tuple(item.effect for item in prepared) != preview.effects:
                    raise ProfileFormatError("ordinary_change_preview_changed")
                invalidate_snapshot(store.connection)
                result = _append_prepared(
                    store, prepared, basis=preview.basis_sha256, reason=reason, cancelled=cancelled
                )
                store._validate_current_financial_state()
                effects = command_payload(result)
                effects.pop("already_saved")
                validate_receipt_effects(store.connection, payload, effects, _decode_journal)
                _require_current_result(store, preview, effects)
                check_cancelled(cancelled)
                receipt_epoch = store.connection.total_changes
                from parsetrail.core.compact_receipts import expected_insert_changes

                expected_receipt_changes = expected_insert_changes(
                    store.connection, "ordinary_change", payload, effects
                )
                record_request_receipt(
                    store.connection,
                    request_id=request_id,
                    request_kind="ordinary_change",
                    payload=payload,
                    expected_revision=expected_revision,
                    authorization_generation=authorization,
                    result=effects,
                )
                if store.connection.total_changes - receipt_epoch != expected_receipt_changes:
                    raise ProfileFormatError("ordinary_change_unexpected_write")
                check_cancelled(cancelled)
                return result
            except LedgerError:
                raise ProfileFormatError("ordinary_change_refused") from None


def _require_current_result(store, preview, result):
    """An exact retry never claims success over a later correction/withdrawal."""
    row_ids = tuple(effect.selection.row_id for effect in preview.effects)
    from parsetrail.core.evidence_reference import decode_source_allocation

    try:
        identifiers = selected_observation_ids(store.connection, row_ids, current=True)
    except ValueError:
        raise ProfileFormatError("ordinary_change_retry_changed") from None
    logical_rows = {identifier: row for row in row_ids for identifier in (identifiers[decode_source_allocation(row)],)}
    args = (json.dumps(tuple(logical_rows)),)
    active = {}
    for row, key in store.connection.execute(
        "SELECT a.row_id,j.key FROM JournalAllocations a JOIN CurrentJournalEntries c ON c.entry_id=a.entry_id JOIN JournalEntries j ON j.entry_id=a.entry_id "
        "WHERE c.active=1 AND a.row_id IN (SELECT value FROM json_each(?))",
        args,
    ):
        active.setdefault(logical_rows[row], []).append(key)
    latest_pending = {
        logical_rows[row[0]]: row[1:]
        for row in store.connection.execute(
            "SELECT p.row_id,p.revision_id,p.action FROM PendingTransferReviews p JOIN "
            "(SELECT row_id,MAX(revision_id) n FROM PendingTransferReviews GROUP BY row_id) h ON h.n=p.revision_id "
            "WHERE p.row_id IN (SELECT value FROM json_each(?))",
            args,
        )
    }
    latest_zero = {
        logical_rows[row]: revision
        for row, revision in store.connection.execute(
            "SELECT row_id,MAX(revision_id) FROM ZeroAmountReviews WHERE row_id IN (SELECT value FROM json_each(?)) GROUP BY row_id",
            args,
        )
    }
    saved_pending = {
        logical_rows.get(row): revision
        for row, revision in store.connection.execute(
            "SELECT row_id,revision_id FROM PendingTransferReviews WHERE revision_id IN (SELECT value FROM json_each(?))",
            (json.dumps(result["pending_transfer_revision_ids"]),),
        )
    }
    saved_zero = {
        logical_rows.get(row): revision
        for row, revision in store.connection.execute(
            "SELECT row_id,revision_id FROM ZeroAmountReviews WHERE revision_id IN (SELECT value FROM json_each(?))",
            (json.dumps(result["zero_review_revision_ids"]),),
        )
    }
    saved_actions = {
        logical_rows.get(row): action
        for row, action in store.connection.execute(
            "SELECT row_id,action_id FROM SourceInterpretationActions "
            "WHERE action_id IN (SELECT value FROM json_each(?))",
            (json.dumps(result["source_interpretation_action_ids"]),),
        )
    }
    latest_actions = {
        logical_rows[row]: action
        for row, action in store.connection.execute(
            "SELECT row_id,MAX(action_id) FROM SourceInterpretationActions "
            "WHERE row_id IN (SELECT value FROM json_each(?)) GROUP BY row_id",
            args,
        )
    }
    usage = {
        logical_rows[row]: amount
        for row, amount in store.connection.execute(
            "SELECT row_id,amount_minor FROM CurrentSourceConsumption WHERE row_id IN (SELECT value FROM json_each(?))",
            args,
        )
    }
    for effect in preview.effects:
        row = effect.selection.row_id
        expected = [entry.key for entry in effect.entries if entry.origin != "reversal"]
        if (
            active.get(row, []) != expected
            or usage.get(row, 0)
            != sum(entry.postings[0].amount_minor for entry in effect.entries if entry.origin != "reversal")
            or row in saved_pending
            and latest_pending.get(row, (None,))[0] != saved_pending[row]
            or effect.after_purpose != "transfer"
            and latest_pending.get(row, (None, None))[1] == "pending"
            or row in saved_zero
            and latest_zero.get(row) != saved_zero[row]
            or row in saved_actions
            and latest_actions.get(row) != saved_actions[row]
        ):
            raise ProfileFormatError("ordinary_change_retry_changed")
