"""GUI-thread delivery for data-only commands on one profile-owned service."""

from __future__ import annotations

import atexit
import threading
import weakref
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal, Slot
from shiboken6 import isValid

from parsetrail.core.v2_profile_commands import ExternalCommand, command_operation, execute_external, profile_operations
from parsetrail.core.v2_profile_service import CommandFuture, ProfileService, _data
from parsetrail.gui.v2_gui_lifetime import clear_exception_tracebacks

_JOBS: set[_ProfileJob] = set()
_SERVICES: dict[Path, list] = {}
_CONTROLLERS = weakref.WeakSet()
_DRAINING = False


def profile_write_pending(profile):
    profile = Path(profile).resolve()
    return any(
        isValid(controller) and controller.profile == profile and controller.writing
        for controller in tuple(_CONTROLLERS)
    )


def _acquire(profile, preferences_path):
    entry = _SERVICES.get(profile)
    if entry is None:
        if preferences_path is None:
            raise ValueError("profile_service_preferences_path_required")
        entry = [ProfileService(profile, profile_operations(), preferences_path=preferences_path), 0, preferences_path]
        _SERVICES[profile] = entry
    elif preferences_path is not None and entry[2] != preferences_path:
        raise ValueError("profile_service_preferences_path_mismatch")
    entry[1] += 1
    return entry[0]


def _release(profile):
    entry = _SERVICES.get(profile)
    if entry is None:
        return
    entry[1] -= 1
    if entry[1] == 0:
        entry[0].close()
        _SERVICES.pop(profile, None)


def _release_lease(lease, *_args):
    if not lease[1]:
        lease[1] = True
        _release(lease[0])


def finish_profile_jobs():
    """Preserve confirmed outcomes and close connections on their owning thread."""
    global _DRAINING
    was_draining, _DRAINING = _DRAINING, True
    try:
        for controller in tuple(_CONTROLLERS):
            if isValid(controller):
                if controller._requested is not None and controller._requested[-1]:
                    controller._start()
                controller.cancel_reads()
        for job in tuple(_JOBS):
            job.future.request_cancel()
        for job in tuple(_JOBS):
            try:
                job.future.result()
            except BaseException:
                pass
            job._finish()
        for controller in tuple(_CONTROLLERS):
            if isValid(controller):
                controller._detach()
    finally:
        _DRAINING = was_draining


atexit.register(finish_profile_jobs)
# CPython joins non-daemon threads before normal atexit handlers. The locked
# runtime's pre-join hook drains outcomes even when no app.exec() was entered.
threading._register_atexit(finish_profile_jobs)


def _external_run(future, command):
    if future.set_running_or_notify_cancel():
        try:
            future.set_result(_data(execute_external(command, future.cancellation.is_set)))
        except Exception as exc:
            future.set_exception(exc)


class _ProfileJob(QObject):
    """Owned by the GUI registry until its future is delivered and released.

    Only data goes to the service. This GUI object polls the future on its own
    thread; no Python callback retaining a QObject executes on the service thread.
    """

    def __init__(self, controller, generation, key, command, write):
        super().__init__()
        self.profile = controller.profile
        self.generation, self.key, self.write = generation, key, write
        self.command = command
        self._controller_ref = weakref.ref(controller)
        self._released = False
        self.result = self.error = self.outcome = None
        self.completed = False
        self._external_thread = None
        self.service = _acquire(self.profile, controller.preferences_path)
        try:
            if type(command) is ExternalCommand:
                self.future = CommandFuture(write=write)
                self._external_thread = Thread(
                    target=_external_run,
                    args=(self.future, _data(command)),
                    name="ParseTrail file operation",
                    daemon=False,
                )
                self._external_thread.start()
            else:
                self.future = self.service.submit(
                    command_operation(command, write=write), command, expected=controller.token if write else None
                )
        except BaseException:
            _release(self.profile)
            self.deleteLater()
            raise
        self._timer = QTimer(self)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    def requestInterruption(self):
        return self.future.request_cancel()

    @Slot()
    def _poll(self):
        if self.future.done():
            self._finish()

    @Slot()
    def _finish(self):
        if self._released:
            return
        self._released = True
        self._timer.stop()
        try:
            try:
                result = self.future.result()
                if self._external_thread is not None:
                    self._external_thread.join()
                    self.result = result
                else:
                    self.outcome = result
                    self.result = self.outcome.value
                self.completed = True
            except Exception as exc:
                self.error = exc
            if self._external_thread is not None:
                self._external_thread.join()
            controller = self._controller_ref()
            if controller is not None and isValid(controller):
                controller._finished(self)
        finally:
            clear_exception_tracebacks(self.error)
            self.result = self.error = self.outcome = self.key = self.future = None
            self.command = None
            self._controller_ref = None
            _JOBS.discard(self)
            _release(self.profile)
            self.service = None
            self.deleteLater()


