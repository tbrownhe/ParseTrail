"""Cross-document discovery, visible grouping and one atomic reviewed set."""

from dataclasses import replace
from functools import partial
from weakref import ref

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.global_review import GlobalReview, _pending
from parsetrail.gui.review_notes import user_review_note
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QItemSelectionModel, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_card_purchase_review import _chase_profile
from .test_document_browser import wait_for_inventory
from .test_multirow_review import workspace_rows
from .test_ordinary_review_async import DEFINITION


def historical_workspace(tmp_path):
    workspace, first, raw = workspace_rows(tmp_path)
    other = raw.replace(b"10/", b"09/").replace(b"Checking A", b"Checking B").replace(b"Tea", b"Coffee refund")
    evidence = build_source_evidence(other, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(other, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash:second", "Travel checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking B", "opaque", "cash:second")
    return workspace, first, evidence


def choose(view, rows):
    selection = view.table.selectionModel()
    selection.clearSelection()
    for index in rows:
        selection.select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)


def _acknowledge_teardown_discard(qtbot, owner_ref, remaining):
    owner = owner_ref()
    if owner is None or not isValid(owner):
        return
    modal = QApplication.activeModalWidget()
    prompts = {
        (
            "Leave this review?",
            "Discard the staged or edited review choices? Saved entries and source evidence remain available.",
        ),
        (
            "Leave pending transaction review?",
            "Discard this staged review set? Saved decisions and original documents remain available.",
        ),
    }
    if (
        isinstance(modal, QMessageBox)
        and modal.parentWidget() is owner
        and (modal.windowTitle(), modal.text()) in prompts
        and modal.button(QMessageBox.Yes) is not None
    ):
        if remaining > 1:
            QTimer.singleShot(0, owner, partial(_acknowledge_teardown_discard, qtbot, owner_ref, remaining - 1))
        qtbot.mouseClick(modal.button(QMessageBox.Yes), Qt.LeftButton)


def _prepare_window_teardown(qtbot, window):
    """Discard only owned test drafts after assertions, including failed ones."""
    QTimer.singleShot(0, window, partial(_acknowledge_teardown_discard, qtbot, ref(window), 2))


@pytest.mark.parametrize("size", [(900, 672), (1050, 700), (1280, 800)], ids=["900", "1050", "1280"])
def test_profile_wide_group_exclusion_hidden_staging_cancel_then_atomic_save(
    qtbot, qapp, tmp_path, journey_artifacts, size, monkeypatch
):
    workspace, first, second = historical_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda owned: _prepare_window_teardown(qtbot, owned))
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    assert view is not None and window.review_tabs.currentIndex() == 0
    wait_for_jobs(view)
    assert window.width() == size[0]
    actual_reads, snapshot_requests = [], []
    original_read = ProfileStore.ordinary_change_snapshot
    original_submit = view.jobs.submit

    def read(store, *args, **kwargs):
        actual_reads.append(1)
        return original_read(store, *args, **kwargs)

    def submit(key, *args, **kwargs):
        if isinstance(key, tuple) and key[0] == "snapshot":
            snapshot_requests.append(1)
        return original_submit(key, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "ordinary_change_snapshot", read)
    monkeypatch.setattr(view.jobs, "submit", submit)
    assert {item.source_sha256 for item in view.snapshot.rows} == {first.source_sha256, second.source_sha256}
    view.search.setText("Coffee")
    choose(view, (view.model.index(0, 0),))
    chosen = {item.row_id for item in view.selected_items()}
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    assert {item.row_id for item in view.selected_items()} == chosen
    assert view.purpose.currentData() == "expense" and view.category.currentData() == "expense:food"
    group = next(view.model.index(i, 0) for i, node in enumerate(view.model.nodes) if node.name == "Coffee")
    view._group_clicked(group)
    assert len(view.selected_items()) == 2
    assert view.model.data(group.siblingAtColumn(2)) == "-$8.00 total"
    assert view.table.columnWidth(1) >= 180
    # Grouping is only a selection aid: exclude one member, stage another, then
    # add it back explicitly. The different refund description remains separate.
    child = view.model.index(0, 0, group)
    view.table.selectionModel().select(child, QItemSelectionModel.Deselect | QItemSelectionModel.Rows)
    assert len(view.selected_items()) == 1
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    qtbot.mouseClick(view.stage_button, Qt.LeftButton)
    assert len(view.staged) == 1
    view.table.selectionModel().select(child, QItemSelectionModel.Select | QItemSelectionModel.Rows)
    qtbot.mouseClick(view.stage_button, Qt.LeftButton)
    assert len(view.staged) == 2 and not view.stage_button.isEnabled()
    assert not any("refund" in view._items[key].description for key in view.staged)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-cross-document-description-set", window)
    staged = dict(view.staged)
    view.search.setText("Deposit")
    assert view.staged == staged and "2 hidden" in view.summary.text()
    artifacts.capture("02-hidden-staged-set", window)
    modals = ModalSteps(qtbot)

    def preview(dialog, accept):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Everyday checking" in text and "Travel checking" in text
        assert "Coffee refund" not in text and "Exact financial effects" in text
        artifacts.capture("04-confirm-set" if accept else "03-cancel-set", dialog)
        box = dialog.findChild(QDialogButtonBox)
        button = (
            next(button for button in box.buttons() if button.text() == "Confirm and save set")
            if accept
            else box.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, lambda dialog: preview(dialog, False)))
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert view.staged == staged
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    modals.arm((QDialog, lambda dialog: preview(dialog, True)))
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert len(actual_reads) == 1, (len(snapshot_requests), len(actual_reads))
    assert not view.staged
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 2
    view.search.clear()
    view.descriptions.setCurrentIndex(view.descriptions.findData("ungrouped"))
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    assert view.model.rowCount() == 2
    for position in range(view.model.rowCount()):
        assert view.model.data(view.model.index(position, 5)) == "Posted"
        assert "Expense" in view.model.data(view.model.index(position, 6))
        assert "Food" in view.model.data(view.model.index(position, 6))
    artifacts.capture("05-saved-categories-in-reviewed-queue", window)
    actual_reads.clear()
    snapshot_requests.clear()
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:new", "New external category", "expense")
    window.refresh()
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert len(actual_reads) == 1, (len(snapshot_requests), len(actual_reads))
    assert any(category.id == "expense:new" for category in view.snapshot.categories)
    assert window.close()


