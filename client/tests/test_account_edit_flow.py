"""Account editing prepares once, presents once, and refreshes visible data once."""

import gc
from threading import Event

import pytest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.gui.document_browser import DocumentInventoryWorker
from parsetrail.gui.financial_account import FinancialAccountDialog
from parsetrail.gui.profile_jobs import finish_profile_jobs
from parsetrail.gui.profile_request import _RequestProgress, run_profile_request
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget
from shiboken6 import delete, isValid

from .qt_journey_helpers import JourneyArtifacts
from .test_account_documents_browser import close_window, select_account
from .test_document_browser import wait_for_inventory
from .test_profile_command_jobs import fresh_jobs
from .test_reports_responsiveness import wait_for_reports
from .test_statement_browser import loaded, populated


@pytest.mark.parametrize("size,preload_reports", [((900, 672), False), ((1280, 800), False), ((1280, 900), True)])
def test_fast_edit_has_one_panel_one_refresh_and_no_hidden_report_reads(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size, preload_reports
):
    assert gc.isenabled()
    workspace, _ = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    if preload_reports:
        window.navigation.setCurrentRow(window.REPORTS)
        wait_for_reports(window._reports_view)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    select_account(window, "occu-checking")
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    loaded(qtbot, window.account_documents_browser)
    service = window.profile_jobs.service
    submitted, progress, editors, inventories, invalidations = [], [], [], [], []
    submit = service.submit
    inventory_start = DocumentInventoryWorker._start

    def tracked_submit(operation, command, **kwargs):
        submitted.append((operation, command))
        return submit(operation, command, **kwargs)

    def tracked_inventory(reader):
        inventories.append(True)
        return inventory_start(reader)

    def progress_shown(dialog, event):
        progress.append(dialog.windowTitle())
        QDialog.showEvent(dialog, event)

    for view in (item for item in (window._reports_view,) if item is not None):
        invalidate = view.invalidate

        def tracked_invalidate(*, read=True, original=invalidate):
            invalidations.append(read)
            return original(read=read)

        monkeypatch.setattr(view, "invalidate", tracked_invalidate)
    monkeypatch.setattr(service, "submit", tracked_submit)
    monkeypatch.setattr(DocumentInventoryWorker, "_start", tracked_inventory)
    monkeypatch.setattr(_RequestProgress, "showEvent", progress_shown)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    timer = QTimer(window)
    timer.setInterval(5)

    def edit_visible():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, FinancialAccountDialog):
            return
        timer.stop()
        editors.append(dialog)
        assert not dialog.product.isEnabled() and dialog.institution.isReadOnly()
        assert dialog.name.isEnabled()
        artifacts.capture("01-prepared-account-editor", dialog)
        dialog.name.setText("Personal everyday checking")
        qapp.processEvents()
        assert dialog.save_button.text() == "Save changes"
        assert "Not saved" in dialog.save_error.text() and "Create" not in dialog.save_error.text()
        assert dialog.save_error.height() >= dialog.save_error.heightForWidth(dialog.save_error.width())
        artifacts.capture("01b-account-edit-unsaved-changes", dialog)
        dialog.accept()

    timer.timeout.connect(edit_visible)
    timer.start()
    window.edit_financial_account_action.trigger()
    wait_for_inventory(window)
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    loaded(qtbot, window.account_documents_browser)
    QTest.qWait(100)
    assert len(editors) == 1 and progress == []
    assert inventories == [True] and invalidations == ([False] if preload_reports else [])
    assert window.accounts_list.currentItem().data(256) == "occu-checking"
    if preload_reports:
        assert not window._reports_view._loaded
        assert not window._reports_view.reports_pending
    reads = [command for operation, command in submitted if operation == "compound.read"]
    assert [tuple(item.method for item in command.args) for command in reads] == [
        ("active_financial_accounts", "institutions", "financial_account_scope_locked", "account_identity_lock"),
        ("document_summaries", "active_financial_accounts"),
    ]
    assert "saved" in window.status.text().lower()
    assert (window.width(), window.height()) == size
    artifacts.capture("02-account-edit-saved-once", window)
    close_window(window, qtbot)
    finish_profile_jobs()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        account = next(item for item in store.active_financial_accounts() if item.id == "occu-checking")
        assert account.name == "Personal everyday checking"
        assert len(store.source_ids()) == 2 and store._active_journal_entries() == ()
    assert gc.isenabled()


