"""One staging route shows exact captured choices and preserves local recovery."""

import gc
from datetime import date

import pytest
import shiboken6
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_review_columns import column_index
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit

from .ordinary_staging_helpers import choose_review_menu, review_reason
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, enter_text
from .test_v2_multirow_review import choices, select, workspace_rows
from .test_v2_review_cues import open_review


def marker(view, text):
    number = next(i for i, row in enumerate(view.model.rows) if row.description == text)
    return view.model.data(view.model.index(number, column_index(view.model, "review_choice")))


def journals(workspace):
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        return store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_captured_shared_reason_survives_selection_and_unsaved_saved_row_edits(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, evidence, _ = workspace_rows(tmp_path)
    coffee = next(row for row in evidence.payload.rows if row.description.text == "Coffee")
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:travel", "Travel", "expense")
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, coffee.row_id), "expense:food", reason="Original Coffee note"
        )
    window, view = open_review(qtbot, workspace, size=size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    select(qtbot, view, "Tea")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.batch.reason, "A: Shared acceptance reason")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged = dict(view.batch.staged)
    assert view.reason is view.batch.reason and view.reason.isVisible()
    choose_combo(qtbot, view.navigation.status_filter, "all")
    select(qtbot, view, "Coffee")
    assert view.saved_review_note.toPlainText() == "Original Coffee note"
    assert view.reason.text() == ""
    assert not view.batch.stage_button.isEnabled()
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "B: Correct only Coffee")
    assert view.batch.note() == "A: Shared acceptance reason" and view.batch.staged == staged
    artifacts.capture("01-correction-reason-separate-from-shared-review-set", window)
    select(qtbot, view, "Tea")
    assert view.reason.text() == "A: Shared acceptance reason"
    assert view.category.currentData() == "expense:food"
    enter_text(qtbot, view.batch.reason, "C: Unstaged Tea reason")
    select(qtbot, view, "Coffee")
    assert view.reason.text() == "B: Correct only Coffee"
    assert view.category.currentData() == "expense:travel"
    modals = ModalSteps(qtbot)

    def cancel(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert text.count("A: Shared acceptance reason") == 1
        assert "B: Correct only Coffee" not in text and "C: Unstaged" not in text
        assert "Tea" in text and "Coffee" not in text
        artifacts.capture("02-shared-reason-once-in-concise-exact-preview", dialog)
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton)

    modals.arm((QDialog, cancel))
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending)
    assert view.reason.text() == "B: Correct only Coffee"
    assert view.category.currentData() == "expense:travel"
    assert view.batch.note() == "A: Shared acceptance reason" and view.batch.staged == staged
    assert journals(workspace) == 1
    select(qtbot, view, "Tea")
    assert view.reason.text() == "C: Unstaged Tea reason" and view.category.currentData() == "expense:food"
    select(qtbot, view, "Coffee")
    assert view.reason.text() == "B: Correct only Coffee" and view.category.currentData() == "expense:travel"
    assert view.batch.note() == "A: Shared acceptance reason" and view.batch.staged == staged
    artifacts.capture("03-cancel-keeps-both-reason-scopes-and-prior-stages", window)


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_single_staging_route_visible_state_edit_remove_filter_cancel_and_exact_post(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, evidence, _ = workspace_rows(tmp_path)
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:travel", "Travel", "expense")
    window, view = open_review(qtbot, workspace, size=size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)
    transient_previews = []
    select(qtbot, view, "Coffee")
    choices(qtbot, view)
    assert view.batch.reason is view.reason
    assert view.batch.reason.isVisible() and view.reason.isVisible()
    assert view.batch.stage_button.isEnabled()
    assert not view.action_button.isVisible() and not view.action_button.isEnabled()
    choice_column = column_index(view.model, "review_choice")
    assert view.table.horizontalHeader().visualIndex(choice_column) == 3
    assert not view.table.isColumnHidden(choice_column)
    assert marker(view, "Coffee") == marker(view, "Tea") == "Not staged"
    view.action_button.setEnabled(True)  # Simulate a stale shortcut/control state.
    view._act()
    view._update_review_actions()
    assert journals(workspace) == 0  # A stale direct handler cannot bypass staging.
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert marker(view, "Coffee") == "Expense · Food · staged"
    assert marker(view, "Tea") == "Not staged"
    coffee = next(row for row in view.model.rows if row.description == "Coffee")
    index = view.model.index(view.model.rows.index(coffee), choice_column)
    assert view.model.data(index, Qt.BackgroundRole) is not None
    assert view.model.data(index, Qt.FontRole).bold()
    assert "Food" in view.model.data(index, Qt.ToolTipRole)
    artifacts.capture("01-one-staged-visible-next-to-unstaged", window)

    select(qtbot, view, "Tea")
    choices(qtbot, view)
    enter_text(qtbot, review_reason(view), "Checked both purchases against original")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    original_tea = next(value for value in view.batch.staged.values() if value.row_id != coffee.row_id)
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, review_reason(view), "An edited note which is not staged")
    assert marker(view, "Tea") == "Expense · Food · staged"
    assert "Reason changed; stage" in view.batch.summary.text() and view.batch.stage_button.isEnabled()
    assert view.batch.staged[original_tea.row_id].category_id == "expense:food"
    assert view.batch.note() == "Checked both purchases against original"
    artifacts.capture("02-current-edits-distinct-from-staged-proposals", window)

    def reject(dialog):
        transient_previews.append(dialog)
        details = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Tea" in details and "Coffee" in details
        assert "Food" in details and "Travel" not in details
        assert "Checked both purchases" in details and "An edited note" not in details
        artifacts.capture("03-cancel-exact-staged-preview", dialog)
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton)

    modals.arm((QDialog, reject))
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending)
    dismissed = transient_previews.pop()
    qtbot.waitUntil(lambda preview=dismissed: not shiboken6.isValid(preview))
    del dismissed
    gc.collect()  # Normal collection must be safe after dismissed modal teardown.
    assert len(view.batch.staged) == 2 and journals(workspace) == 0
    assert review_reason(view).text() == "An edited note which is not staged"
    choose_review_menu(qtbot, view.batch.options_button, view.batch.options_menu, view.batch.remove_action)
    assert set(view.batch.staged) == {coffee.row_id}
    assert marker(view, "Tea") == "Not staged"
    assert view.category.currentData() == "expense:travel"
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert marker(view, "Tea") == "Expense · Travel · staged"
    assert len(view.batch.staged) == 2
    enter_text(qtbot, view.navigation.search, "Coffee")
    assert "1 hidden" in view.batch.summary.text()
    assert not view.navigation.next_button.isEnabled()  # Every visible row is already staged.
    assert "all" in view.batch.summary.text().lower()
    artifacts.capture("04-hidden-stage-still-in-confirmation-scope", window)
    qtbot.keyClick(view.navigation.search, Qt.Key_A, Qt.ControlModifier)
    qtbot.keyClick(view.navigation.search, Qt.Key_Backspace)

    # An old Food draft must not label a newly captured Travel choice as changed.
    select(qtbot, view, "Coffee")
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, review_reason(view), "Restaged chosen category")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert marker(view, "Coffee") == "Expense · Travel · staged"
    select(qtbot, view, "Snack")
    choices(qtbot, view)
    note = review_reason(view).text()
    choose_review_menu(qtbot, view.batch.options_button, view.batch.options_menu, view.batch.clear_action)
    assert not view.batch.staged and marker(view, "Coffee") == "Not staged"
    assert review_reason(view).text() == note and view.category.currentData() == "expense:food"
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert len(view.batch.staged) == 1
    qtbot.mouseClick(view.navigation.next_button, Qt.LeftButton)
    assert view._current().description != "Snack"

    def accept(dialog):
        transient_previews.append(dialog)
        details = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Snack" in details and "Coffee" not in details and "Tea" not in details
        button = next(
            button for button in dialog.findChild(QDialogButtonBox).buttons() if button.text() == "Confirm and save set"
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, accept))
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending and not window.inventory_pending, timeout=15000)
    dismissed = transient_previews.pop()
    qtbot.waitUntil(lambda preview=dismissed: not shiboken6.isValid(preview))
    del dismissed
    gc.collect()
    assert not view.batch.staged and journals(workspace) == 1
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 100
        )
        assert store.load_import(evidence.source_sha256).evidence == evidence
    select(qtbot, view, "Coffee")
    assert marker(view, "Coffee") == "Not staged"
    view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    select(qtbot, view, "Snack")
    assert not view.action_button.isVisible() and view.batch.stage_button.isVisible()
    assert marker(view, "Snack").startswith("Reviewed")
    artifacts.capture("05-saved-review-separate-from-unstaged", window)


