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
    QPushButton,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.v2_original_navigation import OriginalRowRequest
from parsetrail.core.v2_profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_form_state import (
    install_form_styles,
    install_review_tabs,
    install_table_selection,
    set_field_state,
)
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_original_navigation import install_original_navigation
from parsetrail.gui.v2_profile_jobs import ProfileJobs
from parsetrail.gui.v2_review_notes import user_review_note


def _qualified_date(value, provenance):
    return f"{value} ({provenance})" if provenance != "observed" else value


def _dates(item, *, compact=False):
    dates = item.source_dates or ((item.posting_date, item.date_provenance),)
    if compact and len(dates) > 1:
        provenance = dates[0][1] if len({part[1] for part in dates}) == 1 else "mixed date provenance"
        return _qualified_date(f"{dates[0][0]} – {dates[-1][0]}", provenance)
    return "; ".join(_qualified_date(value, provenance) for value, provenance in dates)


class V2TransferWorkspace(QWidget):
    changed = Signal()
    source_requested = Signal(str, str)
    manual_requested = Signal()

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.snapshot = None
        self.plan = None
        self._included_pairs = set()
        self._manual_pairs = set()
        self._complete_ready_keys = set()
        self._items = {}
        self._conflict_side_ids = frozenset()
        self._candidates_by_side = {}
        self._links_by_side = {}
        self._focus_row = ""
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
        context = QLabel("All profile accounts · Resolve counterparts without reviewing the same money twice.")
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
        self.tabs = QTabBar()
        self.tabs.setAccessibleName("Transfer review views")
        install_review_tabs(self.tabs)
        for label in ("Ready matches", "Conflicts", "Missing or blocked", "History"):
            self.tabs.addTab(label)
        self.tabs.currentChanged.connect(self._tab_changed)
        outer.addWidget(self.tabs)
        self.ready_panel = QWidget()
        ready_layout = QVBoxLayout(self.ready_panel)
        ready_layout.setContentsMargins(0, 0, 0, 0)
        ready_layout.addWidget(
            QLabel(
                "Compatible ready pairs are included. Inspect or exclude any pair before confirming the complete set."
            )
        )
        self.ready_table = QTableWidget(0, 5)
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
        ready_layout.addWidget(self.ready_table, 1)
        evidence_actions = QHBoxLayout()
        self.ready_source_button = QPushButton("From evidence")
        self.ready_source_button.clicked.connect(lambda: self._ready_source(False))
        evidence_actions.addWidget(self.ready_source_button)
        self.ready_counterpart_button = QPushButton("To evidence")
        self.ready_counterpart_button.clicked.connect(lambda: self._ready_source(True))
        evidence_actions.addWidget(self.ready_counterpart_button)
        evidence_actions.addStretch()
        ready_layout.addLayout(evidence_actions)
        outer.addWidget(self.ready_panel, 1)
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
        self.batch_summary = QLabel("No matches prepared")
        self.batch_summary.setWordWrap(True)
        batch_actions = QHBoxLayout()
        batch_actions.addWidget(self.batch_summary, 1)
        self.batch_button = QPushButton("Review prepared matches…")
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
        outer.addLayout(note_row)
        self._tab_changed()
        self.filter.hide()
        self.refresh()

    def refresh(self, *, force=True):
        if not force and not self._dirty:
            return
        self._dirty = True
        if not self._active:
            return
        if self.jobs.writing:
            return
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

    def focus_row(self, row_id):
        self._focus_row = row_id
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
            if target is not None:
                if target.status == "matched":
                    self.tabs.setCurrentIndex(3)
                elif self.plan is not None and target.id in self.plan.missing_item_ids:
                    self.tabs.setCurrentIndex(2)
                else:
                    self.tabs.setCurrentIndex(1)
            if target is not None and current_filter not in {"all", target.status}:
                self.filter.setCurrentIndex(max(0, self.filter.findData(target.status)))
            self._render()
            # Navigation may already have started a fresh snapshot. Rendering
            # the retained state must not consume that read's return target.
            if self.jobs.pending:
                self._focus_row = row_id

    def shutdown(self):
        return self.jobs.close()

    def capture_return_context(self):
        position = self.ready_table.currentRow()
        pair = self._prepared_rows[position] if 0 <= position < len(getattr(self, "_prepared_rows", ())) else None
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
        if self._limit_reason() and tab in (0, 2):
            tab = 1
        self._return_context = None
        self._focus_row = ""
        self.tabs.setCurrentIndex(tab)
        self.filter.setCurrentIndex(max(0, self.filter.findData(selected_filter)))
        self._render()
        if pair_key is not None:
            for row, pair in enumerate(getattr(self, "_prepared_rows", ())):
                if (pair.outgoing_id, pair.incoming_id) == pair_key:
                    self.ready_table.selectRow(row)
                    break
        if item_id is not None:
            for row, item in enumerate(getattr(self, "_visible", ())):
                if item.id == item_id:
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
            excluded = self._complete_ready_keys - self._included_pairs
            included, manual = set(self._included_pairs), set(self._manual_pairs)
            self.plan, self._account_names = result
            self.snapshot = self.plan.snapshot
            self._index_snapshot()
            available = {(pair.outgoing_id, pair.incoming_id) for pair in self.snapshot.candidates}
            if not self._limit_reason():
                self._complete_ready_keys = {(pair.outgoing_id, pair.incoming_id) for pair in self.plan.ready_pairs}
                self._manual_pairs = manual & available
                self._included_pairs = (self._complete_ready_keys - excluded) | (included & self._manual_pairs)
            self._dirty = False
            self._refresh_error = ""
            self._render_prepared()
            if self._focus_row:
                self.focus_row(self._focus_row)
            else:
                self._render()
            if not self._limit_reason() and included - available:
                self.status.setText(
                    f"{len(included - available)} previously selected matches are no longer available. Review the current prepared set."
                )
            self._apply_return_context()
        elif key == "batch_preview":
            self._confirm_batch(result)
        else:
            self._saved_summary = (
                f"Saved {len(result.links)} match{'es' if len(result.links) != 1 else ''}."
                if key == "batch_save"
                else "Match withdrawn."
                if key == "withdraw_match"
                else "Posting withdrawn."
                if key == "withdraw_posting"
                else "Saved 1 match."
            )
            self._saved_notice = "Saved. Existing source amounts and dates are retained."
            self._dirty = True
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
        for link in self.snapshot.links:
            if getattr(link, "status", "active") == "active":
                for identifier in (link.outgoing_id, link.incoming_id):
                    self._links_by_side.setdefault(identifier, link)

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
        selected_status = self.filter.currentData()
        self._visible = tuple(
            item
            for item in self.snapshot.items
            if (
                (not item.id.startswith("row:") and (selected_status == "all" or item.status == selected_status))
                or (self._limit_reason() and item.id in self._pending_raw_ids and self.tabs.currentIndex() == 1)
            )
            and self._in_tab(item)
        )
        self.table.setRowCount(len(self._visible))
        for index, item in enumerate(self._visible):
            state = {
                "unmatched": "Posted · counterpart unresolved",
                "matched": "Posted · matched",
                "withdrawn": "Withdrawn",
                "unposted": "Transfer saved · not posted",
            }.get(item.status, item.status)
            for column, text in enumerate(
                (item.account_name, _dates(item, compact=True), _money(item.gross_minor), item.direction.title(), state)
            ):
                cell = QTableWidgetItem(str(text))
                cell.setToolTip(str(text))
                if column == 1:
                    cell.setToolTip(_dates(item))
                if column == 2:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(index, column, cell)
        self.table.blockSignals(False)
        unmatched = sum(item.status == "unmatched" and not item.id.startswith("row:") for item in self.snapshot.items)
        self.counts.setText(
            f"{len(self._visible)} sides shown · {unmatched} posted sides awaiting resolution across the profile"
        )
        target = next(
            (
                i
                for i, item in enumerate(self._visible)
                if self._focus_row in item.row_ids or (not self._focus_row and item.id == previous_id)
            ),
            0,
        )
        if self._visible:
            self.table.selectRow(target)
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
        return self._side_original_requests(self._visible[index.row()])

    def _prepared_original_requests(self, index):
        pair = self._prepared_rows[index.row()]
        return tuple(
            request
            for item_id in (pair.outgoing_id, pair.incoming_id)
            for request in self._side_original_requests(self._items[item_id])
        )

    def _current(self):
        index = self.table.currentRow()
        visible = getattr(self, "_visible", ())
        return visible[index] if 0 <= index < len(visible) else None

    def _in_tab(self, item):
        if self.plan is None or self.tabs.currentIndex() == 0:
            return True
        mode = self.tabs.currentIndex()
        if mode == 3:
            return item.status == "matched"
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
        self.detail_panel.setVisible(not ready)
        if hasattr(self, "filter"):
            self.filter.setCurrentIndex(1 if self.tabs.currentIndex() == 3 else 0)
        if self.snapshot is not None:
            self._render()

    def _render_prepared(self):
        if self.plan is None:
            return
        position = self.ready_table.currentRow()
        previous = getattr(self, "_prepared_rows", ())
        selected_key = (
            (previous[position].outgoing_id, previous[position].incoming_id) if 0 <= position < len(previous) else None
        )
        scroll = self.ready_table.verticalScrollBar().value()
        limited = self._limit_reason()
        self.tabs.setTabText(0, "Ready · unavailable" if limited else "Ready matches")
        self.tabs.setTabText(1, "Unresolved sides" if limited else "Conflicts")
        self.tabs.setTabText(2, "Missing · unavailable" if limited else "Missing or blocked")
        self.tabs.setTabEnabled(0, not limited)
        self.tabs.setTabEnabled(2, not limited)
        self._update_prepared_counts()
        if limited and self.tabs.currentIndex() in (0, 2):
            self.tabs.setCurrentIndex(1)
        ready_keys = {(pair.outgoing_id, pair.incoming_id) for pair in self.plan.ready_pairs}
        shown_keys = ready_keys | self._manual_pairs
        self._prepared_rows = tuple(
            pair for pair in self.snapshot.candidates if (pair.outgoing_id, pair.incoming_id) in shown_keys
        )
        self.ready_table.blockSignals(True)
        self.ready_table.clearSelection()
        self.ready_table.setCurrentCell(-1, -1)
        self.ready_table.setRowCount(len(self._prepared_rows))
        for row, pair in enumerate(self._prepared_rows):
            outgoing, incoming = self._items[pair.outgoing_id], self._items[pair.incoming_id]
            key = pair.outgoing_id, pair.incoming_id
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if key in self._included_pairs else Qt.Unchecked)
            self.ready_table.setItem(row, 0, check)
            for column, text in enumerate(
                (
                    f"{outgoing.account_name}\n{_dates(outgoing, compact=True)}",
                    f"{incoming.account_name}\n{_dates(incoming, compact=True)}",
                    _money(outgoing.gross_minor),
                    "Link existing sides"
                    if not any(side.id.startswith("row:") for side in (outgoing, incoming))
                    else "Post missing side + link",
                ),
                1,
            ):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.ready_table.setItem(row, column, cell)
        self.ready_table.resizeRowsToContents()
        self.ready_table.blockSignals(False)
        if selected_key is not None:
            for row, pair in enumerate(self._prepared_rows):
                if (pair.outgoing_id, pair.incoming_id) == selected_key:
                    self.ready_table.selectRow(row)
                    break
        self.ready_table.verticalScrollBar().setValue(scroll)
        self._update_batch_actions()
        self._ready_selected()

    def _pair_checked(self, cell):
        if cell.column() != 0 or cell.row() >= len(self._prepared_rows):
            return
        pair = self._prepared_rows[cell.row()]
        key = pair.outgoing_id, pair.incoming_id
        if cell.checkState() == Qt.Checked:
            conflicting = any(set(key) & set(other) for other in self._included_pairs if other != key)
            if conflicting:
                self.status.setText(
                    "A source side is already included in another prepared pair. Exclude that pair first."
                )
                cell.setCheckState(Qt.Unchecked)
                return
            self._included_pairs.add(key)
        else:
            self._included_pairs.discard(key)
        self._update_batch_actions()

    def _ready_selected(self):
        selected = self.ready_table.currentRow() >= 0 and not self.jobs.pending
        self.ready_source_button.setEnabled(selected)
        self.ready_counterpart_button.setEnabled(selected)

    def _ready_source(self, incoming):
        position = self.ready_table.currentRow()
        if 0 <= position < len(self._prepared_rows):
            pair = self._prepared_rows[position]
            item = self._items[pair.incoming_id if incoming else pair.outgoing_id]
            self.source_requested.emit(item.source_sha256, item.row_ids[0])

    def _update_batch_actions(self, *_args):
        if not hasattr(self, "batch_button"):
            return
        self._update_prepared_counts()
        count = len(self._included_pairs)
        self.batch_summary.setText(
            f"Preparation incomplete · {count} included pairs retained; matching unavailable"
            if self._limit_reason()
            else f"{count} pairs prepared · no matches saved until confirmation"
            if count <= 2000
            else f"{count} pairs included · At most 2,000 pairs can be confirmed together. Exclude pairs explicitly before reviewing this set."
        )
        note = self.batch_reason.text().strip() if hasattr(self, "batch_reason") else "Initial Review"
        self.batch_button.setEnabled(
            bool(
                self.plan is not None
                and not self._limit_reason()
                and not self._dirty
                and 0 < count <= 2000
                and note
                and not self.jobs.pending
            )
        )
        set_field_state(self.batch_button, "ready" if self.batch_button.isEnabled() else "neutral")
        self.prepare_button.setEnabled(not self.jobs.pending)
        self.cancel_button.setEnabled(self.jobs.pending and not self.jobs.writing)

    def _cancel_preparation(self):
        if self.jobs.cancel_reads():
            self.plan = None
            self._included_pairs.clear()
            self.status.setText("Preparation cancelled · no matches saved. Refresh matches to try again.")
            self._update_batch_actions()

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
            StoreCommand("preview_transfer_resolutions", (plan, pairs), {"reason": reason, "manual_pairs": manual}),
        )

    def _confirm_batch(self, preview):
        if (
            preview.plan.preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile or preferences changed. Refresh and prepare these matches again.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm prepared transfer matches")
        dialog.resize(800, 540)
        layout = QVBoxLayout(dialog)
        heading = QLabel(
            f"{len(preview.pairs)} matches · {preview.link_only_count} link existing sides · {preview.new_entry_count} new source-side entries"
        )
        heading.setWordWrap(True)
        layout.addWidget(heading)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        items = {item.id: item for item in preview.plan.snapshot.items}
        lines = [f"Match note: {preview.reason}", ""]
        for pair in preview.pairs:
            outgoing, incoming = items[pair.outgoing_id], items[pair.incoming_id]
            lines.append(f"{_money(outgoing.gross_minor)} · {outgoing.account_name} → {incoming.account_name}")
            for item in (outgoing, incoming):
                state = (
                    "Post this missing source side against clearing"
                    if item.id.startswith("row:")
                    else "Already posted · keep existing financial entries"
                )
                lines.append(f"  {item.account_name} · {_dates(item)} · {item.direction}\n  {state}")
        lines.extend(
            (
                "",
                "Preserve existing principal, interest, dates and source evidence. Transfers/card repayments create no second expense.",
                "Canceling this confirmation saves nothing. The entire compatible set is saved together.",
            )
        )
        text.setPlainText("\n".join(lines))
        layout.addWidget(text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        confirm = buttons.addButton("Confirm matches", QDialogButtonBox.AcceptRole)
        confirm.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_disposable(dialog) != QDialog.Accepted:
            self.status.setText("Confirmation cancelled · no matches saved. Prepared selections are retained.")
            return
        if (
            preview.plan.preferences != self.workspace.preferences()
            or self.workspace.profile_path.resolve() != self.jobs.profile
        ):
            self.status.setText("Profile or preferences changed. Refresh and prepare these matches again.")
            return
        self.jobs.submit(
            "batch_save",
            StoreCommand("post_transfer_resolutions", (preview,)),
            write=True,
        )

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
                f"{item.account_name} · Transfer designation saved; source side is not posted."
                if item.id in self._pending_raw_ids
                else f"{item.account_name} · saved note: {user_review_note(item.reason)}"
            )
            self.saved_context.setToolTip(item.reason)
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
            self.status.setText("No transfers in this view. Review statement payments and mark transfers there first.")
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
                "Matched. Withdrawing a match removes its relationship; the posted sides remain until explicitly withdrawn."
            )
        else:
            self.status.setText("Review the two sides before confirming their relationship.")
        if self._refresh_error:
            self.status.setText(self._refresh_error)
        elif self._saved_notice:
            self.status.setText(self._saved_notice + " " + self.status.text())

    def _match(self):
        if not self.match_button.isEnabled():
            return
        item = self._current()
        candidate = self._candidates[self.counterpart.currentData()]
        basis, preferences, reason = (
            self.snapshot.basis_sha256,
            self.workspace.preferences(),
            self.reason.text().strip(),
        )
        sides = (self._items[candidate.outgoing_id], self._items[candidate.incoming_id])
        lines = [f"Match {_money(item.gross_minor)} between these two source sides?", ""]
        for side in sides:
            state = "Unreviewed source · not posted" if side.id.startswith("row:") else "Already posted"
            lines.append(
                f"{side.account_name} · {_dates(side)} · {_money(side.gross_minor)} · {side.direction} · {state}"
            )
        unposted = tuple(side for side in sides if side.id.startswith("row:"))
        lines.append("")
        if not unposted:
            lines.append(
                "No new financial entries. Link the two existing posted sides; retain their original dates and amounts."
            )
        else:
            for side in unposted:
                lines.append(
                    f"Post {_money(side.gross_minor)} {side.direction} in {side.account_name} on {_dates(side)}, with the opposite clearing movement."
                )
            lines.append(
                "Keep existing lender principal, interest and other posted account effects unchanged, then link the two sides."
            )
        lines.extend(("", f"Match note: {reason}"))
        text = "\n".join(lines)
        if not candidate.automatic:
            text += "\n\nManual selection: confirm this unreviewed source is the other side of your owned transfer. Amount equality alone does not establish that relationship."
        if QMessageBox.question(self, "Confirm transfer match", text) != QMessageBox.Yes:
            return
        if preferences != self.workspace.preferences():
            self.status.setText("Preferences changed during confirmation. Reload before matching.")
            self.refresh()
            return
        outgoing, incoming = candidate.outgoing_id, candidate.incoming_id
        self.jobs.submit(
            "match",
            StoreCommand(
                "resolve_transfer",
                (outgoing, incoming),
                {
                    "preferences": preferences,
                    "expected_basis_sha256": basis,
                    "reason": reason,
                },
            ),
            write=True,
        )

    def _include_pair(self):
        if not self.match_button.isEnabled():
            return
        candidate = self._candidates[self.counterpart.currentData()]
        key = candidate.outgoing_id, candidate.incoming_id
        plan, preferences, profile = self.plan, self.workspace.preferences(), self.workspace.profile_path.resolve()
        if (
            not candidate.automatic
            and QMessageBox.question(
                self,
                "Include a manually selected counterpart?",
                "Confirm that the selected unreviewed source belongs to the other side of your owned transfer. "
                "Equal amounts alone do not establish this relationship. This adds it to the prepared set; nothing is saved yet.",
            )
            != QMessageBox.Yes
        ):
            return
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
        if (
            QMessageBox.question(
                self,
                "Withdraw transfer match",
                "Remove this saved relationship? Both posted source sides remain.\n\nReason: " + reason,
            )
            != QMessageBox.Yes
        ):
            return
        link_id, version = link.link_id, link.version
        self.jobs.submit(
            "withdraw_match",
            StoreCommand("withdraw_transfer_resolution", (link_id,), {"expected_version": version, "reason": reason}),
            write=True,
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
                f"{len(self.plan.ready_pairs)} ready pairs · {len(self.plan.conflicts)} competing alternatives · "
                f"{len(self.plan.missing_item_ids)} sides missing a permitted counterpart"
            )
            text = f"{self._saved_summary} {counts}".strip()
        self.prepared_counts.setText(text)

    def _busy(self, _busy):
        self._update_actions()
        self._update_batch_actions()
        self._ready_selected()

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
        self._refresh_error = (
            (self._saved_notice + " Updated relationships are unavailable; reload. ")
            if self._saved_notice
            else "Choices retained; reload and review current relationships again. "
        ) + str(error)
        self.status.setText(self._refresh_error)
        self._update_prepared_counts()
