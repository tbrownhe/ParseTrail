"""Explicit HSA cash-component transfer review never invents another account side."""

from datetime import date, timedelta

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transfer_batch import plan_unique_transfers

from .test_v2_hsa_cash_dialog import hsa_source as hsa_source
from .test_v2_hsa_cash_dialog import profile
from .test_v2_ordinary_changes import _preview
from .test_v2_pending_transfers import designate
from .test_v2_transfers import BANK_DEFINITION
from .v2_institution_helpers import add_test_financial_account

PREFERENCES = V2Preferences()


def hsa_rows(evidence):
    return tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.accounts[0].rows)


def import_bank(store, evidence, row_index):
    row = evidence.payload.accounts[0].rows[row_index]
    day = date.fromisoformat(row.date.iso) - timedelta(days=1)
    amount = -row.amount.minor
    money = ("-" if amount < 0 else "") + f"${abs(amount) // 100}.{abs(amount) % 100:02d}"
    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        f"{day:%m/%d/%Y},Checking A,Observed bank movement,{money},Unavailable\n"
    ).encode()
    bank = build_source_evidence(raw, BANK_DEFINITION, suffix=".csv")
    store.import_source(raw, BANK_DEFINITION, bank, suffix=".csv")
    add_test_financial_account(store, FinancialAccount("bank", "Synthetic checking", "asset", "synthetic"))
    store.bind_source_account(bank.source_sha256, "Checking A", "opaque", "bank")
    return source_observation_reference(bank, bank.payload.rows[0].row_id), day


def test_batch_designation_retry_withdraw_backup_and_audit_preserve_cash_scope(tmp_path, hsa_source):
    path = tmp_path / "hsa.db"
    evidence = profile(path, hsa_source)
    ids = hsa_rows(evidence)
    with V2ProfileStore.open(path) as store:
        frame = store.ordinary_change_snapshot(preferences=PREFERENCES)
        assert len(frame.rows) == len(ids) == 3
        assert all("transfer" in cap.allowed_purposes for cap in frame.capabilities)
        assert all(
            "asset_purchase" not in cap.allowed_purposes and "asset_purchase_return" not in cap.allowed_purposes
            for cap in frame.capabilities
        )
        source = store.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
        assert set(source.transfer_eligible_row_ids) == set(ids)
        preview = _preview(
            store, tuple(OrdinaryChangeSelection(row, "classify", "transfer") for row in ids), frame=frame
        )
        assert store.connection.execute("SELECT count(*) FROM PendingTransferReviews").fetchone() == (0,)
        assert store._active_journal_entries() == ()
        saved = store.post_ordinary_changes(preview)
        assert not saved.already_saved
        assert store.post_ordinary_changes(preview).already_saved
        pending = store.pending_transfer_snapshot()
        assert len(pending.rows) == 3 and all(item.status == "waiting" for item in pending.rows)
        assert all(item.review.movement.tracking_scope == "cash_component" for item in pending.rows)
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        assert set(store.resolution_snapshot(preferences=PREFERENCES).pending_raw_item_ids) == {
            "row:" + row for row in ids
        }
        assert not store.pending_transfer_match_snapshot(preferences=PREFERENCES).candidates
        withdrawal = _preview(store, (OrdinaryChangeSelection(ids[0], "needs_review"),))
        store.post_ordinary_changes(withdrawal)
        assert store._active_journal_entries() == ()
        assert (
            next(item for item in store.pending_transfer_snapshot().rows if item.row_id == ids[0]).status == "withdrawn"
        )
        assert store.load_import(evidence.source_sha256).evidence == evidence
    backup = tmp_path / "backup.db"
    V2ProfileStore.snapshot_to(path, backup)
    with V2ProfileStore.open(backup) as store:
        store.audit_profile()
        assert len(store.pending_transfer_snapshot().history) == 4
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        assert (
            next(account for account in store.financial_accounts() if account.id == "hsa").tracking_scope
            == "cash_component"
        )


