"""Bounded exact weighted matching; callers own financial eligibility and policy.

Unmatched vertices score zero. An optimum may be nonunique: the returned chosen
keys are an internal witness, never permission to choose between tied financial
alternatives. Callers propose only edges whose exclusion reduces the optimum.
"""

from __future__ import annotations

from collections.abc import Mapping

MAX_MATCHING_LEGS = 64
MAX_MATCHING_EDGES = 512


class MatchingLimitError(ValueError):
    """The caller must retain the complete component for explicit review."""


def maximum_weight_matching(weights, *, excluded=None, check_cancelled=None):
    """Return (exact score, witness keys) using rectangular Hungarian assignment."""
    if not isinstance(weights, Mapping) or any(
        type(key) is not tuple
        or len(key) != 2
        or any(type(part) is not str or not part for part in key)
        or type(weight) is not int
        or weight <= 0
        for key, weight in weights.items()
    ):
        raise ValueError("matching_weights_invalid")
    outgoing = tuple(sorted({key[0] for key in weights}))
    incoming = tuple(sorted({key[1] for key in weights}))
    if len(outgoing) + len(incoming) > MAX_MATCHING_LEGS or len(weights) > MAX_MATCHING_EDGES:
        raise MatchingLimitError("matching_component_limit")
    if check_cancelled is not None:
        check_cancelled()
    if not weights:
        return 0, ()
    allowed = {key: weight for key, weight in weights.items() if key != excluded}
    forbidden = max(weights.values()) * (len(outgoing) + 1) + 1
    costs = [
        [-allowed.get((out_id, in_id), -forbidden) for in_id in incoming] + [0] * len(outgoing) for out_id in outgoing
    ]
    n, m = len(outgoing), len(incoming) + len(outgoing)
    u, v, assignment, previous = [0] * (n + 1), [0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        if check_cancelled is not None:
            check_cancelled()
        assignment[0] = row
        minimum, used = [None] * (m + 1), [False] * (m + 1)
        column = 0
        while True:
            if check_cancelled is not None:
                check_cancelled()
            used[column] = True
            current = assignment[column]
            delta, next_column = None, 0
            for candidate in range(1, m + 1):
                if not used[candidate]:
                    reduced = costs[current - 1][candidate - 1] - u[current] - v[candidate]
                    if minimum[candidate] is None or reduced < minimum[candidate]:
                        minimum[candidate], previous[candidate] = reduced, column
                    if delta is None or minimum[candidate] < delta:
                        delta, next_column = minimum[candidate], candidate
            for candidate in range(m + 1):
                if used[candidate]:
                    u[assignment[candidate]] += delta
                    v[candidate] -= delta
                elif minimum[candidate] is not None:
                    minimum[candidate] -= delta
            column = next_column
            if assignment[column] == 0:
                break
        while column:
            prior = previous[column]
            assignment[column] = assignment[prior]
            column = prior
    chosen = tuple(
        sorted(
            (outgoing[assignment[column] - 1], incoming[column - 1])
            for column in range(1, len(incoming) + 1)
            if assignment[column] and (outgoing[assignment[column] - 1], incoming[column - 1]) in allowed
        )
    )
    return sum(allowed[key] for key in chosen), chosen
