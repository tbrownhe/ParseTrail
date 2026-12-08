"""Captured row actions and profile-session-owned original document windows."""

from __future__ import annotations

import weakref
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPersistentModelIndex, QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QMenu,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from parsetrail.core.original_navigation import MAX_REQUESTS, OriginalNavigationError, OriginalTarget
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.gui.original_document import OriginalDocumentOpen
from parsetrail.gui.profile_jobs import ProfileJobs

MAX_ORIGINAL_WINDOWS = 4
_MANAGERS = set()


def _workspace_owner(owner):
    current = owner
    while current is not None:
        if getattr(current, "_original_navigation_session_owner", False):
            return current
        current = current.parent() if hasattr(current, "parent") else None
    return None


def _context(target):
    location = getattr(target, "location", None)
    if getattr(location, "page", None):
        place = f"page {location.page}"
        if getattr(location, "line", None):
            place += f", recorded line {location.line}"
            if getattr(location, "end_line", None) and location.end_line != location.line:
                place += f"–{location.end_line}"
    elif getattr(location, "row", None):
        place = f"CSV record {location.row}"
        if getattr(location, "column", None):
            place += f", column {location.column}"
    elif getattr(location, "kind", None) == "structured_span":
        place = f"record {location.ordinal}, original bytes {location.start}–{location.end}"
    else:
        place = "full document; location unavailable"
    amount = getattr(target, "printed_amount_minor", None)
    amount_text = ""
    if amount is not None:
        magnitude = abs(amount)
        amount_text = f"source amount {'-' if amount < 0 else ''}{magnitude // 100:,}.{magnitude % 100:02d}"
    printed = " · ".join(
        filter(None, (getattr(target, "printed_date", None), getattr(target, "printed_description", None), amount_text))
    )
    return "\n".join(
        filter(
            None,
            (
                getattr(target, "context", ""),
                "Source facts: " + printed if printed else "",
                place,
                " ".join(getattr(target, "qualifications", ())),
                f"Source {(getattr(target, 'source_sha256', '') or '')[:12]}",
            ),
        )
    )


