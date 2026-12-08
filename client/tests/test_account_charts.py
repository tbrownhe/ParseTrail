"""Exact, accessible account-history presentation against synthetic DTOs."""

from dataclasses import replace
from datetime import date, timedelta

import pyqtgraph as pg
import pytest
from parsetrail.core.account_workspace import (
    AccountDailyBalanceReconstruction,
    AccountDailyBalanceReferenceChange,
    AccountDailyBalanceResidual,
    AccountHistorySnapshot,
    AccountWorkspaceInterval,
    AccountWorkspacePoint,
    AccountWorkspaceReference,
    AccountWorkspaceSeries,
)
from parsetrail.gui.account_charts import AccountHistoryChart, CalendarAxis, _event_line
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from shiboken6 import isValid


def _point(key, day=1, amount=100, series="source_observed", **kwargs):
    return AccountWorkspacePoint(
        key, date(2026, 11, day), amount, series, kwargs.pop("basis", "Statement closing"), **kwargs
    )


def _series(series_id, points, **kwargs):
    amounts = [p.debit_minor for p in points if p.debit_minor is not None]
    return AccountWorkspaceSeries(
        series_id,
        series_id.replace("_", " ").capitalize(),
        tuple(points),
        len(points),
        min(amounts, default=None),
        max(amounts, default=None),
        **kwargs,
    )


def _snapshot(*series, **kwargs):
    count = sum(s.total_count for s in series)
    return replace(
        AccountHistorySnapshot(
            "cash",
            "Synthetic account",
            "asset",
            "cash",
            "USD",
            "account_total",
            date(2026, 11, 1),
            date(2026, 12, 1),
            date(2026, 11, 30),
            1,
            tuple(series),
            (),
            count,
            count,
            False,
        ),
        **kwargs,
    )


@pytest.fixture
def chart(qtbot):
    widget = AccountHistoryChart()
    widget.resize(900, 700)
    qtbot.addWidget(widget)
    yield widget
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_exact_liability_details_sort_and_reference_handoff(chart, qtbot):
    enormous = 2**53 + 1
    reference = AccountWorkspaceReference("original", "card", source_sha256="a" * 64, row_id="closing")
    chart.set_snapshot(
        _snapshot(
            _series(
                "source_observed",
                (
                    _point("large", amount=-enormous, references=(reference,)),
                    _point("small", day=2, amount=-900),
                    _point("unknown", day=3, amount=None),
                    _point("adjacent", day=4, amount=-(enormous + 1)),
                ),
            ),
            account_kind="liability",
        )
    )
    assert "amount owed" in chart.scope_label.text()
    assert chart.model.data(chart.model.index(0, 1)) == "90,071,992,547,409.93 USD"
    chart.table.sortByColumn(1, Qt.AscendingOrder)
    ids = [chart.model.rows[chart.proxy.mapToSource(chart.proxy.index(i, 0)).row()].point.point_id for i in range(4)]
    assert ids == ["unknown", "small", "large", "adjacent"]
    chart.table.setCurrentIndex(chart.proxy.mapFromSource(chart.model.index(0, 0)))
    assert "90,071,992,547,409.93 USD" in chart.details.toPlainText()
    assert reference.source_sha256 in chart.details.toPlainText()
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        chart.open_button.click()
    assert emitted.args == [reference]
    chart.show()
    qtbot.wait(10)
    chart.table.setFocus()
    qtbot.keyClick(chart.table, Qt.Key_C, Qt.ControlModifier)
    from PySide6.QtWidgets import QApplication

    assert chart.details.toPlainText() == QApplication.clipboard().text()


def test_observations_have_no_line_book_is_optional_and_unknown_splits(chart):
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (_point("o1"), _point("o2", day=4, amount=500))),
            _series(
                "book",
                (
                    _point("b1", series="book"),
                    _point("b2", day=2, amount=None, series="book", status="unknown"),
                    _point("b3", day=3, amount=600, series="book"),
                ),
                qualification="Opening-based reviewed position; recorded movements only.",
            ),
        )
    )
    assert chart.model.rowCount() == 2
    assert len(chart.plot.listDataItems()) == 1
    assert chart.plot.listDataItems()[0].opts["pen"] is None
    chart.book_toggle.setChecked(True)
    assert chart.model.rowCount() == 5
    plotted = chart.plot.listDataItems()
    assert len(plotted) == 3
    assert all(len(item.xData) == 1 for item in plotted[1:])
    assert "Opening-based" in chart.status_label.text()


