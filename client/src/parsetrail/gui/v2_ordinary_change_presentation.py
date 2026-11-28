"""Shared presentation of service-declared ordinary transaction changes.

These local proposals grant no write authority. The service validates the entire
set, dates, preimages and exact effects again for preview and confirmation.
"""

from datetime import date
from weakref import ref

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.v2_builtin_categories import category_labels
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_form_state import set_field_state
from parsetrail.gui.v2_gui_lifetime import exec_disposable

KEEP_SAVED_TYPE = "keep_saved_type"
INITIAL_REASON = "Initial Review"
TARGET_ORDER = ("expense", "expense_refund", "income", "income_adjustment", "transfer")


def workflow_label(route):
    return {
        "source_review": "statement review",
        "source_overlap": "possible repeats",
        "loan": "loan payment review",
        "origination": "initial borrowing review",
        "resolution": "transfer details",
        "transfer": "transfer review",
        "settlement": "transfer details",
    }.get(route, "related review")


def source_qualification(row):
    """Carry account-component and missing-description limits into saved consent."""
    from parsetrail.gui.v2_review_navigation import tracking_scope_label

    lines = []
    if hasattr(row, "tracking_scope"):
        lines.append(f"Reviewed account scope: {tracking_scope_label(row.tracking_scope)}.")
        if row.tracking_scope == "cash_component":
            lines.append(
                "Only this cash component is reviewed; the whole HSA and investment portfolio remain outside this review."
            )
    if hasattr(row, "posting_date_provenance"):
        transaction = row.transaction_date.isoformat() if row.transaction_date else "unavailable"
        lines.append(
            f"Account kind: {row.financial_account_kind or 'unavailable'}. "
            f"Transaction date: {transaction} ({row.transaction_date_provenance or 'unknown'}); "
            f"source posting date: {row.posting_date or 'unavailable'} ({row.posting_date_provenance or 'unknown'}). "
            "Whole liability effect only; principal/interest breakdown is unavailable and is not inferred."
        )
    if not getattr(row, "source_description_known", True):
        lines.append("Source description unavailable / unknown; evidence remains unchanged.")
        if row.accounting_description is not None:
            lines.append(
                f"Code-owned accounting label only: {row.accounting_description}; this does not supply missing printed source text;"
            )
        lines.append("no interest, contribution or investment purpose is inferred.")
    return " ".join(lines)


def shared_targets(rows, capabilities):
    targets = None
    keep = bool(rows)
    for item in rows:
        capability = capabilities.get(item.row_id)
        allowed = set(capability.allowed_purposes) if capability is not None and capability.can_classify else set()
        targets = allowed if targets is None else targets & allowed
        keep = keep and capability is not None and capability.state in {"reviewed", "reviewed_zero"}
    return tuple(value for value in TARGET_ORDER if value in (targets or ())), keep


def needs_new_reason(selections, capabilities):
    return any(
        selection.action == "needs_review"
        or (capabilities.get(selection.row_id) is not None and capabilities[selection.row_id].state != "pending")
        for selection in selections
    )


def reason_issue(reason, selections, capabilities):
    if not reason.strip():
        return "Enter a shared reason before staging or confirming."
    if needs_new_reason(selections, capabilities) and reason.strip().casefold() == INITIAL_REASON.casefold():
        return "Enter a new reason for changing saved reviews; Initial Review does not authorize a correction."
    return None


