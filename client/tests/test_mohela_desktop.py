"""Synthetic MOHELA journeys: explicit destinations and unsupported notices."""

from pathlib import Path

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.global_review import GlobalReview
from parsetrail.gui.loan_disbursement_review import LoanDisbursementReview
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QMessageBox, QWidget
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, activate, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory


def prepared(tmp_path, *, fee=False, capitalization=False):
    definition = (
        Path(__file__).parents[2] / "devtools/parser_engine_pilot/mohela-account-history-definition.json"
    ).read_bytes()
    raw = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        b"Date,Description,Principal,Interest,Fees,Total,\n"
        b"09/01/2026,Disbursement,$2500.00,$0.00,$0.00,$2500.00,\n"
        b"09/02/2026,Payment,-$80.00,-$20.00,$0.00,-$100.00,\n"
        b"09/03/2026,Capitalized Interest,$0.00,$0.00,$0.00,$0.00,\n"
        b"09/04/2026,Disbursement,$100.00,$0.00,$0.00,$100.00,\n"
    )
    if fee:
        raw = raw.replace(b"Disbursement,$2500.00,$0.00,$0.00,$2500.00", b"Disbursement,$2500.00,$0.00,$10.00,$2510.00")
    if capitalization:
        raw = raw.replace(
            b"Capitalized Interest,$0.00,$0.00,$0.00,$0.00", b"Capitalized Interest,$10.00,$0.00,$0.00,$10.00"
        )
    evidence = build_source_evidence(raw, definition, suffix=".csv")
    path = tmp_path / "mohela.db"
    with ProfileStore.create(path) as store:
        store.import_source(raw, definition, evidence, suffix=".csv")
        add_test_financial_account(
            store,
            FinancialAccount(
                "loan",
                "Education loan principal",
                "liability",
                "mohela",
                tracking_scope="principal_component",
                product_type="loan",
            ),
        )
        add_test_financial_account(
            store, FinancialAccount("bank", "School funds checking", "asset", "synthetic", product_type="checking")
        )
        store.add_category_account("school", "Education: reviewed school costs", "expense")
        store.assert_file_account(evidence.source_sha256, "loan")
    paths = isolated_preferences(tmp_path / "preferences.json")
    save_preferences(paths, Preferences())
    workspace = Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=paths)
    rows = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows)
    return workspace, evidence.source_sha256, rows


