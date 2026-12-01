"""Purpose review and explicit built-in authoring use disposable actual profiles."""

from __future__ import annotations

import gc
import hashlib
import sqlite3
from datetime import date
from threading import Event

import pytest
from parsetrail.core.card_lines import parse_card_lines
from parsetrail.core.card_source_output import from_card
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace

from devtools.parser_engine_pilot.test_card_lines import pages
from devtools.parser_engine_pilot.test_card_source_output import DEFINITION as CARD_DEFINITION

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_cash_activity_review import DEFINITION, SOURCE


def _dispose(dialog, app):
    """Keep fixture ownership until actual GUI-thread native destruction."""
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QThread
    from shiboken6 import isValid

    wait_for_jobs(dialog)
    assert gc.isenabled() and QThread.currentThread() == app.thread()
    children = tuple(dialog.findChildren(QObject))
    destroyed_on = []
    dialog.destroyed.connect(lambda *_args: destroyed_on.append(QThread.currentThread()), Qt.DirectConnection)
    if hasattr(dialog, "batch"):
        dialog.batch.staged.clear()
        dialog.reason.clear()
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert destroyed_on == [app.thread()]
    assert not isValid(dialog) and all(not isValid(child) for child in children)
    gc.collect()
    assert gc.isenabled()


def _preferences(profile, *, assumed=False):
    path = profile.with_suffix(".preferences.json")
    save_preferences(isolated_preferences(path), Preferences(False, assumed))
    return path


@pytest.fixture
def app(monkeypatch, qapp):
    from PySide6.QtWidgets import QMessageBox

    def unexpected(_parent, title, message):
        pytest.fail(f"{title}: {message}")

    monkeypatch.setattr(QMessageBox, "warning", unexpected)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    return qapp


def _profile(profile, kind="cash", *, categories=True):
    if kind == "cash":
        source, definition = SOURCE, DEFINITION
        evidence = build_source_evidence(source, definition, suffix=".csv")
    else:
        source, definition = b"%PDF-synthetic-purpose-review", CARD_DEFINITION
        text = [page.replace("PAYMENT", "MERCHANT CREDIT") for page in pages()]
        lines = page_lines(source, text, extraction_library="synthetic-pdf-1")
        evidence = from_card(parse_card_lines(definition, lines), lines)
    with ProfileStore.create(profile) as store:
        store.import_source(source, definition, evidence, suffix=".csv" if kind == "cash" else ".pdf")
        add_test_financial_account(
            store,
            FinancialAccount("financial", "Reviewed account", "asset" if kind == "cash" else "liability", "synthetic"),
        )
        if categories:
            for category_kind in ("expense", "income"):
                for variant in ("a", "b"):
                    store.add_category_account(
                        f"{category_kind}:{variant}", f"{category_kind.title()} {variant}", category_kind
                    )
        if kind == "cash":
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "financial")
        else:
            account = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, account.source_identity, account.source_identity_form, "financial"
            )
    return evidence


def _dialog(profile, evidence, kind):
    if kind == "cash":
        from parsetrail.gui.cash_activity_review import CashActivityReview

        view = CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(_preferences(profile))
        )
        wait_for_jobs(view)
        view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
        return view
    from parsetrail.gui.card_purchase_review import CardPurchaseReview

    workspace = Workspace.open(
        profile,
        profile.parent / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(_preferences(profile, assumed=True)),
    )
    workspace.set_allow_assumed_posting_dates(True)
    view = CardPurchaseReview(workspace, evidence.source_sha256)
    wait_for_jobs(view)
    view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    return view


def _choose(dialog, purpose, category):
    dialog.purpose.setCurrentIndex(dialog.purpose.findData(purpose))
    dialog.category.setCurrentIndex(dialog.category.findData(category))
    review_reason(dialog).setText("Inspected immutable source and explicitly reviewed this purpose")


