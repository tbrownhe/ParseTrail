"""Transfer designation is a saved no-money choice; matching remains explicit."""

from datetime import date, timedelta

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.card_purchase_review import CardPurchaseReview
from parsetrail.gui.transfer_review import TransferReview
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .institution_helpers import add_test_financial_account
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_card_purchase_review import _chase_profile
from .test_multirow_review import select
from .test_review_cues import open_review
from .test_transfer_review_async import wait_for_transfers
from .test_workspace_window import DEFINITION, _workspace


@pytest.fixture
def transfer_workspace(tmp_path):
    workspace = _workspace(tmp_path)
    raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"10/01/2026,Checking A,Move to savings,-$25.00,$975.00\n"
        b"10/02/2026,Checking A,Groceries,-$4.00,$971.00\n"
        b"10/02/2026,Checking A,Zero check,$0.00,$971.00\n"
        b"10/01/2026,Savings B,From checking,$25.00,$125.00\n"
    )
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("checking", "Everyday checking", "asset", "synthetic"))
        add_test_financial_account(store, FinancialAccount("savings", "Rainy-day savings", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "checking")
        store.bind_source_account(evidence.source_sha256, "Savings B", "opaque", "savings")
        store.add_category_account("expense:food", "Food", "expense")
    ids = {row.description.text: source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows}
    return workspace, evidence, ids


def settle(qtbot, window, view):
    qtbot.waitUntil(
        lambda: not view.review_pending and not window.inventory_pending and not window.profile_jobs.pending,
        timeout=20000,
    )


def confirm_set(qtbot, view, *, accept=True, inspect=None):
    modals = ModalSteps(qtbot)

    def act(dialog):
        if inspect:
            inspect(dialog)
        box = dialog.findChild(QDialogButtonBox)
        button = (
            next(button for button in box.buttons() if button.text().startswith("Confirm and"))
            if accept
            else box.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, act))
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending, timeout=20000)


