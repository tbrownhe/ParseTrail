"""Cross-document discovery, visible grouping and one atomic reviewed set."""

from dataclasses import replace

import pytest
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_workspace import V2Workspace
from parsetrail.gui.v2_global_review import V2GlobalReview, _pending
from parsetrail.gui.v2_review_notes import user_review_note
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_v2_card_purchase_review import _chase_profile
from .test_v2_document_browser import wait_for_inventory
from .test_v2_multirow_review import workspace_rows
from .test_v2_ordinary_review_async import DEFINITION
from .v2_institution_helpers import add_test_financial_account
from .v2_job_wait import wait_for_jobs


def historical_workspace(tmp_path):
    workspace, first, raw = workspace_rows(tmp_path)
    other = raw.replace(b"10/", b"09/").replace(b"Checking A", b"Checking B").replace(b"Tea", b"Coffee refund")
    evidence = build_source_evidence(other, DEFINITION, suffix=".csv")
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.import_source(other, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash:second", "Travel checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking B", "opaque", "cash:second")
    return workspace, first, evidence


def choose(view, rows):
    selection = view.table.selectionModel()
    selection.clearSelection()
    for index in rows:
        selection.select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_profile_wide_group_exclusion_hidden_staging_cancel_then_atomic_save(
    qtbot, qapp, tmp_path, journey_artifacts, size, monkeypatch
):
    workspace, first, second = historical_workspace(tmp_path)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    assert view is not None and window.review_tabs.currentIndex() == 0
    wait_for_jobs(view)
    actual_reads, snapshot_requests = [], []
    original_read = V2ProfileStore.profile_review_snapshot
    original_submit = view.jobs.submit

    def read(store, *args, **kwargs):
        actual_reads.append(1)
        return original_read(store, *args, **kwargs)

    def submit(key, *args, **kwargs):
        if key == "snapshot":
            snapshot_requests.append(1)
        return original_submit(key, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "profile_review_snapshot", read)
    monkeypatch.setattr(view.jobs, "submit", submit)
    assert {item.source_sha256 for item in view.snapshot.rows} == {first.source_sha256, second.source_sha256}
    view.search.setText("Coffee")
    choose(view, (view.model.index(0, 0),))
    chosen = {item.row_id for item in view.selected_items()}
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.group.setChecked(True)
    assert {item.row_id for item in view.selected_items()} == chosen
    assert view.purpose.currentData() == "expense" and view.category.currentData() == "expense:food"
    group = next(view.model.index(i, 0) for i, node in enumerate(view.model.nodes) if node.name == "Coffee")
    view._group_clicked(group)
    assert len(view.selected_items()) == 2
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
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    modals.arm((QDialog, lambda dialog: preview(dialog, True)))
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert len(actual_reads) == 1, (len(snapshot_requests), len(actual_reads))
    assert not view.staged
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 2
    view.search.clear()
    view.group.setChecked(False)
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    assert view.model.rowCount() == 2
    for position in range(view.model.rowCount()):
        assert view.model.data(view.model.index(position, 5)) == "Reviewed"
        assert "Expense" in view.model.data(view.model.index(position, 6))
        assert "Food" in view.model.data(view.model.index(position, 6))
    artifacts.capture("05-saved-categories-in-reviewed-queue", window)
    actual_reads.clear()
    snapshot_requests.clear()
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:new", "New external category", "expense")
    window.refresh()
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert len(actual_reads) == 1, (len(snapshot_requests), len(actual_reads))
    assert any(category.id == "expense:new" for category in view.snapshot.categories)
    assert window.close()


def test_filters_sort_group_and_owner_rows_use_loaded_presentation_without_reads(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = V2GlobalReview(workspace)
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
    view.group.setChecked(True)
    view.account.setCurrentIndex(1)
    view.table.header().setSortIndicator(2, Qt.DescendingOrder)
    view.start.setText("2026-09-01")
    view.end.setText("2026-10-31")
    assert view.snapshot is original and view.model.rowCount() > 0
    before = view.model.nodes
    view.end.setText("bad")
    assert view.model.nodes is before and "YYYY-MM-DD" in view.status.text()
    assert view.shutdown()


def test_source_handoff_retains_global_staged_set_and_return_context(qtbot, tmp_path):
    workspace, _, _ = historical_workspace(tmp_path)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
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
    view._source()
    assert window.review_tabs.currentIndex() == 1
    wait_for_jobs(window._review_widget)
    window.review_tabs.setCurrentIndex(0)
    assert view.staged == staged and view.search.text() == "Coffee"
    view._clear()
    assert window.close()


def test_assumed_card_dates_need_visible_decision_and_explicit_supported_override(
    qtbot, qapp, tmp_path, journey_artifacts
):
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    section = evidence.payload.accounts[0]
    with V2ProfileStore.open(path) as store:
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
    workspace = V2Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_path=tmp_path / "preferences.json"
    )
    view = V2GlobalReview(workspace)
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
    view._clear()
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    assert not view.stage_button.isEnabled() and "Transfers keep" in view.status.text()
    assert view.shutdown()


def test_preferences_changed_during_confirmation_do_not_save_set(qtbot, tmp_path, monkeypatch):
    workspace, _, _ = historical_workspace(tmp_path)
    view = V2GlobalReview(workspace)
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

    monkeypatch.setattr("parsetrail.gui.v2_global_review.exec_disposable", changed)
    view._preview()
    wait_for_jobs(view)
    assert view.staged and "preferences changed" in view.status.text().casefold()
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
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
