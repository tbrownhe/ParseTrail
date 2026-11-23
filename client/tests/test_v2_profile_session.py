"""Import connection reuse preserves admission, isolation and explicit lifetime."""

import sqlite3
from contextvars import copy_context
from threading import Thread

import pytest
from parsetrail.core import v2_profile_session, v2_profile_store
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore


def fresh(path):
    with V2ProfileStore.create(path):
        pass


def test_own_commits_reuse_admission_but_read_only_and_closed_leases_stay_enforced(tmp_path, monkeypatch):
    path = tmp_path / "batch.db"
    fresh(path)
    calls = 0
    original = v2_profile_store._check_format

    def counted(connection):
        nonlocal calls
        calls += 1
        return original(connection)

    monkeypatch.setattr(v2_profile_store, "_check_format", counted)
    with V2ProfileStore.import_batch_session(path):
        assert calls == 3
        with V2ProfileStore.open(path, read_only=True) as prior:
            cursor = prior.connection.execute("SELECT 1")
            saved_execute = prior.connection.execute
            assert cursor.fetchone() == (1,)
            with pytest.raises(sqlite3.DatabaseError, match="not authorized|readonly"):
                prior.connection.execute("INSERT INTO Institutions VALUES ('forbidden','Forbidden')")
            with pytest.raises(ProfileFormatError, match="profile_read_only"):
                prior.add_category_account("expense:no", "No", "expense")
        for index in range(3):
            with V2ProfileStore.open(path) as store:
                store.add_category_account(f"expense:{index}", f"Expense {index}", "expense")
                for expired in (
                    lambda: prior.source_ids(),
                    lambda: cursor.fetchone(),
                    lambda: saved_execute("SELECT 1"),
                ):
                    with pytest.raises(ProfileFormatError, match="lease_closed"):
                        expired()
        assert calls == 3
    with V2ProfileStore.open(path) as store:
        assert len([item for item in store.category_accounts() if item.id.startswith("expense:")]) == 3
    assert calls == 5


def test_external_commit_revalidates_and_external_corruption_refuses_next_lease(tmp_path, monkeypatch):
    path = tmp_path / "external.db"
    fresh(path)
    calls = 0
    original = v2_profile_store._check_format

    def counted(connection):
        nonlocal calls
        calls += 1
        return original(connection)

    monkeypatch.setattr(v2_profile_store, "_check_format", counted)
    with V2ProfileStore.import_batch_session(path):
        with sqlite3.connect(path) as external:
            external.execute("INSERT INTO Institutions VALUES ('external','External')")
        with V2ProfileStore.open(path, read_only=True) as store:
            assert any(item.id == "external" for item in store.institutions())
        assert calls == 4
        with sqlite3.connect(path) as external:
            external.execute("PRAGMA user_version=1")
        with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
            V2ProfileStore.open(path)


def test_external_foreign_key_damage_is_not_trusted(tmp_path):
    path = tmp_path / "fk.db"
    fresh(path)
    with V2ProfileStore.import_batch_session(path):
        with sqlite3.connect(path) as external:
            external.execute("PRAGMA foreign_keys=OFF")
            external.execute(
                "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',100)",
                ("a" * 64, "b" * 64),
            )
        with pytest.raises(ProfileFormatError, match="profile_integrity"):
            V2ProfileStore.open(path, read_only=True)


def test_cancel_rolls_back_current_lease_preserves_confirmed_write_and_closes_connection(tmp_path):
    path = tmp_path / "cancel.db"
    fresh(path)
    with pytest.raises(RuntimeError, match="cancelled"):
        with V2ProfileStore.import_batch_session(path):
            with V2ProfileStore.open(path) as committed:
                committed.add_category_account("expense:saved", "Saved", "expense")
            with V2ProfileStore.open(path) as pending:
                raw = pending.connection._lease.session.connection
                pending.connection.execute("BEGIN IMMEDIATE")
                pending.add_category_account("expense:cancelled", "Cancelled", "expense")
                raise RuntimeError("cancelled")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        raw.execute("SELECT 1")
    with V2ProfileStore.open(path) as store:
        ids = {item.id for item in store.category_accounts()}
        assert "expense:saved" in ids and "expense:cancelled" not in ids


