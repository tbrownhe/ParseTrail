"""Owned connection/snapshot, known commit and strict normal-read boundary."""

import sqlite3
from concurrent.futures import CancelledError
from threading import Event, get_ident

import pytest
from parsetrail.core.profile_service import (
    ProfileCommandCancelled,
    ProfileOperation,
    ProfileService,
    ProfileServiceError,
)

from .scoped_preferences_helpers import isolated_preferences, seed_preferences


class Store:
    def __init__(self, path, audits, owners):
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.audits, self.owners = audits, owners
        self.owners.append(("open", get_ident()))

    def audit_profile(self, *, cancelled):
        assert not cancelled()
        self.audits.append(get_ident())
        self.connection.execute("BEGIN")
        try:
            assert self.connection.execute("SELECT count(*) FROM Facts WHERE amount<0").fetchone()[0] == 0
        finally:
            self.connection.execute("ROLLBACK")

    def profile_identity(self):
        return "public-service-fixture"

    def profile_revision(self):
        return self.connection.execute("SELECT revision FROM State").fetchone()[0]

    def __exit__(self, *_args):
        self.owners.append(("close", get_ident()))
        self.connection.close()


def profile(tmp_path):
    path = tmp_path / "service.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            "CREATE TABLE State(revision INTEGER NOT NULL); INSERT INTO State VALUES(0);"
            "CREATE TABLE Facts(amount INTEGER NOT NULL); INSERT INTO Facts VALUES(10);"
            "CREATE TABLE SourceOriginals(content BLOB NOT NULL); INSERT INTO SourceOriginals VALUES(x'616263');"
            "CREATE TRIGGER facts_update AFTER UPDATE ON Facts BEGIN UPDATE State SET revision=revision+1; END;"
        )
    return path


def read(store, _arguments, _cancelled):
    return store.connection.execute("SELECT amount FROM Facts").fetchone()[0], get_ident()


def write(store, amount, _cancelled):
    store.connection.execute("UPDATE Facts SET amount=?", (amount,))
    return amount


def make_service(path, operations=None, **kwargs):
    audits, owners = [], []
    service = ProfileService(
        path,
        operations or {"read": ProfileOperation(read), "write": ProfileOperation(write, write=True)},
        store_factory=lambda path: Store(path, audits, owners),
        **kwargs,
    )
    service.ready.result(5)
    return service, audits, owners


def test_one_owned_connection_revision_staleness_and_external_reaudit(tmp_path):
    path = profile(tmp_path)
    service, audits, owners = make_service(path)
    try:
        first = service.submit("read").result(5)
        saved = service.submit("write", 20, expected=first.token).result(5)
        assert saved.committed and saved.value == 20 and saved.token.revision == 1
        current = service.submit("read", expected=saved.token).result(5)
        assert current.value[0] == 20 and len(audits) == 1
        with sqlite3.connect(path) as external:
            external.execute("UPDATE Facts SET amount=30")
        with pytest.raises(ProfileServiceError, match="stale"):
            service.submit("write", 40, expected=current.token).result(5)
        reloaded = service.submit("read").result(5)
        assert reloaded.value[0] == 30 and reloaded.token.generation > current.token.generation
    finally:
        assert service.close(5)
    assert {thread for _, thread in owners} == {audits[0]}
    assert audits[0] != get_ident()


def test_actor_page_budget_is_connection_local_and_preserves_durability_on_reopen(tmp_path, monkeypatch):
    snapshots = []
    original = Store.audit_profile

    def audit(store, **kwargs):
        values = tuple(
            store.connection.execute("PRAGMA " + name).fetchone()[0]
            for name in ("cache_size", "foreign_keys", "synchronous", "journal_mode", "cache_spill")
        )
        snapshots.append(values)
        return original(store, **kwargs)

    monkeypatch.setattr(Store, "audit_profile", audit)
    path = profile(tmp_path)
    service, _, _ = make_service(path)
    try:
        assert service.submit("read").result(5).value[0] == 10
        with sqlite3.connect(path) as outside:
            assert outside.execute("PRAGMA cache_size").fetchone()[0] == -2000
            outside.execute("UPDATE Facts SET amount=20")
        assert service.submit("read").result(5).value[0] == 20
    finally:
        assert service.close(5)
    assert len(snapshots) == 2
    for budget, foreign_keys, synchronous, journal_mode, spill in snapshots:
        assert budget == -32768
        assert (foreign_keys, synchronous, journal_mode) == (1, 2, "delete")
        assert spill > 0


