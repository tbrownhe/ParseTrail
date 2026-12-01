"""Page-owned originals preserve source identity without parser/evidence reads."""

import gc
from dataclasses import replace
from threading import Event

import pytest
from parsetrail.core.format_recognition import recognize_catalog_source
from parsetrail.core.import_accounts import build_import_account_review
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui import original_document as original
from parsetrail.gui.batch_import import ImportAccountReviewRequest
from parsetrail.gui.documents_table import DocumentFilters
from parsetrail.gui.form_state import READY_FILL, REQUIRED_FILL
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.statement_browser import StatementBrowser
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, choose_combo
from .scoped_preferences_helpers import isolated_preferences
from .test_document_viewer import saved_original, synthetic_pdf
from .test_occu_batch_import import choose_occu, occu_workspace


def populated(tmp_path):
    workspace, paths = occu_workspace(tmp_path)
    result = workspace.import_files(paths, review_import=choose_occu, preparation_workers=1)
    assert [row.status for row in result.files] == ["imported", "imported"]
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        summaries = store.document_summaries()
    return workspace, summaries


def loaded(qtbot, browser):
    qtbot.waitUntil(
        lambda: browser._operation is not None and not browser._operation.pending,
        timeout=10000,
    )
    assert browser._operation.viewer is not None and browser._operation.viewer.ready


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_retained_preview_sort_filter_inactive_and_native_cleanup(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    workspace, summaries = populated(tmp_path)
    from parsetrail.core import source_pipeline

    monkeypatch.setattr(
        source_pipeline, "build_source_evidence", lambda *_args, **_kwargs: pytest.fail("Preview reparsed evidence")
    )
    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    browser.resize(*size)
    browser.set_documents(summaries, summaries[0].source_sha256)
    browser.show()
    assert browser._operation is None
    browser.set_active(True)
    loaded(qtbot, browser)
    first = browser._operation.viewer
    assert browser.splitter.orientation() == Qt.Horizontal
    assert browser.table.horizontalScrollBar().maximum() == 0
    assert not browser.table.isColumnHidden(4)
    JourneyArtifacts(journey_artifacts, qapp, size).capture(f"document-original-{size[0]}", browser)
    browser.table.sortByColumn(2, Qt.AscendingOrder)
    qapp.processEvents()
    assert browser.table.selected_source() == summaries[0].source_sha256
    assert browser._operation.viewer is first
    requested = []
    browser.review_requested.connect(requested.append)
    browser.review.click()
    assert requested == [summaries[0].source_sha256]
    browser.table.documents_proxy.set_filters(DocumentFilters(query="no matching source"))
    browser.sync_selection()
    assert browser._source is None and not browser.review.isEnabled()
    assert first._saved is None and first.pdf_document.pageCount() == 0
    browser.table.documents_proxy.set_filters(DocumentFilters())
    browser.table.select_source(summaries[1].source_sha256)
    loaded(qtbot, browser)
    second = browser._operation.viewer
    browser.set_active(False)
    assert browser._operation is None and second._saved is None
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()
    assert not isValid(first) and not isValid(second)
    browser.close()


def test_inventory_columns_adapt_without_changing_sort_selection_or_full_widths(qtbot, tmp_path):
    workspace, summaries = populated(tmp_path)
    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    browser.resize(1280, 800)
    browser.set_documents(summaries, summaries[0].source_sha256)
    browser.show()
    qtbot.waitUntil(lambda: browser.table.width() < 650)
    assert [column for column in range(5) if not browser.table.isColumnHidden(column)] == [0, 2, 4]
    assert browser.table.horizontalScrollBar().maximum() == 0
    browser.table.sortByColumn(1, Qt.AscendingOrder)
    assert browser.table.selected_source() == summaries[0].source_sha256
    assert "institution, ascending" in browser.sort_context.text() and browser.sort_context.isVisible()
    browser._toggle_preview()
    qtbot.waitUntil(lambda: browser.table.width() > 650)
    assert all(not browser.table.isColumnHidden(column) for column in range(5))
    assert browser.table.horizontalHeader().sortIndicatorSection() == 1
    browser.table.setColumnWidth(0, 260)
    browser._toggle_preview()
    qtbot.waitUntil(lambda: browser.table.width() < 650)
    browser._toggle_preview()
    qtbot.waitUntil(lambda: browser.table.width() > 650)
    assert browser.table.columnWidth(0) == 260
    assert browser.table.selected_source() == summaries[0].source_sha256
    browser.close()


def test_standalone_original_owner_survives_hide_and_reopens_after_confirmed_close(qtbot, tmp_path):
    from parsetrail.gui.profile_jobs import _SERVICES

    workspace, summaries = populated(tmp_path)
    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    browser.set_documents(summaries, summaries[0].source_sha256)
    browser.show()
    browser.set_active(True)
    loaded(qtbot, browser)
    first = browser._original_jobs.service
    browser.set_active(False)
    browser.hide()
    browser.show()
    browser.set_active(True)
    loaded(qtbot, browser)
    assert browser._original_jobs.service is first and browser._owns_original_jobs
    browser.close()
    qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)
    browser.show()
    loaded(qtbot, browser)
    assert browser._original_jobs.service is not first
    assert browser.selected_source == summaries[0].source_sha256
    browser.close()
    qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)


