"""Asset ownership, ledger books and estimated worth stay distinct end to end."""

from datetime import date

import pytest
from openpyxl import load_workbook
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
from parsetrail.core.cash_movement import read_cash_movement
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.report_drilldown import read_reviewed_entry_drilldown
from parsetrail.core.report_export import write_reviewed_journal_workbook

from .test_asset_acquisitions import preview as purchase_preview
from .test_asset_acquisitions import select as purchase_choice
from .test_ordinary_batch import _profile


def save(store, request):
    return store.confirm_asset_event(store.preview_asset_event(request))


def test_gift_then_uninsured_loss_changes_estimated_holdings_without_inventing_books(tmp_path):
    path = tmp_path / "gift.db"
    with ProfileStore.create(path) as store:
        gift = save(
            store,
            AssetEventRequest(
                kind="gift",
                name="Watch from family",
                event_date=date(2026, 10, 5),
                reason="Gift received",
                new_asset=FinancialAccount("watch", "Gold watch", "asset", None, product_type="tangible_asset"),
                gift_value_minor=200_000,
                gift_annual_rate_basis_points=0,
            ),
        )
        assert gift.event_id
        assert not store._active_journal_entries()
        before = store.estimated_net_worth_snapshot(as_of=date(2026, 10, 4), account_ids=("watch",))
        held = store.estimated_net_worth_snapshot(as_of=date(2026, 10, 6), account_ids=("watch",))
        assert before.known_total_minor == 0
        assert held.known_total_minor == held.tangible_total_minor == 200_000
        assert held.complete
        save(
            store,
            AssetEventRequest(
                kind="theft",
                name="Watch stolen",
                event_date=date(2026, 10, 10),
                reason="No insurance claim",
                asset_account_ids=("watch",),
                has_claim=False,
            ),
        )
        after = store.estimated_net_worth_snapshot(as_of=date(2026, 10, 10), account_ids=("watch",))
        assert after.known_total_minor == after.tangible_total_minor == 0
        assert not store._active_journal_entries()
        assert (
            store.reviewed_category_summary(kind="income", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 0
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert (
            store.estimated_net_worth_snapshot(as_of=date(2026, 10, 6), account_ids=("watch",)).known_total_minor
            == 200_000
        )
        assert (
            store.estimated_net_worth_snapshot(as_of=date(2026, 10, 11), account_ids=("watch",)).known_total_minor == 0
        )


def test_sale_reuses_exact_bank_effect_and_retains_out_of_period_disposition_history(tmp_path):
    path = tmp_path / "sale.db"
    evidence = _profile(path)
    bought, receipt = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        store.post_ordinary_changes(purchase_preview(store, [purchase_choice(bought)]))
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 1),
            amount_minor=2_000,
            annual_rate_basis_points=0,
            reason="Independent estimated resale value",
        )
        # The incoming row was initially classified as income; changing its purpose
        # must retain one bank movement, rather than append a second receipt.
        store.post_reviewed_cash_category(receipt, "income:pay", reason="Earlier incomplete review")
        result = save(
            store,
            AssetEventRequest(
                kind="sale",
                name="Watch sale",
                event_date=date(2026, 10, 2),
                reason="Sold watch",
                asset_account_ids=("tangible:watch",),
                receipts=(AssetReceiptSelection("bank", receipt),),
            ),
        )
        cash_total = sum(
            line.amount_minor
            for entry in store._active_journal_entries()
            for line in entry.postings
            if line.account_id == "cash"
        )
        assert cash_total == 0  # Exact original outlay 401 and one sale receipt 401.
        assert store._active_consumed()[receipt] == 401
        assert (
            store.estimated_net_worth_snapshot(
                as_of=date(2026, 10, 1), account_ids=("tangible:watch",)
            ).known_total_minor
            == 2_000
        )
        assert (
            store.estimated_net_worth_snapshot(
                as_of=date(2026, 10, 2), account_ids=("tangible:watch",)
            ).known_total_minor
            == 0
        )
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        assert (
            store.reviewed_category_summary(kind="income", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        event = next(event for event in store.asset_events_snapshot().events if event.event_id == result.event_id)
        assert event.proceeds_minor == 401
        assert event.assets[0].carrying_minor == 401
        store.audit_profile()

    # Bank drilldown is scoped to the later receipt day, but the sale's earlier
    # disposition is discoverable as context and is not added to the selected total.
    detail = read_reviewed_entry_drilldown(path, "cash", start=date(2026, 10, 3), end=date(2026, 10, 4))
    assert detail.total_minor == 401
    assert len(detail.entries) == 1
    assert any(entry.posting_date == date(2026, 10, 2) for entry in detail.related_entries(detail.entries[0]))
    workbook = load_workbook(write_reviewed_journal_workbook(detail.report, tmp_path / "sale.xlsx"))
    try:
        assert "Asset Events" in workbook.sheetnames
        assert sum(int(row[9]) for row in list(workbook["Reviewed Entries"].values)[1:]) == 0
        assert len(list(workbook["Asset Event Receipts"].values)) == 2
    finally:
        workbook.close()


@pytest.mark.parametrize(
    "kind,classification",
    [("sale", "sale_proceeds"), ("theft", "insurance_recovery"), ("total_loss", "insurance_recovery")],
)
def test_actual_receipt_cashflow_has_explicit_nonordinary_purpose_and_no_extra_money(tmp_path, kind, classification):
    path = tmp_path / "cashflow.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        save(
            store,
            AssetEventRequest(
                kind=kind,
                name="Sale or insurance event",
                event_date=date(2026, 10, 2),
                reason="Reviewed purpose",
                receipts=(AssetReceiptSelection("bank", receipt),),
                has_claim=True if kind != "sale" else None,
            ),
        )
    report = read_cash_movement(path, ("cash",), start=date(2026, 10, 3), end=date(2026, 10, 4))
    assert report.total_minor == 401
    assert len(report.rows) == 1
    assert report.rows[0].classification == classification
    assert [(bucket.classification, bucket.amount_minor) for bucket in report.buckets] == [(classification, 401)]
    assert "Sale or insurance event" in report.rows[0].event_note