def test_filters_sort_group_and_owner_rows_use_loaded_presentation_without_reads(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    original = view.snapshot
    blocked = replace(original.rows[0], owner=object())
    repeat = replace(
        original.rows[1],
        row=replace(original.rows[1].row, status="Repeated supporting evidence; post the retained row"),
    )
    zero = replace(original.rows[2], row=replace(original.rows[2].row, status="Reviewed zero amount"))
    assert not _pending(blocked) and not _pending(repeat) and not _pending(zero)

    def unexpected(*_args, **_kwargs):
        raise AssertionError("Presentation action must not start another database read")

    monkeypatch.setattr(view.jobs, "submit", unexpected)
    view.search.setText("Coffee")
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    view.account.setCurrentIndex(1)
    view.table.header().setSortIndicator(2, Qt.DescendingOrder)
    view.start.setText("2026-09-01")
    view.end.setText("2026-10-31")
    assert view.snapshot is original and view.model.rowCount() > 0
    before = view.model.nodes
    view.end.setText("bad")
    assert view.model.nodes is before and "YYYY-MM-DD" in view.status.text()
    view.columns.timer.stop()
    view.columns._save()
    qtbot.waitUntil(lambda: not view.columns.presentation.pending, timeout=15000)
    assert view.shutdown()


def test_source_handoff_retains_global_staged_set_and_return_context(qtbot, tmp_path):
    workspace, _, _ = historical_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda owned: _prepare_window_teardown(qtbot, owned))
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    view.search.setText("Coffee")
    choose(view, (view.model.index(0, 0),))
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view._stage()
    staged = dict(view.staged)
    target = view.selected_items()[0]
    view._source()
    assert window.review_tabs.currentIndex() == 1
    wait_for_jobs(window._review_widget)
    statement = window._review_widget
    assert statement.source_sha256 == target.source_sha256
    assert statement.navigation.current().row_id == target.row_id
    assert statement.batch.isVisible() and statement.batch.title() == ""
    assert not statement.batch.staged and not statement.batch.preview_button.isEnabled()
    assert statement.purpose.currentData() is None and statement.category.currentData() is None
    assert view.staged == staged
    assert view.summary.text().startswith("Profile review set:")
    window.review_tabs.setCurrentIndex(0)
    assert view.staged == staged and view.search.text() == "Coffee"
    view._clear()
    view.purpose.setCurrentIndex(0)
    view.category.setCurrentIndex(0)
    assert window.close()


