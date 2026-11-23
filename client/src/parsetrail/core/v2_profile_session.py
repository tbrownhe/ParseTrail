"""One admitted connection for an ordered, thread-owned import consumer.

This authority lives only for its context. Every lease gets a fresh store;
source models, review proofs and journal validation are never cached here.
An external commit re-runs ordinary admission before another lease can escape.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import get_ident
from weakref import WeakSet

_CURRENT = ContextVar("v2_profile_import_session", default=None)


def _error(code):
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _identity(path):
    try:
        stat = path.stat()
        return stat.st_dev, stat.st_ino
    except OSError:
        raise _error("import_profile_changed") from None


class _Cursor:
    def __init__(self, lease, cursor):
        self._lease, self._cursor = lease, cursor
        lease.cursors.add(self)

    def __iter__(self):
        return self

    def __next__(self):
        self._lease.check()
        return next(self._cursor)

    def __getattr__(self, name):
        self._lease.check()
        if name == "connection":
            return self._lease.connection
        value = getattr(self._cursor, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            self._lease.check()
            result = value(*args, **kwargs)
            return self if result is self._cursor else result

        return call


class _Iterator:
    def __init__(self, lease, iterator):
        self._lease, self._iterator = lease, iterator
        lease.iterators.add(self)

    def __iter__(self):
        return self

    def __next__(self):
        self._lease.check()
        return next(self._iterator)

    def close(self):
        self._lease.check()
        close = getattr(self._iterator, "close", None)
        if close is not None:
            close()


class _Connection:
    """A released store/cursor cannot keep authority over the shared connection."""

    def __init__(self, lease):
        self._lease = lease

    def close(self):
        self._lease.release()

    def __getattr__(self, name):
        self._lease.check()
        if self._lease.read_only and name in {
            "set_authorizer",
            "deserialize",
            "blobopen",
            "enable_load_extension",
            "load_extension",
        }:
            raise _error("profile_read_only")
        value = getattr(self._lease.session.connection, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            self._lease.check()
            result = value(*args, **kwargs)
            if name in {"execute", "executemany", "executescript", "cursor"}:
                return _Cursor(self._lease, result)
            if isinstance(result, Iterator):
                return _Iterator(self._lease, result)
            return result

        return call


class _Lease:
    def __init__(self, session, *, read_only):
        self.session = session
        self.read_only = read_only
        self.active = True
        self.cursors = WeakSet()
        self.iterators = WeakSet()
        self.connection = _Connection(self)

    def authorize(self, action, first, second, _database, _trigger):
        # query_only is defense in depth, not authority a SQL caller can turn
        # off. Deny every database mutation at SQLite's compilation boundary.
        if action in {
            sqlite3.SQLITE_INSERT,
            sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_UPDATE,
            sqlite3.SQLITE_CREATE_INDEX,
            sqlite3.SQLITE_CREATE_TABLE,
            sqlite3.SQLITE_CREATE_TEMP_INDEX,
            sqlite3.SQLITE_CREATE_TEMP_TABLE,
            sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
            sqlite3.SQLITE_CREATE_TEMP_VIEW,
            sqlite3.SQLITE_CREATE_TRIGGER,
            sqlite3.SQLITE_CREATE_VIEW,
            sqlite3.SQLITE_CREATE_VTABLE,
            sqlite3.SQLITE_DROP_INDEX,
            sqlite3.SQLITE_DROP_TABLE,
            sqlite3.SQLITE_DROP_TEMP_INDEX,
            sqlite3.SQLITE_DROP_TEMP_TABLE,
            sqlite3.SQLITE_DROP_TEMP_TRIGGER,
            sqlite3.SQLITE_DROP_TEMP_VIEW,
            sqlite3.SQLITE_DROP_TRIGGER,
            sqlite3.SQLITE_DROP_VIEW,
            sqlite3.SQLITE_DROP_VTABLE,
            sqlite3.SQLITE_ALTER_TABLE,
            sqlite3.SQLITE_REINDEX,
            sqlite3.SQLITE_ANALYZE,
            sqlite3.SQLITE_ATTACH,
            sqlite3.SQLITE_DETACH,
        }:
            return sqlite3.SQLITE_DENY
        if (
            action == sqlite3.SQLITE_PRAGMA
            and second is not None
            and (first or "").casefold()
            not in {
                "table_info",
                "table_xinfo",
                "index_list",
                "index_info",
                "index_xinfo",
                "foreign_key_list",
                "foreign_key_check",
                "quick_check",
                "integrity_check",
                "table_list",
            }
        ):
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (second or "").casefold() == "load_extension":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def check(self):
        if not self.active or self.session.closed or self.session.active is not self:
            raise _error("import_profile_lease_closed")
        if get_ident() != self.session.thread:
            raise _error("import_profile_session_thread")

    def release(self):
        if not self.active:
            return
        self.check()
        self.active = False
        self.session.active = None
        try:
            for iterator in tuple(self.iterators):
                close = getattr(iterator._iterator, "close", None)
                if close is not None:
                    close()
            for cursor in tuple(self.cursors):
                cursor._cursor.close()
            self.session.connection.set_authorizer(None)
            if self.session.connection.in_transaction:
                self.session.connection.execute("ROLLBACK")
            self.session.connection.execute("PRAGMA query_only=OFF")
        finally:
            self.session.connection.set_authorizer(None)


class _Session:
    def __init__(self, path, owner, identity):
        self.path = path
        self.owner = owner
        self.connection = owner.connection
        self.identity = identity
        self.thread = get_ident()
        self.active = None
        self.closed = False
        self.versions = None
        self._admit()

    def _versions(self):
        return tuple(
            self.connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in ("data_version", "schema_version", "application_id", "user_version")
        )

    def _admit(self):
        from parsetrail.core.v2_profile_store import _check_format

        versions = self._versions()
        for _attempt in range(3):
            _check_format(self.connection)
            after = self._versions()
            if after == versions:
                self.versions = after
                return
            versions = after
        raise _error("import_profile_changed_during_admission")

    def acquire(self, store_type, *, read_only):
        if get_ident() != self.thread:
            raise _error("import_profile_session_thread")
        if self.closed or self.active is not None or self.connection.in_transaction:
            raise _error("import_profile_session_busy")
        if _identity(self.path) != self.identity:
            raise _error("import_profile_changed")
        self.connection.execute("PRAGMA query_only=ON")
        versions = self._versions()
        if versions != self.versions:
            self._admit()
        if _identity(self.path) != self.identity:
            raise _error("import_profile_changed")
        # Reinstate the normal connection contract for each independent lease.
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA query_only=" + ("ON" if read_only else "OFF"))
        lease = _Lease(self, read_only=read_only)
        self.active = lease
        if read_only:
            self.connection.set_authorizer(lease.authorize)
        store = store_type(lease.connection, read_only=read_only)
        store._import_batch_lease = lease
        return store

    def close(self):
        if self.closed:
            return
        leaked = self.active is not None
        try:
            if leaked:
                self.active.release()
        finally:
            self.closed = True
            self.owner.__exit__(None, None, None)
        if leaked:
            raise _error("import_profile_lease_not_closed")


def leased_store(store_type, path, *, read_only):
    session = _CURRENT.get()
    if session is None:
        return None
    if path != session.path:
        # A profile switch does not inherit the first profile's admission.
        raise _error("import_profile_changed")
    return session.acquire(store_type, read_only=read_only)


@contextmanager
def import_batch_session(store_type, path: Path):
    """Keep one connection on the consumer thread; cancellation stays caller-owned."""
    if _CURRENT.get() is not None:
        raise _error("import_profile_session_nested")
    resolved = path.resolve()
    identity = _identity(resolved)
    # Ordinary read-only preflight and writable admission both run, unchanged.
    owner = store_type.open(resolved)
    try:
        if _identity(resolved) != identity:
            raise _error("import_profile_changed")
        session = _Session(resolved, owner, identity)
    except BaseException:
        owner.__exit__(None, None, None)
        raise
    try:
        token = _CURRENT.set(session)
    except BaseException:
        session.close()
        raise
    try:
        yield
    finally:
        _CURRENT.reset(token)
        session.close()
