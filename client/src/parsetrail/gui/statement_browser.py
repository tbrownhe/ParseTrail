"""Page-owned document discovery and asynchronous retained-original preview."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from parsetrail.gui.document_browser import document_period, document_status, document_title
from parsetrail.gui.documents_table import DocumentFilters, DocumentsTable, document_type
from parsetrail.gui.original_document import OriginalDocumentOpen, open_original_document
from parsetrail.gui.profile_jobs import ProfileJobs


class StatementBrowser(QWidget):
    """One selected source, one preview owner, no parser or financial authority.

    The workspace owns inventory and navigation. A browser owns only its table's
    local selection/filter and its current original operation. Hidden pages have
    no active original; an old operation can never update a later selection.
    """

    review_requested = Signal(str)
    import_requested = Signal()

    def __init__(self, workspace, parent=None, *, table=None, compact=False, presentation_path=None):
        super().__init__(parent)
        self.workspace = workspace
        # Keep the admitted owner alive between selection changes/retries.
        self._original_jobs = self._profile_owner()
        self.compact = compact
        self.presentation_path = Path(presentation_path) if presentation_path is not None else None
        self._active = False
        self._source = None
        self._operation = None
        self._separate = None
        self._generation = 0
        self._account_id = None
        self._account_name = ""
        self._documents = ()
        self._account_contexts = {}
        self._source_pages = {}
        self._preview_visible = True
        self._split_guard = False
        self._stacked_override = None
        self._ratios = {Qt.Horizontal: 4200 if compact else 4500, Qt.Vertical: 4300}
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self.sync_selection)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_presentation)
        self._read_presentation()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        layout.addWidget(self.splitter, 1)
        self.inventory = QWidget(self.splitter)
        inventory_layout = QVBoxLayout(self.inventory)
        inventory_layout.setContentsMargins(0, 0, 0, 0)
        self.scope = QLabel()
        self.scope.setWordWrap(True)
        self.scope.setTextFormat(Qt.PlainText)
        self.scope.setVisible(compact)
        inventory_layout.addWidget(self.scope)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find this account's statements")
        self.search.setAccessibleName("Find statements for selected account")
        self.search.setClearButtonEnabled(True)
        self.search.setVisible(compact)
        self.search.textChanged.connect(self._filter_account)
        inventory_layout.addWidget(self.search)
        self.table = table if table is not None else DocumentsTable(self, compact=compact)
        self.table.setMinimumSize(180, 110)
        self.table.set_inventory_adaptive(not compact)
        inventory_layout.addWidget(self.table, 1)
        self.sort_context = QLabel()
        self.sort_context.setWordWrap(True)
        inventory_layout.addWidget(self.sort_context)
        self.table.horizontalHeader().sortIndicatorChanged.connect(self._update_sort_context)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.PlainText)
        inventory_layout.addWidget(self.empty)

        self.preview = QWidget(self.splitter)
        self.preview.setMinimumSize(180, 170)
        preview_layout = QVBoxLayout(self.preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.context = QLabel("Choose a statement to view its original.")
        self.context.setWordWrap(True)
        self.context.setTextFormat(Qt.PlainText)
        self.context.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        preview_layout.addWidget(self.context)
        self.qualification = QLabel("Full original · may include other accounts. Read-only.")
        self.qualification.setWordWrap(True)
        preview_layout.addWidget(self.qualification)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()
        preview_layout.addWidget(self.status)
        self.target = QWidget(self.preview)
        self.target.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        target_layout = QVBoxLayout(self.target)
        target_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(self.target, 1)
        self.retry = QPushButton("Retry preview")
        self.retry.hide()
        self.retry.clicked.connect(self._retry)
        self.splitter.addWidget(self.inventory)
        self.splitter.addWidget(self.preview)
        self.splitter.splitterMoved.connect(self._split_moved)

        footer = QHBoxLayout()
        self.review = QPushButton("Review selected statement")
        self.review.clicked.connect(self._review)
        footer.addWidget(self.review)
        self.import_button = QPushButton("Import statement…")
        self.import_button.clicked.connect(self.import_requested)
        self.import_button.setVisible(compact)
        footer.addWidget(self.import_button)
        footer.addWidget(self.retry)
        self.separate = QPushButton("Open separately…")
        self.separate.clicked.connect(self._open_separately)
        footer.addWidget(self.separate)
        footer.addStretch()
        self.toggle_preview = QPushButton("Hide original" if self._preview_visible else "Show original")
        self.toggle_preview.clicked.connect(self._toggle_preview)
        footer.addWidget(self.toggle_preview)
        layout.addLayout(footer)
        self.preview.setVisible(self._preview_visible)

        self.table.source_changed.connect(self._queue_sync)
        self.table.review_requested.connect(self._review)
        proxy = self.table.documents_proxy
        proxy.modelReset.connect(self._queue_sync)
        proxy.layoutChanged.connect(self._queue_sync)
        proxy.rowsRemoved.connect(self._queue_sync)
        self._responsive_layout()
        self.sync_selection()

    @property
    def selected_source(self):
        return self.table.selected_source()

    def document_titles(self):
        """Current admitted inventory labels; no document/store reads."""
        return {row.source_sha256: document_title(row) + " · " + document_period(row) for row in self._documents}

    def reveal_source(self, source):
        """Explicit chart navigation reveals exactly this account's document."""
        summary = next((row for row in self._documents if row.source_sha256 == source), None)
        if summary is None or (self.compact and self._account_id not in summary.associated_account_ids):
            return False
        self.search.clear()
        if not self.table.select_source(source):
            return False
        if not self._preview_visible:
            self._toggle_preview()
        self.sync_selection()
        return self.selected_source == source

    def _profile_owner(self):
        # An embedded browser borrows the window's already retained controller;
        # it must not keep an additional actor lease alive after window.close().
        current = self.parent()
        while current is not None:
            if getattr(current, "_closing", False):
                raise ValueError("profile_service_owner_closed")
            candidate = getattr(current, "profile_jobs", None)
            if (
                isinstance(candidate, ProfileJobs)
                and candidate.profile == self.workspace.profile_path.resolve()
                and candidate.preferences_paths == self.workspace.preferences_paths.resolved()
            ):
                if candidate._closed:
                    raise ValueError("profile_service_owner_closed")
                self._owns_original_jobs = False
                return candidate
            current = current.parent()
        self._owns_original_jobs = True
        return ProfileJobs(self, self.workspace.profile_path, preferences_paths=self.workspace.preferences_paths)

    @property
    def pending(self):
        return self._operation is not None and isValid(self._operation) and self._operation.pending

    def set_workspace(self, workspace, *, presentation_path=None):
        self.request_cancel()
        if self._owns_original_jobs:
            self._original_jobs.close()
        self.workspace = workspace
        if presentation_path is not None:
            self.presentation_path = Path(presentation_path)
            self._preview_visible = True
            self._ratios = {Qt.Horizontal: 4200 if self.compact else 4500, Qt.Vertical: 4300}
            self._read_presentation()
            self.preview.setVisible(self._preview_visible)
            self.toggle_preview.setText("Hide original" if self._preview_visible else "Show original")
            self._responsive_layout()
        self._original_jobs = self._profile_owner()
        self._source = None
        self._documents = ()
        self._account_id = None
        self._account_name = ""
        self._account_contexts.clear()
        self._source_pages.clear()
        self.search.clear()
        self.table.replace(())
        self.sync_selection()

    def set_documents(self, summaries, selected=None):
        self._documents = tuple(summaries)
        source = selected if selected is not None else self.table.selected_source()
        self.table.replace(
            self._documents if not self.compact or self._account_id is not None else (),
            source,
            select_first=self.compact,
        )
        self.sync_selection()

    def set_account(self, account_id, name=""):
        previous = self.table.selected_source()
        changed = account_id != self._account_id
        if changed and self._account_id is not None:
            self._account_contexts[self._account_id] = (previous, self.search.text())
        self._account_id, self._account_name = account_id, name
        if changed:
            previous, query = self._account_contexts.get(account_id, (previous, ""))
            self.search.blockSignals(True)
            self.search.setText(query)
            self.search.blockSignals(False)
            self.table.replace(self._documents if account_id is not None else (), previous)
        self._filter_account()

    def set_active(self, active):
        active = bool(active)
        if self._active == active:
            return
        self._active = active
        if not active:
            self._cancel_preview()
        self.sync_selection()

    def set_stacked(self, stacked):
        """Let the owning page coordinate its account/table/preview layout."""
        if stacked is not None and type(stacked) is not bool:
            raise ValueError("statement_browser_orientation")
        self._stacked_override = stacked
        self._responsive_layout()

    def _filter_account(self, *_args):
        if not self.compact:
            return
        previous = self.table.selected_source()
        self.table.documents_proxy.set_filters(DocumentFilters(query=self.search.text(), account=self._account_id))
        if self._account_id is None:
            self.table.select_source(None)
        elif previous not in self.table.visible_sources():
            visible = self.table.visible_sources()
            self.table.select_source(visible[0] if visible else None)
        self.sync_selection()

    def _queue_sync(self, *_args):
        self._sync_timer.start(0)

    def sync_selection(self):
        source = self.table.selected_source()
        if self.compact and self._account_id is None:
            source = None
        summary = next((row for row in self.table.documents_model.rows if row.source_sha256 == source), None)
        if summary is None or source not in self.table.visible_sources():
            source, summary = None, None
        changed = source != self._source
        if changed:
            self._cancel_preview()
            self._source = source
        count = self.table.model().rowCount() if self._account_id is not None or not self.compact else 0
        if self.compact:
            self.scope.setText(
                f"{count} statement(s) for {self._account_name}"
                if self._account_id is not None
                else "Choose an account."
            )
        self.empty.setText(
            "Choose an account to browse its statements."
            if self.compact and self._account_id is None
            else "No statements match this filter. Clear Find to see this account's statements."
            if self.compact and self.search.text().strip()
            else "No statements are assigned to this account yet."
            if self.compact
            else "No statements are visible. Clear filters or import a statement."
        )
        self.empty.setVisible(not count)
        self.context.setText(
            f"{document_title(summary)} · {document_type(summary)}\n"
            f"{document_period(summary)} · {document_status(summary)}"
            if summary is not None
            else "Choose a statement to view its original."
        )
        self._update_sort_context()
        available = source is not None
        self.review.setEnabled(available)
        self.separate.setEnabled(available and self._active)
        self.retry.setEnabled(available and self._active and self._preview_visible and not self.pending)
        if not available:
            self.status.clear()
        elif self._active and self._preview_visible and self._operation is None:
            self._open_preview(source)
        elif not self._active:
            self.status.setText("Original preview resumes when this page is active.")

    def _open_preview(self, source):
        if self._original_jobs._closed:
            try:
                self._original_jobs = self._profile_owner()
            except ValueError as exc:
                self.status.setText(
                    "Waiting for the profile to finish closing. Retry preview."
                    if str(exc) == "profile_service_closing"
                    else "Original preview is unavailable. Reload the profile and retry."
                )
                self.status.show()
                self.retry.show()
                self.retry.setEnabled(str(exc) != "profile_service_owner_closed")
                return
        self.status.setText("Loading selected original…")
        self.status.show()
        self.retry.hide()
        self._generation += 1
        self._operation = OriginalDocumentOpen(
            profile=self.workspace.profile_path,
            source_sha256=source,
            parent=self,
            embedded_target=self.target,
            initial_page=self._source_pages.get(source),
        )
        self._operation.setProperty("browserGeneration", self._generation)
        self._operation.setProperty("browserSource", source)
        self._operation.status_changed.connect(self._preview_status)
        self._operation.finished.connect(self._preview_finished)
        self.retry.setEnabled(False)

    def _current_sender(self):
        operation = self.sender()
        return (
            operation is not None
            and operation is self._operation
            and operation.property("browserGeneration") == self._generation
        )

    def _preview_status(self, message):
        if self._current_sender():
            self.status.setText(message)
            self.status.setVisible(bool(message))

    def _preview_finished(self, success):
        if self._current_sender():
            self._fit_viewer_controls()
            self.status.setVisible(not success)
            self.retry.setVisible(not success)
            self.retry.setEnabled(self._active and self._preview_visible and self._source is not None)

    def _fit_viewer_controls(self):
        if self._operation is not None and isValid(self._operation) and self._operation.viewer is not None:
            self._operation.viewer.set_compact_controls(self.preview.width() < 690)

    def _cancel_preview(self):
        self._generation += 1
        operation, self._operation = self._operation, None
        if operation is not None and isValid(operation):
            viewer = operation.viewer
            pdf_view = getattr(viewer, "pdf_view", None) if viewer is not None and isValid(viewer) else None
            if pdf_view is not None and isValid(pdf_view) and getattr(viewer, "ready", False):
                self._source_pages[operation.property("browserSource")] = pdf_view.pageNavigator().currentPage() + 1
            try:
                operation.status_changed.disconnect(self._preview_status)
                operation.finished.disconnect(self._preview_finished)
            except (RuntimeError, TypeError):
                pass
            operation.cancel()
        separate, self._separate = self._separate, None
        if separate is not None and isValid(separate):
            separate.cancel()

    def _retry(self):
        if self._source and self._active:
            self._cancel_preview()
            self.sync_selection()

    def _open_separately(self):
        if not self._source or not self._active:
            return
        if self._separate is not None and isValid(self._separate):
            self._separate.cancel()
        self._separate = open_original_document(self.workspace.profile_path, self._source, self)

    def _review(self):
        source = self.table.selected_source()
        if source is not None:
            self.review_requested.emit(source)

    def _toggle_preview(self):
        self._preview_visible = not self._preview_visible
        self.preview.setVisible(self._preview_visible)
        self.toggle_preview.setText("Hide original" if self._preview_visible else "Show original")
        if not self._preview_visible:
            self._cancel_preview()
        else:
            self._apply_ratios()
        self._save_timer.start(250)
        self.sync_selection()

    def _responsive_layout(self):
        stacked = self._stacked_override if self._stacked_override is not None else self.width() < 700
        orientation = Qt.Vertical if stacked else Qt.Horizontal
        if self.splitter.orientation() != orientation:
            self._split_guard = True
            self.splitter.setOrientation(orientation)
            self._split_guard = False
            self._apply_ratios()

    def _update_sort_context(self, *_args):
        header = self.table.horizontalHeader()
        column = header.sortIndicatorSection()
        hidden = self.table.isColumnHidden(column)
        label = self.table.documents_model.HEADERS[column]
        direction = "ascending" if header.sortIndicatorOrder() == Qt.AscendingOrder else "descending"
        self.sort_context.setText(f"Sorted by {label.lower()}, {direction}. Widen the table to show this column.")
        self.sort_context.setVisible(hidden and not self.compact)

    def _apply_ratios(self):
        orientation = self.splitter.orientation()
        extent = self.splitter.height() if orientation == Qt.Vertical else self.splitter.width()
        ratio = self._ratios[orientation]
        self._split_guard = True
        self.splitter.setSizes([extent * ratio // 10000, extent * (10000 - ratio) // 10000])
        self._split_guard = False

    def _split_moved(self, *_args):
        if self._split_guard or not self._preview_visible:
            return
        sizes = self.splitter.sizes()
        if sum(sizes):
            self._ratios[self.splitter.orientation()] = max(1000, min(9000, sizes[0] * 10000 // sum(sizes)))
        self._save_timer.start(250)
        self._fit_viewer_controls()
        self._update_sort_context()

    def _read_presentation(self):
        if self.presentation_path is None:
            return
        try:
            if self.presentation_path.is_symlink() or self.presentation_path.stat().st_size > 4096:
                return
            state = json.loads(self.presentation_path.read_bytes())
            if (
                type(state) is dict
                and set(state) == {"horizontal", "vertical", "original"}
                and type(state["original"]) is bool
                and all(type(state[key]) is int and 1000 <= state[key] <= 9000 for key in ("horizontal", "vertical"))
            ):
                self._ratios = {Qt.Horizontal: state["horizontal"], Qt.Vertical: state["vertical"]}
                self._preview_visible = state["original"]
        except (OSError, UnicodeError, ValueError):
            pass

    def _save_presentation(self):
        path = self.presentation_path
        if path is None or path.is_symlink():
            return
        name = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix="browser-presentation-", suffix=".tmp", dir=path.parent)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(
                    {
                        "horizontal": self._ratios[Qt.Horizontal],
                        "vertical": self._ratios[Qt.Vertical],
                        "original": self._preview_visible,
                    },
                    stream,
                )
            os.replace(name, path)
        except OSError:
            pass
        finally:
            if name is not None:
                Path(name).unlink(missing_ok=True)

    def request_cancel(self):
        self._sync_timer.stop()
        self._save_timer.stop()
        self._cancel_preview()
        self._save_presentation()
        return True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "splitter"):
            self._responsive_layout()
            self._fit_viewer_controls()
            self._update_sort_context()

    def showEvent(self, event):
        super().showEvent(event)
        self._responsive_layout()
        self._apply_ratios()
        self.sync_selection()

    def closeEvent(self, event):
        self.request_cancel()
        if self._owns_original_jobs:
            self._original_jobs.close()
        super().closeEvent(event)