def test_tangible_segments_audit_and_ownership_never_fabricate_zero(chart):
    estimates = (
        _point("e1", amount=10000, segment_id="one"),
        _point("e2", day=5, amount=10500, segment_id="one"),
        _point("e3", day=9, amount=8000, segment_id="two"),
        _point("e4", day=12, amount=8100, segment_id="two"),
    )
    chart.set_snapshot(
        _snapshot(
            _series(
                "tangible_estimated", estimates, qualification="Entered annual rate; actual days / 365; cent rounded."
            ),
            _series("tangible_audit", (_point("old", amount=20000, status="corrected"),)),
            _series("ownership", (_point("sold", day=13, amount=None, basis="Ownership ends (exclusive)"),)),
            product_type="tangible_asset",
        )
    )
    items = chart.plot.listDataItems()
    assert len(items) == 2
    assert [list(item.xData) for item in items] == [
        [date(2026, 11, day).toordinal() for day in (1, 5)],
        [date(2026, 11, day).toordinal() for day in (9, 12)],
    ]
    assert all(0 not in item.yData for item in items)
    assert all(item.opts["pen"].style() == Qt.DashLine for item in items)
    chart.audit_toggle.setChecked(True)
    assert len(chart.plot.listDataItems()) == 3
    assert chart.plot.listDataItems()[-1].opts["pen"] is None
    assert chart.plot.listDataItems()[-1].opts["symbol"] == "x"


@pytest.mark.parametrize("width,height", [(900, 700), (1280, 800)])
def test_ending_lines_have_rotated_date_basis_labels_and_exact_unknown_status_date(
    chart, qtbot, journey_artifacts, width, height
):
    ref = AccountWorkspaceReference("asset_event", "cash", event_id="sale-1")
    sold = _point("sold", day=13, amount=None, series="account_ending", basis="Sold", references=(ref,))
    unknown = _point(
        "closed",
        day=20,
        amount=None,
        series="account_ending",
        basis="Closed by 2026-11-20 · actual date unknown",
        status="unknown",
    )
    chart.resize(width, height)
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (_point("balance", amount=10000),)),
            _series("account_ending", (sold, unknown)),
            _series("ownership", (replace(sold, series="ownership"),)),
        )
    )
    chart.show()
    qtbot.wait(30)
    lines = sorted(
        (item for item in chart.plot.items() if isinstance(item, pg.InfiniteLine) and item.data(0)),
        key=lambda line: line.value(),
    )
    assert len(lines) == 2
    assert [line.value() for line in lines] == [sold.date.toordinal(), unknown.date.toordinal()]
    assert all(line.pen.style() == Qt.DotLine and line.label.angle == 90 for line in lines)
    assert "actual date unknown" in lines[-1].label.toPlainText()
    assert chart.grab().save(str(journey_artifacts / f"ending-lines-{width}.png"))
    chart.plot.setXRange(unknown.date.toordinal() - 6, unknown.date.toordinal(), padding=0)
    qtbot.wait(20)
    rectangle = lines[-1].label.mapRectToScene(lines[-1].label.boundingRect())
    viewport = chart.plot.getViewBox().sceneBoundingRect()
    assert rectangle.right() <= viewport.right() + 1
    assert rectangle.top() >= viewport.top() - 1
    assert chart.grab().save(str(journey_artifacts / f"ending-label-zoom-{width}.png"))


