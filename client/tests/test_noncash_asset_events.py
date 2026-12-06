"""Giving away and retiring tangible holdings never invents payments or cost."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core import asset_dispositions as domain
from parsetrail.core.asset_disposition_types import AssetAttribution, AssetEventRequest, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.transactions import transaction_scope

from .test_account_anchors import manual
from .test_asset_acquisitions import preview as purchase_preview
from .test_asset_acquisitions import select as purchase_choice
from .test_asset_events import current, gift, request_from, save
from .test_ordinary_batch import _profile

KINDS = ("gift_given", "retirement")
DAY = date(2026, 10, 2)


def request(kind, **changes):
    return replace(
        AssetEventRequest(kind, "Ownership ended", DAY, "Donated or retired", ("tangible:watch",)), **changes
    )


def purchased(path):
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        posted = store.post_ordinary_changes(purchase_preview(store, [purchase_choice(row)]))
    return evidence, row, posted.entry_keys[-1]


def postings(store, account):
    return sum(
        p.amount_minor for entry in store._active_journal_entries() for p in entry.postings if p.account_id == account
    )


def journal(store, key):
    with transaction_scope(store):
        return store._journal_entry(key)


@pytest.mark.parametrize("kind", KINDS)
def test_exact_carrying_cost_is_noncash_and_original_budget_source_and_value_survive(tmp_path, kind):
    path = tmp_path / "cost.db"
    evidence, row, purchase_key = purchased(path)
    with ProfileStore.open(path) as store:
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 1),
            amount_minor=100_007,
            annual_rate_basis_points=0,
            reason="Independent estimate, not cost",
        )
        originals = store.connection.execute("SELECT * FROM Sources").fetchall()
        values = store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall()
        purchase = journal(store, purchase_key)
        baseline_budget = store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor
        proposed = store.preview_asset_event(request(kind))
        assert [(effect.amount_minor, effect.accounting_date) for effect in proposed.effects] == [(401, DAY)]
        assert "complete cost unknown" in proposed.effects[0].description
        saved = store.confirm_asset_event(proposed)
        assert store.confirm_asset_event(proposed).already_saved
        event = current(store, saved.event_id)
        assert event.kind == kind and event.has_claim is None
        assert not event.receipts and not event.attributions
        assert event.assets[0].carrying_minor == 401 and not event.assets[0].cost_complete
        assert journal(store, purchase_key) == purchase
        assert store.connection.execute("SELECT * FROM Sources").fetchall() == originals
        assert store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall() == values
        assert store._active_consumed() == {row: -401}
        assert postings(store, "cash") == -401 and postings(store, "tangible:watch") == 0
        purpose = domain.DISPOSITION_PURPOSES[kind]
        entry = journal(store, event.assets[0].entry_key)
        assert [(p.account_id, p.amount_minor) for p in entry.postings] == [
            (domain.ACCOUNTS[purpose][0], 401),
            ("tangible:watch", -401),
        ]
        assert entry.posting_date == DAY and not any(p.allocations for p in entry.postings)
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == baseline_budget == 401
        assert (
            store.estimated_net_worth_snapshot(
                as_of=date(2026, 10, 1), account_ids=("tangible:watch",)
            ).known_total_minor
            == 100_007
        )
        assert store.estimated_net_worth_snapshot(as_of=DAY, account_ids=("tangible:watch",)).known_total_minor == 0
        assert store.asset_disposition_values((("tangible:watch", DAY),))[0].estimated_minor == 100_007
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            purchase_preview(store, [OrdinaryChangeSelection(row, "needs_review", expected_entry_key=purchase_key)])
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert current(store, saved.event_id).kind == kind
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "mode,extra_recorded", [("complete", False), ("partial", False), ("complete", True), ("partial", True)]
)
def test_cost_completeness_requires_explicit_complete_acquisitions_not_matching_money(
    tmp_path, kind, mode, extra_recorded
):
    from .test_flexible_funding import funding
    from .test_origination import origination_profile
    from .test_origination import preview as origination_preview

    path = tmp_path / "qualification.db"
    bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        proposed = (
            origination_preview(store, row)
            if mode == "complete"
            else funding(
                store,
                row,
                destination_account_id="vehicle",
                confirm_tangible_allocation=True,
                tangible_allocation_date=date(2026, 1, 16),
            )
        )
        store.post_loan_origination(proposed)
        if extra_recorded:
            store.post_ordinary_changes(
                purchase_preview(
                    store, [OrdinaryChangeSelection(bank, "classify", "asset_purchase", asset_account_id="vehicle")]
                )
            )
        acquisitions = store.acquisition_snapshot().acquisitions
        assert {part.cost_qualification for part in acquisitions} == ({mode, "recorded"} if extra_recorded else {mode})
        carrying = 1_000_000 + (500_000 if extra_recorded else 0)
        assert sum(part.amount_minor for part in acquisitions) == carrying
        before = {account: postings(store, account) for account in ("bank", "loan", "internal:transfer-clearing:USD")}
        preview = store.preview_asset_event(request(kind, asset_account_ids=("vehicle",), event_date=date(2026, 1, 17)))
        complete = mode == "complete" and not extra_recorded
        assert ("complete cost unknown" not in preview.effects[0].description) == complete
        result = store.confirm_asset_event(preview)
        event = current(store, result.event_id)
        assert event.assets[0].carrying_minor == carrying and event.assets[0].cost_complete is complete
        assert postings(store, "vehicle") == 0
        assert {account: postings(store, account) for account in before} == before
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert current(store, result.event_id).assets[0].cost_complete is complete
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("value", [None, 0, 200_000])
def test_gift_received_then_ownership_end_keeps_unknown_cost_and_exact_holdings_cutoff(tmp_path, kind, value):
    with ProfileStore.create(tmp_path / "unknown.db") as store:
        received = gift(store, amount=value)
        original = current(store, received.event_id)
        saved = save(store, request(kind, asset_account_ids=("watch",)))
        event = current(store, saved.event_id)
        assert not event.assets[0].cost_complete and event.assets[0].carrying_minor == 0
        assert not event.entry_keys and not store._active_journal_entries()
        assert current(store, received.event_id).version == original.version
        assert store.estimated_net_worth_snapshot(as_of=DAY, account_ids=("watch",)).known_total_minor == 0
        with pytest.raises(ProfileFormatError, match="dependent_disposition"):
            store.withdraw_asset_event(original.event_id, original.version, "Cannot erase owned origin")
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            manual(store, account="watch", amount=50000, day=date(2026, 10, 3))
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            store.set_tangible_asset_value("watch", value_date=DAY, amount_minor=1, reason="After end")
        store.withdraw_asset_event(event.event_id, event.version, "Incorrect ownership end")
        assert store.withdraw_asset_event(event.event_id, event.version, "Incorrect ownership end").already_saved
        held = store.estimated_net_worth_snapshot(as_of=DAY, account_ids=("watch",))
        assert held.known_total_minor == (value or 0)
        assert held.unknown_account_ids == (("watch",) if value is None else ())
        assert not store._active_journal_entries()
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("amount", [0, 12345])
def test_explicit_opening_is_removed_exactly_but_complete_cost_stays_unknown(tmp_path, kind, amount):
    with ProfileStore.create(tmp_path / "opening.db") as store:
        store.add_financial_account(FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"))
        manual(store, account="watch", amount=amount, day=date(2026, 1, 1))
        saved = save(store, request(kind, asset_account_ids=("watch",)))
        event = current(store, saved.event_id)
        assert event.assets[0].carrying_minor == amount and not event.assets[0].cost_complete
        assert len(event.entry_keys) == int(amount != 0)
        assert postings(store, "watch") == 0
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
def test_multiasset_dates_correction_metadata_and_withdrawal_preserve_exact_history(tmp_path, kind):
    path = tmp_path / "correction.db"
    purchased(path)
    with ProfileStore.open(path) as store:
        gift(store)
        saved = save(
            store,
            request(
                kind, asset_account_ids=("tangible:watch", "watch"), disposition_dates=(("watch", date(2026, 10, 4)),)
            ),
        )
        first = current(store, saved.event_id)
        assert {a.account_id: a.effective_date for a in first.assets} == {
            "tangible:watch": DAY,
            "watch": date(2026, 10, 4),
        }
        metadata = store.preview_asset_event(replace(request_from(first), name="Clearer name"))
        assert not any(effect.action == "reverse_prior" for effect in metadata.effects)
        save(store, metadata.request)
        event = current(store, saved.event_id)
        assert event.entry_keys == first.entry_keys
        other_kind = "retirement" if kind == "gift_given" else "gift_given"
        correction = store.preview_asset_event(
            replace(
                request_from(event),
                kind=other_kind,
                disposition_dates=(("tangible:watch", date(2026, 10, 3)), ("watch", date(2026, 10, 5))),
            )
        )
        inverse = [effect for effect in correction.effects if effect.action == "reverse_prior"]
        assert [(e.account_id, e.amount_minor, e.accounting_date) for e in inverse] == [
            (domain.ACCOUNTS[domain.DISPOSITION_PURPOSES[kind]][0], -401, DAY),
            ("tangible:watch", 401, DAY),
        ]
        store.confirm_asset_event(correction)
        corrected = current(store, saved.event_id)
        assert corrected.kind == other_kind and corrected.entry_keys != first.entry_keys
        assert journal(store, first.entry_keys[0]).posting_date == DAY
        assert journal(store, corrected.entry_keys[0]).posting_date == date(2026, 10, 3)
        assert postings(store, domain.ACCOUNTS[domain.DISPOSITION_PURPOSES[kind]][0]) == 0
        assert postings(store, domain.ACCOUNTS[domain.DISPOSITION_PURPOSES[other_kind]][0]) == 401
        assert len(domain.history(store)) >= 4
        store.withdraw_asset_event(corrected.event_id, corrected.version, "Restore actual ownership")
        assert postings(store, "tangible:watch") == 401 and postings(store, "cash") == -401
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
def test_preview_stale_failed_final_validation_and_duplicate_ownership_are_atomic(tmp_path, monkeypatch, kind):
    path = tmp_path / "atomic.db"
    purchased(path)
    with ProfileStore.open(path) as store:
        proposed = store.preview_asset_event(request(kind))
        before = store.profile_revision(), store._active_journal_entries()
        validate = domain.validate
        with monkeypatch.context() as patch:

            def fail(_store):
                raise RuntimeError("Synthetic final validation failure")

            patch.setattr(domain, "validate", fail)
            with pytest.raises(RuntimeError, match="Synthetic"):
                store.confirm_asset_event(proposed)
        assert (store.profile_revision(), store._active_journal_entries()) == before
        assert not store.asset_events_snapshot().events
        assert domain.validate is validate
        store.add_category_account("late", "Late", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_asset_event(proposed)
        saved = save(store, request(kind))
        with pytest.raises(ProfileFormatError, match="already_recorded"):
            save(store, replace(request(kind), name="Duplicate ownership end"))
        assert current(store, saved.event_id).kind == kind
        store.audit_profile()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "changes",
    [
        {"asset_account_ids": ()},
        {"receipts": (AssetReceiptSelection("bank", "unused"),)},
        {"receipts": (AssetReceiptSelection("loan", "unused"),)},
        {"attributions": (AssetAttribution("unused", 1, "watch"),)},
        {"has_claim": False},
        {"has_claim": True},
        {"claim_status": "open"},
        {"insurer": "Name"},
        {"claim_reference": "Reference"},
        {"expected_compensation_minor": 0},
        {"gift_value_minor": 100},
        {"gift_value_reason": "Received estimate"},
        {"gift_value_date": DAY},
        {"gift_annual_rate_basis_points": 0},
        {"new_asset": FinancialAccount("new", "New", "asset", None, product_type="tangible_asset")},
    ],
)
def test_inapplicable_payment_claim_and_received_fields_are_refused_without_writes(tmp_path, kind, changes):
    with ProfileStore.create(tmp_path / "refusal.db") as store:
        before = store.connection.total_changes
        with pytest.raises(ProfileFormatError):
            store.preview_asset_event(request(kind, **changes))
        assert store.connection.total_changes == before
        assert not store.asset_events_snapshot().events


@pytest.mark.parametrize("kind", KINDS)
def test_loan_and_clearing_are_unchanged_and_receipt_consumption_stays_independent(tmp_path, kind):
    from .test_loan_payments import PREFERENCES
    from .test_loan_payments import _profile as loan_profile

    path = tmp_path / "loan.db"
    _bank, rows = loan_profile(path)
    with ProfileStore.open(path) as store:
        store.post_reviewed_loan_payment(
            None,
            rows,
            preferences=PREFERENCES,
            expected_basis_sha256=store.loan_review_snapshot(PREFERENCES).basis_sha256,
            reason="Explicit lender payment",
            reference="Printed lender payment",
        )
        gift(store)
        before = {a: postings(store, a) for a in ("loan", "internal:transfer-clearing:USD")}, store._active_consumed()
        save(store, request(kind, asset_account_ids=("watch",)))
        assert (
            {a: postings(store, a) for a in ("loan", "internal:transfer-clearing:USD")},
            store._active_consumed(),
        ) == before
        assert before[0] == {"loan": 20000, "internal:transfer-clearing:USD": -22000}
        store.audit_profile()
