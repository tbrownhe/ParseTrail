"""Scoped discovery preserves unequal and already classified evidence and coverage limits."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.loan_resolution_reads import normalize_scope, resolution_basis
from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionScope, LoanResolutionSelection
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES


def test_discovery_keeps_unequal_reviewed_income_and_separates_period_coverage(tmp_path):
    path = tmp_path / "discovery.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        store.post_reviewed_cash_category(
            bank, "income:other", purpose="income", reason="Earlier income interpretation"
        )
        before = store.connection.total_changes
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert snapshot.focus.kind == "disbursement" and snapshot.focus.amount_minor == 1200000
        assert snapshot.focus.blocker == "" and snapshot.total_count == 1
        candidate = snapshot.candidates[0]
        assert candidate.row_id == bank and candidate.amount_minor == 1165000
        assert candidate.source_date == date(2026, 1, 14) and candidate.accounting_date == date(2026, 1, 14)
        assert "Income" in candidate.saved_choice and candidate.correction_entry_keys == candidate.owner_entry_keys
        assert not candidate.action_blocker
        assert {item.state for item in snapshot.coverage} == {"period_unknown", "no_statement"}
        assert store.connection.total_changes == before
        assert snapshot.basis_sha256 == store._source_overlap_basis()
        assert snapshot.evidence_sha256 == resolution_basis(store, SCOPE, (loan,), PREFERENCES)[0]


def test_pages_and_search_are_deterministic_no_blob_reads_or_financial_selection(tmp_path):
    path = tmp_path / "pages.db"
    banks = tuple(("01/14/2026", -(60000 + i)) for i in range(61))
    (loan,), bank_rows = guided_profile(path, banks=banks)
    with ProfileStore.open(path) as store:

        def deny_blob(action, table, column, *_args):
            import sqlite3

            return (
                sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content"
                else sqlite3.SQLITE_OK
            )

        store.connection.set_authorizer(deny_blob)
        first = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        second = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE, page=1)
        assert first.total_count == second.total_count == 61
        assert len(first.candidates) == 50 and len(second.candidates) == 11
        assert {r.row_id for r in first.candidates}.isdisjoint(r.row_id for r in second.candidates)
        assert {r.row_id for r in (*first.candidates, *second.candidates)} == set(bank_rows)
        assert first.basis_sha256 == second.basis_sha256 and not first.history
        searched = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE, search="600.01")
        assert searched.total_count == 1 and searched.candidates[0].amount_minor == -60001
        assert store._active_consumed() == {}
        store.connection.set_authorizer(None)


def test_saved_partial_review_is_current_without_reconsidering_its_own_save(tmp_path):
    path = tmp_path / "saved.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        initial = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        selection = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),))
        preview = store.preview_loan_resolution(
            selection,
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=initial.basis_sha256,
            reason="Confirmed partial allocation",
        )
        saved = store.post_loan_resolution(preview)
        fresh = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert fresh.current_review.review_id == saved.review_id
        assert not fresh.needs_reconsideration
        assert fresh.focus.remaining_minor == 0 and fresh.candidates[0].remaining_minor == 15000
        assert fresh.candidates[0].correction_entry_keys == ()
        store.rename_category_account("income:other", "Renamed unrelated income")
        refreshed = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert not refreshed.needs_reconsideration


def test_scope_missing_account_invalid_page_and_cancellation_are_explicit(tmp_path):
    path = tmp_path / "scope.db"
    (loan,), _bank = guided_profile(path)
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match="account_scope"):
            normalize_scope(store, replace(SCOPE, account_ids=("missing",)))
        with pytest.raises(ProfileFormatError, match="page_invalid"):
            store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, page=-1)
        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, cancelled=lambda: True)
        empty = LoanResolutionScope((), SCOPE.start, SCOPE.end, False)
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=empty)
        assert snapshot.total_count == 0 and snapshot.coverage == () and not snapshot.history
