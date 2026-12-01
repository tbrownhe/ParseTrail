"""Source review can finish before counterpart resolution without hidden prerequisites."""

import gc
from dataclasses import replace
from functools import partial
from weakref import ref

import pytest
from parsetrail.core.card_lines import parse_card_lines
from parsetrail.core.card_source_output import from_card
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.batch_import import ImportAccountReviewRequest
from parsetrail.gui.card_purchase_review import CardPurchaseReview
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.financial_account import FinancialAccountDialog
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit
from shiboken6 import isValid

from devtools.parser_engine_pilot.test_card_lines import pages
from devtools.parser_engine_pilot.test_card_source_output import DEFINITION as CHASE_DEFINITION

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_import_automation import known_pdf as known_pdf
from .test_import_automation import review_for
from .test_loan_payments import PREFERENCES, _post, _profile
from .test_multirow_review import select, workspace_rows
from .test_origination import origination_profile
from .test_origination import preview as origination_preview
from .test_workspace_window import DEFINITION, _workspace


@pytest.fixture(autouse=True)
def normal_gc_remains_enabled():
    assert gc.isenabled()
    yield
    assert gc.isenabled()


def _acknowledge_teardown_discard(qtbot, owner_ref, remaining):
    owner = owner_ref()
    if owner is None or not isValid(owner):
        return
    modal = QApplication.activeModalWidget()
    prompts = {
        (
            "Leave this review?",
            "Discard the staged or edited review choices? Saved entries and source evidence remain available.",
        ),
        (
            "Leave pending transaction review?",
            "Discard this staged review set? Saved decisions and original documents remain available.",
        ),
        (
            "Discard unapplied review?",
            "Discard the staged rows and unapplied review notes? Saved entries are retained.",
        ),
    }
    if (
        isinstance(modal, QMessageBox)
        and modal.parentWidget() is owner
        and (modal.windowTitle(), modal.text()) in prompts
        and modal.button(QMessageBox.Yes) is not None
    ):
        if remaining > 1:
            QTimer.singleShot(0, owner, partial(_acknowledge_teardown_discard, qtbot, owner_ref, remaining - 1))
        qtbot.mouseClick(modal.button(QMessageBox.Yes), Qt.LeftButton)


def _prepare_teardown(qtbot, owner):
    """Only test teardown may discard leftover owned proposals after assertions."""
    QTimer.singleShot(0, owner, partial(_acknowledge_teardown_discard, qtbot, ref(owner), 3))


def _review_staged(qtbot, view, *, accept=True, returning=False):
    staged = dict(view.batch.staged)
    modals = ModalSteps(qtbot)

    def respond(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "No financial entries; source evidence and retained history remain unchanged." in text
        if returning:
            assert "Proposed: Needs review" in text
        box = dialog.findChild(QDialogButtonBox)
        button = (
            next(button for button in box.buttons() if button.text() == "Confirm and save set")
            if accept
            else box.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, respond))
    qtbot.mouseClick(view.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.review_pending, timeout=15000)
    if not accept:
        assert view.batch.staged == staged


@pytest.fixture
def profile_host(qtbot):
    """Standalone editors share the explicitly configured workspace owner."""
    from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
    from PySide6.QtWidgets import QWidget

    owners = []

    def create(path):
        host = QWidget()
        host.jobs = ProfileJobs(host, path, preferences_paths=isolated_preferences(path.with_name("prefs.json")))
        qtbot.addWidget(host)
        owners.append(host)
        return host

    yield create
    finish_profile_jobs()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050", "1280"])