def test_ending_label_preserves_literal_braces_in_names_and_evidence(chart):
    point = _point("closure", amount=None, basis="Closed {case} at {value}")
    line = _event_line(point, account_name="Retirement {IRA}")
    chart.plot.addItem(line)
    assert line.label.toPlainText() == "Retirement {IRA}\nClosed {case} at {value}"
    assert "Retirement {IRA}" in line.toolTip() and "{value}" in line.toolTip()


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_yesterday_closure_label_does_not_collide_with_today_on_eight_year_axis(chart, qtbot, journey_artifacts, size):
    today = date.today()
    yesterday = today - timedelta(days=1)
    point = replace(
        _point("closed", amount=None, series="account_ending", basis=f"Closed by {yesterday} · actual date unknown"),
        date=yesterday,
    )
    chart.resize(*size)
    chart.set_snapshot(
        _snapshot(
            _series("account_ending", (point,)), start=date(2018, 1, 1), end=today + timedelta(days=1), as_of=today
        )
    )
    chart.show()
    for days in (None, 14):
        start = today - timedelta(days=days) if days else date(2018, 1, 1)
        chart.plot.setXRange(start.toordinal(), today.toordinal(), padding=0)
        qtbot.wait(20)
        line = next(
            item for item in chart.plot.getPlotItem().items if isinstance(item, pg.InfiniteLine) and item.data(0)
        )
        event_rectangle = line.label.mapRectToScene(line.label.boundingRect())
        today_rectangle = chart.today_line.label.mapRectToScene(chart.today_line.label.boundingRect())
        assert not event_rectangle.intersects(today_rectangle)
        assert line.value() == yesterday.toordinal()
        assert event_rectangle.top() >= chart.plot.getViewBox().sceneBoundingRect().top() - 1
        assert chart.grab().save(
            str(journey_artifacts / f"yesterday-closure-{size[0]}-{'zoom' if days else 'all'}.png")
        )
    chart.resize(1280 if size[0] == 900 else 900, size[1])
    qtbot.wait(20)
    assert not line.label.mapRectToScene(line.label.boundingRect()).intersects(
        chart.today_line.label.mapRectToScene(chart.today_line.label.boundingRect())
    )


@pytest.mark.parametrize("series_id", ["daily_reconstructed", "book"])
def test_daily_step_holds_previous_close_until_actual_change_date(chart, series_id):
    points = (
        _point("first", day=1, amount=10000, series=series_id),
        _point("change", day=10, amount=8000, series=series_id),
        _point("end", day=30, amount=8000, series=series_id),
    )
    if series_id == "book":
        chart.book_toggle.setChecked(True)
    chart.set_snapshot(_snapshot(_series(series_id, points)))
    path = chart.plot.listDataItems()[0].curve.getPath()
    vertices = [(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]
    first, change, last = [date(2026, 11, day).toordinal() for day in (1, 10, 30)]
    assert vertices[:4] == [(first, 100), (change, 100), (change, 80), (last, 80)]


def test_reconstruction_default_exact_residuals_and_reference_handoff(chart, qtbot):
    route = AccountWorkspaceReference("dated_value", "loan", value_id=17)
    anchor = _point("anchor", day=5, amount=-11000, series="reviewed_value", references=(route,))
    observation = _point("comparison", day=10, amount=-14000)
    metadata = AccountDailyBalanceReconstruction(
        "known",
        date(2026, 11, 30),
        -11000,
        (anchor,),
        date(2026, 11, 1),
        (AccountDailyBalanceResidual(observation, -11000, -3000),),
        ("End-of-day reference; carried forward through gaps; current accounting-date restatement",),
    )
    points = tuple(
        _point(f"day:{day}", day=day, amount=-11000, series="daily_reconstructed", references=(route,))
        for day in (5, 10, 30)
    )
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (observation,)),
            _series("daily_reconstructed", points),
            account_kind="liability",
            tracking_scope="principal_component",
            reconstruction=metadata,
        )
    )
    assert chart.reconstruction_toggle.isChecked()
    assert chart.model.rowCount() == 4 and len(chart.plot.listDataItems()) == 2
    assert "amount owed" in chart.scope_label.text()
    assert "disagree" in chart.status_label.text()
    chart.table.setCurrentIndex(chart.proxy.mapFromSource(chart.model.index(0, 0)))
    assert "reference minus reconstruction: 30.00 USD" in chart.details.toPlainText()
    chart.scope_details_button.click()
    assert "End-of-day reference: 2026-11-05" in chart.details.toPlainText()
    assert "carried forward through gaps" in chart.details.toPlainText()
    assert "30.00 USD" in chart.details.toPlainText()
    chart.reconstruction_toggle.setChecked(False)
    assert chart.model.rowCount() == 1
    assert "Teal steps" not in chart.status_label.text()
    chart.reconstruction_toggle.setChecked(True)
    chart.table.setCurrentIndex(chart.proxy.mapFromSource(chart.model.index(1, 0)))
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        chart.open_button.click()
    assert emitted.args == [route]