def test_normal_reads_refuse_archive_and_transaction_ownership(tmp_path):
    def archive(store, _args, _cancelled):
        return store.connection.execute("SELECT content FROM SourceOriginals").fetchone()[0]

    def commit(store, _args, _cancelled):
        store.connection.execute("COMMIT")

    service, _, _ = make_service(
        profile(tmp_path),
        {
            "archive": ProfileOperation(archive),
            "detail": ProfileOperation(archive, evidence_access=True),
            "commit": ProfileOperation(commit, write=True),
            "read": ProfileOperation(read),
        },
    )
    try:
        with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
            service.submit("archive").result(5)
        assert service.submit("detail").result(5).value == b"abc"
        with pytest.raises(sqlite3.DatabaseError, match="authorized"):
            service.submit("commit").result(5)
        assert service.submit("read").result(5).value[0] == 10
    finally:
        assert service.close(5)


def test_rollback_and_known_commit_memory_failure(tmp_path):
    def failed(store, _args, _cancelled):
        store.connection.execute("UPDATE Facts SET amount=99")
        raise ValueError("synthetic refusal")

    def publish(_token, _value):
        raise RuntimeError("synthetic publication failure")

    service, audits, _ = make_service(
        profile(tmp_path),
        {
            "read": ProfileOperation(read),
            "write": ProfileOperation(write, write=True),
            "failed": ProfileOperation(failed, write=True),
        },
        publish=publish,
    )
    try:
        with pytest.raises(ValueError, match="refusal"):
            service.submit("failed").result(5)
        before = service.submit("read").result(5)
        assert before.value[0] == 10 and before.token.revision == 0
        result = service.submit("write", 40, expected=before.token).result(5)
        assert result.committed and not result.current and result.value == 40
        assert result.publication_error == "profile_memory_publication_failed"
        after = service.submit("read").result(5)
        assert after.value[0] == 40 and after.token.revision == 1
        assert after.token.generation > result.token.generation and len(audits) >= 3
    finally:
        assert service.close(5)


def test_data_only_requests_and_confirmed_writes_survive_close(tmp_path):
    entered, release = Event(), Event()

    def held(store, amount, _cancelled):
        entered.set()
        assert release.wait(5)
        return write(store, amount, _cancelled)

    service, _, _ = make_service(profile(tmp_path), {"write": ProfileOperation(held, write=True)})
    try:
        with pytest.raises(TypeError, match="data"):
            service.submit("write", lambda: None)
        future = service.submit("write", 50)
        assert entered.wait(5) and not future.cancel() and not future.request_cancel()
        assert not service.close(0.01)
        release.set()
        assert future.result(5).committed
        assert service.close(5)
    finally:
        release.set()
        assert service.close(5)


def test_cancelled_queued_read_does_not_run(tmp_path):
    entered, release = Event(), Event()

    def held(store, _args, _cancelled):
        entered.set()
        assert release.wait(5)
        return read(store, _args, _cancelled)

    service, _, _ = make_service(profile(tmp_path), {"read": ProfileOperation(held)})
    try:
        first = service.submit("read")
        assert entered.wait(5)
        queued = service.submit("read")
        assert queued.cancel()
        release.set()
        first.result(5)
        with pytest.raises((CancelledError, ProfileCommandCancelled)):
            queued.result(5)
    finally:
        release.set()
        assert service.close(5)


def test_refused_read_retains_admitted_authority_and_deep_freezes_arguments(tmp_path):
    from dataclasses import dataclass

    from parsetrail.core.profile_service import _data

    @dataclass(frozen=True)
    class Request:
        values: tuple

    original = {"amount": [10]}
    frozen = _data(Request((original,)))
    original["amount"].append(20)
    assert frozen.values[0]["amount"] == (10,)
    with pytest.raises(TypeError):
        frozen.values[0]["amount"] = (99,)

    def refuse(_store, _args, _cancelled):
        raise ValueError("date permission is disabled")

    service, audits, _ = make_service(
        profile(tmp_path),
        {
            "read": ProfileOperation(read),
            "refuse": ProfileOperation(refuse),
            "write": ProfileOperation(write, write=True),
        },
    )
    try:
        before = service.submit("read").result(5)
        with pytest.raises(ValueError, match="permission"):
            service.submit("refuse", expected=before.token).result(5)
        saved = service.submit("write", 20, expected=before.token).result(5)
        assert saved.committed and len(audits) == 1
    finally:
        assert service.close(5)


