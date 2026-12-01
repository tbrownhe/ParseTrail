"""Bounded Yamaha source facts remain separate from reviewed register purposes."""

from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.profile_jobs import _SERVICES

from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

from .institution_helpers import add_test_financial_account
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_ordinary_review_async import wait_for_review, wait_until
from .test_transfer_review_async import wait_for_transfers


@pytest.fixture(scope="module")
def source():
    case = next(case for case in family_sources() if case.definition_name == "yamaha-card-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    return case.source, definition, build_source_evidence(case.source, definition, suffix=case.suffix)


@pytest.fixture(autouse=True)
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: pytest.fail(f"{title}: {text}"))
    yield QApplication.instance() or QApplication([])
    from parsetrail.gui.profile_jobs import finish_profile_jobs

    finish_profile_jobs()


def profile(path, source, *, kind="liability", scope="account_total", bind=True):
    content, definition, evidence = source
    bank_definition = (
        Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    ).read_bytes()
    bank_raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n02/08/2026,Checking A,Owned repayment,-$20.00,Unavailable\n"
    )
    bank = build_source_evidence(bank_raw, bank_definition, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(content, definition, evidence, suffix=".pdf")
        store.import_source(bank_raw, bank_definition, bank, suffix=".csv")
        add_test_financial_account(
            store,
            FinancialAccount(
                "register",
                "Motor account",
                "liability" if kind == "liability" else "asset",
                "synthetic",
                tracking_scope=scope,
            ),
        )
        add_test_financial_account(store, FinancialAccount("bank", "Checking", "asset", "synthetic"))
        store.add_category_account("expense:vehicle", "Vehicle", "expense")
        store.add_category_account("expense:other", "Other expense", "expense")
        store.add_category_account("income:other", "Other income", "income")
        if bind:
            section = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, "register"
            )
        store.bind_source_account(bank.source_sha256, "Checking A", "opaque", "bank")
    return evidence, source_observation_reference(bank, bank.payload.rows[0].row_id)


def workspace(path):
    return Workspace.open(
        path,
        path.parent / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(path.parent / "preferences.json"),
    )


def dialog(path, source_sha256):
    from parsetrail.gui.liability_register_review import LiabilityRegisterReview

    view = LiabilityRegisterReview(workspace(path), source_sha256)
    wait_for_review(view)
    view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    wait_for_review(view)
    return view


def form(view, *, row=0, purpose="expense", category="expense:vehicle"):
    view.table.clearSelection()
    view.table.selectRow(row)
    wait_for_review(view)
    view.batch.action.setCurrentIndex(view.batch.action.findData("classify"))
    view.purpose.setCurrentIndex(view.purpose.findData(purpose))
    view.category.setCurrentIndex(view.category.findData(category))
    view.batch.reason.setText("Explicit register purpose and category; components remain unavailable")


def test_both_actual_dates_fixed_posting_no_assumptions_cancel_post_reopen(tmp_path, source, monkeypatch):
    from parsetrail.gui.evidence_preview import EvidencePreview
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "register.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    assert not view.workspace.preferences().allow_assumed_posting_dates
    assert not view.assumed_dates.isVisible() and view.accounting_date.isReadOnly()
    assert "register" in view.windowTitle().lower()
    view.table.selectRow(0)
    wait_for_review(view)
    assert view.model.data(view.model.index(0, 0)) == "2026-02-05"
    assert "2026-02-07" in view.model.data(view.model.index(0, 1))
    assert "derived" in view.model.data(view.model.index(0, 1))
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert "principal" in view.source_context.text() and "unavailable" in view.source_context.text()
    assert view.source_context.textFormat() == Qt.PlainText
    previews = []
    monkeypatch.setattr(
        EvidencePreview,
        "exec",
        lambda preview: previews.append(preview.saved.evidence.source_sha256),
    )
    view.preview_source_button.click()
    wait_for_review(view)
    assert previews == [evidence.source_sha256]
    form(view)
    assert review_action(view).isEnabled()
    before = path.read_bytes()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
    stage_and_confirm(view)
    wait_for_review(view)
    assert path.read_bytes() == before
    prompts = []
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text: prompts.append(text) or QMessageBox.Yes)
    stage_and_confirm(view)
    wait_for_review(view)
    assert "2026-02-05" in prompts[0] and "2026-02-07" in prompts[0] and "derived" in prompts[0]
    assert "reviewed card" not in prompts[0] and "principal/interest" in prompts[0]
    with ProfileStore.open(path, read_only=True) as store:
        frame = store.source_interpretation_snapshot(evidence.source_sha256, kind="register")
        assert frame.entries[0].posting_date == date(2026, 2, 7)
        assert frame.entries[0].postings[0].amount_minor == -1000
        assert frame.entries[0].postings[1].amount_minor == 1000
        assert all(
            posting.account_id != "builtin:loan-interest" for entry in frame.entries for posting in entry.postings
        )
        assert store.load_import(evidence.source_sha256).evidence == evidence
        assert store.loan_history() == ()
    view.close()
    wait_until(lambda: path.resolve() not in _SERVICES)
    reopened = dialog(path, evidence.source_sha256)
    reopened.table.selectRow(0)
    wait_for_review(reopened)
    assert reopened.model.rows[0].entry_key.startswith("review:register:")
    assert reopened.model.rows[0].purpose == "expense"
    assert reopened.purpose.findData("keep_saved_type") >= 0
    assert not reopened.workspace.preferences().allow_assumed_posting_dates
    reopened.close()


