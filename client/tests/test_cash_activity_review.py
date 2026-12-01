"""The desktop review posts and corrects explicit asset cash categories."""

from __future__ import annotations

import os
from pathlib import Path

from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.table_bank_source_output import from_anchored_bank

from devtools.parser_engine_pilot.test_table_bank_source_output import DEFINITION as BANK_DEFINITION
from devtools.parser_engine_pilot.test_table_bank_source_output import SOURCE as BANK_SOURCE
from devtools.parser_engine_pilot.test_table_bank_source_output import evidence as bank_channels

from .institution_helpers import add_test_financial_account
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .qt_owned_windows import owned_windows as owned_windows
from .scoped_preferences_helpers import isolated_preferences
from .test_ordinary_review_async import wait_for_review

DEFINITION = (
    Path(__file__).parents[2] / "devtools" / "source_fixtures" / "synthetic-posted-cash-definition.json"
).read_bytes()
SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Coffee,-$4.00,$996.00\n"
    b"10/02/2026,Checking A,Deposit,$10.00,$1006.00\n"
)


def _preferences(profile):
    path = profile.with_suffix(".preferences.json")
    save_preferences(isolated_preferences(path), Preferences())
    return path


def test_cash_activity_dialog_keeps_unclassified_deposit_pending(tmp_path: Path, monkeypatch, owned_windows) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from parsetrail.gui.evidence_preview import EvidencePreview
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([])
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    profile = tmp_path / "fresh.db"
    with ProfileStore.create(profile) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:travel", "Travel", "expense")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog = owned_windows(
        CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(_preferences(profile))
        )
    )
    wait_for_review(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        previews = []

        def inspect_preview(view):
            previews.append(view.rows_model.rowCount())
            return 0

        monkeypatch.setattr(EvidencePreview, "exec", inspect_preview)
        before_preview = profile.read_bytes()
        dialog.preview_source_button.click()
        wait_for_review(dialog)
        assert previews == [2]
        assert profile.read_bytes() == before_preview
        assert dialog.model.rows[0].status == "Assign a financial account first"
        dialog.table.selectRow(0)
        wait_for_review(dialog)
        assert not dialog.batch.stage_button.isEnabled()
        assert dialog.action_button.isEnabled()
        with ProfileStore.open(profile) as store:
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        dialog.refresh()
        wait_for_review(dialog)
        assert [row.status for row in dialog.model.rows] == [
            "Ready for purpose review",
            "Ready for purpose review",
        ]
        dialog.table.selectRow(1)
        wait_for_review(dialog)
        assert dialog.purpose.currentData() is None and dialog.category.currentData() is None
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("income"))
        assert not review_action(dialog).isEnabled()
        assert dialog.category.count() == 1 and dialog.manage_categories_button.isEnabled()
        assert "Create an income category first" in dialog.status.text()
        assert "Manage categories" in dialog.status.text()
        dialog.table.selectRow(0)
        wait_for_review(dialog)
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food"))
        review_reason(dialog).setText("Reviewed purchase")
        assert review_action(dialog).isEnabled()
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[0].status == "Posted: Food"
        assert dialog.model.rows[1].status == "Ready for purpose review"
        assert review_action(dialog).text().startswith("Stage selected")
        renamed = "A Very Long Renamed Checking Account For Testing"
        with ProfileStore.open(profile) as store:
            store.update_financial_account(FinancialAccount("cash", renamed, "asset", "synthetic"))
        dialog.refresh(selected_row_id=source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        wait_for_review(dialog)
        dialog.show()
        app.processEvents()
        assert dialog.model.rows[0].financial_account == renamed
        from parsetrail.gui.review_columns import column_index
        from PySide6.QtCore import Qt

        account_column = column_index(dialog.model, "account")
        assert renamed in dialog.model.data(dialog.model.index(0, account_column), Qt.ToolTipRole)
        dialog.table.setColumnWidth(account_column, 320)
        dialog.refresh(selected_row_id=source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        wait_for_review(dialog)
        assert dialog.model.rows[0].financial_account == renamed
        assert dialog.table.columnWidth(account_column) == 320
        dialog.category.setCurrentIndex(dialog.category.findData("expense:travel"))
        review_reason(dialog).setText("Correct category")
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[0].status == "Posted: Travel"
        assert dialog.model.rows[1].status == "Ready for purpose review"
    finally:
        dialog.close()
        app.processEvents()
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (3,)
        assert store.connection.execute("SELECT count(*) FROM JournalCorrections").fetchone() == (1,)
        assert store._active_consumed() == {
            source_observation_reference(evidence, evidence.payload.rows[0].row_id): -400
        }
        assert store.load_import(evidence.source_sha256).evidence == evidence


def test_cash_activity_dialog_explicitly_posts_and_corrects_income(tmp_path: Path, monkeypatch, owned_windows) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([])
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    profile = tmp_path / "fresh.db"
    with ProfileStore.create(profile) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("income:pay", "Pay", "income")
        store.add_category_account("income:gift", "Gift", "income")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    confirmations = []

    def confirm(_dialog, _title, message):
        confirmations.append(message)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    dialog = owned_windows(
        CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(_preferences(profile))
        )
    )
    wait_for_review(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        dialog.table.selectRow(1)
        wait_for_review(dialog)
        assert dialog.purpose.currentData() is None and dialog.category.currentData() is None
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("income"))
        assert dialog.category.count() == 3
        assert dialog.category.findData("expense:food") == -1
        assert review_action(dialog).text().startswith("Stage selected")
        dialog.category.setCurrentIndex(dialog.category.findData("income:pay"))
        review_reason(dialog).setText("Confirmed income")
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[1].status == "Posted: Pay"
        assert any(
            "Income /" in message and "$10.00" in message and "debit signed" in message for message in confirmations
        )
        assert review_action(dialog).text().startswith("Stage selected")
        dialog.category.setCurrentIndex(dialog.category.findData("income:gift"))
        review_reason(dialog).setText("Correct classification")
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[1].status == "Posted: Gift"
        assert "Income / Pay" in confirmations[-1] and "Income / Gift" in confirmations[-1]
        assert "1 reversals" in confirmations[-1]
        assert dialog.model.rows[0].status == "Ready for purpose review"
    finally:
        dialog.close()
        app.processEvents()
    with ProfileStore.open(profile, read_only=True) as store:
        assert store._active_consumed() == {
            source_observation_reference(evidence, evidence.payload.rows[1].row_id): 1_000
        }


def test_bank_statement_rows_use_explicit_cash_review_dialog(tmp_path: Path, monkeypatch, owned_windows) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([])
    evidence = from_anchored_bank(BANK_DEFINITION, *bank_channels())
    account = evidence.payload.accounts[0]
    profile = tmp_path / "bank.db"
    with ProfileStore.create(profile) as store:
        store.import_source(BANK_SOURCE, BANK_DEFINITION, evidence, suffix=".pdf")
        add_test_financial_account(store, FinancialAccount("cash", "Savings", "asset", "lendingclub"))
        store.add_category_account("expense:other", "Other", "expense")
        store.add_category_account("income:interest", "Interest", "income")
        store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, "cash")
    confirmations = []

    def confirm(_dialog, _title, message):
        confirmations.append(message)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    dialog = owned_windows(
        CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(_preferences(profile))
        )
    )
    wait_for_review(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        assert [row.status for row in dialog.model.rows] == ["Ready for purpose review", "Ready for purpose review"]
        assert "account-total scope" in dialog.note.text()
        dialog.table.selectRow(0)
        wait_for_review(dialog)
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("income"))
        dialog.category.setCurrentIndex(dialog.category.findData("income:interest"))
        review_reason(dialog).setText("Confirmed interest")
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[0].status == "Posted: Interest"
        assert any(
            "Income /" in message and "$10.00" in message and "debit signed" in message for message in confirmations
        )
        dialog.table.selectRow(1)
        wait_for_review(dialog)
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        dialog.category.setCurrentIndex(dialog.category.findData("expense:other"))
        review_reason(dialog).setText("Reviewed withdrawal")
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[1].status == "Posted: Other"
    finally:
        dialog.close()
        app.processEvents()
    with ProfileStore.open(profile, read_only=True) as store:
        assert store._active_consumed() == {
            source_observation_reference(evidence, account.rows[0].row_id): 1_000,
            source_observation_reference(evidence, account.rows[1].row_id): -2_000,
        }
