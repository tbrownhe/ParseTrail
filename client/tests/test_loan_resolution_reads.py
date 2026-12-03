"""Scoped discovery preserves unequal and already classified evidence and coverage limits."""

from dataclasses import replace
from datetime import date
from hashlib import sha256

import pytest
from parsetrail.core.clearing_allocations import capacities
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.loan_resolution_reads import normalize_scope, resolution_basis
from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionScope, LoanResolutionSelection
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.table_bank_source_output import from_anchored_bank

from devtools.parser_engine_pilot.test_table_bank_source_output import DEFINITION as STATEMENT_DEFINITION
from devtools.parser_engine_pilot.test_table_bank_source_output import evidence as bank_channels

from .institution_helpers import add_test_financial_account
from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES
from .test_ordinary_batch import DEFINITION as CASH_DEFINITION


def _import_cash_rows(store, account_id, rows):
    """Admit synthetic activity-only evidence without manufacturing periods."""
    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        + "".join(f"{day},Checking A,{description},{amount},Unavailable\n" for day, description, amount in rows)
    ).encode()
    evidence = build_source_evidence(raw, CASH_DEFINITION, suffix=".csv")
    store.import_source(raw, CASH_DEFINITION, evidence, suffix=".csv")
    store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", account_id)
    return evidence


def _import_statement_period(store, account_id, *, start, end):
    """Use the existing admitted table-bank fixture/model-copy period pattern."""
    original = from_anchored_bank(STATEMENT_DEFINITION, *bank_channels())
    raw = f"%PDF-synthetic-bank-period:{account_id}:{start}:{end}".encode()
    account = original.payload.accounts[0]
    rows = tuple(
        row.model_copy(
            update={
                "date": row.date.model_copy(
                    update={
                        "raw": row.date.raw.replace("01/", f"{start.month:02d}/", 1) if row.date.raw else None,
                        "iso": row.date.iso.replace("2026-01-", f"{start.year:04d}-{start.month:02d}-", 1),
                    }
                )
            }
        )
        for row in account.rows
    )
    account = account.model_copy(update={"rows": rows})
    payload = original.payload.model_copy(
        update={
            "start": original.payload.start.model_copy(
                update={"raw": start.strftime("%m/%d/%Y"), "iso": start.isoformat()}
            ),
            "end": original.payload.end.model_copy(update={"raw": end.strftime("%m/%d/%Y"), "iso": end.isoformat()}),
            "accounts": (account,),
        }
    )
    evidence = original.model_copy(update={"source_sha256": sha256(raw).hexdigest(), "payload": payload})
    store.import_source(raw, STATEMENT_DEFINITION, evidence, suffix=".pdf")
    store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, account_id)
    return evidence


def _save_partial_review(store, loan, bank):
    snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
    return store.post_loan_resolution(
        store.preview_loan_resolution(
            LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),)),
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Explicit synthetic partial explanation",
        )
    )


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


def test_statement_periods_leave_february_march_gap_despite_transaction_date_endpoints(tmp_path):
    path = tmp_path / "period-gaps.db"
    (loan,), _banks = guided_profile(path)
    scope = replace(SCOPE, end=date(2026, 4, 30))
    with ProfileStore.open(path) as store:
        january = _import_statement_period(store, "bank", start=date(2026, 1, 1), end=date(2026, 1, 31))
        april = _import_statement_period(store, "bank", start=date(2026, 4, 1), end=date(2026, 4, 30))
        spanning_activity = _import_cash_rows(
            store,
            "bank",
            (
                ("01/31/2026", "First observed export activity", "$1.00"),
                ("04/01/2026", "Last observed export activity", "-$1.00"),
            ),
        )
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=scope)
        periods = [item for item in snapshot.coverage if item.state == "statement_period"]
        assert [(item.start, item.end) for item in periods] == [
            (date(2026, 1, 1), date(2026, 1, 31)),
            (date(2026, 4, 1), date(2026, 4, 30)),
        ]
        assert {item.source_sha256 for item in periods} == {january.source_sha256, april.source_sha256}
        assert all(item.section_id and item.extraction_sha256 and item.account_id == "bank" for item in periods)
        assert all(item.start_provenance == item.end_provenance == "observed" for item in periods)
        assert [(item.start, item.end) for item in snapshot.coverage if item.state == "gap"] == [
            (date(2026, 2, 1), date(2026, 3, 31)),
        ]
        export_coverage = next(
            item for item in snapshot.coverage if item.source_sha256 == spanning_activity.source_sha256
        )
        assert export_coverage.state == "period_unknown"
        assert (export_coverage.start, export_coverage.end) == (date(2026, 1, 31), date(2026, 4, 1))
        assert all("Capture not verified" in item.note and "not reconciliation" in item.note for item in periods)
        assert not snapshot.history and store._active_consumed() == {}


