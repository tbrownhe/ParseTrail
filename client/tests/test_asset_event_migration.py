"""The new asset histories preserve every format42 fact, including rollback."""

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.profile_store import ProfileStore

FIXTURE = Path(__file__).with_name("fixtures") / "current_profile_0042_asset_events.sql.gz"


@pytest.mark.parametrize("failure", [False, True])
def test_preserving_42_to_43_and_atomic_refusal(tmp_path, monkeypatch, failure):
    content = gzip.decompress(FIXTURE.read_bytes())
    metadata = json.loads(FIXTURE.with_name("current_profile_0042_asset_events.metadata.json").read_text())
    assert hashlib.sha256(content).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "profile.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(content.decode())
        assert migrations.inspect_revision(connection) == "v2_0042"
        protected = migrations._protected_rows(connection)
    original = path.read_bytes()
    if failure:

        def fail(_connection):
            raise RuntimeError("synthetic migration failure")

        monkeypatch.setattr(migrations, "_before_commit", fail)
        with pytest.raises(RuntimeError, match="synthetic"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == original
        return
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    with ProfileStore.open(path, read_only=True) as store:
        migrations._verify_protected_rows(store.connection, protected)
        assert not store.asset_events_snapshot().events
        assert not store.connection.execute("PRAGMA foreign_key_check").fetchall()
        store.audit_profile()


def test_asset_histories_are_append_only(tmp_path):
    from .test_asset_events import gift

    with ProfileStore.create(tmp_path / "new.db") as store:
        gift(store)
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.connection.execute("UPDATE AssetEventRevisions SET reason='changed'")
        store.audit_profile()
