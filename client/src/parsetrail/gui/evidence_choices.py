"""Explicit evidence-set review; all authority and impact decisions stay headless."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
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
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.evidence_authority import EvidenceAuthoritySelection
from parsetrail.core.original_navigation import OriginalDocumentRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.gui.csv_import_preview import _ExplicitDecisionButton
from parsetrail.gui.form_state import install_form_styles, install_table_selection, set_field_state
from parsetrail.gui.original_navigation import navigate_to_original
from parsetrail.gui.profile_jobs import ProfileJobs


def _label(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _money(value):
    if value is None:
        return "Unknown"
    sign = "−" if value < 0 else "+"
    return f"{sign}{abs(value) // 100:,}.{abs(value) % 100:02d}"


def _totals(facts):
    facts = tuple(facts)
    amounts = [fact.amount_minor for fact in facts if fact.amount_minor is not None]
    currencies = sorted({fact.currency for fact in facts if fact.currency})
    return (
        f"{len(facts)} records · positive {_money(sum(value for value in amounts if value > 0))}"
        f" · negative {_money(sum(value for value in amounts if value < 0))}"
        + (" " + "/".join(currencies) if currencies else " · currency unknown")
        + (f" · {len(facts) - len(amounts)} amounts unknown" if len(amounts) != len(facts) else "")
    )


def _source_label(fact):
    return getattr(fact, "source_label", "") or f"Original {fact.source_sha256[:12]}"


def _source_labels(group):
    sources = sorted({fact.source_sha256 for fact in group.facts})
    return {
        source: f"Source {index + 1} · {_source_label(next(fact for fact in group.facts if fact.source_sha256 == source))} · "
        f"{sum(fact.source_sha256 == source for fact in group.facts)} records"
        for index, source in enumerate(sources)
    }


def _window(group):
    return f"{group.period_start or 'Unknown start'} – {group.period_end or 'unknown end'}"


class EvidenceChoices(QDialog):
    """Disposable view with stable explicit selections and stale-guarded previews."""

    changed = Signal()

    def __init__(
        self,
        profile,
        parent=None,
        *,
        account_id=None,
        source_sha256=None,
        preferences_paths=None,
        ui_protected_fact_ids=(),
        ui_protected_sources=(),
    ):
        super().__init__(parent)
        self.profile, self.preferences_paths = Path(profile), preferences_paths
        self.account_id, self.source_sha256 = account_id, source_sha256
        self.ui_protected_fact_ids = tuple(ui_protected_fact_ids)
        self.ui_protected_sources = frozenset(ui_protected_sources)
        self.snapshot = self.preview = None
        self.groups, self.staged, self.selected_ids = {}, {}, set()
        self.saved_changes = self._rendering = self._close_pending = False
        self._request_id = None
        self._focused_id = None
        self._history = ()
        self._jobs_busy = False
        self.setWindowTitle("Evidence choices")
        self.resize(1100, 760)
        install_form_styles(self)
        layout = QVBoxLayout(self)
        title = _label("Choose evidence for represented activity")
        title.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(title)
        self.scope = _label("Loading account and evidence scope…")
        layout.addWidget(self.scope)
        layout.addWidget(
            _label(
                "All originals remain available. Choices apply to this account, window and activity kind. "
                "Saved categories, tags, journals and pinned values stay linked to the records they used. "
                "PDF balance controls and unique activity outside a selected set remain in use."
            )
        )
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter account, dates, activity or originals")
        self.search.setAccessibleName("Filter evidence choices; explicit selections are retained")
        self.search.textChanged.connect(self._render_groups)
        filters.addWidget(self.search, 1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        filters.addWidget(self.refresh_button)
        self.selected_count = _label("0 selected")
        filters.addWidget(self.selected_count)
        self.clear_selection = QPushButton("Clear selection")
        self.clear_selection.clicked.connect(self._clear_selection)
        filters.addWidget(self.clear_selection)
        layout.addLayout(filters)
        scroll = QScrollArea()
        self.details_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        detail = QVBoxLayout(body)
        detail.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            (
                "Select / account",
                "Window / activity",
                "Current evidence",
                "Suggested evidence",
                "State",
                "Saved work",
                "Staged choice",
            )
        )
        install_table_selection(self.table)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setTabKeyNavigation(False)
        self.table.setMinimumHeight(200)
        self.table.setAccessibleName("Evidence groups; check an account cell to select a group for confirmation")
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        for column, width in enumerate((155, 190, 165, 165, 140, 130, 145)):
            self.table.setColumnWidth(column, width)
        self.table.itemChanged.connect(self._checked)
        self.table.currentCellChanged.connect(self._focus_group)
        detail.addWidget(self.table)
        self.group_scope = _label("Choose a group to compare evidence.")
        detail.addWidget(self.group_scope)
        self.comparison = QPlainTextEdit()
        self.comparison.setReadOnly(True)
        self.comparison.setMinimumHeight(165)
        self.comparison.setAccessibleName("Current and suggested evidence comparison; full values can be copied")
        detail.addWidget(self.comparison)
        original_row = QHBoxLayout()
        self.originals = QComboBox()
        self.originals.setMinimumContentsLength(20)
        self.originals.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.originals.setAccessibleName("Retained original to inspect")
        original_row.addWidget(self.originals, 1)
        self.open_original = QPushButton("See original")
        self.open_original.clicked.connect(self._open_original)
        original_row.addWidget(self.open_original)
        detail.addLayout(original_row)
        choices = QHBoxLayout()
        self.choice = QComboBox()
        self.choice.setAccessibleName("Evidence choice for the focused group")
        choices.addWidget(self.choice, 1)
        self.stage_button = QPushButton("Stage choice for this group")
        self.stage_button.clicked.connect(self._stage)
        choices.addWidget(self.stage_button)
        detail.addLayout(choices)
        self.differences = QCheckBox("I reviewed differences in dates, amounts and represented records")
        self.differences.toggled.connect(self._acknowledgment_changed)
        detail.addWidget(self.differences)
        self.history_choice = QComboBox()
        self.history_choice.setAccessibleName("Saved evidence choice history")
        self.history_choice.currentIndexChanged.connect(self._history_selection_changed)
        history_row = QHBoxLayout()
        history_row.addWidget(self.history_choice, 1)
        self.restore_button = QPushButton("Preview restoring this choice")
        self.restore_button.clicked.connect(self._restore)
        history_row.addWidget(self.restore_button)
        detail.addLayout(history_row)
        self.history_note = _label()
        detail.addWidget(self.history_note)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Reason for these evidence choices (required)")
        self.reason.setAccessibleName("Reason for saving evidence choices")
        self.reason.textChanged.connect(self._invalidate_preview)
        set_field_state(self.reason, "required")
        self.impact = QPlainTextEdit()
        self.impact.setReadOnly(True)
        self.impact.setMinimumHeight(135)
        self.impact.setAccessibleName("Exact evidence choice impact and blockers")
        detail.addWidget(self.impact)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        reason_row = QHBoxLayout()
        reason_row.addWidget(_label("Reason"))
        reason_row.addWidget(self.reason, 1)
        layout.addLayout(reason_row)
        self.status = _label("Loading evidence choices…")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.preview_button = QPushButton("Preview selected changes")
        self.preview_button.clicked.connect(self._preview_selected)
        actions.addWidget(self.preview_button)
        self.apply_button = _ExplicitDecisionButton("Confirm evidence choices")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._apply)
        actions.addWidget(self.apply_button)
        actions.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        actions.addWidget(buttons)
        layout.addLayout(actions)
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.refresh()

    def refresh(self):
        self._invalidate_preview()
        self.jobs.submit(
            "snapshot",
            StoreCommand(
                "evidence_authority_snapshot",
                kwargs={"account_id": self.account_id, "source_sha256": self.source_sha256},
            ),
        )

    def _completed(self, key, result):
        if key == "snapshot":
            self.snapshot = result
            self.groups = {group.group_id: group for group in result.groups}
            self.ui_protected_fact_ids = tuple(
                sorted(
                    set(self.ui_protected_fact_ids)
                    | {
                        fact.fact_id
                        for group in result.groups
                        for fact in group.facts
                        if fact.source_sha256 in self.ui_protected_sources
                    }
                )
            )
            self.scope.setText(
                f"{len(result.groups)} evidence group(s) · "
                + ("selected account" if self.account_id else "all profile accounts")
                + (" · selected document context" if self.source_sha256 else "")
                + "\n"
                + " ".join(result.qualifications)
            )
            self.selected_ids.intersection_update(self.groups)
            self._render_groups()
            row = self.table.currentRow()
            if row >= 0 and self.table.item(row, 0).data(Qt.UserRole) == self._focused_id:
                self._focus_group(row, 0)
            elif self._focused_id is not None:
                self._focused_id = None
                self.group_scope.setText("Choose a visible group to compare current evidence.")
                self.comparison.clear()
                self.originals.clear()
                self.choice.clear()
                self.history_choice.clear()
                self._history_selection_changed()
            self.status.setText(
                "Choose a group, inspect originals, stage a choice, then preview its impact."
                if result.groups
                else "No competing evidence sets in this scope. This does not establish complete activity or coverage."
            )
        elif key == "preview":
            self.preview = result
            self._request_id = uuid4().hex
            lines = []
            for impact in result.impacts:
                group = self.groups[impact.group_id]
                lines.extend(
                    (
                        f"{group.account_name} · {_window(group)} · {group.fact_kind.replace('_', ' ')}",
                        f"After: {impact.effective_count} records in use, {impact.supporting_count} supporting",
                        f"In-use positive {_money(impact.effective_positive_minor)} · negative {_money(impact.effective_negative_minor)}",
                        f"Supporting positive {_money(impact.supporting_positive_minor)} · negative {_money(impact.supporting_negative_minor)}",
                        f"{len(impact.pinned_fact_ids)} records with saved work retained",
                        *impact.qualifications,
                        "",
                    )
                )
            lines.extend("BLOCKED: " + blocker for blocker in result.blockers)
            self.impact.setPlainText("\n".join(lines))
            self.details_scroll.ensureVisible(0, self.impact.geometry().bottom(), 0, 10)
            self.apply_button.setEnabled(not result.blockers and bool(result.selections))
            self.status.setText(
                "Some selected changes are blocked. No selected changes have been saved."
                if result.blockers
                else "Preview ready. Confirm saves these explicit choices; it does not post money."
            )
        elif key == "apply":
            self.saved_changes = True
            self.changed.emit()
            self.staged.clear()
            self.selected_ids.clear()
            self.refresh()
            self.status.setText("Evidence choices saved. All originals and protected saved work are retained.")
            if self._close_pending:
                self.reject()
        elif isinstance(key, tuple) and key[0] == "history" and key[1] == self._focused_id:
            self._history = result
            self.history_choice.clear()
            for entry in result:
                self.history_choice.addItem(
                    f"{entry.created_at} · {entry.origin.replace('_', ' ')} · {entry.reason}", entry
                )
            if not result:
                self.history_choice.addItem("No saved choice history")
            self._history_selection_changed()

    def _render_groups(self, *_args):
        self._rendering = True
        query = self.search.text().casefold()
        groups = [
            group
            for group in self.groups.values()
            if query
            in " ".join(
                (group.account_name, _window(group), group.fact_kind, *(_source_label(fact) for fact in group.facts))
            ).casefold()
        ]
        self.table.setRowCount(len(groups))
        for row, group in enumerate(groups):
            labels = _source_labels(group)
            current = [fact for fact in group.facts if fact.fact_id in group.current_fact_ids]
            suggested = [fact for fact in group.facts if fact.fact_id in group.preferred_fact_ids]
            values = (
                group.account_name,
                _window(group) + "\n" + group.fact_kind.replace("_", " "),
                f"{len(current)} records\n" + ", ".join(dict.fromkeys(labels[fact.source_sha256] for fact in current)),
                f"{len(suggested)} records\n"
                + ", ".join(dict.fromkeys(labels[fact.source_sha256] for fact in suggested)),
                group.state.replace("_", " "),
                f"{sum(fact.pinned for fact in group.facts)} with saved work",
                f"{len(self.staged[group.group_id].effective_fact_ids)} records staged for use"
                if group.group_id in self.staged
                else "No change staged",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, group.group_id)
                item.setToolTip(value)
                if column == 0:
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if group.group_id in self.selected_ids else Qt.Unchecked)
                self.table.setItem(row, column, item)
        self.table.resizeRowsToContents()
        self._rendering = False
        visible = {group.group_id for group in groups}
        hidden = len(self.selected_ids - visible)
        self.selected_count.setText(
            f"{len(self.selected_ids)} selected" + (f" ({hidden} hidden by filter)" if hidden else "")
        )
        if self._focused_id in visible:
            self.table.setCurrentCell(
                next(i for i, group in enumerate(groups) if group.group_id == self._focused_id), 0
            )

    def _checked(self, item):
        if self._rendering or item.column() != 0:
            return
        identity = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            self.selected_ids.add(identity)
        else:
            self.selected_ids.discard(identity)
        self._invalidate_preview()
        self._render_groups()

    def _clear_selection(self):
        self.selected_ids.clear()
        self._invalidate_preview()
        self._render_groups()

    def _focus_group(self, row, _column, *_previous):
        if self._rendering or row < 0 or self.table.item(row, 0) is None:
            return
        self._focused_id = self.table.item(row, 0).data(Qt.UserRole)
        group = self.groups[self._focused_id]
        labels = _source_labels(group)
        self.group_scope.setText(
            f"{group.account_name} · {_window(group)} · {group.fact_kind.replace('_', ' ')}\nPreferred proposal: {group.preference_reason}"
        )
        current = [fact for fact in group.facts if fact.fact_id in group.current_fact_ids]
        suggested = [fact for fact in group.facts if fact.fact_id in group.preferred_fact_ids]
        lines = [
            "CURRENT: " + _totals(current),
            "SUGGESTED: " + _totals(suggested),
            "Dates and records are compared explicitly; equal totals do not prove identity.",
            *group.qualifications,
            *(
                (
                    "Unsaved review choices use these records. Keep them, or resolve their staging before replacing them.",
                )
                if any(fact.fact_id in self.ui_protected_fact_ids for fact in group.facts)
                else ()
            ),
            "",
            "RECORDS (original · source date / role · amount · evidence use · protected):",
        ]
        lines.extend(
            f"{labels[fact.source_sha256]} · {fact.date or 'Unknown date'} / {fact.date_role or 'unknown role'} · {_money(fact.amount_minor)} {fact.currency or '?'} · "
            + (
                "awaiting evidence choice"
                if group.state in {"pending", "protected"} and fact.fact_id not in group.current_fact_ids
                else fact.current_role
            )
            + f" · {'protected' if fact.pinned else 'unreviewed'}\n  {fact.description}"
            + (f" · {fact.noncandidate_reason}" if fact.noncandidate_reason else "")
            for fact in group.facts
        )
        self.comparison.setPlainText("\n".join(lines))
        self.originals.clear()
        sources = labels
        for identity, label in sources.items():
            self.originals.addItem(label, identity)
            self.originals.setItemData(self.originals.count() - 1, "Source SHA-256: " + identity, Qt.ToolTipRole)
        self.choice.clear()
        self.choice.addItem("Keep current records; retain new detail as support", "current")
        self.choice.addItem("Use suggested records", "suggested")
        for identity, label in sources.items():
            self.choice.addItem(f"Use represented records from {label}", identity)
        staged = self.staged.get(group.group_id)
        if staged is not None:
            option = next(
                (
                    self.choice.itemData(index)
                    for index in range(self.choice.count())
                    if set(self._effective_ids(group, self.choice.itemData(index))) == set(staged.effective_fact_ids)
                ),
                None,
            )
            if option is None:
                self.choice.addItem("Staged saved choice", "staged")
                option = "staged"
            self.choice.setCurrentIndex(self.choice.findData(option))
        blocked = self.differences.blockSignals(True)
        try:
            self.differences.setChecked(bool(staged and staged.acknowledge_differences))
        finally:
            self.differences.blockSignals(blocked)
        self.jobs.submit(
            ("history", group.group_id), StoreCommand("evidence_authority_history", kwargs={"group_id": group.group_id})
        )

    def _stage(self):
        group = self.groups.get(self._focused_id)
        if group is None:
            return
        option = self.choice.currentData()
        effective = self._effective_ids(group, option)
        supporting = tuple(fact.fact_id for fact in group.facts if fact.fact_id not in effective)
        self.staged[group.group_id] = EvidenceAuthoritySelection(
            group.group_id, effective, supporting, group.preferred_fact_ids, self.differences.isChecked()
        )
        self.selected_ids.add(group.group_id)
        self._invalidate_preview()
        self._render_groups()
        self.status.setText("Choice staged, not saved. Review all selected groups and preview their exact impact.")

    def _effective_ids(self, group, option):
        if option == "current":
            return group.current_fact_ids
        if option == "suggested":
            return group.preferred_fact_ids
        if option == "staged" and group.group_id in self.staged:
            return self.staged[group.group_id].effective_fact_ids
        return tuple(fact.fact_id for fact in group.facts if fact.source_sha256 == option)

    def _acknowledgment_changed(self, checked):
        staged = self.staged.get(self._focused_id)
        if staged is not None:
            self.staged[self._focused_id] = replace(staged, acknowledge_differences=checked)
        self._invalidate_preview()
        self.status.setText(
            "Difference review updated. Preview staged choices again before confirming."
            if staged is not None
            else "Stage a choice after comparing the records, then preview its impact."
        )

    def _restore(self):
        entry = self.history_choice.currentData()
        if not self._history_selection_changed():
            return
        self.staged[entry.group_id] = EvidenceAuthoritySelection(
            entry.group_id,
            entry.effective_fact_ids,
            entry.supporting_fact_ids,
            entry.preferred_fact_ids,
            self.differences.isChecked(),
        )
        self.selected_ids.add(entry.group_id)
        self.reason.setText("Restore saved choice: " + entry.reason)
        self._render_groups()
        self._preview_selected()

    def _history_selection_changed(self, *_args):
        entry = self.history_choice.currentData()
        current = self.groups.get(self._focused_id)
        restorable = bool(
            entry is not None
            and current is not None
            and entry.group_id == current.group_id
            and set(entry.effective_fact_ids + entry.supporting_fact_ids) == {fact.fact_id for fact in current.facts}
        )
        self.restore_button.setEnabled(restorable and not self._jobs_busy)
        self.history_note.setText(
            "Earlier choice retained for audit. More evidence has changed this set; "
            "stage a current choice to compare all records."
            if entry is not None and not restorable
            else ""
        )
        return restorable and not self._jobs_busy

    def _preview_selected(self):
        if self.snapshot is None or not self.selected_ids:
            self.status.setText("Select at least one explicitly staged group.")
            return
        if self.selected_ids - self.staged.keys():
            self.status.setText("Stage a choice for every selected group. No groups will be silently skipped.")
            return
        if not self.reason.text().strip():
            self.status.setText("Enter a reason before previewing the selected choices.")
            self.reason.setFocus()
            return
        selections = tuple(self.staged[key] for key in sorted(self.selected_ids))
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_evidence_authority",
                (selections,),
                {
                    "reason": self.reason.text().strip(),
                    "expected_basis_sha256": self.snapshot.basis_sha256,
                    "expected_profile_sha256": self.snapshot.profile_sha256,
                    "ui_protected_fact_ids": self.ui_protected_fact_ids,
                },
            ),
        )

    def _apply(self):
        if self.preview is not None and not self.preview.blockers:
            self.jobs.submit(
                "apply",
                StoreCommand("apply_evidence_authority", (self.preview,), {"request_id": self._request_id}),
                write=True,
            )

    def _invalidate_preview(self, *_args):
        self.preview = None
        self.apply_button.setEnabled(False)
        self.impact.clear()
        set_field_state(self.reason, "ready" if self.reason.text().strip() else "required")

    def _open_original(self):
        identity = self.originals.currentData()
        if identity:
            navigate_to_original(
                self,
                OriginalDocumentRequest(identity, self.group_scope.text()),
                profile=self.profile,
                preferences_paths=self.preferences_paths,
            )

    def _busy(self, busy):
        self._jobs_busy = busy
        for widget in (
            self.refresh_button,
            self.stage_button,
            self.preview_button,
            self.table,
            self.reason,
            self.choice,
            self.differences,
            self.history_choice,
        ):
            widget.setEnabled(not busy)
        if busy:
            self.restore_button.setEnabled(False)
        else:
            self._history_selection_changed()
        self.apply_button.setEnabled(not busy and self.preview is not None and not self.preview.blockers)

    def _failed(self, key, error):
        self._invalidate_preview()
        self.status.setText(
            "The choice could not be confirmed. Staged choices remain available. Refresh and preview again to reconcile current saved state."
        )
        self.impact.setPlainText("Details: " + str(error))
        if self._close_pending and key == "apply":
            self._close_pending = False

    def reject(self):
        if self.jobs.writing:
            self._close_pending = True
            self.status.setText("Waiting for the confirmed save to finish before closing…")
            return
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if self.jobs.writing:
            self.reject()
            event.ignore()
        else:
            self.jobs.close()
            super().closeEvent(event)
