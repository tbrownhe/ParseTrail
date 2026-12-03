"""Pure loan discovery ordering and imported-period coverage presentation.

Suggestions are deterministic hints, never probabilities, selection or financial
authority. Calendar coverage says which statement periods have been imported;
capture, balance checks and reconciliation remain separate qualifications.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction

SORT_ORDERS = frozenset({"suggested", "closest_date", "closest_amount"})


@dataclass(frozen=True)
class LoanCoverageInterval:
    start: date
    end: date


@dataclass(frozen=True)
class LoanCoverageSource:
    source_sha256: str
    extraction_sha256: str
    section_id: str
    kind: str
    start: date | None
    end: date | None
    start_provenance: str
    end_provenance: str
    capture_verified: bool | None
    coverage_verified: bool | None
    independent_balance_verified: bool | None
    balance_scope: str | None


@dataclass(frozen=True)
class LoanCoverageAccount:
    account_id: str
    account_name: str
    selected: bool
    date_covered: bool | None
    window_status: str
    gaps: tuple[LoanCoverageInterval, ...]
    covered_intervals: tuple[LoanCoverageInterval, ...]
    sources: tuple[LoanCoverageSource, ...]
    reconciliation_status: str = "not_assessed"


def rank_candidates(candidates, *, activity_date, loan_amount_minor, loan_kind, sort_order="suggested"):
    """Rank the complete result before paging, using only exact rational costs.

    A seven-day date difference contributes the same cost as a 50% relative
    amount gap. Both costs are bounded by one, so neither raw dollar scale nor
    a single distant exact amount dominates all other evidence. Suggested order
    puts eligible bank movements in the expected direction first. Explicit date
    and amount sorts follow their named metric across every row. Existing income
    and expense categories add no penalty.
    """
    if sort_order not in SORT_ORDERS:
        raise ValueError("loan_resolution_sort_invalid")
    expected = "outgoing" if loan_kind == "payment" else "incoming" if loan_kind == "disbursement" else None
    prepared = []
    for row in candidates:
        days = (row.source_date - activity_date).days if row.source_date is not None else None
        gap = (
            abs(abs(row.amount_minor) - abs(loan_amount_minor))
            if row.amount_minor is not None and loan_amount_minor is not None
            else None
        )
        relative_gap = (
            Fraction(gap, max(abs(row.amount_minor), abs(loan_amount_minor), 1)) if gap is not None else Fraction(1)
        )
        date_gap = Fraction(abs(days), abs(days) + 7) if days is not None else Fraction(1)
        score = relative_gap + date_gap
        compatible = expected is not None and row.direction == expected
        enriched = replace(
            row,
            days_difference=days,
            amount_gap_minor=gap,
            direction_compatible=compatible,
            suggestion_score_numerator=score.numerator,
            suggestion_score_denominator=score.denominator,
        )
        tier = (bool(row.financial_blocker or row.action_blocker), not compatible)
        date_cost = abs(days) if days is not None else 10**9
        amount_cost = gap if gap is not None else 2**64
        stable = (row.source_date or date.max, row.row_id)
        if sort_order == "closest_date":
            key = (date_cost, amount_cost, *stable)
        elif sort_order == "closest_amount":
            key = (amount_cost, date_cost, *stable)
        else:
            key = (*tier, score, date_cost, amount_cost, *stable)
        prepared.append((key, enriched))
    return tuple(row for _key, row in sorted(prepared, key=lambda item: item[0]))


def _bounded_statement(source):
    return (
        source.kind == "statement"
        and source.start is not None
        and source.end is not None
        and source.start <= source.end
    )


def _unknown_may_intersect(source, start, end):
    # Activity-export endpoints describe observed activity, never the extent of
    # statement coverage. Genuine partial statement bounds retain their limit.
    return source.kind != "statement" or (
        (source.start is None or source.start <= end) and (source.end is None or source.end >= start)
    )


def _union(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start.toordinal() <= merged[-1][1].toordinal() + 1:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return tuple(LoanCoverageInterval(start, end) for start, end in merged)


def summarize_coverage(accounts, selected_ids, *, activity_date, start, end, sources_by_account):
    """Union bounded statement periods without promoting activity date bounds."""
    result = []
    for account_id, name in accounts:
        sources = tuple(sources_by_account.get(account_id, ()))
        bounded = tuple(source for source in sources if _bounded_statement(source))
        covered = _union(
            (max(start, source.start), min(end, source.end))
            for source in bounded
            if source.start <= end and source.end >= start
        )
        gaps, cursor = [], start.toordinal()
        for interval in covered:
            if cursor < interval.start.toordinal():
                gaps.append(
                    LoanCoverageInterval(date.fromordinal(cursor), date.fromordinal(interval.start.toordinal() - 1))
                )
            cursor = max(cursor, interval.end.toordinal() + 1)
        if cursor <= end.toordinal():
            gaps.append(LoanCoverageInterval(date.fromordinal(cursor), end))
        unknown = tuple(source for source in sources if not _bounded_statement(source))
        unknown_at_date = any(_unknown_may_intersect(source, activity_date, activity_date) for source in unknown)
        unknown_in_window = any(_unknown_may_intersect(source, start, end) for source in unknown)
        date_covered = (
            True
            if any(source.start <= activity_date <= source.end for source in bounded)
            else None
            if unknown_at_date
            else False
        )
        status = "full" if not gaps else "partial" if covered else "period_unknown" if unknown_in_window else "missing"
        relevant = tuple(
            source
            for source in sources
            if not _bounded_statement(source)
            or source.start <= end
            and source.end >= start
            or source.start <= activity_date <= source.end
        )
        result.append(
            LoanCoverageAccount(
                account_id, name, account_id in selected_ids, date_covered, status, tuple(gaps), covered, relevant
            )
        )
    return tuple(result)
