"""Service-backed guided loan UI journeys over synthetic disposable profiles."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.loan_payments import CLEARING, INTEREST
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.loan_activity_resolution import (
    LoanActivityResolution,
    _ConfirmChanges,
    _EvidenceComparison,
    _LinkBankDialog,
    _LoanPicker,
    _SelectionDialog,
)
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox, QPlainTextEdit, QWidget
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_guided_loan_resolution import guided_profile, total


def prepared(tmp_path, **kwargs):
    path = tmp_path / "guided.db"
    loans, banks = guided_profile(path, **kwargs)
    preferences = isolated_preferences(tmp_path / "preferences.json")
    save_preferences(preferences, Preferences(allow_assumed_posting_dates=True))
    workspace = Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=preferences)
    return workspace, loans, banks


@pytest.fixture
def profile_host(qtbot):
    owners = []

    def create(workspace):
        owner = QWidget()
        owner.jobs = ProfileJobs(owner, workspace.profile_path, preferences_paths=workspace.preferences_paths)
        qtbot.addWidget(owner)
        owners.append(owner)
        return owner

    yield create
    finish_profile_jobs()
    for owner in owners:
        owner.close()
        owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()
    assert all(not isValid(owner) for owner in owners)


def select_candidate(view, row_id):
    for index in range(view.candidates.rowCount()):
        if view.candidates.item(index, 0).data(Qt.UserRole) == row_id:
            view.candidates.selectRow(index)
            return
    pytest.fail("Explicit candidate must be present on this page")


def author(
    monkeypatch,
    *,
    amount=None,
    reference="Inspected school statement",
    note="Reviewed supported evidence",
    category="expense:education",
    correct=False,
    capture=None,
):
    def accept(dialog):
        if amount is not None:
            dialog.amount.setText(amount)
        if hasattr(dialog, "category") and not dialog.category.isHidden():
            assert dialog.category.currentData() is None
            dialog.category.setCurrentIndex(dialog.category.findData(category))
        if hasattr(dialog, "reference"):
            dialog.reference.setText(reference)
        dialog.note.setText(note)
        if isinstance(dialog, _LinkBankDialog):
            (dialog.allocate_mode if amount is not None else dialog.evidence_mode).setChecked(True)
        if correct:
            assert not dialog.correct.isChecked()
            dialog.correct.setChecked(True)
        if capture is not None:
            capture(dialog)
        dialog._accept()
        assert dialog.result() == QDialog.Accepted, dialog.error.text()
        return dialog.result()

    monkeypatch.setattr(_SelectionDialog, "exec", accept)
    monkeypatch.setattr(_LinkBankDialog, "exec", accept)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_coverage_paging_explicit_amount_and_complete_payment_set(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    banks = (("01/14/2026", -65000), *(("01/14/2026", -(70000 + index)) for index in range(60)))
    workspace, (loan,), bank_rows = prepared(tmp_path, banks=banks)
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.resize(*size)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    assert (
        view.steps.currentIndex() == 0
        and view.scope.start == date(2025, 12, 16)
        and view.scope.end == date(2026, 2, 14)
    )
    assert view.coverage_panel.table.rowCount() >= 1
    assert "incomplete coverage" in view.coverage_panel.qualification.text()
    assert any(
        "unknown" in view.coverage_panel.table.item(i, 3).text().lower()
        for i in range(view.coverage_panel.table.rowCount())
    )
    assert not view._selection().allocations and not view._selection().associations
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-coverage-before-search", view)
    qtbot.mouseClick(view.search_available, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.steps.currentIndex() == 1 and view.candidates.rowCount() == 50
    assert view._candidate() is None
    select_candidate(view, bank_rows[0])
    author(monkeypatch, amount="500.00")
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    assert view._selection().allocations[0].bank_row_id == bank_rows[0]
    assert view._selection().allocations[0].amount_minor == 50000
    qtbot.mouseClick(view.more, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.candidates.rowCount() == 11 and view._candidate() is None
    assert view._selection().allocations[0].bank_row_id == bank_rows[0]
    view.search.setText("Observed bank activity 60")
    qtbot.mouseClick(view.search_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.candidates.rowCount() == 1 and view._candidate() is None
    assert view._selection().allocations[0].amount_minor == 50000
    view.steps.setCurrentIndex(2)
    view.reason.setText("Reviewed exact lender payment and a larger bank outlay; the bank remainder is unexplained")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None, view.status.text()
    assert [(item.gross_minor, item.remaining_minor) for item in view.preview.residuals] == [(50000, 0), (65000, 15000)]
    assert (
        "Loan principal" in view.review_view.details.toPlainText()
        and "unexplained remainder $150.00" in view.review_view.details.toPlainText()
    )
    assert (view.width(), view.height()) == size
    artifacts.capture("02-current-to-proposed-exact-payment", view)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Rejected)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    assert view.preview is not None and view._selection().allocations[0].amount_minor == 50000
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.snapshot.current_review is not None
    assert "unexplained $0.00" in view.saved_state.text() and "unexplained $150.00" in view.saved_state.text()
    assert (
        "Draft changed" not in view.review_view.details.toPlainText()
        and "Nothing is saved" not in view.review_view.details.toPlainText()
    )
    assert view.reason.property("formState") == "neutral" and not view.reason.isEnabled()
    assert "fully_allocated" not in view.review_view.details.toPlainText()
    assert any(item.remaining_minor == 15000 for item in view.snapshot.current_residuals)
    artifacts.capture("03-saved-loan-bank-remainders-distinct", view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert total(store, "bank") == -65000 and total(store, "loan") == 42000
        assert total(store, INTEREST) == 8000 and total(store, CLEARING) == 15000
        assert store._active_consumed() == {loan: -50000, bank_rows[0]: -65000}
    assert view.request_cancel()
    view.close()


def test_income_correction_direct_school_and_withdraw_are_one_set(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts
):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind="disbursement")
    with ProfileStore.open(workspace.profile_path) as store:
        account = next(item for item in store.financial_accounts() if item.id == "loan")
        store.update_financial_account(
            replace(account, name="Synthetic school education loan principal with a long recognizable account caption")
        )
        old = store.post_reviewed_cash_category(
            bank, "income:other", purpose="income", reason="Prior explicit income review"
        )
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    select_candidate(view, bank)
    assert "Income" in view._candidate().saved_choice
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))

    def capture(dialog):
        dialog.show()
        qapp.processEvents()
        assert dialog.width() <= 900 and dialog.height() <= 672
        artifacts.capture(
            "actual-correction-authoring" if dialog.correct.isVisible() else "actual-school-authoring-long-reference",
            dialog,
        )

    author(monkeypatch, amount="11650.00", correct=True, capture=capture)
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    assert view._selection().correct_entry_keys == (old,)
    author(
        monkeypatch,
        amount="250.00",
        note="Reviewed an exact supported school cost",
        reference="Inspected school term statement and exact reviewed cost reference " * 5,
        capture=capture,
    )
    qtbot.mouseClick(view.school, Qt.LeftButton)
    assert view._selection().direct_school[0].accounting_date == date(2026, 1, 15)
    view.steps.setCurrentIndex(2)
    view.reason.setText("Reviewed bank receipt and separately supported school use; no fee inferred")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None, view.status.text()
    assert any(item.kind.startswith("retire_") for item in view.preview.effects)
    assert any(item.remaining_minor == 10000 for item in view.preview.residuals)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert total(store, "income:other") == 0 and total(store, "expense:education") == 25000
        assert total(store, "bank") == 1165000 and total(store, "loan") == -1200000
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("Withdraw only this explanation after review", True))
    qtbot.mouseClick(view.withdraw, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview.action == "withdraw" and view.confirm.isEnabled()
    assert any(entry.origin == "reversal" for entry in view.preview.entries)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert total(store, "expense:education") == 0 and total(store, "bank") == 1165000
        assert total(store, "loan") == -1200000
        assert len(store.loan_resolution_history(loan_row_id=loan)) == 2
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, text: messages.append(text))
    view.steps.setCurrentIndex(1)
    view.steps.setCurrentIndex(2)
    qapp.processEvents()
    view._automatic_preflight()
    assert view.steps.currentIndex() == 2 and not messages
    assert "Verified request outcome" in view.review_view.status.text()
    view.refresh_preserving_draft()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    view.steps.setCurrentIndex(2)
    qapp.processEvents()
    assert view.steps.currentIndex() == 2 and not messages
    view.reason.setText("New draft reason alone is not an explanation")
    view.steps.setCurrentIndex(1)
    view.steps.setCurrentIndex(2)
    qapp.processEvents()
    assert view.steps.currentIndex() == 1 and len(messages) == 1
    assert view.request_cancel()
    view.close()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_evidence_only_import_return_and_next_do_not_select_money(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    owner = profile_host(workspace)
    window = WorkspaceWindow(workspace, owner)
    window.setWindowFlag(Qt.Window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        source = store.loan_resolution_snapshot(Preferences(), focus_row_id=loan).focus.source_sha256
    window.navigation.setCurrentRow(window.REVIEW)
    window._review_global_source(source, loan)
    hub = window._review_widget
    wait_for_jobs(hub)
    assert isinstance(hub, LoanDocumentReview) and hub.action_button.text() == "Resolve loan activity…"
    qtbot.mouseClick(hub.action_button, Qt.LeftButton)
    view = hub.resolution
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    window.resize(*size)
    qapp.processEvents()
    assert (window.width(), window.height()) == size, (
        window.minimumSizeHint(),
        hub.minimumSizeHint(),
        view.minimumSizeHint(),
    )
    select_candidate(view, bank)
    JourneyArtifacts(journey_artifacts, qapp, size).capture("embedded-evidence-authoring", window)
    author(monkeypatch)
    view._add_association()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("embedded-evidence-retained-draft", window)
    original_choice = view._selection().associations
    assert not view._selection().allocations
    monkeypatch.setattr(window, "_choose_import", lambda: None)
    view.steps.setCurrentIndex(0)
    qtbot.mouseClick(view.import_button, Qt.LeftButton)
    wait_for_jobs(view)
    wait_for_jobs(hub)
    assert window._review_widget is hub and hub.resolution is view
    assert view._selection().associations == original_choice
    qtbot.mouseClick(view.back, Qt.LeftButton)
    assert hub.pages.currentWidget() is hub.hub and hub.has_unsaved_draft
    qtbot.mouseClick(hub.action_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert hub.resolution is view and view._selection().associations == original_choice
    view.steps.setCurrentIndex(2)
    view.reason.setText("Only an evidence association; no financial explanation established")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview.entries == ()
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_consumed() and not store._active_journal_entries()
    wait_for_jobs(hub)
    wait_for_inventory(window)
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=15000)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(window)


@pytest.mark.parametrize("committed", [False, True])
def test_uncertain_receipt_check_never_replays_and_exact_retry_is_deliberate(
    qtbot, tmp_path, monkeypatch, profile_host, committed
):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    select_candidate(view, bank)
    author(monkeypatch, amount="500.00")
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    view.steps.setCurrentIndex(2)
    view.reason.setText("Explicit reviewed allocation; test uncertain acknowledgment")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    request = view.preview.request_id
    original = ProfileJobs._finished
    lost = []

    def lost_ack(controller, job):
        if controller is view.jobs and job.key == "save" and job.completed and not lost:
            lost.append(True)
            job.error = ProfileCommitUncertain("synthetic durable acknowledgment lost")
        original(controller, job)

    if committed:
        monkeypatch.setattr(ProfileJobs, "_finished", lost_ack)
    else:
        real_post = ProfileStore.post_loan_resolution

        def uncertain(*_args, **_kwargs):
            raise ProfileCommitUncertain("synthetic uncertain before durable write")

        monkeypatch.setattr(ProfileStore, "post_loan_resolution", uncertain)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view._unconfirmed and view.outcome_may_have_changed
    assert not view.confirm.isEnabled() and not view.allocate.isEnabled()
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    if not committed:
        assert view._unconfirmed and view._receipt_missing
        monkeypatch.setattr(ProfileStore, "post_loan_resolution", real_post)
        qtbot.mouseClick(view.retry, Qt.LeftButton)
        wait_for_jobs(view)
    assert not view._unconfirmed and view.snapshot.current_review is not None
    assert view.snapshot.current_review.request_id == request
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.loan_resolution_history(loan_row_id=loan)) == 1
        assert len(store.loan_history()) == 1 and store._active_consumed() == {loan: -50000, bank: -65000}
    assert view.request_cancel()
    view.close()


def test_multiple_loan_entries_explicit_amount_edit_and_removal(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, loans, (bank,) = prepared(
        tmp_path, loans=(("01/15/2026", -25000, -5000, -30000), ("01/16/2026", -17000, -3000, -20000))
    )
    view = LoanActivityResolution(workspace, loans[0], profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)

    def pick(dialog):
        assert dialog.selected_row_id is None and not dialog.ok.isEnabled()
        dialog.list.setCurrentRow(0)
        assert dialog.selected_row_id == loans[1] and dialog.ok.isEnabled()
        return QDialog.Accepted

    monkeypatch.setattr(_LoanPicker, "exec", pick)
    qtbot.mouseClick(view.related_loan, Qt.LeftButton)
    assert view._selection().loan_row_ids == loans
    select_candidate(view, bank)
    author(monkeypatch, amount="300.00")
    qtbot.mouseClick(view.allocate, Qt.LeftButton)

    def second(dialog):
        dialog.loan.setCurrentIndex(dialog.loan.findData(loans[1]))
        dialog.amount.setText("175.00")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", second)
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    assert len(view._selection().allocations) == 2
    view.draft_table.selectRow(2)

    def edit(dialog):
        assert dialog.loan.currentData() == loans[1] and dialog.amount.text() == "175.00"
        dialog.amount.setText("200.00")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", edit)
    qtbot.mouseClick(view.edit_draft, Qt.LeftButton)
    assert view._selection().allocations[1].amount_minor == 20000
    view.steps.setCurrentIndex(2)
    view.reason.setText("One bank outlay explains two explicitly selected lender entries; preserve each printed split")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None, view.status.text()
    assert len(view.preview.residuals) == 3 and view.preview.residuals[-1].remaining_minor == 15000
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.loan_history()) == 2
        assert total(store, "loan") == 42000 and total(store, INTEREST) == 8000
        assert total(store, "bank") == -65000 and total(store, CLEARING) == 15000
    assert view.request_cancel()
    view.close()


def test_later_evidence_keep_then_change_uses_current_saved_version(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts
):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    select_candidate(view, bank)
    author(monkeypatch)
    view._add_association()
    view.steps.setCurrentIndex(2)
    view.reason.setText("Evidence association only; leave the movement unexplained")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    first = view.snapshot.current_review
    assert first is not None and not view.snapshot.needs_reconsideration
    from parsetrail.core.source_pipeline import build_source_evidence

    definition = (
        Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    ).read_bytes()
    raw = b"Date,Account,Description,Amount,ReportedBalance\n01/20/2026,Checking A,Additional nearby evidence,$25.00,Unavailable\n"
    evidence = build_source_evidence(raw, definition, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(raw, definition, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "bank")
    view.refresh_preserving_draft()
    wait_for_jobs(view)
    assert view.snapshot.needs_reconsideration and view.reconsideration.isVisible()

    def compare(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "SAVED DECISION AND SCOPE" in text and "CURRENT AVAILABLE EVIDENCE" in text
        assert "full earlier candidate list" in text
        dialog.reason.setText("Reviewed the new evidence and retain this association-only explanation")
        dialog.show()
        qapp.processEvents()
        JourneyArtifacts(journey_artifacts, qapp, (900, 672)).capture("actual-saved-current-comparison", dialog)
        return QDialog.Accepted

    monkeypatch.setattr(_EvidenceComparison, "exec", compare)
    qtbot.mouseClick(view.keep, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview.action == "keep" and not view.preview.entries
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert not view.snapshot.needs_reconsideration and view.snapshot.current_review.review_id != first.review_id
    qtbot.mouseClick(view.change, Qt.LeftButton)
    select_candidate(view, bank)
    author(monkeypatch, amount="500.00")
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    view.steps.setCurrentIndex(2)
    view.reason.setText("New version now allocates the bank movement after inspecting the complete set")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert (
        view.preview.action == "save"
        and view.preview.selection.expected_review_version == view.snapshot.current_review.version
    )
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.loan_resolution_history(loan_row_id=loan)) == 3
        assert total(store, "bank") == -65000 and total(store, INTEREST) == 8000
    assert view.request_cancel()
    view.close()


def test_date_permission_remains_explicit_and_draft_amounts_survive(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    save_preferences(workspace.preferences_paths, Preferences())
    view = LoanActivityResolution(workspace, loan, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    assert not view.assumed_dates.isChecked()
    view.steps.setCurrentIndex(1)
    select_candidate(view, bank)
    author(monkeypatch, amount="500.00")
    qtbot.mouseClick(view.allocate, Qt.LeftButton)
    view.steps.setCurrentIndex(2)
    view.reason.setText("Explicit source-date qualification is still required")
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is None and not view.confirm.isEnabled()
    assert not workspace.preferences().allow_assumed_posting_dates
    view.steps.setCurrentIndex(1)
    view.assumed_dates.setChecked(True)
    wait_for_jobs(view)
    assert view._selection().allocations[0].amount_minor == 50000
    view.steps.setCurrentIndex(2)
    qtbot.mouseClick(view.preview_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None, view.status.text()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    assert view.request_cancel()
    view.close()
