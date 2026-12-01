"""Specialized one-shot callers release native hierarchies before worker GC."""

import gc
import threading
from types import SimpleNamespace

import pytest
from parsetrail.core.workspace import Workspace
from parsetrail.gui.cash_movement import CashMovementDialog
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.ordinary_review import OrdinaryReviewMixin
from parsetrail.gui.settlement_review import SettlementReview
from parsetrail.gui.statement_coverage import StatementCoverageDialog
from parsetrail.gui.transfer_review import TransferReview
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDialog, QStackedWidget, QTableView, QWidget
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences


@pytest.fixture
def workspace(tmp_path):
    return Workspace.create(
        tmp_path / "synthetic.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )


def watch(dialog):
    widgets = [dialog, *dialog.findChildren(QStackedWidget), *dialog.findChildren(QTableView)]
    destroyed_on = []
    for widget in widgets:
        widget.destroyed.connect(lambda: destroyed_on.append(threading.get_ident()), Qt.DirectConnection)
    return widgets, destroyed_on


def assert_disposed_before_worker_gc(watched):
    widgets, destroyed_on = watched
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(not isValid(widget) for widget in widgets)
    assert destroyed_on == [threading.get_ident()] * len(widgets)
    assert gc.isenabled()
    worker = threading.Thread(target=gc.collect, name="Synthetic later worker GC")
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert destroyed_on == [threading.get_ident()] * len(widgets)


@pytest.mark.parametrize("kind", ["loan", "settlement", "coverage", "cash"])
def test_parentless_one_shot_is_natively_deleted_before_later_worker_gc(qapp, workspace, kind):
    if kind == "loan":
        dialog = LoanPaymentReview(workspace)
    elif kind == "settlement":
        dialog = SettlementReview(workspace)
    else:
        cls = StatementCoverageDialog if kind == "coverage" else CashMovementDialog
        dialog = cls(workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths))
    assert dialog.thread() == qapp.thread()
    watched = watch(dialog)
    try:
        wait_for_jobs(dialog)
        QTimer.singleShot(0, dialog, dialog.reject)
        assert exec_disposable(dialog) == QDialog.Rejected
        assert_disposed_before_worker_gc(watched)
    finally:
        if isValid(dialog):
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize(
    "caller,dialog_type",
    [
        (WorkspaceWindow._review_settlements, SettlementReview),
        (WorkspaceWindow._review_loan_payments, LoanPaymentReview),
        (WorkspaceWindow._open_statement_coverage, StatementCoverageDialog),
        (TransferReview._new_settlement, SettlementReview),
        (TransferReview._open_settlement, SettlementReview),
        (OrdinaryReviewMixin._open_reviewed_owner, SettlementReview),
    ],
)
def test_production_modal_caller_disposes_child_while_owner_survives(qapp, workspace, monkeypatch, caller, dialog_type):
    # Exercise the production adapter and real modal. A small persistent owner
    # supplies unrelated navigation state without starting another workspace.
    owner = QWidget()
    assert owner.thread() == qapp.thread()
    owner.workspace = workspace
    owner.import_worker = None
    owner.assumed_posting_action = QAction(owner)
    owner._refresh_changed_profile = lambda: None
    owner.refresh = lambda **_kwargs: None
    owner.selected_event = SimpleNamespace(event_id="synthetic-event")
    owner._capture_review_context = lambda *_args: object()
    owner._single_selection = lambda: True
    owner._current = lambda: SimpleNamespace(row_id="synthetic-row")
    owner._snapshot = SimpleNamespace(
        owners=(SimpleNamespace(row_id="synthetic-row", owner_kind="settlement", event_id="synthetic-event"),)
    )
    observed = []

    def run(dialog):
        observed.append(watch(dialog))
        wait_for_jobs(dialog)
        QTimer.singleShot(0, dialog, dialog.reject)
        return QDialog.exec(dialog)

    monkeypatch.setattr(dialog_type, "exec", run)
    try:
        caller(owner)
        assert len(observed) == 1
        assert_disposed_before_worker_gc(observed[0])
        assert isValid(owner) and not owner.findChildren(QDialog)
    finally:
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
