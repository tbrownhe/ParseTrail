"""Plain-data producers stop before GUI-thread delivery and resource disposal."""

import gc
import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest
from parsetrail.core.description_clustering import ClusterConfig, DescriptionClusterInput
from parsetrail.gui import description_cluster_jobs as jobs_module
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QWidget
from shiboken6 import delete, isValid


@pytest.fixture(autouse=True)
def clean_calculations(qapp, monkeypatch):
    assert QCoreApplication.instance() is qapp
    monkeypatch.setattr(jobs_module, "_EXITING", False)
    yield
    jobs_module.finish_description_cluster_jobs()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not jobs_module._TASKS and gc.isenabled()


def rows(identifier):
    return (
        DescriptionClusterInput(
            identifier, "Orchard Market ref 100001", "outlays|pending|ready", frozenset({"expense"})
        ),
    )


def test_config_rejects_gui_objects_and_invalid_limits_before_thread_handoff(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    controller = jobs_module.DescriptionClusterJobs(owner)
    for config in (
        ClusterConfig(max_rows=owner),
        ClusterConfig(max_rows=True),
        ClusterConfig(max_features=0),
        ClusterConfig(ignore_references=1),
    ):
        with pytest.raises(TypeError, match="immutable_data"):
            controller.submit("bad", rows("one"), config)
        assert not controller.pending and not jobs_module._TASKS
    controller.close()


def test_latest_scope_coalesces_without_parallel_producers_or_late_delivery(qtbot, monkeypatch):
    owner = QWidget()
    controller = jobs_module.DescriptionClusterJobs(owner)
    started, release = threading.Event(), threading.Event()
    executions, delivered, threads = [], [], []
    gui_thread = threading.get_ident()

    def calculate(future, inputs, _preset, cancellation):
        executions.append(inputs[0].row_id)
        threads.append(threading.get_ident())
        if inputs[0].row_id == "first":
            started.set()
            assert cancellation.wait(5)
        else:
            assert release.wait(5)
        future.set_result(tuple(item.row_id for item in inputs))

    monkeypatch.setattr(jobs_module, "_calculate", calculate)
    controller.completed.connect(lambda key, value: delivered.append((key, value, threading.get_ident())))
    controller.submit("first", rows("first"), "standard")
    qtbot.waitUntil(started.is_set)
    controller.submit("second", rows("second"), "standard")
    controller.submit("latest", rows("latest"), "broader")
    release.set()
    qtbot.waitUntil(lambda: not controller.pending)
    assert executions == ["first", "latest"]
    assert delivered == [("latest", ("latest",), gui_thread)]
    assert threads and all(thread != gui_thread for thread in threads)
    delete(owner)


def test_destroyed_owner_cancels_data_only_work_and_deletes_handoff_on_gui_thread(qtbot, monkeypatch):
    owner = QWidget()
    controller = jobs_module.DescriptionClusterJobs(owner)
    started = threading.Event()
    destroyed = []
    delivered = []

    def calculate(future, _inputs, _preset, cancellation):
        started.set()
        assert cancellation.wait(5)
        future.set_result(())

    monkeypatch.setattr(jobs_module, "_calculate", calculate)
    controller.completed.connect(lambda *_args: delivered.append(True))
    controller.submit("scope", rows("one"), "standard")
    qtbot.waitUntil(started.is_set)
    task = controller._task
    task.destroyed.connect(lambda: destroyed.append(threading.get_ident()), Qt.DirectConnection)
    delete(owner)
    qtbot.waitUntil(lambda: not jobs_module._TASKS)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not delivered and not isValid(task)
    assert destroyed == [threading.get_ident()]


@pytest.mark.parametrize("failed", [False, True])
def test_receiver_destruction_and_reentrant_drain_are_safe_after_terminal_signal(qtbot, monkeypatch, failed):
    owner = QWidget()
    controller = jobs_module.DescriptionClusterJobs(owner)
    delivered = []

    def calculate(future, _inputs, _preset, _cancellation):
        if failed:
            future.set_exception(ValueError("synthetic grouping failure"))
        else:
            future.set_result(())

    def destroy(*_args):
        delivered.append(True)
        delete(owner)
        jobs_module.finish_description_cluster_jobs()

    monkeypatch.setattr(jobs_module, "_calculate", calculate)
    (controller.failed if failed else controller.completed).connect(destroy)
    controller.submit("scope", rows("one"), "standard")
    qtbot.waitUntil(lambda: bool(delivered) and not jobs_module._TASKS)
    assert delivered == [True] and not isValid(controller)


def test_thread_start_failure_can_destroy_receiver_without_busy_signal_afterward(qtbot, monkeypatch):
    owner = QWidget()
    controller = jobs_module.DescriptionClusterJobs(owner)
    delivered = []

    def no_thread(_thread):
        raise OSError("synthetic producer start failure")

    def destroy(_key, error):
        delivered.append(str(error))
        delete(owner)

    monkeypatch.setattr(jobs_module.threading.Thread, "start", no_thread)
    controller.failed.connect(destroy)
    controller.submit("scope", rows("one"), "standard")
    qtbot.waitUntil(lambda: bool(delivered))
    assert delivered == ["synthetic producer start failure"] and not jobs_module._TASKS


def test_qobject_in_malformed_record_never_reaches_a_producer():
    owner = QWidget()
    controller = jobs_module.DescriptionClusterJobs(owner)
    invalid = DescriptionClusterInput("one", owner, "ready", frozenset({"expense"}))
    with pytest.raises(TypeError, match="immutable_data"):
        controller.submit("bad", (invalid,), "standard")
    assert not jobs_module._TASKS and not controller.pending
    delete(owner)


@pytest.mark.parametrize("event_loop", [False, True])
def test_native_raw_shutdown_cancels_grouping_without_app_exec_or_after_quit(qapp, tmp_path, event_loop):
    script = textwrap.dedent(
        """
        import gc,json,sys,threading,time
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication,QWidget
        from parsetrail.gui import description_cluster_jobs as module
        from parsetrail.core.description_clustering import DescriptionClusterInput
        assert Path(module.__file__).resolve()==Path(sys.argv[2]).resolve()
        assert 'nltk' not in sys.modules
        started=threading.Event()
        def calculate(future,inputs,preset,cancellation):
            started.set(); assert cancellation.wait(5); future.set_result(())
        module._calculate=calculate
        app=QApplication([]); owner=QWidget(); jobs=module.DescriptionClusterJobs(owner)
        jobs.submit('scope',(DescriptionClusterInput('one','Orchard Market','ready',frozenset({'expense'})),),'standard')
        if sys.argv[1]=='True':
            def quit_when_started():
                if started.is_set(): app.quit()
                else: QTimer.singleShot(5,quit_when_started)
            QTimer.singleShot(0,quit_when_started); app.exec()
        else:
            deadline=time.monotonic()+5
            while not started.is_set() and time.monotonic()<deadline:
                app.processEvents();time.sleep(.005)
            assert started.is_set()
        print(json.dumps({'started':started.is_set(),'gc':gc.isenabled(),'native':app.platformName()}),flush=True)
        """
    )
    module_path = Path(jobs_module.__file__).resolve()
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(module_path.parents[2])
    environment["QT_QPA_PLATFORM"] = qapp.platformName()
    child = subprocess.run(
        [sys.executable, "-c", script, str(event_loop), str(module_path)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout) == {"started": True, "gc": True, "native": qapp.platformName()}


def test_actual_cold_nltk_import_cancels_and_drains_on_native_quit(qapp, tmp_path):
    script = textwrap.dedent(
        """
        import builtins,gc,json,sys,threading
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication,QWidget
        from parsetrail.gui import description_cluster_jobs as module
        from parsetrail.core.description_clustering import DescriptionClusterInput
        assert Path(module.__file__).resolve()==Path(sys.argv[1]).resolve()
        assert 'nltk' not in sys.modules
        app=QApplication([]);owner=QWidget();jobs=module.DescriptionClusterJobs(owner)
        started=threading.Event();original_import=builtins.__import__;gui_thread=threading.get_ident()
        def observe_import(name,*args,**kwargs):
            if name=='nltk' or name.startswith('nltk.'):
                assert threading.get_ident()!=gui_thread
                started.set()
            return original_import(name,*args,**kwargs)
        builtins.__import__=observe_import
        inputs=tuple(DescriptionClusterInput(str(i),'Orchard Market ref '+str(100001+i),
                     'outlays|pending|ready',frozenset({'expense'})) for i in range(2))
        jobs.submit('cold',inputs,'standard')
        def quit_during_import():
            if started.is_set():app.quit()
            else:QTimer.singleShot(1,quit_during_import)
        QTimer.singleShot(0,quit_during_import);app.exec()
        builtins.__import__=original_import
        assert started.is_set() and not module._TASKS and not jobs.pending
        print(json.dumps({'cold':True,'started':True,'gc':gc.isenabled(),'native':app.platformName()}),flush=True)
        """
    )
    module_path = Path(jobs_module.__file__).resolve()
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(module_path.parents[2])
    environment["QT_QPA_PLATFORM"] = qapp.platformName()
    child = subprocess.run(
        [sys.executable, "-c", script, str(module_path)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout) == {"cold": True, "started": True, "gc": True, "native": qapp.platformName()}
