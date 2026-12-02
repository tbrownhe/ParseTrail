"""Native busy feedback preserves request cancellation and disposal protocols."""

import threading
from threading import Event

import pytest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.gui.profile_jobs import finish_profile_jobs
from parsetrail.gui.profile_request import _RequestProgress, run_profile_request
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QWidget
from shiboken6 import isValid

from .test_profile_command_jobs import fresh_jobs


@pytest.mark.parametrize("write", [False, True], ids=["read-cancel", "confirmed-write"])
def test_busy_feedback_retains_cancel_and_confirmed_write_behavior(
    qtbot, tmp_path, monkeypatch, journey_artifacts, write
):
    parent = QWidget()
    qtbot.addWidget(parent)
    path, jobs = fresh_jobs(tmp_path, parent)
    qtbot.waitUntil(jobs.service.ready.done)
    entered, release = Event(), Event()
    method = "add_category_account" if write else "category_accounts"
    original = getattr(ProfileStore, method)
    observed, destroyed = [], []
    gui_thread = threading.get_ident()

    def blocked(store, *args):
        entered.set()
        assert release.wait(10)
        return original(store, *args)

    def inspect_pending():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, _RequestProgress) or not entered.is_set():
            return
        timer.stop()
        observed.append(dialog)
        dialog.destroyed.connect(lambda: destroyed.append(threading.get_ident()), Qt.DirectConnection)
        assert dialog.progress.parent() is dialog
        assert dialog.progress.isVisible()
        assert (dialog.progress.minimum(), dialog.progress.maximum()) == (0, 0)
        assert not dialog.progress.isTextVisible()
        assert dialog.progress.accessibleName() == "Request activity"
        assert "unknown" in dialog.progress.accessibleDescription()
        assert dialog.progress.focusPolicy() == Qt.NoFocus
        assert dialog.grab().save(str(journey_artifacts / "01-busy.png"))
        QTest.qWait(220)
        assert dialog.grab().save(str(journey_artifacts / "02-busy-later.png"))
        if write:
            assert not dialog.buttons.isVisible()
            assert not dialog.close()
            assert dialog.isVisible() and dialog.jobs.writing
            assert "Waiting for its saved result" in dialog.status.text()
        else:
            cancel = dialog.buttons.button(QDialogButtonBox.Cancel)
            assert cancel.isVisible() and cancel.isEnabled()
            cancel.setFocus()
            assert cancel.hasFocus()
            QTest.keyClick(cancel, Qt.Key_Space)
            assert dialog.isVisible() and not cancel.isEnabled()
            assert "Canceling this read" in dialog.status.text()
        assert (dialog.progress.minimum(), dialog.progress.maximum()) == (0, 0)
        assert dialog.grab().save(str(journey_artifacts / "03-waiting-for-completion.png"))
        release.set()

    monkeypatch.setattr(ProfileStore, method, blocked)
    timer = QTimer(parent)
    timer.setInterval(10)
    timer.timeout.connect(inspect_pending)
    timer.start()
    try:
        if write:
            command = StoreCommand("add_category_account", ("expense:busy", "Synthetic busy check", "expense"))
            outcome = run_profile_request(parent, path, command, controller=jobs, write=True, return_outcome=True)
            assert outcome.committed and outcome.current
        else:
            with pytest.raises(ProfileFormatError, match="profile_request_cancelled"):
                run_profile_request(parent, path, StoreCommand("category_accounts"), controller=jobs)
        assert len(observed) == 1 and not jobs.pending
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(observed[0]) and destroyed == [gui_thread]
    finally:
        release.set()
        timer.stop()
        jobs.close()
        finish_profile_jobs()
    with ProfileStore.open(path, read_only=True) as store:
        assert ("expense:busy" in {item.id for item in store.category_accounts()}) is write


def test_completed_requests_dispose_busy_children_on_gui_thread(qtbot, tmp_path, monkeypatch):
    parent = QWidget()
    qtbot.addWidget(parent)
    path, jobs = fresh_jobs(tmp_path, parent)
    qtbot.waitUntil(jobs.service.ready.done)
    original = _RequestProgress.__init__
    dialogs, bars, destroyed = [], [], []
    gui_thread = threading.get_ident()

    def watched(dialog, *args, **kwargs):
        original(dialog, *args, **kwargs)
        dialogs.append(dialog)
        bars.append(dialog.progress)
        dialog.progress.destroyed.connect(lambda: destroyed.append(threading.get_ident()), Qt.DirectConnection)

    monkeypatch.setattr(_RequestProgress, "__init__", watched)
    try:
        for _ in range(3):
            result = run_profile_request(parent, path, StoreCommand("category_accounts"), controller=jobs)
            assert result
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert all(not isValid(widget) for widget in (*dialogs, *bars))
        assert destroyed == [gui_thread] * 3
        assert not jobs.pending and isValid(jobs)
    finally:
        jobs.close()
        finish_profile_jobs()
