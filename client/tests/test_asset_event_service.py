"""Actor uncertain outcomes are reconciled from typed immutable receipts."""

import sqlite3
from datetime import date

import pytest
from parsetrail.core.asset_disposition_types import AssetEventRequest
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_commands import StoreCommand, command_operation, profile_operations
from parsetrail.core.profile_service import ProfileCommitUncertain, ProfileService
from parsetrail.core.profile_store import FinancialAccount, ProfileStore

from .scoped_preferences_helpers import isolated_preferences, seed_preferences


@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize("withdraw", [False, True])
def test_actor_lost_ack_reconciles_asset_receipt_without_replay(tmp_path, committed, withdraw):
    path = tmp_path / "actor.db"
    request = AssetEventRequest(
        "gift",
        "Watch gift",
        date(2026, 1, 1),
        "Received gift",
        new_asset=FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"),
    )
    with ProfileStore.create(path) as store:
        if withdraw:
            result = store.confirm_asset_event(store.preview_asset_event(request))
            event = store.asset_events_snapshot().events[0]
    paths = isolated_preferences(tmp_path / "prefs.json")
    seed_preferences(paths, Preferences(full_startup_audit=False))
    fired = []
    armed = [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("Synthetic asset commit acknowledgment lost")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(path, profile_operations(), preferences_paths=paths, store_factory=factory)

    def invoke(command, write=False, expected=None):
        return service.submit(command_operation(command, write=write), command, expected=expected).result(15)

    try:
        service.ready.result(15)
        if withdraw:
            read = invoke(StoreCommand("asset_events_snapshot"))
            command = StoreCommand("withdraw_asset_event", (event.event_id, event.version, "Withdraw mistaken gift"))
        else:
            read = invoke(StoreCommand("preview_asset_event", (request,)))
            command = StoreCommand("confirm_asset_event", (read.value,))
        armed[0] = True
        if committed:
            result = invoke(command, True, read.token)
            assert result.committed and result.current
            retry = invoke(command, True, result.token)
            assert retry.value.already_saved
            assert retry.token.revision == result.token.revision
        else:
            with pytest.raises(ProfileCommitUncertain):
                invoke(command, True, read.token)
        assert fired == [True]
    finally:
        assert service.close(15)
    with ProfileStore.open(path, read_only=True) as store:
        count = store.connection.execute("SELECT count(*) FROM AssetEventRevisions").fetchone()[0]
        assert count == int(withdraw) + int(committed)
        store.audit_profile()
