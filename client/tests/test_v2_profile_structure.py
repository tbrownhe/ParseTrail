"""Structural startup checks preserve pinned ownership without evidence admission."""

import sqlite3

import pytest
from parsetrail.core import v2_profile_store
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_transactions import snapshot_generation, transaction_scope

from .test_v2_statement_summary_review import prepared
from .test_v2_transaction_store import _tamper


def test_structure_checks_are_pinned_but_do_not_read_archive_or_decode_evidence(tmp_path, monkeypatch):
    path = tmp_path / "structure.db"
    prepared(path)
    with V2ProfileStore.open(path, audit=False) as store:
        original = v2_profile_store._check_format
        calls = []

        def checked(connection, **kwargs):
            assert connection.in_transaction
            assert snapshot_generation(connection) is not None
            calls.append(kwargs)
            return original(connection, **kwargs)

        def no_audit(*_args, **_kwargs):
            raise AssertionError("Structural policy requested complete evidence admission")

        def authorize(action, table, column, *_args):
            if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        monkeypatch.setattr(v2_profile_store, "_check_format", checked)
        monkeypatch.setattr(store, "_iter_verified_imports", no_audit)
        store.connection.set_authorizer(authorize)
        store.check_profile_structure()
        assert calls == [{}]
        assert not store.connection.in_transaction
        assert not store._audit_in_progress
        with transaction_scope(store, write=False):
            generation = snapshot_generation(store.connection)
            store.check_profile_structure()
            assert store.connection.in_transaction
            assert snapshot_generation(store.connection) is generation
        store.connection.set_authorizer(None)


@pytest.mark.parametrize("cancel_at", [1, 2, 3])
def test_structure_cancellation_rolls_back_owned_snapshot(tmp_path, cancel_at):
    path = tmp_path / "cancel.db"
    prepared(path)
    with V2ProfileStore.open(path, audit=False) as store:
        count = 0

        def cancelled():
            nonlocal count
            count += 1
            return count == cancel_at

        with pytest.raises(ProfileFormatError, match="profile_audit_cancelled"):
            store.check_profile_structure(cancelled=cancelled)
        assert not store.connection.in_transaction
        store.check_profile_structure()


def test_structure_pass_never_substitutes_for_explicit_source_audit(tmp_path):
    path = tmp_path / "damaged-evidence.db"
    prepared(path)
    with sqlite3.connect(path, isolation_level=None) as connection:
        _tamper(connection, "SourceOriginals", "UPDATE SourceOriginals SET content=zeroblob(length(content))")
    with V2ProfileStore.open(path, audit=False) as store:
        store.check_profile_structure()
        with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
            store.audit_profile()
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path)


@pytest.mark.parametrize("change", ["identity", "revision", "metadata", "trigger"])
def test_structure_refuses_current_identity_revision_metadata_and_schema_damage(tmp_path, change):
    path = tmp_path / "damaged-structure.db"
    prepared(path)
    with V2ProfileStore.open(path, audit=False) as store:
        if change == "identity":
            store.connection.execute("UPDATE ProfileState SET profile_id='invalid'")
        elif change == "revision":
            store.connection.execute("DELETE FROM ProfileState")
        elif change == "metadata":
            store.connection.execute(
                "UPDATE Accounts SET product_type='tangible_asset',institution_id=(SELECT id FROM Institutions WHERE key='chase') WHERE role='financial'"
            )
        else:
            store.connection.execute("DROP TRIGGER immutable_SourceFacts_update")
        with pytest.raises(ProfileFormatError):
            store.check_profile_structure()
        assert not store.connection.in_transaction
