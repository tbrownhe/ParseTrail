"""Local filing settings, deliberately excluded from financial command snapshots."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import local

_SAVING = local()


@contextmanager
def _save_guard(path):
    """Serialize cooperating app writers across threads and processes."""
    key = os.path.normcase(str(path.absolute().resolve()))
    active = getattr(_SAVING, "paths", set())
    if key in active:
        raise ValueError("import_settings_reentrant_save")
    active.add(key)
    _SAVING.paths = active
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            create = kernel.CreateMutexW
            create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            create.restype = wintypes.HANDLE
            wait = kernel.WaitForSingleObject
            wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            wait.restype = wintypes.DWORD
            release = kernel.ReleaseMutex
            release.argtypes = [wintypes.HANDLE]
            release.restype = wintypes.BOOL
            close = kernel.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close.restype = wintypes.BOOL
            name = "Local\\ParseTrail.ImportSettings." + hashlib.sha256(key.encode()).hexdigest()
            handle = create(None, False, name)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            acquired = False
            try:
                outcome = wait(handle, 10000)
                if outcome not in (0, 0x80):  # WAIT_OBJECT_0 / abandoned-owner acquisition
                    if outcome == 258:
                        raise TimeoutError("import_settings_busy")
                    raise ctypes.WinError(ctypes.get_last_error())
                acquired = True
                yield
            finally:
                if acquired:
                    release(handle)
                close(handle)
        else:
            # Advisory locking is sufficient for cooperating settings writers;
            # it is deliberately not used as file-deletion authority.
            import fcntl
            import time

            lock_path = path.with_name(path.name + ".lock")
            descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                deadline = time.monotonic() + 10
                while True:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("import_settings_busy") from None
                        time.sleep(0.02)
                yield
            finally:
                os.close(descriptor)
    finally:
        active.remove(key)


@dataclass(frozen=True)
class ManagedImportSettings:
    managed_originals_directory: str | None = None
    include_import_subfolders: bool = True


@dataclass(frozen=True)
class ImportSettingsSnapshot:
    settings: ManagedImportSettings
    file_fingerprint: str


def _validate(settings):
    if type(settings) is not ManagedImportSettings or type(settings.include_import_subfolders) is not bool:
        raise ValueError("import_settings_invalid")
    path = settings.managed_originals_directory
    if path is not None and not (
        type(path) is str
        and 0 < len(path) <= 32767
        and path.strip() == path
        and "\x00" not in path
        and Path(path).is_absolute()
    ):
        raise ValueError("import_settings_invalid")


def load_import_settings(path: Path) -> ImportSettingsSnapshot:
    if path.is_symlink():
        raise ValueError("import_settings_invalid")
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
    except FileNotFoundError:
        return ImportSettingsSnapshot(ManagedImportSettings(), "missing")
    if len(raw) > 65536:
        raise ValueError("import_settings_invalid")
    try:
        value = json.loads(raw)
        if type(value) is not dict or set(value) != {"managed_originals_directory", "include_import_subfolders"}:
            raise ValueError
        settings = ManagedImportSettings(**value)
        _validate(settings)
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("import_settings_invalid") from None
    return ImportSettingsSnapshot(settings, hashlib.sha256(raw).hexdigest())


def save_import_settings(path: Path, settings: ManagedImportSettings, *, expected_fingerprint=None):
    _validate(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _save_guard(path):
        return _save_locked(path, settings, expected_fingerprint=expected_fingerprint)


def _save_locked(path, settings, *, expected_fingerprint):
    if expected_fingerprint is not None and load_import_settings(path).file_fingerprint != expected_fingerprint:
        raise ValueError("import_settings_changed")
    if path.is_symlink():
        raise ValueError("import_settings_invalid")
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(asdict(settings), sort_keys=True) + "\n").encode("utf-8")
    descriptor, name = tempfile.mkstemp(prefix=".import-settings-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if expected_fingerprint is not None and load_import_settings(path).file_fingerprint != expected_fingerprint:
            raise ValueError("import_settings_changed")
        if path.is_symlink():
            raise ValueError("import_settings_invalid")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return ImportSettingsSnapshot(settings, hashlib.sha256(raw).hexdigest())
