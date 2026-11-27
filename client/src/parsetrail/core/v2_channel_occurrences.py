"""Bounded, source-preserving occurrence matching over extracted channels.

This operation identifies copies and overlaps. It never admits a transaction.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

MAX_RULE_BYTES = 4096
MAX_CANDIDATES = 10_000
MAX_DESCRIPTION_CHARS = 512
MAX_PAGE = 100
MAX_POSITION = 20_000
MAX_MONEY_MINOR = 9_000_000_000_000_000
# Conservative parent-side allocation reservation, checked before constructing
# indexes/results. It includes 2 KiB per candidate for containers/keys/results
# and four bytes per description character. The fixed candidate/string limits
# fit this budget; future limits must not silently enlarge parent intermediates.
MAX_MATCH_WORK_BYTES = 64 * 1024 * 1024
_CANDIDATE_WORK_BYTES = 2048


class OccurrenceError(ValueError):
    """Redacted refusal of malformed or ambiguous source evidence."""


class OccurrenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: Literal["channel_occurrences_v1"]
    primary_channel: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    secondary_channel: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    scope: Literal["same_page"]

    @model_validator(mode="after")
    def distinct_channels(self) -> OccurrenceRule:
        if self.primary_channel == self.secondary_channel:
            raise ValueError("channels must differ")
        return self


def load_occurrence_rule(data: bytes) -> OccurrenceRule:
    if not data or len(data) > MAX_RULE_BYTES:
        raise OccurrenceError("rule_size")
    try:
        return OccurrenceRule.model_validate_json(data)
    except ValidationError:
        raise OccurrenceError("invalid_rule") from None


@dataclass(frozen=True, slots=True)
class Candidate:
    transaction_date: date
    posting_date: date
    amount_minor: int
    description: str
    channel: str
    page: int | None = None
    line: int | None = None
    end_line: int | None = None


@dataclass(frozen=True, slots=True)
class OccurrenceMatch:
    secondary: Candidate
    status: Literal["exact_copy", "additional_exact", "coarse_overlap", "secondary_only"]
    primary_index: int | None
    peer_indices: tuple[int, ...]


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise OccurrenceError("cancelled")


def validate_candidates(rows: list[Candidate], channel: str, *, cancelled=None) -> None:
    if len(rows) > MAX_CANDIDATES:
        raise OccurrenceError("candidate_limit")
    locations = set()
    for row in rows:
        _check_cancelled(cancelled)
        if (
            row.channel != channel
            or type(row.transaction_date) is not date
            or type(row.posting_date) is not date
            or type(row.amount_minor) is not int
            or type(row.page) is not int
            or row.page < 1
            or row.page > MAX_PAGE
            or type(row.line) is not int
            or row.line < 1
            or row.line > MAX_POSITION
            or (
                row.end_line is not None
                and (type(row.end_line) is not int or row.end_line < row.line or row.end_line > MAX_POSITION)
            )
            or not isinstance(row.description, str)
            or not row.description
            or len(row.description) > MAX_DESCRIPTION_CHARS
            or row.description != " ".join(row.description.split())
            or row.amount_minor == 0
            or abs(row.amount_minor) > MAX_MONEY_MINOR
        ):
            raise OccurrenceError("invalid_candidate")
        location = (row.page, row.line)
        if location in locations:
            raise OccurrenceError("duplicate_source_location")
        locations.add(location)


def _coarse_key(row: Candidate) -> tuple[int, date, date, int]:
    assert row.page is not None
    return (row.page, row.transaction_date, row.posting_date, row.amount_minor)


def match_occurrences(
    rule: OccurrenceRule, primary: list[Candidate], secondary: list[Candidate], *, cancelled=None
) -> tuple[OccurrenceMatch, ...]:
    """Pair exact copies one to one and label all other occurrences for review."""
    if len(primary) + len(secondary) > MAX_CANDIDATES:
        raise OccurrenceError("candidate_limit")
    _check_cancelled(cancelled)
    validate_candidates(primary, rule.primary_channel, cancelled=cancelled)
    validate_candidates(secondary, rule.secondary_channel, cancelled=cancelled)
    work_bytes = _CANDIDATE_WORK_BYTES * (len(primary) + len(secondary))
    for rows in (primary, secondary):
        for row in rows:
            _check_cancelled(cancelled)
            work_bytes += 4 * len(row.description)
            if work_bytes > MAX_MATCH_WORK_BYTES:
                raise OccurrenceError("occurrence_work_limit")
    coarse: dict[tuple[int, date, date, int], list[int]] = defaultdict(list)
    exact: dict[tuple[tuple[int, date, date, int], str], deque[int]] = defaultdict(deque)
    for index, row in enumerate(primary):
        _check_cancelled(cancelled)
        key = _coarse_key(row)
        coarse[key].append(index)
        exact[(key, row.description)].append(index)

    # Every bucket is frozen once. All matching occurrences share its immutable
    # inventory, including exact copies; tuple equality and ambiguity proof stay
    # unchanged while total stored peer references are bounded by primary rows.
    peers_by_key = {}
    for key, indices in coarse.items():
        _check_cancelled(cancelled)
        peers_by_key[key] = tuple(indices)
    coarse.clear()

    matches = []
    for row in secondary:
        _check_cancelled(cancelled)
        key = _coarse_key(row)
        exact_key = (key, row.description)
        available = exact.get(exact_key)
        peers = peers_by_key.get(key, ())
        if available:
            matches.append(OccurrenceMatch(row, "exact_copy", available.popleft(), peers))
        elif exact_key in exact:
            matches.append(OccurrenceMatch(row, "additional_exact", None, peers))
        elif peers:
            matches.append(OccurrenceMatch(row, "coarse_overlap", None, peers))
        else:
            matches.append(OccurrenceMatch(row, "secondary_only", None, ()))
    _check_cancelled(cancelled)
    return tuple(matches)
