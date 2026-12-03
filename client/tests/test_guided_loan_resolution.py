"""Synthetic complete-source ownership and partial clearing explanations."""

import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import clearing_allocations as clearing
from parsetrail.core import loan_resolution as guided
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.loan_payments import CLEARING, INTEREST
from parsetrail.core.loan_resolution_types import (
    LoanAssociationSelection,
    LoanClearingSelection,
    LoanDirectSchoolSelection,
    LoanResolutionScope,
    LoanResolutionSelection,
)
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account
from .test_loan_payments import PREFERENCES
from .test_mohela_accounting import expense_preview


def money(amount):
    return ("-" if amount < 0 else "") + f"${abs(amount) // 100}.{abs(amount) % 100:02d}"


def guided_profile(path, *, kind="payment", banks=None, loans=None):
    banks = banks or (("01/14/2026", -65000 if kind == "payment" else 1165000),)
    loans = loans or (
        ("01/15/2026", -42000, -8000, -50000) if kind == "payment" else ("01/15/2026", 1200000, 0, 1200000),
    )
    root = Path(__file__).parents[2]
    loan_definition = (root / "devtools/parser_engine_pilot/mohela-account-history-definition.json").read_bytes()
    bank_definition = (root / "devtools/source_fixtures/synthetic-posted-cash-definition.json").read_bytes()
    loan_raw = (
        '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        "Date,Description,Principal,Interest,Fees,Total,\n"
        + "".join(
            f"{day},{kind.title()},{money(principal)},{money(interest)},$0.00,{money(total)},\n"
            for day, principal, interest, total in loans
        )
    ).encode()
    bank_raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        + "".join(
            f"{day},Checking A,Observed bank activity {i},{money(amount)},Unavailable\n"
            for i, (day, amount) in enumerate(banks)
        )
    ).encode()
    loan = build_source_evidence(loan_raw, loan_definition, suffix=".csv")
    bank = build_source_evidence(bank_raw, bank_definition, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(loan_raw, loan_definition, loan, suffix=".csv")
        store.import_source(bank_raw, bank_definition, bank, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("bank", "Checking", "asset", "synthetic"))
        add_test_financial_account(
            store,
            FinancialAccount("loan", "Loan principal", "liability", "synthetic", tracking_scope="principal_component"),
        )
        store.assert_file_account(loan.source_sha256, "loan")
        store.bind_source_account(bank.source_sha256, "Checking A", "opaque", "bank")
        store.add_category_account("expense:education", "Education", "expense")
        store.add_category_account("income:other", "Other income", "income")
    return (
        tuple(source_observation_reference(loan, r.row_id) for r in loan.payload.rows),
        tuple(source_observation_reference(bank, r.row_id) for r in bank.payload.rows),
    )


SCOPE = LoanResolutionScope(("bank",), date(2026, 1, 1), date(2026, 1, 31), False)


def preview(store, selection, **kwargs):
    return guided.preview(
        store,
        selection,
        scope=SCOPE,
        preferences=PREFERENCES,
        expected_basis_sha256=store._source_overlap_basis(),
        reason="Explicit synthetic explanation",
        **kwargs,
    )


def total(store, account):
    return sum(p.amount_minor for e in store._active_journal_entries() for p in e.postings if p.account_id == account)


def test_payment_partial_bank_reuses_lender_and_never_adds_second_expense(tmp_path):
    path = tmp_path / "payment.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        lender = store.post_reviewed_loan_payment(
            None,
            (loan,),
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reference="Printed split",
            reason="Reviewed lender payment",
        )
        selection = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),))
        draft = preview(store, selection)
        assert [(r.gross_minor, r.remaining_minor) for r in draft.residuals] == [(50000, 0), (65000, 15000)]
        saved = guided.post(store, draft)
        assert guided.post(store, draft).already_saved
        assert saved.status == "incomplete"
        assert total(store, "bank") == -65000 and total(store, "loan") == 42000
        assert total(store, INTEREST) == 8000 and total(store, CLEARING) == 15000
        assert store._active_consumed() == {loan: -50000, bank: -65000}
        assert store.connection.execute("SELECT COUNT(*) FROM LoanEvents").fetchone() == (1,)
        assert store.loan_history()[0].entry_keys == lender.entry_keys
        clearing.validate_allocation_history(store, deep=True)
        store.audit_profile()