def test_profile_review_defers_statement_frame_until_explicit_statement_handoff(qtbot, tmp_path, monkeypatch):
    workspace, first, _second = historical_workspace(tmp_path)
    calls = {"global": 0, "statement": 0}
    ordinary, source = ProfileStore.ordinary_change_snapshot, ProfileStore.source_interpretation_snapshot

    def ordinary_read(store, *args, **kwargs):
        calls["global"] += 1
        return ordinary(store, *args, **kwargs)

    def source_read(store, *args, **kwargs):
        calls["statement"] += 1
        return source(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "ordinary_change_snapshot", ordinary_read)
    monkeypatch.setattr(ProfileStore, "source_interpretation_snapshot", source_read)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda owned: _prepare_window_teardown(qtbot, owned))
    window.show()
    window.navigation.setCurrentRow(window.REVIEW)
    wait_for_inventory(window)
    view = window._global_review
    wait_for_jobs(view)
    assert window.review_tabs.currentIndex() == 0 and window._review_widget is None
    assert calls == {"global": 1, "statement": 0}
    window.refresh()
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert window._review_widget is None and calls == {"global": 1, "statement": 0}
    view.refresh()
    wait_for_jobs(view)
    assert window._review_widget is None and calls == {"global": 2, "statement": 0}
    target = source_observation_reference(first, first.payload.rows[0].row_id)
    window._review_global_source(first.source_sha256, target)
    statement = window._review_widget
    wait_for_jobs(statement)
    assert window.review_tabs.currentIndex() == 1 and statement.source_sha256 == first.source_sha256
    assert statement.navigation.current().row_id == target
    assert {row.row_id for row in statement.model.rows} == {
        source_observation_reference(first, row.row_id) for row in first.payload.rows
    }
    assert calls == {"global": 3, "statement": 1}
    assert window.close()


def test_hidden_statement_review_defers_reads_and_preserves_staged_choices_on_activation(qtbot, tmp_path, monkeypatch):
    workspace, first, _ = historical_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda owned: _prepare_window_teardown(qtbot, owned))
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    wait_for_jobs(window._global_review)
    window._review_global_source(first.source_sha256, source_observation_reference(first, first.payload.rows[0].row_id))
    view = window._review_widget
    wait_for_jobs(view)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.reason.setText("Retain this unsaved statement choice")
    view.batch.stage_button.click()
    staged = dict(view.batch.staged)
    assert staged
    window.navigation.setCurrentRow(window.DOCUMENTS)
    reads = []
    original = ProfileStore.source_interpretation_snapshot

    def read(store, *args, **kwargs):
        reads.append(True)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "source_interpretation_snapshot", read)
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:new", "New category from another window", "expense")
    window.refresh()
    wait_for_inventory(window)
    assert window._review_dirty and reads == []
    assert view.batch.staged == staged
    window.navigation.setCurrentRow(window.REVIEW)
    wait_for_jobs(view)
    assert reads == [True]
    assert view.batch.staged == staged and view.reason.text() == "Retain this unsaved statement choice"
    assert view.category.findData("expense:new") >= 0
    window.refresh()
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert reads == [True]
    view.batch.clear()
    view.reason.clear()
    view.purpose.setCurrentIndex(0)
    view.category.setCurrentIndex(0)
    assert window.close()