@pytest.mark.parametrize("status", ["missing", "conflict"])
def test_unavailable_reconstruction_has_actionable_qualified_state(chart, qtbot, status):
    metadata = AccountDailyBalanceReconstruction(status, date(2026, 11, 30), None)
    chart.set_snapshot(_snapshot(reconstruction=metadata))
    assert not chart.reconstruction_toggle.isEnabled()
    chart.show()
    qtbot.wait(10)
    assert chart.plot.isVisible()
    assert chart.model.rowCount() == 0
    assert chart.zero_line.value() == 0
    assert chart.today_line.value() == date.today().toordinal()
    assert (
        "record a dated balance" if status == "missing" else "conflicting latest balance"
    ) in chart.status_label.text()


@pytest.mark.parametrize("width,height", [(900, 800), (1280, 900)])
def test_source_balance_handoffs_are_separate_paths_with_exact_details(chart, qtbot, journey_artifacts, width, height):
    reference = AccountWorkspaceReference("original", "card", source_sha256="a" * 64)
    old = _point("old", amount=-10000)
    new = _point("new", day=10, amount=-20000, references=(reference,))
    change = AccountDailyBalanceReferenceChange(new, -12000, -8000)
    metadata = AccountDailyBalanceReconstruction(
        "known",
        date(2026, 11, 30),
        -19000,
        (new,),
        old.date,
        reference_changes=(change,),
    )
    points = (
        replace(old, series="daily_reconstructed", segment_id="before"),
        _point("prior-end", day=9, amount=-12000, series="daily_reconstructed", segment_id="before"),
        replace(new, series="daily_reconstructed", segment_id="after"),
        _point("end", day=30, amount=-19000, series="daily_reconstructed", segment_id="after"),
    )
    marker = replace(new, point_id="update", series="reference_update", basis="Balance reference update")
    chart.set_snapshot(
        _snapshot(
            _series("daily_reconstructed", points),
            _series("source_observed", (old, new)),
            _series("reference_update", (marker,)),
            account_kind="liability",
            reconstruction=metadata,
        )
    )
    chart.resize(width, height)
    chart.show()
    qtbot.wait(60)
    lines = [item for item in chart.plot.listDataItems() if item.opts["pen"] is not None]
    assert len(lines) == 2
    assert max(lines[0].xData) < min(lines[1].xData)
    assert list(lines[1].yData) == [200, 190]  # Same liability sign as observed dots.
    update = chart.plot.listDataItems()[-1]
    assert update.opts["pen"] is None and update.opts["symbol"] == "d"
    assert list(update.yData) == [200]
    assert "unexplained" in chart.status_label.text()
    chart.table.setCurrentIndex(chart.proxy.mapFromSource(chart.model.index(6, 0)))
    assert "prior projection 120.00 USD; new reference 200.00 USD" in chart.details.toPlainText()
    assert "unexplained difference 80.00 USD" in chart.details.toPlainText()
    assert "no ledger entry changed" in chart.details.toPlainText()
    chart.scope_details_button.click()
    assert "Balance reference update 2026-11-10" in chart.details.toPlainText()
    assert chart.plot.getViewBox().viewRect().right() == pytest.approx(
        max(date(2026, 11, 30), date.today()).toordinal(), rel=0, abs=1e-8
    )
    assert chart.grab().save(str(journey_artifacts / f"source-balance-update-{width}.png"))