class OriginalNavigationManager(QObject):
    """GUI owner independent of origin dialogs, bounded to four source windows."""

    def __init__(self, profile, preferences_paths=None, parent=None):
        super().__init__(parent or QApplication.instance())
        self.profile = Path(profile).resolve() if profile is not None else None
        self.preferences_paths = preferences_paths.resolved() if preferences_paths is not None else None
        self._closed = False
        self.operations = {}
        self.choices = set()
        self._presented_windows = weakref.WeakSet()
        self._foreground_window = lambda: None
        self._origin = lambda: None
        self._navigation_generation = 0
        self._profile_scope = None
        self.jobs = None
        if self.profile is not None:
            self.jobs = ProfileJobs(self, self.profile, preferences_paths=self.preferences_paths)
            self.jobs.completed.connect(self._resolved)
            self.jobs.failed.connect(self._failed)
        _MANAGERS.add(self)
        if parent is not None:
            parent.destroyed.connect(self.close)
        QApplication.instance().aboutToQuit.connect(self.close)
        QApplication.instance().installEventFilter(self)
        self._modal_timer = QTimer(self)
        self._modal_timer.setSingleShot(True)
        self._modal_timer.timeout.connect(self._refresh_transients)

    def eventFilter(self, watched, event):
        # Modal origins can be nested outside the workspace QObject tree, so
        # observe only top-level modal show/hide events application-wide.
        if (
            not self._closed
            and event.type() in (QEvent.Show, QEvent.Hide)
            and isinstance(watched, QWidget)
            and watched.isWindow()
            and watched.isModal()
        ):
            self._modal_timer.start(0)
        return False

    def _schedule_refresh_transients(self, *_args):
        if not self._closed:
            self._modal_timer.start(0)

    def _refresh_transients(self):
        if self._closed:
            return
        # Native transient ancestry permits input while an ApplicationModal
        # origin is executing, without giving that origin QObject ownership.
        modal = QApplication.activeModalWidget()
        if modal is not None:
            modal_workspace = _workspace_owner(modal)
            if modal_workspace is not None and modal_workspace is not self.parent():
                modal = None
        handle = modal.windowHandle() if modal is not None and isValid(modal) else None
        for operation in tuple(self.operations.values()):
            viewer = operation.viewer if isValid(operation) else None
            if viewer is not None and isValid(viewer):
                self._refresh_window(viewer, handle)
        for choice in tuple(self.choices):
            if isValid(choice):
                self._refresh_window(choice, handle)
        self._foreground_window = lambda: None

    def _refresh_window(self, window, handle):
        foreground = window not in self._presented_windows or window is self._foreground_window()
        self._presented_windows.add(window)
        self._set_transient(window, handle, foreground=foreground)
        if foreground and window.isVisible():
            window.raise_()
            window.activateWindow()

    @staticmethod
    def _set_transient(window, handle, *, foreground=False):
        window.winId()
        native = window.windowHandle()
        if native.transientParent() is handle:
            return
        visible = window.isVisible()
        # Qt's Windows plugin applies the native owner when showing a window.
        # Changing only QWindow.transientParent after show updates Qt's input
        # checks but leaves Windows stacking/activation with the previous owner.
        # Hide/show keeps the widget, document and session lifetime intact.
        if visible:
            window.hide()
        native.setTransientParent(handle)
        if visible:
            without_activation = window.testAttribute(Qt.WA_ShowWithoutActivating)
            if not foreground:
                window.setAttribute(Qt.WA_ShowWithoutActivating)
            window.show()
            window.setAttribute(Qt.WA_ShowWithoutActivating, without_activation)

    def navigate(self, owner, requests, *, selected_path=None, expected_sha256=None, saved=None):
        if self._closed:
            return
        self._navigation_generation += 1
        if self.jobs is not None:
            self.jobs.cancel_reads()
        for choice in tuple(self.choices):
            if isValid(choice):
                choice.close()
        self._origin = weakref.ref(owner) if owner is not None else lambda: None
        requests = tuple(requests) if isinstance(requests, (tuple, list)) else (requests,)
        requests = tuple(item for item in requests if item is not None)
        if not requests:
            self._notice("This line has no retained source original. Manual and summary lines may have no original.")
        elif all(isinstance(item, OriginalTarget) for item in requests):
            self._choose(requests, lambda target: self._open(target, selected_path, expected_sha256, saved))
        elif len(requests) > MAX_REQUESTS:
            origin = self._origin
            self._choose(requests, lambda request: self.navigate(origin(), (request,)), member=True)
        elif self.jobs is None:
            self._notice("The profile is unavailable. Reopen the profile and try again.")
        else:
            self.jobs.submit(
                self._navigation_generation, StoreCommand("transaction_original_targets", args=(requests,))
            )

    def _resolved(self, key, result):
        if self._closed or key != self._navigation_generation:
            return
        token = getattr(self.jobs, "token", None)
        # Bind retained source references to the admitted profile UUID.
        if token is None or result.profile_id != token.profile_id:
            self._retire_documents()
            self._notice("The source location no longer matches the open profile. Reopen this view and try again.")
            return
        scope = self._scope(token)
        if self._profile_scope is not None and scope != self._profile_scope:
            self._retire_documents()
        self._profile_scope = scope
        if result.targets:
            self._choose(result.targets, self._open, unavailable=result.unavailable)
        else:
            self._notice("\n".join(result.unavailable) or "This line has no retained source original.")

    def _failed(self, key, error):
        if key == self._navigation_generation:
            if isinstance(error, OriginalNavigationError) and str(error) in {
                "original_navigation_request_limit",
                "original_navigation_result_limit",
                "original_navigation_location_limit",
            }:
                self._notice(
                    "This selection exceeds the number of transactions or source locations that can be shown at once. "
                    "Select one transaction or a smaller set and try again. No partial source locations were opened."
                )
            else:
                self._notice("The source location could not be read. Reopen this view and try again.")

    @staticmethod
    def _scope(token):
        return token.profile_id, token.file_instance, token.session_id

    def _original_read_scope(self, token):
        if self._closed:
            return
        scope = self._scope(token)
        if self._profile_scope is not None and scope != self._profile_scope:
            self._retire_documents()
            self._notice("The profile changed while opening the original. Reopen the transaction view and try again.")
        self._profile_scope = scope

    def _retire_documents(self):
        for choice in tuple(self.choices):
            if isValid(choice):
                choice.close()
        self.choices.clear()
        operations = tuple(self.operations.values())
        self.operations.clear()
        for operation in operations:
            if isValid(operation):
                operation.cancel()

    def _choose(self, items, callback, *, member=False, unavailable=()):
        if not member:
            grouped = {}
            for target in items:
                if target.row_id is not None:
                    grouped.setdefault((target.source_sha256, target.row_id), []).append(target)
            primary_rows = {}
            for identity, targets in grouped.items():
                anchors = {
                    anchor.model_dump_json(): anchor
                    for target in targets
                    if (anchor := getattr(target, "primary_location", None)) is not None
                }
                qualifications = tuple(dict.fromkeys(q for target in targets for q in target.qualifications))
                if len(anchors) == 1:
                    anchor = next(iter(anchors.values()))
                    primary_rows[identity] = replace(targets[0], location=anchor, qualifications=qualifications)
                elif targets[0].suffix == ".pdf":
                    primary_rows[identity] = replace(
                        targets[0],
                        location=None,
                        qualifications=(
                            *qualifications,
                            "No reliable primary transaction page is recorded; showing the full original.",
                        ),
                    )
            selected = []
            seen_rows = set()
            for target in items:
                identity = (target.source_sha256, target.row_id)
                if identity in primary_rows:
                    if identity not in seen_rows:
                        selected.append(primary_rows[identity])
                        seen_rows.add(identity)
                else:
                    selected.append(target)
            items = tuple(selected)
            pages = {}
            distinct = []
            csv_records = {
                (target.source_sha256, target.row_id, target.context, target.location.row)
                for target in items
                if target.row_id is not None and getattr(target.location, "kind", None) == "csv_row"
            }
            for target in items:
                record_key = (
                    target.source_sha256,
                    target.row_id,
                    target.context,
                    getattr(target.location, "row", None),
                )
                if getattr(target.location, "kind", None) == "csv_cell" and record_key in csv_records:
                    continue
                page = getattr(target.location, "page", None)
                key = (target.source_sha256, target.row_id, target.context, page)
                if target.suffix == ".pdf" and target.row_id is not None and page is not None and key in pages:
                    index = pages[key]
                    previous = distinct[index]
                    qualifications = tuple(dict.fromkeys((*previous.qualifications, *target.qualifications)))
                    distinct[index] = replace(previous, qualifications=qualifications)
                else:
                    pages[key] = len(distinct)
                    distinct.append(target)
            items = tuple(distinct)
        if len(items) == 1 and not unavailable:
            callback(items[0])
            return
        dialog = QDialog()
        dialog.setWindowTitle("Choose transaction member" if member else "Choose original location")
        dialog.setWindowModality(Qt.NonModal)
        dialog.resize(760, 420)
        layout = QVBoxLayout(dialog)
        label = QLabel(
            "Choose the transaction member to inspect."
            if member
            else "Choose the recorded source and location to inspect."
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        if unavailable:
            notice = QLabel("Some supporting originals are unavailable: " + "; ".join(unavailable))
            notice.setWordWrap(True)
            layout.addWidget(notice)
        listing = QListWidget(dialog)
        listing.setWordWrap(True)
        listing.setTextElideMode(Qt.ElideNone)
        listing.setResizeMode(QListWidget.Adjust)
        listing.setSpacing(5)
        listing.setAccessibleName("Transaction members" if member else "Recorded original locations")
        for number, item in enumerate(items, 1):
            listing.addItem((getattr(item, "context", "") or f"Member {number}") if member else _context(item))
            listing.item(number - 1).setToolTip(
                _context(item) + "\nSource SHA-256: " + (getattr(item, "source_sha256", "") or "")
            )
        layout.addWidget(listing)
        buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Open).setEnabled(False)
        listing.currentRowChanged.connect(lambda row: buttons.button(QDialogButtonBox.Open).setEnabled(row >= 0))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        listing.itemDoubleClicked.connect(lambda _item: dialog.accept())
        layout.addWidget(buttons)
        self.choices.add(dialog)
        generation = self._navigation_generation
        consumed = False

        def finished(result):
            nonlocal consumed
            if consumed:
                return
            consumed = True
            active = dialog in self.choices
            row = listing.currentRow()
            self.choices.discard(dialog)
            if (
                not self._closed
                and active
                and generation == self._navigation_generation
                and result == QDialog.Accepted
                and row >= 0
            ):
                callback(items[row])
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.show()
        self._foreground_window = weakref.ref(dialog)
        self._schedule_refresh_transients()

    def _open(self, target, selected_path=None, expected_sha256=None, saved=None):
        if self._closed:
            return
        if target.suffix not in (".pdf", ".csv", ".ofx", ".qfx"):
            self._notice(
                f"This {target.suffix} original has no in-app document viewer. No original was opened.\n\n"
                + _context(target)
            )
            return
        key = target.source_sha256
        saved_sha = getattr(getattr(saved, "evidence", None), "source_sha256", None) if saved is not None else None
        if (expected_sha256 is not None and expected_sha256 != key) or (saved is not None and saved_sha != key):
            self._notice(
                "This location belongs to a different source original. Reopen the transaction view and try again."
            )
            return
        operation = self.operations.get(key)
        if (
            operation is not None
            and isValid(operation)
            and (
                (not operation.pending and operation.viewer is None)
                or (operation.viewer is not None and operation.viewer._closed)
            )
        ):
            self.operations.pop(key, None)
            operation = None
        if operation is not None and isValid(operation):
            operation.navigate_target(target)
            if operation.viewer is not None:
                operation.viewer.show()
                self._foreground_window = weakref.ref(operation.viewer)
                self._schedule_refresh_transients()
            return
        if len(self.operations) >= MAX_ORIGINAL_WINDOWS:
            self._notice(
                f"Up to {MAX_ORIGINAL_WINDOWS} original documents can stay open. Close an original window and try again."
            )
            return
        operation = OriginalDocumentOpen(
            profile=self.profile,
            source_sha256=expected_sha256 or key,
            selected_path=selected_path,
            preferences_paths=self.preferences_paths,
            saved=saved,
            independent=True,
            navigation_target=target,
        )
        self.operations[key] = operation
        operation_ref = weakref.ref(operation)
        operation.status_changed.connect(self._schedule_refresh_transients)
        operation.profile_read_scope.connect(self._original_read_scope)
        operation.finished.connect(lambda success: self._open_finished(operation_ref, success))
        operation.destroyed.connect(lambda *_args: self._operation_destroyed(key, operation_ref))

    def _operation_destroyed(self, key, operation_ref):
        if self.operations.get(key) is operation_ref():
            self.operations.pop(key, None)

    def _open_finished(self, operation_ref, success):
        operation = operation_ref()
        if operation is None:
            return
        if not success and operation.error is not None and operation.viewer is None:
            self._notice(operation.status)

    def _notice(self, text):
        if self._closed:
            return
        notice = QMessageBox(QMessageBox.Information, "Original document", text, QMessageBox.Ok)
        notice.setWindowModality(Qt.NonModal)
        notice.setTextFormat(Qt.PlainText)
        notice.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        notice.setAttribute(Qt.WA_DeleteOnClose)
        notice.show()
        # Retain Python wrappers without assigning the origin ownership.
        self.choices.add(notice)
        notice.finished.connect(lambda _result: self.choices.discard(notice))
        self._foreground_window = weakref.ref(notice)
        self._schedule_refresh_transients()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._modal_timer.stop()
        QApplication.instance().removeEventFilter(self)
        if self.jobs is not None:
            self.jobs.close()
        self._retire_documents()
        _MANAGERS.discard(self)
        self.deleteLater()


