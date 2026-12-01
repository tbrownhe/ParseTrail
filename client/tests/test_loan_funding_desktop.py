"""Actual Qt deferred funding: no implied date, receipt selection or silent post."""

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_funding_review import LoanFundingReview
from parsetrail.gui.profile_jobs import _SERVICES, finish_profile_jobs
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from .qt_journey_helpers import JourneyArtifacts, activate
from .scoped_preferences_helpers import isolated_preferences
from .test_loan_setup import setup_profile


@pytest.fixture(autouse=True)
def cleanup_jobs():
    yield
    finish_profile_jobs()


def workspace(path):
    return Workspace.open(
        path,
        path.parent / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(path.parent / "preferences.json"),
    )


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_pending_zero_row_loan_card_and_unselected_receipts(qtbot, qapp, tmp_path, journey_artifacts, size):
    path = tmp_path / "public-pending.db"
    source, _ = setup_profile(path, bank=False)
    view = LoanDocumentReview(workspace(path), source)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    activate(qtbot, view)
    qtbot.waitUntil(lambda: not view.jobs.pending)
    assert view.setup_card.isVisible() and view.table.rowCount() == 0
    assert "2026-01-31" in view.setup_facts.text()
    assert "initial borrowing not posted" in view.setup_facts.text()
    assert view.setup_action.isEnabled() and view.setup_action.property("formState") == "ready"
    JourneyArtifacts(journey_artifacts, qapp, size).capture(f"pending-loan-{size[0]}", view)
    dialog = LoanFundingReview(workspace(path), view.loan_setups[0].setup_id)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.table.rowCount() == 0 and not dialog.confirm.isEnabled()
    assert not dialog.assertion.isChecked()
    assert "import the funding account" in dialog.status.text()
    JourneyArtifacts(journey_artifacts, qapp, size).capture(f"no-funding-evidence-{size[0]}", dialog)
    dialog.reject()
    assert view.request_cancel()


def test_receipt_requires_selection_assertion_preview_confirmation_and_reopens(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    path = tmp_path / "public-funded.db"
    setup_profile(path)
    with ProfileStore.open(path) as store:
        setup_id = store.loan_setup_snapshot().rows[0].setup_id
    dialog = LoanFundingReview(workspace(path), setup_id)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.table.rowCount() == 1 and not dialog.table.selectedItems()
    assert not dialog.confirm.isEnabled()
    dialog.table.selectRow(0)
    assert not dialog.confirm.isEnabled()
    dialog.assertion.setChecked(True)
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.preview is not None and dialog.confirm.isEnabled()
    assert "2026-01-15" in dialog.effects.text() and "no income or spending" in dialog.effects.text()
    JourneyArtifacts(journey_artifacts, qapp, (1280, 800)).capture("funding-ready-confirmation", dialog)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.event is not None and not dialog.confirm.isVisible()
    assert dialog.initial_posting_succeeded
    assert dialog.table.item(0, 4).text() == "Used by this borrowing · receipt counted once"
    assert dialog.explanation.text().startswith("Saved funding evidence")
    JourneyArtifacts(journey_artifacts, qapp, (1280, 800)).capture("funding-posted-history", dialog)
    dialog.reject()
    qtbot.waitUntil(lambda: path.resolve() not in _SERVICES)
    reopened = LoanFundingReview(workspace(path), setup_id)
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.waitUntil(lambda: not reopened.jobs.pending)
    assert reopened.event is not None and "Reviewed borrowing" in reopened.status.text()
    reopened.correction_reason.setText("Public correction check")
    qtbot.mouseClick(reopened.withdraw, Qt.LeftButton)
    qtbot.waitUntil(lambda: not reopened.jobs.pending)
    assert reopened.event is None and reopened.row.accounting_date is None
    reopened.reject()
