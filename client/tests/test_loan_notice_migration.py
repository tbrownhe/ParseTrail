"""Schema41 notices migrate preserving every earlier row and byte."""

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.profile_store import BindingCorrectionTarget, ProfileStore

from .test_loan_notice_reviews import profile, save

FIXTURE = Path(__file__).with_name("fixtures") / "current_profile_0041_zero_notices.sql.gz"


@pytest.mark.parametrize("fail", [False, True])
def test_preserving_41_to_42_notice_schema_and_rollback(tmp_path, monkeypatch, fail):
    content = gzip.decompress(FIXTURE.read_bytes())
    metadata = json.loads(FIXTURE.with_name("current_profile_0041_zero_notices.metadata.json").read_text())
    assert hashlib.sha256(content).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "profile.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(content.decode())
        assert migrations.inspect_revision(connection) == "v2_0041"
        protected = migrations._protected_rows(connection)
    before = path.read_bytes()
    if fail:

        def refuse(_connection):
            raise RuntimeError("synthetic final refusal")

        monkeypatch.setattr(migrations, "_before_commit", refuse)
        with pytest.raises(RuntimeError, match="synthetic final refusal"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == before
        return
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    with ProfileStore.open(path, read_only=True) as store:
        migrations._verify_protected_rows(store.connection, protected)
        assert not store.loan_notice_history()
        assert not store.connection.execute("PRAGMA foreign_key_check").fetchall()
        store.audit_profile()


def test_active_notice_lock_is_visible_before_reassignment_and_correction(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        saved = save(store, rows)
        source = saved[0].source_sha256
        snapshot = store.accountless_binding_review_snapshot(source)
        assert "account_binding_has_loan_notice_review" in snapshot.ordinary_blockers_for_rows(rows)
        target = BindingCorrectionTarget(source, "file")
        correction = store.binding_correction_snapshot(target, destination_account_id="bank")
        assert "loan_notice_requires_reopening" in correction.blockers
        assert "account_binding_has_loan_notice_review" in correction.ordinary_blockers
        save(
            store,
            rows,
            action="reopened",
            reason="Inspect account assignment",
            revisions=tuple((r.row_id, r.revision_id) for r in saved),
        )
        snapshot = store.accountless_binding_review_snapshot(source)
        assert "account_binding_has_loan_notice_review" not in snapshot.ordinary_blockers_for_rows(rows)
