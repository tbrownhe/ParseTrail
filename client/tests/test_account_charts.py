"""Exact, accessible account-history presentation against synthetic DTOs."""

from dataclasses import replace
from datetime import date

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
from parsetrail.gui.account_charts import AccountHistoryChart, CalendarAxis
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
def test_unavailable_reconstruction_has_actionable_qualified_state(chart, status):
    metadata = AccountDailyBalanceReconstruction(status, date(2026, 11, 30), None)
    chart.set_snapshot(_snapshot(reconstruction=metadata))
    assert not chart.reconstruction_toggle.isEnabled()
    assert not chart.plot.isVisible()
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
    assert chart.plot.getViewBox().viewRect().right() == pytest.approx(date(2026, 11, 30).toordinal(), rel=0, abs=1e-8)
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
def test_actual_chart_viewport_ends_at_cutoff_after_render_fit_and_zoom(chart, qtbot, start):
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
    expected_left_ordinal = min(expected_left.toordinal(), cutoff.toordinal() - 1)
    for _ in range(2):
        chart.fit_to_data()
        qtbot.wait(10)
        assert view.viewRect().right() == pytest.approx(cutoff.toordinal(), rel=0, abs=1e-8)
        assert view.viewRect().left() == pytest.approx(expected_left_ordinal, rel=0, abs=1e-8)
        # A zoom-out request cannot reveal a misleading future year either.
        view.setXRange(expected_left_ordinal - 100, cutoff.toordinal() + 365, padding=0)
        assert view.viewRect().right() <= cutoff.toordinal() + 1e-8
    # Replacing a long history must clear its previous viewport constraints.
    chart.set_snapshot(replace(chart.snapshot, start=date(2026, 11, 1), end=date(2026, 12, 1)))
    assert view.viewRect().right() == pytest.approx(date(2026, 11, 30).toordinal(), rel=0, abs=1e-8)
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
    bands = [item for item in chart.plot.getPlotItem().items if isinstance(item, pg.LinearRegionItem)]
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
    bands = [item for item in chart.plot.getPlotItem().items if isinstance(item, pg.LinearRegionItem)]
    assert sorted(item.getRegion() for item in bands) == [
        (date(2025, 12, 1).toordinal(), date(2026, 1, 1).toordinal()),
        (date(2026, 1, 1).toordinal(), date(2026, 1, 20).toordinal()),
        (date(2026, 1, 20).toordinal(), date(2026, 3, 1).toordinal()),
    ]
    assert "Grey: outside recorded ownership / evidence" in chart.status_label.text()
    assert chart.plot.getViewBox().viewRect().left() == pytest.approx(date(2025, 12, 1).toordinal(), rel=0, abs=1e-8)
    assert chart.plot.getViewBox().viewRect().right() == pytest.approx(date(2026, 2, 28).toordinal(), rel=0, abs=1e-8)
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
    bands = [item for item in chart.plot.getPlotItem().items if isinstance(item, pg.LinearRegionItem)]
    assert sorted(item.getRegion() for item in bands) == [
        (date(2025, 12, 1).toordinal(), date(2026, 1, 10).toordinal()),
        (date(2026, 1, 21).toordinal(), date(2026, 3, 1).toordinal()),
    ]
    assert "CSV spans are inferred" in chart.status_label.text()
    chart.scope_details_button.click()
    assert "inferred from captured transaction dates, completeness not established" in chart.details.toPlainText()
    assert chart.grab().save(str(journey_artifacts / f"csv-activity-bands-{width}.png"))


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