@pytest.fixture
def host(qtbot):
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


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_activity_landing_types_numeric_sort_and_unknown_notice(qtbot, qapp, tmp_path, host, journey_artifacts, size):
    workspace, source, rows = prepared(tmp_path)
    owner = host(workspace)
    view = LoanDocumentReview(workspace, source, owner)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert "MOHELA activity export" in view.scope.text()
    assert "2026-09-01" in view.scope.text() and "2026-09-04" in view.scope.text()
    assert view.navigation.reveal_row(rows[0])
    assert view.action_button.text() == "Resolve loan activity…" and view.exact_button.isEnabled()
    assert "2,500.00" in view.components.text() and "destination" in view.status.text()
    view.table.sortItems(2, Qt.AscendingOrder)
    assert view._current().row_id == rows[0]
    assert [view._row_at(i).amount_minor for i in range(4)] == [-10000, 0, 10000, 250000]
    view.navigation.reveal_row(rows[2])
    assert view.action_button.isEnabled() and "Inspect source evidence" in view.action_button.text()
    assert "no quantified" in view.status.text() and "Unreviewed" in view.status.text()
    view.refresh()
    wait_for_jobs(view)
    assert view._current().row_id == rows[2]
    JourneyArtifacts(journey_artifacts, qapp, size).capture("capitalization-unreviewed", view)
    assert view.request_cancel()
    view.close()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_school_direct_explicit_preview_cancel_post_reopen_withdraw(
    qtbot, qapp, tmp_path, monkeypatch, host, journey_artifacts, size
):
    workspace, source, rows = prepared(tmp_path)
    owner = host(workspace)
    view = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert view.route.currentData() is None and not view.confirm.isEnabled()
    assert not view.assumed_dates.isChecked()
    assert view.bank.currentData() is None and view.category.currentData() is None
    choose_combo(qtbot, view.route, "unknown")
    assert "nothing will be saved" in view.status.text() and view.preview is None
    choose_combo(qtbot, view.route, "expense")
    choose_combo(qtbot, view.category, "school")
    enter_text(qtbot, view.reference, "Inspected synthetic school statement, term Fall 2026")
    enter_text(qtbot, view.reason, "Reviewed school statement and confirmed direct school costs")
    wait_for_jobs(view)
    assert not view.confirm.isEnabled() and "assumed" in view.status.text()
    view.assumed_dates.setChecked(True)
    wait_for_jobs(view)
    assert view.confirm.isEnabled(), view.status.text()
    assert view.preview.mode == "expense" and len(view.preview.entries) == 1
    assert not view.bank.isVisible()
    assert not hasattr(view, "asset_link")
    assert "No bank or clearing entry" in view.effects.text()
    assert "Education: reviewed school costs" in view.effects.text()
    assert "assumed" in view.effects.text()
    assert (view.width(), view.height()) == size
    JourneyArtifacts(journey_artifacts, qapp, size).capture("school-direct-exact-preview", view)
    confirmations = []

    def cancel(*args):
        confirmations.append(args[2])
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", cancel)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    assert not view.initial_posting_succeeded
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    assert "2,500.00" in confirmations[0]
    assert "School" in confirmations[0] and "reference" in confirmations[0]
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view._event() is not None and view.initial_posting_succeeded
    assert not view.route.isEnabled()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("school-direct-saved", view)
    view.close()
    reopened = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(reopened)
    reopened.show()
    wait_for_jobs(reopened)
    assert reopened._event() is not None and not reopened.initial_posting_succeeded
    reopened.correction.button.setChecked(True)
    enter_text(qtbot, reopened.correction_reason, "Correct the reviewed destination with a fresh review")
    qtbot.mouseClick(reopened.withdraw, Qt.LeftButton)
    wait_for_jobs(reopened)
    assert reopened._event() is None
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
        assert len(store.origination_snapshot().events) == 1
    reopened.close()


