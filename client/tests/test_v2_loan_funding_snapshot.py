"""Funding review reads complete evidence/history without unused candidates."""

import sqlite3
from datetime import date

import pytest
from parsetrail.core import v2_loan_setup, v2_origination
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore

from .test_v2_loan_setup import preview, setup_profile


@pytest.mark.parametrize("phase", ["pending", "reviewed", "withdrawn"])
def test_funding_read_matches_complete_snapshots_without_unused_candidates(tmp_path, monkeypatch, phase):
    path = tmp_path / "funding.db"
    _, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        if phase != "pending":
            event = store.post_loan_setup_funding(preview(store, bank))
            if phase == "withdrawn":
                store.withdraw_loan_setup_funding(
                    event.event_id, expected_version=event.version, reason="Correct synthetic borrowing"
                )
        expected = store.loan_setup_snapshot(), store.origination_snapshot().events

    with V2ProfileStore.open(path, read_only=True) as store:
        movements_calls = 0
        movements = store._transfer_movements

        def counted_movements(*args, **kwargs):
            nonlocal movements_calls
            movements_calls += 1
            return movements(*args, **kwargs)

        def unused_candidates(*_args, **_kwargs):
            raise AssertionError("Funding review does not need an origination candidate snapshot")

        monkeypatch.setattr(store, "_transfer_movements", counted_movements)
        monkeypatch.setattr(v2_origination, "snapshot", unused_candidates)
        statements = []
        store.connection.set_trace_callback(statements.append)
        before = store.connection.total_changes
        actual = store.loan_setup_funding_snapshot()
        assert actual == expected
        assert movements_calls == 1
        assert actual[0].rows[0].balance_minor == 10000
        assert actual[0].rows[0].balance_as_of == "2026-01-31"
        if phase != "pending":
            assert actual[1][0].effective_date == date(2026, 1, 15)
            assert actual[1][0].status == ("active" if phase == "reviewed" else "withdrawn")
        assert statements.count("BEGIN") == statements.count("ROLLBACK") == 1
        assert store.connection.total_changes == before
        assert not store.connection.in_transaction


def test_funding_read_refuses_nested_transaction_without_ending_it(tmp_path):
    from parsetrail.core.v2_transactions import TransactionOwnershipError

    path = tmp_path / "nested.db"
    setup_profile(path)
    with V2ProfileStore.open(path) as store:
        store.connection.execute("BEGIN")
        try:
            with pytest.raises(TransactionOwnershipError, match="profile_transaction_not_owned"):
                store.loan_setup_funding_snapshot()
            assert store.connection.in_transaction
        finally:
            store.connection.execute("ROLLBACK")


def test_funding_snapshot_reuses_verified_loan_history_only_during_its_read(tmp_path, monkeypatch):
    path = tmp_path / "bounded-history.db"
    _, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        store.post_loan_setup_funding(preview(store, bank))

    with V2ProfileStore.open(path, read_only=True) as store:
        original = store._read_loan_history_uncached
        calls = 0

        def counted_history():
            nonlocal calls
            calls += 1
            return original()

        monkeypatch.setattr(store, "_read_loan_history_uncached", counted_history)
        first = store.loan_setup_funding_snapshot()
        first_calls = calls
        assert first_calls == 1
        assert store._source_read_evidence is None
        assert store._source_read_loan_history is None
        assert store._source_read_epoch is None
        assert not store.connection.in_transaction
        assert store.loan_setup_funding_snapshot() == first
        assert calls == first_calls * 2
        assert store._source_read_loan_history is None


def test_funding_read_releases_transaction_if_final_history_read_fails(tmp_path, monkeypatch):
    path = tmp_path / "history-failure.db"
    setup_profile(path)
    original_snapshot = v2_loan_setup.snapshot
    original_history = v2_origination.history
    snapshot_finished = False

    def snapshot_then_fail_history(store):
        nonlocal snapshot_finished
        result = original_snapshot(store)
        snapshot_finished = True
        return result

    def fail_final_history(store):
        if snapshot_finished:
            assert store.connection.in_transaction
            raise ProfileFormatError("synthetic_final_history_failure")
        return original_history(store)

    monkeypatch.setattr(v2_loan_setup, "snapshot", snapshot_then_fail_history)
    monkeypatch.setattr(v2_origination, "history", fail_final_history)
    with V2ProfileStore.open(path, read_only=True) as store:
        before = store.connection.total_changes
        with pytest.raises(ProfileFormatError, match="synthetic_final_history_failure"):
            store.loan_setup_funding_snapshot()
        assert store.connection.total_changes == before
        assert not store.connection.in_transaction


@pytest.mark.parametrize("corruption", ["source", "history"])
def test_funding_read_refuses_corrupt_evidence_and_history_and_releases_transaction(tmp_path, corruption):
    path = tmp_path / "damaged.db"
    source, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        store.post_loan_setup_funding(preview(store, bank))
    table = "SourceOriginals" if corruption == "source" else "LoanOriginationEvents"
    with sqlite3.connect(path) as connection:
        trigger_name = f"immutable_{table}_update"
        trigger = connection.execute("SELECT sql FROM sqlite_master WHERE name=?", (trigger_name,)).fetchone()[0]
        connection.execute(f"DROP TRIGGER {trigger_name}")
        if corruption == "source":
            connection.execute(
                "UPDATE SourceOriginals SET content=? WHERE source_id=(SELECT id FROM Sources WHERE sha256=?)",
                (b"damaged synthetic source", bytes.fromhex(source)),
            )
        else:
            connection.execute("UPDATE LoanOriginationEvents SET reason='Changed synthetic review'")
        connection.execute(trigger)
    with pytest.raises(ProfileFormatError):
        with V2ProfileStore.open(path, read_only=True) as store:
            store.loan_setup_funding_snapshot()
