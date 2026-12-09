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
from dataclasses import asdict, dataclass, is_dataclass, replace
from datetime import date
from enum import Enum
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock, Thread, current_thread
from types import MappingProxyType
from uuid import uuid4

from parsetrail.core.command_serialization import command_field_descriptors
from parsetrail.core.preferences import Preferences, PreferencesPaths

_SCALAR_TYPES = frozenset((bool, int, str, bytes))
# One actor owns one on-demand page cache. Keep durability/spill policy intact.
_PROFILE_PAGE_CACHE_KIB = 32 * 1024


class ProfileServiceError(RuntimeError):
    pass


class ProfileCommandCancelled(ProfileServiceError):
    pass


class ProfileCommitUncertain(ProfileServiceError):
    """Reconcile the durable request receipt before retrying a financial write."""


class ProfileCheckpointRefused(ProfileServiceError):
    def __init__(self, reason):
        super().__init__("profile_optional_" + reason)
        self.reason = reason


@dataclass(frozen=True)
class AuthorizationState:
    cancelled: bool
    preferences: object
    profile_path: Path | None


class CancellationControl:
    """Owned checkpoint channel; only frozen caller observations cross it."""

    def __init__(self, cancellation, profile, preferences_paths, *, monitored):
        self.cancellation = cancellation
        self.profile, self.preferences_paths = profile, preferences_paths
        self.monitored = monitored
        self.activity = Event()
        self._requests = Queue()
        self._lock = Lock()
        self._waiting = set()
        self._closed = False
        self._instance = self._preferences = None
        self._refusals = {}

    def bind(self, instance):
        self._instance = instance

    def configure(self, preferences, *, changed, cancelled):
        self._preferences = _data(preferences)
        self._refusals = {
            "changed": _data(changed, evidence_access=True),
            "cancelled": _data(cancelled, evidence_access=True),
        }

    def refusal_value(self, reason):
        return self._refusals[reason]

    def _refuse(self, reason):
        raise ProfileCheckpointRefused(reason)

    def _check_owned_inputs(self):
        from parsetrail.core.preferences import load_preferences

        if self.cancellation.is_set() or self._closed:
            self._refuse("cancelled")
        if self._preferences is None or self.preferences_paths is None:
            self._refuse("changed")
        try:
            if (
                load_preferences(self.preferences_paths) != self._preferences
                or _file_instance(self.profile) != self._instance
            ):
                self._refuse("changed")
        except (OSError, ValueError):
            self._refuse("changed")

    def checkpoint(self):
        self._check_owned_inputs()
        if self.monitored:
            probe = Future()
            with self._lock:
                if self._closed:
                    self._refuse("cancelled")
                self._waiting.add(probe)
                self._requests.put(probe)
                self.activity.set()
            try:
                state = probe.result()
            finally:
                with self._lock:
                    self._waiting.discard(probe)
            if state.cancelled:
                self._refuse("cancelled")
            if state.preferences != self._preferences or state.profile_path != self.profile:
                self._refuse("changed")
        self._check_owned_inputs()

    def take_probe(self):
        try:
            return self._requests.get_nowait()
        except Empty:
            return None

    def respond(self, probe, state):
        if type(state) is not AuthorizationState or type(state.cancelled) is not bool:
            raise TypeError("profile_checkpoint_data_invalid")
        state = _data(state)
        with self._lock:
            if not probe.done():
                probe.set_result(state)

    def stop(self):
        with self._lock:
            self._closed = True
            for probe in self._waiting:
                if not probe.done():
                    probe.set_result(AuthorizationState(True, None, None))
            while self.take_probe() is not None:
                pass
            self.activity.set()

    def completed(self, _future):
        self.stop()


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
    presentation_change: tuple[tuple, tuple] | None = None


@dataclass(frozen=True)
class ProfileOperation:
    """A module-level data-only handler, registered before service startup."""

    handler: Callable
    write: bool = False
    evidence_access: bool = False
    evidence_input: bool = False
    receipt_id: Callable | None = None
    preferences: bool = False
    supports_checkpoints: bool = False


