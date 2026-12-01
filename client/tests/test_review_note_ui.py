"""Review notes default only for first reviews and explain staging eligibility."""

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.global_review import GlobalReview
from PySide6.QtCore import Qt

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import select
from .test_asset_purchase_support_ui import post
from .test_multirow_review import workspace_rows


def clear_note(qtbot, field):
    enter_text(qtbot, field, " ")
    qtbot.keyClick(field, Qt.Key_A, Qt.ControlModifier)
    qtbot.keyClick(field, Qt.Key_Backspace)
    assert field.text() == ""


def make_view(current, evidence, scope):
    return (
        GlobalReview(current)
        if scope == "profile"
        else CashActivityReview(
            current.profile_path,
            evidence.source_sha256,
            workspace=current,
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )


def selection(view):
    return {
        item.row_id
        for item in (view.selected_items() if isinstance(view, GlobalReview) else view.navigation.selected())
    }


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_fresh_pending_group_does_not_inherit_automatically_blank_correction_note(qtbot, tmp_path, own_views, scope):
    current, evidence, _raw = workspace_rows(tmp_path)
    coffee, tea, snack = tuple(
        source_observation_reference(evidence, evidence.payload.rows[i].row_id) for i in (0, 2, 4)
    )
    with ProfileStore.open(current.profile_path) as store:
        post(store, [OrdinaryChangeSelection(coffee, "classify", "expense", "expense:food")])
    view = own_views(make_view(current, evidence, scope))
    view.show()
    wait_for_jobs(view)
    panel = view if scope == "profile" else view.batch
    if scope == "profile":
        view.state.setCurrentIndex(view.state.findData("all"))
    else:
        view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))

    def select_group(identifiers):
        if scope == "profile":
            view._select_ids(set(identifiers))
        else:
            view.navigation.select_ids(identifiers)
            panel.select_scope()
        assert selection(view) == set(identifiers)

    select_group((coffee, tea))
    assert panel.reason.text() == ""
    select_group((tea, snack))
    assert panel.reason.text() == "Initial Review"
    clear_note(qtbot, panel.reason)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    assert panel.reason.text() == "" and not panel.stage_button.isEnabled()
    assert panel.reason.property("formState") == "required" and "reason" in panel.stage_status.text()


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_pending_correction_pending_note_defaults_clear_color_and_staged_note(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope, size
):
    current, evidence, _raw = workspace_rows(tmp_path)
    coffee, tea, snack = tuple(
        source_observation_reference(evidence, evidence.payload.rows[i].row_id) for i in (0, 2, 4)
    )
    with ProfileStore.open(current.profile_path) as store:
        store.add_category_account("expense:other", "Other purchases", "expense")
        post(store, [OrdinaryChangeSelection(coffee, "classify", "expense", "expense:food")])
    view = own_views(make_view(current, evidence, scope))
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    panel = view if scope == "profile" else view.batch
    if scope == "profile":
        view.state.setCurrentIndex(view.state.findData("all"))
    else:
        view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    select(view, tea)
    assert panel.reason.text() == "Initial Review"
    assert panel.reason.property("formState") == "ready"
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    assert panel.stage_button.isEnabled()
    artifacts.capture("00-initial-review-default-ready-to-stage", view)
    clear_note(qtbot, panel.reason)
    assert not panel.stage_button.isEnabled()
    assert panel.reason.property("formState") == "required"
    assert "reason" in panel.stage_status.text() and panel.stage_status.text() == panel.stage_button.toolTip()
    artifacts.capture("01-cleared-note-explains-disabled-stage", view)
    if scope == "profile":
        view._filter()
    else:
        panel.select_scope()
    assert panel.reason.text() == "" and selection(view) == {tea}

    select(view, coffee)
    assert panel.reason.text() == ""
    # Statement selection restores the saved destination, so it is already a
    # complete matching proposal and needs no new note. Profile review starts
    # with an unchosen destination.
    assert panel.reason.property("formState") == ("neutral" if scope == "statement" else "required")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:other")
    enter_text(qtbot, panel.reason, "Initial Review")
    assert panel.reason.property("formState") == "ready"
    assert not panel.stage_button.isEnabled() and "does not authorize a correction" in panel.stage_status.text()
    if scope == "profile":
        view._filter()
    else:
        panel.select_scope()
    assert panel.reason.text() == "Initial Review" and not panel.stage_button.isEnabled()
    clear_note(qtbot, panel.reason)
    select(view, snack)
    assert panel.reason.text() == "Initial Review"
    assert panel.reason.property("formState") == "ready"
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, panel.reason, "Checked the printed purchase")
    assert panel.stage_button.isEnabled()
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    staged = dict(panel.staged)
    assert panel._staged_reason == "Checked the printed purchase"
    assert not panel.stage_button.isEnabled() and "already staged" in panel.stage_status.text()
    clear_note(qtbot, panel.reason)
    assert not panel.stage_button.isEnabled() and panel.preview_button.isEnabled()
    assert panel._staged_reason == "Checked the printed purchase" and panel.staged == staged
    if scope == "profile":
        view.queue_tabs.setCurrentIndex(view._queue_keys.index("receipts"))
        view.queue_tabs.setCurrentIndex(view._queue_keys.index("outlays"))
    else:
        view.refresh_preserving_draft()
        wait_for_jobs(view)
    assert panel.reason.text() == "" and selection(view) == {snack}
    assert panel._staged_reason == "Checked the printed purchase" and panel.staged == staged
    artifacts.capture("02-staged-note-retained-while-new-note-is-blank", view)
    enter_text(qtbot, panel.reason, "Rechecked the printed purchase")
    if scope == "profile":
        choose_combo(qtbot, view.purpose, "expense")
        choose_combo(qtbot, view.category, "expense:food")
    assert panel.stage_button.isEnabled()
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel._staged_reason == "Rechecked the printed purchase"
    assert not panel.stage_button.isEnabled()
    artifacts.capture("03-valid-note-green-and-set-already-staged", view)


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_stage_explanation_covers_selection_destination_loading_and_unchanged(qtbot, tmp_path, own_views, scope):
    current, evidence, _raw = workspace_rows(tmp_path)
    tea = source_observation_reference(evidence, evidence.payload.rows[2].row_id)
    view = own_views(make_view(current, evidence, scope))
    view.show()
    wait_for_jobs(view)
    panel = view if scope == "profile" else view.batch
    view.table.clearSelection()
    if scope == "statement":
        panel.select_scope()
    assert not panel.stage_button.isEnabled() and "Select transactions" in panel.stage_status.text()
    select(view, tea)
    choose_combo(qtbot, view.purpose, "expense")
    view.category.setCurrentIndex(0)
    assert not panel.stage_button.isEnabled() and "category" in panel.stage_status.text().lower()
    choose_combo(qtbot, view.category, "expense:food")
    assert panel.stage_button.isEnabled()
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert not panel.stage_button.isEnabled() and "already staged" in panel.stage_status.text()
    # Delay a real service read so the visible loading state can be asserted.
    from threading import Event

    entered, release = Event(), Event()
    original = ProfileStore.ordinary_change_snapshot

    def held_read(store, *args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(store, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ProfileStore, "ordinary_change_snapshot", held_read)
        (view.refresh if scope == "profile" else view.refresh_preserving_draft)()
        try:
            qtbot.waitUntil(entered.is_set)
            (view._update_actions if scope == "profile" else panel.update_summary)()
            assert not panel.stage_button.isEnabled() and "loading or saving" in panel.stage_status.text()
            assert panel.reason.property("formState") == "ready"
        finally:
            release.set()
        wait_for_jobs(view)
