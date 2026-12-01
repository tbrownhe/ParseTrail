"""Bounded atomic JSON settings and cross-process cooperating writer ownership."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import local

MAX_SETTINGS_BYTES = 65536


class SettingsSaveError(OSError):
    def __init__(self, message, *, publication_attempted):
        super().__init__(message)
        self.publication_attempted = publication_attempted


_SAVING = local()


@contextmanager
def settings_guard(path):
    """Serialize cooperating app writers across threads and processes."""
    key = os.path.normcase(str(path.absolute().resolve()))
    active = getattr(_SAVING, "paths", set())
    if key in active:
        raise ValueError("settings_reentrant_save")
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
            name = "Local\\ParseTrail.Settings." + hashlib.sha256(key.encode()).hexdigest()
            handle = create(None, False, name)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            acquired = False
            try:
                outcome = wait(handle, 10000)
                if outcome not in (0, 0x80):  # WAIT_OBJECT_0 / abandoned-owner acquisition
                    if outcome == 258:
                        raise TimeoutError("settings_busy")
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
                            raise TimeoutError("settings_busy") from None
                        time.sleep(0.02)
                yield
            finally:
                os.close(descriptor)
    finally:
        active.remove(key)


def read_settings_bytes(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ValueError("settings_invalid")
    try:
        before = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file() or before.st_size > MAX_SETTINGS_BYTES:
        raise ValueError("settings_invalid")
    with path.open("rb") as stream:
        raw = stream.read(MAX_SETTINGS_BYTES + 1)
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size) != (
        after.st_dev,
        after.st_ino,
        after.st_mtime_ns,
        after.st_size,
    ) or len(raw) != before.st_size:
        raise ValueError("settings_file_changed")
    return raw


def parse_settings(raw: bytes | None) -> dict | None:
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (UnicodeError, ValueError):
        raise ValueError("settings_invalid") from None
    if type(value) is not dict:
        raise ValueError("settings_invalid")
    return value


def read_settings(path: Path) -> dict | None:
    return parse_settings(read_settings_bytes(path))


def settings_bytes(document: dict) -> bytes:
    raw = (json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(raw) > MAX_SETTINGS_BYTES:
        raise ValueError("settings_invalid")
    return raw


def publish_settings(path: Path, document: dict, *, expected_bytes: bytes | None) -> None:
    """Caller holds settings_guard; compare exact old bytes before replacement."""
    raw = settings_bytes(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=path.parent)
    attempted = False
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if read_settings_bytes(path) != expected_bytes:
            raise ValueError("settings_file_changed")
        attempted = True
        os.replace(name, path)
    except Exception as exc:
        raise SettingsSaveError(str(exc), publication_attempted=attempted) from exc
    finally:
        Path(name).unlink(missing_ok=True)
