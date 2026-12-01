"""Structured GUI handoff, shared ownership and confirmed-write shutdown."""

import threading

import pytest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.profile_jobs import _JOBS, _SERVICES, ProfileJobs, finish_profile_jobs
from PySide6.QtWidgets import QWidget
from shiboken6 import delete

from .scoped_preferences_helpers import isolated_preferences


def fresh_jobs(tmp_path, parent=None):
    path = tmp_path / "fresh.db"
    with ProfileStore.create(path):
        pass
    return path, ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "preferences.json"))


def test_shared_connection_requires_authoritative_preferences_and_data_requests(qtbot, tmp_path):
    path, first = fresh_jobs(tmp_path)
    second = ProfileJobs(None, path)
    delivered = []
    try:
        assert first.service is second.service
        assert first.preferences_paths == second.preferences_paths
        with pytest.raises(ValueError, match="preferences_paths_mismatch"):
            ProfileJobs(None, path, preferences_paths=isolated_preferences(tmp_path / "different.json"))
        with pytest.raises(TypeError, match="structured_command"):
            first.submit("capture", lambda store, cancelled: ())
        first.completed.connect(lambda key, result: delivered.append((key, result, threading.get_ident())))
        first.submit("accounts", StoreCommand("financial_accounts"))
        qtbot.waitUntil(lambda: not first.pending)
        assert delivered == [("accounts", (), threading.get_ident())]
        assert first.token is not None
        first.close()
        second.submit("categories", StoreCommand("category_accounts"))
        qtbot.waitUntil(lambda: not second.pending)
        assert second.token.session_id == first.token.session_id
    finally:
        first.close()
        second.close()
        first.deleteLater()
        second.deleteLater()
    qtbot.waitUntil(lambda: path.resolve() not in _SERVICES)
    assert not _JOBS


def test_shutdown_starts_queued_confirmed_write_and_delivers_saved_outcome(qtbot, tmp_path):
    path, jobs = fresh_jobs(tmp_path)
    delivered, resubmitted = [], []
    jobs.submit("initial", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not jobs.pending)

    def completed(key, _result):
        delivered.append((key, jobs.last_outcome.committed, threading.get_ident()))
        resubmitted.append(jobs.submit("late", StoreCommand("category_accounts")))

    jobs.completed.connect(completed)
    jobs.submit("save", StoreCommand("add_category_account", ("expense:synthetic", "Synthetic", "expense")), write=True)
    finish_profile_jobs()
    assert delivered == [("save", True, threading.get_ident())]
    assert resubmitted == [False]
    assert jobs.commit_count == 1 and not jobs.pending and not _JOBS
    with ProfileStore.open(path, read_only=True) as store:
        assert "expense:synthetic" in {category.id for category in store.category_accounts()}
    jobs.deleteLater()


def test_confirmed_write_is_frozen_before_return_even_when_waiting_behind_a_read(qtbot, tmp_path, monkeypatch):
    path, jobs = fresh_jobs(tmp_path)
    entered, release = threading.Event(), threading.Event()
    original = ProfileStore.financial_accounts

    def held(store):
        entered.set()
        assert release.wait(5)
        return original(store)

    monkeypatch.setattr(ProfileStore, "financial_accounts", held)
    try:
        jobs.submit("read", StoreCommand("financial_accounts"))
        qtbot.waitUntil(entered.is_set)
        arguments = ["expense:frozen", "Original choice", "expense"]
        assert jobs.submit("save", StoreCommand("add_category_account", arguments), write=True)
        arguments[1] = "Later mutation"
        release.set()
        qtbot.waitUntil(lambda: not jobs.pending)
    finally:
        release.set()
        jobs.close()
        finish_profile_jobs()
        jobs.deleteLater()
    with ProfileStore.open(path, read_only=True) as store:
        assert (
            next(account.name for account in store.category_accounts() if account.id == "expense:frozen")
            == "Original choice"
        )


