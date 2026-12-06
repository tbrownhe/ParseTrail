"""Integrated account/source browsing uses independent context and native lifetimes."""

import gc
from threading import Event

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.financial_account import FinancialAccountDialog
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_document_browser import wait_for_inventory
from .test_documents_table import _multiple_workspace
from .test_statement_browser import loaded, populated
from .test_workspace_window import _workspace


def select_account(window, identity):
    for row in range(window.accounts_list.count()):
        if window.accounts_list.item(row).data(Qt.UserRole) == identity:
            window.accounts_list.setCurrentRow(row)
            return
    pytest.fail(f"Account not available: {identity}")


def close_window(window, qtbot):
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible())
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_documents_ready_original_and_filter_panel_fit_native(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, _summaries = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    browser = window.documents_browser
    loaded(qtbot, browser)
    # Ready precedes the final compact-toolbar/PDF layout. Paint before
    # inspecting the retained minimum reading area at the requested size.
    browser._operation.viewer.pdf_view.viewport().repaint()
    qapp.processEvents()
    assert (window.width(), window.height()) == size
    assert browser.splitter.orientation() == Qt.Horizontal
    qtbot.waitUntil(lambda: browser._operation.viewer.pdf_view.viewport().height() >= 160)
    assert browser._operation.viewer.pdf_view.viewport().height() >= 160
    assert not browser.table.horizontalScrollBar().maximum()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-documents-ready-original", window)
    window.document_filters.toggle.click()
    qapp.processEvents()
    assert window.document_filters.panel.isVisible()
    assert browser._operation.viewer.pdf_view.viewport().height() > 0
    assert browser.toggle_preview.isVisible() and window.document_filters.toggle.isVisible()
    artifacts.capture("02-documents-ready-original-filters", window)
    window.document_filters.toggle.click()
    qapp.processEvents()
    qtbot.waitUntil(lambda: browser._operation.viewer.pdf_view.viewport().height() >= 160)
    close_window(window, qtbot)


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_accounts_documents_original_and_review_return_preserve_independent_context(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, summaries = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    documents, accounts = window.documents_browser, window.account_documents_browser
    assert documents._original_jobs is window.profile_jobs and accounts._original_jobs is window.profile_jobs
    assert documents._active and not accounts._active and accounts._operation is None
    window.document_search.setText("no global statements match")
    assert not window.sources.visible_sources()
    global_sort = window.sources.horizontalHeader().sortIndicatorSection()
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    assert not documents._active and documents._operation is None
    select_account(window, "occu-savings")
    loaded(qtbot, accounts)
    assert set(accounts.table.visible_sources()) == {item.source_sha256 for item in summaries}
    assert "Primary savings" in accounts.scope.text()
    assert "may include other accounts" in accounts.qualification.text()
    assert window.account_workspace.compact_row.isVisible() == (window.account_workspace.width() < 1000)
    assert accounts.splitter.orientation() == Qt.Horizontal
    assert accounts._operation.viewer.pdf_view.viewport().height() >= 160
    assert not accounts.table.horizontalScrollBar().maximum()
    assert window.width() == size[0]
    selected = accounts.table.selected_source()
    accounts.table.sortByColumn(4, Qt.AscendingOrder)
    accounts.search.setText("2026-01")
    assert accounts.table.selected_source() == selected
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-account-statements-original", window)
    accounts.table.setFocus()
    qtbot.keyClick(accounts.table, Qt.Key_Return)
    wait_for_jobs(window._review_widget)
    assert window.navigation.currentRow() == window.REVIEW
    assert window._review_source_id == selected
    assert window.back_to_account_documents.isVisible()
    assert accounts._operation is None and not accounts._active
    assert window.document_search.text() == "no global statements match"
    assert window.sources.horizontalHeader().sortIndicatorSection() == global_sort
    window.refresh(select_source=selected)
    wait_for_inventory(window)
    assert window.sources.selected_source() is None
    assert window._review_source_id == selected
    assert window.document_search.text() == "no global statements match"
    artifacts.capture("02-account-review-return-context", window)
    window.back_to_account_documents.click()
    loaded(qtbot, accounts)
    assert window.navigation.currentRow() == window.ACCOUNTS
    assert accounts.table.selected_source() == selected
    assert accounts.search.text() == "2026-01"
    assert accounts.table.horizontalHeader().sortIndicatorSection() == 4
    select_account(window, "occu-checking")
    assert set(accounts.table.visible_sources()) == {item.source_sha256 for item in summaries}
    assert "Remarkable checking" in accounts.scope.text()
    close_window(window, qtbot)
    assert documents._operation is None and accounts._operation is None


def test_canonical_consolidated_account_browses_all_member_sources_once(qtbot, tmp_path):
    workspace = _multiple_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        before = store.document_summaries()
        preview = store.account_consolidation_snapshot("cash", "savings")
        assert not preview.blockers
        store.consolidate_accounts(
            "cash",
            "savings",
            expected_basis_sha256=preview.basis_sha256,
            expected_profile_sha256=preview.profile_sha256,
            reason="Duplicate records of the same actual account",
            reference="Synthetic continuity",
        )
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    select_account(window, "cash")
    browser = window.account_documents_browser
    assert window.accounts_list.count() == 1
    assert set(browser.table.visible_sources()) == {item.source_sha256 for item in before}
    assert browser.table.model().rowCount() == 3
    assert all(item.associated_account_ids == ("cash",) for item in browser.table.documents_model.rows)
    browser.search.setText("2026-09")
    assert browser.table.model().rowCount() == 1
    assert window.sources.model().rowCount() == 3
    window.refresh()
    wait_for_inventory(window)
    assert browser.search.text() == "2026-09" and browser.table.model().rowCount() == 1
    close_window(window, qtbot)


def test_account_review_draft_guard_keeps_source_then_allows_explicit_discard(qtbot, tmp_path, monkeypatch):
    window = WorkspaceWindow(_multiple_workspace(tmp_path))
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    select_account(window, "savings")
    browser = window.account_documents_browser
    first, second = browser.table.visible_sources()
    browser.table.select_source(first)
    browser.review.click()
    wait_for_jobs(window._review_widget)
    view = window._review_widget
    view.batch.reason.setText("Pending authored choice")
    assert view.has_unsaved_draft
    global_source = window.sources.selected_source()
    prompts = []

    def refuse(*args):
        prompts.append(args[1])
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    window.back_to_account_documents.click()
    assert not prompts, "Returning to account browsing must preserve its hidden review draft"
    assert window._review_widget is view and view.has_unsaved_draft
    assert window._review_source_override == first and window.sources.selected_source() == global_source
    window.navigation.setCurrentRow(window.DOCUMENTS)
    window.sources.select_source(second)
    assert not prompts and window._review_widget is view and view.has_unsaved_draft
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    browser.table.select_source(second)
    browser.review.click()
    assert prompts == ["Leave this review?"]
    assert window.navigation.currentRow() == window.ACCOUNTS
    assert window._review_widget is view and window._review_source_id == first and view.has_unsaved_draft
    assert browser.table.selected_source() == second
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    browser.review.click()
    wait_for_jobs(window._review_widget)
    assert window._review_source_id == second and window._review_widget is not view
    with ProfileStore.open(window.workspace.profile_path, read_only=True) as store:
        assert not store.connection.execute("SELECT 1 FROM JournalEntries").fetchone()
    close_window(window, qtbot)


def test_management_menu_and_overview_keep_account_browser_usable(qtbot, qapp, tmp_path):
    window = WorkspaceWindow(_multiple_workspace(tmp_path))
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    select_account(window, "cash")
    browser = window.account_documents_browser
    loaded(qtbot, browser)
    seen = []

    def inspect_and_cancel():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, FinancialAccountDialog):
            QTimer.singleShot(5, window, inspect_and_cancel)
            return
        assert isinstance(dialog, FinancialAccountDialog)
        seen.append(dialog.existing.id if dialog.existing else "new")
        assert dialog.name.isVisible() and dialog.product.isVisible()
        dialog.reject()

    QTimer.singleShot(0, inspect_and_cancel)
    window.add_financial_account_action.trigger()
    QTimer.singleShot(0, inspect_and_cancel)
    window.edit_financial_account_action.trigger()
    assert seen == ["new", "cash"]
    assert window.account_more.isVisible() and window.account_more.isEnabled()
    # The actual menu retains the existing management entries and enabled actions.
    assert {item.text() for item in window.account_more_menu.actions()} >= {
        window.tangible_assets_action.text(),
        window.consolidate_accounts_action.text(),
        window.categories_action.text(),
    }
    window.account_more_menu.popup(window.account_more.mapToGlobal(window.account_more.rect().bottomLeft()))
    qapp.processEvents()
    assert window.account_more_menu.isVisible()
    window.account_more_menu.hide()
    selected = browser.selected_source
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.OVERVIEW)
    assert window.account_workspace.overview_scroll.isVisible()
    assert not browser._active and browser._operation is None
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    loaded(qtbot, browser)
    assert browser.selected_source == selected and browser.isVisible()
    close_window(window, qtbot)


