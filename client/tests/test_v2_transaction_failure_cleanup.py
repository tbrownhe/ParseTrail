"""Failed transaction cleanup preserves the original and uncertain outcomes."""

import sqlite3
from types import SimpleNamespace

import pytest
from parsetrail.core.v2_transactions import snapshot_generation, transaction_scope


class FaultConnection(sqlite3.Connection):
    fail_commit = False
    commit_happens = False
    fail_rollback = False
    original = None

    def execute(self, sql, parameters=()):
        if sql == "COMMIT" and self.fail_commit:
            if self.commit_happens:
                super().execute(sql, parameters)
            raise self.original
        if sql == "ROLLBACK" and self.fail_rollback:
            raise sqlite3.OperationalError("injected cleanup failure")
        return super().execute(sql, parameters)


@pytest.mark.parametrize("commit_happens,cleanup_fails", [(False, False), (False, True), (True, False)])
def test_commit_error_invalidates_caches_and_preserves_uncertain_commit(commit_happens, cleanup_fails):
    connection = sqlite3.connect(":memory:", isolation_level=None, factory=FaultConnection)
    connection.execute("CREATE TABLE facts(value INTEGER)")
    invalidated = []
    store = SimpleNamespace(connection=connection, _invalidate_rollback_caches=lambda: invalidated.append(True))
    failure = sqlite3.OperationalError("injected commit completion failure")
    connection.original = failure
    connection.fail_commit = True
    connection.commit_happens = commit_happens
    connection.fail_rollback = cleanup_fails
    try:
        with pytest.raises(sqlite3.OperationalError) as caught:
            with transaction_scope(store, write=True):
                connection.execute("INSERT INTO facts VALUES (1)")
        assert caught.value is failure
        assert invalidated == [True]
        assert snapshot_generation(connection) is None
        assert connection.in_transaction == (not commit_happens and cleanup_fails)
        # A lost COMMIT response can leave the write committed. The error must
        # propagate so a caller reconciles instead of announcing a rollback.
        if not connection.in_transaction:
            assert connection.execute("SELECT COUNT(*) FROM facts").fetchone() == (int(commit_happens),)
    finally:
        connection.close()


def test_original_write_error_survives_a_second_failure_during_rollback():
    connection = sqlite3.connect(":memory:", isolation_level=None, factory=FaultConnection)
    connection.execute("CREATE TABLE facts(value INTEGER)")
    invalidated = []
    store = SimpleNamespace(connection=connection, _invalidate_rollback_caches=lambda: invalidated.append(True))
    failure = ValueError("original write refused")
    connection.fail_rollback = True
    try:
        with pytest.raises(ValueError) as caught:
            with transaction_scope(store, write=True):
                connection.execute("INSERT INTO facts VALUES (1)")
                raise failure
        assert caught.value is failure
        assert invalidated == [True]
        assert snapshot_generation(connection) is None
        assert connection.in_transaction
    finally:
        connection.close()