def propose_changes(rows, capabilities, action, purpose, category, *, pending_dates=None, staged=None):
    if not rows:
        return {}, []
    from parsetrail.core.v2_ordinary_changes import OrdinaryChangeSelection

    pending_dates, staged = pending_dates or {}, staged or {}
    proposed, blockers = {}, []
    if len(staged.keys() | {item.row_id for item in rows}) > 2000:
        return {}, ["A review set supports at most 2,000 transactions. Prior staged choices are retained."]
    for item in rows:
        capability = capabilities.get(item.row_id)
        label = item.description or "Description not printed"
        allowed = capability is not None and (
            capability.can_return_to_review if action == "needs_review" else capability.can_classify
        )
        if not allowed:
            detail = capability.reason if capability is not None else "Reload the current transaction state."
            if detail == "cash_category_requires_bound_posted_movement":
                detail = "Assign a financial account to this source row before reviewing it."
            route = capability.owning_workflow if capability is not None else None
            blockers.append(
                f"{label}: {detail or 'This action is unavailable.'}"
                + (f" Open {workflow_label(route)}." if route else "")
            )
            continue
        if action == "needs_review":
            proposed[item.row_id] = OrdinaryChangeSelection(
                item.row_id, action, expected_entry_key=capability.entry_key
            )
            continue
        keep = purpose == KEEP_SAVED_TYPE
        if keep and capability.state not in {"reviewed", "reviewed_zero"}:
            blockers.append(f"{label}: Keep each saved type is available only for reviewed ordinary entries.")
            continue
        if not keep and purpose not in capability.allowed_purposes:
            blockers.append(f"{label}: choose a compatible type for every selected transaction.")
            continue
        if purpose != "transfer" and category is None:
            blockers.append("Choose a category for the complete selected set.")
            continue
        accounting_date = None
        if capability.state == "pending":
            accounting_date = pending_dates.get(item.row_id)
            if accounting_date is None and item.row_id in staged:
                accounting_date = staged[item.row_id].accounting_date
            if isinstance(accounting_date, str):
                try:
                    accounting_date = date.fromisoformat(accounting_date)
                except ValueError:
                    blockers.append(f"{label}: enter a pending accounting date as YYYY-MM-DD.")
                    continue
        proposed[item.row_id] = OrdinaryChangeSelection(
            item.row_id,
            action,
            None if keep else purpose,
            None if purpose == "transfer" else category,
            capability.entry_key,
            accounting_date,
        )
    return ({} if blockers else proposed), list(dict.fromkeys(blockers))


def staged_choice(selection, labels, purpose_labels):
    if selection.action == "needs_review":
        return "Return to Needs review · staged"
    purpose = purpose_labels.get(
        selection.purpose, "Keep each saved type" if selection.purpose is None else selection.purpose
    )
    return f"{purpose} · {labels.get(selection.category_id, selection.category_id or 'No category')} · staged"


def draft_changed(rows, capabilities, action, purpose, category, reason, *, pending_date="", default_date=""):
    if reason.strip() and reason.strip() != INITIAL_REASON:
        return True
    if action == "needs_review" and rows:
        return True
    for item in rows:
        capability = capabilities.get(item.row_id)
        if capability is None:
            continue
        if capability.state == "pending":
            if purpose is not None or category is not None or pending_date and pending_date != default_date:
                return True
        elif (
            purpose not in {None, KEEP_SAVED_TYPE, capability.purpose}
            or category is not None
            and category != capability.category_id
        ):
            return True
    return False


