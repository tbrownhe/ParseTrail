"""Reusable, source-focused authoring of reviewed loan relationships.

This adapter owns forms, retained draft choices and confirmation. The profile
service owns admission, capacity, dates, financial effects and atomic posting.
"""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.loan_payments import CLEARING, INTEREST
from parsetrail.core.loan_resolution_types import (
    LoanAssociationSelection,
    LoanClearingSelection,
    LoanDirectSchoolSelection,
    LoanResolutionScope,
    LoanResolutionSelection,
)
from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.account_anchors import _typed_minor
from parsetrail.gui.evidence_preview import _money, preview_saved_source
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.preferences_request import update_preference
from parsetrail.gui.profile_jobs import ProfileJobs

COVERAGE_ADVISORY = (
    "Import statements for related bank or other accounts first. Missing statements can hide related transactions. "
    "No search result does not mean no bank movement."
)


def _label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
    widget.setWordWrap(True)
    return widget


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    return table


class _MoneyItem(QTableWidgetItem):
    def __init__(self, amount):
        super().__init__(_money(amount))
        self.setData(Qt.UserRole + 1, (amount is not None, amount if amount is not None else 0))
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        return self.data(Qt.UserRole + 1) < other.data(Qt.UserRole + 1)


class _StepStack(QStackedWidget):
    def sizeHint(self):
        # Prefer the actual compact form requirements. Default table/editor
        # preferred heights must not push the authoring tools below the fold.
        return self.minimumSizeHint()

    def heightForWidth(self, _width):
        return self.minimumSizeHint().height()


class _SelectionDialog(QDialog):
    """Disposable authoring form; no store connection or financial authority."""

    def __init__(self, parent, title, *, loans=(), categories=(), school=False, association=False, correction=False):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle(title)
        self.resize(650, 360)
        layout = QVBoxLayout(self)
        self.context = _label()
        layout.addWidget(self.context)
        self.form = QFormLayout()
        self.loan = QComboBox()
        self.loan.setMinimumContentsLength(30)
        self.loan.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.loan.setAccessibleName("Loan activity for this explanation")
        for row_id, caption in loans:
            self.loan.addItem(caption, row_id)
            self.loan.setItemData(self.loan.count() - 1, caption, Qt.ToolTipRole)
        self.form.addRow("Loan activity", self.loan)
        self.category = QComboBox()
        self.category.addItem("Choose an expense category…", None)
        for item in categories:
            if item.kind == "expense":
                self.category.addItem(item.name, item.id)
        self.form.addRow("Expense category *", self.category)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("Exact amount, for example 250.00")
        self.amount.setAccessibleName("Explicit allocation amount in USD")
        self.form.addRow("Allocation amount *", self.amount)
        self.reference = QLineEdit()
        self.reference.setMaxLength(500)
        self.reference.setPlaceholderText("Inspected school statement or other supporting evidence")
        self.form.addRow("Supporting reference *", self.reference)
        self.note = QLineEdit()
        self.note.setMaxLength(500)
        self.note.setPlaceholderText("Explain the evidence or authored school use")
        self.form.addRow("Reason / note *", self.note)
        self.day = _label()
        self.form.addRow("Accounting date", self.day)
        self.form.setRowVisible(self.category, school)
        self.form.setRowVisible(self.reference, school)
        self.form.setRowVisible(self.day, school)
        self.form.setRowVisible(self.amount, not association)
        self.form.setRowVisible(self.note, school or association)
        self.correct = QCheckBox("Include correction of the complete saved financial interpretation")
        self.correct.setVisible(correction)
        self.form.addRow(self.correct)
        layout.addLayout(self.form)
        self.error = _label()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._school, self._association = school, association
        self._correction = correction
        self.amount_minor = None

    def _accept(self):
        try:
            if self.loan.currentData() is None:
                raise ValueError("Choose the related loan activity.")
            if not self._association:
                self.amount_minor = _typed_minor(self.amount.text())
                if self.amount_minor <= 0:
                    raise ValueError("Enter a positive exact allocation amount.")
            if (self._association or self._school) and not self.note.text().strip():
                raise ValueError("Enter a reason or review note.")
            if self._school and (self.category.currentData() is None or not self.reference.text().strip()):
                raise ValueError("Choose the expense category and enter an inspected supporting reference.")
            if self._correction and not self.correct.isChecked():
                raise ValueError(
                    "Explicitly include the complete current interpretation's correction, or cancel this allocation."
                )
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()


