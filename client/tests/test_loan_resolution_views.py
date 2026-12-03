"""Coverage summaries and exact proposed amounts stay readable and nonposting."""

from datetime import date
from types import SimpleNamespace

from parsetrail.core.loan_resolution_presentation import LoanCoverageAccount, LoanCoverageInterval
from parsetrail.core.loan_resolution_types import (
    LoanAssociationSelection,
    LoanClearingSelection,
    LoanResolutionSelection,
)
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.loan_resolution_views import CoveragePanel, ReviewTables
from PySide6.QtCore import Qt

from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES


def test_seventeen_accounts_summary_unknowns_and_scope_selection(qtbot):
    accounts = tuple(
        LoanCoverageAccount(
            f"bank:{i}",
            f"Historical checking account {i}",
            True,
            True if i < 3 else None if i == 3 else False,
            "full" if i < 2 else "partial" if i == 2 else "period_unknown" if i == 3 else "missing",
            () if i < 2 else (LoanCoverageInterval(date(2026, 1, 1), date(2026, 1, 10)),),
            (),
            (),
        )
        for i in range(17)
    )
    snapshot = SimpleNamespace(
        coverage_accounts=accounts, scope=SCOPE, focus=SimpleNamespace(activity_date=date(2026, 1, 15))
    )
    view = CoveragePanel()
    qtbot.addWidget(view)
    view.set_snapshot(snapshot)
    assert view.table.rowCount() == 17
    assert "3 of 17 selected accounts" in view.summary.text() and "2 cover the entire" in view.summary.text()
    assert "Within statement" in view.table.item(0, 2).text()
    assert "Period unknown" in view.table.item(3, 2).text()
    assert "not establish complete capture or reconciliation" in view.qualification.text()
    with qtbot.waitSignal(view.accounts_changed) as signal:
        view.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert signal.args[0] == tuple(f"bank:{i}" for i in range(1, 17))
    assert view.table.rowCount() == 17
    selections = []
    view.accounts_changed.connect(selections.append)
    qtbot.mouseClick(view.select_none, Qt.LeftButton)
    assert selections == [()] and view.table.rowCount() == 17
    qtbot.mouseClick(view.select_all, Qt.LeftButton)
    assert selections[-1] == tuple(f"bank:{i}" for i in range(17)) and len(selections) == 2
    view.set_pending("Search scope changed; checking current statement periods…")
    assert not view.table.isEnabled() and "scope changed" in view.summary.text()


def test_draft_pair_is_presented_once_and_keeps_related_reason(qtbot):
    view = ReviewTables()
    qtbot.addWidget(view)
    selection = LoanResolutionSelection(
        ("loan",),
        associations=(LoanAssociationSelection("loan", "bank", "Related evidence has a distinct supporting reason"),),
        allocations=(LoanClearingSelection("loan", "bank", 50000),),
    )
    view.set_draft(selection, str)
    assert view.changes.rowCount() == 1
    assert "note retained" in view.changes.item(0, 2).text()
    assert "distinct supporting reason" in view.details.toPlainText()
    assert view.amounts.isHidden() and "not yet checked" in view.status.text()


def test_service_preview_and_saved_tables_preserve_both_remainders(qtbot, tmp_path):
    path = tmp_path / "views.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selection = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),))
        preview = store.preview_loan_resolution(
            selection,
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reason="Reviewed supported amount with bank remainder",
        )
        view = ReviewTables()
        qtbot.addWidget(view)
        changes = store.connection.total_changes
        captions = {loan: "Lender payment", bank: "Bank payment"}
        view.set_preview(preview, captions.get, {"builtin:loan-interest": "Loan interest"})
        assert store.connection.total_changes == changes
        rows = {view.amounts.item(i, 0).text(): i for i in range(view.amounts.rowCount())}
        assert view.amounts.item(rows["Lender payment"], 3).text() == "$0.00"
        assert view.amounts.item(rows["Bank payment"], 3).text() == "$150.00"
        assert "Ready" in view.status.text() and view.changes.rowCount() == len(preview.effects)
        assert view.details.isHidden() and "Loan interest" in view.details.toPlainText()
        saved = store.post_loan_resolution(preview)
        history = store.loan_resolution_history(loan_row_id=loan)[-1]
        view.set_saved(history, saved.residuals, captions.get)
        assert "Saved decision" in view.status.text() and "incomplete" in view.status.text()
        assert view.amounts.item(rows["Bank payment"], 3).text() == "$150.00"
        assert view.changes.horizontalHeaderItem(2).text() == "Saved explanation"
        assert view.changes.item(0, 2).text() == "Allocated exact amount"
        assert "nonposting" in view.changes.item(0, 4).text()


def test_validated_related_evidence_identifies_both_endpoints_without_journals(qtbot, tmp_path):
    path = tmp_path / "related-view.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selection = LoanResolutionSelection(
            (loan,), associations=(LoanAssociationSelection(loan, bank, "Uncertain historical relationship"),)
        )
        preview = store.preview_loan_resolution(
            selection,
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reason="Keep evidence only",
        )
        view = ReviewTables()
        qtbot.addWidget(view)
        captions = {loan: "Loan principal · payment", bank: "Checking · historical bank transaction"}
        view.set_preview(preview, captions.get, {})
        assert view.changes.rowCount() == 1
        endpoints = view.changes.item(0, 0).text()
        assert captions[loan] in endpoints and captions[bank] in endpoints
        assert "no new postings or allocation" in view.changes.item(0, 2).text()
        assert "Uncertain historical relationship" in view.details.toPlainText()
        assert view.changes.wordWrap() and view.changes.textElideMode() == Qt.ElideNone
        assert not preview.entries


def test_withdrawal_pair_keeps_note_in_history_and_removes_active_association(qtbot, tmp_path):
    path = tmp_path / "withdraw-view.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selection = LoanResolutionSelection(
            (loan,),
            associations=(LoanAssociationSelection(loan, bank, "Retained supporting note"),),
            allocations=(LoanClearingSelection(loan, bank, 50000),),
        )
        prepared = store.preview_loan_resolution(
            selection,
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reason="Explicit related allocation",
        )
        saved = store.post_loan_resolution(prepared)
        withdrawal = store.preview_withdraw_loan_resolution(
            saved.review_id,
            expected_version=saved.version,
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reason="Withdraw both relationship dimensions",
        )
        view = ReviewTables()
        qtbot.addWidget(view)
        view.set_preview(withdrawal, lambda row: "Lender" if row == loan else "Bank", {})
        proposed = [view.changes.item(row, 2).text() for row in range(view.changes.rowCount())]
        assert any("related evidence also removed; note retained in history" in value for value in proposed)
        assert not withdrawal.entries