def test_standalone_reopen_while_actor_drains_shows_retry_without_second_owner(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.profile_jobs import _SERVICES

    workspace, summaries = populated(tmp_path)
    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    browser.set_documents(summaries, summaries[0].source_sha256)
    browser.show()
    browser.set_active(True)
    loaded(qtbot, browser)
    first = browser._original_jobs.service
    entered, release = Event(), Event()
    close = ProfileStore.__exit__

    def blocked_close(store, *args):
        entered.set()
        assert release.wait(5)
        return close(store, *args)

    monkeypatch.setattr(ProfileStore, "__exit__", blocked_close)
    try:
        browser.close()
        qtbot.waitUntil(entered.is_set)
        browser.show()
        assert "finish closing" in browser.status.text() and browser.retry.isEnabled()
        assert _SERVICES[workspace.profile_path.resolve()][0] is first
        assert browser._operation is None
        release.set()
        qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)
        browser.retry.click()
        loaded(qtbot, browser)
        assert browser._original_jobs.service is not first
    finally:
        release.set()
        browser.close()
        qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)


def test_compact_membership_and_filters_are_local(qtbot, tmp_path):
    workspace, summaries = populated(tmp_path)
    associated = summaries[0].associated_account_ids
    assert len(associated) == 2
    unrelated = replace(summaries[1], associated_account_ids=("different",), bound_account_names=("Different account",))
    browser = StatementBrowser(workspace, compact=True)
    qtbot.addWidget(browser)
    browser.set_documents((summaries[0], unrelated))
    assert browser.table.model().rowCount() == 0 and browser._operation is None
    browser.set_account(associated[0], "Public savings")
    assert browser.table.visible_sources() == (summaries[0].source_sha256,)
    assert browser.table.isColumnHidden(0) and browser.table.isColumnHidden(1)
    assert "1 statement(s) for Public savings" == browser.scope.text()
    for column in (2, 3, 4):
        browser.table.sortByColumn(column, Qt.DescendingOrder)
        assert browser.table.selected_source() == summaries[0].source_sha256
    browser.search.setText("not found")
    assert browser.table.model().rowCount() == 0 and not browser.review.isEnabled()
    browser.search.clear()
    assert browser.table.selected_source() == summaries[0].source_sha256
    browser.set_account(associated[1], "Public checking")
    assert browser.table.visible_sources() == (summaries[0].source_sha256,)
    browser.set_account("missing", "No documents")
    assert browser.table.model().rowCount() == 0 and "No statements" in browser.empty.text()
    browser.close()


