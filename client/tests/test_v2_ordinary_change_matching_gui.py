"""Saved matches stay saved while explicit staging changes only the intended set."""

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_global_review import V2GlobalReview
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, enter_text
from .test_v2_asset_purchase_desktop import own_views as own_views
from .test_v2_multirow_review import workspace_rows
from .test_v2_ordinary_changes_gui import counts, select_ids
from .test_v2_review_note_ui import make_view
from .v2_job_wait import wait_for_jobs


def business_view(tmp_path, own_views, scope):
    current, evidence, raw = workspace_rows(tmp_path)
    coffee, tea, snack = (source_observation_reference(evidence, evidence.payload.rows[i].row_id) for i in (0, 2, 4))
    with V2ProfileStore.open(current.profile_path) as store:
        store.add_category_account("expense:business", "Business", "expense")
        business = store.post_reviewed_cash_category(coffee, "expense:business", reason="Original Business note")
        food = store.post_reviewed_cash_category(tea, "expense:food", reason="Original Food note")
    view = own_views(make_view(current, evidence, scope))
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    state = view.state if scope == "profile" else view.navigation.status_filter
    state.setCurrentIndex(state.findData("all"))
    return current, evidence, raw, view, (coffee, tea, snack), (business, food)


def panel_for(view):
    return view if isinstance(view, V2GlobalReview) else view.batch


def reload_view(view):
    (view.refresh if isinstance(view, V2GlobalReview) else view.refresh_preserving_draft)()
    wait_for_jobs(view)