def test_current_token_cannot_authorize_preview_carrying_old_preferences(tmp_path):
    from dataclasses import replace

    from parsetrail.core.preferences import Preferences, save_preferences

    preferences = tmp_path / "preferences.json"
    old = Preferences()
    save_preferences(isolated_preferences(preferences), old)
    service, _, _ = make_service(
        profile(tmp_path),
        {
            "read": ProfileOperation(read),
            "write": ProfileOperation(lambda store, args, stop: write(store, args[1], stop), write=True),
        },
        preferences_paths=isolated_preferences(preferences),
    )
    try:
        first = service.submit("read").result(5)
        save_preferences(
            isolated_preferences(preferences),
            replace(old, allow_assumed_posting_dates=not old.allow_assumed_posting_dates),
        )
        refreshed = service.submit("read").result(5)
        assert refreshed.token.preferences_sha256 != first.token.preferences_sha256
        with pytest.raises(ProfileServiceError, match="authorization_preferences_stale"):
            service.submit("write", (old, 99), expected=refreshed.token).result(5)
        assert service.submit("read").result(5).value[0] == 10
    finally:
        assert service.close(5)


@pytest.mark.parametrize("malformed", [False, True], ids=["superseded", "unreadable"])
def test_known_commit_keeps_original_ack_when_preferences_change_inside_publication(tmp_path, malformed):
    from dataclasses import replace

    from parsetrail.core.preferences import Preferences, save_preferences

    path, preferences = profile(tmp_path), tmp_path / "preferences.json"
    initial = Preferences()
    save_preferences(isolated_preferences(preferences), initial)
    published = []

    def publish(token, value):
        published.append((token, value))
        if malformed:
            preferences.write_bytes(b"invalid replacement after commit")
        else:
            save_preferences(isolated_preferences(preferences), replace(initial, allow_assumed_posting_dates=True))

    service, audits, _owners = make_service(path, preferences_paths=isolated_preferences(preferences), publish=publish)
    try:
        basis = service.submit("read").result(5)
        outcome = service.submit("write", 20, expected=basis.token).result(5)
        assert outcome.committed and not outcome.current and outcome.value == 20
        assert outcome.token == published[0][0] and published == [(outcome.token, 20)]
        assert outcome.token.preferences_sha256 == basis.token.preferences_sha256
        assert outcome.token.revision == 1
        assert outcome.publication_error == "profile_preferences_changed_after_commit"
        with sqlite3.connect(path) as verify:
            assert verify.execute("SELECT amount FROM Facts").fetchone() == (20,)
        if malformed:
            seed_preferences(isolated_preferences(preferences), replace(initial, allow_assumed_posting_dates=True))
        current = service.submit("read").result(5)
        assert current.value[0] == 20 and current.token.preferences_sha256 != outcome.token.preferences_sha256
        assert len(audits) == 1
    finally:
        assert service.close(5)


def test_file_identity_change_before_commit_rolls_back(tmp_path, monkeypatch):
    from parsetrail.core import profile_service as module

    state = [1]
    monkeypatch.setattr(module, "_file_instance", lambda _path: (1, state[0]))

    def changed(store, amount, cancelled):
        value = write(store, amount, cancelled)
        state[0] = 2
        return value

    path = profile(tmp_path)
    service, _, _ = make_service(path, {"write": ProfileOperation(changed, write=True)})
    try:
        with pytest.raises(ProfileServiceError, match="profile_changed_before_commit"):
            service.submit("write", 99).result(5)
        with sqlite3.connect(path) as connection:
            assert connection.execute("SELECT amount FROM Facts").fetchone() == (10,)
    finally:
        assert service.close(5)


@pytest.mark.parametrize("confirmed_write", [False, True])
def test_close_cancels_initial_audit_but_preserves_a_queued_confirmed_write(tmp_path, confirmed_write):
    entered, release = Event(), Event()
    audits, owners = [], []

    class HeldAdmission(Store):
        def audit_profile(self, *, cancelled):
            entered.set()
            while not release.wait(0.005):
                if cancelled():
                    raise ProfileCommandCancelled("profile_admission_cancelled")
            return super().audit_profile(cancelled=cancelled)

    path = profile(tmp_path)
    service = ProfileService(
        path,
        {"read": ProfileOperation(read), "write": ProfileOperation(write, write=True)},
        store_factory=lambda file: HeldAdmission(file, audits, owners),
    )
    try:
        assert entered.wait(5)
        future = service.submit("write", 20) if confirmed_write else service.submit("read")
        if confirmed_write:
            assert not service.close(0.02)
            assert not service.ready.done()
            release.set()
            assert future.result(5).committed
            assert service.ready.result(5).revision == 0
            with sqlite3.connect(path) as connection:
                assert connection.execute("SELECT amount FROM Facts").fetchone() == (20,)
        else:
            assert service.close(5)
            with pytest.raises(ProfileCommandCancelled, match="admission_cancelled"):
                service.ready.result(5)
            with pytest.raises(ProfileCommandCancelled):
                future.result(5)
    finally:
        release.set()
        assert service.close(5)
