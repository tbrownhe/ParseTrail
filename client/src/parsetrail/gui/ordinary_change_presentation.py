"""Shared presentation of service-declared ordinary transaction changes.

These local proposals grant no write authority. The service validates the entire
set, dates, preimages and exact effects again for preview and confirmation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from datetime import date
from typing import TYPE_CHECKING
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

from parsetrail.core.builtin_categories import category_labels
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.gui.asset_purchase_choice import (
    ASSET_PURPOSES,
    asset_edit_target,
    asset_labels,
    create_asset_draft,
    destination_fields,
    populate_destinations,
    saved_destination,
)
from parsetrail.gui.asset_value_form import rate_text
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import set_field_state, set_status
from parsetrail.gui.gui_lifetime import exec_disposable

if TYPE_CHECKING:
    from parsetrail.core.ordinary_changes import OrdinaryChangeSelection

KEEP_SAVED_TYPE = "keep_saved_type"
INITIAL_REASON = "Initial Review"
TARGET_ORDER = (
    "expense",
    "asset_purchase",
    "expense_refund",
    "asset_purchase_return",
    "income",
    "income_adjustment",
    "transfer",
)


@dataclass(frozen=True)
class _Proposal:
    action: str = "classify"
    purpose: str | None = None
    category: str | None = None
    raw_date: str | None = None
    reason: str = INITIAL_REASON
    reason_edited: bool = False


@dataclass(frozen=True)
class OrdinaryChangePlan:
    """A validated local staging proposal, with saved matches kept separate."""

    changed_selections: dict[str, OrdinaryChangeSelection] = dataclass_field(default_factory=dict)
    already_matching_ids: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()

    def staged_removals(self, staged):
        return tuple(identifier for identifier in self.already_matching_ids if identifier in staged)

    def resulting_selections(self, staged):
        matching = frozenset(self.already_matching_ids)
        return {
            **{key: value for key, value in staged.items() if key not in matching},
            **self.changed_selections,
        }

    def changes_staging(self, staged, reason, staged_reason):
        return bool(
            self.staged_removals(staged)
            or any(staged.get(key) != value for key, value in self.changed_selections.items())
            or self.changed_selections
            and reason.strip() != staged_reason
        )


def automatic_plan_reason(plan, capabilities, reason, *, edited, staged=None, staged_reason=""):
    """Restore first-review defaults only for a complete, unedited proposal."""
    if edited or plan.blockers or not plan.changed_selections:
        return reason
    selections = plan.resulting_selections(staged or {}).values()
    if needs_new_reason(selections, capabilities):
        if reason.strip().casefold() == INITIAL_REASON.casefold() or not reason.strip():
            return (
                staged_reason
                if not needs_new_reason(plan.changed_selections.values(), capabilities)
                and not reason_issue(staged_reason, selections, capabilities)
                else ""
            )
        return reason
    return reason if reason.strip() else INITIAL_REASON


def change_refusal_guidance(error):
    if any(
        code in str(error) for code in ("ordinary_change_no_change", "ordinary_change_entry_changed_since_selection")
    ):
        return (
            "Saved review and staged choices differ. Remove choices that already match, or reload, "
            "select the affected rows and re-stage the intended changes before confirming. "
            "Your staged choices are retained."
        )
    return None


def workflow_label(route):
    return {
        "source_review": "statement review",
        "source_overlap": "possible repeats",
        "loan_activity": "loan activity",
        "loan": "loan payment review",
        "origination": "initial borrowing review",
        "resolution": "transfer details",
        "transfer": "transfer review",
        "settlement": "transfer details",
        "asset_event": "asset history",
    }.get(route, "related review")


def source_qualification(row):
    """Carry account-component and missing-description limits into saved consent."""
    from parsetrail.gui.review_navigation import tracking_scope_label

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
        keep = keep and capability is not None and capability.purpose not in ASSET_PURPOSES
    return tuple(value for value in TARGET_ORDER if value in (targets or ())), keep


def needs_new_reason(selections, capabilities):
    return any(
        selection.action == "needs_review"
        or (capabilities.get(selection.row_id) is not None and capabilities[selection.row_id].state != "pending")
        for selection in selections
    )


def reason_issue(reason, selections, capabilities):
    return review_note_issue(reason, correction=needs_new_reason(selections, capabilities))


def review_note_issue(reason, *, correction):
    if not reason.strip():
        return (
            "Enter a new reason for changing saved reviews before staging or confirming."
            if correction
            else "Enter a shared reason before staging or confirming."
        )
    if correction and reason.strip().casefold() == INITIAL_REASON.casefold():
        return "Enter a new reason for changing saved reviews; Initial Review does not authorize a correction."
    return None


def stage_guidance(
    *, selected, busy, current, blockers=(), note_issue=None, unchanged=False, plan=None, removal_count=0
):
    if busy:
        return "Stage unavailable while saved review is loading or saving. Your choices are retained."
    if not current:
        return "Reload saved review before staging. Your choices are retained."
    if not selected:
        return "Select transactions to stage a review choice."
    if blockers:
        return "Cannot stage: " + " · ".join(dict.fromkeys(blockers))
    summary = ""
    if plan is not None and plan.already_matching_ids:
        matching = len(plan.already_matching_ids)
        saved = f"{matching} already {'matches' if matching == 1 else 'match'} the saved review. Saved notes kept."
        count = len(plan.changed_selections)
        if not count:
            return (
                f"Remove {removal_count} staged {'choice' if removal_count == 1 else 'choices'}; " + saved
                if removal_count
                else "Nothing to stage; " + saved
            )
        summary = f"{count} {'change' if count == 1 else 'changes'} will be staged; " + saved + " "
    if note_issue:
        return summary + "Cannot stage: " + note_issue
    if unchanged:
        return (
            summary + "These choices and review note are already staged. Review the staged set to inspect and confirm."
        )
    return summary or "Ready to stage the selected choices and review note."


def propose_changes(
    rows, capabilities, action, purpose, category, *, pending_dates=None, staged=None, asset_drafts=None
):
    if not rows:
        return OrdinaryChangePlan()
    from parsetrail.core.ordinary_changes import OrdinaryChangeSelection

    pending_dates, staged = pending_dates or {}, staged or {}
    proposed, blockers = {}, []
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
            elif (
                getattr(item, "kind", None) == "register"
                and "requires_" in (detail or "")
                and not item.row.allowed_purposes
            ):
                detail = item.row.status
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
        resolved_purpose = capability.purpose if keep else purpose
        if resolved_purpose != "transfer" and category is None:
            blockers.append(
                "Choose an asset for the complete selected set."
                if purpose == "asset_purchase"
                else "Choose the original purchase for the return."
                if purpose == "asset_purchase_return"
                else "Choose a category for the complete selected set."
            )
            continue
        accounting_date = None
        if capability.state == "pending" and item.row.amount_minor != 0:
            accounting_date = pending_dates.get(item.row_id)
            if item.row_id not in pending_dates and item.row_id in staged:
                accounting_date = staged[item.row_id].accounting_date
            if isinstance(accounting_date, str):
                try:
                    raw_date = accounting_date
                    accounting_date = date.fromisoformat(raw_date)
                    if accounting_date.isoformat() != raw_date:
                        raise ValueError("noncanonical date")
                except ValueError:
                    blockers.append(f"{label}: enter a pending accounting date as YYYY-MM-DD.")
                    continue
        proposed[item.row_id] = OrdinaryChangeSelection(
            item.row_id,
            action,
            None if keep else purpose,
            None if resolved_purpose == "transfer" or resolved_purpose in ASSET_PURPOSES else category,
            capability.entry_key,
            accounting_date,
            **destination_fields(resolved_purpose, category, asset_drafts or {}),
        )
    # Validate the complete selection before partitioning: no incompatible row
    # may disappear behind an already-matching saved choice.
    if blockers:
        return OrdinaryChangePlan(blockers=tuple(dict.fromkeys(blockers)))
    matching = []
    for identifier, selection in tuple(proposed.items()):
        capability = capabilities[identifier]
        resolved_purpose = selection.purpose or capability.purpose
        asset_id = (
            selection.asset_account_id or capability.asset_account_id if resolved_purpose in ASSET_PURPOSES else None
        )
        if (
            selection.action == "classify"
            and capability.state != "pending"
            and (
                resolved_purpose,
                selection.category_id,
                asset_id,
                selection.return_acquisition_id,
            )
            == (
                capability.purpose,
                capability.category_id,
                capability.asset_account_id,
                capability.return_acquisition_id,
            )
        ):
            matching.append(identifier)
            del proposed[identifier]
    if len((staged.keys() - set(matching)) | proposed.keys()) > 2000:
        return OrdinaryChangePlan(
            blockers=("A review set supports at most 2,000 transactions. Prior staged choices are retained.",)
        )
    return OrdinaryChangePlan(proposed, tuple(matching))


def staged_choice(selection, labels, purpose_labels):
    if selection.action == "needs_review":
        return "Return to Needs review · staged"
    purpose = purpose_labels.get(
        selection.purpose, "Keep each saved type" if selection.purpose is None else selection.purpose
    )
    destination = (
        selection.asset_account_id
        if selection.purpose == "asset_purchase"
        else selection.return_acquisition_id
        if selection.purpose == "asset_purchase_return"
        else selection.category_id
    )
    return f"{purpose} · {labels.get(destination, destination or 'No category')} · staged"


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
            and category != saved_destination(capability)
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
    new_assets = {}
    for effect in preview.effects:
        selection = effect.selection
        if selection.new_asset_name is not None:
            new_assets[selection.asset_account_id] = selection
    for identifier, selection in new_assets.items():
        lines.append(f"New asset: {labels.get(identifier, selection.new_asset_name)}")
        point = selection.new_asset_valuation
        if point is None:
            lines.append("Independent value: Unknown. Annual change: Unknown (no dated value supplied).")
        else:
            lines.extend(
                (
                    f"Independent value as of {point.value_date}: {_money(point.amount_minor)} USD",
                    f"Annual change: {rate_text(point.annual_rate_basis_points)} · Valuation note: {point.reason}",
                )
            )
        lines.extend(("Purchase cost is separate from this independent value.", ""))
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
        if getattr(effect, "before_asset_account_id", None):
            before += " / " + labels.get(effect.before_asset_account_id, effect.before_asset_account_id)
        if getattr(effect, "after_asset_account_id", None):
            after += " / " + labels.get(
                effect.after_asset_account_id, effect.asset_name or effect.after_asset_account_id
            )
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
        if effect.after_purpose in ASSET_PURPOSES or effect.before_purpose in ASSET_PURPOSES:
            lines.append(
                "Asset purchases budget change: "
                + _money(effect.budget_effect_minor)
                + ". Recorded asset cost is separate from current value. No new borrowing or expense is inferred."
            )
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
        self.asset_drafts = {}
        self._updating = False
        self._selection_ids = ()
        # Raw text (including an explicit blank) belongs to its row, while the
        # common classification is an independent proposal. Neither is staged
        # until the user presses Stage/Update.
        self._row_forms = {}
        self._common_form = None
        self._common_ids = ()
        self._reason_edited = False
        self._pending_date_default = ""
        self.view_asset_button = QPushButton("Value / annual change…", review)
        self.view_asset_button.clicked.connect(self.view_asset)
        review.category_row.addWidget(self.view_asset_button)
        self.view_asset_button.hide()
        self.action = QComboBox()
        self.action.addItem("Set type / destination", "classify")
        self.action.addItem("Return to Needs review", "needs_review")
        self.action.setAccessibleName("Action for selected transactions")
        self.action.currentIndexChanged.connect(self.purpose_changed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(1)
        self.reason_label = QLabel("Shared reason for every staged transaction")
        self.reason = QLineEdit(INITIAL_REASON, self)
        self.reason.setMaxLength(410)
        self.reason.setAccessibleName("Shared transaction change reason")
        self.reason_label.setBuddy(self.reason)
        self.reason.textEdited.connect(self._note_edited)
        note = QHBoxLayout()
        note.addWidget(self.reason_label)
        note.addWidget(self.reason, 1)
        layout.addLayout(note)
        self.stage_status = QLabel(self)
        self.stage_status.setWordWrap(True)
        self.stage_status.setAccessibleName("Stage availability")
        layout.addWidget(self.stage_status)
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

    def _note_edited(self, _text):
        self._reason_edited = True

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

    def create_asset(self):
        if self.review.purpose.currentData() != "asset_purchase":
            return False
        identifier = create_asset_draft(self.review, self.asset_drafts)
        if identifier is not None:
            self.purpose_changed()
            self.review.category.setCurrentIndex(self.review.category.findData(identifier))
            self.update_summary()
        return True

    def view_asset(self):
        identifier = asset_edit_target(
            self.review.purpose.currentData(),
            self.review.category.currentData(),
            tuple(row.row_id for row in self.review.navigation.selected()),
            self.staged,
        )
        if identifier in self.asset_drafts:
            if (
                create_asset_draft(self.review, self.asset_drafts, identifier=identifier, staged=self.staged)
                is not None
            ):
                self.purpose_changed()
                self.review.category.setCurrentIndex(self.review.category.findData(identifier))
                self.update_summary()
            return
        workspace = getattr(self.review, "workspace", None)
        if workspace is None:
            return
        if self.review.purpose.currentData() == "asset_purchase_return":
            acquisition = next(
                (a for a in self.review._change_snapshot.acquisitions if a.acquisition_id == identifier), None
            )
            identifier = acquisition.asset_account_id if acquisition is not None else None
        if identifier not in {asset.id for asset in getattr(self.review._change_snapshot, "assets", ())}:
            return
        from parsetrail.gui.tangible_assets import TangibleAssets

        dialog = TangibleAssets(workspace, self.review)
        dialog.selected_account_id = identifier
        exec_disposable(dialog)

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

    def _form(self):
        review = self.review
        return _Proposal(
            self.action.currentData(),
            review.purpose.currentData(),
            review.category.currentData(),
            review.accounting_date.text() if hasattr(review, "accounting_date") else None,
            self.reason.text(),
            self._reason_edited,
        )

    def remember_form(self):
        if len(self._selection_ids) == 1:
            row_id = self._selection_ids[0]
            item = self.review._change_items.get(row_id)
            if item is not None:
                form = self._form()
                dirty = (
                    draft_changed(
                        (item,), self.review._change_capabilities, form.action, form.purpose, form.category, form.reason
                    )
                    or form.raw_date is not None
                    and form.raw_date != self._source_date(item)
                )
                self._row_forms[row_id] = (self.review._row_review_key(item.row), form, dirty)
        elif len(self._selection_ids) > 1:
            self._common_form = self._form()
            self._common_ids = self._selection_ids

    def reconcile_forms(self, rows):
        identities = {row.row_id: self.review._row_review_key(row) for row in rows}
        self._row_forms = {
            row_id: draft
            for row_id, draft in self._row_forms.items()
            if row_id in identities and draft[0] == identities[row_id]
        }

    def consume_forms(self, consumed):
        self.remember_form()
        self._row_forms = {row_id: draft for row_id, draft in self._row_forms.items() if row_id not in consumed}
        if self._common_ids and set(self._common_ids) <= consumed:
            self._common_form, self._common_ids = None, ()
        else:
            self._common_ids = tuple(row_id for row_id in self._common_ids if row_id not in consumed)
        if self._selection_ids and set(self._selection_ids) <= consumed:
            self._selection_ids = ()

    @property
    def has_drafts(self):
        self.remember_form()
        if self._common_form is not None:
            form = self._common_form
            if (
                form.action != "classify"
                or form.purpose is not None
                or form.category is not None
                or form.reason.strip() not in {"", INITIAL_REASON}
            ):
                return True
        # A failed read removes the admitted baseline, not the authored work.
        # Only successful reconcile_forms may invalidate retained row drafts.
        return any(draft[2] for draft in self._row_forms.values())

    def _source_date(self, item):
        capability = self.review._change_capabilities[item.row_id]
        return (
            str(capability.accounting_date)
            if capability.accounting_date
            else (self.review._posting_candidate(item.row) or "" if hasattr(self.review, "accounting_date") else "")
        )

    def raw_date(self, item):
        if self._selection_ids == (item.row_id,) and hasattr(self.review, "accounting_date"):
            return self.review.accounting_date.text().strip()
        if item.row_id in self._row_forms:
            return (self._row_forms[item.row_id][1].raw_date or "").strip()
        previous = self.staged.get(item.row_id)
        if previous is not None and previous.accounting_date is not None:
            return previous.accounting_date.isoformat()
        return self._source_date(item)

    def select_scope(self):
        review = self.review
        rows = self.selected_items()
        identifiers = tuple(item.row_id for item in rows)
        changed = identifiers != self._selection_ids
        if not changed:
            self.update_summary()
            return
        self.remember_form()
        self._selection_ids = identifiers
        review._in_multi = len(rows) > 1
        if not rows:
            self.update_summary()
            return
        if len(rows) > 1:
            proposal = self._common_form or _Proposal()
            if (
                not proposal.reason.strip()
                and not proposal.reason_edited
                and all(review._change_capabilities[item.row_id].state == "pending" for item in rows)
            ):
                proposal = replace(proposal, reason=INITIAL_REASON)
        else:
            item = rows[0]
            capability = review._change_capabilities[item.row_id]
            stored = self._row_forms.get(item.row_id)
            proposal = (
                stored[1]
                if stored is not None and stored[0] == review._row_review_key(item.row)
                else _Proposal(
                    purpose=capability.purpose,
                    category=saved_destination(capability),
                    raw_date=(
                        self.staged[item.row_id].accounting_date.isoformat()
                        if item.row_id in self.staged and self.staged[item.row_id].accounting_date is not None
                        else self._source_date(item)
                    ),
                    reason=INITIAL_REASON if capability.state == "pending" else "",
                )
            )
        targets, keep = shared_targets(rows, review._change_capabilities)
        self.action.blockSignals(True)
        self.action.setCurrentIndex(max(0, self.action.findData(proposal.action)))
        self.action.blockSignals(False)
        review.purpose.blockSignals(True)
        review.purpose.clear()
        review.purpose.addItem("Choose type", None)
        if keep:
            review.purpose.addItem("Keep each saved type", KEEP_SAVED_TYPE)
        from parsetrail.gui.cash_activity_review import PURPOSE_LABELS

        for target in targets:
            review.purpose.addItem(PURPOSE_LABELS[target], target)
        review.purpose.setCurrentIndex(max(0, review.purpose.findData(proposal.purpose)))
        review.purpose.blockSignals(False)
        saved = any(review._change_capabilities[item.row_id].state != "pending" for item in rows)
        self.reason.setText(proposal.reason)
        self._reason_edited = proposal.reason_edited
        if saved and self.reason.text().strip().casefold() == INITIAL_REASON.casefold():
            self.reason.clear()
            self._reason_edited = False
        self.reason.setPlaceholderText(
            "Enter a new reason for changing saved reviews" if saved else "Shared note for this exact set"
        )
        if changed and hasattr(review, "accounting_date"):
            pending = [item for item in rows if review._change_capabilities[item.row_id].state == "pending"]
            self._pending_date_default = (
                (getattr(pending[0].row, "posting_candidate", None) or "") if len(rows) == len(pending) == 1 else ""
            )
            review.accounting_date.setText((proposal.raw_date or "") if len(rows) == 1 else "")
        self.purpose_changed()
        review.category.setCurrentIndex(max(0, review.category.findData(proposal.category)))
        self.update_summary()

    def purpose_changed(self, *_args):
        review = self.review
        if not hasattr(review, "_change_capabilities"):
            return
        from parsetrail.gui.cash_activity_review import PURPOSE_KINDS

        previous = review.category.currentData()
        purpose = review.purpose.currentData()
        asset = purpose in ASSET_PURPOSES
        label = review.form.labelForField(review.category_row)
        if label is not None:
            label.setText(
                "Original purchase" if purpose == "asset_purchase_return" else "Asset" if asset else "Category"
            )
        review.category.setAccessibleName(
            "Original asset purchase"
            if purpose == "asset_purchase_return"
            else "Asset destination"
            if asset
            else "Category"
        )
        review.manage_categories_button.setText(
            "Create asset…" if purpose == "asset_purchase" else "Manage categories…"
        )
        review.manage_categories_button.setVisible(purpose != "asset_purchase_return")
        if asset:
            review.category.blockSignals(True)
            populate_destinations(review.category, review._change_snapshot, purpose, self.asset_drafts, previous)
            review.category.blockSignals(False)
            self.update_summary()
            return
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
            return OrdinaryChangePlan(blockers=("Reload the current transaction capabilities before staging.",))
        dates = {}
        review = self.review
        date_issues = []
        if self.action.currentData() == "classify":
            for item in items:
                if (
                    item.kind != "card"
                    or item.amount_minor == 0
                    or review._change_capabilities[item.row_id].state != "pending"
                ):
                    continue
                value = self.raw_date(item)
                source_date = self._source_date(item)
                label = item.description or "Description not printed"
                if value:
                    try:
                        if date.fromisoformat(value).isoformat() != value:
                            raise ValueError("noncanonical date")
                    except ValueError:
                        date_issues.append(
                            f"{label}: enter a pending accounting date as YYYY-MM-DD, or clear the override."
                        )
                        continue
                if purpose == "transfer" and value and value != source_date:
                    date_issues.append(
                        f"{label}: Transfer uses the statement date. Review dates individually and use "
                        "Use statement date for transfer to replace this override."
                    )
                elif (
                    purpose != "transfer"
                    and (not value or value == source_date)
                    and (
                        review._date_provenance(item.row) == "assumed"
                        and not review.review_preferences.allow_assumed_posting_dates
                    )
                ):
                    date_issues.append(
                        f"{label}: Enable best guess posting dates or enter a different accounting date as YYYY-MM-DD."
                    )
                # Membership, rather than truthiness, preserves an explicit
                # clear over a previous staged override.
                dates[item.row_id] = value if value and value != source_date else None
        if date_issues:
            return OrdinaryChangePlan(blockers=tuple(date_issues))
        return propose_changes(
            items,
            review._change_capabilities,
            self.action.currentData(),
            purpose,
            category,
            pending_dates=dates,
            staged=self.staged,
            asset_drafts=self.asset_drafts,
        )

    def selection_changed(self, rows):
        plan = self.propose(rows, self.review.purpose.currentData(), self.review.category.currentData())
        return bool(plan.blockers or plan.changes_staging(self.staged, self.reason.text(), self._staged_reason))

    def update_stage_action(self):
        self.update_summary()

    def _present_staged_rows(self):
        review = self.review
        from parsetrail.gui.cash_activity_review import PURPOSE_LABELS

        labels = category_labels((category.id, category.name, category.kind) for category in review.categories)
        labels.update(asset_labels(review._change_snapshot, self.asset_drafts))
        labels.update({a.acquisition_id: a.asset_name for a in getattr(review._change_snapshot, "acquisitions", ())})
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
        asset_target = asset_edit_target(
            review.purpose.currentData(),
            review.category.currentData(),
            tuple(row.row_id for row in rows),
            self.staged,
        )
        self.view_asset_button.setVisible(review.purpose.currentData() in ASSET_PURPOSES or asset_target is not None)
        self.view_asset_button.setEnabled(
            usable
            and asset_target is not None
            and (asset_target in self.asset_drafts or getattr(review, "workspace", None) is not None)
        )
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
            from parsetrail.gui.review_notes import user_review_note

            text = user_review_note(saved_reason)
            if review.saved_review_note.toPlainText() != text:
                review.saved_review_note.setPlainText(text)
            review.saved_review_note.setToolTip(saved_reason)
            review.saved_review_note.setFixedHeight(2 * review.saved_review_note.fontMetrics().lineSpacing() + 6)
        self.show()
        self.reason.setEnabled(usable)
        review.decision_group.setTitle(
            f"Change {len(rows)} selected transaction{'s' if len(rows) != 1 else ''}"
            if rows
            else "Selected transactions"
        )
        if hasattr(review, "accounting_date"):
            pending_cards = [
                row
                for row in rows
                if row.row_id in review._change_capabilities
                and review._change_capabilities[row.row_id].state == "pending"
                and review.review_kind == "card"
                and row.amount_minor != 0
            ]
            if hasattr(review, "assumed_dates"):
                review.assumed_dates.setVisible(bool(pending_cards) and not returning)
            review.form.setRowVisible(review.accounting_date, any(row.amount_minor != 0 for row in rows))
            review.form.labelForField(review.accounting_date).setText(
                "Dates (per row)" if len(rows) > 1 else "Pending card date override" if pending_cards else "Saved dates"
            )
            review.accounting_date.setEnabled(
                usable
                and len(rows) == len(pending_cards) == 1
                and not returning
                and review.purpose.currentData() != "transfer"
            )
            review.accounting_date.setReadOnly(len(rows) != 1 or not pending_cards)
            review.accounting_date.setPlaceholderText(
                "Each row keeps its own date"
                if len(rows) > 1
                else "Optional YYYY-MM-DD"
                if pending_cards
                else "Each saved accounting date is preserved"
            )
        plan = self.propose(rows, review.purpose.currentData(), review.category.currentData())
        proposed, blockers = plan.changed_selections, list(plan.blockers)
        purpose = review.purpose.currentData()
        review.form.setRowVisible(review.category_row, not returning and purpose != "transfer")
        review.transfer_source_date_button.setVisible(
            len(rows) == 1
            and purpose == "transfer"
            and any("Use statement date for transfer" in message for message in blockers)
        )
        review.transfer_source_date_button.setEnabled(usable)
        if purpose in TARGET_ORDER and purpose not in {"transfer", *ASSET_PURPOSES} and review.category.count() <= 1:
            kind = "expense" if purpose in {"expense", "expense_refund"} else "income"
            action_label = review.manage_categories_button.text().rstrip("…. ")
            blockers = [
                f"Create an {kind} category first using {action_label}."
                if message == "Choose a category for the complete selected set."
                else message
                for message in blockers
            ]
        automatic_reason = automatic_plan_reason(
            plan,
            review._change_capabilities,
            self.reason.text(),
            edited=self._reason_edited,
            staged=self.staged,
            staged_reason=self._staged_reason,
        )
        if automatic_reason != self.reason.text():
            self.reason.setText(automatic_reason)
        issue = (
            reason_issue(
                self.reason.text(), plan.resulting_selections(self.staged).values(), review._change_capabilities
            )
            if proposed
            else None
        )
        removals = plan.staged_removals(self.staged)
        changed = plan.changes_staging(self.staged, self.reason.text(), self._staged_reason)
        self.stage_button.setEnabled(bool(usable and rows and not blockers and not issue and changed))
        guidance = stage_guidance(
            selected=bool(rows),
            busy=review.jobs.pending,
            current=usable or review.jobs.pending,
            blockers=blockers[:2],
            note_issue=issue,
            unchanged=not changed,
            plan=plan,
            removal_count=len(removals),
        )
        self.stage_status.setText(guidance)
        self.stage_button.setToolTip(guidance)
        self.stage_button.setText(
            f"Remove {len(removals)} staged {'choice' if len(removals) == 1 else 'choices'}"
            if removals and not proposed
            else "Update staged"
            if rows and all(row.row_id in self.staged for row in rows)
            else "Stage selected"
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
        self.setTitle(f"Statement review set · {len(self.staged)} staged · not saved" if self.staged else "")
        self.summary.setVisible(bool(self.staged))
        self.summary.setText(
            f"ALL {len(self.staged)} staged transactions included · {hidden} hidden by filters."
            + (
                " Reason changed; stage to apply it to ALL rows."
                if proposed and self.staged and self.reason.text().strip() != self._staged_reason
                else ""
            )
        )
        if blockers and rows:
            choice_needed = purpose is None and all(
                capability is not None and capability.can_classify for capability in blocked
            )
            messages = blockers[:2]
            if len(rows) == 1:
                label = (rows[0].description or "Description not printed") + ": "
                messages = [message.removeprefix(label) for message in messages]
            set_status(
                review.status,
                "required" if choice_needed else "blocked",
                (f"Cannot stage {len(rows)} selected; none will be skipped. " if len(rows) > 1 else "Cannot stage: ")
                + " · ".join(messages),
            )
        elif issue and rows:
            set_status(review.status, "required", issue)
        else:
            set_status(
                review.status,
                "ready" if rows else "neutral",
                (
                    "Stage this transfer designation without posting money; matching and posting take place in Transfers."
                    if all(review._change_capabilities[row.row_id].state == "pending" for row in rows)
                    else "Stage this transfer designation. Confirmation shows reversals of saved classifications; matching and posting take place in Transfers."
                )
                if purpose == "transfer" and rows
                else "Stage the selected changes, then review the complete exact set. Saved dates are preserved.",
            )
        if hasattr(review, "accounting_date"):
            date_problem = next((message for message in blockers if "YYYY-MM-DD" in message), None)
            set_field_state(
                review.accounting_date,
                "required"
                if date_problem and "Enable best guess" in date_problem and len(rows) == 1
                else "invalid"
                if date_problem and len(rows) == 1
                else "saved"
                if len(rows) == 1 and review._change_capabilities[rows[0].row_id].state == "reviewed"
                else "readonly"
                if not review.accounting_date.isEnabled()
                else "ready",
                date_problem or "Each row keeps its own date; review dates individually.",
            )
            if len(rows) > 1:
                overrides = sum(
                    bool(self.raw_date(item)) and self.raw_date(item) != self._source_date(item)
                    for item in self.selected_items()
                    if item.kind == "card" and item.amount_minor != 0
                )
                review.status.setText(
                    review.status.text()
                    + f" Each row keeps its own date; {overrides} overrides retained. Review dates individually."
                )
        saved_unchanged = (
            len(rows) == 1
            and (capability := review._change_capabilities.get(rows[0].row_id)) is not None
            and capability.state in {"reviewed", "reviewed_zero", "pending_transfer"}
            and rows[0].row_id in plan.already_matching_ids
        )
        for field, valid in (
            (review.purpose, purpose is not None),
            (review.category, review.category.currentData() is not None),
        ):
            set_field_state(
                field,
                "readonly"
                if returning or field is review.category and purpose == "transfer"
                else "saved"
                if saved_unchanged
                else "ready"
                if valid
                else "required"
                if rows
                else "neutral",
            )
        for button in (self.stage_button, self.preview_button):
            set_field_state(button, "ready" if button.isEnabled() else "neutral")
        set_field_state(
            self.reason,
            "ready" if self.reason.text().strip() else "required" if proposed or blockers else "neutral",
            issue or "Saved notes are kept for already-matching reviews; this note applies only to staged changes.",
        )
        if plan.already_matching_ids and not blockers:
            set_status(review.status, "required" if issue else "ready" if changed else "saved", guidance)
        if not usable:
            loading = review.jobs.pending
            for field in (review.purpose, review.category):
                set_field_state(field, "loading" if loading else "blocked")
            set_status(
                review.status,
                "loading" if loading else "blocked",
                "Loading saved review; draft choices are kept. Wait before staging."
                if loading
                else "Reload saved review to enable staging; draft choices are kept.",
            )
        # The decision status already presents identical saved/no-op guidance.
        # Keep one visible copy rather than taking a row from the transaction
        # table; distinct staging guidance remains beside the Stage button.
        self.stage_status.setVisible(self.stage_status.text() != review.status.text())
        self._present_staged_rows()
        # Membership and review-set visibility can change the available table
        # space. Complete that layout before the next click is positioned.
        review.layout().activate()
        if review.window() is not review and review.window().layout() is not None:
            review.window().layout().activate()
            review.layout().activate()

    def stage_selected(self):
        if not self.stage_button.isEnabled():
            return
        plan = self.propose(
            self.review.navigation.selected(), self.review.purpose.currentData(), self.review.category.currentData()
        )
        proposed = plan.changed_selections
        if plan.blockers or (
            proposed
            and reason_issue(
                self.reason.text(), plan.resulting_selections(self.staged).values(), self.review._change_capabilities
            )
        ):
            return
        for identifier in plan.staged_removals(self.staged):
            del self.staged[identifier]
        self.staged.update(proposed)
        if proposed:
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
        from parsetrail.gui.cash_activity_review import PURPOSE_LABELS

        labels = category_labels((category.id, category.name, category.kind) for category in review.categories)
        labels.update(asset_labels(review._change_snapshot, self.asset_drafts))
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