def test_slow_account_read_has_one_cancelable_surface_and_never_opens_editor(qtbot, tmp_path, monkeypatch):
    workspace, _ = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    select_account(window, "occu-checking")
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    loaded(qtbot, window.account_documents_browser)
    entered, release = Event(), Event()
    original = ProfileStore.financial_account_scope_locked
    shown, warnings = [], []

    def blocked(store, account):
        entered.set()
        assert release.wait(5)
        return original(store, account)

    def cancel_visible():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, _RequestProgress):
            return
        timer.stop()
        shown.append(dialog.windowTitle())
        assert entered.is_set() and dialog.buttons.isVisible()
        dialog.reject()
        release.set()

    monkeypatch.setattr(ProfileStore, "financial_account_scope_locked", blocked)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    timer = QTimer(window)
    timer.setInterval(5)
    timer.timeout.connect(cancel_visible)
    timer.start()
    try:
        window.edit_financial_account_action.trigger()
        assert shown == ["Loading account details"] and warnings == []
        assert "canceled" in window.status.text() and "not changed" in window.status.text()
        assert not window.findChildren(FinancialAccountDialog)
    finally:
        release.set()
        timer.stop()
        close_window(window, qtbot)


def test_delayed_request_survives_owner_destruction_without_a_late_modal(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.profile_commands import StoreCommand

    parent = QWidget()
    path, jobs = fresh_jobs(tmp_path, parent)
    qtbot.waitUntil(jobs.service.ready.done)
    entered, release = Event(), Event()
    original = ProfileStore.category_accounts

    def blocked(store):
        entered.set()
        assert release.wait(5)
        return original(store)

    def destroy_owner():
        if not entered.is_set():
            QTimer.singleShot(1, destroy_owner)
            return
        release.set()
        delete(parent)

    monkeypatch.setattr(ProfileStore, "category_accounts", blocked)
    QTimer.singleShot(0, destroy_owner)
    with pytest.raises(ProfileFormatError, match="profile_request_owner_closed"):
        run_profile_request(parent, path, StoreCommand("category_accounts"), progress_delay=1000)
    finish_profile_jobs()
    assert not isValid(parent) and gc.isenabled()


def test_delayed_confirmed_write_refuses_close_and_returns_known_saved(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.profile_commands import StoreCommand

    parent = QWidget()
    qtbot.addWidget(parent)
    path, jobs = fresh_jobs(tmp_path, parent)
    parent.jobs = jobs
    qtbot.waitUntil(jobs.service.ready.done)
    entered, release = Event(), Event()
    original = ProfileStore.add_category_account
    attempted = []

    def blocked(store, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    def close_visible():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, _RequestProgress):
            return
        timer.stop()
        assert entered.is_set() and dialog.jobs.writing
        dialog.close()
        attempted.append(dialog.isVisible())
        assert "Waiting for its saved result" in dialog.status.text()
        release.set()

    monkeypatch.setattr(ProfileStore, "add_category_account", blocked)
    timer = QTimer(parent)
    timer.setInterval(5)
    timer.timeout.connect(close_visible)
    timer.start()
    try:
        outcome = run_profile_request(
            parent,
            path,
            StoreCommand("add_category_account", ("expense:delayed", "Delayed confirmed category", "expense")),
            write=True,
            return_outcome=True,
            progress_delay=50,
        )
        assert attempted == [True] and outcome.committed and outcome.current
        assert gc.isenabled()
    finally:
        release.set()
        timer.stop()
        finish_profile_jobs()
    with ProfileStore.open(path, read_only=True) as store:
        assert any(account.id == "expense:delayed" for account in store.category_accounts())


def test_edit_never_shows_an_unintended_native_top_level_window(qtbot, qapp, tmp_path):
    if qapp.platformName() != "windows":
        pytest.skip("Win32 native-window message regression")
    import ctypes
    from ctypes import wintypes

    from PySide6.QtCore import QAbstractNativeEventFilter

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    shown = []

    class NativeShows(QAbstractNativeEventFilter):
        def nativeEventFilter(self, _kind, message):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x18 and msg.wParam and user.GetAncestor(msg.hWnd, 2) == msg.hWnd:
                title = ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(msg.hWnd, title, len(title))
                shown.append(title.value)
            return False, 0

    workspace, _ = populated(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    select_account(window, "occu-checking")
    window.account_workspace.tabs.setCurrentIndex(window.account_workspace.DOCUMENTS)
    loaded(qtbot, window.account_documents_browser)
    # The GUI stack owns this native filter until explicit removal. Observe all
    # top-level HWNDs, including parentless controls with no QDialog Show event.
    native = NativeShows()
    qapp.installNativeEventFilter(native)
    timer = QTimer(window)
    timer.setInterval(5)

    def close_editor():
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, FinancialAccountDialog):
            timer.stop()
            dialog.reject()

    timer.timeout.connect(close_editor)
    timer.start()
    try:
        window.edit_financial_account_action.trigger()
        QTest.qWait(10)
        assert shown == ["Edit financial account"]
    finally:
        timer.stop()
        qapp.removeNativeEventFilter(native)
        close_window(window, qtbot)
