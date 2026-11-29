"""Loan validation reuse remains local to an unchanged source read transaction."""

import pytest
from parsetrail.core.v2_evidence_reference import decode_source_allocation
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_storage_ids import observation_ids

from .test_v2_loan_payments import _post, _profile
from .test_v2_statement_summary_review import summary_source
from .v2_institution_helpers import add_test_financial_account


def posted_profile(path):
    _bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        event = _post(store, None, rows)
        add_test_financial_account(
            store, FinancialAccount("plan", "Retirement plan", "asset", "fidelity", product_type="investment")
        )
        summary = summary_source(store)
    return event, summary


def counted_history(store, monkeypatch):
    calls = []
    original = store._read_loan_history_uncached

    def checked():
        calls.append(1)
        return original()

    monkeypatch.setattr(store, "_read_loan_history_uncached", checked)
    return calls


def test_summary_uses_admitted_sql_without_replaying_loan_history_and_preserves_exact_journal(tmp_path, monkeypatch):
    path = tmp_path / "summary.db"
    event, summary = posted_profile(path)
    with V2ProfileStore.open(path) as store:
        calls = counted_history(store, monkeypatch)
        snapshot = store.statement_summary_snapshot(summary.source_sha256)
        assert snapshot.sections[0].status == "pending"
        assert calls == []
        assert store._source_read_loan_history is None
        assert store.loan_history() == (event,)
        proof = event.manifest.components[0]
        assert (proof.effective_date, proof.principal_minor, proof.interest_minor) == ("2026-01-15", 20000, 2000)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (1,)
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (0,)


def test_one_manifest_reuses_admitted_source_but_rechecks_bindings_and_corrections(tmp_path, monkeypatch):
    path = tmp_path / "manifest.db"
    event, _summary = posted_profile(path)
    with V2ProfileStore.open(path) as store:
        loads, corrections = [], []
        original_load, original_corrections = store.load_import, store._read_binding_corrections

        def load(*args, **kwargs):
            loads.append(args[0])
            return original_load(*args, **kwargs)

        def correction_history():
            corrections.append(1)
            return original_corrections()

        monkeypatch.setattr(store, "load_import", load)
        monkeypatch.setattr(store, "_read_binding_corrections", correction_history)
        store._loan_validate_source(event.manifest, active=True)
        assert loads == []
        assert corrections == []  # Current relational bindings do not replay correction history.
        store.connection.execute(
            "DELETE FROM SourceAccountBindings WHERE ledger_account_id=(SELECT id FROM Accounts WHERE key='loan')"
        )
        with pytest.raises(ProfileFormatError, match="loan_history_integrity"):
            store._loan_validate_source(event.manifest, active=True)


def test_rollback_refreshes_loan_history_and_current_source_guard(tmp_path, monkeypatch):
    from parsetrail.core.v2_transactions import transaction_scope

    path = tmp_path / "rollback.db"
    event, _summary = posted_profile(path)
    with V2ProfileStore.open(path) as store:
        calls = counted_history(store, monkeypatch)
        with transaction_scope(store, write=True):
            with store._verified_source_operation(retained_sources=frozenset()):
                assert store._read_loan_history()[0] == (event,)
                assert store._read_loan_history()[0] == (event,)
                assert len(calls) == 1
                with pytest.raises(RuntimeError, match="Rollback synthetic binding edit"):
                    with store._atomic_write("changed"):
                        store.connection.execute(
                            "DELETE FROM SourceAccountBindings WHERE ledger_account_id=(SELECT id FROM Accounts WHERE key='loan')"
                        )
                        # Historical interpretation stays discoverable; current
                        # source authorization is a separate preflight check.
                        assert store._read_loan_history()[0] == (event,)
                        with pytest.raises(ProfileFormatError, match="loan_history_integrity"):
                            store._loan_validate_source(event.manifest, active=True)
                        raise RuntimeError("Rollback synthetic binding edit")
                store._loan_validate_source(event.manifest, active=True)
                assert store._read_loan_history()[0] == (event,)
                assert store._read_loan_history()[0] == (event,)
                assert len(calls) == 3
        assert store._source_read_loan_history is None