def mark(store, row_id, reason="Initial Review"):
    snapshot = store.pending_transfer_snapshot()
    prior = next((row for row in snapshot.rows if row.row_id == row_id), None)
    return store.set_pending_transfer(
        row_id,
        expected_basis_sha256=snapshot.basis_sha256,
        expected_revision_id=prior.revision_id if prior else None,
        reason=reason,
    )


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_mixed_review_set_designates_without_money_and_requires_separate_matching(
    qtbot, qapp, transfer_workspace, journey_artifacts, monkeypatch, size
):
    workspace, evidence, ids = transfer_workspace
    window, view = open_review(qtbot, workspace, size=size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    opened = []
    monkeypatch.setattr(
        TransferReview, "exec", lambda dialog: opened.append(dialog.require_pending_intents) or QDialog.Rejected
    )
    assert view.batch.reason.text() == "Initial Review" and not view.has_unsaved_draft
    select(qtbot, view, "Move to savings")
    choose_combo(qtbot, view.purpose, "transfer")
    assert not view.category.isEnabled() and view.batch.stage_button.isEnabled() and not opened
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    for description in ("Groceries", "Zero check"):
        select(qtbot, view, description)
        choose_combo(qtbot, view.purpose, "expense")
        choose_combo(qtbot, view.category, "expense:food")
        enter_text(qtbot, view.batch.reason, "Reviewed groceries, zero row and separate transfer designation")
        qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert len(view.batch.staged) == 3 and not opened
    artifacts.capture("01-category-zero-and-transfer-review-set", window)

    def inspect(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert text.count("Reviewed groceries, zero row and separate transfer designation") == 1
        assert "No financial entries" in text and "matching is a separate review" in text
        assert "Groceries" in text and "Zero check" in text and "$4.00" in text
        assert "against transfer clearing" not in text
        artifacts.capture("02-exact-category-post-and-nonfinancial-choices", dialog)

    confirm_set(qtbot, view, accept=False, inspect=inspect)
    assert len(view.batch.staged) == 3 and not opened
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.pending_transfer_snapshot().rows
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM ZeroAmountReviews").fetchone() == (0,)
    confirm_set(qtbot, view)
    settle(qtbot, window, view)
    assert not view.batch.reason.text() and not view.batch.staged and not opened
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        states = store.pending_transfer_snapshot().rows
        assert len(states) == 1 and states[0].row_id == ids["Move to savings"] and states[0].status == "waiting"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (1,)
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM ZeroAmountReviews").fetchone() == (1,)
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 400
        )
        assert store.load_import(evidence.source_sha256).evidence == evidence
    select(qtbot, view, "From checking")
    choose_combo(qtbot, view.purpose, "transfer")
    enter_text(qtbot, view.batch.reason, "Initial Review")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    confirm_set(qtbot, view)
    settle(qtbot, window, view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (1,)
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone() == (0,)
        assert all(state.status == "match_available" for state in store.pending_transfer_snapshot().rows)
        assert len(store.pending_transfer_match_snapshot(preferences=workspace.preferences()).candidates) == 1
    assert not opened
    artifacts.capture("03-two-designations-await-separate-transfer-confirmation", window)


def test_saved_intent_reclassification_uses_fresh_shared_reason_and_retains_other_stages_until_confirmed(
    qtbot, qapp, transfer_workspace, journey_artifacts
):
    workspace, _evidence, ids = transfer_workspace
    with ProfileStore.open(workspace.profile_path) as store:
        mark(store, ids["Move to savings"])
    window, view = open_review(qtbot, workspace)
    select(qtbot, view, "Groceries")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Initial Review")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    unrelated = dict(view.batch.staged)
    assert set(unrelated) == {ids["Groceries"]}
    select(qtbot, view, "Move to savings")
    assert not view.reason.text() and not view.batch.stage_button.isEnabled()
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "This is a purchase, not a transfer; reviewed both purchases")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged = dict(view.batch.staged)
    assert set(staged) == set(unrelated) | {ids["Move to savings"]}
    assert all(staged[key] == value for key, value in unrelated.items())
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-correction-and-unrelated-purchase-share-explicit-new-reason", window
    )

    def inspect(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "This is a purchase, not a transfer; reviewed both purchases" in text
        assert "Move to savings" in text and "Groceries" in text
        assert "Transfer" in text and "Food" in text

    confirm_set(qtbot, view, accept=False, inspect=inspect)
    assert view.batch.staged == staged and view.reason.text().startswith("This is a purchase")
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.pending_transfer_snapshot().rows[0].status == "waiting"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    confirm_set(qtbot, view)
    settle(qtbot, window, view)
    assert not view.batch.staged
    assert view.batch.reason.text() in {"", "Initial Review"}
    assert not view.batch.has_drafts and not view.has_unsaved_draft
    assert not view.batch.stage_button.isEnabled()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        state = next(
            state for state in store.pending_transfer_snapshot().rows if state.row_id == ids["Move to savings"]
        )
        assert state.status == "withdrawn"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (2,)


def test_return_saved_intent_to_needs_review_requires_new_reason_and_retains_cancelled_set(
    qtbot, qapp, transfer_workspace, journey_artifacts
):
    workspace, _evidence, ids = transfer_workspace
    with ProfileStore.open(workspace.profile_path) as store:
        mark(store, ids["Move to savings"])
    window, view = open_review(qtbot, workspace)
    select(qtbot, view, "Move to savings")
    assert view.saved_review_note.toPlainText() == "Initial Review"
    assert view.reason.text() == "" and not view.batch.stage_button.isEnabled()
    choose_combo(qtbot, view.batch.action, "needs_review")
    enter_text(qtbot, view.reason, "Initial Review")
    assert not view.batch.stage_button.isEnabled()
    enter_text(qtbot, view.reason, "Return the designation for another source review")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged = dict(view.batch.staged)
    confirm_set(qtbot, view, accept=False)
    assert view.reason.text() == "Return the designation for another source review"
    assert view.batch.staged == staged
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-cancelled-return-retains-staged-choice-and-authored-reason", window
    )
    confirm_set(qtbot, view)
    settle(qtbot, window, view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        state = next(
            state for state in store.pending_transfer_snapshot().rows if state.row_id == ids["Move to savings"]
        )
        assert state.status == "withdrawn" and state.revision_id > 1
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        frame = store.ordinary_change_snapshot(preferences=workspace.preferences())
        assert next(cap for cap in frame.capabilities if cap.row_id == ids["Move to savings"]).state == "pending"
    assert not view.batch.staged
    assert view.batch.reason.text() in {"", "Initial Review"}
    assert not view.batch.has_drafts and not view.has_unsaved_draft
    assert not view.batch.stage_button.isEnabled()


def test_stale_intent_confirmation_refuses_and_keeps_authored_set_for_reload(
    qtbot, qapp, transfer_workspace, journey_artifacts, monkeypatch
):
    workspace, _evidence, ids = transfer_workspace
    with ProfileStore.open(workspace.profile_path) as store:
        mark(store, ids["Move to savings"])
    window, view = open_review(qtbot, workspace)
    select(qtbot, view, "Move to savings")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Explanation from the old revision")
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    staged = dict(view.batch.staged)
    latest, warnings = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))

    def concurrent_change(_dialog):
        with ProfileStore.open(workspace.profile_path) as store:
            latest.append(mark(store, ids["Move to savings"], "New decision from another view"))

    confirm_set(qtbot, view, inspect=concurrent_change)
    settle(qtbot, window, view)
    assert warnings and view.batch.staged == staged
    # The exact staged set keeps its authored shared note. The single-row
    # editor belongs to the replaced saved-intent identity and must reset.
    assert view.batch.note() == "Explanation from the old revision"
    assert not view.reason.text()
    assert view.saved_review_note.toPlainText() == "New decision from another view"
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-stale-confirmation-refused-authored-choices-kept-with-latest-saved-note", window
    )
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.pending_transfer_snapshot()
        assert len(snapshot.history) == 2 and snapshot.rows[0].revision_id == latest[0].revision_id
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM PostingRequestReceipts").fetchone() == (0,)
        assert store.load_import(_evidence.source_sha256).evidence == _evidence

    # Recovery is explicit: reload current saved facts and review a new exact
    # preview. Canceling that new preview still grants no write authority.
    view.refresh_preserving_draft()
    settle(qtbot, window, view)
    assert view.batch.staged == staged and view.batch.note() == "Explanation from the old revision"
    assert not view.reason.text()
    assert view.saved_review_note.toPlainText() == "New decision from another view"

    def inspect_reloaded(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Explanation from the old revision" in text and "Move to savings" in text
        assert "Saved:" in text and "Transfer" in text and "Proposed: Expense / Food" in text

    confirm_set(qtbot, view, accept=False, inspect=inspect_reloaded)
    assert view.batch.staged == staged and view.batch.note() == "Explanation from the old revision"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.pending_transfer_snapshot()
        assert len(snapshot.history) == 2 and snapshot.rows[0].revision_id == latest[0].revision_id
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM PostingRequestReceipts").fetchone() == (0,)


def test_card_designation_preserves_source_date_and_separates_financial_date_permission(
    qtbot, qapp, tmp_path, journey_artifacts
):
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    with ProfileStore.open(path) as store:
        source = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, source.source_identity, source.source_identity_form, "card")
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = CardPurchaseReview(workspace, evidence.source_sha256)

    def release(widget):
        widget.batch.staged.clear()
        widget.reason.clear()
        widget.request_cancel()

    qtbot.addWidget(view, before_close_func=release)
    view.resize(1050, 700)
    view.show()
    qtbot.waitUntil(lambda: not view.review_pending, timeout=20000)
    select(qtbot, view, "PAYMENT")
    payment = view._current()
    source_date = view._posting_candidate(payment)
    choose_combo(qtbot, view.purpose, "expense_refund")
    overridden = (date.fromisoformat(source_date) + timedelta(days=1)).isoformat()
    view.accounting_date.setText(overridden)
    choose_combo(qtbot, view.purpose, "transfer")
    assert not view.category.isEnabled() and not view.accounting_date.isEnabled()
    assert view.accounting_date.text() == overridden
    assert not view.batch.stage_button.isEnabled() and view.transfer_source_date_button.isVisible()
    qtbot.mouseClick(view.transfer_source_date_button, Qt.LeftButton)
    assert view.accounting_date.text() == source_date and view.batch.stage_button.isEnabled()
    assert not workspace.preferences().allow_assumed_posting_dates
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)

    def inspect(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert f"Transfer designation uses source date {source_date} (assumed)" in text
        assert "No financial entries" in text
        JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
            "01-nonfinancial-payment-designation-keeps-source-date-provenance", dialog
        )

    confirm_set(qtbot, view, inspect=inspect)
    with ProfileStore.open(path) as store:
        assert len(store.pending_transfer_snapshot().rows) == 1
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone() == (0,)
        frame = store.resolution_snapshot(preferences=workspace.preferences())
        with pytest.raises(ProfileFormatError, match="resolution_date_permission_required"):
            store.post_unresolved_transfer(
                payment.row_id,
                preferences=workspace.preferences(),
                expected_basis_sha256=frame.basis_sha256,
                reason="Separate explicit financial posting",
            )
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    assert not workspace.preferences().allow_assumed_posting_dates


def test_marked_only_matching_waits_for_both_sides_and_explicit_post(
    qtbot, qapp, transfer_workspace, journey_artifacts, monkeypatch
):
    workspace, _evidence, ids = transfer_workspace
    with ProfileStore.open(workspace.profile_path) as store:
        mark(store, ids["Move to savings"])
    view = TransferReview(workspace, require_pending_intents=True)
    qtbot.addWidget(view)
    view.show()
    wait_for_transfers(view)
    assert not view.candidates
    assert not view.tabs.isTabVisible(view.tabs.indexOf(view.events_page))
    with ProfileStore.open(workspace.profile_path) as store:
        mark(store, ids["From checking"])
    view.refresh()
    wait_for_transfers(view)
    assert len(view.candidates) == 1 and view._snapshot.require_pending_intents
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    view.tabs.setCurrentWidget(view.matches_page)
    view.table.selectRow(0)
    assert view.confirm.isEnabled()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(
        "01-marked-only-counterpart-requires-explicit-confirmation", view
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_transfers(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (1,)
        assert all(state.status == "consumed" for state in store.pending_transfer_snapshot().rows)
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
