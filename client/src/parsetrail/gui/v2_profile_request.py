"""Explicit modal named requests for existing short dialog workflows.

The nested dialog keeps native events responsive while ProfileJobs delivers a
data-only service outcome. It never exposes a store, cursor or SQL connection.
"""

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout
from shiboken6 import isValid

from parsetrail.core.v2_profile_service import ProfileCommandCancelled
from parsetrail.core.v2_profile_store import ProfileFormatError
from parsetrail.gui.v2_profile_jobs import ProfileJobs


class _RequestProgress(QDialog):
    def __init__(self, parent, profile, *, write, expected, preferences_path, title):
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
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.buttons.setVisible(not write)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.jobs = ProfileJobs(self, profile, preferences_path=preferences_path)
        self.jobs.token = expected
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)

    def _completed(self, _key, value):
        self.value = value
        self.outcome = replace(self.jobs.last_outcome, value=value)
        self.accept()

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
    preferences_path=None,
    title="Checking profile",
    return_outcome=False,
):
    """Run one explicit request with window-local progress and exact completion."""
    owner = None
    current = parent
    while current is not None:
        candidate = getattr(current, "jobs", None) or getattr(current, "profile_jobs", None)
        if isinstance(candidate, ProfileJobs) and candidate.profile == profile.resolve():
            owner = candidate
            break
        current = current.parent()
    if expected is None and owner is not None:
        expected = owner.token
    dialog = _RequestProgress(
        parent, profile, write=write, expected=expected, preferences_path=preferences_path, title=title
    )
    try:
        dialog.jobs.submit("request", command, write=write)
        dialog.exec()
        if not isValid(dialog):
            raise ProfileFormatError("profile_request_owner_closed")
        if dialog.error is not None:
            raise ProfileFormatError(str(dialog.error)) from dialog.error
        if dialog.outcome is None:
            raise ProfileFormatError("profile_request_cancelled")
        if owner is not None and isValid(owner):
            owner.token = dialog.outcome.token if dialog.outcome.current else None
        return dialog.outcome if return_outcome else dialog.value
    finally:
        if isValid(dialog):
            dialog.value = dialog.outcome = None
            dialog.jobs.close()
            dialog.deleteLater()
