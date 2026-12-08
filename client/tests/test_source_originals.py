"""Original recovery remains independent of missing/damaged parsed facts."""

import hashlib
import sqlite3

import pytest
from parsetrail.core.source_originals import (
    OriginalDocumentBytes,
    SourceOriginalError,
    read_profile_original,
    read_source_original,
    read_structured_original,
)


@pytest.fixture
def source_db():
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(
            "CREATE TABLE Sources(id INTEGER PRIMARY KEY,sha256 BLOB UNIQUE,suffix TEXT,size INTEGER);"
            "CREATE TABLE SourceOriginals(source_id INTEGER PRIMARY KEY,content BLOB);"
        )
        content = b"%PDF synthetic original, independent of extraction"
        digest = hashlib.sha256(content).hexdigest()
        connection.execute("INSERT INTO Sources VALUES(1,?,'.pdf',?)", (bytes.fromhex(digest), len(content)))
        connection.execute("INSERT INTO SourceOriginals VALUES(1,?)", (content,))
        yield connection, content, digest


def test_reads_original_without_any_extraction_tables_or_writes(source_db):
    connection, content, digest = source_db
    reads = set()

    def authorize(action, table, _column, _database, _trigger):
        if action == sqlite3.SQLITE_READ:
            reads.add(table)
        return sqlite3.SQLITE_OK

    connection.set_authorizer(authorize)
    before = connection.total_changes
    value = read_source_original(connection, digest)
    assert value == OriginalDocumentBytes(content, ".pdf", digest)
    assert reads == {"Sources", "SourceOriginals"}
    assert connection.total_changes == before


def test_optional_parsed_failure_is_explicit_and_does_not_require_extraction_tables(source_db):
    connection, content, digest = source_db
    before = connection.total_changes
    value = read_structured_original(connection, digest)
    assert value.source == content and value.parsed_records == ()
    assert value.parsed_records_unavailable and connection.total_changes == before


def test_optional_parsed_failure_does_not_swallow_cancellation(source_db, monkeypatch):
    from parsetrail.core import extraction_storage

    connection, _, digest = source_db
    cancelled = [False]

    def fail(*_args, **_kwargs):
        cancelled[0] = True
        raise extraction_storage.SourceFactError("synthetic_projection_error")

    monkeypatch.setattr(extraction_storage, "read_source_structured_facts", fail)
    with pytest.raises(SourceOriginalError, match="original_open_cancelled"):
        read_structured_original(connection, digest, cancelled=lambda: cancelled[0])


def test_optional_parsed_failure_never_bypasses_original_digest(source_db, monkeypatch):
    from parsetrail.core import extraction_storage

    connection, _, digest = source_db
    connection.execute("UPDATE SourceOriginals SET content=CAST(replace(content,'synthetic','synthEtic') AS BLOB)")

    def forbidden(*_args, **_kwargs):
        pytest.fail("Invalid original must fail before optional parsed reads")

    monkeypatch.setattr(extraction_storage, "read_source_structured_facts", forbidden)
    with pytest.raises(SourceOriginalError, match="saved_original_integrity"):
        read_structured_original(connection, digest)


@pytest.mark.parametrize("mutation", ["missing", "wrong_hash", "wrong_size", "empty", "text", "suffix", "oversized"])
def test_refuses_corrupt_or_missing_original_without_repair(source_db, mutation):
    connection, _, digest = source_db
    if mutation == "missing":
        connection.execute("DELETE FROM SourceOriginals")
    elif mutation == "wrong_hash":
        connection.execute("UPDATE SourceOriginals SET content=CAST(replace(content,'synthetic','synthEtic') AS BLOB)")
    elif mutation == "wrong_size":
        connection.execute("UPDATE Sources SET size=size+1")
    elif mutation == "empty":
        connection.execute("UPDATE SourceOriginals SET content=x''")
    elif mutation == "text":
        connection.execute("UPDATE SourceOriginals SET content=CAST(content AS TEXT)")
    elif mutation == "suffix":
        connection.execute("UPDATE Sources SET suffix='.exe'")
    else:
        connection.execute("UPDATE Sources SET size=1000000000")
    before = connection.total_changes
    with pytest.raises(SourceOriginalError, match="saved_original_integrity"):
        read_source_original(connection, digest)
    assert connection.total_changes == before


def test_invalid_identity_and_missing_source_are_distinct(source_db):
    connection, _, _ = source_db
    for invalid in [None, b"a" * 64, "A" * 64, "a" * 63, "a" * 64 + "\n"]:
        with pytest.raises(SourceOriginalError, match="original_identity_invalid"):
            read_source_original(connection, invalid)
    with pytest.raises(SourceOriginalError, match="source_missing"):
        read_source_original(connection, "0" * 64)


def test_wrongly_typed_content_is_rejected_without_scanning_its_text_length(source_db):
    connection, _, digest = source_db
    connection.execute("UPDATE SourceOriginals SET content=?", ("x" * 4096,))
    calls = []

    def bounded_length(value):
        calls.append(type(value))
        if type(value) is str:
            raise AssertionError("corrupt TEXT must not be scanned")
        return len(value)

    connection.create_function("length", 1, bounded_length)
    with pytest.raises(SourceOriginalError, match="saved_original_integrity"):
        read_source_original(connection, digest)
    assert calls == []


def test_profile_original_recovery_checks_schema_without_trusting_parsed_values(source_db, tmp_path, monkeypatch):
    from parsetrail.core import schema_migrations as migrations

    connection, content, digest = source_db
    connection.commit()
    path = tmp_path / "recovery.db"
    with sqlite3.connect(path) as target:
        connection.backup(target)
        target.executescript(
            "PRAGMA application_id=1347695152;PRAGMA user_version=34;"
            "CREATE TABLE ParsedFacts(value INTEGER);INSERT INTO ParsedFacts VALUES('damaged');"
        )
        baseline = migrations.SchemaRevision("test_original_recovery", 34, migrations.schema_fingerprint(target))
    monkeypatch.setattr(migrations, "BASELINE", baseline)
    monkeypatch.setattr(migrations, "REVISIONS", (baseline,))
    before = path.read_bytes()
    assert read_profile_original(path, digest) == OriginalDocumentBytes(content, ".pdf", digest)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as target:
        target.execute("CREATE TABLE Unexpected(value TEXT)")
    modified = path.read_bytes()
    with pytest.raises(ValueError, match="profile_schema_mismatch"):
        read_profile_original(path, digest)
    assert path.read_bytes() == modified


@pytest.mark.parametrize("cancel_at", [1, 2, 3, 4])
def test_cancellation_never_changes_original(source_db, cancel_at):
    connection, content, digest = source_db
    calls = 0

    def cancel():
        nonlocal calls
        calls += 1
        return calls == cancel_at

    with pytest.raises(SourceOriginalError, match="original_open_cancelled"):
        read_source_original(connection, digest, cancelled=cancel)
    assert read_source_original(connection, digest).source == content
