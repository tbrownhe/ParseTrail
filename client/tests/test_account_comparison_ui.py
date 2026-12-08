"""Locked comparison axes, exact evidence routing and selection context."""

from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pyqtgraph as pg
import pytest
from parsetrail.core.account_comparison import ComparisonItem, ComparisonSnapshot
from parsetrail.core.account_workspace import AccountWorkspaceInterval, AccountWorkspaceReference
from parsetrail.gui.account_charts import AccountHistoryChart
from parsetrail.gui.account_comparison import AccountComparison
from parsetrail.gui.account_workspace import _AccountPicker
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QDate, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_account_charts import _import_wells_history, _point, _series, _snapshot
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
    assert "all selected accounts have coverage gaps" in comparison.coverage.text()
    first = tuple(band.getRegion() for _, band in comparison._bands)
    assert first == ((date(2026, 11, 8).toordinal(), date(2026, 11, 10).toordinal()),)
    comparison.table.selectRow(2)
    assert first == tuple(band.getRegion() for _, band in comparison._bands)


def test_overlay_intersects_merged_gaps_but_stacked_retains_each_account(comparison):
    snapshot = comparison.snapshot
    first, second = snapshot.items[:2]

    def gap(a, b):
        return AccountWorkspaceInterval(date(2026, 11, a), date(2026, 11, b), "gap")

    first = replace(first, history=replace(first.history, intervals=(gap(1, 5), gap(5, 10), gap(20, 25))))
    second = replace(second, history=replace(second.history, intervals=(gap(3, 7), gap(8, 22))))
    comparison.set_snapshot(replace(snapshot, account_ids=(first.account_id, second.account_id), items=(first, second)))

    def regions():
        return tuple(tuple(band.getRegion()) for _, band in comparison._bands)

    expected = ((3, 7), (8, 10), (20, 22))
    assert regions() == tuple(tuple(date(2026, 11, day).toordinal() for day in pair) for pair in expected)
    comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
    assert len(regions()) == 4
    comparison.mode.setCurrentIndex(comparison.mode.findData("overlay"))
    second = replace(second, history=replace(second.history, intervals=()))
    comparison.set_snapshot(replace(snapshot, account_ids=(first.account_id, second.account_id), items=(first, second)))
    assert not regions()
    second = replace(second, history=None, error="Unavailable")
    comparison.set_snapshot(replace(snapshot, account_ids=(first.account_id, second.account_id), items=(first, second)))
    assert not regions()
    assert "unavailable" in comparison.coverage.text().lower()


