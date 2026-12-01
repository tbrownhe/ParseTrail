"""Only optional import automation has a data-only cancellation checkpoint."""

import threading

import pytest
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_commands import StoreCommand, profile_operations
from parsetrail.core.profile_service import AuthorizationState, ProfileOperation, ProfileService
from parsetrail.core.profile_store import ProfileStore

from .scoped_preferences_helpers import isolated_preferences


def controlled_change(store, preferences, control):
    control.configure(preferences, changed="needs_review", cancelled="cancelled")
    control.checkpoint()
    store.add_category_account("expense:optional", "Optional change", "expense")
    control.checkpoint()
    return "saved"


def service_for(tmp_path, **kwargs):
    profile, preferences = tmp_path / "fresh.db", tmp_path / "preferences.json"
    with ProfileStore.create(profile):
        pass
    operations = profile_operations()
    operations["import.automate"] = ProfileOperation(controlled_change, write=True, supports_checkpoints=True)
    service = ProfileService(profile, operations, preferences_paths=isolated_preferences(preferences), **kwargs)
    service.ready.result(5)
    return service


def probe_for(future):
    assert future.control.activity.wait(5), "Optional automation did not reach its checkpoint"
    future.control.activity.clear()
    probe = future.control.take_probe()
    assert probe is not None
    return probe


def approve(service, future):
    future.control.respond(probe_for(future), AuthorizationState(False, Preferences(), service.profile))


def test_service_close_releases_unattended_checkpoint_and_rolls_back_optional_work(tmp_path):
    service = service_for(tmp_path)
    future = service.submit("import.automate", Preferences(), checkpoint_monitor=True)
    approve(service, future)
    probe_for(future)  # The consumer disappears without responding after SQL work.
    assert service.close(5)
    outcome = future.result(5)
    assert outcome.value == "cancelled" and not outcome.committed
    with ProfileStore.open(service.profile, read_only=True) as store:
        assert "expense:optional" not in {account.id for account in store.category_accounts()}
        assert store.source_ids() == ()


def test_explicit_optional_cancel_releases_consumer_gone_probe_without_closing_service(tmp_path):
    service = service_for(tmp_path)
    try:
        future = service.submit("import.automate", Preferences(), checkpoint_monitor=True)
        approve(service, future)
        probe_for(future)
        assert future.request_cancel()
        outcome = future.result(5)
        assert outcome.value == "cancelled" and not outcome.committed
        categories = service.submit("store.read", StoreCommand("category_accounts")).result(5).value
        assert "expense:optional" not in {account.id for account in categories}
    finally:
        service.close()


def test_cancellation_after_optional_commit_preserves_known_saved_ack(tmp_path):
    held = []

    def after_commit(_token, _value):
        assert held[0].request_cancel()

    service = service_for(tmp_path, publish=after_commit)
    try:
        future = service.submit("import.automate", Preferences(), checkpoint_monitor=True)
        held.append(future)
        for _index in range(3):  # Before mutation, after mutation, immediately before COMMIT.
            approve(service, future)
        outcome = future.result(5)
        assert outcome.value == "saved" and outcome.committed and outcome.current
        assert not future.request_cancel()
        categories = service.submit("store.read", StoreCommand("category_accounts")).result(5).value
        assert "expense:optional" in {account.id for account in categories}
    finally:
        service.close()


def test_unmonitored_optional_write_checks_owned_preferences_without_a_caller(tmp_path):
    service = service_for(tmp_path)
    try:
        outcome = service.submit("import.automate", Preferences()).result(5)
        assert outcome.value == "saved" and outcome.committed
        ordinary = service.submit(
            "store.write", StoreCommand("add_category_account", ("expense:manual", "Manual", "expense"))
        )
        assert not ordinary.request_cancel()
        assert ordinary.result(5).committed
    finally:
        service.close()


