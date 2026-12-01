"""Repayment navigation and category authoring never invent loan accounting."""

from __future__ import annotations

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.categories import CategoryDialog
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .job_wait import wait_for_jobs
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .scoped_preferences_helpers import isolated_preferences
from .test_liability_register_dialog import dialog, form, profile
from .test_liability_register_dialog import source as source_fixture

source = source_fixture


@pytest.fixture(autouse=True)
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    return QApplication.instance() or QApplication([])


def test_printed_payment_requires_explicit_designation_and_defers_matching(tmp_path, source, monkeypatch):
    from parsetrail.gui import transfer_review

    path = tmp_path / "payment.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    opened = []

    class Transfer:
        def __init__(self, workspace, parent, *, focus_row_id):
            opened.append((workspace.profile_path, parent, focus_row_id))

        def exec(self):
            return QDialog.Rejected

    monkeypatch.setattr(transfer_review, "TransferReview", Transfer)
    try:
        view.table.selectRow(1)
        wait_for_jobs(view)
        review_reason(view).setText("Keep this draft note")
        wait_for_jobs(view)
        assert view.purpose.currentData() is None
        view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
        wait_for_jobs(view)
        assert view.purpose.currentData() == "transfer"
        assert review_action(view).isEnabled()
        assert not view.category.isEnabled()
        assert "without posting money" in view.status.text()
        stage_and_confirm(view)
        wait_for_jobs(view)
        assert opened == []
        assert not view.reason.text()
        assert view.purpose.currentData() == "transfer"
        assert view._current().row_id == source_observation_reference(
            evidence, evidence.payload.accounts[0].rows[1].row_id
        )
        with ProfileStore.open(path, read_only=True) as store:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
            assert store.pending_transfer_snapshot().rows[0].reason == "Keep this draft note"
    finally:
        view.close()


@pytest.mark.parametrize(
    "kind,scope,bind",
    [
        ("asset", "account_total", True),
        ("liability", "principal_component", True),
        ("liability", "account_total", False),
    ],
)
def test_invalid_scope_or_unbound_payment_preserves_source_status(tmp_path, source, kind, scope, bind):
    path = tmp_path / "unsupported.db"
    evidence, _bank = profile(path, source, kind=kind, scope=scope, bind=bind)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    try:
        view.table.selectRow(1)
        wait_for_jobs(view)
        assert view.purpose.currentData() is None
        assert view.purpose.findData("repayment") == -1
        assert view._current().status in view.status.text()
        assert not view.batch.stage_button.isEnabled()
    finally:
        view.close()


def test_manage_categories_creates_compatible_category_and_preserves_review_edits(tmp_path, source, monkeypatch):
    path = tmp_path / "category.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    form(view)
    review_reason(view).setText("Authored interest review reason")
    wait_for_jobs(view)
    previous_date = view.accounting_date.text()

    def add_category(manager):
        wait_for_jobs(manager)
        assert manager.add_kind.currentData() == "expense"
        manager.add_name.setText("Loan servicing costs")
        manager.add_button.click()
        wait_for_jobs(manager)
        return QDialog.Rejected

    monkeypatch.setattr(CategoryDialog, "exec", add_category)
    try:
        view.manage_categories_button.click()
        wait_for_jobs(view)
        assert view.purpose.currentData() == "expense"
        assert review_reason(view).text() == "Authored interest review reason"
        assert view.accounting_date.text() == previous_date
        assert view._current().row_id == source_observation_reference(
            evidence, evidence.payload.accounts[0].rows[0].row_id
        )
        assert "Loan servicing costs" in view.category.currentText()
        assert review_action(view).isEnabled()
        with ProfileStore.open(path, read_only=True) as store:
            assert any(category.name == "Loan servicing costs" for category in store.category_accounts())
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        view.close()


def test_category_cancel_does_not_change_profile_or_review_choice(tmp_path, source, monkeypatch):
    path = tmp_path / "cancel.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    form(view)
    review_reason(view).setText("Retain reason on category cancel")
    wait_for_jobs(view)
    old_category = view.category.currentData()
    before = path.read_bytes()
    monkeypatch.setattr(CategoryDialog, "exec", lambda _manager: QDialog.Rejected)
    try:
        view.manage_categories_button.click()
        wait_for_jobs(view)
        assert path.read_bytes() == before
        assert view.category.currentData() == old_category and view.purpose.currentData() == "expense"
        assert review_reason(view).text() == "Retain reason on category cancel"
    finally:
        view.close()


