"""Explicit current transaction ownership for standalone services and commands."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


class TransactionOwnershipError(RuntimeError):
    pass


@dataclass(frozen=True)
class _Owner:
    connection_id: int
    write: bool


_OWNER = ContextVar("parsetrail_transaction_owner", default=None)


def owns_transaction(connection):
    owner = _OWNER.get()
    return bool(connection.in_transaction and owner is not None and owner.connection_id == id(connection))


def require_transaction_start(store, code):
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise TransactionOwnershipError(code)


@contextmanager
def command_transaction(connection, *, write):
    """The profile actor already acquired the SQLite snapshot/write lock."""
    if not connection.in_transaction or _OWNER.get() is not None:
        raise TransactionOwnershipError("profile_command_transaction_invalid")
    token = _OWNER.set(_Owner(id(connection), write))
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
    if owner is not None:
        raise TransactionOwnershipError("profile_transaction_ownership_leaked")
    connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    token = _OWNER.set(_Owner(id(connection), write))
    try:
        yield
        connection.execute("COMMIT" if write else "ROLLBACK")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    finally:
        _OWNER.reset(token)
