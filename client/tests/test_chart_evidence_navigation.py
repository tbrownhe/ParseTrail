"""Rendered point hits preserve exact provenance through account-document preview."""

from dataclasses import replace

import pytest
from parsetrail.core.account_workspace import AccountWorkspaceReference
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from shiboken6 import isValid

from .test_account_charts import _point, _series, _snapshot
from .test_account_charts import chart as chart
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import choose_occu, occu_workspace
from .test_statement_browser import loaded


def dot_position(chart, scatter_index=0, point_index=0):
    scatter = chart._marker_items[scatter_index]
    return chart.plot.mapFromScene(scatter.mapToScene(scatter.points()[point_index].pos()))


def click_dot(qtbot, chart):
    chart.show()
    qtbot.wait(30)
    position = dot_position(chart)
    bounds = chart.plot.getViewBox().sceneBoundingRect()
    # A marker centered on the left plot boundary is half clipped. Native font
    # metrics can round its center into the axis by a fraction of a pixel.
    if chart.plot.mapToScene(position).x() < bounds.left():
        position += QPoint(1, 0)
    assert bounds.contains(chart.plot.mapToScene(position)), (position, chart.plot.mapToScene(position), bounds)
    qtbot.mouseClick(chart.plot.viewport(), Qt.RightButton, pos=position)
    qtbot.waitUntil(chart._point_menu.isVisible)
    return chart._point_menu


def test_source_dot_opens_its_exact_document_and_guides_are_compact(qtbot, chart):
    source = "a" * 64
    reference = AccountWorkspaceReference("original", "cash", source_sha256=source)
    chart.set_snapshot(
        _snapshot(_series("source_observed", (_point("point", references=(reference,)),))),
        document_titles={source: "Synthetic source statement"},
    )
    menu = click_dot(qtbot, chart)
    action = next(a for a in menu.actions() if a.text().startswith("Show document:"))
    assert "Synthetic source statement" in action.text()
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        qtbot.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
    assert emitted.args == [replace(reference, route="account_document")]
    assert getattr(chart.zero_line, "label", None) is None
    assert chart.today_line.label.angle == 90


def test_manual_value_and_overlap_do_not_invent_document_links(qtbot, chart):
    manual = AccountWorkspaceReference("dated_value", "cash", value_id=9)
    chart.set_snapshot(_snapshot(_series("reviewed_value", (_point("manual", references=(manual,)),))))
    menu = click_dot(qtbot, chart)
    assert not any(a.text().startswith("Show document:") for a in menu.actions())
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        action = next(a for a in menu.actions() if a.isEnabled())
        qtbot.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
    assert emitted.args == [manual]
    points = tuple(
        _point(str(i), references=(AccountWorkspaceReference("original", "cash", source_sha256=str(i) * 64),))
        for i in (1, 2)
    )
    chart.set_snapshot(_snapshot(_series("source_observed", points)))
    menu = click_dot(qtbot, chart)
    choices = [a.menu() for a in menu.actions() if a.menu()]
    assert len(choices) == 2
    assert choices[0].title() != choices[1].title()
    targets = [
        next(a.data()[2].source_sha256 for a in sub.actions() if a.text().startswith("Show document:"))
        for sub in choices
    ]
    assert set(targets) == {"1" * 64, "2" * 64}
    qtbot.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(choices[1].menuAction()).center())
    qtbot.waitUntil(choices[1].isVisible, timeout=3000)
    selected = next(a for a in choices[1].actions() if a.text().startswith("Show document:"))
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        qtbot.mouseClick(choices[1], Qt.LeftButton, pos=choices[1].actionGeometry(selected).center())
    assert emitted.args[0].source_sha256 == "2" * 64


def test_background_hidden_series_and_stale_menu_do_not_navigate(qtbot, chart):
    reference = AccountWorkspaceReference("original", "cash", source_sha256="a" * 64)
    snapshot = _snapshot(_series("source_observed", (_point("source", references=(reference,)),)))
    chart.set_snapshot(snapshot)
    menu = click_dot(qtbot, chart)
    old = next(a.data() for a in menu.actions() if a.text().startswith("Show document:"))
    chart.set_snapshot(replace(snapshot, profile_revision=2))
    # The same action context cannot activate in a replacement snapshot.
    from PySide6.QtGui import QAction

    stale = QAction(chart)
    stale.setData(old)
    chart._point_action(stale)
    assert chart._pending_point_route is None
    qtbot.mouseClick(chart.plot.viewport(), Qt.RightButton, pos=QPoint(120, 120))
    assert not menu.isVisible()
    chart.set_snapshot(_snapshot(_series("book", (_point("hidden", series="book", references=(reference,)),))))
    assert not chart._marker_items


