"""Migration51 is additive and preserves prior reviews and retained QFX facts."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from .test_account_anchors import value
from .test_account_structured_activity import imported


def frozen50(path):
    with ProfileStore.create(path) as store:
        imported(store)
        value(store, "retirement", amount=0, day=date(2026, 12, 8))
        record = store.confirm_account_closure(
            store.preview_account_closure(
                ClosureRequest(
                    "retirement",
                    None,
                    "unknown",
                    "observed_zero",
                    "Existing reviewed dated zero",
                )
            )
        )
        # Existing50 used the reviewed value because structured controls were
        # not consumers. Select that exact retained origin in the fixture.
        assert record.zero_reference.origin == "reviewed"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DROP TABLE AccountClosureStructuredZeroReferences")
        connection.execute("PRAGMA user_version=50")
        connection.execute("UPDATE v2_alembic_version SET version_num='v2_0050'")
        connection.commit()
        assert migrations.inspect_revision(connection) == "v2_0050"
        before = migrations._protected_rows(connection)
    return before, record


def test_exact50_migration_retains_rows_hashes_and_old_closure_then_qfx_reopen(tmp_path):
    path = tmp_path / "saved50.db"
    before, prior = frozen50(path)
    assert migrations.upgrade_profile(path) == "v2_0051"
    after = path.read_bytes()
    assert migrations.upgrade_profile(path) == "v2_0051" and path.read_bytes() == after
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, before)
        assert store.account_closure_snapshot("retirement").current == prior
        assert store.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        store.audit_profile()
    backup = ProfileStore.snapshot_to(path, tmp_path / "backup.db")
    with ProfileStore.open(backup, read_only=True) as store:
        assert store.account_closure_snapshot("retirement").current == prior
        store.audit_profile()


@pytest.mark.parametrize("fail", ["after_ddl", "before_commit", "cancel"])
def test_failed_or_cancelled_migration_preserves_exact50_bytes(tmp_path, monkeypatch, fail):
    path = tmp_path / "saved50.db"
    frozen50(path)
    original = path.read_bytes()
    cancelled = [False]
    if fail == "after_ddl":
        monkeypatch.setattr(
            migrations,
            "_verify_protected_rows",
            lambda *_args, **_kw: (_ for _ in ()).throw(RuntimeError("Synthetic post-DDL refusal")),
        )
    elif fail == "before_commit":
        monkeypatch.setattr(
            migrations,
            "_before_commit",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("Synthetic precommit refusal")),
        )
    else:
        monkeypatch.setattr(migrations, "_before_commit", lambda *_args: cancelled.__setitem__(0, True))
    with pytest.raises((ProfileFormatError, RuntimeError), match="Synthetic|migration_cancelled"):
        migrations.upgrade_profile(path, cancelled=lambda: cancelled[0])
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as connection:
        assert migrations.inspect_revision(connection) == "v2_0050"