def test_disbursement_partial_school_and_receipt_retain_unexplained_clearing(tmp_path):
    path = tmp_path / "disbursement.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        selection = LoanResolutionSelection(
            (loan,),
            allocations=(LoanClearingSelection(loan, bank, 1165000),),
            direct_school=(
                LoanDirectSchoolSelection(
                    loan, "expense:education", 25000, "School account", "Reviewed exact school use", date(2026, 1, 15)
                ),
            ),
        )
        draft = preview(store, selection)
        saved = guided.post(store, draft)
        assert total(store, "loan") == -1200000 and total(store, "bank") == 1165000
        assert total(store, "expense:education") == 25000 and total(store, "income:other") == 0
        assert total(store, CLEARING) == 10000
        assert saved.residuals[0].remaining_minor == 10000
        assert store._active_consumed() == {loan: 1200000, bank: 1165000}
        assert len(clearing.direct_school_uses(store)) == 1
        clearing.validate_allocation_history(store, deep=True)
        store.audit_profile()


@pytest.mark.parametrize("kind", ["payment", "disbursement"])
def test_explicit_existing_bank_category_and_school_corrections_are_atomic(tmp_path, kind):
    path = tmp_path / "correction.db"
    (loan,), (bank,) = guided_profile(path, kind=kind)
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(
            bank,
            "expense:education" if kind == "payment" else "income:other",
            purpose="expense" if kind == "payment" else "income",
            reason="Original interpretation",
        )
        school = store.post_loan_origination(expense_preview(store, loan)) if kind == "disbursement" else None
        amount = 50000 if kind == "payment" else 1165000
        selected = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, amount),))
        with pytest.raises(ProfileFormatError, match="correction_required"):
            preview(store, selected)
        corrections = (original, *(school.entry_keys if school else ()))
        selected = replace(selected, correct_entry_keys=corrections)
        draft = preview(store, selected)
        saved = guided.post(store, draft)
        assert len([e for e in draft.effects if e.kind.startswith("retire_")]) == (2 if school else 1)
        assert store._active_consumed()[bank] == (-65000 if kind == "payment" else 1165000)
        assert total(store, "expense:education") == 0 and total(store, "income:other") == 0
        assert store.connection.execute("SELECT count(*) FROM JournalRetirements").fetchone()[0] == len(corrections)
        assert all(
            e.posting_date == date(2026, 1, 14)
            for e in draft.entries
            if e.origin == "reversal" and e.event_id.startswith("source:")
        )
        assert guided.request_status(store, saved.request_id) == saved
        clearing.validate_allocation_history(store, deep=True)
        store.audit_profile()


def test_association_only_has_no_postings_or_capacity_reservation(tmp_path):
    path = tmp_path / "association.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection(
            (loan,), associations=(LoanAssociationSelection(loan, bank, "Possibly related evidence"),)
        )
        saved = guided.post(store, preview(store, selected))
        assert saved.status == "incomplete" and saved.entry_keys == ()
        assert store._active_consumed() == {} and store._active_journal_entries() == ()
        assert clearing.capacities(store) == ()
        assert len(guided.history(store)) == 1
        store.audit_profile()


