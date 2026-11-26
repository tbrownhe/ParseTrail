"""Profile-wide transaction review; local presentation never authorizes a write."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

from PySide6.QtCore import QAbstractItemModel, QItemSelection, QItemSelectionModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabBar,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.v2_builtin_categories import category_labels
from parsetrail.core.v2_ordinary_batch import OrdinaryCategorySelection, OrdinaryTransferSelection
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.core.v2_profile_review import ProfileReviewGroup
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.gui.v2_cash_activity_review import PURPOSE_KINDS, PURPOSE_LABELS
from parsetrail.gui.v2_categories import V2CategoryDialog
from parsetrail.gui.v2_document_browser import profile_revision
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_form_state import (
    STAGED_FILL,
    install_form_styles,
    install_review_tabs,
    install_table_selection,
    set_field_state,
)
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_profile_jobs import ProfileJobs
from parsetrail.gui.v2_review_navigation import review_status_label


def _pending(item):
    return item.pending and not item.row.status.startswith("Repeated supporting")


def _description(item):
    return item.description or "Description not printed"


def _date(item):
    effective = getattr(item.row, "effective_date", None) if item.row.entry_key is not None else None
    return str(effective or item.posting_date or item.source_date or "Unknown")


def _group_key(item):
    # Keep digits and original text: grouping is a visible text aid, not a rule.
    return re.sub(r"\s+", " ", _description(item)).strip().casefold()


def _group_total(rows):
    return sum(row.amount_minor for row in rows) if all(row.amount_minor is not None for row in rows) else None


def _queue_key(item):
    """Present service-declared capabilities without choosing an interpretation."""
    purposes = set(item.row.allowed_purposes)
    if _pending(item) and (not purposes or item.status not in {"Ready for purpose review", "Description needs review"}):
        return "attention"
    if item.amount_minor == 0:
        return "zero"
    if not purposes and item.row.purpose:
        purposes = {item.row.purpose}
    if purposes and purposes <= {"expense", "income_adjustment"}:
        return "outlays"
    if purposes and purposes <= {"income", "expense_refund"}:
        return "receipts"
    return "other"


@dataclass
class _Group:
    name: str
    rows: tuple


class _ReviewTree(QTreeView):
    """Keep merchants readable; narrow windows scroll lower-priority columns."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.model() is not None:
            other_width = sum(self.columnWidth(column) for column in range(self.model().columnCount()) if column != 1)
            self.setColumnWidth(1, max(180, self.viewport().width() - other_width))


