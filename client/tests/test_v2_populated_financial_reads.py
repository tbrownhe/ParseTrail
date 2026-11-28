"""Populated source/value reads preserve scalar claims without printed graphs."""

from datetime import date

import pytest
from parsetrail.core import v2_source_facts
from parsetrail.core.v2_financial_read_facts import ReportDate, ReportMoney, read_report_observations
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_loan_payments import _profile as loan_profile
from .test_v2_statement_summary_review import record, summary_source
from .v2_institution_helpers import add_test_financial_account


def scalar(row):
    def value(item):
        if item is None:
            return None
        return item.raw, getattr(item, "iso", getattr(item, "minor", None)), item.provenance

    return (
        row.row_id,
        row.source_sha256,
        row.section_id,
        row.row_role,
        row.date_role,
        value(row.date),
        value(row.transaction_date),
        value(row.posting_date_guess),
        value(row.amount),
        tuple((component.role, value(component.amount)) for component in row.components),
    )


def test_report_scalar_projection_matches_complete_dated_component_facts(tmp_path, monkeypatch):
    path = tmp_path / "projection.db"
    loan_profile(path)
    with V2ProfileStore.open(path) as store:
        add_test_financial_account(
            store, FinancialAccount("plan", "Plan", "asset", "fidelity", product_type="investment")
        )
        summary = summary_source(store)
        complete = v2_source_facts.read_source_observations(store.connection)
        with transaction_scope(store):
            projected = read_report_observations(store.connection)
        assert {row.row_id: scalar(row) for rows in projected.values() for row in rows} == {
            row.row_id: scalar(row) for row in complete
        }
        assert any(row.components for row in complete)

        def no_printed_graph(*_args, **_kwargs):
            raise AssertionError("Routine financial report expanded every printed observation")

        monkeypatch.setattr(v2_source_facts, "read_source_observations", no_printed_graph)
        report = store.account_positions(as_of=date(2026, 11, 27))
        assert all(account.position_debit_minor is None for account in report.accounts)
        assert store.statement_reconciliation_checks()
        # Selected source verification still owns its complete fact/proof reader.
        with pytest.raises(AssertionError, match="printed observation"):
            store.source_fact_context(summary.source_sha256)


@pytest.mark.parametrize("count", [5, 10, 20])
def test_many_reviewed_source_values_use_one_metadata_inventory(tmp_path, count):
    with V2ProfileStore.create(tmp_path / "populated.db") as store:
        add_test_financial_account(
            store, FinancialAccount("plan", "Plan", "asset", "fidelity", product_type="investment")
        )
        for index in range(count):
            evidence = summary_source(store, number=index)
            saved = record(store, evidence.source_sha256)
            assert saved.amount_minor == 14_000 and saved.value_date == date(2026, 1, 31)
        sql = []
        store.connection.set_trace_callback(sql.append)
        report = store.account_positions(as_of=date(2026, 11, 27))
        store.connection.set_trace_callback(None)
        position = report.accounts[0]
        assert position.position_debit_minor is None and position.opening_status == "missing"
        assert position.value_status == "known" and position.latest_dated_value.amount_minor == 14_000
        assert len(position.current_dated_values) == count
        assert not any(query.startswith("SELECT kind,tracking_scope FROM Accounts WHERE") for query in sql)
        assert not any(
            query.startswith("SELECT source_identity,source_identity_form FROM SourceAccountBindings WHERE")
            for query in sql
        )
        assert not any(query.startswith("SELECT ledger_account_id FROM SourceAccountBindings WHERE") for query in sql)
        assert not any(query.startswith("SELECT revision_id,opening_origin") for query in sql)
        assert (
            sum(
                query.startswith(
                    "SELECT lower(hex(s.sha256)),b.source_identity,b.source_identity_form,a.key FROM SourceAccountBindings"
                )
                for query in sql
            )
            == 1
        )
        assert sum(query.startswith("SELECT r.revision_id,a.key,lower(hex(s.sha256))") for query in sql) == 1


@pytest.mark.parametrize(
    "raw,iso,provenance",
    [
        ("01/01/2026", None, "observed"),
        (None, "2026-02-30", "assumed"),
        (None, "2026-01-01", "unknown"),
        (None, "2026-01-01", "unsupported"),
    ],
)
def test_scalar_dates_do_not_repair_malformed_or_unknown_claims(raw, iso, provenance):
    with pytest.raises(ValueError):
        ReportDate(raw, iso, provenance)


def test_nullable_scalar_money_dates_remain_unknown_and_zero_is_known():
    assert ReportDate(None, None, "unknown").iso is None
    assert ReportMoney("Not printed", None, "unknown").minor is None
    assert ReportMoney("$0.00", 0, "observed").minor == 0
    with pytest.raises(ValueError):
        ReportMoney("$0.00", 0, "unknown")


@pytest.mark.parametrize(
    "field,value,full_refuses",
    [
        ("amount_provenance", "unknown", True),
        ("date_provenance", "unknown", True),
        ("transaction_date_present", "invalid", True),
        ("row_role", "unsupported", False),
        ("date_role", "unsupported", False),
    ],
)
def test_malformed_relational_scalars_are_refused_without_repair(tmp_path, field, value, full_refuses):
    path = tmp_path / "malformed.db"
    loan_profile(path)
    with V2ProfileStore.open(path) as store:
        with pytest.raises(RuntimeError, match="rollback disposable probe"):
            with store._atomic_write("malformed_scalar_probe"):
                trigger = store.connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name='immutable_SourceObservations_update'"
                ).fetchone()[0]
                store.connection.execute("DROP TRIGGER immutable_SourceObservations_update")
                store.connection.execute(f"UPDATE SourceObservations SET {field}=?", (value,))
                store.connection.execute(trigger)
                with pytest.raises(ValueError):
                    read_report_observations(store.connection)
                if full_refuses:
                    with pytest.raises(ValueError):
                        v2_source_facts.read_source_observations(store.connection)
                raise RuntimeError("rollback disposable probe")
        with transaction_scope(store):
            assert read_report_observations(store.connection)
