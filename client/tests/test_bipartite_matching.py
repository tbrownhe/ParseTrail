"""Exact optimum and forced edges are checked against exhaustive assignments."""

from itertools import product

import pytest
from parsetrail.core.bipartite_matching import MatchingLimitError, maximum_weight_matching


def _optima(weights):
    left = sorted({key[0] for key in weights})
    choices = [(None, *(right for out, right in weights if out == node)) for node in left]
    best, optima = -1, []
    for selected in product(*choices):
        rights = [value for value in selected if value is not None]
        if len(set(rights)) != len(rights):
            continue
        edges = frozenset((node, right) for node, right in zip(left, selected, strict=True) if right is not None)
        score = sum(weights[edge] for edge in edges)
        if score > best:
            best, optima = score, [edges]
        elif score == best:
            optima.append(edges)
    return best, set.intersection(*(set(edges) for edges in optima))


def test_every_small_graph_optimum_and_forced_edges_match_exhaustive_oracle():
    possible = tuple(product(("a", "b", "c"), ("x", "y", "z")))
    for bits in product((False, True), repeat=len(possible)):
        weights = {
            edge: 1 + index % 3 for index, (edge, present) in enumerate(zip(possible, bits, strict=True)) if present
        }
        expected_score, expected_forced = _optima(weights)
        score, chosen = maximum_weight_matching(weights)
        assert score == expected_score
        assert sum(weights[edge] for edge in chosen) == score
        assert len({edge[0] for edge in chosen}) == len({edge[1] for edge in chosen}) == len(chosen)
        forced = {edge for edge in chosen if maximum_weight_matching(weights, excluded=edge)[0] < score}
        assert forced == expected_forced


def test_equal_score_with_different_cardinality_has_no_hidden_tie_break():
    weights = {("a", "x"): 2, ("a", "y"): 1, ("b", "x"): 1}
    score, chosen = maximum_weight_matching(weights)
    assert score == 2
    assert not any(maximum_weight_matching(weights, excluded=edge)[0] < score for edge in chosen)


def test_large_integer_scores_stay_exact_and_missing_edges_are_never_selected():
    weights = {("a", "x"): 2**70, ("a", "y"): 2**70 - 1, ("b", "x"): 2**70 - 2}
    assert maximum_weight_matching(weights) == (2**71 - 3, (("a", "y"), ("b", "x")))


@pytest.mark.parametrize("weights", [{("a", "x"): True}, {("a", "x"): 0}, {("a", "x"): -1}, {("a",): 1}])
def test_invalid_scores_and_keys_refuse(weights):
    with pytest.raises(ValueError, match="matching_weights_invalid"):
        maximum_weight_matching(weights)


@pytest.mark.parametrize(
    "weights",
    [{(str(index), "x"): 1 for index in range(64)}, {(f"a{i}", f"b{j}"): 1 for i in range(23) for j in range(23)}],
)
def test_resource_limits_refuse_without_dropping_edges(weights):
    original = dict(weights)
    with pytest.raises(MatchingLimitError, match="matching_component_limit"):
        maximum_weight_matching(weights)
    assert weights == original


def test_cancellation_propagates_without_mutating_input():
    weights = {("a", "x"): 1}

    def cancelled():
        raise RuntimeError("cancelled exact matching")

    with pytest.raises(RuntimeError, match="cancelled exact matching"):
        maximum_weight_matching(weights, check_cancelled=cancelled)
    assert weights == {("a", "x"): 1}
