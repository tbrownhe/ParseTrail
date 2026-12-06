"""Explicit tangible ownership, sales, losses and optional insurance evidence.

Widgets collect choices; the profile service owns eligibility, arithmetic and all
financial writes. Every dialog is one-shot and disposed by its caller.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QDate, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.asset_disposition_types import (
    AssetAttribution,
    AssetEventRequest,
    AssetReceiptSearchScope,
    AssetReceiptSelection,
)
from parsetrail.core.original_navigation import OriginalJournalRequest, OriginalRowRequest
from parsetrail.core.profile_commands import CompoundCommand, ExternalCommand, StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount
from parsetrail.gui.account_anchors import _typed_minor
from parsetrail.gui.asset_value_form import AssetValueForm, rate_text
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state, set_status
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.review_activity import ReviewActivity

KIND_LABELS = {
    "gift": "Gift received",
    "sale": "Sale",
    "gift_given": "Gift given",
    "retirement": "Discarded / retired",
    "theft": "Theft",
    "total_loss": "Total loss",
}
NONCASH_END_KINDS = {"gift_given", "retirement"}


def _label(text="", parent=None):
    result = QLabel(text, parent)
    result.setWordWrap(True)
    result.setTextFormat(Qt.PlainText)
    result.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    result.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    return result


def _day(value=None, parent=None):
    value = value or date.today()
    result = QDateEdit(QDate(value.year, value.month, value.day), parent)
    result.setDisplayFormat("yyyy-MM-dd")
    result.setCalendarPopup(True)
    return result


def _offset_day(value, days):
    return date.fromordinal(min(date.max.toordinal(), max(date.min.toordinal(), value.toordinal() + days)))


def _table(labels, name, parent=None):
    table = QTableWidget(0, len(labels), parent)
    table.setHorizontalHeaderLabels(labels)
    table.setAccessibleName(name)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(100)
    return table


def _fill(table, rows):
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            table.setItem(row, column, item)


class _AssetDialog(QDialog):
    def _setup(self, profile, preferences_paths):
        install_form_styles(self)
        self.profile_path = Path(profile)
        self.preferences_paths = preferences_paths
        self.saved = False
        self._close_requested = False
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)

    def _busy(self, pending):
        self.activity.set_message(
            "Saving confirmed changes…" if self.jobs.writing else "Reading current asset data…" if pending else ""
        )

    def _failed(self, _key, error):
        set_status(self.status, "blocked", "Saved work is retained. Review the details and retry. " + str(error))

    def reject(self):
        if self.jobs.writing:
            self._close_requested = True
            self.status.setText("Finishing the confirmed save before closing.")
            return
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_requested = True
            event.ignore()
            return
        super().closeEvent(event)


class AssetReceiptPicker(_AssetDialog):
    """Lazy, bounded candidate search; financial eligibility remains in the core."""

    def __init__(
        self,
        profile,
        parent=None,
        *,
        preferences_paths,
        kind="bank",
        event_id=None,
        reference_date=None,
        comparison_amount_minor=None,
        comparison_label="Comparison amount",
    ):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.kind, self.event_id = kind, event_id
        self.selected = None
        self.candidates = ()
        self.search_result = None
        self._page = 0
        self._reference_event_date = reference_date or date.today()
        self._comparison_initial = comparison_amount_minor
        self._comparison_basis = comparison_label if comparison_label != "Comparison amount" else "Custom"
        self.setWindowTitle("Link direct insurance payment" if kind == "loan" else "Link bank receipt")
        self.resize(1000, 650 if kind == "bank" else 520)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Choose an existing lender payment. Its principal and interest remain posted once; this records the insurer as payer."
                if kind == "loan"
                else "Choose the incoming transaction for this sale or insurance recovery. Its original amount and date are retained."
            )
        )
        self.search_scope = QWidget(self)
        scope_layout = QVBoxLayout(self.search_scope)
        scope_layout.setContentsMargins(0, 0, 0, 0)
        scope_layout.setSpacing(4)
        reference = QHBoxLayout()
        reference.addWidget(QLabel("Reference date", self))
        self.reference_date = _day(self._reference_event_date, self)
        self.reference_date.setAccessibleName("Receipt search reference date; defaults to event date")
        reference.addWidget(self.reference_date)
        self.comparison_caption = QLabel("Compare amount (USD)", self)
        reference.addWidget(self.comparison_caption)
        self.comparison = QLineEdit(self)
        self.comparison.setAccessibleName("Receipt comparison amount; ranking only")
        self.comparison.setPlaceholderText("Unknown / optional")
        self.comparison.setToolTip(
            "Editing this field changes search ranking only. It does not change agreed compensation or create payment evidence."
        )
        if comparison_amount_minor is not None:
            self.comparison.setText(_decimal(comparison_amount_minor))
        reference.addWidget(self.comparison, 1)
        scope_layout.addLayout(reference)
        window = QHBoxLayout()
        self.window_enabled = QCheckBox("Use date window", self)
        self.window_enabled.setChecked(True)
        window.addWidget(self.window_enabled)
        self.start = _day(_offset_day(self._reference_event_date, -90), self)
        self.start.setAccessibleName("First receipt search date")
        self.end = _day(_offset_day(self._reference_event_date, 90), self)
        self.end.setAccessibleName("Last receipt search date")
        window.addWidget(self.start)
        window.addWidget(QLabel("through", self))
        window.addWidget(self.end)
        self.reset_window = QPushButton("Reference ±90 days", self)
        self.reset_window.setAutoDefault(False)
        self.reset_window.clicked.connect(self._reset_window)
        window.addWidget(self.reset_window)
        window.addStretch()
        scope_layout.addLayout(window)
        self.reference_note = _label(
            "Reference date defaults to the authored event date. Comparison amount only ranks results; it is not payment evidence."
        )
        scope_layout.addWidget(self.reference_note)
        self.search_scope.setVisible(kind == "bank")
        layout.addWidget(self.search_scope)
        filters = QHBoxLayout()
        self.account = QComboBox(self)
        self.account.addItem("All eligible bank accounts", None)
        self.account.setAccessibleName("Receipt search account scope")
        self.account.setVisible(kind == "bank")
        filters.addWidget(self.account, 1)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search payment descriptions")
        self.search.setAccessibleName("Find a receipt or direct lender payment")
        filters.addWidget(self.search, 2)
        self.order = QComboBox(self)
        for label, key in (
            ("Suggested", "suggested"),
            ("Closest date", "closest_date"),
            ("Closest amount", "closest_amount"),
        ):
            self.order.addItem(label, key)
        self.order.setAccessibleName("Receipt match ordering")
        self.order.setToolTip(
            "Suggested: exact amounts first, then available matches and date/amount proximity. Without a comparison amount, available matches and date proximity. Already assigned rows remain visible for inspection."
        )
        self.order.setVisible(kind == "bank")
        filters.addWidget(self.order)
        layout.addLayout(filters)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.table = _table(
            ("Date", "Account", "Amount", "Difference", "Days", "Availability", "Description")
            if kind == "bank"
            else ("Date", "Account", "Amount", "Description"),
            "Receipt search results and availability",
            self,
        )
        self.table.horizontalHeader().setSectionResizeMode(6 if kind == "bank" else 3, QHeaderView.Stretch)
        if kind == "bank":
            self.table.horizontalHeaderItem(3).setToolTip(
                "Absolute amount difference from the comparison amount; not a fee or adjustment"
            )
            self.table.horizontalHeaderItem(4).setToolTip("Days from the reference date")
        self.table.itemSelectionChanged.connect(self._selected)
        layout.addWidget(self.table, 1)
        install_original_navigation(
            self.table,
            self,
            self._original,
            profile=profile,
            preferences_paths=preferences_paths,
            descriptions_for_index=self._descriptions,
        )
        self.status = _label("Searching available evidence…")
        layout.addWidget(self.status)
        self.candidate_details = _label("Select a row to inspect its differences and availability.")
        layout.addWidget(self.candidate_details)
        paging = QHBoxLayout()
        self.previous_page = QPushButton("Previous results", self)
        self.previous_page.setAutoDefault(False)
        self.previous_page.clicked.connect(self._previous_page)
        self.next_page = QPushButton("Next results", self)
        self.next_page.setAutoDefault(False)
        self.next_page.clicked.connect(self._next_page)
        self.owner_review = QPushButton("Open owning review…", self)
        self.owner_review.setAutoDefault(False)
        self.owner_review.setEnabled(False)
        self.owner_review.clicked.connect(self._open_owner)
        for button in (self.previous_page, self.next_page, self.owner_review):
            button.setVisible(kind == "bank")
            paging.addWidget(button)
        paging.addStretch()
        layout.addLayout(paging)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.use = buttons.addButton(
            "Link selected payment" if kind == "loan" else "Link selected receipt", QDialogButtonBox.AcceptRole
        )
        self.use.setEnabled(False)
        self.use.clicked.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self.refresh)
        for control in (self.reference_date, self.start, self.end):
            control.dateChanged.connect(self.refresh)
        self.comparison.textChanged.connect(self.refresh)
        self.window_enabled.toggled.connect(self.refresh)
        self.account.currentIndexChanged.connect(self.refresh)
        self.order.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *_args, reset_page=True):
        if reset_page:
            self._page = 0
        self.use.setEnabled(False)
        self.owner_review.setEnabled(False)
        self.previous_page.setEnabled(False)
        self.next_page.setEnabled(False)
        self.selected = None
        self.candidates = ()
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        _fill(self.table, ())
        self.status.setText("Searching current available evidence…")
        self.candidate_details.setText("Select a result after the search finishes. No previous selection is retained.")
        self.start.setEnabled(self.window_enabled.isChecked())
        self.end.setEnabled(self.window_enabled.isChecked())
        if self.kind == "bank":
            try:
                scope = self._scope()
            except ValueError as error:
                self.jobs.cancel_reads()
                self.search_result = None
                set_status(self.status, "required", str(error))
                return
            basis = self._comparison_basis if scope.target_amount_minor == self._comparison_initial else "Custom"
            self.reference_note.setText(
                f"Event date {self._reference_event_date} · Reference {scope.reference_date}. Compare {_money(scope.target_amount_minor)} · Basis: {basis.lower()}. Ranking only; agreed compensation is unchanged."
                if scope.target_amount_minor is not None
                else f"Event date {self._reference_event_date} · Reference {scope.reference_date}. Compare amount unknown; use date proximity. No payment evidence is inferred."
            )
            command = StoreCommand(
                "search_asset_receipts", (scope,), {"event_id": self.event_id, "page": self._page, "page_size": 100}
            )
        else:
            command = StoreCommand(
                "asset_receipt_candidates",
                kwargs={"kind": self.kind, "event_id": self.event_id, "text": self.search.text().strip(), "limit": 200},
            )
        self.jobs.submit(
            "candidates",
            command,
            delay=180,
        )

    def _scope(self):
        target = _typed_minor(self.comparison.text()) if self.comparison.text().strip() else None
        if target is not None and target <= 0:
            raise ValueError("Enter a comparison amount above zero, or leave it blank for Unknown.")
        start = self.start.date().toPython() if self.window_enabled.isChecked() else date.min
        end = self.end.date().toPython() if self.window_enabled.isChecked() else date.max
        if start > end:
            raise ValueError("The first search date must be on or before the last search date.")
        return AssetReceiptSearchScope(
            self.reference_date.date().toPython(),
            start,
            end,
            target,
            (self.account.currentData(),) if self.account.currentData() else (),
            self.search.text().strip(),
            self.order.currentData(),
        )

    def _reset_window(self):
        day = self.reference_date.date().toPython()
        start, end = _offset_day(day, -90), _offset_day(day, 90)
        with QSignalBlocker(self.start), QSignalBlocker(self.end), QSignalBlocker(self.window_enabled):
            self.start.setDate(QDate(start.year, start.month, start.day))
            self.end.setDate(QDate(end.year, end.month, end.day))
            self.window_enabled.setChecked(True)
        self.refresh()

    def _previous_page(self):
        if self._page > 0 and not self.jobs.pending:
            self._page -= 1
            self.refresh(reset_page=False)

    def _next_page(self):
        if self.search_result is not None and self.search_result.complete and not self.jobs.pending:
            self._page += 1
            self.refresh(reset_page=False)

    def _completed(self, _key, result):
        if self.kind == "bank":
            if result.scope != self._scope() or result.page != self._page:
                return
            self.search_result = result
            self.candidates = tuple(row.candidate for row in result.rows)
            selected_account = self.account.currentData()
            selected_account_label = self.account.currentText()
            with QSignalBlocker(self.account):
                self.account.clear()
                self.account.addItem("All eligible bank accounts", None)
                for account in result.accounts:
                    self.account.addItem(account.name, account.id)
                if selected_account is not None and self.account.findData(selected_account) < 0:
                    self.account.addItem(selected_account_label, selected_account)
                self.account.setCurrentIndex(max(0, self.account.findData(selected_account)))
            _fill(
                self.table,
                tuple(
                    (
                        str(row.candidate.accounting_date),
                        row.candidate.account_name,
                        _money(row.candidate.amount_minor),
                        _money(row.amount_gap_minor) if row.amount_gap_minor is not None else "Unknown",
                        str(row.days_difference),
                        "Available" if row.can_link else "Already assigned" if row.owner_kind else "Needs review",
                        row.candidate.description,
                    )
                    for row in result.rows
                ),
            )
            for position, row in enumerate(result.rows):
                self.table.item(position, 5).setToolTip(row.availability)
            first = result.page * result.page_size + 1 if result.rows else 0
            last = result.page * result.page_size + len(result.rows)
            window = (
                f"{result.scope.start} through {result.scope.end}" if self.window_enabled.isChecked() else "All dates"
            )
            self.status.setText(
                f"{first}–{last} of {result.total_count} matching rows · {self.order.currentText()} · {window}."
                + (" " + result.limit_note if not result.complete else "")
            )
            self.previous_page.setEnabled(result.page > 0)
            self.next_page.setEnabled(result.complete and last < result.total_count)
        else:
            self.candidates = result
            self.search_result = None
            _fill(
                self.table,
                tuple(
                    (str(row.accounting_date), row.account_name, _money(row.amount_minor), row.description)
                    for row in result
                ),
            )
            self.status.setText(
                f"{len(result)} available results · Showing at most 200; narrow the search if needed."
                if result
                else "No available saved lender payment matches. Review the lender payment first, then return. Matched or partly allocated payments require correction before insurer funding."
            )
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._selected()

    def _selected(self):
        selected = self.table.selectionModel().selectedRows()
        self.use.setEnabled(
            len(selected) == 1
            and 0 <= selected[0].row() < len(self.candidates)
            and not self.jobs.pending
            and (
                self.kind == "loan"
                or self.search_result is not None
                and self.search_result.complete
                and self.search_result.rows[selected[0].row()].can_link
            )
        )
        inspectable = len(selected) == 1 and 0 <= selected[0].row() < len(self.candidates)
        self.owner_review.setEnabled(
            self.kind == "bank"
            and inspectable
            and not self.jobs.pending
            and not self.search_result.rows[selected[0].row()].can_link
        )
        if inspectable and self.kind == "bank":
            row = self.search_result.rows[selected[0].row()]
            self.candidate_details.setText(
                f"{row.candidate.description} · {row.days_difference} days from reference · Amount difference {_money(row.amount_gap_minor) if row.amount_gap_minor is not None else 'Unknown'}. {row.availability}"
            )
        set_field_state(self.use, "ready" if self.use.isEnabled() else "neutral")

    def _original(self, index):
        item = self.candidates[index.row()]
        if item.source_row_id:
            return OriginalRowRequest(item.source_row_id, None, item.description)
        return OriginalJournalRequest(item.entry_key, item.description) if item.entry_key else None

    def _descriptions(self, index):
        return (self.candidates[index.row()].description,)

    def _accept(self):
        selected = self.table.selectionModel().selectedRows()
        if (
            self.use.isEnabled()
            and len(selected) == 1
            and 0 <= selected[0].row() < len(self.candidates)
            and not self.jobs.pending
        ):
            position = selected[0].row()
            self.selected = self.candidates[position]
            if self.jobs.close():
                self.accept()

    def _open_owner(self):
        selected = self.table.selectionModel().selectedRows()
        if len(selected) != 1 or self.jobs.pending or self.search_result is None:
            return
        row = self.search_result.rows[selected[0].row()]
        if row.can_link:
            return
        if row.owner_kind == "asset_event":
            open_asset_event(
                self.profile_path,
                self,
                preferences_paths=self.preferences_paths,
                kind="theft",
                source_row_id=row.candidate.source_row_id,
            )
        elif row.candidate.source_row_id:
            from parsetrail.core.evidence_reference import decode_source_allocation
            from parsetrail.gui.cash_activity_review import CashActivityReview

            workspace = None
            current = self.parent()
            while current is not None:
                if getattr(current, "workspace", None) is not None:
                    workspace = current.workspace
                    break
                current = current.parent()
            source = decode_source_allocation(row.candidate.source_row_id).source_sha256
            dialog = CashActivityReview(
                self.profile_path, source, self, workspace=workspace, preferences_paths=self.preferences_paths
            )
            dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
            dialog.refresh(selected_row_id=row.candidate.source_row_id)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        self.refresh()


class AssetAttributionDialog(QDialog):
    def __init__(self, receipts, assets, current=(), parent=None, *, allow_other=True):
        super().__init__(parent)
        install_form_styles(self)
        self.result_rows = None
        self._rows = list(current)
        self.setWindowTitle("Attribute proceeds or compensation (optional)")
        self.resize(720, 450)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Assign part of a receipt to an asset or describe other compensation. Unassigned money is valid; these labels create no additional financial entries."
            )
        )
        self.table = _table(("Receipt", "Asset / purpose", "Amount"), "Optional recovery allocations", self)
        layout.addWidget(self.table, 1)
        form = QFormLayout()
        self.receipt = QComboBox(self)
        for item in receipts:
            self.receipt.addItem(
                f"{item.accounting_date} · {item.account_name} · {_money(item.amount_minor)}", item.identity
            )
        form.addRow("Receipt", self.receipt)
        self.asset = QComboBox(self)
        if allow_other:
            self.asset.addItem("Other compensation", None)
        for item in assets:
            self.asset.addItem(item.name, item.id)
        form.addRow("Asset", self.asset)
        self.purpose = QLineEdit(self)
        self.purpose.setMaxLength(200)
        form.addRow("Other purpose", self.purpose)
        form.setRowVisible(self.purpose, allow_other)
        self.amount = QLineEdit(self)
        form.addRow("Amount (USD)", self.amount)
        layout.addLayout(form)
        row = QHBoxLayout()
        add = QPushButton("Add allocation", self)
        add.clicked.connect(self._add)
        remove = QPushButton("Remove selected", self)
        remove.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        layout.addLayout(row)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._receipts = {item.identity: item for item in receipts}
        self._assets = {item.id: item.name for item in assets}
        self._render()

    def _render(self):
        _fill(
            self.table,
            tuple(
                (
                    self._receipts[row.receipt_identity].account_name,
                    self._assets.get(row.asset_account_id, row.purpose),
                    _money(row.amount_minor),
                )
                for row in self._rows
            ),
        )

    def _add(self):
        try:
            amount = _typed_minor(self.amount.text())
            if amount <= 0:
                raise ValueError("Enter an allocation above zero.")
            if self.receipt.currentData() is None:
                raise ValueError("Choose a receipt.")
            if self.asset.currentData() is None and not self.purpose.text().strip():
                raise ValueError("Choose an asset or describe the other compensation.")
        except ValueError as error:
            self.status.setText(str(error))
            return
        self._rows.append(
            AssetAttribution(self.receipt.currentData(), amount, self.asset.currentData(), self.purpose.text().strip())
        )
        self.status.setText("Allocation added to this draft. Available amounts are checked before confirmation.")
        self._render()

    def _remove(self):
        row = self.table.currentRow()
        if row >= 0:
            del self._rows[row]
            self._render()

    def _accept(self):
        self.result_rows = tuple(self._rows)
        self.accept()


class AssetEventEditor(_AssetDialog):
    def __init__(
        self,
        profile,
        parent=None,
        *,
        preferences_paths,
        kind="sale",
        event_id=None,
        asset_account_id=None,
        source_row_id=None,
        receipt_kind="bank",
    ):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.event_id = event_id
        self._initial_asset = asset_account_id
        self._initial_source = source_row_id
        self._initial_receipt_kind = receipt_kind
        self._loading = True
        self._dirty = False
        self._saved_event = None
        self.snapshot = self.preview = None
        self._receipts = []
        self._attributions = ()
        self._new_asset_id = "tangible:" + uuid4().hex
        self._unconfirmed = False
        self._current_kind = kind
        self.setWindowTitle("Edit asset history" if event_id is not None else "Record asset event")
        self.resize(1000, 760)
        layout = QVBoxLayout(self)
        self.context = _label("Loading current ownership and saved history…")
        self.context.setStyleSheet("font-weight: 600")
        layout.addWidget(self.context)
        self.event_target = QComboBox(self)
        self.event_target.setAccessibleName("Choose an existing event or start a new one")
        self.event_target.addItem("Start a new event…", None)
        self.event_target.setVisible(source_row_id is not None)
        self.event_target.currentIndexChanged.connect(self._target_changed)
        layout.addWidget(self.event_target)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.tabs = QTabWidget(self)
        install_review_tabs(self.tabs.tabBar())
        layout.addWidget(self.tabs, 1)
        self._build_disposition(kind)
        self._build_receipts()
        self._build_preview()
        form = QFormLayout()
        self.reason = QLineEdit("Gift received" if kind == "gift" else "Initial Review", self)
        self.reason.setAccessibleName("Asset history review note")
        self.reason.setMaxLength(500)
        form.addRow("Review note", self.reason)
        layout.addLayout(form)
        layout.addWidget(
            _label("Use the review note for context such as Inherited, Donated, recipient or reason for retirement.")
        )
        self.status = _label()
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.review = QPushButton("Review changes", self)
        self.review.clicked.connect(self._review)
        self.confirm = QPushButton("Confirm and save", self)
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self._save)
        self.withdraw = QPushButton("Withdraw this saved event…", self)
        self.withdraw.setVisible(event_id is not None)
        self.withdraw.clicked.connect(self._withdraw)
        self.close_button = QPushButton("Close", self)
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.reject)
        for button in (self.review, self.confirm, self.withdraw):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch()
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._prepare)
        self.value_jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.value_jobs.completed.connect(self._values_completed)
        self.value_jobs.failed.connect(self._values_failed)
        self.value_jobs.busy_changed.connect(self._value_busy)
        self._value_close_requested = False
        self._discard_close_accepted = False
        self._value_timer = QTimer(self)
        self._value_timer.setSingleShot(True)
        self._value_timer.setInterval(100)
        self._value_timer.timeout.connect(self._read_values)
        self._value_scope = None
        self._dated_values = {}
        self.tabs.currentChanged.connect(self._tab_changed)
        for field in (self.name, self.new_asset_name, self.insurer, self.claim_reference, self.expected, self.reason):
            field.textChanged.connect(self._changed)
        self._default_day = self.event_date.date()
        self.event_date.dateChanged.connect(self._date_changed)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.asset.currentIndexChanged.connect(self._changed)
        self.claim_choice.currentIndexChanged.connect(self._claim_changed)
        self.claim_status.currentIndexChanged.connect(self._claim_status_changed)
        self.asset_table.itemChanged.connect(self._changed)
        self.valuation.toggled.connect(self._changed)
        for field in (self.valuation.amount, self.valuation.rate, self.valuation.reason):
            field.textChanged.connect(self._changed)
        self.valuation.value_date.dateChanged.connect(self._changed)
        self._kind_changed()
        self._load()

    def _build_disposition(self, kind):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setAlignment(Qt.AlignTop)
        form = QFormLayout()
        self.kind = QComboBox(panel)
        for key, label in KIND_LABELS.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        form.addRow("What happened", self.kind)
        self.name = QLineEdit(panel)
        self.name.setMaxLength(200)
        self.name.setPlaceholderText("For example, Watch donated or Bicycle retired")
        form.addRow("Name", self.name)
        self.event_date = _day(parent=panel)
        form.addRow("Ownership / event date", self.event_date)
        self.asset = QComboBox(panel)
        self.asset.setAccessibleName("Gift asset")
        form.addRow("Gift asset", self.asset)
        self.new_asset_name = QLineEdit(panel)
        self.new_asset_name.setPlaceholderText("Nickname for the gifted asset")
        self.new_asset_name.setMaxLength(200)
        form.addRow("New asset nickname", self.new_asset_name)
        self._asset_form = form
        layout.addLayout(form)
        self.ownership_note = _label()
        layout.addWidget(self.ownership_note)
        self.asset_table = _table(
            (
                "Include",
                "Asset",
                "End ownership on",
                "Recorded purchases",
                "Cost coverage",
                "Estimated value at end date",
            ),
            "Assets affected by this ownership end",
            panel,
        )
        self.asset_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.asset_table.itemSelectionChanged.connect(self._show_value_details)
        layout.addWidget(self.asset_table, 1)
        self.value_details = _label("Select an asset to inspect its dated estimate and base value.")
        layout.addWidget(self.value_details)
        self.valuation = AssetValueForm(panel)
        layout.addWidget(self.valuation)
        self.tabs.addTab(panel, "1  Ownership")

    def _build_receipts(self):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        self.proceeds_note = _label()
        layout.addWidget(self.proceeds_note)
        self.claim_question = QWidget(panel)
        question_layout = QHBoxLayout(self.claim_question)
        question_layout.setContentsMargins(0, 0, 0, 0)
        question_layout.addWidget(QLabel("Is there an insurance claim?", self.claim_question))
        self.claim_choice = QComboBox(self.claim_question)
        self.claim_choice.setAccessibleName("Is there an insurance claim? Required Yes or No")
        self.claim_choice.addItem("Choose Yes or No", None)
        self.claim_choice.addItem("Yes", True)
        self.claim_choice.addItem("No", False)
        question_layout.addWidget(self.claim_choice, 1)
        self.clear_claim = QPushButton("Clear claim details", self.claim_question)
        self.clear_claim.setAutoDefault(False)
        self.clear_claim.clicked.connect(self._clear_claim_details)
        question_layout.addWidget(self.clear_claim)
        layout.addWidget(self.claim_question)
        self.claim_fields = QGroupBox("Insurance claim", panel)
        form = QFormLayout(self.claim_fields)
        self.claim_status = QComboBox(self.claim_fields)
        for label, key in (("Open", "open"), ("Settled", "settled"), ("Disputed", "disputed")):
            self.claim_status.addItem(label, key)
        form.addRow("Claim status", self.claim_status)
        self.insurer, self.claim_reference, self.expected = QLineEdit(), QLineEdit(), QLineEdit()
        for field in (self.insurer, self.claim_reference):
            field.setMaxLength(200)
        self.expected.setPlaceholderText("Blank means unknown")
        form.addRow("Insurer (optional)", self.insurer)
        form.addRow("Claim reference (optional)", self.claim_reference)
        form.addRow("Agreed compensation (USD, optional)", self.expected)
        layout.addWidget(self.claim_fields)
        self.receipt_table = _table(
            ("Date", "Recipient account", "Amount", "Evidence / purpose"),
            "Linked proceeds and insurance payouts",
            panel,
        )
        self.receipt_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        install_original_navigation(
            self.receipt_table,
            self,
            self._receipt_original,
            profile=self.profile_path,
            preferences_paths=self.preferences_paths,
        )
        layout.addWidget(self.receipt_table, 1)
        actions = QHBoxLayout()
        self.bank_button = QPushButton("Link bank receipt…", panel)
        self.bank_button.clicked.connect(self._link_bank)
        self.loan_button = QPushButton("Link direct loan payment…", panel)
        self.loan_button.clicked.connect(self._link_loan)
        self.remove_receipt = QPushButton("Remove selected link", panel)
        self.remove_receipt.clicked.connect(self._remove_receipt)
        self.attribute = QPushButton("Attribute amounts (optional)…", panel)
        self.attribute.clicked.connect(self._attribute)
        for button in (self.bank_button, self.loan_button, self.remove_receipt, self.attribute):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.attribution_summary = _label()
        layout.addWidget(self.attribution_summary)
        self.tabs.addTab(panel, "2  Proceeds / claim")

    def _build_preview(self):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        self.preview_note = _label("Open this step to check the exact changes before saving.")
        layout.addWidget(self.preview_note)
        self.preview_cost_note = _label()
        self.preview_cost_note.setAccessibleName("Asset event review cost coverage")
        layout.addWidget(self.preview_cost_note)
        self.effects = _table(
            ("Change", "Account", "Date", "Amount", "Effect"), "Current to proposed asset history changes", panel
        )
        self.effects.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.effects.itemSelectionChanged.connect(self._selected_effect)
        layout.addWidget(self.effects, 1)
        self.effect_details = _label("Select a change to read its full account, date, amount and effect.")
        self.effect_details.setAccessibleName("Selected asset event change details")
        layout.addWidget(self.effect_details)
        self.tabs.addTab(panel, "3  Review changes")

    def _selected_effect(self):
        row = self.effects.currentRow()
        cells = (
            tuple(self.effects.item(row, column) for column in range(self.effects.columnCount())) if row >= 0 else ()
        )
        self.effect_details.setText(
            " · ".join(cell.text() for cell in cells)
            if cells and all(cell is not None for cell in cells)
            else "Select a change to read its full account, date, amount and effect."
        )

    def _load(self):
        self._loading = True
        commands = [
            StoreCommand("asset_events_snapshot"),
            StoreCommand("acquisition_snapshot"),
        ]
        if self._initial_source:
            commands.append(
                StoreCommand(
                    "asset_receipt_candidates",
                    kwargs={
                        "kind": self._initial_receipt_kind,
                        "event_id": self.event_id,
                        "source_row_id": self._initial_source,
                    },
                )
            )
        self.jobs.submit("snapshot", CompoundCommand("read_set", tuple(commands)))

    def _completed(self, key, result):
        if key == "snapshot":
            self._apply_snapshot(result)
        elif key == "preview":
            try:
                if result.request != self._request():
                    self._preview_timer.start()
                    return
            except ValueError:
                return
            self.preview = result
            self.status.setToolTip("")
            names = {item.id: item.name for item in self.snapshot.assets}
            names.update({item.account_id: item.account_name for item in self._receipts})
            if result.request.new_asset is not None:
                names[result.request.new_asset.id] = result.request.new_asset.name
            _fill(
                self.effects,
                tuple(
                    (
                        {
                            "reverse_prior": "Undo prior review entry",
                            "unlink_receipt": "Remove receipt link",
                            "unlink_insurer": "Remove insurer funding",
                            "restore_holding": "Restore ownership",
                            "receipt": "Record receipt",
                            "reuse": "Keep existing entry",
                            "ownership": "Record gift ownership",
                            "disposition": "End ownership",
                            "claim_choice": "Insurance claim answer",
                        }.get(effect.action, effect.action.replace("_", " ")),
                        getattr(effect, "account_name", None) or names.get(effect.account_id, effect.account_id or "—"),
                        str(effect.accounting_date),
                        _money(effect.amount_minor) if effect.amount_minor not in (None, 0) else "No monetary entry",
                        effect.description,
                    )
                    for effect in result.effects
                ),
            )
            self.preview_note.setText(
                "Accounting corrections undo prior review entries; they do not record new real-world payments. Existing lender payments marked as reused stay unchanged."
                if any(
                    effect.action in {"reverse_prior", "unlink_receipt", "unlink_insurer"} for effect in result.effects
                )
                else "Review these exact changes. Existing payments shown as reused are not posted a second time."
            )
            if result.request.kind in NONCASH_END_KINDS:
                self.preview_note.setText(
                    KIND_LABELS[result.request.kind]
                    + " · Proceeds: Not applicable. Loans remain unchanged; no extra purchase-budget expense is recorded. "
                    + self.preview_note.text()
                )
            unknown_cost = tuple(
                dict.fromkeys(
                    effect.account_name or names.get(effect.account_id, effect.account_id)
                    for effect in result.effects
                    if "complete cost unknown" in effect.description
                )
            )
            cost_note = "Recorded carrying amounts are separate from current value."
            if unknown_cost:
                cost_note += " Complete cost unknown: " + "; ".join(
                    name if len(name) <= 64 else name[:61] + "…" for name in unknown_cost[:3]
                )
                if len(unknown_cost) > 3:
                    cost_note += f"; and {len(unknown_cost) - 3} more (select changes below for full details)"
                cost_note += "."
            self.preview_cost_note.setText(cost_note if result.request.kind != "gift" else "")
            self.preview_cost_note.setToolTip(
                "Complete cost unknown: " + "; ".join(unknown_cost) if unknown_cost else ""
            )
            if self.effects.rowCount():
                self.effects.selectRow(0)
            self._selected_effect()
            self.confirm.setEnabled(True)
            set_field_state(self.confirm, "ready")
            set_status(self.status, "ready", "Ready to confirm this exact set of changes.")
        elif key in {"save", "withdraw"}:
            request = self.preview.request if self.preview is not None else None
            self.saved = True
            self.status.setToolTip("")
            self._dirty = False
            self._unconfirmed = False
            self.event_id = result.event_id
            self._initial_source = None
            self.preview = None
            self.confirm.setEnabled(False)
            message = (
                "Event withdrawn. Prior holding facts apply again; history is retained. Loans and reused lender payments remain unchanged."
                if key == "withdraw"
                else "Gift received saved. Its independent value remains separate from purchase cost and cash."
                if request is not None and request.kind == "gift"
                else f"{KIND_LABELS[request.kind]} saved. Ownership ended; proceeds are not applicable. Loans remain unchanged."
                if request is not None and request.kind in NONCASH_END_KINDS
                else "Sale saved · proceeds not recorded (Unknown). Link a receipt later whenever it is available."
                if request is not None and request.kind == "sale" and not request.receipts
                else "Loss saved · No insurance claim recorded. No payout is required."
                if request is not None
                and request.kind in {"theft", "total_loss"}
                and request.has_claim is False
                and not request.receipts
                else "Changes saved. Link another receipt, return to asset history, or close this window."
            )
            set_status(self.status, "saved", message)
            self.preview_note.setText("These changes have been saved. Edit a choice to prepare a new correction.")
            set_field_state(self.close_button, "ready")
            self._saved_notice = self.status.text()
            if self._close_requested:
                QTimer.singleShot(0, self, self.reject)
            else:
                self._load()

    def _apply_snapshot(self, result):
        self._loading = True
        self.snapshot, acquisitions = result[:2]
        self._value_scope = None
        self._dated_values = {}
        if self.event_id is None and self._initial_source:
            owner = next(
                (
                    candidate
                    for candidate in self.snapshot.events
                    if candidate.status == "active"
                    and any(receipt.source_row_id == self._initial_source for receipt in candidate.receipts)
                ),
                None,
            )
            if owner is not None:
                self.event_id = owner.event_id
        self._saved_event = next((event for event in self.snapshot.events if event.event_id == self.event_id), None)
        event = self._saved_event
        wanted_kind = event.kind if event is not None else self.kind.currentData()
        allowed_kinds = (
            ("gift",)
            if event is not None and event.kind == "gift"
            else ("sale", "theft", "total_loss")
            if self._initial_source is not None
            else tuple(key for key in KIND_LABELS if key != "gift")
            if event is not None
            else tuple(KIND_LABELS)
        )
        previous = self.kind.blockSignals(True)
        self.kind.clear()
        for key in allowed_kinds:
            self.kind.addItem(KIND_LABELS[key], key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(wanted_kind)))
        self.kind.blockSignals(previous)
        self.kind.setEnabled(not (event is not None and event.kind == "gift"))
        self.kind.setToolTip(
            "Gift ownership stays distinct from an ownership end. Withdraw this gift record to correct its origin."
            if event is not None and event.kind == "gift"
            else "Ownership-end changes are checked and confirmed as explicit corrections."
        )
        accounts = self.snapshot.assets
        with_signals = self.event_target.blockSignals(True)
        self.event_target.clear()
        self.event_target.addItem("Start a new event…", None)
        for candidate in self.snapshot.events:
            target_kind = event.kind if event else self.kind.currentData()
            compatible = (
                candidate.kind == "sale" if target_kind == "sale" else candidate.kind in {"theft", "total_loss"}
            )
            if candidate.status == "active" and compatible:
                self.event_target.addItem(f"{candidate.name} · {candidate.event_date}", candidate.event_id)
        self.event_target.setCurrentIndex(max(0, self.event_target.findData(self.event_id)))
        self.event_target.blockSignals(with_signals)
        self.asset.clear()
        self.asset.addItem("Create a new tangible asset…", None)
        for account in accounts:
            self.asset.addItem(account.name, account.id)
        totals = {item.asset_account_id: item for item in acquisitions.totals}
        recorded_assets = {item.asset_account_id for item in acquisitions.acquisitions if item.status == "active"}
        gift_assets = {
            asset.account_id
            for item in self.snapshot.events
            if item.kind == "gift" and item.status == "active"
            for asset in item.assets
        }
        wanted = {item.account_id for item in event.assets} if event else {self._initial_asset}
        self.asset_table.setRowCount(len(accounts))
        for row, account in enumerate(accounts):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Checked if account.id in wanted else Qt.Unchecked)
            check.setData(Qt.UserRole, account.id)
            self.asset_table.setItem(row, 0, check)
            asset_name = QTableWidgetItem(account.name)
            asset_name.setToolTip(account.name)
            self.asset_table.setItem(row, 1, asset_name)
            effective = (
                next((item.effective_date for item in event.assets if item.account_id == account.id), None)
                if event
                else None
            )
            day = _day(
                effective or (event.event_date if event else self.event_date.date().toPython()), self.asset_table
            )
            day.setAccessibleName(f"End ownership date for {account.name}")
            day.dateChanged.connect(self._changed)
            self.asset_table.setCellWidget(row, 2, day)
            total = totals.get(account.id)
            self.asset_table.setItem(
                row,
                3,
                QTableWidgetItem(
                    _money(total.recorded_cost_minor)
                    if total is not None and account.id in recorded_assets
                    else "Not a purchase · gift"
                    if account.id in gift_assets
                    else "Unknown"
                ),
            )
            self.asset_table.setItem(
                row,
                4,
                QTableWidgetItem(
                    "Gift · cost unknown"
                    if account.id in gift_assets and account.id not in recorded_assets
                    else "Partial / unknown"
                    if total is None or total.partial_cost or account.id not in recorded_assets
                    else "Recorded purchase"
                ),
            )
            self.asset_table.setItem(
                row, 5, QTableWidgetItem("Checking dated value…" if account.id in wanted else "Not selected")
            )
        if event:
            self.kind.setCurrentIndex(self.kind.findData(event.kind))
            self.name.setText(event.name)
            self.event_date.setDate(QDate(event.event_date.year, event.event_date.month, event.event_date.day))
            self._default_day = self.event_date.date()
            self.reason.setText(event.reason)
            self.claim_choice.setCurrentIndex(max(0, self.claim_choice.findData(event.has_claim)))
            self.claim_status.setCurrentIndex(max(0, self.claim_status.findData(event.claim_status)))
            self.insurer.setText(event.insurer)
            self.claim_reference.setText(event.claim_reference)
            self.expected.setText(
                "" if event.expected_compensation_minor is None else _decimal(event.expected_compensation_minor)
            )
            self._receipts = list(event.receipts)
            self._attributions = event.attributions
            if event.assets:
                self.asset.setCurrentIndex(max(0, self.asset.findData(event.assets[0].account_id)))
            if event.kind == "gift" and event.gift_value_minor is not None:
                self.valuation.setChecked(True)
                self.valuation.amount.setText(_decimal(event.gift_value_minor))
                self.valuation.rate.setText(
                    "" if event.gift_annual_rate_basis_points is None else _decimal(event.gift_annual_rate_basis_points)
                )
                value_day = event.gift_value_date or event.event_date
                self.valuation.value_date.setDate(QDate(value_day.year, value_day.month, value_day.day))
                self.valuation.reason.setText(event.gift_value_reason or event.reason)
        elif self._initial_asset:
            self.asset.setCurrentIndex(max(0, self.asset.findData(self._initial_asset)))
        if self._initial_source and len(result) > 2:
            found = result[2]
            if found:
                identities = {item.identity for item in self._receipts}
                self._receipts.extend(item for item in found if item.identity not in identities)
            elif not any(item.source_row_id == self._initial_source for item in self._receipts):
                self.status.setText(
                    "The selected transaction is unavailable for this event. It may already be used; choose another receipt or resolve its existing link."
                )
        self._current_kind = self.kind.currentData()
        self._kind_changed()
        self._loading = False
        self._claim_status_authored = False
        self._claim_details_cleared = False
        self._update_claim_fields()
        self._queue_values()
        self._render_receipts()
        self._dirty = False
        self.confirm.setEnabled(False)
        active = event is None or event.status == "active"
        self.withdraw.setVisible(event is not None)
        self.withdraw.setEnabled(event is not None and active)
        self.review.setEnabled(active)
        if getattr(self, "_saved_notice", None):
            set_status(self.status, "saved", self._saved_notice)
        elif event is not None and event.kind in {"theft", "total_loss"} and event.has_claim is None:
            self.context.setText(KIND_LABELS[event.kind] + " · Saved history · Claim question unanswered")
            set_status(
                self.status,
                "required",
                "The saved loss is retained. Answer Yes or No about an insurance claim before reviewing further changes. Withdrawal remains available.",
            )
        if self._initial_source and not event:
            self.tabs.setCurrentIndex(1)

    def _target_changed(self, *_args):
        if self._loading or self.jobs.pending:
            return
        if (
            self._dirty
            and QMessageBox.question(
                self,
                "Replace this unsaved draft?",
                "Load another event? Unsaved changes in this form will be discarded.",
            )
            != QMessageBox.Yes
        ):
            previous = self.event_target.blockSignals(True)
            self.event_target.setCurrentIndex(max(0, self.event_target.findData(self.event_id)))
            self.event_target.blockSignals(previous)
            return
        self.event_id = self.event_target.currentData()
        self._receipts = []
        self._attributions = ()
        if self.event_id is None:
            self._loading = True
            self.name.clear()
            self.reason.setText("Initial Review")
            self.claim_choice.setCurrentIndex(0)
            self.insurer.clear()
            self.claim_reference.clear()
            self.expected.clear()
        self._load()

    def _date_changed(self, day):
        if not self._loading:
            for row in range(self.asset_table.rowCount()):
                field = self.asset_table.cellWidget(row, 2)
                if field.date() == self._default_day:
                    field.setDate(day)
            if self.valuation.value_date.date() == self._default_day:
                self.valuation.value_date.setDate(day)
        self._default_day = day
        self._changed()

    def _kind_changed(self, *_args):
        kind = self.kind.currentData()
        if not self._loading and kind != self._current_kind and not self._approve_kind_switch(kind):
            with QSignalBlocker(self.kind):
                self.kind.setCurrentIndex(self.kind.findData(self._current_kind))
            return
        self._current_kind = kind
        gift, sale = kind == "gift", kind == "sale"
        noncash = kind in NONCASH_END_KINDS
        two_steps = gift or noncash
        loss = kind in {"theft", "total_loss"}
        self.asset_table.setVisible(not gift)
        self.value_details.setVisible(not gift)
        self._asset_form.setRowVisible(self.asset, gift)
        self._asset_form.setRowVisible(self.new_asset_name, gift and self.asset.currentData() is None)
        self.valuation.setVisible(gift)
        self.tabs.setTabVisible(1, not two_steps)
        self.tabs.setTabEnabled(1, not two_steps)
        self.tabs.setTabText(0, "1  Ownership" if gift else "1  Ownership end")
        self.tabs.setTabText(1, "2  Sale proceeds" if sale else "2  Claim & payouts")
        self.tabs.setTabText(2, "2  Review changes" if two_steps else "3  Review changes")
        self.claim_question.setVisible(loss)
        self.loan_button.setVisible(loss)
        self._update_claim_fields()
        self.bank_button.setText("Link sale receipt…" if sale else "Link bank receipt…")
        self.ownership_note.setText(
            "Records ownership without a purchase or payment. The optional value estimate does not establish purchase cost."
            if gift
            else "End ownership of the selected assets. Proceeds: Not applicable. No payment, insurance claim or extra purchase-budget expense is recorded. Loans remain unchanged. Review changes shows the recorded carrying amount removed; complete cost may remain unknown."
            if noncash
            else "End ownership of the selected assets. Their loans remain unchanged. Recorded purchases below are context; Review changes shows the exact carrying amount removed."
        )
        if not gift and self.snapshot is not None and not self.snapshot.assets:
            self.ownership_note.setText(
                "No tangible assets are recorded. Close this window and record an asset purchase or gift received first."
            )
        self.proceeds_note.setText(
            "Link sale receipts now or later. No receipt means proceeds are unknown; it does not prevent recording the sale."
            if sale
            else "Proceeds: Not applicable. This event has no payment or insurance claim."
            if two_steps
            else "Choose Yes if there is an insurance claim, or No for an uninsured loss. No payout is required for an uninsured loss."
        )
        self.context.setText(
            KIND_LABELS.get(kind, kind) + (" · Saved history" if self._saved_event else " · New draft")
        )
        self._changed()

    def _approve_kind_switch(self, kind):
        """Retain every draft choice until incompatible details are explicitly cleared."""
        no_money = kind == "gift" or kind in NONCASH_END_KINDS
        clear_claim = kind not in {"theft", "total_loss"} and (
            self.claim_choice.currentData() is not None or self._claim_has_details()
        )
        clear_receipts = tuple(row for row in self._receipts if no_money or kind == "sale" and row.kind == "loan")
        clear_attributions = bool(self._attributions) and (no_money or kind == "sale" and self._current_kind != "sale")
        clear_gift = (
            self._current_kind == "gift"
            and kind != "gift"
            and (self.valuation.isChecked() or bool(self.new_asset_name.text().strip()))
        )
        details = []
        if clear_receipts:
            details.append(f"{len(clear_receipts)} linked receipt / direct lender payment(s)")
        if clear_attributions:
            details.append("amount attributions")
        if clear_claim:
            details.append("insurance claim answer and details")
        if clear_gift:
            details.append("gift value estimate and new asset nickname")
        if not details:
            return True
        question = QMessageBox(self)
        question.setWindowTitle("Clear incompatible draft details and switch?")
        question.setText(
            f"Switch to {KIND_LABELS[kind]}? Clear these incompatible details from this draft:\n\n"
            + "\n".join("• " + detail for detail in details)
            + "\n\nSaved history changes only after Review changes and Confirm and save. Existing loan balances and payments remain unchanged."
        )
        question.setIcon(QMessageBox.Question)
        clear = question.addButton("Clear incompatible draft details and switch", QMessageBox.DestructiveRole)
        cancel = question.addButton(QMessageBox.Cancel)
        question.setDefaultButton(cancel)
        question.setEscapeButton(cancel)
        try:
            question.exec()
            accepted = question.clickedButton() is clear
        finally:
            question.deleteLater()
        if not accepted:
            return False
        previous_loading = self._loading
        self._loading = True
        self._receipts = [row for row in self._receipts if row not in clear_receipts]
        self._attributions = (
            ()
            if clear_attributions
            else tuple(
                row for row in self._attributions if all(row.receipt_identity != old.identity for old in clear_receipts)
            )
        )
        if clear_claim:
            self._clear_claim_details()
            self.claim_choice.setCurrentIndex(0)
        if clear_gift:
            self.valuation.setChecked(False)
            self.new_asset_name.clear()
        self._loading = previous_loading
        self._render_receipts()
        return True

    def _claim_changed(self, *_args):
        self._update_claim_fields()
        self._changed()

    def _claim_status_changed(self, *_args):
        if not self._loading:
            self._claim_status_authored = True
        self._changed()

    def _claim_has_details(self):
        return bool(
            self.insurer.text().strip()
            or self.claim_reference.text().strip()
            or self.expected.text().strip()
            or getattr(self, "_claim_status_authored", False)
            or self._saved_event is not None
            and self._saved_event.claim_status is not None
            and not getattr(self, "_claim_details_cleared", False)
        )

    def _update_claim_fields(self):
        loss = self.kind.currentData() in {"theft", "total_loss"}
        choice = self.claim_choice.currentData()
        details = self._claim_has_details()
        self.claim_fields.setVisible(loss and (choice is True or details))
        self.clear_claim.setVisible(loss and details)
        set_field_state(
            self.claim_choice,
            "required" if choice is None else "invalid" if choice is False and (details or self._receipts) else "ready",
        )

    def _clear_claim_details(self):
        if self.jobs.writing:
            return
        prior_loading = self._loading
        self._loading = True
        self.insurer.clear()
        self.claim_reference.clear()
        self.expected.clear()
        self.claim_status.setCurrentIndex(0)
        self._claim_status_authored = False
        self._claim_details_cleared = True
        self._loading = prior_loading
        self._claim_changed()

    def _claim_issue(self):
        if self.kind.currentData() not in {"theft", "total_loss"}:
            return None
        choice = self.claim_choice.currentData()
        if choice is None:
            return "Choose Yes or No for ‘Is there an insurance claim?’ before reviewing the changes."
        if choice is False and (self._claim_has_details() or self._receipts):
            correction = (
                "Remove the linked payouts and use Clear claim details"
                if self._receipts and self._claim_has_details()
                else "Remove the linked payouts"
                if self._receipts
                else "Use Clear claim details"
            )
            return f"No conflicts with retained insurance payouts or claim details. Choose Yes, or explicitly correct this draft: {correction}."
        return None

    def _value_dates(self):
        if self.kind.currentData() == "gift":
            return ()
        return tuple(
            (self.asset_table.item(row, 0).data(Qt.UserRole), self.asset_table.cellWidget(row, 2).date().toPython())
            for row in range(self.asset_table.rowCount())
            if self.asset_table.item(row, 0).checkState() == Qt.Checked
        )

    def _queue_values(self):
        if self._loading or not hasattr(self, "_value_timer") or self.snapshot is None:
            return
        if self._value_close_requested:
            return
        with QSignalBlocker(self.asset_table):
            for row in range(self.asset_table.rowCount()):
                chosen = self.asset_table.item(row, 0).checkState() == Qt.Checked
                key = (
                    self.asset_table.item(row, 0).data(Qt.UserRole),
                    self.asset_table.cellWidget(row, 2).date().toPython(),
                )
                if not chosen or key not in self._dated_values:
                    self.asset_table.item(row, 5).setText("Checking dated value…" if chosen else "Not selected")
                    self.asset_table.item(row, 5).setToolTip("")
        self._show_value_details()
        self._value_timer.start()

    def _read_values(self):
        if self._loading or self.snapshot is None or self.jobs.writing:
            return
        dates = self._value_dates()
        scope = (self.snapshot.version, dates)
        if scope == self._value_scope:
            return
        self._value_scope = scope
        with QSignalBlocker(self.asset_table):
            for row in range(self.asset_table.rowCount()):
                chosen = self.asset_table.item(row, 0).checkState() == Qt.Checked
                self.asset_table.item(row, 5).setText("Checking dated value…" if chosen else "Not selected")
                self.asset_table.item(row, 5).setToolTip("")
        self._dated_values = {}
        self._show_value_details()
        if not dates:
            self.value_jobs.cancel_reads()
            return
        self.value_jobs.submit(scope, StoreCommand("asset_disposition_values", (dates,)))

    def _values_completed(self, scope, points):
        if self.snapshot is None or scope != (self.snapshot.version, self._value_dates()):
            return
        self._dated_values = {(point.account_id, point.as_of): point for point in points}
        with QSignalBlocker(self.asset_table):
            for row in range(self.asset_table.rowCount()):
                key = (
                    self.asset_table.item(row, 0).data(Qt.UserRole),
                    self.asset_table.cellWidget(row, 2).date().toPython(),
                )
                point = self._dated_values.get(key)
                if point is None:
                    continue
                item = self.asset_table.item(row, 5)
                item.setText(_money(point.estimated_minor) if point.estimated_minor is not None else "Unknown")
                item.setToolTip(self._value_description(point))
        self._show_value_details()

    @staticmethod
    def _value_description(point):
        value = _money(point.estimated_minor) if point.estimated_minor is not None else "Unknown"
        base = (
            f"Base value {_money(point.entered_minor)} on {point.value_date}; annual change {rate_text(point.annual_rate_basis_points)}."
            if point.value_date is not None and point.entered_minor is not None
            else "No eligible independent base value is available."
        )
        return f"Estimated at {point.as_of}: {value}. {base} {point.qualification.replace('_', ' ')}"

    def _show_value_details(self):
        row = self.asset_table.currentRow()
        if row < 0 or self.asset_table.item(row, 0) is None:
            self.value_details.setText("Select an asset to inspect its dated estimate and base value.")
            return
        key = self.asset_table.item(row, 0).data(Qt.UserRole), self.asset_table.cellWidget(row, 2).date().toPython()
        point = self._dated_values.get(key) if hasattr(self, "_dated_values") else None
        self.value_details.setText(
            self.asset_table.item(row, 1).text()
            + " · "
            + (
                self._value_description(point)
                if point is not None
                else f"Calculating the independent value at {key[1]}…"
                if self.asset_table.item(row, 0).checkState() == Qt.Checked
                else "Select Include for this asset; its estimate will be calculated at the selected end date."
            )
        )

    def _values_failed(self, scope, error):
        if scope != self._value_scope:
            return
        self._value_scope = None
        with QSignalBlocker(self.asset_table):
            for row in range(self.asset_table.rowCount()):
                if self.asset_table.item(row, 0).checkState() == Qt.Checked:
                    self.asset_table.item(row, 5).setText("Unknown · unavailable")
                    self.asset_table.item(row, 5).setToolTip(str(error))
        self.value_details.setText(
            "Dated estimates could not be loaded. Your choices remain; change a date or reopen the event to retry."
        )

    def _value_busy(self, pending):
        if not pending and self._value_close_requested:
            QTimer.singleShot(0, self, self._finish_value_close)

    def _finish_value_close(self):
        if self.value_jobs.pending:
            return
        self.value_jobs.close()
        self._value_close_requested = False
        super().reject()

    def _changed(self, *_args):
        if self._loading:
            return
        self.status.setToolTip("")
        self._dirty = True
        self._saved_notice = None
        self.preview = None
        self.confirm.setEnabled(False)
        self.context.setText(
            KIND_LABELS.get(self.kind.currentData(), self.kind.currentText())
            + (" · Unsaved correction" if self._saved_event is not None else " · Unsaved draft")
        )
        set_status(
            self.status,
            "ready",
            "Unsaved correction. Review the changes before confirming; saved history has not changed."
            if self._saved_event is not None
            else "Unsaved draft. Review the changes before confirming.",
        )
        self.preview_note.setText("Choices changed. Review changes will prepare the current exact effects.")
        self.preview_cost_note.clear()
        _fill(self.effects, ())
        self._selected_effect()
        set_field_state(self.close_button, "neutral")
        set_field_state(self.review, "ready")
        self._asset_form.setRowVisible(
            self.new_asset_name, self.kind.currentData() == "gift" and self.asset.currentData() is None
        )
        self.valuation.update_cues()
        set_field_state(self.new_asset_name, "ready" if self.new_asset_name.text().strip() else "required")
        set_field_state(self.kind, "ready")
        set_field_state(self.event_date, "ready")
        set_field_state(self.name, "ready" if self.name.text().strip() else "required")
        set_field_state(self.reason, "ready" if self.reason.text().strip() else "required")
        self._update_totals()
        self._update_claim_fields()
        self._queue_values()
        if self.tabs.currentIndex() == 2 and not self.jobs.writing:
            self._preview_timer.start()

    def _request(self):
        kind = self.kind.currentData()
        gift = kind == "gift"
        if not self.name.text().strip():
            raise ValueError("Name this asset event.")
        if not self.reason.text().strip():
            raise ValueError("Enter a review note explaining this change.")
        if kind in NONCASH_END_KINDS and (
            self._receipts
            or self._attributions
            or self.claim_choice.currentData() is not None
            or self._claim_has_details()
        ):
            raise ValueError(
                "Remove incompatible receipts, attributions and claim details before reviewing this ownership end."
            )
        new_asset = None
        if gift:
            account_id = self.asset.currentData()
            if account_id is None:
                if not self.new_asset_name.text().strip():
                    raise ValueError("Enter a nickname for the gifted asset.")
                new_asset = FinancialAccount(
                    self._new_asset_id, self.new_asset_name.text().strip(), "asset", None, product_type="tangible_asset"
                )
                account_ids = ()
            else:
                account_ids = (account_id,)
            point = self.valuation.proposal()
        else:
            account_ids = tuple(
                self.asset_table.item(row, 0).data(Qt.UserRole)
                for row in range(self.asset_table.rowCount())
                if self.asset_table.item(row, 0).checkState() == Qt.Checked
            )
            point = None
            if not account_ids and kind in NONCASH_END_KINDS:
                raise ValueError("Choose an affected tangible asset to end ownership.")
            if not account_ids and not self._receipts:
                raise ValueError("Choose an affected asset or link a receipt. A receipt alone does not end ownership.")
        has_claim = self.claim_choice.currentData() if kind in {"theft", "total_loss"} else None
        issue = self._claim_issue()
        if issue:
            raise ValueError(issue)
        claim_details = kind in {"theft", "total_loss"} and (has_claim is True or self._claim_has_details())
        expected = _typed_minor(self.expected.text()) if claim_details and self.expected.text().strip() else None
        return AssetEventRequest(
            kind=kind,
            name=self.name.text().strip(),
            event_date=self.event_date.date().toPython(),
            reason=self.reason.text().strip(),
            asset_account_ids=account_ids,
            event_id=self.event_id,
            expected_version=self._saved_event.version if self._saved_event else None,
            has_claim=has_claim,
            claim_status=self.claim_status.currentData() if claim_details else None,
            insurer=self.insurer.text().strip() if claim_details else "",
            claim_reference=self.claim_reference.text().strip() if claim_details else "",
            expected_compensation_minor=expected,
            receipts=tuple(AssetReceiptSelection(row.kind, row.identity) for row in self._receipts) if not gift else (),
            attributions=self._attributions if not gift else (),
            gift_value_minor=point.amount_minor if point else None,
            gift_annual_rate_basis_points=point.annual_rate_basis_points if point else None,
            gift_value_date=point.value_date if point else None,
            gift_value_reason=point.reason if point else "",
            new_asset=new_asset,
            disposition_dates=tuple(
                (self.asset_table.item(row, 0).data(Qt.UserRole), self.asset_table.cellWidget(row, 2).date().toPython())
                for row in range(self.asset_table.rowCount())
                if self.asset_table.item(row, 0).checkState() == Qt.Checked
            )
            if not gift
            else (),
        )

    def _tab_changed(self, position):
        if position == 2 and not self._loading:
            self._prepare()

    def _review(self):
        self.tabs.setCurrentIndex(2)
        if self.tabs.currentIndex() == 2:
            self._prepare()

    def _prepare(self):
        if self._loading or self.jobs.writing or self._unconfirmed:
            return
        self._preview_timer.stop()
        self.preview = None
        self.confirm.setEnabled(False)
        issue = self._claim_issue()
        if issue:
            self.tabs.setCurrentIndex(1)
            self.claim_choice.setFocus()
            self._update_claim_fields()
            set_status(self.status, "required", issue)
            self.preview_note.setText(issue)
            _fill(self.effects, ())
            return
        try:
            request = self._request()
        except ValueError as error:
            self.preview_note.setText(str(error))
            set_status(self.status, "required", str(error))
            _fill(self.effects, ())
            return
        self.preview_note.setText("Checking the proposed changes against saved ownership and transaction links…")
        self.jobs.submit("preview", StoreCommand("preview_asset_event", (request,)))

    def _save(self):
        if self.preview is None or self.jobs.pending or self._unconfirmed:
            return
        self._preview_timer.stop()
        self.confirm.setEnabled(False)
        self.jobs.submit("save", StoreCommand("confirm_asset_event", (self.preview,)), write=True)

    def _withdraw(self):
        if self._saved_event is None or self.jobs.pending:
            return
        reason, accepted = QInputDialog.getText(
            self, "Withdraw saved asset event", "Reason for withdrawal (history is retained)"
        )
        if not accepted or not reason.strip():
            return
        if (
            QMessageBox.question(
                self,
                "Confirm withdrawal",
                "Withdraw this event and reverse only its own financial entries? For an ownership end, this restores the prior holding, subject to its original facts and dependent links. Loans and reused lender payments stay unchanged.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        self.jobs.submit(
            "withdraw",
            StoreCommand(
                "withdraw_asset_event", (self._saved_event.event_id, self._saved_event.version, reason.strip())
            ),
            write=True,
        )

    def _link_bank(self):
        self._link("bank")

    def _link_loan(self):
        self._link("loan")

    def _link(self, kind):
        if self.jobs.pending:
            return
        comparison, comparison_label = None, "Comparison amount"
        if self.kind.currentData() in {"theft", "total_loss"} and self.expected.text().strip():
            try:
                agreed = _typed_minor(self.expected.text())
            except ValueError:
                pass
            else:
                linked = sum(item.amount_minor for item in self._receipts)
                if agreed > 0:
                    comparison = agreed - linked if linked and agreed > linked else agreed
                    comparison_label = (
                        "Remaining agreed compensation" if linked and agreed > linked else "Agreed compensation"
                    )
        dialog = AssetReceiptPicker(
            self.profile_path,
            self,
            preferences_paths=self.preferences_paths,
            kind=kind,
            event_id=self.event_id,
            reference_date=self.event_date.date().toPython(),
            comparison_amount_minor=comparison,
            comparison_label=comparison_label,
        )
        try:
            if dialog.exec() == QDialog.Accepted and dialog.selected is not None:
                candidate = dialog.selected
                if candidate.identity not in {item.identity for item in self._receipts}:
                    self._receipts.append(candidate)
                    self._render_receipts()
                    self._changed()
        finally:
            dialog.deleteLater()

    def _render_receipts(self):
        _fill(
            self.receipt_table,
            tuple(
                (
                    str(item.accounting_date),
                    item.account_name,
                    _money(item.amount_minor),
                    "Existing lender payment reused · " + item.description if item.kind == "loan" else item.description,
                )
                for item in self._receipts
            ),
        )
        self._update_totals()
        self.attribute.setEnabled(bool(self._receipts))

    def _update_totals(self):
        total = sum(item.amount_minor for item in self._receipts)
        unassigned = total - sum(item.amount_minor for item in self._attributions)
        message = f"Accounted receipts / payments: {_money(total)} · Unassigned: {_money(unassigned)}. Unassigned amounts are valid."
        if (
            self.kind.currentData() not in {"gift", "sale"}
            and self.claim_choice.currentData() is True
            and self.expected.text().strip()
        ):
            try:
                expected = _typed_minor(self.expected.text())
            except ValueError:
                pass
            else:
                message += f" Agreed compensation: {_money(expected)} · Difference from actual payments: {_money(expected - total)}."
        self.attribution_summary.setText(message)

    def _remove_receipt(self):
        position = self.receipt_table.currentRow()
        if position >= 0:
            removed = self._receipts.pop(position)
            self._attributions = tuple(row for row in self._attributions if row.receipt_identity != removed.identity)
            self._render_receipts()
            self._changed()

    def _attribute(self):
        if not self._receipts or self.jobs.pending:
            return
        selected_ids = {
            self.asset_table.item(row, 0).data(Qt.UserRole)
            for row in range(self.asset_table.rowCount())
            if self.asset_table.item(row, 0).checkState() == Qt.Checked
        }
        assets = tuple(asset for asset in self.snapshot.assets if asset.id in selected_ids)
        dialog = AssetAttributionDialog(
            self._receipts, assets, self._attributions, self, allow_other=self.kind.currentData() != "sale"
        )
        try:
            if dialog.exec() == QDialog.Accepted:
                self._attributions = dialog.result_rows
                self._render_receipts()
                self._changed()
        finally:
            dialog.deleteLater()

    def _receipt_original(self, index):
        item = self._receipts[index.row()]
        return (
            OriginalRowRequest(item.source_row_id, None, item.description)
            if item.source_row_id
            else OriginalJournalRequest(item.entry_key, item.description)
            if item.entry_key
            else None
        )

    def _busy(self, pending):
        super()._busy(pending)
        self.tabs.setEnabled(not self.jobs.writing and not self._loading)
        self.reason.setEnabled(not self.jobs.writing)
        active = self._saved_event is None or self._saved_event.status == "active"
        self.review.setEnabled(not pending and self.snapshot is not None and not self._unconfirmed and active)
        self.confirm.setEnabled(not pending and self.preview is not None and not self._unconfirmed)
        self.withdraw.setEnabled(
            not pending
            and self._saved_event is not None
            and self._saved_event.status == "active"
            and not self._unconfirmed
        )

    def _failed(self, key, error):
        self.preview = None
        self.confirm.setEnabled(False)
        self.status.setToolTip(str(error))
        if isinstance(error, ProfileCommitUncertain):
            self._unconfirmed = True
            self.review.setEnabled(False)
            set_status(
                self.status,
                "blocked",
                "The save outcome is unconfirmed. Close and reopen asset history to reconcile saved work before trying again.",
            )
        else:
            explanation = {
                "profile_command_stale": "Saved profile data changed after this review. Close and reopen this event to load current history before reviewing again.",
                "asset_event_changed_since_preview": "Saved asset history changed after this review. Close and reopen this event to load current history before reviewing again.",
                "asset_event_changed_since_selection": "This saved event changed after it was opened. Close and reopen it to load current history before reviewing again.",
                "asset_ownership_already_recorded": "Ownership is already recorded for this asset at these dates. Open asset history to correct or withdraw the existing event.",
                "asset_disposition_has_later_postings": "Later financial entries depend on this holding. Review those entries before changing its ownership end.",
            }.get(str(error), str(error))
            set_status(self.status, "blocked", "Changes were not confirmed. Saved work is retained. " + explanation)
        if key == "preview":
            self.preview_note.setText(self.status.text())

    def reject(self):
        if self.jobs.writing:
            super().reject()
            return
        if (
            self._dirty
            and not self._discard_close_accepted
            and QMessageBox.question(
                self,
                "Discard unsaved asset changes?",
                "Close without saving these changes? Existing saved history will remain.",
            )
            != QMessageBox.Yes
        ):
            return
        self._discard_close_accepted = True
        self._preview_timer.stop()
        self._value_timer.stop()
        if self.value_jobs.pending:
            self._value_close_requested = True
            self.value_jobs.cancel_reads()
            self.tabs.setEnabled(False)
            self.confirm.setEnabled(False)
            self.review.setEnabled(False)
            self.close_button.setEnabled(False)
            self.status.setText("Finishing the dated value inspection before closing.")
            return
        self._finish_value_close()

    def closeEvent(self, event):
        event.ignore()
        self.reject()


def _decimal(minor):
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    return f"{sign}{whole}.{cents:02d}"


class AssetHistory(_AssetDialog):
    def __init__(self, profile, parent=None, *, preferences_paths, asset_account_id=None):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.asset_account_id = asset_account_id
        self.snapshot = None
        self.events = ()
        self.setWindowTitle("Asset history")
        self.resize(1000, 650)
        layout = QVBoxLayout(self)
        self.summary = _label(
            "Read gifts received, ownership ends and optional insurance claims. Purchases and financing remain in their original history."
        )
        layout.addWidget(self.summary)
        self.scope = QComboBox(self)
        self.scope.setAccessibleName("Asset history account scope")
        self.scope.addItem("All tangible assets and receipt-only events", None)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        layout.addWidget(self.scope)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        actions = QHBoxLayout()
        self.record_event = QPushButton("Record event…", self)
        self.record_event.setAccessibleName("Record asset event")
        self.record_menu = QMenu(self.record_event)
        for key, label in KIND_LABELS.items():
            action = self.record_menu.addAction(label)
            action.setData(key)
            action.triggered.connect(self._record_event)
        self.record_event.setMenu(self.record_menu)
        self.reload = QPushButton("Refresh", self)
        self.reload.clicked.connect(self.refresh)
        for button in (self.record_event, self.reload):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.table = _table(
            ("Date", "Event", "Kind", "Assets", "Accounted proceeds", "Claim", "State"), "Saved asset history", self
        )
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.itemDoubleClicked.connect(self._open)
        layout.addWidget(self.table, 1)
        self.details = _label()
        self.details.setMinimumHeight(70)
        layout.addWidget(self.details)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.open = buttons.addButton("View / edit selected event…", QDialogButtonBox.ActionRole)
        self.open.clicked.connect(self._open)
        self.open.setEnabled(False)
        self.open.setAutoDefault(False)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Close).setAutoDefault(False)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self):
        self.jobs.submit("snapshot", StoreCommand("asset_events_snapshot"))

    def _completed(self, _key, snapshot):
        self.snapshot = snapshot
        blocked = self.scope.blockSignals(True)
        selected = self.scope.currentData() if self.scope.count() > 1 else self.asset_account_id
        self.scope.clear()
        self.scope.addItem("All tangible assets and receipt-only events", None)
        for asset in snapshot.assets:
            self.scope.addItem(asset.name, asset.id)
        self.scope.setCurrentIndex(max(0, self.scope.findData(selected)))
        self.scope.blockSignals(blocked)
        self._scope_changed()

    def _scope_changed(self, *_args):
        if self.snapshot is None:
            return
        self.asset_account_id = self.scope.currentData()
        self.events = tuple(
            event
            for event in self.snapshot.events
            if self.asset_account_id is None or any(asset.account_id == self.asset_account_id for asset in event.assets)
        )
        _fill(
            self.table,
            tuple(
                (
                    str(event.event_date),
                    event.name,
                    KIND_LABELS[event.kind],
                    ", ".join(asset.account_name for asset in event.assets) or "Not identified",
                    _money(event.proceeds_minor)
                    if event.receipts
                    else "Not applicable"
                    if event.kind == "gift" or event.kind in NONCASH_END_KINDS
                    else "Unknown / none recorded",
                    "Unanswered"
                    if event.kind in {"theft", "total_loss"} and event.has_claim is None
                    else "No claim"
                    if event.kind in {"theft", "total_loss"} and event.has_claim is False
                    else event.claim_status.title()
                    if event.claim_status
                    else "Yes · status unknown"
                    if event.kind in {"theft", "total_loss"}
                    else "—",
                    "Recorded" if event.status == "active" else event.status.title(),
                )
                for event in self.events
            ),
        )
        self.status.setText(
            f"{len(self.events)} saved events · Gift values are independent estimates. Ownership ends leave loans unchanged."
        )
        if self.events:
            self.table.selectRow(0)
        self._selected()

    def _selected(self):
        position = self.table.currentRow()
        self.open.setEnabled(position >= 0 and not self.jobs.pending)
        if position < 0:
            self.details.clear()
            return
        event = self.events[position]
        if event.kind == "gift":
            value = (
                "Value unknown"
                if event.gift_value_minor is None
                else f"Independent value {_money(event.gift_value_minor)} as of {event.gift_value_date or event.event_date}"
            )
            self.details.setText(
                f"Gift received on {event.event_date} · {value}. No purchase or payment was posted.\n{event.reason}"
            )
            return
        recorded = ", ".join(
            f"{asset.account_name}: {_money(asset.carrying_minor)} · {'complete recorded cost' if asset.cost_complete else 'complete cost unknown'}"
            for asset in event.assets
        )
        if event.kind in NONCASH_END_KINDS:
            self.details.setText(
                f"{KIND_LABELS[event.kind]} · {recorded}\n{event.reason}\n"
                "Proceeds: Not applicable. No payment, insurance claim or extra purchase-budget expense was recorded. Loans remain unchanged."
            )
            return
        self.details.setText(
            f"{recorded or 'No asset ownership change recorded.'}\n{event.reason}\n{len(event.receipts)} actual receipts / direct lender payments · {_money(event.unassigned_minor)} not assigned to an asset or compensation purpose."
        )

    def _edit(self, kind, event_id=None):
        if self.jobs.pending:
            return
        dialog = AssetEventEditor(
            self.profile_path,
            self,
            preferences_paths=self.preferences_paths,
            kind=kind,
            event_id=event_id,
            asset_account_id=self.asset_account_id,
        )
        try:
            dialog.exec()
            self.saved = self.saved or dialog.saved
        finally:
            dialog.deleteLater()
        self.refresh()

    def _record_event(self):
        self._edit(self.sender().data())

    def _open(self, *_args):
        position = self.table.currentRow()
        if position >= 0:
            event = self.events[position]
            self._edit(event.kind, event.event_id)


class EstimatedNetWorth(_AssetDialog):
    def __init__(self, profile, parent=None, *, preferences_paths, as_of=None):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.snapshot = None
        self.setWindowTitle("Estimated net worth")
        self.resize(1000, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Owned tangible estimates replace their recorded cost here; they are counted once. Other accounts use qualified journal positions. This does not change the books."
            )
        )
        row = QHBoxLayout()
        row.addWidget(QLabel("As of", self))
        self.as_of = _day(as_of, self)
        row.addWidget(self.as_of)
        self.refresh_button = QPushButton("Refresh estimate", self)
        self.refresh_button.clicked.connect(self.refresh)
        row.addWidget(self.refresh_button)
        row.addStretch()
        layout.addLayout(row)
        self.summary = _label()
        self.summary.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(self.summary)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.table = _table(
            ("Account / asset", "Included amount", "Basis", "Qualification"),
            "Estimated net worth inputs and unknown values",
            self,
        )
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.export_button = buttons.addButton("Export this estimate…", QDialogButtonBox.ActionRole)
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.as_of.dateChanged.connect(self._invalidate_date)
        self.refresh()

    def refresh(self):
        self.snapshot = None
        self.export_button.setEnabled(False)
        self.summary.setText("Reading estimated net worth…")
        _fill(self.table, ())
        self.jobs.submit(
            "snapshot", StoreCommand("estimated_net_worth_snapshot", kwargs={"as_of": self.as_of.date().toPython()})
        )

    def _invalidate_date(self, *_args):
        self.snapshot = None
        self.export_button.setEnabled(False)
        self.summary.setText("Date changed · refresh the estimate")
        self.status.setText("Refresh to read values at the selected date.")
        _fill(self.table, ())

    def _completed(self, key, snapshot):
        if key == "export":
            self.status.setText(
                "The displayed estimate was exported. Its date, qualifications and unknown values are retained."
            )
            self.export_button.setEnabled(self.snapshot is not None)
            return
        if snapshot.as_of != self.as_of.date().toPython():
            return
        self.snapshot = snapshot
        self.export_button.setEnabled(True)
        self.summary.setText(
            ("Estimated net worth" if snapshot.complete else "Known subtotal · incomplete estimate")
            + f": {_money(snapshot.known_total_minor)}"
        )
        _fill(
            self.table,
            tuple(
                (
                    row.account_name,
                    "Unknown" if row.amount_minor is None else _money(row.amount_minor),
                    row.basis.replace("_", " "),
                    row.qualification.replace("_", " "),
                )
                for row in snapshot.rows
            ),
        )
        self.status.setText(
            f"As of {snapshot.as_of} · All profile accounts · Owned tangible estimates {_money(snapshot.tangible_total_minor)} · {len(snapshot.unknown_account_ids)} accounts / assets with unknown amounts. Missing values are not zero."
            + (
                " Coverage, pending activity or valuation limits prevent a complete estimate; see each row's qualifications."
                if not snapshot.complete
                else ""
            )
        )

    def _export(self):
        if self.snapshot is None or self.jobs.pending:
            return
        destination, _selected = QFileDialog.getSaveFileName(
            self,
            "Export displayed net-worth estimate",
            str(self.profile_path.with_name(f"estimated-net-worth-{self.snapshot.as_of}.xlsx")),
            "Excel workbooks (*.xlsx)",
        )
        if not destination:
            return
        path = Path(destination)
        if not path.suffix:
            path = path.with_suffix(".xlsx")
        self.export_button.setEnabled(False)
        self.jobs.submit(
            "export", ExternalCommand("export_estimated_net_worth", (self.snapshot, path)), write=True, connection=False
        )

    def _busy(self, pending):
        super()._busy(pending)
        self.as_of.setEnabled(not self.jobs.writing)
        self.refresh_button.setEnabled(not pending)
        self.export_button.setEnabled(not pending and self.snapshot is not None)
        if self.jobs.writing:
            self.activity.set_message("Exporting the displayed estimate…")


def open_asset_event(
    profile,
    parent,
    *,
    preferences_paths,
    kind=None,
    event_id=None,
    asset_account_id=None,
    source_row_id=None,
    receipt_kind="bank",
):
    """Open a finite event editor or shared history; return whether saved work changed."""
    dialog = (
        AssetHistory(profile, parent, preferences_paths=preferences_paths, asset_account_id=asset_account_id)
        if kind is None and event_id is None
        else AssetEventEditor(
            profile,
            parent,
            preferences_paths=preferences_paths,
            kind=kind or "sale",
            event_id=event_id,
            asset_account_id=asset_account_id,
            source_row_id=source_row_id,
            receipt_kind=receipt_kind,
        )
    )
    try:
        dialog.exec()
        return dialog.saved
    finally:
        dialog.deleteLater()
