"""Preference publication shares the actor queue without financial side effects."""

import json
import threading
from dataclasses import replace

import pytest
from parsetrail.core import preferences as preference_files
from parsetrail.core.preferences import load_preferences, save_preferences
from parsetrail.core.profile_commands import PreferencesCommand, StoreCommand, profile_operations
from parsetrail.core.profile_service import ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileStore

from .scoped_preferences_helpers import isolated_preferences


@pytest.fixture
def actor(tmp_path):
    profile, preferences = tmp_path / "fresh.db", tmp_path / "preferences.json"
    with ProfileStore.create(profile):
        pass
    traced = []

    def open_store(selected):
        store = ProfileStore.open(selected, audit=False)
        store.connection.set_trace_callback(traced.append)
        return store

    service = ProfileService(
        profile, profile_operations(), preferences_paths=isolated_preferences(preferences), store_factory=open_store
    )
    service.test_trace = traced
    service.ready.result(5)
    yield service, preferences
    service.close()


def snapshot(service, *, introduction=False):
    return service.submit(
        "preferences.read", PreferencesCommand("introduction" if introduction else "snapshot")
    ).result(5)


def patch(service, basis, **changes):
    return service.submit(
        "preferences.update", PreferencesCommand("patch", changes, basis.value.file_fingerprint), expected=basis.token
    ).result(5)


def forbid_readmission(service, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Preference change performed a full profile readmission")

    monkeypatch.setattr(service, "_admit", forbidden)


def test_preferences_and_introduction_have_no_sql_writes_revision_or_extra_admission(actor, monkeypatch):
    service, path = actor
    forbid_readmission(service, monkeypatch)
    traced = service.test_trace
    traced.clear()
    before = service.profile.read_bytes()
    initial = snapshot(service, introduction=True)
    assert initial.value.introduction_needed and initial.value.file_fingerprint == "missing"
    assert initial.value.preferences.auto_post_loan_payments and initial.value.preferences.auto_record_statement_values
    unchanged = patch(service, initial, import_preview_mode="when_needed")
    assert not unchanged.committed and unchanged.token == initial.token and not path.exists()
    saved = patch(service, initial, allow_assumed_posting_dates=True)
    assert saved.committed and saved.current and saved.token.revision == initial.token.revision
    assert saved.token.generation == initial.token.generation + 1
    assert saved.token.preferences_sha256 != initial.token.preferences_sha256
    assert saved.value.file_fingerprint == preference_files.preferences_file_fingerprint(isolated_preferences(path))
    assert service.profile.read_bytes() == before
    assert not any(sql.startswith(("BEGIN", "COMMIT", "UPDATE", "INSERT", "DELETE")) for sql in traced)
    assert any("SELECT EXISTS(SELECT 1 FROM Sources)" in sql for sql in traced)
    assert snapshot(service).value.preferences.allow_assumed_posting_dates


def test_versioned_profile_values_are_preserved_and_exact_scoped_bytes_are_required(actor):
    service, path = actor
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "preferences": {
                    "allow_abbreviated_account_matching": False,
                    "auto_post_loan_payments": False,
                    "auto_record_statement_values": False,
                },
            }
        )
    )
    initial = snapshot(service)
    assert not initial.value.preferences.auto_post_loan_payments
    assert not initial.value.preferences.auto_record_statement_values
    raw = json.dumps(json.loads(path.read_bytes()), indent=2).encode()
    path.write_bytes(raw)
    with pytest.raises(ProfileServiceError, match="preferences_file_changed"):
        patch(service, initial, preparation_workers=2)
    assert path.read_bytes() == raw
    fresh = snapshot(service)
    assert fresh.token.generation == initial.token.generation
    result = patch(service, fresh, preparation_workers=2)
    assert result.value.preferences.preparation_workers == 2
    assert not result.value.preferences.auto_post_loan_payments


def test_stale_profile_token_cannot_authorize_a_preference_write_even_with_current_file_basis(actor, monkeypatch):
    service, path = actor
    forbid_readmission(service, monkeypatch)
    initial = snapshot(service)
    changed = patch(service, initial, allow_assumed_posting_dates=True)
    raw = path.read_bytes()
    request = PreferencesCommand("patch", {"preparation_workers": 2}, changed.value.file_fingerprint)
    with pytest.raises(ProfileServiceError, match="profile_command_stale"):
        service.submit("preferences.update", request, expected=initial.token).result(5)
    assert path.read_bytes() == raw
    assert snapshot(service).token == changed.token