def navigation_manager(owner, *, profile=None, preferences_paths=None):
    workspace_owner = _workspace_owner(owner)
    if workspace_owner is not None:
        workspace = workspace_owner.workspace
        profile = profile or workspace.profile_path
        preferences_paths = preferences_paths or workspace.preferences_paths
    current = owner
    while current is not None and (profile is None or preferences_paths is None):
        workspace = getattr(current, "workspace", None)
        jobs = getattr(current, "jobs", None) or getattr(current, "profile_jobs", None)
        profile = (
            profile
            or getattr(workspace, "profile_path", None)
            or getattr(jobs, "profile", None)
            or getattr(current, "profile", None)
        )
        preferences_paths = (
            preferences_paths
            or getattr(workspace, "preferences_paths", None)
            or getattr(jobs, "preferences_paths", None)
        )
        current = current.parent() if hasattr(current, "parent") else None
    holder = workspace_owner or QApplication.instance()
    managers = getattr(holder, "_original_navigation_managers", None)
    if managers is None:
        managers = holder._original_navigation_managers = {}
    key = Path(profile).resolve() if profile is not None else None
    manager = managers.get(key)
    if manager is None or manager._closed:
        manager = managers[key] = OriginalNavigationManager(profile, preferences_paths, holder)
    return manager