class CommandFuture(Future):
    def __init__(self, *, write: bool):
        super().__init__()
        self.write = write
        self.cancellation = Event()
        self.control = None

    def request_cancel(self):
        if self.write and self.control is None:
            return False
        if self.control is not None and self.done():
            return False
        self.cancellation.set()
        if self.control is not None:
            self.control.stop()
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
    authorization_preferences: tuple[str, ...]


@dataclass(frozen=True)
class _ReleaseImports:
    """Lifecycle control, not an admitted financial operation or SQL handler."""

    identities: tuple[str, ...]
    future: CommandFuture


def _data(value, *, evidence_access=False, authorization_preferences=None):
    """Reject widget/connection/callback captures and freeze ordinary containers."""
    if value is None or type(value) in _SCALAR_TYPES:
        return value
    if type(value) is float and math.isfinite(value):
        return value  # Geometry/chart presentation; money handlers require ints.
    if isinstance(value, (date, Path, Enum)):
        return value
    # These frozen scalar/location values are read from normalized SQL facts.
    # Full evidence is a result type only for explicit inspection operations.
    if type(value).__module__ == "parsetrail.core.data_catalog" and type(value).__name__ in {
        "CatalogAccountContext",
        "CatalogAccountProfile",
    }:
        return value
    if type(value).__module__ == "parsetrail.core.source_values" and type(value).__name__ in {
        "SourceValueProof",
        "SourceValueReviewAnnotation",
    }:
        for name in type(value).model_fields:
            _data(
                getattr(value, name),
                evidence_access=evidence_access,
                authorization_preferences=authorization_preferences,
            )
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
            "StructuredSpan",
        }
    ):
        for name in type(value).model_fields:
            _data(
                getattr(value, name),
                evidence_access=evidence_access,
                authorization_preferences=authorization_preferences,
            )
        return value
    if isinstance(value, (tuple, list)):
        copied = tuple(
            _data(item, evidence_access=evidence_access, authorization_preferences=authorization_preferences)
            for item in value
        )
        return value if type(value) is tuple and all(a is b for a, b in zip(value, copied, strict=True)) else copied
    if isinstance(value, (set, frozenset)):
        return frozenset(
            _data(item, evidence_access=evidence_access, authorization_preferences=authorization_preferences)
            for item in value
        )
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise TypeError("profile_command_mapping_keys")
        return MappingProxyType(
            {
                key: _data(item, evidence_access=evidence_access, authorization_preferences=authorization_preferences)
                for key, item in value.items()
            }
        )
    if is_dataclass(value) and value.__dataclass_params__.frozen:
        changed = {}
        for field in command_field_descriptors(type(value)):
            child = getattr(value, field.name)
            if child is None or type(child) in _SCALAR_TYPES:
                continue
            copied = _data(child, evidence_access=evidence_access, authorization_preferences=authorization_preferences)
            if copied is not child:
                if not field.init:
                    raise TypeError("profile_command_mutable_dataclass")
                changed[field.name] = copied
        result = replace(value, **changed) if changed else value
        if authorization_preferences is not None and isinstance(result, Preferences):
            # Collect only after every field passed the data boundary. A widget
            # in a malformed preference must never reach asdict/deepcopy.
            authorization_preferences.add(_preferences_digest(result))
        return result
    raise TypeError("profile_command_requires_data")