@pytest.mark.parametrize("kind", ["cash", "card"])
@pytest.mark.parametrize("purpose", ["expense", "expense_refund", "income", "income_adjustment"])
def test_explicit_purpose_and_category_cancel_post_correct_class_and_exact_effects(
    tmp_path, app, monkeypatch, kind, purpose
):
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "purposes.db"
    evidence = _profile(profile, kind)
    dialog = _dialog(profile, evidence, kind)
    wait_for_jobs(dialog)
    row_index = 0 if purpose in {"expense", "income_adjustment"} else 1
    category_kind = "expense" if purpose in {"expense", "expense_refund"} else "income"
    try:
        dialog.table.selectRow(row_index)
        wait_for_jobs(dialog)
        row = dialog.model.rows[row_index]
        assert row.purpose is None and purpose in row.allowed_purposes
        assert dialog.purpose.currentData() is None and dialog.category.currentData() is None
        assert not review_action(dialog).isEnabled()
        _choose(dialog, purpose, f"{category_kind}:a")
        assert review_action(dialog).isEnabled()
        assert dialog.category.findData(f"{'income' if category_kind == 'expense' else 'expense'}:a") == -1
        before = hashlib.sha256(profile.read_bytes()).hexdigest()
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        questions = []

        def accept(_parent, _title, message):
            questions.append(message)
            return QMessageBox.Yes

        monkeypatch.setattr(QMessageBox, "question", accept)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        posted = dialog.model.rows[row_index]
        assert posted.purpose == purpose and posted.entry_key is not None
        assert purpose.replace("_", " ").capitalize() in questions[0]
        assert "Saved: Needs review" in questions[0] and "Proposed:" in questions[0]
        assert "Shared reason for all 1 rows:" in questions[0]
        assert f"{category_kind.title()} a" in questions[0] and "debit signed" in questions[0]
        assert dialog.purpose.isEnabled() and dialog.purpose.findData(purpose) >= 0
        if kind == "card":
            dialog.workspace.set_allow_assumed_posting_dates(False)
            dialog.refresh(selected_row_id=posted.row_id)
            wait_for_jobs(dialog)
            assert not dialog.assumed_dates.isChecked()
        dialog.table.selectRow(row_index)
        wait_for_jobs(dialog)
        _choose(dialog, purpose, f"{category_kind}:b")
        review_reason(dialog).setText("Correct category while retaining purpose and class")
        wait_for_jobs(dialog)
        before_correction = hashlib.sha256(profile.read_bytes()).hexdigest()
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
        stage_and_confirm(dialog)
        assert dialog.batch.staged and hashlib.sha256(profile.read_bytes()).hexdigest() == before_correction
        assert dialog.model.rows[row_index].category_id == f"{category_kind}:a"
        monkeypatch.setattr(QMessageBox, "question", accept)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert "1 reversals" in questions[1] and "1 new entries" in questions[1]
        assert "Saved:" in questions[1] and "Proposed:" in questions[1]
        assert f"{category_kind.title()} a" in questions[1] and f"{category_kind.title()} b" in questions[1]
        assert "saved date preserved" in questions[1]
        assert "Net entries by account (debit signed):" in questions[1]
        assert "Reviewed account $0.00" in questions[1]
        assert dialog.model.rows[row_index].purpose == purpose
        assert dialog.model.rows[row_index].category_id == f"{category_kind}:b"
        with ProfileStore.open(profile, read_only=True) as store:
            summary = store.reviewed_category_summary(
                kind=category_kind, start=date(2026, 1, 1), end=date(2026, 12, 31)
            )
            assert summary.total_minor == row.amount_minor * (-1 if category_kind == "expense" else 1)
            assert store._active_consumed() == {posted.row_id: row.amount_minor}
            assert store.load_import(evidence.source_sha256).evidence == evidence
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("kind", ["cash", "card"])
def test_atomic_purpose_change_then_explicit_return_and_fresh_review(tmp_path, app, monkeypatch, kind):
    """Saved purpose changes have exact reversal/replacement consent in one set."""
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "change-purpose.db"
    evidence = _profile(profile, kind)
    dialog = _dialog(profile, evidence, kind)
    try:
        dialog.table.selectRow(1)
        wait_for_jobs(dialog)
        _choose(dialog, "expense_refund", "expense:a")
        stage_and_confirm(dialog)
        original = dialog.model.rows[1].entry_key
        row = dialog.model.rows[1]
        dialog.table.selectRow(1)
        wait_for_jobs(dialog)
        assert dialog.purpose.isEnabled() and dialog.purpose.findData("income") >= 0
        _choose(dialog, "income", "income:a")
        review_reason(dialog).setText("Reinterpret the inspected credit as income, with its saved date preserved")
        before = hashlib.sha256(profile.read_bytes()).hexdigest()
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
        stage_and_confirm(dialog)
        assert dialog.model.rows[1].entry_key == original and dialog.batch.staged
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        confirmations = []

        def accept(_parent, _title, message):
            confirmations.append(message)
            return QMessageBox.Yes

        monkeypatch.setattr(QMessageBox, "question", accept)
        stage_and_confirm(dialog)
        revised = dialog.model.rows[1]
        assert revised.purpose == "income" and revised.category_id == "income:a"
        assert revised.entry_key not in {None, original}
        assert "Saved: Expense refund / Expense a" in confirmations[0]
        assert "Proposed: Income / Income a" in confirmations[0]
        assert "1 reversals" in confirmations[0] and "1 new entries" in confirmations[0]
        assert "Reviewed account $0.00" in confirmations[0] and "saved date preserved" in confirmations[0]
        with ProfileStore.open(profile, read_only=True) as store:
            assert store._active_consumed() == {row.row_id: row.amount_minor}
            assert len(store._active_journal_entries()) == 1
            assert store.connection.execute(
                "SELECT SUM(p.amount_minor) FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
                "WHERE a.key='financial'"
            ).fetchone() == (row.amount_minor,)

        # Returning to Needs review is another explicit supported choice; it
        # withdraws the active interpretation and never changes source facts.
        dialog.table.selectRow(1)
        wait_for_jobs(dialog)
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        review_reason(dialog).setText("Return this income classification for another explicit review")
        stage_and_confirm(dialog)
        assert dialog.model.rows[1].entry_key is None
        with ProfileStore.open(profile, read_only=True) as store:
            assert store._active_consumed() == {} and store._active_journal_entries() == ()
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("classify"))
        _choose(dialog, "income", "income:b")
        stage_and_confirm(dialog)
        assert dialog.model.rows[1].purpose == "income"
        assert dialog.model.rows[1].entry_key not in {None, original, revised.entry_key}
        with ProfileStore.open(profile, read_only=True) as store:
            assert (
                store.reviewed_category_summary(
                    kind="expense", start=date(2026, 1, 1), end=date(2026, 12, 31)
                ).total_minor
                == 0
            )
            assert (
                store.reviewed_category_summary(
                    kind="income", start=date(2026, 1, 1), end=date(2026, 12, 31)
                ).total_minor
                == row.amount_minor
            )
            assert store._active_consumed() == {row.row_id: row.amount_minor}
            assert store.load_import(evidence.source_sha256).evidence == evidence
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("kind", ["cash", "card"])
def test_stale_purpose_form_refreshes_without_posting_and_retains_authored_choices(tmp_path, app, monkeypatch, kind):
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "stale-purpose.db"
    evidence = _profile(profile, kind)
    dialog = _dialog(profile, evidence, kind)
    wait_for_jobs(dialog)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    try:
        dialog.table.selectRow(1)
        wait_for_jobs(dialog)
        _choose(dialog, "expense_refund", "expense:a")
        with ProfileStore.open(profile) as store:
            store.rename_category_account("expense:a", "Concurrent category rename")
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert warnings and dialog.model.rows[1].entry_key is None
        assert dialog.purpose.currentData() == "expense_refund" and dialog.category.currentData() == "expense:a"
        assert dialog.batch.staged and "staged choices are kept" in dialog.operation_status.text()
        assert review_reason(dialog).text() == "Inspected immutable source and explicitly reviewed this purpose"
        with ProfileStore.open(profile, read_only=True) as store:
            assert not store._active_consumed()
        # The error belongs to the failed attempt, not every later reload.
        dialog.refresh(selected_row_id=dialog.model.rows[1].row_id)
        wait_for_jobs(dialog)
        assert dialog.category.currentText() == "Concurrent category rename"
        assert "error" not in dialog.operation_status.text()
        assert dialog.purpose.currentData() == "expense_refund" and dialog.category.currentData() == "expense:a"
    finally:
        _dispose(dialog, app)


