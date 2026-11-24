"""One verified loan landing retains facts/history and qualifies omitted searches."""

from dataclasses import replace

import parsetrail.core.v2_loan_setup as loan_setup_module
import pytest
from parsetrail.core.v2_loan_setup import funding_receipts_for_setup
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore

from .test_v2_loan_payments import PREFERENCES, _post, _profile
from .test_v2_loan_setup import setup_profile
from .test_v2_review_read_performance import _tamper


def test_landing_matches_full_component_proofs_history_and_statuses_without_candidate_graph(tmp_path, monkeypatch):
    path = tmp_path / "loan.db"
    _bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        _post(store, None, rows)
        source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        full = store.loan_review_snapshot(PREFERENCES, source_sha256=source)
        origination = store.origination_snapshot(source)
        setup = store.loan_setup_snapshot(source)
        resolution = store.resolution_snapshot(preferences=PREFERENCES)
        assert (
            full.bank_movements
            and full.candidates_prepared
            and origination.candidates_prepared
            and setup.candidates_prepared
        )
    before = path.read_bytes()
    calls = []
    verify = V2ProfileStore._verified_saved_import

    def checked(source, row, observations):
        calls.append(source)
        return verify(source, row, observations)

    def unused(*_args, **_kwargs):
        raise AssertionError("Loan landing must not enumerate unused bank/receipt/transfer candidates")

    monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", staticmethod(checked))
    monkeypatch.setattr(V2ProfileStore, "_transfer_movements", unused)
    with V2ProfileStore.open(path, read_only=True) as store:
        landing = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert landing.loan == replace(full, bank_movements=(), candidates_prepared=False)
        assert landing.origination == replace(origination, bank_movements=(), candidates_prepared=False)
        assert landing.setup == replace(setup, receipts=(), candidates_prepared=False)
        assert dict(landing.resolution_states) == {
            item.id: item.status for item in resolution.items if item.kind != "source"
        }
        assert landing.source_sha256 == source
        assert len(calls) == len(set(calls)) == 2
        assert (
            store._transfer_verified_sources is None
            and store._source_read_evidence is None
            and not store.connection.in_transaction
        )
    assert path.read_bytes() == before


def test_unprepared_setup_is_not_a_claim_of_missing_funding_and_full_writer_still_prepares(tmp_path):
    path = tmp_path / "setup.db"
    source, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        full = store.loan_setup_snapshot(source)
        assert full.rows[0].status == "ready" and funding_receipts_for_setup(full, full.rows[0].setup_id)
        landing = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert not landing.setup.candidates_prepared and landing.setup.receipts == ()
        assert landing.setup.rows == (replace(full.rows[0], status="waiting_for_funding"),)
        with pytest.raises(ProfileFormatError, match="candidates_not_prepared"):
            funding_receipts_for_setup(landing.setup, full.rows[0].setup_id)
        request = store.preview_loan_setup_funding(
            full.rows[0].setup_id,
            bank,
            expected_basis_sha256=landing.setup.basis_sha256,
            reason="Explicit borrowing review",
        )
        event = store.post_loan_setup_funding(request)
        landing = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert landing.setup.rows[0].status == "reviewed" and landing.setup.rows[0].event_id == event.event_id
        assert all(state == "matched" for _identity, state in landing.resolution_states)


def test_landing_subreads_share_one_snapshot_during_external_account_rename(tmp_path, monkeypatch):
    path = tmp_path / "coherent.db"
    source, _bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        assert store.connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    original = loan_setup_module.snapshot
    renamed = False

    def concurrent(store, *args, **kwargs):
        nonlocal renamed
        if not renamed:
            renamed = True
            with V2ProfileStore.open(path) as writer:
                current = next(account for account in writer.financial_accounts() if account.id == "loan")
                writer.update_financial_account(replace(current, name="Renamed during read"))
        return original(store, *args, **kwargs)

    monkeypatch.setattr(loan_setup_module, "snapshot", concurrent)
    with V2ProfileStore.open(path, read_only=True) as store:
        first = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert next(account for account in first.loan.accounts if account.id == "loan").name == "Personal loan"
        assert first.setup.rows[0].account_name == "Personal loan"
        assert first.loan.basis_sha256 == first.origination.basis_sha256 == first.setup.basis_sha256
        second = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert second.setup.rows[0].account_name == "Renamed during read"
        assert second.loan.basis_sha256 != first.loan.basis_sha256


@pytest.mark.parametrize("operation", ["landing", "full"])
def test_unselected_source_corruption_still_refuses_and_clears_operation(tmp_path, operation):
    path = tmp_path / "corrupt.db"
    bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        selected = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        other = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (bank,)
        ).fetchone()[0]
    _tamper(path, other, "Sources", "UPDATE Sources SET content=? WHERE sha256=?", lambda source: (b"changed", source))
    with V2ProfileStore.open(path, read_only=True) as store:
        with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
            if operation == "landing":
                store.loan_document_snapshot(PREFERENCES, source_sha256=selected)
            else:
                store.loan_review_snapshot(PREFERENCES, source_sha256=selected)
        assert (
            store._source_read_evidence is None
            and store._transfer_verified_sources is None
            and not store.connection.in_transaction
        )


def test_wrong_source_missing_source_and_cancelled_read_never_return_partial_landing(tmp_path):
    path = tmp_path / "wrong.db"
    bank, rows = _profile(path)
    with V2ProfileStore.open(path, read_only=True) as store:
        wrong = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (bank,)
        ).fetchone()[0]
        source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        with pytest.raises(ProfileFormatError, match="unsupported"):
            store.loan_document_snapshot(PREFERENCES, source_sha256=wrong)
        with pytest.raises(ProfileFormatError, match="source_missing"):
            store.loan_document_snapshot(PREFERENCES, source_sha256="0" * 64)
        calls = 0

        def cancel_after_source_pass():
            nonlocal calls
            calls += 1
            return calls > 3

        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.loan_document_snapshot(PREFERENCES, source_sha256=source, cancelled=cancel_after_source_pass)
        assert (
            store._source_read_evidence is None
            and store._transfer_verified_sources is None
            and not store.connection.in_transaction
        )


def test_full_manual_payment_read_verifies_archive_once_and_retains_complete_bank_candidates(tmp_path, monkeypatch):
    path = tmp_path / "full.db"
    _bank, rows = _profile(path)
    calls = []
    original = V2ProfileStore._verified_saved_import

    def verified(source, row, observations):
        calls.append(source)
        return original(source, row, observations)

    monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", staticmethod(verified))
    with V2ProfileStore.open(path, read_only=True) as store:
        source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        full = store.loan_review_snapshot(PREFERENCES, source_sha256=source)
        assert full.candidates_prepared and len(full.bank_movements) == 1 and len(full.components) == 1
        assert len(calls) == len(set(calls)) == 2