def test_keep_change_and_withdraw_preserve_bank_lender_and_school_inverse_history(tmp_path):
    path = tmp_path / "lifecycle.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        school = LoanDirectSchoolSelection(
            loan, "expense:education", 25000, "School account", "Exact tuition use", date(2026, 1, 15)
        )
        selected = LoanResolutionSelection(
            (loan,), allocations=(LoanClearingSelection(loan, bank, 1165000),), direct_school=(school,)
        )
        first = guided.post(store, preview(store, selected))
        kept_preview = guided.preview_keep(
            store,
            first.review_id,
            expected_version=first.version,
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reason="Kept after checking",
        )
        assert kept_preview.entries == ()
        kept = guided.post(store, kept_preview)
        assert total(store, "expense:education") == 25000
        assert guided.post(store, kept_preview).already_saved
        selected = replace(
            selected,
            direct_school=(replace(school, amount_minor=30000),),
            replace_review_id=kept.review_id,
            expected_review_version=kept.version,
        )
        changed = guided.post(store, preview(store, selected))
        assert total(store, "expense:education") == 30000 and total(store, CLEARING) == 5000
        assert guided.request_status(store, first.request_id).status == "superseded"
        withdraw = guided.preview_withdraw(
            store,
            changed.review_id,
            expected_version=changed.version,
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reason="Withdraw explanation",
        )
        assert len(withdraw.entries) == 1 and withdraw.entries[0].origin == "reversal"
        done = guided.post(store, withdraw)
        assert done.status == "withdrawn" and total(store, "expense:education") == 0
        assert total(store, "loan") == -1200000 and total(store, "bank") == 1165000 and total(store, CLEARING) == 35000
        assert all(c.allocated_minor == 0 for c in clearing.capacities(store))
        assert store._active_consumed() == {loan: 1200000, bank: 1165000}
        assert guided.post(store, withdraw).already_saved
        store.audit_profile()


def test_many_lender_rows_share_one_bank_source_and_overallocation_is_refused(tmp_path):
    path = tmp_path / "many.db"
    loans, (bank,) = guided_profile(
        path, loans=(("01/15/2026", -42000, -8000, -50000), ("01/16/2026", -10000, -1000, -11000))
    )
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection(
            loans,
            allocations=tuple(
                LoanClearingSelection(loan, bank, amount) for loan, amount in zip(loans, (50000, 11000), strict=True)
            ),
        )
        saved = guided.post(store, preview(store, selected))
        assert saved.residuals[-1].remaining_minor == 4000
        assert total(store, "bank") == -65000 and total(store, INTEREST) == 9000
        assert store.connection.execute("SELECT count(*) FROM JournalAllocations").fetchone() == (1,)
        with pytest.raises(ProfileFormatError, match="overallocated"):
            preview(
                store, LoanResolutionSelection((loans[0],), allocations=(LoanClearingSelection(loans[0], bank, 1),))
            )
        store.audit_profile()


@pytest.mark.parametrize(
    "table",
    [
        "JournalEntries",
        "LoanEvents",
        "UnresolvedTransferLegs",
        "LoanResolutionReviews",
        "ClearingAllocations",
        "LoanDirectSchoolUses",
    ],
)
def test_failure_at_each_financial_phase_rolls_back_every_effect(tmp_path, table):
    path = tmp_path / "failure.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement" if table == "LoanDirectSchoolUses" else "payment")
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection(
            (loan,),
            allocations=(LoanClearingSelection(loan, bank, 1165000 if table == "LoanDirectSchoolUses" else 50000),),
            direct_school=(
                LoanDirectSchoolSelection(
                    loan, "expense:education", 25000, "School", "Reviewed exact cost", date(2026, 1, 15)
                ),
            )
            if table == "LoanDirectSchoolUses"
            else (),
        )
        draft = preview(store, selected)
        store.connection.execute(
            f"CREATE TEMP TRIGGER refuse_guided BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'synthetic failpoint'); END"
        )
        with pytest.raises((sqlite3.IntegrityError, ValueError), match="synthetic failpoint"):
            guided.post(store, draft)
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        assert guided.request_status(store, draft.request_id) is None
        store.connection.execute("DROP TRIGGER refuse_guided")
        assert guided.post(store, draft).status == "incomplete"


