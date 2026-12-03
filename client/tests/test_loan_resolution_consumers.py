"""Allocations remain coherent across cash, categories, originals and reports."""

from datetime import date

from openpyxl import load_workbook
from parsetrail.core.cash_movement import cash_movement_from_store
from parsetrail.core.loan_resolution_types import (
    LoanClearingSelection,
    LoanDirectSchoolSelection,
    LoanResolutionSelection,
)
from parsetrail.core.original_navigation import OriginalJournalRequest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.report_drilldown import reviewed_entry_drilldown_from_store
from parsetrail.core.report_export import write_reviewed_journal_workbook
from parsetrail.core.resolution import unmatched_items
from parsetrail.core.transactions import transaction_scope

from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES


def save(store, loan, bank, *, school=(), corrections=()):
    selection = LoanResolutionSelection(
        (loan,),
        allocations=(LoanClearingSelection(loan, bank, 50000 if not school else 1165000),),
        direct_school=school,
        correct_entry_keys=corrections,
    )
    preview = store.preview_loan_resolution(
        selection,
        scope=SCOPE,
        preferences=PREFERENCES,
        expected_basis_sha256=store._source_overlap_basis(),
        reason="Explicit synthetic explanation",
    )
    return store.post_loan_resolution(preview)


def test_cash_components_sum_to_full_bank_once_and_partial_side_is_not_whole_proposal(tmp_path):
    path = tmp_path / "cash.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        save(store, loan, bank)
        cash = cash_movement_from_store(store, ("bank",), start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert cash.total_minor == -65000 and len(cash.rows) == 1
        assert {c.classification: c.amount_minor for c in cash.rows[0].components} == {
            "loan_principal": -42000,
            "expense": -8000,
            "unsettled_transfer": -15000,
        }
        assert "no proportional split" in cash.rows[0].event_note
        with transaction_scope(store):
            waiting = unmatched_items(store)
        assert len(waiting) == 1 and waiting[0].gross_minor == 15000 and waiting[0].row_ids == (bank,)
        assert not store.resolution_snapshot(preferences=PREFERENCES).candidates
        report = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert len(report.loan_clearing_allocations) == 1 and len(report.loan_resolution_reviews) == 1
        source = report.loan_resolution_reviews[0].focus_row_id.split(":")[2]
        hub = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert loan in hub.resolution_unresolved_row_ids


def test_partial_payment_cash_never_prorates_principal_and_interest(tmp_path):
    path = tmp_path / "partial.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        selected = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 30000),))
        preview = store.preview_loan_resolution(
            selected,
            scope=SCOPE,
            preferences=PREFERENCES,
            expected_basis_sha256=store._source_overlap_basis(),
            reason="Known gross partial relationship",
        )
        store.post_loan_resolution(preview)
        cash = cash_movement_from_store(store, ("bank",), start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert {c.classification: c.amount_minor for c in cash.rows[0].components} == {
            "loan_payment": -30000,
            "unsettled_transfer": -35000,
        }
        assert "attribution is unavailable" in cash.rows[0].event_note


def test_legacy_whole_match_is_not_reopened_by_optional_guided_projection(tmp_path):
    path = tmp_path / "legacy-match.db"
    (loan,), (bank,) = guided_profile(path, banks=(("01/14/2026", -50000),))
    with ProfileStore.open(path) as store:
        lender = store.post_reviewed_loan_payment(
            None,
            (loan,),
            expected_basis_sha256=store._source_overlap_basis(),
            preferences=PREFERENCES,
            reference="Printed lender split",
            reason="Reviewed lender",
        )
        state = store.resolution_snapshot(preferences=PREFERENCES)
        store.resolve_transfer(
            "row:" + bank,
            lender.event_id,
            preferences=PREFERENCES,
            expected_basis_sha256=state.basis_sha256,
            reason="Confirmed exact counterpart",
        )
        source = loan.split(":")[2]
        hub = store.loan_document_snapshot(PREFERENCES, source_sha256=source)
        assert dict(hub.resolution_states)[lender.event_id] == "matched"
        assert loan not in hub.resolution_unresolved_row_ids
        assert not store.connection.execute("SELECT 1 FROM LoanResolutionReviews").fetchall()


def test_school_category_and_original_provenance_are_queryable_and_exported(tmp_path):
    path = tmp_path / "school.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        old = store.post_reviewed_cash_category(bank, "income:other", purpose="income", reason="Earlier interpretation")
        school = (
            LoanDirectSchoolSelection(
                loan, "expense:education", 25000, "School evidence", "Authored use", date(2026, 1, 15)
            ),
        )
        save(store, loan, bank, school=school, corrections=(old,))
        snapshot = store.ordinary_change_snapshot(preferences=PREFERENCES)
        item = next(row for row in snapshot.rows if row.row_id == loan)
        assert item.review_category_ids == ("expense:education",) and "Education $250.00" in item.review_summary
        cash = cash_movement_from_store(store, ("bank",), start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert cash.total_minor == 1165000 and cash.rows[0].classification == "loan_proceeds"
        report = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2026, 2, 1))
        use = report.loan_direct_school_uses[0]
        targets = store.transaction_original_targets((OriginalJournalRequest(use.entry_key),))
        assert targets.targets and all(target.row_id == loan for target in targets.targets)
        detail = reviewed_entry_drilldown_from_store(
            store, "expense:education", start=date(2026, 1, 1), end=date(2026, 2, 1)
        )
        assert detail.total_minor == 25000 and loan in dict(detail.report.source_rows)
        exported = write_reviewed_journal_workbook(report, tmp_path / "school.xlsx")
        workbook = load_workbook(exported, read_only=True)
        try:
            assert {"Loan Explanations", "Loan Amount Allocations", "Loan Search Coverage", "Loan School Uses"} <= set(
                workbook.sheetnames
            )
            rows = list(workbook["Loan School Uses"].values)
            assert rows[1][4] == "25000" and rows[1][2] == loan
        finally:
            workbook.close()


def test_profile_review_saved_category_finds_partial_school_use(qtbot, tmp_path):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.global_review import GlobalReview

    from .job_wait import wait_for_jobs
    from .scoped_preferences_helpers import isolated_preferences, seed_preferences
    from .test_ordinary_changes_gui import release_view

    path = tmp_path / "school-filter.db"
    (loan,), (bank,) = guided_profile(path, kind="disbursement")
    with ProfileStore.open(path) as store:
        save(
            store,
            loan,
            bank,
            school=(
                LoanDirectSchoolSelection(
                    loan, "expense:education", 25000, "School evidence", "Authored use", date(2026, 1, 15)
                ),
            ),
        )
    paths = isolated_preferences(tmp_path / "settings.json")
    seed_preferences(paths, PREFERENCES)
    workspace = Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=paths)
    view = GlobalReview(workspace)
    qtbot.addWidget(view, before_close_func=release_view)
    wait_for_jobs(view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("ungrouped"))
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    view.saved_type.setCurrentIndex(view.saved_type.findData("expense"))
    view.saved_category.setCurrentIndex(view.saved_category.findData("expense:education"))
    assert {node.row_id for node in view.model.nodes} == {loan}
    assert "Education $250.00" in view.model.choice_text(
        next(item for item in view.snapshot.rows if item.row_id == loan)
    )
