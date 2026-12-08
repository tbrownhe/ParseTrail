"""Explicit manual account anchors and nonposting observations over ParseTrail services."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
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
    QLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.cash_movement import cash_account_labels
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.source_values import dated_value_conflicts
from parsetrail.gui.cash_activity_review import _money
from parsetrail.gui.evidence_preview import EvidencePreview, _location
from parsetrail.gui.form_state import install_initial_focus
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.profile_jobs import ProfileJobs

SOURCE_VALUE_REASONS = {
    "source_value_family_unsupported": "This source family has no admitted statement-closing rule. Running activity-export balances are not statement endpoints.",
    "source_value_scope_or_kind_mismatch": "The source closing rule does not match this account's financial kind or tracking scope.",
    "source_value_closing_unavailable": "The closing amount or its source location is unavailable, unknown or assumed.",
    "source_value_date_unavailable": "The statement end date or its source location is unavailable, unknown or assumed.",
}
SIGN_RULES = {
    "debit-signed-1": "Already debit signed: retain the parsed sign; do not invert it again.",
    "positive-owed-negate-1": "Positive printed principal owed: negate to obtain the debit-signed liability value.",
}


def _annotation_details(annotation):
    if annotation is None:
        return "No authored statement-source review recorded; parsed provenance remains separate."
    return (
        f"Authored source review {annotation.revision_id}: closing origin {annotation.closing_origin}; "
        f"opening origin {annotation.opening_origin}; timing {'confirmed' if annotation.timing_confirmed else 'unconfirmed'}; "
        f"posting dates {annotation.posting_dates}.\nReference: {annotation.source_reference}; note: {annotation.note or 'none'}. "
        + f"Section: {annotation.source_identity} ({annotation.source_identity_form}). "
        + "These annotations do not change parsed provenance."
    )


def _parsed_value_details(closing, endpoint):
    return (
        f"Printed closing: {closing.raw if closing and closing.raw is not None else 'not printed'}; "
        f"parsed signed amount: {_money(closing.minor) if closing else 'unavailable'}; "
        f"parsed provenance: {closing.provenance if closing else 'unknown'}.\n"
        f"Closing locations: {', '.join(_location(location) for location in closing.locations) if closing else 'unavailable'}.\n"
        f"Statement end: {endpoint.raw if endpoint and endpoint.raw is not None else 'not printed'}; "
        f"parsed date: {endpoint.iso if endpoint and endpoint.iso else 'unavailable'}; "
        f"date provenance: {endpoint.provenance if endpoint else 'unknown'}.\n"
        f"Date locations: {', '.join(_location(location) for location in endpoint.locations) if endpoint else 'unavailable'}."
    )


def _source_proof_details(proof):
    return (
        f"Source-backed proof: {proof.parser_id}, revision {proof.definition_revision}; "
        f"{proof.financial_kind}, {proof.tracking_scope.replace('_', ' ')}.\n"
        + _parsed_value_details(proof.closing, proof.value_date)
        + f"\nNormalized debit-signed value: {_money(proof.amount_minor)}. Sign rule: {SIGN_RULES[proof.sign_rule]}\n"
        + f"Source: {proof.source_sha256}\nSection: {proof.source_identity} ({proof.source_identity_form})\n"
        + f"Evidence: {proof.evidence_sha256}; definition: {proof.definition_sha256}.\n"
        + "Recorded "
        + _annotation_details(proof.review_annotation)
    )


def _typed_minor(text: str) -> int:
    entered = text.strip()
    if re.fullmatch(r"-?\$?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", entered) is None:
        raise ValueError("Enter an exact USD amount with at most two decimal places.")
    unsigned = entered.lstrip("-").replace("$", "").replace(",", "")
    whole, _separator, fraction = unsigned.partition(".")
    minor = int(whole) * 100 + int(fraction.ljust(2, "0"))
    return -minor if entered.startswith("-") else minor


def _typed_date(text: str) -> date:
    entered = text.strip()
    parsed = date.fromisoformat(entered)
    if parsed.isoformat() != entered:
        raise ValueError("Use a complete YYYY-MM-DD date.")
    return parsed


class _AmountItem(QTableWidgetItem):
    def __init__(self, amount: int):
        super().__init__(_money(amount))
        self.amount = amount
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        return self.amount < other.amount if isinstance(other, _AmountItem) else super().__lt__(other)


class AccountAnchors(QDialog):
    """Prompts own review; the profile service owns eligibility and transactions."""

    def __init__(
        self,
        profile: Path,
        account_id: str | None = None,
        parent=None,
        *,
        initial_tab: str | None = None,
        as_of: date | None = None,
        focus_value_id: int | None = None,
        preferences_paths=None,
    ):
        super().__init__(parent)
        install_initial_focus(self)
        self.profile = profile
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.preferences_paths = self.jobs.preferences_paths
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy_changed)
        self._close_after_job = False
        self._saved_notice = ""
        self._last_failure = ""
        self._requires_edit = self._rendering = False
        self._draft_account_id = None
        self._as_of = as_of
        self._focus_value_id = focus_value_id
        self.snapshot = None
        self.setWindowTitle("account openings, dated values and tracking")
        self.resize(1080, 790)
        layout = QVBoxLayout(self)
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Profile:"))
        self.profile_path = QLineEdit(str(profile))
        self.profile_path.setReadOnly(True)
        self.profile_path.setCursorPosition(0)
        path_row.addWidget(self.profile_path, 1)
        self.reload = QPushButton("Reload saved state")
        self.reload.clicked.connect(self.refresh)
        path_row.addWidget(self.reload)
        layout.addLayout(path_row)
        form = QFormLayout()
        self.account = QComboBox()
        self.account.currentIndexChanged.connect(self.refresh)
        form.addRow("Financial account", self.account)
        self.scope = self._label()
        form.addRow("Reviewed scope / direction", self.scope)
        self.books = self._label()
        form.addRow("Books through selected date" if as_of is not None else "Books through today", self.books)
        layout.addLayout(form)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._opening_tab()
        self._values_tab()
        self._lifecycle_tab()
        self._source_values_tab()
        self.consolidation_history = QPlainTextEdit()
        self.consolidation_history.setReadOnly(True)
        self.consolidation_history.setTabChangesFocus(True)
        self.consolidation_history.setAccessibleName("Combined account records and known statement numbers")
        self.tabs.addTab(self.consolidation_history, "Combined account records")
        self.status = self._label()
        layout.addWidget(self.status)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        requests = [StoreCommand("active_financial_accounts")]
        if account_id is not None:
            requests.append(StoreCommand("canonical_account_id", (account_id,)))
        self.jobs.submit(("accounts", account_id), CompoundCommand("read_set", tuple(requests)))
        self.status.setText("Loading saved accounts...")
        self._update_actions()
        if initial_tab in {"opening", "values", "tracking", "source_values"}:
            self.tabs.setCurrentIndex({"opening": 0, "values": 1, "tracking": 2, "source_values": 3}[initial_tab])

    @staticmethod
    def _label(text=""):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return label

    def _field(self, placeholder, *, required=True):
        field = QLineEdit()
        field.setMaxLength(500)
        field.setPlaceholderText(placeholder)
        if required:
            field.textChanged.connect(self._update_actions)
        return field

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setMinimumHeight(135)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        for column in range(len(headers)):
            table.setColumnWidth(column, 125 if column < 4 else 220)
        return table

    def _panel(self, title, note):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSizeConstraint(QLayout.SetMinimumSize)
        layout.addWidget(self._label(note))
        scroll = QScrollArea(self.tabs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(panel)
        self.tabs.addTab(scroll, title)
        return layout

    def _opening_tab(self):
        layout = self._panel(
            "Opening",
            "A manual opening is an independently reviewed starting point for missing opening information. "
            "It uses opening equity, never income or spending. It cannot skip earlier known activity or explain a later difference. "
            "Printed source review remains available in the workspace's source opening review.",
        )
        self.opening_state = self._label()
        layout.addWidget(self.opening_state)
        self.history_boundary_note = self._label()
        layout.addWidget(self.history_boundary_note)
        form = QFormLayout()
        self.opening_amount = self._field("Exact USD in the account direction shown above; zero must be typed")
        self.opening_date = self._field("Inclusive opening cutoff: YYYY-MM-DD")
        self.opening_reference = self._field(
            "Required: independent information/reference; this is not printed source evidence"
        )
        self.opening_reason = self._field("Required reason for establishment, correction or withdrawal")
        for label, field in (
            ("Manual amount", self.opening_amount),
            ("Opening cutoff", self.opening_date),
            ("Manual reference", self.opening_reference),
            ("Action reason", self.opening_reason),
        ):
            form.addRow(label, field)
        self.opening_ack = QCheckBox("I reviewed this account's financial kind, tracking scope and opening information")
        self.opening_ack.toggled.connect(self._update_actions)
        form.addRow("Explicit review", self.opening_ack)
        layout.addLayout(form)
        actions = QHBoxLayout()
        self.opening_save = QPushButton("Confirm manual opening")
        self.opening_save.clicked.connect(self._save_opening)
        self.opening_withdraw = QPushButton("Withdraw saved opening")
        self.opening_withdraw.clicked.connect(self._withdraw_opening)
        actions.addWidget(self.opening_save)
        actions.addWidget(self.opening_withdraw)
        layout.addLayout(actions)
        self.opening_history = self._table(("Revision", "Amount", "Cutoff", "Origin / state", "Scope", "Reason"))
        layout.addWidget(self.opening_history, 1)
        self.opening_details = QPlainTextEdit()
        self.opening_details.setReadOnly(True)
        self.opening_details.setPlaceholderText(
            "Select an opening revision to inspect its origin, reason and journal references."
        )
        self.opening_details.setMaximumHeight(95)
        layout.addWidget(self.opening_details)
        self.opening_history.itemSelectionChanged.connect(self._opening_selected)

    def _values_tab(self):
        layout = self._panel(
            "Dated values",
            "Statement and manual account observations share retained history here. Tangible asset estimates and annual change are managed separately. "
            "This form always records a new manual-origin fact, including an explicit "
            "manual correction of a source point. Values do not replace openings, fill missing activity or establish settlement. "
            "A final zero leaves residual or unknown books visible.",
        )
        self.tangible_value_notice = self._label()
        self.tangible_value_notice.hide()
        layout.addWidget(self.tangible_value_notice)
        self.tangible_value_button = QPushButton("Value / annual change…")
        self.tangible_value_button.setAccessibleName("Selected tangible asset value and annual change")
        self.tangible_value_button.clicked.connect(self._review_tangible_value)
        self.tangible_value_button.hide()
        layout.addWidget(self.tangible_value_button)
        self.value_state = self._label()
        layout.addWidget(self.value_state)
        self.value_timing_notice = self._label()
        self.value_timing_notice.setAccessibleName("Balance reference date and amount guidance")
        layout.addWidget(self.value_timing_notice)
        form = QFormLayout()
        self.value_target = QComboBox()
        self.value_target.currentIndexChanged.connect(self._value_target_changed)
        form.addRow("Observation to record", self.value_target)
        self.value_origin_notice = self._label("New observation origin: manual.")
        form.addRow("Origin", self.value_origin_notice)
        self.value_amount = self._field("Exact USD in the account direction shown above; zero must be typed")
        self.value_date = self._field("Observation date: YYYY-MM-DD")
        self.value_date_label = QLabel("Value date")
        self.value_date_label.setBuddy(self.value_date)
        self.value_reference = self._field("Required independent reference")
        self.value_reason = self._field("Required observation/correction reason")
        for label, field in (
            ("Manual amount", self.value_amount),
            (self.value_date_label, self.value_date),
            ("Manual reference", self.value_reference),
            ("Reason", self.value_reason),
        ):
            form.addRow(label, field)
        self.value_ack = QCheckBox("I reviewed this account's financial kind, tracking scope and manual observation")
        self.value_ack.toggled.connect(self._update_actions)
        form.addRow("Explicit review", self.value_ack)
        self.value_allow_conflict = QCheckBox(
            "Keep an additional different value at this date as an explicit unresolved conflict"
        )
        self.value_allow_conflict.toggled.connect(self._update_actions)
        form.addRow("Selected-date conflict", self.value_allow_conflict)
        layout.addLayout(form)
        self.value_conflict_note = self._label()
        layout.addWidget(self.value_conflict_note)
        self.value_save = QPushButton("Record manual dated value (no posting)")
        self.value_save.clicked.connect(self._save_value)
        layout.addWidget(self.value_save)
        self.value_history = self._table(
            ("Value ID", "Date", "Natural amount", "Scope", "State", "Reference", "Reason", "Origin")
        )
        self.value_history.setSortingEnabled(True)
        self.value_history.itemSelectionChanged.connect(self._value_selected)
        layout.addWidget(self.value_history, 1)
        self.value_details = QPlainTextEdit()
        self.value_details.setReadOnly(True)
        self.value_details.setPlaceholderText(
            "Select an observation to inspect its manual origin, full reference and correction history."
        )
        self.value_details.setMaximumHeight(85)
        layout.addWidget(self.value_details)
        withdraw_row = QHBoxLayout()
        self.value_withdraw_reason = self._field(
            "Required reason to withdraw the selected active manual/source point to unknown"
        )
        withdraw_row.addWidget(self.value_withdraw_reason, 1)
        self.value_withdraw = QPushButton("Withdraw selected dated value")
        self.value_withdraw.clicked.connect(self._withdraw_value)
        withdraw_row.addWidget(self.value_withdraw)
        layout.addLayout(withdraw_row)

    def _source_values_tab(self):
        layout = self._panel(
            "Source values",
            "Review a supported immutable statement closing as a nonposting dated fact. Amount and date cannot be overridden here. "
            "Printed/derived provenance and authored source-review annotations remain separate. Capture, arithmetic, reconciliation and complete activity are separate qualifications.",
        )
        self.source_table = self._table(
            (
                "End date",
                "Parser / section",
                "Printed closing",
                "Normalized debit",
                "Natural value / owed",
                "Scope",
                "Eligibility",
            )
        )
        for column, width in enumerate((110, 190, 145, 145, 150, 160, 280)):
            self.source_table.setColumnWidth(column, width)
        self.source_table.itemSelectionChanged.connect(self._source_selected)
        layout.addWidget(self.source_table, 1)
        self.source_details = QPlainTextEdit()
        self.source_details.setReadOnly(True)
        self.source_details.setMaximumHeight(165)
        layout.addWidget(self.source_details, 1)
        form = QFormLayout()
        self.source_target = QComboBox()
        self.source_target.currentIndexChanged.connect(self._update_actions)
        form.addRow("Record / correct", self.source_target)
        self.source_reference = self._field(
            "Required review reference; separate from the immutable printed source locations"
        )
        self.source_reason = self._field("Required source-closing review/correction reason")
        form.addRow("Review reference", self.source_reference)
        form.addRow("Reason", self.source_reason)
        self.source_ack = QCheckBox(
            "I inspected the raw closing, finite sign rule, date, financial kind and tracking scope"
        )
        self.source_ack.toggled.connect(self._update_actions)
        form.addRow("Explicit review", self.source_ack)
        self.source_allow_conflict = QCheckBox(
            "Keep an additional different value at this date as an explicit unresolved conflict"
        )
        self.source_allow_conflict.toggled.connect(self._update_actions)
        form.addRow("Selected-date conflict", self.source_allow_conflict)
        layout.addLayout(form)
        self.source_conflict_note = self._label()
        layout.addWidget(self.source_conflict_note)
        self.source_blockers = self._label()
        layout.addWidget(self.source_blockers)
        actions = QHBoxLayout()
        self.source_preview = QPushButton("Open immutable source evidence")
        self.source_preview.clicked.connect(self._preview_source_value)
        actions.addWidget(self.source_preview)
        self.source_save = QPushButton("Record reviewed source closing (no posting)")
        self.source_save.clicked.connect(self._save_source_value)
        actions.addWidget(self.source_save)
        layout.addLayout(actions)

    def _lifecycle_tab(self):
        layout = self._panel(
            "Tracking closure",
            "Stopping tracking records metadata only. It does not settle a debt, invent a payment, zero the books or hide the account. "
            "All residual and unknown positions remain visible. Reopening tracking retains prior decisions.",
        )
        self.lifecycle_state = self._label()
        layout.addWidget(self.lifecycle_state)
        form = QFormLayout()
        self.lifecycle_choice = QComboBox()
        self.lifecycle_choice.addItem("Choose tracking state", None)
        self.lifecycle_choice.addItem("Closed / stop tracking", "closed")
        self.lifecycle_choice.addItem("Open / resume tracking", "open")
        self.lifecycle_choice.currentIndexChanged.connect(self._update_actions)
        self.lifecycle_date = self._field("Effective tracking date: YYYY-MM-DD")
        self.lifecycle_reason = self._field("Required reason; this does not establish financial settlement")
        form.addRow("Tracking state", self.lifecycle_choice)
        form.addRow("Effective date", self.lifecycle_date)
        form.addRow("Reason", self.lifecycle_reason)
        layout.addLayout(form)
        self.lifecycle_save = QPushButton("Record tracking decision (no posting)")
        self.lifecycle_save.clicked.connect(self._save_lifecycle)
        layout.addWidget(self.lifecycle_save)
        self.lifecycle_history = self._table(("Revision", "State", "Effective date", "Reason", "Saved at (UTC)"))
        self.lifecycle_history.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.lifecycle_history.itemSelectionChanged.connect(self._lifecycle_selected)
        layout.addWidget(self.lifecycle_history, 1)
        self.lifecycle_details = QPlainTextEdit()
        self.lifecycle_details.setReadOnly(True)
        self.lifecycle_details.setPlaceholderText(
            "Select a tracking decision to inspect its reason and retained version history."
        )
        self.lifecycle_details.setMaximumHeight(95)
        layout.addWidget(self.lifecycle_details)

    def _natural(self):
        return 1 if self.snapshot.account.kind == "asset" else -1

    def _opening_text(self, opening):
        if opening is None:
            return "Opening not established; unknown is not zero."
        if opening.state == "withdrawn":
            return f"Opening withdrawn (revision {opening.revision_id}); unknown, not zero. Prior amounts/dates remain in history."
        return (
            f"{opening.origin.title()} opening: {_money(opening.amount_minor * self._natural())} as of {opening.cutoff_date.isoformat()}; "
            f"{opening.tracking_scope.replace('_', ' ')}; revision {opening.revision_id}"
            + ("; stale source basis." if opening.stale else ".")
        )

    def refresh(self, *_args, reset_fields=False):
        if self.jobs.writing:
            return
        account_id = self.account.currentData()
        clear_fields = reset_fields or account_id != self._draft_account_id
        self._draft_account_id = account_id
        value_target, source_target = self.value_target.currentData(), self.source_target.currentData()
        if clear_fields:
            value_target = source_target = None
        self.snapshot = None
        self.consolidation_history.clear()
        self.history_boundary_note.setToolTip("")
        if clear_fields:
            for field in (
                self.opening_amount,
                self.opening_date,
                self.opening_reference,
                self.opening_reason,
                self.value_amount,
                self.value_date,
                self.value_reference,
                self.value_reason,
                self.lifecycle_date,
                self.lifecycle_reason,
                self.value_withdraw_reason,
                self.source_reference,
                self.source_reason,
            ):
                field.clear()
        self.opening_ack.setChecked(False)
        self.value_ack.setChecked(False)
        self.value_origin_notice.setText(
            "New observation origin: manual; this does not create printed source evidence."
        )
        self.source_ack.setChecked(False)
        self.value_allow_conflict.setChecked(False)
        self.source_allow_conflict.setChecked(False)
        if clear_fields:
            self.lifecycle_choice.setCurrentIndex(0)
        self.value_target.blockSignals(True)
        self.value_target.clear()
        self.value_target.addItem("New manual dated observation", None)
        self.source_target.blockSignals(True)
        self.source_target.clear()
        self.source_target.addItem("Record a new source closing value", None)
        for table in (self.opening_history, self.value_history, self.lifecycle_history, self.source_table):
            table.setRowCount(0)
        for details in (self.opening_details, self.value_details, self.lifecycle_details, self.source_details):
            details.clear()
        if account_id is not None:
            self.jobs.submit(
                ("snapshot", account_id, value_target, source_target),
                CompoundCommand(
                    "read_set",
                    (
                        StoreCommand("account_anchor_snapshot", (account_id,), {"as_of": self._as_of or date.today()}),
                        StoreCommand("account_members", (account_id,)),
                        StoreCommand("financial_accounts"),
                        StoreCommand("account_source_identities", (account_id,)),
                        StoreCommand("account_consolidation_history"),
                    ),
                ),
            )
        self._render_snapshot()
        if account_id is not None:
            self.status.setText(
                (self._saved_notice + " " if self._saved_notice else "") + "Loading saved account facts..."
            )

    def _render_snapshot(self):
        tangible = self.snapshot is not None and self.snapshot.account.product_type == "tangible_asset"
        self.tangible_value_notice.setVisible(tangible)
        self.tangible_value_button.setVisible(tangible)
        if tangible:
            self.tangible_value_notice.setText(
                f"{self.snapshot.account.name}: independent tangible asset estimates and annual change are separate "
                "from the statement/manual observations below. Open Value / annual change to inspect the saved estimate."
            )
        if self.snapshot is None:
            self.value_timing_notice.clear()
            self.scope.setText("Account scope unavailable.")
            self.books.setText("Books unavailable; unknown is not zero.")
            self.opening_state.setText("Opening state unavailable.")
            self.history_boundary_note.setText("Known history boundaries unavailable.")
            self.lifecycle_state.setText("Tracking state unavailable.")
            self.value_state.setText("Dated-value state unavailable; unknown is not zero.")
            self.source_blockers.setText(
                "Source candidates unavailable. Reload saved state before reviewing a closing value."
            )
            self.status.setText(
                "Select an account, or reload after checking the profile. No saved state is available for an action."
            )
        else:
            snapshot = self.snapshot
            natural = self._natural()
            principal = snapshot.account.tracking_scope == "principal_component"
            self.value_timing_notice.setText(
                (
                    "Enter positive remaining principal owed at the end of the selected date, excluding accrued interest and payoff fees. "
                    if principal
                    else "Enter the account balance in the direction shown above, at the end of the selected date. "
                )
                + "That date's activity is already included in this reference. It supports daily reconstruction; "
                "recording it creates no journal and does not replace an opening."
                if not tangible
                else ""
            )
            self.value_amount.setPlaceholderText(
                "Positive remaining principal owed; exclude accrued interest / fees"
                if principal
                else "Exact USD in the account direction shown above; zero must be typed"
            )
            self.value_date.setPlaceholderText("End-of-day reference date: YYYY-MM-DD")
            self.value_date_label.setText("Value date" if tangible else "End-of-day date")
            self.scope.setText(
                f"{snapshot.account.tracking_scope.replace('_', ' ')}; {snapshot.account.kind}; "
                + ("positive amount means asset value." if natural == 1 else "positive amount means liability owed.")
            )
            self.books.setText(
                f"Through {(self._as_of or date.today()).isoformat()} inclusive: recorded journal movement {_money(natural * snapshot.recorded_debit_minor)}; "
                f"opening-based journal position {_money(natural * snapshot.position_debit_minor) if snapshot.position_debit_minor is not None else 'unknown'}. "
                "Dated observations and closure do not replace these books."
            )
            earliest = snapshot.earliest_known_activity_date
            self.opening_state.setText(
                self._opening_text(snapshot.opening)
                + f" Earliest known activity: {earliest.isoformat() if earliest else 'none known; missing activity may still exist'}."
            )
            first_history = snapshot.earliest_known_history_date
            first_bounds = sorted(
                {
                    (self._boundary_label(bound.kind), bound.allows_equal)
                    for bound in snapshot.opening_boundaries
                    if bound.boundary_date == first_history
                }
            )
            self.history_boundary_note.setText(
                f"Earliest known history boundary: {first_history.isoformat()}; "
                + "; ".join(
                    f"{kind}: cutoff {'on or before' if allows_equal else 'strictly before'} this date"
                    for kind, allows_equal in first_bounds
                )
                + ". Every known boundary applies; full context is below."
                if first_history
                else "No known history boundaries; missing history may still exist."
            )
            self.history_boundary_note.setToolTip(self._boundary_details())
            self._fill_openings()
            self._fill_values()
            self._fill_sources()
            lifecycle = snapshot.lifecycle
            self.lifecycle_state.setText(
                f"Latest saved tracking decision: {lifecycle.state}, {self._lifecycle_date_text(lifecycle)}; reason: {lifecycle.reason}."
                if lifecycle
                else "Tracking open; no explicit lifecycle decision recorded."
            )
            self._fill_lifecycle()
            self.status.setText(
                "Review explicit dates, scope, references and reasons. Nothing is written until confirmation."
            )
        self.value_target.blockSignals(False)
        self.source_target.blockSignals(False)
        self._source_selected()
        self._update_actions()

    @staticmethod
    def _put(table, rows, *, money_column=None):
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for index, values in enumerate(rows):
            for column, value in enumerate(values):
                item = (
                    _AmountItem(value)
                    if column == money_column and isinstance(value, int)
                    else QTableWidgetItem(str(value))
                )
                item.setData(Qt.UserRole, index)
                item.setToolTip(item.text())
                table.setItem(index, column, item)

    def _fill_openings(self):
        self._put(
            self.opening_history,
            [
                (
                    row.revision_id,
                    row.amount_minor * self._natural() if row.amount_minor is not None else "Unknown (withdrawn)",
                    row.cutoff_date.isoformat() if row.cutoff_date else "Not established",
                    f"{row.origin} / {row.state}",
                    row.tracking_scope.replace("_", " "),
                    row.reason,
                )
                for row in self.snapshot.opening_history
            ],
            money_column=1,
        )
        if self.opening_history.rowCount():
            self.opening_history.selectRow(0)
        else:
            self.opening_details.setPlainText(self._boundary_details())

    def _fill_values(self):
        snapshot = self.snapshot
        current = snapshot.latest_dated_value
        if snapshot.value_status == "conflict":
            conflicting = snapshot.conflicting_dated_values
            conflict_date = conflicting[0].value_date.isoformat() if conflicting else "the latest eligible date"
            self.value_state.setText(
                f"Conflict at {conflict_date}: different current nonposting values; no single value is selected. "
                "Correct or withdraw the conflicting points. Journal positions remain separate."
            )
        elif current is not None and snapshot.value_status == "known":
            origins = ", ".join(sorted({row.origin for row in snapshot.current_dated_values}))
            self.value_state.setText(
                f"Known reviewed nonposting value through {(self._as_of or date.today()).isoformat()}: {_money(current.amount_minor * self._natural())} "
                f"at {current.value_date.isoformat()} ({origins or current.origin}; {current.tracking_scope.replace('_', ' ')}). "
                "This does not replace the opening or journal position."
            )
        else:
            self.value_state.setText(
                f"No current statement/manual account observation through {(self._as_of or date.today()).isoformat()}; "
                "this list excludes tangible asset estimates. Unknown is not zero."
            )
        self._put(
            self.value_history,
            [
                (
                    row.value_id,
                    row.value_date.isoformat(),
                    row.amount_minor * self._natural(),
                    row.tracking_scope.replace("_", " "),
                    f"Superseded by {row.superseded_by_value_id}"
                    if row.state == "superseded"
                    else "Withdrawn (unknown)"
                    if row.state == "withdrawn"
                    else "Active nonposting point",
                    row.reference,
                    row.reason,
                    row.origin.title(),
                )
                for row in self.snapshot.dated_values
            ],
            money_column=2,
        )
        self.value_history.setSortingEnabled(True)
        if self.value_history.rowCount():
            self.value_history.selectRow(0)
            if self._focus_value_id is not None:
                for index in range(self.value_history.rowCount()):
                    item = self.value_history.item(index, 0)
                    if item.text() == str(self._focus_value_id):
                        self.value_history.selectRow(index)
                        self.value_history.scrollToItem(item)
                        break
        for row in self.snapshot.dated_values:
            if row.state == "active":
                self.value_target.addItem(
                    f"Manual correction of {row.origin} value {row.value_id}: {row.value_date.isoformat()}, {_money(row.amount_minor * self._natural())}",
                    row.value_id,
                )
                self.source_target.addItem(
                    f"Source correction of {row.origin} value {row.value_id}: {row.value_date.isoformat()}, {_money(row.amount_minor * self._natural())}",
                    row.value_id,
                )

    def _fill_sources(self):
        self._put(
            self.source_table,
            [
                (
                    f"{candidate.endpoint.iso} ({candidate.endpoint.provenance})"
                    if candidate.endpoint and candidate.endpoint.iso
                    else "Unavailable",
                    f"{candidate.parser_id}\n{candidate.source_identity}",
                    candidate.closing.raw if candidate.closing and candidate.closing.raw is not None else "Not printed",
                    _money(candidate.amount_minor),
                    _money(candidate.amount_minor * self._natural())
                    if candidate.amount_minor is not None
                    else "Unavailable",
                    candidate.tracking_scope.replace("_", " "),
                    "; ".join(
                        SOURCE_VALUE_REASONS.get(code, "This source closing is not available for review.")
                        for code in candidate.blockers
                    )
                    if candidate.blockers
                    else "Eligible for explicit nonposting review",
                )
                for candidate in self.snapshot.source_value_candidates
            ],
        )
        self.source_table.resizeRowsToContents()

    def _source_candidate(self):
        return self._selected(self.source_table, self.snapshot.source_value_candidates) if self.snapshot else None

    def _source_selected(self):
        candidate = self._source_candidate()
        self.source_target.blockSignals(True)
        self.source_target.clear()
        self.source_target.addItem("Record a new source closing value", None)
        if candidate is not None and self.snapshot is not None:
            for row in self.snapshot.dated_values:
                if row.state == "active" and row.account_id == candidate.account_id:
                    self.source_target.addItem(
                        f"Source correction of {row.origin} value {row.value_id}: {row.value_date.isoformat()}, {_money(row.amount_minor * self._natural())}",
                        row.value_id,
                    )
        self.source_target.blockSignals(False)
        self.source_reference.clear()
        self.source_reason.clear()
        self.source_ack.setChecked(False)
        self.source_allow_conflict.setChecked(False)
        self.source_target.setCurrentIndex(0)
        self.source_preview.setEnabled(candidate is not None)
        if candidate is None:
            self.source_details.setPlainText(
                "Select a statement section to compare raw facts, finite normalization and authored review annotations."
            )
            self.source_blockers.setText(
                "No supported statement sections shown; unsupported families and running activity-export balances do not establish a closing value."
                if self.snapshot and not self.snapshot.source_value_candidates
                else "Select a source closing candidate."
                if self.snapshot
                else "Source closing state unavailable."
            )
        else:
            self.source_details.setPlainText(
                f"Parser: {candidate.parser_id}; revision {candidate.definition_revision}; section {candidate.source_identity} ({candidate.source_identity_form}).\n"
                + _parsed_value_details(candidate.closing, candidate.endpoint)
                + f"\nNormalized debit-signed value: {_money(candidate.amount_minor)}. "
                + f"Sign rule: {SIGN_RULES.get(candidate.sign_rule, 'No admitted sign rule for this source closing.')}\n"
                + f"Source scope: {candidate.tracking_scope.replace('_', ' ')}; assigned account: {self.snapshot.account.kind}, {self.snapshot.account.tracking_scope.replace('_', ' ')}.\n"
                + f"Capture verified: {'yes' if candidate.capture_verified else 'no'} (separate qualification).\n"
                + _annotation_details(candidate.source_review)
                + f"\nImmutable source: {candidate.source_sha256}\nCandidate version: {candidate.version}"
            )
            self.source_blockers.setText(
                " ".join(
                    SOURCE_VALUE_REASONS.get(code, "This source closing is not available for review.")
                    for code in candidate.blockers
                )
                if candidate.blockers
                else "Eligible source fact. Amount/date remain immutable; this review posts no journal and changes no statement-source assertions."
            )
        self._update_actions()

    def _fill_lifecycle(self):
        self._put(
            self.lifecycle_history,
            [
                (row.revision_id, row.state, self._lifecycle_date_text(row, compact=True), row.reason, row.created_at)
                for row in self.snapshot.lifecycle_history
            ],
        )
        if self.lifecycle_history.rowCount():
            self.lifecycle_history.selectRow(0)

    def _lifecycle_date_text(self, row, *, compact=False):
        dates = self.snapshot.closure_dates if self.snapshot else ()
        for revision, basis, _actual, known_by in dates:
            if revision == row.revision_id and basis == "unknown":
                return f"actual closure date unknown; closed status known by {known_by}"
        return row.effective_date.isoformat() if compact else f"effective {row.effective_date.isoformat()}"

    def _selected(self, table, records):
        item = table.item(table.currentRow(), 0)
        index = item.data(Qt.UserRole) if item else None
        return records[index] if isinstance(index, int) and 0 <= index < len(records) else None

    def _opening_selected(self):
        row = self._selected(self.opening_history, self.snapshot.opening_history) if self.snapshot else None
        self.opening_details.setPlainText(
            f"Origin: {row.origin}; state: {row.state}; reference: {row.reference}.\nReason: {row.reason}\n"
            f"Journal: {row.entry_key or 'none'}; reviewed basis: {row.basis_sha256}\nVersion: {row.version}; prior: {row.prior_version or 'none'}"
            if row
            else "Select an opening revision to inspect its origin, reason and journal reference."
        )
        if self.snapshot is not None:
            self.opening_details.appendPlainText("\n" + self._boundary_details())

    @staticmethod
    def _boundary_label(kind):
        return {
            "activity": "Source activity",
            "journal": "Reviewed journal activity",
            "statement_start": "Known statement start",
            "statement_end": "Known statement end (start unknown)",
            "dated_value": "Reviewed dated value",
            "lifecycle": "Tracking effective date",
        }.get(kind, f"Unsupported history boundary ({kind})")

    def _boundary_details(self):
        if self.snapshot is None or not self.snapshot.opening_boundaries:
            return "No known opening-history boundaries. Missing history may still exist."
        return "Opening cutoff must satisfy every known history boundary:\n" + "\n".join(
            f"{self._boundary_label(bound.kind)}: cutoff {'on or before' if bound.allows_equal else 'strictly before'} "
            f"{bound.boundary_date.isoformat()}; reference: {bound.reference or 'not supplied'}; "
            f"source: {bound.source_sha256 or ('see dated-value history for manual/source origin and proof' if bound.kind == 'dated_value' else 'not a source statement')}."
            for bound in self.snapshot.opening_boundaries
        )

    def _value_selected(self):
        row = self._selected(self.value_history, self.snapshot.dated_values) if self.snapshot else None
        self.value_details.setPlainText(
            f"{row.origin.title()} nonposting observation {row.value_id}; state: {row.state}; reference: {row.reference}.\nReason: {row.reason}\n"
            f"Corrects: {row.corrects_value_id}; corrected by: {row.superseded_by_value_id}; version: {row.version}. Saved {row.created_at}."
            if row
            else "Select a manual or source dated value to inspect retained correction and withdrawal history."
        )
        if row is not None and row.source_proof is not None:
            self.value_details.appendPlainText(_source_proof_details(row.source_proof))
        if row is not None and row.withdrawal is not None:
            withdrawal = row.withdrawal
            self.value_details.appendPlainText(
                f"Withdrawn to unknown by decision {withdrawal.withdrawal_id}: {withdrawal.reason}; saved {withdrawal.created_at}. Version: {withdrawal.version}. The prior amount is retained history, not a replacement zero."
            )
        self.value_withdraw_reason.clear()
        self._update_actions()

    def _lifecycle_selected(self):
        row = self._selected(self.lifecycle_history, self.snapshot.lifecycle_history) if self.snapshot else None
        self.lifecycle_details.setPlainText(
            f"{row.state}; {self._lifecycle_date_text(row)}; reason: {row.reason}.\n"
            f"Version: {row.version}; prior: {row.prior_version or 'none'}. No journal posting."
            if row
            else "Select a tracking decision to inspect its retained history."
        )

    def _value_target_changed(self, *_args):
        row = (
            next((row for row in self.snapshot.dated_values if row.value_id == self.value_target.currentData()), None)
            if self.snapshot
            else None
        )
        if row is not None:
            amount = row.amount_minor * self._natural()
            self.value_amount.setText(f"{'-' if amount < 0 else ''}{abs(amount) // 100}.{abs(amount) % 100:02}")
        else:
            self.value_amount.clear()
        self.value_date.setText(row.value_date.isoformat() if row else "")
        self.value_reference.setText(row.reference if row else "")
        self.value_reason.clear()
        self.value_ack.setChecked(False)
        self.value_allow_conflict.setChecked(False)
        self.value_origin_notice.setText(
            f"New observation origin: manual. This explicitly replaces {row.origin} value {row.value_id}; its prior source proof/history remains unchanged."
            if row
            else "New observation origin: manual; this does not create printed source evidence."
        )
        self._update_actions()

    def _conflict_note(self, conflicts, day, checkbox, label):
        checkbox.setEnabled(bool(conflicts))
        if not conflicts:
            checkbox.blockSignals(True)
            checkbox.setChecked(False)
            checkbox.blockSignals(False)
            label.clear()
            return True
        amounts = "; ".join(
            f"{row.origin} value {row.value_id}: {_money(row.amount_minor * self._natural())}" for row in conflicts
        )
        label.setText(
            f"Selected-date conflict at {day.isoformat()}: {amounts}. Correct or withdraw existing points, or explicitly keep an additional unresolved conflict. Other dates are evaluated separately."
        )
        return checkbox.isChecked()

    def _manual_conflicts(self):
        if self.snapshot is None:
            return ()
        try:
            day, amount = _typed_date(self.value_date.text()), _typed_minor(self.value_amount.text()) * self._natural()
        except ValueError:
            return ()
        return dated_value_conflicts(
            self.snapshot.dated_values,
            value_date=day,
            amount_minor=amount,
            corrects_value_id=self.value_target.currentData(),
        )

    def _valid_money_date(self, amount, day):
        try:
            _typed_minor(amount.text())
            _typed_date(day.text())
        except (ValueError, ArithmeticError):
            return False
        return True

    def _update_actions(self, *_args):
        if not hasattr(self, "source_save"):
            return
        if _args and self.snapshot is not None and not self.jobs.pending and not self._rendering:
            self._requires_edit = False
        ready = self.snapshot is not None and not self.jobs.pending and not self._requires_edit
        self.tangible_value_button.setEnabled(
            self.snapshot is not None
            and not self.jobs.pending
            and self.snapshot.account.product_type == "tangible_asset"
        )
        opening = self.snapshot.opening if ready else None
        self.opening_save.setText(
            "Replace source with manual opening"
            if opening and opening.state == "active" and opening.origin == "source"
            else "Correct manual opening"
            if opening and opening.state == "active"
            else "Establish fresh manual opening"
            if opening
            else "Confirm manual opening"
        )
        self.opening_save.setEnabled(
            bool(
                ready
                and self.opening_ack.isChecked()
                and self._valid_money_date(self.opening_amount, self.opening_date)
                and self.opening_reference.text().strip()
                and self.opening_reason.text().strip()
            )
        )
        self.opening_withdraw.setEnabled(
            bool(ready and opening and opening.state == "active" and self.opening_reason.text().strip())
        )
        manual_conflicts = self._manual_conflicts()
        manual_conflict_ready = self._conflict_note(
            manual_conflicts,
            manual_conflicts[0].value_date if manual_conflicts else None,
            self.value_allow_conflict,
            self.value_conflict_note,
        )
        self.value_save.setEnabled(
            bool(
                ready
                and self.value_ack.isChecked()
                and self._valid_money_date(self.value_amount, self.value_date)
                and self.value_reference.text().strip()
                and self.value_reason.text().strip()
                and manual_conflict_ready
            )
        )
        row = self._selected(self.value_history, self.snapshot.dated_values) if ready else None
        self.value_withdraw.setEnabled(
            bool(row is not None and row.state == "active" and self.value_withdraw_reason.text().strip())
        )
        candidate = self._source_candidate()
        source_conflicts = (
            dated_value_conflicts(
                self.snapshot.dated_values,
                value_date=candidate.value_date,
                amount_minor=candidate.amount_minor,
                corrects_value_id=self.source_target.currentData(),
            )
            if ready and candidate and candidate.value_date is not None and candidate.amount_minor is not None
            else ()
        )
        source_conflict_ready = self._conflict_note(
            source_conflicts,
            candidate.value_date if candidate else None,
            self.source_allow_conflict,
            self.source_conflict_note,
        )
        self.source_save.setEnabled(
            bool(
                ready
                and candidate
                and candidate.proof is not None
                and not candidate.blockers
                and self.source_ack.isChecked()
                and self.source_reference.text().strip()
                and self.source_reason.text().strip()
                and source_conflict_ready
            )
        )
        try:
            _typed_date(self.lifecycle_date.text())
            valid_day = True
        except ValueError:
            valid_day = False
        self.lifecycle_save.setEnabled(
            bool(ready and valid_day and self.lifecycle_choice.currentData() and self.lifecycle_reason.text().strip())
        )

    def _review_tangible_value(self):
        if self.snapshot is None or self.jobs.pending or self.snapshot.account.product_type != "tangible_asset":
            return
        from parsetrail.gui.tangible_assets import TangibleAssets

        dialog = TangibleAssets(
            parent=self, profile_path=self.profile, preferences_paths=self.preferences_paths, as_of=self._as_of
        )
        dialog.selected_account_id = self.snapshot.account.id
        exec_disposable(dialog)

    def _write(self, title, message, action):
        if self.jobs.pending or self.snapshot is None:
            return
        if QMessageBox.question(self, title, message) != QMessageBox.Yes:
            return
        if self.jobs.submit(("write", title), action, write=True):
            self._last_failure = ""
            self.status.setText("Saving the confirmed account review...")
            self._update_actions()

    def _write_failed(self, exc):
        self.refresh()
        self._requires_edit = True
        if isinstance(exc, ProfileCommitUncertain):
            self._last_failure = "Save outcome requires verification. Reload saved state before retrying."
            self.status.setText(self._last_failure)
            QMessageBox.warning(self, "Save outcome requires verification", self.status.text())
            return
        explanation = {
            "profile_command_stale": "Account or profile state changed after selection. Review the refreshed current state before confirming again.",
            "account_anchor_changed_since_selection": "Account information, books or another saved review changed after selection. Review the refreshed facts.",
            "opening_decision_changed_since_selection": "The saved opening changed after selection. Review the refreshed opening and history.",
            "account_lifecycle_changed_since_selection": "The saved tracking decision changed after selection. Review the refreshed history.",
            "account_closure_guided_correction_required": "This account has an evidence-assisted closure. Use Accounts → Close account… to correct its date or evidence. Tracking-only edits cannot replace that review.",
            "account_lifecycle_date_order": "The effective date cannot precede the previous tracking phase. Review the saved tracking dates and enter a date in the correct order.",
            "account_lifecycle_history_integrity": "Saved tracking history could not be verified. Check the profile before reviewing another tracking decision.",
            "opening_correction_requires_changed_basis": "The proposed opening matches the saved opening information. Enter a changed opening fact for a correction.",
            "opening_earlier_posting_conflict": "Known activity predates the proposed opening. An opening cannot skip known activity or serve as a later balancing adjustment.",
            "opening_earlier_activity_conflict": "The proposed opening conflicts with known account history. Review the dated boundaries below; an opening cannot skip history or serve as a later balancing adjustment.",
            "account_anchor_scope_mismatch": "The account tracking scope changed or does not match this review. Review the refreshed account scope.",
            "account_anchor_value_invalid": "The amount, date or manual reference is invalid or outside the supported range. Review exact USD values with at most two decimal places.",
            "source_value_candidate_changed_since_selection": "The immutable candidate or authored source assessment changed after selection. Inspect the reloaded source facts and annotations.",
            "source_value_candidate_unavailable": "That source closing is no longer available for this account and section. Inspect the current binding and finite source rule.",
            "source_value_review_changed_since_selection": "The source closing context changed after selection. Inspect the refreshed candidate before recording it.",
            "account_dated_value_changed_since_selection": "The selected dated point changed or was already retired. Inspect the refreshed value history.",
            "account_dated_value_conflict": "A different current value exists at the selected date. Choose an explicit correction or withdrawal, or acknowledge retaining an additional unresolved conflict.",
            "account_dated_value_conflict_requires_review": "A different current value exists at the selected date. Choose an explicit correction or withdrawal, or acknowledge retaining an additional unresolved conflict.",
            "account_dated_value_history_integrity": "Saved dated-value history or source proof could not be verified. Check the profile before reviewing another value.",
            "account_dated_value_correction_unavailable": "That dated point was already corrected or withdrawn. Inspect refreshed history before choosing another action.",
        }.get(
            str(exc),
            "This review could not be saved. Check the date, exact amount, reference and account scope, then inspect the refreshed state.",
        )
        self._last_failure = "The action was not confirmed. " + explanation
        self.status.setText(self._last_failure)
        QMessageBox.warning(self, "Account review was not saved", explanation)

    def _completed(self, key, result):
        if key[0] == "accounts":
            accounts = result[0]
            account_id = result[1] if len(result) > 1 else key[1]
            labels = cash_account_labels(accounts)
            self.account.blockSignals(True)
            self.account.clear()
            for account in accounts:
                self.account.addItem(labels[account.id], account.id)
            if account_id is not None:
                self.account.setCurrentIndex(self.account.findData(account_id))
            self.account.blockSignals(False)
            self.refresh()
        elif key[0] == "snapshot" and key[1] == self.account.currentData():
            self.snapshot, members, accounts, identities, history = result
            names = {account.id: account.name for account in accounts}
            numbers = (
                ", ".join(
                    dict.fromkeys(
                        f"ending {identity[-4:]}" if form in {"full", "last_four"} else identity
                        for identity, form in identities
                    )
                )
                or "None established"
            )
            records = [
                f"{item.created_at}\nCombined {names[item.absorbed_account_id]} into {names[item.kept_account_id]}.\n"
                f"Reference: {item.reference}\nReason: {item.reason}"
                for item in history
                if item.absorbed_account_id in members
            ]
            self.consolidation_history.setPlainText(
                "Known statement identifiers: "
                + numbers
                + "\n\n"
                + ("\n\n".join(records) if records else "No account records have been consolidated here.")
                + "\n\nOriginal statement identities and financial entries remain in their saved history. "
                "Number changes do not establish complete history or create a transfer."
            )
            self._rendering = True
            self._render_snapshot()
            for box, target in ((self.value_target, key[2]), (self.source_target, key[3])):
                index = box.findData(target)
                if index >= 0:
                    box.setCurrentIndex(index)
            self._rendering = False
            self._update_actions()
            if self._last_failure or self._saved_notice:
                self.status.setText(self._last_failure or self._saved_notice)
        elif key[0] == "write":
            self._saved_notice = (
                "The selected review action is recorded. Dated values and tracking decisions post no money."
            )
            if self._close_after_job:
                self.reject()
            else:
                self.refresh(reset_fields=True)
        elif key[0] == "evidence":
            exec_disposable(EvidencePreview(result, self))

    def _failed(self, key, exc):
        if key[0] == "write":
            self._close_after_job = False
            self._write_failed(exc)
        elif key[0] == "evidence":
            self.snapshot = None
            self._render_snapshot()
            self.status.setText("The selected immutable source could not be opened. Reload saved state to retry.")
        else:
            self.snapshot = None
            self._render_snapshot()
            self.status.setText(
                (self._saved_notice + " " if self._saved_notice else "")
                + "Current account facts are unavailable. Reload saved state to retry."
            )
            self.status.setToolTip(str(exc))

    def _busy_changed(self, _busy):
        self.account.setEnabled(not self.jobs.writing)
        self.reload.setEnabled(not self.jobs.writing)
        self._update_actions()

    def close(self):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed review before closing...")
            return False
        return super().close()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed review before closing...")
            event.ignore()
            return
        super().closeEvent(event)

    def done(self, result):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed review before closing...")
            return
        super().done(result)

    def _save_opening(self):
        if not self.opening_save.isEnabled() or self.snapshot is None:
            return
        snapshot = self.snapshot
        amount = _typed_minor(self.opening_amount.text())
        cutoff = _typed_date(self.opening_date.text())
        reference, reason = self.opening_reference.text().strip(), self.opening_reason.text().strip()
        account = snapshot.account
        message = (
            f"{self.opening_save.text()} for {self.account.currentText()}?\n\n"
            f"Saved: {self._opening_text(snapshot.opening)}\n"
            f"Manual amount: {_money(amount)} ({account.kind} {'value' if account.kind == 'asset' else 'owed'}); "
            f"cutoff {cutoff.isoformat()}; scope {account.tracking_scope.replace('_', ' ')}.\nReference: {reference}\nReason: {reason}\n\n"
            "This independently reviewed opening uses opening equity, with no income or spending. Any replaced active opening is retired at its original date. "
            "Zero records an explicit decision without a replacement posting. Prior revisions remain history. This is not printed source evidence or a later balancing adjustment."
        )
        self._write(
            "Confirm manual opening",
            message,
            StoreCommand(
                "post_reviewed_manual_opening",
                (account.id,),
                {
                    "amount_minor": amount * (1 if account.kind == "asset" else -1),
                    "cutoff_date": cutoff,
                    "tracking_scope": account.tracking_scope,
                    "reference": reference,
                    "reason": reason,
                    "expected_decision_version": snapshot.opening.version if snapshot.opening else None,
                    "expected_basis_sha256": snapshot.basis_sha256,
                },
            ),
        )

    def _withdraw_opening(self):
        if not self.opening_withdraw.isEnabled() or self.snapshot is None:
            return
        opening = self.snapshot.opening
        reason = self.opening_reason.text().strip()
        message = (
            f"Withdraw {self.account.currentText()}'s saved opening?\n\n{self._opening_text(opening)}\nReason: {reason}\n\n"
            "The nonzero active opening is reversed through opening equity at its original date; zero is withdrawn without postings. "
            "The opening becomes unknown, not zero. Existing activity remains. A new opening requires fresh explicit review."
        )
        self._write(
            "Confirm opening withdrawal",
            message,
            StoreCommand(
                "withdraw_reviewed_opening",
                (opening.account_id,),
                {"expected_decision_version": opening.version, "reason": reason},
            ),
        )

    def _save_value(self):
        if not self.value_save.isEnabled() or self.snapshot is None:
            return
        snapshot = self.snapshot
        amount, value_date = _typed_minor(self.value_amount.text()), _typed_date(self.value_date.text())
        reference, reason = self.value_reference.text().strip(), self.value_reason.text().strip()
        corrects = self.value_target.currentData()
        owner = next((row.account_id for row in snapshot.dated_values if row.value_id == corrects), snapshot.account.id)
        conflicts = self._manual_conflicts()
        allow_conflict = self.value_allow_conflict.isChecked()
        account = snapshot.account
        message = (
            f"Record {'correction to value ' + str(corrects) if corrects is not None else 'a new manual dated value'} "
            f"for {self.account.currentText()}?\n\n{_money(amount)} on {value_date.isoformat()}; "
            f"scope {account.tracking_scope.replace('_', ' ')}; positive {'asset value' if account.kind == 'asset' else 'liability owed'}.\n"
            f"Reference: {reference}\nReason: {reason}\n\n"
            + (
                "Remaining principal owed only, excluding accrued interest and payoff fees. "
                if account.tracking_scope == "principal_component"
                else ""
            )
            + "This is an end-of-day reference: that date's activity is included. "
            "New point origin: manual, including when correcting a source value. Its prior immutable source proof remains history. "
            + (
                f"This explicitly retains an additional different point at {value_date.isoformat()} as an unresolved selected-date conflict; no latest-ID value is chosen.\n"
                if conflicts
                else ""
            )
            + "Manual observation only: no journal, payment or settlement is recorded. It does not replace an opening or zero residual books. Prior values remain history."
        )
        self._write(
            "Confirm manual dated value",
            message,
            StoreCommand(
                "record_reviewed_dated_value",
                (owner,),
                {
                    "amount_minor": amount * (1 if account.kind == "asset" else -1),
                    "value_date": value_date,
                    "tracking_scope": account.tracking_scope,
                    "reference": reference,
                    "reason": reason,
                    "expected_basis_sha256": snapshot.basis_sha256,
                    "corrects_value_id": corrects,
                    "allow_conflict": allow_conflict,
                },
            ),
        )

    def _preview_source_value(self):
        candidate = self._source_candidate()
        if candidate is not None and not self.jobs.pending:
            self.jobs.submit(
                ("evidence", candidate.source_sha256), StoreCommand("load_import", (candidate.source_sha256,))
            )
            self.status.setText("Loading selected immutable source...")

    def _save_source_value(self):
        candidate, snapshot = self._source_candidate(), self.snapshot
        if candidate is None or snapshot is None or not self.source_save.isEnabled():
            return
        reference, reason = self.source_reference.text().strip(), self.source_reason.text().strip()
        corrects = self.source_target.currentData()
        allow_conflict = self.source_allow_conflict.isChecked()
        conflicts = dated_value_conflicts(
            snapshot.dated_values,
            value_date=candidate.value_date,
            amount_minor=candidate.amount_minor,
            corrects_value_id=corrects,
        )
        message = (
            f"Record {'a source correction of value ' + str(corrects) if corrects is not None else 'a new source closing value'} "
            f"for {self.account.currentText()}?\n\n"
            + _source_proof_details(candidate.proof)
            + f"\nNatural {'asset value' if snapshot.account.kind == 'asset' else 'liability owed'}: {_money(candidate.amount_minor * self._natural())}; "
            + f"date {candidate.value_date.isoformat()}; scope {candidate.tracking_scope.replace('_', ' ')}.\n"
            + f"Review reference: {reference}\nReason: {reason}\n\n"
            + (
                f"This explicitly retains an additional different point at {candidate.value_date.isoformat()} as an unresolved selected-date conflict; no latest-ID value is chosen.\n"
                if conflicts
                else ""
            )
            + "Source amount and date are unchanged. This records a nonposting dated fact only; no journal, payment, settlement, opening or statement-source assertion is created. "
            + "Active source values protect their exact section binding until corrected or withdrawn. Prior proofs remain history under their original account."
        )
        self._write(
            "Confirm nonposting source closing value",
            message,
            StoreCommand(
                "record_reviewed_source_value",
                (candidate.account_id, candidate.candidate_id),
                {
                    "expected_candidate_sha256": candidate.version,
                    "expected_basis_sha256": snapshot.basis_sha256,
                    "reference": reference,
                    "reason": reason,
                    "corrects_value_id": corrects,
                    "allow_conflict": allow_conflict,
                },
            ),
        )

    def _withdraw_value(self):
        snapshot = self.snapshot
        row = self._selected(self.value_history, snapshot.dated_values) if snapshot else None
        if row is None or row.state != "active" or not self.value_withdraw.isEnabled():
            return
        reason = self.value_withdraw_reason.text().strip()
        message = (
            f"Withdraw selected {row.origin} dated point {row.value_id} for {self.account.currentText()}?\n\n"
            f"{_money(row.amount_minor * self._natural())} at {row.value_date.isoformat()}; {row.tracking_scope.replace('_', ' ')}.\n"
            f"Reference: {row.reference}\nReason: {reason}\n\n"
            "This retires the selected claim to unknown, not an invented zero. Other current points or conflicts remain visible. "
            "No journal or settlement is posted; prior source/manual proof and amount remain history. "
            "An active source point's exact binding protection is released; later re-establishment needs fresh explicit review."
        )
        self._write(
            "Confirm dated-value withdrawal",
            message,
            StoreCommand(
                "withdraw_reviewed_dated_value",
                (row.account_id, row.value_id),
                {
                    "expected_value_version": row.version,
                    "expected_basis_sha256": snapshot.basis_sha256,
                    "reason": reason,
                },
            ),
        )

    def _save_lifecycle(self):
        if not self.lifecycle_save.isEnabled() or self.snapshot is None:
            return
        snapshot = self.snapshot
        state, effective = self.lifecycle_choice.currentData(), _typed_date(self.lifecycle_date.text())
        reason = self.lifecycle_reason.text().strip()
        message = (
            f"Record tracking {state} for {self.account.currentText()} from {effective.isoformat()}?\n\nReason: {reason}\n\n"
            f"{self.books.text()}\n\nTracking metadata only: no money is posted, no debt is settled and no account is hidden. Prior decisions remain history."
        )
        self._write(
            "Confirm tracking decision",
            message,
            StoreCommand(
                "record_account_lifecycle",
                (snapshot.account.id,),
                {
                    "state": state,
                    "effective_date": effective,
                    "reason": reason,
                    "expected_version": snapshot.lifecycle.version if snapshot.lifecycle else None,
                    "expected_basis_sha256": snapshot.basis_sha256,
                },
            ),
        )