def test_assumed_card_dates_need_visible_decision_and_explicit_supported_override(
    qtbot, qapp, tmp_path, journey_artifacts
):
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    section = evidence.payload.accounts[0]
    with ProfileStore.open(path) as store:
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    choose(view, (view.model.index(0, 0),))
    item = view.selected_items()[0]
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    assert not view.stage_button.isEnabled() and "Posting date needs a decision" in view.status.text()
    assert "Statement review" in view.status.text() and view.source_button.isEnabled()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("card-date-decision-required", view)
    view.accounting_date.setText(item.posting_date)
    assert not view.stage_button.isEnabled()
    view.accounting_date.setText("2026-03-17")
    assert view.stage_button.isEnabled()
    view._stage()
    assert next(iter(view.staged.values())).accounting_date.isoformat() == "2026-03-17"
    captured = dict(view.staged)
    view.purpose.setCurrentIndex(0)
    view.accounting_date.clear()
    assert view.purpose.property("formState") == view.category.property("formState") == "neutral"
    assert "Already staged. To replace" in view.status.text()
    assert not view.stage_button.isEnabled()
    assert all(view.staged[row_id] is choice for row_id, choice in captured.items())
    assert next(iter(view.staged.values())).accounting_date.isoformat() == "2026-03-17"
    view._clear()
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    assert not view.stage_button.isEnabled() and "Transfers keep" in view.status.text()
    assert view.shutdown()


def test_unknown_card_save_notice_survives_invalid_filter_and_canceled_reload(qtbot, tmp_path):
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    section = evidence.payload.accounts[0]
    with ProfileStore.open(path) as store:
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    choose(view, (view.model.index(0, 0),))
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.accounting_date.setText("2026-03-17")
    view.reason.setText("Reviewed the original card date")
    view.stage_button.click()
    captured = dict(view.staged)
    assert captured and next(iter(captured.values())).accounting_date.isoformat() == "2026-03-17"
    view._failed("save", ProfileCommitUncertain("synthetic unknown outcome"))
    notice = view.status.text()
    assert "unconfirmed" in notice and "Reload saved history" in notice
    view.start.setText("not-a-filter-date")
    assert "YYYY-MM-DD" in view.status.text() and view.status.text().endswith(notice)
    assert not view.stage_button.isEnabled() and not view.preview_button.isEnabled()
    view.start.clear()
    view.refresh()
    assert view.jobs.pending
    view._cancel_read()
    assert "loading canceled" in view.status.text() and view.status.text().endswith(notice)
    assert "nothing saved" not in view.status.text().lower()
    assert not view.stage_button.isEnabled() and not view.preview_button.isEnabled()
    assert all(view.staged[row_id] is choice for row_id, choice in captured.items())
    assert view.accounting_date.text() == "2026-03-17" and view.reason.text() == "Reviewed the original card date"
    view._clear()
    assert not view.staged and view.status.text().endswith(notice)
    assert view.shutdown()


