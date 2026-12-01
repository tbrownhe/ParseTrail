"""Named profile creation, explicit recents and settings scope on native Qt."""

from __future__ import annotations

from dataclasses import replace

import pytest
from parsetrail.core.app_state import load_state, remember_profile
from parsetrail.core.application_paths import profile_settings_path
from parsetrail.core.preferences import Preferences, load_preferences, preferences_scope_bytes
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.profile_startup import NewProfileDialog, ProfileStartupDialog, choose_new_workspace
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QDialog, QMessageBox

from .qt_owned_windows import owned_windows as owned_windows
from .scoped_preferences_helpers import isolated_preferences, seed_preferences
from .test_document_browser import wait_for_inventory


@pytest.mark.parametrize("name", ["", ".", "..", "CON", "nul.txt", "My/profile", "My\\profile", "Trailing."])
def test_new_profile_explains_invalid_names_without_creating_files(tmp_path, owned_windows, name):
    directory = tmp_path / "Profiles"
    dialog = owned_windows(NewProfileDialog(directory))
    dialog.name.setText(name)
    assert not dialog.create_button.isEnabled()
    assert dialog.validation.text() and dialog.destination is None
    dialog.accept()
    assert dialog.result() != QDialog.Accepted
    assert not directory.exists()


def test_named_profile_form_preview_cancel_and_existing_profile_are_safe(
    tmp_path, owned_windows, journey_artifacts, qtbot
):
    directory = tmp_path / "Profiles"
    dialog = owned_windows(NewProfileDialog(directory))
    dialog.name.setText("Household — long profile name")
    expected = directory / dialog.name.text() / "profile.db"
    assert dialog.preview.text() == str(expected)
    assert dialog.preview.isReadOnly() and dialog.create_button.isEnabled()
    dialog.show()
    qtbot.wait(30)
    assert dialog.grab().save(str(journey_artifacts / "new-profile.png"))
    dialog.reject()
    assert not directory.exists()

    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"Existing profile is never overwritten")
    dialog._validate()
    assert not dialog.create_button.isEnabled()
    assert "already exists" in dialog.validation.text()
    assert expected.read_bytes() == b"Existing profile is never overwritten"


def test_named_create_populates_only_selected_folder_and_reopens_its_profile(tmp_path, monkeypatch, qapp):
    assert qapp is not None
    directory = tmp_path / "Profiles"
    paths = isolated_preferences(tmp_path / "unselected-settings.json")
    catalog = tmp_path / "catalog"

    def create(dialog):
        dialog.name.setText("Tobias")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(NewProfileDialog, "exec", create)
    workspace = choose_new_workspace(None, directory, catalog, trusted_keys={}, preferences_paths=paths)
    assert workspace.profile_path == (directory / "Tobias" / "profile.db").resolve()
    assert workspace.preferences_paths.profile == profile_settings_path(workspace.profile_path)
    assert set(workspace.profile_path.parent.iterdir()) == {workspace.profile_path}
    assert not catalog.exists() and not paths.application.exists() and not paths.local.exists()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.profile_identity()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_recent_selection_is_explicit_and_missing_location_never_creates_profile(
    tmp_path, owned_windows, monkeypatch, journey_artifacts, qtbot
):
    profile = tmp_path / "Tobias" / "profile.db"
    profile.parent.mkdir()
    with ProfileStore.create(profile) as store:
        identity = store.profile_identity()
    state_path = tmp_path / "state.json"
    remember_profile(state_path, profile, identity)
    before = state_path.read_bytes()
    dialog = owned_windows(ProfileStartupDialog(tmp_path / "catalog", trusted_keys={}, state_path=state_path))
    dialog.show()
    qtbot.wait(30)
    assert dialog.workspace is None and dialog.open_recent_button.isEnabled()
    assert dialog.recent_profiles.currentItem().text().startswith("Tobias\n")
    assert dialog.recent_profiles.currentItem().toolTip() == str(profile)
    assert dialog.grab().save(str(journey_artifacts / "recent-profiles.png"))
    assert state_path.read_bytes() == before
    moved = profile.with_name("moved.db")
    profile.rename(moved)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))
    dialog.open_recent_button.click()
    assert dialog.workspace is None and not profile.exists()
    assert "has moved or is unavailable" in warnings[-1]
    dialog.reject()
    assert state_path.read_bytes() == before