class ProfileJobs(QObject):
    """Coalesce view reads; retain confirmed writes until GUI-thread delivery."""

    completed = Signal(object, object)
    failed = Signal(object, object)
    busy_changed = Signal(bool)

    def __init__(self, parent, profile: Path, *, preferences_path=None):
        super().__init__(parent)
        self.profile = Path(profile).resolve()
        current = parent
        while preferences_path is None and current is not None:
            workspace = getattr(current, "workspace", None)
            preferences_path = getattr(workspace, "preferences_path", None)
            current = current.parent()
        self.preferences_path = Path(preferences_path).resolve() if preferences_path is not None else None
        self.service = _acquire(self.profile, self.preferences_path)
        # A data-only destruction callback survives the controller's native
        # invalidation; a bound slot on that same QObject does not.
        self._lease = [self.profile, False]
        self.destroyed.connect(partial(_release_lease, self._lease))
        self.preferences_path = _SERVICES[self.profile][2]
        _CONTROLLERS.add(self)
        self.token = self.last_outcome = None
        self.commit_count = 0
        self._generation = 0
        self._job = self._requested = None
        self._closed = self._service_released = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self.destroyed.connect(self._detach)
        if parent is not None:
            parent.destroyed.connect(self._detach)
        app = QCoreApplication.instance()
        if app is not None and not app.property("parsetrail_profile_jobs_exit_hook"):
            app.setProperty("parsetrail_profile_jobs_exit_hook", True)
            app.aboutToQuit.connect(finish_profile_jobs)

    @property
    def pending(self):
        return self._job is not None or self._requested is not None or self._timer.isActive()

    @property
    def writing(self):
        return bool((self._job is not None and self._job.write) or (self._requested and self._requested[-1]))

    def submit(self, key, command, *, write=False, delay=0, connection=True):
        command_operation(command, write=write)
        command = _data(command)
        if not connection and type(command) is not ExternalCommand:
            raise TypeError("profile_external_command_requires_explicit_adapter")
        if self._closed or self.writing or _DRAINING:
            return False
        if self._job is not None and self._requested is None and self._job.key == key and self._job.command == command:
            return True
        if self._requested is not None and self._requested[1:] == (key, command, write):
            return True
        self._generation += 1
        self._requested = (self._generation, key, command, write)
        if self._job is not None:
            self._job.requestInterruption()
        self.busy_changed.emit(True)
        self._timer.start(delay)
        return True

    @Slot()
    def _start(self):
        if self._closed or self._job is not None or self._requested is None:
            return
        generation, key, command, write = self._requested
        self._requested = None
        try:
            job = _ProfileJob(self, generation, key, command, write)
        except Exception as exc:
            clear_exception_tracebacks(exc)
            self.failed.emit(key, exc)
            self.busy_changed.emit(self.pending)
            return
        self._job = job
        _JOBS.add(job)

    def _finished(self, job):
        if not isValid(self) or self._job is not job:
            return
        self._job = None
        if self._closed:
            return
        if job.generation == self._generation:
            if job.error is not None:
                clear_exception_tracebacks(job.error)
                self.failed.emit(job.key, job.error)
            elif job.completed:
                if job.outcome is not None:
                    self.token = job.outcome.token if job.outcome.current else None
                    self.last_outcome = replace(job.outcome, value=None)
                    if job.outcome.committed:
                        self.commit_count += 1
                self.completed.emit(job.key, job.result)
        if not isValid(self) or self._closed:
            return
        if self._requested is not None:
            self._timer.start(0)
        self.busy_changed.emit(self.pending)

    def cancel_reads(self):
        if self.writing:
            return False
        self._generation += 1
        self._requested = None
        self._timer.stop()
        if self._job is not None:
            self._job.requestInterruption()
        return True

    @Slot()
    def _detach(self, *_args):
        self._closed = True
        self._requested = None
        timer = getattr(self, "_timer", None)
        if timer is not None and isValid(timer):
            timer.stop()
        job = getattr(self, "_job", None)
        if job is not None and not job.write:
            job.requestInterruption()
        if not getattr(self, "_service_released", True):
            self._service_released = True
            _CONTROLLERS.discard(self)
            _release_lease(self._lease)
            self.service = None

    def close(self):
        if self.writing:
            return False
        self.cancel_reads()
        self._detach()
        return True
