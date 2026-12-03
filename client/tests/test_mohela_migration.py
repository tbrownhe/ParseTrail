"""The format-40 change preserves populated 39 facts and failed upgrades."""

import sqlite3
from contextlib import closing

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.migrations.frozen_0038_side_facts import SQL as FROZEN_SIDE_SQL
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.storage_journals import stored_journal_payloads
from parsetrail.core.transaction_schema import revision_trigger_sql

from .test_guided_loan_migration import remove_guided_schema
from .test_origination import origination_profile, preview


def populated_39(path):
    """Only synthetic current rows, proven to reproduce the frozen 39 schema."""
    _bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_origination(preview(store, row))
        store.withdraw_loan_origination(
            event.event_id, expected_version=event.version, reason="Inspect destination again"
        )
        store.post_loan_origination(preview(store, row))
        expected = stored_journal_payloads(store.connection)
    table_sql = FROZEN_SIDE_SQL.split("CREATE TABLE OriginationTransferFacts (", 1)[1].split(";", 1)[0]
    with closing(sqlite3.connect(path)) as connection, connection:
        remove_guided_schema(connection)
        facts = connection.execute("SELECT * FROM OriginationTransferFacts ORDER BY event_id").fetchall()
        assert facts and all(record[1] != "expense" for record in facts)
        connection.execute("DROP TABLE OriginationTransferFacts")
        connection.execute("CREATE TABLE OriginationTransferFacts (" + table_sql)
        connection.executemany("INSERT INTO OriginationTransferFacts VALUES (?,?,?,?,?,?,?,?,?)", facts)
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(revision_trigger_sql("OriginationTransferFacts", action))
        for action in ("UPDATE", "DELETE"):
            connection.execute(
                f"CREATE TRIGGER immutable_OriginationTransferFacts_{action.lower()} BEFORE {action} ON OriginationTransferFacts "
                "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
            )
        connection.execute("PRAGMA user_version=39")
        connection.execute(f"UPDATE {migrations.VERSION_TABLE} SET version_num='v2_0039'")
        assert migrations.inspect_revision(connection) == "v2_0039"
    return expected


@pytest.mark.parametrize("fail", [False, True])
def test_populated39_preserves_every_row_revision_and_backup_or_rolls_back(tmp_path, monkeypatch, fail):
    path = tmp_path / "prior39.db"
    journals = populated_39(path)
    backup = tmp_path / "recovery39.db"
    with closing(sqlite3.connect(path)) as connection:
        before = migrations._protected_rows(connection)
        with closing(sqlite3.connect(backup)) as saved:
            connection.backup(saved)
            migrations._verify_protected_rows(saved, before)
    original = path.read_bytes()
    recovery_bytes = backup.read_bytes()
    if fail:

        def refused(_connection):
            raise RuntimeError("Synthetic refusal after rebuilt loan facts")

        monkeypatch.setattr(migrations, "_before_commit", refused)
        with pytest.raises(RuntimeError, match="rebuilt loan facts"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == original
        with closing(sqlite3.connect(path)) as connection:
            assert migrations.inspect_revision(connection) == "v2_0039"
            migrations._verify_protected_rows(connection, before)
        return
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, before)
        assert stored_journal_payloads(store.connection) == journals
        assert store.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert store.connection.execute("PRAGMA quick_check").fetchone() == ("ok",)
        for action in ("UPDATE OriginationTransferFacts SET mode=mode", "DELETE FROM OriginationTransferFacts"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable evidence"):
                store.connection.execute(action)
        store.audit_profile()
    assert backup.read_bytes() == recovery_bytes
    assert migrations.upgrade_profile(backup) == migrations.REVISIONS[-1].revision
    with ProfileStore.open(backup, read_only=True) as restored:
        migrations._verify_protected_rows(restored.connection, before)
        assert stored_journal_payloads(restored.connection) == journals
