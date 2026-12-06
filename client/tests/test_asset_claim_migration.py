"""Schema44 leaves every original43 assertion and proof byte unchanged."""

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
from parsetrail.core.profile_store import ProfileStore

FIXTURE = Path(__file__).with_name("fixtures") / "current_profile_0043_claim_refinements.sql.gz"


@pytest.mark.parametrize("fail", [False, True])
def test_43_to_44_preserves_old_rows_hashes_and_unanswered_state(tmp_path, monkeypatch, fail):
    sql = gzip.decompress(FIXTURE.read_bytes())
    metadata = json.loads(FIXTURE.with_name("current_profile_0043_claim_refinements.metadata.json").read_text())
    assert hashlib.sha256(sql).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "profile.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(sql.decode())
        assert migrations.inspect_revision(connection) == "v2_0043"
        protected = migrations._protected_rows(connection)
    original = path.read_bytes()
    if fail:

        def refuse(_connection):
            raise RuntimeError("Synthetic migration refusal")

        monkeypatch.setattr(migrations, "_before_commit", refuse)
        with pytest.raises(RuntimeError, match="Synthetic"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == original
        return
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(store.connection, protected)
        assert not store.connection.execute("SELECT * FROM AssetEventClaimChoices").fetchall()
        events = store.asset_events_snapshot().events
        assert all(event.has_claim is None for event in events)
        legacy_no = next(event for event in events if event.name == "Uninsured legacy loss")
        store.withdraw_asset_event(legacy_no.event_id, legacy_no.version, "Withdraw mistaken loss")
        claim = next(event for event in events if event.name == "Explicit legacy claim")
        before = tuple(store._active_journal_entries())
        result = store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    claim.kind,
                    claim.name,
                    claim.event_date,
                    "Explicitly affirm existing claim",
                    event_id=claim.event_id,
                    expected_version=claim.version,
                    claim_status=claim.claim_status,
                    insurer=claim.insurer,
                    expected_compensation_minor=claim.expected_compensation_minor,
                    receipts=tuple(AssetReceiptSelection(row.kind, row.identity) for row in claim.receipts),
                    has_claim=True,
                )
            )
        )
        assert not result.entry_keys and tuple(store._active_journal_entries()) == before
        assert store.asset_events_snapshot(event_id=claim.event_id).events[0].has_claim is True
        store.audit_profile()
    backup = tmp_path / "backup.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        store.audit_profile()
        assert store.asset_events_snapshot(event_id=claim.event_id).events[0].has_claim is True
