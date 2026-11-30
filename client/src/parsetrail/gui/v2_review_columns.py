"""Semantic review columns, cached tag adapters and header-only layouts."""

from collections import OrderedDict
from dataclasses import replace

from PySide6.QtCore import QItemSelectionModel, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.v2_review_presentation import (
    COLUMN_IDS,
    REQUIRED_COLUMN_IDS,
    ReviewColumnLayout,
    ReviewPresentationPatch,
    canonical_layout,
    default_layout,
)
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_review_presentation import ReviewPresentationController
from parsetrail.gui.v2_tag_badges import TAG_BADGES_ROLE, TagBadgeDelegate, TagBadgeProjector

LABELS = dict(
    zip(
        COLUMN_IDS,
        (
            "Date",
            "Description",
            "Source amount",
            "Review choice",
            "Account",
            "Tags",
            "Transaction kind",
            "Review state",
            "Source date",
            "Posting date",
        ),
        strict=True,
    )
)
WIDTHS = dict(zip(COLUMN_IDS, (170, 180, 100, 160, 125, 140, 100, 160, 140, 150), strict=True))


def column_index(model, identifier):
    return model.COLUMN_IDS.index(identifier)


class _TagProjectionCache(OrderedDict):
    """Bound both small-cell count and retained group membership per snapshot."""

    max_entries = 4096

    def __init__(self, row_count, values=()):
        super().__init__()
        self.member_budget = max(32768, row_count)
        self.member_refs = 0
        for key, projection in values:
            self.remember(key, projection)

    def __getitem__(self, key):
        projection = super().__getitem__(key)
        self.move_to_end(key)
        return projection

    def remember(self, key, projection):
        # Every admitted group fits the snapshot-sized budget. An oversized
        # unknown input remains exact but is not retained as historical state.
        if len(key) > self.member_budget:
            return projection
        if key in self:
            self.member_refs -= len(key)
        super().__setitem__(key, projection)
        self.move_to_end(key)
        self.member_refs += len(key)
        while len(self) > self.max_entries or self.member_refs > self.member_budget:
            evicted, _projection = self.popitem(last=False)
            self.member_refs -= len(evicted)
        return projection


class ReviewTagCells:
    """Data-only tag projection mixed into source models; no cell-time SQL."""

    def column_help(self, section, role):
        if role in {Qt.ToolTipRole, Qt.AccessibleDescriptionRole}:
            identifier = self.COLUMN_IDS[section]
            if identifier == "tags":
                return "Click a tag or +N, or press Enter in a Tags cell, for full kind names and coverage."
            if identifier == "source_amount":
                return "Original source amount and sign. Unknown amounts remain unknown."
            if identifier == "review_choice":
                return "Saved or staged interpretation and material review status. Staged choices are not saved."
        return None

    def set_tag_snapshot(self, snapshot, *, state="loading"):
        self.tag_projector = TagBadgeProjector(snapshot, state=state)
        self._tag_projection_rows = len(snapshot.transactions) if snapshot is not None else 0
        self._tag_projections = _TagProjectionCache(self._tag_projection_rows)
        if hasattr(self, "_sort_orders"):
            self._sort_orders = {
                key: value for key, value in self._sort_orders.items() if self.COLUMN_IDS[key[0]] != "tags"
            }
        column = column_index(self, "tags")
        roles = [Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole, Qt.UserRole, TAG_BADGES_ROLE]
        if self.rowCount():
            self.dataChanged.emit(self.index(0, column), self.index(self.rowCount() - 1, column), roles)
            if hasattr(self, "nodes"):
                for position, node in enumerate(self.nodes):
                    if hasattr(node, "rows") and node.rows:
                        parent = self.index(position, 0)
                        self.dataChanged.emit(
                            self.index(0, column, parent), self.index(len(node.rows) - 1, column, parent), roles
                        )

    def tag_projection(self, row_ids):
        if not hasattr(self, "tag_projector"):
            self.tag_projector = TagBadgeProjector(None)
            self._tag_projection_rows = 0
            self._tag_projections = _TagProjectionCache(0)
        # Group summaries depend on exact membership, not member order. Keep
        # the already immutable model group key; single-row painting stays O(1).
        key = row_ids if isinstance(row_ids, frozenset) else tuple(row_ids)
        if len(key) > 1 and not isinstance(key, frozenset):
            key = frozenset(key)
        if isinstance(key, frozenset) and len(key) <= 1:
            key = tuple(key)
        cache = self._tag_projections
        if not isinstance(cache, _TagProjectionCache):
            # Profile projection changes prune old group keys into a plain
            # mapping. Restore its LRU ordering and accounting at that boundary.
            cache = self._tag_projections = _TagProjectionCache(self._tag_projection_rows, cache.items())
        try:
            return cache[key]
        except KeyError:
            return cache.remember(key, self.tag_projector.for_rows(key))

    def tag_data(self, row_ids, role):
        projection = self.tag_projection(row_ids)
        if role == TAG_BADGES_ROLE:
            return projection
        if role == Qt.UserRole:
            return projection.sort_text
        if role in {Qt.DisplayRole, Qt.AccessibleTextRole, Qt.ToolTipRole}:
            return projection.accessible_text
        return None