def test_import_cancellation_probe_runs_only_on_the_caller_thread(tmp_path):
    from threading import get_ident

    from parsetrail.core.profile_imports import profile_import_operations

    from .test_loan_automation import choose_loan, enable, loan_workspace

    workspace, path = loan_workspace(tmp_path)
    enable(workspace)
    caller = get_ident()
    observed = []

    def cancelled():
        observed.append(get_ident())
        assert observed[-1] == caller
        return False

    service = ProfileService(
        workspace.profile_path,
        profile_import_operations(),
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    try:
        result = workspace.import_file(path, review_import=choose_loan, cancelled=cancelled, service=service)
        assert result.loan_automation.status == "posted"
        assert observed and set(observed) == {caller} and service._thread.ident != caller
    finally:
        service.close()


@pytest.mark.parametrize("validation", ["waiting", "sql", "update"])
def test_import_caller_cancels_optional_validation_between_policy_checkpoints(tmp_path, monkeypatch, validation):
    from parsetrail.core import loan_automation
    from parsetrail.core.profile_imports import profile_import_operations

    from .test_loan_automation import choose_loan, enable, loan_workspace

    workspace, path = loan_workspace(tmp_path)
    enable(workspace)
    started, user_cancelled, delivered = threading.Event(), threading.Event(), threading.Event()

    def validate_between_checkpoints(store, _source, *, authorize, **_kwargs):
        authorize()
        store.add_category_account("expense:cancelled", "Optional pending work", "expense")
        started.set()
        # A real long validation can poll this owned event, and SQLite's
        # progress hook can observe it without waiting for another consent probe.
        if validation in {"sql", "update"}:
            import sqlite3

            try:
                query = (
                    "WITH RECURSIVE work(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM work WHERE n<10000000) "
                    "SELECT sum(n) FROM work"
                )
                if validation == "update":
                    query = "UPDATE Accounts SET name=(" + query + ") WHERE key='expense:cancelled'"
                store.connection.execute(query).fetchone()
            except sqlite3.OperationalError as error:
                assert "interrupted" in str(error)
                delivered.set()
                raise
        elif authorize.__self__.cancellation.wait(2):
            delivered.set()
        authorize()
        raise AssertionError("Cancelled optional validation continued")

    monkeypatch.setattr(loan_automation, "post_imported_loan_payment", validate_between_checkpoints)

    def cancel_after_validation_starts():
        assert started.wait(5)
        user_cancelled.set()

    admissions = []
    original_audit = ProfileStore.audit_profile

    def audit(store, **kwargs):
        admissions.append(True)
        return original_audit(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", audit)
    observer = threading.Thread(target=cancel_after_validation_starts)
    service = ProfileService(
        workspace.profile_path,
        profile_import_operations(),
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    optional_futures = []
    original_submit = service.submit

    def submit(name, *args, **kwargs):
        future = original_submit(name, *args, **kwargs)
        if name == "import.automate":
            optional_futures.append(future)
        return future

    monkeypatch.setattr(service, "submit", submit)
    observer.start()
    try:
        result = workspace.import_file(
            path, review_import=choose_loan, cancelled=user_cancelled.is_set, service=service
        )
        assert delivered.is_set(), "Caller cancellation was not delivered between consent checkpoints"
        assert result.status == "imported" and result.loan_automation.status == "cancelled"
        assert len(optional_futures) == 1
        optional = optional_futures[0].result(5)
        assert not optional.committed and optional.value.loan_automation.status == "cancelled"
        assert service._admitted
        assert len(admissions) == 1, "Known rolled-back cancellation caused another full admission audit"
    finally:
        observer.join(5)
        service.close()
    assert not observer.is_alive()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 1
        assert "expense:cancelled" not in {account.id for account in store.category_accounts()}
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0


def test_owned_file_revocation_cannot_be_overridden_by_a_stale_caller_reply(tmp_path):
    from dataclasses import replace

    from parsetrail.core.preferences import save_preferences

    service = service_for(tmp_path)
    try:
        future = service.submit("import.automate", Preferences(), checkpoint_monitor=True)
        approve(service, future)
        pending = probe_for(future)
        save_preferences(
            isolated_preferences(service.preferences_paths), replace(Preferences(), auto_post_loan_payments=False)
        )
        future.control.respond(pending, AuthorizationState(False, Preferences(), service.profile))
        outcome = future.result(5)
        assert outcome.value == "needs_review" and not outcome.committed
        categories = service.submit("store.read", StoreCommand("category_accounts")).result(5).value
        assert "expense:optional" not in {account.id for account in categories}
    finally:
        service.close()


def test_close_during_initial_audit_does_not_restart_admission_for_cancelled_optional_work(tmp_path, monkeypatch):
    from parsetrail.core.profile_service import ProfileCommandCancelled

    profile = tmp_path / "opening.db"
    with ProfileStore.create(profile):
        pass
    started = threading.Event()
    pause = threading.Event()
    admissions = []

    def audit(_store, *, cancelled):
        admissions.append(True)
        assert len(admissions) == 1, "Cancelled optional command restarted initial admission"
        started.set()
        while not cancelled():
            pause.wait(0.001)
        raise ProfileCommandCancelled("profile_admission_cancelled")

    monkeypatch.setattr(ProfileStore, "audit_profile", audit)
    operations = {"import.automate": ProfileOperation(controlled_change, write=True, supports_checkpoints=True)}
    service = ProfileService(profile, operations, preferences_paths=isolated_preferences(tmp_path / "preferences.json"))
    try:
        assert started.wait(5)
        future = service.submit("import.automate", Preferences())
        assert service.close(5)
        with pytest.raises(ProfileCommandCancelled):
            service.ready.result(5)
        with pytest.raises(ProfileCommandCancelled):
            future.result(5)
        assert admissions == [True]
    finally:
        service.close()
