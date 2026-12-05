"""GUI-owned delivery for bounded, data-only description calculations."""

from __future__ import annotations

import atexit
import threading
import weakref
from concurrent.futures import Future
from functools import partial

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
from shiboken6 import isValid

from parsetrail.gui.gui_lifetime import clear_exception_tracebacks

_TASKS = set()
_CONTROLLERS = weakref.WeakSet()
_EXITING = False


def _calculate(future, inputs, preset, cancellation):
    # No QObject, profile connection, callback or view reaches this thread.
    # NLP imports remain behind an actual Similar request.
    try:
        from parsetrail.core.description_clustering import ClusterConfig, cluster_descriptions

        config = preset if type(preset) is ClusterConfig else ClusterConfig(preset=preset)
        future.set_result(cluster_descriptions(inputs, config, cancelled=cancellation.is_set))
    except Exception as error:
        future.set_exception(error)


def _cancel_state(state):
    if state[0] is not None:
        state[0].set()


class _ClusterTask(QObject):
    """The GUI registry retains this handoff until the producer has stopped."""

    def __init__(self, controller, generation, key, inputs, preset):
        super().__init__()
        self.controller = weakref.ref(controller)
        self.generation, self.key = generation, key
        self.cancellation = threading.Event()
        self.future = Future()
        self._finishing = False
        self.thread = threading.Thread(
            target=_calculate,
            args=(self.future, inputs, preset, self.cancellation),
            name="ParseTrail description grouping",
            daemon=False,
        )
        self.timer = QTimer(self)
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.poll)
        _TASKS.add(self)
        try:
            self.thread.start()
        except BaseException:
            _TASKS.discard(self)
            self.deleteLater()
            raise
        self.timer.start()

    def poll(self):
        if self._finishing or self.thread.is_alive():
            return
        self._finishing = True
        self.thread.join()
        self.timer.stop()
        result = error = None
        try:
            try:
                result = self.future.result()
            except Exception as caught:
                error = caught
                clear_exception_tracebacks(error)
            controller = self.controller()
            if controller is not None and isValid(controller):
                controller._finished(self, result, error)
        finally:
            clear_exception_tracebacks(error)
            self.future = self.thread = self.controller = self.key = None
            _TASKS.discard(self)
            if isValid(self):
                self.deleteLater()


class DescriptionClusterJobs(QObject):
    """Coalesce scope changes; a canceled calculation never publishes late data."""

    completed = Signal(object, object)
    failed = Signal(object, object)
    busy_changed = Signal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self._task = self._requested = None
        self._generation = 0
        self._closed = False
        self._state = [None]
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self.destroyed.connect(partial(_cancel_state, self._state))
        parent.destroyed.connect(self.close)
        _CONTROLLERS.add(self)
        app = QCoreApplication.instance()
        if app is not None and not app.property("parsetrail_description_cluster_exit"):
            app.setProperty("parsetrail_description_cluster_exit", True)
            app.aboutToQuit.connect(finish_description_cluster_jobs)

    @property
    def pending(self):
        return self._task is not None or self._requested is not None

    def submit(self, key, inputs, preset):
        if self._closed or _EXITING:
            return False
        from parsetrail.core.description_clustering import MATCH_BREADTH_PRESETS, ClusterConfig, DescriptionClusterInput

        inputs = tuple(inputs)
        config = ClusterConfig(preset=preset) if type(preset) is str else preset
        if (
            type(config) is not ClusterConfig
            or type(config.preset) is not str
            or config.preset not in {key for key, _label in MATCH_BREADTH_PRESETS}
            or type(config.ignore_references) is not bool
            or type(config.merchant_variants) is not bool
            or any(
                type(value) is not int or value < 1
                for name, value in vars(config).items()
                if name not in {"preset", "ignore_references", "merchant_variants"}
            )
        ) or any(
            type(item) is not DescriptionClusterInput
            or type(item.row_id) is not str
            or type(item.description) is not str
            or type(item.cohort) is not str
            or type(item.allowed_actions) is not frozenset
            or any(type(action) is not str for action in item.allowed_actions)
            for item in inputs
        ):
            raise TypeError("description_grouping_requires_immutable_data")
        self._generation += 1
        self._requested = (self._generation, key, inputs, preset)
        _cancel_state(self._state)
        if self._task is None:
            self._timer.start(0)
        self.busy_changed.emit(True)
        return True

    def _start(self):
        if self._closed or self._task is not None or self._requested is None:
            return
        generation, key, inputs, preset = self._requested
        self._requested = None
        try:
            self._task = _ClusterTask(self, generation, key, inputs, preset)
            self._state[0] = self._task.cancellation
        except Exception as error:
            clear_exception_tracebacks(error)
            self.failed.emit(key, error)
            if isValid(self) and not self._closed:
                self.busy_changed.emit(False)

    def _finished(self, task, result, error):
        if self._task is not task:
            return
        self._task = None
        self._state[0] = None
        if self._closed:
            return
        if task.generation == self._generation:
            if error is not None:
                self.failed.emit(task.key, error)
            else:
                self.completed.emit(task.key, result)
        if not isValid(self) or self._closed:
            return
        if self._requested is not None:
            self._timer.start(0)
        self.busy_changed.emit(self.pending)

    def cancel(self):
        self._generation += 1
        self._requested = None
        self._timer.stop()
        _cancel_state(self._state)
        self.busy_changed.emit(self.pending)

    def close(self, *_args):
        self._closed = True
        self._requested = None
        if isValid(self._timer):
            self._timer.stop()
        _cancel_state(self._state)
        _CONTROLLERS.discard(self)


def finish_description_cluster_jobs():
    global _EXITING
    _EXITING = True
    for controller in tuple(_CONTROLLERS):
        if isValid(controller):
            controller.close()
    for task in tuple(_TASKS):
        task.cancellation.set()
        task.thread.join()
        task.poll()


atexit.register(finish_description_cluster_jobs)
# Match the pinned CPython pre-join cleanup contract used by ProfileJobs.
threading._register_atexit(finish_description_cluster_jobs)
