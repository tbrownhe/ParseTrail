"""Exact presentation hints and imported-period qualifications grant no authority."""

from dataclasses import replace
from datetime import date
from fractions import Fraction

from parsetrail.core.loan_resolution_presentation import (
    LoanCoverageSource,
    rank_candidates,
    summarize_coverage,
)
from parsetrail.core.loan_resolution_reads import LoanResolutionCandidate


def candidate(key, *, day=15, amount=-10000, blocker="", choice="Unreviewed"):
    return LoanResolutionCandidate(
        key,
        "s" * 64,
        "bank",
        "Bank",
        date(2026, 1, day),
        None,
        "observed",
        amount,
        "Observed activity",
        choice,
        action_blocker=blocker,
        direction="outgoing" if amount < 0 else "incoming",
        financial_blocker=blocker,
    )


def rank(rows, order="suggested", *, amount=-10000, kind="payment"):
    return rank_candidates(
        rows, activity_date=date(2026, 1, 15), loan_amount_minor=amount, loan_kind=kind, sort_order=order
    )


def source(key, start=None, end=None, *, kind="statement", capture=None, checks=None):
    return LoanCoverageSource(
        key,
        "e" * 64,
        "n" * 64,
        kind,
        start,
        end,
        "observed" if start else "unknown",
        "observed" if end else "unknown",
        capture,
        None,
        checks,
        "account_total",
    )


def test_suggested_balances_relative_amount_and_days_with_exact_nonprobability_costs():
    near_unequal = candidate("near", day=14, amount=-11000)
    distant_exact = candidate("distant", day=1)
    nearby_large_difference = candidate("large", amount=-1000000)
    opposite_exact = candidate("opposite", amount=10000)
    context_exact = candidate("context", blocker="Unsupported source movement")
    ranked = rank((context_exact, opposite_exact, nearby_large_difference, distant_exact, near_unequal))
    assert [row.row_id for row in ranked] == ["near", "distant", "large", "opposite", "context"]
    assert ranked[0].days_difference == -1 and ranked[0].amount_gap_minor == 1000
    assert Fraction(ranked[0].suggestion_score_numerator, ranked[0].suggestion_score_denominator) == Fraction(
        1, 11
    ) + Fraction(1, 8)
    assert ranked[0].direction_compatible and not ranked[-2].direction_compatible
    assert [row.row_id for row in rank(ranked, "closest_date")] == ["context", "opposite", "large", "near", "distant"]
    assert [row.row_id for row in rank(ranked, "closest_amount")] == ["context", "opposite", "distant", "near", "large"]
    # Exact same ratios at a different monetary scale retain the same costs.
    scaled = rank((replace(near_unequal, amount_minor=-1100000),), amount=-1000000)[0]
    assert (scaled.suggestion_score_numerator, scaled.suggestion_score_denominator) == (
        ranked[0].suggestion_score_numerator,
        ranked[0].suggestion_score_denominator,
    )


def test_existing_income_or_expense_has_no_ranking_penalty_and_ties_are_stable():
    first, second = candidate("a", choice="Income: Other"), candidate("b", choice="Expense: Education")
    assert [row.row_id for row in rank((second, first))] == ["a", "b"]
    renamed = rank((replace(second, saved_choice="Unreviewed"), replace(first, saved_choice="Expense: Other")))
    assert [row.row_id for row in renamed] == ["a", "b"]
    assert all(row.amount_gap_minor == 0 and row.days_difference == 0 for row in renamed)
    receipts = rank((candidate("outgoing"), candidate("receipt", amount=10000)), amount=10000, kind="disbursement")
    assert [row.row_id for row in receipts] == ["receipt", "outgoing"]


def test_coverage_unions_adjacent_and_overlapping_statements_without_capture_or_reconciliation_claim():
    imported = (
        source("one", date(2026, 1, 1), date(2026, 1, 10), capture=False, checks=True),
        source("overlap", date(2026, 1, 8), date(2026, 1, 20), capture=None),
        source("adjacent", date(2026, 1, 21), date(2026, 1, 31), capture=True),
    )
    (summary,) = summarize_coverage(
        (("bank", "Bank"),),
        {"bank"},
        activity_date=date(2026, 1, 15),
        start=date(2026, 1, 1),
        end=date(2026, 1, 31),
        sources_by_account={"bank": imported},
    )
    assert summary.window_status == "full" and summary.date_covered is True and summary.gaps == ()
    assert [(p.start, p.end) for p in summary.covered_intervals] == [(date(2026, 1, 1), date(2026, 1, 31))]
    assert summary.reconciliation_status == "not_assessed"
    assert [s.capture_verified for s in summary.sources] == [False, None, True]
    assert summary.sources[0].independent_balance_verified is True


def test_coverage_partial_missing_unknown_and_activity_date_are_separate_from_browse_window():
    imported = {
        "partial": (
            source("jan", date(2026, 1, 1), date(2026, 1, 31)),
            source("april", date(2026, 4, 1), date(2026, 4, 30)),
        ),
        "export": (source("activity", date(2026, 1, 1), date(2026, 4, 30), kind="activity_export"),),
    }
    summaries = summarize_coverage(
        (("partial", "Partial"), ("export", "Export"), ("missing", "Missing")),
        {"partial"},
        activity_date=date(2026, 1, 15),
        start=date(2026, 2, 1),
        end=date(2026, 4, 30),
        sources_by_account=imported,
    )
    partial, unknown, missing = summaries
    assert partial.window_status == "partial" and partial.date_covered is True and partial.selected
    assert [(p.start, p.end) for p in partial.gaps] == [(date(2026, 2, 1), date(2026, 3, 31))]
    assert unknown.window_status == "period_unknown" and unknown.date_covered is None
    assert unknown.covered_intervals == () and not unknown.selected
    assert missing.window_status == "missing" and missing.date_covered is False
    assert [(p.start, p.end) for p in missing.gaps] == [(date(2026, 2, 1), date(2026, 4, 30))]


def test_coverage_union_supports_inclusive_date_max_without_overflow():
    (summary,) = summarize_coverage(
        (("bank", "Bank"),),
        set(),
        activity_date=date.max,
        start=date.max,
        end=date.max,
        sources_by_account={"bank": (source("last", date.max, date.max),)},
    )
    assert summary.window_status == "full" and summary.date_covered is True and summary.gaps == ()
