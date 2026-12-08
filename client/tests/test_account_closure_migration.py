"""Format47 is an additive, atomic preserving migration from the exact46 schema."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from .test_account_closure import make


def frozen46(path):
    # Subtract only the additive empty47 relation set, then require the frozen
    # independent46 fingerprint before calling this a supported old profile.
    with ProfileStore.create(path) as store:
        make(store)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DROP TABLE AccountClosureZeroReferences")
        connection.execute("DROP TABLE AccountClosureEvidence")
        connection.execute("DROP TABLE AccountClosureReviews")
        connection.execute("PRAGMA user_version=46")
        connection.execute("UPDATE v2_alembic_version SET version_num='v2_0046'")
        connection.commit()
        assert migrations.inspect_revision(connection) == "v2_0046"
        assert migrations.schema_fingerprint(connection) == next(
            r.schema_sha256 for r in migrations.REVISIONS if r.schema_version == 46
        )
        return migrations._protected_rows(connection)


def test_exact46_adopts_without_changing_rows_then_closure_restore_audits(tmp_path):
    path = tmp_path / "old46.db"
    before = frozen46(path)
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    raw = path.read_bytes()
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision and path.read_bytes() == raw
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, before)
        assert not store.connection.execute("PRAGMA foreign_key_check").fetchall()
        row = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1)).rows[0]
        prepared = store.preview_account_closure(
            ClosureRequest("old", row.date, "inferred", "zero", "Confirmed closure", (row.row_id,))
        )
        saved = store.confirm_account_closure(prepared)
        assert saved.terminal_value_id
        store.audit_profile()
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.connection.execute("UPDATE AccountClosureReviews SET date_basis='known'")
    backup = tmp_path / "restored47.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        store.audit_profile()
        assert store.account_closure_snapshot("old").current == saved


@pytest.mark.parametrize("fail", ["after_ddl", "before_commit", "cancel"])
def test_failure_and_cancellation_leave_exact46_bytes_and_schema(tmp_path, monkeypatch, fail):
    path = tmp_path / "rollback46.db"
    frozen46(path)
    original = path.read_bytes()
    cancelled = [False]
    if fail == "after_ddl":

        def refuse(*_args, **_kwargs):
            raise RuntimeError("Synthetic post-DDL refusal")

        monkeypatch.setattr(migrations, "_verify_protected_rows", refuse)
    elif fail == "before_commit":
        monkeypatch.setattr(
            migrations, "_before_commit", lambda _conn: (_ for _ in ()).throw(RuntimeError("Synthetic final refusal"))
        )
    else:
        monkeypatch.setattr(migrations, "_before_commit", lambda _conn: cancelled.__setitem__(0, True))
    with pytest.raises((RuntimeError, ProfileFormatError), match="Synthetic|migration_cancelled"):
        migrations.upgrade_profile(path, cancelled=lambda: cancelled[0])
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as connection:
        assert migrations.inspect_revision(connection) == "v2_0046"


def test_schema_counterfeit_is_refused_without_mutation(tmp_path):
    path = tmp_path / "wrong46.db"
    frozen46(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE UnadmittedFacts (value INTEGER)")
        connection.commit()
    original = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="schema_mismatch"):
        migrations.upgrade_profile(path)
    assert path.read_bytes() == original
