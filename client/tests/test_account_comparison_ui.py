"""Locked comparison axes, exact evidence routing and selection context."""

from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.account_comparison import ComparisonItem, ComparisonSnapshot
from parsetrail.core.account_workspace import AccountWorkspaceInterval, AccountWorkspaceReference
from parsetrail.gui.account_comparison import AccountComparison
from parsetrail.gui.account_workspace import _AccountPicker
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QDate, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_account_charts import _point, _series, _snapshot
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import choose_occu, occu_workspace


def comparison_snapshot():
    items = []
    for number in range(4):
        key = f"loan-{number}"
        reference = AccountWorkspaceReference("original", key, source_sha256=str(number + 1) * 64)
        history = _snapshot(
            _series(
                "daily_reconstructed",
                (
                    _point("start", amount=-12000, series="daily_reconstructed"),
                    _point("next", day=3, amount=-10000, series="daily_reconstructed"),
                ),
            ),
            _series("source_observed", (_point("observed", day=2, amount=-11000, references=(reference,)),)),
            account_id=key,
            account_name=f"Practice loan {number + 1}",
            account_kind="liability",
            product_type="loan",
            tracking_scope="principal_component",
            intervals=(AccountWorkspaceInterval(date(2026, 11, 5 + number), date(2026, 11, 10 + number), "gap"),),
        )
        overview = SimpleNamespace(
            account=SimpleNamespace(name=history.account_name),
            institution_name="Synthetic bank",
            estimated_value_minor=None,
            reconstruction=SimpleNamespace(debit_minor=-10000),
            attention=(),
            latest_source_cutoff=date(2026, 11, 2),
            lifecycle_state="open",
        )
        items.append(ComparisonItem(key, overview, history))
    return ComparisonSnapshot(
        tuple(i.account_id for i in items),
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2026, 11, 30),
        1,
        tuple(items),
        (),
    )


@pytest.fixture
def comparison(qtbot):
    view = AccountComparison()
    view.resize(900, 700)
    view.set_snapshot(comparison_snapshot())
    view.show()
    qtbot.wait(30)
    yield view
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(view)


def test_all_date_axes_lock_from_nonfirst_panel_and_mode_switch_keeps_window(comparison, qtbot):
    assert len({comparison._color(i.account_id) for i in comparison.snapshot.items}) == 4
    assert comparison.table.item(0, 1).text() == "100.00 USD"
    assert comparison.table.item(0, 2).text() == "Principal owed"
    target = (date(2026, 11, 2).toordinal() + 0.25, date(2026, 11, 12).toordinal() + 0.75)
    comparison.plots[0].setXRange(*target, padding=0)
    comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
    qtbot.wait(10)
    assert len(comparison.plots) == 4
    assert all(p.viewRange()[0] == pytest.approx(target) for p in comparison.plots)
    other = (target[0] + 1, target[1] - 1)
    comparison.plots[2].setXRange(*other, padding=0)
    assert all(p.viewRange()[0] == pytest.approx(other) for p in comparison.plots)
    comparison.mode.setCurrentIndex(comparison.mode.findData("overlay"))
    assert comparison.plots[0].viewRange()[0] == pytest.approx(other)
    assert "only" in comparison.coverage.text()
    first = tuple(band.getRegion() for _, band in comparison._bands)
    comparison.table.selectRow(2)
    assert first != tuple(band.getRegion() for _, band in comparison._bands)


