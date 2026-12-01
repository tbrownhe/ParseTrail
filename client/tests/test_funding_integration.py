"""Funding and signed card transfers join the separate relationship workflow."""

import pytest
from parsetrail.core.preferences import save_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.card_purchase_review import CardPurchaseReview
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_core_journey import cleanup
from .test_document_browser import wait_for_inventory
from .test_flexible_funding import deposit, funding, signed_card_profile
from .test_loan_payments import PREFERENCES
from .test_origination import origination_profile
from .test_review_advance import save_staged


def workspace_for(path, tmp_path):
    prefs = tmp_path / "prefs.json"
    save_preferences(isolated_preferences(prefs), PREFERENCES)
    return Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(prefs))


def test_negative_card_transfer_is_selectable_and_saves_intent_without_posting(
    qtbot, qapp, tmp_path, journey_artifacts
):
    path = tmp_path / "cards.db"
    _incoming, evidence = signed_card_profile(path)
    workspace = workspace_for(path, tmp_path)
    view = CardPurchaseReview(workspace, evidence.source_sha256)
    qtbot.addWidget(view)
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    negative = next(i for i, row in enumerate(view.model.rows) if row.amount_minor < 0)
    row_id = view.model.rows[negative].row_id
    view.table.selectRow(negative)
    assert view.purpose.findData("transfer") >= 0
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    view.batch.stage_button.click()
    assert len(view.batch.staged) == 1
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("negative-card-transfer-staged", view)
    save_staged(qtbot, view)
    with ProfileStore.open(path, read_only=True) as store:
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone() == (0,)
        state = store.pending_transfer_snapshot(evidence.source_sha256)
        assert len(state.rows) == 1 and len(state.history) == 1
        intent = state.rows[0]
        assert intent.row_id == row_id and intent.active and intent.review.account_id == "new"
        assert intent.review.movement.amount_minor == -1000
    assert view.request_cancel()
    view.close()


@pytest.mark.parametrize("empty_inventory", [False, True], ids=["retained-inventory", "loading-empty-inventory"])
def test_funding_expectation_matches_actual_receipt_and_returns_to_source(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, empty_inventory
):
    path = tmp_path / "funding.db"
    _bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_origination(funding(store, row, destination_account_id="bank"))
        deposit(store)
    workspace = workspace_for(path, tmp_path)
    window = WorkspaceWindow(workspace)
    window.resize(1280, 800)
    window.show()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    try:
        wait_for_inventory(window)
        window._open_transfers(row)
        view = window._transfers_view
        wait_for_jobs(view)
        assert view._current().id == event.event_id
        assert "Expected destination:" in view.saved_context.text()
        assert "Full acquisition cost is unknown" in view.saved_context.text()
        view.corrections.setChecked(True)
        view.correction_reason.setText("Inspect source first")
        assert not view.withdraw_posting_button.isVisible()
        view.manual_candidates_button.click()
        view.counterpart.setCurrentIndex(1)
        confirmations = []

        def confirm(_parent, _title, text):
            confirmations.append(text)
            return QMessageBox.Yes

        monkeypatch.setattr(QMessageBox, "question", confirm)
        qtbot.mouseClick(view.match_button, Qt.LeftButton)
        wait_for_jobs(view)
        assert "unreviewed source" in confirmations[0] and "nothing is saved yet" in confirmations[0]
        with ProfileStore.open(path, read_only=True) as store:
            assert len(store._active_journal_entries()) == 1
            assert store.resolution_snapshot(preferences=PREFERENCES).links == ()
        modals = ModalSteps(qtbot)

        def confirm_set(dialog):
            text = dialog.findChild(QPlainTextEdit).toPlainText()
            assert "assumed" in text and "Already posted" in text
            assert "Post this missing source side" in text
            assert "2026-01-15" in text and "2026-01-16" in text
            button = next(
                button for button in dialog.findChild(QDialogButtonBox).buttons() if button.text() == "Confirm matches"
            )
            qtbot.mouseClick(button, Qt.LeftButton)

        modals.arm((QDialog, confirm_set))
        qtbot.mouseClick(view.batch_button, Qt.LeftButton)
        modals.finish()
        wait_for_jobs(view)
        view.filter.setCurrentIndex(view.filter.findData("matched"))
        view.focus_row(row)
        assert view._current().kind == "origination" and view.counterpart_source.isEnabled()
        JourneyArtifacts(journey_artifacts, qapp, (1280, 800)).capture("financing-matched", window)
        # Match completion may finish its transfer read before the workspace
        # inventory. Retain same-profile read navigation, and exercise recovery
        # with no verified map as on first load, without losing the click.
        wait_for_inventory(window)
        with monkeypatch.context() as held_inventory:
            held_inventory.setattr(window, "_start_inventory", lambda: None)
            window.refresh()
            wait_for_jobs(view)
            assert view.source_button.isEnabled()
            assert window.inventory_pending and event.source_sha256 in window._document_summaries
            if empty_inventory:
                window._document_summaries.clear()
            view.source_button.click()
            if empty_inventory:
                assert window._pending_report_source is not None
                assert "Preparing the selected source" in window.status.text()
        window._start_inventory()
        qtbot.waitUntil(lambda: window._review_widget is not None, timeout=15000)
        wait_for_jobs(window._review_widget)
        assert window.navigation.currentRow() == window.REVIEW
        assert window._review_source_id == event.source_sha256
        assert window.back_to_report_button.text() == "Back to transfers"
        window.back_to_report_button.click()
        wait_for_jobs(view)
        assert window.navigation.currentRow() == window.TRANSFERS
        assert view._current().id == event.event_id and view.filter.currentData() == "matched"
    finally:
        cleanup(window)


@pytest.mark.parametrize("cancel", ["navigation", "profile", "generation", "missing-source"])
def test_loading_source_handoff_rejects_changed_scope_or_unknown_source(qtbot, tmp_path, monkeypatch, cancel):
    path = tmp_path / "guarded-funding.db"
    _bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_origination(funding(store, row, destination_account_id="bank"))
    workspace = workspace_for(path, tmp_path)
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        window._open_transfers(row)
        wait_for_jobs(window._transfers_view)
        window.refresh()
        window._document_summaries.clear()
        source_id = "f" * 64 if cancel == "missing-source" else event.source_sha256
        window._review_report_source(source_id, row)
        assert window._pending_report_source is not None and window._review_widget is None
        if cancel == "navigation":
            window.navigation.setCurrentRow(window.DOCUMENTS)
        elif cancel == "profile":
            with monkeypatch.context() as changed:
                changed.setattr(workspace, "profile_path", tmp_path / "different-profile.db")
                window._resume_report_source()
        elif cancel == "generation":
            window.refresh()
            window._resume_report_source()
        wait_for_inventory(window)
        qtbot.waitUntil(lambda: window._pending_report_source is None, timeout=15000)
        assert window._review_widget is None
        assert window.navigation.currentRow() == (window.DOCUMENTS if cancel == "navigation" else window.TRANSFERS)
        assert not (tmp_path / "different-profile.db").exists()
        if cancel == "missing-source":
            assert "source review was not opened" in window.status.text()
    finally:
        cleanup(window)
