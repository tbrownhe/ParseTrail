"""Data-only account history presentation; financial decisions stay in core.

The owner supplies a bounded immutable snapshot on the GUI thread. Dates use
calendar ordinals, never timestamps. Only plot coordinates use floating point;
the table, sorting and detail text retain the original Python integers.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import groupby
from math import isfinite

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

# Select the supported Qt binding before the renderer discovers an installed Qt.
import pyqtgraph as pg  # isort: skip

from parsetrail.core.account_workspace import AccountHistorySnapshot, AccountWorkspacePoint


def _scope(value: str) -> str:
    return value.replace("_", " ")


def _amount(minor: int | None, currency: str, direction: int) -> str:
    if minor is None:
        return "Unknown"
    value = minor * direction
    sign = "-" if value < 0 else ""
    return f"{sign}{abs(value) // 100:,}.{abs(value) % 100:02d} {currency}"


class CalendarAxis(pg.AxisItem):
    """Calendar days without local timezone conversion or invented clock times."""

    def tickStrings(self, values, scale, spacing):  # noqa: N802 (Qt API)
        labels = []
        for value in values:
            ordinal = round(value)
            labels.append(
                date.fromordinal(ordinal).isoformat()
                if 1 <= ordinal <= date.max.toordinal() and abs(ordinal - value) < 0.001
                else ""
            )
        return labels


@dataclass(frozen=True)
class _Row:
    label: str
    point: AccountWorkspacePoint
    qualification: str


class _PointsModel(QAbstractTableModel):
    headers = ("Date", "Exact amount", "Series / basis", "Scope", "Status", "Source")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows: tuple[_Row, ...] = ()
        self.currency = "USD"
        self.direction = 1

    def replace(self, rows, currency, direction):
        self.beginResetModel()
        self.rows, self.currency, self.direction = tuple(rows), currency, direction
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        point = row.point
        if role == Qt.TextAlignmentRole and index.column() == 1:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        column = index.column()
        if column == 0:
            return point.date.isoformat()
        if column == 1:
            return _amount(point.debit_minor, self.currency, self.direction)
        if column == 2:
            return f"{row.label}: {point.basis}"
        if column == 3:
            return _scope(point.tracking_scope)
        if column == 4:
            return _scope(point.status)
        return ", ".join(dict.fromkeys(_reference_label(ref) for ref in point.references)) or "No linked source"


class _ExactSort(QSortFilterProxyModel):
    def lessThan(self, left, right):  # noqa: N802
        model = self.sourceModel()
        a, b = model.rows[left.row()].point, model.rows[right.row()].point
        if left.column() == 1:
            # Do not send arbitrary precision integers through QVariant.
            av = None if a.debit_minor is None else a.debit_minor * model.direction
            bv = None if b.debit_minor is None else b.debit_minor * model.direction
            return (av is not None, av or 0) < (bv is not None, bv or 0)
        if left.column() == 0:
            return (a.date, a.point_id) < (b.date, b.point_id)
        return super().lessThan(left, right)


def _reference_label(reference) -> str:
    if reference.route == "original" and reference.source_sha256:
        return "Statement original"
    return _scope(reference.route).capitalize()


def _event_line(point, *, color="#555555", account_name=""):
    """Present an admitted dated event; the service owns its date meaning."""
    caption = point.basis.replace(" · ", "\n")
    if account_name:
        name = account_name if len(account_name) <= 26 else account_name[:25] + "…"
        caption = name + "\n" + caption
    line = pg.InfiniteLine(
        point.date.toordinal(),
        angle=90,
        pen=pg.mkPen(color, style=Qt.DotLine),
        # InfLineLabel treats its label as a format string. Account names and
        # retained event descriptions are literal user text, including braces.
        label=caption.replace("{", "{{").replace("}", "}}"),
        labelOpts={"position": 0.98, "color": color, "angle": 90, "anchors": [(1, 1), (1, 1)]},
    )
    line.setData(0, point)
    line.setToolTip(f"{account_name + ' · ' if account_name else ''}{point.date}: {point.basis}")
    return line


def _position_event_labels(plot):
    """Reserve visible caption pixels; event lines retain their exact dates.

    The owning GUI view calls this after range/size changes. No callbacks or Qt
    owners are retained here, and layout only uses the existing graphics items.
    """
    plot.getViewBox().updateMatrix()
    items = plot.getPlotItem().items
    events = [item for item in items if isinstance(item, pg.InfiniteLine) and item.data(0)]
    left, right = plot.viewRange()[0]
    occupied = []
    for item in items:
        if (
            isinstance(item, pg.InfiniteLine)
            and getattr(item, "label", None) is not None
            and item.label.toPlainText() == "Today"
            and left <= item.value() <= right
        ):
            item.label.updateTransform(force=True)
            item.label.updatePosition()
            occupied.append(item.label.mapRectToScene(item.label.boundingRect()).adjusted(-4, -2, 4, 2))
    for line in sorted(events, key=lambda item: item.value(), reverse=True):
        label = line.label
        label.updateTransform(force=True)
        height = max(1, label.textItem.boundingRect().height())
        offset = 0
        label.anchors = [(1, 1), (1, 1)]
        label.updatePosition()
        if not left <= line.value() <= right:
            continue
        rectangle = label.mapRectToScene(label.boundingRect())
        for obstacle in sorted(occupied, key=lambda rect: rect.right(), reverse=True):
            if rectangle.intersects(obstacle):
                offset += rectangle.right() - obstacle.left() + 4
                anchor = (1, 1 + offset / height)
                label.anchors = [anchor, anchor]
                label.updatePosition()
                rectangle = label.mapRectToScene(label.boundingRect())
        occupied.append(rectangle)


class AccountHistoryChart(QWidget):
    """Reusable read-only chart, exact table and explicit reference handoff.

    Embedded/reusable: its QWidget parent owns all Qt children. There are no
    workers, database handles or independent top-level windows. Its parent-owned
    timer defers evidence navigation until the native popup has finished hiding.
    The shell owns range/cutoff queries, cancellation and stale-result rejection.
    """

    routeRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.snapshot: AccountHistorySnapshot | None = None
        self._references = ()
        self._extents = ()
        self._scope_notes = ()
        self._plot_generation = 0
        self._marker_items = []
        self._point_submenus = []
        self._document_titles = {}
        self._point_menu = QMenu(self)
        self._point_menu.triggered.connect(self._point_action)
        self._pending_point_route = None
        self._point_route_timer = QTimer(self)
        self._point_route_timer.setSingleShot(True)
        self._point_route_timer.timeout.connect(self._dispatch_point_route)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scope_label = QLabel(self)
        self.scope_label.setWordWrap(True)
        self.scope_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.scope_label)
        controls = QHBoxLayout()
        self.reconstruction_toggle = QCheckBox("Reconstructed daily balance", self)
        self.reconstruction_toggle.setChecked(True)
        self.book_toggle = QCheckBox("Reviewed books (step line)", self)
        self.book_toggle.setChecked(False)
        self.audit_toggle = QCheckBox("Include valuation audit history (×)", self)
        self.fit_button = QPushButton("Fit chart", self)
        controls.addWidget(self.reconstruction_toggle)
        controls.addWidget(self.book_toggle)
        controls.addWidget(self.audit_toggle)
        self.audit_toggle.hide()
        controls.addStretch()
        controls.addWidget(self.fit_button)
        layout.addLayout(controls)
        self.plot = pg.PlotWidget(
            self,
            background="w",
            axisItems={"bottom": CalendarAxis(orientation="bottom")},
            enableMenu=False,
            useOpenGL=False,
        )
        self.plot.setAccessibleName("Account history plot; exact values available in the history table")
        self.plot.setToolTip(
            "Right-click a dot to inspect its evidence. Scroll to zoom; Fit chart restores the range. "
            "In a scrolling page, use the page scrollbar to reach exact values below."
        )
        self.plot.setFocusPolicy(Qt.NoFocus)
        self.plot.scene().sigMouseClicked.connect(self._plot_clicked)
        self.plot.getViewBox().sigRangeChanged.connect(self._position_event_labels)
        self.plot.getViewBox().sigResized.connect(self._position_event_labels)
        self.plot.setMinimumHeight(170)
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        for axis in ("bottom", "left"):
            self.plot.getAxis(axis).setTextPen("#202020")
            self.plot.getAxis(axis).setPen("#606060")
            self.plot.getAxis(axis).setStyle(tickFont=self.font())
        layout.addWidget(self.plot, 2)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_label, 1)
        self.scope_details_button = QPushButton("Scope details", self)
        status_row.addWidget(self.scope_details_button, 0, Qt.AlignTop)
        layout.addLayout(status_row)
        self.model = _PointsModel(self)
        self.proxy = _ExactSort(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView(self)
        self.table.setAccessibleName("Exact history values; select a row to inspect details and linked evidence")
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.setMinimumHeight(110)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for col in (0, 1, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(75)
        # A bounded table can still contain thousands of points. Size visible
        # amount/date columns from a representative prefix, not every row on
        # each reset; exact long values retain horizontal scrolling/tooltips.
        header.setResizeContentsPrecision(50)
        layout.addWidget(self.table, 1)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setTabChangesFocus(True)
        self.details.setAccessibleName("Selected history point exact details; text can be selected and copied")
        self.details.setMaximumHeight(100)
        self.details.setMinimumHeight(65)
        layout.addWidget(self.details)
        actions = QHBoxLayout()
        self.reference_choice = QComboBox(self)
        self.reference_choice.setAccessibleName("Linked evidence or history action")
        self.open_button = QPushButton("Open selected evidence / history", self)
        actions.addWidget(self.reference_choice, 1)
        actions.addWidget(self.open_button)
        layout.addLayout(actions)
        self.book_toggle.toggled.connect(self._render)
        self.reconstruction_toggle.toggled.connect(self._render)
        self.audit_toggle.toggled.connect(self._render)
        self.fit_button.clicked.connect(self.fit_to_data)
        self.table.selectionModel().currentRowChanged.connect(self._selected)
        self.open_button.clicked.connect(self._open_reference)
        self.scope_details_button.clicked.connect(self._show_scope_details)
        self._copy_shortcut = QShortcut(QKeySequence.Copy, self.table)
        self._copy_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._copy_shortcut.activated.connect(self._copy_row)
        self.clear()

    def _gui_thread(self):
        if QThread.currentThread() != self.thread():
            raise RuntimeError("Account history presentation must run on its owning GUI thread")

    def set_plot_height(self, height: int | None):
        """Let an embedding viewport bound its plot without changing other charts."""
        self._gui_thread()
        if height is not None and (type(height) is not int or not 170 <= height <= 1000):
            raise ValueError("Plot height must be between 170 and 1000 pixels, or None")
        self.plot.setMinimumHeight(170 if height is None else height)
        self.plot.setMaximumHeight(16777215 if height is None else height)

    def clear(self):
        self._gui_thread()
        self.dismiss_point_actions()
        self._marker_items = []
        self.snapshot = None
        self._extents = ()
        self.plot.clear()
        self.zero_line = self.today_line = self._empty_label = None
        self.plot.hide()
        self.scope_label.clear()
        self.status_label.setText("Select an account to inspect its history.")
        self.model.replace((), "USD", 1)
        self._clear_details()
        for control in (
            self.reconstruction_toggle,
            self.book_toggle,
            self.audit_toggle,
            self.fit_button,
            self.scope_details_button,
        ):
            control.setEnabled(False)

    def set_loading(self, message="Loading history…"):
        self.clear()
        self.status_label.setText(message)

    def set_error(self, message):
        self.clear()
        self.status_label.setText(f"History unavailable: {message}. Account details remain available above.")

    def set_snapshot(self, snapshot: AccountHistorySnapshot, *, document_titles=None):
        self._gui_thread()
        self.snapshot = snapshot
        self._document_titles = dict(document_titles or {})
        financial = snapshot.product_type != "tangible_asset"
        self.reconstruction_toggle.setVisible(financial)
        self.book_toggle.setVisible(financial)
        self.audit_toggle.setVisible(not financial)
        self.reconstruction_toggle.setEnabled(
            any(s.series_id == "daily_reconstructed" and s.points for s in snapshot.series)
        )
        self.scope_details_button.setEnabled(True)
        self.book_toggle.setEnabled(any(s.series_id == "book" and s.points for s in snapshot.series))
        self.audit_toggle.setEnabled(any(s.series_id == "tangible_audit" and s.points for s in snapshot.series))
        self._render()

    def _render(self):
        self._gui_thread()
        snapshot = self.snapshot
        if snapshot is None:
            return
        selected = self._selected_id()
        self.dismiss_point_actions()
        self._marker_items = []
        direction = -1 if snapshot.account_kind == "liability" else 1
        meaning = "amount owed" if direction == -1 else "value / balance"
        range_label = "All available dates" if snapshot.start == date.min else snapshot.start.isoformat()
        self.scope_label.setText(
            f"{snapshot.account_name} · {snapshot.currency} {meaning} · {_scope(snapshot.tracking_scope)}\n"
            f"Chart: {range_label} to {snapshot.end.isoformat()} (end exclusive). "
            f"Inspection through {snapshot.as_of.isoformat()} inclusive."
            + (
                " Today is shown for reference; later dates are not evaluated."
                if date.today() > min(snapshot.as_of, snapshot.end - timedelta(days=1))
                else ""
            )
        )
        self.plot.clear()
        self.zero_line = self.today_line = self._empty_label = None
        self.plot.setLabel("left", f"{snapshot.currency} · {meaning}")
        self.plot.setLabel("bottom", "Calendar date")
        rows, notes, extents = [], list(snapshot.qualifications), []
        visible_series = tuple(self._visible_series(snapshot))
        visible_start = snapshot.start
        if visible_start == date.min:
            visible_start = min(
                (point.date for series in visible_series for point in series.points),
                default=min(snapshot.as_of, snapshot.end - timedelta(days=1)),
            )
        bands = set()
        grey_kinds = {
            "gap",
            "before_ownership_evidence",
            "before_asset_evidence",
            "ownership_unknown",
            "ownership_ended",
        }
        for interval in snapshot.intervals:
            # Core supplies interval meaning. Unknown boundaries are explained in
            # scope details, never converted into an all-time ownership claim.
            if interval.kind not in grey_kinds | {"overlap", "ownership", "uncertain_coverage"}:
                continue
            if interval.start is None and interval.kind not in grey_kinds:
                continue
            start = max(visible_start, interval.start or visible_start)
            visible_end = (
                min(snapshot.end, snapshot.as_of + timedelta(days=1)) if snapshot.as_of < date.max else snapshot.end
            )
            end = min(visible_end, interval.end or visible_end)
            if start >= end:
                continue
            color = (
                (90, 90, 90, 35)
                if interval.kind in grey_kinds
                else {
                    "overlap": (190, 125, 0, 35),
                    "ownership": (45, 110, 180, 18),
                    "uncertain_coverage": (90, 125, 150, 45),
                }[interval.kind]
            )
            brush = pg.mkBrush(color)
            if interval.kind == "uncertain_coverage":
                brush.setStyle(Qt.BDiagPattern)
            band = pg.LinearRegionItem(
                (start.toordinal(), end.toordinal()),
                movable=False,
                brush=brush,
                pen=pg.mkPen(None),
            )
            band.setZValue(-10)
            band.setData(0, interval.kind)
            self.plot.addItem(band, ignoreBounds=True)
            bands.add(interval.kind)
        if bands:
            labels = {
                "gap": "grey where source coverage is not established",
                "overlap": "amber source overlaps",
                "ownership": "blue ownership interval",
                "before_ownership_evidence": "grey before first ownership evidence (actual start may be earlier)",
                "before_asset_evidence": "grey before first asset evidence (ownership start unknown)",
                "ownership_unknown": "grey where ownership evidence is unknown",
                "ownership_ended": "grey after recorded ownership ended",
                "uncertain_coverage": "light pattern: recorded statement history; period boundaries and gaps may be unknown",
            }
            notes.append("Shading: " + "; ".join(labels[kind] for kind in sorted(bands)) + ". See Scope details.")
        if any(interval.kind == "unknown_coverage" for interval in snapshot.intervals):
            notes.append("Some source coverage boundaries are unknown; see Scope details.")
        if any(interval.kind == "activity_span" for interval in snapshot.intervals):
            notes.append(
                "CSV activity spans are inferred from the earliest/latest captured transaction dates; "
                "they do not establish complete statement coverage."
            )
        if "uncertain_coverage" in bands:
            notes.append(
                "Recorded statement history is bounded by captured activity/closing dates; "
                "no monthly period start or uninterrupted coverage is inferred."
            )
        plotted, omitted = 0, 0
        ending_refs = {
            reference
            for series in visible_series
            if series.series_id == "account_ending"
            for point in series.points
            for reference in point.references
        }
        for series in visible_series:
            rows.extend(_Row(series.label, point, series.qualification) for point in series.points)
            for exact in (series.minimum_debit_minor, series.maximum_debit_minor):
                if exact is not None:
                    try:
                        coordinate = float(exact * direction) / 100
                    except OverflowError:
                        continue
                    if isfinite(coordinate):
                        extents.append(coordinate)
            if series.qualification:
                notes.append(f"{series.label}: {series.qualification}")
            if series.reduced or series.limited:
                notes.append(f"{series.label}: showing {len(series.points):,} of {series.total_count:,} points.")
            # Series and scopes are independent. A missing value splits a line;
            # segment IDs are supplied by core and never inferred here.
            groups = {}
            for point in series.points:
                groups.setdefault((point.tracking_scope, point.segment_id), []).append(point)
            for points in groups.values():
                coordinates = []
                for point in points:
                    if point.debit_minor is None:
                        coordinates.append(None)
                        if series.series_id == "account_ending" or (
                            series.series_id == "ownership" and not ending_refs.intersection(point.references)
                        ):
                            self.plot.addItem(_event_line(point), ignoreBounds=True)
                        continue
                    try:
                        value = float(point.debit_minor * direction) / 100
                    except OverflowError:
                        value = float("inf")
                    if not isfinite(value):
                        coordinates.append(None)
                        omitted += 1
                        continue
                    coordinates.append((point.date.toordinal(), value, point))
                    plotted += 1
                for known, run in groupby(coordinates, key=lambda pair: pair is not None):
                    if known:
                        self._plot_run(series.series_id, tuple(run))
        self.model.replace(rows, snapshot.currency, direction)
        self._clear_details()
        if selected:
            for row_index, row in enumerate(self.model.rows):
                if row.point.point_id == selected:
                    index = self.proxy.mapFromSource(self.model.index(row_index, 0))
                    self.table.setCurrentIndex(index)
                    break
        # Reference guides remain useful with unknown balances; they never become
        # zero-valued account data. Keep an explicit empty-state message on plot.
        self.plot.setVisible(True)
        if not plotted:
            self._empty_label = pg.TextItem(
                "No plottable balance values in this range",
                color="#6b4c00",
                anchor=(0.5, 0.5),
                fill=(255, 255, 255, 220),
            )
            self._empty_label.setZValue(5)
            self.plot.addItem(self._empty_label, ignoreBounds=True)
        self.fit_button.setEnabled(self.plot.isVisibleTo(self))
        if not rows:
            notes.insert(
                0, "No eligible history in this chart range. Change the range or inspect Documents / Activity."
            )
        elif not plotted:
            notes.insert(0, "Values are unknown in this scope; inspect the exact rows below.")
        else:
            legend = "Dots are dated observations. "
            if self.reconstruction_toggle.isChecked() and any(
                s.series_id == "daily_reconstructed" and s.points for s in snapshot.series
            ):
                legend += "Teal steps use parsed source activity; gaps carry the last calculated balance. "
            if any(s.series_id == "reference_update" and s.points for s in snapshot.series):
                legend += "Amber diamonds mark balance reference updates; see exact details below. "
            if any(s.series_id == "book" and s.points for s in snapshot.series) and self.book_toggle.isChecked():
                legend += "Brown steps are reviewed books. "
            if any(s.series_id.startswith("tangible_") for s in snapshot.series):
                legend += "Dashed lines are annual-rate estimates; × marks audit history."
            notes.insert(0, legend.strip())
        reconstruction = snapshot.reconstruction
        if reconstruction is not None:
            if reconstruction.uncertainty_reference and reconstruction.uncertainty_reference.route == "activity":
                notes.insert(
                    0,
                    "Source identity calculation reached its limit; saved decisions are retained. "
                    "Inspect source activity and Scope details. Earlier known history remains shown.",
                )
            elif (
                reconstruction.uncertainty_reference
                and reconstruction.uncertainty_reference.route == "evidence_choices"
            ):
                notes.insert(
                    0,
                    "Balance at cutoff unknown: review overlapping evidence choices above. "
                    "Category review is separate; earlier known history remains shown.",
                )
            elif reconstruction.uncertainty_reference:
                notes.insert(
                    0,
                    "Balance at cutoff unknown: check possible repeated source rows above. "
                    "Category review is separate; earlier known history remains shown.",
                )
            elif reconstruction.status == "missing":
                notes.insert(0, "Daily balance unknown: record a dated balance reference above.")
            elif reconstruction.status == "conflict":
                notes.insert(
                    0,
                    "Balance at cutoff unknown: resolve conflicting latest balance references above. "
                    "Earlier known history remains shown.",
                )
            differences = sum(residual.difference_debit_minor != 0 for residual in reconstruction.residuals)
            if differences:
                notes.insert(
                    0, f"{differences} reference comparison(s) disagree with reconstruction; see Scope details."
                )
            updates = sum(bool(change.difference_debit_minor) for change in reconstruction.reference_changes)
            if updates:
                notes.insert(
                    0,
                    f"{updates} balance reference update(s) have unexplained differences. "
                    "These are source/reference comparisons; no ledger entries changed. See Scope details.",
                )
        if snapshot.limited:
            notes.insert(0, "Limited history: some requested points could not be returned; narrow the chart range.")
        if omitted:
            notes.append(f"{omitted:,} values exceed plot coordinate limits; exact amounts remain in the table.")
        notes.append(
            f"Snapshot contains {snapshot.returned_point_count:,} of {snapshot.total_point_count:,} points; "
            f"{len(rows):,} rows in the current table. Select a row for exact details."
        )
        self._scope_notes = tuple(dict.fromkeys(notes))
        if (
            reconstruction is not None
            and reconstruction.uncertainty_reference
            and reconstruction.uncertainty_reference.route == "activity"
        ):
            summary = "Source identity calculation reached its limit. Saved decisions are retained; see Scope details."
        elif (
            reconstruction is not None
            and reconstruction.uncertainty_reference
            and reconstruction.uncertainty_reference.route == "evidence_choices"
        ):
            summary = (
                "Balance at cutoff unknown: review overlapping evidence choices above. Category review is separate."
            )
        elif reconstruction is not None and reconstruction.uncertainty_reference:
            summary = (
                "Balance at cutoff unknown: check possible repeated source rows above. Category review is separate."
            )
        elif reconstruction is not None and reconstruction.status == "missing":
            summary = "Daily balance unknown: record a dated balance reference above."
        elif reconstruction is not None and reconstruction.status == "conflict":
            summary = (
                "Balance at cutoff unknown: conflicting latest balance references. Earlier known history remains shown."
            )
        elif not rows:
            summary = "No eligible history in this chart range; change the range or inspect Activity."
        elif not plotted:
            summary = "Values are unknown in this scope; inspect the exact rows below."
        elif self.reconstruction_toggle.isChecked() and any(
            s.series_id == "daily_reconstructed" and s.points for s in snapshot.series
        ):
            summary = "Teal steps: reconstructed daily closes. Dots: dated observations (right-click for evidence)."
        elif self.book_toggle.isChecked() and any(s.series_id == "book" and s.points for s in snapshot.series):
            summary = "Opening-based reviewed books: brown steps. Dots: observations (right-click for evidence)."
        else:
            summary = "Dots: observations (right-click for evidence). Dashed: annual-rate estimates. ×: audit history."
        if "gap" in bands:
            summary += " Grey: coverage not established."
        if "uncertain_coverage" in bands:
            summary += " Pattern: statement bounds uncertain."
        if bands & (grey_kinds - {"gap"}):
            summary += " Grey: outside recorded ownership / evidence."
        if any(interval.kind == "activity_span" for interval in snapshot.intervals):
            summary += " CSV spans are inferred."
        if any(interval.kind == "unknown_coverage" for interval in snapshot.intervals):
            summary += " Some coverage boundaries are unknown."
        count = (
            f"showing {snapshot.returned_point_count:,} of {snapshot.total_point_count:,} points; {len(rows):,} rows."
        )
        if snapshot.limited:
            detail = "Limited history: narrow the range. " + count
        elif omitted:
            detail = f"{omitted} values exceed coordinate limits. Exact amounts remain below."
        elif reconstruction is not None and any(c.difference_debit_minor for c in reconstruction.reference_changes):
            detail = "Amber diamonds: unexplained balance reference updates. See Scope details. " + count
        elif reconstruction is not None and any(r.difference_debit_minor for r in reconstruction.residuals):
            detail = "Some references disagree; inspect Scope details. " + count
        else:
            detail = count + " Qualifications: Scope details."
        self.status_label.setText(summary + "\n" + detail)
        self._extents = tuple(extents)
        self.fit_to_data()

    def _visible_series(self, snapshot):
        for series in snapshot.series:
            if series.series_id == "daily_reconstructed" and not self.reconstruction_toggle.isChecked():
                continue
            if series.series_id == "book" and not self.book_toggle.isChecked():
                continue
            if series.series_id == "tangible_audit" and not self.audit_toggle.isChecked():
                continue
            yield series

    def _plot_run(self, series_id, coordinates):
        x, y, points = zip(*coordinates, strict=True)
        item = None
        if series_id == "daily_reconstructed":
            self.plot.plot(x, y, pen=pg.mkPen("#087e86", width=2), stepMode="right")
        elif series_id == "book":
            item = self.plot.plot(
                x, y, data=points, pen=pg.mkPen("#934c00", width=2), stepMode="right", symbol="s", symbolSize=5
            )
        elif series_id == "tangible_estimated":
            self.plot.plot(x, y, pen=pg.mkPen("#7643a0", width=2, style=Qt.DashLine))
        elif series_id == "reference_update":
            item = self.plot.plot(
                x,
                y,
                data=points,
                pen=None,
                symbol="d",
                symbolSize=11,
                symbolPen=pg.mkPen("#865500", width=1.5),
                symbolBrush="#efbe64",
            )
        else:
            symbol, color = (
                ("x", "#626262")
                if series_id == "tangible_audit"
                else (("d", "#a44115") if series_id == "reviewed_value" else ("o", "#17629b"))
            )
            item = self.plot.plot(
                x,
                y,
                data=points,
                pen=None,
                symbol=symbol,
                symbolSize=9,
                symbolPen=pg.mkPen(color, width=1.5),
                symbolBrush=color,
            )
        if item is not None:
            self._marker_items.append(item.scatter)

    def _clear_point_menu(self):
        # QMenu.clear() removes actions but does not destroy addMenu() children.
        # Dispose them explicitly so old action data cannot retain snapshots.
        for submenu in self._point_submenus:
            submenu.close()
            submenu.clear()
            submenu.deleteLater()
        self._point_submenus = []
        self._point_menu.clear()

    def dismiss_point_actions(self):
        """Cancel popup/queued navigation when the owner's scope becomes stale."""
        self._plot_generation += 1
        self._point_menu.close()
        self._clear_point_menu()
        self._pending_point_route = None
        self._point_route_timer.stop()

    def _plot_clicked(self, event):
        if (
            event.button() != Qt.RightButton
            or self.snapshot is None
            or not self.plot.getViewBox().sceneBoundingRect().contains(event.scenePos())
        ):
            return
        hits = {}
        for scatter in self._marker_items:
            if scatter.isVisible():
                for spot in scatter.pointsAt(scatter.mapFromScene(event.scenePos())):
                    point = spot.data()
                    hits[point.series, point.point_id] = point
        if not hits:
            return
        event.accept()
        self._clear_point_menu()
        points = sorted(hits.values(), key=lambda p: (p.date, p.point_id))
        if len(points) > 50:
            self._point_menu.addAction(
                f"{len(points)} overlapping points; showing 50. Zoom in or use the exact table."
            ).setEnabled(False)
        for point_index, point in enumerate(points[:50], 1):
            label = f"{point.date} · {_amount(point.debit_minor, self.model.currency, self.model.direction)} · {point.basis[:72]}"
            if len(points) == 1:
                self._point_menu.addAction(label).setEnabled(False)
                menu = self._point_menu
            else:
                menu = self._point_menu.addMenu(f"{point_index}. {label}")
                self._point_submenus.append(menu)
            documents = {}
            histories = []
            for reference in point.references:
                if reference.source_sha256:
                    documents.setdefault(reference.source_sha256, reference)
                if reference.route != "original" or (reference.entry_key and not reference.source_sha256):
                    histories.append(reference)
            for index, (source, reference) in enumerate(documents.items(), 1):
                title = self._document_titles.get(source, f"Supporting document {index}")
                action = menu.addAction("Show document" if len(documents) == 1 else "Show document: " + title)
                action.setToolTip(title)
                action.setData(
                    (
                        self.snapshot,
                        self._plot_generation,
                        replace(reference, route="account_document", account_id=self.snapshot.account_id),
                    )
                )
            for reference in dict.fromkeys(histories):
                action = menu.addAction("View saved " + _reference_label(reference).lower() + "…")
                action.setData((self.snapshot, self._plot_generation, reference))
            if not documents and not histories:
                menu.addAction("No linked document or saved history for this point").setEnabled(False)
        self._point_menu.popup(event.screenPos().toPoint())

    def _point_action(self, action):
        context = action.data()
        if context is None:
            return
        snapshot, generation, reference = context
        if self.snapshot is not snapshot or generation != self._plot_generation:
            return
        self._pending_point_route = context
        # Let the native popup finish hiding before navigation starts a preview.
        self._point_route_timer.start(0)

    def _dispatch_point_route(self):
        context, self._pending_point_route = self._pending_point_route, None
        if context is not None:
            snapshot, generation, reference = context
            if self.snapshot is snapshot and generation == self._plot_generation:
                self.routeRequested.emit(reference)

    def fit_to_data(self):
        self._gui_thread()
        snapshot = self.snapshot
        if snapshot is None:
            return
        # X padding over a long history can look like a year of future data.
        # Use the selected calendar window, independently of Y's visual padding.
        data_cutoff = min(snapshot.as_of, snapshot.end - timedelta(days=1)).toordinal()
        today = date.today().toordinal()
        cutoff = max(data_cutoff, today)
        start = snapshot.start.toordinal()
        if snapshot.start == date.min:
            start = min((row.point.date.toordinal() for row in self.model.rows), default=data_cutoff)
        # A single-day chart still needs width; blank space belongs before the
        # cutoff, including at the earliest representable calendar date.
        start = min(start, cutoff - 1)
        self.plot.enableAutoRange(x=False, y=False)
        self.plot.setLimits(xMin=start, xMax=cutoff, maxXRange=cutoff - start)
        self.plot.setXRange(start, cutoff, padding=0)
        if self._extents:
            self.plot.setYRange(min(0, *self._extents), max(0, *self._extents), padding=0.08)
        else:
            self.plot.setYRange(-1, 1, padding=0)
        if self.zero_line is None:
            self.zero_line = pg.InfiniteLine(
                0,
                angle=0,
                movable=False,
                pen=pg.mkPen("#000000", width=1.25),
            )
            self.today_line = pg.InfiniteLine(
                today,
                angle=90,
                movable=False,
                pen=pg.mkPen("#187a3c", width=1.5),
                label="Today",
                labelOpts={"position": 0.98, "color": "#156b35", "angle": 90, "anchors": [(1, 1), (1, 1)]},
            )
            for guide in (self.zero_line, self.today_line):
                guide.setZValue(-2)
                self.plot.addItem(guide, ignoreBounds=True)
            if data_cutoff + 1 < today:
                band = pg.LinearRegionItem(
                    (data_cutoff + 1, today), movable=False, brush=pg.mkBrush(145, 105, 160, 12), pen=pg.mkPen(None)
                )
                band.setZValue(-20)
                band.setData(0, "outside_inspection")
                self.plot.addItem(band, ignoreBounds=True)
        self.today_line.setValue(today)
        low, high = self.plot.viewRange()[1]
        if self._empty_label is not None:
            self._empty_label.setPos((start + cutoff) / 2, low + (high - low) * 0.6)
        self._position_event_labels()

    def _position_event_labels(self, *_args):
        _position_event_labels(self.plot)

    def _selected_id(self):
        index = self.proxy.mapToSource(self.table.currentIndex())
        return self.model.rows[index.row()].point.point_id if index.isValid() else None

    def _clear_details(self):
        self.details.setPlainText("Select a history row to inspect its exact date, amount, basis and source.")
        self._references = ()
        self.reference_choice.clear()
        self.reference_choice.setEnabled(False)
        self.open_button.setEnabled(False)

    def _show_scope_details(self):
        snapshot = self.snapshot
        if snapshot is None:
            return
        self._clear_details()
        lines = list(self._scope_notes or snapshot.qualifications)
        references = []
        reconstruction = snapshot.reconstruction
        if reconstruction is not None:
            lines.append("Daily reconstruction: " + reconstruction.status.replace("_", " "))
            lines.extend(reconstruction.qualifications)
            for anchor in reconstruction.anchor_points:
                lines.append(
                    f"End-of-day reference: {anchor.date} · "
                    f"{_amount(anchor.debit_minor, snapshot.currency, self.model.direction)} · {anchor.basis}"
                )
                references.extend(anchor.references)
            for residual in reconstruction.residuals:
                point = residual.reference
                lines.append(
                    f"Comparison {point.date}: reference "
                    f"{_amount(point.debit_minor, snapshot.currency, self.model.direction)}; reconstructed "
                    f"{_amount(residual.reconstructed_debit_minor, snapshot.currency, self.model.direction)}; "
                    f"reference minus reconstruction "
                    f"{_amount(residual.difference_debit_minor, snapshot.currency, self.model.direction)} · {point.basis}"
                )
                references.extend(point.references)
            for change in reconstruction.reference_changes:
                lines.append(self._reference_change_text(change))
                references.extend(change.reference.references)
        for interval in snapshot.intervals:
            start = interval.start.isoformat() if interval.start else "Unknown start"
            end = interval.end.isoformat() if interval.end else "Unknown / open end"
            convention = (
                "endpoints inclusive; inferred from captured transaction dates, completeness not established"
                if interval.kind == "activity_span"
                else "bounds inclusive; recorded evidence only, period starts and intervening gaps may be unknown"
                if interval.kind == "uncertain_statement_history"
                else "end exclusive"
                if interval.kind
                in {
                    "gap",
                    "ownership",
                    "before_ownership_evidence",
                    "before_asset_evidence",
                    "ownership_unknown",
                    "ownership_ended",
                    "uncertain_coverage",
                }
                else "printed endpoints inclusive"
            )
            lines.append(f"{_scope(interval.kind).capitalize()}: {start} to {end} ({convention}).")
            references.extend(interval.references)
        for series in snapshot.series:
            if series.qualification:
                lines.append(f"{series.label}: {series.qualification}")
        self.details.setPlainText("\n".join(lines) or "No additional coverage or ownership qualification supplied.")
        self._set_references(tuple(dict.fromkeys(references)))

    def _selected(self, current, previous):
        index = self.proxy.mapToSource(current)
        if not index.isValid():
            self._clear_details()
            return
        row = self.model.rows[index.row()]
        point = row.point
        text = (
            f"{point.date.isoformat()} · {_amount(point.debit_minor, self.model.currency, self.model.direction)}\n"
            f"{row.label} · {point.basis} · {_scope(point.status)} · {_scope(point.tracking_scope)}"
        )
        if point.annual_rate_basis_points is not None:
            rate = point.annual_rate_basis_points
            text += f"\nAnnual rate: {'-' if rate < 0 else ''}{abs(rate) // 100}.{abs(rate) % 100:02d}%."
        if row.qualification:
            text += "\n" + row.qualification
        reconstruction = self.snapshot.reconstruction if self.snapshot is not None else None
        if reconstruction is not None:
            for residual in reconstruction.residuals:
                if residual.reference.point_id == point.point_id:
                    text += (
                        "\nReconstructed daily balance: "
                        + _amount(residual.reconstructed_debit_minor, self.model.currency, self.model.direction)
                        + "; reference minus reconstruction: "
                        + _amount(residual.difference_debit_minor, self.model.currency, self.model.direction)
                    )
            for change in reconstruction.reference_changes:
                if change.reference.date == point.date and (
                    change.reference.point_id == point.point_id or point.series == "reference_update"
                ):
                    text += "\n" + self._reference_change_text(change)
        text += f"\nPoint: {point.point_id}"
        for reference in point.references:
            identifiers = ", ".join(f"{key}: {value}" for key, value in vars(reference).items() if value is not None)
            text += "\n" + identifiers
        self.details.setPlainText(text)
        self._set_references(point.references)

    def _reference_change_text(self, change):
        def money(amount):
            return _amount(amount, self.model.currency, self.model.direction)

        if change.reconstructed_debit_minor is None:
            return (
                f"Balance reference update {change.reference.date}: {money(change.reference.debit_minor)}. "
                "History resumes after an unknown interval; no ledger entry changed."
            )
        return (
            f"Balance reference update {change.reference.date}: prior projection "
            f"{money(change.reconstructed_debit_minor)}; new reference {money(change.reference.debit_minor)}; "
            f"unexplained difference {money(change.difference_debit_minor)}. "
            "Derived comparison only; no ledger entry changed."
        )

    def _set_references(self, references):
        self._references = references
        self.reference_choice.clear()
        for ref in self._references:
            self.reference_choice.addItem(_reference_label(ref))
        self.reference_choice.setEnabled(bool(self._references))
        self.open_button.setEnabled(bool(self._references))

    def _open_reference(self):
        index = self.reference_choice.currentIndex()
        if 0 <= index < len(self._references):
            self.routeRequested.emit(self._references[index])

    def _copy_row(self):
        if self.table.currentIndex().isValid():
            QApplication.clipboard().setText(self.details.toPlainText())
