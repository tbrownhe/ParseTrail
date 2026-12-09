"""Separate desktop shell for verified, unposted source imports."""

from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from threading import Event
from weakref import ref

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from parsetrail.core.account_products import account_product
from parsetrail.core.app_state import load_state, remember_profile, save_window_geometry
from parsetrail.core.application_paths import (
    default_profiles_directory,
    default_state_path,
    profile_display_name,
)
from parsetrail.core.cash_movement import cash_account_labels
from parsetrail.core.liability_register import REGISTER_PARSER
from parsetrail.core.loan_payments import LOAN_PARSERS
from parsetrail.core.profile_commands import CompoundCommand, ExternalCommand, StoreCommand
from parsetrail.core.profile_store import (
    CARD_STATEMENT_PARSERS,
    ProfileFormatError,
)
from parsetrail.core.source_import import ImportCancelled, SourceImportResult
from parsetrail.core.statement_summary_review import SUMMARY_VALUE_PARSERS
from parsetrail.core.workspace import ImportSkipped, Workspace, WorkspaceError, normalize_import_paths
from parsetrail.gui.account_binding_review import AccountBindingReview
from parsetrail.gui.account_consolidation import AccountConsolidation
from parsetrail.gui.account_workspace import AccountList, AccountWorkspace
from parsetrail.gui.batch_account_assignment import BatchAccountAssignment
from parsetrail.gui.batch_import import (
    BatchImportReport,
    BatchImportWorker,
    ImportProgress,
    evidence_import_summary,
    import_automation_summary,
    import_failure_guidance,
    review_import_accounts,
)
from parsetrail.gui.card_purchase_review import CardPurchaseReview
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.cash_movement import CashMovementDialog
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.document_browser import (
    DocumentInventoryWorker,
    document_account_association,
    document_period,
    document_title,
    profile_revision,
)
from parsetrail.gui.documents_table import DocumentFilters, DocumentsFilterBar, DocumentsTable
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.financial_account import FinancialAccountDialog, account_institutions
from parsetrail.gui.form_state import install_form_styles, install_review_tabs, set_field_state
from parsetrail.gui.gui_lifetime import clear_exception_tracebacks, exec_disposable
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.managed_import import (
    FolderImportDialog,
    OriginalsFolderDialog,
    managed_import_policy,
    organization_summary,
)
from parsetrail.gui.opening_review import OpeningReview
from parsetrail.gui.original_document import open_original_document
from parsetrail.gui.original_navigation import close_original_navigation
from parsetrail.gui.path_notice import show_data_locations, show_path_notice
from parsetrail.gui.preferences_request import preference_snapshot, update_preference
from parsetrail.gui.profile_jobs import FileJobs, ProfileJobs, profile_write_pending, window_write_pending
from parsetrail.gui.profile_request import run_profile_request
from parsetrail.gui.profile_startup import choose_new_workspace
from parsetrail.gui.reviewed_reports import ReviewedReportsDialog
from parsetrail.gui.source_account_review import SourceAccountReview
from parsetrail.gui.source_overlap_review import SourceOverlapReview
from parsetrail.gui.statement_browser import StatementBrowser
from parsetrail.gui.statement_coverage import StatementCoverageDialog
from parsetrail.gui.transfer_review import TransferReview
from parsetrail.gui.workspace_admission import admit_workspace
from parsetrail.gui.workspace_help import show_import_introduction, show_workspace_about, show_workspace_help


class ImportWorker(QThread):
    """Keep bounded parsing off the GUI thread and expose a cancellation flag."""

    import_review_requested = Signal(object)

    def __init__(
        self, workspace: Workspace, source_path: Path, parent=None, *, service=None, expected_originals_root=None
    ):
        super().__init__(parent)
        self.workspace = workspace
        self._profile_owner = (
            ProfileJobs(self, workspace.profile_path, preferences_paths=workspace.preferences_paths)
            if service is None
            else None
        )
        self.service = service if service is not None else self._profile_owner.service
        self.finished.connect(self._release_profile_owner)
        self.source_path = source_path
        self.expected_originals_root = expected_originals_root
        self.cancel_event = Event()
        self.result: SourceImportResult | None = None
        self.error: Exception | None = None

    def cancel(self) -> None:
        self.cancel_event.set()

    def _release_profile_owner(self):
        if self._profile_owner is not None:
            self._profile_owner.close()
            self._profile_owner = None

    def run(self) -> None:
        try:
            self.result = self.workspace.import_file(
                self.source_path,
                service=self.service,
                expected_originals_root=self.expected_originals_root,
                cancelled=self.cancel_event.is_set,
                review_import=lambda path, review: review_import_accounts(self, path, review),
            )
        except Exception as exc:
            self.error = exc


