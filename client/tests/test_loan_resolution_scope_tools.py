"""Bulk account scope changes preserve explicit staged bank relationships."""

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.loan_activity_resolution import LoanActivityResolution, _LinkBankDialog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_loan_activity_resolution import prepared, select_candidate
from .test_loan_activity_resolution import profile_host as profile_host


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_bulk_narrowing_needs_no_individual_exclusions_and_keeps_draft(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        for i in range(16):
            add_test_financial_account(
                store, FinancialAccount(f"context:{i}", f"Historical checking {i:02d}", "asset", "synthetic")
            )
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    select_candidate(view, bank)

    def accept(dialog):
        dialog.amount.setText("500.00")
        dialog._accept()
        assert dialog.result() == QDialog.Accepted, dialog.error.text()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", accept)
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    before = view._selection()
    assert len(before.allocations) == 1
    view.steps.setCurrentIndex(0)
    qtbot.mouseClick(view.coverage_panel.select_none, Qt.LeftButton)
    assert view.scope.account_ids == () and not view.jobs.pending
    table = view.coverage_panel.table
    assert table.rowCount() == 17 and table.isEnabled()
    for row in range(table.rowCount()):
        if table.item(row, 0).data(Qt.UserRole) in {"bank", "context:0"}:
            table.item(row, 0).setCheckState(Qt.Checked)
    assert set(view.scope.account_ids) == {"bank", "context:0"}
    assert view._selection() == before
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("bulk-narrowed-two-accounts-draft-retained", view)
    qtbot.mouseClick(view.search_available, Qt.LeftButton)
    wait_for_jobs(view)
    assert set(view.snapshot.scope.account_ids) == {"bank", "context:0"}
    assert view._selection() == before
    assert len(view.snapshot.coverage_accounts) == 17
    view.steps.setCurrentIndex(0)
    qtbot.mouseClick(view.coverage_panel.select_all, Qt.LeftButton)
    assert len(view.scope.account_ids) == 17 and view._selection() == before
    assert view.request_cancel()
    view.close()