def test_gap_and_uncertain_adjacent_boundaries_remain_separate(comparison):
    snapshot = comparison.snapshot
    first, second = snapshot.items[:2]

    def interval(a, b, kind):
        return AccountWorkspaceInterval(date(2026, 11, a), date(2026, 11, b), kind)

    first = replace(
        first, history=replace(first.history, intervals=(interval(1, 5, "gap"), interval(5, 10, "uncertain_coverage")))
    )
    second = replace(
        second,
        history=replace(second.history, intervals=(interval(1, 7, "gap"), interval(7, 12, "uncertain_coverage"))),
    )
    comparison.set_snapshot(replace(snapshot, account_ids=(first.account_id, second.account_id), items=(first, second)))
    regions = {band.data(0): band.getRegion() for _, band in comparison._bands}
    assert regions == {
        "gap": (date(2026, 11, 1).toordinal(), date(2026, 11, 5).toordinal()),
        "uncertain_coverage": (date(2026, 11, 5).toordinal(), date(2026, 11, 10).toordinal()),
    }
    assert all(
        band.brush.style() == (Qt.BDiagPattern if band.data(0) == "uncertain_coverage" else Qt.SolidPattern)
        for _, band in comparison._bands
    )


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_parsed_wells_history_matches_single_and_stacked_and_known_statement_clears_overlay(
    comparison, qtbot, qapp, tmp_path, journey_artifacts, size
):
    from pathlib import Path

    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.source_pipeline import build_source_evidence

    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

    profile = tmp_path / "parsed-coverage.db"
    definition = (
        Path(__file__).parents[2] / "devtools/parser_engine_pilot/occu-bank-pilot-definition.json"
    ).read_bytes()
    content = pdf_document(
        (
            text_page(
                "Oregon Community Credit Union MemberNumber",
                "FROM 03/01/26",
                "TO 03/31/26",
                "XXXXXX1234 - PRIMARY SAVINGS .",
                "Previous Balance.................... $100.00",
                "Ending Balance...................... $100.00",
                "XXXXXX5678 - REMARKABLE CHECKING .",
                "Previous Balance.................... $200.00",
                "Ending Balance...................... $195.00",
                "03/10 # Payment ($5.00) $195.00",
            ),
        )
    )
    with ProfileStore.create(profile) as store:
        _import_wells_history(store)
        store.add_financial_account(
            FinancialAccount("cash", "Covered checking", "asset", None, product_type="checking")
        )
        evidence = build_source_evidence(content, definition, suffix=".pdf")
        store.import_source(content, definition, evidence, suffix=".pdf")
        section = next(item for item in evidence.payload.accounts if item.source_identity == "5678")
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "cash")
        scope = {"start": date(2025, 12, 6), "end": date(2026, 12, 7), "as_of": date(2026, 12, 6)}
        snapshot = store.account_comparison_snapshot(("loan", "cash"), **scope)
        single_snapshot = store.account_history_snapshot("loan", point_budget=10000, **scope)
        assert store.connection.execute("SELECT COUNT(*) FROM SourceFacts WHERE start_iso IS NULL").fetchone() == (2,)
        assert store.connection.execute("SELECT COUNT(*) FROM SourceFacts WHERE start_iso IS NOT NULL").fetchone() == (
            1,
        )
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)

    def bands(plot):
        return sorted(
            (band.data(0), band.getRegion(), band.brush.style(), band.brush.color().getRgb())
            for band in plot.getPlotItem().items
            if isinstance(band, pg.LinearRegionItem) and band.data(0) in {"gap", "uncertain_coverage"}
        )

    def days(a, b):
        return (date.fromisoformat(a).toordinal(), date.fromisoformat(b).toordinal())

    single = AccountHistoryChart()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        single.resize(*size)
        single.set_snapshot(single_snapshot)
        single.show()
        qtbot.wait(30)
        expected_single = [
            ("gap", days("2025-12-06", "2026-01-15"), Qt.SolidPattern, (90, 90, 90, 35)),
            ("gap", days("2026-12-01", "2026-12-07"), Qt.SolidPattern, (90, 90, 90, 35)),
            ("uncertain_coverage", days("2026-01-15", "2026-12-01"), Qt.BDiagPattern, (90, 125, 150, 45)),
        ]
        assert bands(single.plot) == expected_single
        artifacts.capture("01-parsed-wells-single", single)
        single.hide()
        comparison.resize(*size)
        comparison.set_snapshot(snapshot)
        assert bands(comparison.plots[0]) == [
            *expected_single[:2],
            ("uncertain_coverage", days("2026-01-15", "2026-03-01"), Qt.BDiagPattern, (90, 125, 150, 45)),
            ("uncertain_coverage", days("2026-04-01", "2026-12-01"), Qt.BDiagPattern, (90, 125, 150, 45)),
        ]
        assert "statement periods uncertain" in comparison.table.item(0, 4).text()
        assert "Hatched" in comparison.coverage.text()
        artifacts.capture("02-parsed-wells-overlay", comparison)
        comparison.mode.setCurrentIndex(comparison.mode.findData("stacked"))
        qtbot.wait(30)
        assert bands(comparison.plots[0]) == expected_single
        assert bands(comparison.plots[1]) == [
            ("gap", days("2025-12-06", "2026-03-01"), Qt.SolidPattern, (90, 90, 90, 35)),
            ("gap", days("2026-04-01", "2026-12-07"), Qt.SolidPattern, (90, 90, 90, 35)),
        ]
        artifacts.capture("03-parsed-wells-stacked", comparison)
        for plot in (single.plot, *comparison.plots):
            assert not any(
                isinstance(i, pg.TextItem) and "Not evaluated" in i.toPlainText() for i in plot.getPlotItem().items
            )
            assert any(
                isinstance(i, pg.LinearRegionItem) and i.data(0) == "outside_inspection"
                for i in plot.getPlotItem().items
            )
        assert "not evaluated" in single.scope_label.text() and "not evaluated" in comparison.status.text()
    finally:
        single.close()
        single.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(single)


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_ending_markers_same_date_keep_accounts_and_date_basis_visible(
    comparison, qtbot, qapp, journey_artifacts, size
):
    comparison.resize(*size)
    snapshot = comparison.snapshot
    labels = ("Closed", "Closed (inferred)", "Sold", "Closed by 2026-11-20 · actual date unknown")
    items = []
    for item, label in zip(snapshot.items, labels, strict=True):
        point = _point("ending", day=20, amount=None, series="account_ending", basis=label)
        items.append(
            replace(
                item, history=replace(item.history, series=(*item.history.series, _series("account_ending", (point,))))
            )
        )
    comparison.set_snapshot(replace(snapshot, items=tuple(items)))
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    for mode in ("overlay", "stacked"):
        comparison.mode.setCurrentIndex(comparison.mode.findData(mode))
        comparison.set_visible_window((date(2026, 11, 10).toordinal(), date(2026, 11, 20).toordinal()))
        qtbot.wait(20)
        rectangles = []
        for plot in comparison.plots:
            lines = [i for i in plot.items() if isinstance(i, pg.InfiniteLine) and i.data(0)]
            assert len(lines) == (4 if mode == "overlay" else 1)
            for line in lines:
                rectangle = line.label.mapRectToScene(line.label.boundingRect())
                viewport = plot.getViewBox().sceneBoundingRect()
                assert rectangle.right() <= viewport.right() + 1
                assert rectangle.top() >= viewport.top() - 1
                assert rectangle.bottom() <= viewport.bottom() + 1
                assert line.label.angle == 90 and line.pen.style() == Qt.DotLine
                rectangles.append(rectangle)
        if mode == "overlay":
            assert all(not a.intersects(b) for i, a in enumerate(rectangles) for b in rectangles[i + 1 :]), rectangles
        else:
            comparison.scroll.ensureWidgetVisible(comparison.plots[-1])
        artifacts.capture(f"endings-{mode}", comparison)


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_near_today_endings_reserve_visible_pixels_through_zoom_resize_and_mode_changes(
    comparison, qtbot, qapp, journey_artifacts, size
):
    today = date.today()
    comparison.resize(*size)
    snapshot = comparison.snapshot
    items = []
    for index, item in enumerate(snapshot.items):
        day = today - timedelta(days=index + 1)
        label = f"Closed by {day} · actual date unknown" if index == 0 else "Closed (inferred)"
        point = replace(_point("ending", amount=None, series="account_ending", basis=label), date=day)
        items.append(
            replace(
                item, history=replace(item.history, series=(*item.history.series, _series("account_ending", (point,))))
            )
        )
    comparison.set_snapshot(
        replace(snapshot, start=date(2018, 1, 1), end=today + timedelta(days=1), as_of=today, items=tuple(items))
    )
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    for mode in ("overlay", "stacked", "overlay"):
        comparison.mode.setCurrentIndex(comparison.mode.findData(mode))
        for days in (None, 14):
            target = (
                (today - timedelta(days=days)).toordinal() if days else date(2018, 1, 1).toordinal(),
                today.toordinal(),
            )
            comparison.set_visible_window(target)
            qtbot.wait(20)
            for plot in comparison.plots:
                guides = [
                    i
                    for i in plot.getPlotItem().items
                    if isinstance(i, pg.InfiniteLine) and getattr(i, "label", None) is not None
                ]
                assert any(i.label.toPlainText() == "Today" for i in guides)
                rectangles = [i.label.mapRectToScene(i.label.boundingRect()) for i in guides]
                assert all(
                    not a.intersects(b) for index, a in enumerate(rectangles) for b in rectangles[index + 1 :]
                ), (
                    mode,
                    days,
                    [
                        (i.label.toPlainText(), i.label.anchors, i.label.mapRectToScene(i.label.boundingRect()))
                        for i in guides
                    ],
                )
                assert all(i.value() == i.data(0).date.toordinal() for i in guides if i.data(0))
                assert all(
                    rectangle.right() <= plot.getViewBox().sceneBoundingRect().right() + 1 for rectangle in rectangles
                )
            if days is None:
                artifacts.capture(f"near-today-{mode}", comparison)
        comparison.resize(1280 if comparison.width() == 900 else 900, size[1])