def test_later_scoped_evidence_reconsideration_keep_acknowledges_without_self_notice(tmp_path):
    path = tmp_path / "later-evidence.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        saved = _save_partial_review(store, loan, bank)
        before = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        original_entries = store._active_journal_entries()
        original_allocations = store.connection.execute("SELECT * FROM ClearingAllocations").fetchall()
        assert before.current_review.review_id == saved.review_id and not before.needs_reconsideration
        later = _import_cash_rows(store, "bank", (("01/16/2026", "New nearby observed bank activity", "-$150.00"),))
        later_row = source_observation_reference(later, later.payload.rows[0].row_id)
        noticed = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert noticed.needs_reconsideration and noticed.current_review.review_id == saved.review_id
        assert later_row in {candidate.row_id for candidate in noticed.candidates}
        assert noticed.current_review.acknowledged_evidence_sha256 == before.current_review.acknowledged_evidence_sha256
        assert store._active_journal_entries() == original_entries
        assert store.connection.execute("SELECT * FROM ClearingAllocations").fetchall() == original_allocations
        keep_preview = store.preview_keep_loan_resolution(
            saved.review_id,
            expected_version=saved.version,
            expected_basis_sha256=noticed.basis_sha256,
            preferences=PREFERENCES,
            reason="Checked new nearby evidence and kept this explanation",
        )
        assert keep_preview.entries == ()
        kept = store.post_loan_resolution(keep_preview)
        for _ in range(2):
            refreshed = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
            assert refreshed.current_review.review_id == kept.review_id
            assert not refreshed.needs_reconsideration
        assert len(refreshed.history) == 2
        assert refreshed.current_review.acknowledged_evidence_sha256 == refreshed.evidence_sha256
        assert (
            refreshed.current_review.acknowledged_evidence_sha256 != before.current_review.acknowledged_evidence_sha256
        )
        assert store._active_journal_entries() == original_entries
        assert store.connection.execute("SELECT * FROM ClearingAllocations").fetchall() == original_allocations


def test_unrelated_accounts_and_outside_saved_window_do_not_trigger_reconsideration(tmp_path):
    path = tmp_path / "unrelated-evidence.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        saved = _save_partial_review(store, loan, bank)
        before = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        add_test_financial_account(store, FinancialAccount("other-bank", "Other cash account", "asset", "synthetic"))
        _import_cash_rows(store, "other-bank", (("01/16/2026", "Other account evidence", "-$150.00"),))
        _import_cash_rows(store, "bank", (("02/16/2026", "Outside January review", "-$150.00"),))
        after = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert after.basis_sha256 != before.basis_sha256  # conservative write guard still advances
        assert after.evidence_sha256 == before.evidence_sha256
        assert not after.needs_reconsideration and after.current_review.review_id == saved.review_id
        assert after.current_review.scope.account_ids == ("bank",) and after.current_review.scope == SCOPE


def test_saved_candidates_and_exact_allocations_survive_paging_search_and_browsed_date_scope(tmp_path):
    path = tmp_path / "saved-browse.db"
    (loan,), bank_rows = guided_profile(path, banks=tuple(("01/14/2026", -(60000 + i)) for i in range(61)))
    chosen_bank = bank_rows[-1]
    with ProfileStore.open(path) as store:
        saved = _save_partial_review(store, loan, chosen_bank)
        before = store.connection.total_changes
        expected = {row: capacity for capacity in capacities(store) for row in capacity.row_ids}
        for scope, page, search in (
            (SCOPE, 0, ""),
            (SCOPE, 1, ""),
            (SCOPE, 0, "no matching rows"),
            (replace(SCOPE, start=date(2026, 2, 1), end=date(2026, 2, 28)), 0, ""),
        ):
            snapshot = store.loan_resolution_snapshot(
                PREFERENCES, focus_row_id=loan, scope=scope, page=page, search=search
            )
            assert snapshot.current_review.review_id == saved.review_id
            assert snapshot.current_review.scope == SCOPE
            assert tuple(row.row_id for row in snapshot.selected_candidates) == (chosen_bank,)
            assert snapshot.current_review.selection.allocations == (LoanClearingSelection(loan, chosen_bank, 50000),)
            assert not snapshot.needs_reconsideration
            assert snapshot.focus.allocated_minor == expected[loan].allocated_minor == 50000
            assert snapshot.focus.remaining_minor == expected[loan].remaining_minor == 0
            chosen = snapshot.selected_candidates[0]
            assert chosen.allocated_minor == expected[chosen_bank].allocated_minor == 50000
            assert chosen.remaining_minor == expected[chosen_bank].remaining_minor == 10060
            for row in snapshot.current_residuals:
                assert (row.allocated_minor, row.remaining_minor) == (
                    expected[row.row_id].allocated_minor,
                    expected[row.row_id].remaining_minor,
                )
            if scope != SCOPE or search:
                assert snapshot.candidates == () and snapshot.total_count == 0
        assert store.connection.total_changes == before


