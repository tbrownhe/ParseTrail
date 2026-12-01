"""A possible-repeat block provides a contextual route without bypassing review."""

from dataclasses import replace

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.gui.source_overlap_review import SourceOverlapReview
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit

from .job_wait import wait_for_jobs
from .ordinary_staging_helpers import review_reason
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, close_dialog, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_multirow_review import choices, select, workspace_rows
from .test_review_cues import open_review
from .test_source_overlap import setup, source
from .test_wider_source_matching import decide, row


def blocked_recovery(view, reason):
    """The owning-workflow action can inspect a block; staging cannot bypass it."""
    capability = view._change_capabilities[view._current().row_id]
    assert capability.state == "blocked" and not capability.can_classify
    assert reason in view.status.text() and view.status.property("formState") == "blocked"
    assert "choose a purpose" not in view.status.text().lower()
    assert not view.batch.stage_button.isEnabled()
    assert view.purpose.currentData() is None and view.purpose.count() == 1
    assert view.action_button.isVisible() and view.action_button.isEnabled()
    assert view.action_button.text() == "Open possible repeats"
    return view.action_button


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
@pytest.mark.parametrize("decision", ["distinct", "supporting"])
def test_contextual_repeat_review_cancel_then_distinct_retains_staged_work(
    qtbot, qapp, tmp_path, journey_artifacts, size, decision
):
    workspace, original, raw = workspace_rows(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        other = source(store, "Second export of coffee")
    window, view = open_review(qtbot, workspace, size=size)
    choose_combo(qtbot, window.review_document_selector, original.source_sha256)
    qtbot.waitUntil(lambda: not window.inventory_pending and not window._review_widget.review_pending, timeout=15000)
    view = window._review_widget
    select(qtbot, view, "Tea")
    assert view._current().description == "Tea", view._current()
    assert view._current().status == "Ready for purpose review", view._current()
    choices(qtbot, view)
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged, note = dict(view.batch.staged), view.batch.note()
    select(qtbot, view, "Coffee")
    focused = view._current().row_id
    blocked_recovery(view, "Cross-source occurrence needs review")
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-blocked-direct-recovery-action", window)
    modals = ModalSteps(qtbot)

    def cancel(dialog):
        wait_for_jobs(dialog)
        pair = dialog._current()
        assert focused in {pair.left.row_id, pair.right.row_id}
        assert pair.state == "pending" and dialog.preview_left.isEnabled() and dialog.preview_right.isEnabled()
        dialog.resize(*size)
        artifacts.capture("02-focused-comparison-cancel", dialog)
        close_dialog(qtbot, dialog)

    modals.arm((SourceOverlapReview, cancel))
    qtbot.mouseClick(view.action_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending and not window.inventory_pending, timeout=15000)
    assert view._current().row_id == focused
    blocked_recovery(view, "Cross-source occurrence needs review")
    assert view.batch.staged == staged and view.batch.note() == note

    def review(dialog):
        wait_for_jobs(dialog)
        choice = "distinct"
        if decision == "supporting":
            choice = "retain_right" if dialog._current().left.row_id == focused else "retain_left"
        choose_combo(qtbot, dialog.decision, choice)
        enter_text(qtbot, review_reason(dialog), "Compared both originals and explicitly reviewed this relationship")
        qtbot.mouseClick(dialog.save_button, Qt.LeftButton)

    def confirm(dialog):
        assert "No source evidence or journal money is changed" in dialog.findChild(QPlainTextEdit).toPlainText()
        artifacts.capture("03-explicit-relationship-confirmation", dialog)
        buttons = dialog.findChild(QDialogButtonBox)
        button = next(button for button in buttons.buttons() if button.text() == "Confirm selected decisions")
        qtbot.mouseClick(button, Qt.LeftButton)

    def close_saved(dialog):
        wait_for_jobs(dialog)
        assert dialog.saved_changes
        close_dialog(qtbot, dialog)

    modals.arm(
        (SourceOverlapReview, review),
        (QDialog, confirm),
        (SourceOverlapReview, close_saved),
    )
    qtbot.mouseClick(view.action_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending and not window.inventory_pending, timeout=15000)
    assert view._current().row_id == focused
    assert view.batch.staged == staged and view.batch.note() == note
    if decision == "distinct":
        assert view.purpose.isEnabled() and not view.action_button.isVisible()
        assert view._change_capabilities[focused].can_classify
        choices(qtbot, view)
        assert view.batch.stage_button.isEnabled()
        artifacts.capture("04-same-row-eligible-prior-stage-retained", window)
    else:
        blocked_recovery(view, "Repeated supporting evidence; post the retained row")
        assert view.table.columnWidth(1) >= 140
        artifacts.capture("04-supporting-occurrence-stays-blocked-prior-stage-retained", window)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.load_import(original.source_sha256).source == raw
        assert store.load_import(original.source_sha256).evidence == original
        pair = store.source_overlap_pair(focused, row(other))
        if decision == "distinct":
            assert pair.state == "distinct"
        else:
            assert pair.state == "repeat" and pair.retained_row_id == row(other)
            assert store.cash_activity_review_rows(other.source_sha256)[0].status == "Ready for purpose review"
    if decision == "supporting":
        with ProfileStore.open(workspace.profile_path) as store:
            with pytest.raises(ProfileFormatError, match="source_overlap_review_required"):
                store.post_reviewed_cash_category(focused, "expense:food", reason="Attempt separate supporting post")
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_focus_follows_indirect_group_blocker_and_support_cannot_post(qtbot, tmp_path):
    profile = tmp_path / "groups.db"
    with ProfileStore.create(profile) as store:
        setup(store)
        first = source(store, "Root", source_date="10/01/2026")
        support = source(store, "Support", source_date="10/01/2026")
        outsider = source(store, "Outside", source_date="10/01/2026")
        a, b, c = map(row, (first, support, outsider))
        decide(store, a, c, "distinct")
        decide(store, a, b, retained=a)
    dialog = SourceOverlapReview(
        profile, focus_row_id=a, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    assert {dialog._current().left.row_id, dialog._current().right.row_id} == {b, c}
    assert dialog._current().state == "pending"
    with ProfileStore.open(profile) as store:
        decide(store, b, c, "distinct")
        assert store.source_overlap_posting_blocks((a, b, c)) == {
            b: "Repeated supporting evidence; post the retained row"
        }
        with pytest.raises(ProfileFormatError, match="source_overlap_review_required"):
            store.post_reviewed_cash_category(b, "expense:food", reason="Attempt separate supporting post")
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_capped_missing_focus_does_not_select_unrelated_pair(qtbot, tmp_path, monkeypatch):
    profile = tmp_path / "cap.db"
    with ProfileStore.create(profile) as store:
        setup(store)
        first = source(store, "One", count=2)
        source(store, "Two", count=2)
        full = store.source_overlap_inventory()
    first_refs = tuple(source_observation_reference(first, item.row_id) for item in first.payload.rows)
    focus = next(
        reference
        for reference in first_refs
        if reference not in {full.candidates[0].left.row_id, full.candidates[0].right.row_id}
    )
    assert any(focus in {pair.left.row_id, pair.right.row_id} for pair in full.candidates)
    read_inventory = ProfileStore.source_overlap_inventory

    def capped(store, **_kwargs):
        inventory = read_inventory(store)
        return replace(inventory, candidates=(inventory.candidates[0],), truncated=True)

    monkeypatch.setattr(ProfileStore, "source_overlap_inventory", capped)
    dialog = SourceOverlapReview(
        profile, focus_row_id=focus, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog._current() is None and not dialog.save_button.isEnabled()
    assert "does not clear its posting block" in dialog.summary.text()
    assert "Display limit reached" in dialog.summary.text()