def test_report_review_handoff_preserves_account_return_on_refusal_and_clears_on_success(qtbot, tmp_path, monkeypatch):
    window = WorkspaceWindow(_multiple_workspace(tmp_path))
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    select_account(window, "savings")
    browser = window.account_documents_browser
    first = browser.selected_source
    browser.review.click()
    wait_for_jobs(window._review_widget)
    view = window._review_widget
    view.batch.reason.setText("Unsaved account review choice")
    report_source = window.sources.selected_source()
    assert report_source != first
    with ProfileStore.open(window.workspace.profile_path, read_only=True) as store:
        row_id = store.load_import(report_source).evidence.payload.rows[0].row_id
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
    window._review_report_source(report_source, row_id)
    assert window._review_widget is view and window._review_source_id == first
    assert window.back_to_account_documents.isVisible()
    assert window._review_source_override == first
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    window._review_report_source(report_source, row_id)
    wait_for_jobs(window._review_widget)
    assert window._review_source_id == report_source
    assert not window.back_to_account_documents.isVisible()
    assert window._report_review_target == (report_source, row_id)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    browser.review.click()
    wait_for_jobs(window._review_widget)
    assert window._review_source_id == first and window._report_review_target is None
    assert window.back_to_account_documents.isVisible()
    window.review_completion.setText("Stale completion for another document")
    window.review_completion.show()
    window.back_to_account_documents.click()
    other = next(source for source in browser.table.visible_sources() if source != first)
    browser.table.select_source(other)
    browser.review.click()
    wait_for_jobs(window._review_widget)
    assert not window.review_completion.isVisible()
    close_window(window, qtbot)


