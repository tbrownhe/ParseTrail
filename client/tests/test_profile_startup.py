"""Startup selects only explicit fresh profiles and preserves failed choices."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.profile_startup import (
    ProfileStartupDialog,
    choose_new_workspace,
    choose_open_workspace,
    choose_restored_workspace,
)

from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory


@pytest.fixture(autouse=True)
def selected_new_destination(monkeypatch):
    """These tests exercise admission; the named destination form is tested separately."""
    from parsetrail.gui import profile_startup
    from PySide6.QtWidgets import QFileDialog

    def destination(parent, directory):
        selected, _ = QFileDialog.getSaveFileName(parent, "Create a profile", str(directory / "profile.db"))
        if not selected:
            return None
        path = Path(selected)
        return path if path.suffix else path.with_suffix(".db")

    monkeypatch.setattr(profile_startup, "_new_profile_destination", destination)


@pytest.fixture
def app(qapp):
    return qapp


@pytest.fixture
def warnings(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: messages.append(message))
    return messages


@pytest.mark.usefixtures("app")
def test_new_profile_cancel_and_existing_destination_leave_files_unchanged(tmp_path, warnings, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    catalog, prefs = tmp_path / "catalog", tmp_path / "prefs.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: ("", ""))
    assert (
        choose_new_workspace(None, tmp_path, catalog, trusted_keys={}, preferences_paths=isolated_preferences(prefs))
        is None
    )
    assert not catalog.exists() and not prefs.exists()
    existing = tmp_path / "existing.db"
    existing.write_bytes(b"Keep existing bytes")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(existing), ""))
    assert (
        choose_new_workspace(None, tmp_path, catalog, trusted_keys={}, preferences_paths=isolated_preferences(prefs))
        is None
    )
    assert existing.read_bytes() == b"Keep existing bytes"
    assert "never overwritten" in warnings[-1]


def test_startup_create_and_open_are_explicit_without_catalog_or_preferences_writes(tmp_path, app, monkeypatch):
    from PySide6.QtWidgets import QDialog, QFileDialog

    selected = tmp_path / "new-profile"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(selected), ""))
    catalog, prefs = tmp_path / "catalog", tmp_path / "prefs.json"
    dialog = ProfileStartupDialog(catalog, trusted_keys={}, preferences_paths=isolated_preferences(prefs))
    try:
        assert dialog.workspace is None
        dialog.create_button.click()
        assert dialog.result() == QDialog.Accepted
        profile = selected.with_suffix(".db")
        assert dialog.workspace.profile_path == profile.resolve()
    finally:
        dialog.close()
        app.processEvents()
    before = profile.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(profile), ""))
    opened = choose_open_workspace(
        None, tmp_path, catalog, trusted_keys={}, preferences_paths=isolated_preferences(prefs)
    )
    assert opened.profile_path == profile.resolve()
    assert profile.read_bytes() == before
    assert not catalog.exists() and not prefs.exists()


def test_legacy_choice_is_refused_read_only_and_dialog_can_retry(tmp_path, app, warnings, monkeypatch):
    from PySide6.QtWidgets import QDialog, QFileDialog

    legacy, fresh = tmp_path / "legacy.db", tmp_path / "fresh.db"
    with sqlite3.connect(legacy) as connection:
        connection.execute("CREATE TABLE Sentinel(value TEXT)")
        connection.execute("INSERT INTO Sentinel VALUES ('untouched')")
    before = legacy.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(legacy), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(fresh), ""))
    dialog = ProfileStartupDialog(
        tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    try:
        dialog.open_button.click()
        assert dialog.workspace is None and dialog.result() != QDialog.Accepted
        assert "1.x files are kept unchanged" in warnings[-1]
        assert legacy.read_bytes() == before
        dialog.create_button.click()
        assert dialog.workspace.profile_path == fresh.resolve()
        assert legacy.read_bytes() == before
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.usefixtures("app")
def test_restore_startup_preserves_backup_and_authored_data(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    source, backup, restored = (tmp_path / name for name in ("source.db", "backup.dbb", "restored.db"))
    with ProfileStore.create(source) as store:
        store.add_category_account("expense:food", "Food", "expense")
    ProfileStore.snapshot_to(source, backup)
    source_before, backup_before = source.read_bytes(), backup.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(backup), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(restored), ""))
    selected = choose_restored_workspace(
        None,
        tmp_path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "prefs.json"),
    )
    assert selected.profile_path == restored.resolve()
    with ProfileStore.open(restored, read_only=True) as store:
        assert store.category_accounts()[0].name == "Food"
    assert source.read_bytes() == source_before and backup.read_bytes() == backup_before


def test_restore_destination_cancel_or_conflict_never_switches(tmp_path, app, warnings, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    backup = tmp_path / "backup.dbb"
    with ProfileStore.create(backup):
        pass
    before = backup.read_bytes()
    existing = tmp_path / "existing.db"
    existing.write_bytes(b"Do not replace")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(backup), ""))
    for destination in ("", str(existing)):
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_args, _target=destination, **_kwargs: (_target, "")
        )
        dialog = ProfileStartupDialog(
            tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        )
        try:
            dialog.restore_button.click()
            assert dialog.workspace is None
        finally:
            dialog.close()
            app.processEvents()
    assert existing.read_bytes() == b"Do not replace" and backup.read_bytes() == before
    assert "never overwritten" in warnings[-1]


@pytest.mark.usefixtures("app")
def test_explicit_entry_cancel_does_not_create_profile_catalog_or_preferences(tmp_path, monkeypatch):
    from parsetrail.main import run_workspace
    from PySide6.QtWidgets import QDialog

    catalog, prefs = tmp_path / "catalog", tmp_path / "prefs.json"
    monkeypatch.setattr(ProfileStartupDialog, "exec", lambda _self: QDialog.Rejected)
    assert run_workspace(["--catalog-cache", str(catalog), "--app-settings", str(prefs)]) == 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("app")
def test_explicit_entry_chooser_creates_selected_profile_then_opens_window(tmp_path, monkeypatch):
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from parsetrail.main import run_workspace
    from PySide6.QtWidgets import QApplication, QFileDialog

    profile = tmp_path / "selected.db"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(profile), ""))

    def choose(dialog):
        dialog.create_button.click()
        return dialog.result()

    monkeypatch.setattr(ProfileStartupDialog, "exec", choose)
    monkeypatch.setattr(QApplication, "exec", lambda *_args: 37)
    shown = []
    monkeypatch.setattr(WorkspaceWindow, "show", lambda window: shown.append(window.workspace.profile_path))
    assert (
        run_workspace(["--catalog-cache", str(tmp_path / "catalog"), "--app-settings", str(tmp_path / "prefs.json")])
        == 37
    )
    assert shown == [profile.resolve()]


@pytest.mark.usefixtures("app")
@pytest.mark.parametrize("create", [False, True])
def test_existing_explicit_cli_profile_paths_do_not_show_startup(tmp_path, monkeypatch, create):
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from parsetrail.main import run_workspace
    from PySide6.QtWidgets import QApplication

    profile = tmp_path / "explicit.db"
    if not create:
        with ProfileStore.create(profile):
            pass

    def unexpected_startup(_self):
        raise AssertionError("Explicit profile automation must not open the startup chooser")

    monkeypatch.setattr(ProfileStartupDialog, "exec", unexpected_startup)
    monkeypatch.setattr(QApplication, "exec", lambda *_args: 19)
    shown = []
    monkeypatch.setattr(WorkspaceWindow, "show", lambda window: shown.append(window.workspace.profile_path))
    args = [
        "--profile",
        str(profile),
        "--catalog-cache",
        str(tmp_path / "catalog"),
        "--profile-settings",
        str(tmp_path / "prefs.json"),
    ]
    if create:
        args.append("--create-profile")
    assert run_workspace(args) == 19
    assert shown == [profile.resolve()]


@pytest.mark.parametrize("selection", ["create", "open", "restore"])
def test_ordinary_main_chooser_new_open_restore_preserves_sources_and_separate_paths(
    tmp_path, app, monkeypatch, selection
):
    import sys

    from parsetrail import main as runtime
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QApplication, QFileDialog

    original, backup, destination = (tmp_path / name for name in ("original.db", "backup.dbb", "new.db"))
    if selection != "create":
        with ProfileStore.create(original) as store:
            store.add_category_account("expense:retained", "Retained", "expense")
        ProfileStore.snapshot_to(original, backup)
        old_bytes, backup_bytes = original.read_bytes(), backup.read_bytes()
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(backup if selection == "restore" else original), ""),
    )
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(destination), ""))

    def choose(dialog):
        getattr(
            dialog, {"create": "create_button", "open": "open_button", "restore": "restore_button"}[selection]
        ).click()
        return dialog.result()

    monkeypatch.setattr(ProfileStartupDialog, "exec", choose)
    shown = []
    monkeypatch.setattr(WorkspaceWindow, "show", lambda window: shown.append(window.workspace.profile_path))
    monkeypatch.setattr(QApplication, "exec", lambda *_args: 31)
    catalog, prefs = tmp_path / "catalog", tmp_path / "preferences.json"
    monkeypatch.setattr(sys, "argv", ["parsetrail", "--catalog-cache", str(catalog), "--app-settings", str(prefs)])
    assert runtime.main() == 31
    expected = original if selection == "open" else destination
    assert shown == [expected.resolve()] and not catalog.exists() and not prefs.exists()
    if selection != "create":
        assert original.read_bytes() == old_bytes and backup.read_bytes() == backup_bytes
        with ProfileStore.open(expected, read_only=True) as store:
            assert next(item for item in store.category_accounts() if item.id == "expense:retained").name == "Retained"
    app.processEvents()


def test_splash_and_safe_icon_precede_default_modal_chooser(tmp_path, app, monkeypatch):
    import sys
    from types import SimpleNamespace

    from parsetrail import main as runtime
    from PySide6.QtWidgets import QDialog

    order = []
    monkeypatch.setitem(sys.modules, "pyi_splash", SimpleNamespace(close=lambda: order.append("splash_closed")))

    def cancel(_dialog):
        assert order == ["splash_closed"]
        assert not app.windowIcon().isNull()
        order.append("chooser_entered")
        return QDialog.Rejected

    monkeypatch.setattr(ProfileStartupDialog, "exec", cancel)
    monkeypatch.setattr(
        sys,
        "argv",
        ["parsetrail", "--catalog-cache", str(tmp_path / "catalog"), "--app-settings", str(tmp_path / "prefs")],
    )
    assert runtime.main() == 0 and order == ["splash_closed", "chooser_entered"]
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content", [b"not a sqlite profile", b"SQLite format 3\x00incomplete legacy header"])
def test_invalid_explicit_ordinary_profile_is_unchanged_before_gui(tmp_path, monkeypatch, content):
    import sys

    from parsetrail import main as runtime

    profile = tmp_path / "invalid.db"
    profile.write_bytes(content)
    monkeypatch.setattr(runtime, "create_application", lambda *_args: pytest.fail("Invalid profile created GUI"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "parsetrail",
            "--profile",
            str(profile),
            "--catalog-cache",
            str(tmp_path / "catalog"),
            "--profile-settings",
            str(tmp_path / "prefs"),
        ],
    )
    assert runtime.main() == 2 and profile.read_bytes() == content
    assert {path.name for path in tmp_path.iterdir()} == {"invalid.db"}


def test_new_profile_menu_preserves_old_profile_and_is_disabled_during_import(tmp_path, app, monkeypatch):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog

    current, new = tmp_path / "current.db", tmp_path / "new.db"
    workspace = Workspace.create(
        current, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    with ProfileStore.open(current) as store:
        store.add_category_account("expense:food", "Food", "expense")
    before = current.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(new), ""))
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        window.import_worker = object()
        window.refresh()
        wait_for_inventory(window)
        assert not window.new_profile_action.isEnabled()
        window.import_worker = None
        window.refresh()
        wait_for_inventory(window)
        window.new_profile_action.trigger()
        assert window.workspace.profile_path == new.resolve()
        assert str(new.resolve()) == window.profile_label.text()
        with ProfileStore.open(new, read_only=True) as store:
            assert tuple(item.id for item in store.category_accounts()) == ("builtin:loan-interest",)
        assert current.read_bytes() == before
    finally:
        window.import_worker = None
        window.close()
        app.processEvents()


@pytest.mark.usefixtures("app")
@pytest.mark.parametrize("mode", ["new", "open", "restore"])
def test_invalid_preferences_refuse_before_creating_or_switching_profiles(tmp_path, warnings, monkeypatch, mode):
    from PySide6.QtWidgets import QFileDialog

    profile, output, prefs = (tmp_path / name for name in ("profile.db", "new.db", "prefs.json"))
    with ProfileStore.create(profile):
        pass
    paths = isolated_preferences(prefs).for_profile(profile if mode == "open" else output)
    prefs = paths.profile
    prefs.write_bytes(b"invalid preferences; preserve these bytes")
    before = profile.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(profile), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(output), ""))
    chooser = {"new": choose_new_workspace, "open": choose_open_workspace, "restore": choose_restored_workspace}[mode]
    assert chooser(None, tmp_path, tmp_path / "catalog", trusted_keys={}, preferences_paths=paths) is None
    assert not output.exists()
    assert profile.read_bytes() == before
    assert prefs.read_bytes() == b"invalid preferences; preserve these bytes"
    assert "settings file could not be read" in warnings[-1]


@pytest.mark.usefixtures("app")
def test_invalid_catalog_new_choice_keeps_current_workspace_and_does_not_create_target(tmp_path, warnings, monkeypatch):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog

    current, target, catalog = tmp_path / "current.db", tmp_path / "new.db", tmp_path / "catalog"
    workspace = Workspace.create(
        current, catalog, trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    before = current.read_bytes()
    try:
        catalog.mkdir()
        (catalog / "current.json").write_bytes(b"invalid catalog pointer")
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(target), ""))
        window.new_profile_action.trigger()
        assert window.workspace is workspace
        assert window.profile_label.text() == str(current.resolve())
        assert not target.exists() and current.read_bytes() == before
        assert "catalog_pointer" in warnings[-1]
    finally:
        window.close()


def test_failed_view_refresh_keeps_selected_profile_and_matching_service_authority(
    tmp_path, app, warnings, monkeypatch
):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.workspace_window import WorkspaceWindow

    from .test_workspace_window import SOURCE, _workspace

    workspace = _workspace(tmp_path)
    original = tmp_path / "source.csv"
    original.write_bytes(SOURCE)
    workspace.import_file(original)
    target = Workspace.create(
        tmp_path / "new.db",
        workspace.catalog_cache.root,
        trusted_keys=workspace.catalog_cache.trusted_keys,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    before = workspace.profile_path.read_bytes()
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    original_refresh = window.refresh

    def fail_selected_refresh(*args, **kwargs):
        original_refresh(*args, **kwargs)
        if window.workspace is target:
            raise ValueError("Synthetic concurrent refresh failure")

    monkeypatch.setattr(window, "refresh", fail_selected_refresh)
    try:
        window._select_workspace(target)
        wait_for_inventory(window)
        assert window.workspace is target
        assert window.profile_jobs.profile == target.profile_path
        assert window.profile_label.text() == str(target.profile_path)
        assert window._selected_source() is None
        assert window.sources.model().rowCount() == 0
        assert workspace.profile_path.read_bytes() == before
        assert "Synthetic concurrent refresh failure" in warnings[-1]
        monkeypatch.setattr(window, "refresh", original_refresh)
        window.refresh()
        wait_for_inventory(window)
        assert window.workspace is target
        assert window.profile_jobs.profile == target.profile_path
    finally:
        window.close()
        app.processEvents()


def test_candidate_admission_is_responsive_and_handed_to_window_without_second_audit(tmp_path, qtbot, monkeypatch):
    import threading

    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.profile_jobs import _SERVICES
    from parsetrail.gui.workspace_admission import admit_workspace
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer

    profile = tmp_path / "candidate.db"
    with ProfileStore.create(profile):
        pass
    descriptor = Workspace(
        profile, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    audits, heartbeat = [], []
    original = ProfileStore.audit_profile
    gui_thread = threading.get_ident()

    def audit(store, *, cancelled=None):
        audits.append(threading.get_ident())
        return original(store, cancelled=cancelled)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("GUI admission must use the profile actor")

    monkeypatch.setattr(ProfileStore, "audit_profile", audit)
    monkeypatch.setattr(Workspace, "open", forbidden)
    QTimer.singleShot(0, lambda: heartbeat.append(True))
    startup = ProfileStartupDialog(
        descriptor.catalog_cache.root,
        trusted_keys={},
        preferences_paths=isolated_preferences(descriptor.preferences_paths),
    )
    startup.profile_jobs = admit_workspace(descriptor, startup)
    controller = startup.take_profile_jobs()
    service, token = controller.service, controller.token
    assert heartbeat and token is not None
    assert audits == [service._thread.ident] and audits[0] != gui_thread
    window = WorkspaceWindow(descriptor, profile_jobs=controller)
    qtbot.addWidget(window)
    try:
        startup.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        wait_for_inventory(window)
        assert window.profile_jobs is controller and controller.parent() is window
        assert not controller._closed
        assert window.profile_jobs.service is service
        assert audits == [service._thread.ident]
    finally:
        window.close()
    qtbot.waitUntil(lambda: profile.resolve() not in _SERVICES)


def test_cancel_candidate_check_then_reopen_uses_a_new_single_owner(tmp_path, qtbot, monkeypatch):
    import threading
    import time

    from parsetrail.core.profile_store import ProfileFormatError
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.profile_jobs import _SERVICES
    from parsetrail.gui.profile_request import _RequestProgress
    from parsetrail.gui.workspace_admission import admit_workspace
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    profile = tmp_path / "cancel-admission.db"
    with ProfileStore.create(profile):
        pass
    descriptor = Workspace(
        profile, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    started, cancelled = threading.Event(), threading.Event()
    original = ProfileStore.audit_profile
    attempts = []

    def audit(store, *, cancelled=None):
        attempts.append(True)
        if len(attempts) == 1:
            started.set()
            deadline = time.monotonic() + 5
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.001)
            assert cancelled(), "Candidate admission cancellation did not reach its owning thread"
        return original(store, cancelled=cancelled)

    monkeypatch.setattr(ProfileStore, "audit_profile", audit)
    timer = QTimer()
    timer.setInterval(1)

    def cancel_progress():
        if started.is_set():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, _RequestProgress) and widget.isVisible():
                    timer.stop()
                    widget.reject()
                    cancelled.set()

    timer.timeout.connect(cancel_progress)
    timer.start()
    try:
        with pytest.raises(ProfileFormatError, match="profile_request_cancelled"):
            admit_workspace(descriptor)
        assert cancelled.is_set()
        qtbot.waitUntil(lambda: profile.resolve() not in _SERVICES)
        controller = admit_workspace(descriptor)
        assert controller.token is not None and len(attempts) == 2
        controller.close()
        controller.deleteLater()
        qtbot.waitUntil(lambda: profile.resolve() not in _SERVICES)
    finally:
        timer.stop()


def test_confirmed_write_arriving_during_candidate_admission_prevents_switch(tmp_path, qtbot, monkeypatch):
    import parsetrail.gui.workspace_window as window_module
    from parsetrail.core.profile_commands import StoreCommand
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.profile_jobs import finish_profile_jobs

    workspace = Workspace.create(
        tmp_path / "current.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "prefs.json"),
    )
    target = Workspace.create(
        tmp_path / "target.db",
        tmp_path / "target-catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "target-prefs.json"),
    )
    window = window_module.WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    original = window_module.admit_workspace
    controller = window.profile_jobs

    def admit_then_queue(*args):
        candidate = original(*args)
        assert controller.submit(
            "confirmed", StoreCommand("add_category_account", ("expense:confirmed", "Confirmed", "expense")), write=True
        )
        return candidate

    monkeypatch.setattr(window_module, "admit_workspace", admit_then_queue)
    try:
        window._select_workspace(target)
        assert window.workspace is workspace and window.profile_jobs is controller
        assert not controller._closed
        qtbot.waitUntil(lambda: not controller.pending)
    finally:
        window.close()
        finish_profile_jobs()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert "expense:confirmed" in {category.id for category in store.category_accounts()}
    with ProfileStore.open(target.profile_path, read_only=True) as store:
        assert "expense:confirmed" not in {category.id for category in store.category_accounts()}


@pytest.mark.parametrize("native_event", [False, True])
def test_confirmed_write_arriving_during_discard_prevents_window_close(tmp_path, qtbot, monkeypatch, native_event):
    from parsetrail.core.profile_commands import StoreCommand
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.profile_jobs import finish_profile_jobs
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtGui import QCloseEvent

    workspace = Workspace.create(
        tmp_path / "current.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "prefs.json"),
    )
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    controller = window.profile_jobs

    def discard_then_confirm():
        assert controller.submit(
            "save", StoreCommand("add_category_account", ("expense:confirmed", "Confirmed", "expense")), write=True
        )
        return True

    monkeypatch.setattr(window, "_discard_review", discard_then_confirm)
    monkeypatch.setattr(window, "_reset_embedded_views", lambda: True)
    try:
        if native_event:
            event = QCloseEvent()
            window.closeEvent(event)
            assert not event.isAccepted()
        else:
            assert not window.close()
        assert not window._closing and not controller._closed
        # Completion is allowed to retry the close; do not reconfirm on retry.
        monkeypatch.setattr(window, "_discard_review", lambda: True)
        qtbot.waitUntil(lambda: not controller.pending)
    finally:
        window.close()
        finish_profile_jobs()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert "expense:confirmed" in {category.id for category in store.category_accounts()}