def test_global_ranking_applies_before_paging_and_sort_changes_never_change_authority(tmp_path):
    path = tmp_path / "global-rank.db"
    banks = (
        *(("01/01/2026", -50000) for _ in range(55)),
        *(("01/15/2026", -51000) for _ in range(5)),
        ("01/15/2026", 50000),
    )
    (loan,), bank_rows = guided_profile(path, banks=banks)
    with ProfileStore.open(path) as store:
        before = store.connection.total_changes
        by_order = {}
        for order in ("suggested", "closest_date", "closest_amount"):
            first = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE, sort_order=order)
            second = store.loan_resolution_snapshot(
                PREFERENCES, focus_row_id=loan, scope=SCOPE, sort_order=order, page=1
            )
            by_order[order] = (*first.candidates, *second.candidates)
            assert first.sort_order == second.sort_order == order
            assert first.total_count == second.total_count == 61
            assert {row.row_id for row in by_order[order]} == set(bank_rows)
            assert first.basis_sha256 == second.basis_sha256 == store._source_overlap_basis()
        assert [row.amount_minor for row in by_order["suggested"][:5]] == [-51000] * 5
        assert by_order["suggested"][-1].amount_minor == 50000 and not by_order["suggested"][-1].direction_compatible
        assert by_order["closest_date"][0].amount_minor == by_order["closest_amount"][0].amount_minor == 50000
        assert [row.amount_minor for row in by_order["closest_date"][1:6]] == [-51000] * 5
        assert [row.amount_minor for row in by_order["closest_amount"][1:56]] == [-50000] * 55
        assert all(not row.financial_blocker for rows in by_order.values() for row in rows)
        assert store.connection.total_changes == before and store._active_consumed() == {}
        with pytest.raises(ProfileFormatError, match="sort_invalid"):
            store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE, sort_order="merchant_guess")


def test_all_account_coverage_is_inline_presentation_without_expanding_saved_search_scope(tmp_path):
    path = tmp_path / "all-coverage.db"
    (loan,), _banks = guided_profile(path)
    with ProfileStore.open(path) as store:
        for key in ("unselected", "missing"):
            add_test_financial_account(store, FinancialAccount(key, key.title(), "asset", "synthetic"))
        statement = _import_statement_period(store, "unselected", start=date(2026, 1, 1), end=date(2026, 1, 31))
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        summaries = {item.account_id: item for item in snapshot.coverage_accounts}
        assert summaries.keys() == {"bank", "unselected", "missing"}
        assert snapshot.scope.account_ids == ("bank",) and {item.account_id for item in snapshot.coverage} == {"bank"}
        assert summaries["bank"].selected and summaries["bank"].window_status == "period_unknown"
        full = summaries["unselected"]
        assert not full.selected and full.window_status == "full" and full.date_covered is True
        assert full.sources[0].source_sha256 == statement.source_sha256
        assert full.sources[0].capture_verified is False and full.sources[0].independent_balance_verified is True
        assert full.reconciliation_status == "not_assessed"
        assert summaries["missing"].window_status == "missing" and summaries["missing"].date_covered is False


