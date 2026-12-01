"""Synthetic correction states driven through actual Qt widget events.

Non-discovered filename is intentional: each exact node is run by the process
wrapper, without retries or changing garbage collection. Saved starting entries
are authored through the headless service only as isolated fixture setup.
"""

from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.categories import CategoryDialog
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
)

from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

from .ordinary_staging_helpers import choose_review_menu
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, activate, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_card_purchase_review import _chase_profile
from .test_liability_register_dialog import profile as register_profile
from .test_multirow_review import workspace_rows
from .test_review_cues import open_review

LONG_NOTE = ("Original saved review: matched source amount and merchant. " * 10)[:485] + " END SAVED NOTE"
assert len(LONG_NOTE) <= 500
TEA_NOTE = "Tea saved note,\nseparate entry"


def cash_workspace(tmp_path):
    workspace, evidence, raw = workspace_rows(tmp_path)
    rows = {
        row.description.text: row.model_copy(update={"row_id": source_observation_reference(evidence, row.row_id)})
        for row in evidence.payload.rows
    }
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:travel", "Travel", "expense")
        store.add_category_account("income:salary", "Salary", "income")
        store.add_category_account("income:other", "Other income", "income")
        store.post_reviewed_cash_category(rows["Coffee"].row_id, "expense:food", purpose="expense", reason=LONG_NOTE)
        store.post_reviewed_cash_category(rows["Tea"].row_id, "expense:food", purpose="expense", reason=TEA_NOTE)
        store.post_reviewed_cash_category(
            rows["Deposit"].row_id, "income:salary", purpose="income", reason="Unrelated income stays saved"
        )
        original = store.load_import(evidence.source_sha256)
    return workspace, evidence, raw, original


def settled(qtbot, window, view):
    qtbot.waitUntil(
        lambda: not view.review_pending and not window.inventory_pending and not window.profile_jobs.pending,
        timeout=20000,
    )


def pick(qtbot, view, description, modifier=Qt.NoModifier):
    activate(qtbot, view.table)
    proxy = view.navigation.proxy
    index = next(
        proxy.index(row, column)
        for row in range(proxy.rowCount())
        for column in range(proxy.columnCount())
        if description in str(proxy.data(proxy.index(row, column)) or "")
    )
    target = view.model.rows[proxy.mapToSource(index).row()].row_id
    before = {row.row_id for row in view.navigation.selected()}
    expected = before ^ {target} if modifier == Qt.ControlModifier else {target}
    # A partially visible tail row can have an indexAt() even when its center
    # lies outside the viewport. Center the actual click target and verify it.
    view.table.scrollTo(index, QAbstractItemView.PositionAtCenter)
    qtbot.waitUntil(
        lambda: (
            view.table.viewport().rect().contains(view.table.visualRect(index).center())
            and view.table.indexAt(view.table.visualRect(index).center()).row() == index.row()
        )
    )
    qtbot.mouseClick(view.table.viewport(), Qt.LeftButton, modifier, pos=view.table.visualRect(index).center())
    qtbot.waitUntil(lambda: not view.review_pending, timeout=20000)
    assert {row.row_id for row in view.navigation.selected()} == expected


def saved_row(qtbot, view, description):
    activate(qtbot, view)
    choose_combo(qtbot, view.navigation.status_filter, "all")
    pick(qtbot, view, description)


def blank(qtbot, field):
    enter_text(qtbot, field, "")
    qtbot.keyClick(field, Qt.Key_Backspace)
    assert field.text() == ""


def clear_staged(qtbot, view):
    if view.batch.staged:
        choose_review_menu(qtbot, view.batch.options_button, view.batch.options_menu, view.batch.clear_action)
    assert not view.batch.staged


def focus_with_tabs(qtbot, target, *, limit=30):
    for _ in range(limit):
        if target.hasFocus():
            return
        focused = QApplication.focusWidget()
        assert focused is not None
        qtbot.keyClick(focused, Qt.Key_Tab)
    pytest.fail(f"Keyboard traversal did not reach {target.accessibleName()}")