def test_compact_keyboard_sort_skips_hidden_columns_and_mode_is_idempotent(qtbot, tmp_path):
    workspace, summaries = populated(tmp_path)
    browser = StatementBrowser(workspace, compact=True)
    qtbot.addWidget(browser)
    browser.set_documents(summaries)
    browser.set_account(summaries[0].associated_account_ids[0], "Public account")
    browser.show()
    browser.table.set_compact(True)
    browser.table.set_compact(True)
    header = browser.table.horizontalHeader()
    assert [header.logicalIndex(index) for index in (2, 3, 4)] == [2, 4, 3]
    header.setFocus()
    qtbot.keyClick(header, Qt.Key_Home)
    qtbot.keyClick(header, Qt.Key_Space)
    assert header.sortIndicatorSection() == 2
    qtbot.keyClick(header, Qt.Key_Right)
    qtbot.keyClick(header, Qt.Key_Space)
    assert header.sortIndicatorSection() == 4
    qtbot.keyClick(header, Qt.Key_Right)
    qtbot.keyClick(header, Qt.Key_Space)
    assert header.sortIndicatorSection() == 3
    browser.close()


def test_explicit_presentation_path_restores_independent_ratios_and_hidden_preview(qtbot, tmp_path):
    workspace, _ = populated(tmp_path)
    presentation = tmp_path / "browser.json"
    browser = StatementBrowser(workspace, presentation_path=presentation)
    qtbot.addWidget(browser)
    browser._ratios = {Qt.Horizontal: 3800, Qt.Vertical: 6200}
    browser._toggle_preview()
    browser.request_cancel()
    assert presentation.exists()
    reopened = StatementBrowser(workspace, presentation_path=presentation)
    qtbot.addWidget(reopened)
    assert reopened._ratios == {Qt.Horizontal: 3800, Qt.Vertical: 6200}
    assert not reopened._preview_visible and reopened.toggle_preview.text() == "Show original"
    assert reopened._operation is None
    browser.close()
    reopened.close()


def test_stale_read_completion_cannot_restore_old_original(qtbot, tmp_path, monkeypatch):
    workspace, summaries = populated(tmp_path)
    entered, release = Event(), Event()
    real_read = ProfileStore.load_original
    first_sha = summaries[0].source_sha256

    def wait_read(store, sha, **kwargs):
        if sha == first_sha:
            entered.set()
            assert release.wait(5)
        return real_read(store, sha, **kwargs)

    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    qtbot.waitUntil(browser._original_jobs.service.ready.done)
    monkeypatch.setattr(ProfileStore, "load_original", wait_read)
    browser.show()
    browser.set_documents(summaries, first_sha)
    browser.set_active(True)
    qtbot.waitUntil(entered.is_set)
    browser.table.select_source(summaries[1].source_sha256)
    qtbot.waitUntil(lambda: browser._source == summaries[1].source_sha256)
    release.set()
    loaded(qtbot, browser)
    assert browser._operation.viewer._saved.source_sha256 == summaries[1].source_sha256
    assert first_sha != browser._source
    browser.request_cancel()
    qtbot.waitUntil(lambda: not original._ORIGINAL_READERS)


def test_password_and_read_failure_stay_inline(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.workspace import Workspace

    from .test_documents_table import summary

    path = tmp_path / "encrypted.db"
    saved = saved_original(synthetic_pdf(password="public-password"))
    with ProfileStore.create(path) as store:
        store.import_source(saved.source, saved.definition, saved.evidence, suffix=".pdf")
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    browser = StatementBrowser(workspace)
    qtbot.addWidget(browser)
    browser.show()
    browser.set_documents((summary(saved.evidence.source_sha256),), saved.evidence.source_sha256)
    browser.set_active(True)
    qtbot.waitUntil(lambda: browser._operation.viewer is not None and browser._operation.viewer.needs_password)
    content = browser._operation.viewer
    content.password.setText("public-password")
    content.unlock.click()
    loaded(qtbot, browser)
    browser.request_cancel()
    monkeypatch.setattr(
        ProfileStore,
        "load_original",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("synthetic_failure")),
    )
    browser.set_active(False)
    browser.set_active(True)
    qtbot.waitUntil(lambda: browser._operation is not None and not browser._operation.pending)
    assert "could not" in browser.status.text()
    assert browser._operation.viewer is None and browser.retry.isEnabled()
    browser.close()


