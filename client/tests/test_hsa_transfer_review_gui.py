"""Both review scopes expose explicit HSA transfer consent with cash-only limits."""

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.global_review import GlobalReview
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo
from .scoped_preferences_helpers import isolated_preferences
from .test_hsa_cash_dialog import hsa_source as hsa_source
from .test_hsa_cash_dialog import profile
from .test_hsa_transfer_review import hsa_rows


@pytest.mark.parametrize("scope", ("statement", "profile"))
def test_hsa_transfer_choice_cancel_save_and_cash_only_qualification(
    qtbot, qapp, tmp_path, hsa_source, journey_artifacts, monkeypatch, scope
):
    path = tmp_path / "hsa.db"
    evidence = profile(path, hsa_source)
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    view = (
        CashActivityReview(path, evidence.source_sha256, workspace=workspace)
        if scope == "statement"
        else GlobalReview(workspace)
    )
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _owner, title, text: warnings.append((title, text)) or QMessageBox.Ok
    )
    view.resize(1280, 800)
    view.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1280, 800))
    row_id = hsa_rows(evidence)[0]
    panel = view.batch if scope == "statement" else view
    try:
        wait_for_jobs(view)
        qtbot.waitUntil(lambda: not view.columns.presentation.pending and not view.tag_bar.jobs.pending, timeout=15000)
        if scope == "statement":
            view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
            view.navigation.select_ids((row_id,))
            view.batch.select_scope()
        else:
            view.state.setCurrentIndex(view.state.findData("all"))
            view.queue_tabs.setCurrentIndex(view._queue_keys.index("receipts"))
            view._select_ids((row_id,))
        assert view.purpose.findData("transfer") >= 0
        assert view.purpose.findData("asset_purchase") < 0 and view.purpose.findData("asset_purchase_return") < 0
        choose_combo(qtbot, view.purpose, "transfer")
        assert not view.category.isEnabled() and panel.stage_button.isEnabled()
        assert view.reason.text() == "Initial Review"
        qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
        assert set(panel.staged) == {row_id}
        artifacts.capture("01-hsa-transfer-selected-and-staged", view)

        def confirm(accept):
            steps = ModalSteps(qtbot)

            def inspect(dialog):
                text = dialog.findChild(QPlainTextEdit).toPlainText()
                assert "Cash component only" in text and "whole HSA" in text
                assert "No financial entries" in text and "matching is a separate review" in text
                artifacts.capture(
                    "02-cash-only-transfer-confirmation" if accept else "02-cancel-cash-only-preview", dialog
                )
                box = dialog.findChild(QDialogButtonBox)
                button = (
                    next(button for button in box.buttons() if button.text() == "Confirm and save set")
                    if accept
                    else box.button(QDialogButtonBox.Cancel)
                )
                qtbot.mouseClick(button, Qt.LeftButton)

            steps.arm((QDialog, inspect))
            qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
            steps.finish()
            wait_for_jobs(view)

        confirm(False)
        assert set(panel.staged) == {row_id}
        with ProfileStore.open(path, read_only=True) as store:
            assert not store.pending_transfer_snapshot().rows and store._active_journal_entries() == ()
        confirm(True)
        assert not warnings and not panel.staged
        with ProfileStore.open(path, read_only=True) as store:
            pending = store.pending_transfer_snapshot().rows
            assert len(pending) == 1 and pending[0].row_id == row_id and pending[0].status == "waiting"
            assert pending[0].review.movement.tracking_scope == "cash_component"
            assert store._active_journal_entries() == () and store._active_consumed() == {}
        if scope == "profile":
            view.queue_tabs.setCurrentIndex(view._queue_keys.index("other"))
        artifacts.capture("03-saved-transfer-awaits-matching", view)
    finally:
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
        qtbot.waitUntil(view.columns.prepare_close, timeout=15000)
        qtbot.waitUntil(lambda: not view.columns.presentation.pending, timeout=15000)
        panel.staged.clear()
        view.reason.clear()
        assert view.request_cancel() if scope == "statement" else view.shutdown()
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(view)
