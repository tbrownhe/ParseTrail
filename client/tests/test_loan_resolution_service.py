"""Real actor receipts distinguish committed and rolled-back guided writes."""

import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionSelection
from parsetrail.core.profile_commands import StoreCommand, command_operation, profile_operations
from parsetrail.core.profile_service import ProfileCommitUncertain, ProfileService
from parsetrail.core.profile_store import ProfileStore

from .scoped_preferences_helpers import isolated_preferences, seed_preferences
from .test_guided_loan_resolution import SCOPE, guided_profile
from .test_loan_payments import PREFERENCES


def invoke(service, command, *, write=False, expected=None):
    return service.submit(command_operation(command, write=write), command, expected=expected).result(15)


@pytest.mark.parametrize("action", ["save", "keep", "withdraw"])
@pytest.mark.parametrize("committed", [False, True])
def test_actor_lost_ack_uses_typed_review_receipt_without_replaying(tmp_path, action, committed):
    path = tmp_path / "actor.db"
    (loan,), (bank,) = guided_profile(path)
    preferences = replace(PREFERENCES, full_startup_audit=False)
    selection = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),))
    if action != "save":
        with ProfileStore.open(path) as store:
            preview = store.preview_loan_resolution(
                selection,
                scope=SCOPE,
                preferences=preferences,
                expected_basis_sha256=store._source_overlap_basis(),
                reason="Initial explicit relationship",
            )
            store.post_loan_resolution(preview)
    paths = isolated_preferences(tmp_path / "settings.json")
    seed_preferences(paths, preferences)
    fired, armed = [], [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("Synthetic guided acknowledgment lost")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(path, profile_operations(), preferences_paths=paths, store_factory=factory)
    try:
        service.ready.result(15)
        snapshot = invoke(
            service, StoreCommand("loan_resolution_snapshot", (preferences,), {"focus_row_id": loan, "scope": SCOPE})
        )
        if action == "save":
            command = StoreCommand(
                "preview_loan_resolution",
                (selection,),
                {
                    "scope": SCOPE,
                    "preferences": preferences,
                    "expected_basis_sha256": snapshot.value.basis_sha256,
                    "reason": "Confirmed actor allocation",
                },
            )
        else:
            current = snapshot.value.current_review
            command = StoreCommand(
                "preview_" + action + "_loan_resolution",
                (current.review_id,),
                {
                    "expected_version": current.version,
                    "expected_basis_sha256": snapshot.value.basis_sha256,
                    "preferences": preferences,
                    "reason": "Explicit " + action + " decision",
                },
            )
        preview = invoke(service, command, expected=snapshot.token)
        armed[0] = True
        command = StoreCommand("post_loan_resolution", (preview.value,))
        if committed:
            result = invoke(service, command, write=True, expected=preview.token)
            assert result.committed and result.current and not result.value.already_saved
            retry = invoke(service, command, write=True, expected=result.token)
            assert retry.value.already_saved and retry.value.review_id == result.value.review_id
            assert retry.token.revision == result.token.revision
        else:
            with pytest.raises(ProfileCommitUncertain):
                invoke(service, command, write=True, expected=preview.token)
        assert fired == [True]
    finally:
        assert service.close(15)
    with ProfileStore.open(path, read_only=True) as store:
        expected = int(action != "save") + int(committed)
        assert store.connection.execute("SELECT count(*) FROM LoanResolutionReviews").fetchone() == (expected,)
        store.audit_profile()
