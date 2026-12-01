"""Both visible review scopes confirm the same exact atomic ordinary edits."""

from datetime import date

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.global_review import GlobalReview
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, click_table_text, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_multirow_review import workspace_rows
from .test_ordinary_review_async import wait_until


def release_view(view):
    # A caller owning native deletion must first finish display writes, too.
    wait_until(view.columns.prepare_close, timeout=15)
    wait_until(lambda: not view.columns.presentation.pending, timeout=15)
    if isinstance(view, GlobalReview):
        view.staged.clear()
        assert view.shutdown()
    else:
        view.batch.staged.clear()
        view.reason.clear()
        assert view.request_cancel()


def select_ids(view, identifiers):
    if isinstance(view, GlobalReview):
        selection = view.table.selectionModel()
        selection.clearSelection()
        for index, node in enumerate(view.model.nodes):
            if node.row_id in identifiers:
                selection.select(view.model.index(index, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        assert {item.row_id for item in view.selected_items()} == set(identifiers)
    else:
        view.navigation.select_ids(identifiers)
        view.batch.select_scope()
        assert {row.row_id for row in view.navigation.selected()} == set(identifiers)


def counts(profile):
    with ProfileStore.open(profile, read_only=True) as store:
        return tuple(
            store.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("JournalEntries", "JournalCorrections", "SourceInterpretationActions")
        )


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
def test_mixed_saved_pending_retype_cancel_save_then_return_exact_set(
    qtbot, qapp, tmp_path, journey_artifacts, scope, size, monkeypatch
):
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, title, text: warnings.append((title, text)) or QMessageBox.Ok
    )
    workspace, evidence, raw = workspace_rows(tmp_path)
    coffee, _deposit, tea, _unbound, _snack = (
        row.model_copy(update={"row_id": source_observation_reference(evidence, row.row_id)})
        for row in evidence.payload.rows
    )
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("income:other", "Other receipts and adjustments", "income")
        original = store.post_reviewed_cash_category(coffee.row_id, "expense:food", reason="Original saved note")
    if scope == "statement":
        view = CashActivityReview(
            workspace.profile_path,
            evidence.source_sha256,
            workspace=workspace,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        )
    else:
        view = GlobalReview(workspace)
    qtbot.addWidget(view, before_close_func=release_view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    if scope == "profile":
        view.state.setCurrentIndex(view.state.findData("all"))
    else:
        view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    select_ids(view, (coffee.row_id, tea.row_id))
    panel = view.batch if scope == "statement" else view
    assert view.reason.text() == ""  # The old note/default never authorizes saved edits.
    choose_combo(qtbot, view.purpose, "income_adjustment")
    choose_combo(qtbot, view.category, "income:other")
    assert not panel.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Reviewed both descriptions against their original source")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    staged = dict(panel.staged)
    assert set(staged) == {coffee.row_id, tea.row_id}
    assert staged[coffee.row_id].expected_entry_key == original
    assert staged[coffee.row_id].accounting_date is None
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-mixed-saved-and-pending-staged", view)
    modals = ModalSteps(qtbot)

    def confirm(dialog, accept):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Coffee" in text and "Tea" in text and "Snack" not in text
        assert "Food" in text and "Other receipts and adjustments" in text
        assert "saved date preserved" in text and "2026-10-01" in text
        assert "Income adjustment" in text and "-$4.00" in text and "$4.00" in text
        artifacts.capture("03-confirm-exact-mixed-set" if accept else "02-cancel-exact-mixed-set", dialog)
        box = dialog.findChild(QDialogButtonBox)
        button = (
            next(button for button in box.buttons() if button.text() == "Confirm and save set")
            if accept
            else box.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, lambda dialog: confirm(dialog, False)))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert panel.staged == staged and counts(workspace.profile_path) == (1, 0, 0)
    modals.arm((QDialog, lambda dialog: confirm(dialog, True)))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert not panel.staged and counts(workspace.profile_path) == (4, 0, 1)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.load_import(evidence.source_sha256).source == raw
        income = store.reviewed_category_summary(kind="income", start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert income.total_minor == -700
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        position = next(
            row for row in store.account_positions(as_of=date(2026, 10, 31)).accounts if row.account_id == "cash"
        )
        assert position.recorded_debit_minor == -700 and position.position_debit_minor is None
    if scope == "profile":
        # Retyping changes the queue; explicitly choose its new queue.
        view.queue_tabs.setCurrentIndex(view._queue_keys.index("outlays"))
    select_ids(view, (coffee.row_id, tea.row_id))
    choose_combo(qtbot, panel.action, "needs_review")
    assert not panel.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Return these two classifications for another review")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert set(panel.staged) == {coffee.row_id, tea.row_id}

    def confirm_return(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert text.count("Proposed: Needs review") == 2
        assert "saved date preserved" in text
        artifacts.capture("04-return-exact-saved-set", dialog)
        box = dialog.findChild(QDialogButtonBox)
        qtbot.mouseClick(
            next(button for button in box.buttons() if button.text() == "Confirm and save set"), Qt.LeftButton
        )

    modals.arm((QDialog, confirm_return))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert not warnings
    assert counts(workspace.profile_path) == (6, 0, 3)
    assert not panel.staged
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        frame = store.ordinary_change_snapshot(preferences=workspace.preferences())
        capabilities = {cap.row_id: cap for cap in frame.capabilities}
        assert all(capabilities[row_id].state == "pending" for row_id in (coffee.row_id, tea.row_id))
        assert not store._active_journal_entries()
    artifacts.capture("05-returned-rows-remain-needing-review", view)
    release_view(view)


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_saved_set_keep_types_hidden_rows_refused_preview_rename_reload_and_retry(
    qtbot, qapp, tmp_path, journey_artifacts, scope
):
    workspace, evidence, raw = workspace_rows(tmp_path)
    coffee, _deposit, tea, _unbound, _snack = (
        row.model_copy(update={"row_id": source_observation_reference(evidence, row.row_id)})
        for row in evidence.payload.rows
    )
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:travel", "Travel", "expense")
        for row in (coffee, tea):
            store.post_reviewed_cash_category(row.row_id, "expense:food", reason="Saved source review")
    view = (
        CashActivityReview(
            workspace.profile_path,
            evidence.source_sha256,
            workspace=workspace,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        )
        if scope == "statement"
        else GlobalReview(workspace)
    )
    qtbot.addWidget(view, before_close_func=release_view)
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    panel = view.batch if scope == "statement" else view
    search = view.navigation.search if scope == "statement" else view.search
    state = view.navigation.status_filter if scope == "statement" else view.state
    state.setCurrentIndex(state.findData("all"))
    select_ids(view, (coffee.row_id, tea.row_id))
    choose_combo(qtbot, view.purpose, "keep_saved_type")
    choose_combo(qtbot, view.category, "expense:travel")
    enter_text(qtbot, view.reason, "Recheck both saved purchases as travel")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    staged = dict(panel.staged)
    search.setText("Deposit")
    assert "2 hidden" in panel.summary.text() and panel.staged == staged
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    modals = ModalSteps(qtbot)

    def stale_confirmation(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Coffee" in text and "Tea" in text and "Deposit" not in text
        assert text.count("Proposed: Expense / Travel") == 2
        # A real, external concurrent mutation invalidates this exact preview.
        with ProfileStore.open(workspace.profile_path) as store:
            store.rename_category_account("expense:travel", "Travel and accommodation")
        box = dialog.findChild(QDialogButtonBox)
        qtbot.mouseClick(
            next(button for button in box.buttons() if button.text() == "Confirm and save set"), Qt.LeftButton
        )

    def acknowledge_refusal(dialog):
        assert "changed" in dialog.text().lower() or "review" in dialog.text().lower()
        qtbot.mouseClick(dialog.button(QMessageBox.Ok), Qt.LeftButton)

    steps = [(QDialog, stale_confirmation)]
    if scope == "statement":
        steps.append((QMessageBox, acknowledge_refusal))
    modals.arm(*steps)
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert panel.staged == staged and counts(workspace.profile_path) == (2, 0, 0)
    if scope == "profile":
        view.refresh()
    else:
        view.refresh_preserving_draft()
    wait_for_jobs(view)
    assert panel.staged == staged and "2 hidden" in panel.summary.text()
    assert view.reason.text() == "Recheck both saved purchases as travel"
    artifacts.capture("01-refused-set-keeps-hidden-choices-and-authored-note", view)

    def retry(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert text.count("Proposed: Expense / Travel and accommodation") == 2
        assert text.count("saved date preserved") == 2
        artifacts.capture("02-new-preview-resolves-renamed-stable-category-id", dialog)
        box = dialog.findChild(QDialogButtonBox)
        qtbot.mouseClick(
            next(button for button in box.buttons() if button.text() == "Confirm and save set"), Qt.LeftButton
        )

    modals.arm((QDialog, retry))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert not panel.staged and counts(workspace.profile_path) == (6, 2, 0)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        total = store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert total.total_minor == 700
        assert store.load_import(evidence.source_sha256).source == raw
        frame = store.ordinary_change_snapshot(preferences=workspace.preferences())
        capabilities = {cap.row_id: cap for cap in frame.capabilities}
        assert all(capabilities[row_id].category_id == "expense:travel" for row_id in staged)
    release_view(view)


def test_statement_transient_reload_restores_exact_selection_focus_and_unstaged_draft(qtbot, tmp_path, monkeypatch):
    workspace, evidence, _raw = workspace_rows(tmp_path)
    view = CashActivityReview(
        workspace.profile_path,
        evidence.source_sha256,
        workspace=workspace,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    qtbot.addWidget(view, before_close_func=release_view)
    view.show()
    wait_for_jobs(view)
    identifiers = tuple(source_observation_reference(evidence, evidence.payload.rows[index].row_id) for index in (0, 2))
    select_ids(view, identifiers)
    focus = view.navigation.proxy.mapFromSource(view.model.index(2, 0))
    view.table.selectionModel().setCurrentIndex(focus, QItemSelectionModel.NoUpdate)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Legitimate unstaged draft retained across reload")
    original = ProfileStore.ordinary_change_snapshot
    calls = []

    def transient(store, *args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            raise ValueError("synthetic_transient_read_failure")
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "ordinary_change_snapshot", transient)
    view.refresh_preserving_draft()
    wait_for_jobs(view)
    assert view.basis is None and not view.batch.stage_button.isEnabled()
    assert "unavailable" in view.operation_status.text()
    assert counts(workspace.profile_path) == (0, 0, 0)
    view.refresh()
    wait_for_jobs(view)
    assert {row.row_id for row in view.navigation.selected()} == set(identifiers)
    assert view.table.currentIndex().row() == focus.row()
    assert view.purpose.currentData() == "expense" and view.category.currentData() == "expense:food"
    assert view.reason.text() == "Legitimate unstaged draft retained across reload"
    assert view.batch.stage_button.isEnabled() and not view.batch.staged
    assert counts(workspace.profile_path) == (0, 0, 0)
    release_view(view)


def test_failed_document_inventory_keeps_current_review_inspectable_and_retryable(qtbot, tmp_path, monkeypatch):
    from .test_review_cues import open_review

    workspace, evidence, _raw = workspace_rows(tmp_path)
    window, view = open_review(qtbot, workspace)
    click_table_text(qtbot, view.table, "Coffee")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Keep this authored choice while document inventory retries")
    original = ProfileStore.document_summaries

    def unavailable(*_args, **_kwargs):
        raise OSError("Synthetic document inventory failure")

    monkeypatch.setattr(ProfileStore, "document_summaries", unavailable)
    window.refresh(force=True, select_source=evidence.source_sha256)
    qtbot.waitUntil(lambda: not window.inventory_pending and not view.review_pending, timeout=15000)
    assert not window._document_summaries
    assert "unavailable" in window.inventory_status.text()
    assert view.isEnabled() and view.table.isEnabled() and view.has_unsaved_draft
    click_table_text(qtbot, view.table, "Tea")
    target = source_observation_reference(evidence, evidence.payload.rows[2].row_id)
    assert view.navigation.current().row_id == target
    monkeypatch.setattr(ProfileStore, "document_summaries", original)
    window.refresh(force=True, select_source=evidence.source_sha256)
    qtbot.waitUntil(lambda: not window.inventory_pending and not view.review_pending, timeout=15000)
    assert window._document_summaries and view.isEnabled()
    assert view.navigation.current().row_id == target and view.has_unsaved_draft
    assert counts(workspace.profile_path) == (0, 0, 0)