def confirm_changes(owner, preview, items, labels, purpose_labels, *, title):
    """Consume the frozen exact preview on the GUI thread; return only consent."""
    dialog = QDialog(owner)
    dialog.setWindowTitle(title)
    dialog.resize(850, 600)
    layout = QVBoxLayout(dialog)
    heading = QLabel(
        f"{len(preview.effects)} transactions · {preview.reversal_count} reversals · "
        f"{preview.new_entry_count} new entries · One confirmation saves the complete set"
    )
    heading.setWordWrap(True)
    layout.addWidget(heading)
    lines = [f"Shared reason for all {len(preview.effects)} rows: {preview.reason}", ""]
    for effect in preview.effects:
        item = items[effect.selection.row_id]
        before = purpose_labels.get(effect.before_purpose, "Needs review")
        if effect.before_category_id:
            before += " / " + labels.get(effect.before_category_id, effect.before_category_id)
        after = (
            "Needs review"
            if effect.selection.action == "needs_review"
            else purpose_labels.get(effect.after_purpose, "Reviewed")
        )
        if effect.after_category_id:
            after += " / " + labels.get(effect.after_category_id, effect.after_category_id)
        lines.extend(
            (
                f"{item.financial_account or 'Not assigned'} · {_money(item.amount_minor)} · {item.description or 'Description not printed'}",
                f"Saved: {before} → Proposed: {after}",
                f"Accounting date: {effect.accounting_date or 'No financial posting'}"
                + (" · saved date preserved" if effect.before_entry_key else ""),
            )
        )
        qualification = source_qualification(item.row)
        if qualification:
            lines.append(qualification)
        if effect.after_purpose == "transfer":
            lines.append(
                "Transfer designation uses source date "
                + str(getattr(effect, "transfer_date", None) or "Unknown")
                + " ("
                + str(getattr(effect, "transfer_date_provenance", None) or "unknown")
                + "). "
                "Any old classification is reversed on its saved date; matching is a separate review."
            )
        if not effect.entries:
            lines.append("No financial entries; source evidence and retained history remain unchanged.")
        for entry in effect.entries:
            lines.append(f"{entry.posting_date} · {entry.description}")
            for posting in entry.postings:
                lines.append(
                    f"  {labels.get(posting.account_id, posting.account_id)}: {_money(posting.amount_minor)} debit signed"
                )
        if effect.entries:
            net = {}
            for entry in effect.entries:
                for posting in entry.postings:
                    net[posting.account_id] = net.get(posting.account_id, 0) + posting.amount_minor
            lines.append(
                "Net entries by account (debit signed): "
                + "; ".join(f"{labels.get(account, account)} {_money(value)}" for account, value in net.items())
            )
        lines.append("")
    lines.extend(
        (
            "Exact financial effects shown above include reversals and replacement/new entries.",
            "Source evidence is unchanged. Cancel saves nothing and retains the staged set.",
        )
    )
    details = QPlainTextEdit("\n".join(lines), dialog)
    details.setReadOnly(True)
    details.setAccessibleName("Saved to proposed choices and exact financial effects")
    layout.addWidget(details, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel, dialog)
    confirm = buttons.addButton("Confirm and save set", QDialogButtonBox.AcceptRole)
    confirm.clicked.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return exec_disposable(dialog) == QDialog.Accepted