def test_seeded_builtin_is_fixed_and_custom_same_name_remains_distinct(tmp_path, app):
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtCore import Qt

    profile = tmp_path / "builtins.db"
    with ProfileStore.create(profile) as store:
        store.add_category_account("expense:custom-interest", "Loan interest", "expense")
    before = hashlib.sha256(profile.read_bytes()).hexdigest()
    dialog = CategoryDialog(profile, preferences_paths=isolated_preferences(_preferences(profile)))
    wait_for_jobs(dialog)
    try:
        assert dialog.categories.count() == 2 and dialog.builtin.currentData() is None
        assert not dialog.add_builtin_button.isEnabled()
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        items = {
            dialog.categories.item(index).data(Qt.UserRole): dialog.categories.item(index)
            for index in range(dialog.categories.count())
        }
        assert "Custom:" in items["expense:custom-interest"].text()
        dialog.begin_add()
        dialog.builtin.setCurrentIndex(dialog.builtin.findData("builtin:loan-interest"))
        assert not dialog.add_builtin_button.isEnabled()
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        dialog.cancel_add_button.click()
        dialog.categories.setCurrentItem(items["builtin:loan-interest"])
        wait_for_jobs(dialog)
        assert dialog.categories.currentItem().data(Qt.UserRole) == "builtin:loan-interest"
        assert "Built-in" in dialog.categories.currentItem().text()
        assert not dialog.rename_button.isEnabled() and dialog.rename_name.isReadOnly()
        assert "fixed" in dialog.identity_details.text()
        assert not dialog.add_builtin_button.isEnabled()
        custom = next(
            dialog.categories.item(index)
            for index in range(dialog.categories.count())
            if dialog.categories.item(index).data(Qt.UserRole) == "expense:custom-interest"
        )
        dialog.categories.setCurrentItem(custom)
        wait_for_jobs(dialog)
        assert not dialog.rename_button.isEnabled() and not dialog.rename_name.isReadOnly()
        assert dialog.rename_name.text() == "Loan interest"
        assert dialog.rename_name.property("formState") == "saved"
        dialog.rename_name.setText("My loan interest")
        assert dialog.rename_button.isEnabled()
        assert dialog.rename_name.property("formState") == "ready"
        dialog.rename_name.setText("Loan interest")
        assert not dialog.rename_button.isEnabled()
        assert dialog.rename_name.property("formState") == "saved"
        with ProfileStore.open(profile, read_only=True) as store:
            assert [(item.id, item.name, item.kind) for item in store.category_accounts()] == [
                ("builtin:loan-interest", "Loan interest", "expense"),
                ("expense:custom-interest", "Loan interest", "expense"),
            ]
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        _dispose(dialog, app)


