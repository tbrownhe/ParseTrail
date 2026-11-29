"""Changing import context must not resize or hide progress/cancellation."""

from pathlib import Path

import pytest
from parsetrail.core.v2_managed_originals import ManagedOriginalOutcome
from parsetrail.core.v2_workspace import BatchFileResult
from parsetrail.gui.v2_batch_import import V2ImportProgress
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, activate


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_context_and_result_lengths_keep_one_geometry_and_full_copyable_details(qtbot, qapp, journey_artifacts, size):
    parent = QWidget()
    parent.resize(*size)
    parent.show()
    activate(qtbot, parent)
    qapp.processEvents()
    paths = (
        Path("C:/Public synthetic intake/Short.csv"),
        Path("C:/Public synthetic intake")
        / ("Very long public statement folder/" * 12)
        / ("Statement 名称 " * 18 + ".pdf"),
        Path("C:/Public synthetic intake/End.csv"),
    )
    progress = V2ImportProgress(paths, parent)
    destroyed = []
    progress.destroyed.connect(lambda: destroyed.append(QThread.currentThread() == qapp.thread()))
    cancelled = []
    progress.cancel_remaining.connect(lambda: cancelled.append(True))
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        progress.present()
        qtbot.waitUntil(progress.isVisible)
        qtbot.waitUntil(lambda: progress.windowHandle().isExposed())
        qapp.processEvents()
        geometry = progress.geometry()
        cancel_geometry = progress.cancel_button.geometry()
        assert parent.frameGeometry().contains(progress.frameGeometry())
        artifacts.capture("01-short-file-stable-progress", progress)
        phases = (
            "Reading and checking the document…",
            "Saving the confirmed original, accounts and assignments…",
            "Skipping this file… Provisional accounts are not saved.",
            "Finishing the batch report…",
        )
        outcomes = (
            BatchFileResult(paths[0], "imported", organization=ManagedOriginalOutcome("moved")),
            BatchFileResult(
                paths[1],
                "imported",
                organization=ManagedOriginalOutcome("pending", reason="intake_changed_since_import_started"),
            ),
            BatchFileResult(paths[2], "failed", error_code="import_outcome_unconfirmed"),
        )
        for index, phase in enumerate(phases):
            path = paths[index % len(paths)]
            progress.set_current(index % len(paths) + 1, path, phase)
            progress.update_outcomes(outcomes[: min(index + 1, len(outcomes))])
            # Account review temporarily hides this same reusable dialog.
            progress.hide()
            qapp.processEvents()
            progress.present()
            qtbot.waitUntil(lambda: progress.windowHandle().isExposed())
            activate(qtbot, progress)
            qapp.processEvents()
            assert progress.geometry() == geometry
            assert progress.cancel_button.geometry() == cancel_geometry
            assert progress.selected_path.text() == str(path)
            assert progress.phase.heightForWidth(progress.phase.width()) <= progress.phase.height()
            qtbot.waitUntil(progress.body.hasFocus)
            qtbot.keyClick(progress.body, Qt.Key_Tab)
            assert progress.cancel_button.hasFocus()

        progress.set_current(2, paths[1], phases[1])
        progress.update_outcomes(outcomes[:2])
        qapp.processEvents()
        assert "…" in progress.file_context.text()
        assert progress.file_context.accessibleName().endswith(paths[1].name)
        assert progress.selected_path.toolTip() == str(paths[1])
        assert paths[1].name in progress.outcomes.text()
        assert "check its current contents before retrying" in progress.outcomes.text()
        assert progress.outcome_details.verticalScrollBar().maximum() > 0
        artifacts.capture("02-long-file-and-scrollable-recovery", progress)

        activate(qtbot, progress)
        qtbot.mouseClick(progress.selected_path, Qt.LeftButton)
        qtbot.keyClick(progress.selected_path, Qt.Key_A, Qt.ControlModifier)
        qtbot.keyRelease(progress.selected_path, Qt.Key_Control)
        assert progress.selected_path.selectedText() == str(paths[1])
        progress.outcome_details.verticalScrollBar().setValue(progress.outcome_details.verticalScrollBar().maximum())
        artifacts.capture("03-full-recovery-guidance-discoverable", progress)

        progress.reject()
        progress.reject()
        progress.close()
        qapp.processEvents()
        assert cancelled == [True] and progress.isVisible()
        assert "Waiting for the current operation to stop safely" in progress.phase.text()
        assert not progress.cancel_button.isEnabled()
        assert progress.geometry() == geometry
        artifacts.capture("04-cancelling-same-geometry", progress)
        progress.finish()
        assert not progress.isVisible()
    finally:
        progress.finish()
        parent.close()
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(parent) and not isValid(progress)
    assert destroyed == [True]


def test_full_path_copy_is_not_the_elided_heading(qtbot, qapp):
    # Keep the portable clipboard assertion separate from native geometry. This
    # Windows remote session refuses OpenClipboard (COM 0x800401d0), including
    # outside the sandbox; native geometry still verifies full text selection.
    if qapp.platformName() != "offscreen":
        pytest.skip("Exact clipboard assertion uses the isolated offscreen clipboard; native clipboard unavailable")
    path = Path("C:/Public synthetic intake") / ("Long folder/" * 20) / ("Public statement " * 16 + ".pdf")
    progress = V2ImportProgress((path,))
    try:
        progress.present()
        activate(qtbot, progress)
        qtbot.mouseClick(progress.selected_path, Qt.LeftButton)
        qtbot.keyClick(progress.selected_path, Qt.Key_A, Qt.ControlModifier)
        qtbot.keyClick(progress.selected_path, Qt.Key_C, Qt.ControlModifier)
        assert QApplication.clipboard().text() == str(path)
    finally:
        qtbot.keyRelease(progress.selected_path, Qt.Key_Control)
        progress.finish()
        progress.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(progress)
