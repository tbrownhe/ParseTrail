"""Actual actor-backed zero acknowledgment, pending parity and reopening."""

import pytest
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_notice_review import LoanNoticeReview
from parsetrail.gui.profile_jobs import ProfileJobs
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_loan_activity_resolution import prepared


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_native_acknowledge_batch_inspect_reopen_and_pending_parity(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, rows, _banks = prepared(
        tmp_path, kind="capitalized interest", loans=(("01/15/2026", 0, 0, 0), ("01/16/2026", 0, 0, 0))
    )
    source = decode_source_allocation(rows[0]).source_sha256
    hub = LoanDocumentReview(workspace, source)
    qtbot.addWidget(hub)
    hub.resize(*size)
    hub.show()
    wait_for_jobs(hub)
    assert "2 unreviewed" in hub.explanation.text() and "Acknowledge zero activity" in hub.action_button.text()
    assert all(
        hub.table.item(index, 3).text() == "Reported zero · needs review" for index in range(hub.table.rowCount())
    )
    dialog = LoanNoticeReview(workspace, source, rows[0], hub)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.selected == {rows[0]} and dialog.acknowledge.isEnabled()
    assert dialog.table.rowCount() == 2
    assert "source currency undeclared" in dialog.scope.text()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("zero-source-needs-review", hub)
    artifacts.capture("zero-notice-explicit-selection", dialog)
    dialog.reason.clear()
    assert not dialog.acknowledge.isEnabled() and dialog.reason.property("formState") == "required"
    dialog.reason.setText("Source reports zero; prior-servicer capitalization remains disputed")
    dialog.select_pending.click()
    assert dialog.selected == set(rows) and "2 zero records" in dialog.acknowledge.text()
    dialog.acknowledge.click()
    wait_for_jobs(dialog)
    assert "2 acknowledged" in dialog.scope.text()
    assert not dialog.acknowledge.isEnabled() and dialog.reopen.isEnabled()
    assert "No posting" in dialog.status.text()
    artifacts.capture("zero-notices-acknowledged-no-posting", dialog)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        frame = store.profile_review_snapshot(preferences=workspace.preferences())
        assert all(not row.pending and row.notice_review is not None for row in frame.rows if row.row_id in rows)
        assert not store._active_journal_entries() and not store._active_consumed()
    dialog.clear_selection.click()
    item = dialog.table.item(0, 0)
    item.setCheckState(Qt.Checked)
    reopened = item.data(Qt.UserRole)
    dialog.reason.setText("Reopen when prior-servicer paper statements are available")
    dialog.reopen.click()
    wait_for_jobs(dialog)
    dialog.table.selectRow(0)
    assert "Reopened" in dialog.history.toPlainText() and "disputed" in dialog.history.toPlainText()
    assert "1 acknowledged" in dialog.scope.text()
    artifacts.capture("zero-notice-reopened-history", dialog)
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(dialog)
    hub.refresh()
    wait_for_jobs(hub)
    assert "1 unreviewed" in hub.explanation.text() and "0 posted" in hub.explanation.text()
    assert "1 acknowledged without posting" in hub.explanation.text()
    hub._next_unreviewed()
    assert hub._current().row_id == reopened
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        store.audit_profile()
        assert len(store.loan_notice_history()) == 3
    assert hub.request_cancel()
    hub.close()


def test_cancel_and_refresh_never_acknowledge_or_select_new_rows(qtbot, tmp_path):
    workspace, rows, _banks = prepared(
        tmp_path, kind="capitalized interest", loans=(("01/15/2026", 0, 0, 0), ("01/16/2026", 0, 0, 0))
    )
    source = decode_source_allocation(rows[0]).source_sha256
    dialog = LoanNoticeReview(workspace, source, rows[0])
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.selected == {rows[0]}
    dialog.clear_selection.click()
    dialog.refresh()
    wait_for_jobs(dialog)
    assert not dialog.selected and not dialog.acknowledge.isEnabled()
    dialog.reject()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.loan_notice_history() and not store._active_journal_entries()


@pytest.mark.parametrize("committed", [False, True])
def test_uncertain_acknowledgment_reconciles_without_replay(qtbot, tmp_path, monkeypatch, committed):
    workspace, (row,), _banks = prepared(tmp_path, kind="capitalized interest", loans=(("01/15/2026", 0, 0, 0),))
    source = decode_source_allocation(row).source_sha256
    dialog = LoanNoticeReview(workspace, source, row)
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    original = ProfileJobs._finished
    lost = []

    def lost_ack(controller, job):
        if controller is dialog.jobs and job.key == "write" and job.completed and not lost:
            lost.append(True)
            job.error = ProfileCommitUncertain("synthetic lost acknowledgment")
        original(controller, job)

    def refuse(*_args, **_kwargs):
        raise ProfileCommitUncertain("synthetic uncertain before write")

    if committed:
        monkeypatch.setattr(ProfileJobs, "_finished", lost_ack)
    else:
        monkeypatch.setattr(ProfileStore, "write_loan_notice_reviews", refuse)
    dialog.acknowledge.click()
    wait_for_jobs(dialog)
    assert dialog._unconfirmed and not dialog.acknowledge.isEnabled() and not dialog.reopen.isEnabled()
    assert "unconfirmed" in dialog.status.text()
    dialog.reload.click()
    wait_for_jobs(dialog)
    assert not dialog._unconfirmed and dialog.selected == {row}
    assert ("outcome verified" in dialog.status.text()) == committed
    assert ("outcome was not found" in dialog.status.text()) != committed
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.loan_notice_history()) == (1 if committed else 0)
        assert not store._active_journal_entries() and not store._active_consumed()
    dialog.close()


def test_failed_snapshot_preserves_choices_and_disables_mutation(qtbot, tmp_path, monkeypatch):
    workspace, (row,), _banks = prepared(tmp_path, kind="capitalized interest", loans=(("01/15/2026", 0, 0, 0),))
    dialog = LoanNoticeReview(workspace, decode_source_allocation(row).source_sha256, row)
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)

    def refuse(*_args, **_kwargs):
        raise ValueError("synthetic snapshot refusal")

    monkeypatch.setattr(ProfileStore, "loan_document_snapshot", refuse)
    dialog.reload.click()
    wait_for_jobs(dialog)
    assert dialog.selected == {row} and dialog.snapshot is None
    assert not dialog.acknowledge.isEnabled() and not dialog.reopen.isEnabled()
    assert "could not be verified" in dialog.status.text()
    dialog.close()
