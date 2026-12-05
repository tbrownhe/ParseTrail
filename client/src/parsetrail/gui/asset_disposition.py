"""Explicit tangible ownership, sales, losses and optional insurance evidence.

Widgets collect choices; the profile service owns eligibility, arithmetic and all
financial writes. Every dialog is one-shot and disposed by its caller.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.asset_disposition_types import AssetAttribution, AssetEventRequest, AssetReceiptSelection
from parsetrail.core.original_navigation import OriginalJournalRequest, OriginalRowRequest
from parsetrail.core.profile_commands import CompoundCommand, ExternalCommand, StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount
from parsetrail.gui.account_anchors import _typed_minor
from parsetrail.gui.asset_value_form import AssetValueForm
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state, set_status
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.review_activity import ReviewActivity

KIND_LABELS = {"gift": "Gift received", "sale": "Sale", "theft": "Theft", "total_loss": "Total loss"}


def _label(text="", parent=None):
    result = QLabel(text, parent)
    result.setWordWrap(True)
    result.setTextFormat(Qt.PlainText)
    result.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    result.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    return result


def _day(value=None, parent=None):
    value = value or date.today()
    result = QDateEdit(QDate(value.year, value.month, value.day), parent)
    result.setDisplayFormat("yyyy-MM-dd")
    result.setCalendarPopup(True)
    return result


def _table(labels, name, parent=None):
    table = QTableWidget(0, len(labels), parent)
    table.setHorizontalHeaderLabels(labels)
    table.setAccessibleName(name)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(100)
    return table


def _fill(table, rows):
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            table.setItem(row, column, item)


class _AssetDialog(QDialog):
    def _setup(self, profile, preferences_paths):
        install_form_styles(self)
        self.profile_path = Path(profile)
        self.preferences_paths = preferences_paths
        self.saved = False
        self._close_requested = False
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)

    def _busy(self, pending):
        self.activity.set_message(
            "Saving confirmed changes…" if self.jobs.writing else "Reading current asset data…" if pending else ""
        )

    def _failed(self, _key, error):
        set_status(self.status, "blocked", "Saved work is retained. Review the details and retry. " + str(error))

    def reject(self):
        if self.jobs.writing:
            self._close_requested = True
            self.status.setText("Finishing the confirmed save before closing.")
            return
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_requested = True
            event.ignore()
            return
        super().closeEvent(event)


class AssetReceiptPicker(_AssetDialog):
    """Lazy, bounded candidate search; financial eligibility remains in the core."""

    def __init__(self, profile, parent=None, *, preferences_paths, kind="bank", event_id=None):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.kind, self.event_id = kind, event_id
        self.selected = None
        self.candidates = ()
        self.setWindowTitle("Link direct insurance payment" if kind == "loan" else "Link bank receipt")
        self.resize(900, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Choose an existing lender payment. Its principal and interest remain posted once; this records the insurer as payer."
                if kind == "loan"
                else "Choose the incoming transaction for this sale or insurance recovery. Its original amount and date are retained."
            )
        )
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search payment descriptions")
        self.search.setAccessibleName("Find a receipt or direct lender payment")
        layout.addWidget(self.search)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.table = _table(("Date", "Account", "Amount", "Description"), "Available receipts", self)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        layout.addWidget(self.table, 1)
        install_original_navigation(
            self.table,
            self,
            self._original,
            profile=profile,
            preferences_paths=preferences_paths,
        )
        self.status = _label("Searching available evidence…")
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.use = buttons.addButton(
            "Link selected payment" if kind == "loan" else "Link selected receipt", QDialogButtonBox.AcceptRole
        )
        self.use.setEnabled(False)
        self.use.clicked.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *_args):
        self.use.setEnabled(False)
        self.selected = None
        self.candidates = ()
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        _fill(self.table, ())
        self.status.setText("Searching current available evidence…")
        self.jobs.submit(
            "candidates",
            StoreCommand(
                "asset_receipt_candidates",
                kwargs={"kind": self.kind, "event_id": self.event_id, "text": self.search.text().strip(), "limit": 200},
            ),
            delay=180,
        )

    def _completed(self, _key, result):
        self.candidates = result
        _fill(
            self.table,
            tuple(
                (str(row.accounting_date), row.account_name, _money(row.amount_minor), row.description)
                for row in result
            ),
        )
        self.status.setText(
            f"{len(result)} available results · Showing at most 200; narrow the search if needed."
            if result
            else "No available saved lender payment matches. Review the lender payment first, then return. Matched or partly allocated payments require correction before insurer funding."
            if self.kind == "loan"
            else "No available receipt matches. Already used or unsupported transactions are not offered."
        )
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._selected()

    def _selected(self):
        selected = self.table.selectionModel().selectedRows()
        self.use.setEnabled(
            len(selected) == 1 and 0 <= selected[0].row() < len(self.candidates) and not self.jobs.pending
        )
        set_field_state(self.use, "ready" if self.use.isEnabled() else "neutral")

    def _original(self, index):
        item = self.candidates[index.row()]
        if item.source_row_id:
            return OriginalRowRequest(item.source_row_id, None, item.description)
        return OriginalJournalRequest(item.entry_key, item.description) if item.entry_key else None

    def _accept(self):
        selected = self.table.selectionModel().selectedRows()
        if len(selected) == 1 and 0 <= selected[0].row() < len(self.candidates) and not self.jobs.pending:
            position = selected[0].row()
            self.selected = self.candidates[position]
            if self.jobs.close():
                self.accept()


class AssetAttributionDialog(QDialog):
    def __init__(self, receipts, assets, current=(), parent=None, *, allow_other=True):
        super().__init__(parent)
        install_form_styles(self)
        self.result_rows = None
        self._rows = list(current)
        self.setWindowTitle("Attribute proceeds or compensation (optional)")
        self.resize(720, 450)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Assign part of a receipt to an asset or describe other compensation. Unassigned money is valid; these labels create no additional financial entries."
            )
        )
        self.table = _table(("Receipt", "Asset / purpose", "Amount"), "Optional recovery allocations", self)
        layout.addWidget(self.table, 1)
        form = QFormLayout()
        self.receipt = QComboBox(self)
        for item in receipts:
            self.receipt.addItem(
                f"{item.accounting_date} · {item.account_name} · {_money(item.amount_minor)}", item.identity
            )
        form.addRow("Receipt", self.receipt)
        self.asset = QComboBox(self)
        if allow_other:
            self.asset.addItem("Other compensation", None)
        for item in assets:
            self.asset.addItem(item.name, item.id)
        form.addRow("Asset", self.asset)
        self.purpose = QLineEdit(self)
        self.purpose.setMaxLength(200)
        form.addRow("Other purpose", self.purpose)
        form.setRowVisible(self.purpose, allow_other)
        self.amount = QLineEdit(self)
        form.addRow("Amount (USD)", self.amount)
        layout.addLayout(form)
        row = QHBoxLayout()
        add = QPushButton("Add allocation", self)
        add.clicked.connect(self._add)
        remove = QPushButton("Remove selected", self)
        remove.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        layout.addLayout(row)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._receipts = {item.identity: item for item in receipts}
        self._assets = {item.id: item.name for item in assets}
        self._render()

    def _render(self):
        _fill(
            self.table,
            tuple(
                (
                    self._receipts[row.receipt_identity].account_name,
                    self._assets.get(row.asset_account_id, row.purpose),
                    _money(row.amount_minor),
                )
                for row in self._rows
            ),
        )

    def _add(self):
        try:
            amount = _typed_minor(self.amount.text())
            if amount <= 0:
                raise ValueError("Enter an allocation above zero.")
            if self.receipt.currentData() is None:
                raise ValueError("Choose a receipt.")
            if self.asset.currentData() is None and not self.purpose.text().strip():
                raise ValueError("Choose an asset or describe the other compensation.")
        except ValueError as error:
            self.status.setText(str(error))
            return
        self._rows.append(
            AssetAttribution(self.receipt.currentData(), amount, self.asset.currentData(), self.purpose.text().strip())
        )
        self.status.setText("Allocation added to this draft. Available amounts are checked before confirmation.")
        self._render()

    def _remove(self):
        row = self.table.currentRow()
        if row >= 0:
            del self._rows[row]
            self._render()

    def _accept(self):
        self.result_rows = tuple(self._rows)
        self.accept()


class AssetEventEditor(_AssetDialog):
    def __init__(
        self,
        profile,
        parent=None,
        *,
        preferences_paths,
        kind="sale",
        event_id=None,
        asset_account_id=None,
        source_row_id=None,
        receipt_kind="bank",
    ):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.event_id = event_id
        self._initial_asset = asset_account_id
        self._initial_source = source_row_id
        self._initial_receipt_kind = receipt_kind
        self._loading = True
        self._dirty = False
        self._saved_event = None
        self.snapshot = self.preview = None
        self._receipts = []
        self._attributions = ()
        self._new_asset_id = "tangible:" + uuid4().hex
        self._unconfirmed = False
        self.setWindowTitle(
            "Edit asset history"
            if event_id is not None
            else "Record gift received"
            if kind == "gift"
            else "Record sale or loss"
        )
        self.resize(1000, 760)
        layout = QVBoxLayout(self)
        self.context = _label("Loading current ownership and saved history…")
        self.context.setStyleSheet("font-weight: 600")
        layout.addWidget(self.context)
        self.event_target = QComboBox(self)
        self.event_target.setAccessibleName("Choose an existing event or start a new one")
        self.event_target.addItem("Start a new event…", None)
        self.event_target.setVisible(source_row_id is not None)
        self.event_target.currentIndexChanged.connect(self._target_changed)
        layout.addWidget(self.event_target)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.tabs = QTabWidget(self)
        install_review_tabs(self.tabs.tabBar())
        layout.addWidget(self.tabs, 1)
        self._build_disposition(kind)
        self._build_receipts()
        self._build_preview()
        form = QFormLayout()
        self.reason = QLineEdit("Gift received" if kind == "gift" else "Initial Review", self)
        self.reason.setAccessibleName("Asset history review note")
        self.reason.setMaxLength(500)
        form.addRow("Review note", self.reason)
        layout.addLayout(form)
        self.status = _label()
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.review = QPushButton("Review changes", self)
        self.review.clicked.connect(self._review)
        self.confirm = QPushButton("Confirm and save", self)
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self._save)
        self.withdraw = QPushButton("Withdraw this saved event…", self)
        self.withdraw.setVisible(event_id is not None)
        self.withdraw.clicked.connect(self._withdraw)
        self.close_button = QPushButton("Close", self)
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.reject)
        for button in (self.review, self.confirm, self.withdraw):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch()
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._prepare)
        self.tabs.currentChanged.connect(self._tab_changed)
        for field in (self.name, self.new_asset_name, self.insurer, self.claim_reference, self.expected, self.reason):
            field.textChanged.connect(self._changed)
        self._default_day = self.event_date.date()
        self.event_date.dateChanged.connect(self._date_changed)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.asset.currentIndexChanged.connect(self._changed)
        self.has_claim.toggled.connect(self._claim_changed)
        self.claim_status.currentIndexChanged.connect(self._changed)
        self.asset_table.itemChanged.connect(self._changed)
        self.valuation.toggled.connect(self._changed)
        for field in (self.valuation.amount, self.valuation.rate, self.valuation.reason):
            field.textChanged.connect(self._changed)
        self.valuation.value_date.dateChanged.connect(self._changed)
        self._kind_changed()
        self._load()

    def _build_disposition(self, kind):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setAlignment(Qt.AlignTop)
        form = QFormLayout()
        self.kind = QComboBox(panel)
        for key, label in KIND_LABELS.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        form.addRow("What happened", self.kind)
        self.name = QLineEdit(panel)
        self.name.setMaxLength(200)
        self.name.setPlaceholderText("For example, Gold watch gift or Bicycle theft")
        form.addRow("Name", self.name)
        self.event_date = _day(parent=panel)
        form.addRow("Ownership / event date", self.event_date)
        self.asset = QComboBox(panel)
        self.asset.setAccessibleName("Gift asset")
        form.addRow("Gift asset", self.asset)
        self.new_asset_name = QLineEdit(panel)
        self.new_asset_name.setPlaceholderText("Nickname for the gifted asset")
        self.new_asset_name.setMaxLength(200)
        form.addRow("New asset nickname", self.new_asset_name)
        self._asset_form = form
        layout.addLayout(form)
        self.ownership_note = _label()
        layout.addWidget(self.ownership_note)
        self.asset_table = _table(
            ("Include", "Asset", "End ownership on", "Recorded purchases", "Cost coverage", "Value estimate"),
            "Assets affected by this sale or loss",
            panel,
        )
        self.asset_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.asset_table, 1)
        self.valuation = AssetValueForm(panel)
        layout.addWidget(self.valuation)
        self.tabs.addTab(panel, "1  Ownership")

    def _build_receipts(self):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        self.proceeds_note = _label()
        layout.addWidget(self.proceeds_note)
        self.has_claim = QCheckBox("Add insurance claim (optional)", panel)
        layout.addWidget(self.has_claim)
        self.claim_fields = QGroupBox("Insurance claim", panel)
        form = QFormLayout(self.claim_fields)
        self.claim_status = QComboBox(self.claim_fields)
        for label, key in (("Open", "open"), ("Settled", "settled"), ("Disputed", "disputed")):
            self.claim_status.addItem(label, key)
        form.addRow("Claim status", self.claim_status)
        self.insurer, self.claim_reference, self.expected = QLineEdit(), QLineEdit(), QLineEdit()
        for field in (self.insurer, self.claim_reference):
            field.setMaxLength(200)
        self.expected.setPlaceholderText("Blank means unknown")
        form.addRow("Insurer (optional)", self.insurer)
        form.addRow("Claim reference (optional)", self.claim_reference)
        form.addRow("Agreed compensation (USD, optional)", self.expected)
        layout.addWidget(self.claim_fields)
        self.receipt_table = _table(
            ("Date", "Recipient account", "Amount", "Evidence / purpose"),
            "Linked proceeds and insurance payouts",
            panel,
        )
        self.receipt_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        install_original_navigation(
            self.receipt_table,
            self,
            self._receipt_original,
            profile=self.profile_path,
            preferences_paths=self.preferences_paths,
        )
        layout.addWidget(self.receipt_table, 1)
        actions = QHBoxLayout()
        self.bank_button = QPushButton("Link bank receipt…", panel)
        self.bank_button.clicked.connect(self._link_bank)
        self.loan_button = QPushButton("Link direct loan payment…", panel)
        self.loan_button.clicked.connect(self._link_loan)
        self.remove_receipt = QPushButton("Remove selected link", panel)
        self.remove_receipt.clicked.connect(self._remove_receipt)
        self.attribute = QPushButton("Attribute amounts (optional)…", panel)
        self.attribute.clicked.connect(self._attribute)
        for button in (self.bank_button, self.loan_button, self.remove_receipt, self.attribute):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.attribution_summary = _label()
        layout.addWidget(self.attribution_summary)
        self.tabs.addTab(panel, "2  Proceeds / claim")

    def _build_preview(self):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        self.preview_note = _label("Open this step to check the exact changes before saving.")
        layout.addWidget(self.preview_note)
        self.effects = _table(
            ("Change", "Account", "Date", "Amount", "Effect"), "Current to proposed asset history changes", panel
        )
        self.effects.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        layout.addWidget(self.effects, 1)
        self.tabs.addTab(panel, "3  Review changes")

    def _load(self):
        self._loading = True
        commands = [
            StoreCommand("asset_events_snapshot"),
            StoreCommand("acquisition_snapshot"),
            StoreCommand("tangible_asset_values"),
        ]
        if self._initial_source:
            commands.append(
                StoreCommand(
                    "asset_receipt_candidates",
                    kwargs={
                        "kind": self._initial_receipt_kind,
                        "event_id": self.event_id,
                        "source_row_id": self._initial_source,
                    },
                )
            )
        self.jobs.submit("snapshot", CompoundCommand("read_set", tuple(commands)))

    def _completed(self, key, result):
        if key == "snapshot":
            self._apply_snapshot(result)
        elif key == "preview":
            try:
                if result.request != self._request():
                    self._preview_timer.start()
                    return
            except ValueError:
                return
            self.preview = result
            names = {item.id: item.name for item in self.snapshot.assets}
            names.update({item.account_id: item.account_name for item in self._receipts})
            if result.request.new_asset is not None:
                names[result.request.new_asset.id] = result.request.new_asset.name
            _fill(
                self.effects,
                tuple(
                    (
                        {
                            "reverse_prior": "Undo prior review entry",
                            "unlink_receipt": "Remove receipt link",
                            "unlink_insurer": "Remove insurer funding",
                            "restore_holding": "Restore ownership",
                            "receipt": "Record receipt",
                            "reuse": "Keep existing entry",
                            "ownership": "Record gift ownership",
                            "disposition": "End ownership",
                        }.get(effect.action, effect.action.replace("_", " ")),
                        getattr(effect, "account_name", None) or names.get(effect.account_id, effect.account_id or "—"),
                        str(effect.accounting_date),
                        _money(effect.amount_minor) if effect.amount_minor not in (None, 0) else "No monetary entry",
                        effect.description,
                    )
                    for effect in result.effects
                ),
            )
            self.preview_note.setText(
                "Accounting corrections undo prior review entries; they do not record new real-world payments. Existing lender payments marked as reused stay unchanged."
                if any(
                    effect.action in {"reverse_prior", "unlink_receipt", "unlink_insurer"} for effect in result.effects
                )
                else "Review these exact changes. Existing payments shown as reused are not posted a second time."
            )
            self.confirm.setEnabled(True)
            set_field_state(self.confirm, "ready")
            set_status(self.status, "ready", "Ready to confirm this exact set of changes.")
        elif key in {"save", "withdraw"}:
            request = self.preview.request if self.preview is not None else None
            self.saved = True
            self._dirty = False
            self._unconfirmed = False
            self.event_id = result.event_id
            self._initial_source = None
            self.preview = None
            self.confirm.setEnabled(False)
            message = (
                "Event withdrawn. Its history is retained; reused lender payments remain posted."
                if key == "withdraw"
                else "Gift received saved. Its independent value remains separate from purchase cost and cash."
                if request is not None and request.kind == "gift"
                else "Sale saved · proceeds not recorded (Unknown). Link a receipt later whenever it is available."
                if request is not None and request.kind == "sale" and not request.receipts
                else "Loss saved · No insurance claim recorded. No payout is required."
                if request is not None
                and request.kind in {"theft", "total_loss"}
                and request.claim_status is None
                and not request.receipts
                else "Changes saved. Link another receipt, return to asset history, or close this window."
            )
            set_status(self.status, "saved", message)
            self.preview_note.setText("These changes have been saved. Edit a choice to prepare a new correction.")
            set_field_state(self.close_button, "ready")
            self._saved_notice = self.status.text()
            if self._close_requested:
                QTimer.singleShot(0, self, self.reject)
            else:
                self._load()

    def _apply_snapshot(self, result):
        self._loading = True
        self.snapshot, acquisitions, values = result[:3]
        if self.event_id is None and self._initial_source:
            owner = next(
                (
                    candidate
                    for candidate in self.snapshot.events
                    if candidate.status == "active"
                    and any(receipt.source_row_id == self._initial_source for receipt in candidate.receipts)
                ),
                None,
            )
            if owner is not None:
                self.event_id = owner.event_id
        self._saved_event = next((event for event in self.snapshot.events if event.event_id == self.event_id), None)
        event = self._saved_event
        wanted_kind = event.kind if event is not None else self.kind.currentData()
        allowed_kinds = (
            ("gift",)
            if event is not None and event.kind == "gift"
            else ("sale", "theft", "total_loss")
            if event is not None or self._initial_source is not None
            else tuple(KIND_LABELS)
        )
        previous = self.kind.blockSignals(True)
        self.kind.clear()
        for key in allowed_kinds:
            self.kind.addItem(KIND_LABELS[key], key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(wanted_kind)))
        self.kind.blockSignals(previous)
        self.kind.setEnabled(not (event is not None and event.kind == "gift"))
        self.kind.setToolTip(
            "Gift ownership stays distinct from a sale or loss. Withdraw this gift record to correct its origin."
            if event is not None and event.kind == "gift"
            else "Sale, theft and total loss changes are checked and confirmed as explicit corrections."
        )
        accounts = self.snapshot.assets
        with_signals = self.event_target.blockSignals(True)
        self.event_target.clear()
        self.event_target.addItem("Start a new event…", None)
        for candidate in self.snapshot.events:
            target_kind = event.kind if event else self.kind.currentData()
            compatible = (
                candidate.kind == "sale" if target_kind == "sale" else candidate.kind in {"theft", "total_loss"}
            )
            if candidate.status == "active" and compatible:
                self.event_target.addItem(f"{candidate.name} · {candidate.event_date}", candidate.event_id)
        self.event_target.setCurrentIndex(max(0, self.event_target.findData(self.event_id)))
        self.event_target.blockSignals(with_signals)
        self.asset.clear()
        self.asset.addItem("Create a new tangible asset…", None)
        for account in accounts:
            self.asset.addItem(account.name, account.id)
        totals = {item.asset_account_id: item for item in acquisitions.totals}
        estimates = {item.account_id: item for item in values}
        wanted = {item.account_id for item in event.assets} if event else {self._initial_asset}
        self.asset_table.setRowCount(len(accounts))
        for row, account in enumerate(accounts):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Checked if account.id in wanted else Qt.Unchecked)
            check.setData(Qt.UserRole, account.id)
            self.asset_table.setItem(row, 0, check)
            self.asset_table.setItem(row, 1, QTableWidgetItem(account.name))
            effective = (
                next((item.effective_date for item in event.assets if item.account_id == account.id), None)
                if event
                else None
            )
            day = _day(
                effective or (event.event_date if event else self.event_date.date().toPython()), self.asset_table
            )
            day.setAccessibleName(f"End ownership date for {account.name}")
            day.dateChanged.connect(self._changed)
            self.asset_table.setCellWidget(row, 2, day)
            total = totals.get(account.id)
            self.asset_table.setItem(
                row, 3, QTableWidgetItem(_money(total.recorded_cost_minor) if total else "Unknown")
            )
            self.asset_table.setItem(
                row,
                4,
                QTableWidgetItem("Partial / unknown" if total is None or total.partial_cost else "Recorded purchase"),
            )
            point = estimates.get(account.id)
            self.asset_table.setItem(
                row,
                5,
                QTableWidgetItem(
                    _money(point.estimated_minor) if point and point.estimated_minor is not None else "Unknown"
                ),
            )
        if event:
            self.kind.setCurrentIndex(self.kind.findData(event.kind))
            self.name.setText(event.name)
            self.event_date.setDate(QDate(event.event_date.year, event.event_date.month, event.event_date.day))
            self._default_day = self.event_date.date()
            self.reason.setText(event.reason)
            self.has_claim.setChecked(event.claim_status is not None)
            self.claim_status.setCurrentIndex(max(0, self.claim_status.findData(event.claim_status)))
            self.insurer.setText(event.insurer)
            self.claim_reference.setText(event.claim_reference)
            self.expected.setText(
                "" if event.expected_compensation_minor is None else _decimal(event.expected_compensation_minor)
            )
            self._receipts = list(event.receipts)
            self._attributions = event.attributions
            if event.assets:
                self.asset.setCurrentIndex(max(0, self.asset.findData(event.assets[0].account_id)))
            if event.kind == "gift" and event.gift_value_minor is not None:
                self.valuation.setChecked(True)
                self.valuation.amount.setText(_decimal(event.gift_value_minor))
                self.valuation.rate.setText(
                    "" if event.gift_annual_rate_basis_points is None else _decimal(event.gift_annual_rate_basis_points)
                )
                value_day = event.gift_value_date or event.event_date
                self.valuation.value_date.setDate(QDate(value_day.year, value_day.month, value_day.day))
                self.valuation.reason.setText(event.gift_value_reason or event.reason)
        elif self._initial_asset:
            self.asset.setCurrentIndex(max(0, self.asset.findData(self._initial_asset)))
        if self._initial_source and len(result) > 3:
            found = result[3]
            if found:
                identities = {item.identity for item in self._receipts}
                self._receipts.extend(item for item in found if item.identity not in identities)
            elif not any(item.source_row_id == self._initial_source for item in self._receipts):
                self.status.setText(
                    "The selected transaction is unavailable for this event. It may already be used; choose another receipt or resolve its existing link."
                )
        self._kind_changed()
        self._loading = False
        self._render_receipts()
        self._dirty = False
        self.confirm.setEnabled(False)
        active = event is None or event.status == "active"
        self.withdraw.setVisible(event is not None)
        self.withdraw.setEnabled(event is not None and active)
        self.review.setEnabled(active)
        if getattr(self, "_saved_notice", None):
            set_status(self.status, "saved", self._saved_notice)
        if self._initial_source and not event:
            self.tabs.setCurrentIndex(1)

    def _target_changed(self, *_args):
        if self._loading or self.jobs.pending:
            return
        if (
            self._dirty
            and QMessageBox.question(
                self,
                "Replace this unsaved draft?",
                "Load another event? Unsaved changes in this form will be discarded.",
            )
            != QMessageBox.Yes
        ):
            previous = self.event_target.blockSignals(True)
            self.event_target.setCurrentIndex(max(0, self.event_target.findData(self.event_id)))
            self.event_target.blockSignals(previous)
            return
        self.event_id = self.event_target.currentData()
        self._receipts = []
        self._attributions = ()
        if self.event_id is None:
            self._loading = True
            self.name.clear()
            self.reason.setText("Initial Review")
            self.has_claim.setChecked(False)
            self.insurer.clear()
            self.claim_reference.clear()
            self.expected.clear()
        self._load()

    def _date_changed(self, day):
        if not self._loading:
            for row in range(self.asset_table.rowCount()):
                field = self.asset_table.cellWidget(row, 2)
                if field.date() == self._default_day:
                    field.setDate(day)
            if self.valuation.value_date.date() == self._default_day:
                self.valuation.value_date.setDate(day)
        self._default_day = day
        self._changed()

    def _kind_changed(self, *_args):
        kind = self.kind.currentData()
        gift, sale = kind == "gift", kind == "sale"
        self.asset_table.setVisible(not gift)
        self._asset_form.setRowVisible(self.asset, gift)
        self._asset_form.setRowVisible(self.new_asset_name, gift and self.asset.currentData() is None)
        self.valuation.setVisible(gift)
        self.tabs.setTabVisible(1, not gift)
        self.tabs.setTabEnabled(1, not gift)
        self.tabs.setTabText(0, "1  Gift received" if gift else "1  Sale or loss")
        self.tabs.setTabText(1, "2  Sale proceeds" if sale else "2  Claim & payouts")
        self.tabs.setTabText(2, "2  Review changes" if gift else "3  Review changes")
        self.has_claim.setVisible(not gift and not sale)
        self.loan_button.setVisible(not gift and not sale)
        self.claim_fields.setVisible(not gift and not sale and self.has_claim.isChecked())
        self.bank_button.setText("Link sale receipt…" if sale else "Link bank receipt…")
        self.ownership_note.setText(
            "Records ownership without a purchase or payment. The optional value estimate does not establish purchase cost."
            if gift
            else "End ownership of the selected assets. Their loans remain unchanged. Recorded purchases below are context; Review changes shows the exact carrying amount removed."
        )
        self.proceeds_note.setText(
            "Link sale receipts now or later. No receipt means proceeds are unknown; it does not prevent recording the sale."
            if sale
            else "An uninsured loss is complete without a claim. Add insurance details or link actual payouts only when applicable."
        )
        self.context.setText(
            KIND_LABELS.get(kind, kind) + (" · Saved history" if self._saved_event else " · New draft")
        )
        self._changed()

    def _claim_changed(self, *_args):
        self.claim_fields.setVisible(self.kind.currentData() not in {"gift", "sale"} and self.has_claim.isChecked())
        self._changed()

    def _changed(self, *_args):
        if self._loading:
            return
        self._dirty = True
        self._saved_notice = None
        self.preview = None
        self.confirm.setEnabled(False)
        self.context.setText(
            KIND_LABELS.get(self.kind.currentData(), self.kind.currentText())
            + (" · Unsaved correction" if self._saved_event is not None else " · Unsaved draft")
        )
        set_status(
            self.status,
            "ready",
            "Unsaved correction. Review the changes before confirming; saved history has not changed."
            if self._saved_event is not None
            else "Unsaved draft. Review the changes before confirming.",
        )
        self.preview_note.setText("Choices changed. Review changes will prepare the current exact effects.")
        _fill(self.effects, ())
        set_field_state(self.close_button, "neutral")
        set_field_state(self.review, "ready")
        self._asset_form.setRowVisible(
            self.new_asset_name, self.kind.currentData() == "gift" and self.asset.currentData() is None
        )
        self.valuation.update_cues()
        set_field_state(self.new_asset_name, "ready" if self.new_asset_name.text().strip() else "required")
        set_field_state(self.kind, "ready")
        set_field_state(self.event_date, "ready")
        set_field_state(self.name, "ready" if self.name.text().strip() else "required")
        set_field_state(self.reason, "ready" if self.reason.text().strip() else "required")
        self._update_totals()
        if self.tabs.currentIndex() == 2 and not self.jobs.writing:
            self._preview_timer.start()

    def _request(self):
        kind = self.kind.currentData()
        gift = kind == "gift"
        if not self.name.text().strip():
            raise ValueError("Name this gift, sale or loss.")
        if not self.reason.text().strip():
            raise ValueError("Enter a review note explaining this change.")
        new_asset = None
        if gift:
            account_id = self.asset.currentData()
            if account_id is None:
                if not self.new_asset_name.text().strip():
                    raise ValueError("Enter a nickname for the gifted asset.")
                new_asset = FinancialAccount(
                    self._new_asset_id, self.new_asset_name.text().strip(), "asset", None, product_type="tangible_asset"
                )
                account_ids = ()
            else:
                account_ids = (account_id,)
            point = self.valuation.proposal()
        else:
            account_ids = tuple(
                self.asset_table.item(row, 0).data(Qt.UserRole)
                for row in range(self.asset_table.rowCount())
                if self.asset_table.item(row, 0).checkState() == Qt.Checked
            )
            point = None
            if not account_ids and not self._receipts:
                raise ValueError("Choose an affected asset or link a receipt. A receipt alone does not end ownership.")
        has_claim = kind not in {"gift", "sale"} and self.has_claim.isChecked()
        expected = _typed_minor(self.expected.text()) if has_claim and self.expected.text().strip() else None
        return AssetEventRequest(
            kind=kind,
            name=self.name.text().strip(),
            event_date=self.event_date.date().toPython(),
            reason=self.reason.text().strip(),
            asset_account_ids=account_ids,
            event_id=self.event_id,
            expected_version=self._saved_event.version if self._saved_event else None,
            claim_status=self.claim_status.currentData() if has_claim else None,
            insurer=self.insurer.text().strip() if has_claim else "",
            claim_reference=self.claim_reference.text().strip() if has_claim else "",
            expected_compensation_minor=expected,
            receipts=tuple(AssetReceiptSelection(row.kind, row.identity) for row in self._receipts) if not gift else (),
            attributions=self._attributions if not gift else (),
            gift_value_minor=point.amount_minor if point else None,
            gift_annual_rate_basis_points=point.annual_rate_basis_points if point else None,
            gift_value_date=point.value_date if point else None,
            gift_value_reason=point.reason if point else "",
            new_asset=new_asset,
            disposition_dates=tuple(
                (self.asset_table.item(row, 0).data(Qt.UserRole), self.asset_table.cellWidget(row, 2).date().toPython())
                for row in range(self.asset_table.rowCount())
                if self.asset_table.item(row, 0).checkState() == Qt.Checked
            )
            if not gift
            else (),
        )

    def _tab_changed(self, position):
        if position == 2 and not self._loading:
            self._prepare()

    def _review(self):
        self.tabs.setCurrentIndex(2)
        if self.tabs.currentIndex() == 2:
            self._prepare()

    def _prepare(self):
        if self._loading or self.jobs.writing or self._unconfirmed:
            return
        self._preview_timer.stop()
        self.preview = None
        self.confirm.setEnabled(False)
        try:
            request = self._request()
        except ValueError as error:
            self.preview_note.setText(str(error))
            set_status(self.status, "required", str(error))
            _fill(self.effects, ())
            return
        self.preview_note.setText("Checking the proposed changes against saved ownership and transaction links…")
        self.jobs.submit("preview", StoreCommand("preview_asset_event", (request,)))

    def _save(self):
        if self.preview is None or self.jobs.pending or self._unconfirmed:
            return
        self._preview_timer.stop()
        self.confirm.setEnabled(False)
        self.jobs.submit("save", StoreCommand("confirm_asset_event", (self.preview,)), write=True)

    def _withdraw(self):
        if self._saved_event is None or self.jobs.pending:
            return
        reason, accepted = QInputDialog.getText(
            self, "Withdraw saved asset event", "Reason for withdrawal (history is retained)"
        )
        if not accepted or not reason.strip():
            return
        if (
            QMessageBox.question(
                self,
                "Confirm withdrawal",
                "Withdraw this event and reverse only its own financial entries? Reused lender payments stay posted. Review dependent links if this is refused.",
            )
            != QMessageBox.Yes
        ):
            return
        self.jobs.submit(
            "withdraw",
            StoreCommand(
                "withdraw_asset_event", (self._saved_event.event_id, self._saved_event.version, reason.strip())
            ),
            write=True,
        )

    def _link_bank(self):
        self._link("bank")

    def _link_loan(self):
        self._link("loan")

    def _link(self, kind):
        if self.jobs.pending:
            return
        dialog = AssetReceiptPicker(
            self.profile_path, self, preferences_paths=self.preferences_paths, kind=kind, event_id=self.event_id
        )
        try:
            if dialog.exec() == QDialog.Accepted and dialog.selected is not None:
                candidate = dialog.selected
                if candidate.identity not in {item.identity for item in self._receipts}:
                    self._receipts.append(candidate)
                    self._render_receipts()
                    self._changed()
        finally:
            dialog.deleteLater()

    def _render_receipts(self):
        _fill(
            self.receipt_table,
            tuple(
                (
                    str(item.accounting_date),
                    item.account_name,
                    _money(item.amount_minor),
                    "Existing lender payment reused · " + item.description if item.kind == "loan" else item.description,
                )
                for item in self._receipts
            ),
        )
        self._update_totals()
        self.attribute.setEnabled(bool(self._receipts))

    def _update_totals(self):
        total = sum(item.amount_minor for item in self._receipts)
        unassigned = total - sum(item.amount_minor for item in self._attributions)
        message = f"Accounted receipts / payments: {_money(total)} · Unassigned: {_money(unassigned)}. Unassigned amounts are valid."
        if (
            self.kind.currentData() not in {"gift", "sale"}
            and self.has_claim.isChecked()
            and self.expected.text().strip()
        ):
            try:
                expected = _typed_minor(self.expected.text())
            except ValueError:
                pass
            else:
                message += f" Agreed compensation: {_money(expected)} · Difference from actual payments: {_money(expected - total)}."
        self.attribution_summary.setText(message)

    def _remove_receipt(self):
        position = self.receipt_table.currentRow()
        if position >= 0:
            removed = self._receipts.pop(position)
            self._attributions = tuple(row for row in self._attributions if row.receipt_identity != removed.identity)
            self._render_receipts()
            self._changed()

    def _attribute(self):
        if not self._receipts or self.jobs.pending:
            return
        selected_ids = {
            self.asset_table.item(row, 0).data(Qt.UserRole)
            for row in range(self.asset_table.rowCount())
            if self.asset_table.item(row, 0).checkState() == Qt.Checked
        }
        assets = tuple(asset for asset in self.snapshot.assets if asset.id in selected_ids)
        dialog = AssetAttributionDialog(
            self._receipts, assets, self._attributions, self, allow_other=self.kind.currentData() != "sale"
        )
        try:
            if dialog.exec() == QDialog.Accepted:
                self._attributions = dialog.result_rows
                self._render_receipts()
                self._changed()
        finally:
            dialog.deleteLater()

    def _receipt_original(self, index):
        item = self._receipts[index.row()]
        return (
            OriginalRowRequest(item.source_row_id, None, item.description)
            if item.source_row_id
            else OriginalJournalRequest(item.entry_key, item.description)
            if item.entry_key
            else None
        )

    def _busy(self, pending):
        super()._busy(pending)
        self.tabs.setEnabled(not self.jobs.writing and not self._loading)
        self.reason.setEnabled(not self.jobs.writing)
        active = self._saved_event is None or self._saved_event.status == "active"
        self.review.setEnabled(not pending and self.snapshot is not None and not self._unconfirmed and active)
        self.confirm.setEnabled(not pending and self.preview is not None and not self._unconfirmed)
        self.withdraw.setEnabled(
            not pending
            and self._saved_event is not None
            and self._saved_event.status == "active"
            and not self._unconfirmed
        )

    def _failed(self, key, error):
        self.preview = None
        self.confirm.setEnabled(False)
        if isinstance(error, ProfileCommitUncertain):
            self._unconfirmed = True
            self.review.setEnabled(False)
            set_status(
                self.status,
                "blocked",
                "The save outcome is unconfirmed. Close and reopen asset history to reconcile saved work before trying again.",
            )
        else:
            set_status(self.status, "blocked", "Changes were not confirmed. Saved work is retained. " + str(error))
        if key == "preview":
            self.preview_note.setText(self.status.text())

    def reject(self):
        if self.jobs.writing:
            super().reject()
            return
        if (
            self._dirty
            and QMessageBox.question(
                self,
                "Discard unsaved asset changes?",
                "Close without saving these changes? Existing saved history will remain.",
            )
            != QMessageBox.Yes
        ):
            return
        self._preview_timer.stop()
        super().reject()

    def closeEvent(self, event):
        if self.jobs.writing:
            self._close_requested = True
            event.ignore()
            self.status.setText("Finishing the confirmed save before closing.")
            return
        if (
            self._dirty
            and QMessageBox.question(
                self,
                "Discard unsaved asset changes?",
                "Close without saving these changes? Existing saved history will remain.",
            )
            != QMessageBox.Yes
        ):
            event.ignore()
            return
        self._preview_timer.stop()
        super().closeEvent(event)


def _decimal(minor):
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    return f"{sign}{whole}.{cents:02d}"


class AssetHistory(_AssetDialog):
    def __init__(self, profile, parent=None, *, preferences_paths, asset_account_id=None):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.asset_account_id = asset_account_id
        self.snapshot = None
        self.events = ()
        self.setWindowTitle("Asset history")
        self.resize(1000, 650)
        layout = QVBoxLayout(self)
        self.summary = _label(
            "Read gift ownership, sales, losses and optional insurance claims. Purchases and financing remain in their original history."
        )
        layout.addWidget(self.summary)
        self.scope = QComboBox(self)
        self.scope.setAccessibleName("Asset history account scope")
        self.scope.addItem("All tangible assets and receipt-only events", None)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        layout.addWidget(self.scope)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        actions = QHBoxLayout()
        self.gift = QPushButton("Record gift received…", self)
        self.gift.clicked.connect(self._gift)
        self.sale = QPushButton("Record sale…", self)
        self.sale.clicked.connect(self._sale)
        self.loss = QPushButton("Record loss…", self)
        self.loss.clicked.connect(self._loss)
        self.reload = QPushButton("Refresh", self)
        self.reload.clicked.connect(self.refresh)
        for button in (self.gift, self.sale, self.loss, self.reload):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.table = _table(
            ("Date", "Event", "Kind", "Assets", "Accounted proceeds", "Claim", "State"), "Saved asset history", self
        )
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.itemDoubleClicked.connect(self._open)
        layout.addWidget(self.table, 1)
        self.details = _label()
        self.details.setMinimumHeight(70)
        layout.addWidget(self.details)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.open = buttons.addButton("View / edit selected event…", QDialogButtonBox.ActionRole)
        self.open.clicked.connect(self._open)
        self.open.setEnabled(False)
        self.open.setAutoDefault(False)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Close).setAutoDefault(False)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self):
        self.jobs.submit("snapshot", StoreCommand("asset_events_snapshot"))

    def _completed(self, _key, snapshot):
        self.snapshot = snapshot
        blocked = self.scope.blockSignals(True)
        selected = self.scope.currentData() if self.scope.count() > 1 else self.asset_account_id
        self.scope.clear()
        self.scope.addItem("All tangible assets and receipt-only events", None)
        for asset in snapshot.assets:
            self.scope.addItem(asset.name, asset.id)
        self.scope.setCurrentIndex(max(0, self.scope.findData(selected)))
        self.scope.blockSignals(blocked)
        self._scope_changed()

    def _scope_changed(self, *_args):
        if self.snapshot is None:
            return
        self.asset_account_id = self.scope.currentData()
        self.events = tuple(
            event
            for event in self.snapshot.events
            if self.asset_account_id is None or any(asset.account_id == self.asset_account_id for asset in event.assets)
        )
        _fill(
            self.table,
            tuple(
                (
                    str(event.event_date),
                    event.name,
                    KIND_LABELS[event.kind],
                    ", ".join(asset.account_name for asset in event.assets) or "Not identified",
                    _money(event.proceeds_minor)
                    if event.receipts
                    else "Not applicable · gift"
                    if event.kind == "gift"
                    else "Unknown / none recorded",
                    event.claim_status.title()
                    if event.claim_status
                    else "No claim"
                    if event.kind in {"theft", "total_loss"}
                    else "—",
                    "Recorded" if event.status == "active" else event.status.title(),
                )
                for event in self.events
            ),
        )
        self.status.setText(
            f"{len(self.events)} saved events · Gift values are independent estimates. A loss without an insurance claim is complete."
        )
        if self.events:
            self.table.selectRow(0)
        self._selected()

    def _selected(self):
        position = self.table.currentRow()
        self.open.setEnabled(position >= 0 and not self.jobs.pending)
        if position < 0:
            self.details.clear()
            return
        event = self.events[position]
        if event.kind == "gift":
            value = (
                "Value unknown"
                if event.gift_value_minor is None
                else f"Independent value {_money(event.gift_value_minor)} as of {event.gift_value_date or event.event_date}"
            )
            self.details.setText(
                f"Gift received on {event.event_date} · {value}. No purchase or payment was posted.\n{event.reason}"
            )
            return
        recorded = ", ".join(
            f"{asset.account_name}: {_money(asset.carrying_minor)} · {'complete recorded cost' if asset.cost_complete else 'complete cost unknown'}"
            for asset in event.assets
        )
        self.details.setText(
            f"{recorded or 'No asset ownership change recorded.'}\n{event.reason}\n{len(event.receipts)} actual receipts / direct lender payments · {_money(event.unassigned_minor)} not assigned to an asset or compensation purpose."
        )

    def _edit(self, kind, event_id=None):
        if self.jobs.pending:
            return
        dialog = AssetEventEditor(
            self.profile_path,
            self,
            preferences_paths=self.preferences_paths,
            kind=kind,
            event_id=event_id,
            asset_account_id=self.asset_account_id,
        )
        try:
            dialog.exec()
            self.saved = self.saved or dialog.saved
        finally:
            dialog.deleteLater()
        self.refresh()

    def _gift(self):
        self._edit("gift")

    def _sale(self):
        self._edit("sale")

    def _loss(self):
        self._edit("theft")

    def _open(self, *_args):
        position = self.table.currentRow()
        if position >= 0:
            event = self.events[position]
            self._edit(event.kind, event.event_id)


class EstimatedNetWorth(_AssetDialog):
    def __init__(self, profile, parent=None, *, preferences_paths, as_of=None):
        super().__init__(parent)
        self._setup(profile, preferences_paths)
        self.snapshot = None
        self.setWindowTitle("Estimated net worth")
        self.resize(1000, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Owned tangible estimates replace their recorded cost here; they are counted once. Other accounts use qualified journal positions. This does not change the books."
            )
        )
        row = QHBoxLayout()
        row.addWidget(QLabel("As of", self))
        self.as_of = _day(as_of, self)
        row.addWidget(self.as_of)
        self.refresh_button = QPushButton("Refresh estimate", self)
        self.refresh_button.clicked.connect(self.refresh)
        row.addWidget(self.refresh_button)
        row.addStretch()
        layout.addLayout(row)
        self.summary = _label()
        self.summary.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(self.summary)
        self.activity = ReviewActivity(self)
        layout.addWidget(self.activity)
        self.table = _table(
            ("Account / asset", "Included amount", "Basis", "Qualification"),
            "Estimated net worth inputs and unknown values",
            self,
        )
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        self.status = _label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.export_button = buttons.addButton("Export this estimate…", QDialogButtonBox.ActionRole)
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.as_of.dateChanged.connect(self._invalidate_date)
        self.refresh()

    def refresh(self):
        self.snapshot = None
        self.export_button.setEnabled(False)
        self.summary.setText("Reading estimated net worth…")
        _fill(self.table, ())
        self.jobs.submit(
            "snapshot", StoreCommand("estimated_net_worth_snapshot", kwargs={"as_of": self.as_of.date().toPython()})
        )

    def _invalidate_date(self, *_args):
        self.snapshot = None
        self.export_button.setEnabled(False)
        self.summary.setText("Date changed · refresh the estimate")
        self.status.setText("Refresh to read values at the selected date.")
        _fill(self.table, ())

    def _completed(self, key, snapshot):
        if key == "export":
            self.status.setText(
                "The displayed estimate was exported. Its date, qualifications and unknown values are retained."
            )
            self.export_button.setEnabled(self.snapshot is not None)
            return
        if snapshot.as_of != self.as_of.date().toPython():
            return
        self.snapshot = snapshot
        self.export_button.setEnabled(True)
        self.summary.setText(
            ("Estimated net worth" if snapshot.complete else "Known subtotal · incomplete estimate")
            + f": {_money(snapshot.known_total_minor)}"
        )
        _fill(
            self.table,
            tuple(
                (
                    row.account_name,
                    "Unknown" if row.amount_minor is None else _money(row.amount_minor),
                    row.basis.replace("_", " "),
                    row.qualification.replace("_", " "),
                )
                for row in snapshot.rows
            ),
        )
        self.status.setText(
            f"As of {snapshot.as_of} · All profile accounts · Owned tangible estimates {_money(snapshot.tangible_total_minor)} · {len(snapshot.unknown_account_ids)} accounts / assets with unknown amounts. Missing values are not zero."
            + (
                " Coverage, pending activity or valuation limits prevent a complete estimate; see each row's qualifications."
                if not snapshot.complete
                else ""
            )
        )

    def _export(self):
        if self.snapshot is None or self.jobs.pending:
            return
        destination, _selected = QFileDialog.getSaveFileName(
            self,
            "Export displayed net-worth estimate",
            str(self.profile_path.with_name(f"estimated-net-worth-{self.snapshot.as_of}.xlsx")),
            "Excel workbooks (*.xlsx)",
        )
        if not destination:
            return
        path = Path(destination)
        if not path.suffix:
            path = path.with_suffix(".xlsx")
        self.export_button.setEnabled(False)
        self.jobs.submit(
            "export", ExternalCommand("export_estimated_net_worth", (self.snapshot, path)), write=True, connection=False
        )

    def _busy(self, pending):
        super()._busy(pending)
        self.as_of.setEnabled(not self.jobs.writing)
        self.refresh_button.setEnabled(not pending)
        self.export_button.setEnabled(not pending and self.snapshot is not None)
        if self.jobs.writing:
            self.activity.set_message("Exporting the displayed estimate…")


def open_asset_event(
    profile,
    parent,
    *,
    preferences_paths,
    kind=None,
    event_id=None,
    asset_account_id=None,
    source_row_id=None,
    receipt_kind="bank",
):
    """Open a finite event editor or shared history; return whether saved work changed."""
    dialog = (
        AssetHistory(profile, parent, preferences_paths=preferences_paths, asset_account_id=asset_account_id)
        if kind is None and event_id is None
        else AssetEventEditor(
            profile,
            parent,
            preferences_paths=preferences_paths,
            kind=kind or "sale",
            event_id=event_id,
            asset_account_id=asset_account_id,
            source_row_id=source_row_id,
            receipt_kind=receipt_kind,
        )
    )
    try:
        dialog.exec()
        return dialog.saved
    finally:
        dialog.deleteLater()
