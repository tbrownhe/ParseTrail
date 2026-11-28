"""Evidence navigation reveals its row without disturbing routine refresh position."""

from types import SimpleNamespace

from parsetrail.gui.v2_review_navigation import ReviewNavigation
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import QApplication, QTableView, QVBoxLayout, QWidget


class Rows(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = ()

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 1

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role in (Qt.DisplayRole, Qt.UserRole):
            return self.rows[index.row()].row_id

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


def test_requested_row_remains_visible_after_reload_and_same_row_rereveal(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    table = QTableView(host)
    model = Rows(host)
    navigation = ReviewNavigation(host, model, table)
    layout.addWidget(navigation)
    layout.addWidget(table)
    host.resize(600, 300)
    host.show()
    rows = tuple(
        SimpleNamespace(row_id=f"row-{i:03d}", entry_key=None, status="Ready for purpose review") for i in range(150)
    )
    navigation.replace(rows)
    QApplication.processEvents()
    navigation.replace(rows, rows[-1].row_id)
    QApplication.processEvents()
    target = navigation.proxy.mapFromSource(model.index(149, 0))
    assert table.visualRect(target).intersects(table.viewport().rect())
    assert navigation.current().row_id == rows[-1].row_id

    # A retained selection does not mean its row is visible. Explicit navigation
    # during a pending read wins even when it requests that same row again.
    table.verticalScrollBar().setValue(0)
    navigation.reveal_after_refresh(rows[-1].row_id)
    navigation.replace(rows, rows[-1].row_id)
    QApplication.processEvents()
    target = navigation.proxy.mapFromSource(model.index(149, 0))
    assert table.visualRect(target).intersects(table.viewport().rect())
    table.verticalScrollBar().setValue(0)
    navigation.replace(rows, rows[-1].row_id)
    QApplication.processEvents()
    assert table.verticalScrollBar().value() == 0
