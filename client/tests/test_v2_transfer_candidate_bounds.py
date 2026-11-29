"""Complete date-indexed graphs, bounded fallback and cancellation are distinct."""

import sqlite3
from dataclasses import replace
from datetime import date

import parsetrail.core.v2_pending_transfers as pending
import parsetrail.core.v2_resolution as resolution
import parsetrail.core.v2_transfer_date_index as date_index
import pytest
from parsetrail.core.v2_ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import (
    ProfileFormatError,
    TransferCandidate,
    V2ProfileStore,
    _transfer_pair_context,
)
from parsetrail.core.v2_transfer_batch import TransferBatchCancelled, plan_unique_transfers
from parsetrail.core.v2_transfer_date_index import TransferCandidateBudget, TransferDateIndex, TransferDateLimit

from .test_v2_resolution_batch import counts, prepared, proposal
from .test_v2_resolution_index import Store, exhaustive, item, movement
from .test_v2_transfer_batch import _profile


class RawStore(Store):
    _source_read_cancelled = None
    _transfer_read_cancelled = None

    def __init__(self, movements, decisions=()):
        super().__init__(movements)
        self.connection = sqlite3.connect(":memory:")
        self.connection.execute("CREATE TABLE TransferPairReviews(revision_id,context_sha256,decision)")
        self.connection.executemany(
            "INSERT INTO TransferPairReviews VALUES (?,?,?)",
            ((revision, bytes.fromhex(context), decision) for revision, context, decision in decisions),
        )

    def _transfer_movements(self, _preferences, _releasing=(), **_kwargs):
        return self.movements

    def _read_binding_corrections(self):
        return ()


def raw_oracle(store, *, gap=7, dismissed=(), include_dismissed=False):
    result = []
    for outgoing in store.movements:
        if outgoing.account_kind != "asset" or outgoing.amount_minor >= 0:
            continue
        for incoming in store.movements:
            if incoming.amount_minor != -outgoing.amount_minor:
                continue
            if store.canonical_account_id(outgoing.account_id) == store.canonical_account_id(incoming.account_id):
                continue
            days = abs((date.fromisoformat(outgoing.posting_date) - date.fromisoformat(incoming.posting_date)).days)
            if days > gap:
                continue
            pair = TransferCandidate(
                outgoing,
                incoming,
                "liability payment" if incoming.account_kind == "liability" else "asset transfer",
                days,
                outgoing.date_allowed and incoming.date_allowed,
            )
            if include_dismissed or _transfer_pair_context(pair) not in dismissed:
                result.append(pair)
    return tuple(
        sorted(result, key=lambda pair: (pair.outgoing.posting_date, pair.outgoing.row_id, pair.incoming.row_id))
    )


def track_visits(monkeypatch):
    visited = []
    original = TransferCandidateBudget.consume

    def consume(self):
        original(self)
        visited.append(self.visited)

    monkeypatch.setattr(TransferCandidateBudget, "consume", consume)
    return visited


def test_both_runtime_paths_visit_zero_peers_for_date_disjoint_40_by_40(monkeypatch):
    visited = track_visits(monkeypatch)
    raw = tuple(movement(f"out-{i}", -1000, "a", "2025-01-01") for i in range(40)) + tuple(
        movement(f"in-{i}", 1000, "b", "2026-01-01") for i in range(40)
    )
    store = RawStore(raw)
    try:
        assert V2ProfileStore._transfer_candidates(store, preferences=V2Preferences()) == ()
        assert store.canonical_calls == ["a", "b"]
    finally:
        store.connection.close()
    posted = tuple(item(f"out-{i}", "outgoing", 1000, "a", ("2025-01-01",)) for i in range(40)) + tuple(
        item(f"in-{i}", "incoming", 1000, "b", ("2026-01-01",)) for i in range(40)
    )
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    monkeypatch.setattr(pending, "read_history", lambda _store: ())
    result = resolution.snapshot(Store(()), preferences=V2Preferences())
    assert result.candidates == () and result.items == posted and result.candidate_limit_reason is None
    assert visited == []  # Two old loops would each inspect 1,600 peers.