def test_failed_staging_does_not_publish_generation_or_consume_introduction(actor, monkeypatch):
    service, path = actor
    forbid_readmission(service, monkeypatch)
    initial = snapshot(service, introduction=True)

    def fail(_descriptor):
        raise OSError("synthetic fsync refusal")

    monkeypatch.setattr(preference_files.os, "fsync", fail)
    command = PreferencesCommand(
        "import_options",
        {"auto_post_loan_payments": False, "auto_record_statement_values": True},
        initial.value.file_fingerprint,
        initial.value.preferences,
        True,
    )
    with pytest.raises(OSError, match="synthetic fsync refusal"):
        service.submit("preferences.update", command, expected=initial.token).result(5)
    assert not path.exists() and not tuple(path.parent.glob("v2-preferences-*.tmp"))
    current = snapshot(service, introduction=True)
    assert current.token == initial.token and current.value.introduction_needed


def test_exact_file_basis_is_checked_after_fsync_immediately_before_replacement(actor, monkeypatch):
    service, path = actor
    initial = snapshot(service)
    outside = preference_files.preferences_scope_bytes(
        "profile", replace(initial.value.preferences, allow_abbreviated_account_matching=True)
    )
    original = preference_files.os.fsync

    def changed(descriptor):
        original(descriptor)
        path.write_bytes(outside)

    monkeypatch.setattr(preference_files.os, "fsync", changed)
    with pytest.raises(OSError, match="preferences_file_changed"):
        patch(service, initial, allow_assumed_posting_dates=True)
    assert path.read_bytes() == outside
    assert not load_preferences(isolated_preferences(path)).allow_assumed_posting_dates


def test_atomic_replace_lost_acknowledgment_returns_known_saved_without_retry(actor, monkeypatch):
    service, path = actor
    forbid_readmission(service, monkeypatch)
    initial = snapshot(service)
    original = preference_files.os.replace
    replacements = []

    def lost_ack(source, destination):
        replacements.append(True)
        original(source, destination)
        raise OSError("synthetic replacement acknowledgment lost")

    monkeypatch.setattr(preference_files.os, "replace", lost_ack)
    result = patch(service, initial, allow_assumed_posting_dates=True)
    assert result.committed and result.current
    assert result.publication_error == "preferences_save_acknowledgment_failed"
    assert replacements == [True]
    assert load_preferences(isolated_preferences(path)).allow_assumed_posting_dates
    assert snapshot(service).token == result.token


def test_known_saved_preferences_survive_later_outside_change_as_historical_ack(actor, monkeypatch):
    service, path = actor
    forbid_readmission(service, monkeypatch)
    initial = snapshot(service)
    outside = replace(initial.value.preferences, auto_post_loan_payments=False)

    def publish(_token, _value):
        save_preferences(isolated_preferences(path), outside)

    service._publish = publish
    result = patch(service, initial, allow_assumed_posting_dates=True)
    assert result.committed and not result.current
    assert result.value.preferences.allow_assumed_posting_dates
    assert result.publication_error == "preferences_saved_current_settings_changed"
    current = snapshot(service)
    assert current.value.preferences == outside
    assert current.token.generation > result.token.generation
    assert current.token.revision == initial.token.revision


