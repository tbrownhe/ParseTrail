"""Explicit, transaction-owned forward migrations for admitted ParseTrail profiles only.

The immutable baseline fingerprint is independent of the current store metadata.
No legacy environment, configured database path, reset or downgrade is used here.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

VERSION_TABLE = "v2_alembic_version"
BASELINE_REVISION = "v2_0034"
MIGRATIONS_PATH = Path(__file__).with_name("migrations")
_ALEMBIC_ENV_LOCK = Lock()
_VERSION_SQL = (
    "CREATE TABLE v2_alembic_version ( version_num VARCHAR(32) NOT NULL, "
    "CONSTRAINT v2_alembic_version_pkc PRIMARY KEY (version_num) )"
)


@dataclass(frozen=True)
class SchemaRevision:
    revision: str
    schema_version: int
    schema_sha256: str


HISTORICAL_BASELINE_0033 = SchemaRevision(
    "v2_0033", 33, "5397334a27a3526754e776bb9091f3d68fe298c42ec83b1e7d77bcc6c2e10271"
)
BASELINE = SchemaRevision(BASELINE_REVISION, 34, "d7fd87c42455f9cf97ea6f60740744fc58cec43af90b014ad91fe397d6519993")
# Every future revision supplies its independently reviewed exact target schema.
# Preserve BASELINE and append revisions; never derive it from changing HEAD DDL.
REVISIONS = (
    BASELINE,
    SchemaRevision("v2_0035", 35, "0dae7abc4e5769f57dd2561b9ce756fe751db36fd755d95a67de9d5fd02975b4"),
    SchemaRevision("v2_0036", 36, "5d8e1aef8ababf342a5db376c934dacaf8b291d5627a31da0ccdfbbdc8f2a7b8"),
    SchemaRevision("v2_0037", 37, "49e2ec5229f177c55f9e66a13575306bab76af74bc304c019caaf1fdbf922e83"),
    SchemaRevision("v2_0038", 38, "2280ce4c0fa1d7e46365ecf710c64527dea53a38fdd6f22b507ad99352e937f3"),
    SchemaRevision("v2_0039", 39, "39e64a1404f59ec6421b892a7617f42077a26a7a68ed8611faf631c45fb506b9"),
    SchemaRevision("v2_0040", 40, "5697dc243f7a8da1eb55d11748cf386015be8c794d5026eefc76e549ee972ac1"),
    SchemaRevision("v2_0041", 41, "cbee1b8f6304e2e5ac6bd7abb08050b038ee5d92683e6078da682b8723c2eeba"),
    SchemaRevision("v2_0042", 42, "10254c3f7d1b0125dd1998257a7bdcd73c9f518ae64330aafe291ae21de1bf14"),
    SchemaRevision("v2_0043", 43, "b754d99472696d4e98b203d994d6249810eb755b1e31796c1d0450d96b3e59bd"),
    SchemaRevision("v2_0044", 44, "6132193e03a9843bce17fc04399b2cc5e03d3a63deb29c267bb9eb0c1b0e8b17"),
    SchemaRevision("v2_0045", 45, "600b9c7a0430948e324377cb81f573683c8714fb479e508ff477c5b5f9efed5b"),
    SchemaRevision("v2_0046", 46, "7b6ec734d4df742c640ff39e2a33f548ff51c75dbf0194de8065afb1bd148e28"),
    SchemaRevision("v2_0047", 47, "ca9ec4ec2ab7e11b981fe7b493b802a15b1e79f1db452d40e778993f5ebd8980"),
    SchemaRevision("v2_0048", 48, "c1d0b68cea329fbc1b1b0bb854825ffc935bf7cd14fe9294d79bda49bf63390b"),
    SchemaRevision("v2_0049", 49, "8198ab18e035b4932cbfdee0d50737afd7f1ea02411fa96f6c7e6b65c9dc9448"),
    SchemaRevision("v2_0050", 50, "ac74398bc0b40acd3b80eb18a41fd5c4ce8d658da0f61aab47f43c556cf9b105"),
    SchemaRevision("v2_0051", 51, "9240ade7a99aa41338cb1e7105f2fdd42ec9ce210558893c0b544546acbeff75"),
)


@dataclass(frozen=True)
class _CreatedProfileProof:
    identity: tuple[int, int]
    rows: dict


def _check_created_schema(connection):
    head = REVISIONS[-1]
    if (
        connection.execute("PRAGMA application_id").fetchone() != (0x50543230,)
        or connection.execute("PRAGMA user_version").fetchone() != (head.schema_version,)
        or connection.execute("SELECT 1 FROM sqlite_master WHERE name=?", (VERSION_TABLE,)).fetchone() is not None
        or schema_fingerprint(connection) != head.schema_sha256
    ):
        raise _error("profile_schema_mismatch")


def capture_created_profile(connection, path, identity):
    """Private trusted-new-file handoff; never an existing-profile admission API."""
    if identity != _file_identity(path):
        raise _error("profile_changed_during_creation")
    _check_created_schema(connection)
    return _CreatedProfileProof(identity, _protected_rows(connection))


def initialize_created_profile(path, proof):
    if type(proof) is not _CreatedProfileProof:
        raise _error("profile_creation_proof_invalid")
    return upgrade_profile(path, _created=proof)


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def schema_fingerprint(connection):
    rows = connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE name NOT GLOB 'sqlite_*' AND name<>? ORDER BY type,name",
        (VERSION_TABLE,),
    ).fetchall()
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def inspect_revision(connection):
    """Validate exact known schema and metadata, without mutating the profile."""
    if connection.execute("PRAGMA application_id").fetchone() != (0x50543230,):
        raise _error("unsupported_profile_format")
    table = connection.execute("SELECT type,sql FROM sqlite_master WHERE name=?", (VERSION_TABLE,)).fetchone()
    if table is None:
        expected, revision = BASELINE, None
    else:
        if table[0] != "table" or " ".join(table[1].split()) != _VERSION_SQL:
            raise _error("profile_migration_metadata_invalid")
        rows = connection.execute(f"SELECT version_num FROM {VERSION_TABLE}").fetchall()
        if len(rows) != 1 or type(rows[0][0]) is not str:
            raise _error("profile_migration_metadata_invalid")
        revision = rows[0][0]
        expected = next((item for item in REVISIONS if item.revision == revision), None)
        if expected is None:
            raise _error("unsupported_profile_revision")
    if connection.execute("PRAGMA user_version").fetchone() != (expected.schema_version,):
        raise _error("unsupported_profile_format")
    if schema_fingerprint(connection) != expected.schema_sha256:
        raise _error("profile_schema_mismatch")
    return revision


def require_current(connection, *, allow_unstamped=False):
    revision = inspect_revision(connection)
    if revision != REVISIONS[-1].revision and not (allow_unstamped and revision is None and len(REVISIONS) == 1):
        raise _error("profile_upgrade_required")
    return revision


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _row_digest(connection, table, columns, keys):
    selected = ",".join(map(_quote, columns))
    ordered = ",".join(map(_quote, keys or columns))
    return _rows_digest(connection.execute(f"SELECT {selected} FROM {_quote(table)} ORDER BY {ordered}"))


def _rows_digest(rows):
    digest, count = hashlib.sha256(), 0
    for row in rows:
        count += 1
        for value in row:
            tag = type(value).__name__.encode()
            raw = value if type(value) is bytes else str(value).encode()
            digest.update(tag + b":" + str(len(raw)).encode() + b":" + raw)
    return count, digest.hexdigest()


def _protected_rows(connection):
    protected = {}
    for (table,) in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*' AND name<>? ORDER BY name",
        (VERSION_TABLE,),
    ):
        info = connection.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
        columns = tuple(row[1] for row in info)
        keys = tuple(row[1] for row in sorted(info, key=lambda row: row[5]) if row[5])
        protected[table] = columns, keys, _row_digest(connection, table, columns, keys)
    return protected


def _converted_rows(connection, table, columns, keys):
    """Only declared v38 transforms: reproduce every original value and type."""
    from parsetrail.core.storage_journals import stored_journal_payloads

    if table == "JournalEntryFacts":
        selected = ",".join("ev.key" if name == "event_id" else "f." + _quote(name) for name in columns)
        ordered = ",".join("f." + _quote(name) for name in keys)
        return connection.execute(
            f"SELECT {selected} FROM JournalEntryFacts f JOIN JournalEvents ev ON ev.event_id=f.event_id ORDER BY {ordered}"
        )
    if table == "JournalEntries":
        payloads = stored_journal_payloads(connection)
        removed, identity = "payload", "key"
    elif table in {"PendingTransferReviews", "UnresolvedTransferLegs"}:
        from parsetrail.core.storage_event_sides import canonical_movement_payloads

        payloads = canonical_movement_payloads(connection, table)
        removed, identity = "movement_payload", "revision_id" if table == "PendingTransferReviews" else "event_id"
    else:
        raise _error("profile_migration_conversion_invalid")
    retained = tuple(name for name in columns if name != removed)
    if len(retained) != len(columns) - 1:
        raise _error("profile_migration_conversion_invalid")
    selected, ordered = ",".join(map(_quote, retained)), ",".join(map(_quote, keys))
    rows = connection.execute(f"SELECT {selected} FROM {_quote(table)} ORDER BY {ordered}")

    def restored():
        for row in rows:
            values = dict(zip(retained, row, strict=True))
            values[removed] = payloads[values[identity]]
            yield tuple(values[name] for name in columns)

    return restored()


def _verify_protected_rows(connection, protected, *, conversions=frozenset()):
    for table, (columns, keys, expected) in protected.items():
        actual = (
            _rows_digest(_converted_rows(connection, table, columns, keys))
            if table in conversions
            else _row_digest(connection, table, columns, keys)
        )
        if actual != expected:
            raise _error("profile_migration_changed_existing_data")


def _file_identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _before_commit(_connection):
    """Final failure-injection seam, before the only commit owned by this runner."""


def _migration_authorizer(action, name, argument, _database, _trigger):
    if action in {sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and argument is not None:
        # Read-only PRAGMAs with an argument, such as table_info, stay available.
        if name.lower() not in {
            "table_info",
            "table_xinfo",
            "foreign_key_list",
            "index_list",
            "index_info",
            "index_xinfo",
        }:
            return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def upgrade_profile(path: Path, *, cancelled=None, _created=None):
    """Adopt/upgrade one explicit existing path, preserving all existing values.

    SQLAlchemy initializes BEFORE BEGIN IMMEDIATE. Its connection is owned only
    here, never borrowed from a store/service. Alembic cannot commit independently.
    """
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    from parsetrail.core.profile_store import ProfileStore, _check_format
    from parsetrail.core.storage_journals import configure_journal_connection

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise _error("profile_migration_cancelled")

    check_cancelled()
    path = path.resolve()
    if not path.is_file():
        raise _error("profile_missing")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)) as probe:
        probe.execute("PRAGMA query_only=ON")
        if _created is None:
            _check_format(probe, full=False)
        else:
            _check_created_schema(probe)
    check_cancelled()
    identity = _file_identity(path) if _created is None else _created.identity
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_PATH))
    scripts = ScriptDirectory.from_config(config)
    if scripts.get_heads() != [REVISIONS[-1].revision] or tuple(
        item.revision for item in scripts.walk_revisions()
    ) != tuple(item.revision for item in reversed(REVISIONS)):
        raise _error("profile_migration_chain_invalid")
    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None),
        poolclass=NullPool,
    )
    try:
        with engine.connect() as owned:
            owned.exec_driver_sql("PRAGMA foreign_keys=ON")
            owned.commit()
            owned.exec_driver_sql("BEGIN IMMEDIATE")
            raw = owned.connection.driver_connection
            configure_journal_connection(raw)
            if cancelled is not None:
                raw.set_progress_handler(lambda: int(cancelled()), 1000)
            try:
                check_cancelled()
                if identity != _file_identity(path):
                    raise _error("profile_changed_during_migration")
                if _created is None:
                    current = inspect_revision(raw)
                else:
                    _check_created_schema(raw)
                    _verify_protected_rows(raw, _created.rows)
                    current = None
                if _created is None and current == REVISIONS[-1].revision:
                    owned.rollback()
                    return current
                baseline_only = _created is None and current is None and REVISIONS[-1] == BASELINE
                if baseline_only:
                    ProfileStore(raw, read_only=True).audit_profile(cancelled=cancelled)
                else:
                    # Known old schema identity is frozen above. The HEAD
                    # financial auditor may query fields introduced by this
                    # upgrade, so run it only after DDL, before the sole commit.
                    if (
                        raw.execute("PRAGMA quick_check").fetchone() != ("ok",)
                        or raw.execute("PRAGMA foreign_key_check").fetchone() is not None
                    ):
                        raise _error("profile_integrity")
                protected = _protected_rows(raw)
                conversions = frozenset()
                # v50 widens four source CHECK constraints without changing any
                # original column/value/type. Parent identities are restored in
                # the same transaction and the complete FK graph is checked.
                raw.execute("PRAGMA defer_foreign_keys=ON")
                if (
                    _created is None
                    and raw.execute("SELECT 1 FROM pragma_table_info('JournalEntries') WHERE name='payload'").fetchone()
                ):
                    conversions = frozenset(
                        {"JournalEntries", "JournalEntryFacts", "PendingTransferReviews", "UnresolvedTransferLegs"}
                    )
                    # Deferred FK checks remain enabled and are verified after
                    # rebuilding only the declared v38 parent/header tables.
                    raw.execute("PRAGMA defer_foreign_keys=ON")
                config.attributes["connection"] = owned
                raw.set_authorizer(_migration_authorizer)
                try:
                    # Alembic's environment/op proxies are process-global even
                    # when independent profiles have distinct owned connections.
                    while not _ALEMBIC_ENV_LOCK.acquire(timeout=0.05):
                        check_cancelled()
                    try:
                        check_cancelled()
                        if _created is not None:
                            command.stamp(config, REVISIONS[-1].revision)
                        elif current is None:
                            command.stamp(config, BASELINE_REVISION)
                        command.upgrade(config, "head")
                    finally:
                        _ALEMBIC_ENV_LOCK.release()
                finally:
                    raw.set_authorizer(None)
                check_cancelled()
                if not raw.in_transaction or not owned.in_transaction():
                    raise _error("profile_migration_lost_transaction")
                raw.execute(f"PRAGMA user_version={REVISIONS[-1].schema_version}")
                require_current(raw)
                _verify_protected_rows(raw, protected, conversions=conversions)
                verified = ProfileStore(raw, read_only=True)
                if baseline_only:
                    # Same locked schema and every original value are identical.
                    # The pre-stamp archive audit remains valid in this snapshot.
                    verified.check_profile_structure(cancelled=cancelled)
                else:
                    verified.audit_profile(cancelled=cancelled)
                _before_commit(raw)
                check_cancelled()
                if identity != _file_identity(path):
                    raise _error("profile_changed_during_migration")
                owned.commit()
                return REVISIONS[-1].revision
            except BaseException:
                raw.set_authorizer(None)
                raw.set_progress_handler(None, 0)
                owned.rollback()
                check_cancelled()
                raise
            finally:
                raw.set_progress_handler(None, 0)
    finally:
        engine.dispose()