@pytest.mark.parametrize("mode", ["overlay", "stacked"])
def test_historical_cutoff_label_stays_inside_visible_band(comparison, qtbot, mode):
    comparison.mode.setCurrentIndex(comparison.mode.findData(mode))
    cutoff = comparison.snapshot.as_of.toordinal() + 1
    today = date.today().toordinal()
    assert "Data through 2026-11-30; later dates not evaluated" in comparison.status.text()
    comparison.set_visible_window((cutoff - 1, today))
    qtbot.wait(20)
    for plot, label, start, _end in comparison._cutoff_labels:
        assert label.isVisible()
        assert label.toPlainText() == "After cutoff\nNot evaluated"
        rectangle = label.mapRectToScene(label.boundingRect())
        viewport = plot.getViewBox().sceneBoundingRect()
        band_left = plot.getViewBox().mapViewToScene(QPointF(start, 0)).x()
        assert rectangle.left() >= band_left
        assert rectangle.right() < viewport.right()
        assert rectangle.top() >= viewport.top()
    comparison.set_visible_window((cutoff - 20, cutoff - 1))
    assert all(not label.isVisible() for _, label, _, _ in comparison._cutoff_labels)
    comparison.set_visible_window((cutoff - 1000, cutoff + 0.01))
    assert all(not label.isVisible() for _, label, _, _ in comparison._cutoff_labels)
    assert "later dates not evaluated" in comparison.status.text()


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_four_stacked_native_panels_scroll_and_wheel_from_second_locks_dates(
    comparison, qtbot, qapp, journey_artifacts, size
):
    comparison.resize(*size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-four-overlaid-accounts", comparison)
    oldplots = list(comparison.plots)
    comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
    qtbot.wait(20)
    second = comparison.plots[1]
    comparison.scroll.ensureWidgetVisible(second)
    qtbot.wait(20)
    before = comparison.visible_window()
    point = second.mapFromScene(second.getViewBox().sceneBoundingRect().center())
    event = QWheelEvent(
        QPointF(point),
        QPointF(second.viewport().mapToGlobal(point)),
        QPoint(),
        QPoint(0, 120),
        Qt.NoButton,
        Qt.NoModifier,
        Qt.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(second.viewport(), event)
    assert comparison.visible_window() != before
    assert all(plot.viewRange()[0] == pytest.approx(comparison.visible_window()) for plot in comparison.plots)
    artifacts.capture("02-four-stacked-accounts", comparison)
    assert (comparison.width(), comparison.height()) == size
    assert "Each chart" in comparison.coverage.text()
    oldplots.extend(comparison.plots)
    comparison.mode.setCurrentIndex(comparison.mode.findData("overlay"))
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(not isValid(plot) for plot in oldplots)


def test_stacked_actual_dot_routes_only_its_account_and_stale_action_is_cancelled(qtbot, comparison):
    comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
    qtbot.wait(20)
    plot, scatter, item = comparison._markers[-1]
    comparison.scroll.ensureWidgetVisible(plot)
    qtbot.wait(20)
    position = plot.mapFromScene(scatter.mapToScene(scatter.points()[0].pos()))
    qtbot.mouseClick(plot.viewport(), Qt.RightButton, pos=position)
    qtbot.waitUntil(comparison._menu.isVisible)
    assert comparison._menu.actions()[0].text().startswith("Practice loan 4")
    action = next(a for a in comparison._menu.actions() if a.text() == "Show document")
    stale_context = action.data()
    with qtbot.waitSignal(comparison.routeRequested) as emitted:
        qtbot.mouseClick(comparison._menu, Qt.LeftButton, pos=comparison._menu.actionGeometry(action).center())
    assert emitted.args[0].account_id == "loan-3" and emitted.args[0].source_sha256 == "4" * 64
    comparison.set_loading(("loan-0", "loan-3"))
    stale = QAction(comparison)
    stale.setData(stale_context)
    comparison._action(stale)
    assert comparison._pending_route is None


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_comparison_real_sources_picker_filter_drilldown_and_return(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    assert workspace.import_files(paths, review_import=choose_occu).files[0].status == "imported"
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        settled(qtbot, window.account_workspace, "overview", "history")
        view = window.account_workspace
        steps = ModalSteps(qtbot)

        def choose(dialog):
            for i in range(dialog.list.count()):
                dialog.list.item(i).setCheckState(Qt.Checked)
            buttons = dialog.findChild(QDialogButtonBox)
            qtbot.mouseClick(buttons.button(QDialogButtonBox.Ok), Qt.LeftButton)

        steps.arm((_AccountPicker, choose))
        qtbot.mouseClick(view.select_accounts, Qt.LeftButton)
        steps.finish()
        settled(qtbot, view, "comparison")
        assert len(view.selected_ids) == 2 and view.account_id is None
        assert view._comparison.table.rowCount() == 2
        identities = view.selected_ids
        assert not window.close_account_action.isEnabled() and not window.edit_financial_account_action.isEnabled()
        if size[0] >= 1280:
            first, second = window.accounts_list.item(0), window.accounts_list.item(1)
            qtbot.mouseClick(
                window.accounts_list.viewport(), Qt.LeftButton, pos=window.accounts_list.visualItemRect(first).center()
            )
            assert len(view.selected_ids) == 1
            qtbot.mouseClick(
                window.accounts_list.viewport(),
                Qt.LeftButton,
                Qt.ControlModifier,
                pos=window.accounts_list.visualItemRect(second).center(),
            )
            settled(qtbot, view, "comparison")
            assert len(view.selected_ids) == 2
            qtbot.mouseClick(
                window.accounts_list.viewport(), Qt.LeftButton, pos=window.accounts_list.visualItemRect(first).center()
            )
            qtbot.mouseClick(
                window.accounts_list.viewport(),
                Qt.LeftButton,
                Qt.ShiftModifier,
                pos=window.accounts_list.visualItemRect(second).center(),
            )
            settled(qtbot, view, "comparison")
            assert view.selected_ids == identities
        view.search.setText("unrelated filter")
        assert view.selected_ids == identities
        view.search.clear()
        comparison = view._comparison
        target = (date(2026, 1, 3).toordinal(), date(2026, 1, 29).toordinal())
        comparison.plots[0].setXRange(*target, padding=0)
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        artifacts.capture("01-overlay-comparison", window)
        comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
        artifacts.capture("02-stacked-comparison", window)
        assert (window.width(), window.height()) == size
        assert all(p.viewRange()[0] == pytest.approx(target) for p in comparison.plots)
        qtbot.mouseClick(comparison.open_button, Qt.LeftButton)
        settled(qtbot, view, "overview", "history")
        assert len(view.selected_ids) == 1 and view.back_comparison.isVisible()
        original_controls = (view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
        view.as_of.setDate(QDate(2026, 2, 1))
        view.range_preset.setCurrentIndex(view.range_preset.findData(90))
        settled(qtbot, view, "overview", "history")
        qtbot.mouseClick(view.back_comparison, Qt.LeftButton)
        settled(qtbot, view, "comparison")
        assert view.selected_ids == identities and comparison.visible_window() == pytest.approx(target)
        assert original_controls == (view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
        view._save_presentation()
        window.refresh()
        wait_for_inventory(window)
        settled(qtbot, view, "comparison")
        assert view.selected_ids == identities
        qtbot.mouseClick(view.clear_selection, Qt.LeftButton)
        assert not view.selected_ids and view.account_id is None and view.identity.text() == "Select an account"
        window.refresh()
        wait_for_inventory(window)
        assert not view.selected_ids and view.account_id is None
    finally:
        dispose(qtbot, window)