def test_only_builtin_category_is_never_selected_by_default_for_ordinary_spending(tmp_path, app):
    profile = tmp_path / "no-default.db"
    evidence = _profile(profile, categories=False)
    with ProfileStore.open(profile) as store:
        store.ensure_builtin_category("builtin:loan-interest")
    before = hashlib.sha256(profile.read_bytes()).hexdigest()
    dialog = _dialog(profile, evidence, "cash")
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        assert dialog.purpose.currentData() is None and dialog.category.currentData() is None
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        wait_for_jobs(dialog)
        assert dialog.category.count() == 2 and dialog.category.currentData() is None
        assert "Built-in" in dialog.category.itemText(dialog.category.findData("builtin:loan-interest"))
        review_reason(dialog).setText("No category has been explicitly selected")
        wait_for_jobs(dialog)
        assert not review_action(dialog).isEnabled()
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("trigger", ["month", "save"])
def test_builtin_corruption_after_show_clears_budget_target_and_controls(tmp_path, app, monkeypatch, trigger):
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "corrupt-builtin.db"
    with ProfileStore.create(profile) as store:
        store.ensure_builtin_category("builtin:loan-interest")
        store.set_category_budget_rate("builtin:loan-interest", date(2026, 1, 1), 2500)
    dialog = CategoryDialog(profile, preferences_paths=isolated_preferences(_preferences(profile)))
    wait_for_jobs(dialog)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    try:
        dialog.show()
        app.processEvents()
        item = next(
            dialog.categories.item(index)
            for index in range(dialog.categories.count())
            if dialog.categories.item(index).data(Qt.UserRole) == "builtin:loan-interest"
        )
        dialog.categories.setCurrentItem(item)
        wait_for_jobs(dialog)
        assert dialog.budget_history.count() == 1 and "$25.00" in dialog.budget_current.text()
        dialog.budget_amount.setText("99.00")
        with sqlite3.connect(profile) as connection:
            assert (
                connection.execute(
                    "UPDATE Accounts SET name='Corrupted builtin name' WHERE key='builtin:loan-interest'"
                ).rowcount
                == 1
            )
        if trigger == "month":
            dialog.budget_month.setDate(dialog.budget_month.date().addMonths(1))
        else:
            dialog.budget_save.click()
        wait_for_jobs(dialog)
        if trigger == "save":
            assert warnings
        assert dialog.budget_history.count() == 0
        assert "unavailable" in dialog.budget_current.text()
        assert dialog.budget_amount.text() == ""
        assert not dialog.budget_save.isEnabled() and not dialog.budget_clear.isEnabled()
        assert dialog.categories.count() == 0
        assert not dialog.rename_button.isEnabled() and not dialog.add_button.isEnabled()
        assert not dialog.add_builtin_button.isEnabled() and not dialog._readable
        assert "could not be read" in dialog.status.text()
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("failure", ["current-read", "before-save"])
def test_budget_failure_distinguishes_confirmed_save_and_retained_unsaved_draft(
    tmp_path, app, monkeypatch, failure, journey_artifacts
):
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "budget-outcome.db"
    month = date(2026, 1, 1)
    with ProfileStore.create(profile) as store:
        store.add_category_account("expense:food", "Food", "expense")
        store.set_category_budget_rate("expense:food", month, 2500)
    dialog = CategoryDialog(
        profile,
        initial_month=month,
        selected_category_id="expense:food",
        preferences_paths=isolated_preferences(_preferences(profile)),
    )
    dialog.resize(900, 672)
    dialog.show()
    wait_for_jobs(dialog)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))

    def unavailable(*_args, **_kwargs):
        raise OSError("Synthetic current budget read unavailable")

    def refused(*_args, **_kwargs):
        raise ValueError("Synthetic budget refused before saving")

    try:
        dialog.budget_amount.setText("63.00")
        assert dialog.budget_save.isEnabled()
        with monkeypatch.context() as patch:
            if failure == "current-read":
                patch.setattr(ProfileStore, "category_budget_history", unavailable)
            else:
                patch.setattr(ProfileStore, "set_category_budget_rate", refused)
            dialog.budget_save.click()
            wait_for_jobs(dialog)
        with ProfileStore.open(profile, read_only=True) as store:
            target = next(item for item in store.category_budget_targets(month) if item.category_id == "expense:food")
            assert target.amount_minor == (6300 if failure == "current-read" else 2500)
            assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
        if failure == "current-read":
            assert "Budget saved from January 2026" in dialog.status.text()
            assert "could not refresh" in dialog.status.text()
            assert dialog.budget_amount.text() == "" and dialog.budget_history.count() == 0
            assert not dialog.budget_save.isEnabled() and dialog._readable
            assert not warnings
        else:
            assert warnings and "refused before saving" in warnings[0]
            assert dialog.budget_amount.text() == "63.00"
            assert "$25.00" in dialog.budget_current.text()
            assert dialog._readable and dialog.budget_save.isEnabled()
            assert "Budget saved" not in dialog.status.text()
        JourneyArtifacts(journey_artifacts, app, (900, 672)).capture("budget-" + failure, dialog)
        if failure == "current-read":
            with ProfileStore.open(profile, read_only=True) as store:
                history = store.category_budget_history("expense:food")
            dialog.retry_button.click()
            wait_for_jobs(dialog)
            assert "Budget saved from January 2026" in dialog.status.text()
            assert "could not refresh" not in dialog.status.text()
            assert "$63.00" in dialog.budget_current.text() and not dialog.retry_button.isVisible()
            with ProfileStore.open(profile, read_only=True) as store:
                assert store.category_budget_history("expense:food") == history
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("failure", ["budget-only", "category-list"])
def test_retry_current_state_recovers_selected_category_and_unsaved_draft_without_writing(
    tmp_path, app, monkeypatch, qtbot, failure, journey_artifacts
):
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtCore import Qt

    profile = tmp_path / "budget-retry.db"
    month = date(2026, 1, 1)
    with ProfileStore.create(profile) as store:
        store.add_category_account("expense:food", "Food", "expense")
        store.set_category_budget_rate("expense:food", month, 2500)
    dialog = CategoryDialog(
        profile,
        initial_month=month,
        selected_category_id="expense:food",
        preferences_paths=isolated_preferences(_preferences(profile)),
    )
    dialog.resize(900, 672)
    dialog.show()
    wait_for_jobs(dialog)
    before = hashlib.sha256(profile.read_bytes()).hexdigest()

    def unavailable(*_args, **_kwargs):
        raise OSError("Synthetic transient read failure")

    try:
        dialog.budget_amount.setText("63.00")
        assert dialog.budget_save.isEnabled()
        with monkeypatch.context() as patch:
            if failure == "budget-only":
                patch.setattr(ProfileStore, "category_budget_history", unavailable)
                dialog.budget_month.setDate(dialog.budget_month.date().addMonths(1))
            else:
                patch.setattr(ProfileStore, "category_accounts", unavailable)
                dialog.refresh()
            wait_for_jobs(dialog)
        assert dialog.retry_button.isVisible() and dialog.retry_button.isEnabled()
        assert dialog.budget_amount.text() == "" and dialog.budget_history.count() == 0
        assert not dialog.budget_amount.isEnabled() and not dialog.budget_month.isEnabled()
        assert "unavailable" in dialog.budget_current.text() and not dialog.budget_save.isEnabled()
        artifacts = JourneyArtifacts(journey_artifacts, app, (900, 672))
        artifacts.capture(f"{failure}-retry-available", dialog)
        qtbot.mouseClick(dialog.retry_button, Qt.LeftButton)
        wait_for_jobs(dialog)
        assert not dialog.retry_button.isVisible()
        assert dialog.categories.currentItem().data(Qt.UserRole) == "expense:food"
        assert dialog.budget_amount.text() == "63.00" and dialog.budget_save.isEnabled()
        assert dialog.budget_amount.isEnabled() and dialog.budget_month.isEnabled()
        assert "$25.00" in dialog.budget_current.text() and dialog.budget_history.count() == 1
        assert "Loading" not in dialog.status.text() and dialog._readable
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        with ProfileStore.open(profile, read_only=True) as store:
            assert len(store.category_budget_history("expense:food")) == 1
            assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
        artifacts.capture(f"{failure}-draft-recovered-without-save", dialog)
    finally:
        _dispose(dialog, app)


