"""Presentation reuse never supplies financial write authority."""

import pytest
from parsetrail.core import clearing_allocations as clearing
from parsetrail.core import loan_resolution_reads as reads
from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionSelection
from parsetrail.core.profile_commands import StoreCommand, command_operation, profile_operations
from parsetrail.core.profile_service import ProfileService
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.transactions import transaction_scope

from .scoped_preferences_helpers import isolated_preferences, seed_preferences
from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES


@pytest.fixture
def capacity_builds(monkeypatch):
    calls = []
    original = clearing.capacities

    def tracked(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(clearing, "capacities", tracked)
    return calls


def snapshot(store, loan):
    return store.loan_resolution_snapshot(PREFERENCES, focus_row_id=loan, scope=SCOPE)


def proposal(store, loan, bank):
    return store.preview_loan_resolution(
        LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 20000),)),
        scope=SCOPE,
        preferences=PREFERENCES,
        expected_basis_sha256=store._source_overlap_basis(),
        reason="Explicit synthetic cache regression",
    )


def invoke(service, command, *, write=False, expected=None):
    return service.submit(command_operation(command, write=write), command, expected=expected).result(15)


def test_unchanged_reads_reuse_capacity_and_local_write_invalidates(tmp_path, capacity_builds):
    path = tmp_path / "local.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        capacity_builds.clear()
        before = store.connection.total_changes
        first, second = snapshot(store, loan), snapshot(store, loan)
        assert first.focus.remaining_minor == second.focus.remaining_minor == 50000
        assert len(capacity_builds) == 1 and store.connection.total_changes == before
        store.post_loan_resolution(proposal(store, loan, bank))
        capacity_builds.clear()
        first, second = snapshot(store, loan), snapshot(store, loan)
        assert first.focus.allocated_minor == second.focus.allocated_minor == 20000
        assert first.focus.remaining_minor == second.focus.remaining_minor == 30000
        assert len(capacity_builds) == 1


def test_external_withdrawal_invalidates_cached_capacity(tmp_path, capacity_builds):
    path = tmp_path / "external.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        saved = store.post_loan_resolution(proposal(store, loan, bank))
        assert snapshot(store, loan).focus.allocated_minor == 20000
        local_changes = store.connection.total_changes
        version = store.connection.execute("PRAGMA data_version").fetchone()[0]
        with ProfileStore.open(path) as external:
            external.withdraw_loan_resolution(
                saved.review_id,
                expected_version=saved.version,
                expected_basis_sha256=external._source_overlap_basis(),
                preferences=PREFERENCES,
                reason="External explicit withdrawal",
            )
        assert store.connection.total_changes == local_changes
        assert store.connection.execute("PRAGMA data_version").fetchone()[0] != version
        capacity_builds.clear()
        first, second = snapshot(store, loan), snapshot(store, loan)
        assert first.focus.allocated_minor == second.focus.allocated_minor == 0
        assert first.focus.remaining_minor == second.focus.remaining_minor == 50000
        assert len(capacity_builds) == 1
        store.audit_profile()


def test_write_reads_bypass_cache_and_rollback_invalidates(tmp_path, capacity_builds):
    path = tmp_path / "rollback.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        assert snapshot(store, loan).focus.allocated_minor == 0
        with pytest.raises(RuntimeError, match="Deliberate synthetic rollback"):
            with transaction_scope(store, write=True):
                assert not clearing.has_amount_relationships(store)
                store.post_loan_resolution(proposal(store, loan, bank))
                assert clearing.has_amount_relationships(store)
                capacity_builds.clear()
                first, second = snapshot(store, loan), snapshot(store, loan)
                assert first.focus.allocated_minor == second.focus.allocated_minor == 20000
                assert len(capacity_builds) == 2
                raise RuntimeError("Deliberate synthetic rollback")
        capacity_builds.clear()
        first, second = snapshot(store, loan), snapshot(store, loan)
        assert first.focus.allocated_minor == second.focus.allocated_minor == 0
        assert len(capacity_builds) == 1 and not clearing.has_amount_relationships(store)
        assert store._active_consumed() == {}
        store.audit_profile()


def test_actor_financial_post_never_uses_presentation_cache(tmp_path, monkeypatch):
    path = tmp_path / "actor.db"
    (loan,), (bank,) = guided_profile(path)
    paths = isolated_preferences(tmp_path / "settings.json")
    seed_preferences(paths, PREFERENCES)
    service = ProfileService(path, profile_operations(), preferences_paths=paths)
    try:
        service.ready.result(15)
        frame = invoke(
            service, StoreCommand("loan_resolution_snapshot", (PREFERENCES,), {"focus_row_id": loan, "scope": SCOPE})
        )
        prepared = invoke(
            service,
            StoreCommand(
                "preview_loan_resolution",
                (LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 20000),)),),
                {
                    "scope": SCOPE,
                    "preferences": PREFERENCES,
                    "expected_basis_sha256": frame.value.basis_sha256,
                    "reason": "Authoritative actor financial confirmation",
                },
            ),
            expected=frame.token,
        )

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Financial mutation reached presentation cache")

        monkeypatch.setattr(reads, "_presentation_cached", forbidden)
        saved = invoke(
            service, StoreCommand("post_loan_resolution", (prepared.value,)), write=True, expected=prepared.token
        )
        assert saved.committed and saved.value.residuals[0].allocated_minor == 20000
        assert saved.value.residuals[0].remaining_minor == 30000
    finally:
        assert service.close(15)
    with ProfileStore.open(path, read_only=True) as store:
        store.audit_profile()
        assert sorted(store._active_consumed().values()) == [-65000, -50000]