def test_shared_preference_path_serializes_two_profile_owners_and_refuses_stale_writer(tmp_path, monkeypatch):
    path = tmp_path / "preferences.json"
    services = []
    entered, release = threading.Event(), threading.Event()
    original = preference_files.save_preferences
    concurrent, maximum = 0, 0
    guard = threading.Lock()

    def save(*args, **kwargs):
        nonlocal concurrent, maximum
        with guard:
            concurrent += 1
            maximum = max(maximum, concurrent)
        entered.set()
        assert release.wait(5), "Synthetic publication was not released"
        try:
            return original(*args, **kwargs)
        finally:
            with guard:
                concurrent -= 1

    try:
        for name in ("one.db", "two.db"):
            profile = tmp_path / name
            with ProfileStore.create(profile):
                pass
            service = ProfileService(profile, profile_operations(), preferences_paths=isolated_preferences(path))
            service.ready.result(5)
            services.append(service)
        before = [snapshot(service) for service in services]
        monkeypatch.setattr(preference_files, "save_preferences", save)
        first = services[0].submit(
            "preferences.update",
            PreferencesCommand("patch", {"allow_assumed_posting_dates": True}, before[0].value.file_fingerprint),
            expected=before[0].token,
        )
        assert entered.wait(5)
        second = services[1].submit(
            "preferences.update",
            PreferencesCommand("patch", {"preparation_workers": 2}, before[1].value.file_fingerprint),
            expected=before[1].token,
        )
        release.set()
        assert first.result(5).committed
        with pytest.raises(ProfileServiceError, match="profile_command_stale|preferences_file_changed"):
            second.result(5)
        assert maximum == 1
        assert load_preferences(isolated_preferences(path)).allow_assumed_posting_dates
        assert load_preferences(isolated_preferences(path)).preparation_workers is None
    finally:
        release.set()
        for service in services:
            service.close()


def test_saved_preferences_keep_original_token_when_profile_changes_inside_publication(actor):
    service, path = actor
    initial = snapshot(service)

    def outside_commit(_token, _value):
        with ProfileStore.open(service.profile) as outside:
            outside.add_category_account("expense:outside", "Outside category", "expense")

    service._publish = outside_commit
    result = patch(service, initial, allow_assumed_posting_dates=True)
    assert result.committed and not result.current
    assert (
        result.value.preferences.allow_assumed_posting_dates
        and load_preferences(isolated_preferences(path)).allow_assumed_posting_dates
    )
    assert result.token.revision == initial.token.revision
    assert result.publication_error == "preferences_saved_profile_changed"
    assert not service._admitted
    current = snapshot(service)
    assert current.token.revision > result.token.revision


def test_saved_preferences_remain_acknowledged_when_profile_becomes_unavailable_after_publication(actor, monkeypatch):
    from parsetrail.core import profile_service

    service, path = actor
    initial = snapshot(service)
    original = profile_service._file_instance
    unavailable = []

    def instance(profile):
        if unavailable:
            raise OSError("synthetic profile unavailable after preference publication")
        return original(profile)

    monkeypatch.setattr(profile_service, "_file_instance", instance)
    service._publish = lambda _token, _result: unavailable.append(True)
    result = patch(service, initial, allow_assumed_posting_dates=True)
    assert result.committed and not result.current and result.value.preferences.allow_assumed_posting_dates
    assert load_preferences(isolated_preferences(path)).allow_assumed_posting_dates
    assert result.publication_error == "preferences_saved_profile_changed"
    assert not service._admitted


def test_manual_import_can_change_queued_preferences_and_reauthorize_only_its_explicit_plan(tmp_path, monkeypatch):
    from .test_occu_batch_import import choose_occu, occu_workspace

    workspace, paths = occu_workspace(tmp_path)
    service = ProfileService(
        workspace.profile_path, profile_operations(), preferences_paths=workspace.preferences_paths
    )
    service.ready.result(5)
    forbid_readmission(service, monkeypatch)
    changed = []

    def review(path, prepared):
        if not changed:
            basis = snapshot(service)
            changed.append(patch(service, basis, allow_abbreviated_account_matching=True))
        return choose_occu(path, prepared)

    try:
        result = workspace.import_files(paths, review_import=review, service=service)
        assert len(result.files) == 2 and all(item.status == "imported" for item in result.files)
        assert changed[0].committed
        assert load_preferences(workspace.preferences_paths).allow_abbreviated_account_matching
        assert len(service.submit("store.read", StoreCommand("financial_accounts")).result(5).value) == 2
    finally:
        service.close()


