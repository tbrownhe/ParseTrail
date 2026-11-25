"""Specialist commands consume admitted facts and respect their transaction owner."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.source_evidence import ObservationEvidence, SourceEvidence
from parsetrail.core.v2_loan_document import snapshot as document_snapshot
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_report_export import write_reviewed_journal_workbook
from parsetrail.core.v2_source_facts import read_source_facts, read_source_sections
from parsetrail.core.v2_source_values import decode_source_value_proof, make_source_value_proof, proof_payload
from parsetrail.core.v2_transactions import TransactionOwnershipError, command_transaction
from parsetrail.gui.v2_loan_payment_review import component_details

from .test_v2_loan_payments import PREFERENCES, _post, _profile
from .test_v2_loan_setup import preview as setup_preview
from .test_v2_loan_setup import setup_profile
from .test_v2_origination import origination_profile, preview
from .test_v2_statement_summary_review import prepared


def _deny_full_evidence(store, monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("ordinary specialist command accessed full source evidence")

    monkeypatch.setattr(store, "load_import", forbidden)
    for model in (SourceEvidence, ObservationEvidence):
        monkeypatch.setattr(model, "model_validate", forbidden)
        monkeypatch.setattr(model, "model_validate_json", forbidden)

    def authorize(action, table, column, *_args):
        if (
            action == sqlite3.SQLITE_READ
            and table in {"Sources", "Definitions", "EvidenceSnapshots"}
            and column == "content"
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    store.connection.set_authorizer(authorize)


def test_payment_document_post_history_details_and_export_use_sql_facts(tmp_path, monkeypatch):
    path = tmp_path / "loan.db"
    bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        _deny_full_evidence(store, monkeypatch)
        frame = document_snapshot(store, PREFERENCES, source_sha256=source)
        assert len(frame.loan.components) == 1
        event = _post(store, bank, rows)
        assert (event.manifest.principal_minor, event.manifest.interest_minor) == (20000, 2000)
        assert "Printed gross" in component_details(event.manifest.components[0])
        report = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2026, 2, 1))
        write_reviewed_journal_workbook(report, tmp_path / "reviewed.xlsx")
        assert store.loan_history() == (event,)
        store.connection.set_authorizer(None)


@pytest.mark.parametrize("owned", [False, True])
def test_origination_post_and_retirement_share_explicit_owner(tmp_path, monkeypatch, owned):
    path = tmp_path / "origination.db"
    _bank, row = origination_profile(path)
    with V2ProfileStore.open(path) as store:
        _deny_full_evidence(store, monkeypatch)
        request = preview(store, row)
        if owned:
            store.connection.execute("BEGIN IMMEDIATE")
            with command_transaction(store.connection, write=True):
                event = store.post_loan_origination(request)
                assert store.connection.in_transaction
                assert store.post_loan_origination(request) == event
            store.connection.execute("COMMIT")
        else:
            event = store.post_loan_origination(request)
            assert not store.connection.in_transaction
            assert store.post_loan_origination(request) == event
        assert event.principal_minor == 1000000
        if owned:
            store.connection.execute("BEGIN IMMEDIATE")
            with command_transaction(store.connection, write=True):
                store.withdraw_loan_origination(
                    event.event_id, expected_version=event.version, reason="Correct allocation"
                )
                assert store.connection.in_transaction
            store.connection.execute("COMMIT")
        else:
            store.withdraw_loan_origination(event.event_id, expected_version=event.version, reason="Correct allocation")
        assert not store._active_journal_entries()
        assert store.origination_snapshot().events[0].status == "withdrawn"
        store.connection.set_authorizer(None)


def test_unknown_manual_transaction_cannot_post_origination(tmp_path):
    path = tmp_path / "unknown-owner.db"
    _bank, row = origination_profile(path)
    with V2ProfileStore.open(path) as store:
        request = preview(store, row)
        store.connection.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(TransactionOwnershipError, match="origination_requires_committed_snapshot"):
                store.post_loan_origination(request)
            assert store.connection.execute("SELECT count(*) FROM LoanOriginationEvents").fetchone() == (0,)
        finally:
            store.connection.execute("ROLLBACK")


def test_changed_admitted_component_reference_refuses_before_financial_write(tmp_path, monkeypatch):
    path = tmp_path / "changed-proof.db"
    _bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        manifest = store.loan_payment_preview(None, rows, preferences=PREFERENCES).manifest
        changed = replace(manifest, components=(replace(manifest.components[0], evidence_sha256="f" * 64),))
        _deny_full_evidence(store, monkeypatch)
        with pytest.raises(ProfileFormatError, match="loan_history_integrity"):
            store._loan_validate_source(changed, active=True)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM LoanSourceUses").fetchone() == (0,)
        store.connection.set_authorizer(None)


def test_setup_post_retry_and_withdrawal_leave_command_transaction_open(tmp_path, monkeypatch):
    path = tmp_path / "setup.db"
    _source, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        _deny_full_evidence(store, monkeypatch)
        request = setup_preview(store, bank)
        store.connection.execute("BEGIN IMMEDIATE")
        with command_transaction(store.connection, write=True):
            event = store.post_loan_setup_funding(request)
            assert store.post_loan_setup_funding(request) == event
            assert store.connection.in_transaction
        store.connection.execute("COMMIT")
        assert event.principal_minor == 10000
        assert sum(posting.amount_minor for entry in store._active_journal_entries() for posting in entry.postings) == 0
        store.connection.execute("BEGIN IMMEDIATE")
        with command_transaction(store.connection, write=True):
            store.withdraw_loan_origination(event.event_id, expected_version=event.version, reason="Correct funding")
            assert store.connection.in_transaction
        store.connection.execute("COMMIT")
        assert store._active_journal_entries() == ()
        store.connection.set_authorizer(None)


def test_source_value_proof_uses_typed_section_reference_without_evidence(tmp_path, monkeypatch):
    path = tmp_path / "summary.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        facts = read_source_facts(store.connection, evidence.source_sha256)
        section = read_source_sections(store.connection, evidence.source_sha256)[0]
        _deny_full_evidence(store, monkeypatch)
        proof = make_source_value_proof(facts, section, financial_kind="asset", tracking_scope="account_total")
        assert proof.section_id == section.section_id
        assert (proof.amount_minor, proof.value_date.iso) == (14000, "2026-01-31")
        assert decode_source_value_proof(proof_payload(proof)) == proof
        with pytest.raises(ValueError, match="source_value_fact_type_required"):
            make_source_value_proof(
                evidence, evidence.payload.accounts[0], financial_kind="asset", tracking_scope="account_total"
            )
        with pytest.raises(ValueError, match="source_value_scope_or_kind_mismatch"):
            make_source_value_proof(
                facts, replace(section, source_sha256="f" * 64), financial_kind="asset", tracking_scope="account_total"
            )
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        store.connection.set_authorizer(None)
