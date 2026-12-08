"""Lazy read-only cells for the active import's extracted source rows."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from parsetrail.gui.evidence_preview import _location, _money


def _date(value, *, statement=False):
    provenance = (
        {"observed": "printed", "assumed": "estimated"}.get(value.provenance, value.provenance)
        if statement
        else value.provenance
    )
    return f"{value.iso or 'Unknown'} ({provenance})"


class ImportRowsModel(QAbstractTableModel):
    HEADERS = ("Source date", "Source account", "Description", "Amount", "Balance", "Source location")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = ()
        self.statement = False
        self.structured = False

    def replace(self, entries, *, statement=False):
        self.beginResetModel()
        self.entries = tuple(entries)
        self.statement = statement
        self.structured = any(getattr(row, "fact_kind", None) is not None for row in self.entries)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS) + int(self.structured)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return (
                (self.HEADERS + (("Record kind / use",) if self.structured else ()))[section]
                if orientation == Qt.Horizontal
                else str(section + 1)
            )
        return None

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable if index.isValid() else Qt.NoItemFlags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        row, column = self.entries[index.row()], index.column()
        if role == Qt.UserRole:
            return row.row_id
        if role == Qt.TextAlignmentRole and column in (3, 4):
            return Qt.AlignRight | Qt.AlignVCenter
        if role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole, Qt.AccessibleDescriptionRole):
            return None
        if column == 0:
            value = _date(row.date, statement=self.statement)
            if getattr(row, "fact_kind", None):
                value += " · " + row.date_role.replace("_", " ")
        elif column == 1:
            value = row.source_account or "Not identified in source"
        elif column == 2:
            value = row.description or "Not printed"
        elif column == 3:
            if getattr(row, "fact_kind", None):
                exact = getattr(row, "amount_decimal", None)
                value = (
                    (exact if exact is not None else "Unknown")
                    + " "
                    + (getattr(row, "currency", None) or "currency unknown")
                )
            else:
                value = _money(row.amount.minor)
        elif column == 4:
            value = _money(row.running_balance.minor) if row.running_balance else "Not printed"
        elif column == 5:
            value = "; ".join(_location(location) for location in row.locations)
        else:
            value = (
                (getattr(row, "fact_kind", None) or "source record").replace("_", " ")
                + " · "
                + (getattr(row, "noncandidate_reason", None) or "retained evidence").replace("_", " ")
            )
        if role in (Qt.ToolTipRole, Qt.AccessibleDescriptionRole):
            detail = (
                f"Raw date: {row.date.raw!r}; provenance: {row.date.provenance}."
                if column == 0
                else f"Raw amount: {row.amount.raw!r}; provenance: {row.amount.provenance}."
                if column == 3
                else f"Raw balance: {row.running_balance.raw!r}; provenance: {row.running_balance.provenance}."
                if column == 4 and row.running_balance
                else ""
            )
            return value + ("\n" + detail if detail else "")
        return value
