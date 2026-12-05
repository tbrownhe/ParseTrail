"""Shared asynchronous lifecycle and explicit staging for ordinary source review."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLayout,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.gui.document_browser import profile_revision
from parsetrail.gui.form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.ordinary_change_presentation import OrdinaryBatchPanel, change_refusal_guidance
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs, window_write_pending
from parsetrail.gui.review_activity import ReviewActivity
from parsetrail.gui.review_columns import ReviewColumnsController, column_index
from parsetrail.gui.review_navigation import reviewed_elsewhere
from parsetrail.gui.review_notes import user_review_note
from parsetrail.gui.transaction_tags import TagReviewBar

INITIAL_REVIEW_REASON = "Initial Review"


class OrdinaryReviewMixin:
    """The GUI captures scope; services own eligibility, money and transactions."""

    @staticmethod
    def _presentation_rows(snapshot):
        # Raw lender evidence can be consumed through a loan source-use record
        # without an ordinary journal allocation. The snapshot's verified owner
        # is authoritative for displaying and navigating that reviewed event.
        owned = {owner.row_id for owner in snapshot.owners}
        return tuple(
            replace(row, status="Already posted to the ledger")
            if row.row_id in owned and row.entry_key is None
            else row
            for row in snapshot.rows
        )

    def _setup_jobs(self, profile, *, embedded=False, preferences_paths=None):
        install_form_styles(self)
        self.decision_group.setProperty("formRole", "decision")
        self.decision_group.setStyleSheet('QGroupBox[formRole="decision"] { padding-top: 2px; }')
        self.decision_group.layout().setSizeConstraint(QLayout.SetMinimumSize)
        self.decision_group.layout().setContentsMargins(10, 0, 10, 0)
        self.decision_group.layout().setSpacing(1)
        self.form.setVerticalSpacing(1)
        self.status.setStyleSheet('QLabel[formRole="status"] { padding: 2px 6px; }')
        self.embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self._snapshot = None
        self._change_snapshot = None
        self._change_items = {}
        self._change_capabilities = {}
        self._change_restore = None
        self._change_restore_identities = {}
        self._change_restore_scope_only = False
        self._change_pending_ids = frozenset()
        self.pending_transfers = {}
        self.zero_reviews = {}
        self.transfer_eligible_row_ids = frozenset()
        self._restore_draft = None
        self._completion_message = ""
        self._selected_after_read = None
        self._row_drafts = {}
        self._in_multi = False
        self._multi_form = (None, None, "")
        self._multi_form_ids = ()
        self._restore_multi = None
        self._form_row_id = None
        self._form_entry_key = None
        self._form_baseline = (None, None, None)
        self._reset_form_after_write = False
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.timeout.connect(self._apply_queued_selection)
        self.saved_review_note = QPlainTextEdit()
        self.saved_review_note.setReadOnly(True)
        self.saved_review_note.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.saved_review_note.setTabChangesFocus(True)
        self.saved_review_note.document().setDocumentMargin(2)
        self.saved_review_note.setAccessibleName("Saved review note")
        self.saved_review_note.setAccessibleDescription(
            "The active entry's saved note. Select or copy it for context; it is not a new correction reason."
        )
        note_row, _role = self.form.getWidgetPosition(self.reason)
        self.form.insertRow(note_row, "Saved review note", self.saved_review_note)
        self.form.setRowVisible(self.saved_review_note, False)
        set_field_state(self.saved_review_note, "readonly")
        self.setTabOrder(getattr(self, "accounting_date", self.manage_categories_button), self.saved_review_note)
        self.setTabOrder(self.saved_review_note, self.reason)
        install_original_navigation(
            self.table,
            self,
            self._original_request,
            profile=profile,
            preferences_paths=preferences_paths,
            descriptions_for_index=self._original_descriptions,
            extra_actions=self._asset_context_actions,
        )
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._job_completed)
        self.jobs.failed.connect(self._job_failed)
        self.jobs.busy_changed.connect(self._job_busy)
        self.operation_status = QLabel("Loading saved review…")
        self.operation_status.setWordWrap(True)
        self.operation_status.setAccessibleName("Review operation status")
        self.layout().insertWidget(1, self.operation_status)
        self.activity = ReviewActivity(self)
        self.layout().insertWidget(1, self.activity)
        self.cancel_read_button = QPushButton("Cancel loading")
        self.cancel_read_button.clicked.connect(self._cancel_loading)
        self.layout().insertWidget(2, self.cancel_read_button, alignment=Qt.AlignLeft)
        self.batch = OrdinaryBatchPanel(self)
        self._legacy_reason = self.reason
        self.form.setRowVisible(self._legacy_reason, False)
        self.reason = self.batch.reason
        self.form.insertRow(0, "Action", self.batch.action)
        for signal in (
            self.purpose.currentIndexChanged,
            self.category.currentIndexChanged,
            self.manage_categories_button.clicked,
            self.action_button.clicked,
            self.withdraw_button.clicked,
        ):
            signal.disconnect()
        self.purpose.currentIndexChanged.connect(self.batch.purpose_changed)
        self.category.currentIndexChanged.connect(self.batch.update_summary)
        if hasattr(self, "accounting_date"):
            self.accounting_date.textChanged.disconnect()
            self.accounting_date.textChanged.connect(self.batch.update_summary)
        self.manage_categories_button.setText("Manage categories…")
        self.manage_categories_button.clicked.connect(self._change_manage_categories)
        self.action_button.clicked.connect(self._change_open_owner)
        self.transfer_source_date_button = QPushButton("Use statement date for transfer")
        self.transfer_source_date_button.clicked.connect(self._use_transfer_source_date)
        self.form.addRow(self.transfer_source_date_button)
        self.transfer_source_date_button.hide()
        self.setTabOrder(self.table, self.batch.action)
        self.setTabOrder(self.batch.action, self.purpose)
        self.setTabOrder(self.manage_categories_button, self.batch.reason)
        self.setTabOrder(self.batch.reason, self.batch.stage_button)
        self.setTabOrder(self.batch.stage_button, self.batch.preview_button)
        self.repeat_review_button = QPushButton("Review possible repeated transactions…")
        self.repeat_review_button.setToolTip(
            "Compare occurrences in different documents before deciding whether they are the same transaction."
        )
        self.repeat_review_button.clicked.connect(self._review_possible_repeats)
        self.actions_layout.addWidget(self.repeat_review_button)
        self.repeat_review_button.hide()
        self.match_transfer_button = QPushButton("Review match…")
        self.match_transfer_button.clicked.connect(self._review_pending_match)
        self.actions_layout.addWidget(self.match_transfer_button)
        self.match_transfer_button.hide()
        self.batch.reason.textChanged.connect(self._update_review_actions)
        self.table.selectionModel().selectionChanged.connect(self._selection_membership_changed)
        self.navigation.exact_row_requested.connect(self._exact_row_requested)
        self.layout().insertWidget(self.layout().count() - 1, self.batch)
        self.evidence_details_button = QPushButton("Source and interpretation details")
        self.evidence_details_button.setCheckable(True)
        self.evidence_details_button.toggled.connect(self.source_context.setVisible)
        self.evidence_details_button.toggled.connect(self.history_details.setVisible)
        self.source_context.hide()
        self.history_details.hide()
        self.layout().insertWidget(self.layout().indexOf(self.source_context), self.evidence_details_button)
        # Routine source inspection has one consistent footer action. Rare
        # reload/rule/diagnostic controls remain keyboard-accessible in a menu.
        self.secondary_button = QPushButton("More review options…")
        self.secondary_menu = QMenu(self.secondary_button)
        self.secondary_button.setMenu(self.secondary_menu)
        for button, label in (
            (self.review_limits_button, "Review rules and source limits"),
            (self.evidence_details_button, "Source and review details"),
        ):
            self.layout().removeWidget(button)
            button.hide()
            action = self.secondary_menu.addAction(label)
            action.setCheckable(True)
            action.toggled.connect(button.setChecked)
        self.layout().removeWidget(self.preview_source_button)
        self.preview_source_button.setText("View statement evidence…")
        for button_box in self.findChildren(QDialogButtonBox):
            close = button_box.button(QDialogButtonBox.Close)
            if close is not None and embedded:
                close.hide()
            for button in button_box.buttons():
                if button.text() == "Reload saved review":
                    self.secondary_menu.addAction("Reload saved review", self._reload_review)
                    button_box.removeButton(button)
                    button.deleteLater()
            button_box.addButton(self.preview_source_button, QDialogButtonBox.ActionRole)
            button_box.addButton(self.secondary_button, QDialogButtonBox.ActionRole)
        self.tag_bar = TagReviewBar(
            self, profile, preferences_paths=preferences_paths, source_sha256=self.source_sha256
        )
        # Tag metadata shares the existing navigation row instead of taking a
        # transaction row from compact correction and saved-note workflows.
        self.navigation.layout().setStretch(0, 2)
        self.navigation.layout().insertWidget(1, self.tag_bar, 2)
        self.navigation.proxy.tag_accepts = self.tag_bar.accepts
        self.tag_bar.filter_changed.connect(self.navigation._filter)
        self.table.selectionModel().selectionChanged.connect(self._tag_selection)
        self.navigation.selection_restored.connect(self._tag_selection)
        self.navigation.scope_changed.connect(self._tag_selection)
        self.tag_bar.snapshot_loaded.connect(self._tag_selection)
        self.tag_bar.snapshot_loaded.connect(self._tag_snapshot_loaded)
        self.columns = ReviewColumnsController(
            self, self.table, self.model, profile, family="statement", preferences_paths=preferences_paths
        )
        self._deferred_review_close = False
        self._review_close_active = False
        self._review_close_result = QDialog.Rejected
        self._review_close_timer = QTimer(self)
        self._review_close_timer.setSingleShot(True)
        self._review_close_timer.timeout.connect(self._retry_review_close)
        self.columns.presentation.jobs.busy_changed.connect(self._review_close_progress)
        self.jobs.busy_changed.connect(self._review_close_progress)
        self.tag_bar.jobs.busy_changed.connect(self._review_close_progress)
        self.navigation.layout().addWidget(self.columns.button)
        self.tag_bar.selection_requested.connect(self._tag_selection)
        self.model.modelReset.connect(self.tag_bar.reload)
        if embedded:
            self.layout().setContentsMargins(0, 0, 0, 0)
            self.layout().setSpacing(1)
            self.review_intro.hide()
            self.overlap_note.hide()
            self.layout().removeWidget(self.cancel_read_button)
            self.navigation.layout().addWidget(self.cancel_read_button)

    def _tag_snapshot_loaded(self):
        self.model.set_tag_snapshot(self.tag_bar.snapshot, state=self.tag_bar.metadata_state)
        if self.navigation.proxy.words or self.model.COLUMN_IDS[self.navigation.proxy.sortColumn()] == "tags":
            self.navigation._filter()
        self.table.viewport().update()

    def _tag_selection(self, *_args):
        rows = self.navigation.selected()
        labels = {}
        positions = {row.row_id: position for position, row in enumerate(self.model.rows)}
        for row in rows:
            position = positions[row.row_id]
            labels[row.row_id] = " · ".join(
                str(self.model.data(self.model.index(position, column)) or "Unknown")
                for column in (
                    column_index(self.model, name) for name in ("date", "description", "source_amount", "account")
                )
            )
        self.tag_bar.selection(tuple(row.row_id for row in rows), labels)

    def _original_request(self, index):
        source = self.navigation.proxy.mapToSource(index)
        if not source.isValid():
            return None
        row = self.model.rows[source.row()]
        return OriginalRowRequest(row.row_id, self.source_sha256, str(row.description or "Source transaction"))

    def _original_descriptions(self, index):
        source = self.navigation.proxy.mapToSource(index)
        return (self.model.rows[source.row()].description or "",) if source.isValid() else ()

    def _asset_context_actions(self, menu, index):
        source = self.navigation.proxy.mapToSource(index)
        if not source.isValid():
            return
        row = self.model.rows[source.row()]
        if row.amount_minor is None or row.amount_minor <= 0:
            return
        owner = next((owner for owner in getattr(self._snapshot, "owners", ()) if owner.row_id == row.row_id), None)
        if owner is not None and owner.owner_kind == "asset_event":
            action = menu.addAction("View asset history event…")
            action.setEnabled(not self.jobs.pending)
            action.triggered.connect(
                lambda _checked=False, row_id=row.row_id: self._asset_receipt(
                    "sale" if row.purpose == "sale_proceeds" else "theft", row_id
                )
            )
            return
        sale = menu.addAction("Sale proceeds…")
        recovery = menu.addAction("Insurance recovery…")
        sale.setEnabled(not self.jobs.pending)
        recovery.setEnabled(not self.jobs.pending)
        sale.triggered.connect(lambda _checked=False, row_id=row.row_id: self._asset_receipt("sale", row_id))
        recovery.triggered.connect(lambda _checked=False, row_id=row.row_id: self._asset_receipt("theft", row_id))

    def _asset_receipt(self, kind, row_id):
        if self.jobs.pending:
            return
        from parsetrail.gui.asset_disposition import open_asset_event

        if open_asset_event(
            self.jobs.profile, self, preferences_paths=self.jobs.preferences_paths, kind=kind, source_row_id=row_id
        ):
            self.refresh_preserving_draft()

    def _selection_membership_changed(self, *_args):
        if self.jobs.pending and not self.jobs.writing and self._change_restore is not None:
            identifiers = tuple(row.row_id for row in self.navigation.selected())
            old_ids, _focus, *form = self._change_restore
            if identifiers != old_ids:
                # A read may finish after the user has navigated elsewhere.
                # Restore their latest scope using that scope's own proposals,
                # never the departing row's captured fields.
                self.batch.remember_form()
                current = self._current()
                self._change_restore = (identifiers, current.row_id if current else None, *form)
                self._change_restore_scope_only = True
        self._queue_selection_scope()

    def _queue_selection_scope(self, *_args):
        # currentRowChanged can run before mouse selection is committed. Changing
        # form visibility here resizes the table under Qt's active press/release
        # operation and can select the neighboring tail row. Coalesce presentation
        # until the input boundary finishes, resolving the current selection then.
        if not hasattr(self, "_selection_timer"):
            return
        for button in (self.action_button, self.withdraw_button, self.batch.stage_button):
            button.setEnabled(False)
        self._selection_timer.start(0)

    def _apply_queued_selection(self):
        if QApplication.mouseButtons() != Qt.NoButton:
            self._selection_timer.start(16)
            return
        if not self._profile_matches():
            self.basis = None
            self._update_review_actions()
            return
        self._selected()

    def _reload_review(self):
        if not self.jobs.writing:
            row = self._current()
            self.refresh(selected_row_id=row.row_id if row is not None else None)

    def _exact_row_requested(self, row_id):
        if self.jobs.pending and not self.jobs.writing:
            self._selected_after_read = row_id
            self.navigation.reveal_after_refresh(row_id)
            if self._change_restore is not None:
                _ids, _focus, *form = self._change_restore
                self._change_restore = ((row_id,), row_id, *form)
                self._change_restore_scope_only = True
            if self._restore_multi is not None:
                _ids, proposal, drafts = self._restore_multi
                # A report handoff replaces the restored selection, not the
                # unrelated common proposal or row drafts captured by refresh.
                self._restore_multi = ((row_id,), proposal, drafts)

    def _refresh_selection_scope(self):
        row = self.navigation.current()
        if len(self.navigation.selected()) > 1 or self._in_multi or self._form_row_id != (row.row_id if row else None):
            self._selected()

    def _single_selection(self):
        return len(self.navigation.selected()) == 1

    def _pending_transfer(self, row):
        state = self.pending_transfers.get(row.row_id) if row is not None else None
        return state if state is not None and state.review.action == "pending" and state.status != "consumed" else None

    def _row_review_key(self, row):
        if row is None:
            return None
        state = self._pending_transfer(row)
        zero = self._zero_review(row)
        if zero is not None:
            return f"zero-review:{zero.revision_id}"
        return f"pending-transfer:{state.revision_id}" if state is not None else row.entry_key

    def _zero_review(self, row):
        review = self.zero_reviews.get(row.row_id) if row is not None else None
        return review if review is not None and review.action == "reviewed" else None

    def _zero_review_form_cues(self, row):
        if row is None or row.amount_minor != 0:
            return False
        saved = self._zero_review(row)
        if saved is None and row.status != "Ready for purpose review":
            return False
        usable = not self.jobs.pending and self.basis is not None and self._profile_matches()
        self.match_transfer_button.hide()
        if hasattr(self, "accounting_date"):
            self.form.setRowVisible(self.accounting_date, False)
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.hide()
        self.purpose.setEnabled(usable)
        self.category.setEnabled(usable)
        self.form.setRowVisible(self.category_row, True)
        self.form.setRowVisible(self.reason, saved is not None)
        self.form.setRowVisible(self.saved_review_note, saved is not None)
        self.batch.setVisible(saved is None or bool(self.batch.staged) or self.batch.reason_is_dirty)
        self.batch.stage_button.setVisible(saved is None)
        self.action_button.setVisible(saved is not None)
        self.withdraw_button.setVisible(saved is not None)
        self.manage_categories_button.setEnabled(usable and self.purpose.currentData() is not None)
        if saved is None:
            self.decision_group.setTitle("Review zero-value transaction")
            self.batch.update_stage_action()
            set_status(
                self.status,
                "ready" if usable else "loading",
                "$0.00 source row. Review its purpose and category; no journal entry or spending is created.",
            )
            return True
        self.decision_group.setTitle("Correct zero-value review")
        self.saved_review_note.setPlainText(user_review_note(saved.reason))
        self.saved_review_note.setToolTip(saved.reason)
        self.saved_review_note.setFixedHeight(2 * self.saved_review_note.fontMetrics().lineSpacing() + 10)
        self.reason.setEnabled(usable)
        self.reason.setPlaceholderText("Enter a new reason to change or withdraw this review")
        self.form.labelForField(self.reason).setText("Reason for correction *")
        changed = (self.purpose.currentData(), self.category.currentData()) != (saved.purpose, saved.category_id)
        reason = bool(self.reason.text().strip())
        self.action_button.setText("Save zero-value review correction")
        self.action_button.setEnabled(
            usable
            and changed
            and reason
            and self.purpose.currentData() in row.allowed_purposes
            and self.category.currentData() is not None
        )
        self.withdraw_button.setText("Withdraw zero-value review")
        self.withdraw_button.setEnabled(usable and reason)
        set_status(
            self.status,
            "ready" if changed and reason else "saved",
            "$0.00 reviewed · no journal entry. Enter a new reason to change or withdraw this decision.",
        )
        return True

    def _act_zero_review(self):
        row = self._current()
        saved = self._zero_review(row)
        if saved is None:
            return False
        if not self._single_selection() or not self.action_button.isEnabled():
            return True
        reason, basis = self.reason.text().strip(), self.basis
        row_id, revision = row.row_id, saved.revision_id
        category, purpose = self.category.currentData(), self.purpose.currentData()
        if (
            QMessageBox.question(
                self,
                "Correct zero-value review",
                f"Save the changed purpose/category for this $0.00 source row?\n\n{row.description}\nReason: {reason}\n\nNo journal entry or spending is created.",
            )
            != QMessageBox.Yes
        ):
            return True
        self._submit_review_write(
            StoreCommand(
                "review_zero_amount",
                (row_id, category, purpose),
                {"reason": reason, "expected_basis_sha256": basis, "expected_revision_id": revision},
            ),
            message="$0.00 review corrected. No money posted.",
            row_id=row_id,
        )
        return True

    def _withdraw_zero_review(self):
        row = self._current()
        saved = self._zero_review(row)
        if saved is None:
            return False
        if not self._single_selection() or not self.withdraw_button.isEnabled():
            return True
        reason, basis, row_id, revision = self.reason.text().strip(), self.basis, row.row_id, saved.revision_id
        if (
            QMessageBox.question(
                self,
                "Withdraw zero-value review",
                f"Return this $0.00 source row to review?\n\n{row.description}\nReason: {reason}\n\nNo money is posted or reversed.",
            )
            != QMessageBox.Yes
        ):
            return True
        self._submit_review_write(
            StoreCommand(
                "withdraw_zero_amount_review",
                (row_id,),
                {"reason": reason, "expected_basis_sha256": basis, "expected_revision_id": revision},
            ),
            message="$0.00 review withdrawn. No money posted.",
            row_id=row_id,
        )
        return True

    def _offered_purposes(self, row):
        if row is None or reviewed_elsewhere(row):
            return ()
        if row.entry_key is not None:
            return (row.purpose,)
        purposes = tuple(row.allowed_purposes)
        if row.row_id in self.transfer_eligible_row_ids or self._pending_transfer(row):
            purposes += ("transfer",)
        return purposes

    def _review_pending_match(self):
        row = self._current()
        state = self._pending_transfer(row)
        workspace = getattr(self, "workspace", None)
        if not self._single_selection() or state is None or state.status != "match_available" or workspace is None:
            return
        if self.jobs.pending or self.basis is None or not self._profile_matches():
            return
        from parsetrail.gui.transfer_review import TransferReview

        exec_disposable(TransferReview(workspace, self, focus_row_id=row.row_id, require_pending_intents=True))
        self.refresh_preserving_draft()
        self.changed.emit()

    def _pending_transfer_form_cues(self, row):
        """Saved intent and new designation remain separate from money posting."""
        state = self._pending_transfer(row)
        transfer = self.purpose.currentData() == "transfer"
        if state is None and not transfer:
            if hasattr(self, "accounting_date"):
                self.accounting_date.setReadOnly(self.register_mode)
            self.match_transfer_button.hide()
            return False
        usable = row is not None and not self.jobs.pending and self.basis is not None and self._profile_matches()
        correcting = state is not None
        self.decision_group.setTitle("Change transfer designation" if correcting else "Selected transaction")
        self.purpose.setEnabled(usable)
        self.form.setRowVisible(self.category_row, not transfer)
        self.category.setEnabled(usable and not transfer)
        self.manage_categories_button.setEnabled(
            usable and self.purpose.currentData() in {"expense", "expense_refund", "income", "income_adjustment"}
        )
        if hasattr(self, "accounting_date"):
            self.form.setRowVisible(self.accounting_date, not correcting or not transfer)
            self.accounting_date.setReadOnly(transfer or self.register_mode)
            if transfer:
                self.form.labelForField(self.accounting_date).setText("Accounting date (from statement)")
            date_issue = self._transfer_date_issue(row) if transfer else None
            self.transfer_source_date_button.setVisible(bool(date_issue and "Use statement date" in date_issue))
            self.transfer_source_date_button.setEnabled(usable)
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.setVisible(not self.register_mode and (not correcting or not transfer))
            self.assumed_dates.setEnabled(usable and not self.register_mode)
        self.form.setRowVisible(self.reason, correcting)
        self.form.setRowVisible(self.saved_review_note, correcting)
        self.action_button.setVisible(correcting)
        self.withdraw_button.setVisible(correcting)
        self.batch.stage_button.setVisible(not correcting)
        self.batch.setVisible(not correcting or bool(self.batch.staged) or self.batch.reason_is_dirty)
        self.match_transfer_button.setVisible(correcting)
        self.match_transfer_button.setEnabled(
            usable
            and state is not None
            and state.status == "match_available"
            and getattr(self, "workspace", None) is not None
        )
        if correcting:
            self.saved_review_note.setPlainText(state.reason)
            self.saved_review_note.setFixedHeight(2 * self.saved_review_note.fontMetrics().lineSpacing() + 10)
            self.saved_review_note.setToolTip(state.reason)
            self.reason.setEnabled(usable)
            self.reason.setAccessibleName("Reason for correction, required for a changed transfer designation")
            self.reason.setPlaceholderText("Enter a new reason to change or withdraw this designation")
            self.form.labelForField(self.reason).setText("Reason for correction *")
            reason = self.reason.text().strip()
            category_ok = (
                self.purpose.currentData() in row.allowed_purposes
                and self.category.currentData() is not None
                and row.status in {"Ready for purpose review", "Enable assumed dates or enter a corrected date"}
            )
            date_ok = True
            if category_ok and hasattr(self, "accounting_date"):
                try:
                    value = self.accounting_date.text().strip()
                    date_ok = date.fromisoformat(value).isoformat() == value
                    if (
                        row.status == "Enable assumed dates or enter a corrected date"
                        and value == self._posting_candidate(row)
                    ):
                        date_ok = False
                except ValueError:
                    date_ok = False
            eligible = row.row_id in self.transfer_eligible_row_ids
            self.action_button.setText("Save transfer designation" if transfer else "Confirm category instead…")
            self.action_button.setEnabled(
                usable and bool(reason) and ((transfer and eligible) or (category_ok and date_ok))
            )
            self.withdraw_button.setText("Withdraw transfer designation")
            self.withdraw_button.setEnabled(usable and bool(reason))
            set_field_state(self.reason, "ready" if reason else "required" if not transfer else "optional")
            set_field_state(self.purpose, "saved" if transfer else "ready")
            if not transfer:
                set_field_state(self.category, "ready" if category_ok else "required")
            status = {
                "waiting": "Transfer / card repayment saved · waiting. Import the other statement when available, then mark its matching row as Transfer / card repayment.",
                "match_available": "Transfer / card repayment saved · a possible match is available.",
                "stale": "Transfer designation needs review because its source or account context changed.",
                "blocked": "Transfer designation cannot be matched until its source prerequisites are resolved.",
            }.get(state.status, "Saved transfer designation.")
            set_status(
                self.status,
                "loading" if self.jobs.pending else "ready" if reason else "saved",
                status
                + " No money posted. "
                + (
                    "Use the new reason to confirm a change." if reason or not transfer else "Review match is optional."
                ),
            )
            history = tuple(
                item for item in getattr(self._snapshot, "pending_transfer_history", ()) if item.row_id == row.row_id
            )
            self.history_details.setText(
                "Transfer designation history: " + "; ".join(f"{item.action}: {item.reason}" for item in history)
            )
        else:
            self.action_button.setEnabled(False)
            self.withdraw_button.setEnabled(False)
            set_field_state(self.purpose, "ready" if usable else "loading")
            set_status(
                self.status,
                "ready" if usable else "loading",
                self._transfer_date_issue(row)
                or "Stage this transfer/card repayment. Confirmation posts this source side against clearing; resolve its counterpart later in Transfers.",
            )
        self.batch.update_stage_action()
        return True

    def _transfer_date_issue(self, row, *, multiple=False, designation=False):
        if row is None or self.review_kind != "card" or self.register_mode:
            return None
        candidate = self._posting_candidate(row)
        draft = self._row_drafts.get(row.row_id)
        previous = self.batch.staged.get(row.row_id)
        value = (
            (
                draft[3]
                if draft is not None and draft[3]
                else str(previous.accounting_date)
                if getattr(previous, "accounting_date", None) is not None
                else candidate
            )
            if multiple
            else self.accounting_date.text().strip()
        )
        if value != candidate:
            return "Transfer posting uses the statement date. Use statement date for transfer to replace the category-date override, or return to category review to keep it."
        if (
            not designation
            and row.date_provenance == "assumed"
            and not self.review_preferences.allow_assumed_posting_dates
        ):
            return "Enable best guess posting dates before posting this transfer, or leave it for later."
        return None

    def _use_transfer_source_date(self):
        row = self._current()
        if row is not None and not self.jobs.pending and hasattr(self, "accounting_date"):
            self.accounting_date.setText(self._posting_candidate(row) or "")
            self._update_review_actions()

    def _act_pending_transfer(self):
        from parsetrail.gui.cash_activity_review import _money

        row = self._current()
        state = self._pending_transfer(row)
        if state is None:
            return False
        if not self._single_selection() or not self.action_button.isEnabled():
            return True
        reason, basis, revision = self.reason.text().strip(), self.basis, state.revision_id
        if self.purpose.currentData() == "transfer":
            if (
                QMessageBox.question(
                    self,
                    "Save transfer designation",
                    f"Save this transfer/card-repayment designation?\n\n{row.description}\nAccount: {row.financial_account or 'Not assigned'}\nSource amount: {_money(row.amount_minor)}\nPreviously designated account: {state.review.movement.account_name}\nReason: {reason}\n\nNo journal entry, income or spending is created. Matching still requires a separate confirmation.",
                )
                != QMessageBox.Yes
            ):
                return True
            row_id = row.row_id
            self._submit_review_write(
                StoreCommand(
                    "set_pending_transfer",
                    (row_id,),
                    {"expected_basis_sha256": basis, "expected_revision_id": revision, "reason": reason},
                ),
                message="Transfer designation saved. No money posted.",
                row_id=row_id,
            )
        else:
            from parsetrail.core.ordinary_batch import OrdinaryCategorySelection

            accounting_date = None
            if self.review_kind == "card":
                value = self.accounting_date.text().strip()
                if value != row.posting_candidate:
                    accounting_date = date.fromisoformat(value)
            selection = OrdinaryCategorySelection(
                row.row_id, self.category.currentData(), self.purpose.currentData(), accounting_date, revision
            )
            source, kind = self.source_sha256, self.review_kind
            preferences = self.review_preferences if kind == "card" else None
            self.jobs.submit(
                ("preview_pending_correction", row.row_id),
                StoreCommand(
                    "preview_reviewed_ordinary_batch",
                    (source,),
                    {
                        "kind": kind,
                        "selections": (selection,),
                        "reason": reason,
                        "expected_basis_sha256": basis,
                        "preferences": preferences,
                    },
                ),
            )
        return True

    def _withdraw_pending_transfer(self):
        from parsetrail.gui.cash_activity_review import _money

        row = self._current()
        state = self._pending_transfer(row)
        if state is None:
            return False
        reason = self.reason.text().strip()
        if not self._single_selection() or not reason or not self.withdraw_button.isEnabled():
            return True
        if (
            QMessageBox.question(
                self,
                "Withdraw transfer designation",
                f"Withdraw this transfer/card-repayment designation?\n\n{row.description}\nSaved account: {state.review.movement.account_name}\nSource amount: {_money(state.review.movement.amount_minor)}\nReason: {reason}\n\nThe source returns to ordinary review. No money is posted or reversed.",
            )
            != QMessageBox.Yes
        ):
            return True
        row_id, basis, revision = row.row_id, self.basis, state.revision_id
        self._submit_review_write(
            StoreCommand(
                "withdraw_pending_transfer",
                (row_id,),
                {"expected_basis_sha256": basis, "expected_revision_id": revision, "reason": reason},
            ),
            message="Transfer designation withdrawn. No money posted.",
            row_id=row_id,
        )
        return True

    def _handle_multi_selection(self):
        if hasattr(self, "batch"):
            self.batch.select_scope()
            return True
        rows = self.navigation.selected()
        if len(rows) <= 1:
            if self._in_multi:
                self._multi_form = (self.purpose.currentData(), self.category.currentData(), self.reason.text())
                self._in_multi = False
                self._form_row_id = None
                self.reason.clear()
            return False
        entering = not self._in_multi
        self._multi_form_ids = tuple(row.row_id for row in rows)
        if entering:
            self._remember_row_form()
            self._in_multi = True
            purpose, category, note = self._multi_form
        else:
            purpose, category, note = self.purpose.currentData(), self.category.currentData(), self.reason.text()
        common = set.intersection(*(set(self._offered_purposes(row)) for row in rows))
        offered = tuple(
            key for key in ("expense", "expense_refund", "income", "income_adjustment", "transfer") if key in common
        )
        if entering or tuple(self.purpose.itemData(i) for i in range(1, self.purpose.count())) != offered:
            self.purpose.blockSignals(True)
            self.purpose.clear()
            self.purpose.addItem("Choose one purpose for every selected row", None)
            from parsetrail.gui.cash_activity_review import PURPOSE_LABELS

            for key in offered:
                self.purpose.addItem(PURPOSE_LABELS[key], key)
            self.purpose.setCurrentIndex(max(0, self.purpose.findData(purpose)))
            self.purpose.blockSignals(False)
            self._purpose_changed()
            self.category.setCurrentIndex(max(0, self.category.findData(category)))
            self.reason.setText(note)
        self._update_review_actions()
        return True

    def _multi_form_cues(self):
        self.match_transfer_button.hide()
        self.form.setRowVisible(self.saved_review_note, False)
        self.batch.show()
        rows = self.navigation.selected()
        count = len(rows)
        self.decision_group.setTitle(f"Review {count} selected transactions")
        usable = not self.jobs.pending and self.basis is not None and self._profile_matches()
        self.action_button.setText("Review one transaction individually")
        self.action_button.setEnabled(False)
        self.action_button.hide()
        self.batch.stage_button.show()
        self.withdraw_button.setEnabled(False)
        self.withdraw_button.setVisible(False)
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.setEnabled(False)
        missing = []
        rows = self.navigation.selected()
        plan = self.batch.propose(rows, self.purpose.currentData(), self.category.currentData())
        blockers = list(plan.blockers)
        if self.purpose.count() == 1:
            blockers.insert(
                0, "These rows have no common review purpose. Select compatible pending rows or review individually."
            )
        self.form.setRowVisible(self.reason, False)
        transfer = self.purpose.currentData() == "transfer"
        for field, name in ((self.purpose, "type"), (self.category, "category")):
            if field is self.category and transfer:
                self.form.setRowVisible(self.category_row, False)
                continue
            self.form.setRowVisible(self.category_row if field is self.category else field, True)
            field.setEnabled(usable)
            valid = bool(field.text().strip()) if field is self.reason else field.currentData() is not None
            if not valid:
                missing.append(name)
            set_field_state(
                field, "ready" if usable and valid else "required" if usable and not blockers else "neutral"
            )
        if not self.batch.reason.text().strip():
            missing.append("shared reason")
        self.manage_categories_button.setEnabled(usable and self.purpose.currentData() is not None)
        if hasattr(self, "accounting_date"):
            self.form.setRowVisible(self.accounting_date, not transfer)
            self.form.labelForField(self.accounting_date).setText("3. Dates (per row)")
            self.accounting_date.setEnabled(False)
            self.accounting_date.setPlaceholderText("Each row keeps its own date")
            self.accounting_date.blockSignals(True)
            self.accounting_date.clear()
            self.accounting_date.blockSignals(False)
            set_field_state(
                self.accounting_date, "readonly", "Each row keeps its own date; stage date overrides individually."
            )
        changed = self.batch.selection_changed(rows)
        all_staged = all(row.row_id in self.batch.staged for row in rows)
        self.batch.stage_button.setText(f"Update {count} staged" if all_staged else f"Stage {count} selected")
        self.batch.stage_button.setEnabled(usable and not missing and not blockers and changed)
        set_field_state(self.batch.stage_button, "ready" if self.batch.stage_button.isEnabled() else "neutral")
        set_status(
            self.status,
            "blocked"
            if usable and blockers
            else "required"
            if usable and missing
            else "ready"
            if usable
            else "loading",
            (
                f"Cannot stage {count} selected; nothing changed. "
                + " · ".join(tuple(dict.fromkeys(blockers))[:2])
                + (f" · {len(blockers)} prerequisites in total; review individually." if len(blockers) > 2 else "")
                + " Prior staged choices are kept."
            )
            if usable and blockers
            else ("Choose " + ", ".join(missing) + ". " if missing else "")
            + f"Stage {count} selected, then review the set before posting."
            + (
                " Each row keeps its own date; date overrides must be staged individually."
                if hasattr(self, "accounting_date")
                else ""
            )
            if usable
            else "Loading saved review; selected choices are kept. Wait before staging.",
        )

    def _manage_multi_categories(self):
        if len(self.navigation.selected()) <= 1:
            return False
        if not self.manage_categories_button.isEnabled():
            return True
        from parsetrail.gui.cash_activity_review import PURPOSE_KINDS
        from parsetrail.gui.categories import CategoryDialog

        ids = tuple(row.row_id for row in self.navigation.selected())
        purpose, category, note = self.purpose.currentData(), self.category.currentData(), self.reason.text()
        old_ids = {item.id for item in self.categories}
        dialog = CategoryDialog(self.jobs.profile, self)
        dialog.add_kind.setCurrentIndex(dialog.add_kind.findData(PURPOSE_KINDS[purpose]))
        dialog.begin_add()
        dialog.exec()
        selected = dialog.categories.currentItem()
        created = selected.data(Qt.UserRole) if selected is not None else None
        self._restore_multi = (
            ids,
            (purpose, created if created is not None and created not in old_ids else category, note),
            dict(self._row_drafts),
        )
        self.refresh()
        return True

    @staticmethod
    def _repeat_blocked(row):
        return row.status in {
            "Cross-source occurrence needs review",
            "Repeated supporting evidence; post the retained row",
        }

    def _review_possible_repeats(self):
        if self.jobs.pending or self.basis is None or not self._profile_matches():
            return
        blocked = next((row for row in self.navigation.selected() if self._repeat_blocked(row)), None)
        if blocked is None:
            return
        from parsetrail.gui.source_overlap_review import SourceOverlapReview

        SourceOverlapReview(
            self.jobs.profile,
            self,
            focus_row_id=blocked.row_id,
            focus_requires_review=blocked.status == "Cross-source occurrence needs review",
        ).exec()
        self.refresh_preserving_draft()
        self.changed.emit()

    def _update_form_cues(self, base_status=None):
        """Describe local choices separately from saved state and posting eligibility."""
        if not hasattr(self, "jobs"):
            return
        if hasattr(self, "batch"):
            self.batch.update_summary()
            return
        self.transfer_source_date_button.hide()
        self.batch.update_summary()
        repeat_blocked = any(self._repeat_blocked(row) for row in self.navigation.selected())
        self.repeat_review_button.setVisible(repeat_blocked)
        self.repeat_review_button.setEnabled(
            repeat_blocked and not self.jobs.pending and self.basis is not None and self._profile_matches()
        )
        set_field_state(self.repeat_review_button, "ready" if self.repeat_review_button.isEnabled() else "neutral")
        if len(self.navigation.selected()) > 1:
            self._multi_form_cues()
            return
        self.batch.stage_button.setText("Stage selected" if self.embedded else "Stage selected rows")
        if base_status is not None:
            self._base_review_status = base_status
        row = self._current()
        if self._zero_review_form_cues(row):
            return
        if self._pending_transfer_form_cues(row):
            return
        self.withdraw_button.setText("Withdraw active interpretation")
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.setVisible(not self.register_mode)
        self.batch.update_stage_action()
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.setEnabled(not self.jobs.pending and not self.register_mode)
        if hasattr(self, "accounting_date"):
            self.form.labelForField(self.accounting_date).setText("3. Accounting date *")
        fields = [self.purpose, self.category, self.reason]
        if hasattr(self, "accounting_date"):
            fields.append(self.accounting_date)
        pending = self.jobs.pending
        correction = row is not None and row.entry_key is not None
        owner_route = reviewed_elsewhere(row) or self.purpose.currentData() in {"repayment", "external_history"}
        saved_entry = self.entries.get(row.entry_key) if correction and not owner_route else None
        self.form.setRowVisible(self.saved_review_note, saved_entry is not None)
        saved_note = user_review_note(saved_entry.reason) if saved_entry is not None else ""
        if self.saved_review_note.toPlainText() != saved_note:
            self.saved_review_note.setPlainText(saved_note)
        note_width = max(300, self.saved_review_note.viewport().width())
        note_lines = (
            2
            if "\n" in saved_note or self.saved_review_note.fontMetrics().horizontalAdvance(saved_note) > note_width
            else 1
        )
        self.saved_review_note.setFixedHeight(
            note_lines * self.saved_review_note.fontMetrics().lineSpacing()
            + 2 * self.saved_review_note.frameWidth()
            + 2 * int(self.saved_review_note.document().documentMargin())
            + 2
        )
        self.saved_review_note.setToolTip(saved_entry.reason if saved_entry is not None else "")
        # Saved corrections need no empty batch strip. Retain any unrelated
        # staged work and its explicit summary/preview controls.
        self.batch.setVisible(not (correction or owner_route) or bool(self.batch.staged) or self.batch.reason_is_dirty)
        self.form.setRowVisible(self.reason, correction and not owner_route)
        self.reason.setAccessibleName(
            "Reason for correction, required for a new decision" if correction else "Review note, required"
        )
        self.reason.setPlaceholderText(
            "Enter a new reason to correct or withdraw this saved review" if correction else ""
        )
        self.action_button.setVisible(correction or owner_route)
        if not correction and not owner_route:
            self.action_button.setEnabled(False)
        self.batch.stage_button.setVisible(not correction and not owner_route)
        self.withdraw_button.setVisible(correction)
        set_field_state(self.action_button, "neutral")
        self.decision_group.setTitle("Correct saved review" if correction else "Selected transaction")
        if pending or self.basis is None or not self._profile_matches() or row is None:
            state = "loading" if pending else "blocked" if row is not None else "neutral"
            for field in fields:
                set_field_state(field, state)
                field.setEnabled(False)
            text = (
                "Loading saved review… Your choices are kept; wait before confirming."
                if pending and not self.jobs.writing
                else "Saving confirmed review… Wait for the saved result."
                if self.jobs.writing
                else "Reload saved review before confirming; your choices are kept."
                if row is not None
                else "Select a transaction to review its required choices."
            )
            set_status(self.status, state, text)
            return
        purpose = self.purpose.currentData()
        if reviewed_elsewhere(row) or purpose in {"repayment", "external_history"}:
            for field in fields:
                set_field_state(field, "readonly", "This decision belongs to the related review workflow.")
            set_status(
                self.status,
                "saved" if reviewed_elsewhere(row) else "neutral",
                getattr(self, "_base_review_status", row.status),
            )
            return
        supported = correction or row.status in {
            "Ready for purpose review",
            "Enable assumed dates or enter a corrected date",
        }
        if not supported:
            for field in fields:
                set_field_state(field, "blocked")
                field.setEnabled(False)
            if self._repeat_blocked(row):
                self.action_button.hide()
                set_status(
                    self.status,
                    "blocked",
                    "Possible repeat in another document. Use Review possible repeated transactions to compare the "
                    "sources and decide whether they represent the same transaction or separate transactions. "
                    "This decision posts no money; category review follows for eligible rows."
                    if row.status == "Cross-source occurrence needs review"
                    else "This occurrence is saved as supporting evidence for a transaction in another document. "
                    "It cannot post separately. Review possible repeated transactions to inspect the retained occurrence.",
                )
            else:
                set_status(
                    self.status, "blocked", "Needs attention: " + getattr(self, "_base_review_status", row.status)
                )
            return
        changed = correction and self.category.currentData() != row.category_id
        selected_date = None
        valid_date = True
        date_changed = False
        date_choice_needed = False
        if hasattr(self, "accounting_date"):
            selected_date = self.accounting_date.text().strip()
            try:
                valid_date = date.fromisoformat(selected_date).isoformat() == selected_date
            except ValueError:
                valid_date = False
            date_changed = correction and selected_date != row.effective_date
            changed = changed or date_changed
            date_choice_needed = (
                not correction
                and row.status == "Enable assumed dates or enter a corrected date"
                and selected_date == self._posting_candidate(row)
            )
        missing = []
        if purpose not in {"expense", "expense_refund", "income", "income_adjustment"}:
            missing.append("type")
            set_field_state(
                self.purpose, "required", "Choose a purpose explicitly; the amount sign does not decide it."
            )
        else:
            set_field_state(self.purpose, "saved" if correction else "ready")
        category = self.category.currentData()
        if category is None:
            missing.append("category")
            set_field_state(self.category, "required", "Choose a category or add one using Manage categories.")
        else:
            set_field_state(self.category, "saved" if correction and category == row.category_id else "ready")
        if selected_date is not None:
            if getattr(self, "register_mode", False):
                set_field_state(self.accounting_date, "readonly", "The printed-derived register posting date is fixed.")
            elif not valid_date:
                missing.append("valid accounting date")
                set_field_state(
                    self.accounting_date, "required" if not selected_date else "invalid", "Enter YYYY-MM-DD."
                )
            elif date_choice_needed:
                missing.append("posting-date decision")
                set_field_state(
                    self.accounting_date,
                    "required",
                    "This estimated source candidate needs your decision: allow assumed dates or enter a different accounting date.",
                )
            else:
                set_field_state(
                    self.accounting_date,
                    "saved" if correction and not date_changed else "ready",
                    f"Source posting-date provenance: {row.date_provenance}. Source evidence is unchanged.",
                )
        note = (self.reason if correction else self.batch.reason).text().strip()
        note_required = not correction or changed
        note_label = self.form.labelForField(self.reason)
        note_label.setText(
            (
                "Reason for correction "
                if correction
                else f"{'4' if hasattr(self, 'accounting_date') else '3'}. Review note "
            )
            + ("— applies to all staged rows " if not correction else "")
            + ("*" if note_required else "(for changes)")
        )
        if not note and note_required:
            missing.append("reason for correction" if correction else "shared reason")
            if correction:
                set_field_state(self.reason, "required", "Explain this correction before confirming.")
        elif correction:
            set_field_state(self.reason, "ready" if note else "optional", "A new correction needs a review note.")
        if correction and not changed:
            editable = (
                "category or accounting date" if selected_date is not None and not self.register_mode else "category"
            )
            set_status(
                self.status,
                "saved",
                f"Saved review. Change the {editable} to correct, or enter a new reason to withdraw."
                + (" New reason · Not saved." if note else " No changes to save."),
            )
        elif date_choice_needed:
            set_status(
                self.status,
                "blocked",
                "Posting date needs your decision; nothing can post. "
                "Allow estimated dates or enter a different accounting date.",
            )
        elif missing:
            detail = (
                " Use Manage categories to add an "
                + ("income" if purpose in {"income", "income_adjustment"} else "expense")
                + " category first."
                if purpose is not None and self.category.count() == 1
                else ""
            )
            set_status(
                self.status,
                "required",
                ("Unsaved correction · " if correction else "")
                + "Required: "
                + ", ".join(missing)
                + " · Not saved."
                + detail,
            )
        elif not correction and row.row_id in self.batch.staged:
            dirty = self.batch.selection_changed((row,))
            set_status(
                self.status,
                "ready",
                "Changes not staged. Stage selected to update the review set."
                if dirty
                else "In review set · not posted. Review staged to check and confirm.",
            )
        elif not correction and self.batch.stage_button.isEnabled():
            set_status(
                self.status,
                "ready",
                "Ready. Stage selected, then review the set before posting.",
            )
        elif self.action_button.isEnabled():
            set_field_state(self.action_button, "ready", "Confirmation is still required before this choice is saved.")
            set_status(
                self.status,
                "ready",
                ("Unsaved correction · " if correction else "")
                + "Ready to confirm · Not saved. The confirmation shows the exact effects.",
            )
        else:
            set_status(self.status, "blocked", "Needs attention: " + getattr(self, "_base_review_status", row.status))

    @property
    def review_pending(self):
        return self.jobs.pending or self._selection_timer.isActive()

    @property
    def has_unsaved_draft(self):
        if hasattr(self, "batch"):
            return bool(self.batch.staged) or self.batch.has_drafts
        common = (
            (self.purpose.currentData(), self.category.currentData(), self.reason.text())
            if self._in_multi
            else self._multi_form
        )
        return bool(
            self.batch.staged
            or self.reason.text().strip()
            or self.batch.reason_is_dirty
            or self._form_dirty()
            or any(
                draft[-1] or draft[-2].strip()
                for row_id, draft in self._row_drafts.items()
                if row_id != self._form_row_id
            )
            or common[0] is not None
            or common[1] is not None
            or common[2].strip()
        )

    def refresh_preserving_draft(self):
        """Refresh account/source inventory without losing the authored review scope."""
        if self.jobs.writing:
            return False
        if hasattr(self, "batch"):
            self.batch.remember_form()
            self._change_restore = self._capture_change_form()
            self.refresh()
            return True
        rows = self.navigation.selected()
        self._remember_row_form()
        if len(rows) != 1:
            proposal = (
                (self.purpose.currentData(), self.category.currentData(), self.reason.text())
                if self._in_multi
                else self._multi_form
            )
            self._restore_multi = (tuple(row.row_id for row in rows), proposal, dict(self._row_drafts))
        self.refresh(selected_row_id=rows[0].row_id if len(rows) == 1 else None)
        return True

    def _form_dirty(self):
        if self._form_row_id is None:
            return False
        purpose, category, original_date = self._form_baseline
        return bool(
            self.purpose.currentData() not in {purpose, "repayment", "external_history"}
            or self.category.currentData() != category
            or (hasattr(self, "accounting_date") and self.accounting_date.text() != original_date)
        )

    def _remember_row_form(self):
        if self._in_multi:
            return
        current = self._current()
        if (
            self._completion_message
            and not self._reset_form_after_write
            and self._form_row_id is not None
            and (current is None or current.row_id != self._form_row_id)
        ):
            self._completion_message = ""
            self.operation_status.setText("Saved review loaded. Choose rows to review.")
            if self.embedded:
                self.operation_status.hide()
        if getattr(self, "_form_row_id", None) is not None:
            self._row_drafts[self._form_row_id] = (
                self._form_entry_key,
                self.purpose.currentData(),
                self.category.currentData(),
                self.accounting_date.text() if hasattr(self, "accounting_date") else None,
                self.reason.text(),
                self._form_dirty(),
            )

    def _restore_row_form(self, row):
        self._form_row_id = row.row_id if row else None
        self._form_entry_key = self._row_review_key(row)
        self._form_baseline = (
            "transfer" if self._pending_transfer(row) else row.purpose if row else None,
            row.category_id if row else None,
            (row.effective_date or self._posting_candidate(row) or "")
            if row and hasattr(self, "accounting_date")
            else None,
        )
        draft = self._row_drafts.get(self._form_row_id)
        # A previous row's text is never a reason for this new decision. Restore
        # only a draft authored against this exact active interpretation.
        self.reason.clear()
        if row is None or draft is None or draft[0] != self._row_review_key(row):
            if draft is not None:
                self._row_drafts.pop(self._form_row_id, None)
            return
        _entry, purpose, category, accounting_date, note, _dirty = draft
        self.reason.setText(note)
        index = self.purpose.findData(purpose)
        if index >= 0:
            self.purpose.setCurrentIndex(index)
        index = self.category.findData(category)
        if index >= 0:
            self.category.setCurrentIndex(index)
        if accounting_date is not None and hasattr(self, "accounting_date") and not self.register_mode:
            self.accounting_date.setText(accounting_date)

    def request_cancel(self):
        """Caller obtained any discard decision; never abandon a confirmed write."""
        if window_write_pending(self):
            return False
        self._selection_timer.stop()
        if not self.columns.close():
            return False
        self.navigation.detach()
        self.tag_bar.shutdown()
        return self.jobs.close()

    def _profile_matches(self):
        workspace = getattr(self, "workspace", None)
        return workspace is None or Path(workspace.profile_path).resolve() == self.jobs.profile

    def _capture_draft(self):
        return (
            self._form_row_id,
            self.purpose.currentData(),
            self.category.currentData(),
            self.accounting_date.text() if hasattr(self, "accounting_date") else None,
            self.reason.text(),
        )

    def _capture_change_form(self):
        self._change_restore_scope_only = False
        self._change_restore_identities = {row.row_id: self._row_review_key(row) for row in self.navigation.selected()}
        current = self.navigation.proxy.mapToSource(self.table.currentIndex())
        focus = self.model.rows[current.row()].row_id if current.isValid() else None
        return (
            tuple(row.row_id for row in self.navigation.selected()),
            focus,
            self.batch.action.currentData(),
            self.purpose.currentData(),
            self.category.currentData(),
            self.accounting_date.text() if hasattr(self, "accounting_date") else None,
            self.reason.text(),
        )

    def _restore_change_form(self):
        identifiers, focus, action, purpose, category, accounting_date, note = self._change_restore
        self._change_restore = None
        scope_only, self._change_restore_scope_only = self._change_restore_scope_only, False
        self.navigation.select_ids(identifiers)
        for index, row in enumerate(self.model.rows):
            if row.row_id == focus:
                target = self.navigation.proxy.mapFromSource(self.model.index(index, 0))
                if target.isValid():
                    self.table.selectionModel().setCurrentIndex(target, QItemSelectionModel.NoUpdate)
                break
        self.batch.select_scope()
        if scope_only:
            return
        if len(identifiers) == 1 and (
            identifiers[0] not in self._change_items
            or self._change_restore_identities.get(identifiers[0])
            != self._row_review_key(self._change_items[identifiers[0]].row)
        ):
            return
        self.batch.action.setCurrentIndex(max(0, self.batch.action.findData(action)))
        self.purpose.setCurrentIndex(max(0, self.purpose.findData(purpose)))
        self.category.setCurrentIndex(max(0, self.category.findData(category)))
        if accounting_date is not None and hasattr(self, "accounting_date"):
            self.accounting_date.setText(accounting_date)
        self.reason.setText(note)
        self.batch.remember_form()

    def _queue_snapshot(self, selected_row_id=None):
        if not self._profile_matches():
            self.basis = None
            self.operation_status.setText("Profile changed. Open this document again before reviewing.")
            self._job_busy(False)
            return
        if self.jobs.writing:
            return
        self.batch.remember_form()
        if self._change_snapshot is not None and not self._reset_form_after_write and self._change_restore is None:
            self._change_restore = self._capture_change_form()
        captured = (*self._capture_draft(), self._form_entry_key)
        if self._reset_form_after_write:
            self._restore_draft = None
        elif captured[0] is not None or self._restore_draft is None:
            self._restore_draft = captured
        self._selected_after_read = selected_row_id or (
            self._restore_draft[0] if self._restore_draft is not None else captured[0]
        )
        source, kind = self.source_sha256, self.review_kind
        self.basis = None
        self.preview_source_button.setEnabled(False)
        self.operation_status.setText("Loading saved review… You can still search and inspect loaded rows.")
        self.operation_status.show()

        read = CompoundCommand("source_ordinary_changes", (source, kind))

        self.jobs.submit(("snapshot", source, kind), read)

    def _job_busy(self, busy):
        self.activity.set_message(
            "Saving confirmed transaction reviews…"
            if busy and self.jobs.writing
            else "Loading or checking review data…"
            if busy
            else ""
        )
        cancellable_read = bool(busy and not self.jobs.writing)
        if self.embedded and cancellable_read:
            # Next cannot operate while this read runs. Swap its toolbar space
            # for Cancel rather than temporarily widening the whole workspace.
            self.navigation.next_button.hide()
        self.cancel_read_button.setVisible(cancellable_read)
        if self.embedded and not cancellable_read:
            self.navigation.next_button.show()
        self.batch.setEnabled(not busy and self.basis is not None and self._profile_matches())
        if hasattr(self, "assumed_dates"):
            self.assumed_dates.setEnabled(not busy and not self.register_mode)
        if hasattr(self, "manage_categories_button"):
            self.manage_categories_button.setEnabled(
                not busy
                and self.basis is not None
                and self.purpose.currentData() not in {"repayment", "external_history"}
            )
        self._update_review_actions()
        if hasattr(self, "batch"):
            return
        if self.embedded:
            row = self._current()
            self.withdraw_button.setVisible(
                self._single_selection()
                and row is not None
                and (
                    row.entry_key is not None
                    or self._pending_transfer(row) is not None
                    or self._zero_review(row) is not None
                )
            )

    def _cancel_loading(self):
        if self.jobs.cancel_reads():
            self.basis = None
            self.operation_status.setText("Loading cancelled. Reload saved review to enable posting.")
            self.operation_status.show()
            self._job_busy(False)

    def _job_completed(self, key, result):
        if not self._profile_matches():
            self.basis = None
            self.operation_status.setText("Profile changed. This result was not displayed. Reopen the document.")
            return
        if key[0] == "snapshot":
            if result is None:
                return
            self.batch.remember_form()
            self.batch._selection_ids = ()
            self._change_snapshot = result.changes
            existing_assets = {asset.id for asset in getattr(result.changes, "assets", ())}
            self.batch.asset_drafts = {
                key: name for key, name in self.batch.asset_drafts.items() if key not in existing_assets
            }
            self._change_items = {item.row_id: item for item in result.changes.rows}
            self._change_capabilities = {capability.row_id: capability for capability in result.changes.capabilities}
            from parsetrail.gui.asset_purchase_choice import asset_labels

            labels = asset_labels(result.changes, self.batch.asset_drafts)
            self.model.asset_choices = {
                capability.row_id: labels.get(capability.asset_account_id, capability.asset_account_id)
                for capability in result.changes.capabilities
                if getattr(capability, "asset_account_id", None)
            }
            result = result.source_review
            # Replacing the table temporarily clears selection and emits the
            # same signals as navigating away. Keep this operation's outcome
            # through that rebuild, until it has been displayed to the user.
            completion_message = self._completion_message
            self._snapshot = result
            self.pending_transfers = {state.row_id: state for state in result.pending_transfers}
            self.zero_reviews = {review.row_id: review for review in result.zero_reviews}
            self.transfer_eligible_row_ids = frozenset(result.transfer_eligible_row_ids)
            self.model.pending_transfers = self.pending_transfers
            self.batch.reconcile_forms(result.rows)
            self._apply_snapshot(result, self._selected_after_read)
            active_entries = {row.row_id: self._row_review_key(row) for row in result.rows}
            self._row_drafts = {
                row_id: draft
                for row_id, draft in self._row_drafts.items()
                if row_id in active_entries and draft[0] == active_entries[row_id]
            }
            self._reset_form_after_write = False
            if self._restore_multi is not None:
                ids, proposal, drafts = self._restore_multi
                self._restore_multi = None
                self._row_drafts = {
                    row_id: draft
                    for row_id, draft in drafts.items()
                    if row_id in active_entries and draft[0] == active_entries[row_id]
                }
                self._multi_form = proposal
                self._in_multi = False
                self._form_row_id = None
                self.navigation.select_ids(ids)
                self._selected()
                self._restore_draft = None
            draft, self._restore_draft = self._restore_draft, None
            if (
                draft
                and self._current() is not None
                and self._current().row_id == draft[0]
                and self._row_review_key(self._current()) == draft[5]
            ):
                _, purpose, category, accounting_date, reason, _entry = draft
                if self.purpose.findData(purpose) >= 0:
                    self.purpose.setCurrentIndex(self.purpose.findData(purpose))
                if self.category.findData(category) >= 0:
                    self.category.setCurrentIndex(self.category.findData(category))
                if accounting_date and hasattr(self, "accounting_date") and not self.register_mode:
                    self.accounting_date.setText(accounting_date)
                self.reason.setText(reason)
            self.operation_status.setText(completion_message or "Saved review loaded. Choose rows to review.")
            if self.embedded:
                self.operation_status.setVisible(bool(completion_message))
                self.review_intro.setVisible(
                    self.review_kind == "register"
                    or any(getattr(row, "tracking_scope", None) == "cash_component" for row in result.rows)
                )
                self.overlap_note.setVisible(bool(result.overlapping_source_ids))
            self._completion_message = ""
            if self._change_restore is not None:
                self._restore_change_form()
            self.batch.update_summary()
            self._update_form_cues()
            # A confirmed action may disappear or become disabled after its
            # replacement loads. Keep keyboard review usable without stealing
            # an existing focus or activating another window.
            if (
                completion_message
                and self.isVisible()
                and self.window().isActiveWindow()
                and QApplication.focusWidget() is None
            ):
                self.table.setFocus(Qt.OtherFocusReason)
        elif key[0] == "preview_changes":
            self.batch.show_preview(result)
        elif key[0] == "preview_batch":
            self.batch.show_preview(result)
            if not self.jobs.pending:
                self.operation_status.setText("Exact review closed; nothing posted. Review staged when ready.")
                self.batch.update_summary()
        elif key[0] == "preview_pending_correction":
            self.batch.show_preview(result, correction_row_id=key[1])
        elif key[0] == "evidence":
            from parsetrail.gui.evidence_preview import EvidencePreview

            self.operation_status.setText("Saved source evidence loaded; this preview does not post entries.")
            self.operation_status.show()
            exec_disposable(EvidencePreview(result, self))
        elif key[0] == "write":
            consumed = set(result.row_ids) if key[1] == "batch" else {self._selected_after_read}
            retain_current = any(row.row_id not in consumed for row in self.navigation.selected())
            self.batch.consume_forms(consumed)
            # A different proposal may be hidden by a filter or zero selection.
            retain_current = retain_current or self.batch.has_drafts
            if not retain_current:
                self.batch._selection_ids = ()
            self._row_drafts = {key: draft for key, draft in self._row_drafts.items() if key not in consumed}
            if not retain_current:
                self.reason.clear()
            if set(self._multi_form_ids) <= consumed:
                self._multi_form, self._multi_form_ids = (None, None, ""), ()
                self._in_multi = False
            else:
                self._multi_form_ids = tuple(row_id for row_id in self._multi_form_ids if row_id not in consumed)
            self._form_row_id = None
            self._reset_form_after_write = not retain_current
            self._restore_draft = None
            if key[1] == "batch":
                clear_shared = not retain_current and self.batch.reason.text().strip() == self.batch.note()
                for row_id in consumed:
                    self.batch.staged.pop(row_id, None)
                if not self.batch.staged:
                    self.batch._staged_reason = ""
                    if clear_shared:
                        self.batch.reason.setText(INITIAL_REVIEW_REASON)
                self.batch.update_summary()
            self._completion_message = (
                "These reviewed entries were already saved; no duplicate entries were posted."
                if key[1] == "batch" and getattr(result, "already_saved", False)
                else key[2]
            )
            self.changed.emit()
            if retain_current:
                self.refresh_preserving_draft()
            else:
                self.refresh(selected_row_id=self._selected_after_read)
            if (
                len(key) > 3
                and key[3]
                and not getattr(result, "already_posted", False)
                and not getattr(result, "already_saved", False)
            ):
                self.initial_posted.emit(self.source_sha256)

    def _job_failed(self, key, exc):
        self.operation_status.show()
        if key[0] == "snapshot":
            self.batch.remember_form()
            self._change_snapshot = None
            self._change_capabilities = {}
            self._change_items = {}
            self._snapshot = None
            self.basis, self.entries, self.history, self.categories = None, {}, (), ()
            self.navigation.replace(())
            self._selected()
            self.preview_source_button.setEnabled(False)
            self.overlap_note.clear()
            self.operation_status.setText("Saved review unavailable. Reload to retry; your draft has been kept.")
            self.operation_status.setToolTip(str(exc))
        else:
            title = "Review was not saved" if key[0] == "write" else "Staged review unavailable"
            recovery = change_refusal_guidance(exc)
            QMessageBox.warning(
                self,
                title,
                (recovery or "Saved facts may have changed. Reload and inspect the selected rows before trying again.")
                + f"\n\n{exc}",
            )
            self.operation_status.setText(
                recovery
                or "No new review result was displayed. Your staged choices are kept; reload to inspect current facts."
            )
            if key[0] == "write":
                self._completion_message = (
                    "Review attempt finished with an error. Inspect the refreshed saved state and retained "
                    "choices before confirming again."
                )
                self.refresh(selected_row_id=self._selected_after_read)

    def _submit_review_write(self, operation, *, message, row_id=None, batch=False, initial=False):
        if not self._profile_matches() or self.jobs.pending:
            QMessageBox.warning(
                self,
                "Review context changed",
                "Wait for loading, or reopen this document in its current profile before confirming.",
            )
            return
        self._selected_after_read = row_id
        self.basis = None
        self.operation_status.setText("Saving confirmed review… Please wait for the saved result.")
        self.operation_status.show()
        self.jobs.submit(("write", "batch" if batch else "single", message, initial), operation, write=True)

    def _preview_evidence(self):
        if self.jobs.pending or self.basis is None or not self._profile_matches():
            return
        source = self.source_sha256
        self.operation_status.setText("Loading saved source evidence…")
        self.operation_status.show()
        self.jobs.submit(("evidence", source), StoreCommand("load_import", (source,), {}))

    def _update_review_actions(self):
        if hasattr(self, "batch"):
            self.batch.update_summary()
            return
        if hasattr(self, "_update_action"):
            self._update_action()
        else:
            self._update_withdraw()
        if self.jobs.pending or not self._profile_matches():
            self.action_button.setEnabled(False)
            self.withdraw_button.setEnabled(False)

    def _allow_close(self):
        if self._review_close_active:
            return False
        if self.jobs._closed:
            return True
        if not self.columns.prepare_close():
            self._deferred_review_close = not self.embedded and not self.columns.presentation.blocked
            self.operation_status.setText(
                "Saving display settings… The review will close when saving finishes."
                if self._deferred_review_close
                else "Display settings need attention. Open Columns to reload, retry or discard refused display changes."
            )
            return False
        if window_write_pending(self):
            self.operation_status.setText("Saving confirmed changes… Wait for their outcome before leaving.")
            return False
        self._review_close_active = True
        try:
            if (
                self.has_unsaved_draft
                and QMessageBox.question(
                    self,
                    "Discard unapplied review?",
                    "Discard the staged rows and unapplied review notes? Saved entries are retained.",
                )
                != QMessageBox.Yes
            ):
                self._deferred_review_close = False
                self._review_close_timer.stop()
                return False
            result = self.request_cancel()
            if result:
                self._deferred_review_close = False
                self._review_close_timer.stop()
            return result
        finally:
            self._review_close_active = False

    def _review_close_progress(self, busy):
        if not busy and self._deferred_review_close and not self.embedded:
            self._review_close_timer.start(0)

    def _retry_review_close(self):
        if self._deferred_review_close and not self.embedded and not self._review_close_active:
            self.done(self._review_close_result)

    def reject(self):
        if not self.embedded:
            self.done(QDialog.Rejected)

    def done(self, result):
        self._review_close_result = result
        if not self.embedded and self._allow_close():
            super().done(result)

    def closeEvent(self, event):
        self._review_close_result = QDialog.Rejected
        if self._allow_close():
            super().closeEvent(event)
        else:
            event.ignore()

    def close(self):
        return super().close()

    def _open_reviewed_owner(self):
        if not self._single_selection():
            return
        row = self._current()
        if row is None or self._snapshot is None:
            return
        owner = next((owner for owner in getattr(self._snapshot, "owners", ()) if owner.row_id == row.row_id), None)
        if owner is not None and owner.owner_kind == "asset_event":
            self._asset_receipt("sale" if row.purpose == "sale_proceeds" else "theft", row.row_id)
            return
        workspace = getattr(self, "workspace", None)
        if owner is not None and owner.owner_kind == "resolution" and workspace is not None:
            self.transfers_requested.emit(row.row_id)
            return
        if owner is None or workspace is None or owner.owner_kind not in {"loan", "settlement", "transfer"}:
            QMessageBox.information(
                self,
                "Reviewed elsewhere",
                "This row already has an active interpretation. Open its reviewed entry or transfer/payment history; no ordinary category posting is needed.",
            )
            return
        if owner.owner_kind == "loan":
            from parsetrail.gui.loan_payment_review import LoanPaymentReview

            dialog = LoanPaymentReview(workspace, self, event_id=owner.event_id)
            dialog.transfers_requested.connect(self.transfers_requested)
            exec_disposable(dialog)
        elif owner.owner_kind == "settlement":
            from parsetrail.gui.settlement_review import SettlementReview

            exec_disposable(SettlementReview(workspace, event_id=owner.event_id, parent=self))
        elif owner.owner_kind == "transfer":
            from parsetrail.gui.transfer_review import TransferReview

            TransferReview(workspace, self, focus_row_id=row.row_id).exec()
        self.refresh(selected_row_id=row.row_id)

    def _change_open_owner(self):
        if self._current() is not None and self._repeat_blocked(self._current()):
            self._review_possible_repeats()
        else:
            self._open_reviewed_owner()

    def _change_manage_categories(self):
        if self.jobs.pending or self._change_snapshot is None:
            return
        if self.batch.create_asset():
            return
        from parsetrail.gui.cash_activity_review import PURPOSE_KINDS
        from parsetrail.gui.categories import CategoryDialog

        identifiers = tuple(row.row_id for row in self.navigation.selected())
        action, purpose, category, note = (
            self.batch.action.currentData(),
            self.purpose.currentData(),
            self.category.currentData(),
            self.reason.text(),
        )
        accounting_date = self.accounting_date.text() if hasattr(self, "accounting_date") else None
        old_ids = {category.id for category in self.categories}
        before = profile_revision(self.jobs.profile)
        dialog = CategoryDialog(self.jobs.profile, self, selected_category_id=category)
        kind = PURPOSE_KINDS.get(purpose)
        if kind is not None:
            dialog.add_kind.setCurrentIndex(max(0, dialog.add_kind.findData(kind)))
            dialog.begin_add()
        try:
            dialog.exec()
            selected = dialog.categories.currentItem() if dialog._readable else None
            created = getattr(dialog, "_new_category_id", None)
            if created is None:
                created = selected.data(Qt.UserRole) if selected is not None else None
            if created is not None and not any(
                item.id == created and item.kind == kind for item in dialog._category_accounts
            ):
                created = None
        finally:
            dialog.deleteLater()
        if profile_revision(self.jobs.profile) == before:
            return
        self._change_restore = (
            identifiers,
            self._capture_change_form()[1],
            action,
            purpose,
            created if created is not None and created not in old_ids else category,
            accounting_date,
            note,
        )
        self.refresh(selected_row_id=identifiers[0] if len(identifiers) == 1 else None)