def test_register_category_correction_preserves_class_date_and_whole_liability_then_withdraw_repost(
    tmp_path, source, monkeypatch
):
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "correction.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    form(view)
    stage_and_confirm(view)
    wait_for_review(view)
    first = view.model.rows[0].entry_key
    view.purpose.setCurrentIndex(view.purpose.findData("keep_saved_type"))
    view.category.setCurrentIndex(view.category.findData("expense:other"))
    view.batch.reason.setText("Explicit category-only register correction")
    assert view.accounting_date.isReadOnly() and view.model.rows[0].effective_date == "2026-02-07"
    assert view.batch.stage_button.isEnabled()
    prompts = []
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text: prompts.append(text) or QMessageBox.Yes)
    stage_and_confirm(view)
    wait_for_review(view)
    assert "Net entries by account" in prompts[0] and "$0.00" in prompts[0]
    assert "2026-02-07" in prompts[0] and "principal/interest" in prompts[0]
    assert view.model.rows[0].entry_key != first
    with ProfileStore.open(path, read_only=True) as store:
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 2, 1), end=date(2026, 3, 1)).total_minor
            == 1000
        )
        assert all(entry.posting_date == date(2026, 2, 7) for entry in store._active_journal_entries())
    view.batch.action.setCurrentIndex(view.batch.action.findData("needs_review"))
    view.batch.reason.setText("Withdraw register interpretation before fresh review")
    before = path.read_bytes()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
    stage_and_confirm(view)
    wait_for_review(view)
    assert path.read_bytes() == before
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    stage_and_confirm(view)
    wait_for_review(view)
    assert view.model.rows[0].entry_key is None
    view.batch.action.setCurrentIndex(view.batch.action.findData("classify"))
    assert view.purpose.isEnabled()
    view.evidence_details_button.setChecked(True)
    assert not view.history_details.isHidden()
    assert "withdraw" in view.history_details.text().lower()
    assert any(
        action.kind == "withdraw"
        and action.row_id == view.model.rows[0].row_id
        and action.reason == "Withdraw register interpretation before fresh review"
        for action in view.history
    )
    form(view, purpose="income_adjustment", category="income:other")
    stage_and_confirm(view)
    wait_for_review(view)
    assert view.model.rows[0].purpose == "income_adjustment" and view.model.rows[0].entry_key != first
    view.close()


@pytest.mark.parametrize("purpose,category", [("expense_refund", "expense:vehicle"), ("income", "income:other")])
def test_positive_register_payment_route_preserves_explicit_other_credit_choices(tmp_path, source, purpose, category):
    path = tmp_path / "credit.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    view.table.selectRow(1)
    wait_for_review(view)
    assert view.purpose.currentData() is None and not view.batch.stage_button.isEnabled()
    assert view.purpose.findData("expense_refund") >= 0 and view.purpose.findData("income") >= 0
    assert not view.category.isEnabled()
    assert view.accounting_date.isReadOnly() and view.model.rows[1].posting_date == "2026-02-10"
    form(view, row=1, purpose=purpose, category=category)
    assert review_action(view).isEnabled()
    stage_and_confirm(view)
    wait_for_review(view)
    assert view.model.rows[1].purpose == purpose
    with ProfileStore.open(path, read_only=True) as store:
        assert store.transfer_history() == () and store.loan_history() == ()
        assert store._active_journal_entries()[0].postings[0].amount_minor == 2000
    view.close()