@pytest.mark.parametrize("size", (10, 20, 40))
def test_diverse_account_date_disjoint_lookup_count_scales_with_outgoing_sides(monkeypatch, size):
    visited = track_visits(monkeypatch)
    lookups = []
    original = TransferDateIndex.eligible

    def eligible(self, *args, **kwargs):
        lookups.append(None)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(TransferDateIndex, "eligible", eligible)
    raw = tuple(movement(f"out-{i}", -1000, f"out-account-{i}", "2025-01-01") for i in range(size)) + tuple(
        movement(f"in-{i}", 1000, f"in-account-{i}", "2026-01-01") for i in range(size)
    )
    store = RawStore(raw)
    try:
        assert V2ProfileStore._transfer_candidates(store, preferences=V2Preferences()) == ()
        assert len(lookups) == size and len(store.canonical_calls) == 2 * size
    finally:
        store.connection.close()
    lookups.clear()
    posted = tuple(
        item(f"out-{i}", "outgoing", 1000, f"out-account-{i}", ("2025-01-01",)) for i in range(size)
    ) + tuple(item(f"in-{i}", "incoming", 1000, f"in-account-{i}", ("2026-01-01",)) for i in range(size))
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    monkeypatch.setattr(pending, "read_history", lambda _store: ())
    result = resolution.snapshot(Store(()), preferences=V2Preferences())
    assert result.candidate_limit_reason is None and result.candidates == () and result.items == posted
    assert len(lookups) == size and visited == []


@pytest.mark.parametrize("include_dismissed", (False, True))
def test_raw_policy_whole_graph_matches_old_oracle(include_dismissed):
    movements = (
        movement("out", -1000, "a"),
        movement("in", 1000, "b"),
        movement("disabled", 1000, "c", allowed=False),
        movement("same", 1000, "a-alias"),
        replace(movement("card", 1000, "d"), account_kind="liability"),
        movement("far", 1000, "b", "2026-03-01"),
        movement("wrong-amount", 1001, "b"),
    )
    oracle_store = RawStore(movements)
    first = raw_oracle(oracle_store)[0]
    dismissed = (_transfer_pair_context(first),)
    store = RawStore(movements, (("review", dismissed[0], "dismiss"),))
    try:
        expected = raw_oracle(oracle_store, dismissed=dismissed, include_dismissed=include_dismissed)
        result = V2ProfileStore._transfer_candidates(
            store, preferences=V2Preferences(), include_dismissed=include_dismissed
        )
        assert result == expected and any(not pair.posting_allowed for pair in result)
        assert len(store.canonical_calls) == len(set(store.canonical_calls))
    finally:
        store.connection.close()
        oracle_store.connection.close()


def test_dense_complete_resolution_retains_all_1600_competitors(monkeypatch):
    posted = tuple(item(f"out-{i}", "outgoing", 1000, "a") for i in range(40)) + tuple(
        item(f"in-{i}", "incoming", 1000, "b") for i in range(40)
    )
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    monkeypatch.setattr(pending, "read_history", lambda _store: ())
    store = Store(())
    result = resolution.snapshot(store, preferences=V2Preferences())
    assert result.candidates == exhaustive(store, posted, set(), 7)
    assert len(result.candidates) == 1600 and result.candidate_limit_reason is None


def test_same_canonical_and_wrong_expected_account_pools_do_not_spend_budget(monkeypatch):
    monkeypatch.setattr(date_index, "MAX_TRANSFER_PAIR_VISITS", 0)
    raw = (movement("out", -1000, "a"), movement("same", 1000, "a-alias"))
    store = RawStore(raw)
    try:
        assert V2ProfileStore._transfer_candidates(store, preferences=V2Preferences()) == ()
    finally:
        store.connection.close()
    posted = (
        item("out", "outgoing", 1000, "a", expected_destination_account_id="b"),
        item("wrong", "incoming", 1000, "c"),
        item("same", "incoming", 1000, "a-alias"),
    )
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    monkeypatch.setattr(pending, "read_history", lambda _store: ())
    result = resolution.snapshot(Store(()), preferences=V2Preferences())
    assert result.candidates == () and result.candidate_limit_reason is None


def test_default_dense_limit_publishes_no_partial_graph(monkeypatch):
    posted = tuple(item(f"out-{i}", "outgoing", 1000, "a") for i in range(317)) + tuple(
        item(f"in-{i}", "incoming", 1000, "b") for i in range(317)
    )
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    monkeypatch.setattr(pending, "read_history", lambda _store: ())
    visited = track_visits(monkeypatch)
    result = resolution.snapshot(Store(()), preferences=V2Preferences())
    assert result.items == posted and result.candidates == ()
    assert "100,000-peer" in result.candidate_limit_reason
    assert len(visited) == 100_000


def test_helper_shared_budget_refuses_before_entry_access_even_for_filtered_spans():
    index = TransferDateIndex.prepare((i, 100, 200) for i in range(4))
    budget = TransferCandidateBudget(limit=2)
    # Minima are in the bisect window but all maxima fail the second endpoint.
    with pytest.raises(TransferDateLimit):
        index.eligible(100, 100, 0, budget=budget)
    assert budget.visited == 2
    with pytest.raises(TransferDateLimit):
        index.eligible(100, 100, 0, budget=budget)
    assert budget.visited == 2


