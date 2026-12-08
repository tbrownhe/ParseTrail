"""Read-only PDF and original-text viewing from verified bytes, in memory."""

from __future__ import annotations

import atexit
import csv
import hashlib
import io
import re
import time
import weakref
from decimal import Decimal

from PySide6.QtCore import (
    QAbstractTableModel,
    QBuffer,
    QByteArray,
    QCoreApplication,
    QEvent,
    QIODevice,
    QModelIndex,
    QObject,
    QPointF,
    QSortFilterProxyModel,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from parsetrail.core.original_document import OriginalDocumentBytes
from parsetrail.core.profile_store import MAX_SOURCE_BYTES, SavedImport
from parsetrail.gui.form_state import install_initial_focus

try:
    from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
    from PySide6.QtPdfWidgets import QPdfView
except ImportError:
    QPdfDocument = QPdfSearchModel = QPdfView = None

MAX_CSV_ROWS = 100_000
MAX_CSV_COLUMNS = 256
MAX_CSV_CELLS = 500_000
MAX_STRUCTURED_RECORDS = 10_000
MAX_ORIGINAL_TEXT_CHARACTERS = 2_000_000
MAX_AUTO_HIGHLIGHT_PAGES = 100
MAX_AUTO_HIGHLIGHT_TEXT = 200_000
MAX_AUTO_HIGHLIGHT_DESCRIPTION = 1024
_CSV_READERS: set[QThread] = set()
_VIEWERS: set[DocumentView] = set()


def _finish_viewers() -> None:
    for viewer in tuple(_VIEWERS):
        viewer.close()
    for reader in tuple(_CSV_READERS):
        reader.requestInterruption()
        while reader.isRunning():
            reader.wait(10)
            time.sleep(0.001)
        reader.wait()
        _CSV_READERS.discard(reader)


atexit.register(_finish_viewers)


class _DocumentFindEdit(QLineEdit):
    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            # QLineEdit emits returnPressed but otherwise lets a dialog's
            # default button consume Return (Previous in this toolbar).
            event.accept()


if QPdfSearchModel is not None:

    class _PageSearchModel(QPdfSearchModel):
        """Use Qt's page geometry without its document-wide background scan.

        Qt 6.11's public resultsOnPage()/updatePage() search the requested page;
        its timer normally visits every other page. Stop that owned timer.
        Manual Find uses an ordinary QPdfSearchModel independently.
        """

        def timerEvent(self, event):
            self.killTimer(event.timerId())


class _CsvReader(QThread):
    def __init__(self, source: bytes):
        super().__init__()
        self.source = source
        self.headers: tuple[str, ...] = ()
        self.rows: tuple[tuple[str, ...], ...] = ()
        self.truncated = False
        self.error: str | None = None

    def run(self) -> None:
        try:
            if self.isInterruptionRequested():
                return
            records = csv.reader(io.StringIO(self.source.decode("utf-8-sig"), newline=""), strict=True)
            first = next(records, [])
            self.headers = tuple(first[:MAX_CSV_COLUMNS])
            self.truncated = len(first) > MAX_CSV_COLUMNS
            rows, cells = [], len(self.headers)
            for record in records:
                if self.isInterruptionRequested():
                    return
                values = tuple(record[:MAX_CSV_COLUMNS])
                if len(rows) >= MAX_CSV_ROWS or cells + len(values) > MAX_CSV_CELLS:
                    self.truncated = True
                    break
                self.truncated |= len(record) > MAX_CSV_COLUMNS
                rows.append(values)
                cells += len(values)
            self.rows = tuple(rows)
        except (UnicodeError, csv.Error):
            self.error = "This original CSV cannot be displayed as a UTF-8 CSV table."
        finally:
            self.source = b""
            if self.isInterruptionRequested():
                self.headers, self.rows = (), ()


class _CsvModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.headers: tuple[str, ...] = ()
        self.rows: tuple[tuple[str, ...], ...] = ()
        self.columns = 0
        self.source_record_numbers = False

    def replace(self, headers=(), rows=()) -> None:
        self.beginResetModel()
        self.headers, self.rows = headers, rows
        self.columns = max((len(headers), *(len(row) for row in rows)))
        self.endResetModel()

    def rowCount(self, _parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, _parent=QModelIndex()):
        return self.columns

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        if orientation == Qt.Vertical:
            return str(section + (2 if self.source_record_numbers else 1))
        return self.headers[section] if section < len(self.headers) else ""

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        row = self.rows[index.row()]
        return row[index.column()] if index.column() < len(row) else ""


def _record_value(record, role, default=None):
    value = getattr(record, role, None)
    return value if value is not None else default


class _StructuredModel(QAbstractTableModel):
    HEADERS = (
        "Record",
        "Activity kind",
        "Source date",
        "Exact amount",
        "Currency",
        "Source account",
        "Use / qualification",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.records = ()

    def replace(self, records=()):
        self.beginResetModel()
        self.records = tuple(records)
        self.endResetModel()

    def rowCount(self, _parent=QModelIndex()):
        return len(self.records)

    def columnCount(self, _parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.HEADERS[section] if orientation == Qt.Horizontal else str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        record = self.records[index.row()]
        if role == Qt.UserRole:
            return index.row()
        if role == Qt.TextAlignmentRole and index.column() == 3:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        return (
            record.record_type,
            record.fact_kind.replace("_", " "),
            _record_value(record, "primary_date", "Unknown"),
            _record_value(record, "amount_decimal", "Unknown"),
            record.currency or "Unknown",
            record.source_account or "Unknown",
            (record.noncandidate_reason or "Retained evidence").replace("_", " "),
        )[index.column()]


class _StructuredProxy(QSortFilterProxyModel):
    def lessThan(self, left, right):
        if left.column() == 3:
            values = (left.data(), right.data())

            def key(value):
                return (value == "Unknown", Decimal(0) if value == "Unknown" else Decimal(value))

            return key(values[0]) < key(values[1])
        return super().lessThan(left, right)


class DocumentView(QWidget):
    """Reusable read-only rendering content; owns its native PDF resources."""

    load_finished = Signal(bool)
    finished = Signal(int)

    def __init__(
        self,
        saved: SavedImport | OriginalDocumentBytes,
        parent=None,
        *,
        initial_page: int | None = None,
        context: str = "",
        embedded: bool = False,
        navigation_target=None,
    ):
        super().__init__(parent)
        self._embedded = embedded
        self._saved: SavedImport | OriginalDocumentBytes | None = saved
        self._initial_page = initial_page
        self._navigation_target = navigation_target
        self._structured = False
        self._structured_source = b""
        self._csv_truncated = False
        self._navigation_generation = 0
        self._search_generation = 0
        self._search_intent = self._search_delivery = None
        self._auto_description = None
        self._applying_target = False
        self._navigation_scope = ""
        self._closed = False
        self._delete_pending = False
        self._host_connections = []
        self.pending, self.ready = True, False
        self.error: str | None = None
        self.needs_password = False
        self.pdf_document = self.pdf_view = self.pdf_buffer = self.search_model = None
        self._auto_search_model = None
        self._csv_reader: _CsvReader | None = None
        self._search_index = -1
        layout = QVBoxLayout(self)
        self.heading = QLabel((context[:240] + "…" if len(context) > 240 else context) or "Original document")
        self.heading.setToolTip(context)
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.scope = QLabel("Full document; may contain other accounts. Read-only; opened in memory.")
        self.scope.setWordWrap(True)
        layout.addWidget(self.scope)
        self.pdf_controls = QWidget()
        controls = QGridLayout(self.pdf_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        self.previous_page = QPushButton("Previous")
        self.next_page = QPushButton("Next")
        self.page = QSpinBox()
        self.page.setPrefix("Page ")
        self.page.setRange(1, 1)
        self.page.setAccessibleName("Original document page")
        self.previous_page.clicked.connect(self._previous_page)
        self.next_page.clicked.connect(self._next_page)
        self.page.valueChanged.connect(self._go_to_page)
        self.zoom_out = QPushButton("−")
        self.zoom_out.setAccessibleName("Zoom out")
        self.zoom_out.setToolTip("Zoom out")
        self.zoom_out.clicked.connect(self._zoom_out)
        self.zoom_in = QPushButton("+")
        self.zoom_in.setAccessibleName("Zoom in")
        self.zoom_in.setToolTip("Zoom in")
        self.zoom_in.clicked.connect(self._zoom_in)
        self.fit_width = QPushButton("Fit width")
        self.fit_width.clicked.connect(self._fit_width)
        self.zoom_label = QLabel("Fit width")
        self.page_text_toggle = QCheckBox("Page text")
        self.page_text_toggle.toggled.connect(self._show_page_text)
        self._page_controls = (
            self.previous_page,
            self.next_page,
            self.page,
            self.zoom_out,
            self.zoom_in,
            self.fit_width,
            self.zoom_label,
        )
        for column, widget in enumerate(self._page_controls):
            controls.addWidget(widget, 0, column)
        controls.setColumnStretch(7, 1)
        controls.addWidget(self.page_text_toggle, 0, 8)
        self._compact_controls = False
        layout.addWidget(self.pdf_controls)
        self.find_controls = QWidget()
        find = QHBoxLayout(self.find_controls)
        find.setContentsMargins(0, 0, 0, 0)
        self.find_text = _DocumentFindEdit()
        self.find_text.setPlaceholderText("Find in document (Ctrl+F)")
        self.find_text.setAccessibleName("Find in original document")
        self.find_text.installEventFilter(self)
        self.find_previous = QPushButton("Previous match")
        self.find_next = QPushButton("Next match")
        self.find_previous.clicked.connect(self._find_previous)
        self.find_next.clicked.connect(self._find_next)
        self.find_text.returnPressed.connect(self._find_next)
        self.find_count = QLabel()
        for widget in (self.find_text, self.find_previous, self.find_next, self.find_count):
            find.addWidget(widget)
        layout.addWidget(self.find_controls)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._search)
        self._search_result_timer = QTimer(self)
        self._search_result_timer.setSingleShot(True)
        self._search_result_timer.timeout.connect(self._deliver_search_results)
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._highlight_description)
        self.find_text.textChanged.connect(self._queue_search)
        self.password_controls = QWidget()
        password_layout = QHBoxLayout(self.password_controls)
        password_layout.setContentsMargins(0, 0, 0, 0)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("PDF password; this session only")
        self.password.setAccessibleName("Original PDF password")
        self.unlock = QPushButton("Unlock PDF")
        self.unlock.clicked.connect(self._unlock)
        self.password.returnPressed.connect(self._unlock)
        password_layout.addWidget(self.password)
        password_layout.addWidget(self.unlock)
        layout.addWidget(self.password_controls)
        self.password_controls.hide()
        self.body = QStackedWidget()
        self.message = QLabel("Loading original document…")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignCenter)
        self.body.addWidget(self.message)
        self.pdf_panel = QSplitter(Qt.Vertical, self)
        self.pdf_panel.hide()
        self.page_text = QPlainTextEdit(self.pdf_panel)
        self.page_text.setReadOnly(True)
        self.page_text.setAccessibleName("Selectable text from the current PDF page")
        self.csv_panel = QWidget()
        csv_layout = QVBoxLayout(self.csv_panel)
        csv_layout.setContentsMargins(0, 0, 0, 0)
        self.csv_model = _CsvModel(self)
        self.csv_table = QTableView()
        self.csv_table.setModel(self.csv_model)
        self.csv_table.setEditTriggers(QTableView.NoEditTriggers)
        self.csv_table.setAlternatingRowColors(True)
        self.csv_table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.csv_table.horizontalHeader().setDefaultSectionSize(160)
        self.csv_table.selectionModel().currentChanged.connect(self._selected_csv_cell)
        csv_layout.addWidget(self.csv_table)
        csv_layout.addWidget(QLabel("Selected cell (full value; select and copy as needed)"))
        self.csv_cell = QPlainTextEdit()
        self.csv_cell.setReadOnly(True)
        self.csv_cell.setMaximumHeight(90)
        csv_layout.addWidget(self.csv_cell)
        self.body.addWidget(self.csv_panel)
        self.structured_tabs = QTabWidget()
        self.original_text = QPlainTextEdit()
        self.original_text.setReadOnly(True)
        self.original_text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.original_text.setAccessibleName("Read-only original text; markup is displayed as text")
        original_panel = QWidget()
        original_layout = QVBoxLayout(original_panel)
        original_layout.setContentsMargins(0, 0, 0, 0)
        self.original_notice = QLabel()
        self.original_notice.setWordWrap(True)
        self.original_notice.setTextFormat(Qt.PlainText)
        original_layout.addWidget(self.original_notice)
        original_layout.addWidget(self.original_text, 1)
        self.structured_tabs.addTab(original_panel, "Original text")
        parsed = QWidget()
        parsed_layout = QVBoxLayout(parsed)
        self.record_search = QLineEdit()
        self.record_search.setPlaceholderText("Filter parsed records")
        self.record_search.setAccessibleName("Filter parsed records by any displayed field")
        parsed_layout.addWidget(self.record_search)
        self.records_model = _StructuredModel(self)
        self.records_proxy = _StructuredProxy(self)
        self.records_proxy.setSourceModel(self.records_model)
        self.records_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.records_proxy.setFilterKeyColumn(-1)
        self.record_search.textChanged.connect(self.records_proxy.setFilterFixedString)
        self.records_table = QTableView()
        self.records_table.setModel(self.records_proxy)
        self.records_table.setEditTriggers(QTableView.NoEditTriggers)
        self.records_table.setSelectionBehavior(QTableView.SelectRows)
        self.records_table.setSelectionMode(QTableView.SingleSelection)
        self.records_table.setAlternatingRowColors(True)
        self.records_table.setSortingEnabled(True)
        self.records_table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.records_table.horizontalHeader().setDefaultSectionSize(150)
        self.records_table.selectionModel().currentChanged.connect(self._selected_record)
        self.records_table.setAccessibleName("Parsed source records; cash and noncash activity remain distinct")
        self.records_table.setMinimumHeight(96)
        parsed_layout.addWidget(self.records_table, 1)
        self.record_details_panel = QWidget()
        record_detail_layout = QVBoxLayout(self.record_details_panel)
        record_detail_layout.setContentsMargins(0, 0, 0, 0)
        self.record_fields = QComboBox()
        self.record_fields.setAccessibleName("Parsed field and original source location")
        field_row = QHBoxLayout()
        field_row.addWidget(self.record_fields, 1)
        self.show_field_button = QPushButton("Show field in original text")
        self.show_field_button.clicked.connect(self._show_structured_field)
        field_row.addWidget(self.show_field_button)
        record_detail_layout.addLayout(field_row)
        self.record_details = QPlainTextEdit()
        self.record_details.setReadOnly(True)
        self.record_details.setMaximumHeight(170)
        self.record_details.setAccessibleName(
            "Exact parsed fields, raw values and byte or field locations; select to copy"
        )
        record_detail_layout.addWidget(self.record_details)
        parsed_layout.addWidget(self.record_details_panel)
        if embedded:
            self.record_details_panel.hide()
            note = QLabel("Open separately for exact fields and source locations.")
            note.setWordWrap(True)
            note.setTextFormat(Qt.PlainText)
            parsed_layout.addWidget(note)
        self.structured_tabs.addTab(parsed, "Parsed records")
        self.body.addWidget(self.structured_tabs)
        QShortcut(QKeySequence.Copy, self.records_table, activated=self._copy_structured_cells)
        layout.addWidget(self.body, 1)
        self.status = QLabel("Loading original document…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        if embedded:
            # The import host already identifies the selected file and reports
            # loading failures. Keep its constrained source pane for the page.
            self.heading.hide()
            self.scope.hide()
            self.status.hide()
        self._set_pdf_controls(False)
        self.pdf_controls.hide()
        self.find_controls.hide()
        QShortcut(QKeySequence.Find, self, activated=self._focus_find)
        QShortcut(QKeySequence.Copy, self.csv_table, activated=self._copy_csv_cells)
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._load)
        self._load_timer.start(0)
        _VIEWERS.add(self)
        if parent is not None:
            viewer_ref = weakref.ref(self)

            def host_finished(*_args):
                viewer = viewer_ref()
                if viewer is not None and isValid(viewer):
                    viewer.close()

            self._host_connections.append(parent.destroyed.connect(host_finished))
            if isinstance(parent, QDialog):
                self._host_connections.append(parent.finished.connect(host_finished))
        app = QCoreApplication.instance()
        if app is not None and not app.property("parsetrailDocumentViewerExitHook"):
            app.setProperty("parsetrailDocumentViewerExitHook", True)
            app.aboutToQuit.connect(_finish_viewers)

    def _load(self) -> None:
        if self._closed:
            return
        saved = self._saved
        if (
            not isinstance(saved, (SavedImport, OriginalDocumentBytes))
            or saved.suffix not in (".pdf", ".csv", ".ofx", ".qfx")
            or type(saved.source) is not bytes
            or not 0 < len(saved.source) <= MAX_SOURCE_BYTES
            or hashlib.sha256(saved.source).hexdigest()
            != (saved.evidence.source_sha256 if isinstance(saved, SavedImport) else saved.source_sha256)
            or (
                isinstance(saved, SavedImport)
                and hashlib.sha256(saved.definition).hexdigest() != saved.evidence.definition_sha256
            )
        ):
            self._fail("The retained original failed its integrity or size check. Reopen it to retry.")
            return
        if (
            saved.suffix in {".ofx", ".qfx"}
            or getattr(saved, "parsed_records", ())
            or getattr(saved, "parsed_records_unavailable", False)
        ):
            self._load_structured(saved)
            return
        if saved.suffix == ".csv":
            reader = _CsvReader(saved.source)
            self._csv_reader = reader
            _CSV_READERS.add(reader)
            reader.finished.connect(self._csv_finished)
            reader.finished.connect(lambda: _CSV_READERS.discard(reader))
            reader.finished.connect(reader.deleteLater)
            reader.start()
            return
        if QPdfDocument is None or QPdfView is None:
            self._fail("PDF viewing is unavailable in this installation. Install a build with the Qt PDF runtime.")
            return
        self.pdf_buffer = QBuffer(self)
        self.pdf_buffer.setData(QByteArray(saved.source))
        self.pdf_buffer.open(QIODevice.ReadOnly)
        self.pdf_document = QPdfDocument(self)
        # Qt/PDFium rereads the Windows thread's last-error value after emitting
        # error/password signals inside load(). GUI work in a direct receiver
        # can overwrite that value before load() returns. Deliver our UI work
        # through this viewer's event loop after the native load has unwound.
        self.pdf_document.passwordRequired.connect(self._password_required, Qt.QueuedConnection)
        self.pdf_view = QPdfView(self)
        self.pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
        self.pdf_view.setPageSpacing(16)
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.pdf_view.setDocument(self.pdf_document)
        self.pdf_view.installEventFilter(self)
        self.pdf_view.viewport().installEventFilter(self)
        for scrollbar in (self.pdf_view.verticalScrollBar(), self.pdf_view.horizontalScrollBar()):
            scrollbar.sliderPressed.connect(self._manual_pdf_navigation)
            scrollbar.actionTriggered.connect(self._manual_pdf_navigation)
        self.pdf_view.pageNavigator().currentPageChanged.connect(self._page_changed)
        self.search_model = QPdfSearchModel(self)
        self.search_model.setDocument(self.pdf_document)
        self._auto_search_model = _PageSearchModel(self)
        self._auto_search_model.setDocument(self.pdf_document)
        self.search_model.countChanged.connect(self._search_results)
        self.pdf_view.setSearchModel(self.search_model)
        self.pdf_document.statusChanged.connect(self._pdf_status, Qt.QueuedConnection)
        self.pdf_panel.addWidget(self.pdf_view)
        self.pdf_panel.addWidget(self.page_text)
        self.pdf_panel.setSizes([500, 180])
        self.page_text.hide()
        self.body.addWidget(self.pdf_panel)
        self.pdf_document.load(self.pdf_buffer)

    def _pdf_status(self, status) -> None:
        if self._closed:
            return
        # A retry may have superseded this queued notification. In particular,
        # do not turn an obsolete Loading signal into a second Ready delivery.
        if status != self.pdf_document.status():
            return
        if status == QPdfDocument.Status.Ready:
            count = self.pdf_document.pageCount()
            if not count:
                self._fail("This PDF contains no viewable pages.")
                return
            self.pending, self.ready, self.error, self.needs_password = False, True, None, False
            self.password_controls.hide()
            self.pdf_controls.show()
            self.find_controls.show()
            self._set_pdf_controls(True)
            self.body.setCurrentWidget(self.pdf_panel)
            self.page.setMaximum(count)
            self.page.setSuffix(f" of {count}")
            selected = (
                self._initial_page if isinstance(self._initial_page, int) and 1 <= self._initial_page <= count else 1
            )
            self.page.setValue(selected)
            self._go_to_page(selected)
            self._page_changed(selected - 1)
            self.status.setText("Original PDF · Full document; may contain other accounts.")
            if self._navigation_target is not None:
                self.navigate_target(self._navigation_target)
            self.load_finished.emit(True)
        elif status == QPdfDocument.Status.Error:
            if self.pdf_document.error() == QPdfDocument.Error.IncorrectPassword:
                self._password_required()
            else:
                self._fail(
                    "This original PDF could not be displayed. It may be damaged or use unsupported PDF security."
                )

    def _password_required(self) -> None:
        if self._closed:
            return
        if (
            self.pdf_document.status() != QPdfDocument.Status.Error
            or self.pdf_document.error() != QPdfDocument.Error.IncorrectPassword
        ):
            return
        if self.needs_password and not self.pending:
            return
        self.pending, self.ready, self.needs_password = False, False, True
        self.message.setText("This original PDF requires a password. Enter it above for this session only.")
        self.body.setCurrentWidget(self.message)
        self.status.setText("Password required to view this original PDF.")
        self.password_controls.show()
        if not self._embedded:
            self.password.setFocus()
        self.load_finished.emit(False)

    def _unlock(self) -> None:
        if self._closed or not self.needs_password or not self.password.text():
            return
        self.pending = True
        self.pdf_document.setPassword(self.password.text())
        self.password.clear()
        self.pdf_buffer.seek(0)
        self.pdf_document.load(self.pdf_buffer)

    def set_compact_controls(self, compact: bool) -> None:
        """Wrap ordinary toolbar widgets for a narrow embedded browser pane.

        PDF consumers/documents are untouched. Dialog hosts retain their normal
        one-row controls unless their caller explicitly requests this mode.
        """
        compact = bool(compact)
        if compact == self._compact_controls:
            return
        self._compact_controls = compact
        controls = self.pdf_controls.layout()
        while controls.count():
            controls.takeAt(0)
        for column in range(9):
            controls.setColumnStretch(column, 0)
        if compact:
            for column, widget in enumerate((self.previous_page, self.next_page, self.page, self.page_text_toggle)):
                controls.addWidget(widget, 0, column)
            for column, widget in enumerate((self.zoom_out, self.zoom_in, self.fit_width, self.zoom_label)):
                controls.addWidget(widget, 1, column)
            controls.setColumnStretch(2, 1)
        else:
            for column, widget in enumerate(self._page_controls):
                controls.addWidget(widget, 0, column)
            controls.setColumnStretch(7, 1)
            controls.addWidget(self.page_text_toggle, 0, 8)
        for button, full, short, description in (
            (self.previous_page, "Previous", "‹", "Previous page"),
            (self.next_page, "Next", "›", "Next page"),
            (self.zoom_out, "−", "−", "Zoom out"),
            (self.zoom_in, "+", "+", "Zoom in"),
            (self.find_previous, "Previous match", "‹", "Previous search match"),
            (self.find_next, "Next match", "›", "Next search match"),
        ):
            button.setText(short if compact else full)
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.setMinimumWidth(30 if compact else 0)
            button.setMaximumWidth(30 if compact else 16777215)

    def _set_pdf_controls(self, enabled: bool) -> None:
        self.pdf_controls.setEnabled(enabled)
        self.find_controls.setEnabled(enabled)
        self.find_previous.setEnabled(False)
        self.find_next.setEnabled(False)

    def _go_to_page(self, page: int) -> None:
        if not self._applying_target:
            self._manual_pdf_navigation()
        if self.ready and self.pdf_view is not None:
            self.pdf_view.pageNavigator().jump(page - 1, QPointF())

    def _previous_page(self) -> None:
        self.page.setValue(self.page.value() - 1)

    def _next_page(self) -> None:
        self.page.setValue(self.page.value() + 1)

    def _zoom_out(self) -> None:
        self._zoom(1 / 1.2)

    def _zoom_in(self) -> None:
        self._zoom(1.2)

    def _find_previous(self) -> None:
        if self._structured:
            self._find_original_text(backward=True)
            return
        if not self.ready or self.search_model is None:
            return
        if self._search_timer.isActive() or self.search_model.searchString() != self.find_text.text():
            self._search()
            return
        self._find_result(-1)

    def _find_next(self) -> None:
        if self._structured:
            self._find_original_text()
            return
        if not self.ready or self.search_model is None:
            return
        if self._search_timer.isActive() or self.search_model.searchString() != self.find_text.text():
            self._search()
            return
        self._find_result(1)

    def _queue_search(self, *_args) -> None:
        if not self._closed:
            self._cancel_auto_description("Automatic description highlight cleared for manual search.")
            self._search_generation += 1
            self._search_intent = self._search_delivery = None
            self._search_result_timer.stop()
            self.find_previous.setEnabled(False)
            self.find_next.setEnabled(False)
            self.find_count.clear()
            self._search_timer.start(200)

    def _page_changed(self, index: int) -> None:
        if self._closed or self.pdf_document is None:
            return
        if not self._applying_target and self._auto_description is not None and index != self._auto_description[1]:
            self._manual_pdf_navigation()
        self.page.blockSignals(True)
        self.page.setValue(index + 1)
        self.page.blockSignals(False)
        self.previous_page.setEnabled(index > 0)
        self.next_page.setEnabled(index + 1 < self.pdf_document.pageCount())
        if self.page_text_toggle.isChecked():
            self._show_page_text(True)

    def _fit_width(self) -> None:
        if self.ready and self.pdf_view is not None:
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            self.zoom_label.setText("Fit width")

    def _zoom(self, multiplier: float) -> None:
        if not self.ready or self.pdf_view is None:
            return
        factor = self.pdf_view.zoomFactor()
        if self.pdf_view.zoomMode() != QPdfView.ZoomMode.Custom:
            width = self.pdf_document.pagePointSize(self.page.value() - 1).width()
            factor = (self.pdf_view.viewport().width() - 12) / max(1, width * self.pdf_view.logicalDpiX() / 72)
        factor = max(0.25, min(4.0, factor * multiplier))
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.pdf_view.setZoomFactor(factor)
        self.zoom_label.setText(f"{round(factor * 100)}%")

    def _show_page_text(self, visible: bool) -> None:
        self.page_text.setVisible(visible)
        if visible and self.ready and self.pdf_document is not None:
            text = self.pdf_document.getAllText(self.page.value() - 1).text()
            self.page_text.setPlainText(text or "No selectable text on this page; it may be scanned.")

    def _focus_find(self) -> None:
        if self.ready and self._structured:
            self.find_text.setFocus()
            self.find_text.selectAll()
            return
        if self.ready and self.pdf_view is not None:
            self._cancel_auto_description("Automatic description highlight cleared for manual search.")
            self.find_text.setFocus()
            self.find_text.selectAll()

    def _search(self) -> None:
        if self._structured:
            self._find_original_text(reset=True)
            return
        if not self.ready or self.search_model is None:
            return
        self._search_timer.stop()
        self._cancel_auto_description("Automatic description highlight cleared for manual search.")
        self._search_index = -1
        self._search_intent = (self._search_generation, self._navigation_generation, self.find_text.text())
        self.search_model.setSearchString(self._search_intent[2])
        self._search_results()

    def _search_results(self) -> None:
        if self._closed or self.search_model is None:
            return
        if self._auto_description is not None:
            return  # Automatic search never follows document-wide result callbacks.
        if self._search_intent is None:
            return
        # Qt can discover a result while QPdfView is painting. Navigation must
        # wait until that native callback has unwound, with its query captured.
        self._search_delivery = self._search_intent
        self._search_result_timer.start(0)

    def _deliver_search_results(self) -> None:
        captured, self._search_delivery = self._search_delivery, None
        if (
            self._closed
            or self.search_model is None
            or captured is None
            or captured != self._search_intent
            or captured[0] != self._search_generation
            or captured[2] != self.find_text.text()
            or captured[2] != self.search_model.searchString()
            or self._auto_description is not None
        ):
            return
        count = self.search_model.count()
        if not self.find_text.text():
            count = 0
        self.find_previous.setEnabled(count > 0)
        self.find_next.setEnabled(count > 0)
        self.find_count.setText(f"{count} match(es)" if self.find_text.text() else "")
        if count and self._search_index < 0 and self.find_text.text() and captured[1] == self._navigation_generation:
            self._find_result(1)

    def _find_result(self, direction: int) -> None:
        if (
            self._closed
            or self.search_model is None
            or not self.search_model.count()
            or self.search_model.searchString() != self.find_text.text()
            or not self.find_text.text()
        ):
            return
        self._search_index = (self._search_index + direction) % self.search_model.count()
        self.pdf_view.setCurrentSearchResultIndex(self._search_index)
        self.pdf_view.pageNavigator().jump(self.search_model.resultAtIndex(self._search_index))
        self.find_count.setText(f"{self._search_index + 1} of {self.search_model.count()}")

    def _csv_finished(self) -> None:
        reader = self._csv_reader
        self._csv_reader = None
        if self._closed or reader is None:
            return
        if reader.error:
            self._fail(reader.error)
            return
        self.csv_model.replace(reader.headers, reader.rows)
        self._csv_truncated = reader.truncated
        self.pending, self.ready, self.error = False, True, None
        self.status.setText(
            f"Original CSV · {len(reader.rows)} data row(s) displayed as text; no date or money conversion."
            + (" Viewer limit reached: this table shows only part of the original." if reader.truncated else "")
        )
        if not self.csv_model.columnCount():
            self.message.setText("This CSV contains no cells.")
            self.body.setCurrentWidget(self.message)
        else:
            self.body.setCurrentWidget(self.csv_panel)
        if self._navigation_target is not None:
            self.navigate_target(self._navigation_target)
        self.load_finished.emit(True)

    def _load_structured(self, saved):
        text = getattr(saved, "original_text", None)
        if text is None:
            self._fail("The original's text could not be decoded safely. Reopen it to retry.")
            return
        self._structured = True
        self._structured_source = saved.source
        self.original_text.setPlainText(text[:MAX_ORIGINAL_TEXT_CHARACTERS])
        records = getattr(saved, "parsed_records", ())
        self.records_model.replace(records[:MAX_STRUCTURED_RECORDS])
        self.structured_tabs.setTabVisible(1, bool(records))
        self.original_notice.setText(
            "Parsed records could not be verified. The intact original is shown."
            if getattr(saved, "parsed_records_unavailable", False)
            else "Original text preview. Parsed details are not loaded in this view."
            if not records
            else ""
        )
        self.original_notice.setVisible(bool(self.original_notice.text()))
        self.body.setCurrentWidget(self.structured_tabs)
        self.pending, self.ready, self.error = False, True, None
        self.find_controls.show()
        self.find_controls.setEnabled(True)
        self.find_previous.setEnabled(True)
        self.find_next.setEnabled(True)
        limits = []
        if len(text) > MAX_ORIGINAL_TEXT_CHARACTERS:
            limits.append(f"Text viewer limit: first {MAX_ORIGINAL_TEXT_CHARACTERS:,} characters displayed.")
        if len(records) > MAX_STRUCTURED_RECORDS:
            limits.append(f"Parsed viewer limit: first {MAX_STRUCTURED_RECORDS:,} records displayed.")
        self.status.setText(
            (
                "Parsed records unavailable; retained parsed evidence could not be verified. "
                "The intact original is shown. "
                if getattr(saved, "parsed_records_unavailable", False)
                else f"Original {saved.suffix[1:].upper()} · {len(records)} retained parsed record(s). "
                "Cash, securities, balances and unsupported records keep their source meanings. "
            )
            + " ".join(limits)
        )
        self.scope.setText(
            "Read-only text; markup and references are never executed or followed. Full document may contain other accounts."
        )
        if self._navigation_target is not None:
            self.navigate_target(self._navigation_target)
        self.load_finished.emit(True)

    def _find_original_text(self, *, backward=False, reset=False):
        if not self.ready or not self._structured:
            return
        self._search_timer.stop()
        query = self.find_text.text()
        if not query:
            self.find_count.clear()
            return
        self.structured_tabs.setCurrentIndex(0)
        flags = QTextDocument.FindBackward if backward else QTextDocument.FindFlags()
        if reset:
            cursor = self.original_text.textCursor()
            cursor.movePosition(QTextCursor.End if backward else QTextCursor.Start)
            self.original_text.setTextCursor(cursor)
        found = self.original_text.find(query, flags)
        if not found:
            cursor = self.original_text.textCursor()
            cursor.movePosition(QTextCursor.End if backward else QTextCursor.Start)
            self.original_text.setTextCursor(cursor)
            found = self.original_text.find(query, flags)
        self.find_count.setText("Match selected" if found else "No match in displayed text")
        self.find_previous.setEnabled(True)
        self.find_next.setEnabled(True)

    def _selected_record(self, index, _previous=QModelIndex()):
        self.record_fields.clear()
        if not index.isValid():
            self.record_details.clear()
            return
        source_index = self.records_proxy.mapToSource(index)
        record = self.records_model.records[source_index.row()]
        lines = [
            f"Record: {record.record_type} · {record.fact_kind.replace('_', ' ')}",
            f"Fact identifier: {record.fact_id}",
            f"Use: {record.noncandidate_reason or 'Retained evidence'}",
        ]
        for field in record.fields:
            value = (
                field.text
                if field.value_kind == "text"
                else field.decimal
                if field.value_kind == "decimal"
                else field.iso
            )
            lines.extend(("", f"{field.source_name} ({field.role}): {value}", f"Raw: {field.raw}"))
            for location in field.locations:
                if getattr(location, "kind", None) == "structured_span":
                    label = f"{field.source_name} · bytes {location.start}–{location.end} · record {location.ordinal}"
                else:
                    label = f"{field.source_name} · CSV record {getattr(location, 'row', '?')}" + (
                        f", column {location.column}" if getattr(location, "column", None) else ""
                    )
                self.record_fields.addItem(label, location)
                lines.append("Location: " + label)
        self.record_details.setPlainText("\n".join(lines))
        self.show_field_button.setEnabled(self.record_fields.count() > 0)

    def _copy_structured_cells(self):
        indexes = self.records_table.selectedIndexes()
        if not indexes:
            return
        rows = sorted({index.row() for index in indexes})
        columns = sorted({index.column() for index in indexes})
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerows([self.records_proxy.index(row, column).data() for column in columns] for row in rows)
        QApplication.clipboard().setText(output.getvalue())

    def _show_structured_field(self):
        location = self.record_fields.currentData()
        if location is not None:
            self._locate_structured(location)

    def _locate_structured(self, location):
        if getattr(location, "kind", None) != "structured_span":
            self.status.setText(
                "This field uses CSV record/column locations. Its exact record and raw field remain available in Parsed records."
            )
            return False
        from parsetrail.core.source_originals import original_byte_selection

        try:
            start, end = original_byte_selection(
                self._structured_source, self._saved.suffix, location.start, location.end
            )
        except (ValueError, UnicodeError):
            self.status.setText("The recorded byte span could not be selected in the decoded original text.")
            return False
        if end > self.original_text.document().characterCount() - 1:
            self.status.setText(
                "The recorded field is beyond the displayed text limit. Its raw value and byte span remain available in Parsed records."
            )
            return False
        cursor = self.original_text.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        self.original_text.setTextCursor(cursor)
        self.original_text.centerCursor()
        self.structured_tabs.setCurrentIndex(0)
        self.status.setText(
            f"Recorded original bytes {location.start}–{location.end} selected. Field paths and full raw values remain in Parsed records."
        )
        return True

    def navigate_target(self, target) -> None:
        """Apply only a recorded locator; a new target supersedes pending search."""
        self._navigation_target = target
        self._navigation_generation += 1
        self._cancel_auto_description()
        self._search_result_timer.stop()
        self._search_intent = self._search_delivery = None
        self._search_index = -1
        self.find_count.clear()
        self.find_previous.setEnabled(False)
        self.find_next.setEnabled(False)
        self._search_timer.stop()
        self.find_text.clear()
        self._search_timer.stop()
        if self.search_model is not None:
            self.search_model.setSearchString("")
        context = target.context or "Original document"
        self.heading.setText(context[:240] + ("…" if len(context) > 240 else ""))
        self.heading.setToolTip(context)
        if isinstance(self.window(), DocumentViewer):
            self.window().setWindowTitle("Original · " + context[:100])
        if not self.ready:
            return
        location = target.location
        qualification = list(target.qualifications)
        located = False
        if getattr(target, "whole_document", False):
            qualification.append("No specific row or field was requested.")
            if self._csv_truncated:
                qualification.append("Viewer limit reached: only part of this CSV is displayed.")
        elif self.pdf_document is not None:
            page = getattr(location, "page", None)
            if type(page) is int and 1 <= page <= self.pdf_document.pageCount():
                self._applying_target = True
                try:
                    self.page.setValue(page)
                    self._go_to_page(page)
                finally:
                    self._applying_target = False
                qualification.insert(0, f"Recorded source page {page}.")
                located = True
            else:
                qualification.insert(0, "Recorded page is missing or outside this PDF. Showing the full document.")
        elif self._structured:
            located = self._locate_structured(location)
            qualification.insert(
                0,
                "Recorded field selected." if located else "Recorded source field remains available in Parsed records.",
            )
        else:
            if not self.csv_model.source_record_numbers:
                self.csv_model.source_record_numbers = True
                self.csv_model.headerDataChanged.emit(Qt.Vertical, 0, max(0, self.csv_model.rowCount() - 1))
                self.csv_table.setAccessibleName(
                    "Original CSV source records; header is record 1, first data record is 2"
                )
            record, column = getattr(location, "row", None), getattr(location, "column", None)
            if type(record) is int and record == 1:
                qualification.insert(0, "Recorded location is the CSV header (record 1); no data row selected.")
            elif type(record) is int and 2 <= record <= self.csv_model.rowCount() + 1:
                row = record - 2
                if column is None or (type(column) is int and 1 <= column <= len(self.csv_model.rows[row])):
                    index = self.csv_model.index(row, (column or 1) - 1)
                    self.csv_table.setCurrentIndex(index)
                    if column is None:
                        self.csv_table.selectRow(row)
                    self.csv_table.scrollTo(index, QTableView.PositionAtCenter)
                    qualification.insert(
                        0, f"Recorded CSV record {record}" + (f", column {column}." if column else ".")
                    )
                    located = True
                else:
                    qualification.insert(0, "Recorded CSV cell is outside the displayed cells; location not selected.")
            else:
                qualification.insert(
                    0, "Recorded CSV record is missing or outside the displayed table; location not selected."
                )
            if not located:
                self.csv_table.clearSelection()
                self.csv_table.setCurrentIndex(QModelIndex())
            if self._csv_truncated:
                qualification.append("Viewer limit reached: only part of this CSV is displayed.")
        self.scope.setText(
            " ".join(qualification) + " Full document; may contain other accounts. Read-only; opened in memory."
        )
        self._navigation_scope = self.scope.text()
        if self.pdf_document is not None and located:
            description = target.printed_description
            if not description or not description.strip():
                self._description_status("No source description is available for automatic highlighting.")
            elif len(description) > MAX_AUTO_HIGHLIGHT_DESCRIPTION:
                self._description_status(
                    "Source description exceeds the automatic highlight limit; use Find if needed."
                )
            elif self.pdf_document.pageCount() > MAX_AUTO_HIGHLIGHT_PAGES:
                self._description_status(
                    f"Automatic highlighting is limited to PDFs of {MAX_AUTO_HIGHLIGHT_PAGES} pages or fewer; use Find if needed."
                )
            else:
                self._auto_description = (self._navigation_generation, page - 1, " ".join(description.split()))
                self._description_status("Checking the source description on the recorded page…")
                self._auto_timer.start(0)

    def _description_status(self, text):
        self.scope.setText(self._navigation_scope + " " + text)

    def _cancel_auto_description(self, reason=None):
        self._auto_timer.stop()
        active = self._auto_description is not None
        self._auto_description = None
        if active and self._auto_search_model is not None:
            self._auto_search_model.setSearchString("")
            if self.pdf_view is not None:
                self.pdf_view.setCurrentSearchResultIndex(-1)
                self.pdf_view.setSearchModel(self.search_model)
        if active and reason:
            self._description_status(reason)

    def _manual_pdf_navigation(self, *_args):
        if not self._applying_target:
            self._navigation_generation += 1
            self._cancel_auto_description("Automatic description highlight cleared after manual navigation.")

    def eventFilter(self, watched, event):
        if watched is self.find_text and (
            event.type() == QEvent.FocusIn
            or (event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter))
        ):
            self._cancel_auto_description("Automatic description highlight cleared for manual search.")
        if self.pdf_view is not None and watched in (self.pdf_view, self.pdf_view.viewport()):
            if event.type() in (QEvent.Wheel, QEvent.MouseButtonPress):
                self._manual_pdf_navigation()
            elif event.type() == QEvent.KeyPress and event.key() in (
                Qt.Key_PageUp,
                Qt.Key_PageDown,
                Qt.Key_Home,
                Qt.Key_End,
                Qt.Key_Up,
                Qt.Key_Down,
                Qt.Key_Left,
                Qt.Key_Right,
                Qt.Key_Space,
            ):
                self._manual_pdf_navigation()
        return super().eventFilter(watched, event)

    def _highlight_description(self):
        captured = self._auto_description
        if not self._auto_is_current(captured):
            return
        _generation, page, description = captured
        text = self.pdf_document.getAllText(page).text()
        if not self._auto_is_current(captured):
            return
        if not text.strip():
            reason = "No searchable text is available on the recorded page; description not highlighted."
        elif len(text) > MAX_AUTO_HIGHLIGHT_TEXT:
            reason = "Recorded page text exceeds the automatic highlight limit; use Find if needed."
        else:
            normalized = " ".join(text.split())
            pattern = re.escape(description)
            if description[0].isalnum() or description[0] == "_":
                pattern = r"(?<!\w)" + pattern
            if description[-1].isalnum() or description[-1] == "_":
                pattern += r"(?!\w)"
            matches = re.finditer(pattern, normalized, re.IGNORECASE)
            first = next(matches, None)
            if next(matches, None) is not None:
                reason = "Description occurs more than once on the recorded page; no unique highlight."
            elif first is None:
                reason = "Full source description was not found on the recorded page; no highlight."
            else:
                self._auto_search_model.setSearchString(description)
                results = self._auto_search_model.resultsOnPage(page)
                if not self._auto_is_current(captured):
                    return
                if len(results) == 1 and results[0].page() == page and results[0].rectangles():
                    self.pdf_view.setCurrentSearchResultIndex(-1)
                    self.pdf_view.setSearchModel(self._auto_search_model)
                    self._applying_target = True
                    try:
                        self.pdf_view.pageNavigator().jump(results[0])
                    finally:
                        self._applying_target = False
                    self._description_status(
                        "Unique full-description match highlighted on the recorded page; this does not verify reviewed values."
                    )
                    return
                reason = "Full description has no unique usable PDF search geometry; recorded page retained."
        self._cancel_auto_description()
        self._description_status(reason)

    def _auto_is_current(self, captured):
        return (
            not self._closed
            and self.ready
            and captured is not None
            and self._auto_description == captured
            and captured[0] == self._navigation_generation
            and self.pdf_document is not None
        )

    def _selected_csv_cell(self, current, _prior) -> None:
        self.csv_cell.setPlainText(self.csv_model.data(current) or "")

    def _copy_csv_cells(self) -> None:
        indexes = sorted(self.csv_table.selectedIndexes(), key=lambda item: (item.row(), item.column()))
        if not indexes:
            return
        first, last = indexes[0].row(), indexes[-1].row()
        columns = sorted({index.column() for index in indexes})
        selected = {(index.row(), index.column()) for index in indexes}
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        for row in range(first, last + 1):
            writer.writerow(
                self.csv_model.data(self.csv_model.index(row, column)) if (row, column) in selected else ""
                for column in columns
            )
        QApplication.clipboard().setText(output.getvalue())

    def _fail(self, message: str) -> None:
        self.pending, self.ready, self.error = False, False, message
        self.status.setText(message)
        self.message.setText(message)
        self.body.setCurrentWidget(self.message)
        self._set_pdf_controls(False)
        self.load_finished.emit(False)

    def _release_memory(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.pending, self.ready = False, False
        self._load_timer.stop()
        self._search_timer.stop()
        self._search_result_timer.stop()
        self._search_intent = self._search_delivery = None
        self._auto_timer.stop()
        self._auto_description = None
        if self._csv_reader is not None:
            reader = self._csv_reader
            self._csv_reader = None
            reader.requestInterruption()
            if not reader.isRunning():
                reader.source, reader.headers, reader.rows = b"", (), ()
        # These consumers are disposable with this view. Qt 6.11's PDF model
        # setters reconnect even for a null document, including QPdfView's
        # internal link model. Retire the renderer/view first, then both search
        # models, while their document and backing device are still valid.
        # Receiver-specific deferred deletion completes on this GUI thread
        # without dispatching unrelated pending UI work during close.
        for name in ("pdf_view", "search_model", "_auto_search_model"):
            consumer = getattr(self, name)
            setattr(self, name, None)
            if consumer is not None and isValid(consumer):
                consumer.deleteLater()
                QCoreApplication.sendPostedEvents(consumer, QEvent.DeferredDelete)
        if self.pdf_document is not None:
            self.pdf_document.close()
            self.pdf_document.setPassword("")
        if self.pdf_buffer is not None:
            self.pdf_buffer.close()
            self.pdf_buffer.setData(QByteArray())
        self._saved = None
        self.page_text.clear()
        self.csv_cell.clear()
        self.password.clear()
        self.csv_model.replace()
        self._structured_source = b""
        self.original_text.clear()
        self.records_model.replace()
        self.record_details.clear()
        self.record_fields.clear()
        for connection in self._host_connections:
            QObject.disconnect(connection)
        self._host_connections.clear()
        _VIEWERS.discard(self)

    def _delete_when_closed(self) -> None:
        if not self._delete_pending and isValid(self):
            self._delete_pending = True
            self.deleteLater()

    def done(self, result: int) -> None:
        self._release_memory()
        self.finished.emit(result)
        self.hide()
        self._delete_when_closed()

    def reject(self) -> None:
        self.done(QDialog.Rejected)

    def close(self) -> bool:
        accepted = super().close()
        if accepted:
            self._release_memory()
            self._delete_when_closed()
        return accepted

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        if event.isAccepted():
            self._release_memory()
            self.finished.emit(QDialog.Rejected)
            self._delete_when_closed()


class DocumentViewer(QDialog):
    """Disposable dialog host for the same content used inside import."""

    load_finished = Signal(bool)

    def __init__(self, saved, parent=None, *, initial_page=None, context="", independent=False, navigation_target=None):
        super().__init__(parent)
        install_initial_focus(self)
        self.setWindowTitle("Original document")
        self.setWindowModality(Qt.NonModal if independent else Qt.WindowModal)
        self.resize(1024, 768)
        self._dialog_host_connections = []
        layout = QVBoxLayout(self)
        self.view = DocumentView(
            saved, self, initial_page=initial_page, context=context, navigation_target=navigation_target
        )
        self.view.layout().setContentsMargins(0, 0, 0, 0)
        self.view.load_finished.connect(self.load_finished)
        layout.addWidget(self.view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        _VIEWERS.add(self)
        if parent is not None:
            viewer_ref = weakref.ref(self)

            def host_finished(*_args):
                viewer = viewer_ref()
                if viewer is not None and isValid(viewer):
                    viewer.close()

            self._dialog_host_connections.append(parent.destroyed.connect(host_finished))
            if isinstance(parent, QDialog):
                self._dialog_host_connections.append(parent.finished.connect(host_finished))

    def __getattr__(self, name):
        # Keep existing callers of viewer.page/pdf_document working while all
        # rendering and lifetime state lives in the shared content widget.
        if name.startswith("__"):
            raise AttributeError(name)
        view = self.__dict__.get("view")
        if view is not None:
            return getattr(view, name)
        raise AttributeError(name)

    def done(self, result):
        self._release_dialog()
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            self._release_dialog()
            self.deleteLater()

    def _release_dialog(self):
        self.view._release_memory()
        for connection in self._dialog_host_connections:
            QObject.disconnect(connection)
        self._dialog_host_connections.clear()
        _VIEWERS.discard(self)


def show_saved_document(
    saved: SavedImport | OriginalDocumentBytes, parent=None, *, initial_page: int | None = None, context: str = ""
) -> DocumentViewer:
    """Show a retained window-modal viewer without entering another blocking event loop."""
    viewer = DocumentViewer(saved, parent, initial_page=initial_page, context=context)
    viewer.show()
    return viewer
