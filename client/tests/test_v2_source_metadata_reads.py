"""Finite closing proofs and basis hashes reuse only an exact owned snapshot."""

import hashlib
import json

import pytest
from parsetrail.core import v2_source_facts as facts
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_ordinary_batch import DEFINITION
from .test_v2_statement_summary_review import prepared, record, summary_source
from .test_v2_summary_value_performance import corrupt_referenced_closing

# Independent pre-optimization canonical input recipe. Neither memoization nor
# serializing each row once may change a saved review's meaning or hash bytes.
_BASIS_TABLES = (
    ("LoanEvents", "*"),
    ("LoanEventActions", "*"),
    ("LoanSourceUses", "*"),
    ("DerivedFinancialObservations", "*"),
    ("JournalDerivedAllocations", "*"),
    ("Sources", "sha256"),
    ("EvidenceSnapshots", "source_sha256,definition_sha256,sha256"),
    ("SourceObservations", "*"),
    ("Accounts", "*"),
    ("AccountConsolidations", "*"),
    ("SourceAccountBindings", "*"),
    ("FileAccountAssertions", "*"),
    ("RowAccountAssignments", "*"),
    ("BindingCorrections", "*"),
    ("JournalEntryFacts", "*"),
    ("JournalPostings", "*"),
    ("JournalPostingAllocations", "*"),
    ("CurrentJournalEntries", "*"),
    ("JournalAllocations", "*"),
    ("JournalCorrections", "*"),
    ("JournalRetirements", "*"),
    ("StatementSourceReviews", "*"),
    ("OpeningDecisions", "*"),
    ("OpeningDecisionRevisions", "*"),
    ("AccountDatedValues", "*"),
    ("DatedValueWithdrawals", "*"),
    ("AccountLifecycleDecisions", "*"),
    ("TransferEvents", "*"),
    ("TransferEventActions", "*"),
    ("TransferPairReviews", "*"),
    ("SourceInterpretationActions", "*"),
    ("PostedRepeatRepairs", "*"),
    ("SourceOverlapReviews", "*"),
)


def _canonical_basis_before_optimization(connection, rule):
    digest = hashlib.sha256(rule.encode())
    for table, columns in _BASIS_TABLES:
        digest.update(table.encode())
        rows = sorted(
            connection.execute(f"SELECT {columns} FROM {table}").fetchall(),
            key=lambda row: json.dumps(row, separators=(",", ":")),
        )
        for row in rows:
            digest.update(json.dumps(row, separators=(",", ":")).encode())
    return digest.hexdigest()