def test_common_staged_choices_restore_after_filter_preview_cancel_without_false_changes(
    qtbot, qapp, tmp_path, journey_artifacts
):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    window, view = open_review(qtbot, workspace)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    select(qtbot, view, "Coffee")
    select(qtbot, view, "Tea", Qt.ControlModifier)
    choices(qtbot, view)
    note = review_reason(view).text()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert marker(view, "Coffee") == marker(view, "Tea") == "Expense · Food · staged"
    enter_text(qtbot, view.navigation.search, "Deposit")
    assert "2 hidden" in view.batch.summary.text()
    modals = ModalSteps(qtbot)
    modals.arm(
        (
            QDialog,
            lambda dialog: qtbot.mouseClick(
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton
            ),
        )
    )
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending)
    enter_text(qtbot, view.navigation.search, "Tea")
    select(qtbot, view, "Tea")
    # The common proposal stays captured; an untouched individual editor does
    # not inherit its type/category or its authored note.
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert review_reason(view).text() == "Initial Review" and not view.batch.stage_button.isEnabled()
    assert view.batch.note() == note
    assert marker(view, "Coffee") == marker(view, "Tea") == "Expense · Food · staged"
    choose_review_menu(qtbot, view.batch.options_button, view.batch.options_menu, view.batch.remove_action)
    assert marker(view, "Tea") == "Not staged" and marker(view, "Coffee") == "Expense · Food · staged"
    assert "2 staged" not in view.operation_status.text()
    assert journals(workspace) == 0
    artifacts.capture("06-common-stage-filter-cancel-keeps-individual-editor-neutral", window)
    enter_text(qtbot, view.navigation.search, "Coffee")
    select(qtbot, view, "Coffee")
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert not view.batch.stage_button.isEnabled() and view.batch.note() == note
    choose_review_menu(qtbot, view.batch.options_button, view.batch.options_menu, view.batch.clear_action)
    assert not view.batch.staged and marker(view, "Coffee") == "Not staged"
    assert "2 staged" not in view.operation_status.text()
    assert view.category.currentData() is None and review_reason(view).text() == "Initial Review"

    enter_text(qtbot, view.navigation.search, "")
    qtbot.keyClick(view.navigation.search, Qt.Key_Backspace)
    select(qtbot, view, "Tea", Qt.ControlModifier)
    assert len(view.navigation.selected()) == 2
    assert view.purpose.currentData() == "expense" and view.category.currentData() == "expense:food"
    assert review_reason(view).text() == note and view.batch.stage_button.isEnabled()
    assert not view.batch.staged and journals(workspace) == 0
