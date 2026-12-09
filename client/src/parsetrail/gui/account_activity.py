"""Paged, read-only account activity; existing reviews retain write authority."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.gui.account_overview import account_amount

_KIND_LABELS = {
    "investment_activity": "Investment evidence",
    "portfolio_observation": "Portfolio balance evidence",
}


def _kind_label(kind):
    return _KIND_LABELS.get(kind, kind.replace("_", " "))


def _table_kind(kind):
    return {"investment_activity": "Investment", "portfolio_observation": "Portfolio value"}.get(
        kind, _kind_label(kind)
    )


def _status_label(row):
    if row.kind == "investment_activity":
        return "Evidence only"
    if row.kind == "portfolio_observation":
        return "Observed value" if row.debit_minor is not None else "Total unavailable"
    return row.status.replace("_", " ")


class _AmountItem(QTableWidgetItem):
    def __init__(self, text, amount):
        super().__init__(text)
        self.amount = amount
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        if isinstance(other, _AmountItem):
            return (self.amount is not None, self.amount or 0) < (other.amount is not None, other.amount or 0)
        return super().__lt__(other)


class AccountActivity(QWidget):
    pageRequested = Signal(int)
    filterChanged = Signal()
    routeRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = {}
        self._page = None
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Activity type"))
        self.kind = QComboBox(self)
        self.kind.setAccessibleName("Filter account activity by type")
        self.kind.addItem("All activity", ())
        controls.addWidget(self.kind, 1)
        self.previous = QPushButton("Previous page", self)
        self.next = QPushButton("Next page", self)
        controls.addWidget(self.previous)
        controls.addWidget(self.next)
        layout.addLayout(controls)
        self.status = QLabel("Select an account.", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 6, self)
        self.table.setAccessibleName("Selected account activity")
        self.table.setHorizontalHeaderLabels(
            ("Effective date", "Type", "Description", "Amount", "Status", "Balance scope")
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for column in (0, 1, 3, 4, 5):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.setSortingEnabled(True)
        layout.addWidget(self.table, 1)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(95)
        self.details.setMaximumHeight(145)
        self.details.setAccessibleName("Activity date and provenance details")
        layout.addWidget(self.details)
        self.actions = QHBoxLayout()
        layout.addLayout(self.actions)
        self.table.itemSelectionChanged.connect(self._selected)
        self.kind.currentIndexChanged.connect(self.filterChanged)
        self.previous.clicked.connect(self._previous)
        self.next.clicked.connect(self._next)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)

    def set_loading(self, message="Loading activity…"):
        self.status.setText(message)
        self.table.setRowCount(0)
        self.rows.clear()
        self.details.clear()
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self._clear_actions()

    def set_snapshot(self, page, *, kind="asset", currency="USD", selected_id=None):
        if selected_id is None:
            selected_id = self.selected_id()
        self._page = page
        self.rows = {row.row_id: row for row in page.rows}
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(page.rows))
        for index, row in enumerate(page.rows):
            values = (
                str(row.date or "Unknown"),
                _table_kind(row.kind),
                row.description,
                "—" if row.kind == "investment_activity" else account_amount(row.debit_minor, kind, currency),
                _status_label(row),
                row.tracking_scope.replace("_", " "),
            )
            for column, text in enumerate(values):
                item = (
                    _AmountItem(
                        text,
                        -row.debit_minor if kind == "liability" and row.debit_minor is not None else row.debit_minor,
                    )
                    if column == 3
                    else QTableWidgetItem(text)
                )
                item.setData(Qt.UserRole, row.row_id)
                item.setToolTip(row.status if column == 4 else text)
                self.table.setItem(index, column, item)
        self.table.setSortingEnabled(True)
        for index in range(self.table.rowCount()):
            if self.table.item(index, 0).data(Qt.UserRole) == selected_id:
                self.table.selectRow(index)
                break
        end = page.offset + len(page.rows)
        self.status.setText(
            (f"Rows {page.offset + 1}–{end} of {page.total_count}. " if page.rows else "No matching activity. ")
            + "Through inspection cutoff; corrections restate accounting-date history. "
            + (f"{page.unknown_date_count} row(s) have unknown dates. " if page.unknown_date_count else "")
            + " ".join(page.qualifications)
            + " Sorting applies to this page."
        )
        self.previous.setEnabled(page.offset > 0)
        self.next.setEnabled(page.next_offset is not None)
        self._selected()

    def selected_id(self):
        item = self.table.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def set_kinds(self, kinds):
        current = self.kind.currentData()
        self.kind.blockSignals(True)
        self.kind.clear()
        self.kind.addItem("All activity", ())
        for value in kinds:
            self.kind.addItem(_kind_label(value).capitalize(), (value,))
        index = self.kind.findData(current)
        self.kind.setCurrentIndex(max(0, index))
        self.kind.blockSignals(False)

    def _clear_actions(self):
        while self.actions.count():
            item = self.actions.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _selected(self):
        self._clear_actions()
        row = self.rows.get(self.selected_id())
        if row is None:
            self.details.clear()
            return
        if row.kind in {"investment_activity", "portfolio_observation"}:
            qualification = (
                "Investment evidence only; no account-balance movement applied."
                if row.kind == "investment_activity"
                else "Observed portfolio value; no journal posted."
                if row.debit_minor is not None
                else "Portfolio total unavailable; no balance observation applied."
            )
            self.details.setPlainText(
                qualification
                + "\n"
                + row.description
                + "\n"
                + "\n".join(getattr(row, "source_details", ()))
                + f"\nSource record reference: {row.row_id}"
            )
        else:
            self.details.setPlainText(
                f"Effective {_kind_label(row.kind).lower()} date: {row.date or 'Unknown'}\n"
                f"Nominal event date: {row.nominal_event_date or 'Not applicable'} · Recorded: {row.recorded_at or 'Unknown'}\n"
                f"{row.description}\nRow reference: {row.row_id}"
            )
        labels = {
            "original": "Open original…",
            "review": "Review / correct…",
            "opening": "Review opening…",
            "dated_value": "Review dated value…",
            "valuation": "Valuation history / correction…",
            "asset_event": "Ownership event history…",
            "account_edit": "Edit account…",
        }
        for reference in row.references:
            label = (
                "Inspect journal / correction…"
                if reference.route == "review" and reference.entry_key and not reference.source_sha256
                else labels.get(reference.route, "Inspect…")
            )
            button = QPushButton(label, self)
            button.setProperty("reference", reference)
            button.clicked.connect(self._route)
            self.actions.addWidget(button)
        self.actions.addStretch()

    def _route(self):
        self.routeRequested.emit(self.sender().property("reference"))

    def _previous(self):
        if self._page is not None:
            self.pageRequested.emit(max(0, self._page.offset - self._page.limit))

    def _next(self):
        if self._page is not None and self._page.next_offset is not None:
            self.pageRequested.emit(self._page.next_offset)
