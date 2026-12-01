"""Structured results, cancellation and native cleanup retain GUI ownership."""

from __future__ import annotations

import gc
import threading
from dataclasses import dataclass
from uuid import uuid4

import pytest
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.profile_jobs import _JOBS, _SERVICES, ProfileJobs, finish_profile_jobs
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QWidget
from shiboken6 import delete, isValid

from .scoped_preferences_helpers import isolated_preferences

_STATES = {}
_ORIGINAL_READ = ProfileStore.financial_accounts
_ORIGINAL_WRITE = ProfileStore.add_category_account


class _Probe:
    """GUI-only delivery key or an exception frame's lifetime witness."""

    def __init__(self, label, released):
        self.label, self.released = label, released

    def __del__(self):
        self.released.append((self.label, threading.get_ident()))


@dataclass(frozen=True)
class _Result:
    marker: str
    label: str

    def __del__(self):
        state = _STATES.get(self.marker)
        if state is not None:
            state.released.append((self.label, threading.get_ident()))


@dataclass
class _State:
    started: threading.Event
    release: threading.Event
    released: list
    failure: bool = False
    calls: int = 0


def _probe_result(marker, label):
    state = _STATES[marker]
    state.calls += 1
    state.started.set()
    assert state.release.wait(5), "Synthetic data command was not released"
    if state.failure:
        retained_in_frame = _Probe("error-frame", state.released)
        try:
            raise ValueError("synthetic cause")
        except ValueError as cause:
            assert retained_in_frame.label == "error-frame"
            raise RuntimeError("synthetic failure") from cause
    return _Result(marker, label)


def _probe_read(store, marker=None, label="result"):
    # Admission itself remains the real current-format audit.
    return _ORIGINAL_READ(store) if marker is None else _probe_result(marker, label)


def _probe_write(store, marker, category_id, label):
    result = _probe_result(marker, label)
    _ORIGINAL_WRITE(store, category_id, "Synthetic lifetime category", "expense")
    return result


@pytest.fixture
def command_jobs(qtbot, tmp_path, monkeypatch):
    path = tmp_path / "fresh-lifetime.db"
    with ProfileStore.create(path):
        pass
    monkeypatch.setattr(ProfileStore, "financial_accounts", _probe_read)
    monkeypatch.setattr(ProfileStore, "add_category_account", _probe_write)
    jobs = []

    def create(parent=None, *, failure=False):
        marker = uuid4().hex
        state = _State(threading.Event(), threading.Event(), [], failure=failure)
        _STATES[marker] = state
        controller = ProfileJobs(parent, path, preferences_paths=isolated_preferences(tmp_path / "preferences.json"))
        controller.submit("initial", StoreCommand("category_accounts"))
        qtbot.waitUntil(lambda: not controller.pending)
        jobs.append(controller)
        return controller, marker, state

    yield create
    for state in _STATES.values():
        state.release.set()
    finish_profile_jobs()
    for controller in jobs:
        if isValid(controller):
            controller.close()
            controller.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()
    _STATES.clear()
    assert not _JOBS and not _SERVICES


def _submit(jobs, marker, state, *, write=False, key=None, label="result"):
    command = (
        StoreCommand("add_category_account", (marker, "expense:" + uuid4().hex, label))
        if write
        else StoreCommand("financial_accounts", (marker, label))
    )
    assert jobs.submit(_Probe("key", state.released) if key is None else key, command, write=write)


def test_success_releases_key_and_frozen_result_on_gui_after_delivery(qtbot, command_jobs):
    jobs, marker, state = command_jobs()
    delivered = []
    gui_thread = threading.get_ident()

    def completed(key, result):
        assert not state.released
        delivered.append((key.label, result.label, threading.get_ident()))
        assert jobs.last_outcome.value is None

    jobs.completed.connect(completed)
    _submit(jobs, marker, state)
    qtbot.waitUntil(state.started.is_set)
    state.release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    gc.collect()
    assert delivered == [("key", "result", gui_thread)]
    assert sorted(state.released) == sorted((label, gui_thread) for label in ("key", "result"))


def test_error_handoff_clears_chained_tracebacks_and_frames_on_gui(qtbot, command_jobs):
    jobs, marker, state = command_jobs(failure=True)
    delivered = []
    gui_thread = threading.get_ident()

    def failed(key, error):
        assert key.label == "key"
        assert type(error) is RuntimeError and error.args == ("synthetic failure",)
        assert type(error.__cause__) is ValueError
        assert error.__context__ is error.__cause__
        assert error.__traceback__ is error.__cause__.__traceback__ is None
        delivered.append(threading.get_ident())

    jobs.failed.connect(failed)
    _submit(jobs, marker, state)
    qtbot.waitUntil(state.started.is_set)
    state.release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    assert delivered == [gui_thread]
    assert sorted(state.released) == sorted((label, gui_thread) for label in ("key", "error-frame"))


