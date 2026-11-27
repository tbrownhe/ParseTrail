"""The prepared index must preserve the exhaustive transfer date rule exactly."""

import random
from collections.abc import Sequence
from dataclasses import FrozenInstanceError
from datetime import date
from itertools import combinations_with_replacement

import pytest
from parsetrail.core.v2_transfer_date_index import TransferDateIndex


def _oracle(pool, outgoing, gap):
    out_min, out_max = outgoing
    return tuple(item for item, in_min, in_max in pool if max(abs(out_min - in_max), abs(out_max - in_min)) <= gap)


def test_all_small_date_bounds_match_exhaustive_oracle_in_original_order():
    bounds = tuple(combinations_with_replacement(range(100, 108), 2))
    # Deliberately neither date-sorted nor item-sortable, with duplicate bounds/items.
    pool = [(object(), minimum, maximum) for minimum, maximum in reversed(bounds)]
    pool.extend((pool[0], pool[5], pool[0]))
    index = TransferDateIndex.prepare(iter(pool))
    for outgoing in bounds:
        for gap in range(9):
            assert index.eligible(*outgoing, gap) == _oracle(pool, outgoing, gap)


@pytest.mark.parametrize("scale", (1, 2, 4))
def test_randomized_pools_match_all_oracle_results(scale):
    rng = random.Random(737 + scale)
    pool = []
    for identity in range(40 * scale):
        minimum = rng.randint(100, 200)
        pool.append((identity % 13, minimum, minimum + rng.randint(0, 70)))
    rng.shuffle(pool)
    index = TransferDateIndex.prepare(pool)
    for _ in range(40 * scale):
        minimum = rng.randint(90, 210)
        outgoing = (minimum, minimum + rng.randint(0, 70))
        for gap in range(32):
            assert index.eligible(*outgoing, gap) == _oracle(pool, outgoing, gap)


def test_bundle_rule_is_cross_endpoint_distance_not_union_span_or_one_date():
    pool = [("singleton", 115, 115), ("too-wide", 100, 160), ("endpoint-only", 130, 190)]
    index = TransferDateIndex.prepare(pool)
    # The outgoing bundle itself spans 60 days. Both cross distances to 130 are
    # 30, while its union span is 60. Endpoint selection would admit other peers.
    assert index.eligible(100, 160, 30) == ()
    assert TransferDateIndex.prepare([("middle", 130, 130)]).eligible(100, 160, 30) == ("middle",)
    assert index.eligible(100, 160, 31) == ()


@pytest.mark.parametrize("center", (date.min.toordinal(), date.max.toordinal()))
def test_extremal_dates_and_inclusive_gap_boundaries(center):
    direction = 1 if center == date.min.toordinal() else -1
    pool = [(offset, center + direction * offset, center + direction * offset) for offset in (31, 0, 8, 7, 1)]
    index = TransferDateIndex.prepare(pool)
    for gap in (0, 1, 7, 8, 30, 31):
        assert index.eligible(center, center, gap) == _oracle(pool, (center, center), gap)


def test_preparation_copies_pool_and_index_structure_is_immutable():
    pool = [("a", 100, 100), ("a", 100, 100), ("b", 101, 101)]
    index = TransferDateIndex.prepare(pool)
    pool.clear()
    assert index.eligible(100, 100, 1) == ("a", "a", "b")
    with pytest.raises(FrozenInstanceError):
        index._minimums = ()
    assert TransferDateIndex.prepare([]).eligible(100, 100, 0) == ()


@pytest.mark.parametrize("bounds", ((0, 1), (1, date.max.toordinal() + 1), (11, 10), (True, 1), (1, 1.0), (None, 1)))
def test_invalid_bounds_raise_controlled_value_error(bounds):
    with pytest.raises(ValueError, match="date bounds"):
        TransferDateIndex.prepare([("a", *bounds)])
    with pytest.raises(ValueError, match="date bounds"):
        TransferDateIndex.prepare([]).eligible(*bounds, 7)


@pytest.mark.parametrize("entry", (None, (), ("a", 1), ("a", 1, 1, 1)))
def test_malformed_bound_records_raise_controlled_value_error(entry):
    with pytest.raises(ValueError, match="each date bound"):
        TransferDateIndex.prepare([entry])


@pytest.mark.parametrize("gap", (-1, 32, True, 1.0, None))
def test_invalid_gap_raises_controlled_value_error(gap):
    with pytest.raises(ValueError, match="max_day_gap"):
        TransferDateIndex.prepare([]).eligible(100, 100, gap)


class _CountedEntries(Sequence):
    """Observe actual peer access without adding production instrumentation."""

    def __init__(self, entries):
        self.entries = entries
        self.visits = 0

    def __len__(self):
        return len(self.entries)

    def __getitem__(self, index):
        self.visits += 1
        return self.entries[index]


def test_date_disjoint_40_by_40_never_visits_peer_entries():
    january = date(2025, 1, 1).toordinal()
    october = date(2026, 10, 1).toordinal()
    pool = [(identity, october + identity, october + identity) for identity in range(40)]
    index = TransferDateIndex.prepare(pool)
    counted = _CountedEntries(index._entries)
    counted_minimums = _CountedEntries(index._minimums)
    object.__setattr__(index, "_entries", counted)
    object.__setattr__(index, "_minimums", counted_minimums)
    for offset in range(40):
        assert index.eligible(january + offset, january + offset, 7) == ()
    assert counted.visits == 0  # Exhaustive matching would visit 1,600 peers.
    assert counted_minimums.visits <= 40 * 2 * 6  # Two logarithmic searches per outgoing side.


def test_sparse_window_accesses_only_bisected_peers_and_keeps_order():
    pool = [("late", 300, 300), ("inside-2", 101, 101), ("early", 50, 50), ("inside-1", 99, 99)]
    index = TransferDateIndex.prepare(pool)
    counted = _CountedEntries(index._entries)
    object.__setattr__(index, "_entries", counted)
    assert index.eligible(100, 100, 1) == ("inside-2", "inside-1")
    assert counted.visits == 2


def test_dense_same_day_pool_preserves_every_competitor_without_truncation():
    pool = [(identity, 100, 100) for identity in range(40)]
    index = TransferDateIndex.prepare(pool)
    for _ in range(40):
        assert index.eligible(100, 100, 0) == tuple(range(40))
