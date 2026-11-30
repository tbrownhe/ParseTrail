"""A failed or abandoned modal sequence cannot act on a later workflow."""

import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from shiboken6 import isValid

from .qt_journey_helpers import ModalSteps


def unrelated_modal(qtbot):
    dialog = QDialog()
    qtbot.addWidget(dialog)
    dialog.setModal(True)
    rejected = []
    dialog.rejected.connect(lambda: rejected.append(True))
    dialog.show()
    return dialog, rejected


def test_normal_nested_sequence_and_reuse_finish_stop_timer(qtbot):
    steps = ModalSteps(qtbot)
    parent = QDialog()
    qtbot.addWidget(parent)
    calls = []

    def outer(dialog):
        calls.append("outer")
        child = QDialog(dialog)
        assert child.exec() == QDialog.Accepted
        child.deleteLater()
        dialog.accept()

    def inner(dialog):
        calls.append("inner")
        dialog.accept()

    steps.arm((QDialog, outer), (QDialog, inner))
    assert parent.exec() == QDialog.Accepted
    steps.finish()
    assert calls == ["outer", "inner"] and not steps._timer.isActive()
    steps.arm((QDialog, inner))
    assert parent.exec() == QDialog.Accepted
    steps.finish()
    assert calls == ["outer", "inner", "inner"] and not steps._timer.isActive()


def test_action_error_preserves_original_and_does_not_reject_later_modal(qtbot):
    steps = ModalSteps(qtbot)
    original = AssertionError("Original failed modal assertion")
    failed = QDialog()
    qtbot.addWidget(failed)

    def fail(_dialog):
        raise original

    steps.arm((QDialog, fail))
    assert failed.exec() == QDialog.Rejected
    with pytest.raises(AssertionError, match="Original failed modal assertion") as caught:
        steps.finish()
    assert caught.value is original
    later, rejected = unrelated_modal(qtbot)
    qtbot.wait(30)
    assert later.isVisible() and not rejected and not steps._timer.isActive()
    later.reject()


def test_timeout_with_no_claimed_dialog_cannot_reject_unrelated_modal(qtbot):
    steps = ModalSteps(qtbot)
    steps.arm((QMessageBox, lambda dialog: dialog.accept()))
    steps.deadline = time.monotonic() - 1
    steps._poll()
    original = steps.error
    later, rejected = unrelated_modal(qtbot)
    qtbot.wait(30)
    assert later.isVisible() and not rejected and not steps._timer.isActive()
    with pytest.raises(AssertionError, match="Modal step timed out") as caught:
        steps.finish()
    assert caught.value is original
    later.reject()


def test_finalizer_reports_abandoned_steps_and_disposes_owned_timer(qtbot):
    finalizers = []
    owner = SimpleNamespace(_request=SimpleNamespace(addfinalizer=finalizers.append), waitUntil=qtbot.waitUntil)
    steps = ModalSteps(owner)
    timer = steps._timer
    steps.arm((QMessageBox, lambda dialog: dialog.accept()))
    assert len(finalizers) == 1
    with pytest.raises(AssertionError, match="abandoned"):
        finalizers[0]()
    later, rejected = unrelated_modal(qtbot)
    qtbot.wait(30)
    assert later.isVisible() and not rejected
    assert not isValid(timer) or not timer.isActive()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(timer)
    later.reject()


def test_finalizer_retains_unreported_error_and_does_not_repeat_reported_error(qtbot):
    finalizers = []
    owner = SimpleNamespace(_request=SimpleNamespace(addfinalizer=finalizers.append), waitUntil=qtbot.waitUntil)
    steps = ModalSteps(owner)
    original = AssertionError("Unreported original timeout")
    steps.arm((QMessageBox, lambda dialog: dialog.accept()))
    steps._fail(original)
    with pytest.raises(AssertionError, match="Unreported original timeout") as caught:
        finalizers[0]()
    assert caught.value is original
    finalizers[0]()
    assert QApplication.activeModalWidget() is None
