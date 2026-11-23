"""Responsive account selection beside its authoritative statement browser."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


class V2AccountDocuments(QWidget):
    def __init__(self, accounts_list, browser, parent=None):
        super().__init__(parent)
        self.accounts_list, self.browser = accounts_list, browser
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.compact_row = QWidget(self)
        compact_layout = QHBoxLayout(self.compact_row)
        compact_layout.setContentsMargins(0, 0, 0, 0)
        compact_layout.addWidget(QLabel("Account"))
        self.selector = QComboBox(self.compact_row)
        self.selector.setAccessibleName("Account whose statements are shown")
        self.selector.setMinimumContentsLength(18)
        self.selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        compact_layout.addWidget(self.selector, 1)
        layout.addWidget(self.compact_row)
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.account_pane = QWidget(self.splitter)
        account_layout = QVBoxLayout(self.account_pane)
        account_layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit(self.account_pane)
        self.search.setPlaceholderText("Find an account")
        self.search.setClearButtonEnabled(True)
        account_layout.addWidget(self.search)
        account_layout.addWidget(accounts_list, 1)
        self.splitter.addWidget(self.account_pane)
        self.splitter.addWidget(browser)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 4)
        self.splitter.setSizes([220, 880])
        layout.addWidget(self.splitter, 1)
        self.selector.currentIndexChanged.connect(self._selected)
        accounts_list.currentItemChanged.connect(self._sync_selector)
        self.search.textChanged.connect(self._filter_accounts)

    def sync_accounts(self):
        selected = self.accounts_list.currentItem()
        selected_id = selected.data(Qt.UserRole) if selected is not None else None
        self._syncing = True
        self.selector.clear()
        for index in range(self.accounts_list.count()):
            item = self.accounts_list.item(index)
            self.selector.addItem(item.text().replace("\n", " · "), item.data(Qt.UserRole))
        self.selector.setCurrentIndex(self.selector.findData(selected_id))
        self._syncing = False
        self._filter_accounts()

    def _sync_selector(self, *_args):
        item = self.accounts_list.currentItem()
        self._syncing = True
        self.selector.setCurrentIndex(self.selector.findData(item.data(Qt.UserRole) if item else None))
        self._syncing = False

    def _selected(self, index):
        if self._syncing:
            return
        selected_id = self.selector.itemData(index)
        for row in range(self.accounts_list.count()):
            if self.accounts_list.item(row).data(Qt.UserRole) == selected_id:
                self.accounts_list.setCurrentRow(row)
                break

    def _filter_accounts(self, *_args):
        words = self.search.text().casefold().split()
        first = None
        for row in range(self.accounts_list.count()):
            item = self.accounts_list.item(row)
            item.setHidden(not all(word in item.text().casefold() for word in words))
            if first is None and not item.isHidden():
                first = row
        selected = self.accounts_list.currentItem()
        if selected is None or selected.isHidden():
            self.accounts_list.setCurrentRow(-1 if first is None else first)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = self.width() < 1050
        self.compact_row.setVisible(stacked)
        self.account_pane.setVisible(not stacked)
        # The compact selector releases the account-list width. Keep the two
        # remaining panes side by side while a readable PDF still fits.
        self.browser.set_stacked(self.width() < 700)
