"""Source-focused loan landing; the existing loan service owns every financial decision."""

import sqlite3
from weakref import ref

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.loan_automation import AUTOMATIC_REASON
from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.evidence_preview import _money, preview_saved_source
from parsetrail.gui.form_state import install_form_styles, set_field_state
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.loan_payment_review import REASONS, LoanPaymentReview
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs


class _LoanItem(QTableWidgetItem):
    def __lt__(self, other):
        return self.data(Qt.UserRole + 1) < other.data(Qt.UserRole + 1)


class _LoanNavigation:
    def __init__(self, owner):
        self._owner = ref(owner)

    def reveal_row(self, row_id):
        owner = self._owner()
        if owner is not None:
            owner._selected_after_read = row_id
            if owner.resolution is not None and owner.resolution.focus_row_id != row_id:
                owner.pages.setCurrentWidget(owner.hub)
                owner.resolution_visibility_changed.emit(False)
            return owner._select_row(row_id)
        return False

    def current(self):
        owner = self._owner()
        return owner._current() if owner is not None else None


class LoanDocumentReview(QWidget):
    """A reusable, read-only source landing with an explicit whole-payment action."""

    changed = Signal()
    initial_posted = Signal(str)
    transfers_requested = Signal(str)
    import_requested = Signal()
    busy_changed = Signal(bool)
    resolution_visibility_changed = Signal(bool)
    preferences_changed = Signal()

    def __init__(self, workspace, source_sha256, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace, self.source_sha256 = workspace, source_sha256
        self.rows, self.snapshot = (), None
        self._events = {}
        self.resolution_states = {}
        self.origination_rows = {}
        self.origination_events = {}
        self.activity_kinds = {}
        self.source_parser_id = ""
        self.resolution_row_ids = frozenset()
        self.resolution_unresolved_row_ids = frozenset()
        self.resolution_attention_row_ids = frozenset()
        self.resolution_review_states = {}
        self.notice_reviews = {}
        self.notice_row_ids = frozenset()
        self.resolution = None
        self.loan_setups = ()
        self._selected_after_read = None
        self.navigation = _LoanNavigation(self)
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        shell.addWidget(self.pages)
        self.hub = QWidget()
        self.pages.addWidget(self.hub)
        layout = QVBoxLayout(self.hub)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        title = QLabel("Loan activity")
        title.setStyleSheet("font-weight: 600; font-size: 16px")
        layout.addWidget(title)
        self.scope = QLabel()
        self.scope.setTextFormat(Qt.PlainText)
        self.scope.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.scope.setWordWrap(True)
        layout.addWidget(self.scope)
        self.explanation = QLabel(
            "Review origination or payment evidence. Payments can post now and be matched to the paying account later in Transfers."
        )
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        browse = QHBoxLayout()
        self.kind_filter = QComboBox()
        self.kind_filter.setAccessibleName("Loan activity kind filter")
        for label, kind in (
            ("All activity", None),
            ("Payments", "payment"),
            ("Disbursements", "disbursement"),
            ("Capitalization", "capitalization"),
            ("Other", "other"),
        ):
            self.kind_filter.addItem(label, kind)
        self.kind_filter.currentIndexChanged.connect(self._filter_changed)
        browse.addWidget(self.kind_filter)
        self.next_unreviewed = QPushButton("Next unreviewed")
        self.next_unreviewed.setToolTip(
            "Select the next unreviewed source row in visible table order, wrapping to the first; nothing is posted."
        )
        self.next_unreviewed.clicked.connect(self._next_unreviewed)
        browse.addWidget(self.next_unreviewed)
        browse.addStretch()
        layout.addLayout(browse)
        self.status = QLabel("Loading loan evidence…")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.loading = QProgressBar(self)
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setAccessibleName("Loading and checking loan evidence")
        self.loading.hide()
        layout.addWidget(self.loading)
        self.setup_card = QGroupBox("Loan setup")
        setup_layout = QVBoxLayout(self.setup_card)
        self.setup_facts = QLabel()
        self.setup_facts.setTextFormat(Qt.PlainText)
        self.setup_facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setup_facts.setWordWrap(True)
        setup_layout.addWidget(self.setup_facts)
        self.setup_action = QPushButton("Find funding transaction…")
        self.setup_action.clicked.connect(self._review_setup)
        setup_layout.addWidget(self.setup_action)
        self.setup_card.hide()
        layout.addWidget(self.setup_card)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(("Activity date", "Description", "Source total", "Review state"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.model().layoutChanged.connect(self._filter_changed)
        install_original_navigation(self.table, self, self._original_request, profile=workspace.profile_path)
        self.table.itemSelectionChanged.connect(self._selected)
        layout.addWidget(self.table, 1)
        self.empty_space = QWidget()
        layout.addWidget(self.empty_space, 1)
        self.empty_space.hide()
        self.components = QLabel()
        self.components.setWordWrap(True)
        self.components.setTextFormat(Qt.PlainText)
        self.components.setStyleSheet("font-weight: 600")
        layout.addWidget(self.components)
        limits = QLabel(
            "Principal-only loan scope · an unknown opening stays unknown. Component arithmetic does not establish complete statement capture or reconciliation."
        )
        limits.setWordWrap(True)
        layout.addWidget(limits)
        actions = QHBoxLayout()
        self.action_button = QPushButton("Review loan payment…")
        self.action_button.clicked.connect(self._review_payment)
        actions.addWidget(self.action_button)
        self.exact_button = QPushButton("Exact review…")
        self.exact_button.clicked.connect(self._review_exact)
        self.exact_button.hide()
        self.source_button = QPushButton("View source evidence…")
        self.source_button.clicked.connect(self._open_source)
        actions.addWidget(self.source_button)
        self.transfers_button = QPushButton("Resolve in Transfers…")
        self.transfers_button.clicked.connect(self._resolve_transfer)
        self.transfers_button.hide()
        actions.addWidget(self.transfers_button)
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self.refresh)
        actions.addWidget(reload_button)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addWidget(self.exact_button, 0, Qt.AlignLeft)
        self.refresh()

    def _original_request(self, index):
        row = self._row_at(index.row())
        return (
            OriginalRowRequest(row.row_id, row.source_sha256, str(row.description or "Source transaction"))
            if row
            else None
        )

    @property
    def review_pending(self):
        return self.jobs.pending or self.resolution is not None and self.resolution.review_pending

    @property
    def has_unsaved_draft(self):
        return self.resolution is not None and self.resolution.has_unsaved_draft

    @property
    def review_writing(self):
        return self.jobs.writing or self.resolution is not None and self.resolution.jobs.writing

    def request_cancel(self):
        if self.resolution is not None and not self.resolution.request_cancel():
            return False
        return self.jobs.close()

    def refresh_preserving_draft(self):
        if self.resolution is not None:
            if self.resolution.jobs.writing:
                return
            self.resolution.refresh_preserving_draft()
        self.refresh()

    def refresh(self):
        self._resolution_next_current = False
        current = self._current()
        if self._selected_after_read is None and current is not None:
            self._selected_after_read = current.row_id
        source, preferences = self.source_sha256, self.workspace.preferences()
        self.status.setText("Checking loan activity and initial setup…")

        read = StoreCommand("loan_document_snapshot", (preferences,), {"source_sha256": source})

        self.jobs.submit("loan_document", read)

    def _loaded(self, _key, result):
        if result is None:
            return
        self._resolution_next_current = True
        snapshot, origination, setup = result.loan, result.origination, result.setup
        self.activity_kinds = dict(result.activity_kinds)
        self.source_parser_id = result.source_parser_id
        self.resolution_row_ids = frozenset(result.resolution_row_ids)
        self.resolution_unresolved_row_ids = frozenset(result.resolution_unresolved_row_ids)
        self.resolution_attention_row_ids = frozenset(result.resolution_attention_row_ids)
        self.resolution_review_states = dict(result.resolution_review_states)
        self.notice_reviews = {review.row_id: review for review in result.notice_reviews}
        self.notice_row_ids = frozenset(result.notice_row_ids)
        names = tuple(dict.fromkeys(row.account_name or "Unassigned loan" for row in snapshot.components))
        source = "MOHELA activity export" if result.source_parser_id.startswith("mohela_") else "Loan statement"
        span = (
            f"Activity span {result.activity_start} to {result.activity_end} ({result.activity_range_provenance})"
            if result.activity_start and result.activity_end
            else "Activity span unknown"
        )
        self.scope.setText(f"{source} · {', '.join(names)}\n{span} · principal-only scope")
        self.resolution_states = dict(result.resolution_states)
        self.loan_setups = setup.rows
        self.setup_card.setVisible(bool(self.loan_setups))
        if self.loan_setups:
            row = self.loan_setups[0]
            from parsetrail.gui.loan_funding_review import blocker_text

            self.setup_facts.setText(
                f"{row.account_name} · account ending {row.source_identity[-4:]}\n"
                f"Statement principal balance {_money(row.balance_minor)} · as of {row.balance_as_of}\n"
                + (
                    f"Borrowing reviewed · accounting date {row.accounting_date}. Legal origination date remains unknown."
                    if row.status == "reviewed"
                    else "Funding review pending · initial borrowing not posted. Find and inspect the bank receipt when ready. "
                    + blocker_text(row.blockers)
                    if not setup.candidates_prepared
                    else "Waiting for funding evidence · initial borrowing not posted. " + blocker_text(row.blockers)
                )
            )
            self.setup_action.setText("View borrowing…" if row.status == "reviewed" else "Find funding transaction…")
            self.setup_action.setEnabled(not self.jobs.pending)
            set_field_state(self.setup_action, "neutral" if row.status == "reviewed" else "ready")
        self.origination_rows = {row.row_id: row for row in origination.rows}
        self.origination_events = {event.row_id: event for event in origination.events if event.status == "active"}
        self.snapshot, self.rows = snapshot, snapshot.components
        self.table.setVisible(bool(self.rows))
        self.empty_space.setVisible(not self.rows)
        self._events = {
            proof.row_id: event
            for event in snapshot.history
            if event.status == "active"
            for proof in event.manifest.components
        }
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            guided_state = self._guided_row_state(row)
            values = (
                row.activity_date or "Unknown",
                row.description or "Description not printed",
                _money(row.amount_minor),
                guided_state
                if guided_state is not None
                else "Zero activity acknowledged · no posting"
                if self._notice_acknowledged(row.row_id)
                else "Reported zero · needs review"
                if row.row_id in self.notice_row_ids
                else self._disbursement_state(row)
                if self._kind(row) == "disbursement"
                else "Unreviewed · amount not quantified"
                if self._kind(row) == "capitalization" and self._zero_capitalization(row)
                else "Unreviewed · capitalization unsupported"
                if self._kind(row) == "capitalization"
                else "Unreviewed · unsupported activity"
                if self._kind(row) == "unsupported"
                else "Posted origination"
                if self._is_origination(row) and row.row_id in self.origination_events
                else "Origination · ready to review"
                if self._is_origination(row)
                else "Automatically posted · counterpart unresolved"
                if self._event(row) is not None
                and self._event(row).reason == AUTOMATIC_REASON
                and self._event_unresolved(self._event(row))
                else "Posted · counterpart unresolved"
                if self._event(row) is not None and self._event_unresolved(self._event(row))
                else "Automatically posted · matched"
                if self._event(row) is not None and self._event(row).reason == AUTOMATIC_REASON
                else "Posted · matched"
                if self._event(row) is not None
                else "Ready for payment review"
                if row.eligible
                else "Review accounting date"
                if set(row.blockers) == {"loan_assumed_date_disabled"}
                else "Needs attention",
            )
            for column, value in enumerate(values):
                item = _LoanItem(value)
                item.setData(Qt.UserRole, row.row_id)
                item.setData(Qt.UserRole + 1, row.amount_minor if column == 2 else value)
                item.setToolTip(value)
                if column == 2:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(index, column, item)
        self.table.setSortingEnabled(True)
        self.table.blockSignals(False)
        self._update_progress()
        self._apply_kind_filter()
        if not self._select_row(self._selected_after_read) and self.rows:
            self._select_first_visible()
        self._selected_after_read = None
        self._selected()

    def _select_row(self, row_id):
        for index in range(self.table.rowCount()):
            if self.table.item(index, 0).data(Qt.UserRole) == row_id:
                if self.table.isRowHidden(index):
                    self.kind_filter.setCurrentIndex(0)
                self.table.selectRow(index)
                self.table.scrollToItem(self.table.item(index, 0))
                return True
        return False

    def _saved(self, row):
        return (
            row.row_id in self.origination_events
            or self._event(row) is not None
            or self._notice_acknowledged(row.row_id)
        )

    def _notice_acknowledged(self, row_id):
        return row_id in self.notice_reviews and self.notice_reviews[row_id].action == "reviewed"

    def _matches_kind(self, row, kind):
        return (
            kind is None
            or self._kind(row) == kind
            or kind == "other"
            and self._kind(row) not in {"payment", "disbursement", "capitalization"}
        )

    def _update_progress(self):
        posted = sum(row.row_id in self.origination_events or self._event(row) is not None for row in self.rows)
        acknowledged = sum(self._notice_acknowledged(row.row_id) for row in self.rows)
        self.explanation.setText(
            f"{len(self.rows)} source rows · {len(self.rows) - posted - acknowledged} unreviewed · {posted} posted"
            + (f" · {acknowledged} acknowledged without posting" if acknowledged else "")
        )
        self.kind_filter.blockSignals(True)
        for index, label in enumerate(("All activity", "Payments", "Disbursements", "Capitalization", "Other")):
            count = sum(self._matches_kind(row, self.kind_filter.itemData(index)) for row in self.rows)
            self.kind_filter.setItemText(index, f"{label} ({count})")
        self.kind_filter.blockSignals(False)

    def _apply_kind_filter(self):
        kind = self.kind_filter.currentData()
        for index in range(self.table.rowCount()):
            row = self._row_at(index)
            self.table.setRowHidden(index, row is None or not self._matches_kind(row, kind))

    def _select_first_visible(self):
        self.table.clearSelection()
        for index in range(self.table.rowCount()):
            if not self.table.isRowHidden(index):
                self.table.selectRow(index)
                return

    def _filter_changed(self, *_args):
        self._apply_kind_filter()
        if self._current() is None:
            self._select_first_visible()
        self._selected()

    def _next_unreviewed(self):
        if self.jobs.pending:
            return
        current = self.table.currentRow()
        size = self.table.rowCount()
        for offset in range(1, size + 1):
            index = (current + offset) % size
            if not self.table.isRowHidden(index) and not self._saved(self._row_at(index)):
                self.table.selectRow(index)
                self.table.scrollToItem(self.table.item(index, 0))
                return

    def _current(self):
        selected = self.table.selectionModel().selectedRows()
        index = selected[0].row() if selected else -1
        return self._row_at(index) if index >= 0 and not self.table.isRowHidden(index) else None

    def _row_at(self, index):
        item = self.table.item(index, 0) if index >= 0 else None
        return next((row for row in self.rows if row.row_id == item.data(Qt.UserRole)), None) if item else None

    def _kind(self, row):
        return self.activity_kinds.get(row.row_id, "unsupported")

    @staticmethod
    def _zero_capitalization(row):
        parts = {part.role: part.amount.minor for part in row.fact.components}
        return row.amount_minor == 0 and all(parts.get(role) == 0 for role in ("principal", "interest", "fee"))

    def _disbursement_state(self, row):
        event = self.origination_events.get(row.row_id)
        if event is None:
            admitted = self.origination_rows.get(row.row_id)
            if admitted is None or admitted.blockers:
                return "Unreviewed · needs evidence review"
            return "Unreviewed · choose destination"
        if event.mode == "expense":
            return "Posted · school-direct expense"
        return (
            "Posted · receipt matched"
            if self.resolution_states.get(event.event_id) == "matched"
            else "Posted · receipt unresolved"
        )

    def _event(self, row):
        return self._events.get(row.row_id)

    def _event_unresolved(self, event):
        return event.manifest.bank is None and self.resolution_states.get(event.event_id) != "matched"

    @staticmethod
    def _is_origination(row):
        return (row.description or "").strip().casefold() == "amount financed"

    def _selected(self):
        self._update_resolution_next()
        row = self._current()
        self.exact_button.setVisible(row is not None and row.row_id in self.resolution_row_ids)
        self.exact_button.setText(
            "Exact full-disbursement review…"
            if row is not None and self._kind(row) == "disbursement"
            else "Exact payment review…"
        )
        self.exact_button.setToolTip(
            "Review one exact destination for the full disbursement. For partial amounts or uncertain evidence, use Resolve loan activity."
            if row is not None and self._kind(row) == "disbursement"
            else "Review an exact payment and its printed components."
        )
        self.exact_button.setEnabled(row is not None and row.account_id is not None and not self.jobs.pending)
        self.action_button.setEnabled(
            row is not None
            and not self.jobs.pending
            and (row.account_id is not None or self._kind(row) in {"capitalization", "unsupported"})
        )
        self.kind_filter.setEnabled(not self.jobs.pending)
        self.next_unreviewed.setEnabled(
            not self.jobs.pending
            and any(
                not self.table.isRowHidden(index) and not self._saved(self._row_at(index))
                for index in range(self.table.rowCount())
            )
        )
        self.action_button.setVisible(bool(self.rows) or not self.loan_setups)
        saved = row is not None and (
            row.row_id in self.origination_events
            if self._kind(row) in {"origination", "disbursement"}
            else self._event(row) is not None
        )
        set_field_state(self.action_button, "ready" if self.action_button.isEnabled() and not saved else "neutral")
        self.transfers_button.setVisible(False)
        if row is None:
            self.components.clear()
            self.status.setText(
                "No source rows match this activity filter. Choose another kind."
                if self.rows
                else "The statement records a loan balance without a dated disbursement. Find its funding evidence above; you can return after importing the bank statement."
                if self.loan_setups
                else "No supported loan activity was captured. Inspect the source evidence."
            )
            return
        proof = row.proof
        kind = self._kind(row)
        if kind in {"disbursement", "capitalization", "unsupported"}:
            parts = {part.role: part.amount for part in row.fact.components}
            details = " · ".join(
                f"{role.title()} {_money(parts[role].minor)}"
                for role in ("principal", "interest", "fee")
                if role in parts
            )
            self.components.setText(
                f"{row.description or 'Loan activity'} · printed total {_money(row.amount_minor)} · {details}"
            )
            if kind == "capitalization":
                if row.row_id in self.notice_row_ids:
                    self.action_button.setText(
                        "View zero acknowledgment…"
                        if self._notice_acknowledged(row.row_id)
                        else "Acknowledge zero activity…"
                    )
                    self.status.setText(
                        "Zero activity acknowledged without posting. View the retained reason/history or reopen for review. Earlier-servicer capitalization remains unverified."
                        if self._notice_acknowledged(row.row_id)
                        else "The imported notice explicitly reports zero principal, interest, fees and total. You can acknowledge the reported zeros without a financial entry; historical capitalization remains unverified."
                    )
                    set_field_state(self.action_button, "neutral" if self._notice_acknowledged(row.row_id) else "ready")
                elif self._zero_capitalization(row):
                    self.action_button.setText("Inspect source evidence…")
                    self.status.setText(
                        "This zero notice needs complete observed components and a supported bound principal account before acknowledgment. Inspect source evidence; historical capitalization remains unverified."
                    )
                else:
                    self.action_button.setText("Inspect source evidence…")
                    self.status.setText(
                        "Unreviewed. Capitalization accounting is outside the supported review shapes. Inspect the printed amounts in source evidence before establishing any principal or interest change."
                    )
            elif kind == "unsupported":
                self.action_button.setText("Inspect source evidence…")
                self.status.setText(
                    "Unreviewed. This activity is outside the supported payment or disbursement shapes. Inspect the source evidence."
                )
            else:
                event = self.origination_events.get(row.row_id)
                self.action_button.setText("View disbursement…" if event else "Review disbursement…")
                if event and event.mode == "expense":
                    self.status.setText(
                        "Posted as a school-direct expense. No bank receipt or Transfers counterpart is expected. Inspect the reviewed category, reference and history."
                    )
                elif event:
                    matched = self.resolution_states.get(event.event_id) == "matched"
                    self.transfers_button.setVisible(True)
                    self.transfers_button.setEnabled(not self.jobs.pending)
                    self.transfers_button.setText("View in Transfers…" if matched else "Resolve in Transfers…")
                    self.status.setText(
                        "Posted borrowing · bank receipt matched."
                        if matched
                        else "Posted borrowing · expected bank receipt unresolved. Match the actual receipt separately in Transfers."
                    )
                elif row.account_id is None:
                    self.status.setText(
                        "Assign this source to a loan-principal account before reviewing the disbursement."
                    )
                elif row.row_id not in self.origination_rows or self.origination_rows[row.row_id].blockers:
                    self.status.setText(
                        "Unreviewed. Disbursement prerequisites are incomplete; inspect the source components, account scope and occurrence review before posting."
                    )
                else:
                    self.status.setText(
                        "Unreviewed. Choose an evidenced school-direct expense or receiving bank account. An unknown destination stays unreviewed."
                    )
                self._guided_entry(row)
            return
        if self._is_origination(row):
            self.components.setText(
                f"Loan origination · amount financed {_money(row.amount_minor)}. This is not a repayment."
            )
            event = self.origination_events.get(row.row_id)
            self.action_button.setText("View loan origination" if event else "Review loan origination…")
            if event:
                destination = next(
                    (account.name for account in self.snapshot.accounts if account.id == event.destination_account_id),
                    "Unknown",
                )
                allocated = event.acquisition_date is not None
                self.transfers_button.setVisible(not allocated)
                self.transfers_button.setEnabled(not self.jobs.pending)
                matched = self.resolution_states.get(event.event_id) == "matched"
                self.transfers_button.setText("View in Transfers…" if matched else "Resolve in Transfers…")
                self.status.setText(
                    f"Posted financing · destination: {destination}. "
                    + (
                        f"Financed principal allocated on {event.acquisition_date}. "
                        if allocated
                        else "Counterpart matched in Transfers. "
                        if matched
                        else "Counterpart unresolved in Transfers. "
                    )
                    + (
                        f"Reviewed acquisition cost {_money(event.acquisition_value_minor)}; valuation estimates stay independent."
                        if event.mode == "acquisition"
                        else "Full acquisition cost remains unknown; valuation estimates stay independent."
                    )
                )
            elif row.account_id is None:
                self.status.setText("Assign the source to a loan-principal account before reviewing its origination.")
            else:
                self.status.setText(
                    "Review the financed principal now. Destination is optional; full acquisition cost remains unknown and asset estimates are independent."
                )
            return
        if proof is not None:
            self.components.setText(
                f"Payment total {_money(proof.gross_minor)} · principal {_money(proof.principal_minor)} · interest {_money(proof.interest_minor)} · Components match total"
            )
        else:
            self.components.setText(
                "Printed component facts are retained; resolve the account or component prerequisites below."
            )
        event = self._event(row)
        self.action_button.setText("View saved payment…" if event else "Review this payment…")
        if event:
            unresolved = self._event_unresolved(event)
            self.transfers_button.setVisible(event.manifest.bank is None)
            self.transfers_button.setText("Resolve in Transfers…" if unresolved else "View in Transfers…")
            self.transfers_button.setEnabled(not self.jobs.pending)
            self.status.setText(
                ("Automatically posted · " if event.reason == AUTOMATIC_REASON else "Posted · ")
                + "paying-account counterpart unresolved. Resolve it later in Transfers."
                if unresolved
                else ("Automatically posted · " if event.reason == AUTOMATIC_REASON else "Posted · ")
                + "matched payment. Inspect its retained evidence or history."
            )
        else:
            messages = [
                REASONS.get(code, "This payment needs further review.")
                for code in row.blockers
                if code != "loan_assumed_date_disabled"
            ]
            messages.append(
                "Review the printed payment and its assumed accounting date. The paying account can be resolved later."
            )
            self.status.setText(" ".join(messages))
        self._guided_entry(row)

    def _guided_entry(self, row):
        if row.row_id not in self.resolution_row_ids:
            return
        self.action_button.setText("Resolve loan activity…")
        event = self.origination_events.get(row.row_id) or self._event(row)
        state = self.resolution_states.get(event.event_id) if event else None
        review = self.resolution_review_states.get(row.row_id)
        if row.row_id in self.resolution_attention_row_ids:
            self.status.setText(
                "New evidence may affect this saved explanation. It remains saved; compare the evidence before keeping or changing the explanation."
            )
        elif review == "associated":
            self.status.setText(
                "Saved related-evidence association. It creates no journal entry or capacity reservation; inspect current amounts and evidence limits in Resolve loan activity."
            )
        elif state == "allocated" and review == "incomplete":
            self.status.setText(
                "Selected loan amount fully allocated · related movements retain an unexplained remainder. View the saved explanation."
            )
        elif state == "allocated":
            self.status.setText(
                "Fully allocated — view the saved explanation and evidence limits. This does not establish complete capture or the full obligation."
            )
        elif state == "partially_allocated":
            self.status.setText(
                "Partially allocated — an unexplained remainder remains. Resolve loan activity to inspect the saved amounts or add newly available evidence."
            )

    def _guided_row_state(self, row):
        if row.row_id in self.resolution_attention_row_ids:
            return "Saved explanation · new evidence"
        return {
            "associated": "Saved association · incomplete",
            "incomplete": "Saved explanation · incomplete",
            "fully_allocated": "Saved explanation · fully allocated",
        }.get(self.resolution_review_states.get(row.row_id))

    def _review_exact(self):
        self._review_payment(exact=True)

    def _open_resolution(self):
        row = self._current()
        if row is None or row.row_id not in self.resolution_row_ids:
            return
        if self.resolution is not None and self.resolution.focus_row_id != row.row_id:
            if self.resolution.has_unsaved_draft:
                from PySide6.QtWidgets import QMessageBox

                if (
                    QMessageBox.question(
                        self,
                        "Change loan activity?",
                        "Discard the current authored draft choices? Saved explanations and source evidence remain.",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
            if not self.resolution.request_cancel():
                return
            if self.resolution.outcome_may_have_changed:
                self.refresh()
                self.changed.emit()
            self.pages.removeWidget(self.resolution)
            self.resolution.deleteLater()
            self.resolution = None
        if self.resolution is None:
            from parsetrail.gui.loan_activity_resolution import LoanActivityResolution

            self.resolution = LoanActivityResolution(self.workspace, row.row_id, self)
            self.pages.addWidget(self.resolution)
            self.resolution.back_requested.connect(self._back_to_hub)
            self.resolution.import_requested.connect(self.import_requested)
            self.resolution.changed.connect(self._resolution_changed)
            self.resolution.next_requested.connect(self._next_resolution)
            self.resolution.busy_changed.connect(self._resolution_busy)
            self.resolution.preferences_changed.connect(self.preferences_changed)
        else:
            self.resolution.refresh_preserving_draft()
        self.pages.setCurrentWidget(self.resolution)
        self._update_resolution_next()
        self.resolution_visibility_changed.emit(True)

    def _resolution_busy(self, _busy):
        self.busy_changed.emit(self.review_pending)

    def _resolution_changed(self):
        self.refresh()
        self.changed.emit()

    def _back_to_hub(self):
        self.pages.setCurrentWidget(self.hub)
        self.resolution_visibility_changed.emit(False)
        if self.resolution is not None and self.resolution.outcome_may_have_changed:
            self.refresh()
            self.changed.emit()

    def _next_resolution_index(self):
        if self.resolution is None or self.jobs.pending or not self._resolution_next_current:
            return None
        focus = self.resolution.focus_row_id
        count = self.table.rowCount()
        current = next((i for i in range(count) if self._row_at(i).row_id == focus), -1)
        for offset in range(1, count + 1):
            index = (current + offset) % count
            row = self._row_at(index)
            if (
                row.row_id != focus
                and not self.table.isRowHidden(index)
                and row.row_id in self.resolution_unresolved_row_ids
            ):
                return index
        return None

    def _update_resolution_next(self):
        if self.resolution is not None:
            self.resolution.set_next_activity_available(
                None
                if self.jobs.pending or not self._resolution_next_current
                else self._next_resolution_index() is not None
            )

    def _next_resolution(self):
        if self.resolution is None or self.jobs.pending or self.resolution.review_pending:
            return
        index = self._next_resolution_index()
        if index is not None:
            self.table.selectRow(index)
            self._open_resolution()
            return
        self.resolution.status.setText(
            "No additional unresolved loan activity is visible in this filter. Return to Loan activity to change the kind filter; evidence limits remain separate."
        )

    def _review_payment(self, _checked=False, *, exact=False):
        row = self._current()
        if row is None or self.jobs.pending or not self.action_button.isEnabled():
            return
        if not exact and row.row_id in self.resolution_row_ids:
            self._open_resolution()
            return
        event = self._event(row)
        if row.row_id in self.notice_row_ids:
            from parsetrail.gui.loan_notice_review import LoanNoticeReview

            dialog = LoanNoticeReview(self.workspace, self.source_sha256, row.row_id, self)
            try:
                dialog.exec()
                changed = dialog.outcome_may_have_changed
            finally:
                dialog.deleteLater()
            if changed:
                self.refresh()
                self.changed.emit()
            return
        if self._kind(row) in {"capitalization", "unsupported"}:
            self._open_source()
            return
        if self._kind(row) == "disbursement":
            from parsetrail.gui.loan_disbursement_review import LoanDisbursementReview

            dialog = LoanDisbursementReview(
                self.workspace, self, source_sha256=self.source_sha256, focus_row_id=row.row_id
            )
            try:
                dialog.exec()
                posted = dialog.initial_posting_succeeded
                saved = dialog.jobs.commit_count > 0 or dialog.outcome_may_have_changed
            finally:
                dialog.deleteLater()
            if saved:
                self.refresh()
                self.changed.emit()
            if posted:
                self.initial_posted.emit(self.source_sha256)
            return
        if self._is_origination(row):
            from parsetrail.gui.loan_origination_review import LoanOriginationReview

            dialog = LoanOriginationReview(
                self.workspace, self, source_sha256=self.source_sha256, focus_row_id=row.row_id
            )
            try:
                dialog.exec()
                posted = dialog.initial_posting_succeeded
                saved = dialog.jobs.commit_count > 0
            finally:
                dialog.deleteLater()
            if saved:
                self.refresh()
                self.changed.emit()
            if posted:
                self.initial_posted.emit(self.source_sha256)
            return
        dialog = LoanPaymentReview(
            self.workspace,
            self,
            event_id=event.event_id if event else None,
            source_sha256=self.source_sha256,
            focus_row_id=row.row_id,
            focused_payment=self.source_parser_id
            in {"mohela_account_history_export", "mohela_detailed_export", "pdf_capitaloneauto_202402"},
        )
        dialog.transfers_requested.connect(self.transfers_requested)
        try:
            dialog.exec()
            posted = dialog.initial_posting_succeeded
            saved = dialog.jobs.commit_count > 0 or dialog.outcome_may_have_changed
        finally:
            dialog.deleteLater()
        if saved:
            self.refresh()
            self.changed.emit()
        if posted:
            self.initial_posted.emit(self.source_sha256)

    def _review_setup(self):
        if self.jobs.pending or not self.loan_setups:
            return
        from parsetrail.gui.loan_funding_review import LoanFundingReview

        dialog = LoanFundingReview(self.workspace, self.loan_setups[0].setup_id, self)
        try:
            dialog.exec()
            posted = dialog.initial_posting_succeeded
            saved = dialog.jobs.commit_count > 0
        finally:
            dialog.deleteLater()
        if saved:
            self.refresh()
            self.changed.emit()
        if posted:
            self.initial_posted.emit(self.source_sha256)

    def _resolve_transfer(self):
        row = self._current()
        if row is not None and not self.jobs.pending:
            self.transfers_requested.emit(row.row_id)

    def _open_source(self):
        try:
            exec_disposable(preview_saved_source(self.workspace.profile_path, self.source_sha256, parent=self))
        except (ProfileFormatError, sqlite3.Error, OSError):
            self.refresh()
            self.status.setText("The saved evidence could not be opened. Reload and inspect it before continuing.")

    def _busy(self, _busy):
        self.loading.setVisible(self.jobs.pending)
        self.setup_action.setEnabled(bool(self.loan_setups) and not self.jobs.pending)
        self._selected()
        if self.jobs.pending:
            self.status.setText("Checking loan activity and initial setup…")
        self.busy_changed.emit(self.review_pending)

    def _failed(self, _key, _error):
        self.rows, self.snapshot = (), None
        self.table.setRowCount(0)
        self.components.clear()
        self.action_button.setEnabled(False)
        self.kind_filter.setEnabled(False)
        self.next_unreviewed.setEnabled(False)
        set_field_state(self.action_button, "neutral")
        self.status.setText("Loan evidence is unavailable. Reload to retry; saved work is unchanged.")
        self.explanation.setText("Source-row counts unavailable · reload to retry")
