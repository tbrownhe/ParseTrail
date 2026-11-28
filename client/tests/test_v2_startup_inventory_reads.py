"""One pinned full admission and exact scalar document inventory reads."""

import sqlite3

import pytest
from parsetrail.core import source_evidence, v2_source_facts
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore, _DocumentObservation
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_ordinary_batch import DEFINITION, SOURCE
from .test_v2_ordinary_batch import _profile as ordinary_profile
from .test_v2_statement_summary_review import prepared, record, summary_source
from .test_v2_transaction_store import _tamper
from .v2_institution_helpers import add_test_financial_account


def _observe_connections(monkeypatch):
    original = sqlite3.connect
    opened, physical = [], []

    class ObservedConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if sql in {"PRAGMA quick_check", "PRAGMA foreign_key_check"}:
                physical.append((sql, self.in_transaction))
            return super().execute(sql, *args, **kwargs)

    def connect(database, *args, **kwargs):
        if "?mode=" in str(database):
            opened.append(str(database).rsplit("?mode=", 1)[-1])
        kwargs["factory"] = ObservedConnection
        return original(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    return opened, physical


def test_public_open_runs_full_physical_and_foreign_checks_once_in_pinned_audit(tmp_path, monkeypatch):
    path = tmp_path / "once.db"
    prepared(path)
    opened, physical = _observe_connections(monkeypatch)
    with V2ProfileStore.open(path):
        assert opened == ["ro", "rw"]
        assert physical == [("PRAGMA quick_check", True), ("PRAGMA foreign_key_check", True)]


def test_owner_open_is_not_admitted_until_its_explicit_full_audit(tmp_path, monkeypatch):
    path = tmp_path / "owner.db"
    prepared(path)
    _opened, physical = _observe_connections(monkeypatch)
    with V2ProfileStore.open(path, audit=False) as store:
        assert physical == []
        store.audit_profile()
        assert physical == [("PRAGMA quick_check", True), ("PRAGMA foreign_key_check", True)]


@pytest.mark.parametrize("change", ["version", "trigger"])
def test_incompatible_identity_or_schema_refuses_before_writable_connection(tmp_path, monkeypatch, change):
    path = tmp_path / "refused.db"
    prepared(path)
    with sqlite3.connect(path) as connection:
        if change == "version":
            connection.execute("PRAGMA user_version=31")
        else:
            connection.execute("DROP TRIGGER immutable_SourceFacts_update")
    before = path.read_bytes()
    opened, physical = _observe_connections(monkeypatch)
    with pytest.raises(ProfileFormatError, match="unsupported_profile_format|profile_schema_mismatch"):
        V2ProfileStore.open(path)
    assert opened == ["ro"] and physical == []
    assert path.read_bytes() == before


def test_fast_format_checks_never_replace_independent_evidence_admission(tmp_path):
    path = tmp_path / "corrupt-blob.db"
    prepared(path)
    with sqlite3.connect(path, isolation_level=None) as connection:
        _tamper(connection, "SourceOriginals", "UPDATE SourceOriginals SET content=x'00'")
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path)


def test_history_free_scope_check_does_not_scan_bindings_when_no_overlap_reviews_exist(tmp_path, monkeypatch):
    path = tmp_path / "scope.db"
    ordinary_profile(path)
    with V2ProfileStore.open(path) as store:

        def no_bindings(*_args, **_kwargs):
            raise AssertionError("Empty overlap-review set cannot lock any source row")

        monkeypatch.setattr(store, "account_bindings", no_bindings)
        assert not store.financial_account_scope_locked("cash")


def test_document_scalars_match_complete_fact_oracle_without_expanding_observation_graphs(tmp_path, monkeypatch):
    path = tmp_path / "inventory.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        record(store, first.source_sha256)
        summary_source(store, number=1, bound=False)
        summary_source(store, number=2)
        add_test_financial_account(store, FinancialAccount("cash", "Cash", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        cash = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
        store.import_source(SOURCE, DEFINITION, cash, suffix=".csv")
        store.bind_source_account(cash.source_sha256, "Checking A", "opaque", "cash")
        store.post_reviewed_cash_category(
            source_observation_reference(cash, cash.payload.rows[0].row_id),
            "expense:food",
            reason="Reviewed exact outlay",
        )
        unbound = SOURCE.replace(b"Coffee", b"Different coffee")
        extra = build_source_evidence(unbound, DEFINITION, suffix=".csv")
        store.import_source(unbound, DEFINITION, extra, suffix=".csv")
        original_inputs = store._document_summary_inputs
        original_full = store._financial_source_facts

        def no_observation_graph(*_args, **_kwargs):
            raise AssertionError("Document inventory expanded complete observation/evidence graphs")

        with transaction_scope(store), store._verified_source_operation():
            with monkeypatch.context() as guard:
                guard.setattr(v2_source_facts, "read_source_observations", no_observation_graph)
                guard.setattr(store, "_financial_source_facts", no_observation_graph)
                guard.setattr(source_evidence.SourceEvidence, "model_validate_json", no_observation_graph)
                projected = store.document_summaries()

            def full_inputs():
                headers, sections, rows, bindings = original_full()
                scalar_rows = {
                    source: [
                        _DocumentObservation(
                            row.row_id,
                            row.section_id,
                            row.source_account,
                            row.source_account_form,
                            row.row_role,
                            row.amount.minor,
                        )
                        for row in values
                    ]
                    for source, values in rows.items()
                }
                blockers = {}
                for item in v2_source_facts.read_source_qualifications(store.connection):
                    if item.kind == "summary_shape":
                        blockers.setdefault(item.source_sha256, []).append(item.code)
                return headers, sections, scalar_rows, bindings, blockers

            monkeypatch.setattr(store, "_document_summary_inputs", full_inputs)
            complete_oracle = store.document_summaries()
            monkeypatch.setattr(store, "_document_summary_inputs", original_inputs)
            assert projected == complete_oracle
            summary = {item.source_sha256: item for item in projected}
            assert summary[first.source_sha256].reviewed_summary_values == 1
            assert summary[cash.source_sha256].pending_activity_rows == 2
            assert summary[extra.source_sha256].unassigned_activity_rows == 3
            assert len(summary[first.source_sha256].overlapping_source_ids) == 1
