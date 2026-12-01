"""Specialized workers preserve scope, explicit confirmation and useful Qt space."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.workspace import Workspace
from PySide6.QtCore import QCoreApplication, QDate, QEvent, Qt, QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QMessageBox
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_cash_movement import _profile as cash_profile
from .test_loan_payments import _profile as loan_profile
from .test_settlements import profile as settlement_profile
from .test_statement_journal_comparison import _profile as coverage_profile


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    font_path = Path("C:/Windows/Fonts/segoeui.ttf")
    if font_path.exists():
        assert QFontDatabase.addApplicationFont(str(font_path)) >= 0
    previous = app.font()
    app.setFont(QFont("Segoe UI", 9))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    yield app
    app.setFont(previous)


@pytest.fixture
def own_dialog(app):
    """Dispose each one-shot native hierarchy before a later worker can run GC."""
    assert QApplication.instance() is app
    dialogs = []

    def own(dialog):
        dialogs.append(dialog)
        return dialog

    yield own
    for dialog in dialogs:
        wait_for_jobs(dialog)
        assert dialog.close()
        dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(not isValid(dialog) for dialog in dialogs)


def workspace(path):
    return Workspace.open(
        path,
        path.parent / f"{path.stem}-catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(path.parent / f"{path.stem}-preferences.json"),
    )


def until(predicate, app):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert predicate()


@pytest.mark.parametrize("kind", ["loan", "settlement", "coverage"])
def test_shell_and_close_remain_responsive_during_snapshot(tmp_path, app, own_dialog, monkeypatch, kind):
    from parsetrail.gui.loan_payment_review import LoanPaymentReview
    from parsetrail.gui.settlement_review import SettlementReview
    from parsetrail.gui.statement_coverage import StatementCoverageDialog

    path = tmp_path / "shell.db"
    with ProfileStore.create(path):
        pass
    started, release = threading.Event(), threading.Event()
    method = {
        "loan": "loan_review_snapshot",
        "settlement": "settlement_review_snapshot",
        "coverage": "reconciliation_snapshot",
    }[kind]
    original = getattr(ProfileStore, method)
    threads = []

    def delayed(store, *args, **kwargs):
        threads.append(threading.get_ident())
        started.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, method, delayed)
    constructors = {
        "loan": lambda: LoanPaymentReview(workspace(path)),
        "settlement": lambda: SettlementReview(workspace(path)),
        "coverage": lambda: StatementCoverageDialog(
            path, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        ),
    }
    start = time.monotonic()
    view = own_dialog(constructors[kind]())
    assert time.monotonic() - start < 0.5
    ticks = []
    timer = QTimer(view)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start(5)
    try:
        view.show()
        until(lambda: started.is_set() and len(ticks) >= 2, app)
        assert view.jobs.pending and threads != [threading.get_ident()]
        assert view.close()
        release.set()
        wait_for_jobs(view)
        assert not view.isVisible()
        if kind != "coverage":
            assert view.snapshot is None
    finally:
        release.set()
        view.close()


def test_loan_stale_preview_is_discarded_and_confirmed_write_cannot_be_closed(tmp_path, app, own_dialog, monkeypatch):
    from parsetrail.gui.loan_payment_review import LoanPaymentReview

    path = tmp_path / "loan.db"
    bank, rows = loan_profile(path)
    work = workspace(path)
    work.set_allow_assumed_posting_dates(True)
    view = own_dialog(LoanPaymentReview(work))
    assert view.assumed_dates.isChecked()
    wait_for_jobs(view)
    original = ProfileStore.loan_payment_preview
    started, release = threading.Event(), threading.Event()

    def delayed(store, *args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "loan_payment_preview", delayed)
    try:
        view.bank.setCurrentIndex(view.bank.findData(bank))
        view.components.item(0, 0).setCheckState(Qt.Checked)
        until(started.is_set, app)
        view.bank.setCurrentIndex(0)
        release.set()
        wait_for_jobs(view)
        assert view.preview is not None and view.preview.manifest.bank is None
        assert tuple(proof.row_id for proof in view.preview.manifest.components) == rows
        assert view.preview.basis_sha256 == view.snapshot.basis_sha256
        assert all(proof.source_sha256 == view.rows[0].source_sha256 for proof in view.preview.manifest.components)
        with ProfileStore.open(path, read_only=True) as store:
            assert not store.loan_history() and not store._active_journal_entries()
        monkeypatch.setattr(ProfileStore, "loan_payment_preview", original)
        view.bank.setCurrentIndex(view.bank.findData(bank))
        wait_for_jobs(view)
        view.reference.setText("Full bank and printed component references")
        view.reason.setText("Explicit whole payment review")
        assert view.preview.manifest.components[0].row_id == rows[0]
        assert view.confirm.isEnabled()
        started.clear()
        release.clear()
        post = ProfileStore.post_reviewed_loan_payment

        def delayed_post(store, *args, **kwargs):
            started.set()
            assert release.wait(5)
            return post(store, *args, **kwargs)

        monkeypatch.setattr(ProfileStore, "post_reviewed_loan_payment", delayed_post)
        view.show()
        view.confirm.click()
        until(started.is_set, app)
        assert view.jobs.writing and not view.tabs.isEnabled()
        assert not view.close() and view.isVisible()
        release.set()
        wait_for_jobs(view)
        assert view.selected_event.status == "active" and view.tabs.isEnabled()
        with ProfileStore.open(path, read_only=True) as store:
            assert len(store.loan_history()) == 1
    finally:
        release.set()
        wait_for_jobs(view)
        view.close()


def test_cash_movement_date_edits_coalesce_to_latest_scope(tmp_path, app, own_dialog, monkeypatch):
    from parsetrail.core import cash_movement as service
    from parsetrail.gui import cash_movement as module

    path = tmp_path / "cash.db"
    cash_profile(path)
    view = own_dialog(module.CashMovementDialog(path, preferences_paths=isolated_preferences(tmp_path / "prefs.json")))
    wait_for_jobs(view)
    requests = []
    original = service.cash_movement_from_store

    def read(profile, accounts, **kwargs):
        requests.append((accounts, kwargs["start"], kwargs["end"], threading.get_ident()))
        return original(profile, accounts, **kwargs)

    monkeypatch.setattr(service, "cash_movement_from_store", read)
    try:
        app.processEvents()
        view.accounts.item(0).setCheckState(Qt.Checked)
        for day in (1, 2, 3, 4):
            view.start.setDate(QDate(2026, 10, day))
        view.end.setDate(QDate(2026, 11, 1))
        assert view.report is None and not view.preview.isEnabled()
        wait_for_jobs(view)
        assert len(requests) == 1
        assert requests[0][1].isoformat() == "2026-10-04"
        assert requests[0][3] != threading.get_ident()
        assert view.report.journal.start.isoformat() == "2026-10-04"
        view.accounts.item(0).setCheckState(Qt.Unchecked)
        assert view.report is None and "No cash scope" in view.total.text()
    finally:
        view.close()


def test_working_font_layouts_and_discoverable_coverage_details(tmp_path, app, own_dialog):
    from parsetrail.gui.cash_movement import CashMovementDialog
    from parsetrail.gui.loan_payment_review import LoanPaymentReview
    from parsetrail.gui.settlement_review import SettlementReview
    from parsetrail.gui.statement_coverage import StatementCoverageDialog

    paths = {name: tmp_path / f"{name}.db" for name in ("loan", "settlement", "coverage", "cash")}
    for name, builder in (
        ("loan", loan_profile),
        ("settlement", settlement_profile),
        ("coverage", coverage_profile),
        ("cash", cash_profile),
    ):
        builder(paths[name])
    with ProfileStore.open(paths["loan"]) as store:
        for account in store.financial_accounts():
            store.update_financial_account(
                replace(account, name=f"{account.name} - extended synthetic product and servicer label")
            )
    with ProfileStore.open(paths["cash"]) as store:
        for index in range(24):
            add_test_financial_account(
                store,
                FinancialAccount(
                    f"extra:{index}", f"Synthetic reserve {index:02d} with a long account label", "asset", "synthetic"
                ),
            )
    views = [
        own_dialog(LoanPaymentReview(workspace(paths["loan"]))),
        own_dialog(SettlementReview(workspace(paths["settlement"]))),
        own_dialog(
            StatementCoverageDialog(paths["coverage"], preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
        ),
        own_dialog(CashMovementDialog(paths["cash"], preferences_paths=isolated_preferences(tmp_path / "prefs.json"))),
    ]
    try:
        for view in views:
            wait_for_jobs(view)
            view.resize(1100, 650)
            view.show()
            app.processEvents()
        loan, settlement, coverage, cash = views
        assert cash.accounts.count() == 25 and cash.accounts.verticalScrollBar().maximum() > 0
        assert loan.components.viewport().height() >= 150
        assert settlement.receipts.viewport().height() >= 150
        assert coverage.table.columnWidth(0) >= 200
        assert coverage.table.isColumnHidden(3) and coverage.table.isColumnHidden(9)
        coverage.table.selectRow(0)
        assert "Opening:" in coverage.coverage_details.toPlainText()
        assert coverage.model.rows[0].source_sha256 in coverage.coverage_details.toPlainText()
        coverage.show_all_columns.click()
        assert not coverage.table.isColumnHidden(3) and not coverage.table.isColumnHidden(9)
        coverage.show_all_columns.click()
        for name, view in zip(("loan", "settlement", "coverage", "cash"), views, strict=True):
            target = tmp_path / f"{name}-1100x650.png"
            assert view.grab().save(str(target))
            print(f"UI_EVIDENCE={target}")
            assert view.size().width() == 1100 and view.size().height() == 650
        loan.assumed_dates.click()
        wait_for_jobs(loan)
        loan.bank.setCurrentIndex(1)
        loan.components.item(0, 0).setCheckState(Qt.Checked)
        loan.components.selectRow(0)
        wait_for_jobs(loan)
        assert loan.components.viewport().height() >= 100
        loan.rules.button.click()
        loan.activateWindow()
        app.processEvents()
        loan.profile_path.setFocus()
        assert loan.profile_path.hasFocus()
        assert loan.profile_path.isReadOnly()
        loan.profile_path.selectAll()
        assert loan.profile_path.selectedText() == str(paths["loan"])
        from PySide6.QtTest import QTest

        QTest.keyClick(loan.profile_path, Qt.Key_Tab)
        assert not loan.profile_path.hasFocus() and app.focusWidget() is not None
        loan.tabs.setCurrentIndex(1)
        app.processEvents()
        assert loan.preview is not None and loan.confirm.isEnabled()
        assert loan.reason.text() == "Initial Review" and loan.confirm.property("formState") == "ready"
        assert loan.grab().save(str(tmp_path / "loan-exact-preview-1100x650.png"))
        settlement.outgoing.setCurrentIndex(1)
        app.processEvents()
        assert settlement.expected_panel.isVisible() and settlement.preview is None
        assert settlement.receipts.viewport().height() >= 100
        assert settlement.expected_scroll.verticalScrollBar().maximum() == 0
        assert settlement.grab().save(str(tmp_path / "settlement-missing-receipt-1100x650.png"))
        settlement.receipts.item(0, 0).setCheckState(Qt.Checked)
        wait_for_jobs(settlement)
        settlement.tabs.setCurrentIndex(2)
        app.processEvents()
        assert settlement.preview is not None and not settlement.confirm.isEnabled()
        assert settlement.grab().save(str(tmp_path / "settlement-exact-preview-1100x650.png"))
        cash.start.setDate(QDate(2026, 10, 1))
        cash.end.setDate(QDate(2026, 11, 1))
        cash.accounts.item(0).setCheckState(Qt.Checked)
        wait_for_jobs(cash)
        app.processEvents()
        assert cash.entries.viewport().height() >= 80
        assert cash.grab().save(str(tmp_path / "cash-reviewed-1100x650.png"))
    finally:
        for view in views:
            view.close()