def assert_idle(view, note, *, staged_removal=False):
    assert "1 selected transaction" in view.decision_group.title()
    assert view.saved_review_note.isVisible() and view.saved_review_note.isReadOnly()
    assert view.saved_review_note.toPlainText() == note
    assert view.saved_review_note.accessibleName() == "Saved review note"
    assert view.saved_review_note.property("formState") == "readonly"
    assert view.reason is view.batch.reason and view.reason.text() == ""
    assert "new reason" in view.reason.placeholderText()
    assert view.batch.stage_button.isEnabled() == staged_removal
    if staged_removal:
        assert view.batch.stage_button.text() == "Remove 1 staged choice"
    assert not view.action_button.isEnabled() and not view.withdraw_button.isEnabled()
    assert view.status.property("formState") == ("ready" if staged_removal else "saved")
    assert ("Remove 1 staged choice" if staged_removal else "Nothing to stage") in view.status.text()
    assert "Saved notes kept" in view.status.text()
    assert view.reason.property("formState") == "neutral"


def decision(
    qtbot,
    window,
    view,
    *,
    accept,
    withdraw=False,
    artifacts=None,
    name="confirmation",
    before_confirm=None,
    refuse=False,
):
    if withdraw:
        choose_combo(qtbot, view.batch.action, "needs_review")
    new_note = view.reason.text()
    assert new_note.strip() and new_note.casefold() != "initial review"
    selected = {row.row_id for row in view.navigation.selected()}
    if view.batch.stage_button.isEnabled():
        qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert set(view.batch.staged) == selected
    assert view.batch.preview_button.isEnabled()
    frozen_staged = dict(view.batch.staged)
    commits_before = view.jobs.commit_count
    profile_before = view.jobs.profile
    modals = ModalSteps(qtbot)
    observed = []

    def respond(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        observed.append(text)
        assert f"Shared reason for all {len(selected)} rows: {new_note}" in text
        heading = " ".join(label.text() for label in dialog.findChildren(QLabel))
        assert "0 new entries" in heading if withdraw else "1 new entries" in heading
        if withdraw:
            assert "Proposed: Needs review" in text and "saved date preserved" in text
        if before_confirm is not None:
            before_confirm(dialog)
        if artifacts is not None:
            artifacts.capture(name, dialog)
        box = dialog.findChild(QDialogButtonBox)
        button = (
            next(button for button in box.buttons() if button.text() == "Confirm and save set")
            if accept
            else box.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    def acknowledge_refusal(dialog):
        assert view.jobs.profile == profile_before and view._profile_matches()
        if dialog.windowTitle() == "Review context changed":
            # Native reactivation can detect the external commit and queue a
            # fresh snapshot before this confirmed preview reaches the actor.
            assert (
                dialog.text() == "Wait for loading, or reopen this document in its current profile before confirming."
            )
        else:
            assert dialog.windowTitle() == "Review was not saved"
            assert "Saved facts may have changed" in dialog.text()
            refusal = dialog.text().strip().splitlines()[-1].split(":", 1)[0]
            assert refusal in {
                "profile_command_stale",
                "ordinary_change_profile_changed",
                "ordinary_change_entry_changed_since_selection",
                "source_interpretation_changed_since_selection",
            }
        qtbot.mouseClick(dialog.button(QMessageBox.Ok), Qt.LeftButton)

    steps = [(QDialog, respond)]
    if refuse:
        steps.append((QMessageBox, acknowledge_refusal))
    modals.arm(*steps)
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    settled(qtbot, window, view)
    assert observed
    if refuse:
        assert view.jobs.commit_count == commits_before
        assert view.batch.staged == frozen_staged
    return observed[0]


def check_source(workspace, evidence, original, *, entries, corrections):
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.load_import(evidence.source_sha256) == original
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (entries,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalCorrections").fetchone() == (corrections,)


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050x700", "1280x800"])
def test_cash_saved_note_context_and_new_reason(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, evidence, _raw, original = cash_workspace(tmp_path)
    window, view = open_review(qtbot, workspace, size=size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    saved_row(qtbot, view, "Coffee")
    assert_idle(view, LONG_NOTE)
    assert not view.has_unsaved_draft and view.batch.isVisible()
    assert (window.width(), window.height()) == size
    artifacts.capture("00-layout-before-row-capacity-check", window)
    assert view.table.viewport().height() >= 4 * view.table.verticalHeader().defaultSectionSize()
    artifacts.capture("01-saved-long-note-empty-new-reason", window)

    # Historical context stays selectable without becoming an authored reason.
    activate(qtbot, view.manage_categories_button)
    view.manage_categories_button.setFocus()
    focus_with_tabs(qtbot, view.saved_review_note)
    qtbot.keyClick(view.saved_review_note, Qt.Key_End, Qt.ControlModifier)
    assert view.saved_review_note.verticalScrollBar().maximum() > 0
    # Qt may retain trailing scroll padding below the final visible line.
    # Inspect the actual caret and final marker instead of that padding limit.
    end_cursor = view.saved_review_note.textCursor()
    assert end_cursor.atEnd()
    note_viewport = view.saved_review_note.viewport().rect()
    assert note_viewport.contains(view.saved_review_note.cursorRect(end_cursor))
    marker_cursor = QTextCursor(end_cursor)
    marker_cursor.movePosition(QTextCursor.Left, QTextCursor.MoveAnchor, len("END SAVED NOTE"))
    assert note_viewport.contains(view.saved_review_note.cursorRect(marker_cursor))
    qtbot.keyClick(view.saved_review_note, Qt.Key_A, Qt.ControlModifier)
    assert view.saved_review_note.textCursor().selectedText() == LONG_NOTE
    qtbot.keyClick(view.saved_review_note, Qt.Key_C, Qt.ControlModifier)
    assert QApplication.clipboard().text() == LONG_NOTE
    focus_with_tabs(qtbot, view.reason)
    assert not view.has_unsaved_draft

    # An explicitly authored identical saved note is allowed; only the standing
    # Initial Review default is forbidden for changing an already saved review.
    pick(qtbot, view, "Deposit")
    assert_idle(view, "Unrelated income stays saved")
    enter_text(qtbot, view.reason, "Unrelated income stays saved")
    choose_combo(qtbot, view.category, "income:other")
    assert view.has_unsaved_draft and view.batch.stage_button.isEnabled()
    choose_combo(qtbot, view.category, "income:salary")
    blank(qtbot, view.reason)
    pick(qtbot, view, "Coffee")
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled() and "does not authorize" in view.status.text()
    blank(qtbot, view.reason)
    assert view.reason.property("formState") == "required" and not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "New correction: this purchase belongs to Travel")
    assert view.batch.stage_button.isEnabled()
    assert view.saved_review_note.toPlainText() == LONG_NOTE
    text = decision(qtbot, window, view, accept=False, artifacts=artifacts, name="02-correction-cancel-confirmation")
    assert "Coffee" in text and "Food" in text and "Travel" in text and "$4.00" in text
    assert view.reason.text() == "New correction: this purchase belongs to Travel"
    assert view.category.currentData() == "expense:travel"
    artifacts.capture("03-cancel-retains-new-reason-and-saved-context", window)

    modals = ModalSteps(qtbot)
    modals.arm(
        (
            CategoryDialog,
            lambda dialog: qtbot.mouseClick(
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Close), Qt.LeftButton
            ),
        )
    )
    qtbot.mouseClick(view.manage_categories_button, Qt.LeftButton)
    modals.finish()
    settled(qtbot, window, view)
    assert view.reason.text() == "New correction: this purchase belongs to Travel"
    assert view.category.currentData() == "expense:travel"
    pick(qtbot, view, "Tea")
    assert_idle(view, TEA_NOTE)
    assert view.saved_review_note.height() >= 2 * view.saved_review_note.fontMetrics().lineSpacing()
    assert view.has_unsaved_draft
    pick(qtbot, view, "Coffee")
    assert view.reason.text() == "New correction: this purchase belongs to Travel"
    assert view.category.currentData() == "expense:travel"
    view.refresh_preserving_draft()
    settled(qtbot, window, view)
    assert view.reason.text() == "New correction: this purchase belongs to Travel"
    clear_staged(qtbot, view)
    choose_combo(qtbot, view.category, "expense:food")
    blank(qtbot, view.reason)
    assert_idle(view, LONG_NOTE)
    assert not view.has_unsaved_draft
    check_source(workspace, evidence, original, entries=3, corrections=0)


def test_cash_save_withdraw_and_unrelated_row_draft(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, evidence, _raw, original = cash_workspace(tmp_path)
    window, view = open_review(qtbot, workspace)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    saved_row(qtbot, view, "Snack")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Unrelated Snack draft must stay")
    pick(qtbot, view, "Coffee")
    assert_idle(view, LONG_NOTE)
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Correct Coffee category after checking source")
    decision(qtbot, window, view, accept=True)
    saved_row(qtbot, view, "Coffee")
    assert_idle(view, "Correct Coffee category after checking source")
    assert view.category.currentData() == "expense:travel" and view.has_unsaved_draft
    artifacts.capture("01-correction-saved-note-updated-new-reason-empty", window)
    check_source(workspace, evidence, original, entries=5, corrections=1)
    pick(qtbot, view, "Snack")
    assert view.reason.text() == "Unrelated Snack draft must stay"
    assert view.category.currentData() == "expense:food" and not view.saved_review_note.isVisible()
    pick(qtbot, view, "Coffee")
    assert_idle(view, "Correct Coffee category after checking source")
    view._withdraw()  # A stale direct activation cannot reuse the historical note.
    check_source(workspace, evidence, original, entries=5, corrections=1)
    choose_combo(qtbot, view.batch.action, "needs_review")
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Withdraw only Coffee after another source check")
    assert view.batch.stage_button.isEnabled()
    text = decision(qtbot, window, view, accept=False, withdraw=True, artifacts=artifacts, name="02-cancel-withdrawal")
    assert "2026-10-01" in text and "Travel: -$4.00" in text
    assert view.reason.text() == "Withdraw only Coffee after another source check"
    decision(qtbot, window, view, accept=True, withdraw=True)
    saved_row(qtbot, view, "Coffee")
    assert view._current().entry_key is None and view.reason.text() in {"", "Initial Review"}
    assert not view.saved_review_note.isVisible() and not view.withdraw_button.isEnabled()
    check_source(workspace, evidence, original, entries=6, corrections=1)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute(
            "SELECT reason FROM SourceInterpretationActions WHERE kind='withdraw'"
        ).fetchall() == [("Withdraw only Coffee after another source check",)]
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 300
        )
        assert (
            store.reviewed_category_summary(kind="income", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 1000
        )
    artifacts.capture("03-withdrawn-row-pending-unrelated-saved-and-draft-retained", window)
    pick(qtbot, view, "Snack")
    assert view.reason.text() == "Unrelated Snack draft must stay"


def test_stale_replacement_drops_only_the_old_entry_draft(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, evidence, _raw, original = cash_workspace(tmp_path)
    window, view = open_review(qtbot, workspace)
    saved_row(qtbot, view, "Tea")
    enter_text(qtbot, view.reason, "Retain this independent Tea explanation")
    pick(qtbot, view, "Coffee")
    old_key = view._current().entry_key
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Old Coffee draft must not follow external replacement")

    def external_replacement(_dialog):
        with ProfileStore.open(workspace.profile_path) as store:
            store.correct_reviewed_cash_category(old_key, "expense:travel", reason="External replacement saved note")

    decision(qtbot, window, view, accept=True, before_confirm=external_replacement, refuse=True)
    assert len(view.batch.staged) == 1
    assert next(iter(view.batch.staged.values())).expected_entry_key == old_key
    check_source(workspace, evidence, original, entries=5, corrections=1)
    view.refresh_preserving_draft()
    settled(qtbot, window, view)
    assert view._current().entry_key != old_key
    assert_idle(view, "External replacement saved note", staged_removal=True)
    assert view.category.currentData() == "expense:travel"
    clear_staged(qtbot, view)
    pick(qtbot, view, "Tea")
    assert view.reason.text() == "Retain this independent Tea explanation"
    blank(qtbot, view.reason)
    pick(qtbot, view, "Coffee")
    assert_idle(view, "External replacement saved note")
    assert not view.has_unsaved_draft
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-stale-entry-new-note-no-inherited-correction", window
    )
    check_source(workspace, evidence, original, entries=5, corrections=1)


def test_card_date_correction_requires_new_reason_and_preserves_date_policy(qtbot, qapp, tmp_path, journey_artifacts):
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    section = evidence.payload.accounts[0]
    with ProfileStore.open(path) as store:
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
        store.post_reviewed_card_purchase(
            source_observation_reference(evidence, section.rows[0].row_id),
            "expense:food",
            reason="Saved card date review",
            preferences=Preferences(),
            accounting_date=date(2026, 3, 17),
        )
        original = store.load_import(evidence.source_sha256)
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    window, view = open_review(qtbot, workspace)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    description = section.rows[0].description.text
    saved_row(qtbot, view, description)
    assert_idle(view, "Saved card date review")
    assert not view.has_unsaved_draft and not workspace.preferences().allow_assumed_posting_dates
    assert view.accounting_date.text() == "2026-03-17"
    assert view.accounting_date.isReadOnly() and not view.accounting_date.isEnabled()
    assert (window.width(), window.height()) == (1050, 700)
    artifacts.capture("00-layout-before-row-capacity-check", window)
    assert view.table.viewport().height() >= 3 * view.table.verticalHeader().defaultSectionSize()
    artifacts.capture("01-card-saved-note-and-date-neutral", window)
    view.manage_categories_button.setFocus()
    focus_with_tabs(qtbot, view.saved_review_note)
    focus_with_tabs(qtbot, view.reason)
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "New card category explanation; keep saved date")
    text = decision(qtbot, window, view, accept=False, artifacts=artifacts, name="02-card-saved-date-correction-cancel")
    assert "Accounting date: 2026-03-17" in text and "saved date preserved" in text
    decision(qtbot, window, view, accept=True)
    saved_row(qtbot, view, description)
    assert_idle(view, "New card category explanation; keep saved date")
    assert view.accounting_date.text() == "2026-03-17"
    check_source(workspace, evidence, original, entries=3, corrections=1)

    # Changing a saved date requires an explicit return and fresh date review.
    choose_combo(qtbot, view.batch.action, "needs_review")
    enter_text(qtbot, view.reason, "Return card purchase to review its accounting date")
    decision(qtbot, window, view, accept=True, withdraw=True)
    saved_row(qtbot, view, description)
    assert view._current().entry_key is None and not view.saved_review_note.isVisible()
    choose_combo(qtbot, view.batch.action, "classify")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.accounting_date, "2026-02-30")
    enter_text(qtbot, view.reason, "New card date explanation")
    assert not view.batch.stage_button.isEnabled() and view.accounting_date.property("formState") == "invalid"
    enter_text(qtbot, view.accounting_date, "2026-03-18")
    blank(qtbot, view.reason)
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "New card date explanation")
    text = decision(qtbot, window, view, accept=False, artifacts=artifacts, name="03-card-new-date-review-cancel")
    assert "Accounting date: 2026-03-18" in text
    assert view.reason.text() == "New card date explanation" and view.accounting_date.text() == "2026-03-18"
    decision(qtbot, window, view, accept=True)
    saved_row(qtbot, view, description)
    assert_idle(view, "New card date explanation")
    assert view.accounting_date.text() == "2026-03-18" and not view.has_unsaved_draft
    assert not workspace.preferences().allow_assumed_posting_dates
    check_source(workspace, evidence, original, entries=5, corrections=1)
    artifacts.capture("04-card-new-saved-note-empty-correction-reason", window)


def test_register_category_correction_keeps_fixed_date_and_new_reason(qtbot, qapp, tmp_path, journey_artifacts):
    case = next(case for case in family_sources() if case.definition_name == "yamaha-card-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    evidence = build_source_evidence(case.source, definition, suffix=case.suffix)
    path = tmp_path / "register.db"
    register_profile(path, (case.source, definition, evidence))
    charge = next(row for row in evidence.payload.accounts[0].rows if row.amount.minor < 0)
    with ProfileStore.open(path) as store:
        store.post_reviewed_register_category(
            source_observation_reference(evidence, charge.row_id),
            "expense:vehicle",
            purpose="expense",
            reason="Saved register review",
        )
        original = store.load_import(evidence.source_sha256)
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    window, _initial = open_review(qtbot, workspace)
    choose_combo(qtbot, window.review_document_selector, evidence.source_sha256)
    qtbot.waitUntil(lambda: window._review_widget.review_kind == "register", timeout=15000)
    view = window._review_widget
    settled(qtbot, window, view)
    saved_row(qtbot, view, charge.description.text)
    assert_idle(view, "Saved register review")
    fixed_date = view.accounting_date.text()
    assert view.accounting_date.isReadOnly() and not view.has_unsaved_draft
    choose_combo(qtbot, view.category, "expense:other")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "New register category explanation")
    text = decision(qtbot, window, view, accept=True)
    assert f"Accounting date: {fixed_date}" in text and "saved date preserved" in text
    saved_row(qtbot, view, charge.description.text)
    assert_idle(view, "New register category explanation")
    assert view.accounting_date.text() == fixed_date and view.accounting_date.isReadOnly()
    check_source(workspace, evidence, original, entries=3, corrections=1)
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-register-correction-note-with-fixed-date", window
    )
    repayment = next(row for row in evidence.payload.accounts[0].rows if row.amount.minor > 0)
    pick(qtbot, view, repayment.description.text)
    choose_combo(qtbot, view.purpose, "transfer")
    assert not view.saved_review_note.isVisible() and view.reason.text() in {"", "Initial Review"}
    assert not view.withdraw_button.isEnabled()
    check_source(workspace, evidence, original, entries=3, corrections=1)