def test_nested_leases_profile_switch_and_cross_thread_authority_are_refused(tmp_path):
    path, other = tmp_path / "one.db", tmp_path / "two.db"
    fresh(path)
    fresh(other)
    with V2ProfileStore.import_batch_session(path):
        with pytest.raises(ProfileFormatError, match="session_nested"):
            with V2ProfileStore.import_batch_session(path):
                pass
        with V2ProfileStore.open(path):
            with pytest.raises(ProfileFormatError, match="session_busy"):
                V2ProfileStore.open(path)
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            V2ProfileStore.open(other)
        context, errors = copy_context(), []

        def inherited():
            try:
                V2ProfileStore.open(path)
            except Exception as exc:
                errors.append(str(exc))

        thread = Thread(target=lambda: context.run(inherited))
        thread.start()
        thread.join()
        assert errors == ["import_profile_session_thread"]


def test_changed_file_identity_and_leaked_lease_fail_closed(tmp_path, monkeypatch):
    path = tmp_path / "identity.db"
    fresh(path)
    with V2ProfileStore.import_batch_session(path):
        original = v2_profile_session._identity
        monkeypatch.setattr(v2_profile_session, "_identity", lambda _path: (-1, -1))
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            V2ProfileStore.open(path)
        monkeypatch.setattr(v2_profile_session, "_identity", original)
    with pytest.raises(ProfileFormatError, match="lease_not_closed"):
        with V2ProfileStore.import_batch_session(path):
            leaked = V2ProfileStore.open(path)
    with pytest.raises(ProfileFormatError, match="lease_closed"):
        leaked.source_ids()
    with V2ProfileStore.open(path):
        pass


def test_read_only_sql_guard_cannot_be_disabled_and_dump_iterator_expires(tmp_path):
    path = tmp_path / "readonly.db"
    fresh(path)
    with V2ProfileStore.import_batch_session(path):
        with V2ProfileStore.open(path, read_only=True) as store:
            dump = store.connection.iterdump()
            assert next(dump) == "BEGIN TRANSACTION;"
            for statement in ("PRAGMA query_only=OFF", "INSERT INTO Institutions VALUES ('bad','Bad')"):
                with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                    store.connection.execute(statement)
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                store.connection.executescript("PRAGMA query_only=OFF; INSERT INTO Institutions VALUES ('bad','Bad');")
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                store.connection.cursor().execute("INSERT INTO Institutions VALUES ('bad','Bad')")
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                store.connection.executemany("INSERT INTO Institutions VALUES (?,?)", [("bad", "Bad")])
            with pytest.raises(ProfileFormatError, match="profile_read_only"):
                store.connection.set_authorizer(None)
        with pytest.raises(ProfileFormatError, match="lease_closed"):
            next(dump)
        with V2ProfileStore.open(path) as store:
            assert not any(item.id == "bad" for item in store.institutions())


def test_commit_immediately_after_full_admission_is_not_blessed(tmp_path, monkeypatch):
    path = tmp_path / "admission-race.db"
    fresh(path)
    original, inject = v2_profile_store._check_format, [False]

    def checked(connection):
        original(connection)
        if inject[0]:
            inject[0] = False
            with sqlite3.connect(path) as external:
                external.execute("PRAGMA user_version=1")

    monkeypatch.setattr(v2_profile_store, "_check_format", checked)
    with V2ProfileStore.import_batch_session(path):
        with sqlite3.connect(path) as external:
            external.execute("INSERT INTO Institutions VALUES ('trigger','Trigger')")
        inject[0] = True
        with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
            V2ProfileStore.open(path, read_only=True)


def test_startup_identity_change_or_probe_failure_closes_opened_owner(tmp_path, monkeypatch):
    path = tmp_path / "startup.db"
    fresh(path)
    original_open = V2ProfileStore.open.__func__
    opened = []

    def capture(cls, *args, **kwargs):
        result = original_open(cls, *args, **kwargs)
        opened.append(result.connection)
        return result

    monkeypatch.setattr(V2ProfileStore, "open", classmethod(capture))
    original_identity = v2_profile_session._identity
    identities = iter([(1, 1), (2, 2)])
    monkeypatch.setattr(v2_profile_session, "_identity", lambda _path: next(identities))
    with pytest.raises(ProfileFormatError, match="profile_changed"):
        with V2ProfileStore.import_batch_session(path):
            pass
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[-1].execute("SELECT 1")
    monkeypatch.setattr(v2_profile_session, "_identity", original_identity)

    def fail(_self):
        raise sqlite3.OperationalError("synthetic_probe_failure")

    monkeypatch.setattr(v2_profile_session._Session, "_versions", fail)
    with pytest.raises(sqlite3.OperationalError, match="synthetic_probe_failure"):
        with V2ProfileStore.import_batch_session(path):
            pass
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[-1].execute("SELECT 1")