class _LoanPicker(QDialog):
    def __init__(self, parent, rows):
        super().__init__(parent)
        self.rows = {row.row_id: row for row in rows}
        self.setWindowTitle("Add related loan activity")
        self.resize(700, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Explicitly choose another admitted lender entry. Each valid lender event retains its own source date and components."
            )
        )
        self.list = QListWidget()
        self.list.setTextElideMode(Qt.ElideRight)
        for row in rows:
            caption = f"{row.account_name} · {row.activity_date} · {row.description} · {_money(row.amount_minor)}"
            item = QListWidgetItem(caption)
            item.setData(Qt.UserRole, row.row_id)
            item.setToolTip(caption + ("\n" + row.blocker if row.blocker else ""))
            self.list.addItem(item)
        layout.addWidget(self.list, 1)
        self.details = _label("Select a lender entry; no new source is selected automatically.")
        layout.addWidget(self.details)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setEnabled(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.currentRowChanged.connect(self._selected)

        def original(index):
            row = rows[index.row()] if 0 <= index.row() < len(rows) else None
            return OriginalRowRequest(row.row_id, row.source_sha256, row.description) if row else None

        install_original_navigation(self.list, self, original, profile=parent.workspace.profile_path)

    @property
    def selected_row_id(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _selected(self, _index):
        row = self.rows.get(self.selected_row_id)
        self.ok.setEnabled(row is not None and not row.blocker)
        self.details.setText(
            row.blocker
            if row and row.blocker
            else "This explicit entry will be included for the service's complete preflight; no amount is allocated automatically."
        )


class _ConfirmChanges(QDialog):
    def __init__(self, parent, text, *, title="Confirm loan activity changes"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 540)
        layout = QVBoxLayout(self)
        layout.addWidget(_label("Review the complete compatible set. Saving applies these changes atomically."))
        details = QPlainTextEdit(text)
        details.setReadOnly(True)
        details.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        details.setAccessibleName("Exact loan resolution effects and evidence scope")
        layout.addWidget(details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        save = buttons.addButton("Save these reviewed changes", QDialogButtonBox.AcceptRole)
        save.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        layout.addWidget(buttons)


class _EvidenceComparison(QDialog):
    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle("Compare saved and current evidence")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Earlier candidate lists and ownership snapshots were not retained. Compare saved scope, coverage and the decision with current facts; this is not an exact candidate-level change list."
            )
        )
        details = QPlainTextEdit(text)
        details.setReadOnly(True)
        details.setAccessibleName("Saved scope, coverage and decision compared with current available facts")
        layout.addWidget(details, 1)
        self.reason = QLineEdit()
        self.reason.setMaxLength(500)
        self.reason.setPlaceholderText("Why keep this explanation after inspecting current evidence?")
        layout.addWidget(self.reason)
        self.error = _label()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        keep = buttons.addButton("Check Keep explanation changes", QDialogButtonBox.AcceptRole)
        keep.clicked.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept(self):
        if not self.reason.text().strip():
            self.error.setText("Enter a reason for retaining the explanation after this comparison.")
            return
        self.accept()


class LoanActivityResolution(QWidget):
    changed = Signal()
    back_requested = Signal()
    import_requested = Signal()
    next_requested = Signal()
    busy_changed = Signal(bool)
    preferences_changed = Signal()

    def __init__(self, workspace, focus_row_id, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace, self.focus_row_id = workspace, focus_row_id
        self.setWindowTitle("Resolve loan activity")
        self.snapshot = self.preview = None
        self.scope = None
        self.page = 0
        self._rendering = False
        self._draft_revision = 0
        self._preview_revision = None
        self._loan_ids = [focus_row_id]
        self._associations, self._allocations, self._school = {}, {}, []
        self._corrections = set()
        self._editing_review = None
        self._saved_review = None
        self._pending_preview = None
        self._unconfirmed = False
        self._receipt_missing = False
        self.outcome_may_have_changed = False
        self._outcome_notice = ""
        self._candidates, self._loans = {}, {}
        self._search_after_read = False
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        top = QHBoxLayout()
        self.back = QPushButton("Back to loan activity")
        self.back.clicked.connect(self._back)
        top.addWidget(self.back)
        top.addStretch()
        self.history_button = QPushButton("Saved history…")
        self.history_button.clicked.connect(self._history)
        top.addWidget(self.history_button)
        self.withdraw = QPushButton("Withdraw explanation…")
        self.withdraw.clicked.connect(self._withdraw)
        top.addWidget(self.withdraw)
        self.reload = QPushButton("Refresh evidence")
        self.reload.setToolTip("Refresh current evidence and saved history. Keep unsaved draft choices.")
        self.reload.clicked.connect(self.refresh_preserving_draft)
        top.addWidget(self.reload)
        layout.addLayout(top)
        selected = QHBoxLayout()
        self.context = _label("Loading selected loan activity…")
        self.context.setStyleSheet("font-weight: 600")
        selected.addWidget(self.context, 1)
        self.source_button = QPushButton("View source…")
        self.source_button.clicked.connect(self._open_source)
        selected.addWidget(self.source_button)
        layout.addLayout(selected)
        amounts = QHBoxLayout()
        self.saved_state = _label()
        amounts.addWidget(self.saved_state, 1)
        self.amount_details = QPushButton("Amounts & remainders…")
        self.amount_details.clicked.connect(self._amount_details)
        amounts.addWidget(self.amount_details)
        layout.addLayout(amounts)
        notice = QHBoxLayout()
        self.reconsideration = _label("New evidence may affect this explanation. The saved decision is retained.")
        notice.addWidget(self.reconsideration, 1)
        self.keep = QPushButton("Keep explanation…")
        self.keep.clicked.connect(self._keep)
        notice.addWidget(self.keep)
        self.change = QPushButton("Change explanation…")
        self.change.clicked.connect(self._change)
        notice.addWidget(self.change)
        self.reconsideration.hide()
        self.keep.hide()
        self.change.hide()
        layout.addLayout(notice)
        self.steps = QTabBar()
        install_review_tabs(self.steps)
        for label in ("1  Check coverage", "2  Evidence & allocations", "3  Review changes"):
            self.steps.addTab(label)
        self.steps.currentChanged.connect(self._step_changed)
        layout.addWidget(self.steps)
        self.pages = _StepStack()
        self.page_scroll = QScrollArea()
        self.page_scroll.setFrameShape(QFrame.NoFrame)
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.page_scroll.setWidget(self.pages)
        layout.addWidget(self.page_scroll, 1)
        self._build_coverage()
        self._build_evidence()
        self._build_review()
        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setAccessibleName("Checking current loan evidence and saved state")
        self.loading.hide()
        layout.addWidget(self.loading)
        self.status = _label()
        layout.addWidget(self.status)
        self.refresh_preserving_draft()

    def _build_coverage(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(_label(COVERAGE_ADVISORY))
        dates = QHBoxLayout()
        dates.addWidget(_label("Search window"))
        self.start = QDateEdit()
        self.end = QDateEdit()
        for widget, caption in ((self.start, "First search date"), (self.end, "Last search date")):
            widget.setCalendarPopup(True)
            widget.setDisplayFormat("yyyy-MM-dd")
            widget.setAccessibleName(caption)
            widget.dateChanged.connect(self._scope_changed)
        dates.addWidget(self.start)
        dates.addWidget(_label("through"))
        dates.addWidget(self.end)
        dates.addStretch()
        self.account_scope = QPushButton("All eligible bank/cash accounts…")
        self.account_scope.clicked.connect(self._choose_accounts)
        dates.addWidget(self.account_scope)
        layout.addLayout(dates)
        self.scope_summary = _label()
        layout.addWidget(self.scope_summary)
        self.coverage = QPlainTextEdit()
        self.coverage.setReadOnly(True)
        self.coverage.setAccessibleName("Imported statement intervals, calendar gaps and unknown bounds")
        layout.addWidget(self.coverage, 1)
        self.coverage_limits = _label(
            "Calendar coverage, row capture, balance checks and reconciliation are separate. Other external accounts may be unknown."
        )
        layout.addWidget(self.coverage_limits)
        actions = QHBoxLayout()
        self.import_button = QPushButton("Import statements…")
        self.import_button.clicked.connect(self._import)
        actions.addWidget(self.import_button)
        self.coverage_details = QPushButton("View coverage details…")
        self.coverage_details.clicked.connect(self._coverage_details)
        actions.addWidget(self.coverage_details)
        actions.addStretch()
        self.search_available = QPushButton("Search available data")
        self.search_available.clicked.connect(self._search_available)
        actions.addWidget(self.search_available)
        layout.addLayout(actions)
        self.pages.addWidget(panel)

    @property
    def review_pending(self):
        return self.jobs.pending

    @property
    def has_unsaved_draft(self):
        return bool(
            self._associations
            or self._allocations
            or self._school
            or len(self._loan_ids) > 1
            or self.reason.text().strip()
            or self._editing_review
            or self._pending_preview is not None
            or self._unconfirmed
        )

    def request_cancel(self):
        return self.jobs.close()

    def pause_reads(self):
        if self.jobs.writing:
            return False
        self.jobs.cancel_reads()
        self.preview = None
        return True

    def _back(self):
        if self.pause_reads():
            self.back_requested.emit()

    def _import(self):
        if self.pause_reads():
            self.status.setText(
                "Import related statements, then return here. Draft amounts and explicit source choices are retained; preflight will be refreshed."
            )
            self.import_requested.emit()

    def _open_source(self):
        if self.snapshot is not None:
            try:
                exec_disposable(
                    preview_saved_source(self.workspace.profile_path, self.snapshot.focus.source_sha256, parent=self)
                )
            except (ProfileFormatError, sqlite3.Error, OSError):
                self.preview = None
                self.status.setText(
                    "Source evidence could not be opened. Draft choices remain; inspect available evidence and refresh preflight before saving."
                )
                self._actions()

    def _current_scope(self):
        if self.scope is None:
            return None
        return LoanResolutionScope(
            self.scope.account_ids, self.start.date().toPython(), self.end.date().toPython(), self.scope.all_accounts
        )

    def refresh_preserving_draft(self):
        if self.jobs.writing:
            return
        if self._unconfirmed:
            self._check_outcome()
            return
        self.preview = None
        self.scope = self._current_scope()
        self.jobs.submit(
            "snapshot",
            StoreCommand(
                "loan_resolution_snapshot",
                (self.workspace.preferences(),),
                {
                    "focus_row_id": self.focus_row_id,
                    "scope": self.scope,
                    "search": self.search.text().strip(),
                    "page": self.page,
                    "page_size": 50,
                },
            ),
        )
        self.status.setText("Checking scoped source facts, statement coverage and saved interpretations…")

    def _scope_changed(self, *_args):
        if self._rendering:
            return
        self.jobs.cancel_reads()
        self.scope = self._current_scope()
        self.page = 0
        self._draft_changed()
        self.coverage.setPlainText(
            "The search scope changed. Search available data to refresh current coverage; prior intervals do not describe this new scope."
        )

    def _choose_accounts(self):
        if self.snapshot is None or self._unconfirmed:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Accounts included in the evidence search")
        dialog.resize(620, 440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            _label("Choose the exact account scope. Missing or unknown external accounts remain an evidence limit.")
        )
        all_accounts = QCheckBox("All eligible bound bank/cash accounts, including historical accounts")
        all_accounts.setChecked(self.scope.all_accounts)
        layout.addWidget(all_accounts)
        choices = QListWidget()
        for account in self.snapshot.accounts:
            item = QListWidgetItem(account.name)
            item.setData(Qt.UserRole, account.id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if account.id in self.scope.account_ids else Qt.Unchecked)
            choices.addItem(item)
        layout.addWidget(choices, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            selected = tuple(
                sorted(
                    choices.item(i).data(Qt.UserRole)
                    for i in range(choices.count())
                    if choices.item(i).checkState() == Qt.Checked
                )
            )
            self.scope = LoanResolutionScope(
                selected, self.start.date().toPython(), self.end.date().toPython(), all_accounts.isChecked()
            )
            self._scope_changed()
        finally:
            dialog.deleteLater()

    def _search_available(self):
        self.page = 0
        self._search_after_read = True
        self.refresh_preserving_draft()

    def _search_current(self):
        self.page = 0
        self.refresh_preserving_draft()

    def _cancel_search(self):
        if self.jobs.writing:
            return
        self.jobs.cancel_reads()
        self.results_summary.setText(
            "Search canceled or incomplete. The previous page is retained; it cannot establish that no related bank activity exists."
        )
        self.status.setText(
            "Read cancellation requested. Explicit draft rows and amounts remain. Wait for worker cleanup before another search."
        )
        self._busy(self.jobs.pending)

    def _previous_page(self):
        if self.page > 0:
            self.page -= 1
            self.refresh_preserving_draft()

    def _next_page(self):
        if self.snapshot and (self.page + 1) * 50 < self.snapshot.total_count:
            self.page += 1
            self.refresh_preserving_draft()

    def _step_changed(self, index):
        self.pages.setCurrentIndex(index)
        self._actions()

    def _candidate(self):
        index = self.candidates.currentRow()
        item = self.candidates.item(index, 0) if index >= 0 else None
        return (
            self._candidates.get(item.data(Qt.UserRole))
            if item and self.candidates.selectionModel().selectedRows()
            else None
        )

    def _candidate_original(self, index):
        item = self.candidates.item(index.row(), 0)
        row = self._candidates.get(item.data(Qt.UserRole)) if item else None
        return OriginalRowRequest(row.row_id, row.source_sha256, row.description) if row else None

    def _candidate_selected(self):
        row = self._candidate()
        self.candidate_details.setPlainText(
            f"Source date {row.source_date or 'unknown'} ({row.date_provenance}); saved accounting date {row.accounting_date or 'not saved'}. "
            f"Full amount {_money(row.amount_minor)} · remaining {_money(row.remaining_minor)}.\n{row.action_blocker or 'Current ownership and any required correction are rechecked before confirmation.'}"
            if row
            else "Select a row to inspect source/accounting dates and the current financial owner. New results never select evidence."
        )
        self._actions()

    def _selected_details(self):
        row = self._candidate()
        if row is not None:
            self._show_text("Selected bank activity and current ownership", self._candidate_tooltip(row))

    def _loan_caption(self, row):
        return f"{row.account_name} · {row.activity_date or 'date unknown'} · {row.description} · {_money(row.amount_minor)}"

    def _loan_options(self, *, school=False):
        return tuple(
            (row_id, self._loan_caption(self._loans[row_id]))
            for row_id in self._loan_ids
            if row_id in self._loans and (not school or self._loans[row_id].kind == "disbursement")
        )

    def _add_association(self):
        row = self._candidate()
        if row is None:
            return
        dialog = _SelectionDialog(
            self, "Save related evidence without posting", loans=self._loan_options(), association=True
        )
        dialog.context.setText(
            f"Related evidence: {row.account_name} · {row.source_date} · {row.description} · {_money(row.amount_minor)}. This association neither posts money nor reserves clearing capacity."
        )
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            choice = LoanAssociationSelection(dialog.loan.currentData(), row.row_id, dialog.note.text().strip())
            self._associations[(choice.loan_row_id, choice.related_row_id)] = choice
            self._draft_changed()
        finally:
            dialog.deleteLater()

    def _add_allocation(self):
        row = self._candidate()
        if row is None:
            return
        if row.action_blocker:
            QMessageBox.information(self, "Allocation needs another workflow", row.action_blocker)
            return
        correction_keys = row.correction_entry_keys
        dialog = _SelectionDialog(
            self, "Allocate an explicit amount", loans=self._loan_options(), correction=bool(correction_keys)
        )

        def selected(*_args):
            loan = self._loans.get(dialog.loan.currentData())
            dialog.context.setText(self._allocation_context(loan, row))

        dialog.loan.currentIndexChanged.connect(selected)
        selected()
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            choice = LoanClearingSelection(dialog.loan.currentData(), row.row_id, dialog.amount_minor)
            self._allocations[(choice.loan_row_id, choice.bank_row_id)] = choice
            self._corrections.update(correction_keys)
            self._draft_changed()
        finally:
            dialog.loan.currentIndexChanged.disconnect(selected)
            dialog.deleteLater()

    def _allocation_context(self, loan, bank):
        lender = (
            f"{self._loan_caption(loan)}\nAlready allocated {_money(loan.allocated_minor)} · remaining {_money(loan.remaining_minor)}."
            if loan
            else "Choose the lender entry."
        )
        return (
            lender
            + f"\n{bank.account_name} · {bank.description} · full source {_money(bank.amount_minor)}\nAlready allocated {_money(bank.allocated_minor)} · remaining {_money(bank.remaining_minor)}. Current choice: {bank.saved_choice}. Any unallocated difference stays unexplained; current owners/corrections are checked in preflight."
        )

    def _add_school(self):
        options = self._loan_options(school=True)
        if not options or self.snapshot is None:
            return
        dialog = _SelectionDialog(
            self,
            "Author a direct-school expense allocation",
            loans=options,
            categories=self.snapshot.categories,
            school=True,
        )

        def selected(*_args):
            row = self._loans[dialog.loan.currentData()]
            dialog.day.setText(f"{row.activity_date} (assumed from observed activity; permission required)")
            dialog.context.setText(
                f"{self._loan_caption(row)}. This is your reviewed school-use judgment, supported by your reference. No fee or school use is inferred from a bank difference."
            )

        dialog.loan.currentIndexChanged.connect(selected)
        selected()
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            loan = self._loans[dialog.loan.currentData()]
            self._school.append(
                LoanDirectSchoolSelection(
                    loan.row_id,
                    dialog.category.currentData(),
                    dialog.amount_minor,
                    dialog.reference.text().strip(),
                    dialog.note.text().strip(),
                    loan.activity_date,
                )
            )
            self._draft_changed()
        finally:
            dialog.loan.currentIndexChanged.disconnect(selected)
            dialog.deleteLater()

    def _add_loan(self):
        if self.snapshot is None:
            return
        choices = tuple(row for row in self.snapshot.loan_choices if row.row_id not in self._loan_ids)
        if not choices:
            QMessageBox.information(
                self,
                "Related loan activity",
                "No additional admitted loan activity is available in this scope. Import related lender evidence when available.",
            )
            return
        dialog = _LoanPicker(self, choices)
        try:
            if dialog.exec() == QDialog.Accepted and dialog.selected_row_id is not None:
                row = dialog.rows[dialog.selected_row_id]
                if not row.blocker:
                    self._loan_ids.append(row.row_id)
                    self._loans[row.row_id] = row
                    self._draft_changed()
        finally:
            dialog.deleteLater()

    def _selection(self):
        return LoanResolutionSelection(
            tuple(self._loan_ids),
            tuple(self._associations.values()),
            tuple(self._allocations.values()),
            tuple(self._school),
            tuple(sorted(self._corrections)),
            self._editing_review.review_id if self._editing_review else None,
            self._editing_review.version if self._editing_review else None,
        )

    def _draft_changed(self, *_args):
        if self._rendering:
            return
        self.jobs.cancel_reads()
        self._draft_revision += 1
        self.preview = None
        self.effects.setPlainText(
            "Draft changed. Check the complete current → proposed set before confirming. Nothing is saved by editing these choices."
        )
        self._render_draft()
        self._actions()

    def _render_draft(self):
        previous = self.draft_table.item(self.draft_table.currentRow(), 0)
        selected_key = (
            previous.data(Qt.UserRole)
            if previous is not None and self.draft_table.selectionModel().selectedRows()
            else None
        )
        self.draft_table.blockSignals(True)
        rows = []
        for row_id in self._loan_ids[1:]:
            rows.append((("loan", row_id), "Additional lender entry", row_id, "Explicitly included related loan", None))
        for key, choice in self._associations.items():
            row = self._candidates.get(choice.related_row_id)
            rows.append(
                (
                    ("association", key),
                    "Related evidence",
                    choice.loan_row_id,
                    row.description if row else choice.related_row_id,
                    None,
                )
            )
        for key, choice in self._allocations.items():
            row = self._candidates.get(choice.bank_row_id)
            rows.append(
                (
                    ("allocation", key),
                    "Bank allocation",
                    choice.loan_row_id,
                    row.description if row else choice.bank_row_id,
                    choice.amount_minor,
                )
            )
        categories = {item.id: item.name for item in self.snapshot.categories} if self.snapshot else {}
        for index, choice in enumerate(self._school):
            rows.append(
                (
                    ("school", index),
                    "Authored school use",
                    choice.loan_row_id,
                    categories.get(choice.category_id, choice.category_id),
                    choice.amount_minor,
                )
            )
        self.draft_table.setRowCount(len(rows))
        for index, (key, kind, loan, target, amount) in enumerate(rows):
            name = self._loan_caption(self._loans[loan]) if loan in self._loans else loan
            for column, value in enumerate(
                (kind, name, target, _money(amount) if amount is not None else "No financial entry")
            ):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, key)
                item.setToolTip(value)
                self.draft_table.setItem(index, column, item)
        self.draft_summary.setText(
            f"Draft: {len(self._loan_ids)} loans · {len(self._associations)} evidence associations · {len(self._allocations)} bank allocations · {len(self._school)} school uses. Check remainders in Review changes."
        )

        self.draft_table.clearSelection()
        self.draft_table.setCurrentCell(-1, -1)
        for index, row in enumerate(rows):
            if row[0] == selected_key:
                self.draft_table.selectRow(index)
                break
        self.draft_table.blockSignals(False)
        self._draft_geometry()
        if not rows:
            self.draft_summary.setText(
                "No draft choices. Select related evidence, allocate an amount or leave the remainder unexplained."
            )

    def _draft_geometry(self):
        count = self.draft_table.rowCount()
        self.draft_table.setVisible(count > 0)
        if count:
            visible = min(count, 1 if self.window().height() < 760 else 2)
            height = (
                self.draft_table.horizontalHeader().height()
                + visible * self.draft_table.verticalHeader().defaultSectionSize()
                + 4
            )
            if self.draft_table.height() != height:
                self.draft_table.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "draft_table"):
            self._draft_geometry()

    def _remove_draft(self):
        item = self.draft_table.item(self.draft_table.currentRow(), 0)
        if item is None:
            return
        kind, key = item.data(Qt.UserRole)
        if kind == "association":
            self._associations.pop(key, None)
        elif kind == "allocation":
            self._allocations.pop(key, None)
        elif kind == "school":
            del self._school[key]
        else:
            self._loan_ids.remove(key)
            self._associations = {pair: item for pair, item in self._associations.items() if item.loan_row_id != key}
            self._allocations = {pair: item for pair, item in self._allocations.items() if item.loan_row_id != key}
            self._school = [item for item in self._school if item.loan_row_id != key]
        self._corrections = {
            entry
            for choice in self._allocations.values()
            for entry in self._candidates[choice.bank_row_id].correction_entry_keys
        }
        self._draft_changed()

    def _edit_draft(self):
        item = self.draft_table.item(self.draft_table.currentRow(), 0)
        if item is None:
            return
        kind, key = item.data(Qt.UserRole)
        if kind == "loan":
            return
        choice = (
            self._school[key]
            if kind == "school"
            else self._associations[key]
            if kind == "association"
            else self._allocations[key]
        )
        bank = (
            self._candidates.get(choice.related_row_id if kind == "association" else choice.bank_row_id)
            if kind != "school"
            else None
        )
        required = bank.correction_entry_keys if bank and kind == "allocation" else ()
        dialog = _SelectionDialog(
            self,
            "Edit this explicit draft choice",
            loans=self._loan_options(school=kind == "school"),
            categories=self.snapshot.categories,
            school=kind == "school",
            association=kind == "association",
            correction=bool(required),
        )
        dialog.loan.setCurrentIndex(dialog.loan.findData(choice.loan_row_id))
        dialog.context.setText(
            self._loan_caption(self._loans[choice.loan_row_id])
            + (
                f"\n{bank.account_name} · {bank.description} · full source {_money(bank.amount_minor)} · remaining {_money(bank.remaining_minor)}"
                if bank
                else "\nAuthored school use remains separate from imported source facts."
            )
        )
        if kind != "association":
            dialog.amount.setText(f"{choice.amount_minor // 100}.{choice.amount_minor % 100:02d}")
        if kind == "school":
            dialog.category.setCurrentIndex(dialog.category.findData(choice.category_id))
            dialog.reference.setText(choice.reference)
            dialog.note.setText(choice.note)
            dialog.day.setText(f"{choice.accounting_date} (assumed from observed lender activity)")
        elif kind == "association":
            dialog.note.setText(choice.reason)
        dialog.correct.setChecked(bool(required) and set(required) <= self._corrections)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            loan = dialog.loan.currentData()
            if kind == "association":
                new_key = (loan, choice.related_row_id)
                if new_key != key and new_key in self._associations:
                    self.status.setText(
                        "That association already has a draft choice. Edit that choice instead; nothing was overwritten."
                    )
                    return
                self._associations.pop(key)
                self._associations[new_key] = LoanAssociationSelection(
                    loan, choice.related_row_id, dialog.note.text().strip()
                )
            elif kind == "allocation":
                new_key = (loan, choice.bank_row_id)
                if new_key != key and new_key in self._allocations:
                    self.status.setText(
                        "That lender/bank pair already has a draft amount. Edit that choice instead; no amount was overwritten."
                    )
                    return
                self._allocations.pop(key)
                self._allocations[new_key] = LoanClearingSelection(loan, choice.bank_row_id, dialog.amount_minor)
                self._corrections.update(required)
            else:
                self._school[key] = LoanDirectSchoolSelection(
                    loan,
                    dialog.category.currentData(),
                    dialog.amount_minor,
                    dialog.reference.text().strip(),
                    dialog.note.text().strip(),
                    self._loans[loan].activity_date,
                )
            self._draft_changed()
        finally:
            dialog.deleteLater()

    def _toggle_dates(self, enabled):
        if self._rendering:
            return
        try:
            if not update_preference(self.workspace, "allow_assumed_posting_dates", enabled, self):
                raise ValueError("Reload settings before financial confirmation.")
        except (OSError, ValueError):
            self.assumed_dates.blockSignals(True)
            self.assumed_dates.setChecked(not enabled)
            self.assumed_dates.blockSignals(False)
            self.preview = None
            self.status.setText(
                "The date preference could not be confirmed. Reload settings before posting; draft amounts are retained."
            )
            self._actions()
            return
        self._draft_changed()
        self.refresh_preserving_draft()
        self.preferences_changed.emit()

    def _names(self):
        return {item.id: item.name for item in self.snapshot.accounts} if self.snapshot else {}

    def _scope_text(self, scope):
        names = self._names()
        accounts = ", ".join(names.get(key, key) for key in scope.account_ids) or "No accounts selected"
        return f"Search scope: {accounts}\n{scope.start} through {scope.end}, inclusive. " + (
            "All eligible bound accounts at the coverage check."
            if scope.all_accounts
            else "Explicitly selected accounts."
        )

    def _row_caption(self, row_id):
        loan = self._loans.get(row_id)
        bank = self._candidates.get(row_id)
        if loan:
            return f"Loan {loan.account_name} · {loan.activity_date or 'date unknown'} · {loan.description}"
        if bank:
            return f"Bank {bank.account_name} · {bank.source_date or 'date unknown'} · {bank.description}"
        return "Earlier source caption not loaded; inspect its retained reference"

    def _residual_lines(self, residuals):
        return [
            f"{self._row_caption(item.row_id)}\nGross {_money(item.gross_minor)} · attributed {_money(item.allocated_minor)} · unexplained remainder {_money(item.remaining_minor)} · {item.status.replace('_', ' ')}"
            for item in residuals
        ]

    def _saved_header(self, residuals, status, *, historical=False):
        selected = next((item for item in residuals if item.row_id == self.focus_row_id), None)
        banks = [item for item in residuals if item.row_id not in self._loans]
        lines = []
        if selected is not None:
            lines.append(
                f"{'Historical receipt' if historical else 'Saved decision'} ({status.replace('_', ' ')}): loan attributed {_money(selected.allocated_minor)} of {_money(selected.gross_minor)}; unexplained {_money(selected.remaining_minor)}"
            )
        if banks:
            bank = banks[0]
            lines.append(
                f"Bank movement: attributed {_money(bank.allocated_minor)} of {_money(bank.gross_minor)}; unexplained {_money(bank.remaining_minor)}"
                if len(banks) == 1
                else f"Bank movements ({len(banks)}): total unexplained {_money(sum(item.remaining_minor for item in banks))}; per-movement amounts in Amounts & remainders"
            )
        self.saved_state.setText(
            "\n".join(lines) or f"Saved decision ({status.replace('_', ' ')}) · evidence limits remain."
        )
        self.saved_state.setToolTip(
            "\n\n".join(self._residual_lines(residuals))
            + "\nEvidence coverage and the full obligation remain qualified."
        )

    def _decision_lines(self, review):
        categories = {item.id: item.name for item in self.snapshot.categories}
        lines = [f"Reason: {review.reason}"]
        for item in review.selection.associations:
            lines.append(
                f"Evidence-only association: {self._row_caption(item.loan_row_id)} ↔ {self._row_caption(item.related_row_id)}. Reason: {item.reason}. No posting or reservation."
            )
        for item in review.selection.allocations:
            lines.append(
                f"Allocation {_money(item.amount_minor)}: {self._row_caption(item.loan_row_id)} ↔ {self._row_caption(item.bank_row_id)}"
            )
        for item in review.selection.direct_school:
            lines.append(
                f"Authored school use {_money(item.amount_minor)} to {categories.get(item.category_id, item.category_id)} on {item.accounting_date} (assumed). Reference: {item.reference}. Note: {item.note}"
            )
        return lines

    def _amount_details(self):
        if self.snapshot is None:
            return
        lines = ["CURRENT SAVED AMOUNTS / RELATIONSHIP CAPACITY", self._scope_text(self.snapshot.scope)]
        for item in self.snapshot.current_residuals:
            loan = self._loans.get(item.row_id)
            bank = self._candidates.get(item.row_id)
            caption = (
                self._loan_caption(loan)
                if loan
                else f"{bank.account_name} · {bank.source_date} · {bank.description}"
                if bank
                else item.row_id
            )
            lines.append(
                f"{caption}\nSource / endpoint amount {_money(item.gross_minor)} · attributed {_money(item.allocated_minor)} · unexplained remainder {_money(item.remaining_minor)} · {item.status.replace('_', ' ')}"
            )
        lines.append(
            "A fully allocated lender activity can belong to a bank movement with an unexplained remainder. Component attribution at individual bank-row level is unavailable. These amounts do not establish complete source capture or a full obligation."
        )
        self._show_text("Amounts and unexplained remainders", "\n\n".join(lines))

    def _coverage_text(self, coverage, scope):
        names = self._names()
        lines = [self._scope_text(scope), COVERAGE_ADVISORY, ""]
        labels = {
            "statement_period": "Imported statement period",
            "period_unknown": "Statement-period coverage unknown",
            "gap": "Calendar gap",
            "no_statement": "No imported statement for this window",
        }
        for item in coverage:
            dates = f"{item.start or 'unknown'} ({item.start_provenance}) through {item.end or 'unknown'} ({item.end_provenance})"
            lines.append(
                f"{names.get(item.account_id, item.account_id)} · {labels.get(item.state, item.state)}\n{dates}. {item.note}"
            )
        if not coverage:
            lines.append(
                "No statement intervals established for the selected account scope. External-account coverage may be unknown."
            )
        lines.append(
            "Calendar periods, row capture, balance checks and reconciliation are separate dimensions. Intervening transactions or overlapping documents do not certify complete capture."
        )
        return "\n\n".join(lines)

    def _coverage_details(self):
        if self.snapshot:
            self._show_text(
                "Current statement coverage details", self._coverage_text(self.snapshot.coverage, self.snapshot.scope)
            )

    def _show_text(self, title, text):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(760, 540)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(text)
        details.setReadOnly(True)
        details.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        exec_disposable(dialog)

    def _history(self):
        if self.snapshot is None:
            return
        sections = []
        for review in self.snapshot.history:
            references = tuple(
                dict.fromkeys(
                    (
                        *review.selection.loan_row_ids,
                        *(item.related_row_id for item in review.selection.associations),
                        *(item.bank_row_id for item in review.selection.allocations),
                    )
                )
            )
            lines = [
                f"{review.status.replace('_', ' ').title()} · {review.action} · saved {review.created_at}",
                f"Review reason: {review.reason}",
                self._coverage_text(review.coverage, review.scope),
            ]
            lines.extend(self._decision_lines(review))
            lines.append(
                f"Technical review: {review.review_id}\nRequest: {review.request_id}\nSource references: {', '.join(references)}\nEvidence basis: {review.evidence_sha256}\nAcknowledged basis: {review.acknowledged_evidence_sha256}"
            )
            sections.append("\n\n".join(lines))
        self._show_text(
            "Saved loan explanation history",
            "\n\n────────────────\n\n".join(sections) or "No explanation has been saved for this source row.",
        )

    def _change(self):
        review = self._saved_review
        if review is None or self._unconfirmed:
            return
        self._editing_review = review
        self._loan_ids = list(review.selection.loan_row_ids)
        self._associations = {(item.loan_row_id, item.related_row_id): item for item in review.selection.associations}
        self._allocations = {(item.loan_row_id, item.bank_row_id): item for item in review.selection.allocations}
        self._school = list(review.selection.direct_school)
        self._corrections.clear()
        self.reason.clear()
        self._draft_changed()
        self.steps.setCurrentIndex(1)
        self.status.setText(
            "Editing a new version. The saved explanation remains active until the complete replacement is explicitly confirmed."
        )

    def _keep(self):
        review = self._saved_review
        if review is None or self.snapshot is None or self._unconfirmed:
            return
        self._comparison_version = (review.review_id, review.version)
        self.jobs.submit(
            "comparison",
            StoreCommand(
                "loan_resolution_snapshot",
                (self.workspace.preferences(),),
                {
                    "focus_row_id": self.focus_row_id,
                    "scope": review.scope,
                    "search": "",
                    "page": 0,
                    "page_size": 50,
                },
            ),
        )
        self.status.setText("Comparing current available evidence in the exact saved account/date scope…")

    def _compare_evidence(self, current):
        review = self._saved_review
        if (
            review is None
            or current.current_review is None
            or (current.current_review.review_id, current.current_review.version) != self._comparison_version
        ):
            self.status.setText("The saved explanation changed. Reload current history before acknowledging evidence.")
            return
        self._candidates.update({item.row_id: item for item in current.selected_candidates})
        text = (
            "SAVED DECISION AND SCOPE\n\n"
            + "\n\n".join(self._decision_lines(review))
            + "\n\nSaved coverage as of "
            + review.created_at
            + "\n\n"
            + self._coverage_text(review.coverage, review.scope)
        )
        text += "\n\nCURRENT AVAILABLE EVIDENCE IN THE SAME SAVED SCOPE\n\n" + self._coverage_text(
            current.coverage, current.scope
        )
        text += (
            f"\n\n{current.total_count} bank activity rows are currently discoverable. Current selected-source ownership/amount facts:\n"
            + "\n\n".join(self._candidate_tooltip(item) for item in current.selected_candidates)
        )
        text += "\n\nComparison limit: the full earlier candidate list and earlier ownership-state snapshot were not retained. This compares the saved scope, coverage and authored decision with current admitted facts; it does not claim an exact earlier-vs-current candidate diff or prove that the saved decision is wrong. Closing or canceling does not acknowledge anything."
        dialog = _EvidenceComparison(self, text)
        try:
            if dialog.exec() == QDialog.Accepted:
                self._lifecycle_preview("keep", dialog.reason.text().strip(), basis=current.basis_sha256)
        finally:
            dialog.deleteLater()

    def _withdraw(self):
        if self._saved_review is None or self.snapshot is None or self._unconfirmed:
            return
        reason, accepted = QInputDialog.getText(
            self,
            "Withdraw this explanation",
            "Why withdraw its relationships and authored school use? Bank and lender postings remain; review the exact proposed effects next.",
        )
        if accepted and reason.strip():
            self._lifecycle_preview("withdraw", reason.strip())

    def _lifecycle_preview(self, action, reason, *, basis=None):
        review = self._saved_review
        self._preview_revision = self._draft_revision
        self.preview = None
        self.jobs.submit(
            "lifecycle_preview",
            StoreCommand(
                "preview_keep_loan_resolution" if action == "keep" else "preview_withdraw_loan_resolution",
                (review.review_id,),
                {
                    "expected_version": review.version,
                    "expected_basis_sha256": basis or self.snapshot.basis_sha256,
                    "preferences": self.workspace.preferences(),
                    "reason": reason,
                },
            ),
        )
        self.steps.setCurrentIndex(2)
        self.status.setText("Checking the complete saved explanation and proposed lifecycle change…")

    def _preflight(self):
        if self.snapshot is None or self._unconfirmed:
            return
        missing = (
            {entry for row_id in self._loan_ids for entry in self._loans[row_id].correction_entry_keys}
            - self._corrections
            if self._allocations or self._school
            else set()
        )
        if missing:
            captions = "\n".join(
                self._loan_caption(self._loans[row_id])
                for row_id in self._loan_ids
                if self._loans[row_id].correction_entry_keys
            )
            if (
                QMessageBox.question(
                    self,
                    "Include complete loan correction?",
                    "This proposed allocation requires correcting the complete saved lender interpretation. Include that correction in the proposed atomic set? The exact dated inverses and replacements will be shown before saving.\n\n"
                    + captions,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self._corrections.update(missing)
            self._draft_revision += 1
        self._preview_revision = self._draft_revision
        self.preview = None
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_loan_resolution",
                (self._selection(),),
                {
                    "scope": self.scope,
                    "preferences": self.workspace.preferences(),
                    "expected_basis_sha256": self.snapshot.basis_sha256,
                    "reason": self.reason.text().strip(),
                },
            ),
        )
        self.status.setText("Checking all current interpretations, required corrections, capacities and dated effects…")

    def _preview_text(self, preview):
        names = {
            **self._names(),
            **{item.account_id: item.account_name for item in self._loans.values() if item.account_id},
            **{item.id: item.name for item in self.snapshot.categories},
            CLEARING: "Transfer clearing — unexplained amounts remain unresolved",
            INTEREST: "Loan interest expense",
        }
        lines = [
            "CURRENT → PROPOSED",
            "Amounts after this complete set (gross / attributed / unexplained):",
        ]
        lines.extend(self._residual_lines(preview.residuals))
        lines.extend(
            (
                "Evidence limits: a zero remainder explains an amount, not source capture, an opening balance, the full obligation or historical reconciliation. Per-bank principal/interest attribution is not established.",
                "Interpreted changes (service-validated):",
            )
        )
        for effect in preview.effects:
            lines.append(
                f"• {effect.label}"
                + (f" · {_money(effect.amount_minor)}" if effect.amount_minor else "")
                + (f" · accounting date {effect.accounting_date}" if effect.accounting_date else "")
            )
        if preview.entries:
            lines.append("\nExact new / inverse journal effects:")
            for entry in preview.entries:
                lines.append(f"{entry.posting_date} · {entry.description}")
                lines.extend(
                    f"  {names.get(posting.account_id, posting.account_id)}: {_money(posting.amount_minor)}"
                    for posting in entry.postings
                )
        else:
            lines.append(
                "No new journal entries in this reviewed set. Evidence-only associations do not reserve or move money."
            )
        lines.append(f"Review reason: {preview.reason}")
        for item in preview.selection.direct_school:
            lines.append(
                f"Authored school support: reference {item.reference}; note {item.note}; accounting date {item.accounting_date} (assumed from observed lender activity)."
            )
        for item in preview.selection.associations:
            lines.append(
                f"Evidence-only association: {self._row_caption(item.loan_row_id)} ↔ {self._row_caption(item.related_row_id)}. Reason: {item.reason}. No posting or capacity reservation."
            )
        lines.extend(
            (
                "EXACT ACCOUNT / DATE SCOPE AND COVERAGE AS CHECKED FOR THIS CONFIRMATION",
                self._coverage_text(preview.coverage, preview.scope),
            )
        )
        return "\n\n".join(lines)

    def _confirm(self):
        preview = self.preview
        if preview is None or not self.confirm.isEnabled() or self._unconfirmed:
            return
        ordinary_change = preview.action == "save"
        lifecycle_current = (
            self._saved_review is not None
            and preview.selection.replace_review_id == self._saved_review.review_id
            and preview.selection.expected_review_version == self._saved_review.version
        )
        if (
            self._preview_revision != self._draft_revision
            or preview.preferences != self.workspace.preferences()
            or (ordinary_change and (preview.selection != self._selection() or preview.scope != self.scope))
            or (not ordinary_change and not lifecycle_current)
        ):
            self._draft_changed()
            self.status.setText(
                "The scope, preferences or draft changed. Check the complete set again before confirming."
            )
            return
        if exec_disposable(_ConfirmChanges(self, self.effects.toPlainText())) != QDialog.Accepted:
            self.status.setText(
                "Confirmation canceled. Nothing saved; explicit draft choices and amounts are retained."
            )
            return
        if (
            preview is not self.preview
            or preview.preferences != self.workspace.preferences()
            or (ordinary_change and (preview.selection != self._selection() or preview.scope != self.scope))
        ):
            self._draft_changed()
            return
        self._pending_preview = preview
        self.jobs.submit("save", StoreCommand("post_loan_resolution", (preview,)), write=True)
        self.status.setText("Saving the complete confirmed set atomically. Wait for the durable outcome…")

    def _check_outcome(self):
        if self._pending_preview is None:
            self.status.setText(
                "Saved outcome remains unconfirmed. Reopen the source and inspect saved history before another change."
            )
            return
        self.jobs.submit("outcome", StoreCommand("loan_resolution_request_status", (self._pending_preview.request_id,)))
        self.status.setText("Checking the durable request receipt and saved history; no financial request is replayed…")

    def _retry_exact(self):
        if not self._unconfirmed or not self._receipt_missing or self._pending_preview is None:
            return
        if (
            exec_disposable(
                _ConfirmChanges(
                    self, self._preview_text(self._pending_preview), title="Retry the exact confirmed request"
                )
            )
            != QDialog.Accepted
        ):
            return
        self.jobs.submit("save", StoreCommand("post_loan_resolution", (self._pending_preview,)), write=True)

    def _resume_draft(self):
        if not self._unconfirmed or not self._receipt_missing:
            return
        self._unconfirmed = self._receipt_missing = False
        self._pending_preview = None
        self._draft_changed()
        self.steps.setCurrentIndex(1)
        self.status.setText(
            "Current history was reconciled without this request's receipt. Draft choices are retained; a fresh complete preflight and confirmation are required."
        )

    def _completed(self, key, result):
        if key == "snapshot":
            self._apply_snapshot(result)
        elif key == "comparison":
            self._compare_evidence(result)
        elif key == "reconcile":
            self._apply_snapshot(result)
            self._receipt_missing = True
            self.status.setText(
                "No receipt for this request was found, and current saved history was refreshed. Explicitly retry the exact request or return to the retained draft for a new preflight."
            )
            self._actions()
        elif key in {"preview", "lifecycle_preview"}:
            if self._preview_revision != self._draft_revision or result.preferences != self.workspace.preferences():
                self.status.setText("The draft or settings changed while checking. Review the current choices again.")
                return
            self.preview = result
            self.effects.setPlainText(self._preview_text(result))
            self.status.setText(
                "Current → proposed checked. Review every affected amount, correction, coverage limit and remainder before confirming."
            )
            self._actions()
        elif key == "outcome":
            if result is None:
                self.jobs.submit(
                    "reconcile",
                    StoreCommand(
                        "loan_resolution_snapshot",
                        (self.workspace.preferences(),),
                        {
                            "focus_row_id": self.focus_row_id,
                            "scope": self.scope,
                            "search": self.search.text().strip(),
                            "page": self.page,
                            "page_size": 50,
                        },
                    ),
                )
                self.status.setText(
                    "No request receipt found. Reconciling current scoped history before a deliberate retry or draft correction…"
                )
            else:
                self._saved_result(result)
        else:
            self._saved_result(result)

    def _saved_result(self, result):
        confirmed = self._pending_preview
        self.outcome_may_have_changed = True
        self._unconfirmed = False
        self._receipt_missing = False
        self._pending_preview = None
        self.preview = None
        self._associations.clear()
        self._allocations.clear()
        self._school.clear()
        self._corrections.clear()
        self._editing_review = None
        self._loan_ids = [self.focus_row_id]
        self.reason.clear()
        historical = result.status in {"superseded", "withdrawn"}
        self._saved_header(result.residuals, result.status, historical=historical)
        receipt_text = [
            f"VERIFIED {'HISTORICAL REQUEST' if historical else 'SAVED DECISION'} · {result.status.replace('_', ' ')}",
            *self._residual_lines(result.residuals),
            "These are verified receipt amounts, not an optimistic draft. Bank remainders are separate from a fully allocated lender amount. Evidence coverage/full capture/opening balance remain qualified.",
        ]
        if confirmed is not None:
            receipt_text.extend(
                ("Scope and coverage at confirmation:", self._coverage_text(confirmed.coverage, confirmed.scope))
            )
        receipt_text.append(
            "Current saved history is being reconciled. No further financial action is enabled until it is checked."
        )
        self.effects.setPlainText("\n\n".join(receipt_text))
        if not historical and self.snapshot is not None:
            focus = self.snapshot.focus
            current = next((item for item in result.residuals if item.row_id == self.focus_row_id), None)
            if current is not None:
                self.context.setText(
                    f"Resolve loan activity · {focus.account_name} · {focus.description} · {focus.activity_date}\nSource {_money(focus.amount_minor)} · principal {_money(focus.principal_minor)} · interest {_money(focus.interest_minor)} · verified remaining {_money(current.remaining_minor)}"
                )
        self._outcome_notice = f"Verified request outcome: {result.status.replace('_', ' ')}. " + (
            "This is historical; current saved history is shown after reload."
            if result.status in {"superseded", "withdrawn"}
            else "Saved amounts, unexplained remainders and evidence coverage remain separate."
        )
        self.status.setText(
            f"Saved decision · {result.status.replace('_', ' ')}. Attributed amounts and unexplained remainders remain distinct from evidence coverage."
        )
        self.changed.emit()
        self.refresh_preserving_draft()

    def _apply_snapshot(self, result):
        self.snapshot, self.scope, self.page = result, result.scope, result.page
        self._saved_review = result.current_review
        self._rendering = True
        self.start.setDate(QDate(result.scope.start.year, result.scope.start.month, result.scope.start.day))
        self.end.setDate(QDate(result.scope.end.year, result.scope.end.month, result.scope.end.day))
        self.assumed_dates.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
        self._rendering = False
        self._loans.update({item.row_id: item for item in result.loan_choices})
        self._loans[result.focus.row_id] = result.focus
        focus = result.focus
        self.context.setText(
            f"Resolve loan activity · {focus.account_name} · {focus.description} · {focus.activity_date or 'unknown'} ({focus.date_provenance})\nSource {_money(focus.amount_minor)} · principal {_money(focus.principal_minor)} · interest {_money(focus.interest_minor)} · remaining capacity {_money(focus.remaining_minor)}"
        )
        self.saved_state.setText(
            f"Saved decision · {result.current_review.status.replace('_', ' ')}. Opening balance/full obligation and complete capture remain unknown."
            if result.current_review
            else "No saved explanation · any unallocated amount stays unexplained."
        )
        self.reconsideration.setVisible(result.needs_reconsideration)
        self.keep.setVisible(result.needs_reconsideration)
        self.change.setVisible(result.current_review is not None)
        self.scope_summary.setText(
            f"{len(result.scope.account_ids)} {'eligible' if result.scope.all_accounts else 'selected'} accounts · {result.scope.start} through {result.scope.end}, inclusive. Full account names and qualifications are in coverage details below."
        )
        self.account_scope.setText(
            f"{'All eligible' if result.scope.all_accounts else 'Selected'} accounts ({len(result.scope.account_ids)})…"
        )
        self.coverage.setPlainText(self._coverage_text(result.coverage, result.scope))
        keep = {item.related_row_id for item in self._associations.values()} | {
            item.bank_row_id for item in self._allocations.values()
        }
        self._candidates = {key: item for key, item in self._candidates.items() if key in keep}
        self._candidates.update({item.row_id: item for item in result.selected_candidates})
        self._candidates.update({item.row_id: item for item in result.candidates})
        selected_amount = next((item for item in result.current_residuals if item.row_id == self.focus_row_id), None)
        if selected_amount is not None:
            self._saved_header(result.current_residuals, result.current_review.status)
        self.candidates.blockSignals(True)
        self.candidates.setSortingEnabled(False)
        self.candidates.clearSelection()
        self.candidates.setRowCount(len(result.candidates))
        for index, row in enumerate(result.candidates):
            values = (
                row.account_name,
                str(row.source_date or "Unknown"),
                row.description,
                row.amount_minor,
                row.saved_choice,
                row.remaining_minor,
                row.action_blocker or ("Saved financial owner" if row.owner_entry_keys else "Unreviewed"),
            )
            for column, value in enumerate(values):
                item = _MoneyItem(value) if column in {3, 5} else QTableWidgetItem(value)
                item.setData(Qt.UserRole, row.row_id)
                item.setToolTip(self._candidate_tooltip(row))
                self.candidates.setItem(index, column, item)
        self.candidates.setSortingEnabled(True)
        self.candidates.setCurrentCell(-1, -1)
        self.candidates.clearSelection()
        self.candidates.blockSignals(False)
        shown_start = self.page * 50 + 1 if result.candidates else 0
        shown_end = self.page * 50 + len(result.candidates)
        self.results_summary.setText(
            f"Search {result.scope.start}–{result.scope.end} · {len(result.scope.account_ids)} accounts · rows {shown_start}–{shown_end} of {result.total_count}"
            + (
                ". Missing statements can hide related activity."
                if not result.candidates
                else " · all saved types / both directions"
            )
        )
        self.results_summary.setToolTip(self._scope_text(result.scope) + "\n" + COVERAGE_ADVISORY)
        self._candidate_selected()
        self._render_draft()
        if result.current_review is not None and self._editing_review is None and not self.has_unsaved_draft:
            self.effects.setPlainText(
                "\n\n".join(
                    [
                        f"SAVED DECISION · {result.current_review.status.replace('_', ' ')}",
                        *self._residual_lines(result.current_residuals),
                        "Bank and lender remainders are separate. Evidence coverage, an unknown opening and the full obligation stay qualified.",
                        *self._decision_lines(result.current_review),
                        "Saved account/date scope and coverage:",
                        self._coverage_text(result.current_review.coverage, result.current_review.scope),
                    ]
                )
            )
        if self._search_after_read:
            self._search_after_read = False
            self.steps.setCurrentIndex(1)
        self._actions()
        self.status.setText(
            self._outcome_notice
            or "Evidence refreshed. Draft retained; check current → proposed changes before saving."
        )
        self._outcome_notice = ""

    def _candidate_tooltip(self, row):
        return f"{row.account_name} · {row.description}\nSource date {row.source_date or 'unknown'} ({row.date_provenance}); saved accounting date {row.accounting_date or 'none'}\nSource amount {_money(row.amount_minor)}; remaining capacity {_money(row.remaining_minor)}\n{row.saved_choice}. {row.action_blocker}\nSource {row.source_sha256}"

    def _actions(self, *_args):
        if not hasattr(self, "confirm"):
            return
        busy, locked = self.jobs.pending, self.jobs.writing or self._unconfirmed
        editable = self._saved_review is None or self._editing_review is not None
        row = self._candidate()
        for widget in (self.reason, self.assumed_dates):
            widget.setEnabled(not locked and editable and self.snapshot is not None)
        for widget in (self.start, self.end, self.account_scope):
            widget.setEnabled(not locked and self.snapshot is not None)
        self.source_button.setEnabled(not busy and self.snapshot is not None)
        self.back.setEnabled(not self.jobs.writing)
        self.import_button.setEnabled(not locked)
        self.history_button.setEnabled(self.snapshot is not None and not self.jobs.writing)
        self.amount_details.setEnabled(self.snapshot is not None and bool(self.snapshot.current_residuals))
        self.withdraw.setVisible(self._saved_review is not None)
        self.withdraw.setEnabled(not busy and not locked and self._saved_review is not None)
        self.reload.setEnabled(not busy)
        self.search_available.setEnabled(not busy and not locked)
        self.search_button.setEnabled(not busy and not locked)
        self.previous.setEnabled(not busy and not locked and self.page > 0)
        self.more.setEnabled(
            not busy and not locked and self.snapshot is not None and (self.page + 1) * 50 < self.snapshot.total_count
        )
        self.associate.setEnabled(not busy and not locked and editable and row is not None)
        self.allocate.setEnabled(not busy and not locked and editable and row is not None and not row.action_blocker)
        self.allocate.setToolTip(
            row.action_blocker if row else "Select available bank evidence and explicitly enter its allocation amount."
        )
        self.school.setEnabled(not busy and not locked and editable and bool(self._loan_options(school=True)))
        self.related_loan.setEnabled(not busy and not locked and editable and self.snapshot is not None)
        self.selected_details_button.setEnabled(not busy and row is not None)
        self.remove.setEnabled(not locked and editable and bool(self.draft_table.selectionModel().selectedRows()))
        chosen = self.draft_table.item(self.draft_table.currentRow(), 0)
        self.edit_draft.setEnabled(
            not locked
            and editable
            and chosen is not None
            and chosen.data(Qt.UserRole)[0] != "loan"
            and bool(self.draft_table.selectionModel().selectedRows())
        )
        self.preview_button.setEnabled(
            not busy and not locked and editable and self.snapshot is not None and bool(self.reason.text().strip())
        )
        self.confirm.setEnabled(
            not busy and not locked and self.preview is not None and self._preview_revision == self._draft_revision
        )
        self.next.setEnabled(not locked and not busy and self._saved_review is not None)
        self.keep.setEnabled(not busy and not locked)
        self.change.setEnabled(not busy and not locked and self._saved_review is not None)
        self.cancel.setVisible(busy and not self.jobs.writing)
        self.cancel.setEnabled(busy and not self.jobs.writing)
        self.retry.setVisible(self._unconfirmed)
        self.resume_draft.setVisible(self._unconfirmed)
        self.retry.setEnabled(not busy and self._receipt_missing)
        self.resume_draft.setEnabled(not busy and self._receipt_missing)
        set_field_state(self.confirm, "ready" if self.confirm.isEnabled() else "neutral")
        set_field_state(
            self.reason, "neutral" if not editable else "ready" if self.reason.text().strip() else "required"
        )
        self.reason.setPlaceholderText(
            "Saved reason is shown in the explanation above"
            if not editable
            else "Explain the complete reviewed set and remaining evidence limits"
        )

    def _busy(self, busy):
        self.loading.setVisible(busy)
        self._actions()
        self.busy_changed.emit(busy)

    def _failed(self, key, error):
        self.preview = None
        if isinstance(error, ProfileCommitUncertain):
            self._unconfirmed = self.outcome_may_have_changed = True
            self.status.setText(
                "Save outcome unconfirmed. Check the saved request outcome before any further change; the complete set may have been saved."
            )
        elif key == "outcome":
            self.status.setText(
                "Saved outcome remains unconfirmed. The receipt could not be verified; retry the check before another financial action."
            )
        else:
            self.status.setText(
                "Current evidence or changes could not be verified. Explicit draft choices are retained. " + str(error)
            )
        self._actions()

    def _build_evidence(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(3)
        search = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search available bank activity — all saved types and both directions")
        self.search.setAccessibleName("Search related bank descriptions and accounts")
        self.search.returnPressed.connect(self._search_current)
        search.addWidget(self.search, 1)
        self.search_button = QPushButton("Search")
        self.search_button.clicked.connect(self._search_current)
        search.addWidget(self.search_button)
        self.previous = QPushButton("Previous 50")
        self.previous.clicked.connect(self._previous_page)
        search.addWidget(self.previous)
        self.more = QPushButton("Next 50")
        self.more.clicked.connect(self._next_page)
        search.addWidget(self.more)
        self.cancel = QPushButton("Cancel read")
        self.cancel.clicked.connect(self._cancel_search)
        search.addWidget(self.cancel)
        layout.addLayout(search)
        self.results_summary = _label()
        layout.addWidget(self.results_summary)
        self.candidates = _table(
            (
                "Account",
                "Activity date",
                "Description",
                "Source amount",
                "Saved choice",
                "Remaining",
                "Ownership / limits",
            )
        )
        for column in (0, 2, 4, 6):
            self.candidates.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.candidates.setSortingEnabled(True)
        self.candidates.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.candidates.setMinimumHeight(105)
        self.candidates.itemSelectionChanged.connect(self._candidate_selected)
        install_original_navigation(
            self.candidates, self, self._candidate_original, profile=self.workspace.profile_path
        )
        layout.addWidget(self.candidates, 2)
        self.candidate_details = QPlainTextEdit(
            "Select a bank row to inspect source and saved dates, amounts and current ownership."
        )
        self.candidate_details.setReadOnly(True)
        self.candidate_details.setFixedHeight(32)
        self.candidate_details.setAccessibleName("Selected bank activity dates, amounts, current ownership and limits")
        layout.addWidget(self.candidate_details)
        tools = QHBoxLayout()
        self.associate = QPushButton("Related evidence…")
        self.associate.clicked.connect(self._add_association)
        tools.addWidget(self.associate)
        self.allocate = QPushButton("Allocate amount…")
        self.allocate.clicked.connect(self._add_allocation)
        tools.addWidget(self.allocate)
        self.school = QPushButton("Direct school…")
        self.school.setToolTip(
            "Add an authored direct-school expense allocation with category, exact amount, reference and note."
        )
        self.school.clicked.connect(self._add_school)
        tools.addWidget(self.school)
        self.related_loan = QPushButton("Related loan…")
        self.related_loan.setToolTip(
            "Add another admitted loan activity explicitly; amounts are never selected automatically."
        )
        self.related_loan.clicked.connect(self._add_loan)
        tools.addWidget(self.related_loan)
        self.selected_details_button = QPushButton("Details…")
        self.selected_details_button.clicked.connect(self._selected_details)
        tools.addWidget(self.selected_details_button)
        layout.addLayout(tools)
        self.draft_table = _table(("Draft choice", "Loan", "Related row / category", "Exact amount"))
        self.draft_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.draft_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.draft_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.draft_table.itemSelectionChanged.connect(self._actions)
        layout.addWidget(self.draft_table, 1)
        bottom = QHBoxLayout()
        self.edit_draft = QPushButton("Edit draft choice…")
        self.edit_draft.clicked.connect(self._edit_draft)
        bottom.addWidget(self.edit_draft)
        self.remove = QPushButton("Remove draft choice")
        self.remove.clicked.connect(self._remove_draft)
        bottom.addWidget(self.remove)
        self.assumed_dates = QCheckBox("Allow observed loan activity dates as assumed accounting dates")
        self.assumed_dates.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
        self.assumed_dates.toggled.connect(self._toggle_dates)
        bottom.addWidget(self.assumed_dates, 1)
        layout.addLayout(bottom)
        self.draft_summary = _label("No amounts or associations selected. A remainder stays unexplained.")
        layout.addWidget(self.draft_summary)
        self.pages.addWidget(panel)

    def _build_review(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(_label(COVERAGE_ADVISORY))
        self.effects = QPlainTextEdit()
        self.effects.setReadOnly(True)
        self.effects.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.effects.setAccessibleName(
            "Current to proposed loan interpretations, relationships and exact journal effects"
        )
        layout.addWidget(self.effects, 1)
        reason_row = QHBoxLayout()
        reason_row.addWidget(_label("Review reason *"))
        self.reason = QLineEdit()
        self.reason.setMaxLength(500)
        self.reason.setPlaceholderText("Explain the complete reviewed set and remaining evidence limits")
        self.reason.textChanged.connect(self._draft_changed)
        reason_row.addWidget(self.reason, 1)
        layout.addLayout(reason_row)
        actions = QHBoxLayout()
        self.preview_button = QPushButton("Check current → proposed changes")
        self.preview_button.clicked.connect(self._preflight)
        actions.addWidget(self.preview_button)
        self.confirm = QPushButton("Confirm and save complete set…")
        self.confirm.clicked.connect(self._confirm)
        actions.addWidget(self.confirm)
        self.next = QPushButton("Next unresolved activity")
        self.next.clicked.connect(self.next_requested)
        actions.addWidget(self.next)
        layout.addLayout(actions)
        recovery = QHBoxLayout()
        self.retry = QPushButton("Retry exact confirmed request…")
        self.retry.clicked.connect(self._retry_exact)
        recovery.addWidget(self.retry)
        self.resume_draft = QPushButton("Return to retained draft")
        self.resume_draft.clicked.connect(self._resume_draft)
        recovery.addWidget(self.resume_draft)
        recovery.addStretch()
        layout.addLayout(recovery)
        self.pages.addWidget(panel)