@pytest.mark.parametrize("mode", ["overlay", "stacked"])
def test_historical_cutoff_band_retains_persistent_qualification_without_plot_label(comparison, qtbot, mode):
    comparison.mode.setCurrentIndex(comparison.mode.findData(mode))
    cutoff = comparison.snapshot.as_of.toordinal() + 1
    today = date.today().toordinal()
    assert "Data through 2026-11-30; later dates not evaluated" in comparison.status.text()
    comparison.set_visible_window((cutoff - 1, today))
    qtbot.wait(20)
    for plot in comparison.plots:
        bands = [
            i
            for i in plot.getPlotItem().items
            if isinstance(i, pg.LinearRegionItem) and i.data(0) == "outside_inspection"
        ]
        assert len(bands) == 1 and bands[0].getRegion() == (cutoff, today)
        assert not any(
            isinstance(i, pg.TextItem) and "Not evaluated" in i.toPlainText() for i in plot.getPlotItem().items
        )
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
def test_comparison_real_sources_picker_filter_drilldown_and_return(
    qtbot, qapp, tmp_path, journey_artifacts, size, monkeypatch
):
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
        for route, method in (("account_closure", "_close_account"), ("account_edit", "_edit_selected_account")):
            inspected = []
            monkeypatch.setattr(window, method, lambda inspected=inspected: inspected.append(view.account_id))
            # The linked account differs from the current list row; hidden
            # selection must still target the reference and preserve Back.
            target_account = identities[-1]
            view.search.setText("no visible matches")
            window._account_workspace_route(AccountWorkspaceReference(route, target_account, event_id="test-ending"))
            assert inspected == [target_account]
            assert view.selected_ids == (target_account,) and view.back_comparison.isVisible()
            view.back_comparison.click()
            settled(qtbot, view, "comparison")
            assert view.selected_ids == identities and comparison.visible_window() == pytest.approx(target)
            assert original_controls == (view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
            view.search.clear()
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
