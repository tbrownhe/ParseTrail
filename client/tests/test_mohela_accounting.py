"""Explicit MOHELA destinations preserve borrowing, expenses and source history."""

import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import origination
from parsetrail.core.cash_movement import read_cash_movement
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.loan_payments import CLEARING
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account
from .test_loan_payments import PREFERENCES


def mohela_profile(
    path,
    *,
    detailed=False,
    description="Disbursement",
    principal="$100.01",
    interest="$0.00",
    fee="$0.00",
    total="$100.01",
    bank_receipt=False,
):
    name = "mohela-pilot-definition.json" if detailed else "mohela-account-history-definition.json"
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / name).read_bytes()
    header = (
        "Date,LoanName,Description,Principal,Interest,Fees,Total,UnpaidPrincipalBalanceValue,"
        if detailed
        else ("Date,Description,Principal,Interest,Fees,Total,")
    )
    values = ["01/15/2026", *(["123-1 Loan A"] if detailed else []), description, principal, interest, fee, total]
    if detailed:
        values.append("Unavailable")
    raw = (
        '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">' + header + "\n" + ",".join(values) + ",\n"
    ).encode()
    evidence = build_source_evidence(raw, definition, suffix=".csv")
    bank_definition = (
        Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    ).read_bytes()
    bank_amount = "$100.01" if bank_receipt else "-$100.01"
    bank_raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        f"01/14/2026,Checking A,Loan funding or payment,{bank_amount},Unavailable\n"
    ).encode()
    bank = build_source_evidence(bank_raw, bank_definition, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(bank_raw, bank_definition, bank, suffix=".csv")
        store.import_source(raw, definition, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("bank", "Checking", "asset", "synthetic"))
        add_test_financial_account(
            store,
            FinancialAccount("loan", "Loan principal", "liability", "synthetic", tracking_scope="principal_component"),
        )
        store.bind_source_account(bank.source_sha256, "Checking A", "opaque", "bank")
        if detailed:
            store.bind_source_account(evidence.source_sha256, evidence.payload.rows[0].source_account, "opaque", "loan")
        else:
            store.assert_file_account(evidence.source_sha256, "loan")
        store.add_category_account("expense:education", "Education", "expense")
        store.add_category_account("income:other", "Other income", "income")
    return (
        source_observation_reference(bank, bank.payload.rows[0].row_id),
        source_observation_reference(evidence, evidence.payload.rows[0].row_id),
        evidence,
    )


def expense_preview(store, row, **changes):
    kwargs = {
        "category_id": "expense:education",
        "destination_reference": "School account statement inspected; direct tuition payment",
        "preferences": PREFERENCES,
        "expected_basis_sha256": store.origination_snapshot().basis_sha256,
        "reason": "Confirmed school received these exact loan proceeds",
    }
    kwargs.update(changes)
    return origination.build_expense_preview(store, row, **kwargs)


@pytest.mark.parametrize("detailed", [False, True])
def test_school_direct_exact_non_cash_post_retry_withdraw_and_verified_recovery(tmp_path, detailed):
    path = tmp_path / "school.db"
    bank, row, evidence = mohela_profile(path, detailed=detailed)
    with ProfileStore.open(path) as store:
        frame = store.origination_snapshot(evidence.source_sha256)
        assert [(r.row_id, r.principal_minor, r.blockers) for r in frame.rows] == [(row, 10001, ())]
        preview = expense_preview(store, row)
        assert not store._active_journal_entries()
        assert preview.mode == "expense"
        assert preview.entries[0].posting_date == date(2026, 1, 15)
        assert [(p.account_id, p.amount_minor) for p in preview.entries[0].postings] == [
            ("loan", -10001),
            ("expense:education", 10001),
        ]
        event = store.post_loan_origination(preview)
        assert event.destination_reference == preview.destination_reference
        assert store.post_loan_origination(preview) == event
        assert store._active_consumed() == {row: 10001}
        assert bank not in store._active_consumed()
        assert all(item.id != event.event_id for item in store.resolution_snapshot(preferences=PREFERENCES).items)
        assert not store.connection.execute("SELECT 1 FROM Accounts WHERE key=?", (CLEARING,)).fetchall()
        assert not store.connection.execute("SELECT 1 FROM AssetAcquisitions").fetchall()
        assert not store.opening_decision_history("loan")
        assert store.statement_coverage() == ()
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 10001
        )
        assert store.connection.execute("SELECT mode FROM OriginationTransferFacts").fetchall() == [("expense",)]
        with pytest.raises(ProfileFormatError, match="preview_invalid"):
            store.post_loan_origination(replace(preview, destination_reference="Different asserted use"))
        store.withdraw_loan_origination(event.event_id, expected_version=event.version, reason="Recheck destination")
        assert store._active_journal_entries() == ()
        assert not store._active_consumed().get(row, 0)
        with pytest.raises(ProfileFormatError, match="event_retired"):
            store.post_loan_origination(preview)
        replacement = store.post_loan_origination(expense_preview(store, row))
        assert replacement.event_id != event.event_id
        assert len(store.origination_snapshot().events) == 2
        store.audit_profile()
    assert read_cash_movement(path, ("bank",), start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor == 0
    backup = tmp_path / "school-backup.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup) as store:
        assert len(store._active_journal_entries()) == 1
        assert store.origination_snapshot().events[-1].destination_reference == preview.destination_reference
        store.audit_profile()


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"preferences": Preferences()}, "assumed_date_permission"),
        ({"destination_reference": "  "}, "destination_reference_required"),
        ({"category_id": "income:other"}, "expense_category_required"),
        ({"category_id": "bank"}, "expense_category_required"),
    ],
)
def test_school_destination_and_date_decisions_are_explicit_and_cancel_posts_nothing(tmp_path, changes, match):
    path = tmp_path / "refused.db"
    _bank, row, _ = mohela_profile(path)
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match=match):
            expense_preview(store, row, **changes)
        expense_preview(store, row)  # Dismissing a preview saves nothing.
        assert store._active_journal_entries() == ()
        assert store.connection.execute("SELECT count(*) FROM LoanOriginationEvents").fetchone() == (0,)
        assert store._active_consumed() == {}


