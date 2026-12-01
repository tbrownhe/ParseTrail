"""OS-owned application locations and portable profile-relative defaults.

Resolving a path never creates a directory or discovers older configurations.
This module is headless so argument validation and decoder services need no Qt.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _known_windows_folder(identifier: str, fallback: Path) -> Path:
    import ctypes
    from uuid import UUID

    guid = (ctypes.c_ubyte * 16).from_buffer_copy(UUID(identifier).bytes_le)
    value = ctypes.c_wchar_p()
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    ole = ctypes.WinDLL("ole32", use_last_error=True)
    query = shell.SHGetKnownFolderPath
    query.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    query.restype = ctypes.c_long
    release = ole.CoTaskMemFree
    release.argtypes = [ctypes.c_void_p]
    release.restype = None
    outcome = query(ctypes.byref(guid), 0, None, ctypes.byref(value))
    try:
        return Path(value.value) if outcome == 0 and value.value else fallback
    finally:
        if value:
            release(ctypes.cast(value, ctypes.c_void_p))


def _environment_path(name: str, fallback) -> Path:
    value = os.environ.get(name)
    if value:
        result = Path(value).expanduser()
        if not result.is_absolute():
            raise ValueError(f"{name} must be an absolute directory")
        return result
    return fallback()


def app_config_directory() -> Path:
    if sys.platform == "win32":
        root = _environment_path(
            "APPDATA",
            lambda: _known_windows_folder("3eb685db-65f9-4cf6-a03a-e3ef65729f3d", Path.home() / "AppData" / "Roaming"),
        )
        return root / "ParseTrail"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ParseTrail"
    return _environment_path("XDG_CONFIG_HOME", lambda: Path.home() / ".config") / "parsetrail"


def local_data_directory() -> Path:
    if sys.platform == "win32":
        root = _environment_path(
            "LOCALAPPDATA",
            lambda: _known_windows_folder("f1b32785-6fba-4fcf-9d55-7b8e7f157091", Path.home() / "AppData" / "Local"),
        )
        return root / "ParseTrail"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ParseTrail" / "Local"
    return _environment_path("XDG_DATA_HOME", lambda: Path.home() / ".local" / "share") / "parsetrail"


def state_directory() -> Path:
    if sys.platform in {"win32", "darwin"}:
        return local_data_directory()
    return _environment_path("XDG_STATE_HOME", lambda: Path.home() / ".local" / "state") / "parsetrail"


def cache_directory() -> Path:
    if sys.platform == "win32":
        return local_data_directory() / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ParseTrail"
    return _environment_path("XDG_CACHE_HOME", lambda: Path.home() / ".cache") / "parsetrail"


def log_directory() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "ParseTrail"
    return state_directory() / "logs"


def default_app_settings_path() -> Path:
    return app_config_directory() / "settings.json"


def default_local_settings_path() -> Path:
    return local_data_directory() / "settings.json"


def default_state_path() -> Path:
    return state_directory() / "state.json"


def default_catalog_path() -> Path:
    """Installed signed parsers are persistent data, outside disposable cache."""
    return local_data_directory() / "catalog"


def default_public_trust_path() -> Path:
    return app_config_directory() / "catalog-public-trust.json"


def default_profiles_directory() -> Path:
    documents = (
        _known_windows_folder("fdd39ad0-238f-46af-adb4-6c85480369c7", Path.home() / "Documents")
        if sys.platform == "win32"
        else Path.home() / "Documents"
    )
    return documents / "ParseTrail"


def profile_settings_path(profile: Path) -> Path:
    return Path(profile).with_name(f"{Path(profile).stem}-settings.json")


def profile_display_name(profile: Path) -> str:
    profile = Path(profile)
    return (profile.parent.name or "Profile") if profile.stem.casefold() == "profile" else profile.stem
