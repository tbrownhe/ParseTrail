"""Explicit destination review; financial proofs and posting remain in the service."""

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.gui.details_disclosure import DetailsDisclosure
from parsetrail.gui.evidence_preview import _money, preview_saved_source
from parsetrail.gui.form_state import install_form_styles, set_field_state
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.preferences_request import update_preference
from parsetrail.gui.profile_jobs import ProfileJobs


class LoanDisbursementReview(QDialog):
    def __init__(self, workspace, parent=None, *, source_sha256, focus_row_id):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace, self.source_sha256, self.row_id = workspace, source_sha256, focus_row_id
        self.snapshot = self.preview = self.row = None
        self.accounts, self.categories, self.resolution_states = {}, {}, {}
        self._rendering = False
        self.initial_posting_succeeded = False
        self.outcome_may_have_changed = False
        self._unconfirmed = None
        self._submitted_preview = None
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.setWindowTitle("Review loan disbursement")
        self.resize(820, 620)
        layout = QVBoxLayout(self)
        title = QLabel("Review loan disbursement")
        title.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(title)
        self.facts = QLabel("Loading source evidence…")
        self.facts.setTextFormat(Qt.PlainText)
        self.facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.facts.setWordWrap(True)
        layout.addWidget(self.facts)
        explanation = QLabel(
            "Where did this borrowing go? The export does not establish its destination. "
            "Inspect supporting evidence before choosing a use."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.assumed_dates = QCheckBox("Allow the activity date as an assumed accounting date")
        self.assumed_dates.setChecked(workspace.preferences().allow_assumed_posting_dates)
        self.assumed_dates.toggled.connect(self._toggle_dates)
        layout.addWidget(self.assumed_dates)
        self.form = QFormLayout()
        self.route = QComboBox()
        self.route.setAccessibleName("Disbursement destination evidence")
        self.route.addItem("Choose a destination…", None)
        self.route.addItem("Paid directly to the school — expense", "expense")
        self.route.addItem("Received in my bank account", "funding")
        self.route.addItem("Destination still unknown — leave unreviewed", "unknown")
        self.route.currentIndexChanged.connect(self._draft_changed)
        self.form.addRow("Destination *", self.route)
        self.category = QComboBox()
        self.category.setAccessibleName("School expense category")
        self.category.setMinimumContentsLength(24)
        self.category.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.category.currentIndexChanged.connect(self._draft_changed)
        self.form.addRow("Expense category *", self.category)
        self.bank = QComboBox()
        self.bank.setAccessibleName("Receiving bank account")
        self.bank.setMinimumContentsLength(24)
        self.bank.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.bank.currentIndexChanged.connect(self._draft_changed)
        self.form.addRow("Receiving bank *", self.bank)
        self.reference = QLineEdit()
        self.reference.setMaxLength(500)
        self.reference.setPlaceholderText("School statement, receipt or other inspected evidence")
        self.reference.textChanged.connect(self._draft_changed)
        self.form.addRow("Supporting reference *", self.reference)
        self.reason = QLineEdit()
        self.reason.setMaxLength(500)
        self.reason.setPlaceholderText("Explain the destination and category you reviewed")
        self.reason.textChanged.connect(self._draft_changed)
        self.form.addRow("Review reason *", self.reason)
        layout.addLayout(self.form)
        self.effects = QLabel()
        self.effects.setTextFormat(Qt.PlainText)
        self.effects.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.effects.setWordWrap(True)
        layout.addWidget(self.effects)
        limits = QLabel(
            "Principal-only scope. The source activity date is observed, not a printed posting date. "
            "Opening balance and complete obligation remain unknown."
        )
        limits.setWordWrap(True)
        layout.addWidget(limits)
        layout.addStretch(1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        correction = QWidget()
        correction_form = self.correction_form = QFormLayout(correction)
        correction_form.setContentsMargins(0, 0, 0, 0)
        self.correction_reason = QLineEdit()
        self.correction_reason.setMaxLength(500)
        self.correction_reason.setPlaceholderText("Enter a fresh withdrawal reason")
        self.correction_reason.textChanged.connect(self._saved_actions)
        correction_form.addRow("Withdrawal reason *", self.correction_reason)
        self.withdraw = QPushButton("Withdraw disbursement…")
        self.withdraw.clicked.connect(self._withdraw)
        correction_form.addRow(self.withdraw)
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.history.setAccessibleName("Disbursement posting and withdrawal history")
        self.history.setMinimumHeight(90)
        self.history.setMaximumHeight(170)
        correction_form.addRow(self.history)
        self.correction = DetailsDisclosure(correction, self, subject="disbursement history and correction")
        self.correction.button.setText("History and correction…")
        layout.addWidget(self.correction)
        actions = QHBoxLayout()
        self.confirm = QPushButton("Review exact posting…")
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self._confirm)
        actions.addWidget(self.confirm)
        self.original = QPushButton("View source evidence…")
        self.original.clicked.connect(self._open_source)
        actions.addWidget(self.original)
        self.reload = QPushButton("Reload")
        self.reload.clicked.connect(self.refresh)
        actions.addWidget(self.reload)
        actions.addStretch()
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._draft_changed()
        self.refresh()

    def refresh(self):
        self.jobs.submit(
            "snapshot",
            CompoundCommand("loan_disbursement_workspace", (self.source_sha256, self.workspace.preferences())),
        )

    def _event(self):
        return (
            next(
                (event for event in self.snapshot.events if event.row_id == self.row_id and event.status == "active"),
                None,
            )
            if self.snapshot
            else None
        )

    def _completed(self, key, result):
        if key == "snapshot":
            self.snapshot, accounts, categories, resolution = result
            self.row = next((row for row in self.snapshot.rows if row.row_id == self.row_id), None)
            self.accounts = {account.id: account for account in accounts}
            self.categories = {category.id: category for category in categories if category.kind == "expense"}
            self.resolution_states = dict(resolution)
            self._rendering = True
            category, bank = self.category.currentData(), self.bank.currentData()
            self.category.clear()
            self.category.addItem("Choose an expense category…", None)
            for item in self.categories.values():
                self.category.addItem(item.name, item.id)
                self.category.setItemData(self.category.count() - 1, item.name, Qt.ToolTipRole)
            self.bank.clear()
            self.bank.addItem("Choose the receiving bank account…", None)
            for account in accounts:
                if (
                    account.kind == "asset"
                    and account.tracking_scope in {"account_total", "cash_component"}
                    and account.product_type not in {"tangible_asset", "investment"}
                ):
                    self.bank.addItem(account.name, account.id)
                    self.bank.setItemData(self.bank.count() - 1, account.name, Qt.ToolTipRole)
            self.category.setCurrentIndex(max(0, self.category.findData(category)))
            self.bank.setCurrentIndex(max(0, self.bank.findData(bank)))
            if self.row:
                self.facts.setText(
                    f"{self.row.account_name or 'Unassigned loan'} · Source total {_money(self.row.principal_minor)}\n"
                    f"Observed activity date {self.row.activity_date}. "
                    + (
                        "Admitted principal-only disbursement · interest $0.00 · fees $0.00"
                        if not self.row.blockers
                        else "Disbursement prerequisites are incomplete. Inspect the printed component amounts in source evidence."
                    )
                )
            event = self._event()
            if event:
                self.route.setCurrentIndex(self.route.findData(event.mode))
                target = self.category if event.mode == "expense" else self.bank
                target.setCurrentIndex(max(0, target.findData(event.destination_account_id)))
                self.reference.setText(event.destination_reference or "")
                self.reason.setText(event.reason)
            events = [event for event in self.snapshot.events if event.row_id == self.row_id]
            self.history.setPlainText("\n\n".join(self._history_text(event) for event in events))
            self._rendering = False
            self._draft_changed()
            if self._unconfirmed is not None:
                operation, preview = self._unconfirmed
                self._unconfirmed = None
                event = self._event()
                self._saved_actions()
                self.effects.setText("Saved · " + self._summary(event) if event else "")
                if operation == "post" and event is not None and preview is not None:
                    if tuple(entry.key for entry in preview.entries) == event.entry_keys:
                        self.initial_posting_succeeded = True
                self.status.setText(
                    "Saved history reloaded after an unconfirmed outcome. "
                    + (
                        "This disbursement is posted; inspect its saved details."
                        if event
                        else "No active posting remains. Inspect history and review before posting again."
                    )
                )
        elif key == "preview":
            self.preview = result
            self.effects.setText(self._summary(result))
            self.status.setText("Exact posting checked. Review and confirm to save; nothing has posted yet.")
            self.confirm.setEnabled(not self.jobs.pending)
            set_field_state(self.confirm, "ready" if self.confirm.isEnabled() else "neutral")
        else:
            if key == "post":
                self.initial_posting_succeeded = True
            self.preview = None
            self.correction_reason.clear()
            self.correction.button.setChecked(False)
            self.refresh()

    def _summary(self, event):
        amount = _money(event.principal_minor)
        account = self.accounts.get(event.account_id)
        loan = account.name if account else self.row.account_name
        day = getattr(event, "effective_date", None) or self.row.activity_date
        text = f"MOHELA Disbursement · source activity {self.row.activity_date}. {loan}: principal debt increases {amount}; interest $0.00; fees $0.00. "
        text += f"Accounting date {day} (assumed from the observed activity date). "
        if event.mode == "expense":
            category = self.categories.get(event.destination_account_id)
            text += (
                f"School-direct expense {amount} to {category.name if category else 'retained expense category'}. "
                f"Supporting reference: {event.destination_reference}. No bank or clearing entry is created. "
            )
        else:
            bank = self.accounts.get(event.destination_account_id)
            text += (
                f"Expected receiving bank: {bank.name if bank else 'retained bank'}. "
                f"Financing clearing increases {amount}; no bank receipt is posted here. "
                "Match the actual receipt separately in Transfers at its own date. "
            )
        return text + f"Review reason: {event.reason}."

    def _history_text(self, event):
        text = f"{event.status.title()} disbursement"
        if event.status == "withdrawn":
            text += " — original posting reversed"
        text += "\nOriginal reviewed effects: " + self._summary(event)
        withdrawal_reason = getattr(event, "withdrawal_reason", None)
        if withdrawal_reason:
            text += "\nWithdrawal reason: " + withdrawal_reason
        return text + f"\nTechnical event reference: {event.event_id}"

    def _draft_changed(self, *_args):
        if self._rendering or self.jobs.writing:
            return
        self.jobs.cancel_reads()
        self.preview = None
        self.confirm.setEnabled(False)
        route = self.route.currentData()
        self.form.setRowVisible(self.category, route == "expense")
        self.form.setRowVisible(self.reference, route == "expense")
        self.form.setRowVisible(self.bank, route == "funding")
        self.form.setRowVisible(self.reason, route in {"expense", "funding"})
        self._saved_actions()
        if self._unconfirmed is not None:
            self.status.setText("Save outcome unconfirmed. Reload saved history before reviewing or retrying.")
            return
        event = self._event()
        if event:
            self.effects.setText("Saved · " + self._summary(event))
            self.status.setText(
                "Posted. Inspect history or withdraw before making a fresh review. Withdrawal and a new posting are separate actions."
            )
            return
        self.effects.clear()
        if self.row is None:
            self.status.setText(
                "Loading supported disbursement evidence…"
                if self.snapshot is None
                else "This row cannot be reviewed as a disbursement. Inspect the source evidence."
            )
            return
        if self.row.blockers:
            self.status.setText(
                "Unreviewed. This disbursement is not admitted for posting. Inspect the source components, account assignment and occurrence review. "
                + ", ".join(self.row.blockers)
            )
            return
        if route == "unknown":
            self.status.setText(
                "Destination remains unknown. Close to leave this row unreviewed; nothing will be saved."
            )
            return
        if route is None:
            self.status.setText("Choose the destination supported by evidence. No destination is selected.")
            return
        destination = self.category.currentData() if route == "expense" else self.bank.currentData()
        if (
            destination is None
            or (route == "expense" and not self.reference.text().strip())
            or not self.reason.text().strip()
        ):
            self.status.setText(
                "Select the expense category and enter an inspected supporting reference and review reason."
                if route == "expense"
                else "Select the receiving bank account and enter a review reason."
            )
            return
        if not self.workspace.preferences().allow_assumed_posting_dates:
            self.status.setText("Allow the observed activity date as an assumed accounting date before posting.")
            return
        kwargs = {
            "preferences": self.workspace.preferences(),
            "expected_basis_sha256": self.snapshot.basis_sha256,
            "reason": self.reason.text().strip(),
        }
        if route == "expense":
            command = StoreCommand(
                "preview_loan_disbursement_expense", (self.row_id, destination, self.reference.text().strip()), kwargs
            )
        else:
            command = StoreCommand(
                "preview_loan_funding", (self.row_id,), {**kwargs, "destination_account_id": destination}
            )
        self.status.setText("Checking the exact disbursement posting…")
        self.jobs.submit("preview", command, delay=100)

    def _saved_actions(self, *_args):
        event = self._event()
        saved = event is not None
        self.confirm.setVisible(not saved)
        self.correction.setVisible(
            bool(self.snapshot and any(event.row_id == self.row_id for event in self.snapshot.events))
        )
        self.withdraw.setVisible(saved)
        self.correction_form.setRowVisible(self.correction_reason, saved)
        self.withdraw.setEnabled(
            saved
            and bool(self.correction_reason.text().strip())
            and not self.jobs.pending
            and self._unconfirmed is None
        )
        self.correction_reason.setEnabled(not self.jobs.writing and self._unconfirmed is None)
        for widget in (self.route, self.category, self.bank, self.reference, self.reason, self.assumed_dates):
            widget.setEnabled(
                not saved and not self.jobs.writing and self.row is not None and self._unconfirmed is None
            )
        for widget in (self.route, self.category, self.bank):
            set_field_state(widget, "saved" if saved else "ready" if widget.currentData() is not None else "required")
        for widget in (self.reference, self.reason):
            set_field_state(widget, "saved" if saved else "ready" if widget.text().strip() else "required")
        set_field_state(
            self.assumed_dates, "readonly" if saved else "ready" if self.assumed_dates.isChecked() else "required"
        )
        set_field_state(self.confirm, "ready" if self.confirm.isEnabled() else "neutral")

    def _confirm(self):
        if self.preview is None or not self.confirm.isEnabled():
            return
        preview = self.preview
        if preview.preferences != self.workspace.preferences():
            self._draft_changed()
            return
        if (
            QMessageBox.question(
                self,
                "Confirm disbursement posting",
                self.effects.text() + "\n\nPost this exact reviewed disbursement?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        if preview is not self.preview or preview.preferences != self.workspace.preferences():
            self._draft_changed()
            return
        self._submitted_preview = preview
        self.jobs.submit("post", StoreCommand("post_loan_origination", (preview,)), write=True)

    def _withdraw(self):
        event = self._event()
        if event is None or not self.withdraw.isEnabled():
            return
        reason = self.correction_reason.text().strip()
        if (
            QMessageBox.question(
                self,
                "Withdraw disbursement",
                "Reverse this disbursement's exact saved posting? Evidence and history remain. A corrected posting requires a separate fresh review.\n\nReason: "
                + reason,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        self.jobs.submit(
            "withdraw",
            StoreCommand(
                "withdraw_loan_origination", (event.event_id,), {"expected_version": event.version, "reason": reason}
            ),
            write=True,
        )

    def _toggle_dates(self, enabled):
        try:
            saved = update_preference(self.workspace, "allow_assumed_posting_dates", enabled, self)
        except (OSError, ValueError):
            saved = False
        if not saved:
            self.assumed_dates.blockSignals(True)
            self.assumed_dates.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
            self.assumed_dates.blockSignals(False)
            self._failed("preferences", ValueError("The date preference was not saved. Reload before posting."))
            return
        self._draft_changed()

    def _open_source(self):
        try:
            exec_disposable(preview_saved_source(self.workspace.profile_path, self.source_sha256, parent=self))
        except (ProfileFormatError, sqlite3.Error, OSError):
            self.preview = None
            self.confirm.setEnabled(False)
            self.status.setText(
                "Source evidence could not be opened. Your review choices remain; reload and inspect the evidence before posting."
            )

    def _busy(self, _busy):
        self.original.setEnabled(not self.jobs.pending)
        self.reload.setEnabled(not self.jobs.pending)
        self.confirm.setEnabled(self.preview is not None and not self.jobs.pending)
        self._saved_actions()

    def _failed(self, key, error):
        self.preview = None
        self.confirm.setEnabled(False)
        if isinstance(error, ProfileCommitUncertain):
            self.outcome_may_have_changed = True
            self._unconfirmed = (key, self._submitted_preview if key == "post" else None)
            self._saved_actions()
            self.status.setText(
                "Save outcome unconfirmed. Reload saved history before reviewing or retrying; the posting may have been saved."
            )
            return
        if key == "snapshot":
            self.snapshot = self.row = None
            self._saved_actions()
        self.status.setText("Disbursement not saved. Reload or correct the review before retrying. " + str(error))
        set_field_state(self.confirm, "neutral")

    def reject(self):
        if self.jobs.writing:
            self.status.setText("Finishing the confirmed save before closing.")
            return
        self.jobs.close()
        super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