def test_stale_previews_cancelled_writes_and_reconciled_acknowledgments(tmp_path):
    path = tmp_path / "stale.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),))
        stale = preview(store, selected)
        store.add_category_account("expense:new", "New explicit category", "expense")
        with pytest.raises(ProfileFormatError, match="changed|version"):
            guided.post(store, stale)
        draft = preview(store, selected)
        with pytest.raises(ProfileFormatError, match="cancel"):
            guided.post(
                store,
                draft,
                cancelled=lambda: bool(store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]),
            )
        assert guided.request_status(store, draft.request_id) is None
        assert store._active_consumed() == {}
        saved = guided.post(store, draft)
        # A caller losing the acknowledgment can resolve the frozen request ID.
        assert guided.request_status(store, draft.request_id) == saved
        assert guided.post(store, draft).already_saved
        current = guided.history(store)[0]
        before = store._source_overlap_basis()
        with pytest.raises(ProfileFormatError, match="changed"):
            guided.preview_keep(
                store,
                current.review_id,
                expected_version="0" * 64,
                expected_basis_sha256=before,
                preferences=PREFERENCES,
                reason="Stale keep",
            )
        assert len(guided.history(store)) == 1


def test_association_history_remains_withdrawable_after_source_binding_changes(tmp_path):
    path = tmp_path / "binding.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection(
            (loan,), associations=(LoanAssociationSelection(loan, bank, "Related source context"),)
        )
        saved = guided.post(store, preview(store, selected))
        add_test_financial_account(
            store,
            FinancialAccount(
                "other-loan", "Other loan", "liability", "synthetic", tracking_scope="principal_component"
            ),
        )
        source = loan.split(":")[2]
        store.clear_file_account_assertion(source)
        store.assert_file_account(source, "other-loan")
        withdrawn = guided.withdraw(
            store,
            saved.review_id,
            expected_version=saved.version,
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reason="Withdraw old account judgment",
        )
        assert withdrawn.status == "withdrawn"
        assert store._active_journal_entries() == () and store._active_consumed() == {}
        captured = store.connection.execute(
            "SELECT a.key FROM LoanResolutionMembers m JOIN Accounts a ON a.id=m.account_id ORDER BY m.review_id"
        ).fetchall()
        assert captured == [("loan",), ("loan",)]
        store.audit_profile()


@pytest.mark.parametrize(
    "change",
    [
        "amount_minor=amount_minor+1",
        "accounting_date='2026-01-16'",
        "category_id=(SELECT id FROM Accounts WHERE key='income:other')",
    ],
)
def test_school_normalized_fact_corruption_refuses_even_with_same_balanced_journal(tmp_path, change):
    path = tmp_path / "school-corrupt.db"
    (loan,), _banks = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection(
            (loan,),
            direct_school=(
                LoanDirectSchoolSelection(
                    loan, "expense:education", 25000, "School account", "Exact authored use", date(2026, 1, 15)
                ),
            ),
        )
        guided.post(store, preview(store, selected))
        trigger = store.connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_LoanDirectSchoolUses_update'"
        ).fetchone()[0]
        store.connection.execute("DROP TRIGGER immutable_LoanDirectSchoolUses_update")
        store.connection.execute("UPDATE LoanDirectSchoolUses SET " + change)
        store.connection.execute(trigger)
        with pytest.raises(ProfileFormatError, match="school_use_integrity"):
            clearing.validate_allocation_history(store)


