"""Synthetic format-40 preserving adoption, rollback and verified recovery."""

import sqlite3
from contextlib import closing

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.loan_resolution_schema import TABLES
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.storage_journals import stored_journal_payloads

from .test_guided_loan_resolution import guided_profile
from .test_loan_payments import PREFERENCES


def remove_guided_schema(connection):
    """Fixture-only inverse of additive DDL, independently proving frozen 40.

    This never runs in application migration/recovery and refuses nonempty new
    tables. The exact historical schema fingerprint remains frozen in REVISIONS.
    """
    for table in TABLES:
        assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    for table in sorted(TABLES):
        connection.execute(f"DROP TABLE {table}")
    connection.execute("PRAGMA user_version=40")
    connection.execute(f"UPDATE {migrations.VERSION_TABLE} SET version_num='v2_0040'")
    assert migrations.inspect_revision(connection) == "v2_0040"


def populated_40(path):
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        first = store.post_reviewed_loan_payment(
            None,
            (loan,),
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reference="Printed components",
            reason="Original review",
        )
        store.withdraw_reviewed_loan(first.event_id, expected_event_version=first.version, reason="Review again")
        store.post_reviewed_loan_payment(
            None,
            (loan,),
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reference="Printed components",
            reason="Retained review",
        )
        store.post_reviewed_cash_category(bank, "expense:education", purpose="expense", reason="Original bank category")
        journals = stored_journal_payloads(store.connection)
    with closing(sqlite3.connect(path)) as connection, connection:
        remove_guided_schema(connection)
    return journals


@pytest.mark.parametrize("failure", [None, "commit", "cancel"])
def test_populated40_preserves_all_existing_values_and_atomic_upgrade(tmp_path, monkeypatch, failure):
    path = tmp_path / "format40.db"
    journals = populated_40(path)
    with closing(sqlite3.connect(path)) as connection:
        before = migrations._protected_rows(connection)
    original_bytes = path.read_bytes()
    if failure:
        cancellation = {"requested": False}

        def refused(_connection):
            if failure == "commit":
                raise RuntimeError("Synthetic final migration refusal")
            cancellation["requested"] = True

        monkeypatch.setattr(migrations, "_before_commit", refused)

        def cancelled():
            return cancellation["requested"]

        with pytest.raises((RuntimeError, ProfileFormatError), match="refusal|cancelled"):
            migrations.upgrade_profile(path, cancelled=cancelled if failure == "cancel" else None)
        assert path.read_bytes() == original_bytes
        with closing(sqlite3.connect(path)) as connection:
            assert migrations.inspect_revision(connection) == "v2_0040"
            migrations._verify_protected_rows(connection, before)
        return
    with pytest.raises(ProfileFormatError, match="upgrade_required"):
        ProfileStore.open(path, read_only=True)
    assert migrations.upgrade_profile(path) == "v2_0041"
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, before)
        assert stored_journal_payloads(store.connection) == journals
        assert all(store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,) for table in TABLES)
        assert store.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        store.audit_profile()


def test_format40_backup_recovery_upgrades_only_new_target_and_retains_source(tmp_path):
    source, restored = tmp_path / "source40.db", tmp_path / "recovered41.db"
    journals = populated_40(source)
    before = source.read_bytes()
    ProfileStore.snapshot_to(source, restored)
    assert source.read_bytes() == before
    with ProfileStore.open(restored, read_only=True) as store:
        assert migrations.inspect_revision(store.connection) == "v2_0041"
        assert stored_journal_payloads(store.connection) == journals
        store.audit_profile()