def test_loading_failure_empty_unknown_limited_and_recovery(chart):
    populated = _snapshot(_series("source_observed", (_point("value"),)))
    chart.set_snapshot(populated)
    chart.set_loading()
    assert chart.snapshot is None and chart.model.rowCount() == 0
    assert "Loading" in chart.status_label.text()
    assert not chart.open_button.isEnabled()
    chart.set_error("Synthetic failure")
    assert "unavailable" in chart.status_label.text()
    chart.set_snapshot(_snapshot())
    assert "No eligible history" in chart.status_label.text()
    chart.set_snapshot(_snapshot(_series("source_observed", (_point("unknown", amount=None),)), limited=True))
    assert "Limited history" in chart.status_label.text()
    assert "unknown" in chart.status_label.text()
    assert chart.model.rowCount() == 1
    chart.set_snapshot(populated)
    assert chart.model.rowCount() == 1
    assert "Limited history" not in chart.status_label.text()


def test_calendar_axis_preserves_dates_and_no_intraday_labels(qapp):
    assert qapp is not None
    axis = CalendarAxis(orientation="bottom")
    try:
        ordinal = date(2026, 3, 8).toordinal()  # DST transition is still just a date.
        assert axis.tickStrings([ordinal, ordinal + 0.5, ordinal + 1], 1, 1) == ["2026-03-08", "", "2026-03-09"]
    finally:
        axis.deleteLater()


@pytest.mark.parametrize("amount", [50000, -50000, 0, None])
def test_zero_and_today_are_references_with_unknown_history_explicit(chart, qtbot, amount):
    import pyqtgraph as pg

    chart.set_snapshot(_snapshot(_series("source_observed", (_point("reference", amount=amount),))))
    chart.show()
    qtbot.wait(20)
    low, high = chart.plot.viewRange()[1]
    assert low <= 0 <= high
    assert chart.zero_line.value() == 0 and chart.zero_line.pen.color().name() == "#000000"
    assert chart.today_line.value() == date.today().toordinal()
    assert chart.today_line.label.format == "Today"
    assert chart.plot.getViewBox().viewRect().right() >= date.today().toordinal()
    assert chart.model.rowCount() == 1
    assert chart.model.rows[0].point.debit_minor == amount
    assert all(max(item.xData) <= date(2026, 11, 30).toordinal() for item in chart.plot.listDataItems())
    context = [
        i
        for i in chart.plot.getPlotItem().items
        if isinstance(i, pg.LinearRegionItem) and i.data(0) == "outside_inspection"
    ]
    if date.today() > date(2026, 12, 1):
        assert context and context[0].getRegion()[0] == date(2026, 12, 1).toordinal()
        assert "not evaluated" in chart.scope_label.text()
    if amount is None:
        assert chart._empty_label is not None
        assert chart.plot.isVisible()


def test_unplottable_amount_remains_exact_and_scope_series_separate(chart):
    chart.set_snapshot(
        _snapshot(
            _series(
                "source_observed",
                (
                    _point("huge", amount=10**1000),
                    _point("principal", day=2, amount=500, tracking_scope="principal"),
                    _point("total", day=3, amount=1000),
                ),
            )
        )
    )
    assert chart.model.rowCount() == 3
    assert "coordinate limits" in chart.status_label.text()
    assert len(chart.plot.listDataItems()) == 2
    chart.table.setCurrentIndex(chart.proxy.mapFromSource(chart.model.index(0, 0)))
    assert chart.model.data(chart.model.index(0, 1)) in chart.details.toPlainText()


def test_reduced_snapshot_retains_full_exact_extents(chart):
    series = replace(
        _series("source_observed", (_point("returned", amount=500),)),
        reduced=True,
        total_count=10,
        minimum_debit_minor=-10000,
        maximum_debit_minor=1000000,
    )
    chart.set_snapshot(_snapshot(series, returned_point_count=1))
    low, high = chart.plot.viewRange()[1]
    assert low <= -100 and high >= 10000
    assert "showing 1 of 10 points" in chart.status_label.text()


