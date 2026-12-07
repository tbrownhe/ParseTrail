"""Exact sparse step rendering preserves financial changes and path breaks."""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from parsetrail.core.account_source_balances import SourceDailyModel
from parsetrail.core.account_workspace import (
    AccountDailyBalanceReconstruction,
    AccountDailyBalanceReferenceChange,
    AccountDailyBalanceResidual,
    AccountWorkspacePoint,
    AccountWorkspaceReference,
    _daily_balance_series,
)
from parsetrail.core.profile_store import ProfileFormatError


def model(states, *, start=date(2020, 1, 1), length=2400, changes=(), residuals=()):
    events = tuple(
        AccountWorkspacePoint(
            f"state:{offset}",
            start + timedelta(days=offset),
            amount,
            "daily_reconstructed",
            "Synthetic source state",
            status="conflict" if amount is None else "known",
            segment_id=segment,
        )
        for offset, amount, segment in states
    )
    reconstruction = AccountDailyBalanceReconstruction(
        "known",
        start + timedelta(days=length - 1),
        events[-1].debit_minor,
        anchor_points=(events[0],),
        earliest_date=start,
        residuals=tuple(residuals),
        reference_changes=tuple(changes),
    )
    return SourceDailyModel(reconstruction, tuple(event.date for event in events), events, tuple(changes))


def series(source, budget=1000, *, start=None, end=None, cancelled=None):
    return _daily_balance_series(
        source,
        start or source.reconstruction.earliest_date,
        end or source.reconstruction.as_of + timedelta(days=1),
        budget,
        cancelled,
    )


def test_many_unchanged_events_are_an_exact_two_endpoint_step():
    exact = 2**53 + 1
    source = model(tuple((i * 2, exact, "one-path") for i in range(1200)))
    actual = series(source, budget=16)
    assert len(actual.points) == 2
    assert not actual.limited and actual.reduced
    assert actual.total_count == 2400
    assert actual.minimum_debit_minor == actual.maximum_debit_minor == exact
    assert "Exact step rendering" in actual.qualification


def test_dense_actual_changes_need_no_redundant_preceding_days():
    source = model(tuple((i * 2, i, "one-path") for i in range(1200)))
    actual = series(source, budget=1300)
    assert len(actual.points) == 1201 and not actual.limited
    assert tuple(p.date for p in actual.points[:-1]) == source.movement_dates
    assert (actual.minimum_debit_minor, actual.maximum_debit_minor) == (0, 1199)
    refused = series(source, budget=1000)
    assert refused.limited and not refused.points
    assert (refused.minimum_debit_minor, refused.maximum_debit_minor) == (0, 1199)


def test_sparse_steps_keep_every_spike_and_exact_extrema():
    source = model(((0, 0, "same"), (101, 1000000, "same"), (102, -50000, "same"), (103, 0, "same")))
    actual = series(source, budget=16)
    assert len(actual.points) == 5
    assert [p.debit_minor for p in actual.points] == [0, 1000000, -50000, 0, 0]
    assert (actual.minimum_debit_minor, actual.maximum_debit_minor) == (-50000, 1000000)


def test_unknown_intervals_retain_both_sides_without_a_known_connector():
    source = model(((0, 100, "before"), (10, None, None), (11, None, None), (20, 100, "after")))
    actual = series(source, budget=16)
    bydate = {p.date: p for p in actual.points}
    base = source.reconstruction.earliest_date
    assert bydate[base + timedelta(days=9)].debit_minor == 100
    assert bydate[base + timedelta(days=10)].debit_minor is None
    assert bydate[base + timedelta(days=19)].debit_minor is None
    assert bydate[base + timedelta(days=20)].debit_minor == 100
    assert bydate[base + timedelta(days=9)].segment_id == "before"
    assert bydate[base + timedelta(days=20)].segment_id == "after"
    assert base + timedelta(days=11) not in bydate


def test_reference_changes_and_agreeing_provenance_dates_remain_explicit():
    start = date(2020, 1, 1)
    first = AccountWorkspacePoint(
        "changed",
        start + timedelta(days=15),
        500,
        "reviewed_value",
        "Explicit reference",
        references=(AccountWorkspaceReference("dated_value", "cash", value_id=1),),
    )
    agreeing = replace(
        first,
        point_id="agreeing",
        date=start + timedelta(days=20),
        references=(AccountWorkspaceReference("dated_value", "cash", value_id=2),),
    )
    changes = (
        AccountDailyBalanceReferenceChange(first, 100, 400),
        AccountDailyBalanceReferenceChange(agreeing, 500, 0),
    )
    source = model(((0, 100, "old"), (15, 500, "new"), (20, 500, "new")), changes=changes)
    actual = series(source, budget=16)
    dates = {p.date for p in actual.points}
    assert start + timedelta(days=14) in dates
    assert first.date in dates and agreeing.date in dates
    assert start + timedelta(days=19) not in dates
    assert {p.segment_id for p in actual.points} == {"old", "new"}


def test_comparison_dates_survive_even_without_a_balance_change():
    start = date(2020, 1, 1)
    observation = AccountWorkspacePoint("raw", start + timedelta(days=50), 200, "source_observed", "Comparison only")
    residual = AccountDailyBalanceResidual(observation, 100, 100)
    source = model(((0, 100, "same"),), residuals=(residual,))
    actual = series(source, budget=16)
    assert next(p for p in actual.points if p.date == observation.date).debit_minor == 100
    assert len(actual.points) == 3


def test_calendar_extremes_do_not_allocate_calendar_rows():
    source = model(((0, 100, "same"),), start=date.min, length=1)
    actual = series(source, budget=16, end=date.max)
    assert len(actual.points) == 2
    assert actual.points[0].date == date.min and actual.points[-1].date == date.max - timedelta(days=1)
    assert actual.total_count == (date.max - date.min).days


def test_sparse_selection_cooperates_with_cancellation():
    source = model(tuple((i * 2, i, "same") for i in range(1200)))
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= 25

    with pytest.raises(ProfileFormatError, match="cancelled"):
        series(source, budget=10000, cancelled=cancelled)