def test_gui_introduction_uses_admitted_snapshot_and_preserves_saved_ack_on_supersession(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
    from parsetrail.gui.workspace_help import GettingStarted
    from PySide6.QtWidgets import QMessageBox, QWidget

    from .test_workspace import _workspace

    workspace = _workspace(tmp_path)
    workspace.preferences_paths = isolated_preferences(tmp_path / "preferences.json")
    host = QWidget()
    qtbot.addWidget(host)
    host.jobs = ProfileJobs(host, workspace.profile_path, preferences_paths=workspace.preferences_paths)
    host.jobs.service.ready.result(5)
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: messages.append((title, message)))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("GUI introduction reopened or reaudited an admitted profile")

    monkeypatch.setattr(ProfileStore, "open", forbidden)
    monkeypatch.setattr(ProfileStore, "audit_profile", forbidden)
    guide = GettingStarted(workspace, host, first_import=True)
    qtbot.addWidget(guide)
    qtbot.waitUntil(lambda: not guide.jobs.pending and guide.expected_snapshot is not None)
    qtbot.waitUntil(lambda: guide._managed_destination is not None)
    before = guide.expected_preferences

    def supersede(_token, _result):
        save_preferences(workspace.preferences_paths, replace(before, import_preview_mode="always"))

    host.jobs.service._publish = supersede
    guide.loan_payments.setChecked(False)
    try:
        guide._save()
        qtbot.waitUntil(lambda: not guide.jobs.pending)
        assert messages and messages[0][0] == "Settings saved; reload needed"
        assert "Choices saved" in guide.status.text() and "could not be saved" not in guide.status.text()
        assert not guide.save.isEnabled()
        assert guide.expected_snapshot.file_fingerprint == "missing"
    finally:
        guide.close()
        host.jobs.close()
        finish_profile_jobs()


def test_confirmed_preference_write_enters_queue_before_return_and_survives_owner_destruction(
    qtbot, tmp_path, monkeypatch
):
    from parsetrail.gui.profile_jobs import _JOBS, _SERVICES, ProfileJobs
    from PySide6.QtWidgets import QWidget
    from shiboken6 import delete

    profile, path = tmp_path / "confirmed.db", tmp_path / "preferences.json"
    with ProfileStore.create(profile):
        pass
    host = QWidget()
    jobs = ProfileJobs(host, profile, preferences_paths=isolated_preferences(path))
    delivered = []
    jobs.completed.connect(lambda _key, value: delivered.append(value))
    jobs.submit("basis", PreferencesCommand())
    qtbot.waitUntil(lambda: not jobs.pending)
    basis = delivered.pop()
    original = preference_files.save_preferences
    started, release = threading.Event(), threading.Event()

    def gated(*args, **kwargs):
        started.set()
        assert release.wait(5), "Synthetic confirmed preference write was not released"
        return original(*args, **kwargs)

    monkeypatch.setattr(preference_files, "save_preferences", gated)
    try:
        assert jobs.submit(
            "save",
            PreferencesCommand("patch", {"allow_assumed_posting_dates": True}, basis.file_fingerprint),
            write=True,
        )
        assert jobs._job is not None and jobs._job.future.write
        assert started.wait(5)
        delete(host)
        release.set()
        qtbot.waitUntil(lambda: not _JOBS and profile.resolve() not in _SERVICES)
        assert load_preferences(isolated_preferences(path)).allow_assumed_posting_dates
        assert delivered == []
    finally:
        release.set()


def test_manual_loan_preview_is_reauthorized_after_standing_automation_change_without_losing_choices(
    qtbot, tmp_path, monkeypatch
):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.loan_payment_review import LoanPaymentReview
    from PySide6.QtWidgets import QMessageBox

    from .job_wait import wait_for_jobs
    from .test_loan_payment_dialog import form
    from .test_loan_payments import _profile

    path = tmp_path / "manual-loan.db"
    bank, rows = _profile(path)
    work = Workspace(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    view = LoanPaymentReview(work)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    form(view, bank, rows)
    choices = view.bank.currentData(), view._component_ids(), view.reference.text(), view.reason.text()
    assert view.preview is not None and view.auto_post.isChecked()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    try:
        view.auto_post.setChecked(False)
        wait_for_jobs(view)
        assert choices == (view.bank.currentData(), view._component_ids(), view.reference.text(), view.reason.text())
        assert view.preview is not None and view.review_preferences == work.preferences()
        assert not view.review_preferences.auto_post_loan_payments
        assert view.confirm.isEnabled()
        view.confirm.click()
        wait_for_jobs(view)
        assert view.selected_event is not None and view.selected_event.status == "active"
    finally:
        view.close()
