"""Exact47 saved reviews survive48; no historical decision or balance is inferred."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.migrations.frozen_0047_account_closure import SQL, TABLES
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.transaction_schema import revision_trigger_sql

from .test_account_anchors import value
from .test_account_closure import make


def frozen47(path):
    with ProfileStore.create(path) as store:
        row = make(store)
        record = store.confirm_account_closure(
            store.preview_account_closure(
                ClosureRequest("old", row.date, "inferred", "zero", "Existing reviewed47 closure", (row.row_id,))
            )
        )
        value(store, "old", amount=0, day=date(2026, 3, 1))
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DROP TABLE AccountContinuityAliases")
        connection.execute("DROP TABLE AccountContinuityApprovals")
        reviews = connection.execute("SELECT * FROM AccountClosureReviews").fetchall()
        evidence = connection.execute("SELECT * FROM AccountClosureEvidence").fetchall()
        connection.execute("DROP TABLE AccountClosureZeroReferences")
        connection.execute("DROP TABLE AccountClosureEvidence")
        connection.execute("DROP TABLE AccountClosureReviews")
        for statement in SQL.split(";"):
            if statement.strip():
                connection.execute(statement)
        connection.executemany("INSERT INTO AccountClosureReviews VALUES (?,?,?,?,?,?,?,?,?,?,?)", reviews)
        connection.executemany("INSERT INTO AccountClosureEvidence VALUES (?,?,?)", evidence)
        for table in sorted(TABLES):
            for action in ("INSERT", "UPDATE", "DELETE"):
                connection.execute(revision_trigger_sql(table, action))
            for action in ("UPDATE", "DELETE"):
                connection.execute(
                    f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
                )
        connection.execute("PRAGMA user_version=47")
        connection.execute("UPDATE v2_alembic_version SET version_num='v2_0047'")
        connection.commit()
        assert migrations.inspect_revision(connection) == "v2_0047"
        return migrations._protected_rows(connection), reviews, record


def test_existing_closure_bytes_and_all_rows_preserved_then_observed_zero_restore(tmp_path):
    path = tmp_path / "saved47.db"
    before, reviews, record = frozen47(path)
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    raw = path.read_bytes()
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision and path.read_bytes() == raw
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, before)
        assert store.connection.execute("SELECT * FROM AccountClosureReviews").fetchall() == reviews
        assert store.account_closure_snapshot("old").current == record
        values = store.connection.execute("SELECT * FROM AccountDatedValues").fetchall()
        saved = store.confirm_account_closure(
            store.preview_account_closure(
                ClosureRequest("old", None, "unknown", "observed_zero", "Retain independently reviewed zero")
            )
        )
        assert saved.effective_date is None and saved.zero_reference.date == date(2026, 3, 1)
        assert store.connection.execute("SELECT * FROM AccountDatedValues").fetchall() == values
        store.audit_profile()
    backup = tmp_path / "restored48.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        assert store.account_closure_snapshot("old").current == saved
        store.audit_profile()


@pytest.mark.parametrize("fail", ["after_ddl", "before_commit", "cancel"])
def test_refusal_and_cancel_preserve_exact47_bytes_and_old_fingerprint(tmp_path, monkeypatch, fail):
    path = tmp_path / "failed47.db"
    frozen47(path)
    original = path.read_bytes()
    cancelled = [False]
    if fail == "after_ddl":
        monkeypatch.setattr(
            migrations,
            "_verify_protected_rows",
            lambda *_args, **_kw: (_ for _ in ()).throw(RuntimeError("Synthetic DDL refusal")),
        )
    elif fail == "before_commit":
        monkeypatch.setattr(
            migrations, "_before_commit", lambda _conn: (_ for _ in ()).throw(RuntimeError("Synthetic final refusal"))
        )
    else:
        monkeypatch.setattr(migrations, "_before_commit", lambda _conn: cancelled.__setitem__(0, True))
    with pytest.raises((ProfileFormatError, RuntimeError), match="Synthetic|migration_cancelled"):
        migrations.upgrade_profile(path, cancelled=lambda: cancelled[0])
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as connection:
        assert migrations.inspect_revision(connection) == "v2_0047"
