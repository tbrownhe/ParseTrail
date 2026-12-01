"""The startup-audit choice is explicit, persistent and saved by the actor."""

import gc
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from parsetrail.core import preferences as preference_files
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.profile_jobs import _SERVICES
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QMessageBox, QToolTip

from .qt_journey_helpers import JourneyArtifacts, click_menu
from .scoped_preferences_helpers import isolated_preferences
from .test_account_documents_browser import close_window
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import occu_workspace


def workspace_at(tmp_path):
    workspace, _ = occu_workspace(tmp_path, count=0)
    return workspace


def open_window(qtbot, workspace, size=(1280, 800)):
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    return window


def close_actor(qtbot, window):
    path = window.workspace.profile_path.resolve()
    close_window(window, qtbot)
    qtbot.waitUntil(lambda: path not in _SERVICES)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_settings_default_on_is_discoverable_and_applies_on_next_open(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace = workspace_at(tmp_path)
    assert not workspace.preferences_paths.application.exists()
    window = open_window(qtbot, workspace, size)
    action = window.full_startup_audit_action
    assert action.isCheckable() and action.isChecked()
    assert action.text() == "Run full profile audit at startup"
    assert "Enabled by default." in action.toolTip()
    assert "next profile open" in action.toolTip()
    assert "every saved document" in action.toolTip() and "financial records" in action.toolTip()
    assert "SQLite integrity" in action.toolTip() and "explicit verification" in action.toolTip()
    assert (
        "trusts saved transaction data" in action.toolTip() and "defers comparison with originals" in action.toolTip()
    )
    menu = next(item.menu() for item in window.menuBar().actions() if item.text() == "Settings")
    assert menu.toolTipsVisible()
    menu.popup(window.mapToGlobal(QPoint(70, 25)))
    qapp.processEvents()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-settings-full-startup-audit-default-on", menu)
    center = menu.actionGeometry(action).center()
    menu.setActiveAction(action)
    qapp.sendEvent(menu, QHelpEvent(QEvent.ToolTip, center, menu.mapToGlobal(center)))
    qapp.processEvents()
    qtbot.waitUntil(QToolTip.isVisible)
    tooltip = next(
        widget for widget in qapp.topLevelWidgets() if widget.windowType() == Qt.ToolTip and widget.isVisible()
    )
    artifacts.capture("01b-startup-audit-setting-explanation", tooltip)
    QToolTip.hideText()
    menu.hide()
    click_menu(qtbot, window, "Settings", "Run full profile audit at startup")
    assert not workspace.preferences().full_startup_audit and not action.isChecked()
    assert "next profile open" in window.status.text() and "checks still run" in window.status.text()
    assert "trust saved transaction data" in window.status.text()
    assert (window.width(), window.height()) == size
    artifacts.capture("02-startup-audit-off-saved-for-next-open", window)
    close_actor(qtbot, window)
    assert gc.isenabled()


def test_audit_choice_roundtrip_reopen_changes_only_initial_admission(qtbot, tmp_path, monkeypatch):
    workspace = workspace_at(tmp_path)
    audits = []
    audit = ProfileStore.audit_profile

    def audited(store, **kwargs):
        audits.append(True)
        return audit(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", audited)
    window = open_window(qtbot, workspace)
    before = window.profile_jobs.service.ready.result()
    assert audits == [True] and window.full_startup_audit_action.isChecked()
    window.full_startup_audit_action.trigger()
    assert not workspace.preferences().full_startup_audit
    assert audits == [True]
    after = window.profile_jobs.token
    assert after.revision == before.revision and after.generation > before.generation
    close_actor(qtbot, window)
    reopened = open_window(qtbot, workspace)
    assert not reopened.full_startup_audit_action.isChecked() and audits == [True]
    reopened.full_startup_audit_action.trigger()
    assert workspace.preferences().full_startup_audit and audits == [True]
    close_actor(qtbot, reopened)
    restored = open_window(qtbot, workspace)
    assert restored.full_startup_audit_action.isChecked() and audits == [True, True]
    close_actor(qtbot, restored)
    assert gc.isenabled()


def test_failed_setting_save_restores_actual_checked_state(qtbot, tmp_path, monkeypatch):
    workspace = workspace_at(tmp_path)
    window = open_window(qtbot, workspace)
    messages = []
    original = preference_files.os.replace
    destination_path = workspace.preferences_paths.application

    def failed(source, destination):
        if Path(destination) == destination_path:
            raise OSError("synthetic setting publication failed")
        return original(source, destination)

    monkeypatch.setattr(preference_files.os, "replace", failed)
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: messages.append((title, message)))
    window.full_startup_audit_action.trigger()
    assert window.full_startup_audit_action.isChecked() and workspace.preferences().full_startup_audit
    assert messages and messages[0][0] == "Setting was not saved"
    assert "synthetic setting publication failed" in messages[0][1]
    assert not workspace.preferences_paths.application.exists()
    close_actor(qtbot, window)


def test_known_saved_superseded_setting_resyncs_current_file_without_false_failure(qtbot, tmp_path, monkeypatch):
    workspace = workspace_at(tmp_path)
    window = open_window(qtbot, workspace)
    messages, published = [], []
    original = workspace.preferences()

    def supersede(_token, _result):
        published.append(True)
        preference_files.save_preferences(
            isolated_preferences(workspace.preferences_paths), replace(original, full_startup_audit=True)
        )

    window.profile_jobs.service._publish = supersede
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: messages.append((title, message)))
    window.full_startup_audit_action.trigger()
    assert published == [True]
    assert workspace.preferences().full_startup_audit and window.full_startup_audit_action.isChecked()
    assert messages and messages[0][0] == "Settings saved; reload needed"
    assert "not saved" not in window.status.text().lower()
    close_actor(qtbot, window)


def test_close_during_confirmed_setting_save_preserves_saved_choice(qtbot, tmp_path, monkeypatch):
    workspace = workspace_at(tmp_path)
    window = open_window(qtbot, workspace)
    entered, release = Event(), Event()
    original = preference_files.os.replace
    preference_path = workspace.preferences_paths.application
    attempts = []

    def blocked(source, destination):
        if Path(destination) == preference_path:
            entered.set()
            assert release.wait(5)
        return original(source, destination)

    def close_while_saving():
        if not entered.is_set():
            return
        timer.stop()
        attempts.append(window.close())
        release.set()

    monkeypatch.setattr(preference_files.os, "replace", blocked)
    timer = QTimer(window)
    timer.setInterval(1)
    timer.timeout.connect(close_while_saving)
    timer.start()
    try:
        window.full_startup_audit_action.trigger()
        assert attempts == [False]
        assert not workspace.preferences().full_startup_audit
        assert not window.full_startup_audit_action.isChecked()
    finally:
        release.set()
        timer.stop()
        close_actor(qtbot, window)
    assert gc.isenabled()
