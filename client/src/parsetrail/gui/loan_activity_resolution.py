"""Reusable, source-focused authoring of reviewed loan relationships.

This adapter owns forms, retained draft choices and confirmation. The profile
service owns admission, capacity, dates, financial effects and atomic posting.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace

from PySide6.QtCore import QDate, Qt, QTimer, Signal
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
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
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
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.document_browser import profile_revision
from parsetrail.gui.evidence_preview import _money, preview_saved_source
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.loan_resolution_views import CoveragePanel, ReviewTables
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

    def __init__(
        self,
        parent,
        title,
        *,
        loans=(),
        categories=(),
        school=False,
        association=False,
        correction=False,
        projection=None,
    ):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle(title)
        self.resize(650, 360)
        layout = QVBoxLayout(self)
        self.context = _label()
        layout.addWidget(self.context)
        self.form = QFormLayout()
        # Attach the form before any row visibility change can show its fields.
        layout.addLayout(self.form)
        self.loan = QComboBox(self)
        self.loan.setMinimumContentsLength(30)
        self.loan.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.loan.setAccessibleName("Loan activity for this explanation")
        for row_id, caption in loans:
            self.loan.addItem(caption, row_id)
            self.loan.setItemData(self.loan.count() - 1, caption, Qt.ToolTipRole)
        self.form.addRow("Loan activity", self.loan)
        category_row = QWidget(self)
        category_layout = QHBoxLayout(category_row)
        category_layout.setContentsMargins(0, 0, 0, 0)
        self.category = QComboBox(category_row)
        self.category.addItem("Choose an expense category…", None)
        for item in categories:
            if item.kind == "expense":
                self.category.addItem(item.name, item.id)
        category_layout.addWidget(self.category, 1)
        self.manage_categories = QPushButton("Manage categories…", category_row)
        category_layout.addWidget(self.manage_categories)
        self.form.addRow("Expense category *", category_row)
        self.amount = QLineEdit(self)
        self.amount.setPlaceholderText("Exact amount, for example 250.00")
        self.amount.setAccessibleName("Explicit allocation amount in USD")
        self.form.addRow("Allocation amount *", self.amount)
        self.reference = QLineEdit(self)
        self.reference.setMaxLength(500)
        self.reference.setPlaceholderText("Inspected school statement or other supporting evidence")
        self.form.addRow("Supporting reference *", self.reference)
        self.note = QLineEdit(self)
        self.note.setMaxLength(500)
        self.note.setPlaceholderText("Explain the evidence or authored school use")
        self.form.addRow("Reason / note *", self.note)
        self.day = _label()
        self.form.addRow("Accounting date", self.day)
        self.form.setRowVisible(category_row, school)
        self.form.setRowVisible(self.reference, school)
        self.form.setRowVisible(self.day, school)
        self.form.setRowVisible(self.amount, not association)
        self.form.setRowVisible(self.note, school or association)
        self.correct = QCheckBox("Include correction of the complete saved financial interpretation", self)
        self.correct.setVisible(correction)
        self.form.addRow(self.correct)
        self.error = _label()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._school, self._association = school, association
        self._correction = correction
        self.amount_minor = None
        self._projection = projection
        if projection is not None:
            self.loan.currentIndexChanged.connect(self._loan_changed)
            self.amount.textChanged.connect(self._update_projection)
            self.correct.toggled.connect(self._update_projection)
            self._update_projection()

    def _loan_changed(self, *_args):
        self.correct.setChecked(False)
        self._update_projection()

    def _update_projection(self, *_args):
        try:
            amount = _typed_minor(self.amount.text())
        except ValueError:
            amount = None
        text, required, self._capacity_error = self._projection(
            self.loan.currentData(), amount, self.correct.isChecked()
        )
        self.context.setText(text)
        self.error.setText(self._capacity_error if self.amount.text().strip() else "")
        self._correction = bool(required)
        self.correct.setVisible(bool(required))

    def _accept(self):
        try:
            if self._projection is not None:
                self._update_projection()
                if self._capacity_error:
                    raise ValueError(self._capacity_error)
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


class _LinkBankDialog(QDialog):
    """One explicit lender/bank pair; projections are advisory, never posting authority."""

    def __init__(self, parent, bank, loans, projection, *, loan_id=None, allocation=None, association=None):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle("Link bank activity")
        self.resize(740, 550)
        self._projection = projection
        self._initial_pair = (loan_id, bank.row_id) if loan_id else None
        self.bank = bank
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                f"{bank.account_name} - {bank.source_date or 'date unknown'} - {bank.description} - source {_money(bank.amount_minor)}"
            )
        )
        layout.addWidget(
            _label(
                "Amounts in older MOHELA records may not match your bank records exactly. Review the supporting evidence; any difference stays unexplained."
            )
        )
        self.saved_choice = _label("Current bank interpretation: " + bank.saved_choice)
        layout.addWidget(self.saved_choice)
        self.loan = QComboBox()
        self.loan.setMinimumContentsLength(25)
        self.loan.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for row_id, caption in loans:
            self.loan.addItem(caption, row_id)
            self.loan.setItemData(self.loan.count() - 1, caption, Qt.ToolTipRole)
        if loan_id:
            self.loan.setCurrentIndex(self.loan.findData(loan_id))
        layout.addWidget(self.loan)
        modes = QHBoxLayout()
        self.allocate_mode = QRadioButton("Allocate an exact amount")
        self.evidence_mode = QRadioButton("Related evidence only - no money")
        modes.addWidget(self.allocate_mode)
        modes.addWidget(self.evidence_mode)
        layout.addLayout(modes)
        self.allocate_mode.setChecked(allocation is not None or association is None)
        self.evidence_mode.setChecked(not self.allocate_mode.isChecked())
        form = QFormLayout()
        self.amount = QLineEdit()
        self.amount.setAccessibleName("Explicit allocation amount in USD")
        form.addRow("Exact amount (USD)", self.amount)
        self.note = QLineEdit(association.reason if association else "")
        self.note.setMaxLength(500)
        self.note.setPlaceholderText("Required for related evidence only; existing notes are retained")
        form.addRow("Supporting note", self.note)
        layout.addLayout(form)
        self.correct = QCheckBox("Include correction of the complete saved financial interpretation")
        layout.addWidget(self.correct)
        self.context = _label()
        layout.addWidget(self.context)
        self.error = _label()
        layout.addWidget(self.error)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.amount_minor = None
        self._retained_note = association is not None
        state = self._projection(self.loan.currentData(), self._initial_pair, 0, False)
        suggestion = state[0]
        self.amount.setText(
            f"{allocation.amount_minor // 100}.{allocation.amount_minor % 100:02d}"
            if allocation
            else f"{suggestion // 100}.{suggestion % 100:02d}"
            if suggestion is not None and suggestion > 0
            else ""
        )
        self._suggestion = suggestion
        self.loan.currentIndexChanged.connect(self._loan_changed)
        self.amount.textChanged.connect(self._update)
        self.correct.toggled.connect(self._correction_changed)
        self.allocate_mode.toggled.connect(self._update)
        self._update()

    def _loan_changed(self, *_args):
        self.correct.setChecked(False)
        self._update()

    def _correction_changed(self, enabled):
        if enabled and not self.amount.text() and not self.amount.isModified():
            suggestion = self._projection(self.loan.currentData(), self._initial_pair, 0, True)[0]
            if suggestion is not None and suggestion > 0:
                self.amount.setText(f"{suggestion // 100}.{suggestion % 100:02d}")
        self._update()

    def _update(self, *_args):
        allocating = self.allocate_mode.isChecked()
        self.amount.setEnabled(allocating)
        try:
            amount = _typed_minor(self.amount.text()) if allocating else 0
        except ValueError:
            amount = None
        suggestion, text, required, blocker = self._projection(
            self.loan.currentData(), self._initial_pair, amount, self.correct.isChecked()
        )
        self._required, self._blocker = required, blocker
        self.error.setText(blocker if allocating and self.amount.text().strip() else "")
        self.correct.setVisible(allocating and bool(required))
        self.context.setText(
            (
                f"Suggested amount: {_money(suggestion)} - the smaller available remainder. Your edits are never clamped.\n"
                if suggestion is not None
                else ""
            )
            + text
        )

    def _accept(self):
        self._update()
        try:
            if self.loan.currentData() is None:
                raise ValueError("Choose the loan activity.")
            if self.allocate_mode.isChecked():
                self.amount_minor = _typed_minor(self.amount.text())
                if self.amount_minor <= 0:
                    raise ValueError("Enter a positive exact amount.")
                if self._blocker:
                    raise ValueError(self._blocker)
                if self._required and not self.correct.isChecked():
                    raise ValueError("Explicitly include the complete correction before allocating.")
            if (self.evidence_mode.isChecked() or self._retained_note) and not self.note.text().strip():
                raise ValueError("Retain or edit the supporting note. Remove the pair explicitly to discard it.")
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
        self.ok.setEnabled(row is not None and not row.financial_blocker)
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
        self._snapshot_current = False
        self._verified_result_visible = False
        self.scope = None
        self.page = 0
        self._rendering = False
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.setInterval(300)
        self._auto_timer.timeout.connect(self._automatic_preflight)
        self._empty_review_timer = QTimer(self)
        self._empty_review_timer.setSingleShot(True)
        self._empty_review_timer.timeout.connect(self._explain_empty_review)
        self._review_entry_pending = False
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
        self._next_available = None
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
        layout.addLayout(dates)
        self.scope_summary = _label()
        layout.addWidget(self.scope_summary)
        self.coverage_panel = CoveragePanel(self)
        self.coverage_panel.accounts_changed.connect(self._accounts_changed)
        layout.addWidget(self.coverage_panel, 1)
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
        self._auto_timer.stop()
        self._empty_review_timer.stop()
        return self.jobs.close()

    def pause_reads(self):
        self._auto_timer.stop()
        self._empty_review_timer.stop()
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
        self._snapshot_current = False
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
                    "sort_order": self.sort_order.currentData(),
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
        self.coverage_panel.set_pending(
            "Scope changed. Search available data to refresh coverage for this exact window.", editable_accounts=True
        )

        self.scope_summary.setText(
            f"{len(self.scope.account_ids)} {'eligible' if self.scope.all_accounts else 'selected'} accounts - "
            f"{self.scope.start} through {self.scope.end}, inclusive. Coverage pending for this scope."
        )
        self.status.setText(
            "Scope changed. Coverage is pending; search available data to refresh it. Draft choices are retained."
        )

    def _accounts_changed(self, ids):
        if self.scope is None or self._rendering:
            return
        self.scope = LoanResolutionScope(ids, self.start.date().toPython(), self.end.date().toPython(), False)
        self._scope_changed()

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
        self._review_entry_pending = index == 2 and (self.snapshot is None or self.jobs.pending)
        if index == 2 and self._empty_review():
            self._auto_timer.stop()
            self._empty_review_timer.start(0)
            return
        self.pages.setCurrentIndex(index)
        self._actions()
        if index == 2:
            self._auto_timer.start()

    def _empty_review(self):
        if self.snapshot is None or self.jobs.pending or self._unconfirmed or self._pending_preview is not None:
            return False
        if self._saved_review is not None and self._editing_review is None:
            return False
        if self._verified_result_visible or self.preview is not None and self.preview.action != "save":
            return False
        return not (self._associations or self._allocations or self._school)

    def _explain_empty_review(self):
        if not self.isVisible() or self.steps.currentIndex() != 2 or not self._empty_review():
            return
        self.steps.blockSignals(True)
        try:
            self.steps.setCurrentIndex(1)
        finally:
            self.steps.blockSignals(False)
        self.pages.setCurrentIndex(1)
        self._actions()
        actions = (
            "Link a bank transaction or record school spending supported by your records."
            if self._loan_options(school=True)
            else "Link a bank transaction before reviewing changes."
        )
        if self._editing_review is not None:
            actions += " To remove a saved explanation, use Withdraw explanation."
        QMessageBox.information(
            self,
            "Choose an explanation first",
            "Nothing is in the draft yet. "
            + actions
            + " A related-evidence-only link is also valid. You can leave this activity unreviewed.",
        )
        (self.allocate if self.allocate.isEnabled() else self.candidates).setFocus()

    def set_next_activity_available(self, available):
        self._next_available = available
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
            self._candidate_context(row)
            if row
            else "Select a bank row to inspect source and saved dates, exact amounts, saved choice, ownership and suggestion context. New results never select evidence."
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

    def _editing_stale(self):
        if self._editing_review is None or self.snapshot is None:
            return False
        current = self.snapshot.current_review
        return current is None or (current.review_id, current.version) != (
            self._editing_review.review_id,
            self._editing_review.version,
        )

    def _discard_stale(self):
        if not self._editing_stale() or self.jobs.writing:
            return
        if (
            QMessageBox.question(
                self,
                "Discard stale draft?",
                "The saved explanation changed elsewhere. Discard these retained draft edits and load the current saved state?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        self._editing_review = None
        self._associations.clear()
        self._allocations.clear()
        self._school.clear()
        self._corrections.clear()
        self._loan_ids = [self.focus_row_id]
        self.reason.clear()
        self._draft_changed()
        self.refresh_preserving_draft()

    def _capacity(self, row_id, *, bank=False, excluded_pair=None, excluded_school=None, corrections=()):
        row = (self._candidates if bank else self._loans).get(row_id)
        if row is None or row.remaining_minor is None:
            return None
        available = row.remaining_minor
        if self._editing_review is not None and not self._editing_stale():
            for item in self._editing_review.selection.allocations:
                if (item.bank_row_id if bank else item.loan_row_id) == row_id:
                    available += item.amount_minor
            if not bank:
                available += sum(
                    item.amount_minor
                    for item in self._editing_review.selection.direct_school
                    if item.loan_row_id == row_id
                )
        if (
            not bank
            and row.correction_capacity_minor is not None
            and row.correction_entry_keys
            and set(row.correction_entry_keys) <= set(corrections)
        ):
            available = row.correction_capacity_minor
        for pair, item in self._allocations.items():
            if pair != excluded_pair and (item.bank_row_id if bank else item.loan_row_id) == row_id:
                available -= item.amount_minor
        if not bank:
            available -= sum(
                item.amount_minor
                for index, item in enumerate(self._school)
                if index != excluded_school and item.loan_row_id == row_id
            )
        return available

    def _pair_projection(self, bank, loan_id, excluded_pair, amount, consent):
        loan = self._loans.get(loan_id)
        required = set(bank.correction_entry_keys) | (set(loan.correction_entry_keys) if loan else set())
        corrections = self._corrections | required if consent else self._corrections
        lender = self._capacity(loan_id, excluded_pair=excluded_pair, corrections=corrections)
        cash = self._capacity(bank.row_id, bank=True, excluded_pair=excluded_pair)
        suggestion = min(lender, cash) if lender is not None and cash is not None else None
        after_lender = lender - amount if lender is not None and amount is not None else None
        after_bank = cash - amount if cash is not None and amount is not None else None
        gross_gap = (
            abs(abs(loan.amount_minor) - abs(bank.amount_minor))
            if loan and loan.amount_minor is not None and bank.amount_minor is not None
            else None
        )
        text = (
            f"Loan available {_money(lender)} - unexplained after this choice {_money(after_lender)}.\n"
            f"Bank available {_money(cash)} - unexplained after this choice {_money(after_bank)}.\n"
            f"Gross source amount difference {_money(gross_gap)}; this differs from the remainders after all draft uses."
        )
        if loan and loan.correction_capacity_minor is not None:
            text += f"\nWhole school-expense correction could release {_money(loan.correction_capacity_minor)}; capacity is provisional until explicitly included and service-checked."
        if loan and loan.blocker:
            text += "\nLender preflight limit: " + loan.blocker
        blocker = bank.financial_blocker or (loan.financial_blocker if loan else "Choose the loan activity.")
        if amount is None:
            blocker = blocker or "Enter an exact amount."
        elif lender is None or cash is None:
            blocker = blocker or "Available capacity is unknown; inspect the source and saved explanation."
        elif after_lender < 0 or after_bank < 0:
            blocker = blocker or "This amount exceeds a remaining capacity after all other draft choices."
        return suggestion, text, required, blocker

    def _add_association(self):
        self._link_bank(evidence=True)

    def _add_allocation(self):
        self._link_bank()

    def _link_bank(self, *, evidence=False, pair=None):
        if self._editing_stale():
            return
        editing_pair = pair is not None
        row = self._candidates.get(pair[1]) if pair else self._candidate()
        if row is None:
            return
        if pair is None:
            focused = (self._loan_ids[0], row.row_id)
            pair = focused if focused in self._associations or focused in self._allocations else None
        allocation = self._allocations.get(pair)
        association = self._associations.get(pair)
        dialog = _LinkBankDialog(
            self,
            row,
            self._loan_options(),
            lambda loan, excluded, amount, consent: self._pair_projection(
                row,
                loan,
                excluded if editing_pair or excluded is None or loan == excluded[0] else None,
                amount,
                consent,
            ),
            loan_id=pair[0] if pair else None,
            allocation=allocation,
            association=association,
        )
        if evidence and allocation is None:
            dialog.evidence_mode.setChecked(True)
        dialog.correct.setChecked(bool(dialog._required) and dialog._required <= self._corrections)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            new_pair = (dialog.loan.currentData(), row.row_id)
            if new_pair != pair and (new_pair in self._allocations or new_pair in self._associations):
                self.status.setText(
                    "That lender/bank pair already has a draft. Edit it instead; nothing was overwritten."
                )
                return
            if pair and (editing_pair or new_pair == pair):
                self._allocations.pop(pair, None)
                self._associations.pop(pair, None)
            if dialog.allocate_mode.isChecked():
                self._allocations[new_pair] = LoanClearingSelection(*new_pair, dialog.amount_minor)
                if dialog.correct.isChecked():
                    self._corrections.update(dialog._required)
            if dialog.note.text().strip():
                self._associations[new_pair] = LoanAssociationSelection(*new_pair, dialog.note.text().strip())
            self._draft_changed()
        finally:
            dialog._projection = None
            dialog.deleteLater()

    def _school_projection(self, loan_id, amount, consent, *, excluded=None):
        loan = self._loans[loan_id]
        required = set(loan.correction_entry_keys)
        corrections = self._corrections | required if consent else self._corrections
        available = self._capacity(loan_id, excluded_school=excluded, corrections=corrections)
        after = available - amount if available is not None and amount is not None else None
        text = (
            f"{self._loan_caption(loan)}\nLoan available after all other draft uses {_money(available)}; unexplained after this school use {_money(after)}. "
            "School use is an authored judgment supported by your reference, never inferred from the bank difference."
        )
        if loan.correction_capacity_minor is not None:
            text += f"\nWhole saved school correction could release {_money(loan.correction_capacity_minor)} only after explicit consent and service verification."
        if loan.blocker:
            text += "\nLender preflight limit: " + loan.blocker
        blocker = loan.financial_blocker
        if amount is None:
            blocker = blocker or "Enter an exact amount."
        elif available is None or after < 0:
            blocker = (
                blocker
                or "The school amount exceeds available loan capacity after other draft uses, or capacity is unknown."
            )
        return text, required, blocker

    def _add_school(self):
        self._school_dialog()

    def _school_dialog(self, index=None):
        options = self._loan_options(school=True)
        if not options or self.snapshot is None or self._editing_stale():
            return
        choice = self._school[index] if index is not None else None
        dialog = _SelectionDialog(
            self,
            "Record school expense",
            loans=options,
            categories=self.snapshot.categories,
            school=True,
            projection=lambda loan, amount, consent: self._school_projection(loan, amount, consent, excluded=index),
        )
        if choice is not None:
            dialog.loan.setCurrentIndex(dialog.loan.findData(choice.loan_row_id))
            dialog.amount.setText(f"{choice.amount_minor // 100}.{choice.amount_minor % 100:02d}")
            dialog.category.setCurrentIndex(dialog.category.findData(choice.category_id))
            dialog.reference.setText(choice.reference)
            dialog.note.setText(choice.note)

        categories_changed = False

        def manage_categories():
            nonlocal categories_changed
            before = profile_revision(self.workspace.profile_path)
            current = dialog.category.currentData()
            old_ids = {dialog.category.itemData(i) for i in range(dialog.category.count())}
            manager = CategoryDialog(
                self.workspace.profile_path,
                dialog,
                selected_category_id=current,
                preferences_paths=self.workspace.preferences_paths,
            )
            if current is None:
                manager.begin_add()
            try:
                manager.exec()
                if manager._readable:
                    categories = manager._category_accounts
                    selected_item = manager.categories.currentItem()
                    selected_id = selected_item.data(Qt.UserRole) if selected_item is not None else None
                    self.snapshot = replace(self.snapshot, categories=categories)
                    dialog.category.clear()
                    dialog.category.addItem("Choose an expense category…", None)
                    for category in categories:
                        if category.kind == "expense":
                            dialog.category.addItem(category.name, category.id)
                    target = selected_id if selected_id not in old_ids else current
                    position = dialog.category.findData(target)
                    if position < 0:
                        position = dialog.category.findData(current)
                    dialog.category.setCurrentIndex(max(0, position))
            finally:
                manager.deleteLater()
                categories_changed |= profile_revision(self.workspace.profile_path) != before

        def selected(*_args):
            loan = self._loans[dialog.loan.currentData()]
            dialog.day.setText(f"{loan.activity_date} (assumed from observed activity; permission required)")
            # Retain typed values and existing edits when changing source rows.
            # Provisional capacity requires explicit correction consent.
            if choice is None and not dialog.amount.isModified():
                corrections = self._corrections | (
                    set(loan.correction_entry_keys) if dialog.correct.isChecked() else set()
                )
                amount = self._capacity(loan.row_id, excluded_school=index, corrections=corrections)
                dialog.amount.setText(f"{amount // 100}.{amount % 100:02d}" if amount and amount > 0 else "")

        dialog.loan.currentIndexChanged.connect(selected)
        dialog.correct.toggled.connect(selected)
        dialog.manage_categories.clicked.connect(manage_categories)
        selected()
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            loan = self._loans[dialog.loan.currentData()]
            authored = LoanDirectSchoolSelection(
                loan.row_id,
                dialog.category.currentData(),
                dialog.amount_minor,
                dialog.reference.text().strip(),
                dialog.note.text().strip(),
                loan.activity_date,
            )
            if index is None:
                self._school.append(authored)
            else:
                self._school[index] = authored
            if dialog.correct.isChecked():
                self._corrections.update(loan.correction_entry_keys)
            self._draft_changed()
        finally:
            dialog._projection = None
            dialog.loan.currentIndexChanged.disconnect(selected)
            dialog.correct.toggled.disconnect(selected)
            dialog.manage_categories.clicked.disconnect(manage_categories)
            dialog.deleteLater()
            if categories_changed:
                # Draft mutation cancels superseded reads; refresh its basis afterward.
                self.refresh_preserving_draft()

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
                if not row.financial_blocker:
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
        if (
            self._associations
            or self._allocations
            or self._school
            or len(self._loan_ids) > 1
            or self._editing_review is not None
            or self.reason.text().strip()
        ):
            self._verified_result_visible = False
        allowed = self._required_lender_corrections() | {
            entry
            for item in self._allocations.values()
            for entry in self._candidates[item.bank_row_id].correction_entry_keys
        }
        self._corrections.intersection_update(allowed)
        self.jobs.cancel_reads()
        self._draft_revision += 1
        self.preview = None
        if not self._verified_result_visible:
            self.review_view.set_draft(
                self._selection(),
                self._row_caption,
                status="Unsaved draft - changes checked automatically when reason and consent are complete",
                names=self._names(),
            )
        self._auto_timer.start()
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
        for key in dict.fromkeys((*self._associations, *self._allocations)):
            association, allocation = self._associations.get(key), self._allocations.get(key)
            row = self._candidates.get(key[1])
            rows.append(
                (
                    ("pair", key),
                    "Bank amount + note"
                    if allocation and association
                    else "Bank amount"
                    if allocation
                    else "Related evidence only",
                    key[0],
                    row.description if row else key[1],
                    allocation.amount_minor if allocation else None,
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
        if kind == "pair":
            self._associations.pop(key, None)
            self._allocations.pop(key, None)
        elif kind == "school":
            del self._school[key]
        else:
            self._loan_ids.remove(key)
            self._associations = {pair: item for pair, item in self._associations.items() if item.loan_row_id != key}
            self._allocations = {pair: item for pair, item in self._allocations.items() if item.loan_row_id != key}
            self._school = [item for item in self._school if item.loan_row_id != key]
        self._draft_changed()

    def _edit_draft(self):
        item = self.draft_table.item(self.draft_table.currentRow(), 0)
        if item is None:
            return
        kind, key = item.data(Qt.UserRole)
        if kind == "loan":
            return
        if kind == "pair":
            self._link_bank(pair=key)
            return
        self._school_dialog(key)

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
        return (
            {item.id: item.name for item in (*self.snapshot.accounts, *self.snapshot.categories)}
            if self.snapshot
            else {}
        )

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
                    "sort_order": self.sort_order.currentData(),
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

    def _required_lender_corrections(self):
        used = {item.loan_row_id for item in self._allocations.values()} | {item.loan_row_id for item in self._school}
        return {entry for row_id in used for entry in self._loans[row_id].correction_entry_keys}

    def _lender_consent(self, enabled):
        keys = self._required_lender_corrections()
        if enabled:
            self._corrections.update(keys)
        else:
            self._corrections.difference_update(keys)
        self._draft_changed()

    def _automatic_preflight(self):
        if (
            self.steps.currentIndex() != 2
            or self.snapshot is None
            or self._unconfirmed
            or self.jobs.writing
            or self._editing_stale()
            or not self.isVisible()
        ):
            return
        if self.jobs.pending:
            self._auto_timer.start()
            return
        if self._saved_review is not None and self._editing_review is None:
            return
        if (
            self._verified_result_visible
            or self._empty_review()
            or self.preview is not None
            and self.preview.action != "save"
        ):
            return
        if not self.reason.text().strip():
            self.review_view.set_status(
                "Needs review reason - draft is unsaved; enter a reason to check the complete changes automatically"
            )
            return
        if self._required_lender_corrections() - self._corrections:
            self.review_view.set_status(
                "Needs correction consent - explicitly include the complete saved interpretation"
            )
            return
        if self.preview is not None and self._preview_revision == self._draft_revision:
            return
        self._preflight()

    def _preflight(self):
        self._auto_timer.stop()
        if self.snapshot is None or self._unconfirmed or self._editing_stale():
            return
        missing = self._required_lender_corrections() - self._corrections
        if missing:
            self.review_view.set_status(
                "Needs consent - include the complete saved lender correction before checking financial changes"
            )
            return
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
        self.review_view.set_status("Checking the complete draft against current evidence; nothing has been saved")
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
        if exec_disposable(_ConfirmChanges(self, self._preview_text(preview))) != QDialog.Accepted:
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
            self.review_view.set_preview(
                result,
                self._row_caption,
                self._names(),
                self._preview_text(result),
                current_choices={key: row.saved_choice for key, row in self._candidates.items()},
            )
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
                            "sort_order": self.sort_order.currentData(),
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
        self._auto_timer.stop()
        # Receipt inspection survives reconciliation/tab changes, even withdrawal.
        # This flag grants no preflight, confirmation or mutation authority.
        self._verified_result_visible = True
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
        self.review_view.set_preview(
            confirmed, self._row_caption, self._names(), "\n\n".join(receipt_text)
        ) if confirmed is not None else self.review_view.set_status("\n".join(receipt_text))
        self.review_view.set_residuals(result.residuals, self._row_caption)
        self.review_view.set_status("Verified request outcome - " + result.status.replace("_", " "))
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
        self._snapshot_current = True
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
            f"Resolve loan activity · {focus.account_name} · {focus.description} · {focus.activity_date or 'unknown'} ({focus.date_provenance})\nSource {_money(focus.amount_minor)} · principal {_money(focus.principal_minor)} · interest {_money(focus.interest_minor)} · capacity before this draft {_money(focus.remaining_minor)}"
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
        self.coverage_panel.set_snapshot(result)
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
        self.candidates.setSortingEnabled(False)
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
            self.review_view.set_saved(
                result.current_review,
                result.current_residuals,
                self._row_caption,
                details="\n\n".join(
                    (
                        *self._decision_lines(result.current_review),
                        self._coverage_text(result.current_review.coverage, result.current_review.scope),
                    )
                ),
                names=self._names(),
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
        if self._editing_stale():
            message = "Saved explanation changed elsewhere. Draft edits are retained, but cannot replace the stale version. Discard the stale draft and reload current saved state before another change."
            self.status.setText(message)
            self.review_view.set_draft(self._selection(), self._row_caption, status=message, names=self._names())
        elif self.steps.currentIndex() == 2:
            self._auto_timer.start()

    def _candidate_context(self, row):
        days = row.days_difference
        relative = (
            "Date difference unknown"
            if days is None
            else (
                "Same source date"
                if days == 0
                else f"Bank source date {abs(days)} days {'after' if days > 0 else 'before'} lender activity"
            )
        )
        ownership = row.action_blocker or (
            "Saved financial interpretation is retained unless its complete correction is explicitly included."
            if row.owner_entry_keys
            else "No saved financial interpretation; service will check admission before any posting."
        )
        return (
            f"{row.account_name}: {row.description}\n"
            f"Source date {row.source_date or 'unknown'} ({row.date_provenance}); saved accounting date {row.accounting_date or 'not saved'}.\n"
            f"Full source {_money(row.amount_minor)}; already allocated {_money(row.allocated_minor)}; remaining {_money(row.remaining_minor)}.\n"
            f"Saved choice: {row.saved_choice}.\nOwnership / limits: {ownership}\n"
            f"Suggestion context: {relative}; gross source amount gap {_money(row.amount_gap_minor)}; direction {'compatible' if row.direction_compatible else 'not compatible'}. Suggestions do not establish a relationship."
        )

    def _candidate_tooltip(self, row):
        return self._candidate_context(row) + f"\nSource {row.source_sha256}"

    def _actions(self, *_args):
        if not hasattr(self, "confirm"):
            return
        busy, locked = self.jobs.pending, self.jobs.writing or self._unconfirmed
        editable = (self._saved_review is None or self._editing_review is not None) and not self._editing_stale()
        row = self._candidate()
        for widget in (self.reason, self.assumed_dates):
            widget.setEnabled(not locked and editable and self.snapshot is not None)
        for widget in (self.start, self.end, self.coverage_panel, self.sort_order):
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
        self.allocate.setEnabled(not busy and not locked and editable and row is not None)
        self.allocate.setToolTip(
            "Choose an exact amount or related evidence only. Hard financial limits remain enforced."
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
        self.next.setEnabled(
            not locked
            and not busy
            and self._snapshot_current
            and self._saved_review is not None
            and self._next_available is True
        )
        self.next.setText(
            "No other unresolved activity in this filter"
            if self._next_available is False
            else "Next unresolved loan activity"
        )
        self.next.setToolTip(
            "Open the next unresolved activity in the current loan-activity filter. Remaining evidence limits stay separate."
            if self._next_available is not False
            else "Return to Loan activity to change the filter. Unexplained amounts remain visible in saved history."
        )
        self.keep.setEnabled(not busy and not locked)
        self.change.setEnabled(not busy and not locked and self._saved_review is not None)
        self.cancel.setVisible(busy and not self.jobs.writing)
        self.cancel.setEnabled(busy and not self.jobs.writing)
        self.restart_stale.setVisible(self._editing_stale())
        self.restart_stale.setEnabled(not busy and not locked)
        self.retry.setVisible(self._unconfirmed)
        self.resume_draft.setVisible(self._unconfirmed)
        self.retry.setEnabled(not busy and self._receipt_missing)
        self.resume_draft.setEnabled(not busy and self._receipt_missing)
        required = self._required_lender_corrections()
        self.correct_lenders.setVisible(bool(required) and editable)
        self.correct_lenders.blockSignals(True)
        self.correct_lenders.setChecked(bool(required) and required <= self._corrections)
        self.correct_lenders.blockSignals(False)
        self.correct_lenders.setEnabled(not locked and editable)
        set_field_state(self.confirm, "ready" if self.confirm.isEnabled() else "neutral")
        set_field_state(self.next, "ready" if self.next.isEnabled() else "neutral")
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
        if not busy and self._review_entry_pending:
            self._review_entry_pending = False
            if self.steps.currentIndex() == 2 and self._empty_review():
                self._empty_review_timer.start(0)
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
        self.review_view.set_status(
            "Outcome unconfirmed - verify the saved request before further changes"
            if self._unconfirmed
            else "Needs attention - " + str(error)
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
        self.sort_order = QComboBox()
        for caption, value in (
            ("Suggested", "suggested"),
            ("Closest date", "closest_date"),
            ("Closest amount", "closest_amount"),
        ):
            self.sort_order.addItem(caption, value)
        self.sort_order.setAccessibleName("Global bank activity order")
        self.sort_order.setToolTip(
            "Suggestions compare direction, amount and date across all results; they do not select or prove a relationship."
        )
        self.sort_order.currentIndexChanged.connect(self._search_current)
        search.addWidget(self.sort_order)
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
        self.candidates.setSortingEnabled(False)
        self.candidates.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.candidates.setMinimumHeight(105)
        self.candidates.itemSelectionChanged.connect(self._candidate_selected)
        install_original_navigation(
            self.candidates, self, self._candidate_original, profile=self.workspace.profile_path
        )
        inspector = QSplitter(Qt.Horizontal)
        inspector.addWidget(self.candidates)
        self.candidate_details = QPlainTextEdit(
            "Select a bank row to inspect source and saved dates, amounts and current ownership."
        )
        self.candidate_details.setReadOnly(True)
        self.candidate_details.setMinimumWidth(210)
        self.candidate_details.setMinimumHeight(105)
        self.candidate_details.setAccessibleName("Selected bank activity dates, amounts, current ownership and limits")
        inspector.addWidget(self.candidate_details)
        inspector.setStretchFactor(0, 3)
        inspector.setStretchFactor(1, 1)
        inspector.setChildrenCollapsible(False)
        inspector.setSizes([600, 230])
        tools = QHBoxLayout()
        self.allocate = QPushButton("Link bank activity...")
        self.allocate.clicked.connect(self._add_allocation)
        tools.addWidget(self.allocate)
        self.school = QPushButton("Record school expense...")
        self.school.setToolTip(
            "Add an authored direct-school expense allocation with category, exact amount, reference and note."
        )
        self.school.clicked.connect(self._add_school)
        tools.addWidget(self.school)
        self.related_loan = QPushButton("Include another loan activity...")
        self.related_loan.setToolTip(
            "Add another admitted loan activity explicitly; amounts are never selected automatically."
        )
        self.related_loan.clicked.connect(self._add_loan)
        tools.addWidget(self.related_loan)
        self.selected_details_button = QPushButton("Details…")
        self.selected_details_button.clicked.connect(self._selected_details)
        tools.addWidget(self.selected_details_button)
        layout.addWidget(inspector, 2)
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
        self.review_view = ReviewTables(self)
        layout.addWidget(self.review_view, 1)
        self.correct_lenders = QCheckBox(
            "Include correction of the complete saved lender interpretation for these financial choices"
        )
        self.correct_lenders.setVisible(False)
        self.correct_lenders.toggled.connect(self._lender_consent)
        layout.addWidget(self.correct_lenders)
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
        self.restart_stale = QPushButton("Discard stale draft and reload...")
        self.restart_stale.clicked.connect(self._discard_stale)
        self.restart_stale.hide()
        recovery.addWidget(self.restart_stale)
        recovery.addStretch()
        layout.addLayout(recovery)
        self.pages.addWidget(panel)