def test_incompatible_new_category_is_not_selected_for_expense(tmp_path, source, monkeypatch):
    path = tmp_path / "incompatible.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    form(view)
    old_category = view.category.currentData()

    def add_income(manager):
        wait_for_jobs(manager)
        manager.add_kind.setCurrentIndex(manager.add_kind.findData("income"))
        manager.add_name.setText("A separate income category")
        manager.add_button.click()
        wait_for_jobs(manager)
        return QDialog.Rejected

    monkeypatch.setattr(CategoryDialog, "exec", add_income)
    try:
        view.manage_categories_button.click()
        wait_for_jobs(view)
        assert view.category.currentData() == old_category
        assert all("A separate income category" not in view.category.itemText(i) for i in range(view.category.count()))
    finally:
        view.close()


def test_shared_card_category_shortcut_preserves_explicit_corrected_date(tmp_path, monkeypatch):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.card_purchase_review import CardPurchaseReview

    from .test_card_purchase_review import _chase_profile

    path = tmp_path / "card-category.db"
    evidence = _chase_profile(path)
    with ProfileStore.open(path) as store:
        section = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    view = CardPurchaseReview(workspace, evidence.source_sha256)
    wait_for_jobs(view)
    view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    wait_for_jobs(view)
    view.table.selectRow(0)
    wait_for_jobs(view)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    wait_for_jobs(view)
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    wait_for_jobs(view)
    view.accounting_date.setText("2026-03-14")
    wait_for_jobs(view)
    review_reason(view).setText("Keep explicitly corrected card date")
    wait_for_jobs(view)

    def add_category(manager):
        wait_for_jobs(manager)
        manager.add_name.setText("Parking")
        manager.add_button.click()
        wait_for_jobs(manager)
        return QDialog.Rejected

    monkeypatch.setattr(CategoryDialog, "exec", add_category)
    try:
        view.manage_categories_button.click()
        wait_for_jobs(view)
        assert view.accounting_date.text() == "2026-03-14"
        assert review_reason(view).text() == "Keep explicitly corrected card date"
        assert view.purpose.currentData() == "expense" and "Parking" in view.category.currentText()
        assert review_action(view).isEnabled() and not workspace.preferences().allow_assumed_posting_dates
        with ProfileStore.open(path, read_only=True) as store:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        view.close()


def test_register_confirmation_keeps_reviewed_basis_when_nested_events_refresh_view(tmp_path, source, monkeypatch):
    from parsetrail.core.profile_store import FinancialAccount
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "nested-refresh.db"
    evidence, _bank = profile(path, source)
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    form(view)
    warnings = []

    def concurrent_refresh(*_args, **_kwargs):
        with ProfileStore.open(path) as store:
            store.update_financial_account(
                FinancialAccount("register", "Changed while confirming", "liability", "synthetic")
            )
        view.refresh(
            selected_row_id=source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id)
        )
        wait_for_jobs(view)
        return True

    monkeypatch.setattr("parsetrail.gui.ordinary_change_presentation.confirm_changes", concurrent_refresh)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(True))
    try:
        stage_and_confirm(view)
        wait_for_jobs(view)
        assert warnings
        with ProfileStore.open(path, read_only=True) as store:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        view.close()


def test_repayment_posted_elsewhere_shows_history_and_no_pending_category(tmp_path, source, monkeypatch):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui import transfer_review
    from PySide6.QtCore import Qt

    path = tmp_path / "reviewed-elsewhere.db"
    evidence, bank = profile(path, source)
    ws = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    payment = (
        evidence.payload.accounts[0]
        .rows[1]
        .model_copy(
            update={"row_id": source_observation_reference(evidence, evidence.payload.accounts[0].rows[1].row_id)}
        )
    )
    with ProfileStore.open(path) as store:
        store.post_reviewed_transfer(
            bank, payment.row_id, preferences=ws.preferences(), reason="Confirmed whole-liability repayment"
        )
    view = dialog(path, evidence.source_sha256)
    wait_for_jobs(view)
    focused = []

    class Transfer:
        def __init__(self, _workspace, _parent, *, focus_row_id):
            focused.append(focus_row_id)

        def exec(self):
            return QDialog.Rejected

    monkeypatch.setattr(transfer_review, "TransferReview", Transfer)
    try:
        view.table.selectRow(1)
        wait_for_jobs(view)
        assert view.model.data(view.model.index(1, 6), Qt.DisplayRole) == "Reviewed elsewhere"
        capability = view._change_capabilities[payment.row_id]
        assert not capability.can_classify and capability.owning_workflow == "transfer"
        assert not view.category.isEnabled() and not view.batch.stage_button.isEnabled()
        assert review_action(view).text() == "Open transfer review" and review_action(view).isEnabled()
        before = path.read_bytes()
        view.action_button.click()
        wait_for_jobs(view)
        assert focused == [payment.row_id] and path.read_bytes() == before
    finally:
        view.close()
