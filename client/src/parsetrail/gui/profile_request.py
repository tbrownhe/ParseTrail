"""Explicit modal named requests for existing short dialog workflows.

The nested dialog keeps native events responsive while ProfileJobs delivers a
data-only service outcome. It never exposes a store, cursor or SQL connection.
"""

from dataclasses import replace

from PySide6.QtCore import QEventLoop, QObject, Qt, QTimer
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QVBoxLayout
from shiboken6 import isValid

from parsetrail.core.profile_service import ProfileCommandCancelled
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.profile_jobs import FileJobs, ProfileJobs, cancel_profile_admission


class _RequestProgress(QDialog):
    def __init__(self, parent, profile, *, write, expected, preferences_paths, title, controller=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(420)
        self.outcome = self.value = self.error = None
        self._cancel_requested = False
        layout = QVBoxLayout(self)
        self.status = QLabel("Finishing the confirmed action…" if write else "Checking current profile data…")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Request activity")
        self.progress.setAccessibleDescription("The request is running. The remaining time is unknown.")
        layout.addWidget(self.progress)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.buttons.setVisible(not write)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._owns_controller = controller is None
        try:
            self.jobs = (
                controller
                if controller is not None
                else ProfileJobs(self, profile, preferences_paths=preferences_paths)
            )
            if self.jobs.profile != profile.resolve() or self.jobs.pending:
                raise ValueError("profile_request_controller_unavailable")
        except BaseException:
            self.deleteLater()
            raise
        self.jobs.token = expected
        self._connections = (
            self.jobs.completed.connect(self._completed),
            self.jobs.failed.connect(self._failed),
            self.jobs.busy_changed.connect(self._busy),
        )

    def _completed(self, _key, value):
        self.value = value
        self.outcome = replace(self.jobs.last_outcome, value=value) if self.jobs.last_outcome is not None else None
        self.accept()

    def exec_delayed(self, delay):
        """Keep quick requests quiet; show the same cancellable modal if slow.

        This GUI-owned loop excludes input until the progress dialog is shown,
        so another account action cannot reenter the unfinished request. The
        loop stays alive independently if its requesting window is destroyed.
        """
        loop = QEventLoop()
        timer = QTimer(self)
        timer.setSingleShot(True)
        finished = self.finished.connect(loop.quit)
        destroyed = self.destroyed.connect(loop.quit)
        timer.timeout.connect(self._show_pending)
        timer.start(delay)
        try:
            if self.error is None and self.outcome is None:
                loop.exec(QEventLoop.ExcludeUserInputEvents)
            return self.result() if isValid(self) else QDialog.Rejected
        finally:
            if isValid(timer):
                timer.stop()
            QObject.disconnect(finished)
            QObject.disconnect(destroyed)
            loop.deleteLater()

    def _show_pending(self):
        if self.error is None and self.outcome is None:
            self.exec()

    def _failed(self, _key, error):
        self.error = error
        super().reject()

    def _busy(self, busy):
        if self._cancel_requested and not busy:
            self.error = ProfileCommandCancelled("profile_request_cancelled")
            super().reject()

    def reject(self):
        if self.jobs.writing:
            self.status.setText("Finishing the confirmed action. Waiting for its saved result…")
            return
        self._cancel_requested = True
        self.buttons.setEnabled(False)
        self.status.setText("Canceling this read…")
        self.jobs.cancel_reads()
        cancel_profile_admission(self.jobs)
        if not self.jobs.pending:
            self._busy(False)

    def closeEvent(self, event):
        self.reject()
        event.ignore()


def run_profile_request(
    parent,
    profile,
    command,
    *,
    write=False,
    expected=None,
    preferences_paths=None,
    title="Checking profile",
    return_outcome=False,
    controller=None,
    progress_delay=0,
):
    """Run one explicit request with window-local progress and exact completion."""
    owner = controller
    current = parent
    while current is not None and owner is None:
        candidate = getattr(current, "jobs", None) or getattr(current, "profile_jobs", None)
        if isinstance(candidate, ProfileJobs) and candidate.profile == profile.resolve():
            owner = candidate
            break
        current = current.parent()
    if expected is None and owner is not None:
        expected = owner.token
    dialog = _RequestProgress(
        parent,
        profile,
        write=write,
        expected=expected,
        preferences_paths=preferences_paths,
        title=title,
        controller=controller,
    )
    try:
        if not dialog.jobs.submit("request", command, write=write):
            raise ProfileFormatError("profile_request_controller_unavailable")
        # Confirmed commands enter the actor queue immediately. Construction
        # can fail synchronously before exec(), in which case opening the modal
        # would wait for a completion that has already been delivered.
        if dialog.error is None and dialog.outcome is None:
            if progress_delay:
                dialog.exec_delayed(progress_delay)
            else:
                dialog.exec()
        if not isValid(dialog):
            raise ProfileFormatError("profile_request_owner_closed")
        if dialog.error is not None:
            if isinstance(dialog.jobs, FileJobs):
                raise dialog.error
            raise ProfileFormatError(str(dialog.error)) from dialog.error
        if dialog.outcome is None and not isinstance(dialog.jobs, FileJobs):
            raise ProfileFormatError("profile_request_cancelled")
        if owner is not None and isValid(owner) and dialog.outcome is not None:
            owner.token = dialog.outcome.token if dialog.outcome.current else None
        if return_outcome and isinstance(dialog.jobs, FileJobs):
            raise TypeError("file_operation_has_no_profile_token")
        return dialog.outcome if return_outcome else dialog.value
    finally:
        if isValid(dialog):
            dialog.value = dialog.outcome = None
            for connection in dialog._connections:
                QObject.disconnect(connection)
            if dialog._owns_controller:
                dialog.jobs.close()
            dialog.deleteLater()


def run_file_request(parent, scope, command, *, title, write=True):
    controller = FileJobs(parent, scope)
    try:
        return run_profile_request(parent, scope, command, title=title, write=write, controller=controller)
    finally:
        controller.close()
        controller.deleteLater()
