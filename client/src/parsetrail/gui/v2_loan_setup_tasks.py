"""A discoverable queue of unposted borrowing decisions, separate from import."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_document_browser import profile_revision
from parsetrail.gui.v2_evidence_preview import _money, preview_saved_source
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_profile_jobs import ProfileJobs


class V2LoanSetupTasks(QDialog):
    changed = Signal()
    source_requested = Signal(str)

    def __init__(self, workspace, parent=None, *, source_sha256s=None):
        super().__init__(parent)
        self.workspace, self.source_sha256s = workspace, source_sha256s
        self.tasks = ()
        self.setWindowTitle("Loan setup needs review")
        self.resize(1050, 700)
        install_form_styles(self)
        layout = QVBoxLayout(self)
        title = QLabel("These statements are saved. Initial borrowing stays unposted until setup is confirmed.")
        title.setWordWrap(True)
        layout.addWidget(title)
        scope_row = QHBoxLayout()
        self.scope = QLabel("Showing setup for accounts included in this import.")
        self.scope.setWordWrap(True)
        scope_row.addWidget(self.scope, 1)
        self.show_all = QPushButton("Show all outstanding setup")
        self.show_all.clicked.connect(self._show_all)
        scope_row.addWidget(self.show_all)
        self.scope.setVisible(source_sha256s is not None)
        self.show_all.setVisible(source_sha256s is not None)
        layout.addLayout(scope_row)
        self.status = QLabel("Finding outstanding loan setup…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.loading = QProgressBar(self)
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setAccessibleName("Finding outstanding loan setup")
        self.loading.hide()
        layout.addWidget(self.loading)
        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName("Outstanding loan setup by account")
        self.table.setHorizontalHeaderLabels(("Account", "Next step", "Why waiting"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.PlainText)
        layout.addWidget(self.details)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.action = buttons.addButton("Review selected setup…", QDialogButtonBox.ActionRole)
        self.evidence = buttons.addButton("View original…", QDialogButtonBox.ActionRole)
        self.action.clicked.connect(self._review)
        self.evidence.clicked.connect(self._original)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._selection_changed)
        self.refresh()

    def refresh(self):
        sources = self.source_sha256s
        self.status.setText("Checking saved loan statements and possible funding deposits…")
        self.jobs.submit("tasks", StoreCommand("loan_setup_tasks", (sources,), {}))

    def _show_all(self):
        self.source_sha256s = None
        self.scope.hide()
        self.show_all.hide()
        self.refresh()

    def _loaded(self, _key, groups):
        self.tasks = tuple(task for group in groups for task in group.tasks)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.tasks))
        for index, task in enumerate(self.tasks):
            next_step = "Review loan origination" if task.kind == "capital_origination" else "Find funding transaction"
            for column, text in enumerate((task.account_name, next_step, task.explanation)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(index, column, item)
        self.table.blockSignals(False)
        if self.tasks:
            self.table.selectRow(0)
        self.status.setText(
            f"{len(groups)} account(s) need loan setup. Choose one to continue."
            if self.tasks
            else "No loan setup is waiting for accounts in this import. Show all outstanding setup to check other accounts."
            if self.source_sha256s is not None
            else "No loan setup is waiting. You can close this window."
        )
        self._selection_changed()

    def _current(self):
        rows = self.table.selectionModel().selectedRows()
        return self.tasks[rows[0].row()] if rows and rows[0].row() < len(self.tasks) else None

    def _selection_changed(self, *_args):
        task = self._current()
        available = task is not None and not self.jobs.pending
        self.loading.setVisible(self.jobs.pending)
        self.show_all.setEnabled(not self.jobs.pending)
        self.action.setEnabled(available)
        self.evidence.setEnabled(available)
        self.action.setText(
            "Inspect setup prerequisite…"
            if task and task.status == "blocked"
            else "Review loan origination…"
            if task and task.kind == "capital_origination"
            else "Find funding transaction…"
            if task
            else "Review selected setup…"
        )
        self.action.setMinimumWidth(self.action.sizeHint().width())
        set_field_state(self.action, "ready" if available else "neutral")
        self.details.setText(
            f"{task.account_name} · {_money(task.amount_minor) if task.amount_minor is not None else 'Amount unknown'}"
            + (f" · statement as of {task.statement_as_of}" if task.statement_as_of else "")
            + "\n"
            + task.explanation
            if task
            else ""
        )

    def _review(self):
        task = self._current()
        if task is None or self.jobs.pending:
            return
        if task.account_id is None:
            self.source_requested.emit(task.source_sha256)
            self.accept()
            return
        revision = profile_revision(self.workspace.profile_path)
        if task.kind == "capital_origination":
            from parsetrail.gui.v2_loan_origination_review import V2LoanOriginationReview

            dialog = V2LoanOriginationReview(
                self.workspace,
                self,
                source_sha256=task.source_sha256,
                focus_row_id=task.task_id.removeprefix("loan-origination:"),
            )
        else:
            from parsetrail.gui.v2_loan_funding_review import V2LoanFundingReview

            dialog = V2LoanFundingReview(self.workspace, task.task_id, self)
        exec_disposable(dialog)
        # Returning from inspection is not a mutation. This stat hint only
        # avoids presentation work; every reopened review still reads through
        # the service and its posting guards remain authoritative.
        if profile_revision(self.workspace.profile_path) != revision:
            self.changed.emit()
            self.refresh()

    def _original(self):
        task = self._current()
        if task and not self.jobs.pending:
            exec_disposable(preview_saved_source(self.workspace.profile_path, task.source_sha256, parent=self))

    def _failed(self, _key, error):
        self.tasks = ()
        self.table.setRowCount(0)
        self.status.setText("Loan setup could not be loaded. Reopen it from Review. " + str(error))
        self._selection_changed()

    def reject(self):
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