@pytest.mark.parametrize("row_index", (0, 1, 2))
def test_explicit_hsa_and_bank_intents_match_exact_source_dates_without_spending(tmp_path, hsa_source, row_index):
    path = tmp_path / "pair.db"
    evidence = profile(path, hsa_source)
    hsa_id = hsa_rows(evidence)[row_index]
    amount = evidence.payload.accounts[0].rows[row_index].amount.minor
    with V2ProfileStore.open(path) as store:
        bank_id, bank_day = import_bank(store, evidence, row_index)
        store.post_ordinary_changes(_preview(store, (OrdinaryChangeSelection(hsa_id, "classify", "transfer"),)))
        assert not store.pending_transfer_match_snapshot(preferences=PREFERENCES).candidates
        designate(store, bank_id)
        frame = store.pending_transfer_match_snapshot(preferences=PREFERENCES)
        assert len(frame.candidates) == 1 and frame.require_pending_intents
        plan = plan_unique_transfers(frame)
        saved = store.post_reviewed_transfer_batch(plan, preferences=PREFERENCES, reason="Verified both account sides")
        assert saved.posted_pairs == 1
        assert (
            store.post_reviewed_transfer_batch(
                plan, preferences=PREFERENCES, reason="Verified both account sides"
            ).already_posted_pairs
            == 1
        )
        assert store._active_consumed() == {hsa_id: amount, bank_id: -amount}
        assert len(store._active_journal_entries()) == 2
        assert abs(store.account_positions(as_of=bank_day).transfer_clearing_debit_minor) == abs(amount)
        assert store.account_positions(as_of=bank_day + timedelta(days=1)).transfer_clearing_debit_minor == 0
        for kind in ("expense", "income"):
            assert (
                store.reviewed_category_summary(kind=kind, start=date(2026, 8, 1), end=date(2026, 9, 1)).total_minor
                == 0
            )
        store.audit_profile()
        snapshot = store.transfer_review_snapshot(preferences=PREFERENCES)
        store.withdraw_reviewed_transfer(
            saved.event_ids[0], expected_basis_sha256=snapshot.basis_sha256, reason="Withdraw mistaken match"
        )
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        assert all(row.status == "stale" for row in store.pending_transfer_snapshot().rows)
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store._active_journal_entries() == ()


def test_posted_hsa_side_stays_unmatched_until_explicit_bank_link(tmp_path, hsa_source):
    path = tmp_path / "side.db"
    evidence = profile(path, hsa_source)
    hsa_id = hsa_rows(evidence)[0]
    with V2ProfileStore.open(path) as store:
        bank_id, _day = import_bank(store, evidence, 0)
        store.post_ordinary_changes(_preview(store, (OrdinaryChangeSelection(hsa_id, "classify", "transfer"),)))
        snapshot = store.resolution_snapshot(preferences=PREFERENCES)
        side = store.post_unresolved_transfer(
            hsa_id,
            preferences=PREFERENCES,
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Reviewed HSA cash receipt",
        )
        assert side.status == "unmatched"
        assert (
            next(account for account in store.financial_accounts() if account.id == side.account_id).tracking_scope
            == "cash_component"
        )
        assert len(store._active_journal_entries()) == 1 and store._active_consumed() == {hsa_id: 20000}
        snapshot = store.resolution_snapshot(preferences=PREFERENCES)
        candidate = next(pair for pair in snapshot.candidates if pair.incoming_id == side.id)
        assert candidate.outgoing_id == "row:" + bank_id and not candidate.automatic
        designate(store, bank_id)
        snapshot = store.resolution_snapshot(preferences=PREFERENCES)
        candidate = next(pair for pair in snapshot.candidates if pair.incoming_id == side.id)
        assert candidate.automatic
        store.resolve_transfer(
            candidate.outgoing_id,
            candidate.incoming_id,
            preferences=PREFERENCES,
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Confirmed bank counterpart",
        )
        assert len(store._active_journal_entries()) == 2
        assert store._active_consumed() == {hsa_id: 20000, bank_id: -20000}
        store.audit_profile()


@pytest.mark.parametrize("scope", ("account_total", "principal_component"))
def test_wrong_hsa_binding_scope_does_not_gain_transfer_eligibility(tmp_path, hsa_source, scope):
    path = tmp_path / "wrong-scope.db"
    evidence = profile(path, hsa_source, scope=scope)
    row = hsa_rows(evidence)[0]
    with V2ProfileStore.open(path) as store:
        frame = store.ordinary_change_snapshot(preferences=PREFERENCES)
        assert all("transfer" not in cap.allowed_purposes for cap in frame.capabilities)
        assert not store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").transfer_eligible_row_ids
        with pytest.raises(ProfileFormatError):
            _preview(store, (OrdinaryChangeSelection(row, "classify", "transfer"),), frame=frame)
        assert store._active_journal_entries() == () and not store.pending_transfer_snapshot().rows