@pytest.mark.parametrize("start", [date.min, date(2025, 12, 6), date(2026, 12, 6)])
def test_actual_chart_viewport_includes_today_after_render_fit_and_zoom(chart, qtbot, start):
    cutoff = date(2026, 12, 6)
    early = replace(_point("early"), date=date(2015, 1, 1))
    latest = replace(_point("latest"), date=cutoff)
    chart.show()
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (early, latest)),
            start=start,
            end=date(2027, 1, 1),  # The inspection cutoff is the tighter bound.
            as_of=cutoff,
        )
    )
    qtbot.wait(30)
    view = chart.plot.getViewBox()
    expected_left = early.date if start == date.min else start
    expected_right = max(cutoff, date.today()).toordinal()
    expected_left_ordinal = min(expected_left.toordinal(), expected_right - 1)
    for _ in range(2):
        chart.fit_to_data()
        qtbot.wait(10)
        assert view.viewRect().right() == pytest.approx(expected_right, rel=0, abs=1e-8)
        assert view.viewRect().left() == pytest.approx(expected_left_ordinal, rel=0, abs=1e-8)
        # A zoom-out request cannot reveal a misleading future year either.
        view.setXRange(expected_left_ordinal - 100, cutoff.toordinal() + 365, padding=0)
        assert view.viewRect().right() <= expected_right + 1e-8
    # Replacing a long history must clear its previous viewport constraints.
    chart.set_snapshot(replace(chart.snapshot, start=date(2026, 11, 1), end=date(2026, 12, 1)))
    assert view.viewRect().right() == pytest.approx(max(date(2026, 11, 30), date.today()).toordinal(), rel=0, abs=1e-8)
    assert view.viewRect().left() == pytest.approx(date(2026, 11, 1).toordinal(), rel=0, abs=1e-8)


def test_coverage_bands_scope_detail_and_unknown_ownership(chart, qtbot):
    import pyqtgraph as pg

    reference = AccountWorkspaceReference("coverage", "cash", source_sha256="b" * 64)
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (_point("dot"),)),
            intervals=(
                AccountWorkspaceInterval(date(2026, 11, 2), date(2026, 11, 5), "gap", (reference,)),
                AccountWorkspaceInterval(None, date(2026, 11, 2), "ownership"),
                AccountWorkspaceInterval(None, date(2026, 11, 2), "unknown_coverage"),
            ),
        )
    )
    bands = [
        item
        for item in chart.plot.getPlotItem().items
        if isinstance(item, pg.LinearRegionItem) and item.data(0) != "outside_inspection"
    ]
    assert len(bands) == 1  # Unknown ownership start does not assert all-time ownership.
    assert "Grey: coverage not established" in chart.status_label.text()
    assert "boundaries are unknown" in chart.status_label.text()
    chart.scope_details_button.click()
    assert "2026-11-02 to 2026-11-05 (end exclusive)" in chart.details.toPlainText()
    assert "Unknown start" in chart.details.toPlainText()
    with qtbot.waitSignal(chart.routeRequested) as emitted:
        chart.open_button.click()
    assert emitted.args == [reference]


@pytest.mark.parametrize("width,height", [(900, 700), (1280, 800)])
def test_actual_asset_history_shades_before_and_after_ownership(
    chart, qtbot, tmp_path, journey_artifacts, width, height
):
    import pyqtgraph as pg
    from parsetrail.core.asset_disposition_types import AssetEventRequest
    from parsetrail.core.profile_store import ProfileStore

    from .test_asset_events import gift, save

    with ProfileStore.create(tmp_path / "asset-bands.db") as store:
        gift(store)
        save(store, AssetEventRequest("gift_given", "Given away", date(2026, 1, 20), "Gifted", ("watch",)))
        snapshot = store.account_history_snapshot(
            "watch", start=date(2025, 12, 1), end=date(2026, 3, 1), as_of=date(2026, 2, 28)
        )
    chart.resize(width, height)
    chart.set_snapshot(snapshot)
    chart.show()
    qtbot.wait(50)
    bands = [
        item
        for item in chart.plot.getPlotItem().items
        if isinstance(item, pg.LinearRegionItem) and item.data(0) != "outside_inspection"
    ]
    assert sorted(item.getRegion() for item in bands) == [
        (date(2025, 12, 1).toordinal(), date(2026, 1, 1).toordinal()),
        (date(2026, 1, 1).toordinal(), date(2026, 1, 20).toordinal()),
        (date(2026, 1, 20).toordinal(), date(2026, 3, 1).toordinal()),
    ]
    assert "Grey: outside recorded ownership / evidence" in chart.status_label.text()
    assert chart.plot.getViewBox().viewRect().left() == pytest.approx(date(2025, 12, 1).toordinal(), rel=0, abs=1e-8)
    assert chart.plot.getViewBox().viewRect().right() == pytest.approx(
        max(date(2026, 2, 28), date.today()).toordinal(), rel=0, abs=1e-8
    )
    assert all(p.debit_minor != 0 for s in snapshot.series for p in s.points if p.debit_minor is not None)
    chart.scope_details_button.click()
    assert "Ownership ended: 2026-01-20" in chart.details.toPlainText()
    assert chart.grab().save(str(journey_artifacts / f"asset-ownership-bands-{width}.png"))


