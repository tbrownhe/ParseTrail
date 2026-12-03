"""Relationship resolution uses posted sides without creating another payment."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core import transfer_date_index
from parsetrail.core.preferences import save_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.report_drilldown import ReviewedEntryDrilldown
from parsetrail.gui.transfer_resolution_dialogs import TransferChangeManifest, TransferGroupReview
from parsetrail.gui.transfer_workspace import TransferWorkspace
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_loan_payments import PREFERENCES, _post, _profile


def prepared(tmp_path, *, posted_bank):
    path = tmp_path / "resolution.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        loan = _post(store, None, rows)
        if posted_bank:
            snapshot = store.resolution_snapshot(preferences=PREFERENCES)
            store.post_unresolved_transfer(
                bank,
                preferences=PREFERENCES,
                expected_basis_sha256=snapshot.basis_sha256,
                reason="Bank transfer reviewed",
            )
    prefs = tmp_path / "prefs.json"
    save_preferences(isolated_preferences(prefs), PREFERENCES)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(prefs)
    )
    return workspace, loan, bank


def include_ready(view):
    assert not view._included_pairs
    for row in range(view.ready_table.rowCount()):
        view.ready_table.item(row, 0).setCheckState(Qt.Checked)


def stage_manual_group(qtbot, view, *, mutate=None):
    view.tabs.setCurrentIndex(1)
    assert view.group_table.rowCount() == 1
    modals = ModalSteps(qtbot)

    def stage(dialog):
        assert "unreviewed source, manual choice" in dialog.alternative_table.item(0, 3).text()
        dialog.alternative_table.item(0, 0).setCheckState(Qt.Checked)
        if mutate is not None:
            mutate()
        dialog.stage_button.click()

    modals.arm((TransferGroupReview, stage))
    view.group_button.click()
    modals.finish()


def accept_changes(dialog):
    dialog.confirm_button.click()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_two_posted_sides_match_link_only_and_withdraw_without_new_money(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=True)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert view.ready_table.rowCount() == 1 and not view.batch_button.isEnabled()
    include_ready(view)
    assert view.batch_button.isEnabled()
    view.ready_table.selectRow(0)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-two-posted-sides", view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        count = store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    modals = ModalSteps(qtbot)
    modals.arm(
        (
            TransferChangeManifest,
            lambda dialog: qtbot.mouseClick(
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton
            ),
        )
    )
    qtbot.mouseClick(view.batch_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert len(view._included_pairs) == 1

    def accept(dialog):
        qtbot.mouseClick(dialog.confirm_button, Qt.LeftButton)

    from threading import Event

    started, release = Event(), Event()
    original_post = ProfileStore.post_transfer_resolution_changes

    def held_post(store, *args, **kwargs):
        started.set()
        assert release.wait(5)
        return original_post(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "post_transfer_resolution_changes", held_post)
    modals.arm((TransferChangeManifest, accept))
    qtbot.mouseClick(view.batch_button, Qt.LeftButton)
    modals.finish()
    try:
        qtbot.waitUntil(started.is_set)
        assert view.prepared_counts.isVisible()
        assert "Saving confirmed changes" in view.prepared_counts.text()
    finally:
        release.set()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    wait_for_jobs(view)
    assert view.table.rowCount() == 0, view.status.text()
    assert view.prepared_counts.text().startswith("Saved 1 match")
    view.tabs.setCurrentIndex(3)
    assert view.table.rowCount() == 2
    assert "Matched:" in view.saved_context.text() and "Initial Review" in view.saved_context.text()
    assert "assumed" in view.saved_context.text() and view.counterpart_source.isEnabled()
    view.focus_row(view._current().row_ids[0])
    assert view.filter.currentData() == "matched"
    artifacts.capture("02-saved-matched-relationship", view)
    assert not view.withdraw_button.isEnabled()
    qtbot.mouseClick(view.corrections, Qt.LeftButton)
    view.correction_reason.setText("The two sources are different payments")
    assert view.withdraw_button.isEnabled()
    qtbot.mouseClick(view.withdraw_button, Qt.LeftButton)
    assert view._withdraw_links and view.batch_button.isEnabled()
    monkeypatch.setattr(ProfileStore, "post_transfer_resolution_changes", original_post)
    modals.arm((TransferChangeManifest, accept_changes))
    view.batch_button.click()
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == count
        assert all(
            item.status == "unmatched"
            for item in store.resolution_snapshot(preferences=PREFERENCES).items
            if not item.id.startswith("row:")
        )
    assert view.shutdown()


def test_unconfirmed_outcome_is_visible_in_ready_matches(qtbot, tmp_path):
    from parsetrail.core.profile_service import ProfileCommitUncertain

    workspace, _, _ = prepared(tmp_path, posted_bank=True)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert view.tabs.currentIndex() == 0
    view.jobs.failed.emit("batch_save", ProfileCommitUncertain("profile_commit_uncertain"))
    assert view.prepared_counts.isVisible()
    assert "unconfirmed" in view.prepared_counts.text()
    assert not view.batch_button.isEnabled()
    assert view.shutdown()


def test_two_pending_sides_record_exact_dates_then_pin_unpin_and_reopen(qtbot, qapp, tmp_path, journey_artifacts):
    from parsetrail.gui import profile_jobs

    from .test_pending_transfers import designate
    from .test_transfers import _profile as card_profile

    path = tmp_path / "pending-pair.db"
    cash, card = card_profile(path, bank_date="01/03/2026")
    with ProfileStore.open(path) as store:
        designate(store, cash)
        designate(store, card)
    preferences = isolated_preferences(tmp_path / "preferences.json")
    save_preferences(preferences, PREFERENCES)
    workspace = Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=preferences)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    assert view.ready_table.rowCount() == 1 and view.ready_table.item(0, 4).text() == "Record both sides + match"
    assert not view._included_pairs
    include_ready(view)
    modals = ModalSteps(qtbot)

    def record(dialog):
        text = dialog.details.toPlainText()
        assert "Record both sides + match" in text and "2026-01-03" in text and "2026-01-05" in text
        JourneyArtifacts(journey_artifacts, qapp, (820, 590)).capture("real-pending-pair-confirmation", dialog)
        dialog.confirm_button.click()

    modals.arm((TransferChangeManifest, record))
    view.batch_button.click()
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 2
        assert store._active_consumed() == {cash: -2000, card: 2000}
        assert store.account_positions(as_of=date(2026, 1, 4)).transfer_clearing_debit_minor == 2000
        assert store.account_positions(as_of=date(2026, 1, 6)).transfer_clearing_debit_minor == 0
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2027, 1, 1)).total_minor
            == 0
        )
    view.tabs.setCurrentIndex(3)
    assert view.table.rowCount() == 2 and "Origin: Automatic" in view.saved_context.text()
    assert "Selected authorization" not in view.saved_context.text()
    assert view.pin_button.isEnabled()
    view.pin_button.click()
    modals.arm((TransferChangeManifest, accept_changes))
    view.batch_button.click()
    modals.finish()
    wait_for_jobs(view)
    assert "Protected" in view.saved_context.text() and view.unpin_button.isEnabled()
    view.unpin_button.click()
    modals.arm((TransferChangeManifest, accept_changes))
    view.batch_button.click()
    modals.finish()
    wait_for_jobs(view)
    assert "Unpinned" in view.saved_context.text()

    def inspect_history(dialog):
        history_text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Revision 1 · Created" in history_text and "Revision 2 · Pin" in history_text
        assert "Revision 3 · Unpin" in history_text and "Raw saved note and proof commitments" in history_text
        assert "Selected authorization" in history_text
        artifacts = JourneyArtifacts(journey_artifacts, qapp, (700, 420))
        artifacts.capture("full-saved-match-history-proof", dialog)
        details = dialog.findChild(QPlainTextEdit)
        details.verticalScrollBar().setValue(details.verticalScrollBar().maximum())
        artifacts.capture("full-saved-match-history-decisions", dialog)
        dialog.reject()

    modals.arm((QDialog, inspect_history))
    view.history_button.click()
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(path, read_only=True) as store:
        links = [link for link in store.resolution_snapshot(preferences=PREFERENCES).links if link.status == "active"]
        assert len(links) == 1
        history = store.transfer_resolution_decision_history(links[0].link_id)
        assert [decision.action for decision in history] == ["created", "pin", "unpin"]
        assert len(store._active_journal_entries()) == 2
    view.close()
    assert view.shutdown()
    qtbot.waitUntil(lambda: path.resolve() not in profile_jobs._SERVICES)
    reopened = TransferWorkspace(workspace)
    qtbot.addWidget(reopened)
    reopened.show()
    wait_for_jobs(reopened)
    reopened.tabs.setCurrentIndex(3)
    assert reopened.table.rowCount() == 2 and "Unpinned" in reopened.saved_context.text()
    assert not reopened._included_pairs
    assert reopened.shutdown()


def test_unreviewed_source_requires_separate_manual_choice(qtbot, tmp_path):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=False)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    stage_manual_group(qtbot, view)
    assert "nothing saved" in view.batch_summary.text()
    modals = ModalSteps(qtbot)

    def accept(dialog):
        qtbot.mouseClick(dialog.confirm_button, Qt.LeftButton)

    modals.arm((TransferChangeManifest, accept))
    qtbot.mouseClick(view.batch_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 2
        assert (
            len([link for link in store.resolution_snapshot(preferences=PREFERENCES).links if link.status == "active"])
            == 1
        )
    assert view.shutdown()


def test_lender_only_interest_drilldown_retains_loan_source_without_bank(qtbot, tmp_path):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=False)
    before = workspace.profile_path.read_bytes()
    dialog = ReviewedEntryDrilldown(
        workspace.profile_path,
        "builtin:loan-interest",
        start=date(2026, 1, 1),
        end=date(2026, 2, 1),
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    qtbot.addWidget(dialog)
    assert dialog.model.rowCount() == 1
    assert "lender-side" in dialog.details.toPlainText()
    assert "Transfers" in dialog.details.toPlainText()
    assert dialog.source.count() == 1
    assert workspace.profile_path.read_bytes() == before
    dialog.close()


def test_prepared_set_limit_is_visible_and_never_silently_splits(qtbot, tmp_path):
    workspace, _, _ = prepared(tmp_path, posted_bank=True)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    view._included_pairs = {(f"out:{i}", f"in:{i}") for i in range(2001)}
    view._update_batch_actions()
    assert not view.batch_button.isEnabled() and "2,000" in view.batch_summary.text()
    assert len(view._included_pairs) == 2001
    assert view.shutdown()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)], ids=["900", "1280"])
@pytest.mark.parametrize("include", [True, False], ids=["included", "excluded"])
def test_incomplete_preparation_retains_pending_sides_and_explicit_choices(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size, include
):
    workspace, _loan, bank = prepared(tmp_path, posted_bank=False)
    with ProfileStore.open(workspace.profile_path) as store:
        frame = store.pending_transfer_snapshot()
        store.set_pending_transfer(bank, reason="Saved transfer intent", expected_basis_sha256=frame.basis_sha256)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert len(view.plan.ready_pairs) == 1
    if include:
        include_ready(view)
    choices = set(view._included_pairs)
    before = workspace.profile_path.read_bytes()
    original_limit = transfer_date_index.MAX_TRANSFER_PAIR_VISITS
    monkeypatch.setattr(transfer_date_index, "MAX_TRANSFER_PAIR_VISITS", 0)
    qtbot.mouseClick(view.prepare_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.snapshot.candidate_limit_reason
    assert not view.snapshot.candidates
    assert view.tabs.currentIndex() == 2 and view.tabs.tabText(2) == "Unclassified sides"
    assert not view.tabs.isTabEnabled(0) and view.tabs.isTabEnabled(2)
    assert "counts are unknown" in view.prepared_counts.text()
    assert {item.id for item in view._visible} == {item.id for item in view.snapshot.items}
    assert "row:" + bank in {item.id for item in view._visible}
    assert view._included_pairs == choices
    assert "retained" in view.batch_summary.text() and not view.batch_button.isEnabled()
    for row in range(view.table.rowCount()):
        view.table.selectRow(row)
        item = view._current()
        assert not view.match_button.isEnabled()
        assert not view.counterpart.isEnabled() and not view.manual_candidates_button.isEnabled()
        assert view.source_button.isEnabled()
        assert "have not been classified" in view.status.text()
        assert "narrower date window" in view.status.text()
        if item.id == "row:" + bank:
            assert "not recorded" in view.table.item(row, 4).text()
            assert "not recorded" in view.saved_context.text()
            with qtbot.waitSignal(view.source_requested) as emitted:
                qtbot.mouseClick(view.source_button, Qt.LeftButton)
            assert emitted.args == [item.source_sha256, bank]
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("incomplete-preparation-retained-pending-and-posted", view)
    assert workspace.profile_path.read_bytes() == before
    # A saved return context from a formerly available tab cannot hide fallback rows.
    context = list(view.capture_return_context())
    context[0] = 0
    view.restore_return_context(tuple(context))
    assert view.tabs.currentIndex() == 2
    monkeypatch.setattr(transfer_date_index, "MAX_TRANSFER_PAIR_VISITS", original_limit)
    qtbot.mouseClick(view.prepare_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.snapshot.candidate_limit_reason is None
    assert view.tabs.tabText(1) == "Needs attention" and view.tabs.isTabEnabled(0)
    assert view._included_pairs == choices
    assert view.batch_button.isEnabled() == include
    assert workspace.profile_path.read_bytes() == before
    assert view.shutdown()


def test_incomplete_preparation_preserves_history_inspection(qtbot, tmp_path):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=True)
    with ProfileStore.open(workspace.profile_path) as store:
        plan = store.prepare_transfer_resolutions(preferences=PREFERENCES)
        pairs = tuple((pair.outgoing_id, pair.incoming_id) for pair in plan.ready_pairs)
        preview = store.preview_transfer_resolutions(plan, pairs, reason="Public synthetic match")
        store.post_transfer_resolutions(preview)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    limited = replace(view.plan, snapshot=replace(view.snapshot, candidate_limit_reason="Synthetic work limit"))
    view._completed("snapshot", (limited, view._account_names))
    view.tabs.setCurrentIndex(3)
    assert len(view._visible) == 2 and all(item.status == "matched" for item in view._visible)
    assert view.source_button.isEnabled() and view.counterpart_source.isEnabled()
    assert "Matched:" in view.saved_context.text()
    assert not view.batch_button.isEnabled() and not view.manual_candidates_button.isEnabled()
    assert view.shutdown()


def test_manual_pair_confirmation_cannot_cross_preference_change(qtbot, tmp_path):
    workspace, _, _ = prepared(tmp_path, posted_bank=False)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)

    def changed():
        workspace.set_allow_assumed_posting_dates(False)

    stage_manual_group(qtbot, view, mutate=changed)
    assert not view._included_pairs and "changed" in view.status.text()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 1
    assert view.shutdown()


def test_workspace_menu_reflects_date_preference_changed_by_child_review(qtbot, tmp_path):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=False)
    workspace.set_allow_assumed_posting_dates(False)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    assert not window.assumed_posting_action.isChecked()
    workspace.set_allow_assumed_posting_dates(True)
    window.refresh()
    wait_for_inventory(window)
    assert window.assumed_posting_action.isChecked()
    assert workspace.preferences().allow_assumed_posting_dates
    window.close()


@pytest.mark.parametrize("posted_bank", [True, False], ids=["link-only", "missing-bank-leg"])
def test_confirmation_explains_exact_posting_effects(qtbot, qapp, tmp_path, journey_artifacts, posted_bank):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=posted_bank)
    view = TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    if not posted_bank:
        stage_manual_group(qtbot, view)
    else:
        include_ready(view)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    modals = ModalSteps(qtbot)

    def inspect(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "2026-01-14" in text and "2026-01-15" in text
        assert ("Match existing records only" if posted_bank else "Record one side + match") in text
        assert "New source-side records against clearing" in text
        artifacts.capture("exact-match-confirmation", dialog)
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton)

    modals.arm((TransferChangeManifest, inspect))
    qtbot.mouseClick(view.batch_button, Qt.LeftButton)
    modals.finish()
    assert view.shutdown()


@pytest.mark.parametrize("size", [(900, 672), (1050, 700), (1280, 800)], ids=["900", "1050", "1280"])
def test_loan_dialog_handoff_closes_modal_and_opens_focused_transfer_workspace(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, loan, _bank = prepared(tmp_path, posted_bank=False)
    source, row = loan.manifest.components[0].source_sha256, loan.manifest.components[0].row_id
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    assert (window.width(), window.height()) == size
    assert [window.navigation.item(i).text() for i in range(window.navigation.count())] == [
        "Documents",
        "Accounts",
        "Review",
        "Transfers",
        "Budget",
        "Reports",
    ]
    window._review_report_source(source, row)
    wait_for_jobs(window._review_widget)
    modals = ModalSteps(qtbot)

    def resolve(dialog):
        wait_for_jobs(dialog)
        assert dialog.resolve_button.isVisible() and dialog.resolve_button.isEnabled()
        qtbot.mouseClick(dialog.resolve_button, Qt.LeftButton)

    modals.arm((LoanPaymentReview, resolve))
    qtbot.mouseClick(window._review_widget.action_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: window.navigation.currentRow() == window.TRANSFERS)
    wait_for_jobs(window._transfers_view)
    assert row in window._transfers_view._current().row_ids
    assert window._transfers_view.handoff_panel.isVisible()
    assert window._transfers_view.back_to_activity.text() == "Back to loan activity"
    assert loan.manifest.components[0].account_name in window._transfers_view.handoff_label.text()
    assert "Posted · counterpart unresolved" in window._transfers_view.handoff_label.text()
    assert qapp.activeModalWidget() is None
    transfer_filter = window._transfers_view.filter.currentData()
    qtbot.mouseClick(window._transfers_view.back_to_activity, Qt.LeftButton)
    qtbot.waitUntil(lambda: window.navigation.currentRow() == window.REVIEW)
    wait_for_jobs(window._review_widget)
    assert "transfer's source row" in window.status.text()
    assert window.back_to_report_button.text() == "Back to transfers"
    qtbot.mouseClick(window.back_to_report_button, Qt.LeftButton)
    wait_for_jobs(window._transfers_view)
    assert row in window._transfers_view._current().row_ids
    assert window._transfers_view.filter.currentData() == transfer_filter
    assert (window.width(), window.height()) == size
    JourneyArtifacts(journey_artifacts, qapp, size).capture("integrated-transfer-handoff", window)
    window.close()


def test_ordinary_source_handoff_has_accurate_return_label_and_keeps_source(qtbot, tmp_path):
    from parsetrail.core.evidence_reference import decode_source_allocation

    workspace, _loan, bank = prepared(tmp_path, posted_bank=True)
    source = decode_source_allocation(bank).source_sha256
    before = workspace.profile_path.read_bytes()
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    window._review_report_source(source, bank)
    wait_for_jobs(window._review_widget)
    window._open_transfers(bank)
    view = window._transfers_view
    wait_for_jobs(view)
    assert view.back_to_activity.text() == "Back to source review" and view.back_to_activity.isVisible()
    assert view._handoff_row == bank and view._handoff_source == source
    view.back_to_activity.click()
    qtbot.waitUntil(lambda: window.navigation.currentRow() == window.REVIEW)
    wait_for_jobs(window._review_widget)
    assert window._review_source_id == source
    assert workspace.profile_path.read_bytes() == before
    window.close()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_ready_source_inspection_returns_to_same_prepared_pair_without_reload(
    qtbot, qapp, tmp_path, journey_artifacts, monkeypatch, size
):
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=True)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.TRANSFERS)
    view = window._transfers_view
    wait_for_jobs(view)
    assert view.tabs.currentIndex() == 0 and view.ready_table.rowCount() == 1
    include_ready(view)
    view.ready_table.selectRow(0)
    context = view.capture_return_context()
    included, manual = set(view._included_pairs), set(view._manual_pairs)
    reads = []
    original = ProfileStore.prepare_transfer_resolutions

    def read(store, **kwargs):
        reads.append(True)
        return original(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "prepare_transfer_resolutions", read)
    view.ready_counterpart_button.click()
    assert window.navigation.currentRow() == window.REVIEW
    wait_for_jobs(window._review_widget)
    assert window.back_to_report_button.text() == "Back to transfers"
    window.back_to_report_button.click()
    wait_for_jobs(view)
    assert window.navigation.currentRow() == window.TRANSFERS
    assert view.capture_return_context() == context
    assert view.tabs.currentIndex() == 0 and view.ready_panel.isVisible()
    assert view.ready_table.currentRow() == 0 and view.batch_button.isEnabled()
    assert view._included_pairs == included and view._manual_pairs == manual
    assert not reads
    JourneyArtifacts(journey_artifacts, qapp, size).capture("ready-pair-restored-after-source", window)
    window.close()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_matched_transfer_report_details_toggle_and_close_repeatedly(qtbot, qapp, tmp_path, journey_artifacts, size):
    import gc

    from parsetrail.gui.cash_movement import CashMovementDialog
    from PySide6.QtCore import QCoreApplication, QDate, QEvent, QPoint
    from shiboken6 import isValid

    from .qt_journey_helpers import click_menu
    from .test_dialog_lifetime import assert_disposed, watch_hierarchy

    assert gc.isenabled()
    workspace, _loan, _bank = prepared(tmp_path, posted_bank=True)
    with ProfileStore.open(workspace.profile_path) as store:
        plan = store.prepare_transfer_resolutions(preferences=workspace.preferences())
        pairs = tuple((pair.outgoing_id, pair.incoming_id) for pair in plan.ready_pairs)
        preview = store.preview_transfer_resolutions(plan, pairs, reason="Reviewed both exact source sides")
        store.post_transfer_resolutions(preview)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REPORTS)
    qtbot.waitUntil(lambda: not window._reports_view.reports_pending)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)
    watched = []

    def cash(dialog):
        wait_for_jobs(dialog)
        dialog.start.setDate(QDate(2026, 1, 1))
        dialog.end.setDate(QDate(2026, 12, 1))
        wait_for_jobs(dialog)
        item = next(
            dialog.accounts.item(index)
            for index in range(dialog.accounts.count())
            if dialog.accounts.item(index).data(Qt.UserRole) == "bank"
        )
        item.setCheckState(Qt.Checked)
        wait_for_jobs(dialog)
        assert dialog.entries.rowCount() == 1
        assert "Matched" in dialog.entries.item(0, 3).text()
        assert "unresolved" not in dialog.entries.item(0, 3).text()
        dialog.inspect.click()
        dialog.reject()

    def inspect(dialog):
        dialog.resize(*size)
        watched.append(watch_hierarchy(dialog))
        assert "Matched" in dialog.model.data(dialog.model.index(0, 1))
        assert "Current transfer relationship: Matched" in dialog.details.toPlainText()
        for _index in range(5):
            qtbot.mouseClick(dialog.show_details, Qt.LeftButton, pos=QPoint(10, dialog.show_details.height() // 2))
            assert dialog.details.isVisible()
            qtbot.mouseClick(dialog.show_details, Qt.LeftButton, pos=QPoint(10, dialog.show_details.height() // 2))
            assert not dialog.details.isVisible()
        qtbot.mouseClick(dialog.show_details, Qt.LeftButton, pos=QPoint(10, dialog.show_details.height() // 2))
        artifacts.capture("matched-transfer-posting-and-evidence-details", dialog)
        qtbot.keyClick(dialog.show_details, Qt.Key_Space)
        assert not dialog.details.isVisible()
        dialog.reject()

    for _repeat in range(2):
        modals.arm((CashMovementDialog, cash), (ReviewedEntryDrilldown, inspect))
        click_menu(qtbot, window, "Reports", "Cash movement")
        modals.finish()
        assert_disposed(watched[-1])
        assert isValid(window)
    assert gc.isenabled()
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
