"""Editable first-import choices and replayable local workflow guidance."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from parsetrail.gui.v2_form_state import install_form_styles, install_initial_focus, set_field_state
from parsetrail.gui.v2_gui_lifetime import exec_disposable
from parsetrail.gui.v2_preferences_request import preference_snapshot, update_preferences
from parsetrail.gui.v2_profile_jobs import ProfileJobs, profile_write_pending
from parsetrail.version import __developer__, __version__

_REFERENCE_STEPS = (
    (
        "1. Import a statement",
        "In Documents, choose Import statement. If formats are missing, first use Install statement formats. "
        "Choose an existing account or create a new one, then check the recognized dates and amounts. "
        "Import and assign saves the original, accounts and assignments together. Enabled automation may also post supported loan payments or record statement values. "
        "Original files stay where you selected them. Changing an imported format is not supported yet, "
        "so cancel if the preview is wrong.",
    ),
    (
        "2. Review the transactions",
        "Open the statement in Review. Source evidence and Open original let you check what was imported. "
        "Choose a transaction type and category. Add category opens a separate creation task. Budget opens "
        "category and budget management. Use Ctrl-click or Shift to select several rows. Mark an owned "
        "payment Transfer / card repayment; its source side can post while the counterpart remains unresolved. "
        "Loan review preserves the printed principal and interest split. Origination is a separate acquisition task.",
    ),
    (
        "3. Build a review set, then confirm",
        "Initial Review is the editable shared note. It applies to every staged row, including rows hidden by filters. "
        "Stage selected captures your choices and applies that reason to the whole set. Selecting another "
        "row does not change the reason; later unstaged edits do not change the captured reason. "
        "Review staged shows the exact effects before you confirm and post. Cancel keeps your choices. "
        "Review set options removes selected proposals or clears the set without changing saved entries.",
    ),
    (
        "4. Resolve transfers when the other statement arrives",
        "Open Transfers to see posted sides awaiting a counterpart across all profile accounts. "
        "Import and review the other statement when available, then inspect and confirm the relationship. "
        "Two already-posted sides are linked without another payment. An unposted side needs explicit "
        "review before it is added. Unresolved items remain visible even when their totals happen to cancel.",
    ),
    (
        "5. See the monthly budget impact",
        "Open Budget, choose a month and select a category to edit its budget. The table shows budget, "
        "reviewed spending and remaining. Remaining is budget minus reviewed spending, not an account balance. "
        "View spending from a statement also selects its month for Budget. Multi-month statements show "
        "which month is selected. Ordinary navigation retains your dates and month. All profile accounts "
        "are included; pending activity and missing source coverage can limit the result.",
    ),
    (
        "Reading the choice colors",
        "Pale red marks a required choice that is missing or needs correction. Pale green marks a valid "
        "choice that has not been saved. Unchanged saved choices, read-only source facts and empty optional "
        "fields stay neutral. Light-blue buttons show available next actions; read their labels and confirmations. "
        "An amber message explains a prerequisite. Nearby messages give the same "
        "meaning without color. Green does not certify an interpretation, complete coverage or reconciliation. "
        "Read the confirmation before saving; cancelling it retains your draft.",
    ),
    (
        "6. Correct a saved review",
        "Inspect an entry from Budget or Reports, then Review / correct source row. The saved reason is "
        "read-only; enter a new correction reason before confirming. It is separate from the shared reason "
        "for staged rows. Back to budget or Back to report returns to your prior context. "
        "Source evidence and saved history remain available. Accounts has optional balances and history; "
        "an unknown opening or position is not zero.",
    ),
    (
        "7. Back up and recover",
        "Profile > Back up current profile creates a verified copy. Restore backup as new profile "
        "preserves the existing profile. Save selected source original recovers an embedded document. "
        "Ordinary financial data stays local. Profiles, backups and recovered originals contain financial data and are not encrypted by "
        "ParseTrail. The signed catalog cache and global preferences are separate from profile backups.",
    ),
)


class V2GettingStarted(QDialog):
    """Confirmation saves preferences only; importing and posting start afterward."""

    def __init__(self, workspace, parent=None, *, first_import=False, snapshot=None):
        super().__init__(parent)
        self.workspace, self.first_import = workspace, first_import
        self.jobs = ProfileJobs(self, workspace.profile_path, preferences_path=workspace.preferences_path)
        try:
            self.expected_snapshot = snapshot or preference_snapshot(workspace, self, introduction=first_import)
        except BaseException:
            self.jobs.close()
            self.deleteLater()
            raise
        self.expected_preferences = self.expected_snapshot.preferences
        self.setWindowTitle("Getting started")
        self.resize(760, 650)
        install_form_styles(self)
        install_initial_focus(self)
        layout = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        guide = QVBoxLayout(content)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        self._paragraph(guide, "Your statements, your choices", bold=True)
        self._paragraph(
            guide,
            "Documents keeps originals and assigns accounts. Review turns ordinary transactions into income or spending. "
            "Transfers connects movements between your accounts; Budget and Reports show the reviewed results.",
        )
        self._paragraph(guide, "Choose what happens during future imports", bold=True)
        self.loan_payments = QCheckBox("Automatically post supported loan payments", content)
        self.loan_payments.setChecked(self.expected_preferences.auto_post_loan_payments)
        guide.addWidget(self.loan_payments)
        self._paragraph(
            guide,
            "Eligible Capital One Auto payments reduce loan principal and record interest. "
            "The paying-account counterpart can stay unresolved in Transfers. Loan origination always needs your review.",
        )
        self.statement_values = QCheckBox("Automatically record supported statement values", content)
        self.statement_values.setChecked(self.expected_preferences.auto_record_statement_values)
        guide.addWidget(self.statement_values)
        self._paragraph(
            guide,
            "Eligible retirement and HSA statements record their printed closing value and date. "
            "Summary contributions and market changes do not become individual transactions or budget spending.",
        )
        self._paragraph(
            guide,
            "Only supported, eligible evidence automates. Other items stay in Review. "
            "Estimated posting dates require separate permission in Settings; this guide leaves that choice unchanged.",
        )
        self._paragraph(
            guide,
            "Import saves originals and account assignments. Enabled automation can also post loan payments or record "
            "statement values. Ordinary transactions still need Review. These choices affect future imports; "
            "saving them never posts documents already in your workspace.",
        )
        self.more = QPushButton("Show more help", content)
        self.more.setCheckable(True)
        guide.addWidget(self.more)
        self.reference = QWidget(content)
        reference_layout = QVBoxLayout(self.reference)
        reference_layout.setContentsMargins(0, 0, 0, 0)
        for title, text in _REFERENCE_STEPS:
            self._paragraph(reference_layout, title, bold=True)
            self._paragraph(reference_layout, text)
        self.reference.hide()
        guide.addWidget(self.reference)
        self.more.toggled.connect(self._more_help)
        guide.addStretch()
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.save = buttons.addButton(
            "Save choices and continue to import" if first_import else "Save choices",
            QDialogButtonBox.AcceptRole,
        )
        self.save.clicked.connect(self._save)
        buttons.rejected.connect(self.reject)
        set_field_state(self.save, "ready")
        layout.addWidget(buttons)

    @staticmethod
    def _paragraph(layout, text, *, bold=False):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        if bold:
            font = label.font()
            font.setBold(True)
            label.setFont(font)
        layout.addWidget(label)

    def _more_help(self, expanded):
        self.reference.setVisible(expanded)
        self.more.setText("Hide more help" if expanded else "Show more help")

    def _save(self):
        try:
            outcome = update_preferences(
                self.workspace,
                self,
                changes={
                    "auto_post_loan_payments": self.loan_payments.isChecked(),
                    "auto_record_statement_values": self.statement_values.isChecked(),
                },
                expected_snapshot=self.expected_snapshot,
                introduce=self.first_import,
            )
        except (OSError, ValueError) as exc:
            self.status.setText(
                "Choices could not be saved. Close and reopen this guide to use current settings. " + str(exc)
            )
            return
        if not outcome.current:
            self.save.setEnabled(False)
            self.status.setText(
                "Choices saved. Current settings require reload; close and reopen this guide before another change."
            )
            return
        self.accept()

    def done(self, result):
        if profile_write_pending(self.workspace.profile_path) or not self.jobs.close():
            return
        super().done(result)

    def closeEvent(self, event):
        if profile_write_pending(self.workspace.profile_path):
            event.ignore()
            return
        super().closeEvent(event)


def show_workspace_help(parent=None):
    workspace = parent.workspace
    return exec_disposable(V2GettingStarted(workspace, parent))


def show_import_introduction(workspace, parent=None, *, snapshot=None):
    return (
        exec_disposable(V2GettingStarted(workspace, parent, first_import=True, snapshot=snapshot)) == QDialog.Accepted
    )


def show_workspace_about(parent=None) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("About this workspace")
    layout = QVBoxLayout(dialog)
    text = QLabel(
        "ParseTrail 2.0 development workspace\n\n"
        f"Application build version: {__version__}\n"
        f"Developer: {__developer__}\n\n"
        "This workspace is under development. Its build version is unchanged during the 2.0 pilot; "
        "this is not a released 2.0 application.\n\n"
        "Ordinary financial data and analysis stay local. Your 1.x application and history remain independent."
    )
    text.setWordWrap(True)
    text.setMinimumWidth(440)
    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    layout.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dialog.accept)
    layout.addWidget(buttons)
    dialog.exec()