@pytest.mark.parametrize(
    "kind,scope,bind",
    [
        ("asset", "account_total", True),
        ("liability", "principal_component", True),
        ("liability", "account_total", False),
    ],
)
def test_register_wrong_financial_scope_or_unbound_is_visible_and_blocked(tmp_path, source, kind, scope, bind):
    path = tmp_path / "blocked.db"
    evidence, _bank = profile(path, source, kind=kind, scope=scope, bind=bind)
    before = path.read_bytes()
    view = dialog(path, evidence.source_sha256)
    view.table.selectRow(0)
    wait_for_review(view)
    review_reason(view).setText("Source scope must be explicitly eligible")
    assert not view.batch.stage_button.isEnabled() and not view.withdraw_button.isEnabled()
    assert view.purpose.currentData() is None
    assert path.read_bytes() == before
    assert (
        "Not established" in view.source_context.text()
        if not bind
        else {"account_total": "Whole account", "principal_component": "Loan principal only"}[scope]
        in view.source_context.text()
    )
    view.close()


def test_register_stale_confirmation_and_failed_read_clear_authoring_state(tmp_path, source, monkeypatch):
    from parsetrail.core.profile_store import ProfileFormatError
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "stale.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    form(view)

    def concurrent(*_args):
        with ProfileStore.open(path) as store:
            store.update_financial_account(
                FinancialAccount("register", "Changed register name", "liability", "synthetic")
            )
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", concurrent)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text: warnings.append(text))
    stage_and_confirm(view)
    wait_for_review(view)
    assert warnings and view.model.rows[0].entry_key is None
    assert view.model.rows[0].entry_key is None and review_reason(view).text()

    def unavailable(*_args, **_kwargs):
        raise ProfileFormatError("source_interpretation_history_integrity")

    monkeypatch.setattr(ProfileStore, "source_interpretation_snapshot", unavailable)
    view.refresh()
    wait_for_review(view)
    assert view.basis is None and view.model.rowCount() == 0
    assert not view.batch.stage_button.isEnabled() and not view.withdraw_button.isEnabled()
    view.close()


def test_owned_register_repayment_is_neutral_whole_liability_with_separate_dates_no_extra_expense(
    tmp_path, source, monkeypatch
):
    from parsetrail.gui.settlement_review import SettlementReview
    from parsetrail.gui.transfer_review import TransferReview
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "repayment.db"
    evidence, bank = profile(path, source)
    register = dialog(path, evidence.source_sha256)
    form(register)
    stage_and_confirm(register)
    wait_for_review(register)
    register.close()
    view = TransferReview(workspace(path))
    wait_for_transfers(view)
    assert not view.assumed_dates.isChecked()
    assert len(view.candidates) == 1 and view.candidates[0].kind == "liability payment"
    pair = view.candidates[0]
    assert pair.outgoing.row_id == bank and pair.incoming.row_id == source_observation_reference(
        evidence, evidence.payload.accounts[0].rows[1].row_id
    )
    view.table.selectRow(0)
    wait_for_transfers(view)
    view.note.setText("Owned whole-liability repayment from both actual sources")
    prompts = []
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text: prompts.append(text) or QMessageBox.Yes)
    view.confirm.click()
    wait_for_transfers(view)
    assert "liability payment" in prompts[0] and "card payment" not in prompts[0]
    assert "2026-02-08" in prompts[0] and "2026-02-10" in prompts[0] and "derived" in prompts[0]
    with ProfileStore.open(path, read_only=True) as store:
        event = store.transfer_history()[0]
        assert event.pair.kind == event.settlement.kind == "liability payment"
        assert store.account_positions(as_of=date(2026, 2, 9)).transfer_clearing_debit_minor == 2000
        assert store.account_positions(as_of=date(2026, 2, 10)).transfer_clearing_debit_minor == 0
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 2, 1), end=date(2026, 3, 1)).total_minor
            == 1000
        )
        assert store.loan_history() == ()
        assert all(
            posting.account_id != "builtin:loan-interest"
            for entry in store._active_journal_entries()
            for posting in entry.postings
        )
    full = SettlementReview(workspace(path), event_id=event.event_id)
    wait_until(lambda: not full.jobs.pending)
    assert "liability payment" in full.mode.currentText()
    from PySide6.QtWidgets import QLabel

    assert any("principal/interest split" in label.text() for label in full.findChildren(QLabel))
    assert "liability owed" in full.history_details.toPlainText() or "amount owed" in full.history_details.toPlainText()
    review_reason(full).setText("Withdraw whole register repayment")
    full.withdraw.click()
    wait_until(lambda: not full.jobs.pending)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.transfer_history()[0].status == "cancelled"
        assert store._active_consumed() == {
            source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id): -1000
        }
    full.close()
    view.close()