def test_full_legacy_match_and_embedded_bank_have_no_new_available_capacity(tmp_path):
    path = tmp_path / "legacy.db"
    (loan,), (bank,) = guided_profile(path, banks=(("01/14/2026", -50000),))
    with ProfileStore.open(path) as store:
        event = store.post_reviewed_loan_payment(
            bank,
            (loan,),
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reference="Exact historical pair",
            reason="Whole payment",
        )
        assert clearing.capacities(store) == ()
        with pytest.raises(ProfileFormatError, match="lender_correction_required"):
            preview(store, LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 1),)))
        assert len(store.loan_history()) == 1 and store.loan_history()[0].event_id == event.event_id
    linked_path = tmp_path / "linked.db"
    (loan,), (bank,) = guided_profile(linked_path, banks=(("01/14/2026", -50000),))
    with ProfileStore.open(linked_path) as store:
        lender = store.post_reviewed_loan_payment(
            None,
            (loan,),
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reference="Printed lender",
            reason="Lender only",
        )
        # Existing whole resolution remains authoritative in the shared read.
        snapshot = store.resolution_snapshot(preferences=PREFERENCES)
        store.resolve_transfer(
            "row:" + bank,
            lender.event_id,
            preferences=PREFERENCES,
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Whole legacy relation",
        )
        assert all(cap.remaining_minor == 0 for cap in clearing.capacities(store))
        with pytest.raises(ProfileFormatError, match="overallocated"):
            preview(store, LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 1),)))


@pytest.mark.parametrize(
    "table", ["SourceInterpretationActions", "LoanOriginationActions", "ClearingAllocations", "LoanDirectSchoolUses"]
)
def test_failed_combined_correction_restores_old_income_and_full_school_interpretations(tmp_path, table):
    path = tmp_path / "correction-failure.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        income = store.post_reviewed_cash_category(bank, "income:other", purpose="income", reason="Original income")
        school = store.post_loan_origination(expense_preview(store, loan))
        selected = LoanResolutionSelection(
            (loan,),
            allocations=(LoanClearingSelection(loan, bank, 1165000),),
            direct_school=(
                LoanDirectSchoolSelection(
                    loan, "expense:education", 25000, "School account", "Exact partial use", date(2026, 1, 15)
                ),
            ),
            correct_entry_keys=(income, *school.entry_keys),
        )
        before = store._active_journal_entries()
        draft = preview(store, selected)
        store.connection.execute(
            f"CREATE TEMP TRIGGER refuse_correction BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'correction failpoint'); END"
        )
        with pytest.raises((sqlite3.IntegrityError, ValueError), match="correction failpoint"):
            guided.post(store, draft)
        assert store._active_journal_entries() == before
        assert total(store, "income:other") == -1165000 and total(store, "expense:education") == 1200000
        assert not store.connection.execute("SELECT 1 FROM JournalRetirements").fetchone()
        assert not store.connection.execute("SELECT 1 FROM LoanResolutionReviews").fetchone()
        store.connection.execute("DROP TRIGGER refuse_correction")
        store.audit_profile()


def test_competing_previews_cannot_overallocate_shared_capacity(tmp_path):
    path = tmp_path / "competing.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        first = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 30000),))
        second = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 30001),))
        first_preview, second_preview = preview(store, first), preview(store, second)
        guided.post(store, first_preview)
        with pytest.raises(ProfileFormatError, match="changed"):
            guided.post(store, second_preview)
        with pytest.raises(ProfileFormatError, match="overallocated"):
            preview(store, second)
        assert store.connection.execute("SELECT sum(amount_minor) FROM ClearingAllocations").fetchone() == (30000,)
        assert total(store, "bank") == -65000 and total(store, INTEREST) == 8000


def test_specialist_asset_purchase_owner_requires_its_own_atomic_workflow(tmp_path):
    from .test_asset_acquisitions import preview as purchase_preview
    from .test_asset_acquisitions import select as purchase_selection

    path = tmp_path / "asset-owner.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        purchase = store.post_ordinary_changes(purchase_preview(store, [purchase_selection(bank)]))
        selected = LoanResolutionSelection(
            (loan,),
            allocations=(LoanClearingSelection(loan, bank, 50000),),
            correct_entry_keys=(purchase.entry_keys[0],),
        )
        before = store._active_journal_entries()
        with pytest.raises(ProfileFormatError, match="bank_owned_elsewhere"):
            preview(store, selected)
        assert store._active_journal_entries() == before
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 65000
