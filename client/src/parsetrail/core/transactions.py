"""Explicit current transaction ownership for standalone services and commands."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace


class TransactionOwnershipError(RuntimeError):
    pass


@dataclass(frozen=True)
class _Owner:
    connection_id: int
    write: bool
    authorization_generation: str | None = None
    snapshot_id: object = field(default_factory=object)
    preferences: object | None = None


_OWNER = ContextVar("parsetrail_transaction_owner", default=None)


def owns_transaction(connection):
    owner = _OWNER.get()
    return bool(connection.in_transaction and owner is not None and owner.connection_id == id(connection))


def owns_write_transaction(connection):
    owner = _OWNER.get()
    return bool(owns_transaction(connection) and owner.write)


def snapshot_generation(connection):
    owner = _OWNER.get()
    if owns_transaction(connection):
        return owner.snapshot_id
    return None


def invalidate_snapshot(connection):
    """Explicit savepoint rollback invalidates derived data built after its writes."""
    if owns_transaction(connection):
        _OWNER.set(replace(_OWNER.get(), snapshot_id=object()))


def authorization_generation(connection):
    owner = _OWNER.get()
    if owner is not None and owner.connection_id == id(connection):
        return owner.authorization_generation
    return None


def command_preferences(connection):
    """Immutable admitted preferences for this matching live command only."""
    owner = _OWNER.get()
    if not owns_transaction(connection) or owner.preferences is None:
        raise TransactionOwnershipError("profile_preferences_context_required")
    return owner.preferences


def require_transaction_start(store, code):
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise TransactionOwnershipError(code)


@contextmanager
def command_transaction(connection, *, write, authorization_generation=None, preferences=None):
    """The profile actor already acquired the SQLite snapshot/write lock."""
    owner = _OWNER.get()
    if not connection.in_transaction or owner is not None and owner.connection_id == id(connection):
        raise TransactionOwnershipError("profile_command_transaction_invalid")
    token = _OWNER.set(_Owner(id(connection), write, authorization_generation, preferences=preferences))
    try:
        yield
    finally:
        _OWNER.reset(token)


@contextmanager
def transaction_scope(store, *, write=False):
    """Share an explicit owner; never translate or intercept transaction SQL."""
    connection = store.connection
    owner = _OWNER.get()
    if connection.in_transaction:
        if owner is None or owner.connection_id != id(connection) or write and not owner.write:
            raise TransactionOwnershipError("profile_transaction_not_owned")
        yield
        return
    if owner is not None and owner.connection_id == id(connection):
        raise TransactionOwnershipError("profile_transaction_ownership_leaked")
    connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    token = _OWNER.set(_Owner(id(connection), write))
    try:
        yield
        connection.execute("COMMIT" if write else "ROLLBACK")
    except BaseException:
        # Preserve the original write/COMMIT error even when SQLite has
        # already rolled back, or cleanup also fails. A COMMIT error with no
        # live transaction remains an uncertain outcome for caller recovery.
        try:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
        except BaseException:
            pass
        finally:
            invalidate = getattr(store, "_invalidate_rollback_caches", None)
            if callable(invalidate):
                try:
                    invalidate()
                except BaseException:
                    pass
        raise
    finally:
        _OWNER.reset(token)
