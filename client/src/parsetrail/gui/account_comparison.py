"""Read-only multi-account presentation of one verified service snapshot."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from itertools import groupby
from math import isfinite

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.gui.account_charts import CalendarAxis, _amount, _event_line, _position_event_labels
from parsetrail.gui.form_state import install_table_selection

import pyqtgraph as pg  # isort: skip


COLORS = (
    "#17629b",
    "#b04b00",
    "#7943a0",
    "#00858a",
    "#a13262",
    "#635b16",
    "#426b9b",
    "#96502d",
    "#6d5798",
    "#377c68",
    "#986534",
    "#5b6570",
)
VISIBLE_SERIES = frozenset(
    {
        "daily_reconstructed",
        "source_observed",
        "reviewed_value",
        "reference_update",
        "tangible_observed",
        "tangible_estimated",
        "account_ending",
    }
)
GAPS = frozenset(
    {
        "gap",
        "before_ownership_evidence",
        "before_asset_evidence",
        "ownership_unknown",
        "ownership_ended",
    }
)


def _merge_ranges(ranges):
    merged = []
    for lo, hi in sorted(ranges):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return merged


def _intersect_ranges(first, second):
    result = []
    i = j = 0
    while i < len(first) and j < len(second):
        lo, hi = max(first[i][0], second[j][0]), min(first[i][1], second[j][1])
        if lo < hi:
            result.append((lo, hi))
        if first[i][1] <= second[j][1]:
            i += 1
        else:
            j += 1
    return result


def _subtract_ranges(ranges, removed):
    result = []
    j = 0
    for lo, hi in ranges:
        while j < len(removed) and removed[j][1] <= lo:
            j += 1
        k = j
        while k < len(removed) and removed[k][0] < hi:
            if lo < removed[k][0]:
                result.append((lo, removed[k][0]))
            lo = max(lo, removed[k][1])
            if lo >= hi:
                break
            k += 1
        if lo < hi:
            result.append((lo, hi))
    return result


def measure(history):
    if history.tracking_scope == "principal_component":
        return "Principal owed"
    if history.tracking_scope == "cash_component":
        return "Cash component"
    return "Amount owed" if history.account_kind == "liability" else "Account value"


class AccountComparison(QWidget):
    """Reusable view, with parent-owned popups/timers and GUI-thread disposal.

    Switching layout only projects the retained immutable snapshot. It never
    queries the profile. Exact integers remain in data; floats are plot-only.
    """

    routeRequested = Signal(object)
    openAccountRequested = Signal(str)
    presentationChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.snapshot = None
        self._generation = 0
        self._window = None
        self._syncing_range = False
        self._plots = []
        self._panels = []
        self._markers = []
        self._bands = []
        self._submenus = []
        self._colors = {}
        self._pending_route = None
        self._menu = QMenu(self)
        self._menu.triggered.connect(self._action)
        self._route_timer = QTimer(self)
        self._route_timer.setSingleShot(True)
        self._route_timer.timeout.connect(self._dispatch)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        controls = QHBoxLayout()
        self.mode = QComboBox(self)
        self.mode.addItem("Overlaid charts", "overlay")
        self.mode.addItem("Stacked charts", "stacked")
        self.mode.setAccessibleName("Account comparison chart layout")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        controls.addWidget(QLabel("Compare accounts"))
        controls.addWidget(self.mode)
        self.scale_note = QLabel("Date axes locked", self)
        controls.addWidget(self.scale_note, 1)
        self.fit_button = QPushButton("Fit charts", self)
        self.fit_button.clicked.connect(self.fit_charts)
        controls.addWidget(self.fit_button)
        layout.addLayout(controls)
        self.table = QTableWidget(0, 5, self)
        install_table_selection(self.table)
        self.table.setHorizontalHeaderLabels(
            ("Account / provider", "Balance at cutoff", "Measure", "Last source", "Status / coverage")
        )
        self.table.setAccessibleName("Compared accounts and exact scoped balances")
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setMinimumHeight(95)
        self.table.setMaximumHeight(165)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.table.itemSelectionChanged.connect(self._focus_changed)
        self.table.itemDoubleClicked.connect(self._open_account)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        self.open_button = QPushButton("Open account", self)
        self.open_button.clicked.connect(self._open_account)
        actions.addWidget(self.open_button)
        self.evidence_button = QPushButton("View evidence", self)
        self.evidence_button.clicked.connect(self._view_evidence)
        actions.addWidget(self.evidence_button)
        self.coverage = QLabel("Shaded: coverage is not established for any selected account.", self)
        self.coverage.setWordWrap(True)
        actions.addWidget(self.coverage, 1)
        layout.addLayout(actions)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.body = QWidget(self.scroll)
        self.charts_layout = QVBoxLayout(self.body)
        self.charts_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll, 1)
        self.status = QLabel("Select two or more accounts to compare.", self)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)

    @property
    def plots(self):
        return tuple(self._plots)

    def visible_window(self):
        return tuple(self._window) if self._window else None

    def set_visible_window(self, window):
        if window is not None and len(window) == 2 and all(isfinite(v) for v in window) and window[0] < window[1]:
            self._set_window(tuple(window))

    def dismiss_point_actions(self):
        self._generation += 1
        self._pending_route = None
        self._route_timer.stop()
        self._menu.close()
        self._clear_menu()

    def _clear_menu(self):
        for menu in self._submenus:
            menu.close()
            menu.clear()
            menu.deleteLater()
        self._submenus = []
        self._menu.clear()

    def set_loading(self, ids=(), names=None):
        self.dismiss_point_actions()
        self.snapshot = None
        self._clear_plots()
        self.table.setRowCount(len(ids))
        self._size_summary()
        for row, key in enumerate(ids):
            self.table.setItem(row, 0, QTableWidgetItem((names or {}).get(key, key)))
            self.table.setItem(row, 1, QTableWidgetItem("Pending"))
        self.status.setText("Loading a consistent comparison of selected accounts…")
        self._focus_changed()

    def set_error(self, text, ids=(), names=None):
        self.set_loading(ids, names)
        for row in range(len(ids)):
            self.table.setItem(row, 1, QTableWidgetItem("Unavailable"))
        self.status.setText(text + " Selected accounts are retained; Refresh retries the complete comparison.")

    def set_snapshot(self, snapshot, *, window=None):
        self.dismiss_point_actions()
        self._clear_plots()
        self.snapshot = snapshot
        used = set()
        colors = {}
        for key in sorted(snapshot.account_ids):
            preferred = self._colors.get(key, COLORS[sum((i + 1) * ord(c) for i, c in enumerate(key)) % len(COLORS)])
            color = preferred if preferred not in used else next(c for c in COLORS if c not in used)
            colors[key] = color
            used.add(color)
        self._colors = colors
        self.table.setRowCount(len(snapshot.items))
        self._size_summary()
        for row, item in enumerate(snapshot.items):
            overview, history = item.overview, item.history
            if overview is None or history is None:
                values = (item.account_id, "Unavailable", "Unknown", "Unknown", item.error or "History unavailable")
                detail = values[-1]
            else:
                amount = (
                    overview.estimated_value_minor
                    if history.product_type == "tangible_asset"
                    else overview.reconstruction.debit_minor
                    if overview.reconstruction
                    else None
                )
                provider = overview.institution_name or "Institution unspecified"
                warnings = [*history.qualifications, *(a.message for a in overview.attention)]
                gap = any(i.kind in GAPS for i in history.intervals)
                uncertain = any(i.kind == "uncertain_coverage" for i in history.intervals)
                status = (
                    overview.lifecycle_state
                    + (" · coverage gaps" if gap else "")
                    + (" · statement periods uncertain" if uncertain else "")
                    + (" · limited" if history.limited else "")
                )
                values = (
                    overview.account.name + " · " + provider,
                    _amount(amount, history.currency, -1 if history.account_kind == "liability" else 1),
                    measure(history),
                    str(overview.latest_source_cutoff or "Unknown"),
                    status,
                )
                detail = "\n".join((history.tracking_scope.replace("_", " "), *warnings))
            for col, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(detail if col == 4 else text + "\n" + detail)
                if col == 1:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, cell)
            self.table.item(row, 0).setForeground(pg.mkColor(self._color(item.account_id)))
        if snapshot.items:
            self.table.selectRow(0)
        self._window = None
        self._render()
        self.fit_charts()
        if window:
            self.set_visible_window(window)
        cutoff = min(snapshot.as_of, snapshot.end - timedelta(days=1))
        cutoff_note = f"Data through {cutoff}; later dates not evaluated. " if cutoff < date.today() else ""
        self.status.setText(
            cutoff_note
            + "No combined total. Exact balances retain their own measure and evidence basis. "
            + " ".join(snapshot.qualifications)
        )
        self._focus_changed()

    def _color(self, key):
        # Deterministic assignment remains stable when selection order changes.
        return self._colors.get(key, COLORS[0])

    def _mode_changed(self):
        window = self.visible_window()
        self._render()
        if window:
            self._set_window(window)
        self._focus_changed()
        self.presentationChanged.emit()

    def _size_summary(self):
        self.table.setFixedHeight(
            min(
                165,
                max(
                    72,
                    self.table.horizontalHeader().height()
                    + self.table.rowCount() * self.table.verticalHeader().defaultSectionSize()
                    + 3,
                ),
            )
        )

    def _clear_plots(self):
        self._markers = []
        self._bands = []
        self._plots = []
        for panel in self._panels:
            self.charts_layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        self._panels = []

    def _render(self):
        self.dismiss_point_actions()
        self._clear_plots()
        snapshot = self.snapshot
        if snapshot is None:
            return
        stacked = self.mode.currentData() == "stacked"
        self.scale_note.setText(
            "Date axes locked · independent Y scales" if stacked else "Date axes locked · shared Y scale"
        )
        groups = [(item,) for item in snapshot.items] if stacked else [snapshot.items]
        self._syncing_range = True
        try:
            for group in groups:
                panel = QWidget(self.body)
                layout = QVBoxLayout(panel)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.setSpacing(1)
                if stacked:
                    item = group[0]
                    name = item.overview.account.name if item.overview else item.account_id
                    title = QLabel(name + (" · " + measure(item.history) if item.history else " · unavailable"), panel)
                    title.setStyleSheet("font-weight: 600; color: " + self._color(item.account_id))
                    layout.addWidget(title)
                plot = pg.PlotWidget(
                    panel,
                    background="w",
                    axisItems={"bottom": CalendarAxis(orientation="bottom")},
                    enableMenu=False,
                    useOpenGL=False,
                )
                plot.setAccessibleName("Account comparison plot; date axes locked")
                plot.setToolTip(
                    "Pan or scroll to zoom dates; all date axes stay locked. Right-click a dot for its evidence."
                )
                plot.setMouseEnabled(x=True, y=False)
                plot.setMinimumHeight(220 if stacked else 180)
                plot.getAxis("left").setWidth(80)
                plot.setLabel("left", "Value / amount owed")
                plot.setLabel("bottom", "Calendar date")
                plot.showGrid(x=True, y=True, alpha=0.15)
                plot.getViewBox().sigXRangeChanged.connect(self._x_changed)
                plot.getViewBox().sigResized.connect(self._position_plot_labels)
                plot.scene().sigMouseClicked.connect(self._plot_clicked)
                legend = (
                    plot.addLegend(offset=(6, 6), colCount=2, brush=pg.mkBrush(255, 255, 255, 215))
                    if not stacked
                    else None
                )
                extents = [0.0]
                for item in group:
                    self._draw_item(plot, item, extents, legend)
                plot.setYRange(min(extents), max(extents), padding=0.08) if max(extents) != min(
                    extents
                ) else plot.setYRange(-1, 1, padding=0)
                zero = pg.InfiniteLine(0, angle=0, pen=pg.mkPen("#000000", width=1.2))
                today = pg.InfiniteLine(
                    date.today().toordinal(),
                    angle=90,
                    pen=pg.mkPen("#187a3c", width=1.5),
                    label="Today",
                    labelOpts={"position": 0.98, "angle": 90, "color": "#156b35", "anchors": [(1, 1), (1, 1)]},
                )
                for guide in (zero, today):
                    guide.setZValue(-2)
                    plot.addItem(guide, ignoreBounds=True)
                cutoff = min(snapshot.as_of, snapshot.end - timedelta(days=1))
                if cutoff < date.today():
                    after = pg.LinearRegionItem(
                        (cutoff.toordinal() + 1, date.today().toordinal()),
                        movable=False,
                        brush=pg.mkBrush(145, 105, 160, 12),
                        pen=pg.mkPen(None),
                    )
                    after.setZValue(-12)
                    after.setData(0, "outside_inspection")
                    plot.addItem(after, ignoreBounds=True)
                layout.addWidget(plot)
                self.charts_layout.addWidget(panel, 1 if not stacked else 0)
                self._panels.append(panel)
                self._plots.append(plot)
            self._coverage_bands()
        finally:
            self._syncing_range = False

    def _draw_item(self, plot, item, extents, legend):
        history = item.history
        if history is None:
            return
        color = self._color(item.account_id)
        direction = -1 if history.account_kind == "liability" else 1
        legend_item = None
        for series in history.series:
            if series.series_id not in VISIBLE_SERIES:
                continue
            if series.series_id == "account_ending":
                for point in series.points:
                    line = _event_line(
                        point,
                        color=color,
                        account_name=history.account_name if legend is not None else "",
                    )
                    plot.addItem(line, ignoreBounds=True)
                continue
            groups = {}
            for point in series.points:
                groups.setdefault((point.tracking_scope, point.segment_id), []).append(point)
            for points in groups.values():
                coordinates = []
                for point in points:
                    try:
                        value = float(point.debit_minor * direction) / 100 if point.debit_minor is not None else None
                    except OverflowError:
                        value = None
                    if value is None or not isfinite(value):
                        coordinates.append(None)
                    else:
                        coordinates.append((point.date.toordinal(), value, point))
                        extents.append(value)
                for known, run in groupby(coordinates, lambda p: p is not None):
                    if not known:
                        continue
                    x, y, data = zip(*run, strict=True)
                    line = series.series_id in {"daily_reconstructed", "tangible_estimated"}
                    plotted = plot.plot(
                        x,
                        y,
                        pen=pg.mkPen(
                            color,
                            width=2,
                            style=Qt.DashLine if series.series_id == "tangible_estimated" else Qt.SolidLine,
                        )
                        if line
                        else None,
                        stepMode="right" if series.series_id == "daily_reconstructed" else None,
                        symbol=None
                        if line
                        else "d"
                        if series.series_id in {"reviewed_value", "reference_update"}
                        else "o",
                        symbolSize=9,
                        symbolPen=color,
                        symbolBrush=color,
                        data=data,
                    )
                    if legend_item is None:
                        legend_item = plotted
                    if not line:
                        self._markers.append((plot, plotted.scatter, item))
        if legend is not None:
            name = item.overview.account.name if item.overview else item.account_id
            if legend_item is None:
                legend_item = plot.plot([], [], pen=color)
            legend.addItem(legend_item, name)

    def _coverage_bands(self):
        for plot, band in self._bands:
            plot.removeItem(band)
        self._bands = []
        if self.snapshot is None or not self._plots:
            return
        stacked = self.mode.currentData() == "stacked"
        if stacked:
            groups = [
                (
                    plot,
                    self._interval_ranges(item.history, GAPS),
                    self._interval_ranges(item.history, {"uncertain_coverage"}),
                )
                for plot, item in zip(self._plots, self.snapshot.items, strict=True)
            ]
        elif any(item.history is None for item in self.snapshot.items):
            # An unavailable member cannot establish the universal claim that
            # none of the selected accounts has coverage in a particular region.
            groups = []
        else:
            solid = unestablished = None
            for item in self.snapshot.items:
                gaps = self._interval_ranges(item.history, GAPS)
                uncertain = self._interval_ranges(item.history, {"uncertain_coverage"})
                absent = _merge_ranges([*gaps, *uncertain])
                solid = gaps if solid is None else _intersect_ranges(solid, gaps)
                unestablished = absent if unestablished is None else _intersect_ranges(unestablished, absent)
            groups = [(self._plots[0], solid or [], _subtract_ranges(unestablished or [], solid or []))]
        for plot, solid, uncertain in groups:
            for kind, ranges in (("gap", solid), ("uncertain_coverage", uncertain)):
                for lo, hi in ranges:
                    brush = pg.mkBrush((90, 125, 150, 45) if kind == "uncertain_coverage" else (90, 90, 90, 35))
                    if kind == "uncertain_coverage":
                        brush.setStyle(Qt.BDiagPattern)
                    band = pg.LinearRegionItem((lo, hi), movable=False, brush=brush, pen=pg.mkPen(None))
                    band.setZValue(-10)
                    band.setData(0, kind)
                    plot.addItem(band, ignoreBounds=True)
                    self._bands.append((plot, band))

    def _interval_ranges(self, history, kinds):
        if history is None:
            return []
        start = self._bounds()[0]
        end = min(self.snapshot.end.toordinal(), self.snapshot.as_of.toordinal() + 1)
        ranges = []
        for interval in history.intervals:
            if interval.kind not in kinds:
                continue
            lo = max(start, interval.start.toordinal() if interval.start else start)
            hi = min(end, interval.end.toordinal() if interval.end else end)
            if lo < hi:
                ranges.append((lo, hi))
        return _merge_ranges(ranges)

    def _bounds(self):
        if self.snapshot is None:
            today = date.today().toordinal()
            return today - 1, today
        start = self.snapshot.start.toordinal()
        if self.snapshot.start == date.min:
            start = min(
                (
                    p.date.toordinal()
                    for i in self.snapshot.items
                    if i.history
                    for s in i.history.series
                    for p in s.points
                ),
                default=self.snapshot.as_of.toordinal(),
            )
        end = max(date.today().toordinal(), min(self.snapshot.as_of, self.snapshot.end - timedelta(days=1)).toordinal())
        return min(start, end - 1), end

    def fit_charts(self):
        if self.snapshot is not None:
            self._set_window(self._bounds())

    def _set_window(self, window):
        self._syncing_range = True
        try:
            self._window = tuple(window)
            for plot in self._plots:
                plot.setXRange(*window, padding=0)
            self._position_plot_labels()
        finally:
            self._syncing_range = False

    def _position_plot_labels(self, *_args):
        for plot in self._plots:
            _position_event_labels(plot)

    def _x_changed(self, _view, window):
        if self._syncing_range:
            return
        self._set_window(tuple(window))
        self.presentationChanged.emit()

    def _focused_item(self):
        row = self.table.currentRow()
        return self.snapshot.items[row] if self.snapshot is not None and 0 <= row < len(self.snapshot.items) else None

    def _focus_changed(self):
        item = self._focused_item()
        self.open_button.setEnabled(item is not None)
        self.evidence_button.setEnabled(
            bool(
                item
                and item.history
                and any(p.references for s in item.history.series if s.series_id in VISIBLE_SERIES for p in s.points)
            )
        )
        if self.mode.currentData() == "overlay":
            unavailable = self.snapshot and any(item.history is None for item in self.snapshot.items)
            self.coverage.setText(
                "Coverage unavailable for a selected account; overlay shading omitted."
                if unavailable
                else "Gray: all selected accounts have coverage gaps. Hatched: coverage remains uncertain for every account."
                + (
                    " Assets use ownership/value evidence; other accounts use source coverage."
                    if self.snapshot
                    and any(i.history and i.history.product_type == "tangible_asset" for i in self.snapshot.items)
                    else ""
                )
            )
        else:
            self.coverage.setText("Each chart retains its own coverage. Hatched: statement bounds uncertain.")
        self._coverage_bands()

    def _open_account(self, *_args):
        item = self._focused_item()
        if item is not None:
            self.openAccountRequested.emit(item.account_id)

    def _view_evidence(self):
        item = self._focused_item()
        if item is None or item.history is None:
            return
        points = [p for s in item.history.series if s.series_id in VISIBLE_SERIES for p in s.points if p.references]
        if points:
            latest = max(p.date for p in points)
            self._show_menu(
                [(item, p) for p in points if p.date == latest],
                self.evidence_button.mapToGlobal(self.evidence_button.rect().bottomLeft()),
            )

    def _plot_clicked(self, event):
        if event.button() != Qt.RightButton or self.snapshot is None:
            return
        hits = {}
        scene = self.sender()
        for plot, scatter, item in self._markers:
            if (
                plot.scene() is scene
                and plot.getViewBox().sceneBoundingRect().contains(event.scenePos())
                and scatter.isVisible()
            ):
                for spot in scatter.pointsAt(scatter.mapFromScene(event.scenePos())):
                    point = spot.data()
                    hits[item.account_id, point.series, point.point_id] = item, point
        if hits:
            event.accept()
            self._show_menu(list(hits.values()), event.screenPos().toPoint())

    def _show_menu(self, hits, position):
        self._clear_menu()
        if len(hits) > 50:
            self._menu.addAction("Showing 50 overlapping points; zoom in for more detail.").setEnabled(False)
        for number, (item, point) in enumerate(hits[:50], 1):
            history = item.history
            name = item.overview.account.name if item.overview else item.account_id
            title = f"{name} · {point.date} · {_amount(point.debit_minor, history.currency, -1 if history.account_kind == 'liability' else 1)} · {point.basis}"
            if len(hits) == 1:
                self._menu.addAction(title).setEnabled(False)
                menu = self._menu
            else:
                menu = self._menu.addMenu(f"{number}. {title}")
                self._submenus.append(menu)
            references = tuple(dict.fromkeys(point.references))
            for index, reference in enumerate(references, 1):
                label = "Show document" if reference.source_sha256 else "View saved history…"
                if len(references) > 1:
                    label += f" {index}"
                action = menu.addAction(label)
                target = (
                    replace(reference, route="original", account_id=item.account_id)
                    if reference.source_sha256
                    else reference
                )
                action.setData((self.snapshot, self._generation, target))
            if not references:
                menu.addAction("No linked evidence for this point").setEnabled(False)
        self._menu.popup(position)

    def _action(self, action):
        context = action.data()
        if context is not None and context[0] is self.snapshot and context[1] == self._generation:
            self._pending_route = context
            self._route_timer.start(0)

    def _dispatch(self):
        context, self._pending_route = self._pending_route, None
        if context is not None and context[0] is self.snapshot and context[1] == self._generation:
            self.routeRequested.emit(context[2])
