"""Real actor confirmation, stale consent and uncertain-commit transfer outcomes."""

import sqlite3

import pytest
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_commands import StoreCommand, command_operation, profile_operations
from parsetrail.core.profile_service import ProfileCommitUncertain, ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileStore

from .scoped_preferences_helpers import isolated_preferences
from .test_resolution_batch import prepared


def invoke(service, command, *, write=False, expected=None):
    return service.submit(command_operation(command, write=write), command, expected=expected).result(10)


def proposal(service, preferences):
    plan = invoke(service, StoreCommand("prepare_transfer_resolutions", kwargs={"preferences": preferences}))
    pairs = tuple((pair.outgoing_id, pair.incoming_id) for pair in plan.value.ready_pairs)
    assert len(pairs) == 2
    return invoke(
        service,
        StoreCommand(
            "preview_transfer_resolution_changes", (plan.value, pairs), {"reason": "Confirmed actor selection"}
        ),
        expected=plan.token,
    )


def test_actor_confirms_one_set_and_retries_without_changing_money(tmp_path):
    path = tmp_path / "actor.db"
    prepared(path)
    preferences = Preferences(full_startup_audit=False)
    paths = isolated_preferences(tmp_path / "choices.json")
    save_preferences(paths, preferences)
    service = ProfileService(path, profile_operations(), preferences_paths=paths)
    try:
        service.ready.result(10)
        preview = proposal(service, preferences)
        assert preview.value.new_entry_count == preview.value.link_only_count == 1
        command = StoreCommand("post_transfer_resolution_changes", (preview.value,))
        first = invoke(service, command, write=True, expected=preview.token)
        assert first.committed and first.current and not first.value.already_saved
        assert len(first.value.links) == len(first.value.decision_revision_ids) == 2
        assert len(first.value.added_entry_keys) == 1
        retried = invoke(service, command, write=True, expected=first.token)
        assert retried.value.already_saved and retried.value.links == first.value.links
        assert retried.token.revision == first.token.revision
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (4,)
        assert store.connection.execute("SELECT count(*) FROM TransferResolutionLinks").fetchone() == (2,)
        assert store.connection.execute("SELECT count(*) FROM ResolutionChangeReceipts").fetchone() == (1,)


@pytest.mark.parametrize("committed", [False, True])
def test_lost_commit_ack_independently_audits_new_receipt_without_reposting(tmp_path, monkeypatch, committed):
    path = tmp_path / "uncertain.db"
    prepared(path)
    preferences = Preferences(full_startup_audit=False)
    paths = isolated_preferences(tmp_path / "choices.json")
    save_preferences(paths, preferences)
    fired, armed, audits = [], [False], []
    original_audit = ProfileStore.audit_profile

    def counted_audit(store, *args, **kwargs):
        audits.append(True)
        return original_audit(store, *args, **kwargs)

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("synthetic lost transfer acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    monkeypatch.setattr(ProfileStore, "audit_profile", counted_audit)
    service = ProfileService(path, profile_operations(), preferences_paths=paths, store_factory=factory)
    try:
        service.ready.result(10)
        preview = proposal(service, preferences)
        assert audits == []
        armed[0] = True
        command = StoreCommand("post_transfer_resolution_changes", (preview.value,))
        if committed:
            result = invoke(service, command, write=True, expected=preview.token)
            assert result.committed and result.current and len(result.value.links) == 2
            assert not result.value.already_saved
        else:
            with pytest.raises(ProfileCommitUncertain):
                invoke(service, command, write=True, expected=preview.token)
        assert fired == [True] and audits == [True]
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (4 if committed else 3,)
        assert store.connection.execute("SELECT count(*) FROM TransferResolutionLinks").fetchone() == (
            2 if committed else 0,
        )
        assert store.connection.execute("SELECT count(*) FROM ResolutionChangeReceipts").fetchone() == (int(committed),)


def test_actor_rejects_stale_confirmation_before_any_transfer_write(tmp_path):
    path = tmp_path / "stale.db"
    prepared(path)
    preferences = Preferences()
    paths = isolated_preferences(tmp_path / "choices.json")
    save_preferences(paths, preferences)
    service = ProfileService(path, profile_operations(), preferences_paths=paths)
    try:
        service.ready.result(10)
        preview = proposal(service, preferences)
        invoke(
            service,
            StoreCommand("add_category_account", ("expense:later", "Unrelated later category", "expense")),
            write=True,
            expected=preview.token,
        )
        with pytest.raises(ProfileServiceError, match="profile_command_stale"):
            invoke(
                service,
                StoreCommand("post_transfer_resolution_changes", (preview.value,)),
                write=True,
                expected=preview.token,
            )
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (3,)
        assert store.connection.execute("SELECT count(*) FROM TransferResolutionLinks").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM ResolutionChangeReceipts").fetchone() == (0,)
