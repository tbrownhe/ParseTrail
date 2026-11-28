"""Exact basis reuse is scoped to owned snapshots or certified actor reads."""

import sqlite3

import pytest
from parsetrail.core import v2_import_accounts as imports
from parsetrail.core.v2_account_consolidation import account_lookup
from parsetrail.core.v2_profile_service import ProfileOperation, ProfileService
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_read_certificates import certified_read_generation
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_import_accounts import proposal
from .test_v2_statement_journal_comparison import _profile
from .test_v2_statement_reconciliation import _review_and_post
from .v2_institution_helpers import add_test_financial_account


def _trace_basis(store, _args=None, _cancelled=None):
    sql = []
    store.connection.set_trace_callback(sql.append)
    try:
        basis = store._reconciliation_rule_and_version()
    finally:
        store.connection.set_trace_callback(None)
    if not store._audit_in_progress:
        assert not any("FROM LoanEvents" in query for query in sql)
    return basis, sum(query == "SELECT reconciliation_revision FROM ProfileState WHERE singleton=1" for query in sql)


def test_actor_reuses_exact_digest_only_on_unchanged_certified_reads(tmp_path):
    path = tmp_path / "basis.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        _review_and_post(store, evidence)
        oracle = store._reconciliation_rule_and_version()

    def save(store, _args, _cancelled):
        assert certified_read_generation(store.connection) is None
        check = store.statement_reconciliation_checks()[0]
        return store.save_reconciliation_decision(
            "cash",
            evidence.source_sha256,
            expected_input_version=check.input_version,
            reason="Exact synthetic reviewed endpoints",
        ).input_version

    def rename(store, _args, _cancelled):
        store.rename_category_account("expense:other", "Changed synthetic name")

    def failed_write(store, _args, _cancelled):
        store.rename_category_account("expense:other", "Must roll back")
        raise RuntimeError("synthetic append failure")

    def independent_audit_digest(store, _args, _cancelled):
        previous = store._audit_in_progress
        store._audit_in_progress = True
        try:
            return _trace_basis(store)
        finally:
            store._audit_in_progress = previous

    service = ProfileService(
        path,
        {
            "basis": ProfileOperation(_trace_basis),
            "save": ProfileOperation(save, write=True),
            "rename": ProfileOperation(rename, write=True),
            "failed": ProfileOperation(failed_write, write=True),
            "audit_digest": ProfileOperation(independent_audit_digest, evidence_access=True),
        },
    )
    try:
        service.ready.result(10)
        first = service.submit("basis").result(10).value
        second = service.submit("basis").result(10).value
        assert first == (oracle, 1)
        assert second == (oracle, 0)
        assert service.submit("audit_digest").result(10).value == (oracle, 1)
        with pytest.raises(RuntimeError, match="synthetic append failure"):
            service.submit("failed").result(10)
        assert service.submit("basis").result(10).value == (oracle, 1)
        assert service.submit("save").result(10).value == oracle[1]
        # Saving history may conservatively evict the cache; exact input identity
        # must remain unchanged rather than adopting the overall commit revision.
        after_save = service.submit("basis").result(10).value
        assert after_save[0] == oracle
        assert service.submit("basis").result(10).value == (oracle, 0)
        service.submit("rename").result(10)
        changed = service.submit("basis").result(10).value
        assert changed[0] != oracle and changed[1] == 1
        assert service.submit("basis").result(10).value == (changed[0], 0)
        with sqlite3.connect(path) as outside:
            outside.execute("UPDATE Accounts SET name='Outside name' WHERE key='expense:other'")
        external = service.submit("basis").result(10).value
        assert external[0] != changed[0] and external[1] == 1
    finally:
        assert service.close(10)


def test_standalone_snapshots_and_rollback_do_not_receive_actor_certificate(tmp_path):
    with V2ProfileStore.create(tmp_path / "standalone.db") as store:
        assert certified_read_generation(store.connection) is None
        with transaction_scope(store):
            first = _trace_basis(store)
            assert _trace_basis(store) == (first[0], 0)
        with transaction_scope(store):
            assert _trace_basis(store) == first
        with transaction_scope(store, write=True):
            first = _trace_basis(store)
            store.connection.execute("SAVEPOINT temporary")
            store.connection.execute("UPDATE Accounts SET name='Changed' WHERE key='builtin:loan-interest'")
            store.connection.execute("ROLLBACK TO temporary")
            store._invalidate_rollback_caches()
            store.connection.execute("RELEASE temporary")
            assert _trace_basis(store) == first


def test_import_commit_constructs_basis_once_and_rechecks_later_mutations(tmp_path, monkeypatch):
    calls = []
    original = imports._uncached_basis

    def counted(store):
        calls.append(1)
        return original(store)

    monkeypatch.setattr(imports, "_uncached_basis", counted)
    with V2ProfileStore.create(tmp_path / "import.db") as store:
        catalog, review, plan, prepared = proposal(store)
        assert len(calls) == 1
        result = imports.commit_import_accounts(store, prepared, catalog, plan)
        assert result.status == "imported"
        assert len(calls) == 2  # explicit freshness and rebuilt review share one pass
        assert review.basis_sha256 != imports._basis(store)


@pytest.mark.parametrize("size", [10, 20, 40])
def test_account_number_inventory_reads_once_per_epoch(tmp_path, size):
    with V2ProfileStore.create(tmp_path / "numbers.db") as store:
        for index in range(size):
            add_test_financial_account(
                store,
                FinancialAccount(
                    f"a{index}",
                    f"Account {index}",
                    "asset",
                    "synthetic",
                    full_account_number=f"{index:012}",
                ),
            )
        sql = []
        with transaction_scope(store):
            store.connection.set_trace_callback(sql.append)
            try:
                for index in range(size):
                    assert store.account_numbers(f"a{index}") == (f"{index:012}",)
                assert store.account_numbers("missing") == ()
                lookup = account_lookup(store)
                with pytest.raises(TypeError):
                    lookup.numbers["a0"] = ()
            finally:
                store.connection.set_trace_callback(None)
        binding_reads = [
            q for q in sql if q.startswith("SELECT lower(hex(s.sha256)),b.source_identity,b.source_identity_form,a.key")
        ]
        assert len(binding_reads) == 1


def test_import_basis_invalidates_on_local_write_and_rollback(tmp_path):
    with V2ProfileStore.create(tmp_path / "rollback.db") as store:
        with transaction_scope(store, write=True):
            original = imports._basis(store)
            store.connection.execute("SAVEPOINT draft")
            store.connection.execute("UPDATE Accounts SET name='Different' WHERE role='category'")
            changed = imports._basis(store)
            assert changed != original
            store.connection.execute("ROLLBACK TO draft")
            store._invalidate_rollback_caches()
            store.connection.execute("RELEASE draft")
            assert imports._basis(store) == original
