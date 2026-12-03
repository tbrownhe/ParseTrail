"""Finite, explicit and atomic MOHELA source resolution.

The lender owns principal/interest journals, the bank owns one complete cash
movement, and this service owns authored associations and clearing allocations.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from datetime import date

from parsetrail.core.command_serialization import command_json_default
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.ledger import JournalEntry, Observation, validate_entry
from parsetrail.core.loan_activity import MOHELA_PARSERS
from parsetrail.core.loan_payments import LoanPaymentManifest, component_proof, manifest_payload, payment_entries
from parsetrail.core.loan_resolution_types import (
    LoanAssociationSelection,
    LoanClearingSelection,
    LoanCoverageBasis,
    LoanDirectSchoolSelection,
    LoanResolutionEffect,
    LoanResolutionPreview,
    LoanResolutionResidual,
    LoanResolutionResult,
    LoanResolutionReview,
    LoanResolutionScope,
    LoanResolutionSelection,
)
from parsetrail.core.ordinary_batch import check_cancelled
from parsetrail.core.preferences import Preferences
from parsetrail.core.storage_ids import digest_bytes, entity_ids, observation_ids
from parsetrail.core.transactions import authorization_generation, invalidate_snapshot, transaction_scope

RULE = "guided-mohela-1"
MAX_MEMBERS = 64
MAX_RELATIONS = 256
_MUTATIONS = ContextVar("guided_loan_mutations", default=frozenset())


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=command_json_default).encode()
    ).hexdigest()


def mutation_in_progress(store):
    return id(store.connection) in _MUTATIONS.get()


@contextmanager
def _mutation(store):
    token = _MUTATIONS.set(_MUTATIONS.get() | {id(store.connection)})
    try:
        yield
    finally:
        _MUTATIONS.reset(token)


def _text(value, code="loan_resolution_reason_required"):
    if type(value) is not str or not 0 < len(value.strip()) <= 500:
        raise _error(code)
    return value.strip()


def _amount(value):
    if type(value) is not int or not 0 < value < 2**63 - 1:
        raise _error("loan_resolution_amount_invalid")


def _selection(value):
    if (
        type(value) is not LoanResolutionSelection
        or type(value.loan_row_ids) is not tuple
        or not 1 <= len(value.loan_row_ids) <= MAX_MEMBERS
        or any(type(row) is not str or not row for row in value.loan_row_ids)
        or len(set(value.loan_row_ids)) != len(value.loan_row_ids)
        or type(value.correct_entry_keys) is not tuple
        or any(type(key) is not str or not key for key in value.correct_entry_keys)
        or len(set(value.correct_entry_keys)) != len(value.correct_entry_keys)
    ):
        raise _error("loan_resolution_selection_invalid")
    for row in value.loan_row_ids:
        try:
            decode_source_allocation(row)
        except (TypeError, ValueError):
            raise _error("loan_resolution_selection_invalid") from None
    for members, cls in (
        (value.associations, LoanAssociationSelection),
        (value.allocations, LoanClearingSelection),
        (value.direct_school, LoanDirectSchoolSelection),
    ):
        if type(members) is not tuple or len(members) > MAX_RELATIONS or any(type(item) is not cls for item in members):
            raise _error("loan_resolution_selection_invalid")
        if any(item.loan_row_id not in value.loan_row_ids for item in members):
            raise _error("loan_resolution_member_missing")
    if len({(a.loan_row_id, a.related_row_id) for a in value.associations}) != len(value.associations):
        raise _error("loan_resolution_association_duplicate")
    if len({(a.loan_row_id, a.bank_row_id) for a in value.allocations}) != len(value.allocations):
        raise _error("loan_resolution_allocation_duplicate")
    for item in value.associations:
        if item.loan_row_id == item.related_row_id or _text(item.reason) != item.reason:
            raise _error("loan_resolution_association_invalid")
        try:
            decode_source_allocation(item.related_row_id)
        except (TypeError, ValueError):
            raise _error("loan_resolution_association_invalid") from None
    for item in value.allocations:
        try:
            decode_source_allocation(item.bank_row_id)
        except (TypeError, ValueError):
            raise _error("loan_resolution_allocation_invalid") from None
    for item in (*value.allocations, *value.direct_school):
        _amount(item.amount_minor)
    for item in value.direct_school:
        if (
            type(item.accounting_date) is not date
            or not item.category_id
            or _text(item.reference) != item.reference
            or _text(item.note) != item.note
        ):
            raise _error("loan_resolution_school_selection_invalid")
    if (value.replace_review_id is None) != (value.expected_review_version is None):
        raise _error("loan_resolution_review_version_required")
    if not (value.associations or value.allocations or value.direct_school or value.replace_review_id):
        raise _error("loan_resolution_empty_selection")
    return value


def _inverse(entry, reason):
    from parsetrail.core.ledger import Posting

    return JournalEntry(
        "retirement:" + hashlib.sha256(entry.key.encode()).hexdigest(),
        entry.event_id,
        entry.posting_date,
        "Retirement: " + entry.description,
        tuple(Posting(p.account_id, -p.amount_minor) for p in entry.postings),
        origin="reversal",
        reviewed=True,
        reason=reason,
    )


@dataclass(frozen=True)
class _Lender:
    row_id: str
    kind: str
    account_id: str
    gross_minor: int
    endpoint_id: str | None
    direction: str
    entries: tuple[JournalEntry, ...] = ()
    manifest: LoanPaymentManifest | None = None
    origination_data: dict | None = None
    existing: bool = False


@dataclass(frozen=True)
class _Bank:
    row_id: str
    endpoint_id: str
    movement: object
    entry: JournalEntry
    existing: bool


@dataclass(frozen=True)
class _Prepared:
    preview: LoanResolutionPreview
    lenders: tuple[_Lender, ...]
    banks: tuple[_Bank, ...]
    ordinary_corrections: tuple
    origination_corrections: tuple
    previous: LoanResolutionReview | None
    previous_base_id: str | None
    old_school_entries: tuple[JournalEntry, ...]


def _selected_facts(store, row_ids, *, current=True):
    from parsetrail.core.source_facts import read_source_headers, read_source_observations
    from parsetrail.core.transaction_reads import selected_current_bindings

    ids = tuple(dict.fromkeys(row_ids))
    sources = tuple(sorted({decode_source_allocation(row).source_sha256 for row in ids}))
    if not current:
        decoded = tuple(decode_source_allocation(row) for row in ids)
        physical = observation_ids(store.connection, decoded, current=False)
        extractions = tuple(
            row[0]
            for row in store.connection.execute(
                "SELECT DISTINCT extraction_id FROM SourceObservations WHERE row_id IN (SELECT value FROM json_each(?))",
                (json.dumps(tuple(physical.values())),),
            )
        )
        headers = {
            header.source_sha256: header
            for extraction in extractions
            for header in read_source_headers(store.connection, _extraction_id=extraction, _current=False)
        }
        rows = {
            r.row_id: r
            for extraction in extractions
            for r in read_source_observations(store.connection, _extraction_id=extraction, _current=False)
            if r.row_id in ids
        }
        bindings = {}
    else:
        headers = {
            header.source_sha256: header for header in read_source_headers(store.connection, _source_sha256s=sources)
        }
        rows = {
            r.row_id: r
            for source in sources
            for r in read_source_observations(store.connection, source)
            if r.row_id in ids
        }
        bindings = selected_current_bindings(store.connection, ids)
    if rows.keys() != set(ids):
        raise _error("loan_resolution_source_unavailable")
    return headers, rows, bindings


def _prior(store, selection):
    if selection.replace_review_id is None:
        return None, None
    records = history(store)
    prior = next((r for r in records if r.review_id == selection.replace_review_id), None)
    if (
        prior is None
        or prior.version != selection.expected_review_version
        or prior.status not in {"active", "incomplete", "fully_allocated"}
    ):
        raise _error("loan_resolution_review_changed")
    if any(r.prior_review_id == prior.review_id for r in records):
        raise _error("loan_resolution_review_changed")
    base = prior
    while base.action != "save":
        base = next(r for r in records if r.review_id == base.prior_review_id)
    return prior, base.review_id


def _prepare(store, selection, *, scope, preferences, expected_basis_sha256, reason, action="save", cancelled=None):
    from parsetrail.core import clearing_allocations as clearing
    from parsetrail.core import origination, resolution
    from parsetrail.core.journal_reads import selected_journal_entries
    from parsetrail.core.loan_resolution_reads import normalize_scope, resolution_basis
    from parsetrail.core.storage_event_sides import read_movements
    from parsetrail.core.transfer_batch import profile_identity

    selection = _selection(selection)
    reason = _text(reason)
    if type(preferences) is not Preferences:
        raise _error("loan_resolution_preferences_invalid")
    store._require_source_interpretation_basis(expected_basis_sha256, required=True)
    if action != "save":
        scope = replace(scope, account_ids=tuple(sorted({store.canonical_account_id(a) for a in scope.account_ids})))
    scope = normalize_scope(store, scope)
    profile = profile_identity(store)
    prior, previous_base = _prior(store, selection)
    check_cancelled(cancelled)
    evidence, coverage = resolution_basis(store, scope, selection.loan_row_ids, preferences)
    request_sha = _hash([RULE, action, selection, scope, _hash(preferences), expected_basis_sha256, profile, reason])
    request_id = "loan-resolution:" + request_sha
    review_key = "review:" + request_id
    cap = clearing.capacity_map(
        store, excluding_review_ids=(previous_base,) if previous_base and action != "keep" else ()
    )
    all_items, _links = resolution.validate_history(store)
    row_endpoints = {row: item for item in all_items if item.status != "withdrawn" for row in item.row_ids}
    old_school = tuple(use for use in clearing.direct_school_uses(store) if use.review_id == previous_base)
    old_school_entries = tuple(selected_journal_entries(store, tuple(use.entry_key for use in old_school)).values())
    entries, effects = [], []
    for entry in old_school_entries if action != "keep" else ():
        entries.append(_inverse(entry, reason))
        effects.append(
            LoanResolutionEffect(
                "retire_direct_school",
                selection.loan_row_ids[0],
                "Reverse prior direct-school allocation on its original date",
                (entry.key, entries[-1].key),
                entry.postings[0].amount_minor,
                entry.posting_date,
            )
        )
    all_rows = (
        *selection.loan_row_ids,
        *(a.related_row_id for a in selection.associations),
        *(a.bank_row_id for a in selection.allocations),
    )
    headers, facts, bindings = _selected_facts(store, all_rows, current=action == "save")
    if action != "save":
        bindings.update(
            store.connection.execute(
                "SELECT "
                + clearing._reference()
                + ",a.key FROM LoanResolutionMembers m JOIN LoanResolutionReviews r ON r.review_id=m.review_id "
                "JOIN Accounts a ON a.id=m.account_id JOIN SourceObservations o ON o.row_id=m.row_id "
                "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
                "JOIN Sources s ON s.id=x.source_id WHERE r.key=?",
                (previous_base,),
            )
        )
    accounts = {a.id: a for a in store.financial_accounts()}
    funds = {a.loan_row_id for a in (*selection.allocations, *selection.direct_school)} if action == "save" else set()
    consumed = store._active_consumed()
    originals, orig_corrections, lenders, banks, correction_keys = [], [], [], [], set()
    sequence = store.connection.execute("SELECT COALESCE(MAX(sequence),0) FROM LoanEvents").fetchone()[0]
    for row_id in selection.loan_row_ids:
        check_cancelled(cancelled)
        row = facts[row_id]
        header = headers[row.source_sha256]
        account = accounts.get(bindings.get(row_id))
        if (
            header.parser_id not in MOHELA_PARSERS
            or account is None
            or account.kind != "liability"
            or account.tracking_scope != "principal_component"
        ):
            raise _error("loan_resolution_family_or_binding_unsupported")
        kind = (row.description.text or "").strip().casefold()
        if kind not in {"payment", "disbursement"}:
            raise _error("loan_resolution_activity_unsupported")
        if kind == "payment":
            proof = component_proof(
                row,
                source_sha256=row.source_sha256,
                parser_id=header.parser_id,
                account_id=account.id,
                account_name=account.name,
                evidence_sha256=header.evidence_sha256,
            )
            gross, direction = proof.gross_minor, "incoming"
        else:
            if action == "save":
                proof, _row = origination._source_proof(store, row_id)
            else:
                proof, _row = origination._source_proof(
                    store,
                    row_id,
                    account_id=account.id,
                    active=False,
                    _context=(
                        headers,
                        facts,
                        bindings,
                        {a.id: (a.kind, "financial", a.tracking_scope) for a in accounts.values()},
                    ),
                )
            gross, direction = proof["principal_minor"], "outgoing"
        endpoint = row_endpoints.get(row_id)
        if row_id not in funds:
            lenders.append(
                _Lender(
                    row_id,
                    kind,
                    account.id,
                    gross,
                    endpoint.id if endpoint else None,
                    direction,
                    existing=bool(endpoint),
                )
            )
            continue
        if endpoint is not None:
            if endpoint.kind != ("loan" if kind == "payment" else "origination"):
                raise _error("loan_resolution_lender_owned_elsewhere")
            if not set(endpoint.row_ids) <= set(selection.loan_row_ids):
                raise _error("loan_resolution_whole_event_members_required")
            lenders.append(_Lender(row_id, kind, account.id, gross, endpoint.id, direction, existing=True))
            effects.append(
                LoanResolutionEffect(
                    "reuse_lender",
                    row_id,
                    "Reuse saved lender components and dates",
                    endpoint.entry_keys,
                    gross,
                    date.fromisoformat(endpoint.posting_date),
                )
            )
            continue
        if not preferences.allow_assumed_posting_dates:
            raise _error("loan_resolution_assumed_date_permission_required")
        if consumed.get(row_id, 0):
            old = next((e for e in origination.history(store) if e.row_id == row_id and e.status == "active"), None)
            if (
                kind != "disbursement"
                or old is None
                or old.mode != "expense"
                or not set(old.entry_keys) <= set(selection.correct_entry_keys)
            ):
                raise _error("loan_resolution_lender_correction_required")
            orig_corrections.append(old)
            correction_keys.update(old.entry_keys)
            for entry in selected_journal_entries(store, old.entry_keys).values():
                entries.append(_inverse(entry, reason))
                effects.append(
                    LoanResolutionEffect(
                        "retire_full_school_expense",
                        row_id,
                        "Retire full direct-expense interpretation",
                        (entry.key, entries[-1].key),
                        gross,
                        entry.posting_date,
                    )
                )
        store._require_source_overlap_postable((row_id,))
        if kind == "payment":
            manifest = LoanPaymentManifest(None, (proof,))
            sequence += 1
            encoded = manifest_payload(manifest)
            key = f"review:loan:{sequence}:" + hashlib.sha256(encoded.encode()).hexdigest()
            new_entries = payment_entries(manifest, key, reason)
            store._loan_validate_entries(
                manifest, new_entries, store._loan_accounts(interest=bool(manifest.interest_minor), materialize=False)
            )
            lender = _Lender(row_id, kind, account.id, gross, key, direction, new_entries, manifest)
        else:
            data = {
                "mode": "funding",
                "proof": proof,
                "destination_account_id": None,
                "acquisition_value_minor": None,
                "acquisition_date": None,
                "bank": None,
                "resolution_rule": RULE,
            }
            origination._validate_manifest(store, data, gross)
            encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
            key = "review:origination:" + _hash([encoded, expected_basis_sha256, reason])
            new_entries = origination._entries(data, key, reason)
            for entry in new_entries:
                validate_entry(entry, store._loan_accounts(interest=False, materialize=False), {}, {})
            lender = _Lender(row_id, kind, account.id, gross, key, direction, new_entries, origination_data=data)
        lenders.append(lender)
        entries.extend(lender.entries)
        effects.append(
            LoanResolutionEffect(
                "create_lender",
                row_id,
                "Post evidenced lender activity against clearing",
                tuple(e.key for e in lender.entries),
                gross,
                lender.entries[0].posting_date,
            )
        )
    if action in {"save", "keep", "withdraw"}:
        bank_ids = tuple(dict.fromkeys(a.bank_row_id for a in selection.allocations))
        saved_movements = read_movements(store.connection, "UnresolvedTransferLegs")
        saved_keys = {
            key: owner for owner, key in store.connection.execute("SELECT event_id,key FROM UnresolvedTransferLegs")
        }
        for row_id in bank_ids:
            check_cancelled(cancelled)
            row = facts[row_id]
            endpoint = row_endpoints.get(row_id)
            if endpoint is not None:
                if endpoint.kind != "transfer" or len(endpoint.row_ids) != 1 or endpoint.id not in saved_keys:
                    raise _error("loan_resolution_bank_owned_elsewhere")
                movement = saved_movements[saved_keys[endpoint.id]]
                if (
                    store.canonical_account_id(movement.account_id) not in scope.account_ids
                    or not scope.start <= date.fromisoformat(movement.posting_date) <= scope.end
                ):
                    raise _error("loan_resolution_bank_outside_scope")
                entry = selected_journal_entries(store, endpoint.entry_keys)[endpoint.entry_keys[0]]
                banks.append(_Bank(row_id, endpoint.id, movement, entry, True))
                effects.append(
                    LoanResolutionEffect(
                        "reuse_bank",
                        row_id,
                        "Reuse complete saved bank movement",
                        (entry.key,),
                        movement.amount_minor,
                        entry.posting_date,
                    )
                )
                continue
            if action != "save":
                raise _error("loan_resolution_saved_bank_unavailable")
            claim, account_id, ledger_accounts, description = store._cash_category_source(row_id)
            account = accounts[account_id]
            if store.canonical_account_id(account_id) not in scope.account_ids:
                raise _error("loan_resolution_bank_outside_scope")
            if not scope.start <= date.fromisoformat(claim.date.iso) <= scope.end:
                raise _error("loan_resolution_bank_outside_window")
            if consumed.get(row_id, 0):
                uses = store._active_reviewed_entries_for_rows({row_id}).get(row_id, ())
                if len(uses) != 1 or uses[0].key not in selection.correct_entry_keys:
                    raise _error("loan_resolution_bank_correction_required")
                original, original_row = store._ordinary_category_entry(uses[0].key)
                from parsetrail.core.ledger import AccountKind

                category = ledger_accounts.get(original.postings[1].account_id)
                if (
                    original_row != row_id
                    or category is None
                    or category.kind not in {AccountKind.EXPENSE, AccountKind.INCOME}
                ):
                    raise _error("loan_resolution_bank_owned_elsewhere")
                originals.append((original, row_id))
                correction_keys.add(original.key)
                entries.append(_inverse(original, reason))
                effects.append(
                    LoanResolutionEffect(
                        "retire_bank_category",
                        row_id,
                        "Retire saved income/expense and preserve its dated inverse",
                        (original.key, entries[-1].key),
                        row.amount.minor,
                        original.posting_date,
                    )
                )
            from parsetrail.core.settlements import TransferMovement

            movement = TransferMovement(
                row_id,
                row.source_sha256,
                account_id,
                account.name,
                account.kind,
                claim.date.iso,
                claim.date.provenance,
                claim.date.provenance != "assumed" or preferences.allow_assumed_posting_dates,
                claim.amount.minor,
                description,
                account.tracking_scope,
                bool(row.description.text),
            )
            store._require_source_overlap_postable((row_id,))
            payload = resolution.canonical(asdict(movement))
            key = "review:unresolved:" + _hash([payload, expected_basis_sha256, reason])
            entry = resolution.leg_entry(movement, key, reason)
            observation = Observation(row_id, account_id, movement.amount_minor, entry.posting_date)
            validate_entry(entry, store._loan_accounts(interest=False, materialize=False), {row_id: observation}, {})
            banks.append(_Bank(row_id, key, movement, entry, False))
            entries.append(entry)
            effects.append(
                LoanResolutionEffect(
                    "create_bank",
                    row_id,
                    "Post the complete bank movement once against clearing",
                    (entry.key,),
                    movement.amount_minor,
                    entry.posting_date,
                )
            )
    if action == "save" and correction_keys != set(selection.correct_entry_keys):
        raise _error("loan_resolution_correction_selection_changed")
    lender_map = {lender.row_id: lender for lender in lenders}
    bank_map = {b.row_id: b for b in banks}
    allocated = {key: item.allocated_minor for key, item in cap.items()}
    for lender in lenders:
        if lender.endpoint_id:
            allocated.setdefault(lender.endpoint_id, 0)
    for bank in banks:
        allocated.setdefault(bank.endpoint_id, 0)
    if action == "save":
        for edge in selection.allocations:
            lender, bank = lender_map[edge.loan_row_id], bank_map[edge.bank_row_id]
            bank_direction = "outgoing" if bank.movement.amount_minor < 0 else "incoming"
            if lender.direction == bank_direction or store.canonical_account_id(
                lender.account_id
            ) == store.canonical_account_id(bank.movement.account_id):
                raise _error("loan_resolution_allocation_direction_invalid")
            for key in (lender.endpoint_id, bank.endpoint_id):
                allocated[key] = allocated.get(key, 0) + edge.amount_minor
            effects.append(
                LoanResolutionEffect(
                    "allocate",
                    edge.loan_row_id,
                    "Allocate exact clearing amount; no new posting",
                    (),
                    edge.amount_minor,
                )
            )
        from parsetrail.core.builtin_categories import builtin_category

        for ordinal, use in enumerate(selection.direct_school):
            lender = lender_map[use.loan_row_id]
            row = facts[use.loan_row_id]
            category = store.connection.execute(
                "SELECT kind,role,currency FROM Accounts WHERE key=?", (use.category_id,)
            ).fetchone()
            builtin = builtin_category(use.category_id)
            if category is None and builtin and builtin.kind == "expense":
                category = ("expense", "category", "USD")
            if lender.kind != "disbursement" or category != ("expense", "category", "USD"):
                raise _error("loan_resolution_school_expense_unsupported")
            if use.accounting_date.isoformat() != row.date.iso or not preferences.allow_assumed_posting_dates:
                raise _error("loan_resolution_school_date_unsupported")
            allocated[lender.endpoint_id] = allocated.get(lender.endpoint_id, 0) + use.amount_minor
            entry = clearing.school_entry(use, review_key, ordinal, reason)
            school_accounts = store._loan_accounts(interest=False, materialize=False)
            if use.category_id not in school_accounts and builtin:
                from parsetrail.core.ledger import AccountKind, LedgerAccount

                school_accounts[use.category_id] = LedgerAccount(use.category_id, builtin.name, AccountKind.EXPENSE)
            validate_entry(entry, school_accounts, {}, {})
            entries.append(entry)
            effects.append(
                LoanResolutionEffect(
                    "direct_school",
                    use.loan_row_id,
                    "Authored direct-school expense; source evidence remains unchanged",
                    (entry.key,),
                    use.amount_minor,
                    use.accounting_date,
                )
            )
    for association in selection.associations if action == "save" else ():
        # Existence/current extraction is checked above; association grants no financial authority.
        effects.append(
            LoanResolutionEffect(
                "associate", association.loan_row_id, "Save related evidence only: " + association.reason
            )
        )
    if action == "withdraw":
        effects.append(
            LoanResolutionEffect(
                "withdraw_relationships",
                selection.loan_row_ids[0],
                "Withdraw this explanation's associations and allocations; bank and lender postings remain",
            )
        )
    elif action == "keep":
        effects.append(
            LoanResolutionEffect(
                "keep",
                selection.loan_row_ids[0],
                "Acknowledge current scoped evidence; retain the saved financial explanation",
            )
        )
    residuals = []
    for lender in lenders:
        used = allocated.get(lender.endpoint_id, 0) if lender.endpoint_id else 0
        if used > lender.gross_minor:
            raise _error("loan_resolution_overallocated")
        residuals.append(
            LoanResolutionResidual(
                lender.row_id,
                lender.endpoint_id,
                lender.gross_minor,
                used,
                lender.gross_minor - used,
                lender.direction,
                "fully_allocated" if used == lender.gross_minor else "incomplete",
            )
        )
    for bank in banks:
        gross, used = abs(bank.movement.amount_minor), allocated[bank.endpoint_id]
        if used > gross:
            raise _error("loan_resolution_overallocated")
        residuals.append(
            LoanResolutionResidual(
                bank.row_id,
                bank.endpoint_id,
                gross,
                used,
                gross - used,
                "outgoing" if bank.movement.amount_minor < 0 else "incoming",
                "fully_allocated" if used == gross else "incomplete",
            )
        )
    preview = LoanResolutionPreview(
        selection,
        scope,
        preferences,
        reason,
        expected_basis_sha256,
        profile,
        evidence,
        coverage,
        tuple(entries),
        tuple(effects),
        tuple(residuals),
        request_id,
        request_sha,
        "",
        action,
    )
    preview = replace(preview, preview_sha256=preview_digest(preview))
    return _Prepared(
        preview,
        tuple(lenders),
        tuple(banks),
        tuple(originals),
        tuple(orig_corrections),
        prior,
        previous_base,
        old_school_entries,
    )


def preview_digest(value):
    return _hash([RULE, {key: item for key, item in asdict(value).items() if key != "preview_sha256"}])


def preview(store, selection, *, scope, preferences, expected_basis_sha256, reason, cancelled=None):
    with transaction_scope(store):
        return _prepare(
            store,
            selection,
            scope=scope,
            preferences=preferences,
            expected_basis_sha256=expected_basis_sha256,
            reason=reason,
            cancelled=cancelled,
        ).preview


def _append_origination(store, lender, *, reason, basis):
    from parsetrail.core import origination
    from parsetrail.core.storage_journals import journal_payload

    data = lender.origination_data
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
    for entry in lender.entries:
        store._insert_source_journal(entry)
    versions = json.dumps([[e.key, _hash(journal_payload(e))] for e in lender.entries], separators=(",", ":"))
    proof = data["proof"]
    record = (
        lender.endpoint_id,
        lender.row_id,
        proof["source_sha256"],
        lender.account_id,
        None,
        None,
        encoded,
        versions,
        reason,
        basis,
    )
    created = store.connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    physical = origination._insert_event_record(store, record, created)
    row = observation_ids(store.connection, (decode_source_allocation(lender.row_id),))[
        decode_source_allocation(lender.row_id)
    ]
    entry_id = entity_ids(store.connection, "journal", (lender.entries[0].key,))[lender.entries[0].key]
    store.connection.execute(
        "INSERT INTO LoanOriginationSourceUses VALUES (?,?,?,?)", (physical, entry_id, row, lender.gross_minor)
    )


def _apply_financial(store, prepared, cancelled):
    from parsetrail.core import clearing_allocations as clearing
    from parsetrail.core import origination, resolution
    from parsetrail.core.storage_journals import insert_journal

    value = prepared.preview
    links = []
    if value.action == "keep":
        return ()
    if value.entries:
        store._ensure_transfer_clearing()
    for entry in prepared.old_school_entries:
        check_cancelled(cancelled)
        inverse = store._retire_journal_entry(entry, reason=value.reason)
        links.extend(((entry.key, "retired"), (inverse, "reversal")))
    for original, row in prepared.ordinary_corrections:
        check_cancelled(cancelled)
        store._source_interpretation_mutating = True
        try:
            store._append_source_interpretation_action(original, row, "withdraw", value.basis_sha256, value.reason)
        finally:
            store._source_interpretation_mutating = False
        links.extend(((original.key, "retired"), (_inverse(original, value.reason).key, "reversal")))
    for old in prepared.origination_corrections:
        check_cancelled(cancelled)
        origination.withdraw(store, old.event_id, expected_version=old.version, reason=value.reason)
        links.extend((key, "retired") for key in old.entry_keys)
        links.extend((_inverse(store._journal_entry(key), value.reason).key, "reversal") for key in old.entry_keys)
    for lender in prepared.lenders:
        check_cancelled(cancelled)
        if lender.existing:
            from parsetrail.core.resolution import validate_history

            item = next(i for i in validate_history(store)[0] if i.id == lender.endpoint_id)
            links.extend((key, "reused") for key in item.entry_keys)
        elif lender.manifest is not None:
            store._loan_mutating = True
            try:
                key = store._loan_record(
                    lender.manifest,
                    reference="Reviewed source activity " + lender.row_id,
                    reason=value.reason,
                    basis=value.basis_sha256,
                )
                if key != lender.endpoint_id:
                    raise _error("loan_resolution_lender_changed")
            finally:
                store._loan_mutating = False
            links.extend((entry.key, "created") for entry in lender.entries)
        elif lender.origination_data is not None:
            store._origination_mutating = True
            try:
                _append_origination(store, lender, reason=value.reason, basis=value.basis_sha256)
            finally:
                store._origination_mutating = False
            links.extend((entry.key, "created") for entry in lender.entries)
    for bank in prepared.banks:
        check_cancelled(cancelled)
        if not bank.existing:
            key = resolution._append_prepared_leg(
                store, bank.movement, bank.entry, reason=value.reason, basis=value.basis_sha256
            )
            if key != bank.endpoint_id:
                raise _error("loan_resolution_bank_changed")
        links.append((bank.entry.key, "reused" if bank.existing else "created"))
    if value.action == "save":
        for ordinal, use in enumerate(value.selection.direct_school):
            check_cancelled(cancelled)
            store._category_for_posting(use.category_id)
            entry = clearing.school_entry(use, "review:" + value.request_id, ordinal, value.reason)
            insert_journal(store.connection, entry)
            links.append((entry.key, "direct_school"))
    return tuple(dict.fromkeys(links))


def _records(connection, query, args=()):
    cursor = connection.execute(query, args)
    columns = tuple(item[0] for item in cursor.description)
    return tuple(dict(zip(columns, row, strict=True)) for row in cursor)


def _row_references(connection):
    from parsetrail.core.financial_bindings import REFERENCE_SQL

    return dict(
        connection.execute(
            "WITH needed(row_id) AS (SELECT row_id FROM LoanResolutionMembers "
            "UNION SELECT loan_row_id FROM LoanSourceAssociations UNION SELECT related_row_id FROM LoanSourceAssociations "
            "UNION SELECT loan_row_id FROM ClearingAllocations UNION SELECT bank_row_id FROM ClearingAllocations "
            "UNION SELECT loan_row_id FROM LoanDirectSchoolUses UNION SELECT row_id FROM LoanResolutionResiduals) "
            "SELECT o.row_id,"
            + REFERENCE_SQL
            + " FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
            "WHERE o.row_id IN (SELECT row_id FROM needed)"
        )
    )


def _logical_record(store, identifier):
    """Exact normalized receipt input, with portable keys replacing local IDs."""
    from parsetrail.core import clearing_allocations as clearing

    connection = store.connection
    row = _records(connection, "SELECT * FROM LoanResolutionReviews WHERE review_id=?", (identifier,))[0]
    keys = dict(connection.execute("SELECT review_id,key FROM LoanResolutionReviews"))
    accounts = dict(connection.execute("SELECT id,key FROM Accounts"))
    refs = _row_references(connection)
    endpoint = clearing.endpoint_keys(connection)
    header = {
        key: value.hex() if type(value) is bytes else value
        for key, value in row.items()
        if key not in {"review_id", "record_sha256"}
    }
    header["prior_review_id"] = keys.get(row["prior_review_id"])
    header["base_review_id"] = keys.get(row["base_review_id"])
    header["focus_row_id"] = refs[row["focus_row_id"]]
    header["account_id"] = accounts[row["account_id"]]
    children = {}
    for table in (
        "LoanResolutionScopeAccounts",
        "LoanResolutionCoverage",
        "LoanResolutionMembers",
        "LoanSourceAssociations",
        "LoanDirectSchoolUses",
        "LoanResolutionEntryLinks",
        "LoanResolutionCorrections",
        "LoanResolutionResiduals",
    ):
        children[table] = []
        for child in _records(connection, f"SELECT * FROM {table} WHERE review_id=? ORDER BY ordinal", (identifier,)):
            child.pop("review_id")
            child.pop("use_id", None)
            for name in ("account_id", "category_id"):
                if name in child:
                    child[name] = accounts[child[name]]
            for name in ("row_id", "loan_row_id", "related_row_id"):
                if name in child:
                    child[name] = refs[child[name]]
            if "endpoint_id" in child:
                child["endpoint_id"] = endpoint.get(child["endpoint_id"])
            for name in ("entry_id", "original_entry_id"):
                if name in child:
                    key, digest = connection.execute(
                        "SELECT key,canonical_sha256 FROM JournalEntries WHERE entry_id=?", (child[name],)
                    ).fetchone()
                    child[name] = (key, digest.hex())
            if "source_id" in child:
                child["source_id"] = (
                    connection.execute(
                        "SELECT lower(hex(sha256)) FROM Sources WHERE id=?", (child["source_id"],)
                    ).fetchone()[0]
                    if child["source_id"] is not None
                    else None
                )
            if "extraction_id" in child:
                child["extraction_id"] = (
                    connection.execute(
                        "SELECT lower(hex(canonical_sha256)) FROM SourceExtractions WHERE id=?",
                        (child["extraction_id"],),
                    ).fetchone()[0]
                    if child["extraction_id"] is not None
                    else None
                )
            if "section_id" in child:
                section = child["section_id"]
                child["section_id"] = (
                    connection.execute(
                        "SELECT lower(hex(logical_id)) FROM SourceFactNodes WHERE node_id=?", (section,)
                    ).fetchone()[0]
                    if section is not None
                    else None
                )
            children[table].append(child)
    children["ClearingAllocations"] = []
    for child in _records(
        connection,
        "SELECT a.* FROM ClearingAllocations a JOIN ClearingAllocationSets t ON t.set_id=a.set_id "
        "WHERE t.review_id=? ORDER BY a.ordinal",
        (identifier,),
    ):
        child.pop("allocation_id")
        child.pop("set_id")
        child["outgoing_id"] = endpoint[child["outgoing_id"]]
        child["incoming_id"] = endpoint[child["incoming_id"]]
        child["loan_row_id"] = refs[child["loan_row_id"]]
        child["bank_row_id"] = refs[child["bank_row_id"]]
        children["ClearingAllocations"].append(child)
    return header, children


def _insert_review(store, prepared, links, *, acknowledged_sha256):
    from parsetrail.core import clearing_allocations as clearing
    from parsetrail.core import resolution

    value, connection = prepared.preview, store.connection
    all_source_keys = (
        *value.selection.loan_row_ids,
        *(a.related_row_id for a in value.selection.associations),
        *(a.bank_row_id for a in value.selection.allocations),
    )
    decoded = {key: decode_source_allocation(key) for key in all_source_keys}
    physical_rows = observation_ids(connection, decoded.values(), current=value.action == "save")
    row_ids = {key: physical_rows[ref] for key, ref in decoded.items()}
    accounts = entity_ids(
        connection,
        "account",
        (
            *value.scope.account_ids,
            *(c.account_id for c in value.coverage),
            *(use.category_id for use in value.selection.direct_school),
            *(lender.account_id for lender in prepared.lenders),
        ),
    )
    prior_id = (
        connection.execute(
            "SELECT review_id FROM LoanResolutionReviews WHERE key=?", (prepared.previous.review_id,)
        ).fetchone()[0]
        if prepared.previous
        else None
    )
    base_id = (
        connection.execute(
            "SELECT review_id FROM LoanResolutionReviews WHERE key=?", (prepared.previous_base_id,)
        ).fetchone()[0]
        if prepared.previous_base_id
        else None
    )
    if value.action == "save":
        base_id = None
    created = connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    key = "review:" + value.request_id
    # Header and children are inserted under the same write lock. The immutable
    # final digest is computed from the proposed normalized rows in a savepoint,
    # then the exact same insert is performed once with that digest.
    header_values = (
        key,
        prior_id,
        base_id,
        value.action,
        row_ids[value.selection.loan_row_ids[0]],
        accounts[prepared.lenders[0].account_id],
        RULE,
        value.reason,
        value.scope.start.isoformat(),
        value.scope.end.isoformat(),
        int(value.scope.all_accounts),
        digest_bytes(value.evidence_sha256),
        digest_bytes(acknowledged_sha256),
        value.basis_sha256,
        digest_bytes(value.profile_sha256),
        digest_bytes(_hash(value.preferences)),
        authorization_generation(connection) or "",
        value.request_id,
        digest_bytes(value.request_sha256),
        digest_bytes(value.preview_sha256),
    )

    def insert(checksum):
        return connection.execute(
            "INSERT INTO LoanResolutionReviews(key,prior_review_id,base_review_id,action,focus_row_id,account_id,rule,reason,"
            "start_date,end_date,all_accounts,evidence_sha256,acknowledged_evidence_sha256,request_basis,profile_sha256,"
            "preferences_sha256,authorization_generation,request_id,request_sha256,preview_sha256,record_sha256,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING review_id",
            (*header_values, digest_bytes(checksum), created),
        ).fetchone()[0]

    def children(identifier):
        connection.executemany(
            "INSERT INTO LoanResolutionScopeAccounts VALUES (?,?,?)",
            ((identifier, ordinal, accounts[a]) for ordinal, a in enumerate(value.scope.account_ids)),
        )
        for ordinal, coverage in enumerate(value.coverage):
            source_id = (
                connection.execute(
                    "SELECT id FROM Sources WHERE sha256=?", (digest_bytes(coverage.source_sha256),)
                ).fetchone()[0]
                if coverage.source_sha256
                else None
            )
            extraction_id = (
                connection.execute(
                    "SELECT id FROM SourceExtractions WHERE source_id=? AND canonical_sha256=?",
                    (source_id, digest_bytes(coverage.extraction_sha256)),
                ).fetchone()[0]
                if coverage.extraction_sha256
                else None
            )
            section_id = None
            if coverage.section_id:
                try:
                    logical = decode_source_allocation(coverage.section_id).logical_id
                except ValueError:
                    logical = coverage.section_id
                section_id = connection.execute(
                    "SELECT node_id FROM SourceFactNodes WHERE extraction_id=? AND logical_id=?",
                    (extraction_id, digest_bytes(logical)),
                ).fetchone()[0]
            connection.execute(
                "INSERT INTO LoanResolutionCoverage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    identifier,
                    ordinal,
                    accounts[coverage.account_id],
                    coverage.state,
                    source_id,
                    extraction_id,
                    section_id,
                    coverage.start.isoformat() if coverage.start else None,
                    coverage.end.isoformat() if coverage.end else None,
                    coverage.start_provenance,
                    coverage.end_provenance,
                    coverage.note,
                ),
            )
        lender_accounts = {lender.row_id: accounts[lender.account_id] for lender in prepared.lenders}
        connection.executemany(
            "INSERT INTO LoanResolutionMembers VALUES (?,?,?,?)",
            (
                (identifier, ordinal, row_ids[row], lender_accounts[row])
                for ordinal, row in enumerate(value.selection.loan_row_ids)
            ),
        )
        if value.action == "save":
            connection.executemany(
                "INSERT INTO LoanSourceAssociations VALUES (?,?,?,?,?)",
                (
                    (identifier, ordinal, row_ids[a.loan_row_id], row_ids[a.related_row_id], a.reason)
                    for ordinal, a in enumerate(value.selection.associations)
                ),
            )
            endpoint_keys = tuple(
                dict.fromkeys(
                    (
                        *[lender.endpoint_id for lender in prepared.lenders if lender.endpoint_id],
                        *[b.endpoint_id for b in prepared.banks],
                    )
                )
            )
            endpoints = resolution.endpoint_ids(store, endpoint_keys, create=True) if endpoint_keys else {}
            current = {item.id: item for item in resolution.validate_history(store)[0]}
            lender_map, bank_map = (
                {lender.row_id: lender for lender in prepared.lenders},
                {b.row_id: b for b in prepared.banks},
            )
            if value.selection.allocations:
                set_id = connection.execute(
                    "INSERT INTO ClearingAllocationSets(review_id) VALUES (?) RETURNING set_id", (identifier,)
                ).fetchone()[0]
                for ordinal, a in enumerate(value.selection.allocations):
                    lender, bank = lender_map[a.loan_row_id], bank_map[a.bank_row_id]
                    outgoing, incoming = (
                        (lender.endpoint_id, bank.endpoint_id)
                        if lender.direction == "outgoing"
                        else (bank.endpoint_id, lender.endpoint_id)
                    )
                    connection.execute(
                        "INSERT INTO ClearingAllocations(set_id,ordinal,outgoing_id,incoming_id,amount_minor,currency,"
                        "outgoing_version,incoming_version,loan_row_id,bank_row_id) VALUES (?,?,?,?,?,'USD',?,?,?,?)",
                        (
                            set_id,
                            ordinal,
                            endpoints[outgoing],
                            endpoints[incoming],
                            a.amount_minor,
                            current[outgoing].version,
                            current[incoming].version,
                            row_ids[a.loan_row_id],
                            row_ids[a.bank_row_id],
                        ),
                    )
            for ordinal, use in enumerate(value.selection.direct_school):
                lender = lender_map[use.loan_row_id]
                entry = clearing.school_entry(use, key, ordinal, value.reason)
                entry_id = entity_ids(connection, "journal", (entry.key,))[entry.key]
                connection.execute(
                    "INSERT INTO LoanDirectSchoolUses(review_id,ordinal,endpoint_id,endpoint_version,loan_row_id,"
                    "category_id,amount_minor,currency,accounting_date,date_provenance,reference,note,entry_id) "
                    "VALUES (?,?,?,?,?,?,?,'USD',?,'assumed',?,?,?)",
                    (
                        identifier,
                        ordinal,
                        endpoints[lender.endpoint_id],
                        current[lender.endpoint_id].version,
                        row_ids[use.loan_row_id],
                        accounts[use.category_id],
                        use.amount_minor,
                        use.accounting_date.isoformat(),
                        use.reference,
                        use.note,
                        entry_id,
                    ),
                )
        journal_ids = entity_ids(connection, "journal", (entry for entry, _role in links))
        connection.executemany(
            "INSERT INTO LoanResolutionEntryLinks VALUES (?,?,?,?)",
            ((identifier, ordinal, journal_ids[entry], role) for ordinal, (entry, role) in enumerate(links)),
        )
        correction_ids = entity_ids(connection, "journal", value.selection.correct_entry_keys)
        connection.executemany(
            "INSERT INTO LoanResolutionCorrections VALUES (?,?,?)",
            (
                (identifier, ordinal, correction_ids[entry])
                for ordinal, entry in enumerate(value.selection.correct_entry_keys)
            ),
        )
        endpoint_ids = {key: physical for physical, key in clearing.endpoint_keys(connection).items()}
        connection.executemany(
            "INSERT INTO LoanResolutionResiduals VALUES (?,?,?,?,?,?,?,?,?)",
            (
                (
                    identifier,
                    ordinal,
                    row_ids[r.row_id],
                    endpoint_ids.get(r.endpoint_id),
                    r.gross_minor,
                    r.allocated_minor,
                    r.remaining_minor,
                    r.direction,
                    r.status,
                )
                for ordinal, r in enumerate(value.residuals)
            ),
        )
        if prepared.previous_base_id and value.action in {"save", "withdraw"}:
            old_id = connection.execute(
                "SELECT review_id FROM LoanResolutionReviews WHERE key=?", (prepared.previous_base_id,)
            ).fetchone()[0]
            connection.execute("INSERT INTO LoanResolutionRetirements VALUES (?,?)", (old_id, identifier))
            connection.execute(
                "INSERT INTO ClearingAllocationSetActions SELECT set_id,? FROM ClearingAllocationSets WHERE review_id=?",
                (identifier, old_id),
            )

    connection.execute("SAVEPOINT guided_loan_receipt")
    try:
        identifier = insert("0" * 64)
        children(identifier)
        checksum = _hash(_logical_record(store, identifier))
    finally:
        connection.execute("ROLLBACK TO guided_loan_receipt")
        connection.execute("RELEASE guided_loan_receipt")
        invalidate_snapshot(connection)
    identifier = insert(checksum)
    children(identifier)
    if _hash(_logical_record(store, identifier)) != checksum:
        raise _error("loan_resolution_receipt_changed")
    return key


def post(store, value, *, cancelled=None):
    from parsetrail.core.clearing_allocations import validate_allocation_history
    from parsetrail.core.loan_resolution_reads import resolution_basis
    from parsetrail.core.transfer_batch import profile_identity

    store._require_writable()
    if (
        type(value) is not LoanResolutionPreview
        or value.preview_sha256 != preview_digest(value)
        or value.action not in {"save", "withdraw", "keep"}
    ):
        raise _error("loan_resolution_preview_invalid")
    with transaction_scope(store, write=True):
        check_cancelled(cancelled)
        if value.profile_sha256 != profile_identity(store):
            raise _error("loan_resolution_profile_changed")
        prior = request_status(store, value.request_id)
        if prior is not None:
            row = store.connection.execute(
                "SELECT preview_sha256,preferences_sha256 FROM LoanResolutionReviews WHERE request_id=?",
                (value.request_id,),
            ).fetchone()
            if row != (digest_bytes(value.preview_sha256), digest_bytes(_hash(value.preferences))):
                raise _error("loan_resolution_request_changed")
            check_cancelled(cancelled)
            return replace(prior, already_saved=True)
        prepared = _prepare(
            store,
            value.selection,
            scope=value.scope,
            preferences=value.preferences,
            expected_basis_sha256=value.basis_sha256,
            reason=value.reason,
            action=value.action,
            cancelled=cancelled,
        )
        if prepared.preview != value:
            raise _error("loan_resolution_preview_changed")
        with _mutation(store):
            invalidate_snapshot(store.connection)
            links = _apply_financial(store, prepared, cancelled)
            acknowledged, _coverage = resolution_basis(
                store, value.scope, value.selection.loan_row_ids, value.preferences
            )
            _insert_review(store, prepared, links, acknowledged_sha256=acknowledged)
        validate_allocation_history(store)
        validate_review_history(store)
        store._validate_current_financial_state()
        check_cancelled(cancelled)
        result = request_status(store, value.request_id)
        if result is None:
            raise _error("loan_resolution_receipt_missing")
        return result


def _load_reviews(store, *, validate=False):
    from parsetrail.core import clearing_allocations as clearing

    connection = store.connection
    headers = _records(connection, "SELECT * FROM LoanResolutionReviews ORDER BY review_id")
    if not headers:
        return ()
    refs = _row_references(connection)
    accounts = dict(connection.execute("SELECT id,key FROM Accounts"))
    keys = {row["review_id"]: row["key"] for row in headers}
    endpoint_keys = clearing.endpoint_keys(connection)
    descendants = {row["prior_review_id"] for row in headers if row["prior_review_id"] is not None}
    retired = dict(connection.execute("SELECT review_id,by_review_id FROM LoanResolutionRetirements"))
    saved, result = {}, []
    for header in headers:
        identifier = header["review_id"]
        prior = next((r for r in result if r.review_id == keys.get(header["prior_review_id"])), None)
        members = tuple(
            refs[row[0]]
            for row in connection.execute(
                "SELECT row_id FROM LoanResolutionMembers WHERE review_id=? ORDER BY ordinal", (identifier,)
            )
        )
        scope = LoanResolutionScope(
            tuple(
                accounts[row[0]]
                for row in connection.execute(
                    "SELECT account_id FROM LoanResolutionScopeAccounts WHERE review_id=? ORDER BY ordinal",
                    (identifier,),
                )
            ),
            date.fromisoformat(header["start_date"]),
            date.fromisoformat(header["end_date"]),
            bool(header["all_accounts"]),
        )
        coverage = []
        for row in connection.execute(
            "SELECT a.key,c.state,lower(hex(s.sha256)),lower(hex(x.canonical_sha256)),lower(hex(n.logical_id)),"
            "c.start_date,c.end_date,c.start_provenance,c.end_provenance,c.note FROM LoanResolutionCoverage c "
            "JOIN Accounts a ON a.id=c.account_id LEFT JOIN Sources s ON s.id=c.source_id "
            "LEFT JOIN SourceExtractions x ON x.id=c.extraction_id LEFT JOIN SourceFactNodes n ON n.node_id=c.section_id "
            "WHERE c.review_id=? ORDER BY c.ordinal",
            (identifier,),
        ):
            account, state, source, extraction, section, start, end, sp, ep, note = row
            coverage.append(
                LoanCoverageBasis(
                    account,
                    state,
                    source or None,
                    extraction or None,
                    section or None,
                    date.fromisoformat(start) if start else None,
                    date.fromisoformat(end) if end else None,
                    sp,
                    ep,
                    note,
                )
            )
        if header["action"] == "save":
            associations = tuple(
                LoanAssociationSelection(refs[loan], refs[related], reason)
                for loan, related, reason in connection.execute(
                    "SELECT loan_row_id,related_row_id,reason FROM LoanSourceAssociations WHERE review_id=? ORDER BY ordinal",
                    (identifier,),
                )
            )
            allocations = tuple(
                LoanClearingSelection(refs[loan], refs[bank], amount)
                for loan, bank, amount in connection.execute(
                    "SELECT a.loan_row_id,a.bank_row_id,a.amount_minor FROM ClearingAllocations a "
                    "JOIN ClearingAllocationSets t ON t.set_id=a.set_id WHERE t.review_id=? ORDER BY a.ordinal",
                    (identifier,),
                )
            )
            school = tuple(
                LoanDirectSchoolSelection(
                    refs[loan], accounts[category], amount, reference, note, date.fromisoformat(day)
                )
                for loan, category, amount, reference, note, day in connection.execute(
                    "SELECT loan_row_id,category_id,amount_minor,reference,note,accounting_date FROM LoanDirectSchoolUses "
                    "WHERE review_id=? ORDER BY ordinal",
                    (identifier,),
                )
            )
            corrections = tuple(
                row[0]
                for row in connection.execute(
                    "SELECT j.key FROM LoanResolutionCorrections c JOIN JournalEntries j ON j.entry_id=c.original_entry_id "
                    "WHERE c.review_id=? ORDER BY c.ordinal",
                    (identifier,),
                )
            )
            selection = LoanResolutionSelection(
                members,
                associations,
                allocations,
                school,
                corrections,
                prior.review_id if prior else None,
                prior.version if prior else None,
            )
            saved[identifier] = selection
        else:
            if header["base_review_id"] not in saved or prior is None:
                raise _error("loan_resolution_history_integrity")
            selection = replace(
                saved[header["base_review_id"]],
                correct_entry_keys=(),
                replace_review_id=prior.review_id,
                expected_review_version=prior.version,
            )
        entries = tuple(
            row[0]
            for row in connection.execute(
                "SELECT j.key FROM LoanResolutionEntryLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id "
                "WHERE l.review_id=? ORDER BY l.ordinal",
                (identifier,),
            )
        )
        residuals = _residuals(store, identifier, refs, endpoint_keys)
        status = (
            "superseded"
            if identifier in descendants
            else "withdrawn"
            if header["action"] == "withdraw"
            else "fully_allocated"
            if residuals and all(r.remaining_minor == 0 for r in residuals)
            else "incomplete"
        )
        review = LoanResolutionReview(
            header["key"],
            keys.get(header["prior_review_id"]),
            header["action"],
            refs[header["focus_row_id"]],
            selection,
            scope,
            tuple(coverage),
            header["evidence_sha256"].hex(),
            header["acknowledged_evidence_sha256"].hex(),
            header["reason"],
            header["record_sha256"].hex(),
            header["created_at"],
            header["request_id"],
            status,
            entries,
        )
        if validate:
            try:
                _selection(selection)
                if (
                    header["rule"] != RULE
                    or not members
                    or members != selection.loan_row_ids
                    or refs[header["focus_row_id"]] != members[0]
                    or _text(header["reason"]) != header["reason"]
                    or scope.start > scope.end
                    or header["all_accounts"] not in (0, 1)
                    or header["record_sha256"].hex() != _hash(_logical_record(store, identifier))
                    or header["key"] != "review:" + header["request_id"]
                    or header["request_id"] != "loan-resolution:" + header["request_sha256"].hex()
                    or header["request_sha256"].hex()
                    != _hash(
                        [
                            RULE,
                            header["action"],
                            selection,
                            scope,
                            header["preferences_sha256"].hex(),
                            header["request_basis"],
                            header["profile_sha256"].hex(),
                            header["reason"],
                        ]
                    )
                ):
                    raise ValueError
                if prior and prior.focus_row_id != review.focus_row_id:
                    raise ValueError
                if header["action"] != "save" and (
                    header["base_review_id"] not in saved or header["base_review_id"] >= identifier
                ):
                    raise ValueError
                for c in coverage:
                    if c.account_id not in scope.account_ids or c.start and c.end and c.start > c.end:
                        raise ValueError
                if header["action"] == "save" and header["prior_review_id"] is not None:
                    base_id = header["prior_review_id"]
                    lookup = {r["review_id"]: r for r in headers}
                    while lookup[base_id]["action"] != "save":
                        base_id = lookup[base_id]["base_review_id"]
                    if retired.get(base_id) != identifier:
                        raise ValueError
                if header["action"] == "withdraw" and retired.get(header["base_review_id"]) != identifier:
                    raise ValueError
            except (TypeError, ValueError, KeyError):
                raise _error("loan_resolution_history_integrity") from None
        result.append(review)
    if validate:
        known = {r["review_id"] for r in headers}
        if any(old not in known or new not in known for old, new in retired.items()):
            raise _error("loan_resolution_history_integrity")
        lookup = {r["review_id"]: r for r in headers}
        for old, new in retired.items():
            successor = lookup[new]
            ancestor = successor["prior_review_id"]
            while ancestor is not None and lookup[ancestor]["action"] == "keep":
                ancestor = lookup[ancestor]["base_review_id"]
            if lookup[old]["action"] != "save" or successor["action"] not in {"save", "withdraw"} or ancestor != old:
                raise _error("loan_resolution_history_integrity")
        created_links = {
            r[0]
            for r in connection.execute(
                "SELECT j.key FROM LoanResolutionEntryLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id "
                "JOIN LoanResolutionReviews r ON r.review_id=l.review_id WHERE l.role='created' AND r.action='save'"
            )
        }
        for (key,) in connection.execute(
            "SELECT j.key FROM LoanOriginationEvents o JOIN OriginationTransferEntries m ON m.event_id=o.event_id "
            "JOIN JournalEntries j ON j.entry_id=m.entry_id WHERE json_extract(o.manifest,'$.resolution_rule')=?",
            (RULE,),
        ):
            if key not in created_links:
                raise _error("loan_resolution_funding_owner_invalid")
    return tuple(result)


def _residuals(store, identifier, refs=None, endpoint_keys=None):
    from parsetrail.core.clearing_allocations import endpoint_keys as read_endpoint_keys

    refs = refs if refs is not None else _row_references(store.connection)
    endpoint_keys = endpoint_keys if endpoint_keys is not None else read_endpoint_keys(store.connection)
    return tuple(
        LoanResolutionResidual(refs[row], endpoint_keys.get(endpoint), gross, used, remaining, direction, status)
        for row, endpoint, gross, used, remaining, direction, status in store.connection.execute(
            "SELECT row_id,endpoint_id,gross_minor,allocated_minor,remaining_minor,direction,status "
            "FROM LoanResolutionResiduals WHERE review_id=? ORDER BY ordinal",
            (identifier,),
        )
    )


def history(store, *, loan_row_id=None):
    with transaction_scope(store):
        records = store._read_snapshot_cached("guided_loan_review_history", lambda: _load_reviews(store))
        return tuple(r for r in records if loan_row_id is None or loan_row_id in r.selection.loan_row_ids)


def validate_review_history(store):
    with transaction_scope(store):
        return store._read_snapshot_cached(
            "validated_guided_loan_review_history", lambda: _load_reviews(store, validate=True)
        )


def request_status(store, request_id):
    with transaction_scope(store):
        if type(request_id) is not str or not request_id.startswith("loan-resolution:"):
            raise _error("loan_resolution_request_invalid")
        found = store.connection.execute(
            "SELECT review_id FROM LoanResolutionReviews WHERE request_id=?", (request_id,)
        ).fetchone()
        if found is None:
            return None
        records = validate_review_history(store)
        review = next(r for r in records if r.request_id == request_id)
        return LoanResolutionResult(
            review.review_id,
            review.version,
            review.request_id,
            review.entry_keys,
            _residuals(store, found[0]),
            review.status,
        )


def _action_preview(
    store, review_id, *, expected_version, expected_basis_sha256, preferences, reason, action, cancelled=None
):
    with transaction_scope(store):
        old = next((r for r in history(store) if r.review_id == review_id), None)
        if old is None or old.version != expected_version:
            raise _error("loan_resolution_review_changed")
        selected = replace(
            old.selection, correct_entry_keys=(), replace_review_id=review_id, expected_review_version=expected_version
        )
        return _prepare(
            store,
            selected,
            scope=old.scope,
            preferences=preferences,
            expected_basis_sha256=expected_basis_sha256,
            reason=reason,
            action=action,
            cancelled=cancelled,
        ).preview


def preview_withdraw(store, review_id, *, expected_version, expected_basis_sha256, preferences, reason, cancelled=None):
    return _action_preview(
        store,
        review_id,
        expected_version=expected_version,
        expected_basis_sha256=expected_basis_sha256,
        preferences=preferences,
        reason=reason,
        action="withdraw",
        cancelled=cancelled,
    )


def preview_keep(store, review_id, *, expected_version, expected_basis_sha256, preferences, reason, cancelled=None):
    return _action_preview(
        store,
        review_id,
        expected_version=expected_version,
        expected_basis_sha256=expected_basis_sha256,
        preferences=preferences,
        reason=reason,
        action="keep",
        cancelled=cancelled,
    )


def keep(store, review_id, *, expected_version, expected_basis_sha256, preferences, reason, cancelled=None):
    return post(
        store,
        preview_keep(
            store,
            review_id,
            expected_version=expected_version,
            expected_basis_sha256=expected_basis_sha256,
            preferences=preferences,
            reason=reason,
            cancelled=cancelled,
        ),
        cancelled=cancelled,
    )


def withdraw(store, review_id, *, expected_version, expected_basis_sha256, preferences, reason, cancelled=None):
    return post(
        store,
        preview_withdraw(
            store,
            review_id,
            expected_version=expected_version,
            expected_basis_sha256=expected_basis_sha256,
            preferences=preferences,
            reason=reason,
            cancelled=cancelled,
        ),
        cancelled=cancelled,
    )
