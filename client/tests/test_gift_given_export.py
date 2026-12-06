"""Outgoing gifts and retirement export exact noncash accounting once."""

from datetime import date

import pytest
from openpyxl import load_workbook
from parsetrail.core.asset_disposition_types import AssetEventRequest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.report_export import write_reviewed_journal_workbook

from .test_asset_acquisitions import _profile, preview, select


@pytest.mark.parametrize(
    "kind,purpose_account",
    [
        ("gift_given", "internal:asset-gift-disposition:USD"),
        ("retirement", "internal:asset-retirement:USD"),
    ],
)
def test_nonpayment_disposition_export_retains_cost_and_qualifies_no_claim(tmp_path, kind, purpose_account):
    profile = tmp_path / "profile.db"
    evidence = _profile(profile)
    purchase_row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(profile) as store:
        store.post_ordinary_changes(preview(store, [select(purchase_row)]))
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 1),
            amount_minor=100000,
            annual_rate_basis_points=0,
            reason="Independent estimate, not carrying cost",
        )
        request = AssetEventRequest(
            kind,
            "=Authored event name",
            date(2026, 10, 3),
            "Donated to a recipient" if kind == "gift_given" else "Broken and retired",
            asset_account_ids=("tangible:watch",),
        )
        result = store.confirm_asset_event(store.preview_asset_event(request))
        event = next(event for event in store.asset_events_snapshot().events if event.event_id == result.event_id)
        assert event.has_claim is None and event.receipts == ()
        assert event.assets[0].carrying_minor == 401
        entries = [entry for entry in store._active_journal_entries() if entry.key in event.entry_keys]
        assert len(entries) == 1
        assert {posting.account_id: posting.amount_minor for posting in entries[0].postings} == {
            purpose_account: 401,
            "tangible:watch": -401,
        }
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        assert (
            store.estimated_net_worth_snapshot(
                as_of=date(2026, 10, 3), account_ids=("tangible:watch",)
            ).known_total_minor
            == 0
        )
        report = store.reviewed_journal_export(start=date(2026, 10, 1), end=date(2026, 11, 1))
        store.audit_profile()
    # Frozen serialization must not reopen or mutate the profile.
    workbook = load_workbook(write_reviewed_journal_workbook(report, tmp_path / "ownership-end.xlsx"))
    try:
        rows = list(workbook["Asset Events"].values)
        event_row = dict(zip(rows[0], rows[1], strict=True))
        assert event_row["Kind"] == kind
        assert event_row["Explicit insurance claim choice"] == "Not applicable"
        assert event_row["Claim status"] is None
        holdings = list(workbook["Asset Event Holdings"].values)
        holding = dict(zip(holdings[0], holdings[1], strict=True))
        assert holding["Recorded carrying amount minor units"] == "401"
        assert holding["Complete purchase cost"] is False
        assert len(list(workbook["Asset Event Receipts"].values)) == 1
        assert sum(int(row[7]) for row in list(workbook["Reviewed Entries"].values)[1:]) == 0
        assert workbook["Asset Events"]["D2"].value == "=Authored event name"
        assert workbook["Asset Events"]["D2"].data_type == "s"
        scope = dict(list(workbook["Scope"].values)[1:])
        assert "without receipts" in scope["Asset ownership and disposition history"]
    finally:
        workbook.close()
