"""Frozen pre-rename format-37 claims survive Python naming and startup changes.

Expected values were captured once from the public synthetic pre-cutover runtime.
This test never regenerates its fixture or expected values. Schema 38 deliberately
changes physical layout; the prior typed-row claims are reconstructed exactly
and compared with the same frozen hashes after the preserving migration.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.account_setup import export_setup
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.ordinary_changes import (
    OrdinaryChangeEffect,
    OrdinaryChangePreview,
    OrdinaryChangeSelection,
)
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore, _decode_journal
from parsetrail.core.schema_migrations import (
    REVISIONS,
    VERSION_TABLE,
    inspect_revision,
    schema_fingerprint,
    upgrade_profile,
)
from parsetrail.core.storage_event_sides import canonical_movement_payloads
from parsetrail.core.storage_journals import stored_journal_payloads
from parsetrail.core.transaction_tags import TagAssignmentPreview, TagFilter

FIXTURE = Path(__file__).with_name("fixtures") / "current_profile_0037.sql.gz"
METADATA = FIXTURE.with_name("current_profile_0037.metadata.json")


def _typed(value):
    if isinstance(value, bytes):
        return {"blob": value.hex()}
    return {type(value).__name__: value}


def exact_database_claims(connection):
    """Independent typed-row hashes include all values, IDs and canonical blobs."""
    tables = {}
    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        quoted = '"' + table.replace('"', '""') + '"'
        columns = [row[1] for row in connection.execute(f"PRAGMA table_info({quoted})")]
        rows = sorted(
            json.dumps([_typed(value) for value in row], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            for row in connection.execute(f"SELECT * FROM {quoted}")
        )
        tables[table] = {
            "columns": columns,
            "rows": len(rows),
            "sha256": hashlib.sha256("\n".join(rows).encode()).hexdigest(),
        }
    schema = connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    return {
        "application_id": connection.execute("PRAGMA application_id").fetchone()[0],
        "user_version": connection.execute("PRAGMA user_version").fetchone()[0],
        "revision": inspect_revision(connection),
        "schema_sha256": schema_fingerprint(connection),
        "sqlite_master_sha256": hashlib.sha256(json.dumps(schema, separators=(",", ":")).encode()).hexdigest(),
        "tables": tables,
    }


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def assert_historical_database_claims(connection, expected):
    """Compare every original column/value with the frozen pre-migration hashes.

    This is intentionally independent of the migration's protected-row verifier.
    Removed canonical strings are reconstructed, and event integer FKs are
    followed to their original keys. Only the deliberate format stamp differs.
    """
    head = REVISIONS[-1]
    assert connection.execute("PRAGMA application_id").fetchone()[0] == expected["application_id"]
    assert connection.execute("PRAGMA user_version").fetchone()[0] == head.schema_version
    assert inspect_revision(connection) == head.revision
    assert schema_fingerprint(connection) == head.schema_sha256
    actual_tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(expected["tables"]) <= actual_tables
    for table, claimed in expected["tables"].items():
        columns = claimed["columns"]
        if table == VERSION_TABLE:
            assert connection.execute(f"SELECT version_num FROM {_quote(table)}").fetchall() == [(head.revision,)]
            continue
        if table == "JournalEntryFacts":
            selected = ",".join("ev.key" if column == "event_id" else "f." + _quote(column) for column in columns)
            records = connection.execute(
                f"SELECT {selected} FROM JournalEntryFacts f JOIN JournalEvents ev ON ev.event_id=f.event_id"
            )
        elif table in {"JournalEntries", "PendingTransferReviews", "UnresolvedTransferLegs"}:
            if table == "JournalEntries":
                removed, identity = "payload", "key"
                payloads = stored_journal_payloads(connection)
            else:
                removed = "movement_payload"
                identity = "revision_id" if table == "PendingTransferReviews" else "event_id"
                payloads = canonical_movement_payloads(connection, table)
            retained = [column for column in columns if column != removed]
            selected = ",".join(map(_quote, retained))
            records = []
            for physical in connection.execute(f"SELECT {selected} FROM {_quote(table)}"):
                values = dict(zip(retained, physical, strict=True))
                values[removed] = payloads[values[identity]]
                records.append(tuple(values[column] for column in columns))
        else:
            records = connection.execute(f"SELECT {','.join(map(_quote, columns))} FROM {_quote(table)}")
        rows = sorted(
            json.dumps([_typed(value) for value in row], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            for row in records
        )
        assert {
            "columns": columns,
            "rows": len(rows),
            "sha256": hashlib.sha256("\n".join(rows).encode()).hexdigest(),
        } == claimed, table


def read_model_claims(store):
    start, end = date(2026, 1, 1), date(2027, 1, 1)
    preferences = Preferences(allow_assumed_posting_dates=True)
    ordinary = command_payload(store.ordinary_change_snapshot(preferences=preferences))
    # This authorization value binds to path/device/inode. It must differ for
    # a restored copy; portable domain claims and persisted receipt bytes do not.
    ordinary.pop("profile_sha256")
    return command_payload(
        {
            "profile_id": store.profile_identity(),
            "financial_revision": store.profile_revision(),
            "accounts": store.financial_accounts(),
            "positions": store.account_positions(as_of=date(2026, 10, 31)),
            "active_consumed": store._active_consumed(),
            "journals": store._active_journal_entries(),
            "expense": store.reviewed_category_summary(kind="expense", start=start, end=end),
            "income": store.reviewed_category_summary(kind="income", start=start, end=end),
            "tags": store.tag_snapshot(),
            "presentation": store.review_presentation_snapshot(),
            "tagged_expense": store.tagged_category_report(
                kind="expense", start=start, end=end, tag_filter=TagFilter(include_tag_ids=(1,))
            ),
            "pending_transfers": store.pending_transfer_snapshot(),
            "origination": store.origination_snapshot(),
            "ordinary": ordinary,
            "account_setup_sha256": hashlib.sha256(export_setup(store)).hexdigest(),
            "reconciliation_rule_and_version": store._reconciliation_rule_and_version(),
        }
    )


def restore_preview(payload):
    value = dict(payload)
    effects = []
    for raw in value.pop("effects"):
        effect = dict(raw)
        selection = dict(effect.pop("selection"))
        if selection.get("accounting_date"):
            selection["accounting_date"] = date.fromisoformat(selection["accounting_date"])
        effect["selection"] = OrdinaryChangeSelection(**selection)
        for field in ("accounting_date", "transfer_date"):
            if effect.get(field):
                effect[field] = date.fromisoformat(effect[field])
        effect["entries"] = tuple(_decode_journal(json.dumps(entry)) for entry in effect["entries"])
        effects.append(OrdinaryChangeEffect(**effect))
    value["effects"] = tuple(effects)
    value["preferences"] = Preferences(**value["preferences"])
    return OrdinaryChangePreview(**value)


@pytest.fixture
def golden_profile(tmp_path):
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    compressed = FIXTURE.read_bytes()
    raw = gzip.decompress(compressed)
    assert hashlib.sha256(compressed).hexdigest() == metadata["gzip_sha256"]
    assert hashlib.sha256(raw).hexdigest() == metadata["sql_sha256"]
    for name, expected_hash in metadata["historical_fixtures_sha256"].items():
        assert hashlib.sha256(FIXTURE.with_name(name).read_bytes()).hexdigest() == expected_hash
    path = tmp_path / "same-current-profile.db"
    connection = sqlite3.connect(path)
    try:
        connection.executescript(raw.decode("utf-8"))
        assert exact_database_claims(connection) == metadata["database"]
    finally:
        connection.close()
    return path, metadata


def test_frozen_current_profile_audit_reads_and_literal_backup_preserve_all_claims(golden_profile, tmp_path):
    path, expected = golden_profile
    original = path.read_bytes()
    inode = path.stat().st_ino
    with pytest.raises(ProfileFormatError, match="profile_upgrade_required"):
        ProfileStore.open(path, read_only=True)
    assert path.read_bytes() == original and path.stat().st_ino == inode
    assert upgrade_profile(path) == REVISIONS[-1].revision
    before = path.read_bytes()
    assert path.stat().st_ino == inode
    with ProfileStore.open(path, read_only=True) as store:
        store.audit_profile()
        assert_historical_database_claims(store.connection, expected["database"])
        migrated = exact_database_claims(store.connection)
        assert read_model_claims(store) == expected["read_models"]
        for original_source in expected["source_originals"]:
            loaded = store.load_import(original_source["source_sha256"])
            assert hashlib.sha256(loaded.source).hexdigest() == original_source["raw_sha256"]
    assert path.read_bytes() == before and path.stat().st_ino == inode
    backup = ProfileStore.snapshot_to(path, tmp_path / "current-profile.dbb")
    assert backup.read_bytes().startswith(b"SQLite format 3\0")
    restored = ProfileStore.snapshot_to(backup, tmp_path / "restored.db")
    with ProfileStore.open(restored, read_only=True) as store:
        assert_historical_database_claims(store.connection, expected["database"])
        assert exact_database_claims(store.connection) == migrated
        assert read_model_claims(store) == expected["read_models"]


def verify_same_file_receipt_retries(store, expected):
    """The scratch pre/post-rename probe retains the original synthetic inode."""
    before = exact_database_claims(store.connection)
    retry = expected["retries"]
    for name in ("correction", "hsa_designation"):
        actual = store.post_ordinary_changes(restore_preview(retry[name]["preview"]))
        assert command_payload(actual) == retry[name]["result"]
    with pytest.raises(ProfileFormatError) as refused:
        store.post_ordinary_changes(restore_preview(retry["historical_ordinary"]["preview"]))
    assert str(refused.value) == retry["historical_ordinary"]["error"]
    assert_historical_database_claims(store.connection, expected["database"])
    assert exact_database_claims(store.connection) == before


def test_frozen_receipts_preserve_copy_refusal_and_portable_exact_retries(golden_profile):
    path, expected = golden_profile
    retry = expected["retries"]
    with ProfileStore.open(path) as store:
        assert_historical_database_claims(store.connection, expected["database"])
        migrated = exact_database_claims(store.connection)
        for name in ("correction", "hsa_designation", "historical_ordinary"):
            with pytest.raises(ProfileFormatError) as refused:
                store.post_ordinary_changes(restore_preview(retry[name]["preview"]))
            assert str(refused.value) == expected["restored_copy_ordinary_retry_error"]
        assignment = retry["tag_assignment"]
        payload = dict(assignment["preview"])
        for field in ("transaction_ids", "add_tag_ids", "remove_tag_ids"):
            payload[field] = tuple(payload[field])
        actual = store.apply_transaction_tags(TagAssignmentPreview(**payload), request_id=assignment["request_id"])
        assert command_payload(actual) == assignment["result"]
        transfer = retry["transfer"]
        assert (
            store.post_reviewed_transfer(
                transfer["outgoing"], transfer["incoming"], preferences=Preferences(), reason=transfer["reason"]
            )
            == transfer["event_id"]
        )
        assert_historical_database_claims(store.connection, expected["database"])
        assert exact_database_claims(store.connection) == migrated
        assert read_model_claims(store) == expected["read_models"]
