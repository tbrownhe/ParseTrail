"""Local loan task guidance preserves financial authority and exact selections."""

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QMessageBox, QWidget
from shiboken6 import isValid

from devtools.parser_engine_pilot import test_wells_loan_lines as wells

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, choose_combo
from .scoped_preferences_helpers import isolated_preferences
from .test_account_bindings import DEFINITION
from .test_document_browser import wait_for_inventory
from .test_loan_payments import _post, _profile


def prepared(tmp_path, *, posted=False):
    raw = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        b"Date,Description,Principal,Interest,Fees,Total,\n"
        b"09/01/2026,Payment,-$80.00,-$20.00,$0.00,-$100.00,\n"
        b"09/02/2026,Payment,-$40.00,-$10.00,$0.00,-$50.00,\n"
        b"09/03/2026,Disbursement,$2500.00,$0.00,$0.00,$2500.00,\n"
        b"09/04/2026,Capitalized Interest,$0.00,$0.00,$0.00,$0.00,\n"
        b"09/05/2026,Adjustment,$1.00,$0.00,$0.00,$1.00,\n"
    )
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    path = tmp_path / "guidance.db"
    rows = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows)
    with ProfileStore.create(path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(
            store,
            FinancialAccount(
                "loan",
                "Synthetic education loan principal",
                "liability",
                "mohela",
                tracking_scope="principal_component",
                product_type="loan",
            ),
        )
        store.assert_file_account(evidence.source_sha256, "loan")
        if posted:
            _post(store, None, (rows[0],))
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    return workspace, evidence.source_sha256, rows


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


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_hub_counts_kind_filter_and_next_visible_unreviewed(
    qtbot, qapp, tmp_path, profile_host, journey_artifacts, size
):
    workspace, source, rows = prepared(tmp_path, posted=True)
    profile_host(workspace)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    window._review_global_source(source, rows[0])
    view = window._review_widget
    wait_for_jobs(view)
    window.resize(*size)
    assert (window.width(), window.height()) == size
    assert view.explanation.text() == "5 source rows · 4 unreviewed · 1 posted"
    assert [view.kind_filter.itemText(i) for i in range(5)] == [
        "All activity (5)",
        "Payments (2)",
        "Disbursements (1)",
        "Capitalization (1)",
        "Other (1)",
    ]
    assert view.action_button.text() == "Resolve loan activity…" and view.exact_button.isEnabled()
    before = workspace.profile_path.read_bytes()
    choose_combo(qtbot, view.kind_filter, "payment")
    view.table.sortItems(2, Qt.DescendingOrder)
    assert view._current().row_id == rows[0]
    qtbot.mouseClick(view.next_unreviewed, Qt.LeftButton)
    assert view._current().row_id == rows[1]
    qtbot.mouseClick(view.next_unreviewed, Qt.LeftButton)
    assert view._current().row_id == rows[1]
    assert view.action_button.text() == "Resolve loan activity…"
    assert [view._row_at(i).row_id for i in range(view.table.rowCount()) if not view.table.isRowHidden(i)] == [
        rows[1],
        rows[0],
    ]
    view.refresh()
    wait_for_jobs(view)
    assert view.kind_filter.currentData() == "payment" and view._current().row_id == rows[1]
    JourneyArtifacts(journey_artifacts, qapp, size).capture("guided-payment-source-hub", window)
    choose_combo(qtbot, view.kind_filter, "capitalization")
    assert view._current().row_id == rows[3] and view.action_button.isEnabled()
    assert "Inspect source evidence" in view.action_button.text()
    assert "Unreviewed" in view.status.text()
    assert view.next_unreviewed.isEnabled()
    view.navigation.reveal_row(rows[0])
    assert view.kind_filter.currentData() is None and view._current().row_id == rows[0]
    assert workspace.profile_path.read_bytes() == before
    assert window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(window)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_focused_payment_explicit_date_permission_exact_selection_and_cancel(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    workspace, source, rows = prepared(tmp_path)
    owner = profile_host(workspace)
    view = LoanPaymentReview(workspace, owner, source_sha256=source, focus_row_id=rows[1], focused_payment=True)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert [row.row_id for row in view.rows] == [rows[1]]
    assert view._component_ids() == () and not view.confirm.isEnabled()
    assert not view.assumed_dates.isChecked() and not workspace.preferences().allow_assumed_posting_dates
    assert "Selected payment" in view.focused_context.text()
    assert "$40.00" in view.focused_context.text() and "$10.00" in view.focused_context.text()
    assert "-$50.00" in view.focused_context.text()
    assert view.mode.isHidden()
    view.assumed_dates.setChecked(True)
    wait_for_jobs(view)
    assert view._component_ids() == (rows[1],)
    assert view.bank.currentData() is None and view.confirm.isEnabled()
    assert (view.width(), view.height()) == size
    JourneyArtifacts(journey_artifacts, qapp, size).capture("focused-selected-payment-ready", view)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.No)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    assert view._component_ids() == (rows[1],) and not view.initial_posting_succeeded
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.loan_history() and not store._active_journal_entries()
    view.close()
    generic = LoanPaymentReview(workspace, owner, source_sha256=source, focus_row_id=rows[1])
    qtbot.addWidget(generic)
    wait_for_jobs(generic)
    assert len(generic.rows) == 5 and generic._component_ids() == ()
    generic.close()


def test_hub_only_opens_task_explicitly_and_preserves_posted_selection(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, source, rows = prepared(tmp_path)
    view = LoanDocumentReview(workspace, source, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    view.navigation.reveal_row(rows[1])
    opened = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)

    def post_selected(dialog):
        assert dialog._focused_payment and dialog._focus_row_id == rows[1]
        dialog.show()
        wait_for_jobs(dialog)
        dialog.assumed_dates.setChecked(True)
        wait_for_jobs(dialog)
        assert dialog._component_ids() == (rows[1],)
        qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
        wait_for_jobs(dialog)
        assert dialog.selected_event is not None
        opened.append(True)
        return 0

    monkeypatch.setattr(LoanPaymentReview, "exec", post_selected)
    assert opened == []
    assert view.action_button.text() == "Resolve loan activity…"
    qtbot.mouseClick(view.exact_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert opened == [True] and view._current().row_id == rows[1]
    assert view.explanation.text() == "5 source rows · 4 unreviewed · 1 posted"
    assert view.action_button.text() == "Resolve loan activity…" and view.transfers_button.isVisible()
    qtbot.mouseClick(view.next_unreviewed, Qt.LeftButton)
    assert view._current().row_id == rows[2]
    assert view.request_cancel()
    view.close()


def test_focused_saved_payment_keeps_every_correction_sibling(qtbot, tmp_path, profile_host):
    path = tmp_path / "siblings.db"
    bank, rows = _profile(
        path, amount=2100, evidence=wells.parse(), definition=wells.DEFINITION, raw=b"%PDF-synthetic-loan"
    )
    with ProfileStore.open(path) as store:
        event = _post(store, bank, rows)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = LoanPaymentReview(
        workspace,
        profile_host(workspace),
        source_sha256=event.manifest.components[0].source_sha256,
        focus_row_id=rows[0],
        event_id=event.event_id,
        focused_payment=True,
    )
    qtbot.addWidget(view)
    wait_for_jobs(view)
    assert set(view._component_ids()) == set(rows) and len(view.rows) == 2
    assert "2 source rows" in view.focused_context.text()
    assert not view.reason.text() and not view.confirm.isEnabled()
    assert not view.mode.isHidden()
    view.close()
    hub = LoanDocumentReview(workspace, event.manifest.components[0].source_sha256, profile_host(workspace))
    qtbot.addWidget(hub)
    wait_for_jobs(hub)
    assert hub.explanation.text() == "2 source rows · 0 unreviewed · 2 posted"
    assert not hub.next_unreviewed.isEnabled()
    assert hub.request_cancel()
    hub.close()


def test_wells_hub_preserves_multirow_payment_selection(qtbot, tmp_path, monkeypatch, profile_host):
    path = tmp_path / "wells-guidance.db"
    _bank, rows = _profile(
        path, amount=2100, evidence=wells.parse(), definition=wells.DEFINITION, raw=b"%PDF-synthetic-loan"
    )
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    from parsetrail.core.evidence_reference import decode_source_allocation

    hub = LoanDocumentReview(workspace, decode_source_allocation(rows[0]).source_sha256, profile_host(workspace))
    qtbot.addWidget(hub)
    hub.setWindowFlag(Qt.Window)
    hub.show()
    wait_for_jobs(hub)
    hub.navigation.reveal_row(rows[0])
    opened = []

    def inspect(dialog):
        wait_for_jobs(dialog)
        assert not dialog._focused_payment
        assert {row.row_id for row in dialog.rows} == set(rows)
        assert not dialog.mode.isHidden()
        opened.append(True)
        return 0

    monkeypatch.setattr(LoanPaymentReview, "exec", inspect)
    qtbot.mouseClick(hub.action_button, Qt.LeftButton)
    assert opened == [True]
    assert hub.request_cancel()
    hub.close()


def test_unsupported_inspection_leaves_row_and_counts_unreviewed(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, source, rows = prepared(tmp_path)
    view = LoanDocumentReview(workspace, source, profile_host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.show()
    wait_for_jobs(view)
    inspected = []

    def inspect(dialog):
        assert dialog.saved.evidence.source_sha256 == source
        inspected.append(True)
        return 0

    monkeypatch.setattr(EvidencePreview, "exec", inspect)
    for row_id in rows[3:]:
        view.navigation.reveal_row(row_id)
        qtbot.mouseClick(view.action_button, Qt.LeftButton)
        assert view._current().row_id == row_id
    assert inspected == [True, True]
    assert view.explanation.text() == "5 source rows · 5 unreviewed · 0 posted"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.loan_history() and not store._active_journal_entries()
    assert view.request_cancel()
    view.close()


def test_focused_initial_selection_never_overrides_explicit_deselection(qtbot, tmp_path, profile_host):
    workspace, source, rows = prepared(tmp_path)
    view = LoanPaymentReview(
        workspace, profile_host(workspace), source_sha256=source, focus_row_id=rows[1], focused_payment=True
    )
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert view._focused_initial_selection_pending and not view._component_ids()
    view.refresh()
    wait_for_jobs(view)
    assert view._focused_initial_selection_pending and not view._component_ids()
    view.assumed_dates.setChecked(True)
    wait_for_jobs(view)
    assert not view._focused_initial_selection_pending and view._component_ids() == (rows[1],)
    view.components.item(0, 0).setCheckState(Qt.Unchecked)
    wait_for_jobs(view)
    for action in (
        view.refresh,
        lambda: view.assumed_dates.setChecked(False),
        lambda: view.assumed_dates.setChecked(True),
        view.refresh,
    ):
        action()
        wait_for_jobs(view)
        assert not view._component_ids() and not view.confirm.isEnabled()
    view.components.item(0, 0).setCheckState(Qt.Checked)
    wait_for_jobs(view)
    view.refresh()
    wait_for_jobs(view)
    assert view._component_ids() == (rows[1],)
    view.close()


@pytest.mark.parametrize("operation", ["post", "replace", "withdraw"])
def test_uncertain_payment_write_locks_until_bounded_history_reconciliation(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, operation, journey_artifacts
):
    path = tmp_path / "uncertain-payment.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        event = _post(store, None, rows) if operation != "post" else None
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    from parsetrail.core.evidence_reference import decode_source_allocation

    source = decode_source_allocation(rows[0]).source_sha256
    view = LoanPaymentReview(
        workspace,
        profile_host(workspace),
        source_sha256=source,
        focus_row_id=rows[0],
        focused_payment=True,
        event_id=event.event_id if event else None,
    )
    qtbot.addWidget(view)
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    if operation != "withdraw":
        view.assumed_dates.setChecked(True)
        wait_for_jobs(view)
    if operation == "replace":
        view.bank.setCurrentIndex(view.bank.findData(bank))
        wait_for_jobs(view)
        view.reason.setText("Fresh whole-payment bank-evidence correction")
    elif operation == "withdraw":
        view.reason.setText("Withdraw the entire saved payment after review")
    original = ProfileJobs._finished
    lost = []
    write_key = "withdraw" if operation == "withdraw" else "post"

    def lose_ack(controller, job):
        if controller is view.jobs and job.key[0] == write_key and job.completed and not lost:
            lost.append(True)
            job.error = ProfileCommitUncertain("synthetic committed acknowledgement lost")
        original(controller, job)

    monkeypatch.setattr(ProfileJobs, "_finished", lose_ack)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    qtbot.mouseClick(view.withdraw if operation == "withdraw" else view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert lost and view.outcome_may_have_changed and view.jobs.commit_count == 0
    assert "unconfirmed" in view.status.text() and "not recorded" not in view.status.text()
    assert not view.confirm.isEnabled() and not view.withdraw.isEnabled() and not view.resolve_button.isEnabled()
    assert not view.components.isEnabled() and not view.assumed_dates.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture(f"{operation}-outcome-unconfirmed", view)
    requests = []
    original_submit = view.jobs.submit

    def submit(key, command, **kwargs):
        requests.append((key, kwargs.get("write", False)))
        return original_submit(key, command, **kwargs)

    monkeypatch.setattr(view.jobs, "submit", submit)
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    assert view._unconfirmed is None and view.jobs.commit_count == 0
    assert "history reloaded" in view.status.text()
    assert view.selected_event is not None
    assert view.selected_event.status == ("cancelled" if operation == "withdraw" else "active")
    assert not view.confirm.isEnabled() and not view.withdraw.isEnabled()
    assert (view.width(), view.height()) == (900, 672)
    artifacts.capture(f"{operation}-history-reconciled", view)
    assert 1 <= len(requests) <= 2 and all(key[0] == "snapshot" and not write for key, write in requests)
    with ProfileStore.open(path, read_only=True) as store:
        assert len(store.loan_history()) == (2 if operation == "replace" else 1)
        assert len(store._active_journal_entries()) == (
            0 if operation == "withdraw" else 2 if operation == "replace" else 1
        )
    view.close()


def test_uncertain_without_commit_and_failed_reconciliation_never_claim_failure_or_retry(
    qtbot, tmp_path, monkeypatch, profile_host
):
    workspace, source, rows = prepared(tmp_path)
    view = LoanPaymentReview(
        workspace, profile_host(workspace), source_sha256=source, focus_row_id=rows[1], focused_payment=True
    )
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    view.assumed_dates.setChecked(True)
    wait_for_jobs(view)

    def unconfirmed(*_args, **_kwargs):
        raise ProfileCommitUncertain("synthetic uncertain operation before durable write")

    monkeypatch.setattr(ProfileStore, "post_reviewed_loan_payment", unconfirmed)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert "unconfirmed" in view.status.text() and view.outcome_may_have_changed
    original = ProfileStore.loan_review_snapshot

    def unavailable(*_args, **_kwargs):
        raise OSError("synthetic history temporarily unavailable")

    monkeypatch.setattr(ProfileStore, "loan_review_snapshot", unavailable)
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    assert view._unconfirmed is not None and not view.confirm.isEnabled()
    assert "unconfirmed" in view.status.text() and "not recorded" not in view.status.text()
    monkeypatch.setattr(ProfileStore, "loan_review_snapshot", original)
    qtbot.mouseClick(view.reload, Qt.LeftButton)
    wait_for_jobs(view)
    assert view._unconfirmed is None
    assert "No matching payment event" in view.status.text()
    assert not view._component_ids() and not view.confirm.isEnabled()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.loan_history() and not store._active_journal_entries()
    view.close()


def test_hub_refreshes_when_payment_ack_is_lost_and_dialog_closes_before_reload(
    qtbot, tmp_path, monkeypatch, profile_host
):
    workspace, source, rows = prepared(tmp_path)
    hub = LoanDocumentReview(workspace, source, profile_host(workspace))
    qtbot.addWidget(hub)
    hub.setWindowFlag(Qt.Window)
    hub.show()
    wait_for_jobs(hub)
    hub.navigation.reveal_row(rows[1])
    original = ProfileJobs._finished

    def lose_ack(controller, job):
        if job.key[0] == "post" and job.completed:
            job.error = ProfileCommitUncertain("synthetic saved acknowledgement lost")
        original(controller, job)

    monkeypatch.setattr(ProfileJobs, "_finished", lose_ack)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)

    def post_then_close(dialog):
        dialog.show()
        wait_for_jobs(dialog)
        dialog.assumed_dates.setChecked(True)
        wait_for_jobs(dialog)
        qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
        wait_for_jobs(dialog)
        assert dialog.outcome_may_have_changed and dialog.jobs.commit_count == 0
        assert not dialog.initial_posting_succeeded
        dialog.reject()
        return 0

    monkeypatch.setattr(LoanPaymentReview, "exec", post_then_close)
    changed = []
    hub.changed.connect(lambda: changed.append(True))
    assert hub.action_button.text() == "Resolve loan activity…"
    qtbot.mouseClick(hub.exact_button, Qt.LeftButton)
    wait_for_jobs(hub)
    assert changed == [True]
    assert hub._event(hub._current()) is not None
    assert hub.explanation.text() == "5 source rows · 4 unreviewed · 1 posted"
    assert hub._current().row_id == rows[1]
    assert hub.request_cancel()
    hub.close()
