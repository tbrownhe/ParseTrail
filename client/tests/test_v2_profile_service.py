"""Owned connection/snapshot, known commit and strict normal-read boundary."""

import sqlite3
from concurrent.futures import CancelledError
from threading import Event, get_ident

import pytest
from parsetrail.core.v2_profile_service import (
    ProfileCommandCancelled,
    ProfileOperation,
    ProfileService,
    ProfileServiceError,
)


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
            "CREATE TABLE Sources(content BLOB NOT NULL); INSERT INTO Sources VALUES(x'616263');"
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


def test_normal_reads_refuse_archive_and_transaction_ownership(tmp_path):
    def archive(store, _args, _cancelled):
        return store.connection.execute("SELECT content FROM Sources").fetchone()[0]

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