def test_all_available_gap_does_not_expand_plot_to_unknown_start(chart):
    chart.set_snapshot(
        _snapshot(
            _series("source_observed", (_point("only", day=10),)),
            start=date.min,
            intervals=(
                AccountWorkspaceInterval(None, date(2026, 11, 10), "gap"),
                AccountWorkspaceInterval(date(2026, 11, 11), date(2026, 12, 1), "gap"),
            ),
        )
    )
    assert chart.plot.getViewBox().viewRect().left() == pytest.approx(date(2026, 11, 10).toordinal(), rel=0, abs=1e-8)
    chart.scope_details_button.click()
    assert "Gap: Unknown start" in chart.details.toPlainText()


@pytest.mark.parametrize("width,height", [(900, 700), (1280, 800)])
def test_actual_csv_history_shades_only_outside_captured_activity_span(
    chart, qtbot, tmp_path, journey_artifacts, width, height
):
    import pyqtgraph as pg
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_pipeline import build_source_evidence

    from .test_account_anchors import value
    from .test_source_overlap import DEFINITION, account

    content = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"01/10/2026,Checking A,First,-$4.00,$996.00\n"
        b"01/20/2026,Checking A,Last,-$5.00,$991.00\n"
    )
    evidence = build_source_evidence(content, DEFINITION, suffix=".csv")
    with ProfileStore.create(tmp_path / "csv-bands.db") as store:
        account(store)
        store.import_source(content, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        value(store, amount=100000, day=date(2026, 1, 9))
        snapshot = store.account_history_snapshot(
            "cash", start=date(2025, 12, 1), end=date(2026, 3, 1), as_of=date(2026, 2, 28)
        )
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    chart.resize(width, height)
    chart.set_snapshot(snapshot)
    chart.show()
    qtbot.wait(50)
    bands = [
        item
        for item in chart.plot.getPlotItem().items
        if isinstance(item, pg.LinearRegionItem) and item.data(0) != "outside_inspection"
    ]
    assert sorted(item.getRegion() for item in bands) == [
        (date(2025, 12, 1).toordinal(), date(2026, 1, 10).toordinal()),
        (date(2026, 1, 21).toordinal(), date(2026, 3, 1).toordinal()),
    ]
    assert "CSV spans are inferred" in chart.status_label.text()
    chart.scope_details_button.click()
    assert "inferred from captured transaction dates, completeness not established" in chart.details.toPlainText()
    assert chart.grab().save(str(journey_artifacts / f"csv-activity-bands-{width}.png"))


def _import_wells_history(store):
    """Real synthetic PDFs admitted through the Wells parser and source store."""
    from parsetrail.core.profile_store import FinancialAccount
    from parsetrail.core.source_pipeline import build_source_evidence

    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page
    from devtools.parser_engine_pilot.test_wells_loan_lines import DEFINITION

    store.add_financial_account(
        FinancialAccount(
            "loan",
            "Synthetic Wells loan",
            "liability",
            None,
            product_type="loan",
            tracking_scope="principal_component",
        )
    )
    for close, payment, opening, ending in [
        ("01/31/26", "01/15/26", "100.00", "80.00"),
        ("11/30/26", "11/15/26", "80.00", "60.00"),
    ]:
        content = pdf_document(
            (
                text_page(
                    "Account Number 12345678901234",
                    f"Statement Date {close}",
                    f"Prior Principal Balance ${opening}",
                    f"{payment} INTEREST PAYMENT $1.00",
                    f"{payment} PRINCIPAL PAYMENT $20.00",
                    f"{close} Ending Principal Balance ${ending}*",
                ),
            )
        )
        evidence = build_source_evidence(content, DEFINITION, suffix=".pdf")
        store.import_source(content, DEFINITION, evidence, suffix=".pdf")
        section = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "loan")