def test_deferred_proof_context_transition_revalidates_loan_history(tmp_path, monkeypatch):
    path = tmp_path / "deferred.db"
    posted_profile(path)
    with V2ProfileStore.open(path) as store:
        calls = counted_history(store, monkeypatch)
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                first = store._read_loan_history()
                with store._deferred_dated_proof_validation():
                    assert store._read_loan_history() == first
                    assert store._read_loan_history() == first
                assert store._read_loan_history() == first
                assert len(calls) == 3
        finally:
            store.connection.execute("ROLLBACK")


@pytest.mark.parametrize(
    "flag",
    [
        "_account_anchors_mutating",
        "_source_interpretation_mutating",
        "_loan_mutating",
        "_transfer_mutating",
        "_origination_mutating",
    ],
)
def test_mutation_context_cannot_use_cached_history(tmp_path, monkeypatch, flag):
    path = tmp_path / "mutating.db"
    posted_profile(path)
    with V2ProfileStore.open(path) as store:
        calls = counted_history(store, monkeypatch)
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                first = store._read_loan_history()
                setattr(store, flag, True)
                try:
                    during = store._read_loan_history()
                    assert during == (((), ()) if flag == "_loan_mutating" else first)
                    assert store._source_read_loan_history is None
                finally:
                    setattr(store, flag, False)
                assert store._read_loan_history() == first
                assert len(calls) == 3
        finally:
            store.connection.execute("ROLLBACK")


def test_failed_validation_and_outer_exception_clear_cached_history(tmp_path, monkeypatch):
    path = tmp_path / "failure.db"
    posted_profile(path)
    with V2ProfileStore.open(path) as store:
        original = store._read_loan_history_uncached
        attempts = []

        def fail_first():
            result = original()
            attempts.append(1)
            if len(attempts) == 1:
                raise ProfileFormatError("loan_history_integrity")
            return result

        monkeypatch.setattr(store, "_read_loan_history_uncached", fail_first)
        store.connection.execute("BEGIN")
        try:
            with pytest.raises(RuntimeError, match="cancelled"):
                with store._verified_source_operation(retained_sources=frozenset()):
                    with pytest.raises(ProfileFormatError, match="loan_history_integrity"):
                        store._read_loan_history()
                    assert store._source_read_loan_history is None
                    store._read_loan_history()
                    assert len(attempts) == 2
                    raise RuntimeError("cancelled")
            assert store._source_read_loan_history is None
        finally:
            store.connection.execute("ROLLBACK")


def test_unselected_corrupt_loan_evidence_still_refuses_summary(tmp_path):
    path = tmp_path / "unselected.db"
    event, summary = posted_profile(path)
    import sqlite3

    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        reference = decode_source_allocation(event.manifest.components[0].row_id)
        stored_row = observation_ids(connection, (reference,))[reference]
        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_SourceObservations_update'"
        ).fetchone()[0]
        connection.execute("DROP TRIGGER immutable_SourceObservations_update")
        connection.execute(
            "UPDATE SourceObservations SET amount_minor=amount_minor+1 WHERE row_id=?",
            (stored_row,),
        )
        connection.execute(trigger)
    with pytest.raises(ProfileFormatError):
        V2ProfileStore.open(path)


def test_wal_commit_is_seen_in_next_scope_and_retirement_history_survives(tmp_path):
    path = tmp_path / "wal.db"
    event, _summary = posted_profile(path)
    with V2ProfileStore.open(path) as store:
        store.connection.execute("PRAGMA journal_mode=WAL")
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                assert store._read_loan_history()[0] == (event,)
                with V2ProfileStore.open(path) as other:
                    other.withdraw_reviewed_loan(
                        event.event_id, expected_event_version=event.version, reason="Withdraw whole synthetic event"
                    )
                assert store._read_loan_history()[0] == (event,)
        finally:
            store.connection.execute("ROLLBACK")
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                history = store._read_loan_history()
                assert history[0][0].status == "cancelled" and len(history[1]) == 1
                assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (2,)
        finally:
            store.connection.execute("ROLLBACK")
