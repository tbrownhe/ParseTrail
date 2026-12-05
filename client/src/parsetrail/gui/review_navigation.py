"""Local filtering, stable row selection and exact sorting for source review."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget
from shiboken6 import isValid

from parsetrail.gui.form_state import STAGED_FILL, install_table_selection
from parsetrail.gui.review_columns import column_index


def reviewed_elsewhere(row):
    return row is not None and row.entry_key is None and row.status == "Already posted to the ledger"


def tracking_scope_label(scope):
    return {
        "account_total": "Whole account",
        "cash_component": "Cash component only",
        "principal_component": "Loan principal only",
        None: "Not established",
    }.get(scope, (scope or "Not established").replace("_", " ").capitalize())


def review_status_label(status):
    """Keep table labels compact; the row status and tooltip retain full detail."""
    return {
        "Ready for purpose review": "Ready for review",
        "Already posted to the ledger": "Reviewed in another workflow",
        "Enable assumed dates or enter a corrected date": "Review posting date",
        "Cross-source occurrence needs review": "Possible repeat — review needed",
        "Repeated supporting evidence; post the retained row": "Supporting — use retained row",
        "Reviewed zero amount": "$0.00 reviewed · no posting",
    }.get(status, status)


def review_state(row):
    if row.entry_key is not None or reviewed_elsewhere(row) or row.status == "Reviewed zero amount":
        return "reviewed"
    return "ready" if row.status == "Ready for purpose review" else "blocked"


class StagedRowPresentation:
    """Local proposal cues; the immutable financial row never changes state."""

    def set_staged(self, staged, details, changed=()):
        if getattr(self, "_resetting", False):
            # Selection signals emitted by begin/endResetModel may update form
            # cues. A dataChanged notification during that reset is invalid;
            # the completed snapshot refresh projects staging afterward.
            return
        values = (dict(staged), dict(details), frozenset(changed))
        if values == getattr(self, "_stage_presentation", None):
            return
        self._stage_presentation = values
        self.staged, self.staging_details, self.staging_changed = values
        if self.rowCount():
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1))

    def staged_data(self, index, role, row):
        staged = row.row_id in getattr(self, "staged", {})
        choice_column = index.column() == column_index(self, "review_choice")
        if (
            staged
            and index.column() == column_index(self, "state")
            and role in {Qt.DisplayRole, Qt.AccessibleTextRole, Qt.UserRole}
        ):
            from parsetrail.core.ordinary_batch import OrdinaryTransferSelection

            if isinstance(self.staged[row.row_id], OrdinaryTransferSelection):
                return True, "Transfer staged · not posted"
        intent = getattr(self, "pending_transfers", {}).get(row.row_id)
        if not staged and intent is not None and intent.review.action == "pending" and intent.status != "consumed":
            label = {
                "waiting": "Transfer saved · waiting",
                "match_available": "Transfer saved · match available",
                "stale": "Transfer saved · needs review",
                "blocked": "Transfer saved · prerequisites blocked",
            }.get(intent.status, "Transfer designation saved")
            if (choice_column or index.column() == column_index(self, "state")) and role in {
                Qt.DisplayRole,
                Qt.AccessibleTextRole,
                Qt.UserRole,
            }:
                return True, label
            if role == Qt.ToolTipRole:
                return True, f"{label}. No money posted.\nSaved reason: {intent.reason}"
        if staged and role == Qt.BackgroundRole:
            return True, QColor(STAGED_FILL)
        if staged and role == Qt.FontRole and choice_column:
            font = QFont()
            font.setBold(True)
            return True, font
        if choice_column and role in {Qt.DisplayRole, Qt.AccessibleTextRole, Qt.UserRole}:
            proposal = self.staged.get(row.row_id) if staged else None
            current_change = proposal is not None and hasattr(proposal, "action")
            stale_change = current_change and (
                proposal.expected_entry_key != row.entry_key
                or reviewed_elsewhere(row)
                or row.row_id in self.staging_changed
            )
            value = (
                "Staged · needs recheck"
                if stale_change
                or staged
                and not current_change
                and (row.entry_key is not None or reviewed_elsewhere(row))
                else "Return to Needs review · staged"
                if current_change and proposal.action == "needs_review"
                else "Change staged · not saved"
                if current_change
                else "Staged · changes not staged"
                if staged and row.row_id in self.staging_changed
                else "Staged · not saved"
                if staged
                else getattr(self, "owners", {}).get(row.row_id, "Reviewed elsewhere")
                if reviewed_elsewhere(row)
                else "Reviewed · " + (row.purpose or "").replace("_", " ").title()
                if row.entry_key is not None or row.status == "Reviewed zero amount"
                else review_status_label(row.status)
                if review_state(row) == "blocked"
                else "Not staged"
            )
            if current_change and not stale_change and self.staging_details.get(row.row_id):
                value = self.staging_details[row.row_id].splitlines()[0]
            return True, value
        if staged and role == Qt.ToolTipRole:
            return True, self.staging_details.get(row.row_id, "Staged locally; not saved.")
        return False, None


class ReviewProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.words, self.status = (), "needs"
        self.search_field = "description"
        self.tag_accepts = None
        self.setDynamicSortFilter(True)

    def filterAcceptsRow(self, source_row, _parent):
        model = self.sourceModel()
        row = model.rows[source_row]
        if self.tag_accepts is not None and not self.tag_accepts(row.row_id):
            return False
        state = review_state(row)
        if self.status == "needs" and state == "reviewed":
            return False
        if self.status not in {"needs", "all"} and state != self.status:
            return False
        if not self.words:
            return True
        identifiers = getattr(model, "COLUMN_IDS", ())
        columns = (
            (identifiers.index(self.search_field),) if self.search_field in identifiers else range(model.columnCount())
        )
        text = " ".join(str(model.data(model.index(source_row, col)) or "") for col in columns).casefold()
        return all(word in text for word in self.words)

    def lessThan(self, left, right):
        model = self.sourceModel()
        a, b = model.data(left, Qt.UserRole), model.data(right, Qt.UserRole)
        if a == b:
            return model.rows[left.row()].row_id < model.rows[right.row()].row_id
        if a is None or b is None:
            return a is None
        return a < b


class ReviewNavigation(QWidget):
    scope_changed = Signal()
    selection_restored = Signal()
    exact_row_requested = Signal(str)

    def __init__(self, parent, model, table):
        super().__init__(parent)
        self.model, self.table = model, table
        self._reveal_after_refresh = None
        self._queued_reveal = None
        self._reveal_timer = QTimer(self)
        self._reveal_timer.setSingleShot(True)
        self._reveal_timer.timeout.connect(self._finish_reveal)
        self.proxy = ReviewProxy(self)
        self.proxy.setSourceModel(model)
        table.setModel(self.proxy)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        install_table_selection(table)
        table.setProperty("reviewSelectionFocus", table.hasFocus())
        table.installEventFilter(self)
        table.setTabKeyNavigation(False)
        table.setSortingEnabled(True)
        table.sortByColumn(-1, Qt.AscendingOrder)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search_field = QComboBox()
        self.search_field.setAccessibleName("Source transaction search field")
        self.search_field.setToolTip("Choose which transaction field to search, or search All fields.")
        for column, identifier in enumerate(getattr(model, "COLUMN_IDS", ())):
            self.search_field.addItem(str(model.headerData(column, Qt.Horizontal)), identifier)
        self.search_field.addItem("All fields", None)
        description = self.search_field.findData("description")
        self.search_field.setCurrentIndex(description if description >= 0 else self.search_field.count() - 1)
        search_label = QLabel("Search in")
        search_label.setBuddy(self.search_field)
        self.search = QLineEdit()
        self.search.setAccessibleName("Search source transactions")
        self._update_search_help()
        self.proxy.search_field = self.search_field.currentData()
        self.status_filter = QComboBox()
        self.status_filter.setAccessibleName("Review status filter")
        for label, key in (
            ("Needs review", "needs"),
            ("Ready", "ready"),
            ("Blocked", "blocked"),
            ("Reviewed", "reviewed"),
            ("All", "all"),
        ):
            self.status_filter.addItem(label, key)
        self.count = QLabel()
        self.count.setToolTip(
            "Ctrl+click adds or removes rows; Shift selects a range; Ctrl+A selects visible rows only."
        )
        table.selectionModel().selectionChanged.connect(self.update_count)
        self.next_button = QPushButton("Next unstaged")
        self.next_button.setShortcut(QKeySequence("Alt+N"))
        self.next_button.setToolTip("Move to the next visible unstaged row needing review (Alt+N)")
        self.next_button.clicked.connect(self.next_pending)
        layout.addWidget(search_label)
        layout.addWidget(self.search_field)
        layout.addWidget(self.search, 1)
        layout.addWidget(self.status_filter)
        layout.addWidget(self.count)
        layout.addWidget(self.next_button)
        self.search.textChanged.connect(self._filter)
        self.search_field.currentIndexChanged.connect(self._filter)
        self.status_filter.currentIndexChanged.connect(self._filter)
        self.proxy.modelReset.connect(self.update_count)
        self.proxy.rowsInserted.connect(self.update_count)
        self.proxy.rowsRemoved.connect(self.update_count)
        self.model.dataChanged.connect(self.update_count)
        shortcut = QShortcut(QKeySequence.Find, parent)
        shortcut.activated.connect(self.search.setFocus)
        self.update_count()

    def eventFilter(self, watched, event):
        table = getattr(self, "table", None)
        if table is None or not isValid(table):
            return False
        if watched is table and event.type() in {QEvent.FocusIn, QEvent.FocusOut}:
            watched.setProperty("reviewSelectionFocus", event.type() == QEvent.FocusIn)
            watched.viewport().update()
        return super().eventFilter(watched, event)

    def detach(self):
        if isValid(self.table):
            self.table.removeEventFilter(self)

    def _filter(self, *_args):
        selected_ids = {row.row_id for row in self.selected()}
        selection = self.table.selectionModel()
        # A Ctrl-deselected anchor can still own keyboard focus. It must never
        # become an authorizing selection merely because the projection changes.
        current = self.proxy.mapToSource(selection.currentIndex())
        self.proxy.words = tuple(self.search.text().casefold().split())
        self.proxy.search_field = self.search_field.currentData()
        self._update_search_help()
        self.proxy.status = self.status_filter.currentData()
        self.proxy.invalidate()
        restored = QItemSelection()
        for position, row in enumerate(self.model.rows):
            if row.row_id in selected_ids:
                index = self.proxy.mapFromSource(self.model.index(position, 0))
                if index.isValid():
                    restored.select(index, index)
        selection.setCurrentIndex(self.proxy.mapFromSource(current), QItemSelectionModel.NoUpdate)
        selection.select(restored, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.update_count()

        self.scope_changed.emit()

    def _update_search_help(self):
        field = self.search_field.currentText().lower()
        self.search.setPlaceholderText(f"Search {field}")
        self.search.setToolTip(f"Match every search word in {field}, ignoring letter case. Ctrl+F focuses search.")

    def update_count(self, *_args):
        selected = len(self.table.selectionModel().selectedRows())
        self.count.setText(f"{self.proxy.rowCount()} of {len(self.model.rows)} · {selected} selected")
        self.next_button.setEnabled(
            any(
                review_state(row) != "reviewed" and row.row_id not in getattr(self.model, "staged", {})
                for row in (
                    self.model.rows[self.proxy.mapToSource(self.proxy.index(index, 0)).row()]
                    for index in range(self.proxy.rowCount())
                )
            )
        )

    def current(self):
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        # Ctrl may leave currentIndex on a deselected anchor. A single selected
        # row, rather than that anchor, is the only possible single-entry scope.
        current = selected[0] if len(selected) == 1 else self.table.currentIndex()
        index = self.proxy.mapToSource(current)
        return self.model.rows[index.row()] if index.isValid() and index.row() < len(self.model.rows) else None

    def selected(self):
        return tuple(
            self.model.rows[self.proxy.mapToSource(index).row()]
            for index in sorted(self.table.selectionModel().selectedRows(), key=lambda index: index.row())
            if index.isValid() and self.proxy.mapToSource(index).isValid()
        )

    def select_id(self, row_id):
        for i, row in enumerate(self.model.rows):
            if row.row_id == row_id:
                index = self.proxy.mapFromSource(self.model.index(i, 0))
                if index.isValid():
                    self.table.selectRow(index.row())
                    self.table.scrollTo(index, QAbstractItemView.PositionAtCenter)
                    return True
        return False

    def select_ids(self, row_ids):
        """Restore only still-visible members after an explicit category refresh."""
        wanted = set(row_ids)
        selection = self.table.selectionModel()
        selection.blockSignals(True)
        selection.clearSelection()
        for i, row in enumerate(self.model.rows):
            index = self.proxy.mapFromSource(self.model.index(i, 0))
            if row.row_id in wanted and index.isValid():
                selection.select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)
        selection.blockSignals(False)
        self.update_count()
        self.selection_restored.emit()

    def reveal_row(self, row_id):
        """Expose an exact report-linked row, including a reviewed or blocked owner."""
        self.exact_row_requested.emit(row_id)
        self.search.clear()
        self.status_filter.setCurrentIndex(self.status_filter.findData("all"))
        found = self.select_id(row_id)
        if found:
            self._queue_reveal(row_id)
        return found

    def _queue_reveal(self, row_id):
        self._queued_reveal = row_id
        self._reveal_timer.start(0)

    def _finish_reveal(self):
        row_id, self._queued_reveal = self._queued_reveal, None
        selected = self.selected()
        if len(selected) != 1 or selected[0].row_id != row_id:
            return
        # Selecting a row can expand its editor. Reveal after that native
        # callback returns and its layout has consumed the final viewport size.
        owner = self.table.parentWidget()
        if owner is not None and owner.layout() is not None:
            owner.layout().activate()
        self.table.doItemsLayout()
        for position, row in enumerate(self.model.rows):
            if row.row_id == row_id:
                index = self.proxy.mapFromSource(self.model.index(position, 0))
                if index.isValid():
                    self.table.scrollTo(index, QAbstractItemView.PositionAtCenter)
                return

    def reveal_after_refresh(self, row_id):
        """Keep explicit evidence-navigation intent through an in-flight read."""
        self._reveal_after_refresh = row_id

    def next_pending(self):
        count = self.proxy.rowCount()
        if not count:
            return
        start = self.table.currentIndex().row()
        for offset in range(1, count + 1):
            index = self.proxy.index((start + offset) % count, 0)
            row = self.model.rows[self.proxy.mapToSource(index).row()]
            if review_state(row) != "reviewed" and row.row_id not in getattr(self.model, "staged", {}):
                self.table.selectRow(index.row())
                self.table.scrollTo(index)
                return

    def replace(self, rows, selected_row_id=None):
        old = self.current()
        reveal = selected_row_id is not None and (
            old is None or old.row_id != selected_row_id or self._reveal_after_refresh == selected_row_id
        )
        selected_row_id = selected_row_id or (old.row_id if old else None)
        self._reveal_after_refresh = None
        scroll = self.table.verticalScrollBar().value()
        self.model.replace(rows)
        self.update_count()
        if not self.select_id(selected_row_id) and self.proxy.rowCount():
            self.table.selectRow(0)
        if not reveal:
            self.table.verticalScrollBar().setValue(scroll)
        else:
            self._queue_reveal(selected_row_id)
        self.scope_changed.emit()
