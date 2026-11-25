"""Finite cross-source candidate descriptions; matching never decides identity."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Literal

LEGACY_OVERLAP_RULE = "v2-source-overlap-2"
OVERLAP_RULE = "v2-source-overlap-3"
SOURCE_DATE_WINDOW_DAYS = 0
LEGACY_SOURCE_DATE_WINDOW_DAYS = 3


@dataclass(frozen=True)
class SourceOverlapRow:
    row_id: str
    source_sha256: str
    account_id: str
    account_name: str
    source_date: str | None
    date_role: str
    date_provenance: str
    amount_minor: int
    description: str
    locations: tuple[str, ...]
    active_allocated_minor: int
    has_journal_history: bool
    repeat_support_history_validated: bool = False


@dataclass(frozen=True)
class SourceOverlapCandidate:
    left: SourceOverlapRow
    right: SourceOverlapRow
    state: Literal["pending", "distinct", "repeat", "supporting", "stale", "posted_conflict"]
    retained_row_id: str | None
    revision_id: int | None
    basis_sha256: str
    left_root_row_id: str | None = None
    right_root_row_id: str | None = None
    left_group_row_ids: tuple[str, ...] = ()
    right_group_row_ids: tuple[str, ...] = ()
    repeat_edges: tuple[tuple[str, str], ...] = ()
    current_candidate: bool = True
    date_match_reason: str | None = None


@dataclass(frozen=True)
class SourceOverlapInventory:
    candidates: tuple[SourceOverlapCandidate, ...]
    truncated: bool
    total_pairs: int
    rule: str = OVERLAP_RULE
    basis_sha256: str = ""
    profile_sha256: str = ""


def bucket_key(row: SourceOverlapRow) -> tuple[str, int, str, str]:
    return row.account_id, row.amount_minor, row.source_date, row.date_role


def _source_day(row: SourceOverlapRow) -> int:
    if row.source_date is None:
        raise ValueError("source_overlap_date_unknown")
    day = date.fromisoformat(row.source_date)
    if day.isoformat() != row.source_date:
        raise ValueError("source_overlap_date_invalid")
    return day.toordinal()


def _candidate_row(row: SourceOverlapRow) -> bool:
    return (
        row.source_date is not None
        and row.date_provenance != "unknown"
        and row.date_role in {"posting_date", "activity_date"}
        and type(row.amount_minor) is int
        and row.amount_minor != 0
    )


def nearby_source_pair(left: SourceOverlapRow, right: SourceOverlapRow) -> bool:
    """Candidate eligibility only; no identity, group or posting decision."""
    return _source_pair(left, right, SOURCE_DATE_WINDOW_DAYS)


def legacy_source_pair(left: SourceOverlapRow, right: SourceOverlapRow) -> bool:
    """Validate retained rule-2 history without widening new discovery."""
    return _source_pair(left, right, LEGACY_SOURCE_DATE_WINDOW_DAYS)


def _source_pair(left, right, window):
    if (
        left.row_id == right.row_id
        or left.source_sha256 == right.source_sha256
        or left.account_id != right.account_id
        or not _candidate_row(left)
        or not _candidate_row(right)
        or left.amount_minor != right.amount_minor
    ):
        return False
    return abs(_source_day(left) - _source_day(right)) <= window


def nearby_source_reason(left: SourceOverlapRow, right: SourceOverlapRow) -> str | None:
    if not nearby_source_pair(left, right):
        return None
    days = abs(_source_day(left) - _source_day(right))
    role_note = "; source date roles differ" if left.date_role != right.date_role else ""
    return ("Same source date" if days == 0 else f"Source dates {days} day(s) apart") + role_note


def legacy_source_reason(left: SourceOverlapRow, right: SourceOverlapRow) -> str | None:
    if not legacy_source_pair(left, right):
        return None
    days = abs(_source_day(left) - _source_day(right))
    role_note = "; source date roles differ" if left.date_role != right.date_role else ""
    return f"Saved earlier review: source dates {days} day(s) apart" + role_note


def pairwise_source_group(rows: Iterable[SourceOverlapRow], *, legacy: bool = False) -> bool:
    """A repeat group cannot extend a date window through a chain."""
    members = tuple(rows)
    predicate = legacy_source_pair if legacy else nearby_source_pair
    return all(predicate(left, right) for index, left in enumerate(members) for right in members[index + 1 :])


class NearbySourceIndex:
    """Finite date-window index without a display cap or materialized pair list.

    Keep all rows, including supporting occurrences. A caller must review groups
    and decisions separately; dropping aliases here would hide outsider edges.
    Counting uses date searches and source multiplicities rather than visiting
    every pair, including when many sources share one date and amount.
    """

    def __init__(self, rows: Iterable[SourceOverlapRow]):
        self.rows: dict[str, SourceOverlapRow] = {}
        cohorts: dict[tuple[str, int], list[tuple[int, str]]] = {}
        by_source: dict[tuple[tuple[str, int], str], list[tuple[int, str]]] = {}
        for row in rows:
            if row.row_id in self.rows:
                raise ValueError("source_overlap_duplicate_row")
            self.rows[row.row_id] = row
            if not _candidate_row(row):
                continue
            day = _source_day(row)
            cohort = row.account_id, row.amount_minor
            cohorts.setdefault(cohort, []).append((day, row.row_id))
            by_source.setdefault((cohort, row.source_sha256), []).append((day, row.row_id))
        self._cohorts = {key: tuple(sorted(items)) for key, items in cohorts.items()}
        self._days = {key: tuple(day for day, _row_id in items) for key, items in self._cohorts.items()}
        self._source_items = {key: tuple(sorted(items)) for key, items in by_source.items()}
        self._source_days = {key: tuple(day for day, _row_id in items) for key, items in self._source_items.items()}
        self._run_ends = {}
        for cohort, items in self._cohorts.items():
            ends = [len(items)] * len(items)
            run_end = len(items)
            for position in range(len(items) - 1, -1, -1):
                if position + 1 < len(items) and (
                    self.rows[items[position][1]].source_sha256 != self.rows[items[position + 1][1]].source_sha256
                ):
                    run_end = position + 1
                ends[position] = run_end
            self._run_ends[cohort] = tuple(ends)

    def neighbors(self, row_id: str) -> tuple[str, ...]:
        return tuple(self.iter_neighbors(row_id))

    def iter_neighbors(self, row_id: str) -> Iterator[str]:
        """Yield the unchanged date/row ordering without materializing all edges."""
        row = self.rows[row_id]
        if not _candidate_row(row):
            return
        key, day = (row.account_id, row.amount_minor), _source_day(row)
        low = bisect_left(self._days[key], day - SOURCE_DATE_WINDOW_DAYS)
        high = bisect_right(self._days[key], day + SOURCE_DATE_WINDOW_DAYS)
        items, run_ends = self._cohorts[key], self._run_ends[key]
        position = low
        while position < high:
            _other_day, other_id = items[position]
            if self.rows[other_id].source_sha256 == row.source_sha256:
                # Runs can extend outside the date window. Jumping past high
                # simply ends the traversal and cannot omit an outside source.
                position = run_ends[position]
            else:
                yield other_id
                position += 1

    def count_pairs(self, *, source_sha256: str | None = None) -> int:
        total = 0
        for key, items in self._cohorts.items():
            days = self._days[key]
            for offset, (day, row_id) in enumerate(items):
                source = self.rows[row_id].source_sha256
                if source_sha256 is not None:
                    if source != source_sha256:
                        continue
                    low = bisect_left(days, day - SOURCE_DATE_WINDOW_DAYS)
                    high = bisect_right(days, day + SOURCE_DATE_WINDOW_DAYS)
                    same = self._source_days[key, source]
                    total += (
                        high
                        - low
                        - (
                            bisect_right(same, day + SOURCE_DATE_WINDOW_DAYS)
                            - bisect_left(same, day - SOURCE_DATE_WINDOW_DAYS)
                        )
                    )
                else:
                    high = bisect_right(days, day + SOURCE_DATE_WINDOW_DAYS)
                    same = self._source_days[key, source]
                    # Same-date ties are ordered by row id; subtract only the
                    # same-source rows on the forward side of this position.
                    same_forward = bisect_right(same, day + SOURCE_DATE_WINDOW_DAYS) - bisect_right(
                        self._source_items[key, source], (day, row_id)
                    )
                    total += high - offset - 1 - same_forward
        return total

    def pairs(self, *, source_sha256: str | None = None) -> Iterator[tuple[str, str]]:
        for key in sorted(self._cohorts):
            items, days = self._cohorts[key], self._days[key]
            for offset, (day, row_id) in enumerate(items):
                row = self.rows[row_id]
                high = bisect_right(days, day + SOURCE_DATE_WINDOW_DAYS)
                for _other_day, other_id in items[offset + 1 : high]:
                    other = self.rows[other_id]
                    if row.source_sha256 == other.source_sha256:
                        continue
                    if source_sha256 is None or source_sha256 in (row.source_sha256, other.source_sha256):
                        yield tuple(sorted((row_id, other_id)))