def test_rapid_selection_page_switch_profile_change_and_close_release_originals(qtbot, tmp_path, monkeypatch):
    workspace, summaries = populated(tmp_path)
    empty_path = tmp_path / "other"
    empty_path.mkdir()
    empty = _workspace(empty_path)
    entered, release = Event(), Event()
    read = ProfileStore.load_original
    delayed_sha = summaries[0].source_sha256

    def delayed(store, sha, **kwargs):
        if sha == delayed_sha:
            entered.set()
            assert release.wait(5)
        return read(store, sha, **kwargs)

    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    documents, accounts = window.documents_browser, window.account_documents_browser
    # Initial inventory may already have loaded this source. Hide its preview
    # before arming the real original-byte read, then request a fresh one.
    documents.set_active(False)
    qtbot.waitUntil(lambda: not window.profile_jobs.pending)
    monkeypatch.setattr(ProfileStore, "load_original", delayed)
    window.sources.select_source(delayed_sha)
    documents.set_active(True)
    documents.sync_selection()
    try:
        qtbot.waitUntil(entered.is_set)
        window.sources.select_source(summaries[1].source_sha256)
        documents.sync_selection()
        release.set()
        loaded(qtbot, documents)
        first_view = documents._operation.viewer
        assert first_view._saved.source_sha256 == summaries[1].source_sha256
        window.navigation.setCurrentRow(window.ACCOUNTS)
        window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
        select_account(window, "occu-checking")
        accounts.table.select_source(summaries[1].source_sha256)
        accounts.sync_selection()
        loaded(qtbot, accounts)
        second_view = accounts._operation.viewer
        assert documents._operation is None and accounts._active
        window._select_workspace(empty)
        release.set()
        wait_for_inventory(window)
        assert window.workspace is empty and window.accounts_list.count() == 0
        assert documents._original_jobs is window.profile_jobs and accounts._original_jobs is window.profile_jobs
        assert not documents._owns_original_jobs and not accounts._owns_original_jobs
        assert documents._operation is None and accounts._operation is None
        assert documents.table.model().rowCount() == 0 and accounts.table.model().rowCount() == 0
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()
        assert not isValid(first_view) and not isValid(second_view)
        window._select_workspace(workspace)
        wait_for_inventory(window)
        assert documents._original_jobs is window.profile_jobs and accounts._original_jobs is window.profile_jobs
        window.navigation.setCurrentRow(window.DOCUMENTS)
        loaded(qtbot, documents)
        third_view = documents._operation.viewer
        close_window(window, qtbot)
        assert not isValid(third_view)
    finally:
        release.set()


def test_closed_window_browser_never_acquires_another_actor(qtbot, tmp_path):
    from parsetrail.gui.profile_jobs import _SERVICES

    workspace, _ = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    browser = window.documents_browser
    loaded(qtbot, browser)
    source = browser.selected_source
    close_window(window, qtbot)
    qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)
    browser._open_preview(source)  # Simulate a queued request after final close.
    assert browser._operation is None and not browser.retry.isEnabled()
    assert workspace.profile_path.resolve() not in _SERVICES