@pytest.mark.parametrize("write", [False, True])
def test_destroyed_controller_cancels_reads_and_preserves_confirmed_writes(qtbot, command_jobs, write):
    jobs, marker, state = command_jobs()
    delivered = []
    jobs.completed.connect(lambda *_args: delivered.append(True))
    _submit(jobs, marker, state, write=write)
    qtbot.waitUntil(state.started.is_set)
    job = jobs._job
    delete(jobs)
    assert job.future.cancellation.is_set() is (not write)
    state.release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    assert not delivered
    assert ("key", threading.get_ident()) in state.released
    if write:
        assert ("result", threading.get_ident()) in state.released


def test_completion_callback_can_destroy_host(qtbot, command_jobs):
    host = QWidget()
    jobs, marker, state = command_jobs(host)
    delivered = []

    def completed(_key, _result):
        delivered.append(True)
        delete(host)

    jobs.completed.connect(completed)
    _submit(jobs, marker, state)
    qtbot.waitUntil(state.started.is_set)
    state.release.set()
    qtbot.waitUntil(lambda: not _JOBS)
    assert delivered == [True] and not isValid(jobs)
    assert sorted(state.released) == sorted((label, threading.get_ident()) for label in ("key", "result"))


def test_shutdown_delivers_confirmed_write_once_before_releasing_handoff(qtbot, command_jobs):
    jobs, marker, state = command_jobs()
    delivered = []
    jobs.completed.connect(lambda key, result: delivered.append((key.label, result.label)))
    _submit(jobs, marker, state, write=True)
    qtbot.waitUntil(state.started.is_set)
    state.release.set()
    finish_profile_jobs()
    assert delivered == [("key", "result")]
    assert not jobs.pending and not _JOBS
    QCoreApplication.processEvents()
    assert delivered == [("key", "result")]
    assert sorted(state.released) == sorted((label, threading.get_ident()) for label in ("key", "result"))


def test_reentrant_shutdown_keeps_live_callback_and_refuses_new_work(qtbot, command_jobs):
    jobs, marker, state = command_jobs()
    delivered, created = [], []

    def completed(key, result):
        delivered.append((key.label, result.label))
        finish_profile_jobs()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not state.released
        other = ProfileJobs(None, jobs.profile, preferences_paths=isolated_preferences(jobs.preferences_paths))
        created.append(other)
        assert not other.submit("late", StoreCommand("category_accounts"))

    jobs.completed.connect(completed)
    _submit(jobs, marker, state, write=True)
    qtbot.waitUntil(state.started.is_set)
    state.release.set()
    finish_profile_jobs()
    assert delivered == [("key", "result")]
    assert not _JOBS and not _SERVICES
    assert sorted(state.released) == sorted((label, threading.get_ident()) for label in ("key", "result"))
    for other in created:
        other.deleteLater()


def test_coalescing_cancellation_and_confirmed_write_guards(qtbot, command_jobs):
    jobs, marker, state = command_jobs()
    delivered = []
    jobs.completed.connect(lambda key, result: delivered.append((key, result.label)))
    _submit(jobs, marker, state, key="old")
    qtbot.waitUntil(state.started.is_set)
    assert jobs.submit("superseded", StoreCommand("financial_accounts", (marker, "wrong")))
    assert jobs.submit("latest", StoreCommand("financial_accounts", (marker, "current")))
    assert jobs.submit("latest", StoreCommand("financial_accounts", (marker, "current")))
    state.release.set()
    qtbot.waitUntil(lambda: not jobs.pending and not _JOBS)
    assert delivered == [("latest", "current")] and state.calls == 2
    state.started.clear()
    state.release.clear()
    _submit(jobs, marker, state, key="cancelled")
    qtbot.waitUntil(state.started.is_set)
    assert jobs.cancel_reads()
    state.release.set()
    qtbot.waitUntil(lambda: not jobs.pending and not _JOBS)
    assert delivered == [("latest", "current")]
    state.started.clear()
    state.release.clear()
    _submit(jobs, marker, state, key="confirmed", write=True)
    qtbot.waitUntil(state.started.is_set)
    assert not jobs.cancel_reads() and not jobs.close()
    assert not jobs.submit("replacement", StoreCommand("category_accounts"))
    state.release.set()
    qtbot.waitUntil(lambda: not jobs.pending and not _JOBS)
    assert delivered[-1] == ("confirmed", "result")
    assert jobs.close()
