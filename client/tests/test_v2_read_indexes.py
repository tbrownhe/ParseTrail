"""Complete financial read results are shared only inside their actual snapshot."""

import pytest
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .v2_institution_helpers import add_test_financial_account


def add_account(store, identity):
    add_test_financial_account(store, FinancialAccount(identity, identity, "asset", "synthetic"))


def test_account_and_opening_inventories_are_bulk_per_snapshot(tmp_path):
    with V2ProfileStore.create(tmp_path / "bulk.db") as store:
        for index in range(20):
            add_account(store, str(index))
        sql = []
        store.connection.set_trace_callback(sql.append)
        with transaction_scope(store):
            accounts = store.financial_accounts()
            for account in accounts:
                assert store.opening_decision(account.id) is None
                assert store.statement_source_reviews(account.id) == ()
                assert store._read_account_lifecycle(account.id) == ()
                assert store.effective_account_name(account.id) == account.name
        assert sum("FROM OpeningDecisions" in query for query in sql) == 1
        assert sum("FROM OpeningDecisionRevisions" in query for query in sql) == 1
        assert sum("FROM StatementSourceReviews" in query for query in sql) == 1
        assert sum("FROM AccountLifecycleDecisions" in query for query in sql) == 1
        assert sum(query == "SELECT original_key,reversal_key,reason FROM JournalRetirements" for query in sql) == 1
        assert sum(query == "SELECT id,name FROM Accounts" for query in sql) == 1


def test_read_cache_rebuilds_after_local_write_and_savepoint_rollback(tmp_path):
    with V2ProfileStore.create(tmp_path / "rollback.db") as store:
        add_account(store, "first")
        with transaction_scope(store, write=True):
            first = store._financial_account_index()
            assert set(first) == {"first"}
            with pytest.raises(RuntimeError, match="cancel"):
                with store._atomic_write("synthetic_cancel"):
                    add_account(store, "rolled-back")
                    assert set(store._financial_account_index()) == {"first", "rolled-back"}
                    raise RuntimeError("cancel")
            assert set(store._financial_account_index()) == {"first"}
            add_account(store, "saved")
            assert set(store._financial_account_index()) == {"first", "saved"}
            assert set(first) == {"first"}


def test_cached_account_snapshot_observes_external_commit_only_on_next_transaction(tmp_path):
    path = tmp_path / "external.db"
    with V2ProfileStore.create(path) as store:
        add_account(store, "first")
        store.connection.execute("PRAGMA journal_mode=WAL")
    with V2ProfileStore.open(path) as reader:
        with transaction_scope(reader):
            before = reader._financial_account_index()
            with V2ProfileStore.open(path) as writer:
                add_account(writer, "external")
            assert reader._financial_account_index() is before
            assert set(before) == {"first"}
        with transaction_scope(reader):
            assert set(reader._financial_account_index()) == {"first", "external"}


def test_cache_does_not_hide_malformed_builtin_after_write(tmp_path):
    with V2ProfileStore.create(tmp_path / "malformed.db") as store:
        with transaction_scope(store, write=True):
            store.financial_accounts()
            store.connection.execute("UPDATE Accounts SET name='wrong' WHERE id='builtin:loan-interest'")
            with pytest.raises(ValueError, match="builtin_category_integrity"):
                store.financial_accounts()
