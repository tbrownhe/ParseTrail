"""The real format45 subgraph survives preserving46 adoption and recovery."""

import gzip
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.asset_disposition_types import AssetEventRequest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

FIXTURE = Path(__file__).with_name("fixtures") / "current_profile_0045_noncash_dispositions.sql.gz"


def frozen45(path):
    sql = gzip.decompress(FIXTURE.read_bytes())
    metadata = json.loads(FIXTURE.with_name("current_profile_0045_noncash_dispositions.metadata.json").read_text())
    assert hashlib.sha256(sql).hexdigest() == metadata["sql_sha256"]
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(sql.decode())
        assert migrations.inspect_revision(connection) == "v2_0045"
        assert migrations.schema_fingerprint(connection) == metadata["schema_sha256"]
        assert connection.execute("SELECT count(*) FROM TangibleAssetValueActions").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM AssetEventRevisions").fetchone()[0] == 6
        return migrations._protected_rows(connection)


def asset_objects(connection):
    return tuple(
        connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE type IN ('trigger','index') "
            "AND tbl_name LIKE 'AssetEvent%' ORDER BY type,name"
        )
    )


def test_genuine45_all_rows_hashes_revisions_triggers_and_fk_are_identical_then_new_events_work(tmp_path):
    path = tmp_path / "old45.db"
    protected = frozen45(path)
    with closing(sqlite3.connect(path)) as connection:
        objects = asset_objects(connection)
        counters = connection.execute("SELECT * FROM ProfileState").fetchall()
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    adopted = path.read_bytes()
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    assert path.read_bytes() == adopted
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, protected)
        assert store.connection.execute("SELECT * FROM ProfileState").fetchall() == counters
        assert asset_objects(store.connection) == objects
        assert not store.connection.execute("PRAGMA foreign_key_check").fetchall()
        historical_sale = next(event for event in store.asset_events_snapshot().events if event.kind == "sale")
        assert historical_sale.assets[0].carrying_minor == 401
        # Older authored completeness flags remain immutable historical claims;
        # admitting the profile does not replace them with today's qualification.
        assert historical_sale.assets[0].cost_complete is True
        store.audit_profile()
        # The migrated unused tangible has unknown cost; a new noncash end is
        # saved without any journal and without changing historical proof bytes.
        saved = store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    "gift_given",
                    "Donated inherited tangible",
                    date(2026, 11, 1),
                    "Recipient in optional note",
                    ("unused",),
                )
            )
        )
        assert not saved.entry_keys
        assert not store.asset_events_snapshot(event_id=saved.event_id).events[0].assets[0].cost_complete
        store.audit_profile()
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.connection.execute("UPDATE AssetEventRevisions SET reason='rewritten'")
    backup = tmp_path / "verified.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        store.audit_profile()
        assert store.asset_events_snapshot(event_id=saved.event_id).events[0].kind == "gift_given"


@pytest.mark.parametrize("moment", ["before", "after_ddl", "before_commit"])
def test_cancelled_migration_preserves_exact_old45_bytes_and_reopens(tmp_path, monkeypatch, moment):
    path = tmp_path / "cancel45.db"
    frozen45(path)
    original = path.read_bytes()
    cancelled = [moment == "before"]
    if moment == "after_ddl":
        verify = migrations._verify_protected_rows

        def cancel_after_ddl(connection, protected, **kwargs):
            verify(connection, protected, **kwargs)
            assert connection.execute("PRAGMA user_version").fetchone() == (migrations.REVISIONS[-1].schema_version,)
            cancelled[0] = True

        monkeypatch.setattr(migrations, "_verify_protected_rows", cancel_after_ddl)
    elif moment == "before_commit":
        monkeypatch.setattr(migrations, "_before_commit", lambda _connection: cancelled.__setitem__(0, True))
    with pytest.raises(ProfileFormatError, match="migration_cancelled"):
        migrations.upgrade_profile(path, cancelled=lambda: cancelled[0])
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as connection:
        assert migrations.inspect_revision(connection) == "v2_0045"
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("moment", ["copy", "final"])
def test_failed_migration_rolls_back_drop_copy_triggers_and_counters(tmp_path, monkeypatch, moment):
    path = tmp_path / "failure45.db"
    frozen45(path)
    original = path.read_bytes()
    if moment == "copy":
        authorizer = migrations._migration_authorizer

        def refuse_copy(action, name, argument, database, trigger):
            if action == sqlite3.SQLITE_INSERT and name == "AssetEventJournalLinks":
                return sqlite3.SQLITE_DENY
            return authorizer(action, name, argument, database, trigger)

        monkeypatch.setattr(migrations, "_migration_authorizer", refuse_copy)
        exception, expected = sqlite3.DatabaseError, "not authorized"
    else:

        def refuse(_connection):
            raise RuntimeError("Synthetic final migration failure")

        monkeypatch.setattr(migrations, "_before_commit", refuse)
        exception, expected = RuntimeError, "Synthetic"
    with pytest.raises(exception, match=expected):
        migrations.upgrade_profile(path)
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as connection:
        assert migrations.inspect_revision(connection) == "v2_0045"
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()


def test_incompatible_schema_refused_without_mutation_and_old45_backup_adopts_separately(tmp_path):
    path = tmp_path / "backup45.db"
    protected = frozen45(path)
    original = path.read_bytes()
    backup = tmp_path / "restored46.db"
    ProfileStore.snapshot_to(path, backup)
    assert path.read_bytes() == original
    with ProfileStore.open(backup, read_only=True) as store:
        migrations._verify_protected_rows(store.connection, protected)
        store.audit_profile()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("ALTER TABLE AssetEventJournalLinks ADD COLUMN incompatible TEXT")
    invalid = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="schema_mismatch"):
        migrations.upgrade_profile(path)
    assert path.read_bytes() == invalid