class ReviewColumnsDialog(QDialog):
    def __init__(self, layout, parent=None, *, message="", can_discard=False):
        super().__init__(parent)
        self.setWindowTitle("Review columns")
        self.resize(450, 480)
        self.current_layout = layout
        self.discard_requested = self.reload_requested = False
        outer = QVBoxLayout(self)
        outer.addWidget(QLabel("Choose columns and order. Date and Description stay visible."))
        if message:
            notice = QLabel(message)
            notice.setWordWrap(True)
            notice.setTextFormat(Qt.PlainText)
            notice.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            outer.addWidget(notice)
            reload_button = QPushButton("Reload saved display settings")
            reload_button.clicked.connect(self._reload)
            outer.addWidget(reload_button)
        if can_discard:
            discard = QPushButton("Discard unsaved display settings")
            discard.setToolTip(
                "Discard only unsaved columns and display choices. Saved transactions and tags are preserved."
            )
            discard.clicked.connect(self._discard)
            outer.addWidget(discard)
        self.columns = QListWidget()
        self.columns.setAccessibleName("Review columns, visibility and order")
        outer.addWidget(self.columns)
        moves = QHBoxLayout()
        for text, delta in (("Move up", -1), ("Move down", 1)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, step=delta: self._move(step))
            moves.addWidget(button)
        outer.addLayout(moves)
        self.defaults = QPushButton("Restore defaults")
        self.defaults.clicked.connect(self._defaults)
        outer.addWidget(self.defaults)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        self._populate(layout)

    def _reload(self):
        self.reload_requested = True
        self.accept()

    def _discard(self):
        self.discard_requested = True
        self.accept()

    def _populate(self, layout):
        self.columns.clear()
        for identifier in layout.order:
            item = QListWidgetItem(LABELS[identifier], self.columns)
            item.setData(Qt.UserRole, identifier)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if identifier in layout.hidden else Qt.Checked)
            if identifier in REQUIRED_COLUMN_IDS:
                item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
                item.setToolTip("Required row identity column")
        self.columns.setCurrentRow(0)

    def _move(self, step):
        row = self.columns.currentRow()
        if 0 <= row + step < self.columns.count():
            self.columns.insertItem(row + step, self.columns.takeItem(row))
            self.columns.setCurrentRow(row + step)

    def _defaults(self):
        self.current_layout = default_layout(self.current_layout.family)
        self._populate(self.current_layout)

    def accept(self):
        self.layout_result = self.result_layout()
        super().accept()

    def result_layout(self):
        items = tuple(self.columns.item(row) for row in range(self.columns.count()))
        return replace(
            self.current_layout,
            order=tuple(item.data(Qt.UserRole) for item in items),
            hidden=tuple(item.data(Qt.UserRole) for item in items if item.checkState() == Qt.Unchecked),
        )


