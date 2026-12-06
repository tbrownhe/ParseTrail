"""Read-only entry and immutable-source inspection for reviewed reports."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
)

from parsetrail.core import report_drilldown
from parsetrail.core.builtin_categories import category_labels
from parsetrail.core.original_navigation import OriginalJournalRequest
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.document_browser import document_period, document_title
from parsetrail.gui.evidence_preview import EvidencePreview, _money
from parsetrail.gui.form_state import install_initial_focus
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.profile_request import run_profile_request
from parsetrail.gui.transaction_tags import TagReviewBar


def _relationship_map(report):
    labels = {"matched": "Matched", "unmatched": "Counterpart unresolved", "withdrawn": "Withdrawn"}
    return {
        key: (item.kind, labels.get(item.status, item.status))
        for item in report.resolution_items
        for key in item.entry_keys
    }


def _entry_title(entry, relationships):
    relationship = relationships.get(entry.key)
    if relationship is None:
        return entry.description
    kind, state = relationship
    title = "Reviewed transfer side" if kind == "transfer" else entry.description
    return f"{title} · {state}"


class _EntryModel(QAbstractTableModel):
    HEADERS = ("Accounting date", "Description", "Selected account effect", "Asset/liability accounts")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result: report_drilldown.ReviewedEntryDrilldown | None = None
        self.relationships = {}
        self.accounts = {}
        self.labels = {}
        self.source_rows = {}
        self._display_rows = ()

    def replace(self, result):
        self.beginResetModel()
        self.result = result
        self.relationships = _relationship_map(result.report) if result is not None else {}
        self.accounts = {item.id: item for item in result.report.accounts} if result is not None else {}
        self.labels = category_labels((item.id, item.name, item.kind) for item in self.accounts.values())
        self.source_rows = dict(result.report.source_rows) if result is not None else {}
        self._display_rows = (
            tuple(
                (
                    entry.posting_date.isoformat(),
                    _entry_title(entry, self.relationships),
                    _money(result.effect_minor(entry)),
                    ", ".join(
                        dict.fromkeys(
                            self.accounts[posting.account_id].name
                            for posting in entry.postings
                            if self.accounts[posting.account_id].kind in {"asset", "liability"}
                        )
                    ),
                )
                for entry in result.entries
            )
            if result is not None
            else ()
        )
        self.endResetModel()

    def rowCount(self, _parent=QModelIndex()):
        return len(self.result.entries) if self.result else 0

    def columnCount(self, _parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return self.HEADERS[section] if role == Qt.DisplayRole and orientation == Qt.Horizontal else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or self.result is None or role != Qt.DisplayRole:
            return None
        return self._display_rows[index.row()][index.column()]


class ReviewedEntryDrilldown(QDialog):
    source_review_requested = Signal(str, str)
    tags_changed = Signal()

    def __init__(
        self,
        profile: Path,
        account_id: str,
        *,
        start: date,
        end: date,
        preferences_paths=None,
        expected_total_minor=None,
        parent=None,
        review_available=False,
        focus_entry_key=None,
    ):
        super().__init__(parent)
        install_initial_focus(self)
        self.profile, self.account_id = profile, account_id
        self.preferences_paths = preferences_paths
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.start, self.end = start, end
        self.expected_total_minor = expected_total_minor
        self.focus_entry_key = focus_entry_key
        self._source_labels = {}
        self._review_targets = {}
        self.drilldown: report_drilldown.ReviewedEntryDrilldown | None = None
        self.setWindowTitle("Selected journal entry" if focus_entry_key else "Current reviewed journal entries")
        self.resize(1040, 700)
        layout = QVBoxLayout(self)
        self.scope = QLabel()
        self.scope.setTextFormat(Qt.PlainText)
        self.scope.setWordWrap(True)
        self.scope.setStyleSheet("font-weight: 600; font-size: 16px")
        layout.addWidget(self.scope)
        self.total = QLabel()
        self.total.setWordWrap(True)
        layout.addWidget(self.total)
        self.qualification = QLabel()
        self.qualification.setWordWrap(True)
        layout.addWidget(self.qualification)
        self.stale_note = QLabel()
        self.stale_note.setWordWrap(True)
        layout.addWidget(self.stale_note)
        splitter = QSplitter(Qt.Vertical)
        self.model = _EntryModel(self)
        self.table = QTableView()
        self.table.setTabKeyNavigation(False)
        self.table.setModel(self.model)
        install_original_navigation(
            self.table, self, self._original_request, profile=profile, preferences_paths=preferences_paths
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for column in (0, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.selectionModel().currentRowChanged.connect(self._selected)
        splitter.addWidget(self.table)
        self.entry_summary = QLabel()
        self.entry_summary.setWordWrap(True)
        self.entry_summary.setTextFormat(Qt.PlainText)
        self.entry_summary.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        layout.addWidget(self.entry_summary)
        self.show_details = QCheckBox("Posting and evidence details")
        layout.addWidget(self.show_details)
        self.report_limits = QLabel()
        self.report_limits.setWordWrap(True)
        layout.addWidget(self.report_limits)
        self.report_limits.hide()
        self.show_details.toggled.connect(self.report_limits.setVisible)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        splitter.addWidget(self.details)
        self.details.hide()
        self.show_details.toggled.connect(self.details.setVisible)
        splitter.setSizes([320, 200])
        layout.addWidget(splitter)
        self.tag_bar = TagReviewBar(self, profile, preferences_paths=preferences_paths)
        self.tag_bar.metadata_changed.connect(self.tags_changed.emit)
        self.tag_bar.filters.hide()
        self.tag_bar.snapshot_loaded.connect(self._tag_selection)
        self.tag_bar.selection_requested.connect(self._tag_selection)
        self.table.selectionModel().selectionChanged.connect(self._tag_selection)
        layout.addWidget(self.tag_bar)
        # The transaction table leads; selected context and optional proof follow.
        layout.removeWidget(self.entry_summary)
        layout.removeWidget(self.show_details)
        layout.removeWidget(self.report_limits)
        layout.addWidget(self.entry_summary)
        layout.addWidget(self.show_details)
        layout.addWidget(self.report_limits)
        sources = QHBoxLayout()
        sources.addWidget(QLabel("Source evidence"))
        self.source = QComboBox()
        self.source.setAccessibleName("Supporting source document")
        self.source.setMinimumContentsLength(24)
        self.source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.source.currentIndexChanged.connect(self._update_review_target)
        sources.addWidget(self.source, 1)
        self.preview = QPushButton("Preview source")
        self.preview.clicked.connect(self._preview)
        sources.addWidget(self.preview)
        self.review_source_button = QPushButton("Review / correct source row")
        self.review_source_button.setEnabled(False)
        self.review_source_button.setAccessibleName("Review or correct selected entry at its source row")
        self.review_source_button.clicked.connect(self._review_source)
        self.review_source_button.setVisible(review_available)
        sources.addWidget(self.review_source_button)
        self.focus_original = QPushButton("Open selected activity entry original…")
        self.focus_original.setVisible(bool(focus_entry_key))
        self.focus_original.clicked.connect(self._open_focus_original)
        sources.addWidget(self.focus_original)
        layout.addLayout(sources)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.refresh_button = buttons.addButton("Refresh entries", QDialogButtonBox.ActionRole)
        self.refresh_button.clicked.connect(self.refresh)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def done(self, result):
        self.tag_bar.shutdown()
        self.jobs.close()
        super().done(result)

    def refresh(self):
        try:
            result, summaries = run_profile_request(
                self,
                self.profile,
                CompoundCommand(
                    "reviewed_entry_drilldown",
                    (self.account_id,),
                    {
                        "start": self.start,
                        "end": self.end,
                        **({"focus_entry_key": self.focus_entry_key} if self.focus_entry_key else {}),
                    },
                ),
                preferences_paths=self.preferences_paths,
            )
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            self.drilldown = None
            self.model.replace(None)
            self.scope.setText(f"Entries are unavailable: {exc}")
            self.scope.setToolTip("")
            self.total.clear()
            self.qualification.clear()
            self.report_limits.clear()
            self.stale_note.clear()
            self._selected()
            return
        selected_entry = getattr(result, "selected_entry", None)
        selected_inspection = getattr(result, "selected_inspection", False)
        display_result = (
            replace(result, entries=(selected_entry,)) if selected_inspection and selected_entry is not None else result
        )
        self.drilldown = display_result
        self._source_labels = {
            summary.source_sha256: f"{document_title(summary)} · {document_period(summary)}" for summary in summaries
        }
        self.model.replace(display_result)
        report = result.report
        labels = self.model.labels
        self.scope.setToolTip(f"Account ID: {result.account.id}")
        through = report.end - timedelta(days=1)
        self.scope.setText(f"{labels[result.account.id]} · {report.start:%b %d, %Y}–{through:%b %d, %Y} · USD")
        count = len(result.entries)
        self.total.setText(
            f"{count} reviewed {'entry' if count == 1 else 'entries'} · "
            f"Net selected account effect {_money(result.total_minor)}"
        )
        self.qualification.setText(
            f"{report.activity_rows_without_full_allocation} imported row(s) pending across all dates "
            "(may include repeats). Source coverage may be incomplete. Opening entries excluded."
        )
        self.report_limits.setText(
            "Active reviewed non-opening entries only; corrections restate the current books. "
            "Positive follows the selected account's natural direction. "
            f"Across the whole profile and all dates, {report.activity_rows_without_full_allocation} activity source "
            f"row(s) from {report.sources_with_incomplete_activity} source(s) lack a full allocation. "
            f"Across this report period and profile, {report.excluded_unreviewed_entries} unreviewed journal "
            f"entry(s) and {report.excluded_opening_entries} opening-entry record(s) were excluded. "
            "Pending rows may include supporting repeats. "
            "These rows do not establish complete spending/income, source capture, coverage or reconciled balances."
        )
        self.stale_note.setText(
            "Reviewed entries changed since the parent summary was loaded. This view shows the current rows; refresh that summary too."
            if self.expected_total_minor is not None and result.total_minor != self.expected_total_minor
            else ""
        )
        if selected_inspection:
            included = selected_entry is not None and any(entry.key == selected_entry.key for entry in result.entries)
            self.total.setText(
                "Selected current reviewed entry · Included in this period's non-opening reviewed activity total"
                if included
                else "Selected entry · Excluded from this period's non-opening reviewed activity total"
            )
            exclusion = getattr(result, "selected_entry_exclusion", None)
            reasons = {
                "inactive": "This entry was corrected, reversed or withdrawn.",
                "unreviewed": "This entry is not reviewed.",
                "opening": "This is an opening entry; its position effect is separate from non-opening activity.",
                "outside_period": "This entry is outside the selected accounting-date period.",
            }
            self.qualification.setText(
                reasons.get(exclusion, "")
                + " Selected entry and its correction history only. Pending activity, account balance and profile coverage are not measured here."
            )
            self.report_limits.setText(
                "The entry's exact stored postings and related correction / withdrawal history are inspectable below. "
                "Entry inspection does not establish an account position; opening effects and in-period activity have different scopes."
            )
            self.stale_note.clear()
        if display_result.entries:
            target = next(
                (index for index, entry in enumerate(display_result.entries) if entry.key == self.focus_entry_key), None
            )
            self.table.selectRow(target if target is not None else 0)
            if self.focus_entry_key and target is None:
                self.stale_note.setText(
                    "The selected activity entry is outside the current reviewed books in this period. These current rows do not replace it. Open its original or inspect its owning correction history."
                )
        else:
            self._selected()
            self.entry_summary.setText("No reviewed entries in this period. Pending evidence is not zero activity.")
            self.details.setPlainText(
                "No active reviewed entries in this account and period. Pending evidence is not zero activity."
            )
            if self.focus_entry_key:
                self.entry_summary.setText(
                    "The selected activity entry is historical or outside the current reviewed books in this period. Open its original or inspect its owning correction history."
                )

    def _open_focus_original(self):
        from parsetrail.gui.original_navigation import navigate_to_original

        if self.focus_entry_key:
            navigate_to_original(
                self,
                (OriginalJournalRequest(self.focus_entry_key, "Selected account activity entry"),),
                profile=self.profile,
                preferences_paths=self.preferences_paths,
            )

    def _tag_selection(self, *_args):
        if self.drilldown is None:
            self.tag_bar.selection(())
            return
        links = {link.derived_observation_id: link.row_id for link in self.drilldown.report.loan_source_links}
        links.update(getattr(self.drilldown, "selected_source_parents", ()))
        row_ids = tuple(
            dict.fromkeys(
                links.get(allocation.observation_id, allocation.observation_id)
                for index in self.table.selectionModel().selectedRows()
                for posting in self.drilldown.entries[index.row()].postings
                for allocation in posting.allocations
            )
        )
        labels = {
            links.get(
                allocation.observation_id, allocation.observation_id
            ): f"{entry.posting_date} · {entry.description} · {self.drilldown.account.name} · Selected account effect {_money(self.drilldown.effect_minor(entry))}"
            for index in self.table.selectionModel().selectedRows()
            for entry in (self.drilldown.entries[index.row()],)
            for posting in entry.postings
            for allocation in posting.allocations
        }
        self.tag_bar.selection(row_ids, labels)

    def _selected(self, *_args):
        self._review_targets = {}
        self.review_source_button.setEnabled(False)
        self.source.clear()
        self.preview.setEnabled(False)
        self.details.clear()
        self.entry_summary.clear()
        index = self.table.currentIndex()
        if self.drilldown is None or not index.isValid() or index.row() >= len(self.drilldown.entries):
            return
        result, entry = self.drilldown, self.drilldown.entries[index.row()]
        accounts = self.model.accounts
        reason = entry.reason if len(entry.reason) <= 180 else entry.reason[:180] + "…"
        self.entry_summary.setText(
            f"{_entry_title(entry, self.model.relationships)} · Accounting date {entry.posting_date}\nSaved reason: {reason}"
        )
        self.entry_summary.setToolTip(entry.reason)
        labels = self.model.labels
        source_rows = self.model.source_rows
        lines = [
            f"Saved posting description: {entry.description}\nAccounting date: {entry.posting_date}; origin: {entry.origin}.",
            f"Review reason: {entry.reason}",
            "Stored posting lines (debits and credits):",
        ]
        if entry.key in self.model.relationships:
            lines.insert(0, "Current transfer relationship: " + self.model.relationships[entry.key][1])
        for posting in entry.postings:
            account = accounts[posting.account_id]
            side = "Debit" if posting.amount_minor > 0 else "Credit"
            lines.append(
                f"  {labels[account.id]} ({account.kind}, ID {account.id}): {side} {_money(abs(posting.amount_minor))}"
            )
        derived_sources = {
            link.derived_observation_id: link
            for link in result.report.loan_source_links
            if link.derived_observation_id is not None
        }
        selected_parents = dict(getattr(result, "selected_source_parents", ()))
        # A multi-account document may support both sides of one transfer. Keep
        # the selected financial account's row ahead of its counterpart.
        source_postings = sorted(entry.postings, key=lambda posting: posting.account_id != result.account.id)
        source_ids = dict.fromkeys(
            (
                derived_sources[a.observation_id].source_sha256
                if a.observation_id in derived_sources
                else source_rows[a.observation_id]
            )
            for p in source_postings
            for a in p.allocations
        )
        for posting in source_postings:
            for allocation in posting.allocations:
                row_id = allocation.observation_id
                if row_id in derived_sources:
                    link = derived_sources[row_id]
                    self._review_targets.setdefault(link.source_sha256, link.row_id)
                elif row_id in source_rows:
                    self._review_targets.setdefault(source_rows[row_id], selected_parents.get(row_id, row_id))
        loan_event = next((event for event in result.report.loan_events if event.event_id == entry.event_id), None)
        if loan_event is not None:
            if loan_event.manifest.bank is not None:
                source_ids[loan_event.manifest.bank.source_sha256] = None
            lines.append(
                (
                    "\nReviewed whole loan payment; "
                    if loan_event.manifest.bank is not None
                    else "\nReviewed lender-side payment; paying-account resolution is tracked separately in Transfers. "
                )
                + "These component facts are provenance, not additional money. "
                f"Reference: {loan_event.reference}; event state: {loan_event.status}."
            )
            for link in result.report.loan_source_links:
                if link.event_id != loan_event.event_id:
                    continue
                source_ids[link.source_sha256] = None
                if link.entry_key == entry.key:
                    self._review_targets[link.source_sha256] = link.row_id
                else:
                    self._review_targets.setdefault(link.source_sha256, link.row_id)
                lines.append(
                    f"  Raw source row {link.row_id}: signed amount {_money(link.raw_amount_minor)}; "
                    f"principal debit {_money(link.principal_minor)}; interest expense {_money(link.interest_minor)}.\n"
                    f"  Source activity date {link.activity_date}; accounting date {link.effective_date} "
                    f"({link.date_provenance}, separately reviewed). Principal-component scope. "
                    f"Captured loan account {link.proof.account_name} (ID {link.account_id}).\n"
                    + (
                        f"  Derived financial observation {link.derived_observation_id} uses printed principal "
                        f"x {link.proof.sign_factor}; it is separate from whole raw payment use."
                        if link.derived_observation_id is not None
                        else "  No principal financial observation/posting: this is an evidenced interest-only component."
                    )
                )
        for source_id in source_ids:
            self.source.addItem(self._source_labels.get(source_id, f"Source {source_id[:16]}…"), source_id)
            self.source.setItemData(self.source.count() - 1, source_id, Qt.ToolTipRole)
        self.preview.setEnabled(bool(source_ids))
        self._update_review_target()
        corrections, retirements = result.entry_history(entry)
        lines.append("\nRelated correction/withdrawal links may be outside this report period:")
        if not corrections and not retirements:
            lines.append("  None identified in this selection.")
        for row in corrections:
            lines.append(
                f"  Correction: {row.reason} (review saved at {row.created_at})\n    {row.original_key} → {row.replacement_key}"
            )
        for row in retirements:
            lines.append(
                f"  Withdrawn: {row.reason} (review saved at {row.created_at})\n    {row.original_key} → {row.reversal_key}"
            )
        related_entries = result.related_entries(entry)
        if related_entries:
            lines.append("\nRelated stored journal records (provenance only; not added to the total above):")
            for related in related_entries:
                lines.append(f"  {related.posting_date.isoformat()}: {related.description}; {related.reason}")
                for posting in related.postings:
                    account = accounts[posting.account_id]
                    side = "Debit" if posting.amount_minor > 0 else "Credit"
                    lines.append(
                        f"    {labels[account.id]} (ID {account.id}): {side} {_money(abs(posting.amount_minor))}"
                    )
        lines.append(f"\nEntry reference: {entry.key}\nEvent reference: {entry.event_id}")
        self.details.setPlainText("\n".join(lines))

    def _update_review_target(self, *_args):
        if hasattr(self, "review_source_button"):
            self.review_source_button.setEnabled(self.source.currentData() in self._review_targets)

    def _original_request(self, index):
        if self.model.result is None:
            return None
        entry = self.model.result.entries[index.row()]
        return OriginalJournalRequest(entry.key, entry.description)

    def _review_source(self):
        source_id = self.source.currentData()
        row_id = self._review_targets.get(source_id)
        if row_id is None:
            return
        # Close the inspection first; the workspace owns guarded navigation and
        # the existing explicit correction/owning-event confirmation workflows.
        self.accept()
        self.source_review_requested.emit(source_id, row_id)

    def _preview(self):
        source_id = self.source.currentData()
        if source_id is None:
            return
        try:
            saved = run_profile_request(
                self, self.profile, StoreCommand("load_import", (source_id,)), preferences_paths=self.preferences_paths
            )
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            QMessageBox.warning(self, "Source preview unavailable", str(exc))
            return
        exec_disposable(EvidencePreview(saved, self))