class ProfileReviewModel(QAbstractItemModel):
    HEADERS = ("Date", "Description", "Source amount", "Account", "Kind", "State", "Review choice")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nodes = ()
        self.staged = {}
        self.category_labels = {}
        self._parents = {}

    def replace(self, rows, *, grouped=False, column=0, order=Qt.AscendingOrder):
        def key(item):
            if column == 0:
                value = _date(item)
            elif column == 1:
                value = _description(item).casefold()
            elif column == 2:
                value = item.amount_minor
            elif column == 3:
                value = (item.financial_account or "").casefold()
            elif column == 4:
                value = item.kind
            elif column == 5:
                value = item.status
            else:
                selection = self.staged.get(item.row_id)
                value = (
                    f"{getattr(selection, 'purpose', 'transfer')} {getattr(selection, 'category_id', '')}"
                    if selection is not None
                    else f"{item.row.purpose or ''} {item.row.category_id or ''}"
                )
            return value is None, value if value is not None else ""

        rows = tuple(sorted(rows, key=key, reverse=order == Qt.DescendingOrder))
        self.beginResetModel()
        self._parents = {}
        if grouped:
            groups = {}
            for item in rows:
                groups.setdefault(_group_key(item), []).append(item)
            self.nodes = tuple(_Group(_description(items[0]), tuple(items)) for items in groups.values())
            if column == 2:
                self.nodes = tuple(
                    sorted(
                        self.nodes,
                        key=lambda group: (_group_total(group.rows) is None, _group_total(group.rows) or 0),
                        reverse=order == Qt.DescendingOrder,
                    )
                )
            for position, group in enumerate(self.nodes):
                for item in group.rows:
                    self._parents[item.row_id] = position
        else:
            self.nodes = rows
        self.endResetModel()

    def index(self, row, column, parent=QModelIndex()):
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        nodes = parent.internalPointer().rows if parent.isValid() else self.nodes
        return self.createIndex(row, column, nodes[row])

    def parent(self, index):
        if not index.isValid() or isinstance(index.internalPointer(), _Group):
            return QModelIndex()
        position = self._parents.get(index.internalPointer().row_id)
        return self.createIndex(position, 0, self.nodes[position]) if position is not None else QModelIndex()

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            return len(self.nodes)
        node = parent.internalPointer()
        return len(node.rows) if parent.column() == 0 and isinstance(node, _Group) else 0

    def columnCount(self, _parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        node, column = index.internalPointer(), index.column()
        group = isinstance(node, _Group)
        rows = node.rows if group else (node,)
        first = rows[0]
        if role == Qt.BackgroundRole and not group and first.row_id in self.staged:
            return QColor(STAGED_FILL)
        if role == Qt.TextAlignmentRole and column == 2:
            return Qt.AlignRight | Qt.AlignVCenter
        if role not in {Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole}:
            return None
        if group:
            accounts = {row.financial_account for row in rows}
            dates = sorted({_date(row) for row in rows})
            total = _group_total(rows)
            values = (
                dates[0] if len(dates) == 1 else f"{dates[0]} – {dates[-1]}",
                f"{node.name} · {len(rows)} rows",
                f"{_money(total)} total" if total is not None else "Unknown total",
                first.financial_account if len(accounts) == 1 else f"{len(accounts)} accounts",
                first.kind.title() if len({row.kind for row in rows}) == 1 else "Mixed",
                "Expand to inspect; select group to select its rows",
                f"{sum(row.row_id in self.staged for row in rows)} staged",
            )
            if role == Qt.ToolTipRole:
                return (
                    "\n".join(str(value) for value in values)
                    + "\nSource-row amount total. Grouping does not establish a single transaction or posted totals."
                )
        else:
            selection = self.staged.get(first.row_id)
            saved = first.row.entry_key is not None or first.row.status == "Reviewed zero amount"
            choice = (
                "Transfer staged · not posted"
                if isinstance(selection, OrdinaryTransferSelection)
                else f"{PURPOSE_LABELS.get(selection.purpose, selection.purpose)} staged · {self.category_labels.get(selection.category_id, selection.category_id)}"
                if selection is not None
                else f"{PURPOSE_LABELS.get(first.row.purpose, first.row.purpose or 'Reviewed')} · {self.category_labels.get(first.row.category_id, first.row.category_id or 'No category')}"
                if saved
                else "Review owning workflow"
                if first.owner is not None
                else "Unreviewed · not posted"
            )
            provenance = getattr(first.row, "date_provenance", None) or getattr(
                first.row, "posting_date_provenance", None
            )
            values = (
                _date(first) + (f" ({provenance})" if provenance in {"derived", "assumed"} else ""),
                _description(first),
                _money(first.amount_minor),
                first.financial_account or "Not assigned",
                first.kind.title(),
                "Posted"
                if first.row.entry_key is not None
                else "Reviewed zero · no financial entry"
                if saved
                else review_status_label(first.status),
                choice,
            )
            if role == Qt.ToolTipRole:
                return (
                    "\n".join(str(value) for value in values)
                    + "\nOpen original or statement review for source evidence."
                )
        return str(values[column] or "")


class V2GlobalReview(QWidget):
    changed = Signal()
    source_requested = Signal(str, str)
    original_requested = Signal(str)

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.snapshot = None
        self.staged = {}
        self._items = {}
        self._sort_column, self._sort_order = 0, Qt.AscendingOrder
        self._selecting_group = False
        self._restoring_selection = False
        self._selection_items = None
        self._date_selection = ()
        self._queue = "outlays"
        self._queue_drafts = {}
        self._restore_queue_draft = None
        self._read_epoch = 0
        self._active_read = None
        self._loaded_revision = None
        self._pending_save_rows = frozenset()
        self._saved_rows = frozenset()
        self._saved_notice = ""
        self._initial_queue = True
        self._active = True
        self._dirty = True
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Pending transactions")
        heading.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(heading)
        scope = QLabel(
            "All profile accounts · Review across statements. Saved transfers can await their counterpart in Transfers."
        )
        scope.setWordWrap(True)
        layout.addWidget(scope)
        self.queue_tabs = QTabBar()
        self.queue_tabs.setAccessibleName("Pending transaction queues")
        install_review_tabs(self.queue_tabs)
        self._queue_keys = ("outlays", "receipts", "zero", "other", "attention")
        for label in ("Outlays & reductions", "Receipts & credits", "Zero amounts", "Other", "Needs attention"):
            self.queue_tabs.addTab(label)
        self.queue_tabs.currentChanged.connect(self._queue_changed)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search descriptions")
        self.search.setAccessibleName("Search transaction descriptions")
        filters.addWidget(self.search, 2)
        self.account = QComboBox()
        self.account.setAccessibleName("Review account filter")
        self.account.addItem("All accounts", None)
        filters.addWidget(self.account, 1)
        self.state = QComboBox()
        self.state.addItem("Needs review", "pending")
        self.state.addItem("Reviewed", "reviewed")
        self.state.addItem("All transactions", "all")
        self.state.setAccessibleName("Review status filter")
        filters.addWidget(self.state)
        self.group = QCheckBox("Group descriptions")
        self.group.setToolTip(
            "Group identical descriptions ignoring case and repeated whitespace. Expand to inspect and exclude individual rows."
        )
        filters.addWidget(self.group)
        self.date_toggle = QPushButton("Date / kind…")
        self.date_toggle.setCheckable(True)
        filters.addWidget(self.date_toggle)
        self.reload_button = QPushButton("Reload")
        self.reload_button.clicked.connect(self.refresh)
        filters.addWidget(self.reload_button)
        self.cancel_button = QPushButton("Cancel read")
        self.cancel_button.clicked.connect(self._cancel_read)
        filters.addWidget(self.cancel_button)
        layout.addLayout(filters)
        self.extra_filters = QWidget()
        extra_layout = QHBoxLayout(self.extra_filters)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        extra_layout.addWidget(QLabel("From"))
        self.start = QLineEdit()
        self.start.setPlaceholderText("YYYY-MM-DD, optional")
        self.start.setAccessibleName("Review date from")
        extra_layout.addWidget(self.start)
        extra_layout.addWidget(QLabel("Through"))
        self.end = QLineEdit()
        self.end.setPlaceholderText("YYYY-MM-DD, optional")
        self.end.setAccessibleName("Review date through")
        extra_layout.addWidget(self.end)
        self.kind = QComboBox()
        self.kind.addItem("All transaction kinds", None)
        for value in ("cash", "card", "register"):
            self.kind.addItem(value.title(), value)
        self.kind.setAccessibleName("Review transaction kind")
        extra_layout.addWidget(self.kind)
        layout.addWidget(self.extra_filters)
        self.extra_filters.hide()
        self.date_toggle.toggled.connect(self.extra_filters.setVisible)
        layout.addWidget(self.queue_tabs)
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        layout.addWidget(self.counts)
        self.model = ProfileReviewModel(self)
        self.model.staged = self.staged
        self.model.modelAboutToBeReset.connect(self._invalidate_selection)
        self.table = _ReviewTree()
        install_table_selection(self.table)
        self.table.setModel(self.model)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setAccessibleName("Profile-wide transaction review")
        self.table.header().setSectionResizeMode(QHeaderView.Interactive)
        self.table.header().setStretchLastSection(False)
        for column, width in ((0, 125), (1, 180), (2, 110), (3, 145), (4, 60), (5, 130), (6, 125)):
            self.table.setColumnWidth(column, width)
        self.table.header().sortIndicatorChanged.connect(self._sort)
        self.table.selectionModel().selectionChanged.connect(self._selected)
        self.table.clicked.connect(self._group_clicked)
        layout.addWidget(self.table, 1)
        details = QHBoxLayout()
        self.selection_label = QLabel("Select transactions or a description group.")
        details.addWidget(self.selection_label, 1)
        self.original_button = QPushButton("Original document")
        self.original_button.clicked.connect(self._original)
        details.addWidget(self.original_button)
        self.source_button = QPushButton("Statement review…")
        self.source_button.clicked.connect(self._source)
        details.addWidget(self.source_button)
        self.repeat_button = QPushButton("Review possible repeats…")
        self.repeat_button.clicked.connect(self._repeat)
        details.addWidget(self.repeat_button)
        layout.addLayout(details)
        editor = QHBoxLayout()
        editor.addWidget(QLabel("Type"))
        self.purpose = QComboBox()
        self.purpose.setAccessibleName("Selected transactions type")
        self.purpose.currentIndexChanged.connect(self._purposes_changed)
        editor.addWidget(self.purpose, 1)
        editor.addWidget(QLabel("Category"))
        self.category = QComboBox()
        self.category.setAccessibleName("Selected transactions category")
        self.category.currentIndexChanged.connect(self._update_actions)
        editor.addWidget(self.category, 1)
        self.categories_button = QPushButton("Add / edit…")
        self.categories_button.clicked.connect(self._categories)
        editor.addWidget(self.categories_button)
        self.stage_button = QPushButton("Stage selected")
        self.stage_button.clicked.connect(self._stage)
        editor.addWidget(self.stage_button)
        layout.addLayout(editor)
        footer = QHBoxLayout()
        self.summary = QLabel("0 staged · not saved")
        footer.addWidget(self.summary, 1)
        self.remove_button = QPushButton("Unstage selected")
        self.remove_button.clicked.connect(self._unstage)
        footer.addWidget(self.remove_button)
        self.clear_button = QPushButton("Clear set")
        self.clear_button.clicked.connect(self._clear)
        footer.addWidget(self.clear_button)
        self.preview_button = QPushButton("Review set…")
        self.preview_button.clicked.connect(self._preview)
        footer.addWidget(self.preview_button)
        layout.addLayout(footer)
        reason_line = QHBoxLayout()
        reason_line.addWidget(QLabel("Review note"))
        self.reason = QLineEdit("Initial Review")
        self.reason.setAccessibleName("Review set note")
        self.reason.textChanged.connect(self._update_actions)
        reason_line.addWidget(self.reason, 1)
        self.date_label = QLabel("Card date override")
        reason_line.addWidget(self.date_label)
        self.accounting_date = QLineEdit()
        self.accounting_date.setMaximumWidth(155)
        self.accounting_date.setPlaceholderText("Optional YYYY-MM-DD")
        self.accounting_date.setAccessibleName("Explicit card accounting date override")
        self.accounting_date.setToolTip(
            "For selected card rows only. Blank keeps each permitted source date. Retyping an unaccepted guess does not authorize it."
        )
        self.accounting_date.textChanged.connect(self._update_actions)
        reason_line.addWidget(self.accounting_date)
        layout.addLayout(reason_line)
        self.status = QLabel("Loading pending transactions…")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        for signal in (
            self.search.textChanged,
            self.account.currentIndexChanged,
            self.state.currentIndexChanged,
            self.group.toggled,
            self.start.textChanged,
            self.end.textChanged,
            self.kind.currentIndexChanged,
        ):
            signal.connect(self._filter)
        self.refresh()

    def refresh(self, *, force=True):
        self._dirty = True
        if not self._active:
            return
        if self.jobs.writing:
            return
        preferences = self.workspace.preferences()
        profile = self.jobs.profile
        revision = profile_revision(profile)
        key = ("snapshot", self._read_epoch, revision, preferences)
        if self._active_read == key or not force and self._loaded_revision == (revision, preferences):
            return
        if self._loaded_revision != (revision, preferences):
            self._loaded_revision = None
        self._active_read = key

        self.jobs.submit(key, StoreCommand("profile_review_snapshot", kwargs={"preferences": preferences}))

    def set_active(self, active):
        self._active = bool(active)
        if active and self._dirty:
            self.refresh(force=False)

    def invalidate(self, *, read=False):
        if self._loaded_revision == (profile_revision(self.jobs.profile), self.workspace.preferences()):
            return
        self._dirty = True
        self._loaded_revision = None
        self._update_actions()
        if read and self._active:
            self.refresh(force=False)

    def refresh_preserving_draft(self):
        self.refresh(force=False)

    def sync_preferences(self, preferences):
        if self.snapshot is not None and self.snapshot.preferences != preferences:
            self.refresh(force=False)

    def _completed(self, key, result):
        if isinstance(key, tuple) and key[0] == "snapshot":
            snapshot = result
            after = profile_revision(self.jobs.profile)
            if self._active_read == key:
                self._active_read = None
            if (
                key[1] != self._read_epoch
                or key[2] != after
                or after != profile_revision(self.jobs.profile)
                or snapshot.preferences != self.workspace.preferences()
                or self.workspace.profile_path.resolve() != self.jobs.profile
            ):
                self.refresh(force=True)
                return
            self._loaded_revision = (after, snapshot.preferences)
            self._dirty = False
            result = snapshot
            self.snapshot = result
            self._saved_rows = frozenset()
            self.model.category_labels = category_labels(
                (category.id, category.name, category.kind) for category in result.categories
            )
            self._items = {item.row_id: item for item in result.rows}
            previous = self.account.currentData()
            self.account.blockSignals(True)
            self.account.clear()
            self.account.addItem("All accounts", None)
            accounts = {
                item.financial_account_id: item.financial_account for item in result.rows if item.financial_account_id
            }
            for identifier, label in sorted(accounts.items(), key=lambda pair: (pair[1] or "").casefold()):
                self.account.addItem(label or "Unnamed account", identifier)
            self.account.setCurrentIndex(max(0, self.account.findData(previous)))
            self.account.blockSignals(False)
            if self._initial_queue:
                counts = Counter(_queue_key(item) for item in result.rows if _pending(item))
                if not counts["outlays"]:
                    first = next(
                        (queue for queue in ("receipts", "attention", "zero", "other") if counts[queue]), "outlays"
                    )
                    self._queue = first
                    self.queue_tabs.blockSignals(True)
                    self.queue_tabs.setCurrentIndex(self._queue_keys.index(first))
                    self.queue_tabs.blockSignals(False)
            self._initial_queue = False
            self._filter()
            self.status.setText(
                (self._saved_notice + " Current queue checked. " if self._saved_notice else "")
                + "Select rows, choose a type and category, then stage them. Review the complete set before saving."
            )
            self._saved_notice = ""
        elif key == "preview":
            self._show_preview(result)
        else:
            self._read_epoch += 1
            self._active_read = None
            self._loaded_revision = None
            self._saved_rows = self._pending_save_rows
            self._pending_save_rows = frozenset()
            self._saved_notice = f"Saved {len(self._saved_rows)} reviewed transactions."
            self.staged.clear()
            self.reason.setText("Initial Review")
            self._filter()
            self.status.setText(self._saved_notice + " Updating the remaining queue…")
            self.changed.emit()
            self.refresh(force=False)

    def _visible_items(self):
        return tuple(item for node in self.model.nodes for item in (node.rows if isinstance(node, _Group) else (node,)))

    def _filter(self, *_args):
        if self.snapshot is None:
            return
        selected = {item.row_id for item in self.selected_items()}
        previous_purpose, previous_category = self.purpose.currentData(), self.category.currentData()
        previous_date = self.accounting_date.text()
        if self._restore_queue_draft is not None:
            selected, previous_purpose, previous_category, previous_date, scroll = self._restore_queue_draft
            self._restore_queue_draft = None
        else:
            scroll = self.table.verticalScrollBar().value()
        text, account, state = (
            self.search.text().casefold().strip(),
            self.account.currentData(),
            self.state.currentData(),
        )
        start, end, kind = self.start.text().strip(), self.end.text().strip(), self.kind.currentData()
        try:
            for value in (start, end):
                if value:
                    date.fromisoformat(value)
            if start and end and start > end:
                raise ValueError
        except ValueError:
            self.status.setText(
                "Use YYYY-MM-DD dates with From no later than Through. The current rows and staged set are retained."
            )
            return
        scoped = tuple(
            item
            for item in self.snapshot.rows
            if item.row_id not in self._saved_rows
            if (not text or text in _description(item).casefold())
            and (account is None or item.financial_account_id == account)
            and (state == "all" or _pending(item) == (state == "pending"))
            and (kind is None or item.kind == kind)
            and (not start or _date(item) != "Unknown" and _date(item) >= start)
            and (not end or _date(item) != "Unknown" and _date(item) <= end)
        )
        classified = tuple((_queue_key(item), item) for item in scoped)
        counts = Counter(queue for queue, _item in classified)
        self.queue_tabs.blockSignals(True)
        for position, queue in enumerate(self._queue_keys):
            count = counts[queue]
            label = ("Outlays & reductions", "Receipts & credits", "Zero amounts", "Other", "Needs attention")[position]
            self.queue_tabs.setTabText(position, f"{label} ({count})")
            self.queue_tabs.setTabVisible(position, queue not in {"zero", "other"} or count > 0 or self._queue == queue)
        self.queue_tabs.blockSignals(False)
        rows = tuple(item for queue, item in classified if queue == self._queue)
        selection = self.table.selectionModel()
        restoring = self._restoring_selection
        self._restoring_selection = True
        try:
            self.model.replace(rows, grouped=self.group.isChecked(), column=self._sort_column, order=self._sort_order)
            restored = QItemSelection()
            if selected:
                for position, node in enumerate(self.model.nodes):
                    if isinstance(node, _Group):
                        matches = tuple(child for child, item in enumerate(node.rows) if item.row_id in selected)
                        if matches:
                            parent = self.model.index(position, 0)
                            for child in matches:
                                index = self.model.index(child, 0, parent)
                                restored.select(index, index)
                            self.table.expand(parent)
                    elif node.row_id in selected:
                        index = self.model.index(position, 0)
                        restored.select(index, index)
                selection.select(restored, QItemSelectionModel.Select | QItemSelectionModel.Rows)
        finally:
            self._restoring_selection = restoring
        self.purpose.setCurrentIndex(max(0, self.purpose.findData(previous_purpose)))
        self.category.setCurrentIndex(max(0, self.category.findData(previous_category)))
        if {item.row_id for item in self.selected_items()} == selected:
            self.accounting_date.setText(previous_date)
        self.table.verticalScrollBar().setValue(scroll)
        self.counts.setText(
            f"{len(rows)} shown · {sum(_pending(item) for item in self.snapshot.rows)} unreviewed across all accounts"
            + (
                f" · {self.snapshot.excluded_row_count} other activity items require Statement review"
                if self.snapshot.excluded_row_count
                else ""
            )
        )
        if self._saved_rows:
            self.counts.setText(self._saved_notice + " Updating the remaining current queue…")
        self._selected()

    def _queue_changed(self, index):
        if index < 0:
            return
        self._queue_drafts[self._queue] = (
            {item.row_id for item in self.selected_items()},
            self.purpose.currentData(),
            self.category.currentData(),
            self.accounting_date.text(),
            self.table.verticalScrollBar().value(),
        )
        self._queue = self._queue_keys[index]
        self._restore_queue_draft = self._queue_drafts.get(self._queue, (set(), None, None, "", 0))
        self._filter()

    def _sort(self, column, order):
        self._sort_column, self._sort_order = column, order
        self._filter()

    def selected_items(self):
        if self._selection_items is not None:
            return self._selection_items
        selected = {}
        for index in self.table.selectionModel().selectedRows():
            node = index.internalPointer()
            for item in node.rows if isinstance(node, _Group) else (node,):
                selected[item.row_id] = item
        self._selection_items = tuple(selected.values())
        return self._selection_items

    def _invalidate_selection(self):
        self._selection_items = None

    def _group_clicked(self, index):
        node = index.internalPointer()
        if not isinstance(node, _Group) or self._selecting_group:
            return
        self._selecting_group = True
        try:
            parent = index.siblingAtColumn(0)
            self.table.expand(parent)
            selection = self.table.selectionModel()
            selection.select(index, QItemSelectionModel.Deselect | QItemSelectionModel.Rows)
            if node.rows:
                selection.select(
                    QItemSelection(self.model.index(0, 0, parent), self.model.index(len(node.rows) - 1, 0, parent)),
                    QItemSelectionModel.Select | QItemSelectionModel.Rows,
                )
        finally:
            self._selecting_group = False
        self._selected()

    def _selected(self, *_args):
        self._invalidate_selection()
        if self._restoring_selection or self._selecting_group:
            return
        rows = self.selected_items()
        selection = tuple(sorted(item.row_id for item in rows))
        if selection != self._date_selection:
            self._date_selection = selection
            self.accounting_date.clear()
        previous = self.purpose.currentData()
        choices = None
        for item in rows:
            allowed = set(item.row.allowed_purposes) if _pending(item) else set()
            if item.eligible_transfer and _pending(item):
                allowed.add("transfer")
            choices = allowed if choices is None else choices & allowed
        self.purpose.blockSignals(True)
        self.purpose.clear()
        self.purpose.addItem("Choose type", None)
        for value in PURPOSE_LABELS:
            if value in (choices or set()):
                self.purpose.addItem(PURPOSE_LABELS[value], value)
        self.purpose.setCurrentIndex(max(0, self.purpose.findData(previous)))
        self.purpose.blockSignals(False)
        self.selection_label.setText(
            f"{len(rows)} selected · {len({item.source_sha256 for item in rows})} statements"
            if rows
            else "Select transactions or a description group."
        )
        self._purposes_changed()

    def _purposes_changed(self, *_args):
        previous = self.category.currentData()
        purpose = self.purpose.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("No category for transfers" if purpose == "transfer" else "Choose category", None)
        categories = self.snapshot.categories if self.snapshot is not None else ()
        labels = category_labels((category.id, category.name, category.kind) for category in categories)
        for category in categories:
            if category.kind == PURPOSE_KINDS.get(purpose):
                self.category.addItem(labels[category.id], category.id)
        self.category.setCurrentIndex(max(0, self.category.findData(previous)))
        self.category.blockSignals(False)
        self.category.setEnabled(purpose not in {None, "transfer"} and not self.jobs.pending)
        card_selection = bool(self.selected_items()) and all(item.kind == "card" for item in self.selected_items())
        self.date_label.setVisible(card_selection)
        self.accounting_date.setVisible(card_selection)
        self.accounting_date.setEnabled(card_selection and purpose != "transfer" and not self.jobs.pending)
        self._update_actions()

    def _date_issue(self):
        rows = self.selected_items()
        override = self.accounting_date.text().strip()
        if override and self.accounting_date.isEnabled():
            try:
                date.fromisoformat(override)
            except ValueError:
                return "Enter a valid card accounting date as YYYY-MM-DD, or clear the override to retain source dates."
        for item in rows:
            provenance = getattr(item.row, "date_provenance", None)
            blocked_date = item.kind == "card" and (
                not item.posting_date
                or provenance == "assumed"
                and not self.snapshot.preferences.allow_assumed_posting_dates
            )
            if blocked_date and (
                self.purpose.currentData() == "transfer" or not override or override == item.posting_date
            ):
                return "Posting date needs a decision. For card categorization enter a supported accounting date; to accept guessed dates use Settings or Statement review. Transfers keep their qualified source dates."
        return None

    def _proposed(self):
        purpose, category = self.purpose.currentData(), self.category.currentData()
        if purpose is None or (purpose != "transfer" and category is None):
            return {}
        if self._date_issue():
            return {}
        override = (
            date.fromisoformat(self.accounting_date.text().strip())
            if self.accounting_date.isEnabled() and self.accounting_date.text().strip()
            else None
        )
        return {
            item.row_id: OrdinaryTransferSelection(item.row_id, item.pending_transfer_revision_id)
            if purpose == "transfer"
            else OrdinaryCategorySelection(
                item.row_id,
                category,
                purpose,
                accounting_date=override,
                pending_transfer_revision_id=item.pending_transfer_revision_id,
            )
            for item in self.selected_items()
            if _pending(item)
        }

    def _update_actions(self, *_args):
        if not hasattr(self, "preview_button"):
            return
        busy = self.jobs.pending
        current = self._loaded_revision is not None
        selected = self.selected_items()
        applicable = bool(selected) and all(_pending(item) for item in selected) and self.purpose.count() > 1
        purpose = self.purpose.currentData()
        set_field_state(
            self.purpose, "ready" if applicable and purpose is not None else "required" if applicable else "neutral"
        )
        category_applicable = applicable and purpose != "transfer"
        set_field_state(
            self.category,
            "ready"
            if category_applicable and self.category.currentData() is not None
            else "required"
            if category_applicable
            else "neutral",
        )
        proposed = self._proposed() if not busy and current else {}
        self.stage_button.setEnabled(
            bool(
                proposed
                and not busy
                and current
                and any(self.staged.get(key) != value for key, value in proposed.items())
            )
        )
        set_field_state(self.stage_button, "ready" if self.stage_button.isEnabled() else "neutral")
        self.preview_button.setEnabled(bool(self.staged and self.reason.text().strip() and not busy and current))
        set_field_state(self.preview_button, "ready" if self.preview_button.isEnabled() else "neutral")
        hidden = len(self.staged.keys() - {item.row_id for item in self._visible_items()}) if self.staged else 0
        self.summary.setText(f"Profile review set: {len(self.staged)} staged · {hidden} hidden by filters · not saved")
        self.clear_button.setEnabled(bool(self.staged) and not busy)
        self.remove_button.setEnabled(not busy and any(item.row_id in self.staged for item in selected))
        self.original_button.setEnabled(len(selected) == 1 and not busy)
        self.source_button.setEnabled(len({item.source_sha256 for item in selected}) == 1 and not busy)
        self.repeat_button.setEnabled(self.snapshot is not None and current and not busy)
        repeat_action = any(item.status == "Cross-source occurrence needs review" for item in selected) or (
            self._queue == "attention"
            and any(item.status == "Cross-source occurrence needs review" for item in self._visible_items())
        )
        set_field_state(self.repeat_button, "ready" if self.repeat_button.isEnabled() and repeat_action else "neutral")
        self.reload_button.setEnabled(not busy)
        self.cancel_button.setVisible(busy and not self.jobs.writing)
        self.cancel_button.setEnabled(busy and not self.jobs.writing)
        issue = self._date_issue() if not busy and self.snapshot is not None and selected else None
        if issue and not busy:
            self.status.setText(issue)
            set_field_state(self.accounting_date, "required" if self.accounting_date.isEnabled() else "blocked")
        else:
            set_field_state(self.accounting_date, "optional")
            if not busy and self.status.text().startswith(("Posting date needs", "Enter a valid card accounting")):
                self.status.setText(
                    "Your date decision is ready. Stage the selected choices, then review their exact effects before saving."
                )

    def _stage(self):
        if not self.stage_button.isEnabled():
            return
        proposed = self._proposed()
        if len(self.staged.keys() | proposed.keys()) > 2000:
            self.status.setText(
                "A review set can contain up to 2,000 transactions. Save this set before staging more; nothing was dropped."
            )
            return
        self.staged.update(proposed)
        self._update_staging()

    def _unstage(self):
        for item in self.selected_items():
            self.staged.pop(item.row_id, None)
        self._update_staging()

    def _clear(self):
        self.staged.clear()
        self._update_staging()

    def _update_staging(self):
        self.table.viewport().update()
        self._update_actions()

    def _preview(self):
        if not self.preview_button.isEnabled():
            return
        grouped = defaultdict(list)
        for row_id, selection in self.staged.items():
            item = self._items.get(row_id)
            if item is None:
                self.status.setText(
                    "A staged transaction is no longer available. Clear the set and reload before reviewing."
                )
                return
            grouped[(item.source_sha256, item.kind)].append(selection)
        groups = tuple(
            ProfileReviewGroup(source, kind, tuple(selections)) for (source, kind), selections in grouped.items()
        )
        reason, basis, preferences = (
            self.reason.text().strip(),
            self.snapshot.basis_sha256,
            self.workspace.preferences(),
        )
        profile = self.snapshot.profile_sha256
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_profile_review_batch",
                (groups,),
                {
                    "reason": reason,
                    "expected_basis_sha256": basis,
                    "expected_profile_sha256": profile,
                    "preferences": preferences,
                },
            ),
        )

    def _show_preview(self, preview):
        if preview.preferences != self.workspace.preferences():
            self.status.setText("Preferences changed. Reload before reviewing this set.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Review transaction set")
        dialog.resize(820, 560)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"{len(self.staged)} transactions · One confirmation saves the complete exact set"))
        details = QPlainTextEdit()
        details.setReadOnly(True)
        lines = [f"Review note: {preview.reason}", ""]
        labels = category_labels((category.id, category.name, category.kind) for category in self.snapshot.categories)
        account_labels = {
            item.financial_account_id: item.financial_account
            for item in self.snapshot.rows
            if item.financial_account_id
        }
        account_labels.update(labels)
        account_labels["internal:transfer-clearing:USD"] = "Transfer clearing · counterpart unresolved"
        for child in preview.children:
            for selection in child.selections:
                item = self._items[selection.row_id]
                choice = (
                    "Transfer / card repayment · counterpart can remain unresolved"
                    if isinstance(selection, OrdinaryTransferSelection)
                    else f"{PURPOSE_LABELS[selection.purpose]} · {labels.get(selection.category_id, selection.category_id)}"
                )
                lines.append(
                    f"{item.financial_account} · {_date(item)} · {_money(item.amount_minor)} · {_description(item)}\n  {choice}"
                )
        lines.extend(("", "Exact financial effects:"))
        for entry in (*preview.entries, *preview.transfer_entries):
            lines.append(f"{entry.posting_date} · {entry.description}")
            for posting in entry.postings:
                lines.append(
                    f"  {account_labels.get(posting.account_id, posting.account_id)}: {_money(posting.amount_minor)}"
                )
        if preview.zero_reviews:
            lines.append(f"{len(preview.zero_reviews)} zero-amount classifications · no financial entries")
        lines.append(
            "\nSource evidence is unchanged. Canceling this confirmation saves nothing. The set is saved together."
        )
        details.setPlainText("\n".join(lines))
        layout.addWidget(details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        confirm = buttons.addButton("Confirm and save set", QDialogButtonBox.AcceptRole)
        confirm.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_disposable(dialog) != QDialog.Accepted:
            self.status.setText("Review cancelled · nothing saved. Your staged set is retained.")
            return
        if (
            preview.preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile or preferences changed. Reload and review the set again.")
            return
        self.jobs.submit("save", StoreCommand("post_profile_review_batch", (preview,)), write=True)
        self._pending_save_rows = frozenset(
            selection.row_id for child in preview.children for selection in child.selections
        )

    def _source(self):
        rows = self.selected_items()
        if rows:
            self.source_requested.emit(rows[0].source_sha256, rows[0].row_id)

    def _original(self):
        rows = self.selected_items()
        if len(rows) == 1:
            self.original_requested.emit(rows[0].source_sha256)

    def _categories(self):
        old_ids = {category.id for category in self.snapshot.categories} if self.snapshot is not None else set()
        dialog = V2CategoryDialog(self.workspace.profile_path, self)
        kind = PURPOSE_KINDS.get(self.purpose.currentData())
        if kind is not None:
            dialog.add_kind.setCurrentIndex(dialog.add_kind.findData(kind))
        dialog.begin_add()
        try:
            dialog.exec()
            # Consume the dialog's already-read category data before GUI-thread
            # disposal. The full financial read below still refreshes its basis.
            if dialog._readable and self.snapshot is not None:
                categories = dialog._category_accounts
                selected = dialog.categories.currentItem()
                selected_id = selected.data(Qt.UserRole) if selected is not None else None
                self.snapshot = replace(self.snapshot, categories=categories)
                self.model.category_labels = category_labels(
                    (category.id, category.name, category.kind) for category in categories
                )
                self._purposes_changed()
                if selected_id is not None and selected_id not in old_ids:
                    index = self.category.findData(selected_id)
                    if index >= 0:
                        self.category.setCurrentIndex(index)
        finally:
            dialog.deleteLater()
        self.refresh()

    def _repeat(self):
        if not self.repeat_button.isEnabled():
            return
        from parsetrail.gui.v2_source_overlap_review import V2SourceOverlapReview

        selected = self.selected_items()
        focus = (
            selected[0].row_id
            if len(selected) == 1 and selected[0].status == "Cross-source occurrence needs review"
            else None
        )
        dialog = V2SourceOverlapReview(
            self.jobs.profile,
            self,
            focus_row_id=focus,
            focus_requires_review=focus is not None,
            initial_search=self.search.text(),
        )
        exec_disposable(dialog)
        if dialog.saved_changes:
            self._read_epoch += 1
            self._loaded_revision = None
            self.changed.emit()
            self.refresh(force=False)

    def _busy(self, busy):
        if busy:
            self.status.setText(
                "Saving confirmed review set…"
                if self.jobs.writing
                else self._saved_notice + " Updating current review data…"
                if self._saved_notice
                else "Preparing verified review data…"
            )
        self._update_actions()

    def _cancel_read(self):
        if self.jobs.cancel_reads():
            self._active_read = None
            self.status.setText(
                self._saved_notice + " Current-queue refresh cancelled; reload to continue."
                if self._saved_notice
                else "Preparation cancelled · nothing saved. Your staged review set is retained; reload or review it again when ready."
            )

    def _failed(self, _key, error):
        self._active_read = None
        self._loaded_revision = None
        self._pending_save_rows = frozenset()
        if isinstance(error, ProfileCommitUncertain):
            self.status.setText(
                "The saved outcome is unconfirmed. Reload saved history before confirming this review set again."
            )
            self._update_actions()
            return
        self.status.setText(
            (
                self._saved_notice + " The updated queue is unavailable; reload to continue. "
                if self._saved_notice
                else "Review could not be confirmed. Saved work and your staged set are retained. Reload and retry. "
            )
            + str(error)
        )

    def has_unsaved_draft(self):
        return bool(self.staged)

    def shutdown(self):
        return self.jobs.close()
