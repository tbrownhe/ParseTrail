"""Explicit dated funding evidence for a loan whose borrowing date is unknown."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.v2_loan_setup import funding_receipts_for_setup
from parsetrail.core.v2_original_navigation import OriginalRowRequest
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_evidence_preview import _money, preview_saved_source
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_original_navigation import install_original_navigation
from parsetrail.gui.v2_profile_jobs import ProfileJobs

BLOCKERS = {
    "loan_setup_receipt_principal_mismatch": "The receipt does not equal the printed principal balance.",
    "loan_setup_receipt_after_statement_balance": "The receipt is later than this statement balance.",
    "loan_setup_receipt_date_unproven": "The receipt needs a source-supported date.",
    "loan_setup_receipt_already_matched": "This receipt is already matched to another transfer.",
    "loan_setup_receipt_already_used": "This receipt already supports a borrowing posting.",
    "loan_setup_opening_already_established": "This account already has an opening balance.",
    "loan_setup_borrowing_already_established": "This account already has a borrowing posting.",
    "loan_setup_first_statement_ambiguous": "More than one first statement needs investigation.",
}


def blocker_text(codes):
    return " ".join(BLOCKERS.get(code, "Funding evidence needs further review: " + code) for code in codes)


class V2LoanFundingReview(QDialog):
    """The service supplies candidates, eligibility and exact posting previews."""

    def __init__(self, workspace, setup_id, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace, self.setup_id = workspace, setup_id
        self.snapshot = self.row = self.preview = self.event = None
        self._preview_key = None
        self.receipts = ()
        self.initial_posting_succeeded = False
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.setWindowTitle("Find loan funding transaction")
        self.resize(1050, 700)
        layout = QVBoxLayout(self)
        self.facts = QLabel("Loading loan setup…")
        self.facts.setTextFormat(Qt.PlainText)
        self.facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.facts.setWordWrap(True)
        layout.addWidget(self.facts)
        self.loading = QProgressBar(self)
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setAccessibleName("Loading and checking loan funding evidence")
        self.loading.hide()
        layout.addWidget(self.loading)
        self.explanation = QLabel(
            "Choose the bank deposit containing the money from this loan. Its date establishes the accounting date; "
            "the statement balance date does not establish when the loan began."
        )
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Unselected bank receipt candidates for this loan")
        self.table.setHorizontalHeaderLabels(
            ("Receipt date", "Bank account", "Description", "Amount", "Evidence state")
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        install_original_navigation(self.table, self, self._original_request, profile=workspace.profile_path)
        self.table.itemSelectionChanged.connect(self._draft_changed)
        layout.addWidget(self.table, 1)
        self.empty = QLabel(
            "No bank receipts are available yet. Import the funding account statement, then return here."
        )
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.empty.hide()
        self.assertion = QCheckBox("This deposit came from this loan")
        self.assertion.toggled.connect(self._draft_changed)
        layout.addWidget(self.assertion)
        form = self.form = QFormLayout()
        self.reason = QLineEdit("Initial Review")
        self.reason.setMaxLength(500)
        self.reason.textChanged.connect(self._draft_changed)
        form.addRow("Review note *", self.reason)
        self.correction_reason = QLineEdit()
        self.correction_reason.setMaxLength(500)
        self.correction_reason.setPlaceholderText("Reason for withdrawing the saved borrowing")
        self.correction_reason.textChanged.connect(self._update_controls)
        form.addRow("Correction reason", self.correction_reason)
        layout.addLayout(form)
        self.effects = QLabel()
        self.effects.setTextFormat(Qt.PlainText)
        self.effects.setWordWrap(True)
        self.effects.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.effects)
        self.status = QLabel("Loading funding evidence…")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.confirm = QPushButton("Review borrowing posting…")
        self.confirm.clicked.connect(self._confirm)
        actions.addWidget(self.confirm)
        self.loan_original = QPushButton("View loan evidence…")
        self.loan_original.clicked.connect(self._loan_evidence)
        actions.addWidget(self.loan_original)
        self.receipt_original = QPushButton("View receipt evidence…")
        self.receipt_original.clicked.connect(self._receipt_evidence)
        actions.addWidget(self.receipt_original)
        self.withdraw = QPushButton("Withdraw borrowing…")
        self.withdraw.clicked.connect(self._withdraw)
        actions.addWidget(self.withdraw)
        actions.addStretch()
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def _original_request(self, index):
        row = self.receipts[index.row()]
        row = row.movement
        return OriginalRowRequest(row.row_id, row.source_sha256, str(row.description or "Source transaction"))

    def refresh(self):
        read = StoreCommand("loan_setup_funding_snapshot", (), {})

        self.jobs.submit("snapshot", read)

    def _loaded(self, key, result):
        if key == "snapshot":
            self.snapshot, events = result
            self.row = next((r for r in self.snapshot.rows if r.setup_id == self.setup_id), None)
            self.event = next((e for e in events if self.row and e.event_id == self.row.event_id), None)
            self.receipts = funding_receipts_for_setup(self.snapshot, self.setup_id)
            if self.event:
                self.receipts = tuple(r for r in self.receipts if r.movement.row_id == self.event.row_id)
            self.explanation.setText(
                "Saved funding evidence. This receipt supplied the accounting date and was counted once."
                if self.event
                else "Choose the bank deposit containing the money from this loan. Its date establishes the accounting date; "
                "the statement balance date does not establish when the loan began."
            )
            if self.row:
                self.empty.setText(
                    f"No receipts of {_money(self.row.balance_minor)} dated on or before {self.row.balance_as_of} "
                    "are available. Import the funding account statement, then return here."
                )
            self.empty.setVisible(not self.receipts and self.event is None)
            self.table.setVisible(bool(self.receipts))
            self.table.blockSignals(True)
            self.table.setRowCount(len(self.receipts))
            for index, receipt in enumerate(self.receipts):
                movement = receipt.movement
                values = (
                    movement.posting_date + " (" + movement.date_provenance + ")",
                    movement.account_name,
                    movement.description,
                    _money(movement.amount_minor),
                    "Used by this borrowing · receipt counted once"
                    if self.event
                    else blocker_text(receipt.blockers) or receipt.status.replace("_", " "),
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    if column == 3:
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(index, column, item)
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            if self.event:
                for index, receipt in enumerate(self.receipts):
                    if receipt.movement.row_id == self.event.row_id:
                        self.table.selectRow(index)
                        break
            self.table.blockSignals(False)
            self.assertion.blockSignals(True)
            self.assertion.setChecked(self.event is not None)
            self.assertion.blockSignals(False)
            if self.event:
                self.reason.blockSignals(True)
                self.reason.setText(self.event.reason)
                self.reason.blockSignals(False)
            self.preview = None
            if self.row is None:
                self.facts.setText("This loan setup is no longer available. Close and reload Review.")
            else:
                self.facts.setText(
                    f"{self.row.account_name} · account ending {self.row.source_identity[-4:]}\n"
                    f"Statement principal balance {_money(self.row.balance_minor)} · as of {self.row.balance_as_of}\n"
                    + (
                        f"Borrowing posted on {self.row.accounting_date}. Legal origination date remains unknown."
                        if self.event
                        else "Funding date not established · initial borrowing not posted."
                    )
                )
            self.effects.setText(
                f"Saved borrowing {_money(self.event.principal_minor)} · accounting date {self.event.effective_date}\n"
                f"Review note: {self.event.reason}"
                if self.event
                else ""
            )
            self.status.setText(
                "Reviewed borrowing. The bank receipt was counted once."
                if self.event
                else blocker_text(self.row.blockers)
                if self.row and self.row.blockers
                else "Select a dated receipt, or close and import the funding account statement later."
            )
        elif isinstance(key, tuple) and key[0] == "preview":
            if key != self._preview_key:
                return
            self.preview = result
            self.effects.setText(
                f"Borrowing {_money(result.principal_minor)} · accounting date {result.accounting_date} "
                f"({result.date_provenance}).\n"
                "Posts the loan and links the selected bank receipt once. This is a transfer, with no income or spending. "
                "The legal origination date remains unknown."
            )
            self.status.setText("Ready to review the exact borrowing posting. Nothing has been posted yet.")
        elif key in {"post", "withdraw"}:
            self.initial_posting_succeeded |= key == "post"
            self.refresh()
        self._update_controls()

    def _current_receipt(self):
        selected = self.table.selectionModel().selectedRows()
        return self.receipts[selected[0].row()] if selected else None

    def _draft_changed(self, *_args):
        self.preview = None
        self._preview_key = None
        self.effects.clear()
        receipt = self._current_receipt()
        if self.row and not self.event and receipt and self.assertion.isChecked() and self.reason.text().strip():
            setup, row_id = self.setup_id, receipt.movement.row_id
            basis, reason = self.snapshot.basis_sha256, self.reason.text().strip()
            self._preview_key = ("preview", row_id, reason)
            self.status.setText("Checking the selected deposit and preparing the posting…")
            self.jobs.submit(
                self._preview_key,
                StoreCommand(
                    "preview_loan_setup_funding", (setup, row_id), {"expected_basis_sha256": basis, "reason": reason}
                ),
            )
        else:
            self.status.setText("Select a deposit and confirm that it came from this loan. Nothing is posted.")
        self._update_controls()

    def _update_controls(self, *_args):
        busy, saved = self.jobs.pending, self.event is not None
        self.confirm.setEnabled(bool(self.preview and not busy and not saved))
        self.confirm.setVisible(not saved)
        self.table.setEnabled(not self.jobs.writing and not saved)
        self.assertion.setVisible(bool(self.receipts) or saved)
        self.assertion.setEnabled(bool(self.receipts) and not self.jobs.writing and not saved)
        self.form.setRowVisible(self.reason, bool(self.receipts) or saved)
        self.reason.setEnabled(not self.jobs.writing and not saved)
        self.loan_original.setEnabled(self.row is not None and not busy)
        self.receipt_original.setEnabled(self._current_receipt() is not None and not busy)
        self.form.setRowVisible(self.correction_reason, saved)
        self.withdraw.setVisible(saved)
        self.withdraw.setEnabled(bool(saved and self.correction_reason.text().strip() and not busy))
        set_field_state(self.confirm, "ready" if self.confirm.isEnabled() else "neutral")
        set_field_state(self.assertion, "saved" if saved else "ready" if self.assertion.isChecked() else "required")
        set_field_state(self.reason, "saved" if saved else "ready" if self.reason.text().strip() else "required")

    def _confirm(self):
        if not self.confirm.isEnabled():
            return
        preview = self.preview
        if (
            QMessageBox.question(self, "Confirm borrowing posting", self.effects.text() + "\n\nPost this borrowing?")
            != QMessageBox.Yes
        ):
            return
        self.jobs.submit("post", StoreCommand("post_loan_setup_funding", (preview,), {}), write=True)

    def _withdraw(self):
        if not self.withdraw.isEnabled():
            return
        event_id, version, reason = self.event.event_id, self.event.version, self.correction_reason.text().strip()
        if (
            QMessageBox.question(
                self,
                "Withdraw borrowing",
                "Reverse this borrowing and its funding link? A receipt posting created by this review is also reversed. "
                "An independently posted receipt remains unmatched. Evidence and history remain.",
            )
            != QMessageBox.Yes
        ):
            return
        self.jobs.submit(
            "withdraw",
            StoreCommand("withdraw_loan_setup_funding", (event_id,), {"expected_version": version, "reason": reason}),
            write=True,
        )

    def _loan_evidence(self):
        if self.row:
            exec_disposable(preview_saved_source(self.workspace.profile_path, self.row.source_sha256, parent=self))

    def _receipt_evidence(self):
        receipt = self._current_receipt()
        if receipt:
            exec_disposable(
                preview_saved_source(self.workspace.profile_path, receipt.movement.source_sha256, parent=self)
            )

    def _failed(self, _key, error):
        if isinstance(_key, tuple) and _key[0] == "preview" and _key != self._preview_key:
            return
        self.preview = None
        self.status.setText(
            BLOCKERS.get(str(error), "Funding could not be confirmed. Reload Review before retrying. " + str(error))
        )
        self._update_controls()

    def _busy(self, _busy):
        self.loading.setVisible(self.jobs.pending)
        self._update_controls()

    def reject(self):
        if not self.jobs.close():
            self.status.setText("Finishing the confirmed borrowing save before closing.")
            return
        super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
