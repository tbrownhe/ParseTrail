"""Shared proposal widgets consume declared capabilities without inventing policy."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.v2_ordinary_changes import OrdinaryChangeCapability, OrdinaryChangeSelection
from parsetrail.core.v2_preferences import V2Preferences, save_preferences
from parsetrail.core.v2_profile_review import ProfileReviewItem
from parsetrail.core.v2_profile_store import CashActivityReviewRow, V2ProfileStore
from parsetrail.gui.v2_cash_activity_review import _ReviewModel
from parsetrail.gui.v2_categories import V2CategoryDialog
from parsetrail.gui.v2_global_review import ProfileReviewModel
from parsetrail.gui.v2_ordinary_change_presentation import (
    KEEP_SAVED_TYPE,
    propose_changes,
    reason_issue,
    shared_targets,
)
from PySide6.QtCore import Qt

from .qt_journey_helpers import JourneyArtifacts, enter_text
from .v2_job_wait import wait_for_jobs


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
    proposed, blockers = propose_changes(rows, caps, "classify", "expense_refund", "expense:travel")
    assert not blockers and set(proposed) == {"pending", "saved"}
    assert proposed["saved"].expected_entry_key == "saved:saved"
    assert proposed["pending"].expected_entry_key is None


def test_keep_each_saved_type_preserves_exact_preimages_and_excludes_date_overrides():
    rows = (item("first", saved=True), item("second", saved=True))
    caps = {row.row_id: capability(row.row_id, saved=True) for row in rows}
    caps["second"] = replace(caps["second"], purpose="expense_refund")
    assert shared_targets(rows, caps)[1]
    proposed, blockers = propose_changes(
        rows,
        caps,
        "classify",
        KEEP_SAVED_TYPE,
        "expense:travel",
        pending_dates={"first": date(2026, 2, 1), "second": date(2026, 2, 2)},
    )
    assert not blockers
    assert all(selection.purpose is None and selection.accounting_date is None for selection in proposed.values())
    assert {selection.expected_entry_key for selection in proposed.values()} == {"saved:first", "saved:second"}
    assert reason_issue("Initial Review", proposed.values(), caps)
    assert reason_issue("", proposed.values(), caps)
    # A freshly typed reason may have the same wording as historical notes.
    assert reason_issue("Reviewed the same receipt again", proposed.values(), caps) is None


@pytest.mark.parametrize("state", ["pending_transfer", "reviewed_zero"])
def test_saved_nonposting_decisions_never_receive_pending_date_override(state):
    row = item("saved-nonposting")
    cap = replace(capability(row.row_id), state=state, can_return_to_review=True)
    proposal, blockers = propose_changes(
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
    assert not blockers
    assert proposal[row.row_id].accounting_date is None
    assert reason_issue("Initial Review", proposal.values(), {row.row_id: cap})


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
    proposed, blockers = propose_changes(rows, caps, "classify", "expense", "expense:travel")
    assert proposed == {} and "Open loan payment review" in blockers[0]
    caps["owned"] = capability("owned")
    proposed, blockers = propose_changes(rows, caps, "needs_review", None, None)
    assert proposed == {} and blockers


def test_valid_reviewed_change_and_return_presentation_distinguish_stale_preimage(qapp):
    row = item("first", saved=True).row
    model = _ReviewModel((row,))
    assert model.thread() == qapp.thread()
    selection = OrdinaryChangeSelection("first", "classify", None, "expense:travel", "saved:first")
    try:
        model.set_staged({"first": selection}, {})
        assert model.data(model.index(0, model.columnCount() - 1), Qt.DisplayRole) == "Change staged · not saved"
        returned = replace(selection, action="needs_review", category_id=None)
        model.set_staged({"first": returned}, {})
        assert model.data(model.index(0, model.columnCount() - 1), Qt.DisplayRole) == "Return to Needs review · staged"
        model.set_staged({"first": replace(selection, expected_entry_key="older")}, {})
        assert "needs recheck" in model.data(model.index(0, model.columnCount() - 1), Qt.DisplayRole)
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
    save_preferences(preferences, V2Preferences())
    with V2ProfileStore.create(profile) as store:
        store.add_category_account("expense:food", "Food", "expense")
    dialog = V2CategoryDialog(profile, selected_category_id="expense:food", preferences_path=preferences)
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
    with V2ProfileStore.open(profile, read_only=True) as store:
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