def test_loan_posts_with_counterpart_unresolved_and_reference_explained(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    path = tmp_path / "loan.db"
    _bank, rows = _profile(path)
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    workspace.set_allow_assumed_posting_dates(True)
    view = LoanPaymentReview(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert (view.width(), view.height()) == size
    assert view.bank.currentData() is None and "later" in view.bank.currentText()
    assert not view.rules.content.isVisible() and view.rules.button.text() == "Show details"
    qtbot.mouseClick(view.rules.button, Qt.LeftButton)
    assert view.rules.content.isVisible() and view.rules.button.text() == "Hide details"
    qtbot.mouseClick(view.rules.button, Qt.LeftButton)
    item = view.components.item(0, 0)
    assert item.checkState() == Qt.Checked
    assert view.preview is not None and view.preview.manifest.bank is None
    qtbot.mouseClick(view.components.viewport(), Qt.LeftButton, pos=view.components.visualItemRect(item).center())
    wait_for_jobs(view)
    assert item.checkState() == Qt.Unchecked and view.preview is None
    assert not view.confirm.isEnabled()
    qtbot.mouseClick(view.components.viewport(), Qt.LeftButton, pos=view.components.visualItemRect(item).center())
    wait_for_jobs(view)
    assert item.checkState() == Qt.Checked and view.preview.manifest.bank is None
    assert view.reference.text() and view.reason.text() == "Initial Review"
    assert view.confirm.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-lender-only-ready", view)
    view.reference.clear()
    assert not view.confirm.isEnabled() and "reference" in view.status.text().lower()
    artifacts.capture("02-reference-needed", view)
    view.reference.setText("Reviewed printed payment")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.loan_history() == ()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.selected_event is not None, view.status.text()
    assert view.selected_event.manifest.bank is None
    assert "unresolved" in view.status.text().lower() and view.resolve_button.isVisible()
    artifacts.capture("03-lender-only-posted", view)
    with ProfileStore.open(path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 1
        assert store._active_consumed()[rows[0]] == -22000
    requested = []
    view.transfers_requested.connect(requested.append)
    qtbot.mouseClick(view.resolve_button, Qt.LeftButton)
    assert requested == [rows[0]]
    view.close()


def test_identical_staged_choices_disable_stage_and_edits_reenable_it(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    workspace, evidence, _raw = workspace_rows(tmp_path)
    view = CashActivityReview(workspace.profile_path, evidence.source_sha256, workspace=workspace)
    qtbot.addWidget(view, before_close_func=lambda owned: _prepare_teardown(qtbot, owned))
    view.show()
    wait_for_jobs(view)
    select(qtbot, view, "Coffee")
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    assert view.batch.stage_button.isEnabled()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert not view.batch.stage_button.isEnabled() and view.batch.preview_button.isEnabled()
    view.batch.reason.setText("Reviewed again")
    assert view.batch.stage_button.isEnabled() and "Update" in view.batch.stage_button.text()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert not view.batch.stage_button.isEnabled()
    select(qtbot, view, "Tea", Qt.ControlModifier)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    assert view.batch.stage_button.isEnabled()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert len(view.batch.staged) == 2 and not view.batch.stage_button.isEnabled()
    view.batch.clear()
    view.close()


def test_unique_account_assignment_goes_directly_to_required_preview(qtbot, known_pdf):
    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_import_preview_mode("when_needed")
    review = review_for(workspace, source)
    assert all(group.automatic for group in review.groups)
    candidate = replace(review.recognition.candidates[0], attention_codes=("balance_verification_unavailable",))
    review = replace(review, recognition=replace(review.recognition, candidates=(candidate,)))
    request = ImportAccountReviewRequest(source, review, 1, 1)
    view = ImportAccountReview(review.institutions)
    qtbot.addWidget(view)
    view.present(request)
    assert view.pages.currentIndex() == 1 and view.import_button.isEnabled()
    assert not request.decided.is_set()
    assert all(view._states[group.group_id]["choice"] == group.suggested_account_id for group in review.groups)
    qtbot.mouseClick(view.back_button, Qt.LeftButton)
    assert view.pages.currentIndex() == 0
    view.finish_queue()


def test_pdf_import_identity_is_readonly_but_name_remains_editable(qtbot, tmp_path, profile_host):
    path = tmp_path / "identity.db"
    _profile(path)
    with ProfileStore.open(path) as store:
        account = next(item for item in store.financial_accounts() if item.id == "loan")
        account = replace(account, product_type="loan")
        store.update_financial_account(account)
        source = store.connection.execute(
            "SELECT lower(hex(s.sha256)) FROM SourceAccountBindings b JOIN SourceExtractions x ON x.id=b.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN Accounts a ON a.id=b.ledger_account_id WHERE a.key='loan'"
        ).fetchone()[0]
        store.lock_pdf_import_account(account.id, source)
    host = profile_host(path)
    view = FinancialAccountDialog(host, existing=account, profile=path)
    qtbot.addWidget(view)
    view.show()
    assert not view.product.isEnabled() and view.institution.isReadOnly()
    assert not view.name.isReadOnly() and not view.save_button.isEnabled()
    view.name.setText("My vehicle loan")
    assert view.save_button.isEnabled()
    changed = view.account()
    assert changed.product_type == account.product_type and changed.institution_key == account.institution_key
    view.close()


def test_zero_review_mixed_with_expense_and_fresh_correction_reason(qtbot, tmp_path):
    workspace = _workspace(tmp_path)
    raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"10/01/2026,Checking A,Membership fee,$0.00,$1000.00\n"
        b"10/02/2026,Checking A,Coffee,-$4.00,$996.00\n"
    )
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:fees", "Fees", "expense")
    view = CashActivityReview(workspace.profile_path, evidence.source_sha256, workspace=workspace)
    qtbot.addWidget(view, before_close_func=lambda owned: _prepare_teardown(qtbot, owned))
    view.show()
    wait_for_jobs(view)
    for description in ("Membership fee", "Coffee"):
        select(qtbot, view, description)
        choose_combo(qtbot, view.purpose, "expense")
        choose_combo(qtbot, view.category, "expense:fees" if description == "Membership fee" else "expense:food")
        assert view.batch.stage_button.isEnabled()
        qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    _review_staged(qtbot, view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 1
        assert len(store.zero_amount_review_history()) == 1
    choose_combo(qtbot, view.navigation.status_filter, "all")
    select(qtbot, view, "Membership fee")
    assert view._zero_review(view._current()) is not None
    assert not view.reason.text() and view.saved_review_note.toPlainText() == "Initial Review"
    assert not view.action_button.isEnabled() and not view.withdraw_button.isEnabled()
    choose_combo(qtbot, view.category, "expense:food")
    assert not view.batch.stage_button.isEnabled()
    view.reason.setText("Initial Review")
    assert not view.batch.stage_button.isEnabled() and "new reason" in view.status.text()
    view.reason.setText("Correct fee classification")
    assert view.batch.stage_button.isEnabled()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    _review_staged(qtbot, view, accept=False)
    assert view.reason.text() == "Correct fee classification"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.zero_amount_review_history()) == 1
        assert len(store._active_journal_entries()) == 1
    _review_staged(qtbot, view)
    assert not view.reason.text() and view._zero_review(view._current()).category_id == "expense:food"
    choose_combo(qtbot, view.batch.action, "needs_review")
    assert not view.batch.stage_button.isEnabled()
    view.reason.setText("Return to initial review")
    assert view.batch.stage_button.isEnabled()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    _review_staged(qtbot, view, returning=True)
    assert view._zero_review(view._current()) is None
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store._active_journal_entries()) == 1
        assert len(store.zero_amount_review_history()) == 3
        assert store.load_import(evidence.source_sha256).source == raw
    view.close()


def test_resolve_from_loan_modal_closes_it_and_opens_transfers_workspace(qtbot, tmp_path):
    path = tmp_path / "handoff.db"
    _bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        event = _post(store, None, rows)
        source = event.manifest.components[0].source_sha256
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda owned: _prepare_teardown(qtbot, owned))
    window.show()
    wait_for_inventory(window)
    window._review_report_source(source, rows[0])
    landing = window._review_widget
    wait_for_jobs(landing)
    modals = ModalSteps(qtbot)

    def resolve(dialog):
        wait_for_jobs(dialog)
        assert "principal component" in dialog.context.text() and "2026-01-01" in dialog.context.text()
        assert dialog.resolve_button.isVisible()
        qtbot.mouseClick(dialog.resolve_button, Qt.LeftButton)

    modals.arm((LoanPaymentReview, resolve))
    qtbot.mouseClick(landing.action_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: window.navigation.currentRow() == window.TRANSFERS, timeout=15000)
    assert window._transfers_view is not None
    assert qapp_no_modal()
    window.close()


def qapp_no_modal():
    from PySide6.QtWidgets import QApplication

    return QApplication.activeModalWidget() is None


@pytest.mark.parametrize("mixed", [False, True], ids=["zero-only", "mixed-nonzero"])
def test_card_zero_fee_needs_no_accounting_date_permission(qtbot, qapp, tmp_path, journey_artifacts, mixed):
    raw = b"%PDF-synthetic-zero-card"
    source_pages = pages()
    source_pages[0] = source_pages[0].replace("New Balance $30.00", "New Balance $20.00")
    source_pages[1] = source_pages[1].replace("PRIOR-DAY CHARGE 10.00", "MEMBERSHIP FEE 0.00")
    lines = page_lines(raw, source_pages, extraction_library="synthetic-pdf-1")
    evidence = from_card(parse_card_lines(CHASE_DEFINITION, lines), lines)
    path = tmp_path / "zero-card.db"
    with ProfileStore.create(path) as store:
        store.import_source(raw, CHASE_DEFINITION, evidence, suffix=".pdf")
        add_test_financial_account(store, FinancialAccount("card", "Airline card", "liability", "chase"))
        store.add_category_account("expense:fees", "Fees", "expense")
        section = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = CardPurchaseReview(workspace, evidence.source_sha256)
    qtbot.addWidget(view, before_close_func=lambda owned: _prepare_teardown(qtbot, owned))
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    select(qtbot, view, "MEMBERSHIP FEE")
    assert not view.accounting_date.isVisible() and not workspace.preferences().allow_assumed_posting_dates
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:fees")
    assert view.batch.stage_button.isEnabled()
    if mixed:
        # A retained hidden value cannot create a date decision for zero money.
        view.accounting_date.setText("invalid")
        select(qtbot, view, "PAYMENT")
        select(qtbot, view, "MEMBERSHIP FEE", Qt.ControlModifier)
        choose_combo(qtbot, view.purpose, "expense_refund")
        choose_combo(qtbot, view.category, "expense:fees")
        assert not view.batch.stage_button.isEnabled()
        assert "Enable best guess posting dates" in view.status.text()
        view.batch.stage_selected()
        assert not view.batch.staged
        select(qtbot, view, "PAYMENT")
        view.accounting_date.setText("2026-99-09")
        assert not view.batch.stage_button.isEnabled()
        view.accounting_date.setText("2026-04-02")
        select(qtbot, view, "MEMBERSHIP FEE", Qt.ControlModifier)
        assert view.batch.stage_button.isEnabled()
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    zero_id = next(row.row_id for row in view.model.rows if row.amount_minor == 0)
    assert view.batch.staged[zero_id].accounting_date is None
    assert len(view.batch.staged) == (2 if mixed else 1)
    _review_staged(qtbot, view)
    choose_combo(qtbot, view.navigation.status_filter, "all")
    select(qtbot, view, "MEMBERSHIP FEE")
    assert view._current().status == "Reviewed zero amount"
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("04-zero-card-fee-reviewed", view)
    with ProfileStore.open(path, read_only=True) as store:
        entries = store._active_journal_entries()
        assert len(entries) == (1 if mixed else 0) and len(store.zero_amount_review_history()) == 1
        if mixed:
            assert entries[0].posting_date.isoformat() == "2026-04-02"
        assert store.load_import(evidence.source_sha256).source == raw
    assert not workspace.preferences().allow_assumed_posting_dates
    view.close()


def test_origination_landing_tracks_posted_and_withdrawn_acquisition(qtbot, tmp_path):
    path = tmp_path / "origin-landing.db"
    _bank, row_id = origination_profile(path)
    with ProfileStore.open(path) as store:
        source = store.origination_snapshot().rows[0].source_sha256
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = LoanDocumentReview(workspace, source)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert view._current().row_id == row_id and view.action_button.text() == "Review loan origination…"
    with ProfileStore.open(path) as store:
        event = store.post_loan_origination(origination_preview(store, row_id))
    view.refresh()
    wait_for_jobs(view)
    assert view.action_button.text() == "View loan origination"
    assert view.table.item(0, 5).text() == "Posted origination"
    assert "Posted financing" in view.status.text() and "destination: My vehicle" in view.status.text()
    assert "2026-01-16" in view.status.text() and "Reviewed acquisition cost $10,000.00" in view.status.text()
    with ProfileStore.open(path) as store:
        store.withdraw_loan_origination(
            event.event_id, expected_version=event.version, reason="Review destination again"
        )
    view.refresh()
    wait_for_jobs(view)
    assert view.action_button.text() == "Review loan origination…"
    assert (
        "Review the financed principal" in view.status.text()
        and "full acquisition cost remains unknown" in view.status.text()
    )
    with ProfileStore.open(path, read_only=True) as store:
        assert store._active_journal_entries() == ()
    assert view.request_cancel()
    view.close()


def test_matched_lender_only_manifest_displays_current_resolution_and_protects_correction(qtbot, tmp_path):
    path = tmp_path / "matched.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        event = _post(store, None, rows)
        state = store.resolution_snapshot(preferences=PREFERENCES)
        store.resolve_transfer(
            "row:" + bank,
            event.event_id,
            preferences=PREFERENCES,
            expected_basis_sha256=state.basis_sha256,
            reason="Matched selected bank payment",
        )
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = LoanPaymentReview(workspace, event_id=event.event_id)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert "transfer matched" in view.status.text() and "unresolved" not in view.status.text()
    assert view.resolve_button.text() == "View in Transfers…"
    view.reason.setText("Change reviewed lender posting")
    assert not view.confirm.isEnabled() and not view.withdraw.isEnabled()
    assert "Unlink" in view.status.text()
    assert "current bank relationship is tracked in Transfers" in view.history_details.toPlainText()
    view.close()


def test_vehicle_product_is_fixed_by_value_history(qtbot, tmp_path, profile_host):
    path = tmp_path / "vehicle-identity.db"
    origination_profile(path)
    with ProfileStore.open(path, read_only=True) as store:
        account = next(item for item in store.financial_accounts() if item.id == "vehicle")
    host = profile_host(path)
    view = FinancialAccountDialog(host, existing=account, profile=path)
    qtbot.addWidget(view)
    view.show()
    assert not view.product.isEnabled() and not view.name.isReadOnly()
    assert "Tangible asset classification" in view.product.toolTip()
    view.close()
