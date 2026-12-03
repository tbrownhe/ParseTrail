"""GUI-owned presentation of admitted coverage and proposed loan effects."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, install_table_selection
from parsetrail.gui.gui_lifetime import exec_disposable


def _label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return label


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.setWordWrap(False)
    install_table_selection(table)
    return table


def _cell(text, *, tint=None, right=False):
    item = QTableWidgetItem(str(text))
    item.setToolTip(str(text))
    if tint:
        item.setBackground(QColor(tint))
        item.setForeground(QColor("#172B4D"))
    if right:
        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return item


class CoveragePanel(QWidget):
    """One row per account; calendar coverage is explicitly not reconciliation."""

    accounts_changed = Signal(tuple)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._accounts = ()
        self._rendering = False
        self._dirty = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.summary = _label("Checking imported statement periods…")
        layout.addWidget(self.summary)
        self.table = _table(("Use", "Account", "At activity date", "Across search window"))
        self.table.setAccessibleName("Account statement coverage and selected search scope")
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setMinimumHeight(130)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.table.itemChanged.connect(self._account_changed)
        self.table.cellDoubleClicked.connect(self._show_details)
        layout.addWidget(self.table, 1)
        self.qualification = _label(
            "Import statements for accounts that may have received or paid this money. "
            "You can continue with incomplete coverage. Statement periods do not establish complete capture or reconciliation."
        )
        layout.addWidget(self.qualification)
        self.details_button = QPushButton("Selected account’s statement periods…")
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self._selected_details)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        controls = QHBoxLayout()
        self.select_all = QPushButton("Select all")
        self.select_all.setAccessibleName("Include all listed accounts in the search")
        self.select_all.setToolTip("Check every listed account. Draft transaction choices are retained.")
        self.select_all.clicked.connect(self._select_all)
        self.select_none = QPushButton("Select none")
        self.select_none.setAccessibleName("Clear account checks for the search")
        self.select_none.setToolTip("Clear account checks, then choose relevant accounts. Draft choices are retained.")
        self.select_none.clicked.connect(self._select_none)
        controls.addWidget(self.select_all)
        controls.addWidget(self.select_none)
        controls.addWidget(self.details_button)
        controls.addStretch()
        layout.addLayout(controls)

    def _set_checks(self, checked):
        if not self.table.isEnabled() or not self.table.rowCount():
            return
        self.table.blockSignals(True)
        try:
            for row in range(self.table.rowCount()):
                self.table.item(row, 0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        finally:
            self.table.blockSignals(False)
        self._account_changed(self.table.item(0, 0))

    def _select_all(self):
        self._set_checks(True)

    def _select_none(self):
        self._set_checks(False)

    def set_pending(self, message, *, editable_accounts=False):
        self.summary.setText(message)
        self._dirty = True
        self.table.setEnabled(editable_accounts)
        self.select_all.setEnabled(editable_accounts and bool(self._accounts))
        self.select_none.setEnabled(editable_accounts and bool(self._accounts))
        if editable_accounts:
            self.table.blockSignals(True)
            try:
                for row in range(self.table.rowCount()):
                    self.table.setItem(row, 3, _cell("Refresh to check this window", tint="#EEF0F4"))
            finally:
                self.table.blockSignals(False)
        self.details_button.setEnabled(False)

    def set_snapshot(self, snapshot):
        self._accounts = snapshot.coverage_accounts
        self._dirty = False
        self._rendering = True
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self._accounts))
            for index, account in enumerate(self._accounts):
                choice = _cell("")
                choice.setData(Qt.UserRole, account.account_id)
                choice.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                choice.setCheckState(Qt.Checked if account.selected else Qt.Unchecked)
                self.table.setItem(index, 0, choice)
                self.table.setItem(index, 1, _cell(account.account_name))
                if account.date_covered is True:
                    text, color = "✓ Within statement", "#E5F2E7"
                elif account.date_covered is None:
                    text, color = "? Period unknown", "#EEF0F4"
                else:
                    text, color = "— No statement", "#FBE7E6"
                self.table.setItem(index, 2, _cell(text, tint=color))
                if account.window_status == "full":
                    text, color = "✓ Statement periods cover window", "#E5F2E7"
                elif account.window_status == "partial":
                    text, color = f"△ {len(account.gaps)} uncovered interval(s)", "#FFF1D7"
                elif account.window_status == "period_unknown":
                    text, color = "? Activity available; period unknown", "#EEF0F4"
                else:
                    text, color = "— No statement period imported", "#FBE7E6"
                self.table.setItem(index, 3, _cell(text, tint=color))
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            self.table.setEnabled(True)
            self.select_all.setEnabled(bool(self._accounts))
            self.select_none.setEnabled(bool(self._accounts))
            selected = tuple(item for item in self._accounts if item.selected)
            count = sum(item.date_covered is True for item in selected)
            full = sum(item.window_status == "full" for item in selected)
            self.summary.setText(
                f"{count} of {len(selected)} selected accounts have statements covering "
                f"the activity date ({snapshot.focus.activity_date}). {full} cover the entire search window "
                f"({snapshot.scope.start}–{snapshot.scope.end})."
            )
        finally:
            self.table.blockSignals(False)
            self._rendering = False
        self._selection_changed()

    def _account_changed(self, item):
        if self._rendering or item.column() != 0:
            return
        identifiers = tuple(
            self.table.item(row, 0).data(Qt.UserRole)
            for row in range(self.table.rowCount())
            if self.table.item(row, 0).checkState() == Qt.Checked
        )
        self.accounts_changed.emit(identifiers)

    def _selection_changed(self):
        self.details_button.setEnabled(
            bool(self.table.selectionModel().selectedRows()) and self.table.isEnabled() and not self._dirty
        )

    def _selected_details(self):
        row = self.table.currentRow()
        if row >= 0:
            self._show_details(row)

    def _show_details(self, row, _column=None):
        if not 0 <= row < len(self._accounts):
            return
        account = self._accounts[row]
        lines = [account.account_name, "Imported statement periods establish calendar coverage only."]
        for source in account.sources:
            lines.append(
                f"{source.start or 'Unknown start'} ({source.start_provenance}) through "
                f"{source.end or 'unknown end'} ({source.end_provenance}) · {source.kind}"
            )
            flags = (
                ("Capture", source.capture_verified),
                ("Source coverage", source.coverage_verified),
                ("Independent balance", source.independent_balance_verified),
            )
            lines.append(
                " · ".join(
                    f"{name}: {'verified' if value else 'not verified' if value is False else 'unknown'}"
                    for name, value in flags
                )
            )
            lines.append(f"Source: {source.source_sha256}\nExtraction: {source.extraction_sha256}")
        if not account.sources:
            lines.append("No imported statement period or activity export was found for this account/window.")
        if account.gaps:
            lines.append("Uncovered intervals:")
            lines.extend(f"{gap.start} through {gap.end}" for gap in account.gaps)
        dialog = QDialog(self)
        install_form_styles(dialog)
        dialog.setWindowTitle("Account statement coverage")
        dialog.resize(700, 460)
        layout = QVBoxLayout(dialog)
        detail = QPlainTextEdit("\n\n".join(lines))
        detail.setReadOnly(True)
        layout.addWidget(detail)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        exec_disposable(dialog)


class ReviewTables(QWidget):
    """Read-only proposed or saved effects, with supporting detail behind a toggle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.status = _label()
        layout.addWidget(self.status)
        self.amounts = _table(("Transaction", "Full amount", "Allocated", "Unexplained"))
        self.amounts.setAccessibleName("Loan and bank amounts with separate unexplained remainders")
        self.amounts.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.amounts.setMinimumHeight(75)
        self.amounts.setMaximumHeight(150)
        layout.addWidget(self.amounts)
        self.changes = _table(("Transaction", "Current", "Proposed", "Amount", "Accounting date"))
        self.changes.setAccessibleName("Current and proposed interpretations and accounting dates")
        self.changes.setWordWrap(True)
        self.changes.setTextElideMode(Qt.ElideNone)
        for column in (0, 1, 2):
            self.changes.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.changes.setMinimumHeight(85)
        self.changes.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        layout.addWidget(self.changes, 1)
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self._fit_rows)
        self.changes.horizontalHeader().sectionResized.connect(self._schedule_rows)
        self.qualification = _label(
            "An unexplained remainder is not an inferred fee or expense. "
            "A zero remainder does not establish complete records or reconciliation."
        )
        layout.addWidget(self.qualification)
        self.details_button = QPushButton("Show journals and supporting details")
        self.details_button.setCheckable(True)
        layout.addWidget(self.details_button, 0, Qt.AlignLeft)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Exact journal effects, coverage and supporting review details")
        self.details.setMinimumHeight(90)
        self.details.setMaximumHeight(190)
        self.details.hide()
        self.details_button.toggled.connect(self._toggle_details)
        layout.addWidget(self.details)

    def _toggle_details(self, visible):
        self.details.setVisible(visible)
        self.details_button.setText(
            "Hide journals and supporting details" if visible else "Show journals and supporting details"
        )

    def set_status(self, text):
        self.status.setText(text)

    def _schedule_rows(self, *_args):
        self._row_timer.start(0)

    def _fit_rows(self):
        self.changes.resizeRowsToContents()

    def _rows(self, table, rows, money_columns=()):
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                table.setItem(row, column, _cell(value, right=column in money_columns))
        table.clearSelection()
        if table is self.changes:
            self._schedule_rows()

    def _amounts(self, residuals, row_caption):
        self.amounts.setVisible(bool(residuals))
        self._rows(
            self.amounts,
            tuple(
                (
                    row_caption(row.row_id),
                    _money(row.gross_minor),
                    _money(row.allocated_minor),
                    _money(row.remaining_minor),
                )
                for row in residuals
            ),
            (1, 2, 3),
        )

    def set_residuals(self, residuals, row_caption):
        """Render a verified receipt immediately while current state reconciles."""
        self._amounts(residuals, row_caption)

    def set_draft(self, selection, row_caption, details="", status="Draft · not yet checked", *, names=None):
        names = names or {}
        self.changes.setHorizontalHeaderLabels(("Transaction", "Current", "Proposed", "Amount", "Accounting date"))
        self.set_status(status)
        self.amounts.hide()
        associated = {(item.loan_row_id, item.related_row_id): item for item in selection.associations}
        rows = []
        for item in selection.allocations:
            association = associated.pop((item.loan_row_id, item.bank_row_id), None)
            description = "Allocate amount" + (" · related note retained" if association else "")
            rows.append(
                (
                    f"{row_caption(item.loan_row_id)}\n↔ {row_caption(item.bank_row_id)}",
                    "Pending validation",
                    description,
                    _money(item.amount_minor),
                    "To be checked",
                )
            )
        for item in associated.values():
            rows.append(
                (
                    f"{row_caption(item.loan_row_id)}\n↔ {row_caption(item.related_row_id)}",
                    "Source evidence",
                    "Related evidence only · no new postings",
                    "—",
                    "—",
                )
            )
        for item in selection.direct_school:
            rows.append(
                (
                    row_caption(item.loan_row_id),
                    "Loan clearing",
                    "Record school expense · " + names.get(item.category_id, item.category_id),
                    _money(item.amount_minor),
                    str(item.accounting_date) + " (assumed)",
                )
            )
        self._rows(self.changes, tuple(rows), (3,))
        self.details.setPlainText(details or self._draft_detail(selection))

    def set_preview(self, preview, row_caption, names, details="", *, current_choices=None):
        self.changes.setHorizontalHeaderLabels(("Transaction", "Current", "Proposed", "Amount", "Accounting date"))
        self.set_status("Ready · current evidence and complete proposed changes checked")
        self._amounts(preview.residuals, row_caption)
        current_choices = current_choices or {}
        current = {
            "retire_bank_category": "Saved income / expense interpretation",
            "retire_full_school_expense": "Saved full school expense",
            "retire_direct_school": "Saved school allocation",
            "create_bank": "No retained bank transfer posting",
            "create_lender": "No retained lender posting",
            "reuse_bank": "Saved bank transfer posting",
            "reuse_lender": "Saved lender posting",
            "allocate": "Available clearing capacity",
            "direct_school": "Unexplained loan clearing",
            "associate": "Source evidence",
            "withdraw_relationships": "Saved relationships / allocations",
            "keep": "Saved explanation; changed evidence",
        }
        rows = []
        for effect in preview.effects:
            if effect.kind in {"allocate", "associate"}:
                continue
            rows.append(
                (
                    row_caption(effect.row_id),
                    current_choices.get(effect.row_id) or current.get(effect.kind, "See supporting detail"),
                    effect.label,
                    _money(effect.amount_minor) if effect.amount_minor else "—",
                    (
                        str(effect.accounting_date)
                        + (" (assumed)" if effect.row_id in preview.selection.loan_row_ids else "")
                        if effect.accounting_date
                        else "—"
                    ),
                )
            )
        associations = {(item.loan_row_id, item.related_row_id): item for item in preview.selection.associations}
        for allocation in preview.selection.allocations:
            association = associations.pop((allocation.loan_row_id, allocation.bank_row_id), None)
            proposed = {
                "save": "Allocate exact amount · no new posting for this relationship",
                "keep": "Retain exact allocation",
                "withdraw": "Remove allocation · retain bank and lender postings",
            }[preview.action]
            if association:
                proposed += (
                    " · related evidence also removed; note retained in history"
                    if preview.action == "withdraw"
                    else " · related note retained"
                )
            rows.append(
                (
                    f"{row_caption(allocation.loan_row_id)}\n↔ {row_caption(allocation.bank_row_id)}",
                    "Available clearing capacity" if preview.action == "save" else "Saved allocation",
                    proposed,
                    _money(allocation.amount_minor),
                    "—",
                )
            )
        for association in associations.values():
            proposed = (
                "Remove related-evidence association"
                if preview.action == "withdraw"
                else "Related evidence only · no new postings or allocation"
            )
            rows.append(
                (
                    f"{row_caption(association.loan_row_id)}\n↔ {row_caption(association.related_row_id)}",
                    "Source evidence",
                    proposed,
                    "—",
                    "—",
                )
            )
        self._rows(self.changes, tuple(rows), (3,))
        self.details.setPlainText(
            details or (self._journal_text(preview, names) + "\n\n" + self._draft_detail(preview.selection))
        )

    def set_saved(self, review, residuals, row_caption, details="", *, names=None):
        self.set_draft(
            review.selection, row_caption, details, "Saved decision · " + review.status.replace("_", " "), names=names
        )
        self._amounts(residuals, row_caption)
        self.changes.setHorizontalHeaderLabels(
            ("Transaction", "Saved context", "Saved explanation", "Amount", "Accounting date")
        )
        allocation_count = len(review.selection.allocations)
        allocated_pairs = {(item.loan_row_id, item.bank_row_id) for item in review.selection.allocations}
        evidence_count = sum(
            (item.loan_row_id, item.related_row_id) not in allocated_pairs for item in review.selection.associations
        )
        for row in range(self.changes.rowCount()):
            if row < allocation_count:
                allocation = review.selection.allocations[row]
                linked_note = any(
                    (item.loan_row_id, item.related_row_id) == (allocation.loan_row_id, allocation.bank_row_id)
                    for item in review.selection.associations
                )
                self.changes.item(row, 1).setText("Saved nonposting allocation")
                self.changes.item(row, 2).setText(
                    "Allocated exact amount" + (" · related note retained" if linked_note else "")
                )
                self.changes.item(row, 4).setText("— (nonposting)")
            elif row < allocation_count + evidence_count:
                self.changes.item(row, 1).setText("Saved source relationship")
                self.changes.item(row, 2).setText("Related evidence only · no allocation")
            else:
                self.changes.item(row, 1).setText("Authored school expense")
                self.changes.item(row, 2).setText(
                    self.changes.item(row, 2).text().replace("Record school expense", "Recorded school expense", 1)
                )
        self._schedule_rows()

    @staticmethod
    def _draft_detail(selection):
        lines = [f"Related evidence note: {item.reason}" for item in selection.associations]
        lines.extend(
            f"School reference: {item.reference}\nSchool note: {item.note}" for item in selection.direct_school
        )
        return "\n\n".join(lines)

    @staticmethod
    def _journal_text(preview, names):
        lines = []
        for entry in preview.entries:
            lines.append(f"{entry.posting_date} · {entry.description}")
            lines.extend(f"{names.get(p.account_id, p.account_id)}: {_money(p.amount_minor)}" for p in entry.postings)
        return "\n".join(lines) or "No new journal postings in this set."
