"""Bounded local account-setup files; no profile connection or GUI objects."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


def _check_cancelled(cancelled):
    if cancelled():
        raise ValueError("account_setup_file_cancelled")


def _validate(content):
    from parsetrail.core.v2_account_setup import MAX_SETUP_BYTES, parse_setup

    if type(content) is not bytes or not 0 < len(content) <= MAX_SETUP_BYTES:
        raise ValueError("account_setup_file_size")
    parse_setup(content)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _path(value):
    if not isinstance(value, Path):
        raise ValueError("account_setup_file_path_invalid")
    requested = value.expanduser()
    if requested.suffix.lower() != ".json":
        raise ValueError("account_setup_file_requires_json")
    if requested.is_symlink():
        raise ValueError("account_setup_file_link_refused")
    return requested.resolve()


def read_setup_file(path: Path, *, cancelled=lambda: False) -> bytes:
    from parsetrail.core.v2_account_setup import MAX_SETUP_BYTES

    _check_cancelled(cancelled)
    source = _path(path)
    before = source.stat()
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_SETUP_BYTES:
        raise ValueError("account_setup_file_size")
    with source.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if _identity(opened) != _identity(before):
            raise ValueError("account_setup_file_changed")
        content = stream.read(MAX_SETUP_BYTES + 1)
        after = os.fstat(stream.fileno())
    _check_cancelled(cancelled)
    if _identity(before) != _identity(after) or _identity(before) != _identity(source.stat()):
        raise ValueError("account_setup_file_changed")
    _validate(content)
    return content


def write_setup_file(path: Path, content: bytes, *, cancelled=lambda: False) -> Path:
    """Atomically publish to the JSON path chosen in the native save dialog.

    The dialog owns the normal overwrite confirmation. A failed or cancelled
    publication retains the previous file; no staging file is left behind.
    """
    _check_cancelled(cancelled)
    _validate(content)
    destination = _path(path)
    if not destination.parent.is_dir():
        raise ValueError("account_setup_file_parent_missing")
    before = destination.stat() if destination.exists() else None
    if before is not None and not stat.S_ISREG(before.st_mode):
        raise ValueError("account_setup_file_destination_invalid")
    descriptor, name = tempfile.mkstemp(prefix=".account-setup-", suffix=".partial", dir=destination.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _check_cancelled(cancelled)
        if destination.is_symlink():
            raise ValueError("account_setup_file_link_refused")
        after = destination.stat() if destination.exists() else None
        if (before is None) != (after is None) or (before is not None and _identity(before) != _identity(after)):
            raise ValueError("account_setup_file_changed")
        os.replace(temporary, destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)
