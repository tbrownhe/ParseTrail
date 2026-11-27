"""Shared occurrence matching leaves financial disposition to the caller."""

from __future__ import annotations

from datetime import date

import pytest
from parsetrail.core.v2_channel_occurrences import (
    Candidate,
    OccurrenceError,
    OccurrenceRule,
    load_occurrence_rule,
    match_occurrences,
)
from pydantic import ValidationError

DAY = date(2026, 8, 2)
RULE = load_occurrence_rule(
    b'{"operation":"channel_occurrences_v1","primary_channel":"table","secondary_channel":"text","scope":"same_page"}'
)


def row(description: str, channel: str, line: int, *, page: int = 1, amount: int = -100) -> Candidate:
    return Candidate(DAY, DAY, amount, description, channel, page, line)


def test_exact_occurrences_are_paired_once_and_others_remain_candidates() -> None:
    primary = [row("SAME", "table", 1), row("SAME", "table", 2), row("OTHER", "table", 3)]
    secondary = [
        row("SAME", "text", 10),
        row("SAME", "text", 11),
        row("SAME", "text", 12),
        row("DIFFERENT", "text", 13),
        row("SAME", "text", 14, page=2),
    ]
    matches = match_occurrences(RULE, primary, secondary)
    assert [(item.status, item.primary_index) for item in matches] == [
        ("exact_copy", 0),
        ("exact_copy", 1),
        ("additional_exact", None),
        ("coarse_overlap", None),
        ("secondary_only", None),
    ]
    assert matches[3].peer_indices == (0, 1, 2)
    assert matches[4].secondary is secondary[4]


def test_strict_rule_and_source_locations_refuse_ambiguous_input() -> None:
    with pytest.raises(OccurrenceError, match="rule_size"):
        load_occurrence_rule(b" " * 4097)
    with pytest.raises(OccurrenceError, match="invalid_rule"):
        load_occurrence_rule(b'{"operation":"channel_occurrences_v1","python_hook":"run_me"}')
    with pytest.raises(ValidationError):
        OccurrenceRule.model_validate({**RULE.model_dump(), "python_hook": "run_me"})
    with pytest.raises(ValidationError):
        OccurrenceRule.model_validate({**RULE.model_dump(), "secondary_channel": "table"})
    with pytest.raises(OccurrenceError, match="duplicate_source_location"):
        match_occurrences(RULE, [row("A", "table", 1), row("B", "table", 1)], [])
    with pytest.raises(OccurrenceError, match="invalid_candidate"):
        match_occurrences(RULE, [], [row(" A", "text", 1)])


@pytest.mark.parametrize("count", (100, 500, 1000, 5000))
def test_dense_occurrences_share_one_immutable_inventory_and_keep_every_copy(count) -> None:
    primary = [row("SAME", "table", index + 1) for index in range(count)]
    secondary = [row("SAME", "text", index + 1) for index in range(count)]
    matches = match_occurrences(RULE, primary, secondary)
    assert len(matches) == count
    assert [match.primary_index for match in matches] == list(range(count))
    assert all(match.status == "exact_copy" for match in matches)
    assert matches[0].peer_indices == tuple(range(count))
    assert all(match.peer_indices is matches[0].peer_indices for match in matches)


def test_shared_inventory_keeps_extra_exact_and_ambiguous_occurrences() -> None:
    matches = match_occurrences(
        RULE,
        [row("SAME", "table", 1), row("OTHER", "table", 2)],
        [row("SAME", "text", 1), row("SAME", "text", 2), row("DIFFERENT", "text", 3)],
    )
    assert [match.status for match in matches] == ["exact_copy", "additional_exact", "coarse_overlap"]
    assert all(match.peer_indices is matches[0].peer_indices for match in matches)
    assert matches[0].peer_indices == (0, 1)


def test_work_reservation_refuses_before_index_allocation(monkeypatch) -> None:
    from parsetrail.core import v2_channel_occurrences as operation

    monkeypatch.setattr(operation, "MAX_MATCH_WORK_BYTES", 1)

    def unexpected_index(_row):
        raise AssertionError("a refused operation must allocate no matching index")

    monkeypatch.setattr(operation, "_coarse_key", unexpected_index)
    with pytest.raises(OccurrenceError, match="occurrence_work_limit"):
        match_occurrences(RULE, [row("SAME", "table", 1)], [row("SAME", "text", 1)])


def test_dense_matching_cancels_cooperatively() -> None:
    checks = 0

    def cancelled():
        nonlocal checks
        checks += 1
        return checks >= 100

    with pytest.raises(OccurrenceError, match="cancelled"):
        match_occurrences(
            RULE,
            [row("SAME", "table", index + 1) for index in range(5000)],
            [row("SAME", "text", index + 1) for index in range(5000)],
            cancelled=cancelled,
        )
    assert checks == 100


def test_excess_candidate_count_refuses_without_a_partial_result() -> None:
    with pytest.raises(OccurrenceError, match="candidate_limit"):
        match_occurrences(RULE, [], [row("SAME", "text", index + 1) for index in range(10001)])
