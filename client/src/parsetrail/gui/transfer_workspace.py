"""Profile-wide relationship resolution, separate from reviewing source activity."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import (
    install_form_styles,
    install_review_tabs,
    install_table_selection,
    set_field_state,
)
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.review_notes import user_review_note
from parsetrail.gui.transfer_resolution_dialogs import (
    EFFECT_LABELS,
    TransferChangeManifest,
    TransferGroupReview,
    pair_key,
)


def _qualified_date(value, provenance):
    return f"{value} ({provenance})" if provenance != "observed" else value


def _dates(item, *, compact=False):
    dates = item.source_dates or ((item.posting_date, item.date_provenance),)
    if compact and len(dates) > 1:
        provenance = dates[0][1] if len({part[1] for part in dates}) == 1 else "mixed date provenance"
        return _qualified_date(f"{dates[0][0]} – {dates[-1][0]}", provenance)
    return "; ".join(_qualified_date(value, provenance) for value, provenance in dates)


class _TransferTable(QTableWidget):
    def keyPressEvent(self, event):
        cell = self.item(self.currentRow(), 0)
        if event.key() == Qt.Key_Space and cell is not None and cell.flags() & Qt.ItemIsUserCheckable:
            cell.setCheckState(Qt.Unchecked if cell.checkState() == Qt.Checked else Qt.Checked)
            event.accept()
            return
        super().keyPressEvent(event)


class _MoneyCell(QTableWidgetItem):
    def __init__(self, amount):
        super().__init__(_money(amount))
        self.setData(Qt.UserRole + 1, amount)
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        return self.data(Qt.UserRole + 1) < other.data(Qt.UserRole + 1)


class TransferWorkspace(QWidget):
    changed = Signal()
    source_requested = Signal(str, str)
    manual_requested = Signal()

    def __init__(self, workspace, parent=None, *, focus_row_id="", focus_context="", focus_source=""):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.snapshot = None
        self.plan = None
        self._included_pairs = set()
        self._manual_pairs = set()
        self._complete_ready_keys = set()
        self._selection_identities = {}
        self._withdraw_links = set()
        self._keep_groups = set()
        self._pin_links = set()
        self._unpin_links = set()
        self._items = {}
        self._conflict_side_ids = frozenset()
        self._candidates_by_side = {}
        self._links_by_side = {}
        self._links_by_id = {}
        self._decisions = {}
        self._groups_by_side = {}
        self._visible_groups = ()
        self._waiting_ids = frozenset()
        self._pair_effects = {}
        self._focus_row = focus_row_id
        self._handoff_row = focus_row_id
        self._handoff_context = focus_context
        self._handoff_source = focus_source
        self._rendering = False
        self._draft_identity = None
        self._manual_candidates = False
        self._account_names = {}
        self._active = True
        self._dirty = True
        self._saved_notice = ""
        self._saved_summary = ""
        self._refresh_error = ""
        self._return_context = None
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Resolve transfers")
        heading.setStyleSheet("font-size: 16px; font-weight: 600")
        outer.addWidget(heading)
        self.handoff_panel = QWidget(self)
        handoff = QHBoxLayout(self.handoff_panel)
        handoff.setContentsMargins(0, 0, 0, 0)
        self.handoff_label = QLabel()
        self.handoff_label.setTextFormat(Qt.PlainText)
        self.handoff_label.setWordWrap(True)
        self.handoff_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        handoff.addWidget(self.handoff_label, 1)
        self.back_to_activity = QPushButton("Back to source review")
        self.back_to_activity.clicked.connect(self._return_to_activity)
        handoff.addWidget(self.back_to_activity)
        outer.addWidget(self.handoff_panel)
        context = self.scope_label = QLabel("All profile accounts · All statement dates · Preparing date-window scope…")
        context.setWordWrap(True)
        outer.addWidget(context)
        preparation = QHBoxLayout()
        self.prepared_counts = QLabel("Preparing matches across all unresolved activity…")
        self.prepared_counts.setWordWrap(True)
        preparation.addWidget(self.prepared_counts, 1)
        self.prepare_button = QPushButton("Refresh matches")
        self.prepare_button.clicked.connect(self.refresh)
        preparation.addWidget(self.prepare_button)
        self.cancel_button = QPushButton("Cancel preparation")
        self.cancel_button.clicked.connect(self._cancel_preparation)
        preparation.addWidget(self.cancel_button)
        outer.addLayout(preparation)
        self.preparation_bar = QProgressBar(self)
        self.preparation_bar.setRange(0, 0)
        self.preparation_bar.setTextVisible(False)
        self.preparation_bar.setAccessibleName("Preparing transfer counterparts")
        self.preparation_bar.hide()
        outer.addWidget(self.preparation_bar)
        self.tabs = QTabBar()
        self.tabs.setAccessibleName("Transfer review views")
        install_review_tabs(self.tabs)
        for label in ("Proposed pairs", "Needs attention", "Waiting sides", "Confirmed matches"):
            self.tabs.addTab(label)
        self.tabs.currentChanged.connect(self._tab_changed)
        outer.addWidget(self.tabs)
        self.ready_panel = QWidget()
        ready_layout = QVBoxLayout(self.ready_panel)
        ready_layout.setContentsMargins(0, 0, 0, 0)
        proposal_help = QLabel(
            "Proposals are not saved matches. Include pairs explicitly, then review their exact effects once."
        )
        proposal_help.setWordWrap(True)
        ready_layout.addWidget(proposal_help)
        self.ready_table = _TransferTable(0, 5)
        install_original_navigation(
            self.ready_table, self, self._prepared_original_requests, profile=workspace.profile_path
        )
        install_table_selection(self.ready_table)
        self.ready_table.setHorizontalHeaderLabels(("Include", "From", "To", "Amount", "Effect"))
        self.ready_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ready_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ready_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.ready_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.ready_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.ready_table.itemChanged.connect(self._pair_checked)
        self.ready_table.itemSelectionChanged.connect(self._ready_selected)
        self.ready_table.setSortingEnabled(True)
        ready_layout.addWidget(self.ready_table, 1)
        evidence_actions = QHBoxLayout()
        self.ready_source_button = QPushButton("From evidence")
        self.ready_source_button.clicked.connect(lambda: self._ready_source(False))
        evidence_actions.addWidget(self.ready_source_button)
        self.ready_counterpart_button = QPushButton("To evidence")
        self.ready_counterpart_button.clicked.connect(lambda: self._ready_source(True))
        evidence_actions.addWidget(self.ready_counterpart_button)
        evidence_actions.addStretch()
        self.review_all_button = QPushButton("Review all ready pairs…")
        self.review_all_button.clicked.connect(self._review_all)
        evidence_actions.addWidget(self.review_all_button)
        ready_layout.addLayout(evidence_actions)
        outer.addWidget(self.ready_panel, 1)
        self.group_panel = QWidget(self)
        group_layout = QVBoxLayout(self.group_panel)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_help = QLabel(
            "Inspect the complete connected group. Current matches remain saved while you prepare changes."
        )
        group_help.setWordWrap(True)
        group_layout.addWidget(group_help)
        self.group_table = QTableWidget(0, 4, self.group_panel)
        self.group_table.setHorizontalHeaderLabels(("Accounts", "Current matches", "Alternatives", "Why review"))
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.group_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.group_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.group_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        for column in (0, 3):
            self.group_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        install_table_selection(self.group_table)
        self.group_table.itemSelectionChanged.connect(self._group_selected)
        self.group_table.doubleClicked.connect(self._review_group)
        group_layout.addWidget(self.group_table, 1)
        self.group_button = QPushButton("Review selected group…")
        self.group_button.clicked.connect(self._review_group)
        group_layout.addWidget(self.group_button)
        outer.addWidget(self.group_panel, 1)
        self.detail_panel = QWidget()
        layout = QVBoxLayout(self.detail_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.detail_panel, 1)
        toolbar = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItem("Awaiting counterpart", "unmatched")
        self.filter.addItem("Matched", "matched")
        self.filter.addItem("All posted transfer activity", "all")
        self.filter.setAccessibleName("Transfer relationship status")
        self.filter.currentIndexChanged.connect(self._render)
        toolbar.addWidget(self.filter)
        self.counts = QLabel()
        toolbar.addWidget(self.counts, 1)
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self.refresh)
        toolbar.addWidget(reload_button)
        manual = QPushButton("Other transfer workflows…")
        manual.clicked.connect(self.manual_requested)
        toolbar.addWidget(manual)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 5)
        install_original_navigation(self.table, self, self._original_requests, profile=workspace.profile_path)
        install_table_selection(self.table)
        self.table.setHorizontalHeaderLabels(("Account", "Date", "Amount", "Direction", "State"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        for column in (0, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.setSortingEnabled(True)
        layout.addWidget(self.table, 1)
        self.saved_context = QLabel()
        self.saved_context.setTextFormat(Qt.PlainText)
        self.saved_context.setWordWrap(True)
        layout.addWidget(self.saved_context)
        form = self.form = QFormLayout()
        self.counterpart = QComboBox()
        self.counterpart.setAccessibleName("Counterpart to match")
        self.counterpart.setMinimumContentsLength(20)
        self.counterpart.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.counterpart.currentIndexChanged.connect(self._update_actions)
        form.addRow("Counterpart", self.counterpart)
        self.manual_candidates_button = QPushButton("Choose an unreviewed counterpart manually…")
        self.manual_candidates_button.clicked.connect(self._show_manual_candidates)
        form.addRow("", self.manual_candidates_button)
        self.reason = QLineEdit("Initial Review")
        self.reason.setMaxLength(500)
        self.reason.textChanged.connect(self._update_actions)
        form.addRow("Match note", self.reason)
        self.correction_reason = QLineEdit()
        self.correction_reason.setMaxLength(500)
        self.correction_reason.setPlaceholderText("Required only to withdraw a saved match or posting")
        self.correction_reason.textChanged.connect(self._update_actions)
        form.addRow("Reason for withdrawal", self.correction_reason)
        layout.addLayout(form)
        self.status = QLabel("Loading transfer relationships…")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.match_button = QPushButton("Include this pair…")
        self.match_button.clicked.connect(self._include_pair)
        actions.addWidget(self.match_button)
        self.source_button = QPushButton("Review source")
        self.source_button.clicked.connect(self._open_source)
        actions.addWidget(self.source_button)
        self.counterpart_source = QPushButton("Counterpart evidence")
        self.counterpart_source.clicked.connect(self._open_counterpart_source)
        actions.addWidget(self.counterpart_source)
        self.inspect_group_button = QPushButton("Review connected group…")
        self.inspect_group_button.clicked.connect(self._review_item_group)
        actions.addWidget(self.inspect_group_button)
        actions.addStretch()
        self.withdraw_button = QPushButton("Withdraw match…")
        self.withdraw_button.clicked.connect(self._withdraw_match)
        actions.addWidget(self.withdraw_button)
        self.withdraw_posting_button = QPushButton("Withdraw unmatched posting…")
        self.withdraw_posting_button.clicked.connect(self._withdraw_posting)
        actions.addWidget(self.withdraw_posting_button)
        self.corrections = QPushButton("Corrections…")
        self.corrections.setCheckable(True)
        self.corrections.toggled.connect(self._update_actions)
        actions.addWidget(self.corrections)
        layout.addLayout(actions)
        protection = QHBoxLayout()
        self.pin_button = QPushButton("Prepare pin current match")
        self.pin_button.clicked.connect(self._stage_pin)
        protection.addWidget(self.pin_button)
        self.unpin_button = QPushButton("Prepare unpin current match")
        self.unpin_button.clicked.connect(self._stage_unpin)
        protection.addWidget(self.unpin_button)
        self.history_button = QPushButton("Match history…")
        self.history_button.clicked.connect(self._show_match_history)
        protection.addWidget(self.history_button)
        protection.addStretch()
        layout.addLayout(protection)
        self.batch_summary = QLabel("No matches prepared")
        self.batch_summary.setWordWrap(True)
        batch_actions = QHBoxLayout()
        batch_actions.addWidget(self.batch_summary, 1)
        self.clear_button = QPushButton("Clear prepared choices")
        self.clear_button.clicked.connect(self._clear_choices)
        batch_actions.addWidget(self.clear_button)
        self.batch_button = QPushButton("Review prepared changes…")
        self.batch_button.clicked.connect(self._preview_batch)
        batch_actions.addWidget(self.batch_button)
        outer.addLayout(batch_actions)
        note_row = QHBoxLayout()
        note_row.addWidget(QLabel("Prepared match note"))
        removed_reason = self.form.takeRow(self.reason)
        if removed_reason.labelItem is not None:
            removed_reason.labelItem.widget().hide()
            removed_reason.labelItem.widget().deleteLater()
        self.batch_reason = self.reason
        self.batch_reason.setAccessibleName("Prepared transfer match note")
        self.batch_reason.textChanged.connect(self._update_batch_actions)
        note_row.addWidget(self.batch_reason, 1)
        note_row.addWidget(manual)
        outer.addLayout(note_row)
        self.status.setParent(self)
        outer.addWidget(self.status)
        self._tab_changed()
        self.filter.hide()
        self._update_handoff()
        self.refresh()

    def refresh(self, *, force=True):
        if not force and not self._dirty:
            return
        self._dirty = True
        if not self._active:
            return
        if self.jobs.writing:
            return
        if self._handoff_row:
            self._focus_row = self._handoff_row
        current = self._current()
        if current is not None and not self._focus_row and self.tabs.currentIndex() != 0:
            self._focus_row = current.row_ids[0]
        preferences = self.workspace.preferences()

        self.jobs.submit("snapshot", CompoundCommand("transfer_workspace", kwargs={"preferences": preferences}))

    def set_active(self, active):
        self._active = bool(active)
        if active and self._dirty:
            self.refresh(force=False)

    def invalidate(self, *, read=False):
        self._dirty = True
        self._update_actions()
        self._update_batch_actions()
        if read and self._active:
            self.refresh(force=False)

    def focus_row(self, row_id, *, context=None, source_sha256=None, return_label=None):
        self._focus_row = row_id
        self._handoff_row = row_id
        if context is not None:
            self._handoff_context = context
        if source_sha256 is not None:
            self._handoff_source = source_sha256
        if return_label is not None:
            self.back_to_activity.setText(return_label)
        self._update_handoff()
        if self.snapshot is not None:
            target = next(
                (
                    item
                    for item in self.snapshot.items
                    if row_id in item.row_ids and (not item.id.startswith("row:") or item.id in self._pending_raw_ids)
                ),
                None,
            )
            current_filter = self.filter.currentData()
            if target is None:
                self.tabs.setCurrentIndex(2)
                self._focus_row = row_id
            if target is not None:
                if target.status == "matched":
                    self.tabs.setCurrentIndex(3)
                elif target.id in self._waiting_ids:
                    self.tabs.setCurrentIndex(2)
                elif any(target.id in pair_key(pair) for pair in self.plan.ready_proposed_pairs):
                    self.tabs.setCurrentIndex(0)
                    for row in range(self.ready_table.rowCount()):
                        if target.id in self.ready_table.item(row, 0).data(Qt.UserRole):
                            self.ready_table.selectRow(row)
                            break
                else:
                    self.tabs.setCurrentIndex(1)
                    group = self._groups_by_side.get(target.id)
                    if group is not None:
                        for row, shown in enumerate(self._visible_groups):
                            if shown.group_id == group.group_id:
                                self.group_table.selectRow(row)
                                break
            if target is not None and current_filter not in {"all", target.status}:
                self.filter.setCurrentIndex(max(0, self.filter.findData(target.status)))
            self._render()
            # Navigation may already have started a fresh snapshot. Rendering
            # the retained state must not consume that read's return target.
            if self.jobs.pending:
                self._focus_row = row_id

    def _handoff_item(self):
        if self.snapshot is None:
            return None
        return next(
            (
                item
                for item in self.snapshot.items
                if self._handoff_row in item.row_ids
                and (not item.id.startswith("row:") or item.id in self._pending_raw_ids)
            ),
            None,
        )

    def _update_handoff(self):
        if not hasattr(self, "handoff_panel"):
            return
        self.handoff_panel.setVisible(bool(self._handoff_row))
        self.back_to_activity.setVisible(bool(self._handoff_source))
        self.back_to_activity.setEnabled(not self.jobs.writing)
        if not self._handoff_row:
            return
        item = self._handoff_item()
        context = (
            f"{item.account_name} · {_dates(item, compact=True)} · {_money(item.gross_minor)}"
            if item is not None
            else self._handoff_context or "Selected source activity"
        )
        if self.jobs.pending:
            result = "Saving confirmed changes…" if self.jobs.writing else "Checking counterparts for this activity…"
        elif self._refresh_error:
            result = self._refresh_error
        elif self.snapshot is None:
            result = "Preparing counterparts for the selected activity…"
        elif item is None:
            result = "The selected activity is not in the prepared results. Return to its source or refresh; no different activity is selected for you."
        elif item.status == "matched":
            result = (
                "Confirmed match. Inspect the saved relationship below."
                if self._link(item)
                else "Fully allocated in loan activity. Review the source explanation for its breakdown."
            )
        elif item.status == "blocked" and item.kind != "source":
            result = (
                "Partially allocated in loan activity. An unexplained remainder remains; review the source explanation."
            )
        elif self._limit_reason():
            result = "Preparation incomplete. Counterpart availability is unknown; refresh to retry."
        elif item.id in self._waiting_ids and not self._candidates_by_side.get(item.id):
            result = (
                "Transfer saved · not recorded. "
                if item.id in self._pending_raw_ids
                else "Posted · counterpart unresolved. "
            ) + "No eligible counterpart found in the prepared scope. Import or review bank evidence, then refresh."
        else:
            state = (
                "Transfer saved · not recorded. "
                if item.id in self._pending_raw_ids
                else "Posted · counterpart unresolved. "
            )
            result = state + "Proposals require review and explicit confirmation. No match is saved by preparation."
        self.handoff_label.setText(
            f"Selected activity: {context}\n{result} Matching checks activity across the profile."
        )

    def _return_to_activity(self):
        if self._handoff_source and self._handoff_row and not self.jobs.writing:
            self.source_requested.emit(self._handoff_source, self._handoff_row)

    def shutdown(self):
        return self.jobs.close()

    def capture_return_context(self):
        position = self.ready_table.currentRow()
        pair = self._prepared_pair(position)
        item = self._current()
        return (
            self.tabs.currentIndex(),
            self.filter.currentData(),
            (pair.outgoing_id, pair.incoming_id) if pair is not None else None,
            item.id if item is not None else None,
            self.ready_table.verticalScrollBar().value(),
            self.ready_table.horizontalScrollBar().value(),
            self.table.verticalScrollBar().value(),
            self.table.horizontalScrollBar().value(),
        )

    def restore_return_context(self, context):
        self._return_context = context
        self._apply_return_context()

    def _apply_return_context(self):
        if self._return_context is None or self.jobs.pending:
            return
        tab, selected_filter, pair_key, item_id, ready_y, ready_x, detail_y, detail_x = self._return_context
        if self._limit_reason() and tab in (0, 1):
            tab = 2
        self._return_context = None
        self._focus_row = ""
        self.tabs.setCurrentIndex(tab)
        self.filter.setCurrentIndex(max(0, self.filter.findData(selected_filter)))
        self._render()
        if pair_key is not None:
            for row in range(self.ready_table.rowCount()):
                if self.ready_table.item(row, 0).data(Qt.UserRole) == pair_key:
                    self.ready_table.selectRow(row)
                    break
        if item_id is not None:
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).data(Qt.UserRole) == item_id:
                    self.table.selectRow(row)
                    break
        for bar, value in (
            (self.ready_table.verticalScrollBar(), ready_y),
            (self.ready_table.horizontalScrollBar(), ready_x),
            (self.table.verticalScrollBar(), detail_y),
            (self.table.horizontalScrollBar(), detail_x),
        ):
            bar.setValue(value)
        (self.ready_table if tab == 0 else self.table).setFocus()

    def _completed(self, key, result):
        if key == "snapshot":
            included, manual = set(self._included_pairs), set(self._manual_pairs)
            old_identities = dict(self._selection_identities)
            old_plan = self.plan
            self.plan, self._account_names = result
            self.snapshot = self.plan.snapshot
            self._index_snapshot()
            available = {(pair.outgoing_id, pair.incoming_id) for pair in self.snapshot.candidates}
            if not self._limit_reason():
                self._complete_ready_keys = {
                    (pair.outgoing_id, pair.incoming_id)
                    for pair in getattr(self.plan, "ready_proposed_pairs", self.plan.ready_pairs)
                }
                self._manual_pairs = manual & available
                self._included_pairs = {
                    selected
                    for selected in included & available
                    if old_identities.get(selected) == self._proposal_identity(selected)
                }
                self._selection_identities = {
                    selected: self._proposal_identity(selected) for selected in self._included_pairs
                }
                # A changed group invalidates its staged decision, never silently
                # reinterprets it against new evidence.
                if old_plan is not None:
                    old_groups = {group.group_id: group.evidence_sha256 for group in old_plan.groups}
                    stable = {
                        group.group_id
                        for group in self.plan.groups
                        if old_groups.get(group.group_id) == group.evidence_sha256
                    }
                    self._keep_groups.intersection_update(stable)
                    stable_links = {
                        link
                        for group in self.plan.groups
                        if group.group_id in stable
                        for link in group.current_link_ids
                    }
                    for selected in (self._withdraw_links, self._pin_links, self._unpin_links):
                        selected.intersection_update(stable_links)
            self._dirty = False
            self._refresh_error = ""
            self._render_prepared()
            self._render_groups()
            self.scope_label.setText(
                f"All profile accounts · All statement dates · Counterpart date window: {self.snapshot.max_day_gap} days"
            )
            if self._focus_row:
                self.focus_row(self._focus_row)
            else:
                self._render()
            if not self._limit_reason() and included - self._included_pairs:
                self.status.setText(
                    f"{len(included - self._included_pairs)} previously included proposals changed or are unavailable. Review the current set."
                )
            self._apply_return_context()
            self._update_handoff()
        elif key == "batch_preview":
            self._confirm_batch(result)
        elif key == "decision_history":
            self._open_match_history(result)
        else:
            if key == "batch_save":
                effects = []
                for count, singular, plural in (
                    (len(result.links), "match", "matches"),
                    (len(result.withdrawn_link_ids), "withdrawal", "withdrawals"),
                    (len(result.decision_revision_ids), "relationship decision", "relationship decisions"),
                ):
                    if count:
                        effects.append(f"{count} {singular if count == 1 else plural}")
                self._saved_summary = "Saved " + ", ".join(effects) + "."
            else:
                self._saved_summary = (
                    "Match withdrawn."
                    if key == "withdraw_match"
                    else "Posting withdrawn."
                    if key == "withdraw_posting"
                    else "Saved 1 match."
                )
            self._saved_notice = "Saved. Existing source amounts and dates are retained."
            self._dirty = True
            self._included_pairs.clear()
            self._manual_pairs.clear()
            self._selection_identities.clear()
            self._withdraw_links.clear()
            self._keep_groups.clear()
            self._pin_links.clear()
            self._unpin_links.clear()
            self.correction_reason.clear()
            self.reason.setText("Initial Review")
            self.status.setText("Saved. Existing source amounts and dates are retained.")
            self.refresh()
            self.changed.emit()

    def _index_snapshot(self):
        """Presentation indexes belong only to this immutable prepared result."""
        self._items = {item.id: item for item in self.snapshot.items}
        self._pending_raw_ids = frozenset(getattr(self.snapshot, "pending_raw_item_ids", ()))
        self._conflict_side_ids = frozenset(
            identifier for pair in self.plan.conflicts for identifier in (pair.outgoing_id, pair.incoming_id)
        )
        adjacent = {}
        for candidate in self.snapshot.candidates:
            for identifier in (candidate.outgoing_id, candidate.incoming_id):
                adjacent.setdefault(identifier, []).append(candidate)
        self._candidates_by_side = {identifier: tuple(values) for identifier, values in adjacent.items()}
        self._links_by_side = {}
        self._links_by_id = {link.link_id: link for link in self.snapshot.links}
        for link in self.snapshot.links:
            if getattr(link, "status", "active") == "active":
                for identifier in (link.outgoing_id, link.incoming_id):
                    self._links_by_side.setdefault(identifier, link)
        self._groups_by_side = {
            identifier: group for group in getattr(self.plan, "groups", ()) for identifier in group.item_ids
        }
        self._decisions = {decision.link_id: decision for decision in getattr(self.plan, "decisions", ())}
        self._waiting_ids = frozenset(getattr(self.plan, "waiting_item_ids", ())) | frozenset(
            getattr(self.plan, "blocked_item_ids", ())
        )
        self._pair_effects = dict(getattr(self.plan, "pair_effects", ()))

    def _proposal_identity(self, key):
        group = self._groups_by_side.get(key[0])
        return tuple(self._items[identifier].version for identifier in key), (
            group.evidence_sha256 if group is not None else self.plan.plan_sha256
        )

    def _render_groups(self):
        previous = self.group_table.currentRow()
        old = getattr(self, "_visible_groups", ())
        selected = old[previous].group_id if 0 <= previous < len(old) else None
        self._visible_groups = self._attention_groups()
        self.group_table.setRowCount(len(self._visible_groups))
        for row, group in enumerate(self._visible_groups):
            accounts = tuple(dict.fromkeys(self._items[key].account_name for key in group.item_ids))
            explanation = group.explanation
            if group.group_id in self._keep_groups:
                explanation += " · Keep current staged"
            if set(group.current_link_ids) & self._withdraw_links:
                explanation += " · Replacement staged"
            for column, text in enumerate(
                (
                    "\n".join(accounts),
                    str(len(group.current_link_ids)),
                    str(
                        len(
                            set(group.candidate_keys)
                            - {pair_key(self._links_by_id[key]) for key in group.current_link_ids}
                        )
                    ),
                    explanation,
                )
            ):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.group_table.setItem(row, column, item)
        self.group_table.resizeRowsToContents()
        target = next((row for row, group in enumerate(self._visible_groups) if group.group_id == selected), 0)
        if self._visible_groups:
            self.group_table.selectRow(target)
        self._group_selected()

    def _group_selected(self):
        self.group_button.setEnabled(self.group_table.currentRow() >= 0 and not self.jobs.pending and not self._dirty)

    def _review_group(self, *_args):
        row = self.group_table.currentRow()
        if not self.group_button.isEnabled() or not 0 <= row < len(self._visible_groups):
            return
        self._edit_group(self._visible_groups[row])

    def _attention_groups(self):
        saved = {link.link_id: pair_key(link) for link in self.snapshot.links}
        return tuple(
            group
            for group in self.plan.groups
            if group.status in {"conflict", "attention"}
            or group.needs_review
            or (
                group.status == "protected"
                and set(group.candidate_keys) - {saved[key] for key in group.current_link_ids}
            )
        )

    def _review_item_group(self):
        item = self._current()
        group = self._groups_by_side.get(item.id) if item else None
        if group is not None and self.inspect_group_button.isEnabled():
            self._edit_group(group)

    def _edit_group(self, group):
        plan = self.plan
        dialog = TransferGroupReview(
            plan,
            group,
            included=self._included_pairs,
            withdrawn=self._withdraw_links,
            profile=self.workspace.profile_path,
            parent=self,
        )
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            action, pairs, withdrawals = dialog.action, dialog.pairs, dialog.withdraw_link_ids
        finally:
            dialog.deleteLater()
        if self._dirty or self.plan is not plan or plan.preferences != self.workspace.preferences():
            self.status.setText("This group changed. Refresh before preparing its decision.")
            return
        group_keys = set(group.candidate_keys)
        self._included_pairs.difference_update(group_keys)
        self._manual_pairs.difference_update(group_keys)
        self._withdraw_links.difference_update(group.current_link_ids)
        self._keep_groups.discard(group.group_id)
        self._pin_links.difference_update(group.current_link_ids)
        self._unpin_links.difference_update(group.current_link_ids)
        if action == "keep":
            self._keep_groups.add(group.group_id)
        elif action == "pin":
            self._pin_links.update(key for key in group.current_link_ids if not self._decisions[key].protected)
            self._unpin_links.difference_update(group.current_link_ids)
        elif action == "unpin":
            self._unpin_links.update(key for key in group.current_link_ids if self._decisions[key].protected)
            self._pin_links.difference_update(group.current_link_ids)
        else:
            self._included_pairs.update(pairs)
            self._selection_identities.update({key: self._proposal_identity(key) for key in pairs})
            self._withdraw_links.update(withdrawals)
            candidates = {pair_key(pair): pair for pair in self.snapshot.candidates}
            self._manual_pairs.update(key for key in pairs if not candidates[key].automatic)
        self.status.setText(
            "Unpin staged. Confirm this unpin first, then refresh the group to prepare a replacement."
            if action == "unpin"
            else "Group choice staged. Review prepared changes to inspect and confirm the complete effects."
        )
        self._render_prepared()
        self._render_groups()

    def _stage_pin(self):
        link = self._link(self._current())
        if link is not None and self.pin_button.isEnabled():
            self._pin_links.add(link.link_id)
            self._unpin_links.discard(link.link_id)
            self._update_batch_actions()
            self.status.setText("Pin staged. Review prepared changes to confirm protection of this saved match.")

    def _stage_unpin(self):
        link = self._link(self._current())
        if link is not None and self.unpin_button.isEnabled():
            self._unpin_links.add(link.link_id)
            self._pin_links.discard(link.link_id)
            self._update_batch_actions()
            self.status.setText("Unpin staged. The current match stays saved; future evidence may propose a change.")

    def _show_match_history(self):
        link = self._link(self._current())
        if link is None:
            return
        self._history_link_id = link.link_id
        self.jobs.submit("decision_history", StoreCommand("transfer_resolution_decision_history", (link.link_id,)))

    def _open_match_history(self, decisions):
        link = next((saved for saved in self.snapshot.links if saved.link_id == self._history_link_id), None)
        if link is None:
            self.status.setText("The selected relationship changed. Refresh to inspect its saved history.")
            return
        lines = []
        for saved in self.snapshot.links:
            if not set(pair_key(saved)) & set(pair_key(link)):
                continue
            decision = self._decisions.get(saved.link_id)
            lines.append(f"{saved.created_at} · {saved.status} · {user_review_note(saved.reason)}")
            lines.append(
                f"Origin: {decision.origin if decision else 'historical'} · "
                f"{'Protected' if decision and decision.protected else 'Unpinned'}"
            )
            if decision:
                lines.append(
                    f"Decision revision: {decision.revision_id}\nAcknowledged evidence: "
                    f"{decision.acknowledged_evidence_sha256 or 'Not acknowledged'}"
                )
            lines.append(f"Relationship: {saved.link_id}")
            lines.append("Raw saved note and proof commitments:\n" + saved.reason)
        lines.append("Decision history for the selected relationship")
        for decision in decisions:
            lines.append(
                f"Revision {decision.revision_id} · {decision.action.title()} · Origin: {decision.origin.title()} · "
                f"{'Protected' if decision.protected else 'Unpinned'}\n"
                f"Acknowledged evidence: {decision.acknowledged_evidence_sha256 or 'Not acknowledged'}"
            )
        if not decisions:
            lines.append("Historical relationship · no independently proven automatic decision history")
        dialog = QDialog(self)
        dialog.setWindowTitle("Saved transfer relationship history")
        dialog.resize(700, 420)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(dialog)
        text.setReadOnly(True)
        text.setPlainText("\n\n".join(lines))
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        exec_disposable(dialog)

    def _limit_reason(self):
        return getattr(self.snapshot, "candidate_limit_reason", None)

    def _render(self, *_args):
        if self.snapshot is None:
            return
        previous = self._current()
        previous_id = previous.id if previous is not None else None
        previous_choice = self.counterpart.currentData()
        previous_correction = self.correction_reason.text()
        previous_identity = self._draft_identity
        self._rendering = True
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self._visible = tuple(item for item in self.snapshot.items if self._in_tab(item))
        self.table.setRowCount(len(self._visible))
        for index, item in enumerate(self._visible):
            state = {
                "unmatched": "Recorded · awaiting counterpart",
                "matched": "Recorded · confirmed match",
                "withdrawn": "Withdrawn",
                "unposted": "Transfer saved · not recorded",
            }.get(item.status, item.status)
            if item.kind != "source" and item.status == "blocked":
                state = "Recorded · partially allocated in loan activity"
            elif item.status == "matched" and self._link(item) is None:
                state = "Recorded · fully allocated in loan activity"
            if item.id in self._pending_raw_ids:
                state = "Transfer saved · not recorded"
            group = self._groups_by_side.get(item.id)
            if group is not None and self.tabs.currentIndex() == 2:
                state += " · " + group.explanation
            for column, text in enumerate(
                (item.account_name, _dates(item, compact=True), _money(item.gross_minor), item.direction.title(), state)
            ):
                cell = _MoneyCell(item.gross_minor) if column == 2 else QTableWidgetItem(str(text))
                cell.setToolTip(str(text))
                if column == 0:
                    cell.setData(Qt.UserRole, item.id)
                if column == 1:
                    cell.setToolTip(_dates(item))
                if column == 2:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(index, column, cell)
        self.table.setSortingEnabled(True)
        self.table.resizeRowsToContents()
        self.table.blockSignals(False)
        unmatched = sum(
            item.status in {"unmatched", "blocked"} and not item.id.startswith("row:") for item in self.snapshot.items
        )
        self.counts.setText(
            f"{len(self._visible)} sides shown · {unmatched} recorded sides awaiting resolution across the profile"
        )
        target = next(
            (
                i
                for i in range(self.table.rowCount())
                if self._focus_row in self._items[self.table.item(i, 0).data(Qt.UserRole)].row_ids
                or (not self._focus_row and self.table.item(i, 0).data(Qt.UserRole) == previous_id)
            ),
            -1 if self._focus_row else 0,
        )
        if self._visible and target >= 0:
            self.table.selectRow(target)
        elif self._focus_row:
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
        self._focus_row = ""
        self._rendering = False
        self._selected()
        current = self._current()
        if current is not None and current.id == previous_id:
            choice = self.counterpart.findData(previous_choice)
            if choice >= 0:
                self.counterpart.setCurrentIndex(choice)
            if previous_identity == self._draft_identity:
                self.correction_reason.setText(previous_correction)

    @staticmethod
    def _side_original_requests(side):
        # A combined lender side may contain components from different originals.
        # Each qualified row already carries its exact source/extraction identity.
        return tuple(OriginalRowRequest(row_id, context=side.account_name) for row_id in side.row_ids)

    def _original_requests(self, index):
        return self._side_original_requests(self._items[self.table.item(index.row(), 0).data(Qt.UserRole)])

    def _prepared_original_requests(self, index):
        pair = self._prepared_pair(index.row()) if hasattr(self, "_prepared_pair") else self._prepared_rows[index.row()]
        return tuple(
            request
            for item_id in (pair.outgoing_id, pair.incoming_id)
            for request in self._side_original_requests(self._items[item_id])
        )

    def _current(self):
        index = self.table.currentRow()
        cell = self.table.item(index, 0)
        return self._items.get(cell.data(Qt.UserRole)) if cell is not None else None

    def _prepared_pair(self, row):
        cell = self.ready_table.item(row, 0)
        key = cell.data(Qt.UserRole) if cell is not None else None
        return next((pair for pair in getattr(self, "_prepared_rows", ()) if pair_key(pair) == key), None)

    def _in_tab(self, item):
        if self.plan is None:
            return True
        mode = self.tabs.currentIndex()
        if mode == 0:
            return False
        if mode == 3:
            return item.status == "matched"
        groups = getattr(self, "_groups_by_side", {})
        if groups:
            if self._limit_reason():
                return mode == 2 and item.status != "matched"
            return mode == 2 and item.id in self._waiting_ids
        if self._limit_reason():
            return mode == 1 and (item.status == "unmatched" or item.id in self._pending_raw_ids)
        if item.status != "unmatched":
            return False
        if mode == 2:
            return item.id in self.plan.missing_item_ids
        return item.id in self._conflict_side_ids

    def _tab_changed(self, *_args):
        if not hasattr(self, "detail_panel"):
            return
        ready = self.tabs.currentIndex() == 0
        self.ready_panel.setVisible(ready)
        self.group_panel.setVisible(self.tabs.currentIndex() == 1)
        self.detail_panel.setVisible(self.tabs.currentIndex() in (2, 3))
        if hasattr(self, "filter"):
            self.filter.setCurrentIndex(1 if self.tabs.currentIndex() == 3 else 0)
        if self.snapshot is not None:
            self._render()
            self._render_groups()

    def _render_prepared(self):
        if self.plan is None:
            return
        position = self.ready_table.currentRow()
        old_cell = self.ready_table.item(position, 0)
        selected_key = old_cell.data(Qt.UserRole) if old_cell else None
        scroll = self.ready_table.verticalScrollBar().value()
        limited = self._limit_reason()
        self.tabs.setTabText(0, "Proposed · unavailable" if limited else "Proposed pairs")
        self.tabs.setTabText(1, "Needs attention")
        self.tabs.setTabText(2, "Unclassified sides" if limited else "Waiting sides")
        self.tabs.setTabText(
            3,
            "Confirmed / allocated"
            if any(item.status == "matched" and self._link(item) is None for item in self.snapshot.items)
            else "Confirmed matches",
        )
        self.tabs.setTabEnabled(0, not limited)
        self.tabs.setTabEnabled(2, True)
        self._update_prepared_counts()
        if limited and self.tabs.currentIndex() in (0, 1):
            self.tabs.setCurrentIndex(2)
        ready_keys = {
            (pair.outgoing_id, pair.incoming_id)
            for pair in getattr(self.plan, "ready_proposed_pairs", self.plan.ready_pairs)
        }
        shown_keys = ready_keys | self._manual_pairs
        self._prepared_rows = tuple(
            pair for pair in self.snapshot.candidates if (pair.outgoing_id, pair.incoming_id) in shown_keys
        )
        self.ready_table.blockSignals(True)
        self.ready_table.setSortingEnabled(False)
        self.ready_table.clearSelection()
        self.ready_table.setCurrentCell(-1, -1)
        self.ready_table.setRowCount(len(self._prepared_rows))
        effects = dict(getattr(self.plan, "pair_effects", ()))
        for row, pair in enumerate(self._prepared_rows):
            outgoing, incoming = self._items[pair.outgoing_id], self._items[pair.incoming_id]
            key = pair.outgoing_id, pair.incoming_id
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            check.setData(Qt.UserRole, key)
            check.setCheckState(Qt.Checked if key in self._included_pairs else Qt.Unchecked)
            self.ready_table.setItem(row, 0, check)
            for column, text in enumerate(
                (
                    f"{outgoing.account_name}\n{_dates(outgoing, compact=True)}",
                    f"{incoming.account_name}\n{_dates(incoming, compact=True)}",
                    _money(outgoing.gross_minor),
                    EFFECT_LABELS.get(effects.get(key), "Match existing records only"),
                ),
                1,
            ):
                cell = _MoneyCell(outgoing.gross_minor) if column == 3 else QTableWidgetItem(text)
                cell.setToolTip(text)
                self.ready_table.setItem(row, column, cell)
        self.ready_table.resizeRowsToContents()
        self.ready_table.setSortingEnabled(True)
        self.ready_table.blockSignals(False)
        if selected_key is not None:
            for row in range(self.ready_table.rowCount()):
                if self.ready_table.item(row, 0).data(Qt.UserRole) == selected_key:
                    self.ready_table.selectRow(row)
                    break
        self.ready_table.verticalScrollBar().setValue(scroll)
        self._update_batch_actions()
        self._ready_selected()

    def _sync_prepared_inclusion(self):
        """Change inclusion without replacing unchanged cells or their view state."""
        table = self.ready_table
        blocked, sorting = table.blockSignals(True), table.isSortingEnabled()
        scroll = table.verticalScrollBar().value()
        try:
            table.setSortingEnabled(False)
            for row in range(table.rowCount()):
                cell = table.item(row, 0)
                state = Qt.Checked if cell.data(Qt.UserRole) in self._included_pairs else Qt.Unchecked
                if cell.checkState() != state:
                    cell.setCheckState(state)
        finally:
            table.setSortingEnabled(sorting)
            table.verticalScrollBar().setValue(scroll)
            table.blockSignals(blocked)
        self._update_batch_actions()
        self._ready_selected()

    def _pair_checked(self, cell):
        if cell.column() != 0 or cell.row() >= len(self._prepared_rows):
            return
        key = self.ready_table.item(cell.row(), 0).data(Qt.UserRole)
        if cell.checkState() == Qt.Checked:
            conflicting = any(set(key) & set(other) for other in self._included_pairs if other != key)
            if conflicting:
                self.status.setText(
                    "A source side is already included in another prepared pair. Exclude that pair first."
                )
                cell.setCheckState(Qt.Unchecked)
                return
            self._included_pairs.add(key)
            self._selection_identities[key] = self._proposal_identity(key)
        else:
            self._included_pairs.discard(key)
            self._selection_identities.pop(key, None)
        self._update_batch_actions()

    def _ready_selected(self):
        selected = self.ready_table.currentRow() >= 0 and not self.jobs.pending
        self.ready_source_button.setEnabled(selected)
        self.ready_counterpart_button.setEnabled(selected)

    def _ready_source(self, incoming):
        position = self.ready_table.currentRow()
        if 0 <= position < len(self._prepared_rows):
            pair = self._prepared_pair(position)
            item = self._items[pair.incoming_id if incoming else pair.outgoing_id]
            self.source_requested.emit(item.source_sha256, item.row_ids[0])

    def _update_batch_actions(self, *_args):
        if not hasattr(self, "batch_button"):
            return
        self._update_prepared_counts()
        count = len(self._included_pairs)
        decisions = len(self._withdraw_links) + len(self._keep_groups) + len(self._pin_links) + len(self._unpin_links)
        shown_keys = {pair_key(pair) for pair in getattr(self, "_prepared_rows", ())}
        hidden = len(self._included_pairs - shown_keys)
        self.batch_summary.setText(
            f"Preparation incomplete · {count} included pairs retained; matching unavailable"
            if self._limit_reason()
            else f"{count} pairs included ({hidden} in other views) · {decisions} relationship decisions · nothing saved until confirmation"
            if count <= 2000
            else f"{count} pairs included · At most 2,000 pairs can be confirmed together. Exclude pairs explicitly before reviewing this set."
        )
        note = self.batch_reason.text().strip() if hasattr(self, "batch_reason") else "Initial Review"
        self.batch_button.setEnabled(
            bool(
                self.plan is not None
                and not self._limit_reason()
                and not self._dirty
                and (count or decisions)
                and count <= 2000
                and note
                and not self.jobs.pending
            )
        )
        set_field_state(self.batch_button, "ready" if self.batch_button.isEnabled() else "neutral")
        self.prepare_button.setEnabled(not self.jobs.pending)
        self.cancel_button.setEnabled(self.jobs.pending and not self.jobs.writing)
        self.clear_button.setEnabled(bool(count or decisions) and not self.jobs.pending)
        self.review_all_button.setText(f"Review all {len(self._complete_ready_keys)} ready pairs…")
        self.review_all_button.setEnabled(bool(self._complete_ready_keys) and not self.jobs.pending and not self._dirty)

    def _review_all(self):
        if not self.review_all_button.isEnabled():
            return
        owners = {identifier: key for key in self._included_pairs for identifier in key}
        if any(
            identifier in owners and owners[identifier] != key
            for key in self._complete_ready_keys
            for identifier in key
        ):
            self.status.setText(
                "A staged alternative competes with a ready pair. Review that group or clear prepared choices before including all ready pairs."
            )
            return
        self._included_pairs.update(self._complete_ready_keys)
        self._selection_identities.update({key: self._proposal_identity(key) for key in self._complete_ready_keys})
        self._sync_prepared_inclusion()
        self._preview_batch()

    def _clear_choices(self):
        if self.jobs.pending:
            return
        membership_changed = bool(self._manual_pairs)
        for choices in (
            self._included_pairs,
            self._manual_pairs,
            self._selection_identities,
            self._withdraw_links,
            self._keep_groups,
            self._pin_links,
            self._unpin_links,
        ):
            choices.clear()
        if membership_changed:
            self._render_prepared()
        else:
            self._sync_prepared_inclusion()
        self._render_groups()
        self.status.setText("Prepared choices cleared. Saved matches and recorded money are unchanged.")

    def _cancel_preparation(self):
        if self.jobs.cancel_reads():
            self._dirty = True
            self._refresh_error = "Preparation cancelled · no match saved by preparation. Recorded activity and staged choices are retained; refresh to verify them."
            self.status.setText(self._refresh_error)
            self._update_batch_actions()
            self._update_handoff()

    def _preview_batch(self):
        if not self.batch_button.isEnabled():
            return
        plan, pairs, manual = (
            self.plan,
            tuple(sorted(self._included_pairs)),
            tuple(sorted(self._manual_pairs & self._included_pairs)),
        )
        reason = self.batch_reason.text().strip()
        self.jobs.submit(
            "batch_preview",
            StoreCommand(
                "preview_transfer_resolution_changes",
                (plan, pairs),
                {
                    "reason": reason,
                    "manual_pairs": manual,
                    "withdraw_link_ids": tuple(sorted(self._withdraw_links)),
                    "keep_group_ids": tuple(sorted(self._keep_groups)),
                    "pin_link_ids": tuple(sorted(self._pin_links)),
                    "unpin_link_ids": tuple(sorted(self._unpin_links)),
                },
            ),
        )

    def _confirm_batch(self, preview):
        if (
            preview.plan.preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile or preferences changed. Refresh and prepare these matches again.")
            return
        if exec_disposable(TransferChangeManifest(preview, self)) != QDialog.Accepted:
            self.status.setText("Confirmation cancelled · nothing saved. Prepared selections are retained.")
            return
        if (
            self._dirty
            or preview.plan.preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile or preferences changed. Refresh and prepare these matches again.")
            return
        self.jobs.submit("batch_save", StoreCommand("post_transfer_resolution_changes", (preview,)), write=True)

    def _link(self, item):
        if item is None or self.snapshot is None:
            return None
        return self._links_by_side.get(item.id)

    def _selected(self):
        if self._rendering:
            return
        item = self._current()
        self.counterpart.blockSignals(True)
        self.counterpart.clear()
        self.counterpart.addItem("Choose a counterpart when evidence is available", None)
        self._candidates = {}
        if item is not None:
            for candidate in self._candidates_by_side.get(item.id, ()):
                if not candidate.automatic and not self._manual_candidates:
                    continue
                other_id = candidate.incoming_id if item.id == candidate.outgoing_id else candidate.outgoing_id
                other = self._items.get(other_id)
                text = (
                    f"{other.account_name} · {_dates(other, compact=True)} · {_money(other.gross_minor)}"
                    if other is not None
                    else "Unposted source transaction"
                )
                if other_id.startswith("row:"):
                    text += " · unreviewed source, manual selection"
                if not candidate.posting_allowed:
                    text += " · date permission required"
                self._candidates[other_id] = candidate
                self.counterpart.addItem(text, other_id)
            self.saved_context.setText(
                f"{item.account_name} · Transfer saved · not recorded."
                if item.id in self._pending_raw_ids
                else f"{item.account_name} · saved note: {user_review_note(item.reason)}"
            )
            self.saved_context.setToolTip(item.reason)
            group = self._groups_by_side.get(item.id)
            if self.tabs.currentIndex() == 2 and group is not None:
                self.saved_context.setText(self.saved_context.text() + " " + group.explanation)
            if item.kind == "origination":
                destination = self._account_names.get(item.expected_destination_account_id, "Not established")
                self.saved_context.setText(
                    f"Loan financing · {_money(item.gross_minor)} · Expected destination: {destination}. "
                    "Receipt remains unresolved. Full acquisition cost is unknown. Saved note: "
                    + user_review_note(item.reason)
                )
            link = self._link(item)
            if link is not None:
                other = self._items.get(link.incoming_id if item.id == link.outgoing_id else link.outgoing_id)
                if other is not None:
                    self.saved_context.setText(
                        f"Matched: {item.account_name} ({_dates(item)}) ↔ {other.account_name} ({_dates(other)}) "
                        f"· {_money(item.gross_minor)}. Saved match note: {user_review_note(link.reason)}"
                    )
                    self.saved_context.setToolTip(link.reason)
                    decision = self._decisions.get(link.link_id)
                    self.saved_context.setText(
                        self.saved_context.text()
                        + (
                            f" · Origin: {decision.origin.title()} · {'Protected' if decision.protected else 'Unpinned'}"
                            if decision
                            else " · Origin: Historical · Protected"
                        )
                    )
        else:
            self.saved_context.clear()
        self.counterpart.blockSignals(False)
        self.correction_reason.clear()
        link = self._link(item)
        self._draft_identity = (item.id, item.version, link.version if link is not None else None) if item else None
        self._update_actions()

    def _show_manual_candidates(self):
        if self._limit_reason():
            return
        self._manual_candidates = not self._manual_candidates
        self.manual_candidates_button.setText(
            "Hide unreviewed alternatives" if self._manual_candidates else "Choose an unreviewed counterpart manually…"
        )
        self._selected()

    def _update_actions(self, *_args):
        if not hasattr(self, "match_button"):
            return
        item = self._current()
        candidate = getattr(self, "_candidates", {}).get(self.counterpart.currentData())
        usable = item is not None and not self.jobs.pending and not self._dirty
        matching = usable and not self._limit_reason()
        self.source_button.setEnabled(usable)
        self.counterpart_source.setEnabled(bool(usable and self._other_item() is not None))
        group = self._groups_by_side.get(item.id) if item else None
        self.inspect_group_button.setVisible(self.tabs.currentIndex() == 2)
        self.inspect_group_button.setEnabled(
            bool(usable and group and group.candidate_keys and not self._limit_reason())
        )
        # Connected choices are reviewed as one complete group. Individual-side
        # controls remain implementation adapters for older handoff callers.
        for control in (self.counterpart, self.manual_candidates_button, self.match_button):
            control.hide()
        self.form.labelForField(self.counterpart).hide()
        self.match_button.setEnabled(
            bool(
                matching
                and item.status == "unmatched"
                and candidate
                and candidate.posting_allowed
                and self.reason.text().strip()
            )
        )
        self.counterpart.setEnabled(bool(matching and item.status == "unmatched"))
        self.manual_candidates_button.setEnabled(bool(matching and item.status == "unmatched"))
        self.withdraw_button.setEnabled(bool(usable and self._link(item) and self.correction_reason.text().strip()))
        decision = self._decisions.get(self._link(item).link_id) if self._link(item) else None
        if decision and decision.protected:
            self.withdraw_button.setEnabled(False)
            self.withdraw_button.setToolTip(
                "Unpin to change this match. Confirm the unpin before preparing withdrawal."
            )
        else:
            self.withdraw_button.setToolTip("")
        self.pin_button.setEnabled(bool(usable and decision and not decision.protected))
        self.unpin_button.setEnabled(bool(usable and decision and decision.protected))
        self.history_button.setEnabled(bool(usable and self._link(item)))
        for button in (self.pin_button, self.unpin_button, self.history_button):
            button.setVisible(self.tabs.currentIndex() == 3)
        self.withdraw_posting_button.setEnabled(
            bool(
                usable
                and item.status == "unmatched"
                and item.kind not in {"loan", "origination"}
                and self.correction_reason.text().strip()
            )
        )
        correcting = self.corrections.isChecked()
        self.correction_reason.setVisible(correcting)
        self.form.labelForField(self.correction_reason).setVisible(correcting)
        self.withdraw_button.setVisible(correcting)
        self.withdraw_posting_button.setVisible(
            correcting and item is not None and item.kind not in {"loan", "origination"}
        )
        if self.jobs.pending:
            self.status.setText("Saving confirmed changes…" if self.jobs.writing else "Loading transfer relationships…")
        elif self._limit_reason():
            self.status.setText(
                "Preparation incomplete · counterparts have not been classified. Inspect a source below, retry Refresh "
                "matches, or use Other transfer workflows to prepare a narrower date window. Saved postings and "
                "relationships are retained."
            )
        elif item is None:
            self.status.setText(
                "Proposals require explicit inclusion. Review all ready pairs or inspect either source."
                if self.tabs.currentIndex() == 0
                and self.plan
                and getattr(self.plan, "ready_proposed_pairs", self.plan.ready_pairs)
                else "Inspect a group to compare current matches and alternatives."
                if self.tabs.currentIndex() == 1 and getattr(self, "_visible_groups", ())
                else "No transfers in this view. Review statement payments and mark transfers there first."
            )
        elif self.tabs.currentIndex() == 2 and group is not None:
            state = (
                "Transfer saved · not recorded. "
                if item.id in self._pending_raw_ids
                else "Recorded · awaiting counterpart. "
            )
            self.status.setText(
                state
                + group.explanation
                + (
                    " Review connected group to compare the available alternatives."
                    if group.candidate_keys
                    else " Import and review the other statement when available."
                )
            )
        elif item.status == "unmatched" and self.counterpart.count() == 1:
            self.status.setText(
                "Posted · counterpart unresolved. Import the other statement when available and review its transfer. Amounts remain visible until an explicit match is confirmed."
            )
        elif item.status == "unmatched" and candidate is None:
            self.status.setText(
                "Choose a counterpart to inspect the match. Equal amounts alone do not confirm ownership or a relationship."
            )
        elif candidate is not None and not candidate.posting_allowed:
            self.status.setText("This match needs an accounting-date decision. Review its source before matching.")
        elif candidate is not None and not self.reason.text().strip():
            self.status.setText("Enter a match note before reviewing the confirmation.")
        elif item.status == "matched":
            self.status.setText(
                "Fully allocated in loan activity. Review the source explanation before changing its allocation."
                if self._link(item) is None
                else "Protected saved match. Unpin to change this match. Confirm the unpin before preparing a replacement."
                if decision and decision.protected
                else "Confirmed match. Inspect origin and history, or prepare a pin. Recorded amounts remain unchanged."
            )
        elif item.id in self._pending_raw_ids:
            self.status.setText(
                "Transfer saved · not recorded. Import and review its counterpart when available. Nothing is posted by preparation."
            )
        else:
            self.status.setText("Review the two sides before confirming their relationship.")
        if self._refresh_error:
            self.status.setText(self._refresh_error)
        elif self._saved_notice:
            self.status.setText(self._saved_notice + " " + self.status.text())

    def _include_pair(self):
        if not self.match_button.isEnabled():
            return
        candidate = self._candidates[self.counterpart.currentData()]
        key = candidate.outgoing_id, candidate.incoming_id
        plan, preferences, profile = self.plan, self.workspace.preferences(), self.workspace.profile_path.resolve()
        if (
            self.plan is not plan
            or preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != profile
            or profile != self.jobs.profile
        ):
            self.status.setText(
                "Profile, preferences or prepared evidence changed. Refresh matches and review this choice again."
            )
            return
        self._included_pairs = {pair for pair in self._included_pairs if not set(pair) & set(key)}
        self._included_pairs.add(key)
        self._selection_identities[key] = self._proposal_identity(key)
        self._manual_pairs.add(key)
        self._render_prepared()
        self.tabs.setCurrentIndex(0)
        self.status.setText("Pair included in the prepared set · review and confirm the complete set when ready.")

    def _open_source(self):
        item = self._current()
        if item is not None:
            self.source_requested.emit(item.source_sha256, item.row_ids[0])

    def _other_item(self):
        item = self._current()
        if item is None:
            return None
        link = self._link(item)
        if link is not None:
            return self._items.get(link.incoming_id if item.id == link.outgoing_id else link.outgoing_id)
        return self._items.get(self.counterpart.currentData())

    def _open_counterpart_source(self):
        other = self._other_item()
        if other is not None:
            self.source_requested.emit(other.source_sha256, other.row_ids[0])

    def _withdraw_match(self):
        item = self._current()
        link = self._link(item)
        if link is None or not self.withdraw_button.isEnabled():
            return
        reason = self.correction_reason.text().strip()
        self._withdraw_links.add(link.link_id)
        self.batch_reason.setText(reason)
        self._update_batch_actions()
        self.status.setText(
            "Withdrawal staged. Recorded source sides remain. Review prepared changes to confirm the complete set."
        )

    def _withdraw_posting(self):
        item = self._current()
        if item is None or not self.withdraw_posting_button.isEnabled():
            return
        reason = self.correction_reason.text().strip()
        if (
            QMessageBox.question(
                self,
                "Withdraw unmatched posting",
                "Reverse this unmatched source side? Its evidence and history remain.\n\nReason: " + reason,
            )
            != QMessageBox.Yes
        ):
            return
        event_id, version, kind = item.id, item.version, item.kind
        if kind in {"loan", "origination"}:
            self.status.setText("Review the source to withdraw its whole loan posting.")
            return
        self.jobs.submit(
            "withdraw_posting",
            StoreCommand("withdraw_unresolved_transfer", (event_id,), {"expected_version": version, "reason": reason}),
            write=True,
        )

    def _update_prepared_counts(self):
        """Keep operation outcomes visible in every tab without adding a row."""
        if self.jobs.pending:
            text = (
                "Saving confirmed changes…"
                if self.jobs.writing
                else f"{self._saved_summary} Refreshing matches…".strip()
                if self._saved_summary
                else "Checking counterparts for the selected activity…"
                if self._handoff_row
                else "Preparing matches across all unresolved activity…"
            )
        elif self._refresh_error:
            text = self._refresh_error
        elif self.plan is None:
            text = "Preparing matches across all unresolved activity…"
        elif limited := self._limit_reason():
            text = "Preparation incomplete · Ready, competing and missing counts are unknown. " + limited
        else:
            counts = (
                f"{len(getattr(self.plan, 'ready_proposed_pairs', self.plan.ready_pairs))} proposed pairs · "
                f"{len(self._attention_groups())} groups need attention · "
                f"{len(set(self.plan.waiting_item_ids) | set(self.plan.blocked_item_ids))} waiting sides · "
                f"{sum(link.status == 'active' for link in self.snapshot.links)} confirmed matches"
            )
            text = f"{self._saved_summary} {counts}".strip()
        self.prepared_counts.setText(text)

    def _busy(self, _busy):
        self.preparation_bar.setVisible(self.jobs.pending)
        self._update_handoff()
        self._update_actions()
        self._update_batch_actions()
        self._ready_selected()
        self._group_selected()

    def _failed(self, _key, error):
        self.match_button.setEnabled(False)
        self.withdraw_button.setEnabled(False)
        self.withdraw_posting_button.setEnabled(False)
        self._dirty = True
        self._update_batch_actions()
        if isinstance(error, ProfileCommitUncertain):
            self._saved_summary = ""
            self._refresh_error = (
                "The saved outcome is unconfirmed. Reload saved history before confirming this transfer set again."
            )
            self.status.setText(self._refresh_error)
            self._update_prepared_counts()
            return
        if str(error) == "loan_setup_withdraw_borrowing_before_match":
            self._refresh_error = (
                "Change this borrowing match in Loan setup. Unpinning does not release this borrowing relationship. "
                "Prepared choices are retained; no changes were saved."
            )
            self.status.setText(self._refresh_error)
            self._update_prepared_counts()
            return
        self._refresh_error = (
            (self._saved_notice + " Updated relationships are unavailable; reload. ")
            if self._saved_notice
            else "Choices retained; reload and review current relationships again. "
        ) + str(error)
        self.status.setText(self._refresh_error)
        self._update_prepared_counts()
