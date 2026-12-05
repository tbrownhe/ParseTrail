"""Profile-wide transaction review; local presentation never authorizes a write."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import date

from PySide6.QtCore import (
    QAbstractItemModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction, QColor, QFontMetrics, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QTabBar,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.builtin_categories import category_labels
from parsetrail.core.description_clustering import MATCH_BREADTH_PRESETS, ClusterConfig
from parsetrail.core.ordinary_batch import OrdinaryTransferSelection
from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.gui.asset_purchase_choice import (
    ASSET_PURPOSES,
    asset_edit_target,
    asset_labels,
    create_asset_draft,
    populate_destinations,
    saved_destination,
)
from parsetrail.gui.cash_activity_review import PURPOSE_KINDS, PURPOSE_LABELS
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.description_cluster_jobs import DescriptionClusterJobs
from parsetrail.gui.document_browser import profile_revision
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import (
    STAGED_FILL,
    install_form_styles,
    install_review_tabs,
    install_table_selection,
    set_field_state,
)
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.ordinary_change_presentation import (
    INITIAL_REASON,
    KEEP_SAVED_TYPE,
    OrdinaryChangePlan,
    automatic_plan_reason,
    change_refusal_guidance,
    confirm_changes,
    draft_changed,
    propose_changes,
    reason_issue,
    shared_targets,
    stage_guidance,
    staged_choice,
    workflow_label,
)
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs, window_write_pending
from parsetrail.gui.review_activity import ReviewActivity
from parsetrail.gui.review_columns import ReviewColumnsController, ReviewTagCells
from parsetrail.gui.review_navigation import review_state, review_status_label
from parsetrail.gui.transaction_tags import TagReviewBar

_CHOICE_GUIDANCE = "Select rows, choose a type and destination, then stage them. Review the complete set before saving."
_STAGED_CHOICE_GUIDANCE = "Already staged. To replace: choose type and destination, then Stage selected."
_DATE_CHOICE_GUIDANCE = (
    "Your date decision is ready. Stage the selected choices, then review their exact effects before saving."
)
_STAGE_GUIDANCE = "Choices staged. Review the exact set before saving."
_SAVED_TYPES = (
    ("Expenses & refunds", "expense", frozenset({"expense", "expense_refund"})),
    ("Income & adjustments", "income", frozenset({"income", "income_adjustment"})),
    ("Transfers / card payments", "transfer", frozenset({"transfer"})),
    ("Asset purchases & returns", "asset_purchase", frozenset({"asset_purchase", "asset_purchase_return"})),
    ("Sale proceeds", "sale_proceeds", frozenset({"sale_proceeds"})),
    ("Insurance recovery", "insurance_recovery", frozenset({"insurance_recovery"})),
)
_NO_SAVED_VALUE = "__none__"


def _pending(item):
    return item.pending and not item.row.status.startswith("Repeated supporting")


def _description(item):
    return item.description or "Description not printed"


def _date(item):
    effective = getattr(item.row, "effective_date", None) if item.row.entry_key is not None else None
    return str(effective or item.posting_date or item.source_date or "Unknown")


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
    if purposes and purposes <= {"expense", "income_adjustment", "asset_purchase"}:
        return "outlays"
    if purposes and purposes <= {"income", "expense_refund", "asset_purchase_return"}:
        return "receipts"
    return "other"


@dataclass
class _Group:
    name: str
    rows: tuple
    definition: object = None
    values: tuple = ()
    total_minor: int | None = None
    scope_count: int = 0
    selected_count: int = 0
    staged_count: int = 0
    member_ids: frozenset = frozenset()
    attention_count: int = 0
    attention_detail: str = ""


class _ReviewTree(QTreeView):
    """Keep merchants readable; narrow windows scroll lower-priority columns."""


class ProfileReviewModel(ReviewTagCells, QAbstractItemModel):
    COLUMN_IDS = (
        "date",
        "description",
        "source_amount",
        "account",
        "kind",
        "state",
        "review_choice",
        "tags",
        "source_date",
        "posting_date",
    )
    HEADERS = (
        "Date",
        "Description",
        "Source amount",
        "Account",
        "Transaction kind",
        "Review state",
        "Review choice",
        "Tags",
        "Source date",
        "Posting date",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nodes = ()
        self.staged = {}
        self.category_labels = {}
        self.capabilities = {}
        self._parents = {}
        self.selected_ids = frozenset()
        self._staged_values = {}
        self._prepared_rows = ()
        self._prepared_by_id = {}
        self._dates = {}
        self._descriptions = {}
        self._exact_keys = {}
        self._sort_orders = {}
        self._group_summaries = {}
        self._next_group_summaries = {}
        self._projection_key = None

    def prepare(self, rows):
        """Bound reusable sort/group facts to one immutable source snapshot."""
        rows = self._prepared_rows = tuple(rows)
        self._prepared_by_id = {item.row_id: item for item in rows}
        self._dates = {item.row_id: _date(item) for item in rows}
        self._descriptions = {item.row_id: _description(item) for item in rows}
        self._exact_keys = {
            identifier: re.sub(r"\s+", " ", text).strip().casefold() for identifier, text in self._descriptions.items()
        }
        self._sort_orders.clear()
        self._group_summaries.clear()
        self._projection_key = None

    def _group(self, name, rows, definition=None):
        member_ids = frozenset(item.row_id for item in rows)
        scope_count = len(definition.member_ids) if definition is not None else len(rows)
        key = name, definition is not None, scope_count, member_ids
        summary = self._group_summaries.get(key)
        if summary is None:
            summary = self._group_summary(name, rows, definition, scope_count)
        self._next_group_summaries[key] = summary
        values, total, attention_count, attention_detail = summary
        return _Group(
            name,
            rows,
            definition,
            values,
            total,
            scope_count,
            len(member_ids & self.selected_ids),
            len(member_ids & self.staged.keys()),
            member_ids,
            attention_count,
            attention_detail,
        )

    def _group_summary(self, name, rows, definition, scope_count):
        accounts = {item.financial_account for item in rows}
        dates = sorted({self._dates[item.row_id] for item in rows})
        kinds = {item.kind for item in rows}
        variants = len({item.description for item in rows})
        total = _group_total(rows)
        values = (
            dates[0]
            if len(dates) == 1
            else f"{dates[0]}\n– {dates[-1]}"
            if definition is not None
            else f"{dates[0]} – {dates[-1]}",
            f"{name} · {len(rows)} rows"
            if definition is None
            else f"{name}\n{len(rows)} of {scope_count} shown · {variants} descriptions",
            f"{_money(total)} total" if total is not None else "Unknown total",
            rows[0].financial_account if len(accounts) == 1 else f"{len(accounts)} accounts",
            rows[0].kind.title() if len(kinds) == 1 else "Mixed",
            "Suggested wording group" if definition is not None else "Exact description group",
        )
        attention = Counter(
            review_status_label(item.row.status) for item in rows if review_state(item.row) == "blocked"
        )
        return (
            values,
            total,
            sum(attention.values()),
            "; ".join(f"{label} ({count})" for label, count in sorted(attention.items())),
        )

    def set_selected_ids(self, identifiers):
        identifiers = frozenset(identifiers)
        changed = self.selected_ids ^ identifiers
        self.selected_ids = identifiers
        affected = set()
        for identifier in changed:
            position = self._parents.get(identifier)
            if position is not None:
                self.nodes[position].selected_count += 1 if identifier in identifiers else -1
                affected.add(position)
        self._notify_groups(affected)

    def sync_staging(self):
        previous, current = self._staged_values, dict(self.staged)
        self._staged_values = current
        changed = {key for key in previous.keys() | current.keys() if previous.get(key) != current.get(key)}
        affected = set()
        for identifier in changed:
            position = self._parents.get(identifier)
            if position is not None:
                self.nodes[position].staged_count += int(identifier in current) - int(identifier in previous)
                affected.add(position)
        for key in tuple(self._sort_orders):
            if self.COLUMN_IDS[key[0]] in {"state", "review_choice"}:
                self._sort_orders.pop(key)
        self._notify_groups(affected)

    def _notify_groups(self, positions):
        for position in sorted(positions):
            self.dataChanged.emit(
                self.index(position, 0),
                self.index(position, self.columnCount() - 1),
                [Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole],
            )

    def replace(self, rows, *, grouped=False, clusters=None, column=0, order=Qt.AscendingOrder):
        rows = tuple(rows)
        if any(self._prepared_by_id.get(item.row_id) is not item for item in rows):
            self.prepare(rows)
        if self._staged_values != self.staged:
            self.sync_staging()

        identifier = self.COLUMN_IDS[column]

        def key(item):
            if identifier == "date":
                value = self._dates[item.row_id]
            elif identifier == "description":
                value = self._descriptions[item.row_id].casefold()
            elif identifier == "source_amount":
                value = item.amount_minor
            elif identifier == "account":
                value = (item.financial_account or "").casefold()
            elif identifier == "kind":
                value = item.kind
            elif identifier == "state":
                value = self.state_label(item)
            elif identifier == "tags":
                value = self.tag_projection((item.row_id,)).sort_text
            elif identifier in {"source_date", "posting_date"}:
                value = getattr(item, identifier, None)
            else:
                selection = self.staged.get(item.row_id)
                value = (
                    f"{getattr(selection, 'purpose', 'transfer')} {getattr(selection, 'category_id', '')}"
                    if selection is not None
                    else f"{item.row.purpose or ''} {item.row.category_id or ''}"
                )
            return value is None, value if value is not None else "", item.row_id

        sort_key = column, order
        if sort_key not in self._sort_orders:
            self._sort_orders[sort_key] = tuple(
                sorted(self._prepared_rows, key=key, reverse=order == Qt.DescendingOrder)
            )
        shown = {item.row_id for item in rows}
        rows = tuple(item for item in self._sort_orders[sort_key] if item.row_id in shown)
        # prepare() invalidates on every accepted snapshot, even when IDs are
        # unchanged. Immutable item identity is checked above; fit definitions,
        # ordering and labels remain separate presentation dependencies.
        projection_key = (
            tuple(item.row_id for item in rows),
            grouped,
            clusters,
            column,
            order,
            tuple(self.category_labels.items()),
            tuple(self.staged.items()) if identifier in {"state", "review_choice"} else None,
        )
        if self._projection_key == projection_key:
            return False
        self.beginResetModel()
        self._parents = {}
        self._staged_values = dict(self.staged)
        self._next_group_summaries = {}
        if clusters is not None:
            by_id = {item.row_id: item for item in rows}
            position = {item.row_id: index for index, item in enumerate(rows)}
            nodes = []
            for definition in clusters:
                members = tuple(by_id[identifier] for identifier in definition.member_ids if identifier in by_id)
                if not members:
                    continue
                members = tuple(sorted(members, key=lambda item: position[item.row_id]))
                nodes.append(
                    members[0]
                    if definition.method == "singleton"
                    else self._group(definition.label or self._descriptions[members[0].row_id], members, definition)
                )
            self.nodes = tuple(
                sorted(
                    nodes,
                    key=lambda node: (
                        min(position[item.row_id] for item in node.rows)
                        if isinstance(node, _Group)
                        else position[node.row_id]
                    ),
                )
            )
        elif grouped:
            groups = {}
            for item in rows:
                groups.setdefault(self._exact_keys[item.row_id], []).append(item)
            self.nodes = tuple(
                self._group(self._descriptions[items[0].row_id], tuple(items)) for items in groups.values()
            )
        else:
            self.nodes = rows
        if grouped or clusters is not None:
            if identifier == "source_amount":
                self.nodes = tuple(
                    sorted(
                        self.nodes,
                        key=lambda node: (
                            (node.total_minor if isinstance(node, _Group) else node.amount_minor) is None,
                            (node.total_minor if isinstance(node, _Group) else node.amount_minor) or 0,
                        ),
                        reverse=order == Qt.DescendingOrder,
                    )
                )
            for position, group in enumerate(self.nodes):
                if not isinstance(group, _Group):
                    continue
                for item in group.rows:
                    self._parents[item.row_id] = position
        # Retain at most the current shown projection, not every historical
        # search subset. Sorts/queries showing the same members reuse its facts.
        self._group_summaries, self._next_group_summaries = self._next_group_summaries, {}
        if hasattr(self, "_tag_projections"):
            current_groups = {node.member_ids for node in self.nodes if isinstance(node, _Group)}
            self._tag_projections = {
                key: value
                for key, value in self._tag_projections.items()
                if not isinstance(key, frozenset) or key in current_groups
            }
        self.endResetModel()
        self._projection_key = projection_key
        return True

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
        return self.column_help(section, role) if orientation == Qt.Horizontal else None

    def state_label(self, item):
        selection = self.staged.get(item.row_id)
        capability = self.capabilities.get(item.row_id)
        if selection is not None and hasattr(selection, "action"):
            allowed = capability is not None and (
                capability.can_return_to_review if selection.action == "needs_review" else capability.can_classify
            )
            if selection.expected_entry_key != item.row.entry_key or capability is not None and not allowed:
                return "Staged · needs recheck"
            if selection.action == "needs_review":
                return "Return to Needs review · staged"
            if item.row.entry_key is not None or capability is not None and capability.state != "pending":
                return "Change staged · not saved"
            return "Staged · not saved"
        if capability is not None and capability.state == "pending_transfer":
            return "Transfer saved · not posted"
        if item.row.entry_key is not None:
            return "Posted"
        if item.row.status == "Reviewed zero amount":
            return "Reviewed zero · no financial entry"
        if item.owner is not None and item.owner.owner_kind == "asset_event":
            return "Posted · asset history"
        if item.notice_review is not None:
            return "Acknowledged · no posting"
        return review_status_label(item.status)

    def choice_text(self, item):
        """One display/search projection of the visible review choice."""
        selection = self.staged.get(item.row_id)
        capability = self.capabilities.get(item.row_id)
        transfer_saved = capability is not None and capability.state == "pending_transfer"
        saved = (
            item.row.entry_key is not None
            or item.row.status == "Reviewed zero amount"
            or item.owner is not None
            and item.row.purpose is not None
            and item.row.category_id is not None
        )
        choice = (
            staged_choice(selection, self.category_labels, PURPOSE_LABELS)
            if selection is not None and hasattr(selection, "action")
            else "Transfer designation saved · not posted"
            if transfer_saved
            else "Transfer staged · not posted"
            if isinstance(selection, OrdinaryTransferSelection)
            else f"{PURPOSE_LABELS.get(selection.purpose, selection.purpose)} staged · {self.category_labels.get(selection.category_id, selection.category_id)}"
            if selection is not None
            else item.review_summary
            if item.review_summary
            else f"{PURPOSE_LABELS.get(item.row.purpose, item.row.purpose or 'Reviewed')} · {self.category_labels.get(saved_destination(capability) if capability is not None else item.row.category_id, 'No category')}"
            if saved
            else "Review loan activity"
            if capability is not None and capability.owning_workflow in {"loan_activity", "loan", "origination"}
            else "Review owning workflow"
            if item.owner is not None
            else "Unreviewed · not posted"
        )
        return choice + (" · " + self.state_label(item) if selection is None else "")

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        node, column = index.internalPointer(), index.column()
        group = isinstance(node, _Group)
        rows = node.rows if group else (node,)
        first = rows[0]
        identifier = self.COLUMN_IDS[column]
        if identifier == "tags":
            return self.tag_data(node.member_ids if group else (node.row_id,), role)
        if identifier in {"source_date", "posting_date"}:
            dates = sorted({str(getattr(item, identifier, None) or "Unknown") for item in rows})
            value = " – ".join(dict.fromkeys((dates[0], dates[-1])))
            return value if role in {Qt.DisplayRole, Qt.AccessibleTextRole, Qt.ToolTipRole} else None
        if role == Qt.SizeHintRole and group and node.definition is not None:
            return QSize(0, 2 * QFontMetrics(QApplication.font()).lineSpacing() + 8)
        if role == Qt.BackgroundRole and not group and first.row_id in self.staged:
            return QColor(STAGED_FILL)
        if role == Qt.TextAlignmentRole and identifier == "source_amount":
            return Qt.AlignRight | Qt.AlignVCenter
        if role not in {Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole}:
            return None
        if group:
            choice = (
                f"{node.selected_count} of {len(rows)} shown selected\n{node.staged_count} staged"
                if node.definition is not None
                else f"{node.selected_count} of {len(rows)} shown selected · {node.staged_count} staged"
            )
            if node.attention_count:
                choice += f" · {node.attention_count} need attention"
            if role == Qt.ToolTipRole:
                return (
                    "\n".join(str(value) for value in (*node.values, choice))
                    + f"\n{len(rows)} shown of {node.scope_count} in this group’s fit scope."
                    + ("\nPartly selected." if 0 < node.selected_count < len(rows) else "")
                    + (f"\nReview blockers: {node.attention_detail}" if node.attention_detail else "")
                    + "\nSource-row amount total. Grouping does not establish a single transaction or posted totals."
                )
            return choice if identifier == "review_choice" else str(node.values[column] or "")
        else:
            provenance = getattr(first.row, "date_provenance", None) or getattr(
                first.row, "posting_date_provenance", None
            )
            values = (
                _date(first) + (f" ({provenance})" if provenance in {"derived", "assumed"} else ""),
                _description(first),
                _money(first.amount_minor),
                first.financial_account or "Not assigned",
                first.kind.title(),
                self.state_label(first),
                self.choice_text(first),
            )
            if role == Qt.ToolTipRole:
                return (
                    "\n".join(str(value) for value in values)
                    + "\nOpen original or statement review for source evidence."
                )
        return str(values[column] or "")


class GlobalReview(QWidget):
    changed = Signal()
    source_requested = Signal(str, str)
    original_requested = Signal(str)

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.snapshot = None
        self.staged = {}
        self.asset_drafts = {}
        self._staged_reason = ""
        self._capabilities = {}
        self._items = {}
        self._sort_column, self._sort_order = 0, Qt.AscendingOrder
        self._selecting_group = False
        self._restoring_selection = False
        self._selection_items = None
        self._date_selection = ()
        self._note_selection = ()
        self._queue = "outlays"
        self._browse_state = "pending"
        self._queue_drafts = {}
        self._restore_queue_draft = None
        self._read_epoch = 0
        self._active_read = None
        self._loaded_revision = None
        self._pending_save_rows = frozenset()
        self._saved_rows = frozenset()
        self._saved_notice = ""
        self._outcome_notice = ""
        self._initial_queue = True
        self._description_presentation = workspace.presentation_path("review-descriptions.json")
        self._description_mode, self._matching_preset, self._ignore_references, self._merchant_variants = (
            self._read_description_presentation()
        )
        self._activity_phase = "Loading review data…"
        self._cluster_key = self._cluster_result = self._cluster_blocked = None
        self._cluster_scope_ids = frozenset()
        self._cluster_message = ""
        self.cluster_jobs = DescriptionClusterJobs(self)
        self.cluster_jobs.completed.connect(self._cluster_completed)
        self.cluster_jobs.failed.connect(self._cluster_failed)
        self.cluster_jobs.busy_changed.connect(self._cluster_busy)
        self._active = True
        self._dirty = True
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        heading = self.heading = QLabel("Transaction review")
        heading.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(heading)
        scope = QLabel(
            "All profile accounts · Review across statements. Saved transfers can await their counterpart in Transfers."
        )
        scope.setWordWrap(True)
        layout.addWidget(scope)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.queue_tabs = QTabBar()
        self.queue_tabs.setAccessibleName("Transaction review queues")
        install_review_tabs(self.queue_tabs)
        self._queue_keys = ("outlays", "receipts", "zero", "other", "attention")
        for label in ("Outlays & reductions", "Receipts & credits", "Zero amounts", "Other", "Needs attention"):
            self.queue_tabs.addTab(label)
        self.queue_tabs.currentChanged.connect(self._queue_changed)
        filters = QHBoxLayout()
        filters.addWidget(QLabel("Search in"))
        self.search_field = QComboBox()
        self.search_field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.search_field.setMinimumContentsLength(12)
        self.search_field.setAccessibleName("Search transaction column")
        for label, key in (
            ("Description", "description"),
            ("All fields", "all"),
            ("Account", "account"),
            ("Review choice", "review_choice"),
            ("Tags", "tags"),
            ("Date", "date"),
            ("Source amount", "source_amount"),
            ("Transaction kind", "kind"),
            ("Review state", "state"),
            ("Source date", "source_date"),
            ("Posting date", "posting_date"),
        ):
            self.search_field.addItem(label, key)
        filters.addWidget(self.search_field)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search description")
        self.search.setAccessibleName("Search transaction description")
        filters.addWidget(self.search, 2)
        self.account = QComboBox()
        self.account.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.account.setMinimumContentsLength(13)
        self.account.setAccessibleName("Review account filter")
        self.account.addItem("All accounts", None)
        filters.addWidget(self.account, 1)
        self.state = QComboBox()
        self.state.addItem("Needs review", "pending")
        self.state.addItem("Reviewed", "reviewed")
        self.state.addItem("All transactions", "all")
        self.state.setAccessibleName("Review status filter")
        filters.addWidget(self.state)
        self.reset_filters_button = QPushButton("Reset filters")
        self.reset_filters_button.setAccessibleName("Reset transaction browse filters")
        self.reset_filters_button.setToolTip(
            "Clear search, account, saved type/category, dates, kind and tag filters. "
            "Keep the current review mode, pending tab and staged choices."
        )
        self.reset_filters_button.clicked.connect(self._reset_filters)
        filters.addWidget(self.reset_filters_button)
        layout.addLayout(filters)
        saved_filters = QHBoxLayout()
        self.saved_type = QComboBox()
        self.saved_type.setAccessibleName("Saved transaction type filter")
        self.saved_type.addItem("All saved types", None)
        for label, key, _purposes in _SAVED_TYPES:
            self.saved_type.addItem(label, key)
        self.saved_type.addItem("No saved type", _NO_SAVED_VALUE)
        self.saved_category = QComboBox()
        self.saved_category.setAccessibleName("Saved transaction category filter")
        self.saved_category.addItem("All saved categories", None)
        self.saved_category.addItem("No saved category", _NO_SAVED_VALUE)
        for label, control in (("Saved type", self.saved_type), ("Saved category", self.saved_category)):
            control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            control.setMinimumContentsLength(12)
            buddy = QLabel(label)
            buddy.setBuddy(control)
            saved_filters.addWidget(buddy)
            saved_filters.addWidget(control, 1)
            control.setToolTip("Filter confirmed classifications only. Staged choices do not change this filter.")
        self.date_toggle = QPushButton("Date / kind…")
        self.date_toggle.setCheckable(True)
        saved_filters.addWidget(self.date_toggle)
        self.reload_button = QPushButton("Reload")
        self.reload_button.clicked.connect(self.refresh)
        saved_filters.addWidget(self.reload_button)
        self.cancel_button = QPushButton("Cancel read")
        self.cancel_button.clicked.connect(self._cancel_read)
        saved_filters.addWidget(self.cancel_button)
        layout.addLayout(saved_filters)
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
        grouping = QHBoxLayout()
        label = QLabel("Descriptions")
        self.descriptions = QComboBox()
        self.descriptions.setAccessibleName("Description grouping mode")
        for text, value in (
            ("Ungrouped", "ungrouped"),
            ("Exact matches", "exact"),
            ("Similar descriptions", "similar"),
        ):
            self.descriptions.addItem(text, value)
        self.descriptions.setCurrentIndex(self.descriptions.findData(self._description_mode))
        self.descriptions.setToolTip(
            "Presentation only. Original transactions, amounts and saved choices do not change."
        )
        label.setBuddy(self.descriptions)
        grouping.addWidget(label)
        grouping.addWidget(self.descriptions)
        self.matching_options = QPushButton("Matching options…")
        self.matching_options.clicked.connect(self._matching_options)
        grouping.addWidget(self.matching_options)
        self.group_details = QPushButton("Group details…")
        self.group_details.clicked.connect(self._show_group_details)
        grouping.addWidget(self.group_details)
        self.grouping_action = QPushButton("Cancel grouping")
        self.grouping_action.clicked.connect(self._grouping_action)
        grouping.addWidget(self.grouping_action)
        grouping.addStretch()
        layout.addLayout(grouping)
        self.grouping_notice = QLabel()
        self.grouping_notice.setWordWrap(True)
        self.grouping_notice.setTextFormat(Qt.PlainText)
        layout.addWidget(self.grouping_notice)
        self.descriptions.currentIndexChanged.connect(self._grouping_changed)
        layout.addWidget(self.queue_tabs)
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        layout.addWidget(self.counts)
        self.search_recovery = QWidget(self)
        recovery = QHBoxLayout(self.search_recovery)
        recovery.setContentsMargins(0, 0, 0, 0)
        self.search_recovery_text = QLabel()
        self.search_recovery_text.setTextFormat(Qt.PlainText)
        self.search_recovery_text.setWordWrap(True)
        recovery.addWidget(self.search_recovery_text, 1)
        self.search_accounts_button = QPushButton("Search account names")
        self.search_accounts_button.clicked.connect(lambda: self._search_another_column("account"))
        recovery.addWidget(self.search_accounts_button)
        self.search_all_button = QPushButton("Search all fields")
        self.search_all_button.clicked.connect(lambda: self._search_another_column("all"))
        recovery.addWidget(self.search_all_button)
        self.search_recovery.hide()
        layout.addWidget(self.search_recovery)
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
        for column, width in ((0, 125), (1, 180), (2, 110), (3, 145), (4, 60), (5, 130), (6, 150)):
            self.table.setColumnWidth(column, width)
        self.table.ensurePolished()
        self.table.setColumnWidth(
            0,
            max(
                125,
                self.table.fontMetrics().horizontalAdvance("2000-12-31 (assumed)") + 2 * self.table.indentation() + 24,
            ),
        )
        self.table.header().sortIndicatorChanged.connect(self._sort)
        self.table.selectionModel().selectionChanged.connect(self._selected)
        self.table.selectionModel().currentChanged.connect(self._update_group_actions)
        self.table.clicked.connect(self._group_clicked)
        self.deselect_transaction = QAction("Deselect transaction", self.table)
        self.deselect_transaction.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.deselect_transaction.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.deselect_transaction.setToolTip(
            "Deselect only the focused transaction from your selection (Ctrl+Shift+D)."
        )
        self.deselect_transaction.triggered.connect(self._deselect_transaction)
        self.table.addAction(self.deselect_transaction)
        install_original_navigation(
            self.table,
            self,
            self._original_requests,
            profile=workspace.profile_path,
            extra_actions=self._original_context_actions,
            descriptions_for_index=self._original_descriptions,
        )
        layout.addWidget(self.table, 1)
        details = QHBoxLayout()
        self.selection_label = QLabel("Select transactions or a description group.")
        self.selection_label.setWordWrap(True)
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
        self.selection_status = QLabel("Select a transaction to see its kind and review status.")
        self.selection_status.setWordWrap(True)
        self.selection_status.setTextFormat(Qt.PlainText)
        self.selection_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.selection_status.setAccessibleName("Selected transaction kind and review status")
        layout.addWidget(self.selection_status)
        self.tag_bar = TagReviewBar(self, workspace.profile_path, preferences_paths=workspace.preferences_paths)
        self.tag_bar.filter_changed.connect(self._filter)
        self.tag_bar.selection_requested.connect(self._tag_selection)
        self.tag_bar.snapshot_loaded.connect(self._tag_selection)
        self.tag_bar.snapshot_loaded.connect(self._tag_snapshot_loaded)
        self.columns = ReviewColumnsController(
            self,
            self.table,
            self.model,
            workspace.profile_path,
            family="profile",
            preferences_paths=workspace.preferences_paths,
        )
        grouping.insertWidget(grouping.count() - 1, self.columns.button)
        layout.insertWidget(layout.indexOf(self.queue_tabs), self.tag_bar)
        QWidget.setTabOrder(self.grouping_action, self.tag_bar.edit)
        QWidget.setTabOrder(self.tag_bar.edit, self.tag_bar.filters)
        QWidget.setTabOrder(self.tag_bar.filters, self.queue_tabs)
        QWidget.setTabOrder(self.queue_tabs, self.table)
        actions = QHBoxLayout()
        actions.addWidget(QLabel("Action"))
        self.action = QComboBox()
        self.action.addItem("Set type / destination", "classify")
        self.action.addItem("Return to Needs review", "needs_review")
        self.action.setAccessibleName("Action for selected transactions")
        self.action.currentIndexChanged.connect(self._purposes_changed)
        actions.addWidget(self.action)
        dates_note = QLabel("Saved accounting dates are preserved.")
        dates_note.setWordWrap(True)
        actions.addWidget(dates_note, 1)
        layout.addLayout(actions)
        editor = QHBoxLayout()
        choice_label = QLabel("New choice · Type")
        choice_label.setToolTip("New choice for selected transactions. Staged choices are shown in the table.")
        editor.addWidget(choice_label)
        self.purpose = QComboBox()
        self.purpose.setAccessibleName("Selected transactions type")
        self.purpose.setAccessibleDescription(
            "New choice for selected transactions. Staged choices are shown in the table."
        )
        self.purpose.currentIndexChanged.connect(self._purposes_changed)
        editor.addWidget(self.purpose, 1)
        self.destination_label = QLabel("Category")
        editor.addWidget(self.destination_label)
        self.category = QComboBox()
        self.category.setAccessibleName("Selected transactions category")
        self.category.currentIndexChanged.connect(self._update_actions)
        editor.addWidget(self.category, 1)
        self.categories_button = QPushButton("Manage categories…")
        self.categories_button.clicked.connect(self._categories)
        editor.addWidget(self.categories_button)
        self.view_asset_button = QPushButton("Value / annual change…")
        self.view_asset_button.clicked.connect(self._view_asset)
        self.view_asset_button.hide()
        editor.addWidget(self.view_asset_button)
        self.stage_button = QPushButton("Stage selected")
        self.stage_button.clicked.connect(self._stage)
        editor.addWidget(self.stage_button)
        layout.addLayout(editor)
        self.stage_status = QLabel()
        self.stage_status.setWordWrap(True)
        self.stage_status.setAccessibleName("Stage availability")
        layout.addWidget(self.stage_status)
        footer = QHBoxLayout()
        self.summary = QLabel("Profile review set: empty · no unsaved changes")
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
        self._reason_edited = False
        self.reason.textEdited.connect(self._note_edited)
        self.reason.setMaxLength(410)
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
            "For pending card rows only. Saved accounting dates are always preserved. Blank keeps each permitted pending source date."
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
            self.search_field.currentIndexChanged,
            self.account.currentIndexChanged,
            self.saved_type.currentIndexChanged,
            self.saved_category.currentIndexChanged,
            self.start.textChanged,
            self.end.textChanged,
            self.kind.currentIndexChanged,
        ):
            signal.connect(self._filter)
        self.state.currentIndexChanged.connect(self._browse_changed)
        self._update_group_actions()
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

        self._activity_phase = (
            "Saved. Updating remaining transactions…" if self._saved_notice else "Loading review data…"
        )
        self.jobs.submit(key, StoreCommand("ordinary_change_snapshot", kwargs={"preferences": preferences}))

    def set_active(self, active):
        self._active = bool(active)
        if not active:
            self.cluster_jobs.cancel()
            if self._cluster_result is None:
                self._cluster_key = None
        if active and self._dirty:
            self.refresh(force=False)
        elif active:
            self._filter()
        self._update_activity()

    def invalidate(self, *, read=False):
        if self._loaded_revision == (profile_revision(self.jobs.profile), self.workspace.preferences()):
            return
        self._dirty = True
        self._loaded_revision = None
        self.cluster_jobs.cancel()
        self._cluster_key = self._cluster_result = None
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
            self._outcome_notice = ""
            self._dirty = False
            result = snapshot
            self.snapshot = result
            self.tag_bar.reload()
            existing_assets = {asset.id for asset in getattr(result, "assets", ())}
            self.asset_drafts = {key: name for key, name in self.asset_drafts.items() if key not in existing_assets}
            self._capabilities = {capability.row_id: capability for capability in result.capabilities}
            self.model.capabilities = self._capabilities
            self.model.prepare(result.rows)
            self._saved_rows = frozenset()
            self.model.category_labels = category_labels(
                (category.id, category.name, category.kind) for category in result.categories
            )
            self.model.category_labels.update(asset_labels(result, self.asset_drafts))
            self.model.category_labels.update(
                {a.acquisition_id: a.asset_name for a in getattr(result, "acquisitions", ())}
            )
            category = self.saved_category.currentData()
            self.saved_category.blockSignals(True)
            self.saved_category.clear()
            self.saved_category.addItem("All saved categories", None)
            self.saved_category.addItem("No saved category", _NO_SAVED_VALUE)
            labels = category_labels((c.id, c.name, c.kind) for c in result.categories)
            for identifier, label in sorted(labels.items(), key=lambda value: value[1].casefold()):
                self.saved_category.addItem(label, identifier)
            if category is not None and self.saved_category.findData(category) < 0:
                self.saved_category.addItem("Unavailable saved category", category)
            self.saved_category.setCurrentIndex(max(0, self.saved_category.findData(category)))
            self.saved_category.blockSignals(False)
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
                counts = Counter(self._queue_for(item) for item in result.rows if self._needs_review(item))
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
                (self._saved_notice + " Current queue checked. " if self._saved_notice else "") + _CHOICE_GUIDANCE
            )
            self._saved_notice = ""
        elif key == "preview":
            self._show_preview(result)
        else:
            self._read_epoch += 1
            self._active_read = None
            self._loaded_revision = None
            committed = frozenset(result.row_ids)
            self._saved_rows = committed
            self._pending_save_rows = frozenset()
            self._saved_notice = (
                f"Already saved {len(committed)} transaction changes; no duplicate entries."
                if result.already_saved
                else f"Saved {len(committed)} transaction changes."
            )
            for row_id in committed:
                self.staged.pop(row_id, None)
            if not self.staged:
                self._staged_reason = ""
            self.reason.setText("Initial Review")
            self._filter()
            self.status.setText(self._saved_notice + " Updating the remaining queue…")
            self.changed.emit()
            self.refresh(force=False)

    def _visible_items(self):
        return tuple(item for node in self.model.nodes for item in (node.rows if isinstance(node, _Group) else (node,)))

    def _needs_review(self, item):
        capability = self._capabilities.get(item.row_id)
        return (
            capability.state == "pending" or capability.state == "blocked" and _pending(item)
            if capability is not None
            else _pending(item)
        )

    def _queue_for(self, item):
        capability = self._capabilities.get(item.row_id)
        return "other" if capability is not None and capability.state == "pending_transfer" else _queue_key(item)

    def _read_description_presentation(self):
        try:
            path = self._description_presentation
            if path.is_symlink() or path.stat().st_size > 4096:
                return "ungrouped", "standard", True, False
            value = json.loads(path.read_bytes())
            if (
                type(value) is dict
                and {"mode", "preset"} <= set(value) <= {"mode", "preset", "ignore_references", "merchant_variants"}
                and value["mode"] in {"ungrouped", "exact", "similar"}
                and value["preset"] in {key for key, _label in MATCH_BREADTH_PRESETS}
                and type(value.get("ignore_references", True)) is bool
                and type(value.get("merchant_variants", False)) is bool
            ):
                return (
                    value["mode"],
                    value["preset"],
                    value.get("ignore_references", True),
                    value.get("merchant_variants", False),
                )
        except (OSError, ValueError, TypeError):
            pass
        return "ungrouped", "standard", True, False

    def _save_description_presentation(self):
        path, temporary = self._description_presentation, None
        try:
            if path.is_symlink():
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix="description-view-", suffix=".tmp", dir=path.parent)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(
                    {
                        "mode": self._description_mode,
                        "preset": self._matching_preset,
                        "ignore_references": self._ignore_references,
                        "merchant_variants": self._merchant_variants,
                    },
                    stream,
                )
            os.replace(temporary, path)
        except OSError:
            self._cluster_message = "The description view could not be remembered; your financial choices are retained."
        finally:
            if temporary is not None:
                from pathlib import Path

                Path(temporary).unlink(missing_ok=True)

    def _grouping_changed(self, *_args):
        self._description_mode = self.descriptions.currentData()
        self.cluster_jobs.cancel()
        self._cluster_key = self._cluster_result = self._cluster_blocked = None
        self._cluster_message = ""
        self._save_description_presentation()
        self._filter()
        self._update_group_actions()

    def _matching_options(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Description matching options")
        dialog.resize(520, 235)
        layout = QFormLayout(dialog)
        preset = QSlider(Qt.Horizontal, dialog)
        preset.setRange(0, len(MATCH_BREADTH_PRESETS) - 1)
        preset.setSingleStep(1)
        preset.setPageStep(1)
        preset.setTickPosition(QSlider.TicksBelow)
        preset.setTickInterval(1)
        preset.setValue(
            next(i for i, (key, _label) in enumerate(MATCH_BREADTH_PRESETS) if key == self._matching_preset)
        )
        preset.setAccessibleName("Match breadth")
        breadth = QLabel(MATCH_BREADTH_PRESETS[preset.value()][1], dialog)

        def show_breadth(index):
            name = MATCH_BREADTH_PRESETS[index][1]
            breadth.setText(name)
            preset.setAccessibleDescription(
                f"{name}, step {index + 1} of {len(MATCH_BREADTH_PRESETS)}. Not a confidence percentage."
            )

        preset.valueChanged.connect(show_breadth)
        show_breadth(preset.value())
        layout.addRow("Match breadth", preset)
        layout.addRow("", breadth)
        references = QCheckBox("Ignore recognized booking/reference codes", dialog)
        references.setChecked(self._ignore_references)
        references.setToolTip(
            "Recognized references and supported booking/contact wrappers are ignored for wording matches. Unrecognized numbers stay protected; originals remain in Group details."
        )
        layout.addRow(references)
        variants = QCheckBox("Match merchant wording variants", dialog)
        variants.setChecked(self._merchant_variants)
        variants.setToolTip(
            "Allow supported reordered or extra merchant wording. Account/product numbers, financial qualifiers and transaction compatibility remain protected."
        )
        layout.addRow(variants)
        note = QLabel(
            "Suggested wording groups only. Wider breadth may include more variants. "
            "Every transaction still needs your review. Amounts do not determine these groups."
        )
        note.setWordWrap(True)
        layout.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        buttons.button(QDialogButtonBox.Ok).setText("Apply options")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            self._matching_preset = MATCH_BREADTH_PRESETS[preset.value()][0]
            self._ignore_references = references.isChecked()
            self._merchant_variants = variants.isChecked()
        finally:
            preset.valueChanged.disconnect(show_breadth)
            dialog.deleteLater()
        self._grouping_changed()

    def _similar_groups(self, scope):
        if self._description_mode != "similar" or self._loaded_revision is None or not self._active:
            return None
        key = (
            str(self.jobs.profile),
            self.snapshot.basis_sha256,
            self.snapshot.profile_sha256,
            self._read_epoch,
            self._queue,
            self.account.currentData(),
            self.state.currentData(),
            self.kind.currentData(),
            self.start.text().strip(),
            self.end.text().strip(),
            self._matching_preset,
            self._ignore_references,
            self._merchant_variants,
            tuple(item.row_id for item in scope),
        )
        if key != self._cluster_key:
            from parsetrail.core.description_clustering import DescriptionClusterInput

            records = []
            for item in scope:
                pending = self._needs_review(item)
                capability = self._capabilities.get(item.row_id)
                actions = (
                    set(capability.allowed_purposes) if capability is not None and capability.can_classify else set()
                )
                date_choice = item.kind == "card" and (
                    not item.posting_date
                    or getattr(item.row, "date_provenance", None) == "assumed"
                    and not self.snapshot.preferences.allow_assumed_posting_dates
                )
                state = "pending" if pending else "posted" if item.row.entry_key is not None else "reviewed"
                ready = bool(actions) and item.status in {"Ready for purpose review", "Description needs review"}
                cohort = f"{self._queue_for(item)}|{state}|{'ready' if ready else 'attention'}|{'date-choice' if date_choice else 'date-ready'}"
                records.append(DescriptionClusterInput(item.row_id, item.description or "", cohort, frozenset(actions)))
            self._cluster_key, self._cluster_scope_ids = key, frozenset(item.row_id for item in scope)
            self._cluster_result = None
            self._cluster_blocked = None
            self._cluster_message = "Preparing suggested groups… Exact matches are shown while you wait."
            self.cluster_jobs.submit(
                key,
                tuple(records),
                ClusterConfig(
                    preset=self._matching_preset,
                    ignore_references=self._ignore_references,
                    merchant_variants=self._merchant_variants,
                ),
            )
        return self._cluster_result.groups if self._cluster_result is not None else None

    def _cluster_completed(self, key, result):
        if key != self._cluster_key or self._description_mode != "similar":
            return
        members = tuple(identifier for group in result.groups for identifier in group.member_ids)
        if len(members) != len(set(members)) or frozenset(members) != self._cluster_scope_ids:
            self._cluster_failed(key, ValueError("Grouping returned an incomplete scope"))
            return
        self._cluster_result = result
        self._cluster_message = (
            "Similar grouping reached a limit or is unavailable for this scope. Exact matches are shown; all rows remain available."
            if result.fallback_reason
            else ""
        )
        self._filter()

    def _cluster_failed(self, key, _error):
        if key != self._cluster_key:
            return
        self._cluster_result = None
        self._cluster_blocked = key
        self._cluster_message = (
            "Similar grouping is unavailable. Exact matches are shown; your transaction choices are retained."
        )
        self._filter()

    def _cluster_busy(self, _busy):
        self._update_group_actions()
        self._update_activity()

    def _grouping_action(self):
        if self.cluster_jobs.pending:
            self.cluster_jobs.cancel()
            self._cluster_blocked = self._cluster_key
            self._cluster_result = None
            self._cluster_message = (
                "Suggested grouping canceled. Exact matches are shown; your staged choices are retained."
            )
        else:
            self._cluster_key = None
            self._cluster_blocked = None
            self._cluster_message = ""
        self._filter()
        self._update_activity()

    def _focused_group(self):
        index = self.table.currentIndex()
        if index.isValid():
            node = index.internalPointer()
            if isinstance(node, _Group):
                return node
            parent = self.model.parent(index)
            if parent.isValid():
                return parent.internalPointer()
        groups = {
            self.model._parents[item.row_id] for item in self.selected_items() if item.row_id in self.model._parents
        }
        return self.model.nodes[next(iter(groups))] if len(groups) == 1 else None

    def _update_group_actions(self, *_args):
        if not hasattr(self, "table"):
            return
        similar = self._description_mode == "similar"
        self.matching_options.setVisible(similar)
        self.group_details.setEnabled(self._focused_group() is not None)
        self.grouping_action.setVisible(similar and (self.cluster_jobs.pending or bool(self._cluster_message)))
        self.grouping_action.setText("Cancel grouping" if self.cluster_jobs.pending else "Retry grouping")
        self.grouping_notice.setVisible(similar)
        self.grouping_notice.setText(
            (self._cluster_message + " " if self._cluster_message else "")
            + "Suggested wording groups, not verified payees or categories. Expand to inspect; right-click a row to deselect it."
        )
        self.grouping_notice.setToolTip(
            "Focus a transaction and press Ctrl+Shift+D, or use Deselect transaction in its context menu."
        )
        current = self.table.currentIndex()
        self.deselect_transaction.setEnabled(
            current.isValid()
            and not isinstance(current.internalPointer(), _Group)
            and current.internalPointer().row_id in self.model.selected_ids
        )

    def _show_group_details(self):
        group = self._focused_group()
        if group is None:
            return
        definition = group.definition
        ids = set(definition.member_ids) if definition is not None else {row.row_id for row in group.rows}
        shown = group.member_ids
        selected = {row.row_id for row in self.selected_items()}
        title = (
            "Similar description suggestion"
            if definition is not None and definition.method == "similar"
            else "Exact description group"
        )
        lines = [
            title,
            f"Representative original: {group.name}",
            f"{len(shown)} shown of {len(ids)} in scope · {len(selected & shown)} shown selected · {len(ids & self.staged.keys())} staged",
            "Grouping does not verify a payee or category, identify repeats, or post transactions.",
        ]
        if definition is not None:
            lines += [
                f"Match breadth: {dict(MATCH_BREADTH_PRESETS)[self._matching_preset]}",
                f"Ignore recognized booking/reference codes: {'on' if self._ignore_references else 'off'}",
                f"Match merchant wording variants: {'on' if self._merchant_variants else 'off'}",
                definition.explanation,
                "Shared words: " + (", ".join(definition.shared_words) or "None established"),
            ]
            variants = tuple(
                (variant.description, variant.member_ids, variant.ignored_references) for variant in definition.variants
            )
        else:
            variants = tuple(
                (
                    description or "Description not printed",
                    tuple(row.row_id for row in group.rows if row.description == description),
                    (),
                )
                for description in dict.fromkeys(row.description for row in group.rows)
            )
            lines.append("Exact matching ignores case and repeated whitespace only.")
        lines += ["", "Original description variants:"]
        for text, members, ignored in variants:
            member_ids = set(members)
            lines += [
                f"{len(member_ids)} in scope · {len(member_ids & shown)} shown · {len(member_ids & selected)} selected",
                text,
            ]
            if ignored:
                lines.append("Ignored recognized noise: " + ", ".join(ignored))
            lines.append("")
        dialog = QDialog(self)
        dialog.setWindowTitle("Why these descriptions are grouped")
        dialog.resize(700, 500)
        layout = QVBoxLayout(dialog)
        body = QPlainTextEdit(dialog)
        body.setReadOnly(True)
        body.setAccessibleName("Grouping explanation and original description variants")
        body.setPlainText("\n".join(lines))
        layout.addWidget(body)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        exec_disposable(dialog)

    def _select_ids(self, identifiers):
        selection = self.table.selectionModel()
        restored = QItemSelection()
        for position, node in enumerate(self.model.nodes):
            if isinstance(node, _Group):
                parent = self.model.index(position, 0)
                for child, item in enumerate(node.rows):
                    if item.row_id in identifiers:
                        index = self.model.index(child, 0, parent)
                        restored.select(index, index)
                        self.table.expand(parent)
            elif node.row_id in identifiers:
                index = self.model.index(position, 0)
                restored.select(index, index)
        selection.select(restored, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def _original_requests(self, index):
        node = index.internalPointer()
        members = node.rows if isinstance(node, _Group) else (node,)
        return tuple(
            OriginalRowRequest(item.row_id, item.source_sha256, f"{_date(item)}; {_description(item)}")
            for item in members
        )

    def _original_descriptions(self, index):
        node = index.internalPointer()
        members = node.rows if isinstance(node, _Group) else (node,)
        return tuple(item.description or "" for item in members)

    def _original_context_actions(self, menu, index):
        node = index.internalPointer()
        if isinstance(node, _Group):
            return
        row_id = node.row_id
        if node.owner is not None and node.owner.owner_kind == "asset_event":
            event = menu.addAction("View asset history event…")
            event.setEnabled(not self.jobs.pending)
            event.triggered.connect(
                lambda _checked=False, row_id=row_id: self._asset_receipt(
                    "sale" if node.row.purpose == "sale_proceeds" else "theft", row_id
                )
            )
        elif node.amount_minor is not None and node.amount_minor > 0:
            sale = menu.addAction("Sale proceeds…")
            recovery = menu.addAction("Insurance recovery…")
            sale.setEnabled(not self.jobs.pending)
            recovery.setEnabled(not self.jobs.pending)
            sale.triggered.connect(lambda _checked=False, row_id=row_id: self._asset_receipt("sale", row_id))
            recovery.triggered.connect(lambda _checked=False, row_id=row_id: self._asset_receipt("theft", row_id))
        menu.addSeparator()
        action = menu.addAction("Deselect transaction")
        action.setEnabled(row_id in {item.row_id for item in self.selected_items()})
        action.triggered.connect(lambda: self._deselect_original_row(row_id))

    def _asset_receipt(self, kind, row_id):
        if self.jobs.pending:
            return
        from parsetrail.gui.asset_disposition import open_asset_event

        if open_asset_event(
            self.workspace.profile_path,
            self,
            preferences_paths=self.workspace.preferences_paths,
            kind=kind,
            source_row_id=row_id,
        ):
            self._read_epoch += 1
            self._loaded_revision = None
            self.changed.emit()
            self.refresh_preserving_draft()

    def _deselect_original_row(self, row_id):
        self._select_ids({row.row_id for row in self.selected_items()} - {row_id})
        self._selected()

    def _deselect_transaction(self):
        index = self.table.currentIndex()
        if not index.isValid() or isinstance(index.internalPointer(), _Group):
            return
        selected = {row.row_id for row in self.selected_items()} - {index.internalPointer().row_id}
        self._select_ids(selected)
        self._selected()

    def _reset_filters(self):
        # Suppress intermediate projections: a reset cannot select rows that
        # become visible while individual restrictions are being cleared.
        controls = (
            self.search,
            self.search_field,
            self.account,
            self.saved_type,
            self.saved_category,
            self.start,
            self.end,
            self.kind,
            self.tag_bar,
        )
        with ExitStack() as blockers:
            for control in controls:
                blockers.enter_context(QSignalBlocker(control))
            self.search.clear()
            self.search_field.setCurrentIndex(self.search_field.findData("description"))
            for control in (self.account, self.saved_type, self.saved_category, self.kind):
                control.setCurrentIndex(control.findData(None))
            self.start.clear()
            self.end.clear()
            self.tag_bar.reset_filter()
        self.date_toggle.setChecked(False)
        self._filter()

    def _search_another_column(self, column):
        # An explicit search recovery changes only this predicate. It does not
        # select newly visible transactions or discard other filters/drafts.
        self.search_field.setCurrentIndex(self.search_field.findData(column))

    def _filter(self, *_args):
        if self.snapshot is None:
            return
        selected = {item.row_id for item in self.selected_items()}
        previous_purpose, previous_category = self.purpose.currentData(), self.category.currentData()
        previous_date = self.accounting_date.text()
        restored_note = None
        if self._restore_queue_draft is not None:
            selected, previous_purpose, previous_category, previous_date, scroll, restored_note = (
                self._restore_queue_draft
            )
            self._restore_queue_draft = None
        else:
            scroll = self.table.verticalScrollBar().value()
        text, account, state = (
            self.search.text().casefold().strip(),
            self.account.currentData(),
            self.state.currentData(),
        )
        combined = state != "pending"
        self.queue_tabs.setVisible(not combined)
        self.search.setPlaceholderText(f"Search {self.search_field.currentText().lower()}")
        self.search.setAccessibleName(f"Search transaction {self.search_field.currentText().lower()}")
        start, end, kind = self.start.text().strip(), self.end.text().strip(), self.kind.currentData()
        try:
            for value in (start, end):
                if value:
                    date.fromisoformat(value)
            if start and end and start > end:
                raise ValueError
        except ValueError:
            self.status.setText(
                "Use YYYY-MM-DD dates with From no later than Through. "
                + (self._outcome_notice or "The current rows and staged set are retained.")
            )
            return
        active_filters = int(bool(start)) + int(bool(end)) + int(kind is not None)
        scope_parts = []
        if start:
            scope_parts.append(f"From {start}")
        if end:
            scope_parts.append(f"Through {end}")
        if kind is not None:
            scope_parts.append(kind.title())
        scope_summary = " · ".join(scope_parts)
        self.date_toggle.setText(f"Date / kind ({active_filters})…" if active_filters else "Date / kind…")
        self.date_toggle.setAccessibleName(
            f"Date and kind filters, {active_filters} active. {scope_summary or 'No date or kind limits.'}"
        )
        self.date_toggle.setToolTip(
            "Show or hide date and kind controls. "
            + (f"Current scope: {scope_summary}." if scope_summary else "No date or kind limits are active.")
        )
        scoped = tuple(
            item
            for item in self.snapshot.rows
            if item.row_id not in self._saved_rows
            if self.tag_bar.accepts(item.row_id)
            if (account is None or item.financial_account_id == account)
            and (state == "all" or self._needs_review(item) == (state == "pending"))
            and (kind is None or item.kind == kind)
            and self._accepts_saved_classification(item)
            and (not start or _date(item) != "Unknown" and _date(item) >= start)
            and (not end or _date(item) != "Unknown" and _date(item) <= end)
        )
        classified_scope = tuple((self._queue_for(item), item) for item in scoped)
        fit_scope = tuple(item for queue, item in classified_scope if combined or queue == self._queue)
        clusters = self._similar_groups(fit_scope)
        classified = tuple(
            (queue, item) for queue, item in classified_scope if not text or text in self._search_text(item)
        )
        counts = Counter(queue for queue, _item in classified)
        self.queue_tabs.blockSignals(True)
        for position, queue in enumerate(self._queue_keys):
            count = counts[queue]
            label = ("Outlays & reductions", "Receipts & credits", "Zero amounts", "Other", "Needs attention")[position]
            self.queue_tabs.setTabText(position, f"{label} ({count})")
            self.queue_tabs.setTabVisible(position, queue not in {"zero", "other"} or count > 0 or self._queue == queue)
        self.queue_tabs.blockSignals(False)
        rows = tuple(item for queue, item in classified if combined or queue == self._queue)
        restoring = self._restoring_selection
        self._restoring_selection = True
        try:
            self.table.setUniformRowHeights(clusters is None)
            changed = self.model.replace(
                rows,
                grouped=self._description_mode != "ungrouped",
                clusters=clusters,
                column=self._sort_column,
                order=self._sort_order,
            )
            if changed:
                self._select_ids(selected)
        finally:
            self._restoring_selection = restoring
        self.purpose.setCurrentIndex(max(0, self.purpose.findData(previous_purpose)))
        self.category.setCurrentIndex(max(0, self.category.findData(previous_category)))
        if {item.row_id for item in self.selected_items()} == selected:
            self.accounting_date.setText(previous_date)
        self.table.verticalScrollBar().setValue(scroll)
        self.counts.setText(
            ("No matching transactions" if not rows else f"{len(rows)} shown")
            + (f" · {self.state.currentText()} · all directions" if combined else "")
            + f" · {sum(self._needs_review(item) for item in self.snapshot.rows)} needing review across all accounts"
            + (
                f" · {self.snapshot.excluded_row_count} other activity items require Statement review"
                if self.snapshot.excluded_row_count
                else ""
            )
            + (f" · {scope_summary}" if scope_summary else "")
        )
        recover_search = bool(text and not rows and self.search_field.currentData() == "description")
        self.search_recovery.setVisible(recover_search)
        if recover_search:
            self.search_recovery_text.setText(
                f"No descriptions match “{self.search.text().strip()}” in this view. "
                "Looking for an account? Choose a search below. Other filters and the pending tab still apply."
            )
            self.search_accounts_button.setVisible(
                any(text in (item.financial_account or "").casefold() for item in scoped)
            )
        if self._saved_rows:
            self.counts.setText(
                self._saved_notice
                + " Updating the remaining current queue…"
                + (f" · {scope_summary}" if scope_summary else "")
            )
        if restored_note is not None:
            self.reason.setText(restored_note)
        self._selected(preserve_note=restored_note is not None)
        self._update_group_actions()

    def _remember_browse_draft(self):
        key = self._queue if self._browse_state == "pending" else self._browse_state
        self._queue_drafts[key] = (
            {item.row_id for item in self.selected_items()},
            self.purpose.currentData(),
            self.category.currentData(),
            self.accounting_date.text(),
            self.table.verticalScrollBar().value(),
            self.reason.text(),
        )

    def _restore_browse_draft(self):
        key = self._queue if self._browse_state == "pending" else self._browse_state
        self._restore_queue_draft = self._queue_drafts.get(
            key, (set(), None, None, "", 0, self.reason.text() or INITIAL_REASON)
        )
        self._filter()

    def _browse_changed(self, *_args):
        self._remember_browse_draft()
        self._browse_state = self.state.currentData()
        self._restore_browse_draft()

    def _queue_changed(self, index):
        if index < 0:
            return
        self._remember_browse_draft()
        self._queue = self._queue_keys[index]
        self._restore_browse_draft()

    def _sort(self, column, order):
        self._sort_column, self._sort_order = column, order
        self._filter()

    def selected_items(self):
        if self._selection_items is not None:
            return self._selection_items
        selected = {}
        # QItemSelection stores rectangles: project their row intervals against
        # the immutable nodes rather than asking Qt to create a QModelIndex for
        # every selected cell/child. Authority requires all visible row columns
        # selected; a fully selected header covers only its shown members. Qt's
        # selectedRows() can omit fully selected cells in mixed tree scopes.
        scopes = {}
        columns = self.model.columnCount()
        visible_columns = tuple(column for column in range(columns) if not self.table.isColumnHidden(column))
        for span in self.table.selectionModel().selection():
            parent = span.parent()
            node = parent.internalPointer() if parent.isValid() else None
            nodes = node.rows if node is not None else self.model.nodes
            _nodes, edges = scopes.setdefault(id(node), (nodes, defaultdict(list)))
            left, right = max(0, span.left()), min(columns, span.right() + 1)
            edges[span.top()].append((left, right, 1))
            edges[span.bottom() + 1].append((left, right, -1))
        for nodes, edges in scopes.values():
            coverage = [0] * columns
            previous = 0
            for boundary in sorted(edges):
                if all(coverage[column] for column in visible_columns):
                    for node in nodes[previous:boundary]:
                        for item in node.rows if isinstance(node, _Group) else (node,):
                            selected[item.row_id] = item
                for left, right, delta in edges[boundary]:
                    for column in range(left, right):
                        coverage[column] += delta
                previous = boundary
        self._selection_items = tuple(selected.values())
        return self._selection_items

    def _invalidate_selection(self):
        self._selection_items = None

    def _group_clicked(self, index):
        node = index.internalPointer()
        if not isinstance(node, _Group) or self._selecting_group:
            return
        previous = self.selected_items()
        context = self.snapshot, self._loaded_revision, self.jobs.pending, dict(self.staged), self._date_selection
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
        rows = self.selected_items()
        previous_by_id = {item.row_id: item for item in previous}
        if (
            context[0] is self.snapshot
            and context[1:] == (self._loaded_revision, self.jobs.pending, self.staged, self._date_selection)
            and self._date_selection == tuple(sorted(item.row_id for item in rows))
            and len(previous) == len(rows)
            and all(previous_by_id.get(item.row_id) is item for item in rows)
        ):
            # Header selection and its explicit child-range representation have
            # the same authorized scope. The first signal already built the
            # form; preserve it while updating focus-dependent presentation.
            self._update_selection_label(rows, self._date_selection)
            self._update_group_actions()
        else:
            self._selected()

    def _tag_snapshot_loaded(self):
        self.model.set_tag_snapshot(self.tag_bar.snapshot, state=self.tag_bar.metadata_state)
        self.table.viewport().update()
        if self.search.text().strip() or self.model.COLUMN_IDS[self._sort_column] == "tags":
            self._filter()

    def _saved_classification(self, item):
        capability = self._capabilities.get(item.row_id)
        purpose, category = (
            (capability.purpose, capability.category_id)
            if capability is not None
            else (item.row.purpose, item.row.category_id)
        )
        return (purpose or ("expense" if item.review_category_ids else None), category)

    def _accepts_saved_classification(self, item):
        purpose, category = self._saved_classification(item)
        family, wanted_category = self.saved_type.currentData(), self.saved_category.currentData()
        if family == _NO_SAVED_VALUE and purpose is not None:
            return False
        if family not in {None, _NO_SAVED_VALUE}:
            purposes = next(values for _label, key, values in _SAVED_TYPES if key == family)
            if purpose not in purposes:
                return False
        return wanted_category is None or (
            category is None and not item.review_category_ids
            if wanted_category == _NO_SAVED_VALUE
            else category == wanted_category or wanted_category in item.review_category_ids
        )

    def _search_text(self, item):
        field = self.search_field.currentData()

        def value(key):
            if key == "tags":
                return self.model.tag_projection((item.row_id,)).accessible_text
            if key == "review_choice":
                return self.model.choice_text(item)
            if key == "date":
                return _date(item)
            if key == "description":
                return _description(item)
            if key == "source_amount":
                return _money(item.amount_minor)
            if key == "account":
                return item.financial_account
            if key == "state":
                return self.model.state_label(item)
            return getattr(item, key, None)

        fields = self.model.COLUMN_IDS if field == "all" else (field,)
        return " ".join(str(value(key) or "") for key in fields).casefold()

    def _tag_selection(self, *_args):
        self._invalidate_selection()
        rows = self.selected_items()
        self.tag_bar.selection(
            tuple(item.row_id for item in rows),
            {
                item.row_id: f"{_date(item)} · {_description(item)} · Source amount {_money(item.amount_minor)} · {item.financial_account or 'Account not established'}"
                for item in rows
            },
        )

    def _selected(self, *_args, preserve_note=False):
        self._invalidate_selection()
        if self._restoring_selection or self._selecting_group:
            return
        self._tag_selection()
        rows = self.selected_items()
        selection = tuple(sorted(item.row_id for item in rows))
        note_selection = tuple(
            (row_id, capability.state, capability.entry_key)
            for row_id in selection
            if (capability := self._capabilities.get(row_id)) is not None
        )
        note_context_changed = note_selection != self._note_selection
        if note_context_changed and not preserve_note:
            self._reason_edited = False
        self._note_selection = note_selection
        self.model.set_selected_ids(selection)
        selection_changed = selection != self._date_selection
        if selection_changed:
            self._date_selection = selection
            self.accounting_date.clear()
        previous = self.purpose.currentData()
        choices, keep = shared_targets(rows, self._capabilities)
        if any(
            self._capabilities.get(item.row_id) and self._capabilities[item.row_id].state != "pending" for item in rows
        ):
            if (
                note_context_changed
                and not preserve_note
                and self.reason.text().strip().casefold() == INITIAL_REASON.casefold()
            ):
                self.reason.clear()
            self.reason.setPlaceholderText("Enter a new shared reason for changing saved reviews")
        else:
            if note_context_changed and rows and not preserve_note and not self.reason.text().strip():
                self.reason.setText(INITIAL_REASON)
            self.reason.setPlaceholderText("Shared note for every staged transaction")
        self.purpose.blockSignals(True)
        self.purpose.clear()
        self.purpose.addItem("Choose type", None)
        if keep:
            self.purpose.addItem("Keep each saved type", KEEP_SAVED_TYPE)
        for value in PURPOSE_LABELS:
            if value in (choices or set()):
                self.purpose.addItem(PURPOSE_LABELS[value], value)
        self.purpose.setCurrentIndex(
            max(0, self.purpose.findData(previous if previous is not None else KEEP_SAVED_TYPE if keep else None))
        )
        self.purpose.blockSignals(False)
        self._update_selection_label(rows, selection)
        states = Counter(
            (
                0
                if _pending(item) and item.status not in {"Ready for purpose review", "Description needs review"}
                else 1,
                f"{item.kind.title()} · {review_status_label(item.status)}",
            )
            for item in rows
        )
        status_lines = [f"{label} · {count} selected" for (_priority, label), count in sorted(states.items())]
        self.selection_status.setText(
            status_lines[0]
            + (f" · {len(status_lines) - 1} other review states (hover for details)" if len(status_lines) > 1 else "")
            if status_lines
            else "Select a transaction to see its kind and review status."
        )
        self.selection_status.setToolTip("\n".join(status_lines))
        self.selection_status.setAccessibleDescription("\n".join(status_lines))
        self._update_group_actions()
        self._purposes_changed()
        if (
            selection_changed
            and self._viewing_staged_choice(rows)
            and not self.jobs.pending
            and self._loaded_revision is not None
            and self.status.text().startswith(("Review canceled.", "Removed ", "Staged set cleared."))
        ):
            self.status.setText(_STAGED_CHOICE_GUIDANCE)

    def _update_selection_label(self, rows, selection):
        self.selection_label.setText(
            f"{len(rows)} selected · {len({item.source_sha256 for item in rows})} statements"
            if rows
            else "Select transactions or a description group."
        )
        group = self._focused_group()
        if group is not None:
            shown_ids = group.member_ids
            count = len(shown_ids & set(selection))
            self.selection_label.setText(
                ("Partly selected · " if 0 < count < len(shown_ids) else "")
                + f"{count} of {len(shown_ids)} shown selected in this group · {len(rows)} selected in total"
            )

    def _purposes_changed(self, *_args):
        previous = self.category.currentData()
        purpose = self.purpose.currentData()
        returning = self.action.currentData() == "needs_review"
        asset = purpose in ASSET_PURPOSES
        self.destination_label.setText(
            "Original purchase" if purpose == "asset_purchase_return" else "Asset" if asset else "Category"
        )
        self.category.setAccessibleName(
            "Original asset purchase"
            if purpose == "asset_purchase_return"
            else "Asset destination"
            if asset
            else "Selected transactions category"
        )
        self.categories_button.setText("Create asset…" if purpose == "asset_purchase" else "Manage categories…")
        self.categories_button.setVisible(purpose != "asset_purchase_return")
        self.view_asset_button.setVisible(asset)
        self.view_asset_button.setEnabled(asset and not self.jobs.pending and self.category.currentData() is not None)
        self.category.blockSignals(True)
        self.category.clear()
        if asset:
            populate_destinations(self.category, self.snapshot, purpose, self.asset_drafts, previous)
        else:
            self.category.addItem("No category for transfers" if purpose == "transfer" else "Choose category", None)
        categories = self.snapshot.categories if self.snapshot is not None else ()
        labels = category_labels((category.id, category.name, category.kind) for category in categories)
        kinds = (
            {
                PURPOSE_KINDS.get(self._capabilities[item.row_id].purpose)
                for item in self.selected_items()
                if item.row_id in self._capabilities
            }
            if purpose == KEEP_SAVED_TYPE
            else {PURPOSE_KINDS.get(purpose)}
        )
        for category in () if asset else categories:
            if len(kinds) == 1 and category.kind in kinds:
                self.category.addItem(labels[category.id], category.id)
        self.category.setCurrentIndex(max(0, self.category.findData(previous)))
        self.category.blockSignals(False)
        self.purpose.setEnabled(not returning and not self.jobs.pending)
        self.category.setEnabled(not returning and purpose not in {None, "transfer"} and not self.jobs.pending)
        card_selection = not returning and any(
            item.kind == "card"
            and self._capabilities.get(item.row_id)
            and self._capabilities[item.row_id].state == "pending"
            for item in self.selected_items()
        )
        self.date_label.setVisible(card_selection)
        self.accounting_date.setVisible(card_selection)
        self.accounting_date.setEnabled(card_selection and purpose != "transfer" and not self.jobs.pending)
        self._update_actions()

    def _date_issue(self):
        rows = self.selected_items()
        override = self.accounting_date.text().strip()
        if override and self.accounting_date.isEnabled():
            try:
                if date.fromisoformat(override).isoformat() != override:
                    raise ValueError("noncanonical date")
            except ValueError:
                return "Enter a valid card accounting date as YYYY-MM-DD, or clear the override to retain source dates."
        for item in rows:
            capability = self._capabilities.get(item.row_id)
            if capability is not None and capability.state != "pending":
                continue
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

    def _proposal_result(self):
        purpose, category = self.purpose.currentData(), self.category.currentData()
        returning = self.action.currentData() == "needs_review"
        if not returning and purpose is None:
            return OrdinaryChangePlan(blockers=("Choose a type for the selected transactions.",))
        if not returning and (issue := self._date_issue()):
            return OrdinaryChangePlan(blockers=(issue,))
        override = (
            date.fromisoformat(self.accounting_date.text().strip())
            if self.accounting_date.isEnabled() and self.accounting_date.text().strip()
            else None
        )
        return propose_changes(
            self.selected_items(),
            self._capabilities,
            self.action.currentData(),
            purpose,
            category,
            pending_dates={item.row_id: override for item in self.selected_items() if item.kind == "card"}
            if override
            else {},
            staged=self.staged,
            asset_drafts=self.asset_drafts,
        )

    def _note_edited(self, _text):
        self._reason_edited = True

    def _viewing_staged_choice(self, selected):
        return (
            bool(selected)
            and all(item.row_id in self.staged for item in selected)
            and self.purpose.currentData() is None
            and self.category.currentData() is None
            and not self.accounting_date.text().strip()
        )

    def _update_actions(self, *_args):
        asset_target = asset_edit_target(
            self.purpose.currentData(),
            self.category.currentData(),
            tuple(item.row_id for item in self.selected_items()),
            self.staged,
        )
        self.view_asset_button.setVisible(self.purpose.currentData() in ASSET_PURPOSES or asset_target is not None)
        self.view_asset_button.setEnabled(not self.jobs.pending and asset_target is not None)
        if not hasattr(self, "preview_button"):
            return
        busy = self.jobs.pending
        current = self._loaded_revision is not None
        selected = self.selected_items()
        returning = self.action.currentData() == "needs_review"
        applicable = bool(selected) and all(
            self._capabilities.get(item.row_id) is not None
            and (
                self._capabilities[item.row_id].can_return_to_review
                if returning
                else self._capabilities[item.row_id].can_classify
            )
            for item in selected
        )
        purpose = self.purpose.currentData()
        viewing_staged = self._viewing_staged_choice(selected)
        choice_guidance = _STAGED_CHOICE_GUIDANCE if viewing_staged else "New choice for selected transactions."
        self.purpose.setToolTip(choice_guidance)
        self.category.setToolTip(choice_guidance)
        set_field_state(
            self.purpose,
            "ready"
            if applicable and purpose is not None
            else "required"
            if applicable and not viewing_staged
            else "neutral",
            choice_guidance,
        )
        category_applicable = applicable and not returning and purpose != "transfer" and not viewing_staged
        set_field_state(
            self.category,
            "ready"
            if category_applicable and self.category.currentData() is not None
            else "required"
            if category_applicable
            else "neutral",
            choice_guidance,
        )
        plan = self._proposal_result() if not busy and current else OrdinaryChangePlan()
        proposed, proposal_blockers = plan.changed_selections, plan.blockers
        automatic_reason = automatic_plan_reason(
            plan,
            self._capabilities,
            self.reason.text(),
            edited=self._reason_edited,
            staged=self.staged,
            staged_reason=self._staged_reason,
        )
        if automatic_reason != self.reason.text():
            self.reason.setText(automatic_reason)
        note_issue = (
            reason_issue(self.reason.text(), plan.resulting_selections(self.staged).values(), self._capabilities)
            if proposed
            else None
        )
        removals = plan.staged_removals(self.staged)
        changed = plan.changes_staging(self.staged, self.reason.text(), self._staged_reason)
        self.stage_button.setEnabled(
            bool(not busy and current and not proposal_blockers and not note_issue and changed)
        )
        self.stage_button.setText(
            f"Remove {len(removals)} staged {'choice' if len(removals) == 1 else 'choices'}"
            if removals and not proposed
            else "Stage selected"
        )
        guidance = stage_guidance(
            selected=bool(selected),
            busy=busy,
            current=current,
            blockers=([_STAGED_CHOICE_GUIDANCE] if viewing_staged else proposal_blockers[:2]),
            note_issue=note_issue,
            unchanged=not changed,
            plan=plan,
            removal_count=len(removals),
        )
        if busy and self._saved_notice:
            guidance = "Changes saved. Updating the remaining transactions before staging resumes."
        elif busy and self.jobs.writing:
            guidance = "Saving the confirmed review set. Staging resumes after the outcome is checked."
        elif busy:
            guidance = "Loading or checking review data. Staged choices are retained."
        self.stage_status.setText(guidance)
        self.stage_button.setToolTip(guidance)
        set_field_state(
            self.reason,
            "ready" if self.reason.text().strip() else "required" if proposed or proposal_blockers else "neutral",
            note_issue
            or "Saved notes are kept for already-matching reviews; this note applies only to staged changes.",
        )
        set_field_state(self.stage_button, "ready" if self.stage_button.isEnabled() else "neutral")
        self.preview_button.setEnabled(bool(self.staged and self._staged_reason and not busy and current))
        set_field_state(self.preview_button, "ready" if self.preview_button.isEnabled() else "neutral")
        hidden = len(self.staged.keys() - {item.row_id for item in self._visible_items()}) if self.staged else 0
        self.summary.setText(
            f"Profile review set: {len(self.staged)} staged · {hidden} hidden by filters · not saved"
            if self.staged
            else "Profile review set: empty · no unsaved changes"
        )
        self.clear_button.setEnabled(bool(self.staged) and not busy)
        self.remove_button.setEnabled(not busy and any(item.row_id in self.staged for item in selected))
        self.original_button.setEnabled(len(selected) == 1 and not busy)
        self.source_button.setEnabled(len({item.source_sha256 for item in selected}) == 1 and not busy)
        self.source_button.setText(
            "Review loan activity…"
            if selected
            and all(
                (capability := self._capabilities.get(item.row_id)) is not None
                and capability.owning_workflow in {"loan_activity", "loan", "origination"}
                for item in selected
            )
            else "Statement review…"
        )
        self.repeat_button.setEnabled(self.snapshot is not None and current and not busy)
        repeat_action = any(item.status == "Cross-source occurrence needs review" for item in selected) or (
            self._queue == "attention"
            and any(item.status == "Cross-source occurrence needs review" for item in self._visible_items())
        )
        set_field_state(self.repeat_button, "ready" if self.repeat_button.isEnabled() and repeat_action else "neutral")
        self.reload_button.setEnabled(not busy)
        self.cancel_button.setVisible(busy and not self.jobs.writing)
        self.cancel_button.setEnabled(busy and not self.jobs.writing)
        self.action.setEnabled(not busy and current)
        blockers = [
            f"{item.description or 'Transaction'}: {capability.reason or 'Action unavailable'}"
            + (f" Open {workflow_label(capability.owning_workflow)}." if capability.owning_workflow else "")
            for item in selected
            if (capability := self._capabilities.get(item.row_id)) is not None
            and not (capability.can_return_to_review if returning else capability.can_classify)
        ]
        if blockers and not busy:
            self.status.setText(
                f"{len(blockers)} of {len(selected)} selected cannot use this action; none will be skipped. "
                + " · ".join(blockers[:2])
            )
        elif (
            selected
            and not busy
            and self.reason.text().strip().casefold() == INITIAL_REASON.casefold()
            and proposed
            and reason_issue(self.reason.text(), plan.resulting_selections(self.staged).values(), self._capabilities)
        ):
            self.status.setText("Enter a new shared reason before staging changes to saved reviews.")
        issue = (
            self._date_issue() if not busy and self.snapshot is not None and selected and not viewing_staged else None
        )
        if issue and not busy:
            self.status.setText(issue)
            set_field_state(self.accounting_date, "required" if self.accounting_date.isEnabled() else "blocked")
        else:
            set_field_state(self.accounting_date, "optional")
            if not busy and self.status.text().startswith(("Posting date needs", "Enter a valid card accounting")):
                self.status.setText(_STAGED_CHOICE_GUIDANCE if viewing_staged else _DATE_CHOICE_GUIDANCE)
            # Contextual editor help may replace only ordinary help. A known
            # save, cancellation, refusal or uncertain outcome keeps priority.
            if (
                not busy
                and current
                and self.status.text()
                in {_CHOICE_GUIDANCE, _STAGED_CHOICE_GUIDANCE, _DATE_CHOICE_GUIDANCE, _STAGE_GUIDANCE}
            ):
                self.status.setText(_STAGED_CHOICE_GUIDANCE if viewing_staged else _CHOICE_GUIDANCE)
        if self._outcome_notice and not busy and not self.status.text().endswith(self._outcome_notice):
            self.status.setText(self._outcome_notice)

    def _stage(self):
        if not self.stage_button.isEnabled():
            return
        plan = self._proposal_result()
        proposed = plan.changed_selections
        if plan.blockers or (
            proposed
            and reason_issue(self.reason.text(), plan.resulting_selections(self.staged).values(), self._capabilities)
        ):
            return
        removed = plan.staged_removals(self.staged)
        for identifier in removed:
            del self.staged[identifier]
        self.staged.update(proposed)
        if proposed:
            self._staged_reason = self.reason.text().strip()
        self._update_staging()
        self.status.setText(
            _STAGE_GUIDANCE
            if proposed
            else f"Removed {len(removed)} staged choices. Saved reviews and notes kept. Nothing saved."
        )

    def _unstage(self):
        previous = len(self.staged)
        for item in self.selected_items():
            self.staged.pop(item.row_id, None)
        self._update_staging()
        removed = previous - len(self.staged)
        self._staging_feedback(
            f"Removed {removed} {'transaction' if removed == 1 else 'transactions'} from staged set. "
            f"{len(self.staged)} {'remains' if len(self.staged) == 1 else 'remain'}."
        )

    def _clear(self):
        self.staged.clear()
        self._staged_reason = ""
        self._update_staging()
        self._staging_feedback("Staged set cleared.")

    def _staging_feedback(self, action):
        self.status.setText(action + " " + (self._outcome_notice or "Nothing saved."))

    def _update_staging(self):
        self.model.sync_staging()
        self.table.viewport().update()
        self._update_actions()

    def _preview(self):
        if not self.preview_button.isEnabled():
            return
        if any(row_id not in self._items for row_id in self.staged):
            self.status.setText("A staged transaction is unavailable. Reload and inspect the retained set.")
            return
        self._activity_phase = f"Checking {len(self.staged)} staged transactions…"
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_ordinary_changes",
                (tuple(self.staged.values()),),
                {
                    "reason": self._staged_reason,
                    "expected_basis_sha256": self.snapshot.basis_sha256,
                    "expected_profile_sha256": self.snapshot.profile_sha256,
                    "preferences": self.snapshot.preferences,
                },
            ),
        )

    def _show_preview(self, preview):
        if preview.preferences != self.workspace.preferences():
            self.status.setText("Preferences changed. Reload before reviewing this set.")
            return
        labels = category_labels((category.id, category.name, category.kind) for category in self.snapshot.categories)
        labels.update(asset_labels(self.snapshot, self.asset_drafts))
        labels.update(
            {
                item.financial_account_id: item.financial_account
                for item in self.snapshot.rows
                if item.financial_account_id
            }
        )
        labels["internal:transfer-clearing:USD"] = "Transfer clearing; counterpart unresolved"
        if not confirm_changes(self, preview, self._items, labels, PURPOSE_LABELS, title="Review transaction set"):
            count = len(self.staged)
            self.status.setText(
                f"Review canceled. Nothing saved. Your {count} staged "
                + ("transaction is retained." if count == 1 else "transactions are retained.")
            )
            return
        preview_selections = {selection.row_id: selection for selection in preview.selections}
        if preview.preferences != self.workspace.preferences():
            self.status.setText("Preferences changed. Reload before reviewing this set.")
            return
        if (
            preview_selections != self.staged
            or preview.reason != self._staged_reason
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile, preferences or staged choices changed. Review the exact set again.")
            return
        self._pending_save_rows = frozenset(preview_selections)
        self._activity_phase = f"Saving {len(preview_selections)} reviewed transactions…"
        if not self.jobs.submit("save", StoreCommand("post_ordinary_changes", (preview,)), write=True):
            self._pending_save_rows = frozenset()

    def _source(self):
        rows = self.selected_items()
        if rows:
            self.source_requested.emit(rows[0].source_sha256, rows[0].row_id)

    def _original(self):
        rows = self.selected_items()
        if len(rows) == 1:
            self.original_requested.emit(rows[0].source_sha256)

    def _categories(self):
        if self.purpose.currentData() == "asset_purchase":
            identifier = create_asset_draft(self, self.asset_drafts)
            if identifier is not None:
                self._purposes_changed()
                self.category.setCurrentIndex(self.category.findData(identifier))
                self.model.category_labels.update(asset_labels(self.snapshot, self.asset_drafts))
            return
        before = profile_revision(self.jobs.profile)
        old_ids = {category.id for category in self.snapshot.categories} if self.snapshot is not None else set()
        dialog = CategoryDialog(self.workspace.profile_path, self)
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
        if profile_revision(self.jobs.profile) != before:
            self.refresh()

    def _view_asset(self):
        identifier = asset_edit_target(
            self.purpose.currentData(),
            self.category.currentData(),
            tuple(item.row_id for item in self.selected_items()),
            self.staged,
        )
        if identifier in self.asset_drafts:
            if create_asset_draft(self, self.asset_drafts, identifier=identifier, staged=self.staged) is not None:
                self._purposes_changed()
                self.category.setCurrentIndex(self.category.findData(identifier))
                self.model.category_labels.update(asset_labels(self.snapshot, self.asset_drafts))
                self._update_staging()
            return
        if self.purpose.currentData() == "asset_purchase_return":
            acquisition = next((a for a in self.snapshot.acquisitions if a.acquisition_id == identifier), None)
            identifier = acquisition.asset_account_id if acquisition is not None else None
        if identifier not in {asset.id for asset in getattr(self.snapshot, "assets", ())}:
            return
        from parsetrail.gui.tangible_assets import TangibleAssets

        dialog = TangibleAssets(self.workspace, self)
        dialog.selected_account_id = identifier
        exec_disposable(dialog)

    def _repeat(self):
        if not self.repeat_button.isEnabled():
            return
        from parsetrail.gui.source_overlap_review import SourceOverlapReview

        selected = self.selected_items()
        focus = (
            selected[0].row_id
            if len(selected) == 1 and selected[0].status == "Cross-source occurrence needs review"
            else None
        )
        dialog = SourceOverlapReview(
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
        self._update_activity()

    def _update_activity(self):
        if not hasattr(self, "activity"):
            return
        message = ""
        if self._active and self.jobs.pending:
            message = self._activity_phase
        if self._active and self.cluster_jobs.pending:
            message += (" · " if message else "") + (
                "Finishing grouping cancellation…"
                if self._cluster_blocked == self._cluster_key
                else "Preparing similar-description groups…"
            )
        self.activity.set_message(message)

    def _cancel_read(self):
        if self.jobs.cancel_reads():
            self._active_read = None
            self.status.setText(
                "Current-queue loading canceled. " + self._outcome_notice
                if self._outcome_notice
                else self._saved_notice + " Current-queue refresh cancelled; reload to continue."
                if self._saved_notice
                else "Preparation cancelled · nothing saved. Your staged review set is retained; reload or review it again when ready."
            )

    def _failed(self, _key, error):
        self._active_read = None
        self._loaded_revision = None
        self.cluster_jobs.cancel()
        self._cluster_key = self._cluster_result = None
        self._pending_save_rows = frozenset()
        if isinstance(error, ProfileCommitUncertain):
            self._outcome_notice = (
                "The saved outcome is unconfirmed. Reload saved history before confirming this review set again."
            )
            self.status.setText(self._outcome_notice)
            self._update_actions()
            return
        self._outcome_notice = (
            self._saved_notice + " The updated queue is unavailable; reload to continue. "
            if self._saved_notice
            else (
                change_refusal_guidance(error)
                or "Review could not be confirmed. Saved work is retained. Reload and retry."
            )
            + " "
        ) + str(error)
        self.status.setText(self._outcome_notice)
        self._update_actions()

    def has_unsaved_draft(self):
        return bool(self.staged) or draft_changed(
            self.selected_items(),
            self._capabilities,
            self.action.currentData(),
            self.purpose.currentData(),
            self.category.currentData(),
            self.reason.text(),
            pending_date=self.accounting_date.text(),
        )

    def shutdown(self):
        if window_write_pending(self):
            return False
        if not self.columns.close():
            return False
        if not self.jobs.close():
            return False
        self.cluster_jobs.close()
        self.tag_bar.shutdown()
        return True
