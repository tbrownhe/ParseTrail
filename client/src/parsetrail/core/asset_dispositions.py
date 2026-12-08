"""Finite confirmed tangible ownership/disposition, distinct from source evidence.

All mutations share the profile's owned transaction. Revisions retain normalized
facts and exact journal links; routine event reads never open retained originals.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass, replace
from datetime import date

from parsetrail.core.asset_disposition_types import (
    AssetAttribution,
    AssetDispositionValue,
    AssetEvent,
    AssetEventAsset,
    AssetEventEffect,
    AssetEventPreview,
    AssetEventRequest,
    AssetEventResult,
    AssetEventsSnapshot,
    AssetReceiptCandidate,
    AssetReceiptSelection,
    EstimatedNetWorthRow,
    EstimatedNetWorthSnapshot,
)
from parsetrail.core.ledger import Allocation, JournalEntry, Observation, Posting, validate_entry
from parsetrail.core.read_indexes import snapshot_read
from parsetrail.core.resolution import error, now
from parsetrail.core.storage_ids import entity_ids
from parsetrail.core.transactions import transaction_scope

KINDS = frozenset({"gift", "sale", "theft", "total_loss", "gift_given", "retirement"})
NONCASH_END_KINDS = frozenset({"gift_given", "retirement"})
DISPOSITION_PURPOSES = {
    "sale": "sale_cost",
    "theft": "asset_loss",
    "total_loss": "asset_loss",
    "gift_given": "gift_disposition",
    "retirement": "asset_retirement",
}
ACCOUNTS = {
    "sale_cost": ("internal:asset-sale-cost:USD", "Noncash sale carrying cost", "expense"),
    "asset_loss": ("internal:asset-loss:USD", "Noncash asset loss", "expense"),
    "sale_proceeds": ("internal:asset-sale-proceeds:USD", "Sale proceeds", "income"),
    "insurance_recovery": ("internal:insurance-recovery:USD", "Insurance recovery", "income"),
    "gift_disposition": ("internal:asset-gift-disposition:USD", "Noncash gift carrying cost", "expense"),
    "asset_retirement": ("internal:asset-retirement:USD", "Noncash asset retirement", "expense"),
}
MAX_ASSETS = 100
MAX_RECEIPTS = 200
MAX_ATTRIBUTIONS = 1000


def _canonical(value):
    if is_dataclass(value):
        return _canonical(asdict(value))
    if type(value) is date:
        return value.isoformat()
    if type(value) is bytes:
        return value.hex()
    if isinstance(value, dict):
        return {key: _canonical(part) for key, part in value.items()}
    if isinstance(value, (tuple, list)):
        return [_canonical(part) for part in value]
    return value


def _hash(value):
    return hashlib.sha256(json.dumps(_canonical(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _basis(store):
    return _hash(tuple(store.connection.execute("SELECT profile_id,commit_revision FROM ProfileState")))


@snapshot_read
def history(store):
    """All immutable revisions, with superseded state projected explicitly."""
    with transaction_scope(store):
        rows = store.connection.execute(
            "SELECT revision_id,event_id,prior_revision_id,kind,name,event_date,reason,status,claim_status,insurer,"
            "claim_reference,expected_compensation_minor,gift_value_revision_id,lower(hex(record_sha256)) "
            "FROM AssetEventRevisions ORDER BY revision_id"
        ).fetchall()
        if not rows:
            return ()
        raw_records = {
            row[0]: row
            for row in store.connection.execute(
                "SELECT revision_id,event_id,prior_revision_id,kind,name,event_date,reason,status,claim_status,insurer,"
                "claim_reference,expected_compensation_minor,gift_value_revision_id,request_sha256,created_at FROM AssetEventRevisions ORDER BY revision_id"
            )
        }
        raw_children = []
        for table, order in (
            ("AssetEventAssets", "account_id"),
            ("AssetEventReceipts", "ordinal"),
            ("AssetEventAttributions", "ordinal"),
            ("AssetEventJournalLinks", "entry_id"),
        ):
            grouped = {}
            for raw in store.connection.execute(f"SELECT * FROM {table} ORDER BY revision_id,{order}"):
                grouped.setdefault(raw[0], []).append(raw)
            raw_children.append(grouped)
        claim_choices = dict(store.connection.execute("SELECT revision_id,has_claim FROM AssetEventClaimChoices"))
        assets, receipts, attributions, links = {}, {}, {}, {}
        for revision, account, name, day, amount, complete, key in store.connection.execute(
            "SELECT v.revision_id,a.key,a.name,v.effective_date,v.carrying_minor,v.cost_complete,j.key "
            "FROM AssetEventAssets v JOIN Accounts a ON a.id=v.account_id "
            "LEFT JOIN JournalEntries j ON j.entry_id=v.entry_id ORDER BY v.revision_id,v.account_id"
        ):
            assets.setdefault(revision, []).append(
                AssetEventAsset(account, name, date.fromisoformat(day), amount, bool(complete), key)
            )
        from parsetrail.core.financial_bindings import REFERENCE_SQL

        bank_ids = (
            dict(
                store.connection.execute(
                    "SELECT o.row_id,"
                    + REFERENCE_SQL
                    + " FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id WHERE o.row_id IN (SELECT row_id FROM AssetEventReceipts WHERE row_id IS NOT NULL)"
                )
            )
            if rows
            else {}
        )
        endpoint_keys = (
            dict(
                store.connection.execute(
                    "SELECT ep.id,COALESCE(u.key,l.key,o.key) FROM ResolutionEndpoints ep LEFT JOIN UnresolvedTransferLegs u ON u.event_id=ep.unresolved_event_id LEFT JOIN LoanEvents l ON l.event_id=ep.loan_event_id LEFT JOIN LoanOriginationEvents o ON o.event_id=ep.origination_event_id WHERE ep.id IN (SELECT endpoint_id FROM AssetEventReceipts WHERE endpoint_id IS NOT NULL)"
                )
            )
            if rows
            else {}
        )
        loan_sources = (
            dict(
                store.connection.execute(
                    "SELECT DISTINCT r.endpoint_id,"
                    + REFERENCE_SQL
                    + " FROM AssetEventReceipts r JOIN LoanSourceUses u ON u.entry_id=r.entry_id JOIN SourceObservations o ON o.row_id=u.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id WHERE r.kind='loan'"
                )
            )
            if rows
            else {}
        )
        for (
            revision,
            _ordinal,
            kind,
            row_id,
            endpoint,
            account,
            name,
            day,
            amount,
            description,
            entry,
            principal,
            interest,
            funding,
        ) in store.connection.execute(
            "SELECT r.revision_id,r.ordinal,r.kind,r.row_id,r.endpoint_id,a.key,a.name,r.accounting_date,r.amount_minor,"
            "r.description,j.key,r.principal_minor,r.interest_minor,fj.key FROM AssetEventReceipts r "
            "JOIN Accounts a ON a.id=r.account_id JOIN JournalEntries j ON j.entry_id=r.entry_id "
            "LEFT JOIN JournalEntries fj ON fj.entry_id=r.funding_entry_id ORDER BY r.revision_id,r.ordinal"
        ):
            identity = bank_ids[row_id] if kind == "bank" else endpoint_keys[endpoint]
            receipts.setdefault(revision, []).append(
                AssetReceiptCandidate(
                    kind,
                    identity,
                    account,
                    name,
                    date.fromisoformat(day),
                    amount,
                    description,
                    entry,
                    bank_ids.get(row_id) if kind == "bank" else loan_sources.get(endpoint),
                    principal,
                    interest,
                    funding,
                )
            )
        for revision, _ordinal, receipt_ordinal, account, purpose, amount in store.connection.execute(
            "SELECT t.revision_id,t.ordinal,t.receipt_ordinal,a.key,t.purpose,t.amount_minor FROM AssetEventAttributions t "
            "LEFT JOIN Accounts a ON a.id=t.account_id ORDER BY t.revision_id,t.ordinal"
        ):
            receipt = receipts[revision][receipt_ordinal]
            attributions.setdefault(revision, []).append(AssetAttribution(receipt.identity, amount, account, purpose))
        for revision, key in store.connection.execute(
            "SELECT l.revision_id,j.key FROM AssetEventJournalLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id ORDER BY l.revision_id,l.entry_id"
        ):
            links.setdefault(revision, []).append(key)
        gift_values = {
            r[0]: r[1:]
            for r in store.connection.execute(
                "SELECT revision_id,amount_minor,value_date,annual_rate_basis_points,reason FROM TangibleAssetValues"
            )
        }
        latest, result = {}, []
        for row in rows:
            (
                revision,
                event,
                prior,
                kind,
                name,
                day,
                reason,
                status,
                claim,
                insurer,
                reference,
                expected,
                value_revision,
                version,
            ) = row
            proof_children = [group.get(revision, []) for group in raw_children]
            if revision in claim_choices:
                proof_children.append([(revision, claim_choices[revision])])
            if prior != latest.get(event) or version != _hash([raw_records[revision], proof_children]):
                raise error("asset_event_history_integrity")
            latest[event] = revision
            value, value_day, rate, value_reason = gift_values.get(value_revision, (None, None, None, ""))
            result.append(
                AssetEvent(
                    event,
                    revision,
                    kind,
                    name,
                    date.fromisoformat(day),
                    reason,
                    version,
                    status,
                    claim,
                    insurer,
                    reference,
                    expected,
                    tuple(assets.get(revision, ())),
                    tuple(receipts.get(revision, ())),
                    tuple(attributions.get(revision, ())),
                    value_revision,
                    value,
                    date.fromisoformat(value_day) if value_day else None,
                    rate,
                    tuple(links.get(revision, ())),
                    value_reason,
                    bool(claim_choices[revision]) if revision in claim_choices else None,
                )
            )
        return tuple(
            replace(event, status="superseded") if latest[event.event_id] != event.revision_id else event
            for event in result
        )


def current_events(store):
    return tuple(event for event in history(store) if event.status == "active")


def snapshot(store, *, event_id=None):
    with transaction_scope(store):
        events = tuple(
            event
            for event in history(store)
            if event.status != "superseded" and (event_id is None or event.event_id == event_id)
        )
        return AssetEventsSnapshot(
            events,
            tuple(a for a in store.active_financial_accounts() if a.product_type == "tangible_asset"),
            _basis(store),
        )


def _valid_request(request, *, require_claim_choice=True):
    from parsetrail.core.profile_store import FinancialAccount

    if (
        type(request) is not AssetEventRequest
        or type(request.kind) is not str
        or request.kind not in KINDS
        or type(request.event_date) is not date
    ):
        raise error("asset_event_request_invalid")
    if any(
        type(value) is not str or not value.strip() or len(value) > bound
        for value, bound in ((request.name, 200), (request.reason, 500))
    ):
        raise error("asset_event_name_reason_required")
    if (
        type(request.asset_account_ids) is not tuple
        or len(request.asset_account_ids) > MAX_ASSETS
        or len(set(request.asset_account_ids)) != len(request.asset_account_ids)
        or any(type(key) is not str or not key for key in request.asset_account_ids)
    ):
        raise error("asset_event_assets_invalid")
    if request.event_id is not None and (
        type(request.event_id) is not int or request.event_id <= 0 or type(request.expected_version) is not str
    ):
        raise error("asset_event_version_required")
    if request.claim_status not in {None, "open", "settled", "disputed"} or any(
        type(value) is not str or len(value) > 200 for value in (request.insurer, request.claim_reference)
    ):
        raise error("asset_claim_metadata_invalid")
    if request.expected_compensation_minor is not None and (
        type(request.expected_compensation_minor) is not int or not 0 <= request.expected_compensation_minor < 2**63
    ):
        raise error("asset_claim_amount_invalid")
    if request.has_claim is not None and type(request.has_claim) is not bool:
        raise error("asset_claim_choice_invalid")
    if request.kind in {"theft", "total_loss"}:
        if require_claim_choice and request.has_claim is None:
            raise error("asset_claim_choice_required")
        if request.has_claim is False and (
            request.claim_status is not None
            or request.insurer
            or request.claim_reference
            or request.expected_compensation_minor is not None
            or request.receipts
        ):
            raise error("asset_no_claim_conflicts_with_insurance")
    elif request.has_claim is not None:
        raise error("asset_claim_not_applicable")
    if request.kind not in {"theft", "total_loss"} and (
        request.claim_status is not None
        or request.insurer
        or request.claim_reference
        or request.expected_compensation_minor is not None
    ):
        raise error("asset_claim_not_applicable")
    if (
        type(request.receipts) is not tuple
        or len(request.receipts) > MAX_RECEIPTS
        or any(
            type(value) is not AssetReceiptSelection
            or value.kind not in {"bank", "loan"}
            or type(value.identity) is not str
            or not value.identity
            for value in request.receipts
        )
        or len(set(request.receipts)) != len(request.receipts)
    ):
        raise error("asset_receipts_invalid")
    if (
        type(request.attributions) is not tuple
        or len(request.attributions) > MAX_ATTRIBUTIONS
        or any(
            type(value) is not AssetAttribution
            or type(value.amount_minor) is not int
            or not 0 < value.amount_minor < 2**63
            or type(value.purpose) is not str
            or len(value.purpose) > 200
            for value in request.attributions
        )
    ):
        raise error("asset_attributions_invalid")
    if request.kind in NONCASH_END_KINDS and (
        not request.asset_account_ids or request.receipts or request.attributions
    ):
        raise error("asset_noncash_ownership_end_requires_assets_no_receipts")
    if request.kind == "gift":
        if (
            request.receipts
            or request.attributions
            or len(request.asset_account_ids) + (request.new_asset is not None) != 1
        ):
            raise error("asset_gift_one_asset_no_payment")
    elif (
        request.new_asset is not None
        or request.gift_value_minor is not None
        or request.gift_annual_rate_basis_points is not None
        or request.gift_value_date is not None
    ):
        raise error("asset_gift_fields_not_applicable")
    if request.new_asset is not None and (
        type(request.new_asset) is not FinancialAccount
        or request.new_asset.kind != "asset"
        or request.new_asset.product_type != "tangible_asset"
    ):
        raise error("asset_gift_new_asset_invalid")
    if request.gift_value_minor is not None and (
        type(request.gift_value_minor) is not int or not 0 <= request.gift_value_minor < 2**63
    ):
        raise error("tangible_asset_value_invalid")
    if request.gift_annual_rate_basis_points is not None and (
        request.gift_value_minor is None
        or type(request.gift_annual_rate_basis_points) is not int
        or not -10000 <= request.gift_annual_rate_basis_points <= 100000
    ):
        raise error("tangible_asset_value_invalid")
    if request.gift_value_date is not None and (
        type(request.gift_value_date) is not date or request.gift_value_date < request.event_date
    ):
        raise error("asset_gift_value_precedes_ownership")
    if type(request.gift_value_reason) is not str or len(request.gift_value_reason) > 500:
        raise error("asset_gift_value_reason_invalid")
    if request.kind in NONCASH_END_KINDS and request.gift_value_reason:
        raise error("asset_gift_fields_not_applicable")
    if (
        type(request.disposition_dates) is not tuple
        or any(
            type(part) is not tuple
            or len(part) != 2
            or part[0] not in request.asset_account_ids
            or type(part[1]) is not date
            for part in request.disposition_dates
        )
        or len({part[0] for part in request.disposition_dates}) != len(request.disposition_dates)
    ):
        raise error("asset_disposition_dates_invalid")
    if request.kind == "gift" and any(day != request.event_date for _account, day in request.disposition_dates):
        raise error("asset_gift_single_ownership_date_required")


def _current_event(store, request):
    if request.event_id is None:
        return None
    existing = next(
        (event for event in history(store) if event.event_id == request.event_id and event.status != "superseded"), None
    )
    if existing is None or existing.status != "active" or existing.version != request.expected_version:
        raise error("asset_event_changed_since_selection")
    if (existing.kind == "gift") != (request.kind == "gift"):
        raise error("asset_event_kind_change_not_supported")
    return existing


def _carrying(store, account, day, *, excluded_entries=()):
    args = (account, day.isoformat())
    parts = store.connection.execute(
        "SELECT j.key,p.amount_minor,f.posting_date FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
        "JOIN JournalEntries j ON j.entry_id=p.entry_id JOIN JournalEntryFacts f ON f.entry_id=p.entry_id "
        "JOIN CurrentJournalEntries c ON c.entry_id=p.entry_id AND c.active=1 "
        "WHERE a.key=? AND f.posting_date<=?",
        args,
    ).fetchall()
    amount = sum(part[1] for part in parts if part[0] not in excluded_entries)
    if amount < 0 or amount >= 2**63:
        raise error("asset_disposition_carrying_balance_invalid")
    from parsetrail.core.asset_acquisitions import records

    acquisitions = [
        part
        for part in records(store)
        if part.asset_account_id == account and part.status == "active" and part.accounting_date <= day
    ]
    complete = (
        bool(acquisitions)
        and all(part.cost_qualification == "complete" for part in acquisitions)
        and sum(part.amount_minor for part in acquisitions) == amount
    )
    return amount, complete


def _prepare(store, request):
    _valid_request(request)
    existing = _current_event(store, request)
    assets = {a.id: a for a in store.financial_accounts() if a.product_type == "tangible_asset"}
    other = tuple(event for event in current_events(store) if existing is None or event.event_id != existing.event_id)
    selected = request.asset_account_ids + ((request.new_asset.id,) if request.new_asset else ())
    if request.new_asset is not None:
        if any(a.id == request.new_asset.id for a in store.financial_accounts()):
            raise error("asset_gift_new_asset_exists")
        assets[request.new_asset.id] = request.new_asset
    effects, planned_assets = [], []
    if request.kind in {"theft", "total_loss"}:
        effects.append(
            AssetEventEffect(
                "claim_choice",
                None,
                request.event_date,
                None,
                "Insurance claim: " + ("Yes" if request.has_claim else "No"),
            )
        )
    for account in selected:
        if account not in assets:
            raise error("asset_tangible_account_required")
        effective = dict(request.disposition_dates).get(account, request.event_date)
        gift = next((e for e in other if e.kind == "gift" and any(a.account_id == account for a in e.assets)), None)
        loss = next((e for e in other if e.kind != "gift" and any(a.account_id == account for a in e.assets)), None)
        same_owned_gift = (
            existing is not None
            and existing.kind == "gift"
            and request.kind == "gift"
            and tuple(a.account_id for a in existing.assets) == selected
            and existing.event_date == request.event_date
            and (existing.gift_value_minor, existing.gift_value_date, existing.gift_annual_rate_basis_points)
            == (
                request.gift_value_minor,
                request.gift_value_date or (request.event_date if request.gift_value_minor is not None else None),
                request.gift_annual_rate_basis_points,
            )
        )
        if loss is not None and not same_owned_gift or request.kind == "gift" and gift is not None:
            raise error("asset_ownership_already_recorded")
        if gift is not None and effective < gift.event_date:
            raise error("asset_disposition_precedes_ownership")
        old = next((part for part in existing.assets if part.account_id == account), None) if existing else None
        amount, complete = (
            (0, False)
            if request.kind == "gift"
            else _carrying(store, account, effective, excluded_entries=existing.entry_keys if existing else ())
        )
        if request.kind == "gift" and _carrying(store, account, date.max)[0]:
            raise error("asset_gift_has_recorded_acquisition")
        later = store.connection.execute(
            "SELECT j.key FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
            "JOIN JournalEntryFacts f ON f.entry_id=p.entry_id JOIN JournalEntries j ON j.entry_id=p.entry_id "
            "JOIN CurrentJournalEntries c ON c.entry_id=p.entry_id AND c.active=1 WHERE a.key=? AND f.posting_date>?",
            (account, effective.isoformat()),
        ).fetchall()
        if request.kind != "gift" and any(key not in (existing.entry_keys if existing else ()) for (key,) in later):
            raise error("asset_disposition_has_later_postings")
        keep = (
            old is not None
            and existing.kind == request.kind
            and (old.effective_date, old.carrying_minor) == (effective, amount)
        )
        planned_assets.append(
            AssetEventAsset(account, assets[account].name, effective, amount, complete, old.entry_key if keep else None)
        )
        if request.kind == "gift":
            effects.append(
                AssetEventEffect(
                    "ownership",
                    account,
                    effective,
                    request.gift_value_minor,
                    "Record gift ownership; no payment or income journal",
                    assets[account].name,
                )
            )
        else:
            effects.append(
                AssetEventEffect(
                    "reuse" if keep else "disposition",
                    account,
                    effective,
                    amount,
                    "End holding; loan unchanged" + ("; complete cost unknown" if not complete else ""),
                    assets[account].name,
                )
            )
    planned_receipts = []
    for selection in request.receipts:
        if request.kind in {"sale", "gift"} and selection.kind == "loan":
            raise error("asset_sale_loan_funding_not_supported")
        old = (
            next(
                (
                    part
                    for part in existing.receipts
                    if (part.kind, part.identity) == (selection.kind, selection.identity)
                ),
                None,
            )
            if existing
            else None
        )
        if any(
            any((part.kind, part.identity) == (selection.kind, selection.identity) for part in event.receipts)
            for event in other
        ):
            raise error("asset_receipt_already_owned")
        candidate = _receipt(store, selection, existing=old)
        if old is not None and old.kind == "bank" and (existing.kind == "sale") != (request.kind == "sale"):
            candidate = replace(candidate, entry_key=None)
        planned_receipts.append(candidate)
        effects.append(
            AssetEventEffect(
                "reuse" if old is not None and candidate.entry_key == old.entry_key else "receipt",
                candidate.account_id,
                candidate.accounting_date,
                candidate.amount_minor,
                (
                    "Existing lender payment reused; no second loan reduction"
                    if candidate.kind == "loan"
                    else "Record sale proceeds"
                    if request.kind == "sale"
                    else "Record insurance recovery"
                ),
                candidate.account_name,
            )
        )
    receipt_map = {part.identity: part for part in planned_receipts}
    totals = {}
    for attribution in request.attributions:
        if (
            attribution.receipt_identity not in receipt_map
            or (attribution.asset_account_id is None and (not attribution.purpose.strip() or request.kind == "sale"))
            or (attribution.asset_account_id is not None and attribution.asset_account_id not in selected)
        ):
            raise error("asset_attribution_target_invalid")
        totals[attribution.receipt_identity] = totals.get(attribution.receipt_identity, 0) + attribution.amount_minor
        if totals[attribution.receipt_identity] > receipt_map[attribution.receipt_identity].amount_minor:
            raise error("asset_attribution_overallocated")
    if not selected and not planned_receipts:
        raise error("asset_event_asset_or_receipt_required")
    prior_effects = _prior_effects(store, existing, tuple(planned_assets), tuple(planned_receipts))
    return existing, tuple(planned_assets), tuple(planned_receipts), prior_effects + tuple(effects)


def _existing_journal_plan(store, existing, assets, receipts):
    """One exact retention rule for both the visible preview and actual write."""
    retained = frozenset(
        {part.entry_key for part in assets if part.entry_key}
        | {part.entry_key for part in receipts if part.entry_key}
        | {part.funding_entry_key for part in receipts if part.funding_entry_key}
    )
    links = (
        dict(
            store.connection.execute(
                "SELECT j.key,l.purpose FROM AssetEventJournalLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id "
                "WHERE l.revision_id=? ORDER BY l.entry_id",
                (existing.revision_id,),
            )
        )
        if existing is not None
        else {}
    )
    retired = tuple(key for key, purpose in links.items() if purpose != "reused_loan" and key not in retained)
    return links, retained, retired


def _prior_effects(store, existing, assets, receipts):
    """Explain inverse bookkeeping and released ownership before new effects.

    An inverse financial posting is a correction of earlier accounting. It is
    never presented as a newly observed cash payment or a second lender payment.
    """
    from parsetrail.core.journal_reads import selected_journal_entries

    links, _retained, retired = _existing_journal_plan(store, existing, assets, receipts)
    proposed_receipts = {(part.kind, part.identity) for part in receipts}
    old_receipts = {(part.kind, part.identity): part for part in existing.receipts} if existing else {}
    ordinary = {
        part.entry_key
        for part in receipts
        if part.kind == "bank" and part.entry_key is not None and (part.kind, part.identity) not in old_receipts
    }
    keys = tuple(dict.fromkeys((*retired, *sorted(ordinary))))
    journals = selected_journal_entries(store, keys) if keys else {}
    account_ids = tuple(dict.fromkeys(part.account_id for entry in journals.values() for part in entry.postings))
    names = (
        dict(
            store.connection.execute(
                "SELECT key,name FROM Accounts WHERE key IN (SELECT value FROM json_each(?))",
                (json.dumps(account_ids),),
            )
        )
        if account_ids
        else {}
    )
    result = []
    for identity, part in old_receipts.items():
        if identity in proposed_receipts:
            continue
        result.append(
            AssetEventEffect(
                "unlink_receipt" if part.kind == "bank" else "unlink_insurer",
                part.account_id,
                part.accounting_date,
                None,
                (
                    "Remove this event's receipt link. The original transaction returns to Review after its "
                    "prior accounting is undone below; no new real-world cash payment."
                    if part.kind == "bank"
                    else "Remove insurer funding. The existing lender payment, principal and interest remain "
                    "posted; its payer becomes unresolved. No second loan reduction."
                ),
                part.account_name,
            )
        )
    if existing is not None:
        proposed_assets = {part.account_id: part for part in assets}
        for part in existing.assets:
            replacement = proposed_assets.get(part.account_id)
            if existing.kind != "gift" and (replacement is None or replacement.effective_date != part.effective_date):
                result.append(
                    AssetEventEffect(
                        "restore_holding",
                        part.account_id,
                        part.effective_date,
                        None,
                        "Undo the earlier ownership end. Any new disposition below supplies the replacement "
                        "date; this is not a new purchase or payment.",
                        part.account_name,
                    )
                )
    for key in keys:
        entry = journals[key]
        purpose = links.get(key)
        description = (
            "Replace the prior transaction classification; retain the original source amount/date once. "
            "Accounting reversal only, not a new real-world cash payment."
            if key in ordinary
            or purpose in {"sale_proceeds", "insurance_recovery"}
            and any(
                part.entry_key == key and (part.kind, part.identity) in proposed_receipts
                for part in old_receipts.values()
            )
            else "Undo this event's prior receipt accounting at its original date. The source returns to Review. "
            "Accounting reversal only, not a new real-world cash payment."
            if purpose in {"sale_proceeds", "insurance_recovery"}
            else "Undo insurer-funding accounting at its original date. The existing lender payment remains "
            "posted; no new real-world payment or second loan reduction."
            if purpose == "insurer_funding"
            else "Undo the prior disposition accounting at its original date. No new purchase or cash payment."
        )
        for posting in entry.postings:
            result.append(
                AssetEventEffect(
                    "reverse_prior",
                    posting.account_id,
                    entry.posting_date,
                    -posting.amount_minor,
                    description,
                    names.get(posting.account_id),
                )
            )
    return tuple(result)


def preview(store, request):
    with transaction_scope(store):
        _existing, _assets, _receipts, effects = _prepare(store, request)
        basis = _basis(store)
        return AssetEventPreview(request, basis, _hash(["asset-event-1", request, basis, effects]), effects)


def _ensure_accounts(store):
    for key, name, kind in ACCOUNTS.values():
        row = store.connection.execute("SELECT name,kind,role,purpose FROM Accounts WHERE key=?", (key,)).fetchone()
        if row is None:
            store.connection.execute(
                "INSERT INTO Accounts(key,name,kind,currency,role,purpose,tracking_scope) VALUES (?,?,?,'USD','internal','normal','account_total')",
                (key, name, kind),
            )
        elif row != (name, kind, "internal", "normal"):
            raise error("asset_internal_account_integrity")


def _journal(store, entry):
    from parsetrail.core.storage_journals import insert_journal

    validate_entry(
        entry,
        store._ledger_accounts(),
        {
            allocation.observation_id: Observation(
                allocation.observation_id, posting.account_id, posting.amount_minor, entry.posting_date
            )
            for posting in entry.postings
            for allocation in posting.allocations
        },
        store._active_consumed(),
    )
    return (
        store._insert_source_journal(entry)
        if any(part.allocations for part in entry.postings)
        else insert_journal(store.connection, entry)[0]
    )


def _entry_id(store, key):
    return entity_ids(store.connection, "journal", (key,))[key]


def _record_revision(store, request, *, existing, assets, receipts, request_hash, status="active"):
    from parsetrail.core.evidence_reference import decode_source_allocation
    from parsetrail.core.storage_ids import observation_ids

    if existing is None:
        event_id = store.connection.execute("INSERT INTO AssetEvents DEFAULT VALUES").lastrowid
    else:
        event_id = existing.event_id
    revision = store.connection.execute("SELECT COALESCE(max(revision_id),0)+1 FROM AssetEventRevisions").fetchone()[0]
    prefix = f"asset-event:{event_id}:{revision}"
    _ensure_accounts(store)
    old_links, reused, retired = _existing_journal_plan(store, existing, assets, receipts)
    for key in retired:
        store._retire_journal_entry(store._journal_entry(key), reason=request.reason)
    ordinary_releases = []
    for part in receipts:
        old = (
            next((r for r in existing.receipts if (r.kind, r.identity) == (part.kind, part.identity)), None)
            if existing
            else None
        )
        if part.kind == "bank" and old is None and status == "active":
            ordinary_releases.append(part)
    _release_ordinary_receipts(store, tuple(ordinary_releases), request.reason)
    value_revision = (
        existing.gift_value_revision_id
        if existing and request.kind == "gift" and request.gift_value_minor is not None
        else None
    )
    if request.new_asset is not None:
        store.add_financial_account(request.new_asset)
    if request.kind == "gift" and request.gift_value_minor is not None:
        account = assets[0].account_id
        value_day = request.gift_value_date or request.event_date
        old_value = (
            (
                existing.gift_value_minor,
                existing.gift_value_date,
                existing.gift_annual_rate_basis_points,
                existing.gift_value_reason,
            )
            if existing
            else None
        )
        value_reason = request.gift_value_reason or (
            existing.gift_value_reason if existing is not None else request.reason
        )
        if old_value != (request.gift_value_minor, value_day, request.gift_annual_rate_basis_points, value_reason):
            from parsetrail.core.origination import set_value

            value_revision = set_value(
                store,
                account,
                value_date=value_day,
                amount_minor=request.gift_value_minor,
                annual_rate_basis_points=request.gift_annual_rate_basis_points,
                reason=value_reason,
            ).revision_id
    links, new_keys, final_assets, final_receipts = {}, [], [], []
    for part in assets:
        key = part.entry_key
        if status == "active" and request.kind != "gift" and part.carrying_minor and key is None:
            purpose = DISPOSITION_PURPOSES[request.kind]
            key = prefix + ":asset:" + part.account_id
            entry = JournalEntry(
                key,
                f"asset-event:{event_id}",
                part.effective_date,
                "Reviewed tangible " + request.kind,
                (Posting(ACCOUNTS[purpose][0], part.carrying_minor), Posting(part.account_id, -part.carrying_minor)),
                origin="manual",
                reviewed=True,
                reason=request.reason,
            )
            _journal(store, entry)
            links[key] = purpose
            new_keys.append(key)
        elif key:
            links[key] = old_links[key]
        final_assets.append(replace(part, entry_key=key))
    for ordinal, part in enumerate(receipts):
        key = part.entry_key
        funding_key = part.funding_entry_key
        old = (
            next((r for r in existing.receipts if r.kind == part.kind and r.identity == part.identity), None)
            if existing and (existing.kind == "sale") == (request.kind == "sale")
            else None
        )
        if part.kind == "bank" and old is None and status == "active":
            purpose = "sale_proceeds" if request.kind == "sale" else "insurance_recovery"
            key = prefix + f":receipt:{ordinal}"
            entry = JournalEntry(
                key,
                f"asset-event:{event_id}",
                part.accounting_date,
                part.description,
                (
                    Posting(part.account_id, part.amount_minor, (Allocation(part.identity, part.amount_minor),)),
                    Posting(ACCOUNTS[purpose][0], -part.amount_minor),
                ),
                reviewed=True,
                reason=request.reason,
            )
            _journal(store, entry)
            links[key] = purpose
            new_keys.append(key)
        elif part.kind == "loan" and status == "active":
            links[key] = "reused_loan"
            if old is None:
                funding_key = prefix + f":insurer:{ordinal}"
                entry = JournalEntry(
                    funding_key,
                    f"asset-event:{event_id}",
                    part.accounting_date,
                    "Insurer funded existing lender payment",
                    (
                        Posting("internal:transfer-clearing:USD", part.amount_minor),
                        Posting(ACCOUNTS["insurance_recovery"][0], -part.amount_minor),
                    ),
                    origin="manual",
                    reviewed=True,
                    reason=request.reason,
                )
                _journal(store, entry)
                links[funding_key] = "insurer_funding"
                new_keys.append(funding_key)
        elif key:
            links[key] = old_links[key]
        final_receipts.append(replace(part, entry_key=key, funding_entry_key=funding_key))
    links.update({key: old_links[key] for key in reused if key in old_links})
    if status == "withdrawn":
        links = {}
    account_keys = tuple(
        dict.fromkeys(
            [a.account_id for a in final_assets]
            + [r.account_id for r in final_receipts]
            + [a.asset_account_id for a in request.attributions if a.asset_account_id]
        )
    )
    ids = entity_ids(store.connection, "account", account_keys)
    asset_rows, receipt_rows, attribution_rows = [], [], []
    for part in final_assets:
        asset_rows.append(
            (
                revision,
                ids[part.account_id],
                part.effective_date.isoformat(),
                part.carrying_minor,
                int(part.cost_complete),
                _entry_id(store, part.entry_key) if part.entry_key else None,
            )
        )
    for ordinal, part in enumerate(final_receipts):
        row = (
            observation_ids(store.connection, (decode_source_allocation(part.identity),))[
                decode_source_allocation(part.identity)
            ]
            if part.kind == "bank"
            else None
        )
        if part.kind == "loan":
            from parsetrail.core.resolution import endpoint_ids

            endpoint = endpoint_ids(store, (part.identity,), create=True)[part.identity]
        else:
            endpoint = None
        receipt_rows.append(
            (
                revision,
                ordinal,
                part.kind,
                row,
                endpoint,
                ids[part.account_id],
                part.accounting_date.isoformat(),
                part.amount_minor,
                part.description,
                _entry_id(store, part.entry_key),
                part.principal_minor,
                part.interest_minor,
                _entry_id(store, part.funding_entry_key) if part.funding_entry_key else None,
            )
        )
    for ordinal, part in enumerate(request.attributions):
        receipt_ordinal = next(
            i for i, receipt in enumerate(final_receipts) if receipt.identity == part.receipt_identity
        )
        attribution_rows.append(
            (revision, ordinal, receipt_ordinal, ids.get(part.asset_account_id), part.purpose, part.amount_minor)
        )
    link_rows = sorted((revision, _entry_id(store, key), purpose) for key, purpose in links.items())
    record = (
        revision,
        event_id,
        existing.revision_id if existing else None,
        request.kind,
        request.name,
        request.event_date.isoformat(),
        request.reason,
        status,
        request.claim_status,
        request.insurer,
        request.claim_reference,
        request.expected_compensation_minor,
        value_revision,
        bytes.fromhex(request_hash),
        now(store),
    )
    children = [sorted(asset_rows, key=lambda r: r[1]), receipt_rows, attribution_rows, link_rows]
    if request.has_claim is not None:
        children.append([(revision, int(request.has_claim))])
    checksum = _hash([record, children])
    store.connection.execute(
        "INSERT INTO AssetEventRevisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (*record[:-1], bytes.fromhex(checksum), record[-1]),
    )
    for table, rows, count in (
        ("AssetEventAssets", asset_rows, 6),
        ("AssetEventReceipts", receipt_rows, 13),
        ("AssetEventAttributions", attribution_rows, 6),
        ("AssetEventJournalLinks", link_rows, 3),
    ):
        store.connection.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in range(count))})", rows)
    if request.has_claim is not None:
        store.connection.execute("INSERT INTO AssetEventClaimChoices VALUES (?,?)", (revision, int(request.has_claim)))
    return revision, event_id, tuple(new_keys)


def confirm(store, proposed):
    store._require_writable()
    if type(proposed) is not AssetEventPreview or proposed.request_digest != _hash(
        ["asset-event-1", proposed.request, proposed.basis, proposed.effects]
    ):
        raise error("asset_event_preview_invalid")
    with transaction_scope(store, write=True):
        saved = store.connection.execute(
            "SELECT revision_id FROM AssetEventMutationReceipts WHERE request_sha256=?",
            (bytes.fromhex(proposed.request_digest),),
        ).fetchone()
        if saved:
            event = next(e for e in history(store) if e.revision_id == saved[0])
            if event.status != "active":
                raise error("asset_event_saved_result_changed")
            return AssetEventResult(event.event_id, event.revision_id, event.entry_keys, True, proposed.request_digest)
        if proposed.basis != _basis(store):
            raise error("asset_event_changed_since_preview")
        existing, assets, receipts, effects = _prepare(store, proposed.request)
        if effects != proposed.effects:
            raise error("asset_event_changed_since_preview")
        return _commit_revision(store, proposed.request, existing, assets, receipts, proposed.request_digest)


def _commit_revision(store, request, existing, assets, receipts, request_hash, *, status="active"):
    previous = getattr(store, "_asset_event_mutating", False)
    previous_context = getattr(store, "_asset_event_context", None)
    store._asset_event_mutating = True
    store._asset_event_context = (
        existing.event_id if existing else None,
        frozenset(existing.entry_keys) if existing else frozenset(),
    )
    try:
        revision, event_id, keys = _record_revision(
            store,
            request,
            existing=existing,
            assets=assets,
            receipts=receipts,
            request_hash=request_hash,
            status=status,
        )
    finally:
        store._asset_event_mutating = previous
        store._asset_event_context = previous_context
    from parsetrail.core.transactions import authorization_generation

    store.connection.execute(
        "INSERT INTO AssetEventMutationReceipts VALUES (?,?,?)",
        (bytes.fromhex(request_hash), revision, authorization_generation(store.connection) or ""),
    )
    validate(store)
    return AssetEventResult(event_id, revision, keys, request_digest=request_hash)


def withdraw(store, event_id, expected_version, reason):
    store._require_writable()
    with transaction_scope(store, write=True):
        request_hash = _hash(["withdraw-asset-event", event_id, expected_version, reason])
        saved = store.connection.execute(
            "SELECT revision_id FROM AssetEventMutationReceipts WHERE request_sha256=?", (bytes.fromhex(request_hash),)
        ).fetchone()
        if saved is not None:
            prior = next(e for e in history(store) if e.revision_id == saved[0])
            if prior.status != "withdrawn":
                raise error("asset_event_saved_result_changed")
            return AssetEventResult(prior.event_id, prior.revision_id, (), True, request_hash)
        event = next((e for e in current_events(store) if e.event_id == event_id), None)
        if event is None or event.version != expected_version:
            raise error("asset_event_changed_since_selection")
        request = AssetEventRequest(
            event.kind,
            event.name,
            event.event_date,
            reason,
            tuple(a.account_id for a in event.assets),
            event_id,
            expected_version,
            event.claim_status,
            event.insurer,
            event.claim_reference,
            event.expected_compensation_minor,
            has_claim=event.has_claim,
        )
        _valid_request(request, require_claim_choice=False)
        if event.kind == "gift" and any(
            any(a.account_id in request.asset_account_ids for a in e.assets) and e.kind != "gift"
            for e in current_events(store)
        ):
            raise error("asset_gift_has_dependent_disposition")
        return _commit_revision(store, request, event, (), (), request_hash, status="withdrawn")


def _receipt(store, selection, *, existing=None):
    if existing is not None:
        if existing.entry_key in store._inactive_journal_keys():
            raise error("asset_receipt_saved_entry_changed")
        return existing
    if selection.kind == "loan":
        from parsetrail.core.resolution import require_unmatched

        require_unmatched(store, selection.identity)
    candidates = receipt_candidates(store, kind=selection.kind, identity=selection.identity, limit=1)
    if len(candidates) != 1:
        raise error("asset_receipt_not_available")
    return candidates[0]


def _release_ordinary_receipts(store, candidates, reason):
    if not candidates:
        return
    from parsetrail.core import ordinary_changes
    from parsetrail.core.pending_transfers import read_history
    from parsetrail.core.preferences import Preferences
    from parsetrail.core.transfer_batch import profile_identity

    selected_rows = frozenset(candidate.identity for candidate in candidates)
    pending = {r.row_id: r for r in read_history(store, row_ids=selected_rows)}
    selections = tuple(
        ordinary_changes.OrdinaryChangeSelection(
            candidate.identity, "needs_review", expected_entry_key=candidate.entry_key
        )
        for candidate in candidates
        if candidate.entry_key is not None
        or candidate.identity in pending
        and pending[candidate.identity].action == "pending"
    )
    if not selections:
        return
    proposed = ordinary_changes.preview(
        store,
        selections,
        reason=reason,
        expected_basis_sha256=store._source_overlap_basis(),
        expected_profile_sha256=profile_identity(store),
        preferences=Preferences(),
    )
    ordinary_changes.post(store, proposed)


def receipt_candidates(store, *, kind="bank", event_id=None, text="", limit=200, identity=None, source_row_id=None):
    if (
        kind not in {"bank", "loan"}
        or type(limit) is not int
        or not 1 <= limit <= MAX_RECEIPTS
        or type(text) is not str
    ):
        raise error("asset_receipt_scope_invalid")
    with transaction_scope(store):
        owned = {(r.kind, r.identity) for e in current_events(store) if e.event_id != event_id for r in e.receipts}
        result = []
        if kind == "loan":
            from parsetrail.core.clearing_allocations import capacity_map, has_amount_relationships
            from parsetrail.core.journal_reads import selected_journal_entries
            from parsetrail.core.resolution import loan_items

            loans = loan_items(store)
            capacities = capacity_map(store) if has_amount_relationships(store) else {}
            matched = {
                identity
                for pair in store.connection.execute(
                    "SELECT ol.key,il.key FROM TransferResolutionLinks l JOIN ResolutionEndpoints oe ON oe.id=l.outgoing_id "
                    "JOIN ResolutionEndpoints ie ON ie.id=l.incoming_id LEFT JOIN LoanEvents ol ON ol.event_id=oe.loan_event_id "
                    "LEFT JOIN LoanEvents il ON il.event_id=ie.loan_event_id WHERE NOT EXISTS "
                    "(SELECT 1 FROM TransferResolutionActions a WHERE a.link_id=l.link_id)"
                )
                for identity in pair
                if identity is not None
            }
            loan_journals = selected_journal_entries(
                store, tuple(dict.fromkeys(key for item in loans for key in item.entry_keys))
            )
            for item in loans:
                if (
                    item.status == "withdrawn"
                    or item.direction != "incoming"
                    or not item.entry_keys
                    or (kind, item.id) in owned
                    or identity is not None
                    and item.id != identity
                    or source_row_id is not None
                    and source_row_id not in item.row_ids
                ):
                    continue
                if text.casefold() not in (item.description + " " + item.account_name).casefold():
                    continue
                if item.id in matched or item.id in capacities and capacities[item.id].allocated_minor:
                    continue
                entries = [loan_journals[key] for key in item.entry_keys]
                clearing = sum(
                    p.amount_minor
                    for entry in entries
                    for p in entry.postings
                    if p.account_id == "internal:transfer-clearing:USD"
                )
                if clearing != -item.gross_minor or len(entries) != 1:
                    continue
                principal = sum(
                    p.amount_minor for entry in entries for p in entry.postings if p.account_id == item.account_id
                )
                result.append(
                    AssetReceiptCandidate(
                        kind,
                        item.id,
                        item.account_id,
                        item.account_name,
                        date.fromisoformat(item.posting_date),
                        item.gross_minor,
                        item.description,
                        entries[0].key,
                        item.row_ids[0],
                        principal,
                        item.gross_minor - principal,
                    )
                )
        else:
            from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
            from parsetrail.core.preferences import Preferences
            from parsetrail.core.profile_review import ProfileReviewItem
            from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS
            from parsetrail.core.transaction_reads import ordinary_review_rows

            clauses, args = (
                [
                    "o.amount_minor>0",
                    "o.date_role='posting_date'",
                    "o.amount_provenance='observed'",
                    "o.row_role='activity'",
                ],
                [],
            )
            clauses.append(
                "(x.parser_id IN (SELECT value FROM json_each(?)) OR EXISTS(SELECT 1 FROM SourceFacts sf WHERE sf.extraction_id=x.id AND sf.kind='activity_export'))"
            )
            args.append(json.dumps(tuple(BANK_CASH_STATEMENT_PARSERS)))
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM AssetEventReceipts ar JOIN AssetEventRevisions av ON av.revision_id=ar.revision_id WHERE ar.row_id=o.row_id AND av.status='active' AND NOT EXISTS(SELECT 1 FROM AssetEventRevisions next WHERE next.prior_revision_id=av.revision_id) AND av.event_id<>?)"
            )
            args.append(event_id or -1)
            if identity is not None or source_row_id is not None:
                clauses.append(REFERENCE_SQL + "=?")
                args.append(identity or source_row_id)
            if text:
                clauses.append("instr(lower(o.description_text),?)>0")
                args.append(text.lower())
            ids = [
                row[0]
                for row in store.connection.execute(
                    "SELECT "
                    + REFERENCE_SQL
                    + " FROM SourceObservations o"
                    + OBSERVATION_JOINS
                    + " WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY o.observed_date DESC LIMIT ?",
                    (*args, limit * 3),
                )
            ]
            rows, _ = ordinary_review_rows(store, preferences=Preferences(), row_ids=frozenset(ids))
            for raw in rows:
                item = ProfileReviewItem(*raw)
                if (
                    item.kind != "cash"
                    or item.amount_minor <= 0
                    or item.financial_account_id is None
                    or item.owner is not None
                    or (kind, item.row_id) in owned
                    or not item.row.allowed_purposes
                    or item.row.purpose == "asset_purchase_return"
                ):
                    continue
                if item.posting_date is None:
                    continue
                result.append(
                    AssetReceiptCandidate(
                        kind,
                        item.row_id,
                        item.financial_account_id,
                        item.financial_account,
                        date.fromisoformat(item.posting_date),
                        item.amount_minor,
                        item.description,
                        item.row.entry_key,
                        item.row_id,
                    )
                )
        return tuple(result[:limit])


def dispositions(store):
    return {
        asset.account_id: asset for event in current_events(store) if event.kind != "gift" for asset in event.assets
    }


def disposition_values(store, dates):
    """Inspect value at each proposed end date without re-owning a disposed holding."""
    if (
        type(dates) is not tuple
        or len(dates) > 2000
        or any(
            type(part) is not tuple
            or len(part) != 2
            or type(part[0]) is not str
            or not part[0]
            or type(part[1]) is not date
            for part in dates
        )
        or len({part[0] for part in dates}) != len(dates)
    ):
        raise error("asset_value_inspection_scope_invalid")
    from parsetrail.core.asset_values import active_value_history
    from parsetrail.core.origination import project_tangible_value

    with transaction_scope(store):
        assets = {a.id for a in store.financial_accounts() if a.product_type == "tangible_asset"}
        if {part[0] for part in dates} - assets:
            raise error("asset_tangible_account_required")
        excluded = eligible_value_revisions(store)
        starts, ends, inactive = ownership_index(store)
        indexed = {}
        for saved in active_value_history(store):
            if saved[0] not in excluded:
                indexed.setdefault(saved[1], []).append(saved)
        result = []
        for account, target in dates:
            points = [p for p in indexed.get(account, ()) if p[2] <= target.isoformat()]
            point = max(points, key=lambda p: (p[2], p[0])) if points else None
            if account in inactive or account in starts and target < starts[account]:
                result.append(
                    AssetDispositionValue(
                        account, target, None, None, None, None, None, "Outside confirmed ownership; value unknown"
                    )
                )
                continue
            if point is None:
                result.append(
                    AssetDispositionValue(
                        account,
                        target,
                        None,
                        None,
                        None,
                        None,
                        None,
                        "No eligible value on or before the selected date",
                    )
                )
                continue
            number, _account, day, amount, rate, _reason, _version, _created = point
            value_day = date.fromisoformat(day)
            projected = project_tangible_value(amount, rate, value_day, target)
            qualification = (
                "Independent value at the selected end date; no money is posted"
                if projected is not None
                else "Value unknown at the selected date; annual change is missing or projection exceeds limits"
            )
            if account in ends and target >= ends[account]:
                qualification += "; pre-disposition inspection only, holding remains ended"
            result.append(
                AssetDispositionValue(account, target, number, value_day, amount, rate, projected, qualification)
            )
        return tuple(result)


def eligible_value_revisions(store):
    records = history(store)
    gift_points = {e.gift_value_revision_id for e in records if e.gift_value_revision_id is not None}
    current_points = {
        e.gift_value_revision_id for e in records if e.status == "active" and e.gift_value_revision_id is not None
    }
    from parsetrail.core.asset_values import excluded_value_revisions

    return excluded_value_revisions(store, gift_points, current_points)


def insurer_funded_endpoints(store):
    return {part.identity for event in current_events(store) for part in event.receipts if part.kind == "loan"}


def holding_allowed(store, account_id, as_of):
    starts, ends, inactive_gifts = ownership_index(store)
    if account_id in inactive_gifts or account_id in starts and as_of < starts[account_id]:
        return False
    return account_id not in ends or as_of < ends[account_id]


@snapshot_read
def ownership_index(store):
    records = history(store)
    starts, ends, historical_gifts = {}, {}, set()
    for event in records:
        if event.kind == "gift":
            historical_gifts.update(a.account_id for a in event.assets)
        if event.status != "active":
            continue
        for part in event.assets:
            if event.kind == "gift":
                starts[part.account_id] = part.effective_date
            else:
                ends[part.account_id] = part.effective_date
    from parsetrail.core.asset_acquisitions import records as acquisitions

    for part in acquisitions(store):
        if part.status == "active":
            starts[part.asset_account_id] = min(
                starts.get(part.asset_account_id, part.accounting_date), part.accounting_date
            )
    return starts, ends, historical_gifts - starts.keys()


def require_account_change(store, account_ids, *, day=None):
    """Reverse dependency guard for acquisitions/openings/retirements."""
    if day is not None and type(day) is not date:
        raise error("asset_event_date_required")
    context = getattr(store, "_asset_event_context", None)
    own_event = context[0] if context is not None else None
    for event in current_events(store):
        if event.kind == "gift" or event.event_id == own_event:
            continue
        for disposition in event.assets:
            if disposition.account_id in account_ids:
                raise error("asset_disposition_requires_reconsideration")


def require_entry_change(store, key):
    context = getattr(store, "_asset_event_context", None)
    if context is not None and key in context[1]:
        return
    for event in current_events(store):
        if key in event.entry_keys:
            raise error("asset_event_requires_reconsideration")


def validate(store):
    records = history(store)
    if not records:
        return ()
    bank_facts = {
        (revision, ordinal): (amount, day, role, date_role)
        for revision, ordinal, amount, day, role, date_role in store.connection.execute(
            "SELECT r.revision_id,r.ordinal,o.amount_minor,o.observed_date,o.row_role,o.date_role "
            "FROM AssetEventReceipts r JOIN SourceObservations o ON o.row_id=r.row_id WHERE r.kind='bank'"
        )
    }
    journal_keys = tuple(dict.fromkeys(key for event in records for key in event.entry_keys))
    from parsetrail.core.journal_reads import selected_journal_entries

    journals = selected_journal_entries(store, journal_keys)
    link_purposes = {
        (revision, key): purpose
        for revision, key, purpose in store.connection.execute(
            "SELECT l.revision_id,j.key,l.purpose FROM AssetEventJournalLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id"
        )
    }
    gift_accounts = (
        {
            number: (account, day)
            for number, account, day in store.connection.execute(
                "SELECT v.revision_id,a.key,v.value_date FROM TangibleAssetValues v JOIN Accounts a ON a.id=v.account_id "
                "WHERE v.revision_id IN (SELECT gift_value_revision_id FROM AssetEventRevisions WHERE gift_value_revision_id IS NOT NULL)"
            )
        }
        if records
        else {}
    )
    if records:
        actual_accounts = {
            key: (name, kind, role, purpose)
            for key, name, kind, role, purpose in store.connection.execute(
                "SELECT key,name,kind,role,purpose FROM Accounts WHERE key IN (SELECT value FROM json_each(?))",
                (json.dumps(tuple(a[0] for a in ACCOUNTS.values())),),
            )
        }
        required = {"sale_cost", "asset_loss", "sale_proceeds", "insurance_recovery"} | {
            purpose for purpose in link_purposes.values() if purpose in ACCOUNTS
        }
        expected_accounts = {
            key: (name, kind, "internal", "normal")
            for purpose, (key, name, kind) in ACCOUNTS.items()
            if purpose in required or key in actual_accounts
        }
        if actual_accounts != expected_accounts:
            raise error("asset_internal_account_integrity")
    for event in records:
        if event.has_claim is not None and event.kind not in {"theft", "total_loss"}:
            raise error("asset_claim_choice_integrity")
        if event.has_claim is False and (
            event.claim_status is not None
            or event.insurer
            or event.claim_reference
            or event.expected_compensation_minor is not None
            or event.receipts
        ):
            raise error("asset_claim_choice_integrity")
        if event.kind not in KINDS or (
            event.kind not in {"theft", "total_loss"}
            and (
                event.claim_status is not None
                or event.insurer
                or event.claim_reference
                or event.expected_compensation_minor is not None
            )
        ):
            raise error("asset_event_kind_integrity")
        if event.kind in NONCASH_END_KINDS and (
            event.receipts or event.attributions or event.status == "active" and not event.assets
        ):
            raise error("asset_noncash_ownership_end_integrity")
        if event.gift_value_revision_id is not None:
            point = gift_accounts.get(event.gift_value_revision_id)
            if (
                event.kind != "gift"
                or len(event.assets) != 1
                or point != (event.assets[0].account_id, event.gift_value_date.isoformat())
                or event.gift_value_date < event.event_date
            ):
                raise error("asset_gift_value_integrity")
        expected_keys = set()
        for asset in event.assets:
            if asset.entry_key is None:
                if asset.carrying_minor or event.kind == "gift" and len(event.assets) != 1:
                    raise error("asset_disposition_journal_integrity")
                continue
            entry = journals[asset.entry_key]
            purpose = DISPOSITION_PURPOSES.get(event.kind, "asset_loss")
            expected = (
                Posting(ACCOUNTS[purpose][0], asset.carrying_minor),
                Posting(asset.account_id, -asset.carrying_minor),
            )
            if (
                event.kind == "gift"
                or entry.postings != expected
                or entry.posting_date != asset.effective_date
                or entry.origin != "manual"
                or not entry.reviewed
                or link_purposes.get((event.revision_id, entry.key)) != purpose
            ):
                raise error("asset_disposition_journal_integrity")
            expected_keys.add(entry.key)
        for receipt_ordinal, receipt in enumerate(event.receipts):
            entry = journals[receipt.entry_key]
            if entry.posting_date != receipt.accounting_date or not entry.reviewed:
                raise error("asset_receipt_journal_integrity")
            if receipt.kind == "bank":
                purpose = "sale_proceeds" if event.kind == "sale" else "insurance_recovery"
                expected = (
                    Posting(
                        receipt.account_id, receipt.amount_minor, (Allocation(receipt.identity, receipt.amount_minor),)
                    ),
                    Posting(ACCOUNTS[purpose][0], -receipt.amount_minor),
                )
                if (
                    entry.postings != expected
                    or entry.origin != "imported"
                    or link_purposes.get((event.revision_id, entry.key)) != purpose
                ):
                    raise error("asset_receipt_journal_integrity")
                if bank_facts.get((event.revision_id, receipt_ordinal)) != (
                    receipt.amount_minor,
                    receipt.accounting_date.isoformat(),
                    "activity",
                    "posting_date",
                ):
                    raise error("asset_receipt_source_integrity")
            elif (
                sum(p.amount_minor for p in entry.postings if p.account_id == "internal:transfer-clearing:USD")
                != -receipt.amount_minor
                or link_purposes.get((event.revision_id, entry.key)) != "reused_loan"
            ):
                raise error("asset_insurer_payment_integrity")
            if receipt.kind == "loan":
                funded = journals.get(receipt.funding_entry_key)
                if (
                    funded is None
                    or funded.posting_date != receipt.accounting_date
                    or funded.postings
                    != (
                        Posting("internal:transfer-clearing:USD", receipt.amount_minor),
                        Posting(ACCOUNTS["insurance_recovery"][0], -receipt.amount_minor),
                    )
                    or link_purposes.get((event.revision_id, receipt.funding_entry_key)) != "insurer_funding"
                ):
                    raise error("asset_insurer_funding_integrity")
            expected_keys.add(entry.key)
        funding = [
            journals[key]
            for key in event.entry_keys
            if link_purposes.get((event.revision_id, key)) == "insurer_funding"
        ]
        loan_receipts = [part for part in event.receipts if part.kind == "loan"]
        if sorted((e.posting_date, e.postings[0].amount_minor) for e in funding) != sorted(
            (r.accounting_date, r.amount_minor) for r in loan_receipts
        ):
            raise error("asset_insurer_funding_integrity")
        for entry in funding:
            if (
                entry.postings
                != (
                    Posting("internal:transfer-clearing:USD", entry.postings[0].amount_minor),
                    Posting(ACCOUNTS["insurance_recovery"][0], -entry.postings[0].amount_minor),
                )
                or entry.origin != "manual"
                or not entry.reviewed
            ):
                raise error("asset_insurer_funding_integrity")
            expected_keys.add(entry.key)
        if expected_keys != set(event.entry_keys):
            raise error("asset_event_journal_inventory_integrity")
    current = tuple(e for e in records if e.status == "active")
    from parsetrail.core.transaction_reads import selected_current_bindings

    active_bank_rows = frozenset(r.identity for e in current for r in e.receipts if r.kind == "bank")
    bindings = selected_current_bindings(store.connection, active_bank_rows) if active_bank_rows else {}
    carrying = {}
    for account, day, amount in store.connection.execute(
        "SELECT a.key,f.posting_date,p.amount_minor FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
        "JOIN JournalEntryFacts f ON f.entry_id=p.entry_id JOIN CurrentJournalEntries c ON c.entry_id=p.entry_id AND c.active=1 "
        "WHERE p.account_id IN (SELECT aa.account_id FROM AssetEventAssets aa JOIN AssetEventRevisions r ON r.revision_id=aa.revision_id "
        "WHERE r.kind<>'gift' AND r.status='active' AND NOT EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=r.revision_id))"
    ):
        carrying.setdefault(account, []).append((date.fromisoformat(day), amount))
    held, receipts = set(), set()
    for event in current:
        for part in event.assets:
            identity = (event.kind == "gift", part.account_id)
            if identity in held:
                raise error("asset_event_ownership_integrity")
            held.add(identity)
            if (
                event.kind != "gift"
                and sum(amount for day, amount in carrying.get(part.account_id, ()) if day <= part.effective_date) != 0
            ):
                raise error("asset_disposition_carrying_basis_changed")
            if event.kind != "gift" and any(
                day > part.effective_date for day, _amount in carrying.get(part.account_id, ())
            ):
                raise error("asset_disposition_has_later_postings")
        for part in event.receipts:
            if (part.kind, part.identity) in receipts:
                raise error("asset_event_receipt_integrity")
            receipts.add((part.kind, part.identity))
            if part.kind == "bank" and bindings.get(part.identity) != part.account_id:
                raise error("asset_receipt_binding_changed")
        if any(key in store._inactive_journal_keys() for key in event.entry_keys):
            raise error("asset_event_journal_inactive")
        assigned = {}
        for part in event.attributions:
            assigned[part.receipt_identity] = assigned.get(part.receipt_identity, 0) + part.amount_minor
        if any(assigned.get(part.identity, 0) > part.amount_minor for part in event.receipts):
            raise error("asset_event_attribution_integrity")
    for (revision,) in store.connection.execute("SELECT revision_id FROM AssetEventMutationReceipts"):
        if revision not in {e.revision_id for e in records}:
            raise error("asset_event_receipt_integrity")
    if any(receipt.kind == "loan" for event in current for receipt in event.receipts):
        from parsetrail.core.clearing_allocations import capacities

        capacities(store)
    return records


def estimated_net_worth(store, *, as_of, account_ids=None):
    if (
        type(as_of) is not date
        or account_ids is not None
        and (type(account_ids) is not tuple or len(set(account_ids)) != len(account_ids))
    ):
        raise error("estimated_net_worth_scope_invalid")
    with transaction_scope(store):
        accounts = tuple(store.active_financial_accounts())
        if account_ids is not None and set(account_ids) - {a.id for a in accounts}:
            raise error("estimated_net_worth_account_unavailable")
        from parsetrail.core.origination import values

        estimates = {v.account_id: v for v in values(store, as_of=as_of)}
        position_snapshot = store.account_positions(as_of=as_of)
        positions = {p.account_id: p for p in position_snapshot.accounts}
        qualified = True
        rows = []
        for account in accounts:
            if account_ids is not None and account.id not in account_ids:
                continue
            if account.product_type == "tangible_asset":
                if not holding_allowed(store, account.id, as_of):
                    rows.append(
                        EstimatedNetWorthRow(
                            account.id, account.name, "asset", 0, "not_held", "Outside owned holding period"
                        )
                    )
                    continue
                value = estimates.get(account.id)
                amount = value.estimated_minor if value else None
                rows.append(
                    EstimatedNetWorthRow(
                        account.id,
                        account.name,
                        "asset",
                        amount,
                        "tangible_estimate",
                        "Nonposting estimate; acquisition cost not added"
                        if amount is not None
                        else "Value unknown; no usable dated estimate/rate",
                    )
                )
            else:
                position = positions.get(account.id)
                amount = position.position_debit_minor if position else None
                basis = "journal_position"
                limitations = list(position.coverage_warnings) if position else ["Account position unavailable"]
                from parsetrail.core.account_closure import attention as closure_attention
                from parsetrail.core.account_closure import current_record

                closure = current_record(store, account.id, as_of=as_of)
                if closure is not None:
                    closure_notes = closure_attention(store, account.id, closure, as_of=as_of)
                    if (
                        closure.balance_choice in {"zero", "observed_zero"}
                        and closure.terminal_value_active
                        and not closure_notes
                    ):
                        amount, basis = (
                            0,
                            "closure_observed_zero"
                            if closure.balance_choice == "observed_zero"
                            else "closure_inferred",
                        )
                        limitations.append(
                            (
                                f"Reuses {closure.zero_reference.origin} zero dated {closure.zero_reference.date} for "
                                if closure.zero_reference
                                else "User-inferred zero remaining at closure for "
                            )
                            + closure.tracking_scope.replace("_", " ")
                            + "; no journal settlement inferred"
                        )
                    else:
                        amount, basis = None, "closure_unknown"
                        limitations.extend(closure_notes or ("Terminal balance requires closure review",))
                    limitations.append(
                        "Reviewed book balance remains separate: "
                        + (
                            str(position.position_debit_minor) + " signed minor units"
                            if position and position.position_debit_minor is not None
                            else "unknown"
                        )
                    )
                if position is not None and position.position_debit_minor is None:
                    limitations.insert(0, f"Opening {position.opening_status}; established position unavailable")
                if position and position.pending_activity_rows:
                    limitations.append(f"{position.pending_activity_rows} transaction rows not yet posted")
                if position and position.excluded_unreviewed_entries:
                    limitations.append(f"{position.excluded_unreviewed_entries} unreviewed entries excluded")
                unresolved = sum(item.account_id == account.id for item in position_snapshot.unresolved_transfer_items)
                if unresolved:
                    limitations.append(f"{unresolved} transfer sides unresolved")
                if limitations:
                    qualified = False
                rows.append(
                    EstimatedNetWorthRow(
                        account.id,
                        account.name,
                        account.kind,
                        amount,
                        basis,
                        "; ".join(limitations) or "Reviewed journal position; not a certified current balance",
                    )
                )
        unknown = tuple(row.account_id for row in rows if row.amount_minor is None)
        return EstimatedNetWorthSnapshot(
            as_of,
            tuple(rows),
            sum(r.amount_minor for r in rows if r.amount_minor is not None),
            sum(r.amount_minor for r in rows if r.amount_minor is not None and r.basis == "tangible_estimate"),
            unknown,
            not unknown and qualified,
        )