def test_profile_switch_changes_profile_policy_and_preserves_app_and_computer_settings(
    tmp_path, owned_windows, monkeypatch, journey_artifacts, qtbot
):
    first, second = (tmp_path / name / "profile.db" for name in ("Tobias", "Household"))
    first.parent.mkdir()
    second.parent.mkdir()
    paths = isolated_preferences(profile_settings_path(first))
    seed_preferences(
        paths, Preferences(allow_assumed_posting_dates=True, import_preview_mode="always", preparation_workers=2)
    )
    second_paths = paths.for_profile(second)
    second_paths.profile.write_bytes(preferences_scope_bytes("profile", Preferences(allow_assumed_posting_dates=False)))
    with ProfileStore.create(second):
        pass
    workspace = Workspace.create(first, tmp_path / "catalog", trusted_keys={}, preferences_paths=paths)
    state = tmp_path / "machine-state.json"
    window = owned_windows(WorkspaceWindow(workspace, state_path=state))
    window.show()
    wait_for_inventory(window)
    assert window.profile_name.text() == "Tobias"
    assert window.assumed_posting_action.isChecked()
    assert load_state(state).state.recent_profiles[0].path == str(first)
    app_before, machine_before = paths.application.read_bytes(), paths.local.read_bytes()
    window._switch_profile(second)
    wait_for_inventory(window)
    assert window.profile_name.text() == "Household"
    assert not window.assumed_posting_action.isChecked()
    assert window.workspace.preferences().import_preview_mode == "always"
    assert window.workspace.preferences().preparation_workers == 2
    assert window.workspace.preferences_paths.profile == second_paths.profile
    assert window.documents_browser.presentation_path == window.workspace.presentation_path("documents-browser.json")
    assert window.account_documents_browser.presentation_path == window.workspace.presentation_path(
        "account-documents-browser.json"
    )
    assert paths.application.read_bytes() == app_before and paths.local.read_bytes() == machine_before
    assert load_state(state).state.recent_profiles[0].path == str(second)
    sections = [
        action.text()
        for menu in window.menuBar().actions()
        if menu.text() == "Settings"
        for action in menu.menu().actions()
        if action.objectName() == "settingsScopeHeading"
    ]
    assert "This profile — Household" in sections
    assert "Application — all profiles" in sections and "This computer" in sections
    menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "Settings")
    menu.popup(window.mapToGlobal(window.rect().center()))
    qtbot.wait(30)
    assert menu.grab().save(str(journey_artifacts / "settings-scopes.png"))
    menu.hide()
    first_before = paths.profile.read_bytes()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    window.full_startup_audit_action.setChecked(False)
    assert not load_preferences(second_paths).full_startup_audit
    assert paths.profile.read_bytes() == first_before
    assert paths.local.read_bytes() == machine_before
    assert load_preferences(paths).full_startup_audit is False
    assert replace(load_preferences(paths), allow_assumed_posting_dates=False) == load_preferences(second_paths)


def test_locations_show_all_scopes_and_accepted_close_saves_only_machine_geometry(
    tmp_path, owned_windows, monkeypatch, journey_artifacts, qtbot
):
    from PySide6.QtWidgets import QLineEdit

    paths = isolated_preferences(tmp_path / "profile-settings.json")
    profile = tmp_path / "profile.db"
    workspace = Workspace.create(profile, tmp_path / "catalog", trusted_keys={}, preferences_paths=paths)
    state = tmp_path / "state.json"
    trust = tmp_path / "public-trust.json"
    window = owned_windows(WorkspaceWindow(workspace, state_path=state, trust_path=trust))
    window.show()
    wait_for_inventory(window)
    before = profile.read_bytes()
    captured = []
    original_exec = QDialog.exec

    def inspect(dialog):
        if dialog.windowTitle() != "Data locations and privacy":
            return original_exec(dialog)
        dialog.show()
        qtbot.wait(30)
        assert dialog.grab().save(str(journey_artifacts / "data-locations.png"))
        captured.extend(field.text() for field in dialog.findChildren(QLineEdit))
        assert all(field.isReadOnly() for field in dialog.findChildren(QLineEdit))
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect)
    window.data_locations_action.trigger()
    assert str(paths.application) in captured and str(paths.local) in captured
    assert str(paths.profile) in captured and str(trust) in captured and str(state) in captured
    window.resize(1100, 760)
    qtbot.waitUntil(window.close)
    assert load_state(state).state.window_geometry[2:] == (1100, 760)
    assert profile.read_bytes() == before
    assert not paths.profile.exists() and not paths.application.exists() and not paths.local.exists()


def test_long_location_paths_expose_filenames_and_copy_complete_paths(
    tmp_path, monkeypatch, journey_artifacts, qtbot, qapp
):
    from parsetrail.core.preferences import PreferencesPaths
    from parsetrail.gui.path_notice import show_data_locations
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit, QPushButton

    common = tmp_path / ("shared-long-location-prefix-" * 6)
    profile = common / "Profiles" / "Household" / "profile.db"
    preferences = PreferencesPaths(
        profile.with_name("profile-settings.json"),
        common / "Roaming" / "ParseTrail" / "settings.json",
        common / "Local" / "ParseTrail" / "settings.json",
    )
    catalog = common / "Local" / "ParseTrail" / "catalog"
    originals = profile.parent / "Originals"
    state = common / "Local" / "ParseTrail" / "state.json"
    trust = common / "Roaming" / "ParseTrail" / "catalog-public-trust.json"
    expected = [
        str(path)
        for path in (
            profile,
            preferences.profile,
            preferences.application,
            preferences.local,
            catalog,
            originals,
            state,
            trust,
        )
    ]
    original_exec = QDialog.exec
    captured = []

    def inspect(dialog):
        if dialog.windowTitle() != "Data locations and privacy":
            return original_exec(dialog)
        dialog.resize(760, 580)
        dialog.show()
        qtbot.wait(30)
        fields = dialog.findChildren(QLineEdit)
        buttons = [button for button in dialog.findChildren(QPushButton) if button.objectName() == "copyPathButton"]
        assert [field.text() for field in fields] == expected
        assert len(buttons) == len(fields)
        assert len({button.accessibleName() for button in buttons}) == len(buttons)
        assert all(field.cursorPosition() == len(field.text()) for field in fields)
        assert all(field.toolTip() == field.text() for field in fields)
        assert dialog.grab().save(str(journey_artifacts / "long-data-locations-copy.png"))
        for field, button, path in zip(fields, buttons, expected, strict=True):
            assert button.text() == "Copy path" and button.accessibleName().startswith("Copy ")
            qapp.clipboard().clear()
            button.click()
            assert qapp.clipboard().text() == path
            field.setFocus()
            QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
            QTest.keyClick(field, Qt.Key_C, Qt.ControlModifier)
            assert qapp.clipboard().text() == path
        captured.append(True)
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect)
    show_data_locations(None, profile, catalog, preferences, originals=originals, state=state, trust=trust)
    assert captured == [True] and not common.exists()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