def test_preferences_changed_during_confirmation_do_not_save_set(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    choose(view, (view.model.index(0, 0),))
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view._stage()

    def changed(dialog):
        workspace.set_allow_assumed_posting_dates(True)
        dialog.deleteLater()
        return QDialog.Accepted

    monkeypatch.setattr("parsetrail.gui.ordinary_change_presentation.exec_disposable", changed)
    view._preview()
    wait_for_jobs(view)
    assert view.staged and "preferences changed" in view.status.text().casefold()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    assert view.shutdown()


def test_internal_set_marker_does_not_replace_or_truncate_user_note():
    marker = "\n[Review set " + "a" * 64 + "]"
    assert user_review_note("User note" + marker) == "User note"
    assert user_review_note("User note\n[Resolution set " + "b" * 64 + "]") == "User note"
    assert (
        user_review_note("User note" + marker + "\nMore user context") == "User note" + marker + "\nMore user context"
    )
    assert user_review_note("User note\n[Review set short]") == "User note\n[Review set short]"


@pytest.mark.parametrize(
    "amounts, expected",
    [((-400, -400), "-$8.00 total"), ((-400, 125), "-$2.75 total"), ((-400, None), "Unknown total")],
)
def test_group_amount_is_an_exact_source_row_total_and_unknown_stays_unknown(qapp, amounts, expected):
    from types import SimpleNamespace

    from parsetrail.gui.global_review import ProfileReviewModel

    rows = tuple(
        SimpleNamespace(
            row_id=str(index),
            description="Coffee",
            amount_minor=amount,
            financial_account="Checking",
            kind="cash",
            posting_date="2026-01-01",
            source_date="2026-01-01",
            row=SimpleNamespace(entry_key=None, purpose=None, category_id=None, status="Ready"),
        )
        for index, amount in enumerate(amounts)
    )
    model = ProfileReviewModel()
    assert model.thread() == qapp.thread()
    model.replace(rows, grouped=True)
    assert model.data(model.index(0, 2)) == expected
    assert "Source-row amount total" in model.data(model.index(0, 2), Qt.ToolTipRole)
    assert "posted totals" in model.data(model.index(0, 2), Qt.ToolTipRole)
    model.deleteLater()


def test_group_amount_sort_uses_displayed_total_instead_of_first_member(qapp):
    from types import SimpleNamespace

    from parsetrail.gui.global_review import ProfileReviewModel

    rows = tuple(
        SimpleNamespace(
            row_id=str(index),
            description=description,
            amount_minor=amount,
            financial_account="Checking",
            kind="cash",
            posting_date="2026-01-01",
            source_date="2026-01-01",
            row=SimpleNamespace(entry_key=None, purpose=None, category_id=None, status="Ready"),
        )
        for index, (description, amount) in enumerate((("Coffee", -400), ("Coffee", -400), ("Other", -500)))
    )
    model = ProfileReviewModel()
    assert model.thread() == qapp.thread()
    model.replace(rows, grouped=True, column=2, order=Qt.AscendingOrder)
    assert model.data(model.index(0, 1)) == "Coffee \u00b7 2 rows"
    assert model.data(model.index(0, 2)) == "-$8.00 total"
    model.replace(rows, grouped=True, column=2, order=Qt.DescendingOrder)
    assert model.data(model.index(0, 1)) == "Other \u00b7 1 rows"
    assert model.data(model.index(0, 2)) == "-$5.00 total"
    model.deleteLater()


def test_large_description_group_and_refilter_restore_selection_with_one_form_update(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    first = next(item for item in view.snapshot.rows if _pending(item) and item.amount_minor < 0)
    # Presentation-only expansion: these rows are never sent to a financial
    # command or stored. The real profile remains untouched.
    rows = tuple(
        replace(first, row=replace(first.row, row_id=f"presentation-{index}", description="Coffee"))
        for index in range(1000)
    )
    view.snapshot = replace(view.snapshot, rows=rows)
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    assert view.model.rowCount() == 1
    calls = []
    original = view._purposes_changed

    def changed(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(view, "_purposes_changed", changed)
    view._group_clicked(view.model.index(0, 0))
    assert {row.row_id for row in view.selected_items()} == {row.row_id for row in rows}
    assert len(calls) == 1
    calls.clear()
    view.search.setText("Coffee")
    assert {row.row_id for row in view.selected_items()} == {row.row_id for row in rows}
    assert len(calls) == 1
    assert view.stage_button.isEnabled() is False
    assert view.shutdown()


def test_selection_is_enumerated_once_until_native_selection_or_model_changes(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    selection = view.table.selectionModel()
    selection_type = type(selection)
    original = selection_type.selection
    enumerations = []

    def selected_ranges(current, *args):
        if current is selection:
            enumerations.append(True)
        return original(current, *args)

    # Instrument the class descriptor so undo never stores a bound native
    # method in the child instance, retaining it through a self-reference.
    # Restore before pytest-qt may destroy the native selection model's owner.
    with monkeypatch.context() as patch:
        patch.setattr(selection_type, "selection", selected_ranges)
        choose(view, (view.model.index(0, 0),))
        selected = view.selected_items()
        assert len(selected) == 1
        enumerations.clear()
        for _ in range(5):
            view._update_actions()
            assert view.selected_items() == selected
        assert not enumerations
        selection.clearSelection()
        assert view.selected_items() == () and enumerations
        choose(view, (view.model.index(0, 0),))
        selected = view.selected_items()
        view.search.setText("No matching description")
        assert view.selected_items() == () and selected
        assert isValid(selection) and isValid(view)
    assert isValid(selection) and selection_type.selection is original
    assert "selection" not in selection.__dict__
    assert view.shutdown()
