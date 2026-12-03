"""Loan source review exposes printed components without implying a posting."""

import pytest
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.loan_history_lines import parse_loan_history
from parsetrail.core.preferences import save_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt

from devtools.parser_engine_pilot import test_loan_history_lines as capital
from devtools.parser_engine_pilot import test_wells_loan_lines as wells

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_loan_payments import PREFERENCES, _post, _profile


@pytest.mark.parametrize("bank", [False, True], ids=["bank-not-imported", "bank-already-imported"])
def test_loan_landing_uses_one_coherent_read_without_claiming_unsearched_funding_is_missing(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, bank
):
    from .test_loan_setup import setup_profile

    path = tmp_path / "coherent-loan.db"
    source, _ = setup_profile(path, bank=bank)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    original = ProfileStore.loan_document_snapshot
    results = []

    def read(store, preferences, *, source_sha256, cancelled=None):
        result = original(store, preferences, source_sha256=source_sha256, cancelled=cancelled)
        results.append(result)
        return result

    monkeypatch.setattr(ProfileStore, "loan_document_snapshot", read)
    before = path.read_bytes()
    view = LoanDocumentReview(workspace, source)
    qtbot.addWidget(view)
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    assert len(results) == 1
    result = results[0]
    assert view.snapshot is result.loan and view.resolution_states == dict(result.resolution_states)
    assert (
        not result.loan.candidates_prepared
        and not result.origination.candidates_prepared
        and not result.setup.candidates_prepared
    )
    assert view.setup_card.isVisible() and view.setup_action.isEnabled() and not view.rows
    assert "Funding review pending" in view.setup_facts.text()
    assert "Waiting for funding evidence" not in view.setup_facts.text()
    assert "initial borrowing not posted" in view.setup_facts.text()
    assert path.read_bytes() == before
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("coherent-loan-source-with-unsearched-funding", view)
    assert view.request_cancel()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_printed_components_and_exact_source_handoff_without_date_permission(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    path = tmp_path / "loan.db"
    _bank, rows = _profile(path)
    workspace = Workspace.open(
        path,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    source = decode_source_allocation(rows[0]).source_sha256
    before = path.read_bytes()
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window._review_report_source(source, rows[0])
    view = window._review_widget
    assert isinstance(view, LoanDocumentReview)
    wait_for_jobs(view)
    assert view._current().row_id == rows[0]
    assert view.table.rowCount() == 1
    assert "220.00" in view.components.text() and "200.00" in view.components.text()
    assert "20.00" in view.components.text() and "Components match total" in view.components.text()
    assert "assumed" in view.status.text() and view.action_button.isEnabled()
    assert not workspace.preferences().allow_assumed_posting_dates
    assert not view.has_unsaved_draft
    JourneyArtifacts(journey_artifacts, qapp, size).capture("loan-components", window)

    inspected = []

    def inspect(dialog):
        wait_for_jobs(dialog)
        assert len(dialog.rows) == 1 and dialog.rows[0].row_id == rows[0]
        assert dialog.components.currentRow() == 0
        assert dialog._focused_payment
        assert dialog.components.item(0, 0).checkState() == Qt.Unchecked
        assert dialog.bank.currentData() is None and not dialog.confirm.isEnabled()
        assert dialog.reason.text() == "Initial Review"
        inspected.append(True)
        return 0

    monkeypatch.setattr(LoanPaymentReview, "exec", inspect)
    qtbot.mouseClick(view.action_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert inspected == [True] and path.read_bytes() == before
    evidence_opened = []

    def inspect_evidence(dialog):
        assert dialog.saved.evidence.source_sha256 == source
        evidence_opened.append(True)
        return 0

    monkeypatch.setattr(EvidencePreview, "exec", inspect_evidence)
    qtbot.mouseClick(view.source_button, Qt.LeftButton)
    assert evidence_opened == [True] and path.read_bytes() == before
    assert view.request_cancel()
    window.close()


def test_missing_equal_bank_outflow_explains_waiting_without_hiding_components(qtbot, tmp_path):
    path = tmp_path / "waiting.db"
    _, rows = _profile(path, amount=12345)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    source = decode_source_allocation(rows[0]).source_sha256
    view = LoanDocumentReview(workspace, source)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    assert "paying account can be resolved later" in view.status.text()
    assert "Components match total" in view.components.text()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.loan_history() == () and store._active_journal_entries() == ()
    assert view.request_cancel()


def test_source_history_retains_whole_event_siblings_and_excludes_other_sources(qtbot, tmp_path):
    path = tmp_path / "history.db"
    bank, rows = _profile(
        path, amount=2100, evidence=wells.parse(), definition=wells.DEFINITION, raw=b"%PDF-synthetic-loan"
    )
    evidence = parse_loan_history(capital.DEFINITION, capital.lines())
    with ProfileStore.open(path) as store:
        event = _post(store, bank, rows)
        source = event.manifest.components[0].source_sha256
        store.import_source(b"%PDF-synthetic", capital.DEFINITION, evidence, suffix=".pdf")
        section = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "loan")
    prefs = tmp_path / "prefs.json"
    save_preferences(isolated_preferences(prefs), PREFERENCES)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(prefs)
    )
    before = path.read_bytes()
    view = LoanPaymentReview(workspace, source_sha256=source, event_id=event.event_id)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    checked = {
        view.components.item(i, 0).data(Qt.UserRole)
        for i in range(view.components.rowCount())
        if view.components.item(i, 0).checkState() == Qt.Checked
    }
    assert checked == set(rows) and len(checked) == 2
    assert not view.reason.text()
    service = view.jobs.service
    view.close()
    qtbot.waitUntil(lambda: service.close(timeout=0))
    other = LoanPaymentReview(workspace, source_sha256=evidence.source_sha256, event_id=event.event_id)
    qtbot.addWidget(other)
    wait_for_jobs(other)
    assert other.mode.findData(event.event_id) == -1 and other.selected_event is None
    assert other.bank.currentData() is None and not other.confirm.isEnabled()
    assert other.reason.text() == "Initial Review" and path.read_bytes() == before
    other.close()
