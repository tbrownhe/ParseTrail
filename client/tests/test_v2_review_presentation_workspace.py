"""Deferred display saves preserve live financial views and explicit cancellation."""

from dataclasses import replace
from threading import Event

import pytest
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_review_presentation import KindColorOverride, ReviewPresentationPatch, default_layout
from parsetrail.gui import v2_workspace_window as workspace_gui
from parsetrail.gui.v2_review_columns import column_index
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid

from .test_v2_document_browser import wait_for_inventory
from .test_v2_multirow_review import workspace_rows
from .v2_job_wait import wait_for_jobs


def opened(qtbot, tmp_path):
    workspace, evidence, _ = workspace_rows(tmp_path)
    window = V2WorkspaceWindow(workspace)
    window.resize(1280, 800)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    settled(qtbot, window, view)
    return workspace, evidence, window, view


def settled(qtbot, window, view):
    qtbot.waitUntil(
        lambda: (
            not window.inventory_pending
            and not view.jobs.pending
            and not view.tag_bar.jobs.pending
            and not view.columns.presentation.pending
            and not view.columns.timer.isActive()
        ),
        timeout=15000,
    )


def stage_one(view):
    row = next(item for item in view.snapshot.rows if item.description == "Coffee")
    view._select_ids({row.row_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.reason.setText("Keep this financial note")
    assert view.stage_button.isEnabled()
    view.stage_button.click()
    assert set(view.staged) == {row.row_id}
    return dict(view.staged), view.reason.text(), tuple(item.row_id for item in view.selected_items())


def dispose(qtbot, monkeypatch, window, view):
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    if isValid(view):
        view.staged.clear()
        view.reason.clear()
        settled(qtbot, window, view)
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=15000)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(window)


@pytest.fixture
def review_window(qtbot, tmp_path, monkeypatch):
    # This fixture owns explicit native deletion; do not also register the same
    # wrapper for pytest-qt's later close/deleteLater teardown.
    data = opened(qtbot, tmp_path)
    try:
        yield data
    finally:
        dispose(qtbot, monkeypatch, data[2], data[3])


def test_burst_close_callbacks_do_not_reenter_discard_or_close_live_controllers(qtbot, monkeypatch, review_window):
    _workspace, _evidence, window, view = review_window
    before = stage_one(view)
    questions = []

    def decline(*_args):
        questions.append(True)
        assert len(questions) == 1
        window._close_after_job = True
        for _ in range(5):
            window._embedded_busy(False)
        QCoreApplication.processEvents()
        assert not window.close()  # A nested native/modal loop cannot reenter.
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", decline)
    window._close_after_job = True
    for _ in range(5):
        window._embedded_busy(False)
    qtbot.waitUntil(lambda: bool(questions), timeout=10000)
    QCoreApplication.processEvents()
    assert len(questions) == 1 and window.isVisible() and not window._close_after_job
    assert not view.jobs._closed and not view.columns.presentation._closed
    assert not window.documents_browser._original_jobs._closed
    assert before == (dict(view.staged), view.reason.text(), tuple(item.row_id for item in view.selected_items()))


def test_close_flushes_layout_before_disposal_and_declining_financial_discard_keeps_work(
    qtbot, monkeypatch, review_window
):
    _workspace, _evidence, window, view = review_window
    before = stage_one(view)
    entered, release = Event(), Event()
    original = V2ProfileStore.patch_review_presentation

    def delayed(store, *args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "patch_review_presentation", delayed)
    questions = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: questions.append(True) or QMessageBox.No)
    try:
        amount = column_index(view.model, "source_amount")
        view.table.setColumnWidth(amount, view.table.columnWidth(amount) + 19)
        assert view.columns.timer.isActive()
        assert not window.close()
        qtbot.waitUntil(entered.is_set, timeout=10000)
        assert window.isVisible() and not questions
        assert not view.jobs._closed and not view.columns.presentation._closed
        assert not window.documents_browser._original_jobs._closed
        assert before == (dict(view.staged), view.reason.text(), tuple(item.row_id for item in view.selected_items()))
        release.set()
        qtbot.waitUntil(lambda: bool(questions), timeout=15000)
        settled(qtbot, window, view)
        assert window.isVisible() and not window._close_after_job and len(questions) == 1
        assert not view.jobs._closed and not window.documents_browser._original_jobs._closed
        assert before == (dict(view.staged), view.reason.text(), tuple(item.row_id for item in view.selected_items()))
    finally:
        release.set()


def test_activation_reuses_inventory_after_style_but_refreshes_unknown_financial_write(
    qtbot, monkeypatch, review_window
):
    workspace, _evidence, window, view = review_window
    refreshed = []
    monkeypatch.setattr(window, "refresh", lambda *args, **kwargs: refreshed.append((args, kwargs)))
    view.columns.presentation.save_patch(ReviewPresentationPatch(kind_colors=(KindColorOverride(1, "#123456"),)))
    settled(qtbot, window, view)
    window._refresh_changed_profile()
    assert not refreshed
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:activation", "Activation category", "expense")
    window._refresh_changed_profile()
    assert len(refreshed) == 1


def test_review_menu_manages_colors_without_selection_or_financial_reload(qtbot, monkeypatch, review_window):
    _workspace, _evidence, window, view = review_window
    stages, note, _selected = stage_one(view)
    view.table.clearSelection()
    refreshed = []
    monkeypatch.setattr(window, "_tags_changed", lambda: refreshed.append(True))
    visited = []

    def exercise(dialog):
        visited.append(dialog.windowTitle())
        try:
            dialog.show()
            qtbot.waitUntil(lambda: dialog.presentation.snapshot is not None, timeout=15000)
            assert dialog.snapshot.kinds and not dialog.changed
            dialog.presentation.save_patch(
                ReviewPresentationPatch(kind_colors=(KindColorOverride(dialog.snapshot.kinds[0].id, "#123456"),))
            )
            qtbot.waitUntil(lambda: not dialog.presentation.pending, timeout=15000)
            assert not dialog.changed
            dialog.reject()
        finally:
            dialog.deleteLater()

    monkeypatch.setattr(workspace_gui, "exec_disposable", exercise)
    assert window.manage_tags_action.isEnabled()
    window.manage_tags_action.trigger()
    settled(qtbot, window, view)
    assert visited == ["Manage tags and kinds"] and not refreshed
    assert not view.selected_items() and view.staged == stages and view.reason.text() == note


def test_default_kind_header_fits_but_explicit_width_is_preserved(review_window):
    _workspace, _evidence, _window, view = review_window
    layout = default_layout("profile")
    layout = replace(layout, hidden=tuple(identifier for identifier in layout.hidden if identifier != "kind"))
    view.columns.apply_layout(layout)
    kind = column_index(view.model, "kind")
    label = view.model.headerData(kind, view.columns.header.orientation())
    assert view.table.columnWidth(kind) >= view.columns.header.fontMetrics().horizontalAdvance(label) + 32
    view.columns.apply_layout(replace(layout, widths=(("kind", 77),)))
    assert view.table.columnWidth(kind) == 77