def close_original_navigation(owner):
    for manager in tuple(getattr(owner, "_original_navigation_managers", {}).values()):
        manager.close()
    owner._original_navigation_managers = {}


def navigate_to_original(owner, requests, *, profile=None, preferences_paths=None):
    navigation_manager(owner, profile=profile, preferences_paths=preferences_paths).navigate(owner, requests)


def navigate_selected_original(owner, path, expected_sha256, targets):
    navigation_manager(owner).navigate(owner, targets, selected_path=Path(path), expected_sha256=expected_sha256)


class _OriginalContextMenu(QObject):
    def __init__(
        self,
        table,
        owner,
        request_for_index,
        *,
        profile=None,
        preferences_paths=None,
        context_for_index=None,
        descriptions_for_index=None,
        extra_actions=None,
        selected_path=None,
        expected_sha256=None,
        saved=None,
    ):
        super().__init__(table)
        self.table = table
        self.owner = weakref.ref(owner)
        self.request_for_index = request_for_index
        self.profile, self.preferences_paths = profile, preferences_paths
        self.context_for_index, self.extra_actions = context_for_index, extra_actions
        self.descriptions_for_index = descriptions_for_index
        self.selected_path, self.expected_sha256 = selected_path, expected_sha256
        self.saved = saved
        self._pressed_index = None
        self._pressed_capture = None
        table.viewport().installEventFilter(self)
        table.installEventFilter(self)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(self.show_menu)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.RightButton:
            index = self.table.indexAt(event.position().toPoint())
            self._pressed_index = QPersistentModelIndex(index)
            self._pressed_capture = self._capture(index) if index.isValid() else None
            return True  # Qt must not replace a staged/batch selection first.
        if event.type() == QEvent.KeyPress and (
            event.key() == Qt.Key_Menu or (event.key() == Qt.Key_F10 and event.modifiers() & Qt.ShiftModifier)
        ):
            self._show_keyboard_menu()
            return True
        if event.type() == QEvent.ContextMenu and event.reason() == QContextMenuEvent.Keyboard:
            # Windows can deliver this after the shortcut's KeyPress. Keep its
            # reason before CustomContextMenu drops it, and never use its
            # supplied pointer position to choose a keyboard target.
            self._show_keyboard_menu()
            return True
        return False

    def _show_keyboard_menu(self):
        self._pressed_index = None
        self._pressed_capture = None
        menu = getattr(self, "_menu", None)
        if (
            menu is not None
            and isValid(menu)
            and menu.isVisible()
            and getattr(self, "_menu_keyboard", False)
            and getattr(self, "_keyboard_index", None) == self.table.currentIndex()
        ):
            return
        if menu is not None and isValid(menu):
            menu.close()
        self.show_menu(QPoint(-1, -1))

    def show_menu(self, point):
        index = self._pressed_index
        captured = self._pressed_capture
        self._pressed_index = None
        self._pressed_capture = None
        if index is None:
            index = self.table.indexAt(point) if point.x() >= 0 else self.table.currentIndex()
        if not index.isValid():
            return
        index = QModelIndex(index)
        requests, context, selected_path, expected_sha256, saved, descriptions = captured or self._capture(index)
        menu = QMenu(self.table)
        label = menu.addAction(context[:180].replace("&", "&&"))
        label.setEnabled(False)
        action = menu.addAction("See in original document")
        if not requests:
            action.setEnabled(False)
            reason = menu.addAction("This summary or manual line has no transaction source location.")
            reason.setEnabled(False)
        owner = self.owner()

        def activate():
            if owner is None or not isValid(owner):
                return
            manager = navigation_manager(owner, profile=self.profile, preferences_paths=self.preferences_paths)
            manager.navigate(owner, requests, selected_path=selected_path, expected_sha256=expected_sha256, saved=saved)

        action.triggered.connect(activate)
        if self.descriptions_for_index is not None:
            copy = menu.addAction("Copy description variants" if len(descriptions) > 1 else "Copy description")
            copy.setEnabled(bool(descriptions))
            if not descriptions:
                copy.setToolTip("This transaction has no original description to copy.")
            text = "\n".join(descriptions)
            copy.triggered.connect(lambda _checked=False, text=text: QApplication.clipboard().setText(text))
        if self.extra_actions is not None:
            menu.addSeparator()
            self.extra_actions(menu, index)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        self._menu = menu
        self._menu_keyboard = point.x() < 0
        self._keyboard_index = QPersistentModelIndex(index) if self._menu_keyboard else None
        position = point if point.x() >= 0 else self.table.visualRect(index).center()
        menu.popup(self.table.viewport().mapToGlobal(position))

    def _capture(self, index):
        requests = self.request_for_index(index)
        if isinstance(requests, list):
            requests = tuple(requests)
        if self.context_for_index is not None:
            context = self.context_for_index(index)
        elif isinstance(requests, tuple):
            contexts = tuple(dict.fromkeys(getattr(request, "context", "") for request in requests))
            if len(contexts) == 1 and contexts[0]:
                context = contexts[0]
            else:
                context = f"Choose among {len(requests)} transaction members or supporting locations"
        else:
            context = getattr(requests, "context", "") or "Transaction line"
        selected_path = self.selected_path() if callable(self.selected_path) else self.selected_path
        expected_sha256 = self.expected_sha256() if callable(self.expected_sha256) else self.expected_sha256
        saved = self.saved() if callable(self.saved) else self.saved
        descriptions = self.descriptions_for_index(index) if self.descriptions_for_index is not None else ()
        if isinstance(descriptions, str):
            descriptions = (descriptions,)
        descriptions = tuple(dict.fromkeys(value for value in descriptions if isinstance(value, str) and value.strip()))
        return requests, context, selected_path, expected_sha256, saved, descriptions


def install_original_navigation(table, owner, request_for_index, **kwargs):
    """Capture the clicked/focused row before asynchronous source resolution."""
    return _OriginalContextMenu(table, owner, request_for_index, **kwargs)