@pytest.mark.parametrize("during_admission", [False, True])
@pytest.mark.parametrize("destroy_owner", [False, True])
def test_confirmed_write_queues_behind_read_before_shutdown_or_owner_destruction(
    qtbot, tmp_path, monkeypatch, during_admission, destroy_owner
):
    path = tmp_path / "queued.db"
    with ProfileStore.create(path):
        pass
    entered, release = threading.Event(), threading.Event()
    original = ProfileStore.audit_profile if during_admission else ProfileStore.financial_accounts

    def blocked(store, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile" if during_admission else "financial_accounts", blocked)
    parent = QWidget()
    jobs = ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    delivered = []
    jobs.completed.connect(lambda key, result: delivered.append(key))
    try:
        jobs.submit("read", StoreCommand("financial_accounts"))
        qtbot.waitUntil(lambda: entered.is_set() and jobs._job is not None)
        assert jobs.submit(
            "save", StoreCommand("add_category_account", ("expense:confirmed", "Confirmed", "expense")), write=True
        )
        assert jobs._requested is None and jobs._job.write
        if destroy_owner:
            delete(parent)
        release.set()
        finish_profile_jobs()
        if not destroy_owner:
            assert delivered == ["save"] and jobs.commit_count == 1
    finally:
        release.set()
        finish_profile_jobs()
        if not destroy_owner:
            delete(parent)
    with ProfileStore.open(path, read_only=True) as store:
        assert sum(category.id == "expense:confirmed" for category in store.category_accounts()) == 1
    assert not _JOBS and path.resolve() not in _SERVICES


def test_immediate_request_construction_failure_does_not_reopen_progress(qtbot, tmp_path, monkeypatch):
    import parsetrail.gui.profile_jobs as module
    from parsetrail.core.profile_store import ProfileFormatError
    from parsetrail.gui.profile_request import _RequestProgress, run_profile_request

    path, jobs = fresh_jobs(tmp_path)
    jobs.submit("read", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not jobs.pending)

    def failure(*_args, **_kwargs):
        raise ValueError("injected_construction_failure")

    def no_modal(*_args):
        pytest.fail("Already failed request must not enter a modal loop")

    monkeypatch.setattr(module, "_ProfileJob", failure)
    monkeypatch.setattr(_RequestProgress, "exec", no_modal)
    try:
        with pytest.raises(ProfileFormatError, match="injected_construction_failure"):
            run_profile_request(
                None,
                path,
                StoreCommand("add_category_account", ("expense:no", "No", "expense")),
                write=True,
                controller=jobs,
            )
    finally:
        jobs.close()
        jobs.deleteLater()


def test_destroyed_view_releases_write_after_service_completion_on_gui(qtbot, tmp_path, monkeypatch):
    parent = QWidget()
    path, jobs = fresh_jobs(tmp_path, parent)
    jobs.submit("initial", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not jobs.pending)
    entered, release = threading.Event(), threading.Event()
    original = ProfileStore.add_category_account

    def blocked(store, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "add_category_account", blocked)
    jobs.submit("save", StoreCommand("add_category_account", ("expense:retained", "Retained", "expense")), write=True)
    qtbot.waitUntil(entered.is_set)
    delete(parent)
    assert path.resolve() in _SERVICES
    release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    qtbot.waitUntil(lambda: path.resolve() not in _SERVICES)
    with ProfileStore.open(path, read_only=True) as store:
        assert "expense:retained" in {category.id for category in store.category_accounts()}


def test_binding_dialogs_use_fact_commands_after_admission(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.profile_store import BindingCorrectionTarget
    from parsetrail.gui.binding_correction import BindingCorrection
    from parsetrail.gui.source_account_review import SourceAccountReview

    from .test_multirow_review import workspace_rows

    workspace, evidence, _raw = workspace_rows(tmp_path)
    view = SourceAccountReview(workspace, evidence.source_sha256)
    qtbot.addWidget(view)
    view.jobs.service.ready.result(5)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("normal binding review read full evidence")

    monkeypatch.setattr(ProfileStore, "load_import", forbidden)
    qtbot.waitUntil(lambda: not view.jobs.pending)
    assert len(view.bindings) == 2 and view.identities.count() == 2
    assert view._source_fact_context[0].source_sha256 == evidence.source_sha256
    correction = BindingCorrection(
        workspace.profile_path, BindingCorrectionTarget(evidence.source_sha256, "source", "Checking A", "opaque"), view
    )
    qtbot.addWidget(correction)
    qtbot.waitUntil(lambda: not correction.jobs.pending)
    assert correction.snapshot is not None
    assert correction.snapshot.facts.source_sha256 == evidence.source_sha256
    correction.close()
    view.close()


def test_modal_named_write_keeps_gui_responsive_and_rejects_close_until_saved(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.profile_jobs import profile_write_pending
    from parsetrail.gui.profile_request import run_profile_request
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    parent = QWidget()
    qtbot.addWidget(parent)
    path, owner = fresh_jobs(tmp_path, parent)
    parent.jobs = owner
    owner.submit("initial", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not owner.pending)
    entered, release = threading.Event(), threading.Event()
    original = ProfileStore.add_category_account
    attempted = []

    def blocked(store, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    def try_close():
        progress = QApplication.activeModalWidget()
        attempted.append(profile_write_pending(path))
        progress.reject()
        attempted.append(progress.isVisible())
        release.set()

    monkeypatch.setattr(ProfileStore, "add_category_account", blocked)
    QTimer.singleShot(50, try_close)
    outcome = run_profile_request(
        parent,
        path,
        StoreCommand("add_category_account", ("expense:modal", "Modal", "expense")),
        write=True,
        return_outcome=True,
    )
    assert entered.is_set() and attempted == [True, True]
    assert outcome.committed and not profile_write_pending(path)
    owner.close()


def test_explicit_detail_does_not_remain_in_controller_outcome(qtbot, tmp_path):
    import gc
    import weakref

    from .test_multirow_review import workspace_rows

    workspace, evidence, _raw = workspace_rows(tmp_path)
    jobs = ProfileJobs(
        None, workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    inspected = []

    def detail(_key, saved):
        inspected.append(weakref.ref(saved.evidence))
        assert saved.evidence.source_sha256 == evidence.source_sha256

    jobs.completed.connect(detail)
    try:
        jobs.submit("detail", StoreCommand("load_import", (evidence.source_sha256,)))
        qtbot.waitUntil(lambda: not jobs.pending)
        gc.collect()
        assert inspected and inspected[0]() is None
        assert jobs.last_outcome.value is None
    finally:
        jobs.close()
        jobs.deleteLater()


@pytest.mark.parametrize("accountless", [False, True], ids=["printed-identity", "accountless-rows"])
def test_created_account_is_selected_only_after_current_choices_reload(qtbot, tmp_path, monkeypatch, accountless):
    from parsetrail.core.profile_store import FinancialAccount
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.account_binding_review import AccountBindingReview
    from parsetrail.gui.profile_request import run_profile_request
    from parsetrail.gui.source_account_review import SourceAccountReview

    from .test_binding_corrections_dialog import _profile
    from .test_multirow_review import workspace_rows

    if accountless:
        path = tmp_path / "accountless.db"
        evidence, _target, _key = _profile(path, mode="rows")
        workspace = Workspace.open(
            path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        )
        view = AccountBindingReview(path, evidence.source_sha256, workspace=workspace)
        module = "parsetrail.gui.account_binding_review"
    else:
        workspace, evidence, _raw = workspace_rows(tmp_path)
        view = SourceAccountReview(workspace, evidence.source_sha256)
        module = "parsetrail.gui.source_account_review"
    qtbot.addWidget(view)
    view.show()
    qtbot.waitUntil(lambda: not view.jobs.pending)
    if accountless:
        view.table.selectRow(1)
    else:
        position = next(index for index, binding in enumerate(view.bindings) if binding.source_identity == "Other")
        view.identities.setCurrentRow(position)
    account = FinancialAccount("new:cash", "New account with a descriptive statement label", "asset", "synthetic")

    def create(profile, *, draft, parent):
        assert draft.source_sha256 == evidence.source_sha256
        run_profile_request(parent, profile, StoreCommand("add_financial_account", (account,)), write=True)
        return account

    monkeypatch.setattr(module + ".create_financial_account", create)
    view.new_account_button.click()
    assert view.jobs.pending and not view.new_account_button.isEnabled()
    qtbot.waitUntil(lambda: not view.jobs.pending)
    assert view.account_combo.currentData() == account.id
    action = view.assign_rows_button if accountless else view.assign_button
    assert action.isEnabled() and view.focusWidget() is action
    view.close()


def test_cancel_initial_admission_reaps_without_gui_join_and_refuses_duplicate_owner(qtbot, tmp_path, monkeypatch):
    import time

    from parsetrail.gui.profile_jobs import _REAPERS
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer

    path = tmp_path / "admission.db"
    with ProfileStore.create(path):
        pass
    started, closing, release_close = threading.Event(), threading.Event(), threading.Event()
    original_audit, original_exit = ProfileStore.audit_profile, ProfileStore.__exit__
    audits = []

    def admission(store, *, cancelled=None):
        audits.append(True)
        if len(audits) == 1:
            started.set()
            while not cancelled():
                time.sleep(0.001)
        return original_audit(store, cancelled=cancelled)

    def close(store, *args):
        closing.set()
        assert release_close.wait(5), "Synthetic close was not released"
        return original_exit(store, *args)

    monkeypatch.setattr(ProfileStore, "audit_profile", admission)
    monkeypatch.setattr(ProfileStore, "__exit__", close)
    parent = QWidget()
    owner = ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    service = owner.service
    try:
        qtbot.waitUntil(started.is_set)
        before = time.monotonic()
        assert owner.close()
        assert time.monotonic() - before < 0.5
        qtbot.waitUntil(closing.is_set)
        assert path.resolve() in _REAPERS
        with pytest.raises(ValueError, match="profile_service_closing"):
            ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert parent.findChildren(ProfileJobs) == [owner]
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        qtbot.waitUntil(lambda: bool(heartbeat))
        release_close.set()
        qtbot.waitUntil(lambda: path.resolve() not in _SERVICES)
        assert not service._thread.is_alive()
        reopened = ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
        assert reopened.service is not service
        reopened.submit("read", StoreCommand("category_accounts"))
        qtbot.waitUntil(lambda: not reopened.pending)
        assert len(audits) == 2
        reopened.close()
        qtbot.waitUntil(lambda: path.resolve() not in _SERVICES)
    finally:
        release_close.set()
        owner.close()
        parent.deleteLater()


def test_file_jobs_require_named_file_data_without_acquiring_profile_service(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.profile_commands import ExternalCommand
    from parsetrail.gui.profile_jobs import FileJobs, window_write_pending
    from parsetrail.gui.profile_request import run_file_request
    from PySide6.QtCore import QTimer

    def no_service(*_args, **_kwargs):
        raise AssertionError("File operation must not acquire a profile actor")

    monkeypatch.setattr("parsetrail.gui.profile_jobs._acquire", no_service)
    host = QWidget()
    qtbot.addWidget(host)
    destination = tmp_path / "fresh.db"
    controller = FileJobs(host, destination)
    assert controller.service is None and controller.token is None
    with pytest.raises(TypeError, match="file_jobs_require_external_command"):
        controller.submit("store", StoreCommand("source_ids"))
    controller.close()
    controller.deleteLater()
    responsive = []
    QTimer.singleShot(0, lambda: responsive.append(window_write_pending(host)))
    created = run_file_request(
        host, destination, ExternalCommand("create_profile", (destination,)), title="Creating profile"
    )
    assert created == destination and destination.is_file()
    assert responsive == [True]
    assert destination.resolve() not in _SERVICES
    assert not window_write_pending(host)
    with ProfileStore.open(destination, read_only=True) as store:
        assert not store.source_ids()
