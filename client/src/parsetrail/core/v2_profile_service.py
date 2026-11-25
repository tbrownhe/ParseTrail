"""One profile-owned thread, connection and admitted SQL command boundary.

Commands contain names and data. They never carry GUI callbacks or connections.
The registered, headless handlers cooperate with caller-owned transactions;
unported methods with their own BEGIN/COMMIT are deliberately not adapted.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from datetime import date
from enum import Enum
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread
from types import MappingProxyType
from uuid import uuid4


class ProfileServiceError(RuntimeError):
    pass


class ProfileCommandCancelled(ProfileServiceError):
    pass


class ProfileCommitUncertain(ProfileServiceError):
    """Reconcile the durable request receipt before retrying a financial write."""


@dataclass(frozen=True)
class ProfileToken:
    profile_id: str
    file_instance: tuple[int, int]
    session_id: str
    generation: int
    revision: int
    preferences_sha256: str


@dataclass(frozen=True)
class ProfileOutcome:
    value: object
    token: ProfileToken
    committed: bool = False
    current: bool = True
    publication_error: str | None = None


@dataclass(frozen=True)
class ProfileOperation:
    """A module-level data-only handler, registered before service startup."""

    handler: Callable
    write: bool = False
    evidence_access: bool = False
    evidence_input: bool = False
    receipt_id: Callable | None = None


class CommandFuture(Future):
    def __init__(self, *, write: bool):
        super().__init__()
        self.write = write
        self.cancellation = Event()

    def request_cancel(self):
        if self.write:
            return False
        self.cancellation.set()
        return True

    def cancel(self):
        if not self.request_cancel():
            return False
        return super().cancel()


@dataclass(frozen=True)
class _Request:
    name: str
    arguments: object
    expected: ProfileToken | None
    future: CommandFuture


def _data(value, *, evidence_access=False):
    """Reject widget/connection/callback captures and freeze ordinary containers."""
    if value is None or type(value) in {bool, int, str, bytes}:
        return value
    if type(value) is float and math.isfinite(value):
        return value  # Geometry/chart presentation; money handlers require ints.
    if isinstance(value, (date, Path, Enum)):
        return value
    # These frozen scalar/location values are read from normalized SQL facts.
    # Full evidence is a result type only for explicit inspection operations.
    if type(value).__module__ == "parsetrail.core.v2_data_catalog" and type(value).__name__ in {
        "CatalogAccountContext",
        "CatalogAccountProfile",
    }:
        return value
    if type(value).__module__ == "parsetrail.core.v2_source_values" and type(value).__name__ in {
        "SourceValueProof",
        "SourceValueReviewAnnotation",
    }:
        for name in type(value).model_fields:
            _data(getattr(value, name), evidence_access=evidence_access)
        return value
    if type(value).__module__ == "parsetrail.core.source_evidence" and (
        evidence_access
        or type(value).__name__
        in {
            "DateValue",
            "MoneyValue",
            "TextValue",
            "PdfLine",
            "PdfTableRow",
            "PdfChars",
            "PdfAnnotation",
            "PdfRegion",
            "PdfImage",
            "CsvCell",
            "CsvRow",
            "XlsxCell",
            "XlsxRow",
        }
    ):
        for name in type(value).model_fields:
            _data(getattr(value, name), evidence_access=evidence_access)
        return value
    if isinstance(value, (tuple, list)):
        copied = tuple(_data(item, evidence_access=evidence_access) for item in value)
        return value if type(value) is tuple and all(a is b for a, b in zip(value, copied, strict=True)) else copied
    if isinstance(value, (set, frozenset)):
        return frozenset(_data(item, evidence_access=evidence_access) for item in value)
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise TypeError("profile_command_mapping_keys")
        return MappingProxyType({key: _data(item, evidence_access=evidence_access) for key, item in value.items()})
    if is_dataclass(value) and value.__dataclass_params__.frozen:
        changed = {}
        for field in fields(value):
            child = getattr(value, field.name)
            copied = _data(child, evidence_access=evidence_access)
            if copied is not child:
                if not field.init:
                    raise TypeError("profile_command_mutable_dataclass")
                changed[field.name] = copied
        return replace(value, **changed) if changed else value
    raise TypeError("profile_command_requires_data")


def _file_instance(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _assert_authorization_preferences(value, fingerprint):
    """A fresh service token cannot authorize a preview carrying older consent."""
    from parsetrail.core.v2_preferences import V2Preferences

    if isinstance(value, V2Preferences):
        actual = hashlib.sha256(json.dumps(asdict(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if actual != fingerprint:
            raise ProfileServiceError("profile_authorization_preferences_stale")
    elif is_dataclass(value):
        for field in fields(value):
            _assert_authorization_preferences(getattr(value, field.name), fingerprint)
    elif isinstance(value, Mapping):
        for child in value.values():
            _assert_authorization_preferences(child, fingerprint)
    elif isinstance(value, (tuple, list, set, frozenset)):
        for child in value:
            _assert_authorization_preferences(child, fingerprint)


def _preferences(path):
    from parsetrail.core.v2_preferences import V2Preferences, load_preferences

    value = load_preferences(path) if path is not None else V2Preferences()
    return hashlib.sha256(json.dumps(asdict(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _open_store(path):
    from parsetrail.core.v2_profile_store import V2ProfileStore

    return V2ProfileStore.open(path, audit=False)


_DDL_ACTIONS = frozenset(
    getattr(sqlite3, name)
    for name in (
        "SQLITE_CREATE_INDEX",
        "SQLITE_CREATE_TABLE",
        "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE",
        "SQLITE_CREATE_TEMP_TRIGGER",
        "SQLITE_CREATE_TEMP_VIEW",
        "SQLITE_CREATE_TRIGGER",
        "SQLITE_CREATE_VIEW",
        "SQLITE_DROP_INDEX",
        "SQLITE_DROP_TABLE",
        "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE",
        "SQLITE_DROP_TEMP_TRIGGER",
        "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER",
        "SQLITE_DROP_VIEW",
        "SQLITE_ALTER_TABLE",
        "SQLITE_ATTACH",
        "SQLITE_DETACH",
    )
)
_DML_ACTIONS = frozenset((sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE))
_READ_PRAGMAS = frozenset(
    (
        "data_version",
        "user_version",
        "application_id",
        "table_info",
        "foreign_key_list",
        "index_list",
        "index_info",
        "database_list",
    )
)


class ProfileService:
    def __init__(
        self,
        profile: Path,
        operations: Mapping[str, ProfileOperation],
        *,
        preferences_path: Path | None = None,
        store_factory=_open_store,
        publish: Callable | None = None,
    ):
        self.profile = Path(profile).resolve()
        self.preferences_path = Path(preferences_path).resolve() if preferences_path is not None else None
        self._operations = dict(operations)
        if any(type(name) is not str or type(item) is not ProfileOperation for name, item in self._operations.items()):
            raise TypeError("profile_operations_invalid")
        self._factory, self._publish = store_factory, publish
        self._queue = Queue()
        self._lock = Lock()
        self._pending: set[CommandFuture] = set()
        self._closed = False
        self._opening_cancelled = Event()
        self._store = None
        self._admitted = False
        self._generation = 0
        self._session_id = uuid4().hex
        self._instance = None
        self._version = None
        self._preferences_sha256 = ""
        self.ready = Future()
        self._thread = Thread(target=self._run, name="ParseTrail profile service", daemon=False)
        self._thread.start()

    def submit(self, name, arguments=None, *, expected=None):
        if name not in self._operations:
            raise ProfileServiceError("profile_operation_unavailable")
        operation = self._operations[name]
        future = CommandFuture(write=operation.write)
        request = _Request(name, _data(arguments, evidence_access=operation.evidence_input), expected, future)
        with self._lock:
            if self._closed:
                raise ProfileServiceError("profile_service_closed")
            self._pending.add(future)
            self._queue.put(request)
        return future

    def close(self, timeout=None):
        with self._lock:
            if not self._closed:
                self._closed = True
                if not any(future.write and not future.done() for future in self._pending):
                    self._opening_cancelled.set()
                for future in self._pending:
                    future.request_cancel()
                self._queue.put(None)
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _dispose(self):
        if self._store is not None:
            self._store.connection.set_authorizer(None)
            if self._store.connection.in_transaction:
                self._store.connection.rollback()
            from parsetrail.core.v2_profile_imports import close_imports

            close_imports(self._store)
            self._store.__exit__(None, None, None)
            self._store = None
        self._admitted = False

    def _admit(self, cancelled=lambda: False):
        self._dispose()
        if cancelled():
            raise ProfileCommandCancelled("profile_admission_cancelled")
        instance = _file_instance(self.profile)
        store = self._factory(self.profile)
        self._store = store
        before = store.connection.execute("PRAGMA data_version").fetchone()[0]
        store.connection.set_progress_handler(lambda: int(cancelled()), 1000)
        try:
            store.audit_profile(cancelled=cancelled)
        finally:
            store.connection.set_progress_handler(None, 0)
        if store.connection.in_transaction:
            raise ProfileServiceError("profile_audit_transaction_leaked")
        after = store.connection.execute("PRAGMA data_version").fetchone()[0]
        if cancelled():
            raise ProfileCommandCancelled("profile_admission_cancelled")
        if before != after or instance != _file_instance(self.profile):
            raise ProfileServiceError("profile_changed_during_admission")
        self._instance, self._version = instance, after
        self._preferences_sha256 = _preferences(self.preferences_path)
        self._generation += 1
        self._admitted = True
        return self._token()

    def _token(self):
        return ProfileToken(
            self._store.profile_identity(),
            self._instance,
            self._session_id,
            self._generation,
            self._store.profile_revision(),
            self._preferences_sha256,
        )

    def _ensure_admitted(self, cancelled):
        if (
            not self._admitted
            or self._instance != _file_instance(self.profile)
            or self._store.connection.execute("PRAGMA data_version").fetchone()[0] != self._version
        ):
            self._admit(cancelled)
        preferences = _preferences(self.preferences_path)
        if preferences != self._preferences_sha256:
            self._preferences_sha256 = preferences
            self._generation += 1

    def _authorizer(self, operation):
        def authorize(action, arg1, arg2, _database, _trigger):
            if action == sqlite3.SQLITE_TRANSACTION or action in _DDL_ACTIONS:
                return sqlite3.SQLITE_DENY
            if not operation.write and action in _DML_ACTIONS:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_PRAGMA and str(arg1).lower() not in _READ_PRAGMAS:
                return sqlite3.SQLITE_DENY
            if (
                not operation.evidence_access
                and action == sqlite3.SQLITE_READ
                and arg1 in {"Sources", "Definitions", "EvidenceSnapshots"}
                and arg2 == "content"
            ):
                return sqlite3.SQLITE_DENY
            if (
                not operation.evidence_access
                and action == sqlite3.SQLITE_READ
                and arg1 == "JournalEntries"
                and arg2 == "payload"
                and _trigger != "materialize_journal_entry"
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        return authorize

    def _execute(self, request):
        operation = self._operations[request.name]
        cancelled = (lambda: False) if operation.write else request.future.cancellation.is_set
        if cancelled():
            raise ProfileCommandCancelled("profile_command_cancelled")
        self._ensure_admitted(cancelled)
        connection = self._store.connection
        connection.execute("BEGIN IMMEDIATE" if operation.write else "BEGIN")
        uncertain_error = None
        reconciled_current = True
        receipt_proof = None
        authorization = self._preferences_sha256
        try:
            # Pin the snapshot before checking its identity/version. A normal
            # outside commit between admission and BEGIN cannot authorize work.
            token = self._token()
            if (
                self._instance != _file_instance(self.profile)
                or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
            ):
                raise ProfileServiceError("profile_snapshot_not_admitted")
            if request.expected is not None and request.expected != token:
                raise ProfileServiceError("profile_command_stale")
            if operation.write:
                _assert_authorization_preferences(request.arguments, self._preferences_sha256)
            connection.set_authorizer(self._authorizer(operation))
            connection.set_progress_handler(lambda: int(cancelled()), 1000)
            try:
                from parsetrail.core.v2_transactions import command_transaction

                with command_transaction(
                    connection, write=operation.write, authorization_generation=self._preferences_sha256
                ):
                    value = _data(
                        operation.handler(self._store, request.arguments, cancelled),
                        evidence_access=operation.evidence_access,
                    )
            finally:
                connection.set_authorizer(None)
                connection.set_progress_handler(None, 0)
            if not connection.in_transaction:
                raise ProfileCommitUncertain("profile_command_lost_transaction")
            if cancelled():
                raise ProfileCommandCancelled("profile_command_cancelled")
            if _preferences(self.preferences_path) != self._preferences_sha256:
                raise ProfileServiceError("profile_preferences_changed")
            token = self._token()
            if operation.write:
                if (
                    self._instance != _file_instance(self.profile)
                    or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
                ):
                    raise ProfileServiceError("profile_changed_before_commit")
                receipt_id = operation.receipt_id(request.arguments, value) if operation.receipt_id else None
                if receipt_id is not None:
                    receipt_row = connection.execute(
                        "SELECT request_sha256,result_sha256,authorization_generation,record_sha256 "
                        "FROM PostingRequestReceipts WHERE request_id=?",
                        (receipt_id,),
                    ).fetchone()
                    if receipt_row is not None:
                        receipt_proof = (self._store.profile_identity(), receipt_id, receipt_row)
                try:
                    connection.execute("COMMIT")
                except BaseException as exc:
                    if not connection.in_transaction:
                        uncertain_error = exc
                    else:
                        raise
            else:
                connection.execute("ROLLBACK")
        except BaseException:
            connection.set_authorizer(None)
            connection.set_progress_handler(None, 0)
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            # A refused read cannot mutate SQL. Keep its admitted generation
            # when the exact file/connection/preferences still agree; expected
            # domain refusals must not invalidate every sibling preparation.
            try:
                stable_read = (
                    not operation.write
                    and self._instance == _file_instance(self.profile)
                    and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
                    and _preferences(self.preferences_path) == self._preferences_sha256
                )
            except (OSError, sqlite3.Error):
                stable_read = False
            self._admitted = self._admitted and stable_read
            raise
        if uncertain_error is not None:
            # COMMIT may have succeeded before its acknowledgment was lost.
            # Reopen and independently audit before trusting the durable receipt;
            # never repeat a write to discover its outcome.
            self._admitted = False
            committed_token = token
            try:
                if receipt_proof is None:
                    raise ProfileCommitUncertain("profile_commit_uncertain")
                profile_id, receipt_id, original_receipt = receipt_proof
                self._admit()
                connection = self._store.connection
                connection.execute("BEGIN")
                try:
                    token = self._token()
                    receipt = connection.execute(
                        "SELECT request_sha256,result_sha256,authorization_generation,record_sha256 "
                        "FROM PostingRequestReceipts WHERE request_id=?",
                        (receipt_id,),
                    ).fetchone()
                    if (
                        receipt != original_receipt
                        or receipt[2] != authorization
                        or self._store.profile_identity() != profile_id
                        or self._instance != _file_instance(self.profile)
                        or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
                    ):
                        raise ProfileCommitUncertain("profile_commit_uncertain")

                    def freshness(item):
                        return item.profile_id, item.file_instance, item.revision, item.preferences_sha256

                    reconciled_current = freshness(token) == freshness(committed_token)
                    if not reconciled_current:
                        token = committed_token  # Historical saved acknowledgment, never a new view revision.
                finally:
                    connection.execute("ROLLBACK")
            except Exception:
                self._admitted = False
                raise ProfileCommitUncertain("profile_commit_uncertain") from uncertain_error
        try:
            current = (
                reconciled_current
                and self._instance == _file_instance(self.profile)
                and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
            )
        except OSError:
            current = False
        if not current:
            self._admitted = False
            if not operation.write:
                raise ProfileServiceError("profile_read_obsolete")
        publication_error = None
        if operation.write and current and self._publish is not None:
            try:
                self._publish(token, value)
            except Exception:
                self._admitted = False
                current, publication_error = False, "profile_memory_publication_failed"
        return ProfileOutcome(value, token, operation.write, current, publication_error)

    def _run(self):
        try:
            try:
                self.ready.set_result(self._admit(self._opening_cancelled.is_set))
            except Exception as exc:
                self._dispose()
                self.ready.set_exception(exc)
            while True:
                request = self._queue.get()
                if request is None:
                    break
                try:
                    if request.future.set_running_or_notify_cancel():
                        try:
                            request.future.set_result(self._execute(request))
                        except Exception as exc:
                            request.future.set_exception(exc)
                finally:
                    with self._lock:
                        self._pending.discard(request.future)
                    request = None
        finally:
            self._dispose()
