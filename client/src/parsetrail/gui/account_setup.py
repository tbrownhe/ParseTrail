"""Explicit local account-setup import preview; metadata writes stay in the actor."""

from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.profile_commands import CompoundCommand
from parsetrail.gui.form_state import install_form_styles, set_field_state
from parsetrail.gui.profile_jobs import ProfileJobs


def account_setup_error(error):
    code = str(error)
    return {
        "account_setup_file_cancelled": "The account setup operation was cancelled. Your profile was not changed.",
        "account_setup_file_size": "Choose a nonempty account setup file no larger than 2 MB.",
        "account_setup_size": "Choose a nonempty account setup file no larger than 2 MB.",
        "account_setup_file_requires_json": "Choose a file ending in .json.",
        "account_setup_file_changed": "The file changed during the operation. Select it again before retrying.",
        "account_setup_file_destination_invalid": "Choose a regular JSON file in an accessible folder.",
        "account_setup_file_parent_missing": "Choose an existing folder for the exported JSON file.",
        "account_setup_file_link_refused": "Choose the actual file or folder rather than a linked location.",
        "account_setup_file_path_invalid": "Choose an accessible JSON file or destination.",
        "account_setup_version_unsupported": "This account setup format is not supported. Export a current account setup file from ParseTrail.",
    }.get(
        code,
        "Account setup could not be completed. Close the preview and select the file again; your saved financial entries are retained.",
    )


