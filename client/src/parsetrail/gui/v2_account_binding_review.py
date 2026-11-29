"""Explicit account decisions for a saved accountless 2.0 activity export."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
)

from parsetrail.core.source_evidence import ObservationEvidence
from parsetrail.core.v2_account_creation import suggest_account_from_facts
from parsetrail.core.v2_cash_movement import cash_account_labels
from parsetrail.core.v2_original_navigation import OriginalRowRequest
from parsetrail.core.v2_profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.v2_profile_store import (
    AccountBinding,
    BindingCorrectionTarget,
    FinancialAccount,
    ProfileFormatError,
)
from parsetrail.core.v2_workspace import V2Workspace
from parsetrail.gui.v2_binding_correction import V2BindingCorrection, ordinary_binding_lock_notice
from parsetrail.gui.v2_evidence_preview import _location, _money
from parsetrail.gui.v2_financial_account import create_financial_account
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.v2_original_document import open_original_document
from parsetrail.gui.v2_original_navigation import install_original_navigation
from parsetrail.gui.v2_profile_jobs import ProfileJobs


class _BindingsModel(QAbstractTableModel):
    HEADERS = ("Source date", "Description", "Amount", "Ledger account", "Decision", "Source location")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: tuple[ObservationEvidence, ...] = ()
        self.bindings: tuple[AccountBinding, ...] = ()
        self.account_names: dict[str, str] = {}

    def replace(
        self,
        rows: tuple[ObservationEvidence, ...],
        bindings: tuple[AccountBinding, ...],
        accounts: tuple[FinancialAccount, ...],
    ) -> None:
        self.beginResetModel()
        self.rows = rows
        self.bindings = bindings
        self.account_names = cash_account_labels(accounts)
        self.endResetModel()

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:
        return len(self.rows)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:
        return len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or role not in {Qt.DisplayRole, Qt.ToolTipRole}:
            return None
        row = self.rows[index.row()]
        binding = self.bindings[index.row()]
        values = (
            row.date.iso,
            row.description.text or "Description not printed",
            _money(row.amount.minor),
            self.account_names.get(binding.ledger_account_id, "Unassigned")
            if binding.ledger_account_id
            else "Unassigned",
            {"file": "Whole-file assertion", "row": "Row assignment", None: "Pending"}[binding.basis],
            _location(row.fragments[0].location),
        )
        return values[index.column()]


class V2AccountBindingReview(QDialog):
    """Review account ownership without changing source facts or posting entries."""

    def __init__(
        self,
        profile: Path,
        source_sha256: str,
        parent=None,
        *,
        workspace: V2Workspace | None = None,
        preferences_path=None,
    ):
        super().__init__(parent)
        install_form_styles(self)
        self.profile = profile
        self.workspace = workspace
        self.source_sha256 = source_sha256
        self.jobs = ProfileJobs(self, self.profile, preferences_path=preferences_path)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self._pending_account_id = None
        self._saved_notice = ""
        self._focus_assignment_after_load = False
        self._snapshot = None
        self._read_error: str | None = None
        self._file_mode = self._row_mode = False
        self.setWindowTitle("2.0 account assignment review")
        self.resize(1080, 620)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "The rows below do not identify an account. Assign the whole file only when every row in the "
            "source lacks an account identity and belongs to one ledger account. For a mixed file, select "
            "rows with Ctrl or Shift and assign them below. "
            "No ledger entries are posted."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.lock_notice = QLabel()
        self.lock_notice.setWordWrap(True)
        layout.addWidget(self.lock_notice)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("1. Your account *"))
        self.account_combo = QComboBox()
        self.account_combo.currentIndexChanged.connect(self._update_controls)
        self.account_combo.setMinimumWidth(260)
        controls.addWidget(self.account_combo)
        self.new_account_button = QPushButton("New account…")
        self.new_account_button.clicked.connect(self._new_account)
        controls.addWidget(self.new_account_button)
        self.file_button = QPushButton("Assert entire file")
        self.file_button.clicked.connect(self._assert_file)
        controls.addWidget(self.file_button)
        self.clear_file_button = QPushButton("Clear file assertion")
        self.clear_file_button.clicked.connect(self._clear_file)
        controls.addWidget(self.clear_file_button)
        layout.addLayout(controls)
        self.choice_status = QLabel()
        self.choice_status.setWordWrap(True)
        layout.addWidget(self.choice_status)

        self.model = _BindingsModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        install_original_navigation(
            self.table, self, self._original_request, profile=profile, preferences_path=preferences_path
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setResizeContentsPrecision(200)
        header.setStretchLastSection(False)
        for column in (0, 2, 3, 4, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.selectionModel().selectionChanged.connect(self._update_controls)
        layout.addWidget(self.table)

        row_controls = QHBoxLayout()
        self.assign_rows_button = QPushButton("Assign selected rows")
        self.assign_rows_button.clicked.connect(self._assign_selected)
        row_controls.addWidget(self.assign_rows_button)
        self.clear_rows_button = QPushButton("Clear selected rows")
        self.clear_rows_button.clicked.connect(self._clear_selected)
        row_controls.addWidget(self.clear_rows_button)
        row_controls.addStretch()
        layout.addLayout(row_controls)
        correction_controls = QHBoxLayout()
        self.correct_file_button = QPushButton("Review whole-file correction…")
        self.correct_file_button.clicked.connect(self._correct_file)
        correction_controls.addWidget(self.correct_file_button)
        self.correct_rows_button = QPushButton("Review selected-row correction…")
        self.correct_rows_button.clicked.connect(self._correct_rows)
        correction_controls.addWidget(self.correct_rows_button)
        layout.addLayout(correction_controls)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.reload_button = buttons.addButton("Reload saved assignments", QDialogButtonBox.ActionRole)
        self.reload_button.clicked.connect(self._reload)
        self.open_original_button = buttons.addButton("Open original…", QDialogButtonBox.ActionRole)
        self.open_original_button.clicked.connect(self._open_original)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.original_status = QLabel()
        self.original_status.setWordWrap(True)
        layout.addWidget(self.original_status)
        self._reload()

    def _open_original(self) -> None:
        operation = open_original_document(self.profile, self.source_sha256, self)
        self.original_status.setText(operation.status)
        operation.status_changed.connect(self.original_status.setText)

    def _reload(self) -> None:
        try:
            self._reload_current()
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            self._snapshot = None
            self._read_error = str(exc)
            self._file_mode = self._row_mode = False
            self._file_eligible = False
            self.posted_row_ids, self.overlap_row_ids = frozenset(), frozenset()
            self.file_ordinary_blockers = ()
            self.account_combo.clear()
            self.model.replace((), (), ())
            self._update_controls()
            self.status.setText("Source assignments are unavailable. Reload saved assignments to retry.")
            self.lock_notice.setText(str(exc))

    def _reload_current(self) -> None:
        selected_rows = self._selected_row_ids()
        current = self.table.currentIndex()
        current_row_id = self.model.rows[current.row()].row_id if current.isValid() else None
        self.jobs.submit(
            ("snapshot", selected_rows, current_row_id),
            CompoundCommand("accountless_binding_workspace", (self.source_sha256,)),
        )

    def _loaded(self, key, result):
        if key == "write":
            self._saved_notice = "Account assignment saved."
            self._reload()
            return
        selected_rows, current_row_id = key[1:]
        snapshot, self._source_fact_context, institutions = result
        self._snapshot, self._read_error = snapshot, None
        accounts, rows, bindings = snapshot.accounts, snapshot.rows, snapshot.bindings
        self._file_eligible = snapshot.file_eligible
        self.posted_row_ids = snapshot.posted_row_ids
        self.overlap_row_ids = snapshot.overlap_row_ids
        self.file_ordinary_blockers = snapshot.file_ordinary_blockers
        self._file_mode = any(binding.basis == "file" for binding in bindings)
        self._row_mode = any(binding.basis == "row" for binding in bindings)
        selected_account = self._pending_account_id or self.account_combo.currentData()
        names = cash_account_labels(accounts, institutions)
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        self.account_combo.addItem("Choose an account…", None)
        for account in accounts:
            self.account_combo.addItem(names[account.id], account.id)
        if selected_account is not None:
            selected_index = self.account_combo.findData(selected_account)
            if selected_index >= 0:
                self.account_combo.setCurrentIndex(selected_index)
        self.account_combo.blockSignals(False)
        selection = self.table.selectionModel()
        selection.blockSignals(True)
        self.model.replace(rows, bindings, accounts)
        indices = {row.row_id: index for index, row in enumerate(rows)}
        restored = None
        for row_id in selected_rows:
            if row_id in indices:
                index = self.model.index(indices[row_id], 0)
                selection.select(
                    index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
                )
                if restored is None or row_id == current_row_id:
                    restored = index
        if restored is not None:
            selection.setCurrentIndex(restored, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.table.scrollTo(restored)
        selection.blockSignals(False)
        file_count = sum(binding.basis == "file" for binding in bindings)
        row_count = sum(binding.basis == "row" for binding in bindings)
        if file_count:
            account_id = bindings[0].ledger_account_id
            account_name = names[account_id]
            self.status.setText(f"Whole-file assertion: {account_name} · {file_count} rows")
        elif row_count:
            association_note = (
                "Row assignments already associate this document with the selected accounts; "
                "no whole-document assertion is required."
                if row_count == len(bindings)
                else "Saved row assignments already associate those rows with their selected accounts. "
                "Assign the remaining rows; no whole-document assertion is required."
            )
            self.status.setText(f"Row assignments: {row_count} of {len(bindings)} rows. {association_note}")
        else:
            self.status.setText(f"No account assignments · {len(bindings)} rows pending")
        if not accounts:
            self.status.setText(self.status.text() + " · Create a financial account before assigning")
        if self._saved_notice:
            self.status.setText(self._saved_notice + " " + self.status.text())
        self._update_controls()
        self._pending_account_id = None
        if self._focus_assignment_after_load:
            action = self.assign_rows_button if selected_rows else self.file_button
            (action if action.isEnabled() else self.table).setFocus()
            self._focus_assignment_after_load = False

    def _original_request(self, index):
        row = self.model.rows[index.row()]
        return OriginalRowRequest(row.row_id, self.source_sha256, row.description.text or "Source transaction")

    def _selected_row_ids(self) -> tuple[str, ...]:
        return tuple(self.model.rows[index.row()].row_id for index in self.table.selectionModel().selectedRows())

    def _busy(self, busy):
        if busy:
            self.status.setText(
                "Saving confirmed assignment…" if self.jobs.writing else "Checking current assignments…"
            )
        self._update_controls()

    def _update_controls(self, *_args) -> None:
        if self.jobs.pending or self._read_error or self._snapshot is None:
            for button in (
                self.file_button,
                self.new_account_button,
                self.clear_file_button,
                self.assign_rows_button,
                self.clear_rows_button,
                self.correct_file_button,
                self.correct_rows_button,
            ):
                button.setEnabled(False)
            self.account_combo.setEnabled(False)
            self.table.setEnabled(False)
            return
        self.account_combo.setEnabled(True)
        self.table.setEnabled(True)
        selected = self._selected_row_ids()
        selected_bindings = (self.model.bindings[index.row()] for index in self.table.selectionModel().selectedRows())
        file_mode, row_mode = self._file_mode, self._row_mode
        selected_blockers = ()
        read_error = self._read_error
        if selected and not file_mode and self._snapshot is not None:
            selected_blockers = self._snapshot.ordinary_blockers_for_rows(selected)
        file_locked = bool(self.file_ordinary_blockers) or read_error is not None
        selected_locked = bool(selected_blockers) or read_error is not None
        account_available = self.account_combo.currentData() is not None
        self.file_button.setEnabled(
            account_available and self._file_eligible and bool(self.model.rows) and not row_mode and not file_locked
        )
        self.new_account_button.setEnabled(bool(self.model.rows))
        self.clear_file_button.setEnabled(file_mode and not file_locked)
        self.assign_rows_button.setEnabled(
            account_available and bool(selected) and not file_mode and not selected_locked
        )
        self.clear_rows_button.setEnabled(
            not file_mode and not selected_locked and any(binding.basis == "row" for binding in selected_bindings)
        )
        self.correct_file_button.setEnabled(file_mode and self._snapshot is not None and read_error is None)
        self.correct_rows_button.setEnabled(
            bool(selected) and not file_mode and self._snapshot is not None and read_error is None
        )
        self.lock_notice.setText(
            f"Assignment review is unavailable. Reopen this review to retry: {read_error}"
            if read_error
            else ordinary_binding_lock_notice(selected_blockers or self.file_ordinary_blockers)
        )
        if file_locked or selected_locked:
            self.lock_notice.setText(
                self.lock_notice.text()
                + " Review an account correction to inspect withdrawal/opening prerequisites and retained history."
            )
        chosen = self.account_combo.currentData()
        relevant = (
            tuple(self.model.bindings[index.row()] for index in self.table.selectionModel().selectedRows())
            if selected and not file_mode
            else self.model.bindings
        )
        saved = (
            bool(relevant) and chosen is not None and all(binding.ledger_account_id == chosen for binding in relevant)
        )
        actionable = self.file_button.isEnabled() or self.assign_rows_button.isEnabled()
        if read_error or not self.model.rows or (file_locked and selected_locked):
            state, message = (
                "blocked",
                "Assignment needs attention. Inspect the prerequisite above before changing accounts.",
            )
        elif saved:
            state, message = "saved", "Saved · The relevant rows use this account. Account assignment adds no spending."
        elif chosen is None:
            state, message = (
                "required",
                "Required · Choose or create your account, then assign the file or selected rows.",
            )
        elif actionable:
            state, message = (
                "ready",
                "Chosen · Not saved. Confirm the entire file or selected rows below; no activity is posted.",
            )
        else:
            state, message = "blocked", "Choose rows to assign, or inspect the account correction prerequisites above."
        set_field_state(self.account_combo, state)
        set_status(self.choice_status, state, message)
        for button in (self.file_button, self.assign_rows_button):
            set_field_state(button, "ready" if state == "ready" and button.isEnabled() else "neutral")

    def _write(self, action) -> None:
        self.jobs.submit("write", action, write=True)

    def _failed(self, key, error):
        self._snapshot = None
        self._read_error = str(error)
        self.status.setText(
            (
                self._saved_notice + " Updated assignments unavailable; reload. "
                if self._saved_notice
                else "Assignments unavailable. Choices retained; reload and review current facts. "
            )
            + str(error)
        )
        self.lock_notice.setText("Displayed assignments are stale; reload current facts.")
        self._update_controls()

    def done(self, result):
        if self.jobs.close():
            super().done(result)
            self.deleteLater()

    def _assert_file(self) -> None:
        account_id = self.account_combo.currentData()
        self._write(StoreCommand("assert_file_account", (self.source_sha256, account_id), {}))

    def _new_account(self) -> None:
        if not self.new_account_button.isEnabled():
            return
        try:
            catalog = self.workspace.catalog_cache.load_current() if self.workspace is not None else None
            draft = suggest_account_from_facts(*self._source_fact_context, catalog=catalog)
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Account suggestions are unavailable", str(exc))
            return
        account = create_financial_account(self.profile, draft=draft, parent=self)
        if account is None:
            return
        self._pending_account_id = account.id
        self._focus_assignment_after_load = True
        self._reload()

    def _clear_file(self) -> None:
        self._write(StoreCommand("clear_file_account_assertion", (self.source_sha256,), {}))

    def _assign_selected(self) -> None:
        row_ids = self._selected_row_ids()
        account_id = self.account_combo.currentData()
        self._write(StoreCommand("assign_rows_account", (self.source_sha256, row_ids, account_id), {}))

    def _clear_selected(self) -> None:
        row_ids = self._selected_row_ids()
        self._write(StoreCommand("clear_row_account_assignments", (self.source_sha256, row_ids), {}))

    def _correct_file(self) -> None:
        if not self.correct_file_button.isEnabled():
            return
        V2BindingCorrection(self.profile, BindingCorrectionTarget(self.source_sha256, "file"), self).exec()
        self._reload()

    def _correct_rows(self) -> None:
        row_ids = self._selected_row_ids()
        if not row_ids or not self.correct_rows_button.isEnabled():
            return
        V2BindingCorrection(
            self.profile, BindingCorrectionTarget(self.source_sha256, "rows", row_ids=row_ids), self
        ).exec()
        self._reload()


def review_accountless_export(
    profile: Path, source_sha256: str, *, parent=None, workspace: V2Workspace | None = None, preferences_path=None
) -> V2AccountBindingReview:
    return V2AccountBindingReview(
        profile, source_sha256, parent, workspace=workspace, preferences_path=preferences_path
    )
