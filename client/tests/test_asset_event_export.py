"""Exports keep nonordinary money, authored history and estimates distinct."""

from dataclasses import replace
from datetime import date

import pytest
from openpyxl import load_workbook
from parsetrail.core.asset_disposition_types import (
    AssetAttribution,
    AssetEvent,
    AssetEventAsset,
    AssetReceiptCandidate,
    EstimatedNetWorthRow,
    EstimatedNetWorthSnapshot,
)
from parsetrail.core.ledger import JournalEntry, Posting
from parsetrail.core.profile_store import JournalExportAccount, ProfileStore, ReviewedJournalExport
from parsetrail.core.report_export import (
    ReportExportError,
    write_estimated_net_worth_workbook,
    write_reviewed_journal_workbook,
)

DAY = date(2026, 12, 5)


def test_estimate_export_retains_unknowns_exact_units_and_literal_names_without_store(tmp_path, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Frozen export attempted to open a profile")

    monkeypatch.setattr(ProfileStore, "open", forbidden)
    large = 9_000_000_000_000_001
    report = EstimatedNetWorthSnapshot(
        DAY,
        (
            EstimatedNetWorthRow("watch", "=2+2", "asset", large, "authored_tangible_estimate", "Gift"),
            EstimatedNetWorthRow("loan", "Loan", "liability", -50_000, "reviewed_books", "Qualified"),
            EstimatedNetWorthRow("unknown", "Unvalued gift", "asset", None, "unknown", "Value unknown"),
        ),
        large - 50_000,
        large,
        ("unknown",),
        False,
    )
    path = write_estimated_net_worth_workbook(report, tmp_path / "estimate.xlsx")
    workbook = load_workbook(path, data_only=False)
    try:
        scope = dict(list(workbook["Scope"].values)[1:])
        assert scope["Known subtotal minor units"] == str(large - 50_000)
        assert scope["Accounts without usable amounts"] == 1
        assert scope["Estimate complete for selected scope"] is False
        assert "unknown, not zero" in scope["Unknowns and coverage"]
        rows = list(workbook["Estimated Positions"].values)
        assert rows[1][3] == str(large)
        assert rows[2][3] == "-50000"
        assert rows[3][3] is None
        assert workbook["Estimated Positions"]["B2"].value == "=2+2"
        assert workbook["Estimated Positions"]["B2"].data_type == "s"
    finally:
        workbook.close()


def test_estimate_export_never_overwrites_or_leaves_partial_files(tmp_path):
    report = EstimatedNetWorthSnapshot(DAY, (), 0, 0, (), True)
    path = tmp_path / "estimate.xlsx"
    path.write_bytes(b"Existing user workbook")
    with pytest.raises(ReportExportError, match="destination_exists"):
        write_estimated_net_worth_workbook(report, path)
    assert path.read_bytes() == b"Existing user workbook"
    with pytest.raises(ReportExportError, match="requires_xlsx"):
        write_estimated_net_worth_workbook(report, tmp_path / "estimate.csv")
    assert not tuple(tmp_path.glob(".*.partial.*"))


def test_asset_history_is_nonadditive_and_internal_effects_do_not_become_ordinary_income(tmp_path):
    accounts = (
        JournalExportAccount("cash", "Bank", "asset", "financial"),
        JournalExportAccount("watch", "Watch", "asset", "financial"),
        JournalExportAccount("sale-cost", "Sale carrying cost", "expense", "internal"),
        JournalExportAccount("sale-proceeds", "Sale proceeds", "income", "internal"),
        JournalExportAccount("pay", "Earned income", "income", "category"),
    )
    entries = (
        JournalEntry("disposal", "sale", DAY, "Sale", (Posting("sale-cost", 300_000), Posting("watch", -300_000))),
        JournalEntry("receipt", "sale", DAY, "Receipt", (Posting("cash", 350_000), Posting("sale-proceeds", -350_000))),
        JournalEntry("income", "pay", DAY, "Pay", (Posting("cash", 10_000), Posting("pay", -10_000))),
    )
    asset = AssetEventAsset("watch", "Watch", DAY, 300_000, True, "disposal")
    receipt = AssetReceiptCandidate("bank", "row:receipt", "cash", "Bank", DAY, 350_000, "=UNTRUSTED", "receipt")
    event = AssetEvent(
        event_id=1,
        revision_id=2,
        kind="sale",
        name="=MY SALE",
        event_date=DAY,
        reason="Owner confirmed",
        version="2" * 64,
        status="active",
        claim_status=None,
        insurer="",
        claim_reference="",
        expected_compensation_minor=None,
        assets=(asset,),
        receipts=(receipt,),
        attributions=(AssetAttribution("row:receipt", 200_000, "watch"),),
        entry_keys=("disposal", "receipt"),
    )
    previous = replace(event, revision_id=1, version="1" * 64, status="superseded", receipts=(), attributions=())
    report = ReviewedJournalExport(
        start=DAY,
        end=date(2026, 12, 6),
        entries=entries,
        accounts=accounts,
        source_rows=(),
        corrections=(),
        activity_rows_without_full_allocation=0,
        sources_with_incomplete_activity=0,
        excluded_unreviewed_entries=0,
        excluded_opening_entries=0,
        asset_event_history=(previous, event),
    )
    path = write_reviewed_journal_workbook(report, tmp_path / "asset-history.xlsx")
    workbook = load_workbook(path, data_only=False)
    try:
        ordinary = list(workbook["Reviewed Entries"].values)[1:]
        assert sum(int(row[7]) for row in ordinary) == 0
        assert sum(int(row[9]) for row in ordinary) == 10_000
        full_postings = list(workbook["Posting Lines"].values)[1:]
        assert sum(int(row[7]) for row in full_postings if row[5] == "expense") == 300_000
        assert -sum(int(row[7]) for row in full_postings if row[5] == "income") == 360_000
        assert len(list(workbook["Asset Events"].values)) == 3
        assert len(list(workbook["Asset Event Receipts"].values)) == 2
        assert list(workbook["Asset Event Attributions"].values)[1][-1] == "200000"
        assert workbook["Asset Events"]["D2"].data_type == "s"
        assert workbook["Asset Event Receipts"]["J2"].data_type == "s"
        scope = dict(list(workbook["Scope"].values)[1:])
        assert "non-additive" in scope["Asset ownership and disposition history"]
    finally:
        workbook.close()


@pytest.mark.parametrize("choice,label", [(None, "Not recorded"), (False, "No"), (True, "Yes")])
def test_export_keeps_explicit_claim_choice_separate_from_missing_old_assertion(tmp_path, choice, label):
    event = AssetEvent(
        event_id=1,
        revision_id=1,
        kind="theft",
        name="Watch theft",
        event_date=DAY,
        reason="Reviewed ownership end",
        version="a" * 64,
        status="active",
        claim_status="open" if choice else None,
        insurer="",
        claim_reference="",
        expected_compensation_minor=None,
        assets=(AssetEventAsset("watch", "Gifted watch", DAY, 0, False, None),),
        receipts=(),
        attributions=(),
        has_claim=choice,
    )
    report = ReviewedJournalExport(
        start=DAY,
        end=date(2026, 12, 6),
        entries=(),
        accounts=(),
        source_rows=(),
        corrections=(),
        activity_rows_without_full_allocation=0,
        sources_with_incomplete_activity=0,
        excluded_unreviewed_entries=0,
        excluded_opening_entries=0,
        asset_event_history=(event,),
    )
    workbook = load_workbook(write_reviewed_journal_workbook(report, tmp_path / "claim-choice.xlsx"))
    try:
        rows = list(workbook["Asset Events"].values)
        index = rows[0].index("Explicit insurance claim choice")
        assert rows[1][index] == label
        assert len(list(workbook["Reviewed Entries"].values)) == 1
    finally:
        workbook.close()
