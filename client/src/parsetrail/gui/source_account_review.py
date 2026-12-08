"""Explicit ledger-account decisions for identities printed by a source."""

from __future__ import annotations

import sqlite3
from collections import Counter

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.account_creation import suggest_account_from_facts
from parsetrail.core.account_matching import match_verified_account_facts, source_account_assignment_options
from parsetrail.core.cash_movement import cash_account_labels
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_store import (
    BindingCorrectionTarget,
    ProfileFormatError,
    SourceAccountBinding,
)
from parsetrail.core.workspace import Workspace
from parsetrail.gui.binding_correction import BindingCorrection, ordinary_binding_lock_notice
from parsetrail.gui.financial_account import create_financial_account
from parsetrail.gui.form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.original_document import open_original_document
from parsetrail.gui.preferences_request import update_preference
from parsetrail.gui.profile_jobs import ProfileJobs


class SourceAccountReview(QDialog):
    """Bind each printed source identity through an explicit user assertion."""

    def __init__(self, workspace: Workspace, source_sha256: str, parent=None, *, workspace_config=None):
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.workspace_config = dict(workspace_config) if workspace_config is not None else None
        self.profile = workspace.profile_path
        self.source_sha256 = source_sha256
        self.jobs = ProfileJobs(self, self.profile, preferences_paths=workspace.preferences_paths)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self._read_error = None
        self._pending_account_id = None
        self._saved_notice = ""
        self._has_snapshot = False
        self._assignment_options = {}
        self._assignment_names = {}
        self._canonical_accounts = {}
        self.bindings: tuple[SourceAccountBinding, ...] = ()
        self.setWindowTitle("source account review")
        self.resize(780, 520)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Confirm which account each part of this document belongs to. "
            "A suggested match is not yet a saved assignment. Choose Use this account to confirm it. "
            "Assigning an account does not add transactions to your books."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.status = QLabel()
        layout.addWidget(self.status)
        self.identities = QListWidget()
        self.identities.currentRowChanged.connect(self._identity_changed)
        layout.addWidget(self.identities)
        self.lock_notice = QLabel()
        self.lock_notice.setWordWrap(True)
        layout.addWidget(self.lock_notice)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("1. Your account *"))
        self.account_combo = QComboBox()
        self.account_combo.currentIndexChanged.connect(self._update_controls)
        controls.addWidget(self.account_combo, 1)
        self.new_account_button = QPushButton("New account…")
        self.new_account_button.clicked.connect(self._new_account)
        controls.addWidget(self.new_account_button)
        self.assign_button = QPushButton("Use this account")
        self.assign_button.clicked.connect(self._assign)
        self.clear_button = QPushButton("Clear assignment")
        self.clear_button.clicked.connect(self._clear)
        layout.addLayout(controls)
        self.choice_status = QLabel()
        layout.addWidget(self.choice_status)
        confirmation = QHBoxLayout()
        confirmation.addWidget(self.assign_button)
        confirmation.addWidget(self.clear_button)
        confirmation.addStretch()
        layout.addLayout(confirmation)
        self.correction_button = QPushButton("Review account correction…")
        self.correction_button.clicked.connect(self._correct)
        layout.addWidget(self.correction_button)
        self.abbreviated_matching_button = QPushButton("Suggest accounts using abbreviated account numbers")
        self.abbreviated_matching_button.setCheckable(True)
        self.abbreviated_matching_button.clicked.connect(self._toggle_abbreviated_matching)
        layout.addWidget(self.abbreviated_matching_button)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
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
            self.bindings, self.matches = (), ()
            self.locked_keys, self.overlap_locked_keys = set(), set()
            self.ordinary_blockers = {}
            self.identities.clear()
            self.account_combo.clear()
            self.assign_button.setEnabled(False)
            self.new_account_button.setEnabled(False)
            self.clear_button.setEnabled(False)
            self.correction_button.setEnabled(False)
            self.abbreviated_matching_button.setVisible(False)
            self.status.setText("Source assignments are unavailable. Reopen this review to retry.")
            self.lock_notice.setText(str(exc))

    def _reload_current(self) -> None:
        prior = self._selected_key()
        self.jobs.submit(
            ("snapshot", prior),
            CompoundCommand(
                "source_binding_workspace", (self.source_sha256, self.workspace.catalog_cache.load_current())
            ),
        )

    def _loaded(self, key, result):
        if key == "write":
            self._saved_notice = "Account assignment saved."
            self._reload()
            return
        prior = key[1]
        (
            context,
            self.bindings,
            accounts,
            self._canonical_accounts,
            matching_snapshot,
            posted_rows,
            overlap_rows,
            blockers,
            institutions,
        ) = result
        self._read_error = None
        self._source_fact_context = context
        self._has_snapshot = True
        self.ordinary_blockers = dict(blockers)
        facts, sections, rows, dispositions = context
        catalog = self.workspace.catalog_cache.load_current()
        preferences = self.workspace.preferences()
        self.abbreviated_matching_button.blockSignals(True)
        self.abbreviated_matching_button.setChecked(preferences.allow_abbreviated_account_matching)
        self.abbreviated_matching_button.blockSignals(False)
        self.abbreviated_matching_button.setText(
            "Stop automatically matching abbreviated account numbers"
            if preferences.allow_abbreviated_account_matching
            else "Allow abbreviated account numbers to automatically match to ledger"
        )
        candidates, approved_aliases = matching_snapshot
        self._assignment_names = cash_account_labels(accounts, institutions)
        self._assignment_options = {
            (binding.source_identity, binding.source_identity_form): source_account_assignment_options(
                facts,
                sections,
                rows,
                dispositions,
                binding.source_identity,
                binding.source_identity_form,
                catalog=catalog,
                accounts=accounts,
                continuity_aliases=approved_aliases,
            )
            for binding in self.bindings
        }
        self.matches = tuple(
            match_verified_account_facts(
                facts,
                sections,
                rows,
                dispositions,
                binding.source_identity,
                binding.source_identity_form,
                catalog=catalog,
                candidates=candidates,
                preferences=preferences,
                continuity_aliases=approved_aliases,
            )
            for binding in self.bindings
        )
        counts = Counter((row.source_account, row.source_account_form) for row in rows)
        self.overlap_locked_keys = {
            (row.source_account, row.source_account_form) for row in rows if row.row_id in overlap_rows
        }
        self.locked_keys = (
            {(row.source_account, row.source_account_form) for row in rows if row.row_id in posted_rows}
            | self.overlap_locked_keys
            | {key for key, blockers in self.ordinary_blockers.items() if blockers}
        )
        names = self._assignment_names
        self.identities.clear()
        for binding, match in zip(self.bindings, self.matches, strict=True):
            count = counts[(binding.source_identity, binding.source_identity_form)]
            if binding.ledger_account_id is not None:
                assigned = f"Assigned: {names.get(self._canonical_accounts.get(binding.ledger_account_id, binding.ledger_account_id), 'Unknown account')}"
            elif match.status == "automatic":
                assigned = (
                    f"Suggested account: {names.get(match.ledger_account_id, 'Unknown account')} · confirm to assign"
                )
            elif match.status == "ambiguous":
                assigned = "Multiple eligible accounts; choose one"
            elif match.offer_enable_abbreviated_matching:
                assigned = f"Possible match: {names.get(match.suggestions[0], 'Unknown account')}"
            else:
                assigned = "Unassigned"
            locked = (binding.source_identity, binding.source_identity_form) in self.locked_keys
            item = QListWidgetItem(
                f"{binding.source_identity} ({binding.source_identity_form}) · {count} row(s) · {assigned}"
                + (
                    " · Locked by source-row review"
                    if (binding.source_identity, binding.source_identity_form) in self.overlap_locked_keys
                    else " · Locked by posted entries"
                    if "account_binding_has_journal_history"
                    in self.ordinary_blockers.get((binding.source_identity, binding.source_identity_form), ())
                    else " · Ordinary reassignment locked"
                    if locked
                    else ""
                )
            )
            item.setToolTip(item.text())
            self.identities.addItem(item)
            if (binding.source_identity, binding.source_identity_form) == prior:
                self.identities.setCurrentItem(item)
        if self.identities.currentRow() < 0 and self.identities.count():
            self.identities.setCurrentRow(0)
        pending = sum(binding.ledger_account_id is None for binding in self.bindings)
        self.status.setText(
            (self._saved_notice + " " if self._saved_notice else "")
            + f"{pending} of {len(self.bindings)} source identities unassigned"
        )
        focus_assignment = self._pending_account_id is not None
        if focus_assignment:
            self.account_combo.setCurrentIndex(max(0, self.account_combo.findData(self._pending_account_id)))
            self._pending_account_id = None
        self._update_controls()
        if focus_assignment:
            (self.assign_button if self.assign_button.isEnabled() else self.correction_button).setFocus()

    def _identity_changed(self, *_args) -> None:
        index = self.identities.currentRow()
        self.account_combo.clear()
        self.account_combo.addItem("Choose a ledger account…", None)
        for option in self._assignment_options.get(self._selected_key(), ()):
            self.account_combo.addItem(self._assignment_names[option.account_id], option.account_id)
        account_id = None
        if 0 <= index < len(self.bindings):
            binding, match = self.bindings[index], self.matches[index]
            account_id = binding.ledger_account_id
            if account_id is None and match.status == "automatic":
                account_id = match.ledger_account_id
            elif account_id is None and match.offer_enable_abbreviated_matching and len(match.suggestions) == 1:
                account_id = match.suggestions[0]
        account_id = self._canonical_accounts.get(account_id, account_id)
        self.account_combo.setCurrentIndex(max(0, self.account_combo.findData(account_id)))
        self._update_controls()

    def _selected_key(self) -> tuple[str, str] | None:
        index = self.identities.currentRow()
        if 0 <= index < len(self.bindings):
            binding = self.bindings[index]
            return binding.source_identity, binding.source_identity_form
        return None

    def _busy(self, busy):
        if busy:
            self.status.setText(
                "Saving confirmed assignment…" if self.jobs.writing else "Checking current assignments…"
            )
        self._update_controls()

    def _update_controls(self, *_args) -> None:
        if self.jobs.pending or self._read_error or not self._has_snapshot:
            for button in (self.assign_button, self.new_account_button, self.clear_button, self.correction_button):
                button.setEnabled(False)
            self.account_combo.setEnabled(False)
            self.identities.setEnabled(False)
            self.abbreviated_matching_button.setEnabled(False)
            return
        self.account_combo.setEnabled(True)
        self.identities.setEnabled(True)
        self.abbreviated_matching_button.setEnabled(True)
        index = self.identities.currentRow()
        selected = 0 <= index < len(self.bindings)
        locked = selected and self._selected_key() in self.locked_keys
        eligible_ids = {option.account_id for option in self._assignment_options.get(self._selected_key(), ())}
        self.assign_button.setEnabled(selected and not locked and self.account_combo.currentData() in eligible_ids)
        self.new_account_button.setEnabled(selected)
        self.clear_button.setEnabled(selected and not locked and self.bindings[index].ledger_account_id is not None)
        self.correction_button.setEnabled(selected)
        self.lock_notice.setText(ordinary_binding_lock_notice(self.ordinary_blockers.get(self._selected_key(), ())))
        if locked:
            self.lock_notice.setText(
                self.lock_notice.text()
                + " Review account correction shows whether withdrawal and opening prerequisites permit an explicit correction."
            )
        self.abbreviated_matching_button.setVisible(
            selected
            and self.bindings[index].source_identity_form == "last_four"
            and (self.matches[index].offer_enable_abbreviated_matching or self.matches[index].status == "automatic")
        )
        chosen = self.account_combo.currentData()
        saved = self.bindings[index].ledger_account_id if selected else None
        if not selected or locked:
            set_field_state(self.account_combo, "blocked")
            set_field_state(self.assign_button, "neutral")
            set_status(
                self.choice_status,
                "blocked",
                "Account assignment is locked; use Review account correction to inspect prerequisites."
                if locked
                else "Select a document account above before assigning it.",
            )
        elif chosen is None:
            set_field_state(self.account_combo, "required")
            set_field_state(self.assign_button, "neutral")
            set_status(
                self.choice_status,
                "required",
                "Required: choose an account or create one. Then confirm the assignment.",
            )
        elif chosen == saved:
            set_field_state(self.account_combo, "saved")
            set_field_state(self.assign_button, "neutral")
            set_status(
                self.choice_status,
                "saved",
                "Saved assignment. Activity review is a separate step; assigning an account posts no spending.",
            )
        else:
            set_field_state(self.account_combo, "ready")
            set_field_state(self.assign_button, "ready")
            set_status(
                self.choice_status,
                "ready",
                "Chosen · Not saved. Use this account to confirm the document assignment. No activity is posted.",
            )

    def _toggle_abbreviated_matching(self, enabled: bool) -> None:
        try:
            if not update_preference(self.workspace, "allow_abbreviated_account_matching", enabled, self):
                self._failed(
                    "preferences", ValueError("Settings saved; reload current settings before assigning accounts.")
                )
                return
            self._reload()
            if self.parent() is not None and hasattr(self.parent(), "abbreviated_matching_action"):
                action = self.parent().abbreviated_matching_action
                action.blockSignals(True)
                action.setChecked(enabled)
                action.blockSignals(False)
        except (OSError, ValueError) as exc:
            self.abbreviated_matching_button.blockSignals(True)
            self.abbreviated_matching_button.setChecked(not enabled)
            self.abbreviated_matching_button.blockSignals(False)
            QMessageBox.warning(self, "Preference was not saved", str(exc))

    def _write(self, action) -> None:
        self.jobs.submit("write", action, write=True)

    def _failed(self, key, error):
        self._read_error = str(error)
        self.status.setText(
            (
                self._saved_notice + " Updated assignments unavailable; reload. "
                if self._saved_notice
                else "Assignments unavailable. Choices retained; reload and review again. "
            )
            + str(error)
        )
        self.lock_notice.setText("Displayed assignments are stale; reload current facts.")
        for button in (self.assign_button, self.new_account_button, self.clear_button, self.correction_button):
            button.setEnabled(False)

    def done(self, result):
        if self.jobs.close():
            super().done(result)
            self.deleteLater()

    def _assign(self) -> None:
        key = self._selected_key()
        account_id = self.account_combo.currentData()
        if key is not None and account_id is not None:
            option = next(
                (item for item in self._assignment_options.get(key, ()) if item.account_id == account_id), None
            )
            if option is None or key in self.locked_keys:
                return
            self._write(
                CompoundCommand(
                    "source_account_assignment_save",
                    (
                        self.source_sha256,
                        *key,
                        account_id,
                        self.workspace.catalog_cache.load_current(),
                        option.continuity_authority,
                    ),
                    {"workspace": self.workspace_config} if self.workspace_config is not None else {},
                )
            )

    def _new_account(self) -> None:
        key = self._selected_key()
        if key is None or not self.new_account_button.isEnabled():
            return
        try:
            draft = suggest_account_from_facts(
                *self._source_fact_context,
                catalog=self.workspace.catalog_cache.load_current(),
                source_identity=key[0],
                source_form=key[1],
            )
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Account suggestions are unavailable", str(exc))
            return
        account = create_financial_account(self.profile, draft=draft, parent=self)
        if account is None:
            return
        self._pending_account_id = account.id
        self._reload()

    def _clear(self) -> None:
        key = self._selected_key()
        if key is not None:
            self._write(StoreCommand("clear_source_account_binding", (self.source_sha256, *key), {}))

    def _correct(self) -> None:
        key = self._selected_key()
        if key is None:
            return
        target = BindingCorrectionTarget(
            self.source_sha256, "source", source_identity=key[0], source_identity_form=key[1]
        )
        BindingCorrection(self.profile, target, self).exec()
        self._reload()
