"""Captured transfer endpoints remain exact without routine cold-proof decoding."""

import json
from dataclasses import asdict

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.storage_event_sides import (
    audit_side_facts,
    canonical_movement_payloads,
    read_loan_items,
    read_movements,
    read_origination_items,
)
from parsetrail.core.transactions import transaction_scope

from .test_loan_payments import PREFERENCES, _post, _profile
from .test_loan_setup import preview as setup_preview
from .test_loan_setup import setup_profile
from .test_origination import origination_profile
from .test_pending_transfers import designate, ordinary_profile
from .test_transaction_store import _tamper


def test_complete_typed_movement_reconstructs_exact_historical_canonical_bytes(tmp_path):
    path = tmp_path / "movement.db"
    evidence = ordinary_profile(path)
    with ProfileStore.open(path) as store:
        saved = designate(store, source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        assert read_movements(store.connection, "PendingTransferReviews") == {saved.revision_id: saved.movement}
        assert canonical_movement_payloads(store.connection, "PendingTransferReviews") == {
            saved.revision_id: json.dumps(asdict(saved.movement), sort_keys=True, separators=(",", ":"))
        }
        for table in ("PendingTransferReviews", "UnresolvedTransferLegs"):
            assert "movement_payload" not in {row[1] for row in store.connection.execute(f"PRAGMA table_info({table})")}
        assert store.connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_loan_endpoint_reads_distilled_gross_and_preserves_separate_principal_without_proof_decode(
    tmp_path, monkeypatch
):
    from parsetrail.core import loan_payments

    path = tmp_path / "loan.db"
    _bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        event = _post(store, None, rows)
        expected = read_loan_items(store.connection)
        assert len(expected) == 1 and expected[0].id == event.event_id and expected[0].gross_minor == 22000
        source_amount, principal, interest = store.connection.execute(
            "SELECT raw_amount_minor,principal_minor,interest_minor FROM LoanTransferComponents"
        ).fetchone()
        assert (source_amount, principal, interest) == (-22000, 20000, 2000)
        assert store.connection.execute("SELECT amount_minor FROM LoanSourceUses").fetchone()[0] == source_amount
        assert (
            store.connection.execute("SELECT amount_minor FROM DerivedFinancialObservations").fetchone()[0] == principal
        )

        def refuse(*_args, **_kwargs):
            pytest.fail("routine endpoint read decoded a cold loan manifest")

        monkeypatch.setattr(loan_payments, "decode_manifest", refuse)
        assert read_loan_items(store.connection) == expected


def test_origination_endpoint_read_does_not_decode_cold_manifest(tmp_path, monkeypatch):
    from parsetrail.core import origination

    path = tmp_path / "origination.db"
    _bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        frame = store.origination_snapshot()
        draft = store.preview_loan_funding(
            row,
            expected_basis_sha256=frame.basis_sha256,
            preferences=PREFERENCES,
            reason="Confirmed financing",
        )
        event = store.post_loan_origination(draft)
        expected = read_origination_items(store.connection)
        assert len(expected) == 1 and expected[0].id == event.event_id

        def refuse(*_args, **_kwargs):
            pytest.fail("routine endpoint read decoded a cold origination manifest")

        monkeypatch.setattr(origination, "history", refuse)
        monkeypatch.setattr(origination, "_history", refuse)
        assert read_origination_items(store.connection) == expected
        with transaction_scope(store):
            audit_side_facts(store.connection)


@pytest.mark.parametrize("table", ["LoanTransferFacts", "LoanTransferComponents", "LoanTransferEntries"])
def test_missing_specialist_fact_is_refused_even_when_cold_proof_remains(tmp_path, table):
    path = tmp_path / "missing.db"
    _bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        _post(store, None, rows)
        _tamper(store.connection, table, f"DELETE FROM {table}")
        with pytest.raises(ProfileFormatError, match="transfer_side_facts_integrity"):
            read_loan_items(store.connection)
        with pytest.raises(ProfileFormatError, match="transfer_side_facts_integrity"):
            audit_side_facts(store.connection)


@pytest.mark.parametrize("invalid_day", ["2026-02-30", "2026-W01-1"])
def test_invalid_typed_movement_date_is_refused(tmp_path, invalid_day):
    path = tmp_path / "invalid-day.db"
    evidence = ordinary_profile(path)
    with ProfileStore.open(path) as store:
        designate(store, source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        _tamper(
            store.connection, "PendingTransferFacts", "UPDATE PendingTransferFacts SET posting_date=?", (invalid_day,)
        )
        with pytest.raises(ProfileFormatError, match="transfer_side_facts_integrity"):
            read_movements(store.connection, "PendingTransferReviews")


@pytest.mark.parametrize(
    "table,sql",
    [
        (
            "LoanTransferFacts",
            "INSERT INTO LoanTransferFacts SELECT event_id+999,has_bank,component_count,entry_count,manifest_sha256,facts_sha256 FROM LoanTransferFacts",
        ),
        (
            "LoanTransferEntries",
            "INSERT INTO LoanTransferEntries SELECT event_id,ordinal+1,entry_id+999,canonical_sha256 FROM LoanTransferEntries",
        ),
        (
            "LoanSourceUses",
            "UPDATE LoanSourceUses SET amount_minor=amount_minor+1",
        ),
        (
            "JournalDerivedAllocations",
            "UPDATE JournalDerivedAllocations SET amount_minor=amount_minor+1",
        ),
    ],
)
def test_extra_or_orphan_members_and_conflated_gross_principal_are_refused(tmp_path, table, sql):
    path = tmp_path / "inventory.db"
    _bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        _post(store, None, rows)
        store.connection.execute("PRAGMA foreign_keys=OFF")
        try:
            _tamper(store.connection, table, sql)
        finally:
            store.connection.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(ProfileFormatError, match="transfer_side_facts_integrity"):
            read_loan_items(store.connection)


def test_normal_setup_and_resolution_preparation_do_not_decode_saved_cold_proofs(tmp_path, monkeypatch):
    from parsetrail.core import loan_payments, origination, storage_event_sides

    path = tmp_path / "preparation.db"
    _source, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_setup_funding(setup_preview(store, bank))
    with ProfileStore.open(path) as store:

        def refuse(*_args, **_kwargs):
            pytest.fail("routine preparation decoded a cold specialist proof")

        monkeypatch.setattr(loan_payments, "decode_manifest", refuse)
        monkeypatch.setattr(origination, "history", refuse)
        monkeypatch.setattr(origination, "_history", refuse)
        monkeypatch.setattr(storage_event_sides, "_loan_values", refuse)
        monkeypatch.setattr(storage_event_sides, "_origination_values", refuse)
        setup = store.loan_setup_snapshot()
        assert setup.rows[0].event_id == event.event_id and setup.rows[0].status == "reviewed"
        resolution = store.resolution_snapshot(preferences=PREFERENCES)
        assert next(item for item in resolution.items if item.id == event.event_id).status == "matched"