@pytest.mark.parametrize("trigger", ["retry", "category-switch"])
def test_repeated_slow_budget_failure_keeps_recovered_draft_disabled_until_success(
    tmp_path, app, monkeypatch, qtbot, trigger, journey_artifacts
):
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtCore import Qt

    profile = tmp_path / "repeated-budget-read.db"
    month = date(2026, 1, 1)
    with ProfileStore.create(profile) as store:
        for category in ("food", "travel"):
            store.add_category_account("expense:" + category, category.title(), "expense")
        store.set_category_budget_rate("expense:food", month, 2500)
    dialog = CategoryDialog(
        profile,
        initial_month=month,
        selected_category_id="expense:food",
        preferences_paths=isolated_preferences(_preferences(profile)),
    )
    dialog.resize(900, 672)
    dialog.show()
    wait_for_jobs(dialog)
    before = hashlib.sha256(profile.read_bytes()).hexdigest()
    entered, release = Event(), Event()

    def unavailable(*_args, **_kwargs):
        raise OSError("Synthetic first budget read failure")

    def delayed_failure(*_args, **_kwargs):
        entered.set()
        assert release.wait(5)
        raise OSError("Synthetic repeated budget read failure")

    try:
        dialog.budget_amount.setText("63.00")
        with monkeypatch.context() as patch:
            patch.setattr(ProfileStore, "category_budget_history", unavailable)
            dialog.budget_month.setDate(dialog.budget_month.date().addMonths(1))
            wait_for_jobs(dialog)
        with monkeypatch.context() as patch:
            patch.setattr(ProfileStore, "category_budget_history", delayed_failure)
            if trigger == "retry":
                qtbot.mouseClick(dialog.retry_button, Qt.LeftButton)
            else:
                items = {
                    dialog.categories.item(index).data(Qt.UserRole): dialog.categories.item(index)
                    for index in range(dialog.categories.count())
                }
                dialog.categories.setCurrentItem(items["expense:travel"])
                assert not dialog.budget_amount.isEnabled() and not dialog.budget_month.isEnabled()
                dialog.categories.setCurrentItem(items["expense:food"])
            qtbot.waitUntil(entered.is_set, timeout=5000)
            assert dialog.budget_amount.text() == "63.00"
            assert not dialog.budget_amount.isEnabled() and not dialog.budget_month.isEnabled()
            assert not dialog.budget_save.isEnabled()
            JourneyArtifacts(journey_artifacts, app, (900, 672)).capture(
                trigger + "-draft-disabled-during-read", dialog
            )
            release.set()
            wait_for_jobs(dialog)
        assert dialog.budget_amount.text() == "" and not dialog.budget_amount.isEnabled()
        qtbot.mouseClick(dialog.retry_button, Qt.LeftButton)
        wait_for_jobs(dialog)
        assert dialog.categories.currentItem().data(Qt.UserRole) == "expense:food"
        assert dialog.budget_amount.text() == "63.00" and dialog.budget_amount.isEnabled()
        assert "$25.00" in dialog.budget_current.text() and dialog.budget_save.isEnabled()
        assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
        with ProfileStore.open(profile, read_only=True) as store:
            assert len(store.category_budget_history("expense:food")) == 1
            assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    finally:
        release.set()
        _dispose(dialog, app)