def confirm_set(qtbot, dialog, *, accept=True):
    buttons = dialog.findChild(QDialogButtonBox)
    target = (
        next(button for button in buttons.buttons() if button.text() == "Confirm and save set")
        if accept
        else buttons.button(QDialogButtonBox.Cancel)
    )
    qtbot.mouseClick(target, Qt.LeftButton)


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_business_mixed_matches_cancel_reload_hidden_exact_save_and_repeated_noop(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope
):
    current, evidence, raw, view, identifiers, originals = business_view(tmp_path, own_views, scope)
    coffee, tea, snack = identifiers
    panel = panel_for(view)
    select_ids(view, identifiers)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:business")
    assert "2 changes will be staged; 1 already matches" in panel.stage_status.text()
    assert "Saved notes kept" in panel.stage_status.text() and not panel.stage_button.isEnabled()
    enter_text(qtbot, panel.reason, "All business expenses to their own category")
    assert panel.stage_button.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("01-changes-and-saved-match-before-stage", view)
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    staged = dict(panel.staged)
    assert set(staged) == {tea, snack} and coffee not in panel.staged
    assert staged[tea].expected_entry_key == originals[1]
    # A new category changes the basis; reload retains the exact explicit draft.
    with V2ProfileStore.open(current.profile_path) as store:
        store.add_category_account("expense:office", "Office supplies with a long recognizable name", "expense")
    reload_view(view)
    assert panel.staged == staged
    assert view.category.findData("expense:office") >= 0
    search = view.search if scope == "profile" else view.navigation.search
    search.setText("Deposit")
    assert "2 hidden" in panel.summary.text() and panel.staged == staged
    modals = ModalSteps(qtbot)

    def inspect(dialog, accept):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Tea" in text and "Snack" in text and "Coffee" not in text
        assert "Shared reason for all 2 rows" in text and "Original Business note" not in text
        artifacts.capture("03-exact-save" if accept else "02-canceled-exact-preview", dialog)
        confirm_set(qtbot, dialog, accept=accept)

    modals.arm((QDialog, lambda dialog: inspect(dialog, False)))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert panel.staged == staged and counts(current.profile_path) == (2, 0, 0)
    modals.arm((QDialog, lambda dialog: inspect(dialog, True)))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert not panel.staged and counts(current.profile_path) == (5, 1, 0)
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        entries = {entry.key: entry for entry in store._active_journal_entries()}
        assert originals[0] in entries and entries[originals[0]].reason == "Original Business note"
        assert store.load_import(evidence.source_sha256).source == raw
        snapshot = store.ordinary_change_snapshot(preferences=current.preferences())
        assert all(cap.category_id == "expense:business" for cap in snapshot.capabilities if cap.row_id in identifiers)
    search.clear()
    select_ids(view, identifiers)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:business")
    enter_text(qtbot, panel.reason, " ")
    assert "Nothing to stage; 3 already match" in panel.stage_status.text()
    assert not panel.stage_button.isEnabled() and not panel.preview_button.isEnabled()
    assert panel.reason.property("formState") == "neutral"
    panel.stage_button.click()
    panel.preview_button.click()
    assert counts(current.profile_path) == (5, 1, 0)
    artifacts.capture("04-repeated-saved-choice-keeps-notes-without-new-note", view)


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_explicit_matching_removal_preserves_unrelated_draft_and_shared_reason(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope
):
    current, _evidence, _raw, view, (coffee, _tea, snack), _originals = business_view(tmp_path, own_views, scope)
    panel = panel_for(view)
    select_ids(view, (coffee, snack))
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, panel.reason, "Existing correction and unrelated pending choice")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    staged, reason = dict(panel.staged), panel._staged_reason
    assert set(staged) == {coffee, snack}
    reload_view(view)
    assert panel.staged == staged and panel._staged_reason == reason
    select_ids(view, (coffee,))
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:business")
    enter_text(qtbot, panel.reason, " ")
    assert panel.stage_button.text() == "Remove 1 staged choice" and panel.stage_button.isEnabled()
    assert panel.reason.property("formState") == "neutral" and panel.staged == staged
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("01-explicit-removal-needs-no-financial-note", view)
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel.staged == {snack: staged[snack]} and panel._staged_reason == reason
    assert not panel.stage_button.isEnabled() and panel.preview_button.isEnabled()
    assert counts(current.profile_path) == (2, 0, 0)
    artifacts.capture("02-unrelated-draft-and-shared-reason-retained", view)


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("unrelated_correction", [False, True])
def test_pending_actual_changes_default_reason_considers_entire_resulting_staged_set(
    qtbot, tmp_path, own_views, scope, unrelated_correction
):
    current, _evidence, _raw, view, (coffee, tea, snack), _originals = business_view(tmp_path, own_views, scope)
    panel = panel_for(view)
    if unrelated_correction:
        select_ids(view, (tea,))
        choose_combo(qtbot, view.purpose, "expense")
        choose_combo(qtbot, view.category, "expense:business")
        enter_text(qtbot, panel.reason, "Existing saved correction reason")
        qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    select_ids(view, (coffee, snack))
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:business")
    expected_reason = "Existing saved correction reason" if unrelated_correction else "Initial Review"
    assert panel.reason.text() == expected_reason and panel.stage_button.isEnabled()
    assert "1 change will be staged; 1 already matches" in panel.stage_status.text()
    if unrelated_correction:
        enter_text(qtbot, panel.reason, "Initial Review")
        assert not panel.stage_button.isEnabled() and "does not authorize a correction" in panel.stage_status.text()
        assert panel._staged_reason == expected_reason
        enter_text(qtbot, panel.reason, expected_reason)
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert set(panel.staged) == ({tea, snack} if unrelated_correction else {snack})
    assert panel._staged_reason == expected_reason
    # A real headless preview accepts the full exact set and performs no DML.
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        frame = store.ordinary_change_snapshot(preferences=current.preferences())
        preview = store.preview_ordinary_changes(
            tuple(panel.staged.values()),
            reason=panel._staged_reason,
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=frame.preferences,
        )
        assert {effect.selection.row_id for effect in preview.effects} == set(panel.staged)
        assert store.connection.total_changes == 0


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("stale_head", [False, True])
def test_retained_legacy_refusal_requires_explicit_restage_after_reload(qtbot, tmp_path, own_views, scope, stale_head):
    current, _evidence, _raw, view, (coffee, tea, _snack), originals = business_view(tmp_path, own_views, scope)
    panel = panel_for(view)
    legacy = {
        identifier: OrdinaryChangeSelection(identifier, "classify", "expense", "expense:business", entry)
        for identifier, entry in zip((coffee, tea), originals, strict=True)
    }
    panel.staged.update(legacy)
    panel._staged_reason = "All business expenses to their own category"
    expected_tea = legacy[tea]
    before_counts = (2, 0, 0)
    error_code = "ordinary_change_no_change"
    if stale_head:
        with V2ProfileStore.open(current.profile_path) as store:
            store.add_category_account("expense:office", "Office supplies", "expense")
            current_tea_entry = store.correct_reviewed_cash_category(
                originals[1], "expense:office", reason="External saved correction"
            )
        reload_view(view)
        assert panel.staged == legacy
        expected_tea = OrdinaryChangeSelection(tea, "classify", "expense", "expense:business", current_tea_entry)
        before_counts = (4, 1, 0)
        error_code = "ordinary_change_entry_changed_since_selection"
    (view._update_staging if scope == "profile" else panel.update_summary)()
    modals = ModalSteps(qtbot)
    if scope == "statement":

        def refusal(dialog):
            assert "re-stage" in dialog.text() and error_code in dialog.text()
            qtbot.mouseClick(dialog.button(QMessageBox.Ok), Qt.LeftButton)

        modals.arm((QMessageBox, refusal))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    if scope == "statement":
        modals.finish()
    wait_for_jobs(view)
    status = view.status.text() if scope == "profile" else view.operation_status.text()
    assert "re-stage" in status and "Reload and retry" not in status
    assert panel.staged == legacy and counts(current.profile_path) == before_counts
    reload_view(view)
    assert panel.staged == legacy  # Reload neither prunes nor rebinds saved heads.
    select_ids(view, (coffee, tea))
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:business")
    enter_text(qtbot, panel.reason, "All business expenses to their own category")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel.staged == {tea: expected_tea}
    assert counts(current.profile_path) == before_counts