class AccountSetupImport(QDialog):
    """One-shot preview/confirmation, closed only after confirmed writes finish."""

    def __init__(self, workspace, content, parent=None, *, source_name="Account setup JSON"):
        super().__init__(parent)
        self.workspace, self.content = workspace, content
        self._details_kind = "account"
        self.preview = self.import_result = None
        install_form_styles(self)
        self.setWindowTitle("Import account setup")
        self.resize(1000, 650)
        layout = QVBoxLayout(self)
        title = QLabel(
            f"{source_name} · Review account metadata before importing. "
            "Documents, balances, transactions, budgets and automatic-posting permissions are not imported."
        )
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(
            ("Action", "Account", "Institution", "Product / scope", "Matching identity")
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAccessibleName("Account setup import preview")
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 125)
        self.table.setColumnWidth(1, 230)
        self.table.setColumnWidth(2, 180)
        self.table.setColumnWidth(3, 190)
        self.table.itemSelectionChanged.connect(self._details)
        layout.addWidget(self.table, 1)
        self.continuity_note = QLabel(
            "Configured identity decisions combine the listed records into one account. "
            "These are local configuration claims; original documents and their source proof are not imported.",
            self,
        )
        self.continuity_note.setWordWrap(True)
        self.continuity_note.hide()
        layout.addWidget(self.continuity_note)
        self.continuity_table = QTableWidget(0, 3, self)
        self.continuity_table.setHorizontalHeaderLabels(
            ("Use in account lists", "Other retained record", "Reviewed identity scope")
        )
        self.continuity_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.continuity_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.continuity_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.continuity_table.itemSelectionChanged.connect(self._continuity_details)
        self.continuity_table.setAccessibleName(
            "Configured same-account decisions and their exact statement identity scope"
        )
        self.continuity_table.horizontalHeader().setStretchLastSection(True)
        self.continuity_table.setColumnWidth(0, 180)
        self.continuity_table.setColumnWidth(1, 180)
        self.continuity_table.setMaximumHeight(130)
        self.continuity_table.hide()
        layout.addWidget(self.continuity_table)
        self.confirm_continuities = QCheckBox(
            "I confirm the listed records represent the same underlying accounts", self
        )
        self.confirm_continuities.toggled.connect(self._update)
        self.confirm_continuities.hide()
        layout.addWidget(self.confirm_continuities)
        self.skip_conflicts = QCheckBox("Skip conflicting accounts; import the remaining accounts", self)
        self.skip_conflicts.toggled.connect(self._update)
        self.skip_conflicts.hide()
        layout.addWidget(self.skip_conflicts)
        self.reveal = QCheckBox("Show full account numbers and matching identities", self)
        self.reveal.toggled.connect(self._reveal_changed)
        layout.addWidget(self.reveal)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(110)
        self.details.setAccessibleName("Selected account import details")
        layout.addWidget(self.details)
        self.status = QLabel("Checking account setup…", self)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.confirm = buttons.addButton("Confirm account setup import", QDialogButtonBox.AcceptRole)
        self.confirm.clicked.connect(self._confirm)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.jobs = ProfileJobs(self, workspace.profile_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._update)
        self.jobs.submit("preview", CompoundCommand("account_setup_preview", (content,)))

    def _completed(self, key, result):
        if key == "apply":
            self.import_result = result
            self.accept()
            return
        self.preview = result
        institutions = {item.id: item.name for item in result.institutions}
        links = result.document.continuities
        self.continuity_note.setVisible(bool(links))
        self.continuity_table.setVisible(bool(links))
        self.confirm_continuities.setVisible(bool(links))
        self.confirm_continuities.setChecked(False)
        self._render_continuities()
        institutions = {item.id: item.name for item in result.institutions}
        self.table.setRowCount(len(result.accounts))
        for row, entry in enumerate(result.accounts):
            account = entry.account
            values = (
                "Add identifiers"
                if entry.status != "conflict"
                and entry.existing_account is not None
                and entry.matching_identity_additions
                else {"add": "Add account", "already_present": "Already present", "conflict": "Conflict"}[entry.status],
                account.name,
                institutions.get(account.institution_key, account.institution_key or "No institution"),
                f"{(account.product_type or account.kind).replace('_', ' ')} / {account.tracking_scope.replace('_', ' ')}",
                entry.masked_identity,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip("\n".join(entry.reasons) if entry.reasons else value)
                item.setBackground(QColor("#fbe3e3" if entry.status == "conflict" else "#e0f1e3"))
                self.table.setItem(row, column, item)
        conflicts = any(entry.status == "conflict" for entry in result.accounts)
        self.skip_conflicts.setVisible(conflicts)
        if result.accounts:
            self.table.selectRow(0)
        self._details()
        self._update()

    def _details(self, *_args):
        if self.preview is None:
            self.details.clear()
            return
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self.details.clear()
            return
        entry = self.preview.accounts[selected[0].row()]
        self._details_kind = "account"
        lines = [entry.account.name, *entry.reasons]
        if self.reveal.isChecked():
            lines.append("Account number: " + (entry.account.full_account_number or "Not set"))
            lines.extend(f"{identity.form}: {identity.value}" for identity in entry.matching_identities)
        else:
            lines.append("Matching identity: " + entry.masked_identity)
        self.details.setPlainText("\n".join(lines))

    def _identity_context(self, identity):
        institutions = {item.id: item.name for item in self.preview.institutions}
        value = identity.value if self.reveal.isChecked() else "•••• " + identity.value[-4:]
        return (
            f"{institutions.get(identity.institution_key, identity.institution_key)} · "
            f"{identity.kind} · {identity.currency} · {identity.product_type.replace('_', ' ')} · "
            f"{identity.tracking_scope.replace('_', ' ')} · {identity.form.replace('_', ' ')}: {value}"
        )

    def _render_continuities(self):
        if self.preview is None:
            return
        names = {entry.account.id: entry.account.name for entry in self.preview.accounts}
        self.continuity_table.blockSignals(True)
        try:
            self.continuity_table.setRowCount(len(self.preview.document.continuities))
            for row, link in enumerate(self.preview.document.continuities):
                values = (
                    names[link.kept_account_id],
                    names[link.absorbed_account_id],
                    "; ".join(self._identity_context(identity) for identity in link.identities)
                    or "Same-institution retained identity",
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value + "\n" + link.reason + "\n" + link.reference)
                    self.continuity_table.setItem(row, column, item)
        finally:
            self.continuity_table.blockSignals(False)

    def _continuity_details(self):
        if self.preview is None:
            return
        rows = self.continuity_table.selectionModel().selectedRows()
        if not rows:
            return
        self._details_kind = "continuity"
        link = self.preview.document.continuities[rows[0].row()]
        names = {entry.account.id: entry.account.name for entry in self.preview.accounts}
        lines = [
            f"Use in lists: {names[link.kept_account_id]} · Other retained record: {names[link.absorbed_account_id]}",
            link.reason,
            link.reference,
        ]
        lines.extend(
            f"{names[identity.member_account_id]}: {self._identity_context(identity)}" for identity in link.identities
        )
        self.details.setPlainText("\n".join(lines))

    def _reveal_changed(self):
        self._render_continuities()
        if self._details_kind == "continuity":
            self._continuity_details()
        else:
            self._details()

    def _update(self, *_args):
        ready = self.preview is not None and not self.jobs.pending
        counts = Counter(entry.status for entry in self.preview.accounts) if self.preview is not None else Counter()
        allowed = (
            ready
            and (not counts["conflict"] or self.skip_conflicts.isChecked())
            and (not self.preview.document.continuities or self.confirm_continuities.isChecked())
        )
        self.confirm.setEnabled(allowed)
        self.skip_conflicts.setEnabled(ready)
        self.reveal.setEnabled(ready)
        self.table.setEnabled(ready)
        self.continuity_table.setEnabled(ready)
        self.confirm_continuities.setEnabled(ready)
        set_field_state(self.confirm_continuities, "ready" if self.confirm_continuities.isChecked() else "required")
        set_field_state(self.confirm, "ready" if allowed else "neutral")
        if self.jobs.writing:
            self.status.setText("Saving the confirmed account setup. Wait for the result before closing.")
        elif ready:
            identities = sum(
                len(entry.matching_identity_additions) for entry in self.preview.accounts if entry.status != "conflict"
            )
            text = f"{counts['add']} to add · {counts['already_present']} already present · {counts['conflict']} conflicts. "
            if identities:
                text += f"{identities} remembered matching identities will be added. "
            if self.preview.document.continuities:
                text += (
                    f"{len(self.preview.document.continuities)} configured identity decisions require confirmation. "
                )
            text += "Identical configuration is left unchanged. No accounts are merged by nickname or overwritten."
            if self.preview.institution_conflicts:
                text += " Some institution names or identities conflict; affected accounts must be skipped."
            self.status.setText(text)

    def _confirm(self):
        if not self.confirm.isEnabled():
            return
        skipped = tuple(entry.account.id for entry in self.preview.accounts if entry.status == "conflict")
        self.jobs.submit(
            "apply",
            CompoundCommand("account_setup_apply", (self.preview, skipped, self.confirm_continuities.isChecked())),
            write=True,
        )

    def _failed(self, _key, error):
        self.preview = None
        self.confirm.setEnabled(False)
        self.status.setText(account_setup_error(error))
        self.status.setToolTip(str(error))

    def reject(self):
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