def test_pending_and_multi_selection_keep_separate_notes(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, evidence, _raw, original = cash_workspace(tmp_path)
    window, view = open_review(qtbot, workspace)
    saved_row(qtbot, view, "Coffee")
    enter_text(qtbot, view.reason, "Coffee-only authored explanation")
    pick(qtbot, view, "Snack")
    assert not view.saved_review_note.isVisible() and view.reason.text() in {"", "Initial Review"}
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Independent pending review note")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged_note, staged_rows = view.batch.note(), dict(view.batch.staged)
    pick(qtbot, view, "Coffee", Qt.ControlModifier)
    assert len(view.navigation.selected()) == 2
    assert not view.saved_review_note.isVisible() and view.reason.text() == ""
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Independent common proposal for these selected rows")
    assert view.batch.stage_button.isEnabled()
    assert view.batch.note() == staged_note and view.batch.staged == staged_rows
    pick(qtbot, view, "Snack")
    assert view.reason.text() == "Independent pending review note" and view.category.currentData() == "expense:food"
    pick(qtbot, view, "Coffee")
    assert view.reason.text() == "Coffee-only authored explanation" and view.saved_review_note.isVisible()
    assert view.batch.note() == staged_note and view.batch.staged == staged_rows
    pick(qtbot, view, "Snack", Qt.ControlModifier)
    assert view.reason.text() == "Independent common proposal for these selected rows"
    assert view.category.currentData() == "expense:travel" and not view.saved_review_note.isVisible()
    assert view.batch.note() == staged_note and view.batch.staged == staged_rows
    check_source(workspace, evidence, original, entries=3, corrections=0)
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-row-and-common-reasons-survive-multi-return", window
    )
