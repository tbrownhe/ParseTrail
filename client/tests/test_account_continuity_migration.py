"""Format48 migration adds authority without touching prior records or digests."""

import sqlite3

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.profile_store import ProfileStore

from .test_account_consolidation import _confirm, _profile


def frozen48(path):
    _profile(path)
    with ProfileStore.open(path) as store:
        _confirm(store)
        journal = store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall()
        decisions = store.connection.execute("SELECT * FROM AccountConsolidations ORDER BY consolidation_id").fetchall()
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE AccountContinuityAliases")
        connection.execute("DROP TABLE AccountContinuityApprovals")
        connection.execute("PRAGMA user_version=48")
        connection.execute("UPDATE v2_alembic_version SET version_num='v2_0048'")
        connection.commit()
        assert migrations.inspect_revision(connection) == "v2_0048"
        return migrations._protected_rows(connection), journal, decisions


@pytest.mark.parametrize("failure", [False, True])
def test_migration48_preserves_exact_journals_and_old_consolidation_and_rolls_back(tmp_path, monkeypatch, failure):
    path = tmp_path / "old48.db"
    protected, journals, decisions = frozen48(path)
    before = path.read_bytes()
    if failure:

        def refuse(_connection):
            raise RuntimeError("synthetic migration failure")

        monkeypatch.setattr(migrations, "_before_commit", refuse)
        with pytest.raises(RuntimeError, match="synthetic migration failure"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == before
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == "v2_0048"
            migrations._verify_protected_rows(connection, protected)
        return
    assert migrations.upgrade_profile(path) == "v2_0049"
    upgraded = path.read_bytes()
    assert migrations.upgrade_profile(path) == "v2_0049" and path.read_bytes() == upgraded
    with ProfileStore.open(path, read_only=True) as store:
        migrations._verify_protected_rows(store.connection, protected)
        assert store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall() == journals
        assert (
            store.connection.execute("SELECT * FROM AccountConsolidations ORDER BY consolidation_id").fetchall()
            == decisions
        )
        assert store.account_continuity_aliases() == ()
        assert store.canonical_account_id("old") == "kept"
        store.audit_profile()
