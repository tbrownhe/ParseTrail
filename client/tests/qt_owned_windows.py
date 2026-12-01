"""Explicit ownership for one-shot test windows through native GUI disposal."""

import threading
from functools import partial

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid


def _destroyed_thread(threads, *_args):
    threads.append(threading.get_ident())


def _dispose(window, threads, gui_thread, wait_for_close):
    if isValid(window):
        assert QThread.currentThread() == window.thread()
        wait_for_close(window.close)
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(window)
    assert threads == [gui_thread], "Test window was not destroyed exactly once on its GUI thread"


def dispose_owned_window(window, wait_for_close):
    """Complete an explicit manual test owner's close/disposal in its finally."""
    threads = []
    window.destroyed.connect(partial(_destroyed_thread, threads), Qt.DirectConnection)
    _dispose(window, threads, threading.get_ident(), wait_for_close)


@pytest.fixture
def owned_windows(qtbot, qapp, monkeypatch):
    """Retain each registered root until accepted close and GUI-thread deletion.

    This is explicit test ownership, not a global cleanup fixture. A refused
    close is retried through the ordinary event loop; confirmed writes finish
    before native deletion. Only a teardown discard prompt is answered here.
    """
    owned = []
    gui_thread = threading.get_ident()

    def register(window):
        assert QThread.currentThread() == qapp.thread()
        assert window.thread() == qapp.thread()
        threads = []
        window.destroyed.connect(partial(_destroyed_thread, threads), Qt.DirectConnection)
        owned.append((window, threads))
        return window

    yield register

    # A test may have left a new reason/draft selected or replaced its own
    # question spy. Discard only unsubmitted test UI work during teardown;
    # the normal close protocol still protects confirmed in-flight writes.
    with monkeypatch.context() as cleanup:
        cleanup.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
        for window, threads in reversed(owned):
            _dispose(window, threads, gui_thread, lambda predicate: qtbot.waitUntil(predicate, timeout=15000))
