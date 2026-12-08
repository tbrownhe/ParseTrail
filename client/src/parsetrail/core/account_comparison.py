"""Consistent, bounded selected-account projections; never an aggregate account."""

from dataclasses import dataclass
from datetime import date

from parsetrail.core.account_workspace import AccountHistorySnapshot, AccountOverviewSnapshot

MAX_ACCOUNTS = 12
MAX_TOTAL_POINTS = 40_000


@dataclass(frozen=True)
class ComparisonItem:
    account_id: str
    overview: AccountOverviewSnapshot | None
    history: AccountHistorySnapshot | None
    error: str = ""


@dataclass(frozen=True)
class ComparisonSnapshot:
    account_ids: tuple[str, ...]
    start: date
    end: date
    as_of: date
    profile_revision: int
    items: tuple[ComparisonItem, ...]
    qualifications: tuple[str, ...] = ()


def snapshot(store, account_ids, *, start, end, as_of, point_budget=MAX_TOTAL_POINTS, cancelled=None):
    from parsetrail.core.profile_store import ProfileFormatError

    if (
        type(account_ids) is not tuple
        or not 1 <= len(account_ids) <= MAX_ACCOUNTS
        or any(type(key) is not str or not key for key in account_ids)
        or len(set(account_ids)) != len(account_ids)
        or any(type(day) is not date for day in (start, end, as_of))
        or start >= end
        or type(point_budget) is not int
        or not 16 * len(account_ids) <= point_budget <= MAX_TOTAL_POINTS
    ):
        raise ProfileFormatError("account_comparison_scope_invalid")

    def checkpoint():
        if cancelled is not None and cancelled():
            raise ProfileFormatError("account_comparison_cancelled")

    checkpoint()
    canonical = tuple(store.canonical_account_id(key) for key in account_ids)
    if len(set(canonical)) != len(canonical):
        raise ProfileFormatError("account_comparison_duplicate_identity")
    revision = store.profile_revision()
    budget = min(10_000, point_budget // len(canonical))
    items = []
    for key in canonical:
        checkpoint()
        overview = None
        try:
            overview = store.account_overview_snapshot(key, as_of=as_of)
            history = store.account_history_snapshot(
                key, start=start, end=end, as_of=as_of, point_budget=budget, cancelled=cancelled
            )
        except ProfileFormatError as exc:
            if str(exc) not in {
                "financial_account_missing",
                "account_workspace_account_unavailable",
                "account_history_unavailable",
            }:
                raise
            items.append(ComparisonItem(key, overview, None, "Account history unavailable; refresh the selection."))
            continue
        if overview.profile_revision != revision or history.profile_revision != revision:
            raise ProfileFormatError("account_comparison_changed_during_read")
        items.append(ComparisonItem(key, overview, history))
    checkpoint()
    return ComparisonSnapshot(
        canonical,
        start,
        end,
        as_of,
        revision,
        tuple(items),
        (
            "Each account retains its own financial kind, tracking scope and evidence coverage; no combined total is inferred.",
        ),
    )