def test_workspace_register_action_has_exact_source_and_import_busy_guard(tmp_path, source):
    from parsetrail.gui.liability_register_review import LiabilityRegisterReview
    from parsetrail.gui.workspace_window import WorkspaceWindow

    path = tmp_path / "workspace.db"
    evidence, _bank = profile(path, source)
    window = WorkspaceWindow(workspace(path))
    wait_for_inventory(window)
    window.refresh(select_source=evidence.source_sha256)
    wait_for_inventory(window)
    assert window.register_review_action.isEnabled() and not window.card_review_button.isEnabled()
    window.register_review_action.trigger()
    assert isinstance(window._review_widget, LiabilityRegisterReview)
    assert window._review_widget.embedded and window._review_widget.source_sha256 == evidence.source_sha256
    original_review = window._review_widget
    window.import_worker = object()
    window.refresh(select_source=evidence.source_sha256)
    wait_for_inventory(window)
    assert not window.register_review_action.isEnabled()
    window._review_register_activity()
    assert window._review_widget is original_review
    window.import_worker = None
    with ProfileStore.open(path, read_only=True) as store:
        bank_source = next(source_id for source_id in store.source_ids() if source_id != evidence.source_sha256)
    window.refresh(select_source=bank_source)
    wait_for_inventory(window)
    assert not window.register_review_action.isEnabled()
    window._review_register_activity()
    assert not isinstance(window._review_widget, LiabilityRegisterReview)
    window.close()


def test_wrong_family_register_entry_stays_pending_without_card_alias_admission(tmp_path, source):
    path = tmp_path / "wrong-family.db"
    evidence, _bank = profile(path, source)
    with ProfileStore.open(path, read_only=True) as store:
        bank_source = next(source_id for source_id in store.source_ids() if source_id != evidence.source_sha256)
    before = path.read_bytes()
    view = dialog(path, bank_source)
    view.table.selectRow(0)
    wait_for_review(view)
    assert view._change_capabilities
    assert all(
        capability.state == "blocked"
        and capability.reason == "Outside supported liability register scope"
        and not capability.can_classify
        and not capability.can_return_to_review
        and capability.allowed_purposes == ()
        for capability in view._change_capabilities.values()
    )
    assert view.purpose.currentData() is None and not view.batch.stage_button.isEnabled()
    assert path.read_bytes() == before
    view.close()


def test_register_stale_withdrawal_preserves_fresh_interpretation(tmp_path, source, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "retry.db"
    evidence, _bank = profile(path, source)
    current = dialog(path, evidence.source_sha256)
    form(current)
    stage_and_confirm(current)
    wait_for_review(current)
    oldkey = current.model.rows[0].entry_key
    stale = dialog(path, evidence.source_sha256)
    stale.table.selectRow(0)
    stale.batch.action.setCurrentIndex(stale.batch.action.findData("needs_review"))
    stale.batch.reason.setText("Withdraw this exact register interpretation")
    stale.batch.stage_button.click()
    assert len(stale.batch.staged) == 1
    current.batch.action.setCurrentIndex(current.batch.action.findData("needs_review"))
    current.batch.reason.setText("Withdraw this exact register interpretation")
    stage_and_confirm(current)
    wait_for_review(current)
    assert current.model.rows[0].entry_key is None
    form(current)
    stage_and_confirm(current)
    wait_for_review(current)
    freshkey = current.model.rows[0].entry_key
    assert freshkey != oldkey
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text: warnings.append(text))
    stale.batch.preview_button.click()
    wait_for_review(stale)
    assert warnings
    with ProfileStore.open(path, read_only=True) as store:
        assert store._active_consumed() == {
            source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id): -1000
        }
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 2, 1), end=date(2026, 3, 1)).total_minor
            == 1000
        )
    current.close()
    stale.close()