class ReviewColumnsController(QObject):
    """Keep model indices and financial selection intact while moving headers."""

    def __init__(self, parent, table, model, profile, *, family, preferences_path=None):
        super().__init__(parent)
        self.table, self.model, self.family = table, model, family
        self.header = table.header() if hasattr(table, "header") else table.horizontalHeader()
        self._applying = False
        self._layout = default_layout(family)
        self._widths = dict(WIDTHS)
        self.button = QPushButton("Columns…", parent)
        self.button.setAccessibleName("Choose review columns")
        self.button.clicked.connect(self.configure)
        self.presentation = ReviewPresentationController(self, profile, preferences_path=preferences_path)
        self.presentation.snapshot_changed.connect(self._snapshot_changed)
        self.presentation.failed.connect(self._failed)
        self.presentation.saved.connect(self._saved)
        self.presentation.discarded.connect(self._discarded)
        self.delegate = TagBadgeDelegate(table)
        table.setItemDelegateForColumn(column_index(model, "tags"), self.delegate)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._save)
        self.header.setSectionsMovable(True)
        self.header.setMinimumSectionSize(24)
        self.header.setContextMenuPolicy(Qt.CustomContextMenu)
        self.header.customContextMenuRequested.connect(self._menu)
        self.apply_layout(self._layout)
        self.header.sectionMoved.connect(self._changed)
        self.header.sectionResized.connect(self._resized)
        self.header.sortIndicatorChanged.connect(self._changed)

    def _snapshot_changed(self, snapshot):
        layout = snapshot.layout(self.family)
        local_patches = (
            self.presentation._pending_patch,
            self.presentation._saving_patch,
            self.presentation._uncertain_patch,
        )
        local_layout = any(
            patch is not None and any(item.family == self.family for item in patch.layouts) for patch in local_patches
        )
        if (
            canonical_layout(layout) != canonical_layout(self._layout)
            and not self.timer.isActive()
            and not local_layout
        ):
            self.apply_layout(layout)
        self.delegate.set_style_snapshot(snapshot)
        self.table.viewport().update()

    def _saved(self, _snapshot):
        self.button.setText("Columns…")
        self.button.setToolTip("")
        self.button.setAccessibleDescription("")

    def _failed(self, message):
        self.button.setText("Columns (attention)…")
        self.button.setToolTip(message)
        self.button.setAccessibleDescription(message)

    def _discarded(self):
        snapshot = self.presentation.snapshot
        self.apply_layout(snapshot.layout(self.family) if snapshot is not None else default_layout(self.family))
        self._saved(None)

    def apply_layout(self, layout):
        owner = self.parent()
        navigation = getattr(owner, "navigation", None)
        if navigation is not None:
            selected_ids = {row.row_id for row in navigation.selected()}
        else:
            selected_ids = {row.row_id for row in owner.selected_items()}
        selection = self.table.selectionModel()
        current = selection.currentIndex()
        focused_id = focused_group = None
        if current.isValid():
            if navigation is not None:
                source = navigation.proxy.mapToSource(current)
                if source.isValid():
                    focused_id = self.model.rows[source.row()].row_id
            else:
                node = current.internalPointer()
                focused_id = getattr(node, "row_id", None)
                focused_group = getattr(node, "member_ids", None)
        focused_column = current.column() if current.isValid() else 0
        blocked = selection.blockSignals(True)
        self._applying = True
        try:
            self.header.setStretchLastSection(False)
            defaults = WIDTHS | (
                {"date": 125, "source_amount": 95, "review_choice": 140, "account": 115, "tags": 120}
                if self.family == "statement"
                else {}
            )
            defaults["kind"] = max(
                135, defaults["kind"], self.header.fontMetrics().horizontalAdvance(LABELS["kind"]) + 32
            )
            widths = dict(layout.widths)
            self._widths = defaults | widths
            for visual, identifier in enumerate(layout.order):
                logical = column_index(self.model, identifier)
                self.header.moveSection(self.header.visualIndex(logical), visual)
                self.table.setColumnHidden(logical, identifier in layout.hidden)
                self.header.setSectionResizeMode(logical, QHeaderView.Interactive)
                self.table.setColumnWidth(logical, widths.get(identifier, defaults[identifier]))
            logical = column_index(self.model, layout.sort_column)
            order = Qt.DescendingOrder if layout.sort_descending else Qt.AscendingOrder
            if self.header.sortIndicatorSection() != logical or self.header.sortIndicatorOrder() != order:
                self.table.sortByColumn(logical, order)
            if self.table.isColumnHidden(focused_column):
                focused_column = column_index(self.model, "date")
            self._layout = layout
            # Rebuild row rectangles from the exact pre-layout IDs. Hiding a
            # previously missing cell cannot turn a partial selection into
            # authority; group headers never acquire newly shown members.
            selection.clearSelection()
            if navigation is not None:
                for position, row in enumerate(self.model.rows):
                    if row.row_id in selected_ids:
                        index = navigation.proxy.mapFromSource(self.model.index(position, 0))
                        if index.isValid():
                            selection.select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)
            else:
                owner._select_ids(selected_ids)
                owner._invalidate_selection()
                self.model.set_selected_ids(selected_ids)
            if navigation is not None:
                for position, row in enumerate(self.model.rows):
                    if row.row_id == focused_id:
                        index = navigation.proxy.mapFromSource(self.model.index(position, focused_column))
                        selection.setCurrentIndex(index, QItemSelectionModel.NoUpdate)
                        break
            else:
                for position, node in enumerate(self.model.nodes):
                    if (
                        getattr(node, "row_id", None) == focused_id
                        and focused_id is not None
                        or (focused_group is not None and getattr(node, "member_ids", None) == focused_group)
                    ):
                        selection.setCurrentIndex(
                            self.model.index(position, focused_column), QItemSelectionModel.NoUpdate
                        )
                        break
                    if hasattr(node, "rows"):
                        parent = self.model.index(position, 0)
                        for child, row in enumerate(node.rows):
                            if row.row_id == focused_id:
                                selection.setCurrentIndex(
                                    self.model.index(child, focused_column, parent), QItemSelectionModel.NoUpdate
                                )
                                break
        finally:
            self._applying = False
            selection.blockSignals(blocked)

    def capture(self):
        identifiers = self.model.COLUMN_IDS
        sort = self.header.sortIndicatorSection()
        return ReviewColumnLayout(
            self.family,
            tuple(identifiers[self.header.logicalIndex(index)] for index in range(self.header.count())),
            tuple(identifier for index, identifier in enumerate(identifiers) if self.table.isColumnHidden(index)),
            tuple(
                (identifier, max(24, min(4096, self.table.columnWidth(index) or self._widths[identifier])))
                for index, identifier in enumerate(identifiers)
            ),
            identifiers[sort] if sort >= 0 else "date",
            self.header.sortIndicatorOrder() == Qt.DescendingOrder,
        )

    def _changed(self, *_args):
        if not self._applying:
            self._layout = self.capture()
            self.timer.start(350)

    def _resized(self, logical, _old, width):
        if width > 0:
            self._widths[self.model.COLUMN_IDS[logical]] = width
        self._changed()

    def _save(self):
        self.presentation.save_patch(ReviewPresentationPatch(layouts=(self._layout,)))

    def configure(self):
        dialog = ReviewColumnsDialog(
            self.capture(),
            self.table.window(),
            message=self.presentation.last_error,
            can_discard=self.presentation.can_discard_pending,
        )
        if exec_disposable(dialog) == QDialog.Accepted:
            if dialog.reload_requested:
                self.presentation.reload()
                return
            if dialog.discard_requested:
                self.presentation.discard_pending()
                return
            self.apply_layout(dialog.layout_result)
            self._save()

    def _menu(self, point):
        menu = QMenu(self.header)
        menu.addAction("Columns…", self.configure)
        menu.exec(self.header.mapToGlobal(point))
        menu.deleteLater()

    def prepare_close(self):
        """Flush optional changes before any sibling controller is disposed."""
        if self.timer.isActive():
            self.timer.stop()
            self._save()
        controller = self.presentation
        return not (
            controller.jobs.writing or controller._pending_patch is not None or controller._uncertain_patch is not None
        )

    def close(self):
        if not self.prepare_close():
            return False
        if not self.presentation.close():
            return False
        self.delegate.detach()
        return True
