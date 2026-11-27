"""Prepared date bounds for transfer pools already bucketed by compatible amount."""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Generic, TypeVar

_T = TypeVar("_T")
_MIN_ORDINAL = date.min.toordinal()
_MAX_ORDINAL = date.max.toordinal()
MAX_TRANSFER_PAIR_VISITS = 100_000


class TransferDateLimit(Exception):
    """The complete graph could not be constructed within its shared budget."""


@dataclass
class TransferCandidateBudget:
    """Ephemeral construction work limit; never a partial matching authority."""

    check_cancelled: Callable[[], None] | None = None
    limit: int = field(default_factory=lambda: MAX_TRANSFER_PAIR_VISITS)
    visited: int = field(default=0, init=False)

    def check(self):
        if self.check_cancelled is not None:
            self.check_cancelled()

    def consume(self):
        self.check()
        if self.visited >= self.limit:
            raise TransferDateLimit
        self.visited += 1

    @property
    def reason(self):
        return (
            f"Matching exceeded the {self.limit:,}-peer preparation limit. "
            "All unresolved sides are retained; no matches were prepared."
        )


def _validate_bounds(minimum: int, maximum: int) -> None:
    if type(minimum) is not int or type(maximum) is not int or not _MIN_ORDINAL <= minimum <= maximum <= _MAX_ORDINAL:
        raise ValueError("date bounds must be ordered integer date ordinals")


@dataclass(frozen=True, slots=True)
class TransferDateIndex(Generic[_T]):
    """Immutable pool structure retaining item references and input positions.

    Build with ``prepare``. Item values need not be sortable or unique; the
    caller retains ownership of their contents and compatible-amount bucketing.
    """

    _minimums: tuple[int, ...]
    _entries: tuple[tuple[int, _T, int], ...]

    @classmethod
    def prepare(
        cls, bounds: Iterable[tuple[_T, int, int]], *, check_cancelled: Callable[[], None] | None = None
    ) -> "TransferDateIndex[_T]":
        entries = []
        for position, bound in enumerate(bounds):
            if check_cancelled is not None and position % 64 == 0:
                check_cancelled()
            try:
                item, minimum, maximum = bound
            except (TypeError, ValueError) as exc:
                raise ValueError("each date bound must contain an item and two ordinals") from exc
            _validate_bounds(minimum, maximum)
            entries.append((minimum, position, item, maximum))
        # Explicit position tie-breaker keeps arbitrary item values out of sorting.
        entries.sort(key=lambda entry: (entry[0], entry[1]))
        if check_cancelled is not None:
            check_cancelled()
        return cls(
            tuple(entry[0] for entry in entries),
            tuple((position, item, maximum) for _minimum, position, item, maximum in entries),
        )

    def eligible(
        self, out_min: int, out_max: int, max_day_gap: int, *, budget: TransferCandidateBudget | None = None
    ) -> tuple[_T, ...]:
        """Return peers satisfying both cross-endpoint distances, in pool order.

        The rule is ``max(abs(out_min - in_max), abs(out_max - in_min)) <= gap``.
        It deliberately does not constrain either side's own span. Bisecting the
        incoming minima avoids visiting date-disjoint peers; genuinely dense
        windows still require examining all their members. Budgets/cancellation
        and all non-date eligibility decisions belong to the caller.
        """
        _validate_bounds(out_min, out_max)
        if type(max_day_gap) is not int or not 0 <= max_day_gap <= 31:
            raise ValueError("max_day_gap must be an integer from 0 to 31")
        if budget is not None:
            budget.check()
        start = bisect_left(self._minimums, out_max - max_day_gap)
        stop = bisect_right(self._minimums, out_max + max_day_gap)
        lower, upper = out_min - max_day_gap, out_min + max_day_gap
        matches = []
        for index in range(start, stop):
            if budget is not None:
                budget.consume()
            entry = self._entries[index]
            if lower <= entry[2] <= upper:
                if budget is not None:
                    budget.check()
                matches.append(entry)
        matches.sort(key=lambda entry: entry[0])
        if budget is not None:
            budget.check()
        return tuple(item for _position, item, _maximum in matches)