@pytest.mark.parametrize("width,height", [(900, 700), (1280, 800)])
def test_wells_statement_history_is_patterned_with_zero_and_today_guides(
    chart, qtbot, tmp_path, journey_artifacts, width, height
):
    from parsetrail.core.profile_store import ProfileStore

    with ProfileStore.create(tmp_path / "wf-chart.db") as store:
        _import_wells_history(store)
        snapshot = store.account_history_snapshot(
            "loan", start=date(2025, 12, 6), end=date(2026, 12, 7), as_of=date(2026, 12, 6), point_budget=10000
        )
        assert store.connection.execute("SELECT COUNT(*) FROM SourceFacts WHERE start_iso IS NULL").fetchone() == (2,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    chart.resize(width, height)
    chart.set_snapshot(snapshot)
    chart.show()
    qtbot.wait(60)
    assert any(item.series_id == "daily_reconstructed" and item.points for item in snapshot.series)
    uncertain = [
        i
        for i in chart.plot.getPlotItem().items
        if isinstance(i, pg.LinearRegionItem) and i.data(0) == "uncertain_coverage"
    ]
    assert len(uncertain) == 1
    assert uncertain[0].getRegion() == (date(2026, 1, 15).toordinal(), date(2026, 12, 1).toordinal())
    assert uncertain[0].brush.style() == Qt.BDiagPattern
    assert chart.zero_line.value() == 0 and chart.today_line.value() == date.today().toordinal()
    assert "statement bounds uncertain" in chart.status_label.text()
    assert not any(
        isinstance(item, pg.TextItem) and "Not evaluated" in item.toPlainText()
        for item in chart.plot.getPlotItem().items
    )
    assert chart.grab().save(str(journey_artifacts / f"wells-guides-{width}.png"))


def test_bounded_snapshot_render_and_replace_benchmark(chart, qtbot, journey_artifacts):
    import json
    from datetime import timedelta
    from time import perf_counter

    points = tuple(
        replace(_point(str(i), amount=(i % 200) * 100 - 5000), date=date(2020, 1, 1) + timedelta(days=i))
        for i in range(2000)
    )
    snapshot = _snapshot(
        _series("source_observed", points),
        start=points[0].date,
        end=points[-1].date + timedelta(days=1),
        as_of=points[-1].date,
    )
    chart.show()
    timings = []
    for _ in range(3):
        start = perf_counter()
        chart.set_snapshot(snapshot)
        chart.repaint()
        qtbot.wait(1)
        timings.append(round((perf_counter() - start) * 1000, 2))
        assert chart.model.rowCount() == 2000
        assert len(chart.plot.listDataItems()) == 1
        assert len(chart.plot.listDataItems()[0].xData) == 2000
    (journey_artifacts / "chart-timing.json").write_text(
        json.dumps({"points": 2000, "replace_and_paint_ms": timings}),
        encoding="utf-8",
    )


@pytest.mark.parametrize("width,height", [(900, 700), (1280, 800)])
def test_chart_render_keyboard_and_parent_disposal(qtbot, journey_artifacts, width, height):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    parent = QWidget()
    layout = QVBoxLayout(parent)
    chart = AccountHistoryChart(parent)
    layout.addWidget(chart)
    name = "Synthetic long account name with source institution and explicit principal-only scope"
    chart.set_snapshot(
        _snapshot(
            _series(
                "source_observed",
                (
                    _point("first", amount=100000),
                    _point("second", day=12, amount=85000),
                ),
            ),
            account_name=name,
            tracking_scope="principal",
        )
    )
    parent.resize(width, height)
    parent.show()
    qtbot.wait(80)
    chart.table.setFocus()
    qtbot.keyClick(chart.table, Qt.Key_Down)
    assert chart.table.currentIndex().isValid()
    assert chart.details.toPlainText().startswith("2026-")
    assert chart.table.viewport().width() > 600
    assert chart.plot.height() >= 170
    assert parent.grab().save(str(journey_artifacts / f"chart-{width}.png"))
    parent.close()
    parent.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(chart) and not isValid(parent)