def _file_instance(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _confirmed_receipt_proof(connection, table, request_id):
    """Resolve one durable domain receipt across explicit historical formats."""
    if table == "AssetEventMutationReceipts":
        if not isinstance(request_id, str) or not request_id.startswith("asset-event:"):
            raise ProfileServiceError("profile_receipt_identity_invalid")
        try:
            digest = bytes.fromhex(request_id.removeprefix("asset-event:"))
        except ValueError:
            raise ProfileServiceError("profile_receipt_identity_invalid") from None
        row = connection.execute(
            "SELECT m.request_sha256,r.record_sha256,m.authorization_generation,r.revision_id "
            "FROM AssetEventMutationReceipts m JOIN AssetEventRevisions r ON r.revision_id=m.revision_id "
            "WHERE m.request_sha256=?",
            (digest,),
        ).fetchone()
        return (table, row) if row else None
    if table == "LoanResolutionReviews":
        rows = connection.execute(
            "SELECT request_sha256,preview_sha256,authorization_generation,record_sha256 "
            "FROM LoanResolutionReviews WHERE request_id=?",
            (request_id,),
        ).fetchall()
        if len(rows) > 1:
            raise ProfileServiceError("profile_receipt_identity_conflict")
        return (table, rows[0]) if rows else None
    if table in {"CompactPostingReceipts", "PostingRequestReceipts"}:
        tables = ("CompactPostingReceipts", "PostingRequestReceipts")
    elif table in {"TagMutationReceipts", "ResolutionChangeReceipts"}:
        tables = (table,)
    else:
        raise ProfileServiceError("profile_receipt_table_invalid")
    rows = connection.execute(
        " UNION ALL ".join(
            f"SELECT '{name}',request_sha256,result_sha256,authorization_generation,record_sha256 FROM {name} WHERE request_id=?"
            for name in tables
        ),
        (request_id,) * len(tables),
    ).fetchall()
    if len(rows) > 1:
        raise ProfileServiceError("profile_receipt_identity_conflict")
    return (rows[0][0], rows[0][1:]) if rows else None


def _presentation_file_hint(profile):
    """Physical presentation-refresh hint, never admission/write authority."""
    result = []
    for path in (profile, profile.with_name(profile.name + "-wal")):
        try:
            info = path.stat()
            result.append((info.st_size, info.st_mtime_ns, info.st_ino))
        except OSError:
            result.append(None)
    return tuple(result)


def _assert_authorization_preferences(value, fingerprint):
    """A fresh service token cannot authorize a preview carrying older consent."""
    if isinstance(value, Preferences):
        actual = hashlib.sha256(json.dumps(asdict(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if actual != fingerprint:
            raise ProfileServiceError("profile_authorization_preferences_stale")
    elif is_dataclass(value):
        for field in command_field_descriptors(type(value)):
            _assert_authorization_preferences(getattr(value, field.name), fingerprint)
    elif isinstance(value, Mapping):
        for child in value.values():
            _assert_authorization_preferences(child, fingerprint)
    elif isinstance(value, (tuple, list, set, frozenset)):
        for child in value:
            _assert_authorization_preferences(child, fingerprint)


def _preferences_digest(value):
    return hashlib.sha256(json.dumps(asdict(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _preferences(path):
    from parsetrail.core.preferences import Preferences, load_preferences

    value = load_preferences(path) if path is not None else Preferences()
    return _preferences_digest(value)


_PREFERENCES_LOCKS = {}
_PREFERENCES_LOCK_GUARD = Lock()


def _preferences_lock(path):
    with _PREFERENCES_LOCK_GUARD:
        return _PREFERENCES_LOCKS.setdefault(path, Lock())


def _open_store(path, *, cancelled=None):
    from parsetrail.core.profile_store import ProfileStore

    return ProfileStore.open(path, audit=False, cancelled=cancelled)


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
        preferences_paths: PreferencesPaths | None = None,
        store_factory=_open_store,
        publish: Callable | None = None,
    ):
        self.profile = Path(profile).resolve()
        self.preferences_paths = preferences_paths.resolved() if preferences_paths is not None else None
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
        self._presentation_chain = None
        self.ready = Future()
        self._thread = Thread(target=self._run, name="ParseTrail profile service", daemon=False)
        self._thread.start()

    def submit(self, name, arguments=None, *, expected=None, checkpoint_monitor=False):
        if name not in self._operations:
            raise ProfileServiceError("profile_operation_unavailable")
        operation = self._operations[name]
        if type(checkpoint_monitor) is not bool or checkpoint_monitor and not operation.supports_checkpoints:
            raise ProfileServiceError("profile_checkpoint_operation_unavailable")
        future = CommandFuture(write=operation.write)
        if operation.supports_checkpoints:
            future.control = CancellationControl(
                future.cancellation, self.profile, self.preferences_paths, monitored=checkpoint_monitor
            )
            future.add_done_callback(future.control.completed)
        consent = set()
        frozen = _data(arguments, evidence_access=operation.evidence_input, authorization_preferences=consent)
        request = _Request(name, frozen, expected, future, tuple(sorted(consent)))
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
                if not any(future.write and future.control is None and not future.done() for future in self._pending):
                    self._opening_cancelled.set()
                for future in self._pending:
                    future.request_cancel()
                    if future.control is not None:
                        future.control.stop()
                self._queue.put(None)
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def release_imports(self, identities):
        """Join preparation resources even if admission/preferences now refuse.

        The caller keeps directory guards until this synchronous control returns.
        A closing actor is joined instead; a borrowed open actor remains open.
        """
        if type(identities) is not tuple or any(type(identity) is not str for identity in identities):
            raise TypeError("import_cleanup_identity_invalid")
        if current_thread() is self._thread:
            raise ProfileServiceError("import_cleanup_cannot_wait_on_own_actor")
        with self._lock:
            closed = self._closed
            if not closed:
                future = CommandFuture(write=False)
                self._pending.add(future)
                self._queue.put(_ReleaseImports(identities, future))
        if closed:
            self._thread.join()
        else:
            future.result()

    def _dispose(self):
        if self._store is not None:
            self._store.connection.set_authorizer(None)
            if self._store.connection.in_transaction:
                self._store.connection.rollback()
            from parsetrail.core.profile_imports import close_imports

            close_imports(self._store)
            self._store.__exit__(None, None, None)
            self._store = None
        self._admitted = False

    def _admit(self, cancelled=lambda: False, *, startup=False):
        from parsetrail.core.preferences import load_preferences_snapshot, preferences_file_fingerprint

        self._presentation_chain = None
        self._dispose()
        if cancelled():
            raise ProfileCommandCancelled("profile_admission_cancelled")
        preferences = load_preferences_snapshot(self.preferences_paths) if self.preferences_paths is not None else None
        full_audit = not startup or preferences is None or preferences.preferences.full_startup_audit
        instance = _file_instance(self.profile)
        store = (
            _open_store(self.profile, cancelled=cancelled)
            if self._factory is _open_store
            else self._factory(self.profile)
        )
        self._store = store
        store.connection.execute(f"PRAGMA cache_size=-{_PROFILE_PAGE_CACHE_KIB}")
        before = store.connection.execute("PRAGMA data_version").fetchone()[0]
        store.connection.set_progress_handler(lambda: int(cancelled()), 1000)
        try:
            if full_audit:
                store.audit_profile(cancelled=cancelled)
            else:
                store.check_profile_structure(cancelled=cancelled)
        finally:
            store.connection.set_progress_handler(None, 0)
        if store.connection.in_transaction:
            raise ProfileServiceError("profile_audit_transaction_leaked")
        after = store.connection.execute("PRAGMA data_version").fetchone()[0]
        if cancelled():
            raise ProfileCommandCancelled("profile_admission_cancelled")
        if before != after or instance != _file_instance(self.profile):
            raise ProfileServiceError("profile_changed_during_admission")
        if preferences is not None and (
            preferences_file_fingerprint(self.preferences_paths) != preferences.file_fingerprint
        ):
            raise ProfileServiceError("preferences_changed_during_admission")
        self._instance, self._version = instance, after
        self._preferences_sha256 = _preferences_digest(
            preferences.preferences if preferences is not None else Preferences()
        )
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
        from parsetrail.core.preferences import load_preferences

        if (
            not self._admitted
            or self._instance != _file_instance(self.profile)
            or self._store.connection.execute("PRAGMA data_version").fetchone()[0] != self._version
        ):
            self._admit(cancelled)
        preferences = load_preferences(self.preferences_paths) if self.preferences_paths is not None else Preferences()
        fingerprint = _preferences_digest(preferences)
        if fingerprint != self._preferences_sha256:
            self._preferences_sha256 = fingerprint
            self._generation += 1
        return preferences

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
                and arg1 in {"SourceOriginals", "Definitions"}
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

    def _execute_preferences(self, request, operation):
        """Serialize the separate preference file without a SQL write transaction."""
        from parsetrail.core.preferences import (
            PreferencesContext,
            PreferencesSnapshot,
            load_preferences_snapshot,
            preferences_bytes,
            preferences_file_fingerprint,
            preferences_target_fingerprint,
            save_preferences,
        )

        if self.preferences_paths is None:
            raise ProfileServiceError("profile_service_preferences_paths_required")
        cancelled = (lambda: False) if operation.write else request.future.cancellation.is_set
        with _preferences_lock(self.preferences_paths):
            if cancelled():
                raise ProfileCommandCancelled("profile_command_cancelled")
            self._ensure_admitted(cancelled)
            connection = self._store.connection
            if connection.in_transaction:
                raise ProfileServiceError("preferences_transaction_unavailable")

            def profile_current():
                try:
                    return (
                        self._instance == _file_instance(self.profile)
                        and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
                    )
                except (OSError, sqlite3.Error):
                    return False

            def remember(preferences):
                fingerprint = _preferences_digest(preferences)
                if fingerprint != self._preferences_sha256:
                    self._preferences_sha256 = fingerprint
                    self._generation += 1

            if not profile_current():
                self._admitted = False
                raise ProfileServiceError("profile_snapshot_not_admitted")
            snapshot = load_preferences_snapshot(self.preferences_paths)
            remember(snapshot.preferences)
            if operation.write and request.expected is not None and request.expected != self._token():
                raise ProfileServiceError("profile_command_stale")
            identity = hashlib.sha256(self._store.profile_identity().encode()).hexdigest()
            if getattr(request.arguments, "kind", None) == "introduction":
                has_sources = bool(connection.execute("SELECT EXISTS(SELECT 1 FROM Sources)").fetchone()[0])
                snapshot = replace(
                    snapshot,
                    introduction_needed=identity not in snapshot.preferences.import_intro_profiles and not has_sources,
                )
            if (
                operation.write
                and getattr(request.arguments, "expected_file_fingerprint", None) != snapshot.file_fingerprint
            ):
                raise ProfileServiceError("preferences_file_changed")
            value = _data(operation.handler(PreferencesContext(snapshot, identity), request.arguments, cancelled))
            if not operation.write:
                if cancelled():
                    raise ProfileCommandCancelled("profile_command_cancelled")
                if not profile_current():
                    self._admitted = False
                    raise ProfileServiceError("profile_read_obsolete")
                if preferences_file_fingerprint(self.preferences_paths) != snapshot.file_fingerprint:
                    raise ProfileServiceError("preferences_file_changed")
                return ProfileOutcome(value, self._token())
            # The handler only computes validated data. Only this queue boundary
            # can publish it, against the exact file observed by the caller.
            preferences_bytes(value)
            if not profile_current():
                self._admitted = False
                raise ProfileServiceError("profile_snapshot_not_admitted")
            if value == snapshot.preferences:
                if preferences_file_fingerprint(self.preferences_paths) != snapshot.file_fingerprint:
                    raise ProfileServiceError("preferences_file_changed")
                return ProfileOutcome(PreferencesSnapshot(value, snapshot.file_fingerprint), self._token())
            target_fingerprint = preferences_target_fingerprint(self.preferences_paths, value)
            saved, save_error = False, None
            try:
                save_preferences(self.preferences_paths, value, expected_fingerprint=snapshot.file_fingerprint)
                saved = True
            except Exception as exc:
                save_error = exc
            try:
                latest = load_preferences_snapshot(self.preferences_paths)
            except (OSError, ValueError):
                latest = None
            if not saved:
                if getattr(save_error, "publication_attempted", None) is False:
                    raise save_error
                if latest is not None and latest.file_fingerprint == target_fingerprint:
                    saved = True  # Atomic replacement succeeded before its acknowledgment failed.
                elif latest is not None and latest.file_fingerprint == snapshot.file_fingerprint:
                    raise save_error
                else:
                    raise ProfileServiceError(
                        "preferences_save_unconfirmed; reload settings before retrying"
                    ) from save_error
            remember(value)
            saved_token = self._token()
            result = PreferencesSnapshot(value, target_fingerprint)
            current = latest is not None and latest.file_fingerprint == target_fingerprint
            if latest is not None:
                remember(latest.preferences)
            if not profile_current():
                self._admitted = False
                current = False
            publication_error = "preferences_save_acknowledgment_failed" if save_error is not None else None
            if not current:
                publication_error = "preferences_saved_current_settings_unavailable"
            elif self._publish is not None:
                try:
                    self._publish(saved_token, result)
                except Exception:
                    current, publication_error = False, "preferences_memory_publication_failed"
            if current:
                try:
                    latest = load_preferences_snapshot(self.preferences_paths)
                    if latest.file_fingerprint != target_fingerprint:
                        remember(latest.preferences)
                        current, publication_error = False, "preferences_saved_current_settings_changed"
                except (OSError, ValueError):
                    current, publication_error = False, "preferences_saved_current_settings_unavailable"
            if not profile_current():
                self._admitted = False
                current, publication_error = False, "preferences_saved_profile_changed"
            return ProfileOutcome(result, saved_token, True, current, publication_error)

    def _execute(self, request):
        operation = self._operations[request.name]
        if operation.preferences:
            if operation.write:
                self._presentation_chain = None
            return self._execute_preferences(request, operation)
        from parsetrail.core.profile_commands import StoreCommand, write_store

        presentation_write = (
            operation.write
            and operation.handler is write_store
            and type(request.arguments) is StoreCommand
            and request.arguments.method == "patch_review_presentation"
        )
        if operation.write and not presentation_write:
            self._presentation_chain = None
        control = request.future.control
        cancelled = (lambda: False) if operation.write and control is None else request.future.cancellation.is_set
        if cancelled():
            raise ProfileCommandCancelled("profile_command_cancelled")
        if control is not None and not self._admitted and request.future.cancellation.is_set():
            raise ProfileCommandCancelled("profile_command_cancelled")
        admitted_preferences = self._ensure_admitted(cancelled)
        if control is not None:
            control.bind(self._instance)
        connection = self._store.connection
        connection.execute("BEGIN IMMEDIATE" if operation.write else "BEGIN")
        uncertain_error = None
        reconciled_current = True
        receipt_proof = None
        authorization = self._preferences_sha256
        presentation_rejection_basis = None
        presentation_before_hint = None
        try:
            # Pin the snapshot before checking its identity/version. A normal
            # outside commit between admission and BEGIN cannot authorize work.
            token = self._token()
            if (
                self._instance != _file_instance(self.profile)
                or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
            ):
                raise ProfileServiceError("profile_snapshot_not_admitted")
            if presentation_write:
                # Capture the verified current authority before rejecting an old
                # caller token. A refused no-op must not revoke a newer valid
                # financial preparation. Rollback retention still rechecks this
                # token, tag revision, file/data_version and preferences below.
                presentation_rejection_basis = (
                    token,
                    connection.execute("SELECT revision FROM TagState WHERE singleton=1").fetchone(),
                )
            # Display CAS has its own revision domain. A trusted owned
            # financial write may advance revision without changing its scope.
            # Keep file/session/generation/preferences checks exact; external
            # changes and readmission still invalidate the captured scope.
            presentation_scope_current = (
                presentation_write
                and type(request.expected) is ProfileToken
                and replace(request.expected, revision=token.revision) == token
            )
            if request.expected is not None and request.expected != token and not presentation_scope_current:
                raise ProfileServiceError("profile_command_stale")
            if presentation_write:
                presentation_before_hint = _presentation_file_hint(self.profile)
            if operation.write:
                # The immutable payload was traversed at submit. Its consent
                # digests were collected in that same traversal, never supplied
                # by the caller. Check them against this locked current state.
                if any(item != self._preferences_sha256 for item in request.authorization_preferences):
                    raise ProfileServiceError("profile_authorization_preferences_stale")
            connection.set_authorizer(self._authorizer(operation))
            connection.set_progress_handler(lambda: int(cancelled()), 1000)
            try:
                from parsetrail.core.read_certificates import certified_read_scope
                from parsetrail.core.transactions import command_transaction

                with (
                    command_transaction(
                        connection,
                        write=operation.write,
                        authorization_generation=self._preferences_sha256,
                        preferences=admitted_preferences,
                    ),
                    certified_read_scope(connection, None if operation.write else (token, connection.total_changes)),
                ):
                    value = _data(
                        operation.handler(
                            self._store, request.arguments, control if control is not None else cancelled
                        ),
                        evidence_access=operation.evidence_access,
                    )
            finally:
                connection.set_authorizer(None)
                connection.set_progress_handler(None, 0)
            if not connection.in_transaction:
                raise ProfileCommitUncertain("profile_command_lost_transaction")
            if cancelled():
                raise ProfileCommandCancelled("profile_command_cancelled")
            if control is not None:
                control._check_owned_inputs()
            elif _preferences(self.preferences_paths) != self._preferences_sha256:
                raise ProfileServiceError("profile_preferences_changed")
            token = self._token()
            if operation.write:
                if (
                    self._instance != _file_instance(self.profile)
                    or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
                ):
                    raise ProfileServiceError("profile_changed_before_commit")
                receipt_id = operation.receipt_id(request.arguments, value) if operation.receipt_id else None
                from parsetrail.core.profile_commands import confirmed_receipt_table

                receipt_table = confirmed_receipt_table(request.arguments)
                if receipt_id is not None:
                    proof = _confirmed_receipt_proof(connection, receipt_table, receipt_id)
                    if proof is not None:
                        receipt_table, receipt_row = proof
                        receipt_proof = (self._store.profile_identity(), receipt_id, receipt_table, receipt_row)
                try:
                    if control is not None:
                        control.checkpoint()
                    connection.execute("COMMIT")
                except BaseException as exc:
                    if not connection.in_transaction:
                        uncertain_error = exc
                    else:
                        raise
            else:
                connection.execute("ROLLBACK")
        except BaseException as error:
            connection.set_authorizer(None)
            connection.set_progress_handler(None, 0)
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            optional_interrupted = (
                control is not None
                and request.future.cancellation.is_set()
                and (
                    isinstance(error, ProfileCommandCancelled)
                    or isinstance(error, sqlite3.OperationalError)
                    and getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT
                )
            )
            if control is not None and (isinstance(error, ProfileCheckpointRefused) or optional_interrupted):
                reason = error.reason if isinstance(error, ProfileCheckpointRefused) else "cancelled"
                self._store._invalidate_rollback_caches()
                current = False
                try:
                    current = (
                        self._instance == _file_instance(self.profile)
                        and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
                    )
                    preferences = _preferences(self.preferences_paths)
                    if current and preferences != self._preferences_sha256:
                        self._preferences_sha256 = preferences
                        self._generation += 1
                except (OSError, ValueError, sqlite3.Error):
                    current = False
                self._admitted = self._admitted and current
                return ProfileOutcome(
                    _data(control.refusal_value(reason), evidence_access=operation.evidence_access),
                    self._token() if current else token,
                    False,
                    current,
                )
            # Refused reads and verified rolled-back presentation patches leave
            # financial/tag authority intact. Retain admission only while the
            # exact file, connection, preferences and authority still agree.
            try:
                stable_presentation_rejection = (
                    presentation_write
                    and presentation_rejection_basis is not None
                    and not connection.in_transaction
                    and self._token() == presentation_rejection_basis[0]
                    and connection.execute("SELECT revision FROM TagState WHERE singleton=1").fetchone()
                    == presentation_rejection_basis[1]
                )
                stable_read = (
                    (not operation.write or stable_presentation_rejection)
                    and self._instance == _file_instance(self.profile)
                    and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
                    and _preferences(self.preferences_paths) == self._preferences_sha256
                )
            except (OSError, ValueError, sqlite3.Error):
                stable_read = False
            if stable_read and presentation_write:
                self._store._invalidate_rollback_caches()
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
                profile_id, receipt_id, receipt_table, original_receipt = receipt_proof
                self._admit()
                connection = self._store.connection
                connection.execute("BEGIN")
                try:
                    token = self._token()
                    proof = _confirmed_receipt_proof(connection, receipt_table, receipt_id)
                    receipt = proof[1] if proof is not None else None
                    if (
                        proof is None
                        or proof[0] != receipt_table
                        or receipt != original_receipt
                        or receipt[2] != authorization
                        or self._store.profile_identity() != profile_id
                        or self._instance != _file_instance(self.profile)
                        or connection.execute("PRAGMA data_version").fetchone()[0] != self._version
                    ):
                        raise ProfileCommitUncertain("profile_commit_uncertain")

                    def freshness(item):
                        return item.profile_id, item.file_instance, item.revision, item.preferences_sha256

                    reconciled_current = freshness(token) == freshness(committed_token)
                    if receipt_table == "TagMutationReceipts":
                        from parsetrail.core.transaction_tags import basis as tag_basis

                        # Financial revisions deliberately ignore annotations.
                        # A receipt confirms the save, not a later tag snapshot.
                        reconciled_current = reconciled_current and value.snapshot.basis_sha256 == tag_basis(
                            self._store
                        )
                    if not reconciled_current:
                        token = committed_token  # Historical saved acknowledgment, never a new view revision.
                finally:
                    connection.execute("ROLLBACK")
            except Exception:
                self._admitted = False
                raise ProfileCommitUncertain("profile_commit_uncertain") from uncertain_error

        def profile_current():
            try:
                return (
                    self._instance == _file_instance(self.profile)
                    and connection.execute("PRAGMA data_version").fetchone()[0] == self._version
                )
            except (OSError, sqlite3.Error):
                return False

        def preferences_current():
            try:
                return _preferences(self.preferences_paths) == authorization
            except (OSError, ValueError):
                return False

        profile_is_current, preferences_are_current = profile_current(), preferences_current()
        current = reconciled_current and profile_is_current and preferences_are_current
        if not current:
            if not profile_is_current or not reconciled_current:
                self._admitted = False
            if not operation.write:
                raise ProfileServiceError("profile_read_obsolete")
        publication_error = (
            "profile_preferences_changed_after_commit" if operation.write and not preferences_are_current else None
        )
        if operation.write and current and self._publish is not None:
            try:
                self._publish(token, value)
            except Exception:
                self._admitted = False
                current, publication_error = False, "profile_memory_publication_failed"
        presentation_change = None
        presentation_chain = None
        if current and presentation_write and uncertain_error is None and presentation_before_hint is not None:
            try:
                after_hint = _presentation_file_hint(self.profile)
                unchanged_authority = (
                    self._token() == presentation_rejection_basis[0]
                    and connection.execute("SELECT revision FROM TagState WHERE singleton=1").fetchone()
                    == presentation_rejection_basis[1]
                )
                if unchanged_authority and presentation_before_hint[0] is not None and after_hint[0] is not None:
                    previous = self._presentation_chain
                    if previous is not None and previous[1:] == (
                        presentation_before_hint,
                        presentation_rejection_basis,
                    ):
                        first_hint = previous[0]
                    else:
                        first_hint = presentation_before_hint
                    presentation_chain = (first_hint, after_hint, presentation_rejection_basis)
                    if presentation_before_hint != after_hint:
                        presentation_change = (first_hint, after_hint)
            except (OSError, ValueError, sqlite3.Error):
                # The style commit is known saved; a failed proof recheck only
                # makes its frozen result obsolete and requires reconciliation.
                self._admitted = False
                current, publication_error = False, "profile_changed_after_commit"
        # Stat capture precedes the final real file/version/preferences checks.
        # Outside changes during capture cannot be labelled presentation-only.
        if current:
            profile_is_current, preferences_are_current = profile_current(), preferences_current()
            if not profile_is_current or not preferences_are_current:
                if not profile_is_current:
                    self._admitted = False
                current = False
                publication_error = (
                    "profile_preferences_changed_after_commit"
                    if not preferences_are_current
                    else "profile_changed_after_commit"
                )
                if not operation.write:
                    raise ProfileServiceError("profile_read_obsolete")
        if presentation_write:
            self._presentation_chain = presentation_chain if current else None
        return ProfileOutcome(
            value, token, operation.write, current, publication_error, presentation_change if current else None
        )

    def _run(self):
        try:
            try:
                self.ready.set_result(self._admit(self._opening_cancelled.is_set, startup=True))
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
                            if type(request) is _ReleaseImports:
                                from parsetrail.core.profile_imports import close_imports

                                batch = getattr(self._store, "_import_batch", None)
                                if batch is not None and batch.id in request.identities:
                                    close_imports(self._store)
                                request.future.set_result(None)
                            else:
                                request.future.set_result(self._execute(request))
                        except Exception as exc:
                            request.future.set_exception(exc)
                finally:
                    with self._lock:
                        self._pending.discard(request.future)
                    request = None
        finally:
            self._dispose()
