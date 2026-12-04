"""Explicit nonposting acknowledgment of reported-zero loan notices."""

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.evidence_preview import _money, preview_saved_source
from parsetrail.gui.form_state import install_form_styles, set_field_state
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs

QUALIFICATION = (
    "This acknowledges that the imported record reports zero. It does not verify earlier servicer history "
    "or establish that historical capitalized interest was zero. No category, journal or amount correction is created."
)


class LoanNoticeReview(QDialog):
    def __init__(self, workspace, source_sha256, focus_row_id, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace, self.source_sha256 = workspace, source_sha256
        self.jobs = ProfileJobs(self, workspace.profile_path, preferences_paths=workspace.preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.snapshot = None
        self.rows, self.latest, self.selected = {}, {}, {focus_row_id}
        self._request = None
        self._unconfirmed = self._close_after_job = self.outcome_may_have_changed = False
        self._rendering = False
        self._notice = ""
        self.setWindowTitle("Review zero-value capitalization notices")
        self.resize(900, 610)
        layout = QVBoxLayout(self)
        heading = QLabel("Acknowledge reported-zero capitalization")
        heading.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(heading)
        self.scope = QLabel("Loading this source's eligible zero-value notices…")
        self.scope.setWordWrap(True)
        layout.addWidget(self.scope)
        qualification = QLabel(QUALIFICATION)
        qualification.setWordWrap(True)
        layout.addWidget(qualification)
        tools = QHBoxLayout()
        self.select_pending = QPushButton("Select all unreviewed zero records in this source")
        self.select_pending.clicked.connect(self._select_pending)
        tools.addWidget(self.select_pending)
        self.clear_selection = QPushButton("Clear selection")
        self.clear_selection.clicked.connect(self._clear)
        tools.addWidget(self.clear_selection)
        tools.addStretch()
        layout.addLayout(tools)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ("Select", "Account", "Activity date", "Principal", "Interest", "Fee", "Total", "Review state")
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        for column in (1, 7):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._checked)
        self.table.itemSelectionChanged.connect(self._history)
        install_original_navigation(self.table, self, self._original_request, profile=workspace.profile_path)
        layout.addWidget(self.table, 1)
        self.history = QPlainTextEdit("Select a row to inspect its retained review history.")
        self.history.setReadOnly(True)
        self.history.setMinimumHeight(90)
        self.history.setMaximumHeight(140)
        self.history.setAccessibleName("Zero notice source and review history")
        layout.addWidget(self.history)
        form = QFormLayout()
        self.reason = QLineEdit("Reviewed reported zero; earlier-servicer capitalization remains unverified.")
        self.reason.setMaxLength(500)
        self.reason.textChanged.connect(self._actions)
        form.addRow("Review reason *", self.reason)
        layout.addLayout(form)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setMaximumHeight(5)
        layout.addWidget(self.loading)
        actions = QHBoxLayout()
        self.acknowledge = QPushButton("Acknowledge zero records")
        self.acknowledge.clicked.connect(self._acknowledge)
        actions.addWidget(self.acknowledge)
        self.reopen = QPushButton("Reopen for review")
        self.reopen.clicked.connect(self._reopen)
        actions.addWidget(self.reopen)
        self.reload = QPushButton("Refresh saved history")
        self.reload.clicked.connect(self.refresh)
        actions.addWidget(self.reload)
        self.source_button = QPushButton("View source evidence…")
        self.source_button.clicked.connect(self._source)
        actions.addWidget(self.source_button)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self):
        if self.jobs.writing:
            return
        self.jobs.submit(
            "snapshot",
            StoreCommand(
                "loan_document_snapshot", (self.workspace.preferences(),), {"source_sha256": self.source_sha256}
            ),
        )

    def _completed(self, key, result):
        if key == "write":
            self.outcome_may_have_changed = True
            self._unconfirmed = False
            self._notice = (
                "Saved acknowledgment. No posting was created."
                if self._request[1]["action"] == "reviewed"
                else "Reopened for review. Prior acknowledgments remain in history."
            )
            self._request = None
            self.refresh()
            return
        self.snapshot = result
        self.rows = {row.row_id: row for row in result.loan.components if row.row_id in result.notice_row_ids}
        self.latest = {review.row_id: review for review in result.notice_reviews}
        self.selected.intersection_update(self.rows)
        if self._unconfirmed and self._request is not None:
            rows, request = self._request
            expected = dict(request["expected_revisions"])
            matched = all(
                row in self.latest
                and self.latest[row].prior_revision_id == expected[row]
                and self.latest[row].action == request["action"]
                and self.latest[row].reason == request["reason"]
                and self.latest[row].request_basis == request["expected_basis_sha256"]
                for row in rows
            )
            self._notice = (
                "Saved outcome verified in retained history."
                if matched
                else "The exact outcome was not found. Inspect current history before making another explicit choice."
            )
            self._unconfirmed = False
            self._request = None
        self._rendering = True
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows.values()):
            parts = {part.role: part.amount.minor for part in row.fact.components}
            values = (
                "",
                row.account_name or "Unknown",
                row.activity_date or "Unknown",
                *(_money(parts[role]) for role in ("principal", "interest", "fee")),
                _money(row.amount_minor),
                "Acknowledged · no posting" if self._acknowledged(row.row_id) else "Needs review",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, row.row_id)
                item.setToolTip(value)
                if column == 0:
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if row.row_id in self.selected else Qt.Unchecked)
                self.table.setItem(index, column, item)
        self._rendering = False
        self.scope.setText(
            f"This source: {len(self.rows)} eligible CAPITALIZED INTEREST records · {sum(self._acknowledged(row) for row in self.rows)} acknowledged without posting. Account currency USD; source currency undeclared."
        )
        self.status.setText(
            self._notice or "Select the records to acknowledge, review the reason, then confirm the selected set."
        )
        self._history()
        self._actions()

    def _acknowledged(self, row):
        return row in self.latest and self.latest[row].action == "reviewed"

    def _checked(self, item):
        if self._rendering or item.column() != 0:
            return
        row = item.data(Qt.UserRole)
        (self.selected.add if item.checkState() == Qt.Checked else self.selected.discard)(row)
        self._actions()

    def _select_pending(self):
        self.selected = {row for row in self.rows if not self._acknowledged(row)}
        self._sync_checks()

    def _clear(self):
        self.selected.clear()
        self._sync_checks()

    def _sync_checks(self):
        self._rendering = True
        for index in range(self.table.rowCount()):
            item = self.table.item(index, 0)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in self.selected else Qt.Unchecked)
        self._rendering = False
        self._actions()

    def _actions(self, *_args):
        if not hasattr(self, "acknowledge"):
            return
        ready = self.snapshot is not None and not self.jobs.pending and not self._unconfirmed
        count = len(self.selected)
        reason = bool(self.reason.text().strip())
        self.acknowledge.setText(f"Acknowledge {count} zero {'record' if count == 1 else 'records'}")
        self.reopen.setText(f"Reopen {count} for review")
        self.acknowledge.setEnabled(
            ready and reason and count > 0 and all(not self._acknowledged(row) for row in self.selected)
        )
        self.reopen.setEnabled(ready and reason and count > 0 and all(self._acknowledged(row) for row in self.selected))
        self.select_pending.setEnabled(ready)
        self.clear_selection.setEnabled(ready)
        self.table.setEnabled(ready)
        self.reason.setEnabled(not self.jobs.pending and not self._unconfirmed)
        self.reload.setEnabled(not self.jobs.pending)
        self.source_button.setEnabled(not self.jobs.pending)
        set_field_state(self.reason, "ready" if reason else "required")
        set_field_state(self.acknowledge, "ready" if self.acknowledge.isEnabled() else "neutral")
        if ready and count and not self.acknowledge.isEnabled() and not self.reopen.isEnabled():
            self.status.setText("Enter a reason and select either unreviewed or acknowledged records for this batch.")

    def _acknowledge(self):
        self._write("reviewed", self.acknowledge)

    def _reopen(self):
        self._write("reopened", self.reopen)

    def _write(self, action, button):
        if not button.isEnabled():
            return
        rows = tuple(row for row in self.rows if row in self.selected)
        request = {
            "action": action,
            "reason": self.reason.text().strip(),
            "expected_basis_sha256": self.snapshot.loan.basis_sha256,
            "expected_revisions": tuple(
                (row, self.latest[row].revision_id if row in self.latest else None) for row in rows
            ),
        }
        self._request = rows, request
        self.jobs.submit("write", StoreCommand("write_loan_notice_reviews", (rows,), request), write=True)
        self.status.setText("Saving the explicit selected set atomically. No money will be posted…")

    def _history(self):
        item = self.table.item(self.table.currentRow(), 0)
        row_id = item.data(Qt.UserRole) if item else None
        if row_id not in self.rows:
            self.history.setPlainText("Select a row to inspect its retained review history.")
            return
        row = self.rows[row_id]
        lines = [f"{row.account_name} · {row.activity_date or 'Unknown date'} · {row.description}"]
        if self.snapshot is not None:
            lines.extend(
                f"{review.created_at} · {'Acknowledged without posting' if review.action == 'reviewed' else 'Reopened'}\n{review.reason}"
                for review in reversed(self.snapshot.notice_reviews)
                if review.row_id == row_id
            )
        self.history.setPlainText("\n\n".join(lines))

    def _original_request(self, index):
        item = self.table.item(index.row(), 0)
        row = self.rows.get(item.data(Qt.UserRole)) if item else None
        return OriginalRowRequest(row.row_id, row.source_sha256, row.description) if row else None

    def _source(self):
        try:
            exec_disposable(preview_saved_source(self.workspace.profile_path, self.source_sha256, parent=self))
        except (ProfileFormatError, sqlite3.Error, OSError):
            self.status.setText("Source evidence could not be opened. Refresh saved history before continuing.")

    def _failed(self, key, error):
        if key == "snapshot":
            self.snapshot = None
        if key == "write":
            self.outcome_may_have_changed = True
        if isinstance(error, ProfileCommitUncertain):
            self._unconfirmed = True
            self.status.setText("Save outcome unconfirmed. Refresh saved history before another choice.")
        else:
            self.status.setText("The current review could not be verified. Choices are retained. " + str(error))
        self._actions()

    def _busy(self, busy):
        self.loading.setVisible(busy)
        self._actions()
        if not busy and self._close_after_job:
            self._close_after_job = False
            self.close()

    def done(self, result):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed change before closing…")
            return
        super().done(result)

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_after_job = True
            event.ignore()
            return
        super().closeEvent(event)
