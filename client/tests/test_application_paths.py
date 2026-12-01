"""Path resolution is headless, scope-specific and has no filesystem side effects."""

from pathlib import Path

import pytest
from parsetrail.core import application_paths as paths


def test_windows_locations_honor_explicit_os_directories_without_creating_them(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert paths.default_app_settings_path() == tmp_path / "roaming/ParseTrail/settings.json"
    assert paths.default_local_settings_path() == tmp_path / "local/ParseTrail/settings.json"
    assert paths.default_state_path() == tmp_path / "local/ParseTrail/state.json"
    assert paths.default_catalog_path() == tmp_path / "local/ParseTrail/catalog"
    assert paths.default_public_trust_path() == tmp_path / "roaming/ParseTrail/catalog-public-trust.json"
    assert paths.default_catalog_path().parent != paths.cache_directory()
    assert list(tmp_path.iterdir()) == []


def test_documents_use_known_folder_and_profile_files_move_together(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setattr(paths, "_known_windows_folder", lambda *_: tmp_path / "redirected-documents")
    assert paths.default_profiles_directory() == tmp_path / "redirected-documents/ParseTrail"
    first = tmp_path / "First/profile.db"
    second = tmp_path / "Renamed/profile.db"
    assert paths.profile_settings_path(first) == first.parent / "profile-settings.json"
    assert paths.profile_settings_path(second) == second.parent / "profile-settings.json"
    assert paths.profile_display_name(first) == "First"
    assert paths.profile_display_name(second) == "Renamed"
    assert paths.profile_settings_path(tmp_path / "other.db") != paths.profile_settings_path(tmp_path / "profile.db")
    assert list(tmp_path.iterdir()) == []


def test_macos_global_and_machine_settings_have_distinct_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert paths.default_app_settings_path() == tmp_path / "Library/Application Support/ParseTrail/settings.json"
    assert (
        paths.default_local_settings_path() == tmp_path / "Library/Application Support/ParseTrail/Local/settings.json"
    )
    assert paths.cache_directory() == tmp_path / "Library/Caches/ParseTrail"
    assert paths.log_directory() == tmp_path / "Library/Logs/ParseTrail"
    assert list(tmp_path.iterdir()) == []


def test_linux_respects_separate_xdg_roots(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    assert paths.default_app_settings_path() == tmp_path / "config/parsetrail/settings.json"
    assert paths.default_local_settings_path() == tmp_path / "data/parsetrail/settings.json"
    assert paths.default_state_path() == tmp_path / "state/parsetrail/state.json"
    assert paths.cache_directory() == tmp_path / "cache/parsetrail"
    assert list(tmp_path.iterdir()) == []


def test_relative_os_directory_refuses_instead_of_using_working_directory(monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", "relative")
    with pytest.raises(ValueError, match="absolute directory"):
        paths.app_config_directory()
