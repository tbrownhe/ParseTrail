"""Explicit expense review for negative card activity and accounting-date corrections."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
)

from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.core.v2_profile_store import CardPurchaseReviewRow
from parsetrail.core.v2_workspace import V2Workspace
from parsetrail.gui.v2_cash_activity_review import (
    PURPOSE_ASSERTIONS,
    PURPOSE_KINDS,
    PURPOSE_LABELS,
    _category_labels,
    _interpretation_effects,
    _money,
    _purpose_effects,
)
from parsetrail.gui.v2_ordinary_review import OrdinaryReviewMixin
from parsetrail.gui.v2_preferences_request import update_preference
from parsetrail.gui.v2_review_columns import ReviewTagCells
from parsetrail.gui.v2_review_navigation import (
    ReviewNavigation,
    StagedRowPresentation,
    review_status_label,
    tracking_scope_label,
)


class _CardRowsModel(ReviewTagCells, QAbstractTableModel):
    set_staged = StagedRowPresentation.set_staged
    staged_data = StagedRowPresentation.staged_data
    COLUMN_IDS = (
        "date",
        "posting_date",
        "description",
        "source_amount",
        "account",
        "state",
        "review_choice",
        "tags",
        "kind",
        "source_date",
    )
    HEADERS = (
        "Date (source)",
        "Posting candidate",
        "Description",
        "Source amount",
        "Account",
        "Review state",
        "Review choice",
        "Tags",
        "Transaction kind",
        "Source date",
    )

    def __init__(self, rows: tuple[CardPurchaseReviewRow, ...], parent=None, *, register_mode=False):
        super().__init__(parent)
        self.rows = rows
        self.register_mode = register_mode
        self.owners = {}
        if register_mode:
            self.HEADERS = ("Transaction date", "Source posting date", *self.HEADERS[2:])

    def replace(self, rows: tuple[CardPurchaseReviewRow, ...]) -> None:
        self._resetting = True
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()
        self._resetting = False

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:
        return len(self.rows)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:
        return len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return self.column_help(section, role) if orientation == Qt.Horizontal else None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        identifier = self.COLUMN_IDS[index.column()]
        if identifier == "source_amount" and role == Qt.TextAlignmentRole:
            return Qt.AlignRight | Qt.AlignVCenter
        if identifier == "tags":
            return self.tag_data((row.row_id,), role)
        if identifier in {"kind", "source_date"}:
            value = ("Register" if self.register_mode else "Card") if identifier == "kind" else row.source_date
            return (
                value
                if role == Qt.UserRole
                else value or "Unknown"
                if role in {Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole}
                else None
            )
        handled, value = self.staged_data(index, role, row)
        if handled:
            return value
        if role not in {Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole, Qt.UserRole}:
            return None
        if role == Qt.UserRole:
            return (
                (row.transaction_date.isoformat() if row.transaction_date else None)
                if self.register_mode
                else row.source_date,
                row.posting_date if self.register_mode else row.posting_candidate,
                (row.description or "").casefold(),
                row.amount_minor,
                (row.financial_account or "").casefold(),
                row.status,
                row.purpose or "",
            )[index.column()]
        if identifier == "review_choice" and row.row_id in getattr(self, "asset_choices", {}):
            return PURPOSE_LABELS.get(row.purpose, "Asset review") + " · " + self.asset_choices[row.row_id]
        candidate = (row.posting_date if self.register_mode else row.posting_candidate) or "Unavailable"
        provenance = row.posting_date_provenance if self.register_mode else row.date_provenance
        if provenance == "assumed":
            candidate += " (assumed)"
        elif provenance == "derived":
            candidate += " (derived)"
        values = (
            (row.transaction_date.isoformat() if row.transaction_date else "Unknown")
            if self.register_mode
            else row.source_date or "Unknown",
            candidate,
            row.description or "Description not printed",
            _money(row.amount_minor),
            row.financial_account or "Not assigned",
            self.owners.get(row.row_id, "Reviewed elsewhere") if _reviewed_elsewhere(row) else row.status,
            PURPOSE_LABELS.get(
                row.purpose, "Reviewed elsewhere" if _reviewed_elsewhere(row) else "Pending explicit review"
            ),
        )
        if role == Qt.ToolTipRole and self.register_mode and identifier == "account":
            return _register_identity(row)
        value = values[index.column()]
        return review_status_label(value) if role == Qt.DisplayRole and identifier == "state" else value


def _register_identity(row):
    return (
        f"{row.financial_account or 'Not assigned'} ({row.financial_account_kind or 'kind unavailable'}, "
        f"{tracking_scope_label(row.tracking_scope)}, ID {row.financial_account_id or 'unassigned'})"
    )


def _reviewed_elsewhere(row):
    return row is not None and row.entry_key is None and row.status == "Already posted to the ledger"


class V2CardPurchaseReview(OrdinaryReviewMixin, QDialog):
    """Keep card classification and date decisions explicit before journal writes."""

    changed = Signal()
    initial_posted = Signal(str)
    transfers_requested = Signal(str)

    def __init__(self, workspace: V2Workspace, source_sha256: str, parent=None, *, register_mode=False, embedded=False):
        super().__init__(parent)
        self.workspace = workspace
        self.source_sha256 = source_sha256
        self.register_mode = register_mode
        self.review_kind = "register" if register_mode else "card"
        self.review_label = "register" if register_mode else "card"
        self.basis, self.entries, self.history, self.categories = None, {}, (), ()
        self.review_preferences = workspace.preferences()
        self.setWindowTitle(
            "2.0 account-total liability register review" if register_mode else "2.0 card category purpose review"
        )
        self.resize(1200, 650)
        layout = QVBoxLayout(self)
        self.review_intro = QLabel(
            "Review whole-liability activity. Save repayments here before matching; principal and interest are not inferred."
            if register_mode
            else "Review card transaction types and destinations, then confirm their exact effects. Resolve transfer counterparts separately in Transfers."
        )
        self.review_intro.setWordWrap(True)
        layout.addWidget(self.review_intro)
        self.overlap_note = QLabel()
        self.overlap_note.setWordWrap(True)
        layout.addWidget(self.overlap_note)
        self.review_limits_button = QPushButton("Review rules and source limits")
        self.review_limits_button.setCheckable(True)
        layout.addWidget(self.review_limits_button, alignment=Qt.AlignLeft)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.PlainText)
        self.note.setVisible(False)
        self.review_limits_button.toggled.connect(self.note.setVisible)
        layout.addWidget(self.note)
        self.model = _CardRowsModel((), self, register_mode=register_mode)
        self.table = QTableView()
        self.table.setAccessibleName("Source transactions for review")
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.navigation = ReviewNavigation(self, self.model, self.table)
        layout.addWidget(self.navigation)
        header = self.table.horizontalHeader()
        header.setResizeContentsPrecision(100)
        for column in (0, 1, 3, 4, 5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(90)
        self.table.setColumnWidth(2, 180)
        if register_mode:
            header.setSectionResizeMode(2, QHeaderView.Interactive)
            self.table.setColumnWidth(2, 220)
            header.setSectionResizeMode(6, QHeaderView.Stretch)
        self.table.selectionModel().currentRowChanged.connect(self._queue_selection_scope)
        layout.addWidget(self.table)
        self.source_context = QLabel()
        self.source_context.setWordWrap(True)
        self.source_context.setTextFormat(Qt.PlainText)
        self.source_context.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.source_context.setVisible(register_mode)
        layout.addWidget(self.source_context)
        self.decision_group = QGroupBox("Review selected transaction")
        decision_layout = QVBoxLayout(self.decision_group)
        decision_layout.setContentsMargins(10, 2, 10, 2)
        decision_layout.setSpacing(2)
        form = QFormLayout()
        form.setVerticalSpacing(2)
        self.form = form
        self.purpose = QComboBox()
        self.purpose.currentIndexChanged.connect(self._purpose_changed)
        self.purpose.setAccessibleName("1. Transaction type, required")
        form.addRow("1. Type *", self.purpose)
        self.category = QComboBox()
        self.category.currentIndexChanged.connect(self._update_action)
        category_row = QHBoxLayout()
        self.category_row = category_row
        category_row.addWidget(self.category, 1)
        self.manage_categories_button = QPushButton("Add category…")
        self.manage_categories_button.clicked.connect(self._manage_categories)
        category_row.addWidget(self.manage_categories_button)
        self.category.setAccessibleName("2. Category, required")
        form.addRow("2. Category *", category_row)
        self.accounting_date = QLineEdit()
        self.accounting_date.setPlaceholderText("YYYY-MM-DD")
        self.accounting_date.setMaxLength(10)
        self.accounting_date.setReadOnly(register_mode)
        self.accounting_date.textChanged.connect(self._update_action)
        self.accounting_date.setAccessibleName("3. Accounting date, required")
        form.addRow("3. Accounting date *", self.accounting_date)
        self.reason = QLineEdit()
        self.reason.setMaxLength(500)
        self.reason.setPlaceholderText("Required review or correction reason")
        self.reason.textChanged.connect(self._update_action)
        self.reason.setAccessibleName("4. Review note, required for a new decision")
        form.addRow("4. Review note *", self.reason)
        decision_layout.addLayout(form)
        self.assumed_dates = QCheckBox("Allow best guess posting dates when a statement does not print one")
        self.assumed_dates.setChecked(workspace.preferences().allow_assumed_posting_dates)
        self.assumed_dates.setEnabled(not register_mode)
        self.assumed_dates.toggled.connect(self._toggle_assumed_dates)
        decision_layout.addWidget(self.assumed_dates)
        self.action_button = QPushButton("Post reviewed card expense")
        self.action_button.clicked.connect(self._act)
        self.withdraw_button = QPushButton("Withdraw active interpretation")
        self.withdraw_button.clicked.connect(self._withdraw)
        actions = QHBoxLayout()
        self.actions_layout = actions
        actions.addWidget(self.action_button)
        actions.addWidget(self.withdraw_button)
        decision_layout.addLayout(actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        decision_layout.addWidget(self.status)
        layout.addWidget(self.decision_group)
        self.history_details = QLabel()
        self.history_details.setWordWrap(True)
        self.history_details.setTextFormat(Qt.PlainText)
        self.history_details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.history_details)
        self.preview_source_button = QPushButton("Preview source evidence")
        self.preview_source_button.clicked.connect(self._preview_source)
        layout.addWidget(self.preview_source_button)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        reload_button = buttons.addButton("Reload saved review", QDialogButtonBox.ActionRole)
        reload_button.clicked.connect(
            lambda: self.refresh(selected_row_id=self._current().row_id if self._current() else None)
        )
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._setup_jobs(workspace.profile_path, embedded=embedded)
        self.refresh()

    def _current(self) -> CardPurchaseReviewRow | None:
        return self.navigation.current()

    def _selected(self, *_args) -> None:
        if hasattr(self, "jobs") and self._handle_multi_selection():
            return
        self._remember_row_form()
        row = self._current()
        correcting = row is not None and (row.entry_key is not None or self._zero_review(row) is not None)
        self.purpose.blockSignals(True)
        self.purpose.clear()
        external = _reviewed_elsewhere(row)
        self.purpose.addItem(
            "Reviewed elsewhere — inspect related history" if external else "Choose a transaction type…",
            "external_history" if external else None,
        )
        purposes = self._offered_purposes(row)
        for purpose in purposes:
            if purpose in PURPOSE_LABELS:
                self.purpose.addItem(PURPOSE_LABELS[purpose], purpose)
        self.purpose.setEnabled(row is not None and not correcting and not external)
        self.accounting_date.setEnabled(not external)
        self.reason.setEnabled(not external)
        for field in (self.purpose, self.category_row, self.accounting_date, self.reason):
            self.form.setRowVisible(field, not external)
        if correcting:
            self.purpose.setCurrentIndex(max(0, self.purpose.findData(row.purpose)))
        elif self._pending_transfer(row) is not None:
            self.purpose.setCurrentIndex(max(0, self.purpose.findData("transfer")))
        self.purpose.blockSignals(False)
        self._purpose_changed()
        self.accounting_date.blockSignals(True)
        self.accounting_date.setText((row.effective_date or self._posting_candidate(row) or "") if row else "")
        self.accounting_date.blockSignals(False)
        self._update_action()
        self._restore_row_form(row)

    def _purpose_changed(self, *_args) -> None:
        row = self._current()
        kind = PURPOSE_KINDS.get(self.purpose.currentData())
        self.category.blockSignals(True)
        self.category.clear()
        repayment = self.purpose.currentData() in {"repayment", "external_history"}
        self.category.addItem(
            "Reviewed elsewhere; no category needed here"
            if _reviewed_elsewhere(row)
            else "Repayments use the paying account, not a category"
            if repayment
            else "Choose a category…",
            None,
        )
        self.category.setEnabled(not repayment)
        self.manage_categories_button.setEnabled(self.basis is not None and not repayment)
        labels = _category_labels(self.categories)
        for category in self.categories:
            if category.kind == kind:
                self.category.addItem(labels[category.id], category.id)
        if row is not None and row.category_id is not None and not getattr(self, "_in_multi", False):
            index = self.category.findData(row.category_id)
            if index >= 0:
                self.category.setCurrentIndex(index)
        self.category.blockSignals(False)
        self._update_action()

    def _update_action(self, *_args) -> None:
        row = self._current()
        external = _reviewed_elsewhere(row)
        self.purpose.setEnabled(row is not None and row.entry_key is None and not external)
        self.category.setEnabled(row is not None and not external and self.purpose.currentData() != "repayment")
        self.reason.setEnabled(row is not None and not external)
        self.accounting_date.setEnabled(row is not None and not external)
        selected_date = self.accounting_date.text().strip()
        try:
            valid_date = date.fromisoformat(selected_date).isoformat() == selected_date
        except ValueError:
            valid_date = False
        correction = row is not None and row.entry_key is not None
        purpose = self.purpose.currentData()
        label = PURPOSE_LABELS.get(purpose, "purpose").lower()
        self.action_button.setText(
            f"Correct {self.review_label} {label}" if correction else f"Post {self.review_label} {label}"
        )
        if purpose == "repayment":
            self.action_button.setText(
                "Inspect repayment history…"
                if row.status == "Already posted to the ledger"
                else "Review this repayment…"
            )
        elif purpose == "external_history":
            owner = (
                next(
                    (owner for owner in getattr(self._snapshot, "owners", ()) if row and owner.row_id == row.row_id),
                    None,
                )
                if hasattr(self, "_snapshot")
                else None
            )
            self.action_button.setText(f"View {owner.label.lower()}" if owner is not None else "View reviewed event…")
        if self.register_mode:
            self.source_context.setText(
                f"{_register_identity(row)}. Transaction date: {row.transaction_date.isoformat() if row.transaction_date else 'unavailable'} "
                f"({row.transaction_date_provenance or 'unknown'}); source posting date: {row.posting_date or 'unavailable'} "
                f"({row.posting_date_provenance or 'unknown'}). Whole liability effect only; principal/interest breakdown is unavailable and is not inferred."
                if row
                else "Select a register row. Account kind/scope and both source dates remain unavailable until selection."
            )
        changed = row is not None and (
            selected_date != row.effective_date or self.category.currentData() != row.category_id
        )
        ready = row is not None and (
            correction
            or row.status == "Ready for purpose review"
            or (
                row.status == "Enable assumed dates or enter a corrected date"
                and selected_date != self._posting_candidate(row)
            )
        )
        self.action_button.setEnabled(
            ready
            and valid_date
            and (not self.register_mode or selected_date == self._posting_candidate(row))
            and purpose in PURPOSE_KINDS
            and self.category.currentData() is not None
            and (not correction or purpose == row.purpose)
            and (not correction or changed)
            and self.basis is not None
            and bool(self.reason.text().strip())
        )
        if purpose in {"repayment", "external_history"}:
            self.action_button.setEnabled(row is not None and self.basis is not None and not correction)
        self.withdraw_button.setEnabled(
            row is not None
            and row.entry_key in self.entries
            and self.basis is not None
            and bool(self.reason.text().strip())
        )
        if getattr(self, "embedded", False):
            self.withdraw_button.setVisible(correction)
        if hasattr(self, "jobs") and (self.jobs.pending or not self._profile_matches()):
            self.action_button.setEnabled(False)
            self.withdraw_button.setEnabled(False)
        history = tuple(action for action in self.history if row and action.row_id == row.row_id)
        self.history_details.setText(
            "Retained interpretation history: "
            + "; ".join(
                f"{action.kind.replace('_', ' ')} — {action.reason} ({action.created_at} UTC)" for action in history[:3]
            )
            if history
            else ""
        )
        if row is None:
            self.status.setText(f"{len(self.model.rows)} source row(s). Select one to review.")
        elif purpose == "external_history":
            self.status.setText(
                row.status + ". This movement was reviewed outside this category panel. "
                "Inspect related transfer or repayment history; no further categorization is required here."
            )
        elif purpose == "repayment":
            self.status.setText(
                row.status
                + ". Match this payment with the paying account's source. A confirmed repayment reduces the whole amount owed; "
                "it creates no income or expense. Interest charges are reviewed separately. "
                "This register does not establish a principal/interest split. If the other source is missing, the payment stays pending."
            )
        else:
            self.status.setText(
                row.status
                + (
                    "; purpose and category class are retained; withdraw and freshly review to change purpose"
                    if correction
                    else "; choose purpose explicitly; owned card and loan-register repayments use transfer review"
                    if purpose is None
                    else f"; use Manage categories to add an {PURPOSE_KINDS[purpose]} category"
                    if self.category.count() == 1 and purpose in PURPOSE_KINDS
                    else ""
                )
            )
        self._update_form_cues(self.status.text())

    def _restore_form(self, row_id, purpose, category_id, accounting_date, reason, entry_key):
        self.refresh(selected_row_id=row_id)
        self._restore_draft = (row_id, purpose, category_id, accounting_date, reason, entry_key)

    def _manage_categories(self):
        if self._manage_multi_categories():
            return
        from parsetrail.gui.v2_categories import V2CategoryDialog

        row = self._current()
        if self.basis is None or self.purpose.currentData() in {"repayment", "external_history"}:
            return
        row_id = row.row_id if row is not None else None
        purpose, category_id = self.purpose.currentData(), self.category.currentData()
        accounting_date, reason = self.accounting_date.text(), self.reason.text()
        entry_key = self._form_entry_key
        old_ids = {category.id for category in self.categories}
        dialog = V2CategoryDialog(self.workspace.profile_path, self)
        kind = PURPOSE_KINDS.get(purpose)
        if kind is not None:
            dialog.add_kind.setCurrentIndex(dialog.add_kind.findData(kind))
        dialog.begin_add()
        dialog.exec()
        selected = dialog.categories.currentItem()
        created_id = selected.data(Qt.UserRole) if selected is not None else None
        self._restore_form(row_id, purpose, category_id, accounting_date, reason, entry_key)
        if created_id not in old_ids and created_id is not None:
            self._restore_draft = (row_id, purpose, created_id, accounting_date, reason, entry_key)
        self.category.setFocus()

    def _review_repayment(self):
        if not self._single_selection():
            return
        from parsetrail.gui.v2_transfer_review import V2TransferReview

        row = self._current()
        if row is None or self.basis is None:
            return
        state = (
            row.row_id,
            self.purpose.currentData(),
            self.category.currentData(),
            self.accounting_date.text(),
            self.reason.text(),
            self._form_entry_key,
        )
        V2TransferReview(self.workspace, self, focus_row_id=row.row_id).exec()
        self._restore_form(*state)

    def refresh(self, selected_row_id: str | None = None) -> None:
        self._queue_snapshot(selected_row_id)

    def _apply_snapshot(self, snapshot, selected_row_id=None):
        self.basis, self.entries, self.history = (
            snapshot.basis_sha256,
            {entry.key: entry for entry in snapshot.entries},
            snapshot.history,
        )
        self.review_preferences = snapshot.preferences
        self.preview_source_button.setEnabled(True)
        rows, self.categories, overlaps = (
            self._presentation_rows(snapshot),
            snapshot.categories,
            snapshot.overlapping_source_ids,
        )
        self.model.owners = {owner.row_id: owner.label for owner in snapshot.owners}
        self.overlap_note.setText(
            f"Possible overlap with {len(overlaps)} saved document(s). Check repeated evidence before posting."
            if overlaps
            else "Source dates and accounting dates remain distinct; review any estimated date before posting."
        )
        self.note.setText(
            "Only the admitted Yamaha account-total liability register is supported here. Select purpose and category explicitly; a positive credit is not automatically a refund or repayment. "
            "Owned card and loan-register repayments use transfer review and create no second expense. "
            "Transaction and posting dates are retained independently; printed-derived posting dates are fixed here and need no assumed-date preference. "
            "Whole liability effects do not establish principal/interest components. Category correction retains date, purpose and class; withdrawal permits fresh review."
            if self.register_mode
            else "Choose expense, expense refund, income or income adjustment explicitly when supported. "
            "A card credit does not establish a refund; owned card payments, transfers and cash advances require their own supported review. "
            "Amount signs do not establish purpose. Printed Post dates are preferred; "
            "assumed dates need the global choice or an explicit different accounting date. "
            "A correction reverses the old entry and replaces it without changing source evidence."
            + (
                f" This statement has {len(overlaps)} possible overlapping saved source(s). Review before posting."
                if overlaps
                else ""
            )
        )
        if self.register_mode and overlaps:
            self.note.setText(
                self.note.text()
                + f" This statement has {len(overlaps)} possible overlapping saved source(s); review occurrence guards before posting."
            )
        self.navigation.replace(rows, selected_row_id)
        self.assumed_dates.blockSignals(True)
        self.assumed_dates.setChecked(
            False if self.register_mode else self.review_preferences.allow_assumed_posting_dates
        )
        self.assumed_dates.blockSignals(False)
        self.assumed_dates.setVisible(not self.register_mode and any(row.date_provenance == "assumed" for row in rows))
        self._selected()

    def _toggle_assumed_dates(self, enabled: bool) -> None:
        if self.register_mode:
            return
        try:
            if not update_preference(self.workspace, "allow_assumed_posting_dates", enabled, self):
                self._remember_row_form()
                self._job_failed(
                    ("snapshot",), ValueError("Settings saved; reload current settings before confirming.")
                )
                return
        except (OSError, ValueError) as exc:
            self.assumed_dates.blockSignals(True)
            self.assumed_dates.setChecked(not enabled)
            self.assumed_dates.blockSignals(False)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
            return
        selected = self._current()
        self.refresh(selected_row_id=selected.row_id if selected is not None else None)

    def _act(self) -> None:
        if self._act_zero_review():
            return
        if self._act_pending_transfer():
            return
        if not self._single_selection():
            return
        if _reviewed_elsewhere(self._current()) and self.action_button.isEnabled():
            self._open_reviewed_owner()
            return
        if self.purpose.currentData() in {"repayment", "external_history"}:
            if self.action_button.isEnabled():
                self._review_repayment()
            return
        row = self._current()
        if row is None or row.entry_key is None:
            return
        category_id = self.category.currentData()
        purpose = self.purpose.currentData()
        reason = self.reason.text().strip()
        try:
            accounting_date = date.fromisoformat(self.accounting_date.text().strip())
        except ValueError:
            QMessageBox.warning(self, "Review is incomplete", "Enter a valid accounting date (YYYY-MM-DD).")
            return
        if (
            row is None
            or category_id is None
            or purpose not in PURPOSE_KINDS
            or not reason
            or not self.action_button.isEnabled()
        ):
            return
        correction = row.entry_key is not None
        old_category = _category_labels(self.categories).get(row.category_id, row.category_id or "Unknown")
        category_change = (
            f"{old_category} → {self.category.currentText()}"
            if correction and category_id != row.category_id
            else f"{self.category.currentText()} (unchanged)"
            if correction
            else self.category.currentText()
        )
        label = PURPOSE_LABELS[purpose].lower()
        effects = _purpose_effects(purpose, row.amount_minor, financial_kind="liability")
        if correction:
            if accounting_date.isoformat() != row.effective_date:
                correction_effects = (
                    f"The previous entry is reversed at its original accounting date ({row.effective_date}); "
                    f"the replacement is dated {accounting_date.isoformat()}. "
                    f"Across both dates, the inverse and replacement add $0.00 net account movement and leave total reviewed {PURPOSE_KINDS[purpose]} unchanged. "
                    "Individual dates and periods are restated; no second money movement is recorded."
                )
            else:
                correction_effects = (
                    "The previous entry is reversed at its original accounting date. "
                    f"This category-only correction adds $0.00 net account movement and leaves total reviewed {PURPOSE_KINDS[purpose]} unchanged. "
                    "It reallocates the category amount; no second money movement is recorded."
                )
            effects = "Replacement entry effects only:\n" + effects + "\n" + correction_effects
        else:
            effects = "New entry effects:\n" + effects
        message = (
            f"{'Correct, retaining purpose,' if correction else 'Post'} this reviewed {self.review_label} {label}?\n\n"
            + (
                f"Source transaction date: {row.transaction_date.isoformat() if row.transaction_date else 'Unknown'} ({row.transaction_date_provenance or 'unknown'})\n"
                if self.register_mode
                else f"Source date: {row.source_date or 'Unknown'}\n"
            )
            + f"Posting candidate: {self._posting_candidate(row) or 'Unavailable'}"
            f"{f' ({self._date_provenance(row)})' if self._date_provenance(row) else ''}\n"
            f"Accounting date: {accounting_date.isoformat()}\n"
            f"{row.description}  {_money(row.amount_minor)}  {row.financial_account}\n"
            f"Purpose: {PURPOSE_LABELS[purpose]}\nCategory: {category_change}\nReason: {reason}\n"
            f"{effects}\n\n"
            f"{PURPOSE_ASSERTIONS[purpose]} This is not an owned liability payment, transfer or cash advance."
        )
        if self.register_mode:
            message += "\n\n" + self.source_context.text()
        basis = self.basis
        if (
            QMessageBox.question(self, f"Confirm {self.review_label} {label}", message)
            != QMessageBox.StandardButton.Yes
        ):
            return
        if not self.register_mode and self.workspace.preferences() != self.review_preferences:
            QMessageBox.warning(
                self,
                "Review preferences changed",
                "Posting-date preferences changed after this review was loaded. Inspect the refreshed row before confirming again.",
            )
            self.refresh(selected_row_id=row.row_id)
            return
        register_mode, preferences = self.register_mode, self.review_preferences

        if register_mode and correction:
            write = StoreCommand(
                "correct_reviewed_register_category",
                (row.entry_key, category_id),
                {"reason": reason, "expected_basis_sha256": basis},
            )
        elif register_mode:
            write = StoreCommand(
                "post_reviewed_register_category",
                (row.row_id, category_id),
                {"purpose": purpose, "reason": reason, "expected_basis_sha256": basis},
            )
        elif correction:
            write = StoreCommand(
                "correct_reviewed_card_purchase",
                (row.entry_key, category_id),
                {"reason": reason, "accounting_date": accounting_date, "expected_basis_sha256": basis},
            )
        else:
            write = StoreCommand(
                "post_reviewed_card_purchase",
                (row.row_id, category_id),
                {
                    "purpose": purpose,
                    "reason": reason,
                    "preferences": preferences,
                    "accounting_date": accounting_date
                    if accounting_date.isoformat() != row.posting_candidate
                    else None,
                    "expected_basis_sha256": basis,
                },
            )

        self._submit_review_write(
            write,
            message="Correction saved with reversal and replacement; purpose retained."
            if correction
            else f"{self.review_label.title()} {label} posted.",
            row_id=row.row_id,
        )

    def _withdraw(self) -> None:
        if self._withdraw_zero_review():
            return
        if self._withdraw_pending_transfer():
            return
        if not self._single_selection():
            return
        row, reason = self._current(), self.reason.text().strip()
        entry = self.entries.get(row.entry_key) if row else None
        if row is None or entry is None or not reason or self.basis is None:
            return
        effects = _interpretation_effects(entry, row, self.categories, financial_kind="liability")
        if effects is None:
            return
        message = (
            f"Withdraw this supported {self.review_label} interpretation?\n\nInverse effects:\n{effects}\n\nReason: {reason}\n\n"
            "The active entry is reversed at its recorded accounting date, including any reviewed date correction. "
            "The immutable source row returns to pending; posting it again requires a fresh review. "
            "Original entries and allocations remain history. This withdraws an interpretation, not a financial transaction."
        )
        if self.register_mode:
            message += "\n\n" + self.source_context.text()
        basis = self.basis
        if QMessageBox.question(self, "Confirm interpretation withdrawal", message) != QMessageBox.Yes:
            return

        write = StoreCommand(
            "withdraw_reviewed_interpretation", (entry.key,), {"expected_basis_sha256": basis, "reason": reason}
        )

        self._submit_review_write(
            write,
            message="The selected interpretation's withdrawal is recorded. Refreshed rows show current posting state; original and inverse entries remain history.",
            row_id=row.row_id,
        )

    def _posting_candidate(self, row):
        return row.posting_date if self.register_mode else row.posting_candidate

    def _date_provenance(self, row):
        return row.posting_date_provenance if self.register_mode else row.date_provenance

    def _preview_source(self):
        self._preview_evidence()