@pytest.mark.parametrize(
    "description,principal,interest,fee,total",
    [
        ("Capitalized Interest", "$0.00", "$0.00", "$0.00", "$0.00"),
        ("Interest", "$0.00", "$1.00", "$0.00", "$1.00"),
        ("Payment", "-$80.00", "-$20.00", "$0.00", "-$100.00"),
        ("Disbursement", "$100.00", "$0.00", "$0.01", "$100.01"),
        ("Disbursement", "$100.00", "$0.01", "$0.00", "$100.01"),
    ],
)
def test_only_exact_fee_free_principal_disbursement_can_post_as_borrowing(
    tmp_path,
    description,
    principal,
    interest,
    fee,
    total,
):
    path = tmp_path / "unsupported.db"
    _bank, row, _ = mohela_profile(
        path, description=description, principal=principal, interest=interest, fee=fee, total=total
    )
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match="source_or_account_unsupported"):
            expense_preview(store, row)
        assert not store._active_journal_entries()
        assert not store._active_consumed()


def test_school_preview_stale_basis_and_failed_event_transaction_preserve_all_rows(tmp_path):
    path = tmp_path / "rollback.db"
    _bank, row, _ = mohela_profile(path)
    with ProfileStore.open(path) as store:
        stale = expense_preview(store, row)
        store.add_category_account("expense:new", "New category", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection|changed"):
            store.post_loan_origination(stale)
        preview = expense_preview(store, row)
        store.connection.execute(
            "CREATE TEMP TRIGGER refuse_school BEFORE INSERT ON LoanOriginationSourceUses "
            "BEGIN SELECT RAISE(ABORT,'synthetic school save failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="synthetic school save failure"):
            store.post_loan_origination(preview)
        assert store._active_journal_entries() == ()
        assert not store._active_consumed()
        assert store.connection.execute("SELECT count(*) FROM LoanOriginationEvents").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM OriginationTransferFacts").fetchone() == (0,)
        store.connection.execute("DROP TRIGGER refuse_school")
        assert store.post_loan_origination(preview).mode == "expense"
        store.audit_profile()


def test_bank_funding_requires_known_eligible_destination_and_matches_actual_receipt_at_own_date(tmp_path):
    path = tmp_path / "bank.db"
    bank, row, _ = mohela_profile(path, bank_receipt=True)
    with ProfileStore.open(path) as store:
        for destination in (None, "loan", "expense:education"):
            with pytest.raises(ProfileFormatError, match="destination"):
                store.preview_loan_funding(
                    row,
                    destination_account_id=destination,
                    preferences=PREFERENCES,
                    expected_basis_sha256=store.origination_snapshot().basis_sha256,
                    reason="Inspect destination",
                )
        preview = store.preview_loan_funding(
            row,
            destination_account_id="bank",
            preferences=PREFERENCES,
            expected_basis_sha256=store.origination_snapshot().basis_sha256,
            reason="Confirmed bank destination",
        )
        event = store.post_loan_origination(preview)
        assert store.post_loan_origination(preview) == event
        assert store._active_consumed() == {row: 10001}
        assert [(p.account_id, p.amount_minor) for p in preview.entries[0].postings] == [
            ("loan", -10001),
            (CLEARING, 10001),
        ]
        state = store.resolution_snapshot(preferences=PREFERENCES)
        link = store.resolve_transfer(
            event.event_id,
            "row:" + bank,
            preferences=PREFERENCES,
            expected_basis_sha256=state.basis_sha256,
            reason="Confirmed actual bank receipt",
        )
        assert store._active_consumed() == {row: 10001, bank: 10001}
        assert {entry.posting_date for entry in store._active_journal_entries()} == {
            date(2026, 1, 14),
            date(2026, 1, 15),
        }
        assert not any(
            p.account_id.startswith("expense:") for entry in store._active_journal_entries() for p in entry.postings
        )
        with pytest.raises(ProfileFormatError, match="unlink_before_correction"):
            store.withdraw_loan_origination(event.event_id, expected_version=event.version, reason="Recheck bank")
        store.withdraw_transfer_resolution(link.link_id, expected_version=link.version, reason="Unlink first")
        store.withdraw_loan_origination(event.event_id, expected_version=event.version, reason="Recheck bank")
        assert store._active_consumed().get(bank) == 10001
        assert not store._active_consumed().get(row, 0)
        store.audit_profile()


def test_historical_origination_commands_omit_new_default_reference(tmp_path):
    from .test_origination import origination_profile, preview

    path = tmp_path / "capital.db"
    _bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        pending = preview(store, row)
        assert "destination_reference" not in command_payload(pending)
        assert "destination_reference" not in pending.proof
        saved = store.post_loan_origination(pending)
        assert "destination_reference" not in command_payload(saved)
        assert store.post_loan_origination(pending) == saved


def test_disbursement_binding_change_invalidates_preview_without_new_posting_authority(tmp_path):
    path = tmp_path / "binding.db"
    _bank, row, evidence = mohela_profile(path)
    with ProfileStore.open(path) as store:
        pending = expense_preview(store, row)
        add_test_financial_account(
            store,
            FinancialAccount("other", "Another loan", "liability", "synthetic", tracking_scope="principal_component"),
        )
        store.clear_file_account_assertion(evidence.source_sha256)
        store.assert_file_account(evidence.source_sha256, "other")
        with pytest.raises(ProfileFormatError, match="changed"):
            store.post_loan_origination(pending)
        fresh = expense_preview(store, row)
        assert fresh.account_id == "other"
        assert not store._active_journal_entries()


def test_cross_format_disbursement_overlap_requires_review_before_either_destination_posts(tmp_path):
    path = tmp_path / "overlap.db"
    _bank, row, _ = mohela_profile(path)
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot/mohela-pilot-definition.json").read_bytes()
    raw = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        b"Date,LoanName,Description,Principal,Interest,Fees,Total,UnpaidPrincipalBalanceValue,\n"
        b"01/15/2026,123-1 Loan A,Disbursement,$100.01,$0.00,$0.00,$100.01,Unavailable,\n"
    )
    evidence = build_source_evidence(raw, definition, suffix=".csv")
    with ProfileStore.open(path) as store:
        store.import_source(raw, definition, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, evidence.payload.rows[0].source_account, "opaque", "loan")
        other = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        for selected in (row, other):
            with pytest.raises(ProfileFormatError, match="overlap"):
                expense_preview(store, selected)
        assert not store._active_journal_entries()
        assert not store._active_consumed()


def test_mohela_payment_preserves_principal_interest_before_gross_bank_match(tmp_path):
    path = tmp_path / "payment.db"
    bank, row, _ = mohela_profile(
        path,
        description="Payment",
        principal="-$80.00",
        interest="-$20.01",
        total="-$100.01",
    )
    with ProfileStore.open(path) as store:
        frame = store.loan_review_snapshot(PREFERENCES)
        event = store.post_reviewed_loan_payment(
            None,
            (row,),
            preferences=PREFERENCES,
            expected_basis_sha256=frame.basis_sha256,
            reference="Printed principal and interest",
            reason="Confirmed lender payment components",
        )
        assert (event.manifest.principal_minor, event.manifest.interest_minor) == (8000, 2001)
        assert store._active_consumed() == {row: -10001}
        assert [(p.account_id, p.amount_minor) for p in store._active_journal_entries()[0].postings] == [
            ("loan", 8000),
            ("builtin:loan-interest", 2001),
            (CLEARING, -10001),
        ]
        state = store.resolution_snapshot(preferences=PREFERENCES)
        store.resolve_transfer(
            "row:" + bank,
            event.event_id,
            preferences=PREFERENCES,
            expected_basis_sha256=state.basis_sha256,
            reason="Actual bank gross matches lender payment",
        )
        assert store._active_consumed() == {row: -10001, bank: -10001}
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 2001
        )
        store.audit_profile()
