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

from parsetrail.core.preferences import default_preferences_paths
from parsetrail.core.profile_commands import ExternalCommand, command_operation, execute_external, profile_operations
from parsetrail.core.profile_service import CommandFuture, ProfileService, _data
from parsetrail.gui.gui_lifetime import clear_exception_tracebacks

_JOBS: set[_ProfileJob] = set()
_SERVICES: dict[Path, list] = {}
_REAPERS: dict[Path, _ServiceReaper] = {}
_CONTROLLERS = weakref.WeakSet()
_DRAINING = False


def profile_write_pending(profile):
    profile = Path(profile).resolve()
    return any(
        isValid(controller) and controller.profile == profile and controller.writing
        for controller in tuple(_CONTROLLERS)
    )


def window_write_pending(window):
    for controller in tuple(_CONTROLLERS):
        if not isValid(controller) or not controller.writing:
            continue
        current = controller.parent()
        while current is not None:
            if current is window:
                return True
            current = current.parent()
    return False


def cancel_profile_admission(controller):
    service = controller.service
    if service is None or service.ready.done():
        return False
    owners = [item for item in tuple(_CONTROLLERS) if isValid(item) and not item._closed and item.service is service]
    if len(owners) == 1 and owners[0] is controller:
        service.close(timeout=0)
        return True
    return False


def _acquire(profile, preferences_paths):
    entry = _SERVICES.get(profile)
    if entry is not None and entry[1] == 0:
        if not entry[0].close(timeout=0):
            raise ValueError("profile_service_closing")
        _forget_service(profile, entry[0])
        entry = None
    if entry is None:
        if preferences_paths is None:
            raise ValueError("profile_service_preferences_paths_required")
        entry = [
            ProfileService(profile, profile_operations(), preferences_paths=preferences_paths),
            0,
            preferences_paths,
        ]
        _SERVICES[profile] = entry
    elif preferences_paths is not None and entry[2] != preferences_paths:
        raise ValueError("profile_service_preferences_paths_mismatch")
    entry[1] += 1
    return entry[0]


def _forget_service(profile, service):
    entry = _SERVICES.get(profile)
    if entry is not None and entry[0] is service:
        _SERVICES.pop(profile, None)
    reaper = _REAPERS.get(profile)
    if reaper is not None and reaper.service is service:
        _REAPERS.pop(profile)
    else:
        reaper = None
    if reaper is not None and isValid(reaper):
        reaper.timer.stop()
        reaper.deleteLater()


class _ServiceReaper(QObject):
    """The application owns final connection termination after a view detaches."""

    def __init__(self, profile, service):
        super().__init__(QCoreApplication.instance())
        self.profile, self.service = profile, service
        self.timer = QTimer(self)
        self.timer.setInterval(5)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def poll(self):
        if self.service.close(timeout=0):
            _forget_service(self.profile, self.service)


def _release(profile, service):
    entry = _SERVICES.get(profile)
    if entry is None or entry[0] is not service:
        return
    entry[1] -= 1
    if entry[1] == 0:
        if _DRAINING:
            service.close()
            _forget_service(profile, service)
        elif service.close(timeout=0):
            _forget_service(profile, service)
        elif profile not in _REAPERS:
            _REAPERS[profile] = _ServiceReaper(profile, service)


def _release_lease(lease, *_args):
    if not lease[1]:
        lease[1] = True
        service = lease[2]()
        if service is not None:
            _release(lease[0], service)


def _cancel_future_on_destroy(future_ref, *_args):
    future = future_ref()
    if future is not None:
        future.request_cancel()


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
        for entry in tuple(_SERVICES.values()):
            entry[0].close(timeout=0)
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
        for profile, entry in tuple(_SERVICES.items()):
            entry[0].close()
            _forget_service(profile, entry[0])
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
        self.service = None
        try:
            if not controller._file_only:
                self.service = _acquire(self.profile, controller.preferences_paths)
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
            if self.service is not None:
                _release(self.profile, self.service)
            self.deleteLater()
            raise
        # A data-only callback survives the controller's native destruction.
        # Keep the future weak so completed detail outcomes are never retained.
        self._cancel_connection = controller.destroyed.connect(
            partial(_cancel_future_on_destroy, weakref.ref(self.future))
        )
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
            QObject.disconnect(self._cancel_connection)
            self.result = self.error = self.outcome = self.key = self.future = None
            self.command = None
            self._controller_ref = None
            _JOBS.discard(self)
            if self.service is not None:
                _release(self.profile, self.service)
            self.service = None
            self.deleteLater()