def test_narrow_account_preview_toolbar_remains_inside_pane(qtbot, qapp, tmp_path, journey_artifacts):
    from parsetrail.core.workspace import Workspace

    from .test_documents_table import summary

    path = tmp_path / "public-readable.db"
    saved = saved_original()
    with ProfileStore.create(path) as store:
        store.import_source(saved.source, saved.definition, saved.evidence, suffix=".pdf")
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    browser = StatementBrowser(workspace, compact=True)
    qtbot.addWidget(browser)
    browser.resize(900, 700)
    browser.set_stacked(False)
    browser.set_documents((summary(saved.evidence.source_sha256),))
    browser.set_account("card", "Public card")
    browser.show()
    browser.set_active(True)
    loaded(qtbot, browser)
    qapp.processEvents()
    content = browser._operation.viewer
    assert browser.width() == 900 and browser.splitter.orientation() == Qt.Horizontal
    assert content._compact_controls
    assert browser.preview.width() < 600
    assert content.page_text_toggle.geometry().right() <= content.pdf_controls.width()
    assert content.find_next.geometry().right() <= content.find_controls.width()
    assert content.next_page.accessibleName() == "Next page"
    assert content.find_next.accessibleName() == "Next search match"
    JourneyArtifacts(journey_artifacts, qapp, (900, 700)).capture("compact-account-original", browser)
    browser.request_cancel()


def test_import_group_colors_follow_complete_drafts_and_blank_edits(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, paths = occu_workspace(tmp_path)
    catalog = workspace.catalog_cache.load_current()
    with ProfileStore.open(workspace.profile_path) as store:
        review = build_import_account_review(
            store,
            recognize_catalog_source(paths[0].read_bytes(), catalog=catalog, suffix=".pdf"),
            catalog,
        )
    request = ImportAccountReviewRequest(paths[0], review, 1, 2)
    dialog = ImportAccountReview(workspace.institutions())
    qtbot.addWidget(dialog)
    dialog.resize(1280, 800)
    dialog.present(request)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1280, 800))
    assert [dialog.groups.item(row, 0).background().color().name() for row in range(2)] == [REQUIRED_FILL.lower()] * 2
    artifacts.capture("multi-account-required-colors", dialog)
    choose_combo(qtbot, dialog.account_choice, "__create_new_account__")
    assert dialog.groups.item(0, 0).background().color().name() == READY_FILL.lower()
    assert dialog.groups.item(1, 0).background().color().name() == REQUIRED_FILL.lower()
    artifacts.capture("multi-account-partially-ready-colors", dialog)
    dialog.groups.setCurrentCell(1, 0)
    choose_combo(qtbot, dialog.account_choice, "__create_new_account__")
    assert [dialog.groups.item(row, 0).data(Qt.UserRole + 30) for row in range(2)] == ["ready", "ready"]
    artifacts.capture("multi-account-ready-colors", dialog)
    dialog.name.clear()
    assert dialog.groups.item(1, 0).background().color().name() == REQUIRED_FILL.lower()
    assert "incomplete" in dialog.groups.item(1, 0).toolTip()
    dialog.groups.setCurrentCell(0, 0)
    assert dialog.groups.item(0, 0).data(Qt.UserRole + 30) == "ready"
    dialog.reject()
    with ProfileStore.open(workspace.profile_path) as store:
        assert store.source_ids() == ()
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