class OrdinaryBatchPanel(QGroupBox):
    """One statement-scoped staged set for new and saved ordinary decisions."""

    def __init__(self, review):
        super().__init__(review)
        self._review_ref = ref(review)
        self.staged, self._staged_reason = {}, ""
        self._updating = False
        self._selection_ids = ()
        self._pending_date_default = ""
        self.action = QComboBox()
        self.action.addItem("Set type / category", "classify")
        self.action.addItem("Return to Needs review", "needs_review")
        self.action.setAccessibleName("Action for selected transactions")
        self.action.currentIndexChanged.connect(self.purpose_changed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 3)
        self.reason_label = QLabel("Shared reason for every staged transaction")
        self.reason = QLineEdit(INITIAL_REASON, self)
        self.reason.setMaxLength(410)
        self.reason.setAccessibleName("Shared transaction change reason")
        self.reason_label.setBuddy(self.reason)
        note = QHBoxLayout()
        note.addWidget(self.reason_label)
        note.addWidget(self.reason, 1)
        layout.addLayout(note)
        controls = QHBoxLayout()
        self.stage_button = QPushButton("Stage selected")
        self.stage_button.clicked.connect(self.stage_selected)
        controls.addWidget(self.stage_button)
        self.preview_button = QPushButton("Review staged…")
        self.preview_button.clicked.connect(self.preview)
        controls.addWidget(self.preview_button)
        self.remove_button = QPushButton("Remove selected", self)
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button = QPushButton("Clear staged", self)
        self.clear_button.clicked.connect(self.clear_from_ui)
        self.remove_button.hide()
        self.clear_button.hide()
        self.options_button = QPushButton("Review set options…")
        self.options_menu = QMenu(self.options_button)
        self.options_button.setMenu(self.options_menu)
        self.remove_action = self.options_menu.addAction("Remove selected from review set", self.remove_selected)
        self.clear_action = self.options_menu.addAction("Clear review set", self.clear_from_ui)
        controls.addWidget(self.options_button)
        layout.addLayout(controls)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.reason_scope = self.summary
        layout.addWidget(self.summary)
        self.reason.textChanged.connect(self.update_summary)
        review.navigation.scope_changed.connect(self.update_summary)

    @property
    def review(self):
        review = self._review_ref()
        if review is None:
            raise ReferenceError("The owning review has been released")
        return review

    @property
    def reason_is_dirty(self):
        return bool(self.reason.text().strip()) and self.reason.text() != INITIAL_REASON

    def note(self):
        return self._staged_reason if self.staged else self.reason.text().strip()

    def clear(self, *, clear_proposal=True):
        self.staged.clear()
        self._staged_reason = ""
        if clear_proposal:
            self.reason.setText(INITIAL_REASON)
        self.update_summary()

    def clear_from_ui(self):
        self.clear(clear_proposal=False)

    def remove_selected(self):
        if self.review.jobs.pending:
            return
        for row in self.review.navigation.selected():
            self.staged.pop(row.row_id, None)
        if not self.staged:
            self._staged_reason = ""
        self.update_summary()

    def selected_items(self):
        return tuple(
            self.review._change_items[row.row_id]
            for row in self.review.navigation.selected()
            if row.row_id in self.review._change_items
        )

    def select_scope(self):
        review = self.review
        rows = self.selected_items()
        identifiers = tuple(item.row_id for item in rows)
        review._in_multi = len(rows) > 1
        changed = identifiers != self._selection_ids
        self._selection_ids = identifiers
        previous = review.purpose.currentData()
        targets, keep = shared_targets(rows, review._change_capabilities)
        review.purpose.blockSignals(True)
        review.purpose.clear()
        review.purpose.addItem("Choose type", None)
        if keep:
            review.purpose.addItem("Keep each saved type", KEEP_SAVED_TYPE)
        from parsetrail.gui.v2_cash_activity_review import PURPOSE_LABELS

        for target in targets:
            review.purpose.addItem(PURPOSE_LABELS[target], target)
        review.purpose.setCurrentIndex(
            max(0, review.purpose.findData(previous if previous is not None else KEEP_SAVED_TYPE if keep else None))
        )
        review.purpose.blockSignals(False)
        saved = any(review._change_capabilities[item.row_id].state != "pending" for item in rows)
        if saved and self.reason.text().strip().casefold() == INITIAL_REASON.casefold():
            self.reason.clear()
        self.reason.setPlaceholderText(
            "Enter a new reason for changing saved reviews" if saved else "Shared note for this exact set"
        )
        if changed and hasattr(review, "accounting_date"):
            pending = [item for item in rows if review._change_capabilities[item.row_id].state == "pending"]
            self._pending_date_default = (
                (getattr(pending[0].row, "posting_candidate", None) or "") if len(rows) == len(pending) == 1 else ""
            )
            saved_date = review._change_capabilities[rows[0].row_id].accounting_date if len(rows) == 1 else None
            review.accounting_date.setText(str(saved_date) if saved_date is not None else self._pending_date_default)
        self.purpose_changed()

    def purpose_changed(self, *_args):
        review = self.review
        if not hasattr(review, "_change_capabilities"):
            return
        from parsetrail.gui.v2_cash_activity_review import PURPOSE_KINDS

        previous = review.category.currentData()
        purpose = review.purpose.currentData()
        rows = self.selected_items()
        kinds = (
            {PURPOSE_KINDS.get(review._change_capabilities[item.row_id].purpose) for item in rows}
            if purpose == KEEP_SAVED_TYPE
            else {PURPOSE_KINDS.get(purpose)}
        )
        labels = category_labels((category.id, category.name, category.kind) for category in review.categories)
        review.category.blockSignals(True)
        review.category.clear()
        review.category.addItem("Choose category", None)
        for category in review.categories:
            if len(kinds) == 1 and category.kind in kinds:
                review.category.addItem(labels[category.id], category.id)
        review.category.setCurrentIndex(max(0, review.category.findData(previous)))
        review.category.blockSignals(False)
        self.update_summary()

    def propose(self, rows, purpose, category):
        items = tuple(self.review._change_items[row.row_id] for row in rows if row.row_id in self.review._change_items)
        if len(items) != len(rows):
            return {}, ["Reload the current transaction capabilities before staging."]
        dates = {}
        review = self.review
        if (
            self.action.currentData() == "classify"
            and purpose == "transfer"
            and review.review_kind == "card"
            and len(items) == 1
            and review._change_capabilities[items[0].row_id].state == "pending"
        ):
            issue = review._transfer_date_issue(rows[0], designation=True)
            if issue:
                return {}, [issue]
        if hasattr(review, "accounting_date") and review.accounting_date.isEnabled():
            value = review.accounting_date.text().strip()
            if value and value != self._pending_date_default:
                dates = {item.row_id: value for item in items if item.kind == "card"}
        return propose_changes(
            items,
            review._change_capabilities,
            self.action.currentData(),
            purpose,
            category,
            pending_dates=dates,
            staged=self.staged,
        )

    def selection_changed(self, rows):
        proposed, blockers = self.propose(rows, self.review.purpose.currentData(), self.review.category.currentData())
        return bool(
            blockers
            or any(self.staged.get(key) != value for key, value in proposed.items())
            or self.reason.text().strip() != self._staged_reason
        )

    def update_stage_action(self):
        self.update_summary()

    def _present_staged_rows(self):
        review = self.review
        from parsetrail.gui.v2_cash_activity_review import PURPOSE_LABELS

        labels = category_labels((category.id, category.name, category.kind) for category in review.categories)
        details, changed = {}, set()
        for row in review.model.rows:
            selection = self.staged.get(row.row_id)
            if selection is None:
                continue
            capability = review._change_capabilities.get(row.row_id)
            allowed = capability is not None and (
                capability.can_return_to_review if selection.action == "needs_review" else capability.can_classify
            )
            if not allowed or selection.expected_entry_key != capability.entry_key:
                changed.add(row.row_id)
            details[row.row_id] = staged_choice(selection, labels, PURPOSE_LABELS) + (
                f"\nStaged; not saved. Action: {selection.action}.\nShared reason: {self.note()}\nSaved accounting dates are preserved."
            )
        review.model.set_staged(self.staged, details, changed)

    def update_summary(self, *_args):
        if self._updating:
            return
        self._updating = True
        try:
            self._update_form()
        finally:
            self._updating = False

    def _update_form(self):
        review = self.review
        rows = review.navigation.selected()
        usable = (
            not review.jobs.pending
            and review.basis is not None
            and review._change_snapshot is not None
            and review._profile_matches()
        )
        returning = self.action.currentData() == "needs_review"
        self.action.setEnabled(usable)
        review.purpose.setEnabled(usable and not returning)
        review.category.setEnabled(usable and not returning and review.purpose.currentData() not in {None, "transfer"})
        review.manage_categories_button.setEnabled(usable)
        review.action_button.hide()
        review.action_button.setEnabled(False)
        review.withdraw_button.hide()
        review.withdraw_button.setEnabled(False)
        blocked = [review._change_capabilities.get(row.row_id) for row in rows]
        if len(rows) == 1 and blocked[0] is not None and blocked[0].owning_workflow:
            review.action_button.setText("Open " + workflow_label(blocked[0].owning_workflow))
            review.action_button.setEnabled(usable)
            review.action_button.show()
        review.form.setRowVisible(review._legacy_reason, False)
        current = rows[0] if len(rows) == 1 else None
        if current is not None:
            review.source_context.setText(
                source_qualification(current)
                + (f" Source description: {current.description}." if current.description else "")
            )
        else:
            review.source_context.setText(
                " ".join(dict.fromkeys(source_qualification(row) for row in rows))
                if rows
                else "Select source rows to inspect their description provenance and account scope."
            )
        selected_ids = {row.row_id for row in rows}
        history = tuple(action for action in review.history if action.row_id in selected_ids) + tuple(
            action
            for action in getattr(review._snapshot, "pending_transfer_history", ())
            if action.row_id in selected_ids
        )
        history_text = "; ".join(
            f"{getattr(action, 'kind', getattr(action, 'action', 'review')).replace('_', ' ')} — {action.reason} ({action.created_at} UTC)"
            for action in history
        )
        review.history_details.setText("Retained interpretation history: " + history_text if history else "")
        saved = review.entries.get(current.entry_key) if current is not None and current.entry_key else None
        saved_zero = review._zero_review(current) if current is not None else None
        saved_transfer = review._pending_transfer(current) if current is not None else None
        saved_reason = (
            saved.reason
            if saved is not None
            else saved_zero.reason
            if saved_zero is not None
            else saved_transfer.review.reason
            if saved_transfer is not None
            else None
        )
        review.form.setRowVisible(review.saved_review_note, saved_reason is not None)
        if saved_reason is not None:
            from parsetrail.gui.v2_review_notes import user_review_note

            review.saved_review_note.setPlainText(user_review_note(saved_reason))
            review.saved_review_note.setToolTip(saved_reason)
            review.saved_review_note.setFixedHeight(2 * review.saved_review_note.fontMetrics().lineSpacing() + 12)
        self.show()
        self.reason.setEnabled(usable)
        review.decision_group.setTitle(f"Change {len(rows)} selected transactions" if rows else "Selected transactions")
        if hasattr(review, "accounting_date"):
            pending_cards = [
                row
                for row in rows
                if row.row_id in review._change_capabilities
                and review._change_capabilities[row.row_id].state == "pending"
                and review.review_kind == "card"
            ]
            review.form.setRowVisible(review.accounting_date, bool(rows))
            review.form.labelForField(review.accounting_date).setText(
                "Pending card date override" if pending_cards else "Saved dates"
            )
            review.accounting_date.setEnabled(
                usable and bool(pending_cards) and not returning and review.purpose.currentData() != "transfer"
            )
            review.accounting_date.setReadOnly(not bool(pending_cards))
            review.accounting_date.setPlaceholderText(
                "Optional YYYY-MM-DD" if pending_cards else "Each saved accounting date is preserved"
            )
        proposed, blockers = self.propose(rows, review.purpose.currentData(), review.category.currentData())
        purpose = review.purpose.currentData()
        review.transfer_source_date_button.setVisible(
            purpose == "transfer" and any("Use statement date for transfer" in message for message in blockers)
        )
        review.transfer_source_date_button.setEnabled(usable)
        if purpose in TARGET_ORDER and purpose != "transfer" and review.category.count() <= 1:
            kind = "expense" if purpose in {"expense", "expense_refund"} else "income"
            action_label = review.manage_categories_button.text().rstrip("…. ")
            blockers = [
                f"Create an {kind} category first using {action_label}."
                if message == "Choose a category for the complete selected set."
                else message
                for message in blockers
            ]
        issue = reason_issue(self.reason.text(), proposed.values(), review._change_capabilities)
        changed = (
            any(self.staged.get(key) != value for key, value in proposed.items())
            or self.reason.text().strip() != self._staged_reason
        )
        self.stage_button.setEnabled(bool(usable and rows and proposed and not blockers and not issue and changed))
        self.stage_button.setText(
            "Update staged" if rows and all(row.row_id in self.staged for row in rows) else "Stage selected"
        )
        self.preview_button.setEnabled(bool(usable and self.staged and self._staged_reason))
        self.remove_button.setEnabled(usable and any(row.row_id in self.staged for row in rows))
        self.clear_button.setEnabled(usable and bool(self.staged))
        self.remove_action.setEnabled(self.remove_button.isEnabled())
        self.clear_action.setEnabled(self.clear_button.isEnabled())
        self.options_button.setVisible(bool(self.staged))
        shown = {
            review.model.rows[
                review.navigation.proxy.mapToSource(review.navigation.proxy.index(position, 0)).row()
            ].row_id
            for position in range(review.navigation.proxy.rowCount())
        }
        hidden = len(self.staged.keys() - shown)
        self.setTitle(f"Statement review set · {len(self.staged)} staged · not saved")
        self.summary.setText(
            f"ALL {len(self.staged)} staged transactions included · {hidden} hidden by filters."
            + (
                " Reason changed; stage to apply it to ALL rows."
                if self.staged and self.reason.text().strip() != self._staged_reason
                else ""
            )
        )
        if blockers and rows:
            review.status.setText(
                f"Cannot stage {len(rows)} selected; none will be skipped. " + " · ".join(blockers[:2])
            )
        elif issue and rows:
            review.status.setText(issue)
        else:
            review.status.setText(
                "Stage the selected changes, then review the complete exact set. Saved dates are preserved."
            )
        for button in (self.stage_button, self.preview_button):
            set_field_state(button, "ready" if button.isEnabled() else "neutral")
        set_field_state(
            self.reason, "ready" if self.reason.text().strip() and not issue else "required" if rows else "optional"
        )
        self._present_staged_rows()

    def stage_selected(self):
        if not self.stage_button.isEnabled():
            return
        proposed, blockers = self.propose(
            self.review.navigation.selected(), self.review.purpose.currentData(), self.review.category.currentData()
        )
        if blockers or reason_issue(self.reason.text(), proposed.values(), self.review._change_capabilities):
            return
        self.staged.update(proposed)
        self._staged_reason = self.reason.text().strip()
        self.update_summary()

    def preview(self):
        review = self.review
        if not self.preview_button.isEnabled():
            return
        snapshot = review._change_snapshot
        review.jobs.submit(
            ("preview_changes",),
            StoreCommand(
                "preview_ordinary_changes",
                (tuple(self.staged.values()),),
                {
                    "reason": self.note(),
                    "expected_basis_sha256": snapshot.basis_sha256,
                    "expected_profile_sha256": snapshot.profile_sha256,
                    "preferences": snapshot.preferences,
                },
            ),
        )

    def show_preview(self, preview, **_unused):
        review = self.review
        from parsetrail.gui.v2_cash_activity_review import PURPOSE_LABELS

        labels = category_labels((category.id, category.name, category.kind) for category in review.categories)
        labels.update(
            {
                item.financial_account_id: item.financial_account
                for item in review._change_items.values()
                if item.financial_account_id
            }
        )
        if not confirm_changes(
            review, preview, review._change_items, labels, PURPOSE_LABELS, title="Confirm staged transaction changes"
        ):
            review.operation_status.setText("Confirmation canceled; nothing saved. Staged changes are retained.")
            review.operation_status.show()
            return
        if (
            not review._profile_matches()
            or preview.preferences != review._change_snapshot.preferences
            or {selection.row_id: selection for selection in preview.selections} != self.staged
            or preview.reason != self.note()
        ):
            QMessageBox.warning(
                review, "Staged choices changed", "Reload and review the current exact set before saving."
            )
            return
        review._change_pending_ids = frozenset(selection.row_id for selection in preview.selections)
        review._submit_review_write(
            StoreCommand("post_ordinary_changes", (preview,)),
            message=f"Saved {len(preview.effects)} transaction changes.",
            batch=True,
            initial=bool(preview.effects)
            and all(
                effect.selection.action == "classify"
                and (capability := review._change_capabilities.get(effect.selection.row_id)) is not None
                and capability.state == "pending"
                for effect in preview.effects
            ),
        )