class ProfileJobs(QObject):
    """Coalesce view reads; retain confirmed writes until GUI-thread delivery."""

    completed = Signal(object, object)
    failed = Signal(object, object)
    busy_changed = Signal(bool)

    def __init__(self, parent, profile: Path, *, preferences_paths=None, _file_only=False):
        super().__init__(parent)
        self.profile = Path(profile).resolve()
        self._file_only = _file_only
        current = parent
        while preferences_paths is None and current is not None:
            workspace = getattr(current, "workspace", None)
            preferences_paths = getattr(workspace, "preferences_paths", None)
            current = current.parent()
        if preferences_paths is None and self.profile in _SERVICES:
            preferences_paths = _SERVICES[self.profile][2]
        self.preferences_paths = (
            preferences_paths.resolved() if preferences_paths is not None else default_preferences_paths(self.profile)
        )
        self.service = None
        if not _file_only:
            try:
                self.service = _acquire(self.profile, self.preferences_paths)
            except BaseException:
                self.deleteLater()
                raise
        # A data-only destruction callback survives the controller's native
        # invalidation; a bound slot on that same QObject does not.
        self._lease = None
        if self.service is not None:
            self._lease = [self.profile, False, weakref.ref(self.service)]
            self.destroyed.connect(partial(_release_lease, self._lease))
            self.preferences_paths = _SERVICES[self.profile][2]
        _CONTROLLERS.add(self)
        self.token = self.last_outcome = None
        self.commit_count = 0
        self._generation = 0
        self._job = self._requested = None
        self._closed = False
        self._service_released = _file_only
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self.destroyed.connect(self._detach)
        self._owner_connection = parent.destroyed.connect(self._detach) if parent is not None else None
        app = QCoreApplication.instance()
        if app is not None and not app.property("parsetrail_profile_jobs_exit_hook"):
            app.setProperty("parsetrail_profile_jobs_exit_hook", True)
            app.aboutToQuit.connect(finish_profile_jobs)

    @property
    def pending(self):
        return self._job is not None or self._requested is not None or self._timer.isActive()

    def transfer_owner(self, parent):
        """Move the lifetime protocol together with Qt ownership at handoff."""
        if self._owner_connection is not None:
            QObject.disconnect(self._owner_connection)
        self._owner_connection = None
        self.setParent(parent)
        if parent is not None:
            self._owner_connection = parent.destroyed.connect(self._detach)

    @property
    def writing(self):
        return bool((self._job is not None and self._job.write) or (self._requested and self._requested[-1]))

    def submit(self, key, command, *, write=False, delay=0, connection=True):
        if self._file_only and type(command) is not ExternalCommand:
            raise TypeError("file_jobs_require_external_command")
        command_operation(command, write=write)
        # Reads wait for a coalescing timer, so capture their data now. Writes
        # enter the service (or external worker) immediately below; that boundary
        # freezes them before submit returns. Do not traverse a large confirmed
        # preview twice on the GUI thread.
        if not write:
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
        if write:
            # Confirmation must enter the actor queue before returning. A GUI
            # timer can disappear with its receiver or during shutdown. Retain
            # an obsolete read in the job registry until it terminates; only
            # its controller delivery is superseded by the confirmed write.
            self._timer.stop()
            self._job = None
            self._start()
        else:
            self._timer.start(delay)
        if isValid(self) and not self._closed:
            self.busy_changed.emit(self.pending)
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
            if isValid(self) and not self._closed:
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
        _CONTROLLERS.discard(self)
        if not getattr(self, "_service_released", True):
            self._service_released = True
            _release_lease(self._lease)
            self.service = None

    def close(self):
        if self.writing:
            return False
        self.cancel_reads()
        self._detach()
        return True


class FileJobs(ProfileJobs):
    """Named file creation/publication/recovery with no profile service lease."""

    def __init__(self, parent, scope: Path):
        super().__init__(parent, scope, _file_only=True)
