"""Shared proposal widgets consume declared capabilities without inventing policy."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.ordinary_changes import OrdinaryChangeCapability, OrdinaryChangeSelection
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_review import ProfileReviewItem
from parsetrail.core.profile_store import CashActivityReviewRow, ProfileStore
from parsetrail.gui.cash_activity_review import _ReviewModel
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.global_review import ProfileReviewModel
from parsetrail.gui.ordinary_change_presentation import (
    KEEP_SAVED_TYPE,
    automatic_plan_reason,
    propose_changes,
    reason_issue,
    shared_targets,
)
from parsetrail.gui.review_columns import column_index
from PySide6.QtCore import Qt

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, enter_text
from .scoped_preferences_helpers import isolated_preferences


def item(identifier, *, saved=False):
    row = SimpleNamespace(
        row_id=identifier,
        description="Synthetic transaction " + identifier,
        entry_key="saved:" + identifier if saved else None,
        purpose="expense" if saved else None,
        status="Posted: Food" if saved else "Ready for purpose review",
        category_id="expense:food" if saved else None,
        amount_minor=-400,
        date="2026-01-01",
        date_provenance="observed",
        financial_account="Synthetic checking",
        tracking_scope="account_total",
    )
    return SimpleNamespace(row_id=identifier, description=row.description, row=row)


def capability(identifier, *, saved=False, targets=("expense", "income_adjustment", "transfer")):
    return OrdinaryChangeCapability(
        identifier,
        "reviewed" if saved else "pending",
        "expense" if saved else None,
        "expense:food" if saved else None,
        "saved:" + identifier if saved else None,
        date(2026, 1, 5) if saved else None,
        True,
        saved,
        allowed_purposes=targets,
    )


def test_mixed_selection_uses_core_declared_targets_and_never_infers_from_amount_sign():
    rows = (item("pending"), item("saved", saved=True))
    caps = {
        "pending": capability("pending", targets=("expense_refund",)),
        "saved": capability("saved", saved=True, targets=("expense_refund", "income")),
    }
    targets, keep = shared_targets(rows, caps)
    assert targets == ("expense_refund",) and not keep
    plan = propose_changes(rows, caps, "classify", "expense_refund", "expense:travel")
    proposed, blockers = plan.changed_selections, plan.blockers
    assert not blockers and set(proposed) == {"pending", "saved"}
    assert proposed["saved"].expected_entry_key == "saved:saved"
    assert proposed["pending"].expected_entry_key is None


def test_keep_each_saved_type_preserves_exact_preimages_and_excludes_date_overrides():
    rows = (item("first", saved=True), item("second", saved=True))
    caps = {row.row_id: capability(row.row_id, saved=True) for row in rows}
    caps["second"] = replace(caps["second"], purpose="expense_refund")
    assert shared_targets(rows, caps)[1]
    plan = propose_changes(
        rows,
        caps,
        "classify",
        KEEP_SAVED_TYPE,
        "expense:travel",
        pending_dates={"first": date(2026, 2, 1), "second": date(2026, 2, 2)},
    )
    proposed, blockers = plan.changed_selections, plan.blockers
    assert not blockers
    assert all(selection.purpose is None and selection.accounting_date is None for selection in proposed.values())
    assert {selection.expected_entry_key for selection in proposed.values()} == {"saved:first", "saved:second"}
    assert reason_issue("Initial Review", proposed.values(), caps)
    assert reason_issue("", proposed.values(), caps)
    # A freshly typed reason may have the same wording as historical notes.
    assert reason_issue("Reviewed the same receipt again", proposed.values(), caps) is None


@pytest.mark.parametrize("state", ["reviewed", "reviewed_zero", "pending_transfer"])
def test_automatically_cleared_default_still_explains_new_correction_reason(state):
    row = item("saved", saved=True)
    caps = {row.row_id: replace(capability(row.row_id, saved=True), state=state)}
    plan = propose_changes((row,), caps, "classify", "expense", "expense:travel")
    assert plan.changed_selections and not plan.blockers
    automatic = automatic_plan_reason(plan, caps, "Initial Review", edited=False)
    assert automatic == ""
    assert "new reason" in reason_issue(automatic, plan.changed_selections.values(), caps)
    assert reason_issue("Freshly authored correction explanation", plan.changed_selections.values(), caps) is None


@pytest.mark.parametrize("state", ["pending_transfer", "reviewed_zero"])
def test_saved_nonposting_decisions_never_receive_pending_date_override(state):
    row = item("saved-nonposting")
    cap = replace(capability(row.row_id), state=state, can_return_to_review=True)
    plan = propose_changes(
        (row,),
        {row.row_id: cap},
        "classify",
        "expense",
        "expense:food",
        pending_dates={row.row_id: date(2026, 2, 17)},
        staged={
            row.row_id: OrdinaryChangeSelection(
                row.row_id, "classify", "expense", "expense:food", accounting_date=date(2026, 2, 16)
            )
        },
    )
    proposed, blockers = plan.changed_selections, plan.blockers
    assert not blockers
    assert proposed[row.row_id].accounting_date is None
    assert reason_issue("Initial Review", proposed.values(), {row.row_id: cap})


def test_unsupported_or_already_pending_member_refuses_entire_proposed_selection_with_route():
    rows = (item("first", saved=True), item("owned", saved=True))
    caps = {
        "first": capability("first", saved=True),
        "owned": replace(
            capability("owned", saved=True),
            state="blocked",
            can_classify=False,
            can_return_to_review=False,
            reason="Linked loan payment",
            owning_workflow="loan",
        ),
    }
    plan = propose_changes(rows, caps, "classify", "expense", "expense:travel")
    assert not plan.changed_selections and "Open loan payment review" in plan.blockers[0]
    caps["owned"] = capability("owned")
    plan = propose_changes(rows, caps, "needs_review", None, None)
    assert not plan.changed_selections and plan.blockers


def test_mixed_business_plan_partitions_only_after_full_validation():
    rows = (item("matching", saved=True), item("changing", saved=True), item("pending"))
    caps = {row.row_id: capability(row.row_id, saved=row.row_id != "pending") for row in rows}
    caps["matching"] = replace(caps["matching"], category_id="expense:business")
    plan = propose_changes(rows, caps, "classify", "expense", "expense:business")
    assert not plan.blockers and plan.already_matching_ids == ("matching",)
    assert set(plan.changed_selections) == {"changing", "pending"}
    assert reason_issue("Initial Review", plan.changed_selections.values(), caps)
    pending_only = propose_changes((rows[0], rows[2]), caps, "classify", "expense", "expense:business")
    assert not reason_issue("Initial Review", pending_only.changed_selections.values(), caps)

    for blocked in (
        replace(caps["matching"], can_classify=False, reason="Unavailable"),
        replace(caps["matching"], allowed_purposes=("transfer",)),
    ):
        refused = propose_changes(rows, {**caps, "matching": blocked}, "classify", "expense", "expense:business")
        assert refused.blockers and not refused.changed_selections and not refused.already_matching_ids
    refused = propose_changes(
        rows, caps, "classify", "expense", "expense:business", pending_dates={"pending": "2026-1-2"}
    )
    assert refused.blockers and not refused.already_matching_ids
    assert not refused.changed_selections


@pytest.mark.parametrize(
    ("purpose", "destination", "fields", "state"),
    [
        ("expense", "expense:food", {}, "reviewed"),
        ("expense_refund", "expense:food", {}, "reviewed_zero"),
        ("transfer", None, {}, "pending_transfer"),
        ("asset_purchase", "asset:camera", {"asset_account_id": "asset:camera"}, "reviewed"),
        (
            "asset_purchase_return",
            "purchase:camera",
            {"asset_account_id": "asset:camera", "return_acquisition_id": "purchase:camera"},
            "reviewed",
        ),
    ],
)
def test_matching_uses_normalized_type_category_asset_and_return(purpose, destination, fields, state):
    row = item("saved", saved=True)
    cap = replace(
        capability("saved", saved=True, targets=(purpose,)),
        state=state,
        purpose=purpose,
        category_id=destination if purpose in {"expense", "expense_refund"} else None,
        **fields,
    )
    caps = {"saved": cap}
    plan = propose_changes((row,), caps, "classify", purpose, destination)
    assert not plan.blockers and plan.already_matching_ids == ("saved",) and not plan.changed_selections
    if state in {"reviewed", "reviewed_zero"}:
        keep = propose_changes((row,), caps, "classify", KEEP_SAVED_TYPE, destination)
        assert not keep.blockers and keep.already_matching_ids == ("saved",)
    if destination:
        changed = propose_changes((row,), caps, "classify", purpose, "different:destination")
        assert not changed.blockers and set(changed.changed_selections) == {"saved"}
    returned = propose_changes((row,), caps, "needs_review", None, None)
    assert not returned.blockers and set(returned.changed_selections) == {"saved"}


def test_category_match_does_not_hide_changed_type_or_pending_date_decision():
    row = item("saved", saved=True)
    caps = {"saved": capability("saved", saved=True, targets=("expense", "expense_refund"))}
    plan = propose_changes((row,), caps, "classify", "expense_refund", "expense:food")
    assert not plan.blockers and set(plan.changed_selections) == {"saved"} and not plan.already_matching_ids
    matching = propose_changes(
        (row,), caps, "classify", KEEP_SAVED_TYPE, "expense:food", pending_dates={"saved": "invalid"}
    )
    assert matching.already_matching_ids == ("saved",)  # Saved dates are preserved, never edited here.


def test_review_limit_applies_after_explicit_matching_removals_and_preserves_all_blockers():
    staged = {
        f"saved-{i}": OrdinaryChangeSelection(f"saved-{i}", "classify", "expense", "expense:travel", f"saved:saved-{i}")
        for i in range(2000)
    }
    rows = tuple(item(f"saved-{i}", saved=True) for i in range(500)) + tuple(item(f"new-{i}") for i in range(500))
    caps = {row.row_id: capability(row.row_id, saved=row.row_id.startswith("saved-")) for row in rows}
    plan = propose_changes(rows, caps, "classify", "expense", "expense:food", staged=staged)
    assert not plan.blockers and len(plan.already_matching_ids) == len(plan.changed_selections) == 500
    assert len(plan.resulting_selections(staged)) == 2000
    extra = item("one-too-many")
    refused = propose_changes(
        (*rows, extra),
        {**caps, extra.row_id: capability(extra.row_id)},
        "classify",
        "expense",
        "expense:food",
        staged=staged,
    )
    assert refused.blockers and "2,000" in refused.blockers[0]
    assert not refused.changed_selections and not refused.already_matching_ids
    assert len(staged) == 2000


def test_valid_reviewed_change_and_return_presentation_distinguish_stale_preimage(qapp):
    row = item("first", saved=True).row
    model = _ReviewModel((row,))
    assert model.thread() == qapp.thread()
    selection = OrdinaryChangeSelection("first", "classify", None, "expense:travel", "saved:first")
    try:
        model.set_staged({"first": selection}, {})
        assert (
            model.data(model.index(0, column_index(model, "review_choice")), Qt.DisplayRole)
            == "Change staged · not saved"
        )
        returned = replace(selection, action="needs_review", category_id=None)
        model.set_staged({"first": returned}, {})
        assert (
            model.data(model.index(0, column_index(model, "review_choice")), Qt.DisplayRole)
            == "Return to Needs review · staged"
        )
        model.set_staged({"first": replace(selection, expected_entry_key="older")}, {})
        assert "needs recheck" in model.data(model.index(0, column_index(model, "review_choice")), Qt.DisplayRole)
    finally:
        model.deleteLater()


def test_profile_state_exposes_unsaved_proposal_without_changing_authoritative_status(qapp):
    pending = ProfileReviewItem(
        "public-source",
        "cash",
        CashActivityReviewRow(
            "pending", "2026-01-01", "Synthetic pending", -400, "Checking", "Ready for purpose review"
        ),
        "cash",
    )
    saved = replace(pending, row=replace(pending.row, row_id="saved", entry_key="saved:entry", status="Posted: Food"))
    model = ProfileReviewModel()
    assert model.thread() == qapp.thread()
    model.capabilities = {"pending": capability("pending"), "saved": capability("saved", saved=True)}
    model.staged = {
        "pending": OrdinaryChangeSelection("pending", "classify", "expense", "expense:travel"),
        "saved": OrdinaryChangeSelection("saved", "classify", None, "expense:travel", "saved:entry"),
    }
    model.replace((pending, saved))
    try:
        assert model.data(model.index(0, 5), Qt.DisplayRole) == "Staged · not saved"
        assert model.data(model.index(1, 5), Qt.AccessibleTextRole) == "Change staged · not saved"
        model.staged["saved"] = replace(model.staged["saved"], action="needs_review", category_id=None)
        assert model.data(model.index(1, 5), Qt.DisplayRole) == "Return to Needs review · staged"
        model.staged["saved"] = replace(model.staged["saved"], expected_entry_key="stale")
        assert model.data(model.index(1, 5), Qt.DisplayRole) == "Staged · needs recheck"
        assert pending.status == "Ready for purpose review" and saved.status == "Posted: Food"
    finally:
        model.deleteLater()


@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
def test_manage_categories_exposes_custom_rename_and_fixed_builtin_without_opening_options(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    profile, preferences = tmp_path / "categories.db", tmp_path / "preferences.json"
    save_preferences(isolated_preferences(preferences), Preferences())
    with ProfileStore.create(profile) as store:
        store.add_category_account("expense:food", "Food", "expense")
    dialog = CategoryDialog(
        profile, selected_category_id="expense:food", preferences_paths=isolated_preferences(preferences)
    )
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.rename_name.isVisible() and dialog.rename_button.isVisible()
    assert not dialog.options.isVisible() and not dialog.rename_name.isReadOnly()
    enter_text(qtbot, dialog.rename_name, "Food and household supplies")
    assert dialog.rename_button.isEnabled()
    qtbot.mouseClick(dialog.rename_button, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.categories.currentItem().data(Qt.UserRole) == "expense:food"
    assert dialog.rename_name.text() == "Food and household supplies"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("custom-rename-visible-with-stable-identity", dialog)
    with ProfileStore.open(profile, read_only=True) as store:
        categories = {category.id: category.name for category in store.category_accounts()}
        assert categories["expense:food"] == "Food and household supplies"
        assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    builtin = next(
        dialog.categories.item(index)
        for index in range(dialog.categories.count())
        if dialog.categories.item(index).data(Qt.UserRole) == "builtin:loan-interest"
    )
    dialog.categories.setCurrentItem(builtin)
    wait_for_jobs(dialog)
    assert dialog.rename_name.isReadOnly() and not dialog.rename_button.isEnabled()
    assert "fixed" in dialog.rename_explanation.text() and dialog.rename_explanation.isVisible()
    artifacts.capture("fixed-builtin-explained-next-to-name", dialog)
    dialog.close()
