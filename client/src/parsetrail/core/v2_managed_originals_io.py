"""Filesystem primitives for managed originals; no profile/database access.

Windows holds a share-excluding handle from validation through deletion. Other
platforms deliberately retain intake: advisory locks cannot authorize unlinking
a pathname that might have been replaced.
"""

from __future__ import annotations

import ctypes
import ntpath
import os
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path


def native_path(path: Path) -> str:
    """Return a lexical absolute Win32 extended path; keep DTO paths ordinary.

    Direct Win32 calls do not inherit Python's long-path handling. Normalize
    before adding the extended prefix, whose API semantics do not normalize
    relative components or forward slashes. UNC conversion performs no I/O.
    """
    value = ntpath.normpath(ntpath.abspath(os.fspath(path)))
    if value.startswith("\\\\?\\"):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value[2:]
    return "\\\\?\\" + value


def filesystem_path(path: Path) -> Path:
    """Use extended Windows paths for Python filesystem calls, internally only."""
    return Path(native_path(path)) if os.name == "nt" else Path(path)


@dataclass(frozen=True, slots=True)
class DirectoryPin:
    scan_target: Path | int
    handle: int | None
    identities: tuple[tuple[Path, tuple[int, int]], ...]


@contextmanager
def locked_directories(paths: tuple[Path, ...], expected=None, *, deleting_leaf=False):
    """Open each ancestry component without following links, then validate IDs.

    Windows excludes rename/deletion for the complete context. POSIX descriptors
    support safe descriptor-based discovery, but do not exclude path renaming.
    """
    expected = expected or {}
    identities = []
    with ExitStack() as cleanup:
        if os.name != "nt":
            parent = None
            for path in paths:
                descriptor = os.open(
                    str(path) if parent is None else path.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=parent,
                )
                cleanup.callback(os.close, descriptor)
                value = os.fstat(descriptor)
                current = (value.st_dev, value.st_ino)
                if path in expected and current != expected[path]:
                    raise OSError("input_directory_changed_since_discovery")
                identities.append((path, current))
                parent = descriptor
            yield DirectoryPin(parent, None, tuple(identities))
            return
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        create.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        info = kernel.GetFileInformationByHandleEx
        info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        info.restype = wintypes.BOOL
        handle = None
        for index, path in enumerate(paths):
            # FILE_LIST_DIRECTORY participates in sharing checks. Attribute-only
            # handles do NOT exclude directory renames despite share-delete=0.
            access = 0x81 | (0x10000 if deleting_leaf and index == len(paths) - 1 else 0)
            handle = create(native_path(path), access, 3, None, 3, 0x02200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error(), f"directory_scope_open_failed: {path}")
            cleanup.callback(close, handle)
            attributes = (wintypes.DWORD * 2)()
            if not info(handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)):
                raise ctypes.WinError(ctypes.get_last_error())
            if attributes[0] & 0x400 or not attributes[0] & 0x10:
                raise OSError("input_directory_link_or_non_directory")
            # All ancestors and this object are now pinned against replacement.
            value = filesystem_path(path).lstat()
            current = (value.st_dev, value.st_ino)
            if path in expected and current != expected[path]:
                raise OSError("input_directory_changed_since_discovery")
            identities.append((path, current))
        yield DirectoryPin(filesystem_path(paths[-1]), handle, tuple(identities))


@contextmanager
def locked_file(path: Path, *, deleting: bool = False):
    if os.name != "nt":
        with path.open("rb") as stream:
            yield stream
        return
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    # FILE_SHARE_READ only: existing/new writers and renames are excluded.
    handle = create(native_path(path), 0x80000000 | (0x10000 if deleting else 0), 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(descriptor, "rb") as stream:
        yield stream


def remove_locked(stream) -> None:
    """Delete the open Windows file itself, never a subsequently resolved path."""
    if os.name != "nt":
        raise OSError("safe_intake_removal_unavailable_on_this_platform")
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    setter = kernel.SetFileInformationByHandle
    setter.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    setter.restype = wintypes.BOOL
    # FILE_DISPOSITION_INFO contains a Win32 BOOLEAN (one byte).
    disposition = ctypes.c_ubyte(1)
    if not setter(msvcrt.get_osfhandle(stream.fileno()), 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
        raise ctypes.WinError(ctypes.get_last_error())


def publish(stage: Path, destination: Path) -> None:
    """Publish staged bytes without replacement; a crash leaves intake retryable."""
    if os.name == "nt":
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        move = kernel.MoveFileExW
        move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        move.restype = wintypes.BOOL
        if not move(native_path(stage), native_path(destination), 8):  # WRITE_THROUGH, never REPLACE_EXISTING
            error = ctypes.get_last_error()
            if error in {80, 183}:
                raise FileExistsError(str(destination))
            raise ctypes.WinError(error)
    else:
        # Only the private, flushed staging file is linked, never mutable intake.
        os.link(stage, destination)
        stage.unlink()
        descriptor = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def remove_empty_directory(path: Path, root: Path, *, expected=None) -> None:
    """Prune an empty directory while excluding ancestor replacement on Windows."""
    if os.name != "nt":
        raise OSError("safe_directory_pruning_unavailable_on_this_platform")
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    setter = kernel.SetFileInformationByHandle
    setter.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    setter.restype = wintypes.BOOL
    path.relative_to(root)
    components = [root]
    for part in path.relative_to(root).parts:
        components.append(components[-1] / part)
    with locked_directories(tuple(components), expected, deleting_leaf=True) as pin:
        disposition = ctypes.c_ubyte(1)
        if not setter(pin.handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())
