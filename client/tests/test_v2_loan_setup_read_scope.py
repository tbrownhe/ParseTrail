"""Loan setup reads only relevant rich facts and shares exact owned history."""

import pytest
from parsetrail.core import v2_extraction_storage, v2_loan_setup, v2_origination, v2_resolution
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_loan_setup import setup_profile


def test_exact_source_set_matches_complete_read_and_empty_stays_empty(tmp_path):
    path = tmp_path / "scope.db"
    source, _ = setup_profile(path)
    with V2ProfileStore.open(path, read_only=True) as store:
        connection = store.connection
        sources = store.source_ids()
        assert len(sources) == 2
        for reader in (
            v2_extraction_storage.read_source_sections,
            v2_extraction_storage.read_source_observations,
            v2_extraction_storage.read_source_dispositions,
        ):
            assert reader(connection, sources) == reader(connection)
            assert reader(connection, (source, source)) == reader(connection, source)
            assert reader(connection, ()) == ()
            assert reader(connection, ("0" * 64,)) == ()
            with pytest.raises(ValueError):
                reader(connection, (source, "invalid"))
        headers = v2_extraction_storage.read_source_headers
        assert headers(connection, _source_sha256s=sources) == headers(connection)
        assert headers(connection, _source_sha256s=()) == ()
        assert headers(connection, _source_sha256s=(source, source)) == tuple(
            header for header in headers(connection) if header.source_sha256 == source
        )


def test_discovery_avoids_rich_facts_for_unrelated_bank_sources(tmp_path, monkeypatch):
    path = tmp_path / "narrow.db"
    source, _ = setup_profile(path)
    with V2ProfileStore.open(path, read_only=True) as store:

        def guarded(module, name, *, headers=False, expected):
            original = getattr(module, name)

            def read(connection, selected=None, **kwargs):
                selected = kwargs.get("_source_sha256s") if headers else selected
                assert selected == expected
                return original(connection, **kwargs) if headers else original(connection, selected, **kwargs)

            monkeypatch.setattr(module, name, read)

        for name in ("read_source_sections", "read_source_dispositions"):
            guarded(v2_loan_setup, name, expected=(source,))
        guarded(v2_loan_setup, "read_source_headers", headers=True, expected=(source,))
        guarded(v2_origination, "read_source_headers", headers=True, expected=())
        guarded(v2_origination, "read_source_observations", expected=())
        tasks = store.loan_setup_tasks()
        assert len(tasks) == len(tasks[0].tasks) == 1
        assert tasks[0].tasks[0].kind == "funding_setup"
        assert tasks[0].tasks[0].status == "ready"


@pytest.mark.parametrize(
    "module,public,private",
    [
        (v2_origination, "history", "_history"),
        (v2_resolution, "transfer_legs", "_transfer_legs"),
    ],
)
def test_complete_history_reuse_expires_on_writes_and_savepoint_rollback(
    tmp_path, monkeypatch, module, public, private
):
    path = tmp_path / "history.db"
    setup_profile(path)
    with V2ProfileStore.open(path) as store:
        original = getattr(module, private)
        history = getattr(module, public)
        calls = 0

        def counted(current):
            nonlocal calls
            calls += 1
            return original(current)

        monkeypatch.setattr(module, private, counted)
        with transaction_scope(store, write=True):
            assert history(store) == history(store) == ()
            assert calls == 1
            with pytest.raises(RuntimeError, match="synthetic rollback"):
                with store._atomic_write("scope_test"):
                    store.add_category_account("expense:temporary", "Temporary", "expense")
                    assert history(store) == ()
                    assert calls == 2
                    raise RuntimeError("synthetic rollback")
            assert history(store) == ()
            assert calls == 3
            assert not any(account.id == "expense:temporary" for account in store.category_accounts())
        with transaction_scope(store):
            assert history(store) == ()
            assert calls == 4


@pytest.mark.parametrize(
    "module,public,private",
    [
        (v2_origination, "history", "_history"),
        (v2_resolution, "transfer_legs", "_transfer_legs"),
    ],
)
def test_history_in_unowned_transaction_is_not_cached_or_closed(tmp_path, monkeypatch, module, public, private):
    path = tmp_path / "foreign.db"
    setup_profile(path)
    with V2ProfileStore.open(path, read_only=True) as store:
        original = getattr(module, private)
        history = getattr(module, public)
        calls = 0

        def counted(current):
            nonlocal calls
            calls += 1
            return original(current)

        monkeypatch.setattr(module, private, counted)
        store.connection.execute("BEGIN")
        try:
            assert history(store) == history(store) == ()
            assert calls == 2
            assert store.connection.in_transaction
        finally:
            store.connection.execute("ROLLBACK")
