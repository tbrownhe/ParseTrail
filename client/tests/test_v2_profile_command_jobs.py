"""Structured GUI handoff, shared ownership and confirmed-write shutdown."""

import threading

import pytest
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_profile_jobs import _JOBS, _SERVICES, ProfileJobs, finish_profile_jobs
from PySide6.QtWidgets import QWidget
from shiboken6 import delete


def fresh_jobs(tmp_path, parent=None):
    path = tmp_path / "fresh.db"
    with V2ProfileStore.create(path):
        pass
    return path, ProfileJobs(parent, path, preferences_path=tmp_path / "preferences.json")


def test_shared_connection_requires_authoritative_preferences_and_data_requests(qtbot, tmp_path):
    path, first = fresh_jobs(tmp_path)
    second = ProfileJobs(None, path)
    delivered = []
    try:
        assert first.service is second.service
        assert first.preferences_path == second.preferences_path
        with pytest.raises(ValueError, match="preferences_path_mismatch"):
            ProfileJobs(None, path, preferences_path=tmp_path / "different.json")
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
    assert not _JOBS and path.resolve() not in _SERVICES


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
    with V2ProfileStore.open(path, read_only=True) as store:
        assert "expense:synthetic" in {category.id for category in store.category_accounts()}
    jobs.deleteLater()


def test_destroyed_view_releases_write_after_service_completion_on_gui(qtbot, tmp_path, monkeypatch):
    parent = QWidget()
    path, jobs = fresh_jobs(tmp_path, parent)
    jobs.submit("initial", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not jobs.pending)
    entered, release = threading.Event(), threading.Event()
    original = V2ProfileStore.add_category_account

    def blocked(store, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "add_category_account", blocked)
    jobs.submit("save", StoreCommand("add_category_account", ("expense:retained", "Retained", "expense")), write=True)
    qtbot.waitUntil(entered.is_set)
    delete(parent)
    assert path.resolve() in _SERVICES
    release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    assert path.resolve() not in _SERVICES
    with V2ProfileStore.open(path, read_only=True) as store:
        assert "expense:retained" in {category.id for category in store.category_accounts()}


def test_binding_dialogs_use_fact_commands_after_admission(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.v2_profile_store import BindingCorrectionTarget
    from parsetrail.gui.v2_binding_correction import V2BindingCorrection
    from parsetrail.gui.v2_source_account_review import V2SourceAccountReview

    from .test_v2_multirow_review import workspace_rows

    workspace, evidence, _raw = workspace_rows(tmp_path)
    view = V2SourceAccountReview(workspace, evidence.source_sha256)
    qtbot.addWidget(view)
    view.jobs.service.ready.result(5)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("normal binding review read full evidence")

    monkeypatch.setattr(V2ProfileStore, "load_import", forbidden)
    qtbot.waitUntil(lambda: not view.jobs.pending)
    assert len(view.bindings) == 2 and view.identities.count() == 2
    assert view._source_fact_context[0].source_sha256 == evidence.source_sha256
    correction = V2BindingCorrection(
        workspace.profile_path, BindingCorrectionTarget(evidence.source_sha256, "source", "Checking A", "opaque"), view
    )
    qtbot.addWidget(correction)
    qtbot.waitUntil(lambda: not correction.jobs.pending)
    assert correction.snapshot is not None
    assert correction.snapshot.facts.source_sha256 == evidence.source_sha256
    correction.close()
    view.close()


def test_modal_named_write_keeps_gui_responsive_and_rejects_close_until_saved(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.v2_profile_jobs import profile_write_pending
    from parsetrail.gui.v2_profile_request import run_profile_request
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    parent = QWidget()
    qtbot.addWidget(parent)
    path, owner = fresh_jobs(tmp_path, parent)
    parent.jobs = owner
    owner.submit("initial", StoreCommand("category_accounts"))
    qtbot.waitUntil(lambda: not owner.pending)
    entered, release = threading.Event(), threading.Event()
    original = V2ProfileStore.add_category_account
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

    monkeypatch.setattr(V2ProfileStore, "add_category_account", blocked)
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
