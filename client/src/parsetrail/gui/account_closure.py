"""Guided, nonposting financial-account closure with retained source links."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.original_navigation import OriginalDocumentRequest, OriginalNodeRequest, OriginalRowRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.gui.account_overview import account_amount, zero_reference_label
from parsetrail.gui.account_workspace import _ScrollSafeDateEdit
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state, set_status
from parsetrail.gui.original_navigation import navigate_to_original
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.review_activity import ReviewActivity


def _label(text="", parent=None):
    label = QLabel(text, parent)
    label.setWordWrap(True)
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return label


def _day(value=None):
    result = _ScrollSafeDateEdit(QDate(value or date.today()))
    result.setDisplayFormat("yyyy-MM-dd")
    result.setCalendarPopup(True)
    return result


def _offset(value, days):
    return date.fromordinal(max(1, min(date.max.toordinal(), value.toordinal() + days)))


def _table(headers, name):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setAccessibleName(name)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(90)
    return table


def _fill(table, rows):
    table.setRowCount(len(rows))
    for index, row in enumerate(rows):
        for column, text in enumerate(row):
            item = QTableWidgetItem(str(text))
            item.setToolTip(str(text))
            table.setItem(index, column, item)


class AccountClosure(QDialog):
    """One-shot dialog; caller disposes it after saved result is consumed.

    All profile operations run through data-only ProfileJobs. Closing during a
    confirmed write waits for its outcome; ordinary reads can be cancelled.
    """

    FIND, DETAILS, REVIEW = range(3)

    def __init__(self, profile, account_id, parent=None, *, preferences_paths):
        super().__init__(parent)
        self.profile_path, self.account_id = Path(profile), account_id
        self.preferences_paths = preferences_paths
        self.saved = False
        self.snapshot = self.preview = self.search_result = None
        self.selected = {}
        self.candidates = ()
        self._page = 0
        self._no_match = False
        self._setting = False
        self._close_requested = False
        self._date_edited = False
        self._last_step = self.FIND
        self._zero_mode = False
        self.setWindowTitle("Close account")
        self.resize(900, 700)
        self.setMinimumSize(720, 600)
        install_form_styles(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(3)
        self.header = _label("Loading account closure context…", self)
        self.header.setAccessibleName("Account closure scope and latest evidence")
        layout.addWidget(self.header)
        header_actions = QHBoxLayout()
        self.source_button = QPushButton("Show last evidence…", self)
        self.source_button.setEnabled(False)
        self.source_button.clicked.connect(self._open_last_source)
        header_actions.addWidget(self.source_button)
        self.reload_button = QPushButton("Reload current account", self)
        self.reload_button.clicked.connect(self.reload)
        header_actions.addWidget(self.reload_button)
        self.reopen_button = QPushButton("Reopen account…", self)
        self.reopen_button.clicked.connect(self._reopen)
        self.reopen_button.hide()
        header_actions.addWidget(self.reopen_button)
        header_actions.addStretch()
        layout.addLayout(header_actions)
        self.saved_context = _label("", self)
        self.saved_context.hide()
        layout.addWidget(self.saved_context)
        self.tabs = QTabWidget(self)
        install_review_tabs(self.tabs)
        layout.addWidget(self.tabs, 1)
        self._find_page()
        self._details_page()
        self._review_page()
        self.status = _label("", self)
        layout.addWidget(self.status)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        footer = QHBoxLayout()
        self.back = QPushButton("Back", self)
        self.back.clicked.connect(self._back)
        footer.addWidget(self.back)
        footer.addStretch()
        self.cancel = QPushButton("Cancel", self)
        self.cancel.clicked.connect(self.reject)
        footer.addWidget(self.cancel)
        self.next = QPushButton("Continue to closure details", self)
        self.next.clicked.connect(self._next)
        footer.addWidget(self.next)
        self.confirm = QPushButton("Confirm and save closure", self)
        self.confirm.clicked.connect(self._save)
        footer.addWidget(self.confirm)
        layout.addLayout(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.tabs.currentChanged.connect(self._step_changed)
        self._update_buttons()
        self.reload()

    def _find_page(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(3)
        layout.addWidget(
            _label(
                "Find a final payoff or transfer of remaining funds. Select results, then Add selected. Results depend on imported coverage."
            )
        )
        filters = QHBoxLayout()
        filters.addWidget(QLabel("From"))
        self.start = _day()
        filters.addWidget(self.start)
        filters.addWidget(QLabel("Through"))
        self.end = _day()
        filters.addWidget(self.end)
        self.order = QComboBox(page)
        for text, value in (
            ("Suggested", "suggested"),
            ("Closest amount", "closest_amount"),
            ("Closest date", "closest_date"),
        ):
            self.order.addItem(text, value)
        self.order.setAccessibleName("Closure evidence ranking")
        filters.addWidget(self.order)
        layout.addLayout(filters)
        self.search = QLineEdit(page)
        self.search.setMaxLength(500)
        self.search.setPlaceholderText("Filter transaction descriptions")
        self.search.setAccessibleName("Search closure evidence descriptions")
        layout.addWidget(self.search)
        self.results_note = _label("Searching…")
        layout.addWidget(self.results_note)
        self.table = _table(
            ("Date", "Account", "Description", "Amount", "Difference", "Timing"), "Possible account closure evidence"
        )
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setStretchLastSection(False)
        layout.addWidget(self.table, 2)
        row = QHBoxLayout()
        self.previous_page = QPushButton("Previous results")
        self.previous_page.clicked.connect(self._previous_page)
        row.addWidget(self.previous_page)
        self.next_page = QPushButton("Next results")
        self.next_page.clicked.connect(self._next_page)
        row.addWidget(self.next_page)
        row.addStretch()
        self.open_source = QPushButton("Show selected original…")
        self.open_source.clicked.connect(self._open_candidate)
        row.addWidget(self.open_source)
        self.add = QPushButton("Add selected")
        self.add.clicked.connect(self._add_selected)
        row.addWidget(self.add)
        layout.addLayout(row)
        self.selected_table = _table(
            ("Date", "Account", "Amount", "Description"), "Selected closure evidence; retained across searches"
        )
        self.selected_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.selected_table.setMinimumHeight(65)
        self.selected_table.setMaximumHeight(95)
        layout.addWidget(_label("Linked evidence · retained while you search"))
        layout.addWidget(self.selected_table, 1)
        row = QHBoxLayout()
        self.remove = QPushButton("Remove selected links")
        self.remove.clicked.connect(self._remove_selected)
        row.addWidget(self.remove)
        self.open_linked = QPushButton("Show linked original…")
        self.open_linked.clicked.connect(self._open_linked)
        row.addWidget(self.open_linked)
        self.without_match = QPushButton("Continue without matching evidence")
        self.without_match.clicked.connect(self._without_match)
        row.addWidget(self.without_match)
        row.addStretch()
        layout.addLayout(row)
        self.totals = _label("No evidence linked.")
        layout.addWidget(self.totals)
        self.tabs.addTab(page, "1 · Find evidence")
        for field in (self.start, self.end):
            field.dateChanged.connect(self._search_changed)
        self.search.textChanged.connect(self._search_changed)
        self.order.currentIndexChanged.connect(self._search_changed)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.selected_table.itemSelectionChanged.connect(self._update_buttons)

    def _details_page(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(3)
        self.details_intro = _label(
            "Confirm that this account was closed. Linked activity suggests a date; a payoff alone does not prove closure."
        )
        layout.addWidget(self.details_intro)
        self.zero_fact = _label("", page)
        self.zero_fact.hide()
        layout.addWidget(self.zero_fact)
        self.closed_confirmation = QCheckBox("I confirm this account is closed", page)
        self.closed_confirmation.setAccessibleName("Confirm account is closed independently of its zero balance")
        self.closed_confirmation.hide()
        self.closed_confirmation.toggled.connect(self._draft_changed)
        layout.addWidget(self.closed_confirmation)
        form = QFormLayout()
        self.details_form = form
        self.effective_date = _day()
        self.effective_date.setMaximumDate(QDate.currentDate())
        self.effective_date.setAccessibleName("Account closure effective date")
        self.effective_date.dateChanged.connect(self._date_changed)
        self.actual_date_label = QLabel("Actual closure date", page)
        form.addRow(self.actual_date_label, self.effective_date)
        self.date_basis = QComboBox(page)
        for text, value in (
            ("Choose date basis", None),
            ("Inferred from linked activity", "inferred"),
            ("Known date", "known"),
            ("Approximate date", "approximate"),
        ):
            self.date_basis.addItem(text, value)
        self.date_basis.setAccessibleName("Closure date evidence basis")
        self.date_basis.currentIndexChanged.connect(self._draft_changed)
        form.addRow("Date basis", self.date_basis)
        self.remaining = QComboBox(page)
        for text, value in (
            ("Choose remaining balance", None),
            ("Zero remaining (inferred)", "zero"),
            ("Unknown", "unknown"),
        ):
            self.remaining.addItem(text, value)
        self.remaining.setAccessibleName("Remaining tracked balance at closure")
        self.remaining.currentIndexChanged.connect(self._draft_changed)
        self.remaining_label = QLabel("Remaining tracked balance")
        form.addRow(self.remaining_label, self.remaining)
        self.reason = QLineEdit(page)
        self.reason.setMaxLength(500)
        self.reason.setPlaceholderText("Why this account was closed, and how you established the date")
        self.reason.setAccessibleName("Required closure reason")
        self.reason.textChanged.connect(self._draft_changed)
        form.addRow("Reason", self.reason)
        layout.addLayout(form)
        self.zero_status = _label("", page)
        self.zero_status.hide()
        layout.addWidget(self.zero_status)
        self.scope_note = _label(
            "Closure and an inferred terminal balance do not post money or erase reviewed-book residuals."
        )
        layout.addWidget(self.scope_note)
        self.evidence_summary = _label("No linked evidence; provide a known or approximate date.")
        layout.addWidget(self.evidence_summary)
        self.history_heading = _label("Saved closure history", page)
        layout.addWidget(self.history_heading)
        self.history = _table(("Date", "Date basis", "Remaining balance", "Reason"), "Saved account closure history")
        self.history.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(self.history, 1)
        self.zero_empty_space = QWidget(page)
        self.zero_empty_space.hide()
        layout.addWidget(self.zero_empty_space, 1)
        self.tabs.addTab(page, "2 · Closure details")

    def _review_page(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(3)
        self.review_table = _table(("Decision", "Proposed value"), "Proposed account closure changes")
        self.review_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.review_table, 1)
        self.review_notes = _label("A current preview will appear here after the required choices are complete.")
        layout.addWidget(self.review_notes)
        layout.addWidget(
            _label(
                "No transactions will be created or reclassified. Reviewed-book residuals remain visible. Original statements are unchanged."
            )
        )
        self.tabs.addTab(page, "3 · Review and save")

    def reload(self):
        if self.jobs.writing:
            return
        self.preview = None
        self.jobs.submit("snapshot", StoreCommand("account_closure_snapshot", (self.account_id,)))
        self._update_buttons()

    def _search_changed(self, *_args):
        if self._setting or self._zero_mode or self.snapshot is None or self.jobs.writing:
            return
        self._page = 0
        self._search()

    def _search(self):
        if self._zero_mode:
            return
        if self.start.date() > self.end.date():
            self.jobs.cancel_reads()
            self.candidates = ()
            self.search_result = None
            _fill(self.table, ())
            set_status(self.status, "required", "The first search date must be on or before the last search date.")
            self._update_buttons()
            return
        self.candidates = ()
        self.table.clearSelection()
        _fill(self.table, ())
        self.results_note.setText("Searching current source transactions…")
        self.jobs.submit(
            "search",
            StoreCommand(
                "search_account_closure_evidence",
                (self.account_id,),
                {
                    "start": self.start.date().toPython(),
                    "end": self.end.date().toPython(),
                    "description": self.search.text().strip(),
                    "sort_order": self.order.currentData(),
                    "page": self._page,
                    "page_size": 100,
                },
            ),
            delay=150,
        )
        self._update_buttons()

    def _previous_page(self):
        self._page = max(0, self._page - 1)
        self._search()

    def _next_page(self):
        self._page += 1
        self._search()

    def _add_selected(self):
        proposed = dict(self.selected)
        for index in self.table.selectionModel().selectedRows():
            row = self.candidates[index.row()]
            proposed[row.row_id] = row
        if len(proposed) > 200:
            set_status(
                self.status,
                "blocked",
                "A closure can link up to 200 transactions. Remove some links before adding more.",
            )
            return
        self.selected = proposed
        self._no_match = False
        self._selection_changed()

    def _remove_selected(self):
        keys = tuple(self.selected)
        for index in self.selected_table.selectionModel().selectedRows():
            self.selected.pop(keys[index.row()], None)
        self._selection_changed()

    def _selection_changed(self):
        self.preview = None
        set_status(self.status, "neutral", "")
        rows = tuple(self.selected.values())
        _fill(
            self.selected_table,
            [(row.date, row.account_name, _money(row.amount_minor), row.description) for row in rows],
        )
        if rows and not self._date_edited:
            self._setting = True
            self.effective_date.setDate(QDate(max(row.date for row in rows)))
            self.date_basis.setCurrentIndex(self.date_basis.findData("inferred"))
            self._setting = False
        target = (
            abs(self.snapshot.balance_debit_minor)
            if self.snapshot and self.snapshot.balance_debit_minor is not None
            else None
        )
        total = sum(row.amount_minor for row in rows)
        gap = _money(target - abs(total)) if target is not None and rows else "Unknown"
        self.totals.setText(
            f"{len(rows)} linked · Total {_money(total)} · Target {_money(target) if target is not None else 'Unknown'} · Unexplained difference {gap}. No fee or interest is inferred."
        )
        summary = [
            f"{row.date} · {row.account_name} · {_money(row.amount_minor)} · {row.description[:100]}"
            for row in rows[:3]
        ]
        if len(rows) > 3:
            summary.append(f"{len(rows) - 3} more linked transactions; inspect all links in Find evidence.")
        self.evidence_summary.setText(
            "\n".join(summary) or "No linked evidence. Choose a known or approximate closure date."
        )
        self._update_buttons()

    def _without_match(self):
        if self.selected:
            set_status(self.status, "blocked", "Remove the selected links before continuing without matching evidence.")
            return
        self._no_match = True
        if self.date_basis.currentData() == "inferred":
            self.date_basis.setCurrentIndex(0)
        self.tabs.setCurrentIndex(self.DETAILS)

    def _date_changed(self, *_args):
        if not self._setting:
            self._date_edited = True
        self._draft_changed()

    def _draft_changed(self, *_args):
        if not self._setting:
            self.preview = None
        self._update_buttons()

    def _valid_details(self):
        if self._zero_mode:
            return bool(
                self.closed_confirmation.isChecked()
                and self.reason.text().strip()
                and self.date_basis.currentData() in {"known", "approximate", "unknown"}
                and self.snapshot.zero_reference is not None
            )
        return bool(
            self.reason.text().strip()
            and self.remaining.currentData()
            and self.date_basis.currentData()
            and (self.date_basis.currentData() != "inferred" or self.selected)
        )

    def _step_changed(self, step):
        if self._setting:
            return
        problem = None
        if step >= self.DETAILS and not (self._zero_mode or self.selected or self._no_match):
            problem = "Add matching evidence, or choose Continue without matching evidence."
        elif step == self.REVIEW and not self._valid_details():
            problem = (
                "Confirm the account is closed, choose the actual closure date basis, and enter a reason."
                if self._zero_mode
                else "Choose a date basis and remaining balance, and enter a reason before reviewing."
            )
        if problem:
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self._last_step)
            self.tabs.blockSignals(False)
            set_status(self.status, "required", problem)
            return
        self._last_step = step
        if step == self.REVIEW:
            self._prepare_preview()
        else:
            self.status.clear()
        self._update_buttons()

    def _prepare_preview(self):
        self.preview = None
        _fill(self.review_table, ())
        self.review_notes.setText("Checking current evidence and proposed closure…")
        request = ClosureRequest(
            self.account_id,
            None
            if self._zero_mode and self.date_basis.currentData() == "unknown"
            else self.effective_date.date().toPython(),
            self.date_basis.currentData(),
            "observed_zero" if self._zero_mode else self.remaining.currentData(),
            self.reason.text().strip(),
            () if self._zero_mode else tuple(self.selected),
        )
        self.jobs.submit("preview", StoreCommand("preview_account_closure", (request,)))

    def _next(self):
        self.tabs.setCurrentIndex(min(self.REVIEW, self.tabs.currentIndex() + 1))

    def _back(self):
        self.tabs.setCurrentIndex(max(self.FIND, self.tabs.currentIndex() - 1))

    def _save(self):
        if self.preview is not None and not self.jobs.pending:
            self.jobs.submit("save", StoreCommand("confirm_account_closure", (self.preview,)), write=True)

    def _reopen(self):
        if self.snapshot is None or self.jobs.pending:
            return
        form = QDialog(self)
        form.setWindowTitle("Reopen account")
        layout = QVBoxLayout(form)
        layout.addWidget(
            _label(
                "Record when this account became active again. Prior closure evidence and historical balance observations remain."
            )
        )
        fields = QFormLayout()
        day = _day()
        day.setMaximumDate(QDate.currentDate())
        fields.addRow("Reopening date", day)
        reason = QLineEdit(form)
        reason.setMaxLength(500)
        reason.setMaxLength(500)
        reason.setObjectName("closureReopenReason")
        reason.setAccessibleName("Required reopening reason")
        fields.addRow("Reason", reason)
        layout.addLayout(fields)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, form)
        confirm = buttons.addButton("Confirm reopen", QDialogButtonBox.AcceptRole)
        confirm.setEnabled(False)
        reason.textChanged.connect(lambda value: confirm.setEnabled(bool(value.strip())))
        buttons.accepted.connect(form.accept)
        buttons.rejected.connect(form.reject)
        layout.addWidget(buttons)
        if form.exec() == QDialog.Accepted:
            data = (day.date().toPython(), reason.text().strip())
            self.jobs.submit(
                "reopen",
                StoreCommand(
                    "reopen_account_closure",
                    (self.account_id,),
                    {
                        "effective_date": data[0],
                        "reason": data[1],
                        "expected_basis_sha256": self.snapshot.basis_sha256,
                    },
                ),
                write=True,
            )
        form.deleteLater()

    def _completed(self, key, result):
        if key == "snapshot":
            self._set_snapshot(result)
        elif key == "search":
            self.search_result = result
            self.candidates = result.rows
            _fill(
                self.table,
                [
                    (
                        f"{row.date}" + (" (derived)" if row.date_provenance != "observed" else ""),
                        row.account_name,
                        row.description,
                        _money(row.amount_minor),
                        _money(row.amount_gap_minor) if row.amount_gap_minor is not None else "Unknown",
                        f"{row.days_difference:+} days",
                    )
                    for row in result.rows
                ],
            )
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            start = result.page * result.page_size + 1 if result.rows else 0
            self.results_note.setText(
                result.limit_note
                if not result.complete
                else f"{start}–{start + len(result.rows) - 1 if result.rows else 0} of {result.total_count} results. "
                + result.limit_note
            )
        elif key == "preview":
            self.preview = result
            snap = result.snapshot
            rows = [
                ("Account", snap.account.name),
                ("Actual closure date", result.request.effective_date or "Unknown"),
                ("Date basis", result.request.date_basis),
                ("Scope", snap.tracking_scope.replace("_", " ")),
                ("Last known balance", account_amount(snap.balance_debit_minor, snap.account.kind, snap.currency)),
                (
                    "Balance date / last evidence",
                    f"{snap.balance_date or 'Unknown'} / {snap.last_evidence_date or 'Unknown'}",
                ),
                (
                    "Remaining tracked balance",
                    "Zero — user-inferred" if result.request.balance_choice == "zero" else "Unknown",
                ),
                ("Linked transactions", len(result.selected_evidence)),
                ("Linked total", _money(result.linked_total_minor)),
                ("Unexplained difference", _money(result.gap_minor) if result.gap_minor is not None else "Unknown"),
                (
                    "Reviewed book position",
                    account_amount(snap.position_debit_minor, snap.account.kind, snap.currency),
                ),
                ("Reason", result.request.reason),
            ]
            if result.request.balance_choice == "observed_zero":
                zero = snap.zero_reference
                rows = [
                    ("Account", snap.account.name),
                    ("Account status", "Closed — explicitly confirmed"),
                    ("Actual closure date", result.request.effective_date or "Unknown"),
                    ("Date basis", result.request.date_basis),
                    ("Scope", snap.tracking_scope.replace("_", " ")),
                    (
                        "Existing zero",
                        f"{zero_reference_label(zero)} on {zero.date}",
                    ),
                    ("Balance treatment", "Keep existing zero; no new inferred balance"),
                    (
                        "Reviewed book position",
                        account_amount(snap.position_debit_minor, snap.account.kind, snap.currency),
                    ),
                    ("Reason", result.request.reason),
                ]
                if result.request.effective_date is None:
                    rows.insert(4, ("Closed status known by", result.status_as_of))
            _fill(self.review_table, rows)
            self.review_notes.setText(
                "\n".join(result.notes) or "Ready to record this reviewed closure. No accounting entries will change."
            )
            set_status(self.status, "ready", "Review the proposed closure, then confirm once to save.")
        elif key in ("save", "reopen"):
            self.saved = True
            self.jobs.close()
            self.accept()
            return
        self._update_buttons()

    def _set_snapshot(self, snapshot):
        initial = self.snapshot is None
        self.snapshot = snapshot
        account = snapshot.account
        current = snapshot.current
        self._configure_zero_path(snapshot)
        self.header.setText(
            f"{account.name} · {account.kind} · {snapshot.tracking_scope.replace('_', ' ')}\nLast evidence: {snapshot.last_evidence_date or 'Unknown'} · Last known balance: {account_amount(snapshot.balance_debit_minor, account.kind, snapshot.currency)} at {snapshot.balance_date or 'Unknown date'}"
        )
        reference = snapshot.zero_reference.reference if self._zero_mode else snapshot.balance_reference
        self.source_button.setText("Show zero reference…" if self._zero_mode else "Show last evidence…")
        self.source_button.setEnabled(bool(reference and (reference.source_sha256 or reference.value_id)))
        self.reopen_button.setVisible(bool(snapshot.lifecycle and snapshot.lifecycle.state == "closed"))
        self.saved_context.setVisible(bool(current or snapshot.attention))
        self.saved_context.setText(
            (
                f"Saved closure: {current.effective_date or 'date unknown'}"
                + (f" · {current.date_basis}" if current.effective_date else "")
                + ". Editing creates a retained correction.\n"
                if current
                else ""
            )
            + "\n".join(snapshot.attention)
        )
        if snapshot.attention:
            set_status(self.saved_context, "blocked", self.saved_context.text())
        _fill(
            self.history,
            [
                (row.effective_date or "Unknown", row.date_basis, row.balance_choice.replace("_", " "), row.reason)
                for row in snapshot.history
            ],
        )
        principal = snapshot.tracking_scope == "principal_component"
        self.remaining_label.setText("Remaining principal" if principal else "Remaining tracked balance")
        self.scope_note.setText(
            "Only principal is tracked; accrued interest and other components are not assessed. "
            if principal
            else "Only the cash component is tracked; other holdings are not assessed. "
            if snapshot.tracking_scope == "cash_component"
            else ""
        )
        self.scope_note.setText(
            self.scope_note.text()
            + (
                "The existing zero stays on its observation date. No new balance or journal is created."
                if self._zero_mode
                else "Closure and an inferred terminal balance do not post money or erase reviewed-book residuals."
            )
        )
        self._setting = True
        if initial:
            reference_day = snapshot.last_evidence_date or date.today()
            self.start.setDate(QDate(_offset(reference_day, -7)))
            self.end.setDate(QDate(_offset(reference_day, 60)))
            self.effective_date.setDate(QDate(min(reference_day, date.today())))
            if current:
                self.selected = {row.row_id: row for row in current.evidence}
                self._no_match = not bool(self.selected)
                if current.effective_date is not None:
                    self.effective_date.setDate(QDate(current.effective_date))
                self._date_edited = True
                self.date_basis.setCurrentIndex(self.date_basis.findData(current.date_basis))
                self.remaining.setCurrentIndex(self.remaining.findData(current.balance_choice))
                self.reason.setText(current.reason)
        self._setting = False
        if self._zero_mode:
            self._update_buttons()
        else:
            self._selection_changed()
            self._search()

    def _configure_zero_path(self, snapshot):
        previous = self._zero_mode
        self._zero_mode = bool(
            snapshot.zero_reference is not None
            and not self.selected
            and (snapshot.current is None or snapshot.current.balance_choice == "observed_zero")
        )
        old_setting, self._setting = self._setting, True
        self.tabs.blockSignals(True)
        try:
            if previous != self._zero_mode:
                choice = self.date_basis.currentData()
                self.date_basis.clear()
                self.date_basis.addItem("Choose date basis", None)
                if not self._zero_mode:
                    self.date_basis.addItem("Inferred from linked activity", "inferred")
                self.date_basis.addItem("Known date", "known")
                self.date_basis.addItem("Approximate date", "approximate")
                if self._zero_mode:
                    self.date_basis.addItem("Unknown actual closure date", "unknown")
                self.date_basis.setCurrentIndex(max(0, self.date_basis.findData(choice)))
            self.tabs.setTabVisible(self.FIND, not self._zero_mode)
            self.tabs.setTabText(self.DETAILS, "1 · Closure details" if self._zero_mode else "2 · Closure details")
            self.tabs.setTabText(self.REVIEW, "2 · Review and save" if self._zero_mode else "3 · Review and save")
            if self._zero_mode:
                if self.tabs.currentIndex() == self.FIND:
                    self.tabs.setCurrentIndex(self.DETAILS)
                self._last_step = self.tabs.currentIndex()
            elif previous and not self._zero_mode:
                self.tabs.setCurrentIndex(self.FIND)
                self._last_step = self.FIND
        finally:
            self.tabs.blockSignals(False)
            self._setting = old_setting
        self.zero_fact.setVisible(self._zero_mode)
        self.closed_confirmation.setVisible(self._zero_mode)
        self.remaining.setVisible(not self._zero_mode)
        self.remaining_label.setVisible(not self._zero_mode)
        self.evidence_summary.setVisible(not self._zero_mode)
        history_visible = not self._zero_mode or bool(snapshot.history)
        self.history.setVisible(history_visible)
        self.history_heading.setVisible(history_visible)
        self.zero_empty_space.setVisible(not history_visible)
        self.details_intro.setText(
            "This account already has a supported zero balance. No payoff search is needed. A zero balance does not establish that the account was closed."
            if self._zero_mode
            else "Confirm that this account was closed. Linked activity suggests a date; a payoff alone does not prove closure."
        )
        if self._zero_mode:
            zero = snapshot.zero_reference
            adjective = zero_reference_label(zero)
            self.zero_fact.setText(f"{adjective} on {zero.date} · {zero.tracking_scope.replace('_', ' ')}")
            if zero.origin == "structured":
                self.zero_fact.setText(
                    f"{adjective}: {snapshot.currency} 0.00 on {zero.date}. Actual closure date is separate."
                )
            self.reason.setPlaceholderText("Why you know the account is closed; the actual date may be unknown")

    def _update_buttons(self):
        pending = hasattr(self, "jobs") and self.jobs.pending
        writing = hasattr(self, "jobs") and self.jobs.writing
        step = self.tabs.currentIndex()
        unknown_date = self._zero_mode and self.date_basis.currentData() == "unknown"
        self.effective_date.setVisible(not unknown_date)
        self.actual_date_label.setVisible(not unknown_date)
        self.zero_status.setVisible(self._zero_mode)
        self.zero_status.setText(
            "The actual closure date will remain unknown. Closed status is recorded as known by the review date; no historical closure date is invented."
            if unknown_date
            else "Choose the actual closure date independently of the zero observation date."
        )
        self.back.setEnabled(not writing and step > (self.DETAILS if self._zero_mode else self.FIND))
        self.next.setVisible(step < self.REVIEW)
        self.next.setText("Continue to closure details" if step == self.FIND else "Review closure")
        self.next.setEnabled(
            not writing
            and self.snapshot is not None
            and (self._zero_mode or bool(self.selected) or self._no_match)
            and (step != self.DETAILS or self._valid_details())
        )
        self.confirm.setVisible(step == self.REVIEW)
        self.confirm.setEnabled(self.preview is not None and not pending)
        set_field_state(self.confirm, "ready" if self.preview else "blocked")
        set_field_state(self.next, "ready" if self.next.isEnabled() else "blocked")
        for field in (self.reason, self.date_basis, self.remaining):
            valid = bool(field.text().strip()) if field is self.reason else field.currentData() is not None
            if field is self.remaining and self._zero_mode:
                valid = True
            if field is self.date_basis and field.currentData() == "inferred" and not self.selected:
                valid = False
            set_field_state(field, "ready" if valid else "required")
        self.tabs.setEnabled(not writing and self.snapshot is not None)
        self.reload_button.setEnabled(not pending)
        self.reopen_button.setEnabled(not pending)
        self.add.setEnabled(not pending and bool(self.table.selectionModel().selectedRows()))
        self.open_source.setEnabled(not writing and bool(self.table.selectionModel().selectedRows()))
        self.remove.setEnabled(not writing and bool(self.selected_table.selectionModel().selectedRows()))
        self.open_linked.setEnabled(not writing and bool(self.selected_table.selectionModel().selectedRows()))
        self.without_match.setEnabled(not writing and self.snapshot is not None and not self.selected)
        self.previous_page.setEnabled(not pending and self._page > 0)
        self.next_page.setEnabled(
            not pending
            and bool(
                self.search_result
                and (self._page + 1) * self.search_result.page_size < self.search_result.total_count
                and self.search_result.complete
            )
        )

    def _busy(self, pending):
        self.activity.set_message(
            "Saving confirmed account closure…"
            if self.jobs.writing
            else "Reading current account evidence…"
            if pending
            else ""
        )
        self._update_buttons()

    def _failed(self, key, error):
        self.preview = None
        explanations = {
            "account_closure_terminal_value_conflict": "A saved nonzero balance already exists on this closure date. Review that dated value, choose another closure date, or leave the remaining balance unknown.",
            "account_closure_evidence_unavailable": "Some linked evidence changed or no longer belongs to another eligible account. Reload, inspect your links and review again.",
            "account_closure_evidence_direction": "A linked transaction moves in the wrong direction for the last known balance. Review the selected links.",
            "account_closure_future_evidence": "Linked evidence includes a future transaction. Remove it or review its date before closing the account.",
            "account_closure_changed_since_preview": "The account changed after this preview. Your draft is retained; reload and review the current proposal before saving.",
            "account_lifecycle_date_order": "The reopening or closure date precedes the prior lifecycle event. Review the date and retained history.",
        }
        text = explanations.get(str(error)) or (
            "Closure was not confirmed. Your draft is retained; reload current account and review again."
            if key in ("save", "reopen")
            else "Could not load current evidence. Your draft is retained; reload and retry."
        )
        set_status(self.status, "blocked", text)
        self.status.setToolTip(str(error))
        self._update_buttons()
        if self._close_requested:
            self.reject()

    def _open_candidate(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = self.candidates[rows[0].row()]
        self._open_evidence(row)

    def _open_linked(self):
        rows = self.selected_table.selectionModel().selectedRows()
        if rows:
            self._open_evidence(tuple(self.selected.values())[rows[0].row()])

    def _open_evidence(self, row):
        navigate_to_original(
            self,
            (OriginalRowRequest(row.row_id, row.source_sha256, "Account closure supporting activity"),),
            profile=self.profile_path,
            preferences_paths=self.preferences_paths,
        )

    def _open_last_source(self):
        reference = (
            self.snapshot.zero_reference.reference
            if self.snapshot and self._zero_mode
            else self.snapshot.balance_reference
            if self.snapshot
            else None
        )
        if reference and reference.source_sha256:
            if getattr(reference, "structured_node_reference", None):
                from parsetrail.core.evidence_reference import decode_source_allocation

                request = OriginalNodeRequest(
                    decode_source_allocation(reference.structured_node_reference), "Observed portfolio balance"
                )
            else:
                request = OriginalDocumentRequest(reference.source_sha256, "Last account balance before closure")
            navigate_to_original(
                self,
                (request,),
                profile=self.profile_path,
                preferences_paths=self.preferences_paths,
            )
        elif reference and reference.value_id:
            from parsetrail.gui.account_anchors import AccountAnchors

            view = AccountAnchors(
                self.profile_path,
                self.account_id,
                self,
                initial_tab="values",
                focus_value_id=reference.value_id,
                preferences_paths=self.preferences_paths,
            )
            try:
                view.exec()
            finally:
                view.deleteLater()
            self.reload()

    def reject(self):
        if self.jobs.writing:
            self._close_requested = True
            self.status.setText("Finishing the confirmed save before closing…")
            return
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_requested = True
            event.ignore()
            return
        super().closeEvent(event)