def test_helper_cancellation_interrupts_index_preparation_and_precedes_peer_access():
    calls = []

    def cancel():
        calls.append(None)
        if len(calls) == 2:
            raise OrdinaryBatchCancelled("synthetic cancellation")

    with pytest.raises(OrdinaryBatchCancelled):
        TransferDateIndex.prepare(((i, 100, 100) for i in range(1000)), check_cancelled=cancel)
    assert len(calls) == 2
    index = TransferDateIndex.prepare((i, 100, 100) for i in range(4))
    calls.clear()
    budget = TransferCandidateBudget(check_cancelled=cancel)
    with pytest.raises(OrdinaryBatchCancelled):
        index.eligible(100, 100, 0, budget=budget)
    assert budget.visited == 0


def test_limited_plan_retains_pending_history_refuses_preview_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "resolution.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        complete = store.prepare_transfer_resolutions(preferences=V2Preferences())
        complete_preview = proposal(store)
        before = counts(store)
        monkeypatch.setattr(date_index, "MAX_TRANSFER_PAIR_VISITS", 1)
        limited = store.prepare_transfer_resolutions(preferences=V2Preferences())
        assert limited.snapshot.candidate_limit_reason and "1-peer" in limited.snapshot.candidate_limit_reason
        assert limited.snapshot.candidates == limited.ready_pairs == limited.conflicts == limited.missing_item_ids == ()
        assert set(complete.snapshot.items) <= set(limited.snapshot.items)
        assert limited.snapshot.links == complete.snapshot.links
        assert limited.snapshot.pending_raw_item_ids == complete.snapshot.pending_raw_item_ids
        assert limited.snapshot.pending_raw_item_ids
        assert set(limited.snapshot.pending_raw_item_ids) <= {i.id for i in limited.snapshot.items}
        with pytest.raises(ProfileFormatError, match="preparation_incomplete"):
            store.preview_transfer_resolutions(limited, (), reason="Explicit review")
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.post_transfer_resolutions(complete_preview)
        pair = complete.ready_pairs[0]
        with pytest.raises(ProfileFormatError, match="preparation_incomplete"):
            store.resolve_transfer(
                pair.outgoing_id,
                pair.incoming_id,
                preferences=V2Preferences(),
                expected_basis_sha256=complete.snapshot.basis_sha256,
                reason="Explicit review",
            )
        assert counts(store) == before and not store.connection.in_transaction


def test_raw_limit_is_explicit_and_candidate_cancel_releases_owned_scope(tmp_path, monkeypatch):
    path = tmp_path / "raw.db"
    _profile(path)
    with V2ProfileStore.open(path) as store:
        monkeypatch.setattr(date_index, "MAX_TRANSFER_PAIR_VISITS", 1)
        with pytest.raises(ProfileFormatError, match="transfer_candidate_preparation_incomplete"):
            store.transfer_review_snapshot(preferences=V2Preferences())
        assert counts(store) == (0, 0, 0, 0, 0)
        assert not store.connection.in_transaction and not store._source_scope_active
    other = tmp_path / "resolution.db"
    prepared(other)
    monkeypatch.setattr(date_index, "MAX_TRANSFER_PAIR_VISITS", 100_000)
    visited = track_visits(monkeypatch)
    with V2ProfileStore.open(other) as store:
        before = counts(store)
        with pytest.raises(OrdinaryBatchCancelled):
            store.prepare_transfer_resolutions(preferences=V2Preferences(), cancelled=lambda: len(visited) >= 1)
        assert len(visited) == 1 and counts(store) == before
        assert not store.connection.in_transaction and not store._source_scope_active
        assert store._transfer_read_cancelled is None


def test_confirmed_resolution_retry_does_not_rebuild_new_candidate_graph(tmp_path, monkeypatch):
    path = tmp_path / "resolution.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposal(store)
        saved = store.post_transfer_resolutions(preview)
        before = counts(store)
        monkeypatch.setattr(date_index, "MAX_TRANSFER_PAIR_VISITS", 0)
        monkeypatch.setattr(resolution, "snapshot", lambda *_a, **_k: pytest.fail("retry rebuilt graph"))
        retried = store.post_transfer_resolutions(preview)
        assert retried.already_saved and retried.links == saved.links
        assert retried.added_entry_keys == saved.added_entry_keys and counts(store) == before


def test_raw_batch_candidate_cancellation_preserves_exception_and_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "raw.db"
    _profile(path)
    with V2ProfileStore.open(path) as store:
        plan = plan_unique_transfers(store.transfer_review_snapshot(preferences=V2Preferences()))
        visited = track_visits(monkeypatch)
        with pytest.raises(TransferBatchCancelled):
            store.post_reviewed_transfer_batch(
                plan, preferences=V2Preferences(), reason="Explicit review", cancelled=lambda: len(visited) >= 1
            )
        assert len(visited) == 1 and counts(store) == (0, 0, 0, 0, 0)
        assert not store.connection.in_transaction and store._transfer_read_cancelled is None