class WorkspaceWindow(QMainWindow):
    """Open only an explicitly selected fresh profile and verified catalog cache."""

    DOCUMENTS, ACCOUNTS, REVIEW, TRANSFERS, BUDGET, REPORTS = range(6)

    def __init__(self, workspace: Workspace, parent=None, *, profile_jobs=None, state_path=None, trust_path=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self.trust_path = trust_path
        self._remembered_profile = None
        self._state_error = None
        try:
            geometry = load_state(self.state_path).state.window_geometry
        except (OSError, ValueError) as exc:
            self._state_error = str(exc)
            geometry = None
        self._original_navigation_session_owner = True
        self.import_worker: ImportWorker | BatchImportWorker | None = None
        self.progress: ImportProgress | None = None
        self.import_preview = None
        self._import_generation = 0
        self._import_review_request = None
        self._import_presentation = None
        self._import_avoid = ()
        self._import_presentation_timer = QTimer(self)
        self._import_presentation_timer.setSingleShot(True)
        self._import_presentation_timer.timeout.connect(self._show_import_surface)
        self._close_after_import = False
        self._pending_loan_task_source = None
        self._loan_resolution_import = None
        self._loan_task_inventory_refreshed = False
        self._consolidation_dialog = None
        self._inventory_worker = None
        self._inventory_generation = 0
        self._inventory_requested = False
        self._inventory_selection = None
        self._inventory_account_selection = None
        self._inventory_profile = None
        self._inventory_revision = profile_revision(workspace.profile_path)
        self._document_summaries = {}
        self._closing = False
        self._search_prior_source = None
        self._review_widget = None
        self._review_dirty = False
        self._review_refresh_key = None
        self._global_review = None
        self._review_source_id = None
        self._document_preferences = None
        self._initial_post_pending = None
        self._previous_completed_source = None
        self._review_source_override = None
        self._account_browser_review = False
        self._account_browser_refreshing = False
        self._account_edit_in_progress = False
        self._inventory_account_document_selection = None
        self._reports_view = None
        self._transfers_view = None
        self._transfer_return_row = None
        self._transfer_return_context = None
        self._report_review_target = None
        self._pending_report_source = None
        self._report_return_destination = self.REPORTS
        self._last_report_tab = 0
        self._document_report_context = None
        self._budget_document_seed = None
        self._budget_context_notice = ""
        self._returning_to_report = False
        self._close_after_job = False
        self._close_in_progress = False
        self._close_event_in_progress = False
        self._close_retry_timer = QTimer(self)
        self._close_retry_timer.setSingleShot(True)
        self._close_retry_timer.timeout.connect(self._retry_close)
        self._profile_job_handlers = {}
        self.profile_jobs = profile_jobs or ProfileJobs(
            self, workspace.profile_path, preferences_paths=workspace.preferences_paths
        )
        if (
            self.profile_jobs.profile != workspace.profile_path.resolve()
            or self.profile_jobs.preferences_paths != workspace.preferences_paths.resolved()
        ):
            raise ValueError("profile_service_workspace_mismatch")
        self.profile_jobs.transfer_owner(self)
        self.profile_jobs.completed.connect(self._profile_job_finished)
        self.profile_jobs.failed.connect(self._profile_job_failed)
        self.profile_jobs.busy_changed.connect(self._profile_job_busy)
        self.setWindowTitle("ParseTrail workspace")
        self.resize(1050, 700)
        if geometry is not None:
            x, y, width, height = geometry
            available = self.screen().availableGeometry()
            self.resize(min(max(width, 800), available.width()), min(max(height, 600), available.height()))
            if available.contains(x, y):
                self.move(x, y)
        profile_menu = self.menuBar().addMenu("Profile")
        self.new_profile_action = profile_menu.addAction("New profile…")
        self.new_profile_action.triggered.connect(self._new_profile)
        self.open_profile_action = profile_menu.addAction("Open profile…")
        self.open_profile_action.triggered.connect(self._choose_profile)
        self.data_locations_action = profile_menu.addAction("Data locations and privacy…")
        self.data_locations_action.triggered.connect(self._show_data_locations)
        self.backup_profile_action = profile_menu.addAction("Back up current profile…")
        self.backup_profile_action.triggered.connect(self._backup_profile)
        self.restore_profile_action = profile_menu.addAction("Restore backup as new profile…")
        self.restore_profile_action.triggered.connect(self._restore_profile)
        self.recover_source_action = profile_menu.addAction("Save selected source original…")
        self.evidence_choices_action = profile_menu.addAction("Review evidence choices…")
        self.evidence_choices_action.triggered.connect(self._review_evidence_choices)
        self.recover_source_action.triggered.connect(self._recover_source_original)
        settings_menu = self.menuBar().addMenu("Settings")
        settings_menu.setToolTipsVisible(True)
        self.full_startup_audit_action = settings_menu.addAction("Run full profile audit at startup")
        self.full_startup_audit_action.setCheckable(True)
        self.full_startup_audit_action.setChecked(workspace.preferences().full_startup_audit)
        self.full_startup_audit_action.setToolTip(
            "<qt><p>Enabled by default. On the next profile open, check every saved document and its evidence, "
            "and cross-check financial records.</p>"
            "<p>When off, ParseTrail trusts saved transaction data and defers comparison with originals.</p><p>"
            "File-format, SQLite integrity and normal financial checks still run. "
            "Import and explicit verification checks stay unchanged.</p></qt>"
        )
        self.full_startup_audit_action.setStatusTip(
            "Applies on the next profile open. Import and explicit verification checks stay unchanged."
        )
        self.full_startup_audit_action.toggled.connect(self._set_full_startup_audit)
        settings_menu.addSeparator()
        self.formats_action = settings_menu.addAction("Manage statement formats…", self._choose_catalog_release)
        self.originals_folder_action = settings_menu.addAction("Originals folder…", self._edit_originals_folder)
        preview_menu = settings_menu.addMenu("Import previews")
        self.preview_mode_group = QActionGroup(self)
        self.preview_mode_actions = {}
        for mode, label in (("always", "Always"), ("when_needed", "Only when attention is needed")):
            action = preview_menu.addAction(label)
            action.setCheckable(True)
            action.setData(mode)
            action.setChecked(workspace.preferences().import_preview_mode == mode)
            self.preview_mode_group.addAction(action)
            self.preview_mode_actions[mode] = action
        self.preview_mode_group.triggered.connect(self._preview_mode_selected)
        workers_menu = settings_menu.addMenu("Import workers")
        self.preparation_workers_group = QActionGroup(self)
        self.preparation_workers_actions = {}
        for count in (None, *range(1, 9)):
            label = "Auto (CPU and available memory)" if count is None else str(count)
            action = workers_menu.addAction(label)
            action.setCheckable(True)
            action.setData(count)
            action.setChecked(workspace.preferences().preparation_workers == count)
            self.preparation_workers_group.addAction(action)
            self.preparation_workers_actions[count] = action
        self.preparation_workers_group.triggered.connect(self._preparation_workers_selected)
        self.show_original_action = settings_menu.addAction("Show original during import")
        self.show_original_action.setCheckable(True)
        self.show_original_action.setChecked(workspace.preferences().show_original_for_new_accounts)
        self.show_original_action.toggled.connect(self._set_show_original_for_new_accounts)
        self.abbreviated_matching_action = QAction("Suggest accounts using abbreviated account numbers", self)
        self.abbreviated_matching_action.setCheckable(True)
        self.abbreviated_matching_action.setChecked(workspace.preferences().allow_abbreviated_account_matching)
        self.abbreviated_matching_action.toggled.connect(self._set_abbreviated_matching)
        settings_menu.addAction(self.abbreviated_matching_action)
        self.auto_post_loan_action = QAction("Automatically post supported loan payments", self)
        self.auto_post_loan_action.setCheckable(True)
        self.auto_post_loan_action.setChecked(workspace.preferences().auto_post_loan_payments)
        self.auto_post_loan_action.setToolTip(
            "Future imports only: complete supported payments reduce principal and record interest. "
            "The paying account stays unresolved in Transfers; other payments need review. "
            "Currently supports single Capital One Auto payments."
        )
        self.auto_post_loan_action.setStatusTip(self.auto_post_loan_action.toolTip())
        self.auto_post_loan_action.toggled.connect(self._set_auto_post_loan_payments)
        settings_menu.addAction(self.auto_post_loan_action)
        self.auto_record_statement_values_action = QAction("Automatically record supported statement values", self)
        self.auto_record_statement_values_action.setCheckable(True)
        self.auto_record_statement_values_action.setChecked(workspace.preferences().auto_record_statement_values)
        self.auto_record_statement_values_action.setToolTip(
            "Future imports only. Records supported retirement and HSA statement closing values at statement end. "
            "Summary totals remain evidence; no transactions or budget changes."
        )
        self.auto_record_statement_values_action.setStatusTip(self.auto_record_statement_values_action.toolTip())
        self.auto_record_statement_values_action.toggled.connect(self._set_auto_record_statement_values)
        settings_menu.addAction(self.auto_record_statement_values_action)
        self.assumed_posting_action = QAction(
            "Allow best guess posting dates when a statement does not print one", self
        )
        self.assumed_posting_action.setCheckable(True)
        self.assumed_posting_action.setChecked(workspace.preferences().allow_assumed_posting_dates)
        self.assumed_posting_action.setToolTip(
            "This applies to reviewed accounting entries. Saved source evidence does not change."
        )
        self.assumed_posting_action.toggled.connect(self._set_assumed_posting_dates)
        settings_menu.addAction(self.assumed_posting_action)
        for action in settings_menu.actions():
            settings_menu.removeAction(action)

        def scope_heading(text):
            heading = settings_menu.addAction(text)
            heading.setObjectName("settingsScopeHeading")
            heading.setEnabled(False)
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            return heading

        self.profile_settings_header = scope_heading("This profile — " + profile_display_name(workspace.profile_path))
        settings_menu.addActions(
            [
                self.originals_folder_action,
                self.abbreviated_matching_action,
                self.auto_post_loan_action,
                self.auto_record_statement_values_action,
                self.assumed_posting_action,
            ]
        )
        settings_menu.addSeparator()
        scope_heading("Application — all profiles")
        settings_menu.addActions(
            [
                self.full_startup_audit_action,
                self.formats_action,
                preview_menu.menuAction(),
                self.show_original_action,
            ]
        )
        settings_menu.addSeparator()
        scope_heading("This computer")
        settings_menu.addAction(workers_menu.menuAction())
        accounts_menu = self.menuBar().addMenu("Accounts")
        self.add_financial_account_action = accounts_menu.addAction("Add financial account…")
        self.add_financial_account_action.triggered.connect(self._add_account)
        self.edit_financial_account_action = accounts_menu.addAction("Edit financial account…")
        self.edit_financial_account_action.triggered.connect(self._edit_account)
        self.close_account_action = accounts_menu.addAction("Close account…")
        self.close_account_action.triggered.connect(self._close_account)
        self.import_account_setup_action = accounts_menu.addAction("Import account setup…")
        self.import_account_setup_action.triggered.connect(self._import_account_setup)
        self.export_account_setup_action = accounts_menu.addAction("Export account setup…")
        self.export_account_setup_action.triggered.connect(self._export_account_setup)
        self.consolidate_accounts_action = accounts_menu.addAction("Consolidate accounts…")
        self.consolidate_accounts_action.triggered.connect(self._consolidate_accounts)
        self.account_continuity_action = accounts_menu.addAction("Same account, different statement identity…")
        self.account_continuity_action.triggered.connect(self._review_account_continuity)
        self.account_anchors_action = accounts_menu.addAction("Reviewed openings, dated values and closure…")
        self.account_anchors_action.triggered.connect(self._review_account_anchors)
        self.source_values_action = accounts_menu.addAction("Review statement closing values…")
        self.source_values_action.triggered.connect(self._review_source_values)
        self.source_opening_action = accounts_menu.addAction("Review source-backed opening…")
        self.source_opening_action.triggered.connect(self._review_openings)
        self.account_evidence_choices_action = accounts_menu.addAction("Review account evidence choices…")
        self.account_evidence_choices_action.triggered.connect(self._review_account_evidence_choices)
        review_menu = self.menuBar().addMenu("Review")
        self.manage_tags_action = review_menu.addAction("Manage tags and kinds…")
        self.manage_tags_action.triggered.connect(self._manage_transaction_tags)
        self.loan_setup_action = review_menu.addAction("Loan setup…")
        self.loan_setup_action.triggered.connect(self._review_loan_setups)
        self.batch_accounts_action = review_menu.addAction("Assign document accounts…")
        self.batch_accounts_action.triggered.connect(self._assign_document_accounts)
        self.transfer_review_action = review_menu.addAction("Owned transfers and liability repayments…")
        self.transfer_review_action.triggered.connect(self._review_transfers)
        self.settlement_review_action = review_menu.addAction("Transfer fees and partial settlements…")
        self.settlement_review_action.triggered.connect(self._review_settlements)
        self.loan_payment_action = review_menu.addAction("Loan payments: principal and interest…")
        self.loan_payment_action.triggered.connect(self._review_loan_payments)
        self.register_review_action = review_menu.addAction("Review selected liability register…")
        self.register_review_action.triggered.connect(self._review_register_activity)
        reports_menu = self.menuBar().addMenu("Reports")
        self.reviewed_reports_action = reports_menu.addAction("Reviewed reports…")
        self.reviewed_reports_action.triggered.connect(self._open_reviewed_reports)
        self.estimated_net_worth_action = reports_menu.addAction("Estimated net worth…")
        self.estimated_net_worth_action.triggered.connect(self._open_estimated_net_worth)
        self.cash_movement_action = reports_menu.addAction("Cash movement by reviewed purpose…")
        self.cash_movement_action.triggered.connect(
            lambda: exec_disposable(CashMovementDialog(self.workspace.profile_path, self))
        )
        help_menu = self.menuBar().addMenu("Help")
        self.getting_started_action = help_menu.addAction("Getting started…")
        self.getting_started_action.triggered.connect(self._getting_started)
        self.about_action = help_menu.addAction("About this workspace…")
        self.about_action.triggered.connect(lambda: show_workspace_about(self))
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile:"))
        self.profile_name = QLabel(profile_display_name(workspace.profile_path))
        self.profile_name.setTextFormat(Qt.PlainText)
        self.profile_name.setToolTip(str(workspace.profile_path))
        profile_row.addWidget(self.profile_name)
        self.profile_label = QLineEdit(str(workspace.profile_path))
        self.profile_label.setReadOnly(True)
        self.profile_label.setCursorPosition(0)
        profile_row.addWidget(self.profile_label)
        self.profile_label.hide()
        profile_details = QPushButton("Show profile path")
        profile_details.setCheckable(True)
        profile_details.toggled.connect(self.profile_label.setVisible)
        profile_row.addWidget(profile_details)
        profile_details.hide()
        path_action = profile_menu.addAction("Show profile path")
        path_action.setCheckable(True)
        path_action.toggled.connect(self.profile_label.setVisible)
        profile_row.addStretch()
        layout.addLayout(profile_row)
        catalog_controls = QHBoxLayout()
        self.catalog_label = QLabel()
        catalog_controls.addWidget(self.catalog_label)
        self.install_catalog_button = QPushButton("Install statement formats…")
        self.install_catalog_button.setObjectName("installFormats")
        self.install_catalog_button.setToolTip(
            "Choose the local signed statement-format package folder containing catalog.json and catalog.sig. "
            "ParseTrail verifies its signature before enabling import."
        )
        self.install_catalog_button.clicked.connect(self._choose_catalog_release)
        catalog_controls.addWidget(self.install_catalog_button)
        catalog_controls.addStretch()
        layout.addLayout(catalog_controls)
        body = QHBoxLayout()
        self.navigation = QListWidget()
        self.navigation.setAccessibleName("Workspace navigation")
        self.navigation.addItems(("Documents", "Accounts", "Review", "Transfers", "Budget", "Reports"))
        self.navigation.setFixedWidth(142)
        body.addWidget(self.navigation)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)
        documents = QWidget()
        document_layout = QVBoxLayout(documents)
        document_layout.setContentsMargins(0, 0, 0, 0)
        document_layout.setSpacing(3)
        document_heading = QLabel("Statements")
        document_heading.setStyleSheet("font-size: 16px; font-weight: 600")
        document_layout.addWidget(document_heading)
        self.pages.addWidget(documents)
        imports = QHBoxLayout()
        self.import_button = QPushButton("Import files…")
        self.import_button.setObjectName("firstImport")
        self.import_button.clicked.connect(self._choose_import)
        imports.addWidget(self.import_button)
        self.import_folder_button = QPushButton("Import folder…")
        self.import_folder_button.clicked.connect(self._choose_import_folder)
        imports.addWidget(self.import_folder_button)
        self.outstanding_loan_setup_button = QPushButton("Loan setup…")
        self.outstanding_loan_setup_button.setToolTip(
            "Review outstanding initial borrowing across all saved documents."
        )
        self.outstanding_loan_setup_button.clicked.connect(self._review_loan_setups)
        self.outstanding_loan_setup_button.hide()
        imports.addWidget(self.outstanding_loan_setup_button)
        imports.addStretch()
        self.batch_accounts_button = QPushButton("Assign document accounts…")
        self.batch_accounts_button.clicked.connect(self._assign_document_accounts)
        imports.addWidget(self.batch_accounts_button)
        self.document_more_button = QPushButton("More…")
        document_menu = QMenu(self.document_more_button)
        self.document_more_button.setMenu(document_menu)
        imports.addWidget(self.document_more_button)
        self.batch_accounts_button.hide()
        self.folder_action = document_menu.addAction("Import folder…", self.import_folder_button.click)
        self.document_assign_action = document_menu.addAction(
            "Assign document accounts…", self.batch_accounts_button.click
        )
        document_menu.addAction("Review evidence choices…", self._review_document_evidence_choices)
        self.evidence_choices_button = QPushButton("Review evidence choices…")
        self.evidence_choices_button.clicked.connect(self._review_evidence_choices)
        imports.insertWidget(2, self.evidence_choices_button)
        document_layout.addLayout(imports)
        self._evidence_summary_jobs = None
        self.evidence_import_notice = QLabel()
        self.evidence_import_notice.setWordWrap(True)
        self.evidence_import_notice.setTextFormat(Qt.PlainText)
        self.evidence_import_notice.hide()
        document_layout.addWidget(self.evidence_import_notice)
        self.managed_import_note = QLabel(managed_import_policy())
        self.managed_import_note.setWordWrap(True)
        document_layout.addWidget(self.managed_import_note)
        original_destination = QHBoxLayout()
        original_destination.addWidget(QLabel("Originals folder"))
        self._managed_originals_root = None
        self._import_settings_snapshot = None
        self._import_settings_scope = None
        self.import_settings_jobs = FileJobs(self, workspace.import_settings_path)
        self.import_settings_jobs.completed.connect(self._import_settings_loaded)
        self.import_settings_jobs.failed.connect(self._import_settings_failed)
        self.managed_originals_destination = QLineEdit("Loading import settings...")
        self.managed_originals_destination.setReadOnly(True)
        self.managed_originals_destination.setAccessibleName(
            "Originals destination for successful imports; select to copy"
        )
        self.managed_originals_destination.setCursorPosition(0)
        original_destination.addWidget(self.managed_originals_destination, 1)
        document_layout.addLayout(original_destination)
        self._pending_originals = {}
        self.pending_originals_panel = QWidget()
        pending_layout = QVBoxLayout(self.pending_originals_panel)
        pending_layout.setContentsMargins(0, 0, 0, 0)
        pending_layout.setSpacing(2)
        self.pending_originals_choice = QComboBox()
        self.pending_originals_choice.setAccessibleName("Saved files awaiting original organization")
        self.pending_originals_choice.currentIndexChanged.connect(self._pending_original_selected)
        pending_layout.addWidget(self.pending_originals_choice)
        self.pending_original_path = QLineEdit()
        self.pending_original_path.setReadOnly(True)
        self.pending_original_path.setAccessibleName("Pending intake file path; select to copy and import again")
        pending_layout.addWidget(self.pending_original_path)
        pending_note = QLabel(
            "Original organization pending. Use Import files… to select this file again; it is already saved."
        )
        pending_note.setWordWrap(True)
        pending_layout.addWidget(pending_note)
        self.pending_originals_panel.hide()
        document_layout.addWidget(self.pending_originals_panel)
        self.document_filters = DocumentsFilterBar(self)
        self.document_search = self.document_filters.search
        self._document_filter_state = DocumentFilters()
        self.document_filters.changed.connect(self._filter_documents)
        document_layout.addWidget(self.document_filters)
        inventory_row = QHBoxLayout()
        self.inventory_status = QLabel("Loading saved documents…")
        self.inventory_status.setWordWrap(True)
        inventory_row.addWidget(self.inventory_status, 1)
        self.retry_inventory = QPushButton("Reload documents")
        self.retry_inventory.clicked.connect(lambda: self.refresh(force=True))
        inventory_row.addWidget(self.retry_inventory)
        self.retry_inventory.hide()
        document_menu.addAction("Reload statements", self.retry_inventory.click)
        document_layout.addLayout(inventory_row)
        self.sources = DocumentsTable(self)
        self.sources.source_changed.connect(self._update_controls)
        self.documents_browser = StatementBrowser(
            workspace,
            self,
            table=self.sources,
            presentation_path=workspace.presentation_path("documents-browser.json"),
        )
        self.documents_browser.review_requested.connect(self._review_documents_browser_source)
        self.documents_browser.review.hide()
        self.documents_browser.import_requested.connect(self._choose_import)
        document_layout.addWidget(self.documents_browser, 1)
        self.selected_details = QLabel()
        self.selected_details.setWordWrap(True)
        self.selected_details.setTextFormat(Qt.PlainText)
        self.selected_details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        document_layout.addWidget(self.selected_details)
        document_actions = QHBoxLayout()
        self.review_document_button = QPushButton("Review document")
        install_form_styles(self.review_document_button)
        self.review_document_button.clicked.connect(self._review_document)
        document_actions.addWidget(self.review_document_button)
        self.preview_button = QPushButton("Preview evidence")
        self.preview_button.clicked.connect(self._preview)
        document_actions.addWidget(self.preview_button)
        self.open_original_button = QPushButton("Open original…")
        self.open_original_button.clicked.connect(self._open_original)
        document_actions.addWidget(self.open_original_button)
        self.open_original_button.hide()
        self.document_original_action = document_menu.addAction(
            "Open original separately…", self.open_original_button.click
        )
        self.document_details_button = QPushButton("Show details")
        self.document_details_button.setCheckable(True)
        document_actions.addWidget(self.document_details_button)
        self.document_details_button.hide()
        self.document_details_action = document_menu.addAction("Show statement details")
        self.document_details_action.setCheckable(True)
        self.document_details_action.toggled.connect(self.document_details_button.setChecked)
        document_actions.addStretch()
        document_layout.addLayout(document_actions)
        self.document_technical_details = QPlainTextEdit()
        self.document_technical_details.setReadOnly(True)
        self.document_technical_details.setAccessibleName("Document evidence details")
        self.document_technical_details.setMaximumHeight(140)
        self.document_technical_details.setVisible(False)
        self.document_details_button.toggled.connect(self.document_technical_details.setVisible)
        document_layout.addWidget(self.document_technical_details)

        review = QWidget()
        review_page_layout = QVBoxLayout(review)
        review_page_layout.setContentsMargins(0, 0, 0, 0)
        self.review_tabs = QTabWidget()
        self.review_tabs.tabBar().setAccessibleName("Review workflow tabs")
        install_review_tabs(self.review_tabs.tabBar())
        review_page_layout.addWidget(self.review_tabs)
        pending_review = QWidget()
        self.global_review_host = QVBoxLayout(pending_review)
        self.review_tabs.addTab(pending_review, "Transaction review")
        statement_review = QWidget()
        self.review_tabs.addTab(statement_review, "Statement review")
        self.review_tabs.currentChanged.connect(self._review_tab_changed)
        review_layout = QVBoxLayout(statement_review)
        review_layout.setSpacing(4)
        self.review_document_header = QWidget()
        header_layout = QVBoxLayout(self.review_document_header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(4)
        review_layout.addWidget(self.review_document_header)
        self.pages.addWidget(review)
        document_switch = QHBoxLayout()
        document_switch.addWidget(QLabel("Document:"))
        self.review_document_selector = QComboBox()
        self.review_document_selector.setAccessibleName("Document to review")
        self.review_document_selector.setMinimumContentsLength(15)
        self.review_document_selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.review_document_selector.currentIndexChanged.connect(self._switch_review_document)
        document_switch.addWidget(self.review_document_selector, 1)
        self.next_document_button = QPushButton("Next needs attention")
        self.next_document_button.clicked.connect(self._next_document)
        document_switch.addWidget(self.next_document_button)
        header_layout.addLayout(document_switch)
        self.back_to_account_documents = QPushButton("Back to account workspace")
        self.back_to_account_documents.clicked.connect(self._back_to_account_statements)
        self.back_to_account_documents.hide()
        header_layout.addWidget(self.back_to_account_documents)
        self.review_period = QLabel()
        self.review_period.setWordWrap(True)
        self.review_period.setTextFormat(Qt.PlainText)
        self.review_period.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.review_period.setAccessibleName("Selected document period")
        self.review_period.hide()
        header_layout.addWidget(self.review_period)
        self.review_context = QLabel("Choose a document to review.")
        self.review_context.setWordWrap(True)
        self.review_context.setTextFormat(Qt.PlainText)
        review_heading = QHBoxLayout()
        review_heading.addWidget(self.review_context, 1)
        choose_document = QPushButton("Choose a document")
        choose_document.clicked.connect(lambda: self.navigation.setCurrentRow(self.DOCUMENTS))
        review_heading.addWidget(choose_document)
        choose_document.hide()
        related = QPushButton("Related actions…")
        self.related_menu = QMenu(related)
        self.related_menu.addAction("Choose another statement", lambda: self.navigation.setCurrentRow(self.DOCUMENTS))
        self.related_menu.addAction(self.transfer_review_action)
        self.related_menu.addAction(self.settlement_review_action)
        self.related_menu.addAction(self.loan_payment_action)
        self.related_menu.addSeparator()
        self.change_document_account_action = self.related_menu.addAction("Change document accounts…")
        self.change_document_account_action.triggered.connect(self._review_source_account)
        self.change_row_accounts_action = self.related_menu.addAction("Review row account assignments…")
        self.change_row_accounts_action.triggered.connect(self._review_account)
        original_action = self.related_menu.addAction("Open original document…")
        original_action.triggered.connect(self._open_original)
        self.related_menu.addSeparator()
        self.related_menu.addAction("Check possible repeated rows…", self._review_source_overlap)
        self.related_menu.addAction("Review evidence choices…", self._review_document_evidence_choices)
        self.related_menu.addAction("Statement coverage and checks…", self._open_statement_coverage)
        related.setMenu(self.related_menu)
        review_heading.addWidget(related)
        header_layout.addLayout(review_heading)
        journey_actions = QHBoxLayout()
        self.review_progress = QLabel()
        self.review_progress.setWordWrap(True)
        self.review_progress.setTextFormat(Qt.PlainText)
        journey_actions.addWidget(self.review_progress, 1)
        self.review_progress.hide()
        self.document_spending_button = QPushButton("View spending")
        self.document_spending_button.setToolTip(
            "Show reviewed spending across all profile accounts for this document's dates. "
            "This does not filter spending to this document or its accounts."
        )
        self.document_spending_button.clicked.connect(self._show_document_spending)
        review_heading.addWidget(self.document_spending_button)
        self.back_to_report_button = QPushButton("Back to report")
        self.back_to_report_button.clicked.connect(self._back_to_report)
        self.back_to_report_button.hide()
        review_heading.addWidget(self.back_to_report_button)
        header_layout.addLayout(journey_actions)
        completion_row = QHBoxLayout()
        self.review_completion = QLabel()
        self.review_completion.setWordWrap(True)
        self.review_completion.setTextFormat(Qt.PlainText)
        self.review_completion.hide()
        completion_row.addWidget(self.review_completion, 1)
        self.previous_document_button = QPushButton("Back to completed statement")
        self.previous_document_button.clicked.connect(self._back_to_completed_statement)
        self.previous_document_button.hide()
        completion_row.addWidget(self.previous_document_button)
        header_layout.addLayout(completion_row)
        account_group = QGroupBox("Account association")
        self.account_group = account_group
        account_controls = QHBoxLayout(account_group)
        self._account_group_margins = account_controls.contentsMargins()
        self.source_review_button = QPushButton("Confirm document accounts")
        self.source_review_button.clicked.connect(self._review_source_account)
        account_controls.addWidget(self.source_review_button)
        self.review_button = QPushButton("Assign rows without an account")
        self.review_button.clicked.connect(self._review_account)
        account_controls.addWidget(self.review_button)
        header_layout.addWidget(account_group)
        self.account_assignment_status = QLabel()
        self.account_assignment_status.setWordWrap(True)
        account_controls.insertWidget(0, self.account_assignment_status, 1)
        activity_group = QGroupBox("Activity and related workflows")
        self.activity_group = activity_group
        activity_layout = QVBoxLayout(activity_group)
        controls = QHBoxLayout()
        self.cash_review_button = QPushButton("Review cash activity")
        self.cash_review_button.clicked.connect(self._review_cash_activity)
        controls.addWidget(self.cash_review_button)
        self.card_review_button = QPushButton("Review card purchases")
        self.card_review_button.clicked.connect(self._review_card_purchases)
        controls.addWidget(self.card_review_button)
        self.transfer_review_button = QPushButton("Review transfers")
        self.transfer_review_button.clicked.connect(self._review_transfers)
        controls.addWidget(self.transfer_review_button)
        self.more_review_button = QPushButton("More actions")
        self.more_review_button.setCheckable(True)
        controls.addWidget(self.more_review_button)
        activity_layout.addLayout(controls)
        specialized_widget = QWidget()
        specialized = QHBoxLayout(specialized_widget)
        self.register_button = QPushButton("Review loan register")
        self.register_button.clicked.connect(self._review_register_activity)
        specialized.addWidget(self.register_button)
        settlement_button = QPushButton("Fees and partial transfers…")
        settlement_button.clicked.connect(self._review_settlements)
        specialized.addWidget(settlement_button)
        loan_button = QPushButton("Loan payments: principal and interest…")
        loan_button.clicked.connect(self._review_loan_payments)
        specialized.addWidget(loan_button)
        activity_layout.addWidget(specialized_widget)
        specialized_widget.hide()
        self.more_review_button.toggled.connect(specialized_widget.setVisible)
        specialized.setContentsMargins(12, 0, 12, 0)
        self.review_guidance = QLabel()
        self.review_guidance.setWordWrap(True)
        activity_layout.addWidget(self.review_guidance)
        header_layout.addWidget(activity_group)
        activity_group.hide()
        self.review_host = QVBoxLayout()
        review_layout.addLayout(self.review_host, 1)
        self.review_empty = QLabel("Select a document to see its supported activity and remaining decisions.")
        self.review_empty.setWordWrap(True)
        self.review_host.addWidget(self.review_empty)
        checks = QGroupBox("Supporting evidence and checks")
        checks_layout = QHBoxLayout(checks)
        self.overlap_review_button = QPushButton("Check possible repeated rows")
        self.overlap_review_button.clicked.connect(self._review_source_overlap)
        checks_layout.addWidget(self.overlap_review_button)
        check_statement = QPushButton("Statement checks…")
        check_statement.clicked.connect(self._open_statement_coverage)
        checks_layout.addWidget(check_statement)
        review_layout.addWidget(checks)
        checks.hide()

        accounts = QWidget()
        accounts_layout = QVBoxLayout(accounts)
        self.pages.addWidget(accounts)
        self.accounts_list = AccountList()
        self.accounts_list.setAccessibleName("Your accounts")
        self.accounts_list.setWordWrap(True)
        self.account_documents_browser = StatementBrowser(
            workspace,
            self,
            compact=True,
            presentation_path=workspace.presentation_path("account-documents-browser.json"),
        )
        self.account_documents_browser.review_requested.connect(self._review_account_browser_source)
        self.account_documents_browser.import_requested.connect(self._choose_import)
        self.account_workspace = AccountWorkspace(workspace, self.accounts_list, self.account_documents_browser, self)
        self.account_workspace.routeRequested.connect(self._account_workspace_route)
        self.account_workspace.selectionChanged.connect(self._update_tangible_value_action)
        accounts_layout.addWidget(self.account_workspace, 1)
        self.accounts_list.currentItemChanged.connect(self._account_document_selected)
        self.accounts_list.itemDoubleClicked.connect(self._edit_selected_account)
        self.accounts_status = QLabel("Loading accounts…")
        self.accounts_status.setWordWrap(True)
        accounts_layout.addWidget(self.accounts_status)
        self.account_primary = QPushButton("Review openings / values…", self.account_workspace)
        self.account_primary.clicked.connect(self._review_selected_account_values)
        self.account_workspace.header_actions.addWidget(self.account_primary)
        self.account_more = QPushButton("More…", self.account_workspace)
        self.account_more_menu = QMenu(self.account_more)
        self.account_more.setMenu(self.account_more_menu)
        self.account_more_menu.addAction(self.add_financial_account_action)
        self.account_more_menu.addAction(self.edit_financial_account_action)
        self.account_more_menu.addAction(self.close_account_action)
        self.tangible_assets_action = self.account_more_menu.addAction(
            "Manage tangible assets…", self._review_tangible_assets
        )
        self.asset_history_action = self.account_more_menu.addAction(
            "Ownership event history…", self._open_asset_history
        )
        self.categories_action = self.account_more_menu.addAction("Manage categories…", self._edit_categories)
        self.account_more_menu.addSeparator()
        self.account_more_menu.addAction(self.source_opening_action)
        self.account_more_menu.addAction(self.source_values_action)
        self.account_more_menu.addAction(self.consolidate_accounts_action)
        self.account_more_menu.addAction(self.account_continuity_action)
        self.account_more_menu.addAction(self.account_evidence_choices_action)
        self.account_more_menu.addAction(self.import_account_setup_action)
        self.account_more_menu.addAction(self.export_account_setup_action)
        self.account_workspace.header_actions.addWidget(self.account_more)

        reports = QWidget()
        report_layout = QVBoxLayout(reports)
        self.pages.addWidget(reports)
        self.reports_heading = QLabel("Reports")
        self.reports_heading.setStyleSheet("font-size: 16px; font-weight: 600")
        reports_note = self.reports_heading
        reports_note.setWordWrap(True)
        report_layout.addWidget(reports_note)
        self.report_context = QLabel("All profile accounts · Reviewed entries only")
        self.report_context.setWordWrap(True)
        self.report_context.setTextFormat(Qt.PlainText)
        report_layout.addWidget(self.report_context)
        report_actions = QHBoxLayout()
        self.reports_button = QPushButton("Review pending activity")
        self.reports_button.clicked.connect(lambda: self._open_pending_review(self.REPORTS))
        report_actions.addWidget(self.reports_button)
        self.net_worth_button = QPushButton("Estimated net worth…")
        self.net_worth_button.clicked.connect(self._open_estimated_net_worth)
        report_actions.addWidget(self.net_worth_button)
        movement_button = QPushButton("Cash movement…")
        movement_button.clicked.connect(lambda: exec_disposable(CashMovementDialog(self.workspace.profile_path, self)))
        report_actions.addWidget(movement_button)
        movement_button.hide()
        self.coverage_button = QPushButton("Statement coverage and checks…")
        self.coverage_button.clicked.connect(self._open_statement_coverage)
        report_actions.addWidget(self.coverage_button)
        self.coverage_button.hide()
        report_more = QPushButton("Other reports…")
        report_menu = QMenu(report_more)
        report_more.setMenu(report_menu)
        report_menu.addAction("Cash movement…", movement_button.click)
        report_menu.addAction("Statement coverage and checks…", self.coverage_button.click)
        report_actions.addWidget(report_more)
        report_actions.addStretch()
        report_layout.addLayout(report_actions)
        self.reports_host = QVBoxLayout()
        report_layout.addLayout(self.reports_host, 1)
        transfers = QWidget()
        self.transfers_host = QVBoxLayout(transfers)
        self.pages.addWidget(transfers)
        self._page_widgets = {
            self.DOCUMENTS: documents,
            self.ACCOUNTS: accounts,
            self.REVIEW: review,
            self.TRANSFERS: transfers,
            self.BUDGET: reports,
            self.REPORTS: reports,
        }
        self._page_vertical_policies = {
            widget: widget.sizePolicy().verticalPolicy() for widget in set(self._page_widgets.values())
        }
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        self.navigation.setCurrentRow(self.DOCUMENTS)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.refresh()

    def _navigation_changed(self, page):
        if self._pending_report_source is not None and page != self._pending_report_source[2]:
            self._pending_report_source = None
            self.status.setText("Source navigation canceled. Your current page is retained.")
        from_document = self.pages.currentWidget() in (
            self._page_widgets[self.DOCUMENTS],
            self._page_widgets[self.REVIEW],
        )
        if page not in self._page_widgets:
            return
        current_page = self._page_widgets[page]
        # Hidden pages must not impose their form's height on a compact review.
        # Restore the active page's own minimum when it becomes visible.
        for widget in set(self._page_widgets.values()):
            policy = widget.sizePolicy()
            policy.setVerticalPolicy(
                self._page_vertical_policies[widget] if widget is current_page else QSizePolicy.Ignored
            )
            widget.setSizePolicy(policy)
        self.pages.setCurrentWidget(current_page)
        if self._global_review is not None:
            self._global_review.set_active(page == self.REVIEW and self.review_tabs.currentIndex() == 0)
        if self._transfers_view is not None:
            self._transfers_view.set_active(page == self.TRANSFERS)
        self.documents_browser.set_active(page == self.DOCUMENTS)
        self.account_workspace.set_active(page == self.ACCOUNTS)
        if page == self.REVIEW:
            self._review_tab_changed(self.review_tabs.currentIndex())
        elif page in (self.BUDGET, self.REPORTS):
            view = self._ensure_report_view(self.REPORTS)
            if (
                page == self.BUDGET
                and from_document
                and not self._returning_to_report
                and self._budget_document_seed != self._selected_source()
            ):
                if not self._seed_document_results(view):
                    self._document_report_context = None
                    self._budget_context_notice = "Document dates unknown · Choose a budget month"
            view.tabs.setCurrentIndex(2 if page == self.BUDGET else self._last_report_tab)
            self._update_report_context()
        elif page == self.TRANSFERS:
            self._ensure_transfers_view().set_active(True)
        if hasattr(self, "status"):
            self._refresh_changed_profile()
            self._update_controls()

    def _account_document_selected(self, current=None, _previous=None):
        self._update_tangible_value_action()
        if self._account_browser_refreshing:
            return
        item = self.accounts_list.currentItem()
        self.account_workspace.select_account(item)

    def _review_tab_changed(self, index):
        if self._global_review is not None:
            self._global_review.set_active(self.navigation.currentRow() == self.REVIEW and index == 0)
        if self.navigation.currentRow() != self.REVIEW:
            return
        if index == 0:
            self._ensure_global_review().set_active(True)
        else:
            self._ensure_review_view()

    def _ensure_global_review(self):
        if self._global_review is None:
            from parsetrail.gui.global_review import GlobalReview

            view = self._global_review = GlobalReview(self.workspace, self)
            self.global_review_host.addWidget(view)
            view.changed.connect(self.refresh)
            view.tag_bar.metadata_changed.connect(self._tags_changed)
            view.source_requested.connect(self._review_global_source)
            view.original_requested.connect(self._open_global_original)
            view.jobs.busy_changed.connect(self._embedded_busy)
            view.columns.presentation.jobs.busy_changed.connect(self._embedded_busy)
        return self._global_review

    def _open_global_original(self, source_id):
        operation = open_original_document(self.workspace.profile_path, source_id, self)
        self.statusBar().showMessage(operation.status)
        operation.status_changed.connect(self.statusBar().showMessage)

    def _review_global_source(self, source_id, row_id):
        if not self._select_review_source(source_id):
            return
        self._report_review_target = None
        self.back_to_report_button.hide()
        self.review_tabs.setCurrentIndex(1)
        self._ensure_review_view()
        view = self._review_widget
        navigation = getattr(view, "navigation", None)
        if navigation is not None:
            navigation.reveal_row(row_id)
            if view.review_pending:
                view._selected_after_read = row_id

    def _review_documents_browser_source(self, source_id):
        if not self._discard_review_for_source(source_id):
            return
        self._review_source_override = None
        self._account_browser_review = False
        self.back_to_account_documents.hide()
        if self._select_review_source(source_id):
            self._review_document()

    def _discard_review_for_source(self, source_id):
        return self._review_source_id == source_id or self._discard_review()

    def _review_account_browser_source(self, source_id):
        if source_id not in self._document_summaries or self._write_in_progress():
            self.status.setText("Wait for the statement inventory to finish, then open Review again.")
            return
        if not self._discard_review_for_source(source_id):
            return
        if self._review_source_id != source_id:
            self._previous_completed_source = None
            self.previous_document_button.hide()
            self.review_completion.hide()
        self._report_review_target = None
        self._transfer_return_row = None
        self._transfer_return_context = None
        self.back_to_report_button.hide()
        self._review_source_override = source_id
        self._account_browser_review = True
        self.back_to_account_documents.show()
        self.review_tabs.setCurrentIndex(1)
        self.navigation.setCurrentRow(self.REVIEW)
        self._sync_review_selector()
        self._update_controls()

    def _back_to_account_statements(self):
        self.navigation.setCurrentRow(self.ACCOUNTS)

    def _ensure_report_view(self, page):
        view = self._reports_view
        if view is None:
            view = self._reports_view = ReviewedReportsDialog(self.workspace.profile_path, self, embedded=True)
            view.review_requested.connect(lambda: self._open_pending_review(self.REPORTS))
            view.source_review_requested.connect(self._review_report_source)
            view.tags_changed.connect(self._tags_changed)
            view.review_pending_button.hide()
            view.tabs.currentChanged.connect(self._report_tab_changed)
            view.budget_month.dateChanged.connect(self._update_report_context)
            view.categories_changed.connect(self._categories_changed)
            self.reports_host.addWidget(view)
            view.export_jobs.busy_changed.connect(self._embedded_busy)
        elif view._loaded.get(view.tabs.currentIndex()) != view._key(view.tabs.currentIndex()):
            view._queue_selected_read(0)
        return view

    def _ensure_transfers_view(self, *, focus_row_id="", focus_context="", focus_source=""):
        if self._transfers_view is None:
            from parsetrail.gui.transfer_workspace import TransferWorkspace

            view = self._transfers_view = TransferWorkspace(
                self.workspace, self, focus_row_id=focus_row_id, focus_context=focus_context, focus_source=focus_source
            )
            self.transfers_host.addWidget(view)
            view.changed.connect(lambda: self.refresh(select_source=self._selected_source()))
            view.source_requested.connect(self._review_report_source)
            view.manual_requested.connect(self._review_manual_transfers)
            view.jobs.busy_changed.connect(self._embedded_busy)
        return self._transfers_view

    def _open_transfers(self, row_id=""):
        from parsetrail.core.evidence_reference import decode_source_allocation
        from parsetrail.gui.loan_document_review import LoanDocumentReview

        context, source = "", ""
        if row_id:
            try:
                source = decode_source_allocation(row_id).source_sha256
            except ValueError:
                pass
        loan_view = self._review_widget
        # Reuse the admitted presentation already on screen. This handoff adds
        # no profile query and supplies context before the first preparation.
        for row in getattr(loan_view, "rows", ()):
            if row.row_id == row_id:
                from parsetrail.gui.evidence_preview import _money

                context = f"{getattr(row, 'account_name', None) or 'Source account'} · {getattr(row, 'activity_date', None) or 'Unknown activity date'} · source total {_money(row.amount_minor)}"
                source = row.source_sha256
                break
        view = self._ensure_transfers_view(focus_row_id=row_id, focus_context=context, focus_source=source)
        if row_id:
            view.focus_row(
                row_id,
                context=context,
                source_sha256=source,
                return_label="Back to loan activity"
                if isinstance(loan_view, LoanDocumentReview)
                else "Back to source review",
            )
        self.navigation.setCurrentRow(self.TRANSFERS)

    def _review_tangible_assets(self):
        self._open_tangible_assets()

    def _open_asset_history(self):
        if self._write_in_progress():
            return
        from parsetrail.gui.asset_disposition import open_asset_event

        item = self.accounts_list.currentItem()
        account_id = (
            item.data(Qt.UserRole) if item is not None and item.data(Qt.UserRole + 1) == "tangible_asset" else None
        )
        open_asset_event(
            self.workspace.profile_path,
            self,
            preferences_paths=self.workspace.preferences_paths,
            asset_account_id=account_id,
        )
        self._refresh_changed_profile()

    def _open_estimated_net_worth(self):
        from parsetrail.gui.asset_disposition import EstimatedNetWorth

        exec_disposable(
            EstimatedNetWorth(self.workspace.profile_path, self, preferences_paths=self.workspace.preferences_paths)
        )

    def _review_selected_tangible_asset(self):
        item = self.accounts_list.currentItem()
        if item is not None and item.data(Qt.UserRole + 1) == "tangible_asset":
            self._open_tangible_assets(account_id=item.data(Qt.UserRole))

    def _update_tangible_value_action(self):
        item = self.accounts_list.currentItem()
        tangible = item is not None and item.data(Qt.UserRole + 1) == "tangible_asset"
        self.account_primary.setText("Value / annual change…" if tangible else "Review openings / values…")
        self.account_primary.setEnabled(
            item is not None
            and len(self.account_workspace.selected_ids) <= 1
            and not self.inventory_pending
            and not self._write_in_progress()
        )
        self.account_more.setEnabled(len(self.account_workspace.selected_ids) <= 1)
        if hasattr(self, "close_account_action"):
            single = len(self.account_workspace.selected_ids) <= 1
            available = (
                self.import_worker is None
                and not self._closing
                and not self.inventory_pending
                and not self._write_in_progress()
            )
            for action in (
                self.edit_financial_account_action,
                self.close_account_action,
                self.account_anchors_action,
                self.source_values_action,
                self.source_opening_action,
            ):
                action.setEnabled(single and available)
        self.asset_history_action.setVisible(tangible)

    def _edit_selected_account(self, *_args):
        if len(self.account_workspace.selected_ids) > 1:
            return
        item = self.accounts_list.currentItem()
        if item is not None and item.data(Qt.UserRole + 1) == "tangible_asset":
            self._review_selected_tangible_asset()
        else:
            self._edit_account()

    def _review_selected_account_values(self):
        if len(self.account_workspace.selected_ids) > 1:
            return
        item = self.accounts_list.currentItem()
        if item is None:
            return
        if item.data(Qt.UserRole + 1) == "tangible_asset":
            self._review_selected_tangible_asset()
        else:
            from parsetrail.gui.account_anchors import AccountAnchors

            exec_disposable(
                AccountAnchors(
                    self.workspace.profile_path,
                    account_id=item.data(Qt.UserRole),
                    parent=self,
                    as_of=self.account_workspace.as_of.date().toPython(),
                )
            )
            self._refresh_changed_profile()

    def _account_workspace_route(self, reference):
        if reference is None or self._closing or self._write_in_progress():
            return
        route = reference.route
        if route == "account_document":
            if (
                reference.account_id == self.account_workspace.account_id
                and reference.source_sha256
                and self.account_documents_browser.reveal_source(reference.source_sha256)
            ):
                self.account_workspace.tabs.setCurrentIndex(self.account_workspace.DOCUMENTS)
            else:
                QMessageBox.information(
                    self,
                    "Supporting document unavailable",
                    "This document is no longer available in the selected account. Refresh the account and try again.",
                )
        elif route == "original":
            from parsetrail.core.original_navigation import (
                OriginalDocumentRequest,
                OriginalJournalRequest,
                OriginalNodeRequest,
                OriginalRowRequest,
            )
            from parsetrail.gui.original_navigation import navigate_to_original

            context = f"Account {self.account_workspace.identity.text()} · inspection {self.account_workspace.as_of.date().toString('yyyy-MM-dd')}"
            if getattr(reference, "structured_node_reference", None):
                from parsetrail.core.evidence_reference import decode_source_allocation

                request = OriginalNodeRequest(decode_source_allocation(reference.structured_node_reference), context)
            elif reference.row_id:
                request = OriginalRowRequest(reference.row_id, reference.source_sha256, context)
            elif reference.entry_key:
                request = OriginalJournalRequest(reference.entry_key, context)
            elif reference.source_sha256:
                request = OriginalDocumentRequest(reference.source_sha256, context)
            else:
                return
            navigate_to_original(
                self,
                (request,),
                profile=self.workspace.profile_path,
                preferences_paths=self.workspace.preferences_paths,
            )
        elif route == "review" and reference.source_sha256:
            self._review_account_browser_source(reference.source_sha256)
            if self._account_browser_review and self._review_source_id == reference.source_sha256 and reference.row_id:
                view = self._review_widget
                navigation = getattr(view, "navigation", None)
                if navigation is not None:
                    navigation.reveal_row(reference.row_id)
                    if getattr(view, "review_pending", False):
                        view._selected_after_read = reference.row_id
        elif route == "review" and reference.entry_key:
            from parsetrail.gui.report_drilldown import ReviewedEntryDrilldown

            selected = next(
                (
                    row
                    for row in self.account_workspace.activity.rows.values()
                    if any(ref.entry_key == reference.entry_key for ref in row.references)
                ),
                None,
            )
            cutoff = self.account_workspace.as_of.date().toPython()
            start = selected.date if selected is not None and selected.date is not None else date.min
            end = start + timedelta(days=1) if start != date.min else cutoff + timedelta(days=1)
            dialog = ReviewedEntryDrilldown(
                self.workspace.profile_path,
                reference.account_id,
                start=start,
                end=end,
                parent=self,
                preferences_paths=self.workspace.preferences_paths,
                review_available=True,
                focus_entry_key=reference.entry_key,
            )
            dialog.source_review_requested.connect(self._review_account_entry_source)
            dialog.tags_changed.connect(self._tags_changed)
            exec_disposable(dialog)
        elif route in ("opening", "dated_value", "balance_reference"):
            from parsetrail.gui.account_anchors import AccountAnchors

            exec_disposable(
                AccountAnchors(
                    self.workspace.profile_path,
                    account_id=reference.account_id,
                    parent=self,
                    initial_tab=(
                        "source_values"
                        if route == "dated_value" and reference.source_sha256
                        else "values"
                        if route in ("dated_value", "balance_reference")
                        else "opening"
                    ),
                    as_of=self.account_workspace.as_of.date().toPython(),
                    focus_value_id=reference.value_id,
                    preferences_paths=self.workspace.preferences_paths,
                )
            )
            self._refresh_changed_profile()
        elif route == "activity" and reference.account_id == self.account_workspace.account_id:
            self.account_workspace.tabs.setCurrentIndex(self.account_workspace.ACTIVITY)
        elif route == "source_overlap":
            dialog = SourceOverlapReview(self.workspace.profile_path, self, focus_row_id=reference.row_id)
            exec_disposable(dialog)
            if dialog.saved_changes:
                self._refresh_changed_profile()
        elif route == "evidence_choices":
            self._review_evidence_choices(account_id=reference.account_id)
        elif route in ("account_closure", "account_edit"):
            # Event provenance names its own account. In a comparison it may
            # differ from the list's current item; retain the exact return scope
            # before opening that account's existing review/edit journey.
            target = next(
                (
                    self.accounts_list.item(i)
                    for i in range(self.accounts_list.count())
                    if self.accounts_list.item(i).data(Qt.UserRole) == reference.account_id
                ),
                None,
            )
            if target is None:
                QMessageBox.information(
                    self, "Account unavailable", "Refresh Accounts to inspect this event's account."
                )
                return
            self.navigation.setCurrentRow(self.ACCOUNTS)
            if len(self.account_workspace.selected_ids) > 1:
                self.account_workspace._open_comparison_account(reference.account_id)
            else:
                self.account_workspace.set_selected_ids((reference.account_id,), remember=True)
            if route == "account_closure":
                self._close_account()
            else:
                self._edit_selected_account()
        elif route == "valuation":
            self._open_tangible_assets(account_id=reference.account_id)
        elif route == "asset_event":
            from parsetrail.gui.asset_disposition import open_asset_event

            open_asset_event(
                self.workspace.profile_path,
                self,
                preferences_paths=self.workspace.preferences_paths,
                event_id=reference.event_id,
                asset_account_id=reference.account_id,
            )
            self._refresh_changed_profile()

    def _review_account_entry_source(self, source_id, row_id):
        from parsetrail.core.account_workspace import AccountWorkspaceReference

        self._account_workspace_route(
            AccountWorkspaceReference(
                "review", self.account_workspace.account_id, source_sha256=source_id, row_id=row_id
            )
        )

    def _open_tangible_assets(self, *, account_id=None):
        if self._write_in_progress():
            return
        from parsetrail.gui.tangible_assets import TangibleAssets

        dialog = TangibleAssets(
            self.workspace, self, as_of=self.account_workspace.as_of.date().toPython() if account_id else None
        )
        dialog.selected_account_id = account_id
        exec_disposable(dialog)
        self._refresh_changed_profile()

    def _report_tab_changed(self, tab):
        if tab != 2:
            self._last_report_tab = tab
        if self.navigation.currentRow() in (self.BUDGET, self.REPORTS):
            self.navigation.blockSignals(True)
            self.navigation.setCurrentRow(self.BUDGET if tab == 2 else self.REPORTS)
            self.navigation.blockSignals(False)
        self._update_report_context()

    def _update_report_context(self, *_args):
        budget = self._reports_view is not None and self._reports_view.tabs.currentIndex() == 2
        self.reports_heading.setText("Monthly budget" if budget else "Reports")
        if self._reports_view is not None and self._reports_view.tabs.currentIndex() == 4:
            self.report_context.setText(
                "Account values and journal positions · through "
                + self._reports_view.as_of.date().toString("yyyy-MM-dd")
            )
            return
        context = "All profile accounts · Reviewed entries only"
        if self._document_report_context is not None:
            title, start, end = self._document_report_context
            if budget:
                month = self._reports_view.budget_month.date().toString("MMM yyyy")
                context += f" · Showing {month}"
                if (start.year, start.month) != (end.year, end.month):
                    context += f" · Document spans {start:%b %Y}–{end:%b %Y}"
            else:
                context += f" · Dates from {title}"
        if budget and self._budget_context_notice:
            context += f" · {self._budget_context_notice}"
        self.report_context.setText(context)

    def _categories_changed(self):
        self._refresh_changed_profile()
        if self._review_widget is not None:
            self._review_dirty = True
            self._refresh_document_review()

    @staticmethod
    def _needs_attention(summary):
        return bool(
            summary.unassigned_source_accounts
            or summary.unassigned_activity_rows
            or summary.pending_activity_rows
            or summary.pending_summary_values
            or summary.pending_loan_setups
        )

    def _sync_review_selector(self):
        selected = self._selected_source()
        self.review_document_selector.blockSignals(True)
        self.review_document_selector.clear()
        for summary in self._document_summaries.values():
            self.review_document_selector.addItem(
                f"{document_title(summary)} · {document_period(summary)}", summary.source_sha256
            )
            index = self.review_document_selector.count() - 1
            self.review_document_selector.setItemData(
                index, f"{document_title(summary)}\n{document_period(summary)}", Qt.ToolTipRole
            )
        self.review_document_selector.setCurrentIndex(self.review_document_selector.findData(selected))
        self.review_document_selector.blockSignals(False)

    def _select_review_source(self, source_id):
        if source_id not in self._document_summaries or self._write_in_progress():
            return False
        current = self._review_source_id or self._selected_source()
        if current != source_id and not self._discard_review():
            self._sync_review_selector()
            return False
        if current != source_id:
            self._previous_completed_source = None
            self.previous_document_button.hide()
            self.review_completion.hide()
        if self._review_source_override is not None:
            self._review_source_override = source_id
            self._sync_review_selector()
            self._update_controls()
            return True
        # An explicit handoff reveals its source without keeping it hidden by filters.
        revealed = source_id not in self.sources.visible_sources()
        self._search_prior_source = None
        if revealed:
            self._document_filter_state = DocumentFilters()
            self.document_filters.set_state(self._document_filter_state)
            self.sources.documents_proxy.set_filters(self._document_filter_state)
        self.sources.select_source(source_id)
        self._sync_review_selector()
        self._update_document_count()
        self._update_controls()
        if revealed:
            self._pending_filter_reveal_source = source_id
            QTimer.singleShot(0, self, self._announce_filter_reveal)
        return self._selected_source() == source_id

    def _announce_filter_reveal(self):
        source = getattr(self, "_pending_filter_reveal_source", None)
        self._pending_filter_reveal_source = None
        if source is not None and self._selected_source() == source:
            self.status.setText("Filters cleared to show the selected statement. " + self.status.text())

    def _switch_review_document(self, *_args):
        source_id = self.review_document_selector.currentData()
        if source_id is not None:
            self._select_review_source(source_id)

    def _next_document(self):
        summaries = list(self._document_summaries.values())
        if not summaries:
            self.navigation.setCurrentRow(self.DOCUMENTS)
            return
        selected = self._selected_source()
        current = next((i for i, summary in enumerate(summaries) if summary.source_sha256 == selected), -1)
        for offset in range(1, len(summaries) + 1):
            summary = summaries[(current + offset) % len(summaries)]
            if self._needs_attention(summary):
                if summary.source_sha256 == selected:
                    self.status.setText(
                        "This is the only document needing attention. Pending rows may include repeats or unsupported activity."
                    )
                    return
                if self._select_review_source(summary.source_sha256):
                    self.navigation.setCurrentRow(self.REVIEW)
                    self.review_document_selector.setFocus()
                return

    def _initial_review_posted(self, source_id):
        self._initial_review_completed(source_id)

    def _initial_review_completed(self, source_id):
        # This signal is delivered after a successful initial write, separately
        # from ordinary refresh/correction notifications and disposable modals.
        if (
            self._closing
            or self.navigation.currentRow() != self.REVIEW
            or self._selected_source() != source_id
            or self._review_source_id != source_id
            or self._report_review_target is not None
            or self._transfer_return_row is not None
        ):
            return
        self._initial_post_pending = (self.workspace.profile_path, source_id)
        self.refresh(select_source=source_id)

    def _advance_after_initial_post(self):
        pending = self._initial_post_pending
        if pending is None or self._closing:
            return
        profile, source_id = pending
        if (
            profile != self.workspace.profile_path
            or self.navigation.currentRow() != self.REVIEW
            or self._selected_source() != source_id
            or self._review_source_id != source_id
            or self._report_review_target is not None
            or self._transfer_return_row is not None
        ):
            self._initial_post_pending = None
            return
        if self.inventory_pending or self._write_in_progress() or self._review_widget.jobs.pending:
            return
        self._initial_post_pending = None
        summary = self._document_summaries.get(source_id)
        if summary is None or self._needs_attention(summary) or self._review_has_draft():
            return
        self._previous_completed_source = None
        self.previous_document_button.hide()
        self.review_completion.setText(
            f"Initial review complete: {document_title(summary)} · {document_period(summary)}. "
            + (
                "Statement value recorded for Accounts and Reports."
                if summary.parser_id in SUMMARY_VALUE_PARSERS
                else "Resolve any unmatched counterparts in Transfers."
            )
        )
        summaries = list(self._document_summaries.values())
        current = next(i for i, item in enumerate(summaries) if item.source_sha256 == source_id)
        for offset in range(1, len(summaries)):
            other = summaries[(current + offset) % len(summaries)]
            if self._needs_attention(other):
                if self._select_review_source(other.source_sha256):
                    self._previous_completed_source = source_id
                    self.review_completion.setText(
                        f"Initial review complete: {document_title(summary)} · {document_period(summary)}. "
                        f"Now reviewing {document_title(other)} · {document_period(other)}."
                    )
                    self.previous_document_button.show()
                    self.review_document_selector.setFocus()
                break
        self.review_completion.show()

    def _back_to_completed_statement(self):
        source_id = self._previous_completed_source
        if source_id is not None and self._select_review_source(source_id):
            self._previous_completed_source = None
            self.previous_document_button.hide()
            self.review_completion.hide()

    def _show_document_spending(self):
        summary = self._document_summaries.get(self._selected_source())
        if summary is not None and summary.parser_id in SUMMARY_VALUE_PARSERS:
            if summary.end is None or len(summary.associated_account_ids) != 1:
                return
            reports = self._ensure_report_view(self.REPORTS)
            reports.show_account_value(summary.associated_account_ids[0], summary.end)
            self.navigation.setCurrentRow(self.REPORTS)
            self._update_report_context()
            return
        reports = self._ensure_report_view(self.REPORTS)
        if not self._seed_document_results(reports):
            return
        reports.tabs.setCurrentIndex(0)
        self.navigation.setCurrentRow(self.REPORTS)
        self._update_report_context()

    def _seed_document_results(self, reports):
        summary = self._document_summaries.get(self._selected_source())
        if summary is None or summary.start is None or summary.end is None or summary.end == date.max:
            return False
        if summary.start > summary.end:
            return False
        reports.set_period(summary.start, summary.end + timedelta(days=1))
        reports.set_budget_month(summary.start)
        self._document_report_context = (document_title(summary), summary.start, summary.end)
        self._budget_document_seed = self._selected_source()
        self._budget_context_notice = ""
        return True

    def _review_report_source(self, source_id, row_id):
        origin = self.navigation.currentRow()
        if origin == self.TRANSFERS and self._transfers_view is not None:
            self._transfer_return_context = self._transfers_view.capture_return_context()
            current = self._transfers_view._current()
            self._transfer_return_row = current.row_ids[0] if current is not None else row_id
        self._pending_report_source = None
        if self.inventory_pending and source_id not in self._document_summaries:
            self._pending_report_source = (
                self.workspace.profile_path,
                self._inventory_generation,
                origin,
                source_id,
                row_id,
                self._transfer_return_context,
                self._transfer_return_row,
            )
            self.status.setText("Preparing the selected source for Review. Your current choices are retained…")
            return
        self._open_report_source(source_id, row_id, origin)

    def _resume_report_source(self):
        pending = self._pending_report_source
        if pending is None:
            return
        profile, generation, origin, source_id, row_id, transfer_context, transfer_row = pending
        if (
            self._closing
            or profile != self.workspace.profile_path
            or generation != self._inventory_generation
            or origin != self.navigation.currentRow()
        ):
            self._pending_report_source = None
            return
        if self.inventory_pending:
            return
        self._pending_report_source = None
        self._transfer_return_context, self._transfer_return_row = transfer_context, transfer_row
        self._open_report_source(source_id, row_id, origin)

    def _open_report_source(self, source_id, row_id, origin):
        if not self._select_review_source(source_id):
            self.status.setText(
                "The source review was not opened. Keep your current choices, or reload documents and try again."
            )
            return
        self._account_browser_review = False
        self.back_to_account_documents.hide()
        self.review_tabs.setCurrentIndex(1)
        self.navigation.setCurrentRow(self.REVIEW)
        self._ensure_review_view()
        view = self._review_widget
        if view is None:
            return
        view.navigation.reveal_row(row_id)
        if view.review_pending:
            view._selected_after_read = row_id
        self._report_review_target = (source_id, row_id)
        self._report_return_destination = (
            origin if origin in (self.BUDGET, self.REPORTS, self.TRANSFERS) else self.REPORTS
        )
        self.back_to_report_button.setText(
            "Back to transfers"
            if origin == self.TRANSFERS
            else "Back to budget"
            if origin == self.BUDGET
            else "Back to report"
        )
        self.back_to_report_button.show()
        self.status.setText(
            "Opened the transfer's source row. Nothing changes until you confirm a review. Back to transfers returns to the selected relationship."
            if origin == self.TRANSFERS
            else "Opened the report's source row. Review its saved interpretation or owning payment/transfer history. "
            "Nothing changes until you confirm. Back to report keeps its dates and tab."
        )
        view.table.setFocus()

    def _back_to_report(self):
        if self._report_return_destination == self.TRANSFERS:
            if self._transfer_return_context is not None:
                self.navigation.setCurrentRow(self.TRANSFERS)
                self._ensure_transfers_view().restore_return_context(self._transfer_return_context)
            else:
                self._open_transfers(
                    self._transfer_return_row or (self._report_review_target[1] if self._report_review_target else "")
                )
            return
        self._returning_to_report = True
        try:
            self.navigation.setCurrentRow(self._report_return_destination)
        finally:
            self._returning_to_report = False
        view = self._reports_view
        if view is not None:
            view.invalidate(read=True)

    def _open_pending_review(self, page):
        account_id = None
        view = self._reports_view
        if view is not None and view.tabs.currentIndex() in (1, 4):
            table = view.account_table if view.tabs.currentIndex() == 1 else view.positions_table
            model = view.account_model if view.tabs.currentIndex() == 1 else view.positions_model
            index = table.currentIndex()
            if index.isValid() and index.row() < len(model.rows):
                account_id = model.rows[index.row()].account_id
        if account_id is not None:
            related = [
                summary for summary in self._document_summaries.values() if account_id in summary.associated_account_ids
            ]
            if not related:
                self.status.setText(
                    "No saved document is associated with this account. Import a statement or inspect its history."
                )
                return
            selected = next(
                (summary for summary in related if self._needs_attention(summary)),
                related[0],
            )
            if not self._select_review_source(selected.source_sha256):
                return
        elif self._document_summaries:
            selected = next(
                (summary for summary in self._document_summaries.values() if self._needs_attention(summary)), None
            )
            if selected is None:
                self.status.setText(
                    "No activity, statement values or account assignments remain to review. Source coverage and checks are separate."
                )
                self.navigation.setCurrentRow(self.DOCUMENTS)
                return
            if not self._select_review_source(selected.source_sha256):
                return
        else:
            self.navigation.setCurrentRow(self.DOCUMENTS)
            self.status.setText("Import documents to start reviewing activity.")
            return
        self.navigation.setCurrentRow(self.REVIEW)

    def _review_has_draft(self):
        draft = getattr(self._review_widget, "has_unsaved_draft", False)
        return bool(draft() if callable(draft) else draft)

    def _discard_review(self):
        if self._review_widget is None:
            return True
        if getattr(
            self._review_widget, "review_writing", getattr(getattr(self._review_widget, "jobs", None), "writing", False)
        ):
            self.status.setText("Finishing the confirmed review before changing its document…")
            return False
        if (
            self._review_has_draft()
            and QMessageBox.question(
                self,
                "Leave this review?",
                "Discard the staged or edited review choices? Saved entries and source evidence remain available.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return False
        cancel = getattr(self._review_widget, "request_cancel", None)
        if cancel is not None and cancel() is False:
            return False
        self.review_host.removeWidget(self._review_widget)
        self._review_widget.hide()
        self._review_widget.deleteLater()
        self._review_widget = None
        self._review_source_id = None
        return True

    def _ensure_review_view(self):
        source_id = self._selected_source()
        summary = self._document_summaries.get(source_id)
        if summary is None:
            return
        if self._review_source_id == source_id and self._review_widget is not None:
            self._refresh_document_review()
            return
        if not self._discard_review():
            return
        self.review_document_header.show()
        if summary.parser_id == REGISTER_PARSER:
            from parsetrail.gui.liability_register_review import LiabilityRegisterReview

            view = LiabilityRegisterReview(self.workspace, source_id, self, embedded=True)
        elif summary.parser_id in LOAN_PARSERS:
            from parsetrail.gui.loan_document_review import LoanDocumentReview

            view = LoanDocumentReview(self.workspace, source_id, self)
            view.preferences_changed.connect(self._sync_preference_controls)
        elif summary.parser_id in SUMMARY_VALUE_PARSERS:
            from parsetrail.gui.statement_summary_review import StatementSummaryReview

            view = StatementSummaryReview(self.workspace, source_id, self)
            view.account_assignment_requested.connect(self._review_source_account)
            view.preferences_changed.connect(self._sync_preference_controls)
        elif summary.parser_id in CARD_STATEMENT_PARSERS:
            view = CardPurchaseReview(self.workspace, source_id, self, embedded=True)
        else:
            view = CashActivityReview(
                self.workspace.profile_path,
                source_id,
                self,
                workspace=self.workspace,
                embedded=True,
            )
        self._review_widget, self._review_source_id = view, source_id
        self._review_dirty = False
        self._review_refresh_key = (
            profile_revision(self.workspace.profile_path),
            self.workspace.preferences(),
            source_id,
        )
        view.jobs.failed.connect(self._document_review_failed)
        tag_bar = getattr(view, "tag_bar", None)
        if tag_bar is not None:
            tag_bar.metadata_changed.connect(self._tags_changed)
        self.review_empty.hide()
        self.review_host.addWidget(view)
        changed = getattr(view, "changed", None)
        if changed is not None:
            changed.connect(lambda: self.refresh(select_source=self._review_source_id))
        initial_posted = getattr(view, "initial_posted", None)
        if initial_posted is not None:
            initial_posted.connect(self._initial_review_posted, Qt.QueuedConnection)
        initial_completed = getattr(view, "initial_review_completed", None)
        if initial_completed is not None:
            initial_completed.connect(self._initial_review_completed, Qt.QueuedConnection)
        transfers_requested = getattr(view, "transfers_requested", None)
        if transfers_requested is not None:
            transfers_requested.connect(self._open_transfers, Qt.QueuedConnection)
        import_requested = getattr(view, "import_requested", None)
        if import_requested is not None:
            import_requested.connect(self._import_for_loan_resolution)
        resolution_visibility = getattr(view, "resolution_visibility_changed", None)
        if resolution_visibility is not None:
            resolution_visibility.connect(self._loan_resolution_visibility)
        getattr(view, "busy_changed", view.jobs.busy_changed).connect(self._embedded_busy)
        columns = getattr(view, "columns", None)
        if columns is not None:
            columns.presentation.jobs.busy_changed.connect(self._embedded_busy)

    def _loan_resolution_visibility(self, active):
        self.review_document_header.setVisible(not active)

    def _tags_changed(self):
        """Reconcile annotations without refreshing financial drafts or journals."""
        for view in (self._global_review, self._review_widget):
            bar = getattr(view, "tag_bar", None)
            if bar is not None:
                bar.reload()
        for view in (self._reports_view,):
            if view is not None:
                view.invalidate_tags()

    def _document_review_failed(self, *_args):
        # The child keeps its draft and exposes explicit recovery. Do not turn
        # its failed read into another automatic read on every busy update.
        self._review_dirty = False
        self._review_refresh_key = None

    def _refresh_document_review(self):
        view = self._review_widget
        if (
            view is None
            or not self._review_dirty
            or view.jobs.writing
            or self.navigation.currentRow() != self.REVIEW
            or self.review_tabs.currentIndex() != 1
        ):
            return
        key = (profile_revision(self.workspace.profile_path), self.workspace.preferences(), self._review_source_id)
        self._review_dirty = False
        if self._review_refresh_key == key:
            return
        self._review_refresh_key = key
        refresh = getattr(view, "refresh_preserving_draft", None)
        if refresh is not None:
            refresh()
        elif not self._review_has_draft():
            view.refresh()

    def _embedded_busy(self, busy):
        self._update_controls()
        if not busy and self._initial_post_pending is not None:
            QTimer.singleShot(0, self, self._advance_after_initial_post)
        if not busy and self._close_after_job:
            self._queue_close()

    def _write_in_progress(self):
        return bool(
            profile_write_pending(self.workspace.profile_path)
            or window_write_pending(self)
            or self.import_worker is not None
            or self.profile_jobs.writing
            or self._reports_writing()
            or getattr(getattr(self._review_widget, "jobs", None), "writing", False)
            or getattr(getattr(self._global_review, "jobs", None), "writing", False)
            or getattr(getattr(self._transfers_view, "jobs", None), "writing", False)
            or getattr(getattr(self._consolidation_dialog, "jobs", None), "writing", False)
        )

    def _reports_writing(self):
        return any(view is not None and view.export_jobs.writing for view in (self._reports_view,))

    def _prepare_review_presentation_close(self, *, closing=False):
        for view in (self._review_widget, self._global_review):
            columns = getattr(view, "columns", None)
            if columns is not None and not columns.prepare_close():
                blocked = columns.presentation.blocked
                if closing:
                    self._close_after_job = not blocked
                self.status.setText(
                    "Display settings need attention. Open Columns to reload, retry or discard unsaved display choices."
                    if blocked
                    else "Saving display settings before leaving this review…"
                )
                return False
        return True

    def _reset_embedded_views(self):
        if not self._prepare_review_presentation_close():
            return False
        if self._global_review is not None:
            if (
                self._global_review.has_unsaved_draft()
                and QMessageBox.question(
                    self,
                    "Leave pending transaction review?",
                    "Discard this staged review set? Saved decisions and original documents remain available.",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return False
        if not self.documents_browser.request_cancel() or not self.account_documents_browser.request_cancel():
            return False
        if self._global_review is not None:
            if not self._global_review.shutdown():
                return False
            self.global_review_host.removeWidget(self._global_review)
            self._global_review.hide()
            self._global_review.deleteLater()
            self._global_review = None
        if self._transfers_view is not None:
            if not self._transfers_view.shutdown():
                return False
            self.transfers_host.removeWidget(self._transfers_view)
            self._transfers_view.hide()
            self._transfers_view.deleteLater()
            self._transfers_view = None
        for attribute, host in (("_reports_view", self.reports_host),):
            view = getattr(self, attribute)
            if view is not None:
                if not view.shutdown():
                    return False
                host.removeWidget(view)
                view.hide()
                view.deleteLater()
                setattr(self, attribute, None)
        self._report_review_target = None
        self._pending_report_source = None
        self._review_source_override = None
        self._account_browser_review = False
        self.back_to_account_documents.hide()
        self._transfer_return_row = None
        self._transfer_return_context = None
        self._initial_post_pending = None
        self._previous_completed_source = None
        self.review_completion.hide()
        self.previous_document_button.hide()
        self._document_report_context = None
        self._budget_document_seed = None
        self._budget_context_notice = ""
        self._report_return_destination = self.REPORTS
        self._last_report_tab = 0
        self.back_to_report_button.hide()
        self.report_context.setText("All profile accounts · Reviewed entries only")
        return True

    def _profile_job_busy(self, busy):
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
            self.recover_source_action,
        ):
            action.setEnabled(not busy and self.import_worker is None)
        self._update_controls()
        if not busy and self._close_after_job:
            self._queue_close()

    def _profile_job_finished(self, key, result):
        handlers = self._profile_job_handlers.pop(key, None)
        self.status.setText("Operation completed.")
        if handlers:
            handlers[0](result)

    def _profile_job_failed(self, key, exc):
        handlers = self._profile_job_handlers.pop(key, None)
        self.status.setText("Operation failed; inspect details and retry.")
        if key in {"read_account_setup_file", "export_account_setup_file", "export_account_setup_read"}:
            from parsetrail.gui.account_setup import account_setup_error

            message = account_setup_error(exc)
        else:
            message = str(exc)
        QMessageBox.warning(self, handlers[1] if handlers else "Operation failed", message)

    def _run_profile_job(self, key, operation, on_success, failure_title, status, *, write=True, connection=True):
        if self.profile_jobs.pending or self.import_worker is not None:
            return False
        self._profile_job_handlers[key] = on_success, failure_title
        if not self.profile_jobs.submit(key, operation, write=write, connection=connection):
            self._profile_job_handlers.pop(key, None)
            return False
        self.status.setText(status)
        return True

    def refresh(self, select_source: str | None = None, *, force=True) -> None:
        self._refresh_import_settings(force=force)
        self._sync_preference_controls()
        revision_changed = profile_revision(self.workspace.profile_path) != self._inventory_revision
        profile_changed = self._inventory_profile != self.workspace.profile_path
        catalog = self.workspace.catalog_cache.load_current()
        self.catalog_label.setText(
            f"Statement formats ready · Verified catalog release {catalog.release_sequence}"
            if catalog is not None
            else "Install statement formats to enable import. No verified catalog installed."
        )
        self._catalog_available = catalog is not None
        if not self._document_summaries:
            self.setProperty("initialFocusObject", "firstImport" if catalog is not None else "installFormats")
        self.install_catalog_button.setText("Manage statement formats…" if catalog else "Install statement formats…")
        self.catalog_label.setVisible(catalog is None)
        self.install_catalog_button.setVisible(catalog is None)
        # A modal return is not a mutation. Preserve loaded views and originals
        # when their profile data is unchanged; explicit Retry still forces the
        # actor's guarded read. These stat hints grant no financial authority.
        if not (force or revision_changed or profile_changed):
            if select_source is not None:
                if self.inventory_pending:
                    self._inventory_selection = select_source
                else:
                    self.sources.select_source(select_source)
            self._update_controls()
            return
        self.documents_browser.set_active(False)
        self.account_documents_browser.set_active(False)
        self._inventory_revision = profile_revision(self.workspace.profile_path)
        self.account_workspace.invalidate()
        if self._reports_view is not None:
            self._reports_view.invalidate(read=self.navigation.currentRow() in (self.BUDGET, self.REPORTS))
        if (force or revision_changed) and self._transfers_view is not None:
            self._transfers_view.invalidate(read=self.navigation.currentRow() == self.TRANSFERS)
        if (force or revision_changed) and self._review_widget is not None:
            self._review_dirty = True
            self._refresh_document_review()
        if (force or revision_changed) and self._global_review is not None:
            self._global_review.invalidate(
                read=self.navigation.currentRow() == self.REVIEW and self.review_tabs.currentIndex() == 0
            )
        self.import_button.setEnabled(
            catalog is not None and self.import_worker is None and self._managed_originals_root is not None
        )
        self.import_folder_button.setEnabled(
            catalog is not None and self.import_worker is None and self._managed_originals_root is not None
        )
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
            self.transfer_review_action,
            self.settlement_review_action,
            self.loan_payment_action,
            self.register_review_action,
            self.account_anchors_action,
            self.source_values_action,
        ):
            action.setEnabled(self.import_worker is None)
        self.transfer_review_button.setEnabled(self.import_worker is None)
        self._inventory_selection = (
            self.sources.selected_source()
            if self._review_source_override is not None
            else select_source or self.sources.selected_source()
        )
        current_account = self.accounts_list.currentItem()
        if current_account is not None:
            self._inventory_account_selection = current_account.data(Qt.UserRole)
        self._inventory_account_document_selection = self.account_documents_browser.selected_source
        self._account_browser_refreshing = True
        self.account_workspace.begin_account_refresh()
        self.accounts_list.clear()
        self.accounts_status.setText("Loading accounts…")
        if self._inventory_profile != self.workspace.profile_path:
            self.sources.replace(())
            self._document_filter_state = DocumentFilters()
            self.document_filters.set_state(self._document_filter_state)
            self.sources.documents_proxy.set_filters(self._document_filter_state)
            self._search_prior_source = None
            self._inventory_profile = self.workspace.profile_path
        self._inventory_generation += 1
        self._inventory_requested = True
        # Source identity, kind and provenance remain valid navigation hints in
        # this same profile. Inventory-dependent actions stay disabled above;
        # a newly opened source view revalidates facts on its service worker.
        if profile_changed:
            self._document_summaries = {}
        self.inventory_status.setText("Loading saved documents…")
        self.status.clear()
        self._update_controls()
        QTimer.singleShot(0, self, self._start_inventory)

    @property
    def inventory_pending(self) -> bool:
        return self._inventory_requested or self._inventory_worker is not None

    def _start_inventory(self) -> None:
        if self._closing or self._inventory_worker is not None or not self._inventory_requested:
            return
        self._inventory_requested = False
        worker = DocumentInventoryWorker(self.workspace.profile_path, self._inventory_generation, self)
        self._inventory_worker = worker
        worker.finished.connect(self._inventory_finished)
        worker.start()

    def _inventory_finished(self) -> None:
        worker = self._inventory_worker
        if worker is None:
            return
        self._inventory_worker = None
        if self._closing:
            self._queue_close()
            return
        if worker.generation == self._inventory_generation:
            if worker.error is None and worker.revision != profile_revision(self.workspace.profile_path):
                # A slow inventory may have started before a confirmed write.
                # Never regress the current freshness hint or apply that result;
                # refresh coalesces current financial reads at their own version.
                self.refresh(select_source=self._inventory_selection)
                return
            if worker.error is not None:
                self._initial_post_pending = None
                if self._pending_report_source is not None:
                    self._pending_report_source = None
                    self.status.setText(
                        "The selected source could not be loaded. Reload Documents and try Review source again."
                    )
                if self._pending_loan_task_source is not None:
                    self._pending_loan_task_source = None
                    self.status.setText(
                        "The loan statement could not be loaded. Reload Documents, then reopen Loan setup."
                    )
                self.sources.replace(())
                self._document_summaries = {}
                self.inventory_status.setText("Documents are unavailable. Reload to retry; saved data has not changed.")
                self.inventory_status.setToolTip(str(worker.error))
                self.accounts_list.clear()
                self.accounts_status.setText("Account choices unavailable. Reload documents to retry.")
                self.account_documents_browser.set_documents(())
                self._account_browser_refreshing = False
                self.account_workspace.sync_accounts()
                self._account_document_selected()
                self.documents_browser.sync_selection()
            else:
                self._inventory_revision = worker.revision
                self._remember_current_profile(getattr(worker.jobs, "token", None))
                self.inventory_status.setToolTip("")
                self._apply_inventory(worker.result)
                selected_id = self._inventory_account_selection
                labels = cash_account_labels(worker.accounts)
                names = Counter(account.name.casefold() for account in worker.accounts)
                duplicates = Counter()
                self.accounts_list.clear()
                for account in worker.accounts:
                    duplicates[account.name.casefold()] += 1
                    name = (
                        account.name
                        if names[account.name.casefold()] == 1
                        else f"{account.name} ({duplicates[account.name.casefold()]})"
                    )
                    product = account_product(account.product_type).label if account.product_type else "Account"
                    item = QListWidgetItem(f"{name}\n{product}")
                    item.setData(Qt.UserRole, account.id)
                    item.setData(Qt.UserRole + 1, account.product_type)
                    item.setData(Qt.UserRole + 2, account.kind)
                    item.setToolTip(f"{labels[account.id]}\nAccount reference: {account.id}")
                    self.accounts_list.addItem(item)
                    if account.id == selected_id:
                        self.accounts_list.setCurrentItem(item)
                self._account_browser_refreshing = False
                self.account_workspace.sync_accounts()
                self._account_document_selected()
                self.accounts_status.setText(
                    f"{len(worker.accounts)} account(s)"
                    if worker.accounts
                    else "No accounts yet. Add an account to connect your documents."
                )
            self._update_controls()
            self.documents_browser.set_active(self.navigation.currentRow() == self.DOCUMENTS)
            self.account_workspace.set_active(self.navigation.currentRow() == self.ACCOUNTS)
            if worker.error is None:
                QTimer.singleShot(0, self, self._refresh_changed_profile)
                if self._pending_loan_task_source is not None:
                    QTimer.singleShot(0, self, self._open_loan_task_source)
                if self._initial_post_pending is not None:
                    QTimer.singleShot(0, self, self._advance_after_initial_post)
                if self._pending_report_source is not None:
                    QTimer.singleShot(0, self, self._resume_report_source)
        if self._inventory_requested:
            QTimer.singleShot(0, self, self._start_inventory)

    def _apply_inventory(self, summaries) -> None:
        self._document_summaries = {summary.source_sha256: summary for summary in summaries}
        self.setProperty(
            "initialFocusObject",
            "documentSearch" if summaries else "firstImport" if self._catalog_available else "installFormats",
        )
        self.document_filters.setVisible(bool(summaries) or bool(self._document_filter_state.active_count))
        prior = self._inventory_selection
        scroll = self.sources.verticalScrollBar().value()
        self.document_filters.set_options(summaries)
        self._document_filter_state = self.document_filters.state()
        selection = self.sources.selectionModel()
        was_blocked = selection.blockSignals(True)
        try:
            self.sources.documents_proxy.set_filters(self._document_filter_state)
            self.sources.replace(summaries, prior, select_first=prior is None)
        finally:
            selection.blockSignals(was_blocked)
        self.sources.verticalScrollBar().setValue(scroll)
        self._update_document_count()
        self._sync_review_selector()
        self.documents_browser.sync_selection()
        self.account_documents_browser.set_documents(summaries, self._inventory_account_document_selection)

    def _filter_documents(self, state) -> None:
        from parsetrail.gui.documents_table import matches

        current = self._selected_source()
        summary = self._document_summaries.get(current)
        if summary is not None and not matches(summary, state) and not self._discard_review():
            self.document_filters.set_state(self._document_filter_state)
            return
        if state.active_count and self._search_prior_source is None:
            self._search_prior_source = current
        selected = self._search_prior_source if not state.active_count else current
        self._document_filter_state = state
        selection = self.sources.selectionModel()
        selection.blockSignals(True)
        try:
            self.sources.documents_proxy.set_filters(state)
            if not self.sources.select_source(selected) and self.sources.model().rowCount():
                self.sources.select_source(self.sources.visible_sources()[0])
        finally:
            selection.blockSignals(False)
        if not state.active_count:
            self._search_prior_source = None
        self._update_document_count()
        self._update_controls()

    def _update_document_count(self):
        if not self.inventory_pending:
            count = self.sources.model().rowCount()
            total = self.sources.documents_model.rowCount()
            self.inventory_status.setText(
                f"{count} of {total} documents"
                if self._document_filter_state.active_count
                else f"{total} saved documents · select one to continue"
                if total
                else "No documents yet. Import a supported PDF statement, CSV, OFX or QFX export to begin."
                if self._catalog_available
                else "First install a signed statement-format package using Install statement formats above."
            )

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, "_inventory_revision"):
            self._refresh_changed_profile()

    def _refresh_changed_profile(self):
        if self._closing or self.import_worker is not None or self.inventory_pending or self._account_edit_in_progress:
            return
        if profile_revision(self.workspace.profile_path) != self._inventory_revision:
            self.refresh(select_source=self._selected_source())

    def _selected_source(self) -> str | None:
        if self.navigation.currentRow() == self.REVIEW and self._review_source_override is not None:
            return self._review_source_override
        return self.sources.selected_source()

    def _update_controls(self, *_args) -> None:
        source_id = self._selected_source()
        summary = self._document_summaries.get(source_id)
        if (
            summary is not None
            and self._review_widget is not None
            and self._review_source_id != source_id
            and (self._review_source_override is None or self.navigation.currentRow() == self.REVIEW)
        ):
            previous_source = self._review_source_id
            if not self._discard_review():
                self.sources.selectionModel().blockSignals(True)
                self.sources.select_source(previous_source)
                self.sources.selectionModel().blockSignals(False)
                return
        available = (
            summary is not None and not self.inventory_pending and not self._write_in_progress() and not self._closing
        )
        self.review_period.setVisible(summary is not None)
        self.review_period.setText(document_period(summary) if summary is not None else "")
        self.sources.setEnabled(not self.inventory_pending and not self._write_in_progress() and not self._closing)
        self.document_filters.setEnabled(
            not self.inventory_pending and not self._write_in_progress() and not self._closing
        )
        if self._review_widget is not None:
            # This view owns its selected-source snapshot and write guards.
            # A temporarily empty/failed document inventory must not prevent
            # inspection, changing selection, or retrying that existing view.
            self._review_widget.setEnabled(
                not self._closing
                and self._review_source_id is not None
                and self._review_widget.jobs.profile == self.workspace.profile_path.resolve()
            )
        self.recover_source_action.setEnabled(available)
        self.preview_button.setEnabled(available)
        self.open_original_button.setEnabled(available)
        self.document_original_action.setEnabled(available)
        batch_available = not self._write_in_progress() and not self._closing
        self.manage_tags_action.setEnabled(batch_available)
        self.import_button.setEnabled(
            self._catalog_available and batch_available and self._managed_originals_root is not None
        )
        self.import_folder_button.setEnabled(self.import_button.isEnabled())
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
            self.add_financial_account_action,
            self.edit_financial_account_action,
            self.import_account_setup_action,
            self.export_account_setup_action,
            self.account_anchors_action,
            self.source_values_action,
            self.source_opening_action,
            self.transfer_review_action,
            self.settlement_review_action,
            self.loan_payment_action,
        ):
            action.setEnabled(batch_available)
        self.loan_setup_action.setEnabled(batch_available)
        self.outstanding_loan_setup_button.setEnabled(batch_available and not self.inventory_pending)
        self.outstanding_loan_setup_button.setVisible(
            any(summary.pending_loan_setups for summary in self._document_summaries.values())
        )
        self.install_catalog_button.setEnabled(batch_available)
        self.formats_action.setEnabled(batch_available)
        self.folder_action.setEnabled(self.import_folder_button.isEnabled())
        self.document_assign_action.setEnabled(batch_available)
        self.document_details_action.setEnabled(available)
        for action in (
            self.add_financial_account_action,
            self.edit_financial_account_action,
            self.categories_action,
            self.source_opening_action,
            self.tangible_assets_action,
        ):
            action.setEnabled(batch_available)
        self._update_tangible_value_action()
        self.import_account_setup_action.setEnabled(batch_available and not self.profile_jobs.pending)
        self.export_account_setup_action.setEnabled(batch_available and not self.profile_jobs.pending)
        self.consolidate_accounts_action.setEnabled(
            batch_available
            and not self.profile_jobs.pending
            and not self.inventory_pending
            and self.accounts_list.count() >= 2
        )
        self.account_continuity_action.setEnabled(
            batch_available
            and not self.profile_jobs.pending
            and not self.inventory_pending
            and self.accounts_list.count() >= 1
        )
        self.batch_accounts_button.setEnabled(batch_available)
        self.batch_accounts_action.setEnabled(batch_available)
        self.review_document_button.setEnabled(available)
        self.document_details_button.setEnabled(available)
        self.review_document_selector.setEnabled(
            batch_available and not self.inventory_pending and bool(self._document_summaries)
        )
        self.review_document_selector.blockSignals(True)
        self.review_document_selector.setCurrentIndex(self.review_document_selector.findData(source_id))
        self.review_document_selector.blockSignals(False)
        self.next_document_button.setEnabled(
            batch_available
            and not self.inventory_pending
            and any(self._needs_attention(item) for item in self._document_summaries.values())
        )
        self.document_spending_button.setEnabled(
            available
            and summary.start is not None
            and summary.end is not None
            and summary.start <= summary.end < date.max
        )
        is_card = summary is not None and summary.parser_id in CARD_STATEMENT_PARSERS
        is_register = summary is not None and summary.parser_id == REGISTER_PARSER
        is_summary = summary is not None and summary.parser_id in SUMMARY_VALUE_PARSERS
        self.document_spending_button.setText("View account value" if is_summary else "View spending")
        self.document_spending_button.setToolTip(
            "View this account's recorded value at the statement end date."
            if is_summary
            else "View reviewed spending for this document's dates."
        )
        if is_summary:
            self.document_spending_button.setEnabled(
                available and summary.end is not None and len(summary.associated_account_ids) == 1
            )
        self.cash_review_button.setEnabled(available and not is_card and not is_register and not is_summary)
        self.cash_review_button.setVisible(not is_card and not is_register and not is_summary)
        self.card_review_button.setEnabled(available and is_card)
        self.card_review_button.setVisible(is_card)
        self.register_review_action.setEnabled(available and is_register)
        self.register_button.setEnabled(available and is_register)
        self.register_button.setVisible(is_register)
        self.source_review_button.setEnabled(available and summary.has_identified_accounts)
        self.source_review_button.setVisible(bool(summary and summary.has_identified_accounts))
        self.change_document_account_action.setEnabled(available and summary.has_identified_accounts)
        self.change_row_accounts_action.setEnabled(available and summary.has_unidentified_rows)
        self.source_review_button.setText(
            "Confirm document accounts"
            if summary and summary.unassigned_source_accounts
            else "Change document accounts…"
        )
        self.review_button.setEnabled(available and summary.has_unidentified_rows)
        self.review_button.setText(
            "Review row account assignments"
            if summary is not None and summary.has_unidentified_rows and summary.assigned_row_count
            else "Assign rows without an account"
        )
        if summary is not None:
            details = ""
            if summary.overlapping_source_ids:
                details = (
                    f"Possible period overlap with {len(summary.overlapping_source_ids)} other document(s) "
                    "on a confirmed account. Check possible repeated rows before posting."
                )
            association = document_account_association(summary)
            self.selected_details.setText(f"{details}\n{association}".strip())
            self.selected_details.setToolTip(
                f"{document_title(summary)}\n{document_period(summary)} · {summary.row_count} source row(s)"
            )
            related = []
            for other_id in summary.overlapping_source_ids:
                other = self._document_summaries.get(other_id)
                related.append(f"{document_title(other)} · {document_period(other)}\n{other_id}" if other else other_id)
            self.document_technical_details.setPlainText(
                f"Parser: {summary.parser_id}\nSource SHA-256: {summary.source_sha256}\n"
                f"Date origins: start {summary.start_provenance}; end {summary.end_provenance}. "
                "Activity counts are conservative and can include supporting repeats. "
                "Full allocation does not establish complete source capture or reconciliation."
                + ("\nPossibly overlapping documents:\n" + "\n".join(related) if summary.overlapping_source_ids else "")
            )
            # Document and dates remain directly above in the selector. Keep the
            # working area for decisions and enough source rows to compare.
            partial_assignment = bool(
                summary.assigned_row_count and (summary.unassigned_source_accounts or summary.unassigned_activity_rows)
            )
            self.review_context.setText(
                "Loan funding date not established · initial borrowing not posted"
                if summary.pending_loan_setups
                else (
                    "Statement value needs review"
                    if summary.pending_summary_values == 1
                    else f"{summary.pending_summary_values} statement values need review"
                )
                + " · summary totals are not transactions"
                if summary.pending_summary_values
                else "Statement value recorded · summary review complete"
                if is_summary and summary.reviewed_summary_values
                else f"{summary.pending_activity_rows} imported rows not posted · may include repeats or pending transfers"
                if summary.pending_activity_rows
                else "No pending imported rows · source coverage still needs checking"
            )
            account_state = (
                "Find the checking receipt to establish the accounting date and post the borrowing once."
                if summary.pending_loan_setups
                else "No ordinary transaction rows are eligible for review. Inspect the retained records and original."
                if summary.document_kind == "structured_export" and not summary.row_count
                else "No activity rows captured. Inspect source evidence and document checks before interpreting totals."
                if not summary.row_count
                else "Confirm the account before reviewing activity. Account assignment adds no spending."
                if summary.unassigned_source_accounts or summary.unassigned_activity_rows
                else "Review the statement's values below, then record its closing value."
                if summary.pending_summary_values
                else "Value recorded. Inspect its source or saved value history below."
                if is_summary and summary.reviewed_summary_values
                else "Choose rows below, then add your review choices."
                if summary.pending_activity_rows
                else "Review saved choices or open Budget for the monthly result."
            )
            self.review_progress.setText("" if partial_assignment else account_state)
            self.account_assignment_status.setText(
                "Review confirmed rows; "
                + (
                    f"{summary.unassigned_source_accounts} document account(s) still need assignment."
                    if summary.unassigned_source_accounts
                    else f"{summary.unassigned_activity_rows} row(s) still need an account."
                )
                if partial_assignment
                else f"{summary.unassigned_source_accounts} document account(s) need confirmation."
                if summary.unassigned_source_accounts
                else f"{summary.unassigned_activity_rows} activity row(s) still need a confirmed account."
                if summary.unassigned_activity_rows
                else association + ". Account assignment is separate from activity review."
            )
            self.review_document_button.setText(
                "Confirm account"
                if summary.unassigned_activity_rows or summary.unassigned_source_accounts
                else "Find loan funding"
                if summary.pending_loan_setups
                else "Review statement value"
                if summary.pending_summary_values
                else "View statement value"
                if is_summary
                else "Review activity"
                if summary.pending_activity_rows
                else "View document"
            )
            set_field_state(
                self.review_document_button,
                "ready"
                if summary.unassigned_activity_rows
                or summary.unassigned_source_accounts
                or summary.pending_summary_values
                or summary.pending_activity_rows
                or summary.pending_loan_setups
                else "neutral",
            )
            self.review_guidance.setText(
                "Review confirmed rows below. Assign the remaining accounts before reviewing their activity."
                if partial_assignment
                else "Confirm the document account first. Suggestions need your confirmation."
                if summary.unassigned_activity_rows or summary.unassigned_source_accounts
                else "The statement shows principal already owed. Link a dated checking receipt below; "
                "the statement date is not a borrowing date."
                if summary.pending_loan_setups
                else "Record the printed closing value. Contributions and market changes remain summary evidence."
                if summary.pending_summary_values
                else "The statement value is recorded. Summary totals do not create individual transactions or budget effects."
                if is_summary and summary.reviewed_summary_values
                else "Review supported activity or check repeated evidence. Unallocated counts can include supporting copies; "
                "do not post them twice. Transfers, repayments and loan splits have separate review."
                if summary.pending_activity_rows
                else "Activity has full allocation. Statement checks, source completeness and corrections remain separate tasks."
            )
            self.account_group.setTitle(
                "Confirm account"
                if not partial_assignment and (summary.unassigned_source_accounts or summary.unassigned_activity_rows)
                else ""
            )
            self.account_group.setFlat(partial_assignment)
            if partial_assignment:
                self.account_group.layout().setContentsMargins(0, 0, 0, 0)
            else:
                self.account_group.layout().setContentsMargins(self._account_group_margins)
            self.account_group.setVisible(bool(summary.unassigned_source_accounts or summary.unassigned_activity_rows))
            self.review_button.setVisible(summary.has_unidentified_rows)
            if self.navigation.currentRow() == self.REVIEW and self.review_tabs.currentIndex() == 1:
                self._ensure_review_view()
        else:
            self.selected_details.setText("Select a document to see its account, dates and next action.")
            self.account_group.hide()
            self.document_technical_details.clear()
            self.review_context.setText("Choose a document in Documents to start or resume its review.")
            self.account_assignment_status.setText("Account status will appear when a document is selected.")
            self.review_guidance.setText(
                "Document details are loading." if self.inventory_pending else "Choose a document first."
            )
            self.review_progress.setText(
                "Loading documents… Saved entries are unchanged."
                if self.inventory_pending
                else self.inventory_status.text()
                if not self._document_summaries
                else "Choose a document above to review its account and activity."
            )
            self.review_empty.setText(
                "Import documents from Documents to begin. Account assignment and reviewed activity are separate steps."
                if not self.inventory_pending and not self.sources.documents_model.rowCount()
                else "Choose a document to see its supported activity and remaining decisions."
            )
            self.review_empty.setVisible(self._review_widget is None)

    def _assign_document_accounts(self) -> None:
        if self.import_worker is not None or self._closing:
            return
        source_id = self._selected_source()
        dialog = BatchAccountAssignment(self.workspace, self)
        dialog.exec()
        if dialog.changed:
            self.refresh(select_source=source_id)

    def _open_original(self) -> None:
        source_id = self._selected_source()
        if source_id is None or self.import_worker is not None:
            return
        operation = open_original_document(self.workspace.profile_path, source_id, self)
        self.statusBar().showMessage(operation.status)
        operation.status_changed.connect(self.statusBar().showMessage)

    def _review_document(self, *_args) -> None:
        summary = self._document_summaries.get(self._selected_source())
        if summary is None or self.import_worker is not None:
            return
        if self.navigation.currentRow() == self.DOCUMENTS:
            if not self._discard_review_for_source(summary.source_sha256):
                return
            self._review_source_override = None
            self._account_browser_review = False
            self.back_to_account_documents.hide()
        self.review_tabs.setCurrentIndex(1)
        self.navigation.setCurrentRow(self.REVIEW)
        if summary.unassigned_source_accounts:
            self._review_source_account()
        elif summary.unassigned_activity_rows:
            self._review_account()
        elif summary.parser_id in SUMMARY_VALUE_PARSERS:
            self._ensure_review_view()
            self._review_widget.action_button.setFocus()
        elif summary.pending_activity_rows:
            if summary.parser_id == REGISTER_PARSER:
                self._review_register_activity()
            elif summary.parser_id in CARD_STATEMENT_PARSERS:
                self._review_card_purchases()
            else:
                self._review_cash_activity()
        else:
            if summary.parser_id == REGISTER_PARSER:
                self.register_button.setFocus()
            elif summary.parser_id in CARD_STATEMENT_PARSERS:
                self.card_review_button.setFocus()
            else:
                self.cash_review_button.setFocus()

    def _open_account_positions(self) -> None:
        self.navigation.setCurrentRow(self.ACCOUNTS)
        self.account_workspace.tabs.setCurrentIndex(self.account_workspace.OVERVIEW)

    def _choose_import(self) -> None:
        sources, _filter = QFileDialog.getOpenFileNames(
            self,
            "Select statements or exports",
            "",
            "Supported sources (*.csv *.pdf *.ofx *.qfx);;Financial exports (*.ofx *.qfx *.csv);;PDF statements (*.pdf)",
            options=QFileDialog.ReadOnly,
        )
        if len(sources) == 1:
            self.start_import(Path(sources[0]))
        elif sources:
            self.start_batch_import(tuple(Path(source) for source in sources))

    def _import_for_loan_resolution(self):
        view = self._review_widget
        if view is None or getattr(view, "resolution", None) is None or self._write_in_progress():
            return
        # Keep the reusable source workspace and its explicit draft through
        # normal import previews, account assignment and the inventory refresh.
        self._loan_resolution_import = (
            self.workspace.profile_path,
            ref(view),
            self._review_source_id,
            self._review_source_override,
        )
        self._review_source_override = self._review_source_id
        self._choose_import()
        if self.import_worker is None:
            self._resume_loan_resolution_import()

    def _resume_loan_resolution_import(self):
        context, self._loan_resolution_import = self._loan_resolution_import, None
        if context is None:
            return
        profile, owner_ref, source, prior_override = context
        owner = owner_ref()
        if (
            self.workspace.profile_path != profile
            or owner is None
            or not isValid(owner)
            or self._review_widget is not owner
            or self._review_source_id != source
        ):
            return
        self._review_source_override = prior_override
        owner.refresh_preserving_draft()
        self.status.setText(
            "Returned to the selected loan activity. Draft amounts and evidence choices are retained; current coverage and preflight must be refreshed before confirmation."
        )

    def _choose_import_folder(self) -> None:
        dialog = FolderImportDialog(self.workspace, self)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            discovery = dialog.discovery
            expected_originals_root = Path(dialog.destination.text())
        finally:
            dialog.deleteLater()
        self._sync_preference_controls()
        self.start_batch_import(discovery.paths, discovery=discovery, expected_originals_root=expected_originals_root)

    def _refresh_import_settings(self, *, force=False):
        path = self.workspace.import_settings_path
        if not force and self._import_settings_scope == path and self._import_settings_snapshot is not None:
            return
        if self._import_settings_scope != path:
            self._managed_originals_root = None
            self._import_settings_snapshot = None
            self._pending_originals.clear()
            self._update_pending_originals()
        self._import_settings_scope = path
        self.import_settings_jobs.submit(("import_settings", path), ExternalCommand("read_import_settings", (path,)))

    def _import_settings_loaded(self, key, snapshot):
        if key[1] != self.workspace.import_settings_path:
            return
        self._import_settings_snapshot = snapshot
        self._managed_originals_root = self.workspace.managed_originals_path(snapshot.settings)
        self.managed_originals_destination.setText(str(self._managed_originals_root))
        self.managed_originals_destination.setToolTip(str(self._managed_originals_root))
        self.managed_originals_destination.setCursorPosition(0)
        self.managed_import_note.setText(managed_import_policy())
        self._update_controls()

    def _import_settings_failed(self, key, error):
        if key[1] != self.workspace.import_settings_path:
            return
        self._import_settings_snapshot = self._managed_originals_root = None
        self.managed_originals_destination.setText("Unavailable - open Settings > Originals folder or reload Documents")
        self.managed_originals_destination.setToolTip(str(error))
        self._update_controls()

    def _record_original_outcomes(self, outcomes):
        # Runtime presentation only. Paths grant no import/deletion authority
        # and are never written to financial records or replayed on startup.
        for path, organization in outcomes:
            if organization is None:
                continue
            if organization.status == "pending":
                self._pending_originals[path] = organization
            else:
                self._pending_originals.pop(path, None)
        self._update_pending_originals()

    def _update_pending_originals(self):
        previous = self.pending_originals_choice.currentData()
        self.pending_originals_choice.blockSignals(True)
        self.pending_originals_choice.clear()
        for path in self._pending_originals:
            self.pending_originals_choice.addItem(path.name, path)
        self.pending_originals_choice.setCurrentIndex(max(0, self.pending_originals_choice.findData(previous)))
        self.pending_originals_choice.blockSignals(False)
        self.pending_originals_choice.setVisible(len(self._pending_originals) > 1)
        self.pending_originals_panel.setVisible(bool(self._pending_originals))
        self._pending_original_selected()

    def _pending_original_selected(self, *_args):
        path = self.pending_originals_choice.currentData()
        self.pending_original_path.setText(str(path) if path is not None else "")
        self.pending_original_path.setToolTip(str(path) if path is not None else "")
        self.pending_original_path.setCursorPosition(0)

    def _edit_originals_folder(self) -> None:
        if self.import_worker is not None:
            return
        exec_disposable(OriginalsFolderDialog(self.workspace, self))
        self._refresh_import_settings(force=True)

    def _choose_catalog_release(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Select signed statement formats (folder containing catalog.json and catalog.sig)"
        )
        if not directory:
            return
        workspace, package = self.workspace, Path(directory)

        def installed(release):
            self.refresh()
            message = f"Statement formats ready. Verified catalog release {release.catalog.release_sequence} installed."
            if release.institution_error_code:
                message += (
                    " Institution names could not be retained in this profile. Retry when the profile is available; "
                    "account creation will also retry. Details: " + release.institution_error_code
                )
            self.status.setText(message)

        self._run_profile_job(
            "install_formats",
            CompoundCommand(
                "catalog_install",
                (package,),
                {
                    "profile_path": workspace.profile_path,
                    "catalog_cache_path": workspace.catalog_cache.root,
                    "trusted_keys": workspace.catalog_cache.trusted_keys,
                    "preferences_paths": workspace.preferences_paths,
                },
            ),
            installed,
            "Format activation or profile retention could not be confirmed; reload to check",
            "Verifying the signed statement-format package…",
        )

    def _new_profile(self) -> None:
        if self.import_worker is not None:
            return
        selected = choose_new_workspace(
            self,
            default_profiles_directory(),
            self.workspace.catalog_cache.root,
            trusted_keys=self.workspace.catalog_cache.trusted_keys,
            preferences_paths=self.workspace.preferences_paths,
        )
        if selected is not None:
            self._select_workspace(selected)

    def _select_workspace(self, selected: Workspace) -> None:
        if self._write_in_progress():
            self.status.setText("Finish the current confirmed operation before opening another profile.")
            return
        previous = self.workspace
        previous_source = self._selected_source()
        candidate = None
        installed = False
        try:
            candidate = admit_workspace(selected, self)
            # Admission runs a nested event loop. A confirmed operation may
            # have arrived since the initial switch check.
            if self._write_in_progress():
                self.status.setText("Finish the current confirmed operation before opening another profile.")
                return
            if not self._discard_review() or not self._reset_embedded_views():
                return
            if not self.profile_jobs.close():
                self.status.setText("Finish the current confirmed operation before opening another profile.")
                return
            self._profile_job_handlers.clear()
            close_original_navigation(self)
            if self._evidence_summary_jobs is not None:
                self._evidence_summary_jobs.close()
                self._evidence_summary_jobs.deleteLater()
                self._evidence_summary_jobs = None
            self.evidence_import_notice.hide()
            self.profile_jobs.deleteLater()
            self.profile_jobs = candidate
            installed = True
            self.profile_jobs.completed.connect(self._profile_job_finished)
            self.profile_jobs.failed.connect(self._profile_job_failed)
            self.profile_jobs.busy_changed.connect(self._profile_job_busy)
            self.workspace = selected
            self.account_workspace.set_workspace(selected)
            self.profile_label.setText(str(selected.profile_path))
            self.profile_label.setCursorPosition(0)
            self.profile_name.setText(profile_display_name(selected.profile_path))
            self.profile_settings_header.setText("This profile — " + profile_display_name(selected.profile_path))
            self.profile_name.setToolTip(str(selected.profile_path))
            self.sources.replace(())
            self._document_summaries = {}
            self.accounts_list.clear()
            self.documents_browser.set_workspace(
                selected, presentation_path=selected.presentation_path("documents-browser.json")
            )
            self.account_documents_browser.set_workspace(
                selected, presentation_path=selected.presentation_path("account-documents-browser.json")
            )
            self.refresh()
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            if str(exc) == "profile_request_cancelled":
                self.status.setText("Profile checking canceled. The current profile and choices are retained.")
                return
            if installed:
                self.inventory_status.setText(
                    "The selected profile is open, but its view is unavailable. Reload to retry."
                )
                self.status.setText("Selected profile opened. Reload its view to continue.")
                QMessageBox.warning(self, "Selected profile view unavailable", str(exc))
                return
            self.workspace = previous
            self.documents_browser.set_workspace(
                previous, presentation_path=previous.presentation_path("documents-browser.json")
            )
            self.account_documents_browser.set_workspace(
                previous, presentation_path=previous.presentation_path("account-documents-browser.json")
            )
            try:
                self.refresh(select_source=previous_source)
            except (ProfileFormatError, sqlite3.Error, OSError, ValueError):
                self.sources.replace(())
                self.import_button.setEnabled(False)
                self.import_folder_button.setEnabled(False)
                self._update_controls()
                self.status.setText(
                    "The current profile is retained, but its view could not refresh. Reopen it to retry."
                )
            QMessageBox.warning(self, "Profile was not opened", str(exc))
            return
        finally:
            if candidate is not None and not installed:
                candidate.close()
                candidate.deleteLater()
        self.profile_label.setText(str(selected.profile_path))
        self.profile_label.setCursorPosition(0)
        self.profile_name.setText(profile_display_name(selected.profile_path))
        self.profile_name.setToolTip(str(selected.profile_path))
        if self.navigation.currentRow() in (self.ACCOUNTS, self.BUDGET, self.REPORTS):
            self._ensure_report_view(self.navigation.currentRow())
        self.status.setText("Opened profile. Its path is shown above.")
        self._remember_current_profile()

    def _switch_profile(self, path: Path) -> None:
        if self.import_worker is not None:
            return
        try:
            selected = Workspace(
                path,
                self.workspace.catalog_cache.root,
                trusted_keys=self.workspace.catalog_cache.trusted_keys,
                preferences_paths=self.workspace.preferences_paths.for_profile(path),
            )
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            QMessageBox.warning(self, "Profile was not opened", str(exc))
            return
        self._select_workspace(selected)

    def _choose_profile(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "Open a profile",
            str(self.workspace.profile_path.parent),
            "ParseTrail profiles (*.db);;All files (*)",
            options=QFileDialog.ReadOnly,
        )
        if selected:
            if Path(selected).suffix.lower() != ".db":
                QMessageBox.warning(self, "Profile was not opened", "Choose a .db profile. Restore .dbb backups first.")
                return
            self._switch_profile(Path(selected))

    def _show_data_locations(self) -> None:
        show_data_locations(
            self,
            self.workspace.profile_path,
            self.workspace.catalog_cache.root,
            self.workspace.preferences_paths,
            originals=self._managed_originals_root,
            import_settings=self.workspace.import_settings_path,
            state=self.state_path,
            trust=self.trust_path,
        )

    def _remember_current_profile(self, token=None):
        token = token or self.profile_jobs.token
        if token is None:
            return
        identity = (self.workspace.profile_path, token.profile_id)
        if identity == self._remembered_profile:
            return
        try:
            remember_profile(self.state_path, *identity)
            self._remembered_profile = identity
        except (OSError, ValueError):
            self.status.setText("Profile opened. Recent profiles could not be saved; check this computer's settings.")

    def _recover_source_original(self) -> None:
        source_id = self._selected_source()
        if source_id is None or self.import_worker is not None:
            return
        workspace = self.workspace

        def choose_destination(suffix):
            if workspace is not self.workspace or self._selected_source() != source_id:
                return
            proposed = workspace.profile_path.with_name(f"source-{source_id[:16]}{suffix}")
            selected, _filter = QFileDialog.getSaveFileName(
                self, "Save selected source original", str(proposed), "All files (*)"
            )
            if not selected:
                return
            destination = Path(selected)
            self._run_profile_job(
                "recover_original",
                ExternalCommand(
                    "recover_original",
                    (source_id, destination),
                    {
                        "profile_path": workspace.profile_path,
                        "catalog_cache_path": workspace.catalog_cache.root,
                        "trusted_keys": workspace.catalog_cache.trusted_keys,
                        "preferences_paths": workspace.preferences_paths,
                    },
                ),
                lambda saved: show_path_notice(
                    self,
                    "Source original saved",
                    "Saved the exact original document retained in this profile:",
                    saved,
                    "This file contains financial data and is not encrypted by ParseTrail. "
                    "The profile and its saved evidence were not changed.",
                ),
                "Source original was not saved",
                "Verifying and saving the selected original…",
            )

        self._run_profile_job(
            "prepare_recovery",
            CompoundCommand("source_suffix", (source_id,)),
            choose_destination,
            "Source original unavailable",
            "Loading the selected original…",
            write=False,
        )

    def _export_account_setup(self):
        workspace = self.workspace

        def choose_destination(content):
            if workspace is not self.workspace:
                return
            proposed = workspace.profile_path.with_name("account-setup.json")
            selected, _filter = QFileDialog.getSaveFileName(
                self, "Export account setup · contains account numbers", str(proposed), "Account setup JSON (*.json)"
            )
            if not selected:
                return
            destination = Path(selected)
            if not destination.suffix:
                destination = destination.with_suffix(".json")
            self._run_profile_job(
                "export_account_setup_file",
                ExternalCommand("export_account_setup", (destination, content)),
                lambda saved: show_path_notice(
                    self,
                    "Account setup exported",
                    "Account metadata was saved locally:",
                    saved,
                    "This JSON can contain full account numbers and matching identities. It contains no documents, "
                    "balances, transactions, valuations or posting permissions. Keep it somewhere private.",
                ),
                "Account setup was not exported",
                "Saving account setup JSON…",
                connection=False,
            )

        self._run_profile_job(
            "export_account_setup_read",
            CompoundCommand("account_setup_export"),
            choose_destination,
            "Account setup is unavailable",
            "Reading account setup…",
            write=False,
        )

    def _import_account_setup(self):
        if self.import_worker is not None or self.profile_jobs.pending:
            return
        selected, _filter = QFileDialog.getOpenFileName(
            self, "Import account setup", str(self.workspace.profile_path.parent), "Account setup JSON (*.json)"
        )
        if not selected:
            return
        workspace, source = self.workspace, Path(selected)

        def review(content):
            if workspace is not self.workspace:
                return
            from parsetrail.gui.account_setup import AccountSetupImport

            dialog = AccountSetupImport(workspace, content, self, source_name=source.name)
            result = []
            dialog_ref = ref(dialog)

            # Consume the result while the modal still owns its GUI resources.
            def consume_result(_code):
                current = dialog_ref()
                if current is not None:
                    result.append(current.import_result)

            dialog.finished.connect(consume_result)
            exec_disposable(dialog)
            if result and result[0] is not None:
                imported = result[0]
                self.refresh(force=False)
                self.status.setText(
                    f"Account setup imported: {len(imported.added_account_ids)} accounts added, "
                    f"{imported.added_matching_identity_count} matching identities added, "
                    f"{len(imported.already_present_account_ids)} already present, "
                    f"{len(imported.skipped_account_ids)} skipped. No financial entries were created."
                )

        self._run_profile_job(
            "read_account_setup_file",
            ExternalCommand("read_account_setup", (source,)),
            review,
            "Account setup could not be read",
            "Reading account setup JSON…",
            write=False,
            connection=False,
        )

    def _backup_profile(self) -> None:
        if self.import_worker is not None:
            return
        proposed = self.workspace.profile_path.with_name(f"{self.workspace.profile_path.stem}-backup.dbb")
        selected, _filter = QFileDialog.getSaveFileName(
            self, "Back up current profile", str(proposed), "ParseTrail backups (*.dbb);;All files (*)"
        )
        if not selected:
            return
        destination = Path(selected)
        if not destination.suffix:
            destination = destination.with_suffix(".dbb")
        source = self.workspace.profile_path
        self._run_profile_job(
            "backup",
            ExternalCommand("snapshot", (source, destination)),
            lambda saved: show_path_notice(
                self,
                "Backup verified",
                "Verified profile backup:",
                saved,
                "This file contains financial source evidence and is not encrypted by ParseTrail.",
            ),
            "Backup was not created",
            "Creating and verifying profile backup…",
        )

    def _restore_profile(self) -> None:
        if self.import_worker is not None:
            return
        backup, _filter = QFileDialog.getOpenFileName(
            self,
            "Select a profile backup",
            str(self.workspace.profile_path.parent),
            "ParseTrail backups (*.dbb *.db);;All files (*)",
            options=QFileDialog.ReadOnly,
        )
        if not backup:
            return
        proposed = self.workspace.profile_path.with_name(f"{self.workspace.profile_path.stem}-restored.db")
        selected, _filter = QFileDialog.getSaveFileName(
            self, "Restore to a new profile", str(proposed), "ParseTrail profiles (*.db);;All files (*)"
        )
        if not selected:
            return
        destination = Path(selected)
        if not destination.suffix:
            destination = destination.with_suffix(".db")
        backup_path = Path(backup)
        self._run_profile_job(
            "restore",
            ExternalCommand("snapshot", (backup_path, destination)),
            self._switch_profile,
            "Restore was not created",
            "Restoring and verifying a new profile…",
            connection=False,
        )

    def _getting_started(self):
        show_workspace_help(self)
        self._sync_preference_controls()

    def _review_batch_loan_setups(self):
        sources = self._pending_loan_setup_sources
        self._pending_loan_setup_sources = None
        self._review_loan_setups(source_sha256s=sources)

    def _review_loan_setups(self, _checked=False, *, source_sha256s=None):
        if self.import_worker is not None:
            return
        from parsetrail.gui.loan_setup_tasks import LoanSetupTasks

        dialog = LoanSetupTasks(self.workspace, self, source_sha256s=source_sha256s)
        dialog.changed.connect(self.refresh)
        dialog.source_requested.connect(self._loan_task_source_requested)
        exec_disposable(dialog)

    def _loan_task_source_requested(self, source_sha256):
        self._pending_loan_task_source = (self.workspace.profile_path, source_sha256)
        self._loan_task_inventory_refreshed = False
        QTimer.singleShot(0, self, self._open_loan_task_source)

    def _open_loan_task_source(self):
        pending = self._pending_loan_task_source
        if pending is None:
            return
        profile, source_sha256 = pending
        if profile != self.workspace.profile_path:
            self._pending_loan_task_source = None
            return
        if self.inventory_pending:
            self.status.setText("Loading the selected loan statement for Review…")
            return
        if source_sha256 not in self._document_summaries and not self._loan_task_inventory_refreshed:
            self._loan_task_inventory_refreshed = True
            self.refresh(select_source=source_sha256)
            return
        self._pending_loan_task_source = None
        self.navigation.setCurrentRow(self.REVIEW)
        if self._select_review_source(source_sha256):
            self._review_document()
        else:
            self.status.setText(
                "The loan statement could not be selected. Reopen Loan setup after refreshing Documents."
            )

    def _confirm_import_options(self):
        try:
            introduction = preference_snapshot(self.workspace, self, introduction=True)
            if introduction.introduction_needed:
                if not show_import_introduction(self.workspace, self, snapshot=introduction):
                    return False
                self._sync_preference_controls()
            return True
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Import options unavailable", str(exc))
            return False

    def start_import(self, source_path: Path) -> None:
        if self.import_worker is not None or self._managed_originals_root is None:
            return
        if not self._confirm_import_options():
            return
        self.import_worker = ImportWorker(
            self.workspace,
            source_path,
            self,
            service=self.profile_jobs.service,
            expected_originals_root=self._managed_originals_root,
        )
        self.import_worker.finished.connect(self._import_finished, Qt.QueuedConnection)
        self.import_worker.import_review_requested.connect(self._review_import_accounts)
        self._begin_import_progress((source_path,))
        self.import_button.setEnabled(False)
        self.import_folder_button.setEnabled(False)
        self.recover_source_action.setEnabled(False)
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
        ):
            action.setEnabled(False)
        self._update_controls()
        self.import_worker.start()

    def start_batch_import(self, paths: tuple[Path, ...], *, discovery=None, expected_originals_root=None) -> None:
        if self.import_worker is not None or not paths or self._managed_originals_root is None:
            return
        try:
            paths = normalize_import_paths(paths)
        except WorkspaceError as error:
            QMessageBox.warning(self, "Batch import was not started", import_failure_guidance(str(error)))
            return
        if not self._confirm_import_options():
            return
        self.import_worker = BatchImportWorker(
            self.workspace,
            paths,
            self,
            service=self.profile_jobs.service,
            discovery=discovery,
            expected_originals_root=expected_originals_root or self._managed_originals_root,
        )
        self.import_worker.progressed.connect(self._batch_progress)
        self.import_worker.outcomes_changed.connect(self._batch_outcomes)
        self.import_worker.finished.connect(self._import_finished, Qt.QueuedConnection)
        self.import_worker.import_review_requested.connect(self._review_import_accounts)
        self._begin_import_progress(paths)
        self.import_button.setEnabled(False)
        self.import_folder_button.setEnabled(False)
        self.recover_source_action.setEnabled(False)
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
        ):
            action.setEnabled(False)
        self._update_controls()
        self.import_worker.start()

    def _begin_import_progress(self, paths):
        self._import_generation += 1
        self._import_review_request = None
        self._import_avoid = ()
        self.progress = ImportProgress(paths, self)
        self.progress.cancel_remaining.connect(self._cancel_import)
        self._queue_import_surface("progress")

    def _queue_import_surface(self, kind, request=None):
        # A parent-owned timer crosses the native button/close callback boundary.
        # Replacing this tuple invalidates any earlier decision's pending handoff.
        self._import_presentation = (self._import_generation, self.import_worker, kind, request)
        self._import_presentation_timer.start(0)

    def _show_import_surface(self):
        pending, self._import_presentation = self._import_presentation, None
        if pending is None:
            return
        generation, worker, kind, request = pending
        if generation != self._import_generation or worker is not self.import_worker or self.progress is None:
            return
        if worker.isFinished():
            # Its queued finished delivery owns the outcome and cleanup. Do not
            # flash an obsolete surface ahead of that delivery.
            return
        if kind == "review":
            if request is not self._import_review_request or request.decided.is_set():
                return
            if worker.cancel_event.is_set() or self._close_after_import:
                request.finish(None)
                self._cancel_import()
                return
            try:
                if self.import_preview is None:
                    self.import_preview = ImportAccountReview(
                        account_institutions(self),
                        self,
                        presentation_path=self.workspace.presentation_path("import-presentation.json"),
                    )
                    self.import_preview.abbreviated_matching_changed.connect(self._set_abbreviated_matching)
                    self.import_preview.import_preview_mode_changed.connect(self._set_import_preview_mode)
                    self.import_preview.show_original_preference_changed.connect(
                        self._set_show_original_for_new_accounts
                    )
                    self.import_preview.cancel_remaining.connect(self._cancel_import)
                    self.import_preview.decision_submitted.connect(self._import_decision_submitted)
                self.progress.hide()
                self.import_preview.present(request)
            except Exception:
                request.fail()
                self._import_review_request = None
                self._queue_import_surface("progress")
            return
        # A new input request always outranks a queued automatic-work handoff.
        active = self._import_review_request
        if active is not None and not active.decided.is_set():
            return
        if request is not None and request is not active:
            return
        if self.import_preview is not None:
            self.import_preview._cancel_original()
            if self.import_preview.isVisible():
                self._import_avoid = (
                    tuple(
                        button.rect().translated(button.mapToGlobal(button.rect().topLeft()))
                        for button in (
                            self.import_preview.next_button,
                            self.import_preview.import_button,
                            self.import_preview.skip_button,
                        )
                        if button.isVisible()
                    )
                    or self._import_avoid
                )
            self.import_preview.hide()
        self.progress.present(self._import_avoid)

    def _import_decision_submitted(self, request, decision):
        if request is not self._import_review_request or self.import_worker is None or self.progress is None:
            return
        # Retained primary/secondary slots preserve the preceding decision
        # coordinates while the neutral page is already showing.
        self._import_avoid = tuple(
            button.rect().translated(button.mapToGlobal(button.rect().topLeft()))
            for button in (
                self.import_preview.next_button,
                self.import_preview.import_button,
                self.import_preview.skip_button,
            )
        )
        self.progress.set_current(
            request.index,
            request.path,
            "Saving the confirmed original, accounts and assignments…"
            if decision == "import"
            else "Skipping this file… Provisional accounts are not saved.",
        )
        self._queue_import_surface("progress", request)

    def _cancel_import(self):
        worker = self.import_worker
        if worker is None:
            return
        worker.cancel()
        request, self._import_review_request = self._import_review_request, None
        if request is not None:
            request.finish(None)
        if self.progress is not None:
            self.progress.cancelling()
            self._queue_import_surface("progress")

    def _review_import_accounts(self, request):
        worker = self.import_worker
        if (
            worker is None
            or self.sender() is not worker
            or worker.cancel_event.is_set()
            or self._closing
            or self._close_after_import
        ):
            request.finish(None)
            return
        self._import_review_request = request
        self._queue_import_surface("review", request)

    def _batch_progress(self, count: int, filename: str) -> None:
        if self.import_worker is None or self.sender() is not self.import_worker or self.progress is None:
            return
        self._import_review_request = None
        paths = self.import_worker.paths
        self.progress.set_current(
            count + 1 if count < len(paths) else count,
            paths[count] if count < len(paths) else paths[-1],
            "Reading and checking the document…" if count < len(paths) else "Finishing the batch report…",
        )
        self._queue_import_surface("progress")

    def _batch_outcomes(self, outcomes):
        if self.import_worker is not None and self.sender() is self.import_worker and self.progress is not None:
            self.progress.update_outcomes(outcomes)

    def _import_finished(self) -> None:
        self._finish_current_import()
        if self.import_worker is None:
            self._resume_loan_resolution_import()

    def _finish_current_import(self) -> None:
        worker = self.import_worker
        if worker is None:
            return
        if not worker.wait(1000):
            QTimer.singleShot(10, self, self._import_finished)
            return
        result, error = worker.result, worker.error
        clear_exception_tracebacks(error)
        self._import_generation += 1
        self._import_presentation_timer.stop()
        self._import_presentation = None
        self._import_review_request = None
        self._import_avoid = ()
        if self.import_preview is not None:
            self.import_preview.finish_queue()
            self.import_preview.deleteLater()
            self.import_preview = None
        if self.progress is not None:
            self.progress.finish()
            self.progress.deleteLater()
            self.progress = None
        self.import_worker = None
        worker.deleteLater()
        self.recover_source_action.setEnabled(self._selected_source() is not None)
        for action in (
            self.new_profile_action,
            self.open_profile_action,
            self.backup_profile_action,
            self.restore_profile_action,
        ):
            action.setEnabled(True)
        self._update_controls()
        if self._close_after_import:
            self._queue_close()
            return
        if isinstance(worker, BatchImportWorker):
            if result is None:
                self.refresh()
                self.status.setText("Batch import could not start.")
                QMessageBox.warning(
                    self, "Batch import failed", import_failure_guidance(str(error or "Unknown import error"))
                )
                return
            imported = [item for item in result.files if item.status == "imported"]
            self._record_original_outcomes((item.path, item.organization) for item in result.files)
            self.refresh(select_source=imported[-1].source_sha256 if imported else None)
            failures = sum(item.status == "failed" for item in result.files)
            automatic = []
            loans = sum(
                item.loan_automation is not None and item.loan_automation.status == "posted" for item in imported
            )
            values = sum(
                item.statement_value_automation is not None and item.statement_value_automation.status == "recorded"
                for item in imported
            )
            if loans:
                automatic.append(f"{loans} loan payment(s) posted automatically")
            if values:
                automatic.append(f"{values} statement value(s) recorded automatically")
            self.status.setText(
                f"Batch finished: {len(imported)} imported, {failures} failed. "
                + ("; ".join(automatic) + ". " if automatic else "")
                + "Other activity or statement values may need review."
            )
            report = BatchImportReport(result, self, workspace=self.workspace)
            try:
                report.exec()
                review_loans, loan_sources = report.review_loan_setups, report.loan_sources
                review_evidence = report.review_evidence_choices
            finally:
                report.deleteLater()
            if review_loans:
                self._pending_loan_setup_sources = loan_sources
                QTimer.singleShot(0, self, self._review_batch_loan_setups)
            elif review_evidence:
                QTimer.singleShot(0, self, self._review_evidence_choices)
            return
        if result is not None:
            self._record_original_outcomes(((worker.source_path, result.organization),))
            self.refresh(select_source=result.source_sha256)
            saved = (
                (import_automation_summary(result) or "Source imported; evidence is pending review.")
                if result.status == "imported"
                else "This exact source was already saved."
            )
            self.status.setText(saved + " " + organization_summary(result.organization))
            self.status.setToolTip(result.organization.reason if result.organization is not None else "")
            self._refresh_import_evidence_summary(result.source_sha256)
        elif isinstance(error, ImportSkipped):
            self.status.setText("File skipped; no new source saved. Choose another document to continue.")
            self._update_controls()
        elif isinstance(error, ImportCancelled):
            self.status.setText("Import cancelled; no new source saved.")
            self.import_button.setEnabled(self._catalog_available and self._managed_originals_root is not None)
            self.import_folder_button.setEnabled(self.import_button.isEnabled())
        else:
            self.status.setText(
                "Import outcome unconfirmed; intake kept. Reload and retry to reconcile saved state."
                if str(error) == "import_outcome_unconfirmed"
                else "Import failed; no new source saved."
            )
            self.import_button.setEnabled(self._catalog_available and self._managed_originals_root is not None)
            self.import_folder_button.setEnabled(self.import_button.isEnabled())
            QMessageBox.warning(self, "Import failed", import_failure_guidance(str(error or "Unknown import error")))

    def _preview(self, *_args) -> None:
        source_id = self._selected_source()
        if source_id is not None:

            def show(saved):
                if self._selected_source() == source_id:
                    exec_disposable(EvidencePreview(saved, self))

            self._run_profile_job(
                "preview",
                StoreCommand("load_import", (source_id,), {}),
                show,
                "Evidence preview unavailable",
                "Loading selected source evidence…",
                write=False,
            )

    def _review_cash_activity(self) -> None:
        source_id = self._selected_source()
        if source_id is not None:
            self.review_tabs.setCurrentIndex(1)
            self.navigation.setCurrentRow(self.REVIEW)
            self._ensure_review_view()

    def _review_card_purchases(self) -> None:
        source_id = self._selected_source()
        if source_id is not None:
            self.review_tabs.setCurrentIndex(1)
            self.navigation.setCurrentRow(self.REVIEW)
            self._ensure_review_view()

    def _review_transfers(self) -> None:
        if self.import_worker is not None:
            return
        self._open_transfers()

    def _review_manual_transfers(self) -> None:
        if self._write_in_progress():
            return
        exec_disposable(TransferReview(self.workspace, self))
        self.assumed_posting_action.blockSignals(True)
        self.assumed_posting_action.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
        self.assumed_posting_action.blockSignals(False)
        self._refresh_changed_profile()

    def _review_settlements(self) -> None:
        if self.import_worker is not None:
            return
        from parsetrail.gui.settlement_review import SettlementReview

        exec_disposable(SettlementReview(self.workspace, parent=self))
        self.assumed_posting_action.blockSignals(True)
        self.assumed_posting_action.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
        self.assumed_posting_action.blockSignals(False)
        self._refresh_changed_profile()

    def _review_loan_payments(self) -> None:
        if self.import_worker is not None:
            return
        from parsetrail.gui.loan_payment_review import LoanPaymentReview

        exec_disposable(LoanPaymentReview(self.workspace, parent=self))
        self.assumed_posting_action.blockSignals(True)
        self.assumed_posting_action.setChecked(self.workspace.preferences().allow_assumed_posting_dates)
        self.assumed_posting_action.blockSignals(False)
        self._refresh_changed_profile()

    def _review_register_activity(self) -> None:
        if self.import_worker is not None:
            return
        source_id = self._selected_source()
        summary = self._document_summaries.get(source_id)
        if summary is None or summary.parser_id != REGISTER_PARSER:
            return
        self.navigation.setCurrentRow(self.REVIEW)
        self._ensure_review_view()

    def _open_reviewed_reports(self) -> None:
        self.navigation.setCurrentRow(self.REPORTS)
        self._ensure_report_view(self.REPORTS)

    def _open_statement_coverage(self) -> None:
        exec_disposable(StatementCoverageDialog(self.workspace.profile_path, self))

    def _review_account(self) -> None:
        source_id = self._selected_source()
        if source_id is not None:
            AccountBindingReview(self.workspace.profile_path, source_id, self, workspace=self.workspace).exec()
            self._refresh_changed_profile()

    def _review_source_account(self) -> None:
        source_id = self._selected_source()
        if source_id is not None:
            SourceAccountReview(
                self.workspace,
                source_id,
                self,
                workspace_config={
                    "profile_path": self.workspace.profile_path,
                    "catalog_cache_path": self.workspace.catalog_cache.root,
                    "trusted_keys": self.workspace.catalog_cache.trusted_keys,
                    "preferences_paths": self.workspace.preferences_paths,
                },
            ).exec()
            self._refresh_changed_profile()

    def _review_source_overlap(self) -> None:
        dialog = SourceOverlapReview(self.workspace.profile_path, self)
        exec_disposable(dialog)
        if dialog.saved_changes:
            self.refresh()

    def _review_evidence_choices(self, _checked=False, *, account_id=None, source_sha256=None) -> None:
        from parsetrail.gui.evidence_choices import EvidenceChoices

        protected_ids, protected_sources = set(), set()
        if self._global_review is not None:
            protected_ids.update(self._global_review.staged)
            if self._global_review.has_unsaved_draft():
                protected_ids.update(item.row_id for item in self._global_review.selected_items())
        if self._review_has_draft() and self._review_source_id:
            protected_sources.add(self._review_source_id)
        dialog = EvidenceChoices(
            self.workspace.profile_path,
            self,
            account_id=account_id,
            source_sha256=source_sha256,
            preferences_paths=self.workspace.preferences_paths,
            ui_protected_fact_ids=tuple(sorted(protected_ids)),
            ui_protected_sources=tuple(sorted(protected_sources)),
        )
        exec_disposable(dialog)
        if dialog.saved_changes:
            self._refresh_changed_profile()

    def _refresh_import_evidence_summary(self, source_sha256):
        if self._evidence_summary_jobs is not None:
            self._evidence_summary_jobs.close()
            self._evidence_summary_jobs.deleteLater()
        self._evidence_summary_jobs = ProfileJobs(
            self,
            self.workspace.profile_path,
            preferences_paths=self.workspace.preferences_paths,
        )
        self._evidence_summary_jobs.completed.connect(self._import_evidence_summary_loaded)
        self._evidence_summary_jobs.failed.connect(self._import_evidence_summary_failed)
        self.evidence_import_notice.setText("Saved import. Checking represented activity and evidence choices…")
        self.evidence_import_notice.show()
        self._evidence_summary_jobs.submit(
            source_sha256, StoreCommand("evidence_authority_snapshot", kwargs={"source_sha256": source_sha256})
        )

    def _import_evidence_summary_loaded(self, source, snapshot):
        self.evidence_import_notice.setText("Saved import · " + evidence_import_summary(snapshot, (source,)))
        self._evidence_summary_jobs.close()

    def _import_evidence_summary_failed(self, _key, _error):
        self.evidence_import_notice.setText(
            "Import saved. Evidence choices could not be checked here. Open Review evidence choices to reconcile current activity before posting."
        )
        self._evidence_summary_jobs.close()

    def _review_account_evidence_choices(self) -> None:
        self._review_evidence_choices(account_id=self.account_workspace.account_id)

    def _review_document_evidence_choices(self) -> None:
        self._review_evidence_choices(source_sha256=self._selected_source())

    def _set_abbreviated_matching(self, enabled: bool) -> None:
        error = ""
        try:
            if not update_preference(self.workspace, "allow_abbreviated_account_matching", enabled, self):
                return
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
        self._sync_preference_controls(error)

    def _set_full_startup_audit(self, enabled: bool) -> None:
        error = ""
        try:
            if update_preference(self.workspace, "full_startup_audit", enabled, self):
                self.status.setText(
                    "Full profile audit enabled for the next profile open."
                    if enabled
                    else "Saved for next profile open: full audit off; trust saved transaction data "
                    "and defer comparison with originals. File and normal financial checks still run."
                )
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Setting was not saved", error)
        self._sync_preference_controls(error)

    def _preview_mode_selected(self, action):
        self._set_import_preview_mode(action.data())

    def _preparation_workers_selected(self, action):
        error = ""
        try:
            if not update_preference(self.workspace, "preparation_workers", action.data(), self):
                return
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", error)
        self._sync_preference_controls(error)

    def _set_show_original_for_new_accounts(self, enabled):
        error = ""
        try:
            if not update_preference(self.workspace, "show_original_for_new_accounts", enabled, self):
                return
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", error)
        self._sync_preference_controls(error)

    def _set_import_preview_mode(self, mode):
        error = ""
        try:
            if not update_preference(self.workspace, "import_preview_mode", mode, self):
                return
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
        self._sync_preference_controls(error)

    def _preferences_reload_required(self):
        error = ValueError("Settings saved. Reload current settings and review retained choices again.")
        for view, key in ((self._global_review, "snapshot"), (self._transfers_view, "prepare")):
            if view is not None:
                view.jobs.cancel_reads()
                view._failed(key, error)
        view = self._review_widget
        if view is not None:
            self._review_dirty = True
            view.jobs.cancel_reads()
            preserve = getattr(view, "_remember_row_form", None)
            if preserve is not None:
                preserve()
            # The existing read-failure protocol disables confirmation while
            # preserving staged choices; no financial command was attempted.
            view.jobs.failed.emit(("snapshot",), error)
        self.status.setText(str(error))

    def _sync_preference_controls(self, error=""):
        try:
            preferences = self.workspace.preferences()
        except (OSError, ValueError):
            self.status.setText("Preferences unavailable. Imports require valid settings; reopen after checking them.")
            return
        if hasattr(self, "import_settings_jobs"):
            self._refresh_import_settings()
        if hasattr(self, "originals_folder_action"):
            self.originals_folder_action.setEnabled(self.import_worker is None)
        self.full_startup_audit_action.blockSignals(True)
        self.full_startup_audit_action.setChecked(preferences.full_startup_audit)
        self.full_startup_audit_action.blockSignals(False)
        self.abbreviated_matching_action.blockSignals(True)
        self.abbreviated_matching_action.setChecked(preferences.allow_abbreviated_account_matching)
        self.abbreviated_matching_action.blockSignals(False)
        self.show_original_action.blockSignals(True)
        self.show_original_action.setChecked(preferences.show_original_for_new_accounts)
        self.show_original_action.blockSignals(False)
        for count, action in self.preparation_workers_actions.items():
            action.setChecked(count == preferences.preparation_workers)
        self.auto_post_loan_action.blockSignals(True)
        self.auto_post_loan_action.setChecked(preferences.auto_post_loan_payments)
        self.auto_post_loan_action.blockSignals(False)
        self.auto_record_statement_values_action.blockSignals(True)
        self.auto_record_statement_values_action.setChecked(preferences.auto_record_statement_values)
        self.auto_record_statement_values_action.blockSignals(False)
        if self._review_widget is not None:
            if preferences != self._document_preferences:
                self._review_dirty = True
            if self.navigation.currentRow() == self.REVIEW and self.review_tabs.currentIndex() == 1:
                if hasattr(self._review_widget, "sync_preferences"):
                    self._review_widget.sync_preferences(preferences)
                self._refresh_document_review()
        self._document_preferences = preferences
        if self._global_review is not None:
            self._global_review.sync_preferences(preferences)
        if (
            self._transfers_view is not None
            and self._transfers_view.plan is not None
            and self._transfers_view.plan.preferences != preferences
        ):
            self._transfers_view.refresh()
        self.assumed_posting_action.blockSignals(True)
        self.assumed_posting_action.setChecked(preferences.allow_assumed_posting_dates)
        self.assumed_posting_action.blockSignals(False)
        for key, action in self.preview_mode_actions.items():
            action.setChecked(key == preferences.import_preview_mode)
        if self.import_preview is not None:
            self.import_preview.sync_preferences(
                preferences.allow_abbreviated_account_matching, preferences.import_preview_mode, error
            )
            self.import_preview.sync_original_preference(preferences.show_original_for_new_accounts, error)

    def _set_assumed_posting_dates(self, enabled: bool) -> None:
        try:
            if not update_preference(self.workspace, "allow_assumed_posting_dates", enabled, self):
                return
        except (OSError, ValueError) as exc:
            self.assumed_posting_action.blockSignals(True)
            self.assumed_posting_action.setChecked(not enabled)
            self.assumed_posting_action.blockSignals(False)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
        self._sync_preference_controls()

    def _set_auto_post_loan_payments(self, enabled: bool) -> None:
        error = ""
        try:
            if not update_preference(self.workspace, "auto_post_loan_payments", enabled, self):
                return
            self.status.setText(
                "Automatic loan posting enabled for future supported imports. Principal reduces debt; interest is expense; "
                "paying-account counterparts stay in Transfers."
                if enabled
                else "Automatic loan posting disabled. Future payments will need review."
            )
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
        self._sync_preference_controls(error)

    def _set_auto_record_statement_values(self, enabled: bool) -> None:
        error = ""
        try:
            if not update_preference(self.workspace, "auto_record_statement_values", enabled, self):
                return
            self.status.setText(
                "Automatic statement value recording enabled for future supported imports. "
                "Summary totals remain evidence; no transactions or budget changes."
                if enabled
                else "Automatic statement value recording disabled. Future statement values will need review."
            )
        except (OSError, ValueError) as exc:
            error = str(exc)
            QMessageBox.warning(self, "Preference was not saved", str(exc))
        self._sync_preference_controls(error)

    def _add_account(self) -> None:
        try:
            dialog = FinancialAccountDialog(self)
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Account choices unavailable",
                f"Institution choices could not be read. Reload the profile and try again.\n\nDetails: {exc}",
            )
            return
        while dialog.exec() == QDialog.Accepted:
            try:
                run_profile_request(
                    self,
                    self.workspace.profile_path,
                    StoreCommand(
                        "add_financial_account",
                        (dialog.account(),),
                        {"catalog": self.workspace.catalog_cache.load_current()},
                    ),
                    write=True,
                    title="Saving financial account",
                )
            except (ProfileFormatError, sqlite3.Error, OSError) as exc:
                QMessageBox.warning(self, "Account was not saved", str(exc))
                continue
            self.status.setText(
                "Financial account and tracking scope saved. Bind sources or review its opening and values."
            )
            self.refresh()
            break

    def _consolidate_accounts(self) -> None:
        if (
            self._closing
            or self._consolidation_dialog is not None
            or self._write_in_progress()
            or self.profile_jobs.pending
            or self.inventory_pending
            or self.accounts_list.count() < 2
        ):
            return
        if not self._discard_review():
            return
        current = self.accounts_list.currentItem()
        selected_id = current.data(Qt.UserRole) if current is not None else None
        dialog = AccountConsolidation(self.workspace.profile_path, selected_id, parent=self)
        dialog.consolidated.connect(self._accounts_consolidated)
        dialog.jobs.busy_changed.connect(self._embedded_busy)
        self._consolidation_dialog = dialog
        try:
            exec_disposable(dialog)
        finally:
            self._consolidation_dialog = None
            self._update_controls()

    def _accounts_consolidated(self, kept_id: str) -> None:
        # refresh owns revision invalidation for documents, reports and positions.
        # Set the account selection after it captures the previous selection.
        self.refresh(select_source=self._selected_source())
        self._inventory_account_selection = kept_id
        self.navigation.setCurrentRow(self.ACCOUNTS)
        self.status.setText("Account records consolidated. The kept account contains their saved history.")

    def _review_account_continuity(self) -> None:
        if (
            self._closing
            or self._consolidation_dialog is not None
            or self._write_in_progress()
            or self.profile_jobs.pending
            or self.inventory_pending
        ):
            return
        if not self._discard_review():
            return
        from parsetrail.gui.account_continuity import AccountContinuity

        current = self.accounts_list.currentItem()
        selected_id = current.data(Qt.UserRole) if current is not None else None
        dialog = AccountContinuity(
            self.workspace.profile_path,
            selected_id,
            self,
            preferences_paths=self.workspace.preferences_paths,
            workspace_config={
                "profile_path": self.workspace.profile_path,
                "catalog_cache_path": self.workspace.catalog_cache.root,
                "trusted_keys": self.workspace.catalog_cache.trusted_keys,
                "preferences_paths": self.workspace.preferences_paths,
            },
        )
        dialog.continued.connect(self._accounts_continued)
        dialog.jobs.busy_changed.connect(self._embedded_busy)
        self._consolidation_dialog = dialog
        try:
            exec_disposable(dialog)
        finally:
            self._consolidation_dialog = None
            self._update_controls()

    def _accounts_continued(self, kept_id: str) -> None:
        self._accounts_consolidated(kept_id)
        self.status.setText(
            "Same-account identities saved. Use the continuing account; prior statement identities remain available."
        )

    def _edit_account(self, *_args) -> None:
        if self._account_edit_in_progress or self._closing:
            return
        self._account_edit_in_progress = True
        try:
            self._edit_account_current()
        finally:
            self._account_edit_in_progress = False
            if isValid(self):
                self._refresh_changed_profile()

    def _edit_account_current(self) -> None:
        current = self.accounts_list.currentItem()
        selected_id = current.data(Qt.UserRole) if current else None
        commands = (
            StoreCommand("active_financial_accounts"),
            StoreCommand("institutions"),
        )
        if selected_id is not None:
            commands += (
                StoreCommand("financial_account_scope_locked", (selected_id,)),
                StoreCommand("account_identity_lock", (selected_id,)),
            )
        try:
            prepared = run_profile_request(
                self,
                self.workspace.profile_path,
                CompoundCommand("read_set", commands),
                title="Loading account details",
                progress_delay=150,
            )
            accounts, registered = prepared[:2]
            identities = cash_account_labels(accounts)
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            if not isValid(self):
                return
            if str(exc) == "profile_request_cancelled":
                self.status.setText("Account editing canceled. Saved account details have not changed.")
                return
            QMessageBox.warning(self, "Account details are unavailable", str(exc))
            return
        if not accounts:
            QMessageBox.information(self, "No financial accounts", "Add a financial account before editing one.")
            return
        labels = [f"{identities[account.id]} · ID {account.id}" for account in accounts]
        account = next((account for account in accounts if account.id == selected_id), None)
        if account is None:
            selected, accepted = QInputDialog.getItem(self, "Edit financial account", "Account", labels, 0, False)
            if not accepted:
                return
            account = accounts[labels.index(selected)]
        if account.id == selected_id:
            scope_locked, identity_lock = prepared[2:]
        else:
            try:
                scope_locked, identity_lock = run_profile_request(
                    self,
                    self.workspace.profile_path,
                    CompoundCommand(
                        "read_set",
                        (
                            StoreCommand("financial_account_scope_locked", (account.id,)),
                            StoreCommand("account_identity_lock", (account.id,)),
                        ),
                    ),
                    title="Loading account details",
                    progress_delay=150,
                )
            except (ProfileFormatError, sqlite3.Error, OSError) as exc:
                if not isValid(self):
                    return
                if str(exc) == "profile_request_cancelled":
                    self.status.setText("Account editing canceled. Saved account details have not changed.")
                    return
                QMessageBox.warning(self, "Account details are unavailable", str(exc))
                return
        try:
            dialog = FinancialAccountDialog(
                self,
                existing=account,
                scope_locked=scope_locked,
                identity_lock=identity_lock,
                institutions=account_institutions(self, registered=registered),
            )
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Account choices unavailable",
                f"Institution choices could not be read. Reload the profile and try again.\n\nDetails: {exc}",
            )
            return
        try:
            while dialog.exec() == QDialog.Accepted:
                try:
                    run_profile_request(
                        self,
                        self.workspace.profile_path,
                        StoreCommand(
                            "update_financial_account",
                            (dialog.account(),),
                            {"catalog": self.workspace.catalog_cache.load_current()},
                        ),
                        write=True,
                        title="Saving financial account",
                        progress_delay=150,
                    )
                except (ProfileFormatError, sqlite3.Error, OSError) as exc:
                    QMessageBox.warning(self, "Account was not saved", str(exc))
                    continue
                self.refresh()
                self.status.setText(
                    "Financial account details saved. Existing source bindings and postings keep this ID."
                )
                break
        finally:
            dialog.deleteLater()

    def _manage_transaction_tags(self):
        if self._write_in_progress() or self._closing:
            return
        from parsetrail.gui.transaction_tags import TagManager

        try:
            snapshot = run_profile_request(
                self,
                self.workspace.profile_path,
                StoreCommand("tag_snapshot"),
                preferences_paths=self.workspace.preferences_paths,
                title="Loading tags and kinds",
            )
        except Exception as error:
            message = str(error)
            clear_exception_tracebacks(error)
            QMessageBox.warning(self, "Tags are unavailable", message)
            return
        dialog = TagManager(
            self.workspace.profile_path, snapshot, self, preferences_paths=self.workspace.preferences_paths
        )
        exec_disposable(dialog)
        if dialog.changed:
            self._tags_changed()

    def _edit_categories(self) -> None:
        exec_disposable(CategoryDialog(self.workspace.profile_path, self))
        self._categories_changed()

    def _review_openings(self) -> None:
        OpeningReview(self.workspace, self).exec()
        self._refresh_changed_profile()

    def _review_account_anchors(self) -> None:
        if self.import_worker is not None:
            return
        from parsetrail.gui.account_anchors import AccountAnchors

        AccountAnchors(self.workspace.profile_path, parent=self).exec()
        self._refresh_changed_profile()

    def _close_account(self) -> None:
        if self.import_worker is not None or self._write_in_progress():
            return
        self.navigation.setCurrentRow(self.ACCOUNTS)
        item = self.accounts_list.currentItem()
        if (
            item is None
            or len(self.account_workspace.selected_ids) > 1
            or item.data(Qt.UserRole + 1) == "tangible_asset"
        ):
            QMessageBox.information(
                self,
                "Select a financial account",
                "Select a financial account in Accounts to review its closure. Tangible assets use ownership events.",
            )
            return
        from parsetrail.gui.account_closure import AccountClosure

        dialog = AccountClosure(
            self.workspace.profile_path,
            item.data(Qt.UserRole),
            self,
            preferences_paths=self.workspace.preferences_paths,
        )
        exec_disposable(dialog)
        if dialog.saved:
            self._refresh_changed_profile()

    def _review_source_values(self) -> None:
        if self.import_worker is not None:
            return
        from parsetrail.gui.account_anchors import AccountAnchors

        AccountAnchors(self.workspace.profile_path, parent=self, initial_tab="source_values").exec()
        self._refresh_changed_profile()

    def _queue_close(self):
        if not self._close_in_progress and not self._close_event_in_progress:
            self._close_retry_timer.start(0)

    def _retry_close(self):
        if self._close_in_progress or self._close_event_in_progress:
            return
        if not (self._close_after_job or self._close_after_import or self._closing):
            return
        self._close_after_job = self._close_after_import = False
        self.close()

    def close(self) -> bool:
        if self._close_in_progress or self._close_event_in_progress:
            return False
        self._close_in_progress = True
        try:
            return self._close_workspace()
        finally:
            self._close_in_progress = False

    def _close_workspace(self) -> bool:
        if self._write_in_progress():
            self._close_after_job = True
            if self.import_worker is not None:
                self._close_after_import = True
                self._cancel_import()
            self.status.setText("Finishing the current operation before closing…")
            return False
        if not self._prepare_review_presentation_close(closing=True):
            return False
        if self._consolidation_dialog is not None:
            self._consolidation_dialog.reject()
        if not self._discard_review() or not self._reset_embedded_views():
            self._close_after_job = False
            return False
        if not self.profile_jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed operation before closing…")
            return False
        self.account_workspace.shutdown()
        self.import_settings_jobs.close()
        if self._evidence_summary_jobs is not None:
            self._evidence_summary_jobs.close()
        close_original_navigation(self)
        self._profile_job_handlers.clear()
        if not self.isVisible() and self.import_worker is None:
            # Qt may skip closeEvent for an unseen window. Do not let its
            # queued initial read start after this explicit close request.
            self._closing = True
            self._inventory_requested = False
            if self._inventory_worker is not None:
                self._inventory_worker.requestInterruption()
        closed = super().close()
        if closed:
            self._close_after_job = self._close_after_import = False
            self._close_retry_timer.stop()
        return closed

    def closeEvent(self, event) -> None:
        if self._close_event_in_progress:
            event.ignore()
            return
        self._close_event_in_progress = True
        try:
            self._close_workspace_event(event)
        finally:
            self._close_event_in_progress = False

    def _close_workspace_event(self, event) -> None:
        if self.import_worker is not None:
            self._close_after_import = True
            self._cancel_import()
            self.status.setText("Cancelling import before closing…")
            event.ignore()
            return
        if self._write_in_progress():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed operation before closing…")
            event.ignore()
            return
        if not self._prepare_review_presentation_close(closing=True):
            event.ignore()
            return
        if self._consolidation_dialog is not None:
            self._consolidation_dialog.reject()
        if not self._discard_review() or not self._reset_embedded_views():
            self._close_after_job = False
            event.ignore()
            return
        if not self.profile_jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed operation before closing…")
            event.ignore()
            return
        self.account_workspace.shutdown()
        self.import_settings_jobs.close()
        if self._evidence_summary_jobs is not None:
            self._evidence_summary_jobs.close()
        close_original_navigation(self)
        self._profile_job_handlers.clear()
        self._closing = True
        self._inventory_requested = False
        if self._inventory_worker is not None:
            self._inventory_worker.requestInterruption()
            event.ignore()
            return
        super().closeEvent(event)
        if event.isAccepted():
            try:
                position, size = self.pos(), self.size()
                save_window_geometry(self.state_path, (position.x(), position.y(), size.width(), size.height()))
            except (OSError, ValueError):
                self.status.setText("Window position could not be saved. Financial data is unchanged.")
            self._close_after_job = self._close_after_import = False
            self._close_retry_timer.stop()