def test_soft_consumed_capacity_and_full_school_correction_metadata_are_explicit(tmp_path):
    from .test_mohela_accounting import expense_preview

    path = tmp_path / "soft-capacity.db"
    (loan,), (bank,) = guided_profile(path, banks=(("01/14/2026", -50000),))
    with ProfileStore.open(path) as store:
        _save_partial_review(store, loan, bank)
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        saved_bank = snapshot.selected_candidates[0]
        assert saved_bank.remaining_minor == 0 and saved_bank.financial_blocker == ""
        assert "fully allocated" in saved_bank.action_blocker
        assert snapshot.focus.correction_capacity_minor is None
    school_path = tmp_path / "school-capability.db"
    (loan,), _banks = guided_profile(school_path, kind="disbursement")
    with ProfileStore.open(school_path) as store:
        school = store.post_loan_origination(expense_preview(store, loan))
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert snapshot.focus.remaining_minor == 0
        assert snapshot.focus.correction_capacity_minor == 1200000
        assert snapshot.focus.correction_entry_keys == school.entry_keys
        assert not snapshot.focus.blocker


def test_assumed_bank_date_permission_is_soft_for_staging_and_clears_when_enabled(tmp_path):
    path = tmp_path / "assumed-bank-date.db"
    (loan,), _banks = guided_profile(path)
    raw = b"Date,Account,Description,Amount,ReportedBalance\n01/15/2026,Checking A,Assumed posting date,-$500.00,Unavailable\n"
    observed = build_source_evidence(raw, CASH_DEFINITION, suffix=".csv")
    row = observed.payload.rows[0]
    assumed = row.model_copy(update={"date": row.date.model_copy(update={"provenance": "assumed", "raw": None})})
    evidence = observed.model_copy(update={"payload": observed.payload.model_copy(update={"rows": (assumed,)})})
    row_id = source_observation_reference(evidence, assumed.row_id)
    with ProfileStore.open(path) as store:
        store.import_source(raw, CASH_DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "bank")
        disabled = store.loan_resolution_snapshot(
            replace(PREFERENCES, allow_assumed_posting_dates=False), focus_row_id=loan, scope=SCOPE
        )
        blocked = next(row for row in disabled.candidates if row.row_id == row_id)
        assert blocked.financial_blocker == "" and "assumed bank accounting date" in blocked.action_blocker
        enabled = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        eligible = next(row for row in enabled.candidates if row.row_id == row_id)
        assert eligible.financial_blocker == eligible.action_blocker == ""
        assert eligible.amount_gap_minor == 0 and eligible.days_difference == 0
        assert store._active_consumed() == {}


def test_loan_date_permission_is_soft_for_staging_but_unsupported_components_are_hard(tmp_path):
    from .test_mohela_accounting import mohela_profile

    path = tmp_path / "loan-permission.db"
    (loan,), _banks = guided_profile(path)
    with ProfileStore.open(path) as store:
        snapshot = store.loan_resolution_snapshot(
            replace(PREFERENCES, allow_assumed_posting_dates=False), focus_row_id=loan, scope=SCOPE
        )
        assert snapshot.focus.financial_blocker == ""
        assert "assumed accounting dates" in snapshot.focus.blocker
        assert store._active_consumed() == {}
    unsupported = tmp_path / "unsupported-loan-parts.db"
    _bank, loan, _evidence = mohela_profile(
        unsupported, description="Payment", principal="-$80.00", interest="-$20.00", fee="$1.00", total="-$99.00"
    )
    with ProfileStore.open(unsupported) as store:
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert "finite payment/disbursement workflow" in snapshot.focus.financial_blocker
        assert snapshot.focus.correction_capacity_minor is None


def test_embedded_bank_loan_owner_exposes_no_new_capacity_or_correction_escape(tmp_path):
    path = tmp_path / "embedded-owner.db"
    (loan,), (bank,) = guided_profile(path, banks=(("01/14/2026", -50000),))
    with ProfileStore.open(path) as store:
        store.post_reviewed_loan_payment(
            bank,
            (loan,),
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reference="Whole evidenced payment",
            reason="Already settled owned event",
        )
        snapshot = store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
        assert snapshot.focus.remaining_minor == 0 and snapshot.focus.allocated_minor == 50000
        assert "complete lender or specialist event" in snapshot.focus.financial_blocker
        assert snapshot.focus.correction_capacity_minor is None and snapshot.focus.correction_entry_keys == ()
        assert snapshot.candidates[0].financial_blocker
        assert store._active_consumed() == {loan: -50000, bank: -50000}


def test_other_family_acquisition_remains_outside_guided_resolution_capabilities(tmp_path):
    from .test_origination import origination_profile, preview

    path = tmp_path / "other-family-acquisition.db"
    _bank, loan = origination_profile(path)
    with ProfileStore.open(path) as store:
        store.post_loan_origination(preview(store, loan))
        with pytest.raises(ProfileFormatError, match="source_unsupported"):
            store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)