def test_zoom_hits_only_visible_glyphs_and_disposes_overlap_menus(qtbot, chart):
    points = tuple(
        _point(str(i), references=(AccountWorkspaceReference("original", "cash", source_sha256=str(i) * 64),))
        for i in (1, 2)
    )
    chart.set_snapshot(_snapshot(_series("source_observed", points)))
    menu = click_dot(qtbot, chart)
    submenus = [a.menu() for a in menu.actions() if a.menu()]
    menu.close()
    chart.resize(1100, 800)
    chart.plot.setXRange(points[0].date.toordinal() - 1, points[0].date.toordinal() + 1, padding=0)
    click_dot(qtbot, chart)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(not isValid(submenu) for submenu in submenus)
    assert len(chart._point_submenus) == 2
    chart.dismiss_point_actions()
    # A glyph just outside the zoomed ViewBox still exists in its scatter item,
    # but clicking its scene position in the axis/margin must not open evidence.
    ordinal = points[0].date.toordinal()
    chart.plot.setXRange(ordinal + 0.1, ordinal + 5, padding=0)
    qtbot.wait(20)
    position = dot_position(chart)
    assert chart.plot.viewport().rect().contains(position)
    assert not chart.plot.getViewBox().sceneBoundingRect().contains(chart.plot.mapToScene(position))
    qtbot.mouseClick(chart.plot.viewport(), Qt.RightButton, pos=position)
    assert not menu.isVisible()


def test_multiple_documents_and_queued_action_cancelled_on_clear(qtbot, chart):
    references = tuple(AccountWorkspaceReference("original", "cash", source_sha256=str(i) * 64) for i in (1, 2))
    chart.set_snapshot(_snapshot(_series("source_observed", (_point("combined", references=references),))))
    menu = click_dot(qtbot, chart)
    actions = [a for a in menu.actions() if a.text().startswith("Show document:")]
    assert {a.data()[2].source_sha256 for a in actions} == {"1" * 64, "2" * 64}
    routed = []
    chart.routeRequested.connect(routed.append)
    chart._point_action(actions[0])
    assert chart._pending_point_route is not None
    chart.clear()
    qtbot.wait(10)
    assert not routed and chart._pending_point_route is None


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_dot_routes_to_documents_reveals_filter_and_loads_original(qtbot, qapp, tmp_path, journey_artifacts, size):
    from .qt_journey_helpers import JourneyArtifacts

    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    imported = workspace.import_files(paths, review_import=choose_occu)
    source = imported.files[0].source_sha256
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        view = window.account_workspace
        view.range_preset.setCurrentIndex(view.range_preset.findData(None))
        settled(qtbot, view, "overview", "history")
        chart = view._chart
        browser = window.account_documents_browser
        browser.search.setText("this filter hides the linked document")
        browser._toggle_preview()
        assert not browser._preview_visible
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        artifacts.capture("01-chart-before-evidence", window)
        context = (view.account_id, view.as_of.date(), view.range_preset.currentData())
        menu = click_dot(qtbot, chart)
        artifacts.capture("02-dot-context-menu", window)
        artifacts.capture("02a-menu-actions", menu)
        action = next(a for a in menu.actions() if a.text().startswith("Show document:"))
        qtbot.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
        qtbot.waitUntil(lambda: view.tabs.currentIndex() == view.DOCUMENTS)
        loaded(qtbot, browser)
        assert browser.selected_source == source
        assert browser._operation._source_sha256 == source
        assert browser.search.text() == "" and browser._preview_visible
        assert context == (view.account_id, view.as_of.date(), view.range_preset.currentData())
        artifacts.capture("03-supporting-document", window)
        view.tabs.setCurrentIndex(view.OVERVIEW)
        settled(qtbot, view, "overview", "history")
        assert view._chart.snapshot.account_id == "occu-checking"
        # Every scope/lifetime boundary cancels a queued menu action immediately,
        # before a replacement asynchronous history result could arrive.
        for change in (
            view.invalidate,
            lambda: view._range_changed(custom=False),
            lambda: view.set_active(False),
            lambda: view.tabs.setCurrentIndex(view.ACTIVITY),
        ):
            view.set_active(True)
            view.tabs.setCurrentIndex(view.OVERVIEW)
            settled(qtbot, view, "overview", "history")
            menu = click_dot(qtbot, chart)
            action = next(a for a in menu.actions() if a.text().startswith("Show document:"))
            chart._point_action(action)
            change()
            assert chart._pending_point_route is None
            assert not menu.isVisible()
        view.set_active(True)
        view.tabs.setCurrentIndex(view.OVERVIEW)
        settled(qtbot, view, "overview", "history")
        menu = click_dot(qtbot, chart)
        action = next(a for a in menu.actions() if a.text().startswith("Show document:"))
        chart._point_action(action)
        view.set_workspace(workspace)
        assert chart.snapshot is None and chart._pending_point_route is None
        assert not menu.isVisible()
    finally:
        dispose(qtbot, window)


def test_unavailable_or_wrong_account_source_preserves_document_selection(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    imported = workspace.import_files(paths, review_import=choose_occu)
    source = imported.files[0].source_sha256
    window = WorkspaceWindow(workspace)
    window.show()
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[1:]))
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        browser = window.account_documents_browser
        assert browser.reveal_source(source)
        browser.search.setText("hidden")
        selected = browser.selected_source
        for reference in (
            AccountWorkspaceReference("account_document", "occu-checking", source_sha256="e" * 64),
            AccountWorkspaceReference("account_document", "different-account", source_sha256=source),
        ):
            window._account_workspace_route(reference)
            assert view.tabs.currentIndex() == view.OVERVIEW
            assert browser.selected_source == selected and browser.search.text() == "hidden"
        assert len(messages) == 2 and all(title == "Supporting document unavailable" for title, _ in messages)
    finally:
        dispose(qtbot, window)
