"""Explicit review of possible repeated activity across saved V2 sources."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.v2_original_navigation import OriginalRowRequest
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.v2_profile_store import ProfileFormatError
from parsetrail.core.v2_source_overlap import nearby_source_reason
from parsetrail.gui.v2_cash_activity_review import _interpretation_effects, _money
from parsetrail.gui.v2_evidence_preview import _location, preview_saved_source
from parsetrail.gui.v2_form_state import (
    READY_FILL,
    REQUIRED_FILL,
    install_form_styles,
    install_table_selection,
    set_field_state,
)
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_original_navigation import install_original_navigation
from parsetrail.gui.v2_profile_jobs import ProfileJobs

if TYPE_CHECKING:
    from parsetrail.core.v2_profile_store import SourceOverlapCandidate, SourceOverlapRow


STATE_LABELS = {
    "pending": "Pending review",
    "distinct": "Reviewed: distinct movements",
    "repeat": "Reviewed: same movement",
    "supporting": "Supporting evidence involved",
    "stale": "Review needs updating",
    "posted_conflict": "Both rows have journal history",
}


class _MoneyItem(QTableWidgetItem):
    def __init__(self, minor: int):
        super().__init__(_money(minor))
        self.minor = minor
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _MoneyItem):
            return self.minor < other.minor
        return super().__lt__(other)


def _row_details(row: SourceOverlapRow) -> str:
    return "\n".join(
        (
            f"Account: {row.account_name}",
            f"Source: {row.source_sha256}",
            f"Row: {row.row_id}",
            f"Source date: {row.source_date} ({row.date_role.replace('_', ' ')}, {row.date_provenance})",
            f"Signed source amount: {_money(row.amount_minor)}",
            f"Description: {row.description or 'Not printed'}",
            "Source locations:",
            *(f"  {_source_location(location)}" for location in row.locations),
            f"Active source allocation: {_money(row.active_allocated_minor)}",
            f"Journal history: {'Yes' if row.has_journal_history else 'None'}",
            f"Validated prior repeat repair with no active allocation: {'Yes' if row.repeat_support_history_validated else 'No'}",
        )
    )


def _source_location(value: str) -> str:
    try:
        location = SimpleNamespace(**json.loads(value))
        text = _location(location)
        if location.kind == "pdf_line" and location.end_line is not None:
            text += f" through line {location.end_line}"
        return text
    except (ValueError, TypeError, AttributeError):
        return value


def _repair_details(store, pair):
    """Build existing individual repair presentation on a worker-owned store."""
    try:
        account = next(account for account in store.financial_accounts() if account.id == pair.left.account_id)
        kind = "cash" if account.kind == "asset" else "card"
        previews = []
        for source_row in (pair.left, pair.right):
            snapshot = store.source_interpretation_snapshot(
                source_row.source_sha256, kind=kind, preferences=V2Preferences() if kind == "card" else None
            )
            if snapshot.basis_sha256 != pair.basis_sha256:
                return None
            row = next(row for row in snapshot.rows if row.row_id == source_row.row_id)
            entry = next(entry for entry in snapshot.entries if entry.key == row.entry_key)
            effects = _interpretation_effects(entry, row, snapshot.categories, financial_kind=account.kind)
            if effects is None:
                return None
            previews.append((row, entry, snapshot.categories, effects))
        return tuple(previews)
    except (ProfileFormatError, sqlite3.Error, OSError, StopIteration):
        return None


class V2SourceOverlapReview(QDialog):
    """Save evidence relationships without merging imports or changing journals."""

    changed = Signal()

    HEADERS = (
        "Account",
        "A source date",
        "Signed amount",
        "Review state",
        "B source date",
        "Source A description",
        "Source B description",
    )

    def __init__(
        self,
        profile: Path,
        parent=None,
        *,
        focus_row_id: str | None = None,
        focus_requires_review=False,
        initial_search="",
        preferences_path=None,
    ):
        super().__init__(parent)
        install_form_styles(self)
        self.profile = profile
        self.focus_row_id = focus_row_id
        self.focus_requires_review = focus_requires_review
        self.candidates: tuple[SourceOverlapCandidate, ...] = ()
        self.repair_preview = None
        self._repair_refused = None
        self.inventory = None
        self.saved_changes = False
        self._close_after_job = False
        self._loading = False
        self._saved_notice = ""
        self.jobs = ProfileJobs(self, profile, preferences_path=preferences_path)
        self.jobs.completed.connect(self._job_completed)
        self.jobs.failed.connect(self._job_failed)
        self.jobs.busy_changed.connect(self._job_busy)
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.timeout.connect(self._apply_selection)
        self.setWindowTitle("Review possible repeated transactions")
        self.resize(1180, 760)
        layout = QVBoxLayout(self)
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile:"))
        self.profile_path = QLineEdit(str(profile))
        self.profile_path.setReadOnly(True)
        self.profile_path.setCursorPosition(0)
        profile_row.addWidget(self.profile_path)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        profile_row.addWidget(self.refresh_button)
        layout.addLayout(profile_row)
        self.note = QLabel(
            "Compare occurrences with the same bound account, exact signed amount and same source calendar day. "
            "Matching values do not prove a repeat. Pending comparisons block posting. Choose distinct movements or "
            "retain one occurrence. Saved decisions remain inspectable and correctable. An empty list does not "
            "establish complete or unique history; unknown facts stay unknown."
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        filters = QHBoxLayout()
        self.search = QLineEdit(initial_search)
        self.search.setPlaceholderText("Search descriptions, accounts or dates")
        self.search.setAccessibleName("Search possible repeats")
        self.search.textChanged.connect(self._filter_changed)
        filters.addWidget(self.search, 1)
        self.state_filter = QComboBox()
        for label, key in (("Pending", "pending"), ("Reviewed", "reviewed"), ("All", "all")):
            self.state_filter.addItem(label, key)
        self.state_filter.currentIndexChanged.connect(self._filter_changed)
        filters.addWidget(self.state_filter)
        self.select_all = QPushButton("Select all shown")
        self.select_all.clicked.connect(self._select_all)
        filters.addWidget(self.select_all)
        self.selected_count = QLabel("0 selected")
        filters.addWidget(self.selected_count)
        layout.addLayout(filters)
        self.table = QTableWidget(0, len(self.HEADERS))
        install_original_navigation(
            self.table, self, self._original_requests, profile=profile, preferences_path=preferences_path
        )
        install_table_selection(self.table)
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setTabKeyNavigation(False)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        for column, width in enumerate((140, 105, 105, 200, 105)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(column, width)
        for column in (5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._queue_selection)
        layout.addWidget(self.table, 2)
        self.details_state = QLabel()
        self.details_state.setWordWrap(True)
        self.details_state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details_state)
        group_row = QHBoxLayout()
        group_row.addWidget(QLabel("Saved group relationships:"))
        self.saved_pair = QComboBox()
        self.saved_pair.setMinimumContentsLength(24)
        self.saved_pair.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        group_row.addWidget(self.saved_pair, 1)
        self.open_saved_pair = QPushButton("Open saved retained pair")
        self.open_saved_pair.clicked.connect(self._open_saved_pair)
        group_row.addWidget(self.open_saved_pair)
        layout.addLayout(group_row)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.left_details = QPlainTextEdit()
        self.right_details = QPlainTextEdit()
        self.left_summary = QLabel()
        self.right_summary = QLabel()
        self.preview_left = QPushButton("Open source A evidence")
        self.preview_right = QPushButton("Open source B evidence")
        self.preview_left.clicked.connect(lambda: self._preview("left"))
        self.preview_right.clicked.connect(lambda: self._preview("right"))
        for title, summary, details, preview in (
            ("Source A", self.left_summary, self.left_details, self.preview_left),
            ("Source B", self.right_summary, self.right_details, self.preview_right),
        ):
            panel = QWidget()
            side_layout = QVBoxLayout(panel)
            side_layout.setContentsMargins(0, 0, 0, 0)
            side_layout.addWidget(QLabel(title))
            summary.setWordWrap(True)
            summary.setTextFormat(Qt.PlainText)
            side_layout.addWidget(summary)
            details.setReadOnly(True)
            details.setTabChangesFocus(True)
            side_layout.addWidget(details)
            details.hide()
            side_layout.addWidget(preview)
            splitter.addWidget(panel)
        layout.addWidget(splitter)
        self.detail_toggle = QPushButton("Source locations and saved group details")
        self.detail_toggle.setCheckable(True)
        self.detail_toggle.toggled.connect(self.left_details.setVisible)
        self.detail_toggle.toggled.connect(self.right_details.setVisible)
        layout.addWidget(self.detail_toggle)
        form = QFormLayout()
        self.decision = QComboBox()
        self.decision.addItem("Choose a review decision", None)
        self.decision.addItem("Distinct movements — both may be reviewed for posting", "distinct")
        self.decision.addItem("Same movement — retain A; B is supporting evidence", "retain_left")
        self.decision.addItem("Same movement — retain B; A is supporting evidence", "retain_right")
        self.decision.addItem("Return this pair to pending review", "pending")
        self.decision.currentIndexChanged.connect(self._update_action)
        form.addRow("Decision", self.decision)
        self.reason_choices = QComboBox()
        self.reason_choices.setEditable(True)
        self.reason_choices.setInsertPolicy(QComboBox.NoInsert)
        self.reason_choices.addItems(
            (
                "",
                "Separate purchases",
                "Different transactions",
                "Same movement in multiple sources",
                "Needs more evidence",
            )
        )
        self.reason_choices.setAccessibleName("Common reason for selected repeat decisions")
        self.reason = self.reason_choices.lineEdit()
        self.reason.setMaxLength(410)
        self.reason.setPlaceholderText("Required: evidence and reason for this decision")
        self.reason.textChanged.connect(self._update_action)
        form.addRow("Reason", self.reason_choices)
        layout.addLayout(form)
        self.review_note = QLabel(
            "Saving a review fixes these account assignments; returning to pending preserves that history. "
            "Check the bound accounts before saving."
        )
        self.review_note.setWordWrap(True)
        layout.addWidget(self.review_note)
        self.save_button = QPushButton("Review decisions…")
        self.save_button.clicked.connect(self._save)
        self.repair_button = QPushButton("Repair posted repeat — retain selected occurrence")
        self.repair_button.clicked.connect(self._repair)
        review_actions = QHBoxLayout()
        review_actions.addWidget(self.save_button, 1)
        review_actions.addWidget(self.repair_button)
        layout.addLayout(review_actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def _current(self) -> SourceOverlapCandidate | None:
        selected = self.table.selectionModel().selectedRows()
        selected_rows = {index.row() for index in selected}
        row = self.table.currentRow()
        if row not in selected_rows and selected:
            row = selected[0].row()
        item = self.table.item(row, 0) if selected else None
        index = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return self.candidates[index] if isinstance(index, int) and 0 <= index < len(self.candidates) else None

    def refresh(self, *_args, selected_pair=None) -> None:
        if self.jobs.writing:
            return
        pair = self._current()
        selected_ids = selected_pair or ((pair.left.row_id, pair.right.row_id) if pair is not None else None)
        self._loading = True

        read = CompoundCommand("overlap_inventory", (selected_ids,))

        self.jobs.submit("inventory", read)

    def _loaded_inventory(self, result):
        inventory, direct, selected_ids = result
        self.inventory = inventory
        self._loading = False
        self.candidates = inventory.candidates + ((direct,) if direct is not None else ())
        summary = f"{inventory.total_pairs} candidate pair(s) in profile inventory."
        if inventory.truncated:
            summary += (
                " Display limit reached. Additional pairs are still checked before posting; this list is incomplete."
            )
        if direct is not None:
            summary += " The selected saved pair is also opened directly outside the inventory list."
        if selected_ids is None and self.focus_row_id is not None:
            related = tuple(
                pair
                for pair in self.candidates
                if self.focus_row_id
                in {
                    pair.left.row_id,
                    pair.right.row_id,
                    *pair.left_group_row_ids,
                    *pair.right_group_row_ids,
                }
            )
            focused = next(
                (pair for pair in related if pair.state in {"pending", "stale", "posted_conflict", "supporting"}), None
            )
            if focused is None and not self.focus_requires_review:
                focused = next(iter(related), None)
            if focused is not None:
                selected_ids = (focused.left.row_id, focused.right.row_id)
                summary += " Opened a comparison for the transaction selected in Review or its saved repeat group."
            else:
                summary += (
                    " A required comparison for the selected transaction is not shown. This does not clear its posting block. "
                    "Review pending pairs and Refresh to reach further comparisons; saved repeat groups may span documents."
                )
        self.summary.setText(summary)
        if (
            self.focus_row_id is not None
            and selected_ids is not None
            and any(
                (candidate.left.row_id, candidate.right.row_id) == selected_ids
                and candidate.state not in {"pending", "stale", "posted_conflict"}
                for candidate in self.candidates
            )
        ):
            self.state_filter.blockSignals(True)
            self.state_filter.setCurrentIndex(self.state_filter.findData("all"))
            self.state_filter.blockSignals(False)
        self._populate(selected_ids)

    def selected_pairs(self):
        pairs = []
        for index in self.table.selectionModel().selectedRows():
            item = self.table.item(index.row(), 0)
            position = item.data(Qt.UserRole) if item is not None else None
            if isinstance(position, int) and 0 <= position < len(self.candidates):
                pairs.append(self.candidates[position])
        return tuple(pairs)

    def _filter_changed(self, *_args):
        self._populate()

    def _select_all(self):
        self.table.selectAll()
        self._selection_timer.stop()
        self._selected()

    def _queue_selection(self):
        self._selection_timer.start(0)

    def _apply_selection(self):
        if QApplication.mouseButtons() != Qt.NoButton:
            self._selection_timer.start(16)
            return
        self._selected()

    def _original_requests(self, index):
        position = index.data(Qt.UserRole)
        if not isinstance(position, int) or not 0 <= position < len(self.candidates):
            return None
        pair = self.candidates[position]
        row_ids = dict.fromkeys(
            (pair.left.row_id, pair.right.row_id, *pair.left_group_row_ids, *pair.right_group_row_ids)
        )
        known = {row.row_id: row for candidate in self.candidates for row in (candidate.left, candidate.right)}
        requests = []
        for number, row_id in enumerate(row_ids, 1):
            row = known.get(row_id)
            context = (
                f"{row.account_name}; {row.source_date}; {row.description or 'Description not printed'}"
                if row is not None
                else f"Supporting occurrence {number}; row {row_id[-12:]}"
            )
            requests.append(OriginalRowRequest(row_id, context=context))
        return tuple(requests)

    def _populate(self, selected_ids=None) -> None:
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        selected_row = None
        words, state = self.search.text().casefold().split(), self.state_filter.currentData()
        for index, candidate in enumerate(self.candidates):
            pending = candidate.state in {"pending", "stale", "posted_conflict"}
            text = " ".join(
                (
                    candidate.left.account_name,
                    candidate.left.description or "",
                    candidate.right.description or "",
                    candidate.left.source_date or "",
                    candidate.right.source_date or "",
                )
            ).casefold()
            if state != "all" and pending != (state == "pending") or any(word not in text for word in words):
                continue
            target = self.table.rowCount()
            self.table.insertRow(target)
            values = (
                candidate.left.account_name,
                candidate.left.source_date,
                _money(candidate.left.amount_minor),
                STATE_LABELS.get(candidate.state, candidate.state),
                candidate.right.source_date,
                candidate.left.description or "Not printed",
                candidate.right.description or "Not printed",
            )
            for column, value in enumerate(values):
                item = _MoneyItem(candidate.left.amount_minor) if column == 2 else QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, index)
                item.setToolTip(value)
                item.setBackground(QColor(REQUIRED_FILL if pending else READY_FILL))
                self.table.setItem(target, column, item)
            if (candidate.left.row_id, candidate.right.row_id) == selected_ids:
                selected_row = target
        self.table.blockSignals(False)
        if selected_row is not None:
            self.table.selectRow(selected_row)
        self.table.setSortingEnabled(True)
        self._selection_timer.stop()
        self._selected()

    def _open_saved_pair(self) -> None:
        edge = self.saved_pair.currentData()
        if edge is None or self.jobs.pending:
            return
        self.jobs.submit(("saved_pair", tuple(edge)), StoreCommand("source_overlap_pair", (*edge,), {}))

    def _selected(self) -> None:
        pair = self._current()
        self.repair_preview = None
        pairs = self.selected_pairs()
        self.selected_count.setText(f"{len(pairs)} selected · {self.table.rowCount()} shown")
        self.preview_left.setEnabled(pair is not None)
        self.preview_right.setEnabled(pair is not None)
        self.saved_pair.clear()
        if pair is not None:
            known_rows = {row.row_id: row for candidate in self.candidates for row in (candidate.left, candidate.right)}
            roots = {pair.left_root_row_id, pair.right_root_row_id}

            def edge_label(row_id):
                row = known_rows.get(row_id)
                role = "Retained" if row_id in roots else "Supporting"
                return (
                    f"{role}: {row.source_date}, {row.description or 'description not printed'}"
                    if row is not None
                    else f"{role} row {row_id.rsplit(':', 1)[-1][:16]}… (open for source context)"
                )

            for index, edge in enumerate(pair.repeat_edges, start=1):
                label = f"{edge_label(edge[0])} / {edge_label(edge[1])}"
                self.saved_pair.addItem(label, edge)
                self.saved_pair.setItemData(index - 1, label + "\n" + "\n".join(edge), Qt.ItemDataRole.ToolTipRole)
        self.saved_pair.setEnabled(self.saved_pair.count() > 0)
        self.open_saved_pair.setEnabled(self.saved_pair.count() > 0)
        self.decision.setEnabled(pair is not None)
        self.reason.setEnabled(pair is not None)
        if pair is None:
            self.left_summary.clear()
            self.right_summary.clear()
            self.left_details.clear()
            self.right_details.clear()
            self.details_state.setText("Select a candidate pair to compare its immutable source evidence.")
            self.status.setText(
                "Select a pair to review."
                if self.candidates
                else "No candidate pairs shown. Import and bind sources first; unmatched evidence remains outside this review."
            )
        else:
            for source, summary in ((pair.left, self.left_summary), (pair.right, self.right_summary)):
                summary.setText(
                    f"{source.account_name} · {_money(source.amount_minor)}\n{source.source_date} ({source.date_role.replace('_', ' ')}, {source.date_provenance})\n{source.description or 'Description not printed'}"
                )
            self.left_details.setPlainText(_row_details(pair.left))
            self.right_details.setPlainText(_row_details(pair.right))
            detail = STATE_LABELS.get(pair.state, pair.state)
            detail += f"; {pair.date_match_reason or nearby_source_reason(pair.left, pair.right)}. Candidate proximity does not establish identity."
            detail += f"\nA group: {len(pair.left_group_row_ids) or 1} occurrence(s); B group: {len(pair.right_group_row_ids) or 1} occurrence(s)."
            if pair.revision_id is not None:
                detail += "; saved review"
            if pair.retained_row_id is not None:
                if pair.retained_row_id in {pair.left.row_id, pair.right.row_id}:
                    retained = "A" if pair.retained_row_id == pair.left.row_id else "B"
                    detail += f"; retained occurrence: {retained}"
                else:
                    detail += "; retained occurrence is in another saved pair"
                    if pair.state == "supporting":
                        detail += ". This pair itself has no same-movement assertion."
            self.details_state.setText(detail)
            self.details_state.setToolTip(
                f"A retained row: {pair.left_root_row_id or pair.left.row_id}\nB retained row: {pair.right_root_row_id or pair.right.row_id}\nSaved revision: {pair.revision_id}"
            )
            self.status.setText(
                "Both rows have journal history. Confirm distinct movements only if supported by the evidence. "
                "A repeated movement needs journal correction beyond this review; existing entries are unchanged."
                if pair.left.has_journal_history and pair.right.has_journal_history
                else "A repeated row becomes supporting evidence and cannot post independently. This review posts no money."
            )
            if pair.repeat_edges:
                self.status.setText(
                    "Saved repeat groups use the same source calendar day and one occurrence per source. "
                    "Distinct or pending applies only to this actual pair across different groups. To change a supporting "
                    "row's group, open its saved retained pair above and clear that relationship first."
                )
                if pair.left_root_row_id == pair.right_root_row_id:
                    blocked = self._choice_blocker(pair, "pending")
                    self.status.setText(
                        blocked
                        or "This is a saved direct repeat relationship. Pending removes this supporting row; distinct converts this exact relationship. Other saved relationships remain."
                    )
            if len(pairs) > 1:
                self.status.setText(
                    f"One common decision and reason will apply to all {len(pairs)} selected pairs. The full relationship graph is checked before confirmation; conflicts save nothing. Posted monetary repair remains individual."
                )
        self._update_action()

    @staticmethod
    def _choice_blocker(pair, choice) -> str | None:
        left_root = pair.left_root_row_id or pair.left.row_id
        right_root = pair.right_root_row_id or pair.right.row_id
        direct = any(set(edge) == {pair.left.row_id, pair.right.row_id} for edge in pair.repeat_edges)
        if left_root == right_root:
            if not direct:
                return "This is an implicit group relationship. Open a saved retained pair above; pending here cannot clear the group."
            if choice in {"pending", "distinct"}:
                return None
            if choice in {"retain_left", "retain_right"}:
                retained = pair.left.row_id if choice == "retain_left" else pair.right.row_id
                if retained == left_root or len(pair.left_group_row_ids) <= 2:
                    return None
            return "Clear this saved repeat relationship before changing its retained occurrence."
        if choice in {"distinct", "pending"}:
            return None
        if left_root != pair.left.row_id or right_root != pair.right.row_id:
            return "A selected row supports another retained occurrence. Open its saved pair and clear that relationship before joining a group."
        excluded_group = pair.right_group_row_ids if choice == "retain_left" else pair.left_group_row_ids
        if len(excluded_group) > 1:
            return "The proposed supporting row retains other occurrences. Clear its saved repeat relationships before joining another group."
        return None

    def _update_action(self, *_args) -> None:
        pair = self._current()
        pairs = self.selected_pairs()
        choice = self.decision.currentData()
        busy = self.jobs.pending
        self.decision.setEnabled(bool(pairs) and not busy)
        self.reason_choices.setEnabled(bool(pairs) and not busy)
        supported = bool(pairs) and choice is not None and not busy
        blocker = self._choice_blocker(pair, choice) if supported and len(pairs) == 1 else None
        for index in range(1, self.decision.count()):
            item = self.decision.model().item(index)
            item.setEnabled(
                bool(pairs) and (len(pairs) > 1 or self._choice_blocker(pair, self.decision.itemData(index)) is None)
            )
        supported = supported and blocker is None
        if supported and choice == "retain_left":
            supported = all(
                not candidate.right.has_journal_history
                or candidate.right.repeat_support_history_validated
                and candidate.right.active_allocated_minor == 0
                for candidate in pairs
            )
        elif supported and choice == "retain_right":
            supported = all(
                not candidate.left.has_journal_history
                or candidate.left.repeat_support_history_validated
                and candidate.left.active_allocated_minor == 0
                for candidate in pairs
            )
        self.save_button.setEnabled(bool(supported and self.reason.text().strip() and self.inventory is not None))
        self.save_button.setText(f"Review {len(pairs)} decisions…" if pairs else "Review decisions…")
        set_field_state(self.decision, "ready" if pairs and choice is not None else "required" if pairs else "neutral")
        set_field_state(
            self.reason_choices, "ready" if pairs and self.reason.text().strip() else "required" if pairs else "neutral"
        )
        set_field_state(self.save_button, "ready" if self.save_button.isEnabled() else "neutral")
        self.repair_button.setEnabled(
            len(pairs) == 1
            and (pair.left.row_id, pair.right.row_id, pair.basis_sha256) != self._repair_refused
            and pair.left.active_allocated_minor == pair.left.amount_minor
            and pair.right.active_allocated_minor == pair.right.amount_minor
            and self.decision.isEnabled()
            and blocker is None
            and choice in {"retain_left", "retain_right"}
            and bool(self.reason.text().strip())
        )
        if blocker is not None:
            self.status.setText(blocker)
        if (
            pair is not None
            and self.decision.isEnabled()
            and choice in {"retain_left", "retain_right"}
            and not supported
            and blocker is None
        ):
            self.status.setText(
                "The supporting row has journal history and cannot be excluded by ordinary evidence review. "
                + (
                    "Use Repair posted repeat to explicitly retire its supported active interpretation."
                    if self.repair_preview is not None
                    else "Its interpretation is outside the supported repeat repair workflow."
                )
            )
        if pair is not None and (pair.left.row_id, pair.right.row_id, pair.basis_sha256) == self._repair_refused:
            self.status.setText(
                "Posted repeat was not repaired. Its interpretation changed or this monetary repair is unsupported; refresh and inspect the owning review."
            )

    def _preview(self, side: str) -> None:
        pair = self._current()
        if pair is None:
            return
        row = pair.left if side == "left" else pair.right
        try:
            exec_disposable(preview_saved_source(self.profile, row.source_sha256, parent=self))
        except (ProfileFormatError, sqlite3.Error, OSError):
            QMessageBox.warning(
                self, "Evidence could not be opened", "Refresh the inventory and try opening the saved source again."
            )

    def _save(self) -> None:
        from parsetrail.core.v2_source_overlap_batch import SourceOverlapSelection

        pairs = self.selected_pairs()
        choice = self.decision.currentData()
        if not pairs or choice is None or not self.save_button.isEnabled() or self.inventory is None:
            return
        decision = "repeat" if choice in {"retain_left", "retain_right"} else choice
        selections = tuple(
            SourceOverlapSelection(
                pair.left.row_id,
                pair.right.row_id,
                decision,
                pair.left.row_id
                if choice == "retain_left"
                else pair.right.row_id
                if choice == "retain_right"
                else None,
            )
            for pair in pairs
        )
        reason = self.reason.text().strip()
        basis, profile = self.inventory.basis_sha256, self.inventory.profile_sha256
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_source_overlap_batch",
                (selections,),
                {"reason": reason, "expected_basis_sha256": basis, "expected_profile_sha256": profile},
            ),
        )

    def _show_preview(self, preview):
        dialog = QDialog(self)
        dialog.setWindowTitle("Review selected occurrence decisions")
        dialog.resize(820, 570)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"{len(preview.selections)} exact pair decisions · One atomic confirmation"))
        text = QPlainTextEdit()
        text.setReadOnly(True)
        lines = [f"Common reason: {preview.reason}", "No source evidence or journal money is changed.", ""]
        for before, after, selection in zip(preview.candidates, preview.results, preview.selections, strict=True):
            retained = (
                "A"
                if selection.retained_row_id == before.left.row_id
                else "B"
                if selection.retained_row_id == before.right.row_id
                else "None"
            )
            lines.extend(
                (
                    f"{before.left.account_name} · {_money(before.left.amount_minor)}",
                    f"A: {before.left.source_date} ({before.left.date_role}, {before.left.date_provenance}) · {before.left.description}",
                    f"B: {before.right.source_date} ({before.right.date_role}, {before.right.date_provenance}) · {before.right.description}",
                    f"Decision: {STATE_LABELS.get(after.state, after.state)} · Retain: {retained}",
                    before.date_match_reason,
                    "",
                )
            )
        lines.append(
            "All selected decisions save together or none save. An incompatible group is never silently skipped. Posted-repeat monetary repair remains a separate individual action."
        )
        text.setPlainText("\n".join(lines))
        layout.addWidget(text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        confirm = buttons.addButton("Confirm selected decisions", QDialogButtonBox.AcceptRole)
        confirm.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_disposable(dialog) != QDialog.Accepted:
            self.status.setText("Confirmation cancelled. No selected decision was saved; your choices remain.")
            return
        self.jobs.submit("save", StoreCommand("post_source_overlap_batch", (preview,), {}), write=True)

    def _job_completed(self, key, result):
        if key == "inventory":
            self._loaded_inventory(result)
            if self._saved_notice:
                self.status.setText(self._saved_notice + " Current relationships checked. " + self.status.text())
                self._saved_notice = ""
        elif key == "preview":
            self._show_preview(result)
        elif isinstance(key, tuple) and key[0] == "saved_pair":
            if self.inventory is None or result.basis_sha256 != self.inventory.basis_sha256:
                self.refresh(selected_pair=key[1])
                return
            self.candidates = tuple(
                item for item in self.candidates if {item.left.row_id, item.right.row_id} != set(key[1])
            ) + (result,)
            self.state_filter.blockSignals(True)
            self.state_filter.setCurrentIndex(self.state_filter.findData("all"))
            self.state_filter.blockSignals(False)
            self._populate((result.left.row_id, result.right.row_id))
            self.summary.setText(
                self.summary.text() + " Saved retained pair opened directly, independently of the display limit."
            )
        elif isinstance(key, tuple) and key[0] == "repair_preview":
            pair = self._current()
            if pair is None or (pair.left.row_id, pair.right.row_id, pair.basis_sha256) != key[1:]:
                self.status.setText("The selected pair changed. Review its current evidence before repairing.")
                return
            self.repair_preview = (
                tuple(
                    (row, entry, categories, _interpretation_effects(entry, row, categories, financial_kind=kind))
                    for row, entry, categories, kind in result
                )
                if result is not None
                else None
            )
            if result is None:
                self._repair_refused = key[1:]
                self._saved_notice = "Posted repeat was not repaired. Its interpretation changed or this monetary repair is unsupported; inspect the owning review instead."
                self.decision.setCurrentIndex(0)
                self.reason.clear()
                self.refresh()
                return
            self._update_action()
            self._repair()
        else:
            self.saved_changes = True
            self._saved_notice = (
                f"Saved {len(result.candidates)} source-row review decisions. No journal entries changed."
                if key == "save"
                else "Posted-repeat repair recorded; original and inverse entries remain history."
            )
            if key == "save":
                saved = {frozenset((item.left.row_id, item.right.row_id)): item for item in result.candidates}
                self.candidates = tuple(
                    saved.get(frozenset((item.left.row_id, item.right.row_id)), item) for item in self.candidates
                )
            self.reason.clear()
            self.decision.setCurrentIndex(0)
            self.changed.emit()
            if self._close_after_job:
                self.jobs.close()
                super().reject()
                return
            self.refresh()

    def _job_busy(self, busy):
        self.refresh_button.setEnabled(not busy)
        self.select_all.setEnabled(not busy and self.table.rowCount() > 0)
        if busy:
            self.status.setText(
                "Saving confirmed decisions…"
                if self.jobs.writing
                else self._saved_notice + " Checking source relationships…"
            )
        self._update_action()

    def _job_failed(self, _key, error):
        if _key == "inventory" or isinstance(_key, tuple) and _key[0] == "saved_pair":
            self.inventory = None
            self.candidates = ()
            self._populate()
        message = {
            "source_overlap_chain_or_conflict": "These retained-occurrence choices conflict across the selected pairs. Select compatible pairs, or review their saved retained relationships individually.",
            "source_overlap_clear_repeat_first": "A selected row already supports a saved retained occurrence. Open that saved relationship and clear it before choosing a different retained row.",
            "source_overlap_group_not_pairwise_eligible": "The proposed group does not fit its source-date rule. Inspect each relationship; date similarity cannot be extended through a chain.",
            "source_overlap_excluded_has_journal_history": "A supporting occurrence has posted money. Use individual posted-repeat repair; a batch evidence decision cannot retire it.",
            "source_overlap_component_conflict": "The selected relationships conflict with an existing group. Inspect its saved retained relationship before retrying.",
            "source_overlap_occurrence_multiplicity": "A repeated-movement group cannot contain two occurrences from the same source. Review the conflicting pairs individually.",
        }.get(
            str(error),
            "The profile, bindings or review history changed, or these choices cannot be saved together. Refresh and review the exact selected relationships again.",
        )
        prefix = (
            "Candidate inventory could not be read. Refresh to retry. "
            if _key == "inventory"
            else "Saved relationship could not be opened. Refresh and inspect its current group. "
            if isinstance(_key, tuple) and _key[0] == "saved_pair"
            else "Posted repeat was not repaired. "
            if _key == "repair"
            else "Review was not saved. "
        )
        self.status.setText(prefix + message)
        self.status.setToolTip(str(error))
        self._loading = False
        self._update_action()

    @property
    def review_pending(self):
        return self.jobs.pending or self._selection_timer.isActive()

    def reject(self):
        if self.jobs.writing:
            self._close_after_job = True
            self.status.setText("Finishing the confirmed decisions before closing…")
            return
        self._selection_timer.stop()
        self.jobs.close()
        super().reject()

    def closeEvent(self, event):
        if self.jobs.writing:
            self._close_after_job = True
            self.status.setText("Finishing the confirmed decisions before closing…")
            event.ignore()
            return
        self._selection_timer.stop()
        self.jobs.close()
        super().closeEvent(event)

    def _repair(self) -> None:
        pair, choice, reason = self._current(), self.decision.currentData(), self.reason.text().strip()
        if pair is None or not self.repair_button.isEnabled():
            return
        if self.repair_preview is None:
            key = ("repair_preview", pair.left.row_id, pair.right.row_id, pair.basis_sha256)
            self.jobs.submit(key, CompoundCommand("overlap_repair_details", (pair,)))
            return
        keep_index = 0 if choice == "retain_left" else 1
        retained, redundant = (pair.left, pair.right) if keep_index == 0 else (pair.right, pair.left)
        kept_row, kept_entry, kept_categories, _effects = self.repair_preview[keep_index]
        _row, _entry, _categories, inverse = self.repair_preview[1 - keep_index]
        category = next(category for category in kept_categories if category.id == kept_row.category_id)
        message = (
            f"Repair two posted occurrences of one movement?\n\nRetain {'A' if keep_index == 0 else 'B'}: "
            f"{kept_row.financial_account}, {category.name}, {kept_entry.posting_date.isoformat()}; "
            "Its postings remain unchanged.\n\n"
            f"Retire the other active interpretation with these exact inverse effects:\n{inverse}\n\nReason: {reason}\n\n"
            "The redundant entry is reversed at its own accounting date and its allocation is released. "
            "The repeated source row becomes supporting evidence, not another allocation. "
            "The retirement and repeat decision commit together. All original entries, corrections and source evidence remain history."
        )
        if QMessageBox.question(self, "Confirm posted-repeat repair", message) != QMessageBox.Yes:
            return
        retained_id, redundant_id, basis = retained.row_id, redundant.row_id, pair.basis_sha256
        self.jobs.submit(
            "repair",
            StoreCommand(
                "repair_posted_repeat", (retained_id, redundant_id), {"expected_basis_sha256": basis, "reason": reason}
            ),
            write=True,
        )