def test_unsupported_disbursement_does_not_claim_zero_components(qtbot, tmp_path, host):
    workspace, source, rows = prepared(tmp_path, fee=True)
    view = LoanDisbursementReview(workspace, host(workspace), source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert view.row.blockers and not view.confirm.isEnabled()
    assert "2,510.00" in view.facts.text()
    assert "fees $0.00" not in view.facts.text() and "principal-only disbursement" not in view.facts.text()
    view.assumed_dates.setChecked(True)
    view.route.setCurrentIndex(view.route.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("school"))
    view.reference.setText("Inspected synthetic fee-bearing statement")
    view.reason.setText("Review attempted for unsupported fee")
    wait_for_jobs(view)
    assert view.preview is None and not view.confirm.isEnabled()
    assert "not admitted" in view.status.text()
    view.close()


def test_stale_confirmation_failure_keeps_draft_until_reload(qtbot, tmp_path, monkeypatch, host):
    workspace, source, rows = prepared(tmp_path)
    owner = host(workspace)
    view = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    view.assumed_dates.setChecked(True)
    view.route.setCurrentIndex(view.route.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("school"))
    view.reference.setText("Synthetic school receipt inspected")
    view.reason.setText("Confirmed school-direct use")
    wait_for_jobs(view)
    assert view.confirm.isEnabled()

    def change_binding(*_args):
        with ProfileStore.open(workspace.profile_path) as store:
            store.clear_file_account_assertion(source)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", change_binding)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert "not saved" in view.status.text() and not view.confirm.isEnabled()
    assert view.reference.text() == "Synthetic school receipt inspected"
    assert view.category.currentData() == "school"
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.row.blockers and view.preview is None
    assert view.route.currentData() == "expense" and view.reason.text() == "Confirmed school-direct use"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    view.close()


def test_bank_destination_posts_only_lender_and_unknown_closes_unsaved(
    qtbot, qapp, tmp_path, monkeypatch, host, journey_artifacts
):
    workspace, source, rows = prepared(tmp_path)
    owner = host(workspace)
    unknown = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(unknown)
    wait_for_jobs(unknown)
    unknown.route.setCurrentIndex(unknown.route.findData("unknown"))
    unknown.reject()
    assert unknown.jobs.commit_count == 0
    view = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    view.assumed_dates.setChecked(True)
    view.route.setCurrentIndex(view.route.findData("funding"))
    assert view.bank.currentData() is None and not view.confirm.isEnabled()
    view.bank.setCurrentIndex(view.bank.findData("bank"))
    view.reason.setText("Confirmed school refund was received in selected checking")
    wait_for_jobs(view)
    assert view.confirm.isEnabled(), view.status.text()
    assert "no bank receipt is posted" in view.effects.text()
    assert len(view.preview.entries) == 1 and view.preview.mode == "funding"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("bank-received-exact-preview", view)

    def inspect_confirmation(parent, title, text, buttons, default):
        prompt = QMessageBox(QMessageBox.Question, title, text, buttons, parent)
        prompt.setDefaultButton(default)
        prompt.show()
        qapp.processEvents()
        assert default == QMessageBox.No and "no bank receipt is posted" in text
        artifacts.capture("bank-received-exact-confirmation", prompt)
        prompt.close()
        prompt.deleteLater()
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", inspect_confirmation)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    assert not view.initial_posting_succeeded
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        entries = store._active_journal_entries()
        assert not any(p.account_id == "bank" for e in entries for p in e.postings)
    landing = LoanDocumentReview(workspace, source, owner)
    qtbot.addWidget(landing)
    wait_for_jobs(landing)
    landing.navigation.reveal_row(rows[0])
    assert "receipt unresolved" in landing.status.text()
    assert landing.transfers_button.isHidden() is False
    assert landing.request_cancel()
    landing.close()
    view.close()


@pytest.mark.parametrize("operation", ["post", "withdraw"])
def test_lost_ack_requires_reconciliation_and_preserves_parent_refresh(qtbot, tmp_path, monkeypatch, host, operation):
    workspace, source, rows = prepared(tmp_path)
    owner = host(workspace)
    view = LoanDisbursementReview(workspace, owner, source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    view.assumed_dates.setChecked(True)
    view.route.setCurrentIndex(view.route.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("school"))
    view.reference.setText("Synthetic inspected school receipt")
    view.reason.setText("Confirmed direct school cost")
    wait_for_jobs(view)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    original = ProfileJobs._finished
    lost = []

    def lose_ack(controller, job):
        if controller is view.jobs and job.key == operation and job.completed and not lost:
            lost.append(True)
            job.error = ProfileCommitUncertain("synthetic committed acknowledgement lost")
        original(controller, job)

    monkeypatch.setattr(ProfileJobs, "_finished", lose_ack)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    if operation == "withdraw":
        assert view._event() is not None
        view.correction.button.setChecked(True)
        view.correction_reason.setText("Correct original destination")
        qtbot.mouseClick(view.withdraw, Qt.LeftButton)
        wait_for_jobs(view)
    assert lost and view.outcome_may_have_changed
    assert "unconfirmed" in view.status.text() and "not saved" not in view.status.text()
    assert not view.confirm.isEnabled() and not view.withdraw.isEnabled()
    assert view.jobs.commit_count == (0 if operation == "post" else 1)
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    assert "history reloaded" in view.status.text()
    assert (view._event() is not None) == (operation == "post")
    assert not view.confirm.isEnabled()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.origination_snapshot().events) == 1
        assert bool(store._active_journal_entries()) == (operation == "post")
    view.close()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_integrated_source_entry_payment_handoff_and_disbursement_unknown(
    qtbot, qapp, tmp_path, monkeypatch, host, journey_artifacts, size
):
    workspace, source, rows = prepared(tmp_path)
    host(workspace)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    window._review_global_source(source, rows[2])
    view = window._review_widget
    assert isinstance(view, LoanDocumentReview)
    wait_for_jobs(view)
    assert view._current().row_id == rows[2]
    window.resize(*size)
    qapp.processEvents()
    assert (window.width(), window.height()) == size, (
        window.minimumSizeHint(),
        view.minimumSizeHint(),
        window.review_tabs.minimumSizeHint(),
        [
            (window.review_tabs.widget(i).minimumSizeHint(), window.review_tabs.widget(i).isVisible())
            for i in range(window.review_tabs.count())
        ],
        [
            (window.pages.widget(i).minimumSizeHint(), window.pages.widget(i).isVisible())
            for i in range(window.pages.count())
        ],
    )
    assert view.action_button.isEnabled() and "Inspect source evidence" in view.action_button.text()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("integrated-capitalization-source", window)
    inspected = []

    def payment(dialog):
        dialog.resize(*size)
        dialog.show()
        wait_for_jobs(dialog)
        assert dialog.bank.currentData() is None
        selected = dialog.components.item(dialog.components.currentRow(), 0)
        assert selected is not None and selected.data(Qt.UserRole) == rows[1]
        assert not dialog.confirm.isEnabled()
        JourneyArtifacts(journey_artifacts, qapp, size).capture("payment-printed-components", dialog)
        inspected.append("payment")
        return 0

    monkeypatch.setattr(LoanPaymentReview, "exec", payment)
    view.navigation.reveal_row(rows[1])
    assert view.action_button.text() == "Resolve loan activity…"
    qtbot.mouseClick(view.exact_button, Qt.LeftButton)
    assert inspected == ["payment"]

    def inspect_source(evidence):
        assert evidence.saved.evidence.source_sha256 == source
        evidence.resize(*size)
        evidence.show()
        qapp.processEvents()
        JourneyArtifacts(journey_artifacts, qapp, size).capture("source-evidence-inspection", evidence)
        inspected.append("source")
        return 0

    monkeypatch.setattr(EvidencePreview, "exec", inspect_source)

    def unknown(dialog):
        wait_for_jobs(dialog)
        assert dialog.row_id == rows[0]
        dialog.route.setCurrentIndex(dialog.route.findData("unknown"))
        assert dialog.preview is None and not dialog.confirm.isEnabled()
        dialog._open_source()
        assert dialog.route.currentData() == "unknown" and dialog.preview is None
        inspected.append("disbursement")
        return 0

    monkeypatch.setattr(LoanDisbursementReview, "exec", unknown)
    view.navigation.reveal_row(rows[0])
    qtbot.mouseClick(view.exact_button, Qt.LeftButton)
    assert inspected == ["payment", "source", "disbursement"]
    assert view._current().row_id == rows[0]
    assert (window.width(), window.height()) == size
    JourneyArtifacts(journey_artifacts, qapp, size).capture("integrated-disbursement-source", window)
    for page in (window.ACCOUNTS, window.REVIEW, window.DOCUMENTS, window.REVIEW):
        window.navigation.setCurrentRow(page)
        qapp.processEvents()
        active = window.pages.currentWidget()
        assert active.sizePolicy().verticalPolicy() == window._page_vertical_policies[active]
        assert active.height() >= active.minimumSizeHint().height()
    window.review_tabs.setCurrentIndex(1)
    window.resize(*size)
    qapp.processEvents()
    assert (window.width(), window.height()) == size
    assert view._current().row_id == rows[0]
    assert window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(window)


def test_long_history_scrolls_named_destinations_references_and_withdrawal_reasons(
    qtbot, qapp, tmp_path, host, journey_artifacts
):
    workspace, source, rows = prepared(tmp_path)
    preferences = Preferences(allow_assumed_posting_dates=True)
    with ProfileStore.open(workspace.profile_path) as store:
        for index in range(6):
            snapshot = store.origination_snapshot(source_sha256=source)
            preview = store.preview_loan_disbursement_expense(
                rows[0],
                "school",
                f"Inspected school term {index} receipt " + "supporting evidence " * 16,
                preferences=preferences,
                expected_basis_sha256=snapshot.basis_sha256,
                reason=f"Reviewed school costs {index}. " + "Review note " * 25,
            )
            event = store.post_loan_origination(preview)
            store.withdraw_loan_origination(
                event.event_id,
                expected_version=event.version,
                reason=f"Withdrawal correction {index}. " + "New evidence " * 24,
            )
    view = LoanDisbursementReview(workspace, host(workspace), source_sha256=source, focus_row_id=rows[0])
    qtbot.addWidget(view)
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    view.correction.button.setChecked(True)
    qapp.processEvents()
    assert view.size().width() == 900 and view.size().height() == 672
    text = view.history.toPlainText()
    assert "Education: reviewed school costs" in text
    assert "Supporting reference: Inspected school term 5" in text
    assert "Accounting date 2026-09-01 (assumed" in text
    assert "Withdrawal reason: Withdrawal correction 5" in text
    assert not view.correction_form.labelForField(view.correction_reason).isVisible()
    assert view.history.verticalScrollBar().maximum() > 0
    activate(qtbot, view)
    qtbot.mouseClick(view.history.viewport(), Qt.LeftButton)
    assert view.history.hasFocus()
    qtbot.keyClick(view.history, Qt.Key_End, Qt.ControlModifier)
    scroll = view.history.verticalScrollBar()
    assert scroll.value() >= scroll.maximum() - scroll.pageStep()
    JourneyArtifacts(journey_artifacts, qapp, (900, 672)).capture("long-withdrawn-history-scroll", view)
    view.close()


def test_quantified_capitalization_is_unsupported_without_claiming_zero(qtbot, tmp_path, host):
    workspace, source, rows = prepared(tmp_path, capitalization=True)
    view = LoanDocumentReview(workspace, source, host(workspace))
    qtbot.addWidget(view)
    wait_for_jobs(view)
    view.navigation.reveal_row(rows[2])
    assert view.action_button.isEnabled() and "Inspect source evidence" in view.action_button.text()
    assert "no quantified" not in view.status.text()
    assert "outside the supported" in view.status.text()
    assert "$10.00" in view.components.text()
    assert view.request_cancel()
    view.close()


def test_school_direct_saved_category_and_loan_activity_action(qtbot, tmp_path, host):
    workspace, source, rows = prepared(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        snapshot = store.origination_snapshot(source_sha256=source)
        preview = store.preview_loan_disbursement_expense(
            rows[0],
            "school",
            "Inspected school statement",
            preferences=Preferences(allow_assumed_posting_dates=True),
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Confirmed school-direct costs",
        )
        store.post_loan_origination(preview)
    view = GlobalReview(workspace, host(workspace))
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    view.state.setCurrentIndex(view.state.findData("all"))
    view.saved_category.setCurrentIndex(view.saved_category.findData("school"))
    wait_for_jobs(view)
    assert [item.row_id for item in view._visible_items()] == [rows[0]]
    item = view._items[rows[0]]
    choice = view.model.choice_text(item)
    assert "Expense" in choice and "Education: reviewed school costs" in choice and "Reviewed elsewhere" in choice
    view.table.selectAll()
    assert view.source_button.text() == "Review loan activity…"
    assert not view._capabilities[rows[0]].can_classify
    assert view.shutdown()
    view.close()


def test_landing_refreshes_a_committed_disbursement_when_ack_is_lost_before_close(qtbot, tmp_path, monkeypatch, host):
    workspace, source, rows = prepared(tmp_path)
    landing = LoanDocumentReview(workspace, source, host(workspace))
    qtbot.addWidget(landing)
    landing.setWindowFlag(Qt.Window)
    landing.show()
    wait_for_jobs(landing)
    landing.navigation.reveal_row(rows[0])
    original = ProfileJobs._finished

    def lose_ack(controller, job):
        if job.key == "post" and job.completed:
            job.error = ProfileCommitUncertain("synthetic saved acknowledgement lost")
        original(controller, job)

    monkeypatch.setattr(ProfileJobs, "_finished", lose_ack)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)

    def post_and_close(dialog):
        dialog.show()
        wait_for_jobs(dialog)
        dialog.assumed_dates.setChecked(True)
        dialog.route.setCurrentIndex(dialog.route.findData("expense"))
        dialog.category.setCurrentIndex(dialog.category.findData("school"))
        dialog.reference.setText("Inspected synthetic school receipt")
        dialog.reason.setText("Confirmed direct school use")
        wait_for_jobs(dialog)
        qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
        wait_for_jobs(dialog)
        assert dialog.jobs.commit_count == 0 and dialog.outcome_may_have_changed
        assert "unconfirmed" in dialog.status.text()
        dialog.reject()
        return 0

    monkeypatch.setattr(LoanDisbursementReview, "exec", post_and_close)
    changed = []
    landing.changed.connect(lambda: changed.append(True))
    qtbot.mouseClick(landing.exact_button, Qt.LeftButton)
    wait_for_jobs(landing)
    assert changed == [True]
    assert rows[0] in landing.origination_events
    assert "Posted as a school-direct expense" in landing.status.text()
    assert not landing.transfers_button.isVisible()
    assert landing.request_cancel()
    landing.close()