def test_closing_history_and_bound_candidates_need_no_observation_graph_or_binding_inventory(tmp_path, monkeypatch):
    path = tmp_path / "metadata.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, first.source_sha256)
        store.add_financial_account(FinancialAccount("cash", "Unrelated cash", "asset", "fidelity"))
        source = (
            "Date,Account,Description,Amount,ReportedBalance\n"
            + "".join(f"10/01/2026,Cash,Unrelated row {number},-$1.01,Unavailable\n" for number in range(120))
        ).encode()
        evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
        store.import_source(source, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Cash", "opaque", "cash")

        def unrelated_graph(*_args, **_kwargs):
            raise AssertionError("Closing proof expanded a transaction observation or account-binding inventory")

        monkeypatch.setattr(facts, "read_source_observations", unrelated_graph)
        monkeypatch.setattr(store, "current_account_bindings", unrelated_graph)
        with transaction_scope(store), store._verified_source_operation():
            assert store._read_dated_values("plan") == (value,)
            candidates = store._source_value_candidates("plan", source_sha256=first.source_sha256)
            assert len(candidates) == 1 and candidates[0].amount_minor == 14000
            assert candidates[0].proof == value.source_proof


def test_metadata_built_after_real_import_is_invalidated_by_savepoint_rollback(tmp_path):
    path = tmp_path / "rollback.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, first.source_sha256)
        with transaction_scope(store, write=True), store._verified_source_operation():
            before = set(store._financial_source_metadata()[0])
            with pytest.raises(RuntimeError, match="rollback added source"):
                with store._atomic_write("metadata_added_source"):
                    extra = summary_source(store, number=17)
                    assert set(store._financial_source_metadata()[0]) == before | {extra.source_sha256}
                    assert store._read_dated_values("plan") == (value,)
                    raise RuntimeError("rollback added source")
            assert set(store._financial_source_metadata()[0]) == before
            assert not store.connection.execute(
                "SELECT 1 FROM SourceFacts WHERE source_sha256=?", (extra.source_sha256,)
            ).fetchone()
            assert store._read_dated_values("plan") == (value,)
            assert len(store._source_value_candidates("plan")) == 1
        store.audit_profile()


def test_metadata_rechecks_changed_proof_at_each_local_write_epoch(tmp_path):
    path = tmp_path / "changed-proof.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, first.source_sha256)
        with transaction_scope(store, write=True), store._verified_source_operation():
            assert store._read_dated_values("plan") == (value,)
            with pytest.raises(RuntimeError, match="restore closing"):
                with store._atomic_write("metadata_changed_closing"):
                    corrupt_referenced_closing(store, first.source_sha256)
                    with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                        store._read_dated_values("plan")
                    raise RuntimeError("restore closing")
            assert store._read_dated_values("plan") == (value,)


def test_new_owned_snapshot_observes_outside_commit_without_local_total_changes(tmp_path):
    path = tmp_path / "outside.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        first_value = record(store, first.source_sha256)
        store.connection.execute("PRAGMA journal_mode=WAL")
        with transaction_scope(store), store._verified_source_operation():
            initial_changes = store.connection.total_changes
            assert set(store._financial_source_metadata()[0]) == {first.source_sha256}
            with V2ProfileStore.open(path) as other:
                second = summary_source(other, number=2)
                second_value = record(other, second.source_sha256)
            assert store.connection.total_changes == initial_changes
            assert set(store._financial_source_metadata()[0]) == {first.source_sha256}
            assert store._read_dated_values("plan") == (first_value,)
        with transaction_scope(store), store._verified_source_operation():
            assert store.connection.total_changes == initial_changes
            assert set(store._financial_source_metadata()[0]) == {first.source_sha256, second.source_sha256}
            assert store._read_dated_values("plan") == (second_value, first_value)
            assert len(store._source_value_candidates("plan")) == 2


def test_basis_bytes_match_original_recipe_and_scan_once_per_owned_epoch(tmp_path):
    path = tmp_path / "basis.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        record(store, first.source_sha256, reason='Exact "quoted" review \\ café € 😀')
        store.add_category_account("expense:unicode", 'Café "quoted" \\ € 😀', "expense")
        statements = []
        with transaction_scope(store):
            store.connection.set_trace_callback(statements.append)
            try:
                initial = store._reconciliation_rule_and_version()
                assert store._reconciliation_rule_and_version() == initial
            finally:
                store.connection.set_trace_callback(None)
            assert initial[1] == _canonical_basis_before_optimization(store.connection, initial[0])
            for table, columns in _BASIS_TABLES:
                assert statements.count(f"SELECT {columns} FROM {table}") == 1


def test_basis_dml_and_reverted_savepoint_never_reuse_transient_digest(tmp_path):
    path = tmp_path / "basis-rollback.db"
    prepared(path)
    with V2ProfileStore.open(path) as store, transaction_scope(store, write=True):
        initial = store._reconciliation_rule_and_version()
        with pytest.raises(RuntimeError, match="restore input set"):
            with store._atomic_write("basis_added_category"):
                store.add_category_account("expense:temporary", "Temporary category", "expense")
                changed = store._reconciliation_rule_and_version()
                assert changed != initial
                assert changed[1] == _canonical_basis_before_optimization(store.connection, changed[0])
                raise RuntimeError("restore input set")
        assert store._reconciliation_rule_and_version() == initial


def test_basis_new_wal_snapshot_rehashes_outside_commit(tmp_path):
    path = tmp_path / "basis-outside.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        store.connection.execute("PRAGMA journal_mode=WAL")
        with transaction_scope(store):
            initial = store._reconciliation_rule_and_version()
            epoch = store.connection.total_changes
            with V2ProfileStore.open(path) as other:
                other.add_category_account("expense:outside", "Outside commit", "expense")
            assert store._reconciliation_rule_and_version() == initial
        with transaction_scope(store):
            assert store.connection.total_changes == epoch
            changed = store._reconciliation_rule_and_version()
            assert changed != initial
            assert changed[1] == _canonical_basis_before_optimization(store.connection, changed[0])


def test_dated_history_reuses_postwrite_epoch_and_still_rejects_changed_proof(tmp_path, monkeypatch):
    path = tmp_path / "dated-after-write.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        first_value = record(store, first.source_sha256)
        with transaction_scope(store, write=True), store._verified_source_operation():
            assert store._read_dated_values("plan") == (first_value,)
            second = summary_source(store, number=23)
            second_value = record(store, second.source_sha256)
            store.add_category_account("expense:epoch", "New local write epoch", "expense")
            reads = []
            original = store._read_dated_values_uncached

            def uncached():
                reads.append(True)
                return original()

            monkeypatch.setattr(store, "_read_dated_values_uncached", uncached)
            expected = (second_value, first_value)
            assert store._read_dated_values("plan") == expected
            assert store._read_dated_values("plan") == expected
            assert len(reads) == 1
            with pytest.raises(RuntimeError, match="restore proof"):
                with store._atomic_write("dated_postwrite_changed_proof"):
                    corrupt_referenced_closing(store, first.source_sha256)
                    with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                        store._read_dated_values("plan")
                    raise RuntimeError("restore proof")
            assert store._read_dated_values("plan") == expected
