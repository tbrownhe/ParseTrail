"""Different posting dates retain clearing without another expense."""

from datetime import date

from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_storage_journals import read_journals
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_reviewed_journal import DEFINITION
from .v2_institution_helpers import add_test_financial_account


def test_dated_transfer_reopens_with_both_source_claims_and_no_expense(tmp_path):
    path = tmp_path / "dated-transfer.db"
    out_source = b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,Checking,Transfer,-$100.00,Unavailable\n"
    in_source = b"Date,Account,Description,Amount,ReportedBalance\n10/03/2026,Savings,Transfer,$100.00,Unavailable\n"
    with V2ProfileStore.create(path) as store:
        for source, key, identity in ((out_source, "checking", "Checking"), (in_source, "savings", "Savings")):
            evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
            store.import_source(source, DEFINITION, evidence, suffix=".csv")
            add_test_financial_account(store, FinancialAccount(key, identity, "asset", "synthetic"))
            store.bind_source_account(evidence.source_sha256, identity, "opaque", key)
        snapshot = store.transfer_review_snapshot(preferences=V2Preferences())
        assert len(snapshot.candidates) == 1
        pair = snapshot.candidates[0]
        event = store.post_reviewed_transfer(
            pair.outgoing.row_id,
            pair.incoming.row_id,
            preferences=V2Preferences(),
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Reviewed owned transfer",
        )
        assert event
        snapshot = store.transfer_review_snapshot(preferences=V2Preferences())
        withdrawn = store.withdraw_reviewed_transfer(
            event, expected_basis_sha256=snapshot.basis_sha256, reason="Withdraw transfer"
        )
        assert withdrawn.status == "cancelled"
        with transaction_scope(store):
            assert store._active_consumed() == {}
        snapshot = store.transfer_review_snapshot(preferences=V2Preferences())
        repost = store.post_reviewed_transfer(
            pair.outgoing.row_id,
            pair.incoming.row_id,
            preferences=V2Preferences(),
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Review again",
        )
        assert repost != event
    with V2ProfileStore.open(path, read_only=True) as store:
        with transaction_scope(store):
            assert len(read_journals(store.connection)) == 6
            entries = read_journals(store.connection, active_only=True)
            assert [entry.posting_date for entry in entries] == [date(2026, 10, 1), date(2026, 10, 3)]
            assert [[(p.account_id, p.amount_minor) for p in entry.postings] for entry in entries] == [
                [("checking", -10000), ("internal:transfer-clearing:USD", 10000)],
                [("internal:transfer-clearing:USD", -10000), ("savings", 10000)],
            ]
            assert set(store._active_consumed().values()) == {-10000, 10000}
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
