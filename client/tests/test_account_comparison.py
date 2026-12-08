"""A comparison retains per-account facts in one bounded revision, with no sum."""

from datetime import date

import pytest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from .test_account_zero_closure import zero_workspace

START, END, AS_OF = date(2026, 1, 1), date(2026, 12, 8), date(2026, 12, 7)


def compare(store, ids=("occu-checking", "occu-savings"), **kwargs):
    return store.account_comparison_snapshot(ids, start=START, end=END, as_of=AS_OF, **kwargs)


def test_comparison_keeps_exact_scoped_account_facts_and_reads_no_originals(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        queries = []
        store.connection.set_trace_callback(queries.append)
        snapshot = compare(store)
        store.connection.set_trace_callback(None)
        assert snapshot.account_ids == ("occu-checking", "occu-savings")
        assert len(snapshot.items) == 2 and snapshot.start == START and snapshot.end == END
        for item in snapshot.items:
            assert item.error == "" and item.overview.account_id == item.account_id
            assert item.overview.profile_revision == item.history.profile_revision == snapshot.profile_revision
            assert item.overview == store.account_overview_snapshot(item.account_id, as_of=AS_OF)
            assert item.history == store.account_history_snapshot(
                item.account_id, start=START, end=END, as_of=AS_OF, point_budget=10000
            )
        assert not any("SourceOriginals" in query for query in queries)
        assert snapshot.items[0].history.reconstruction.debit_minor == 0
        assert snapshot.items[1].history.reconstruction.debit_minor == 10000


def test_unavailable_member_stays_visible_and_invalid_or_cancelled_scopes_refuse(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        result = compare(store, ("occu-checking", "unavailable"))
        assert len(result.items) == 2 and result.items[1].account_id == "unavailable"
        assert result.items[1].error and result.items[1].history is None
        with pytest.raises(ProfileFormatError, match="cancelled"):
            compare(store, cancelled=lambda: True)
        for ids in ((), ("occu-checking",) * 2, tuple(str(i) for i in range(13))):
            with pytest.raises(ProfileFormatError, match="scope_invalid"):
                compare(store, ids)
        with pytest.raises(ProfileFormatError, match="scope_invalid"):
            compare(store, point_budget=31)


def test_one_read_revision_survives_external_commit_between_selected_accounts(tmp_path, monkeypatch):
    import sqlite3

    from parsetrail.core.profile_store import FinancialAccount

    from .institution_helpers import add_test_financial_account

    workspace = zero_workspace(tmp_path)
    with sqlite3.connect(workspace.profile_path) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    history = ProfileStore.account_history_snapshot
    committed = []

    def interleave(store, account_id, **kwargs):
        result = history(store, account_id, **kwargs)
        if not committed:
            with ProfileStore.open(workspace.profile_path) as writer:
                add_test_financial_account(writer, FinancialAccount("late", "Concurrent new account", "asset", "occu"))
                committed.append(writer.profile_revision())
        return result

    monkeypatch.setattr(ProfileStore, "account_history_snapshot", interleave)
    with ProfileStore.open(workspace.profile_path) as store:
        snapshot = compare(store)
        assert committed[0] > snapshot.profile_revision
        assert all(
            item.overview.profile_revision == item.history.profile_revision == snapshot.profile_revision
            for item in snapshot.items
        )
        assert store.profile_revision() == committed[0]
