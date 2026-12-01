"""Reviewed card purchases use source rows once and correct dates append-only."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.card_lines import parse_card_lines
from parsetrail.core.card_source_output import from_card
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.table_card_source_output import from_anchored_card
from parsetrail.core.workspace import Workspace

from devtools.parser_engine_pilot.test_card_lines import pages
from devtools.parser_engine_pilot.test_card_source_output import DEFINITION as CHASE_DEFINITION
from devtools.parser_engine_pilot.test_table_card_source_output import DEFINITION as CITI_DEFINITION
from devtools.parser_engine_pilot.test_table_card_source_output import SOURCE as CITI_SOURCE
from devtools.parser_engine_pilot.test_table_card_source_output import evidence as citi_channels

from .institution_helpers import add_test_financial_account
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .qt_owned_windows import owned_windows as owned_windows
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_ordinary_review_async import wait_for_review


def _chase_profile(path: Path):
    source = b"%PDF-card-purchase-test"
    lines = page_lines(source, pages(), extraction_library="synthetic-pdf-1")
    evidence = from_card(parse_card_lines(CHASE_DEFINITION, lines), lines)
    with ProfileStore.create(path) as store:
        store.import_source(source, CHASE_DEFINITION, evidence, suffix=".pdf")
        add_test_financial_account(store, FinancialAccount("card", "Card", "liability", "chase"))
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:travel", "Travel", "expense")
        store.add_category_account("income:other", "Other income", "income")
    return evidence


def test_assumed_card_date_requires_global_choice_or_explicit_different_date(tmp_path: Path) -> None:
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    purchase, payment = evidence.payload.accounts[0].rows
    purchase_ref = source_observation_reference(evidence, purchase.row_id)
    payment_ref = source_observation_reference(evidence, payment.row_id)
    with ProfileStore.open(path) as store:
        assert store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())[0].status == (
            "Assign a financial account first"
        )
        source_account = evidence.payload.accounts[0]
        store.bind_source_account(
            evidence.source_sha256, source_account.source_identity, source_account.source_identity_form, "card"
        )
        rows = store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())
        assert rows[0].source_date == "2026-03-15"
        assert rows[0].posting_candidate == "2026-03-16"
        assert rows[0].date_provenance == "assumed"
        assert rows[0].status == "Enable assumed dates or enter a corrected date"
        assert rows[1].status == "Enable assumed dates or enter a corrected date"
        assert rows[1].purpose is None and rows[1].allowed_purposes == ("expense_refund", "income")
        with pytest.raises(ProfileFormatError, match="card_purchase_assumed_date_disabled"):
            store.post_reviewed_card_purchase(
                purchase_ref, "expense:food", reason="Reviewed charge", preferences=Preferences()
            )
        with pytest.raises(ProfileFormatError, match="card_purchase_assumed_date_disabled"):
            store.post_reviewed_card_purchase(
                purchase_ref,
                "expense:food",
                reason="Reviewed charge",
                preferences=Preferences(),
                accounting_date=date(2026, 3, 16),
            )
        with pytest.raises(ProfileFormatError, match="card_category_purpose_invalid"):
            store.post_reviewed_card_purchase(
                payment_ref, "expense:food", reason="Wrong sign", preferences=Preferences(True, True)
            )
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
        key = store.post_reviewed_card_purchase(
            purchase_ref,
            "expense:food",
            reason="Reviewed date from statement",
            preferences=Preferences(),
            accounting_date=date(2026, 3, 17),
        )
        assert key == f"review:card:expense:{purchase_ref}"
        assert store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())[0].effective_date == (
            "2026-03-17"
        )
    with ProfileStore.open(path, read_only=True) as store:
        entry = json.loads(
            store.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (key,)).fetchone()[0]
        )
        assert entry["posting_date"] == "2026-03-17"
        assert [(item["account_id"], item["amount_minor"]) for item in entry["postings"]] == [
            ("card", -1000),
            ("expense:food", 1000),
        ]
        assert store._active_consumed() == {purchase_ref: -1000}
        assert store.load_import(evidence.source_sha256).evidence == evidence


def test_card_date_and_category_correction_preserves_source_and_allocation(tmp_path: Path) -> None:
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    purchase = evidence.payload.accounts[0].rows[0]
    purchase_ref = source_observation_reference(evidence, purchase.row_id)
    with ProfileStore.open(path) as store:
        source_account = evidence.payload.accounts[0]
        store.bind_source_account(
            evidence.source_sha256, source_account.source_identity, source_account.source_identity_form, "card"
        )
        original = store.post_reviewed_card_purchase(
            purchase_ref, "expense:food", reason="Reviewed guess", preferences=Preferences(False, True)
        )
        assert (
            store.post_reviewed_card_purchase(
                purchase_ref, "expense:food", reason="Reviewed guess", preferences=Preferences(False, True)
            )
            == original
        )
        with pytest.raises(ProfileFormatError, match="card_correction_requires_changed_category_or_date"):
            store.correct_reviewed_card_purchase(original, "expense:food", reason="No change")
        corrected = store.correct_reviewed_card_purchase(
            original, "expense:food", reason="Corrected posting date", accounting_date=date(2026, 4, 1)
        )
        assert (
            store.correct_reviewed_card_purchase(
                original, "expense:food", reason="Corrected posting date", accounting_date=date(2026, 4, 1)
            )
            == corrected
        )
        with pytest.raises(ProfileFormatError, match="card_correction_conflicts_with_prior_decision"):
            store.correct_reviewed_card_purchase(
                original, "expense:food", reason="Different", accounting_date=date(2026, 3, 18)
            )
        with pytest.raises(ProfileFormatError, match="card_purchase_already_corrected"):
            store.post_reviewed_card_purchase(
                purchase_ref, "expense:food", reason="Reviewed guess", preferences=Preferences(False, True)
            )
        recategorized = store.correct_reviewed_card_purchase(corrected, "expense:travel", reason="Corrected category")
        assert recategorized != corrected
        assert store._active_consumed() == {purchase_ref: -1000}
        rows = store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())
        assert rows[0].status == "Posted: Travel" and rows[0].effective_date == "2026-04-01"
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 3, 1), end=date(2026, 4, 1)).total_minor
            == 0
        )
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 4, 1), end=date(2026, 5, 1)).total_minor
            == 1000
        )
        assert store.connection.execute("SELECT COUNT(*) FROM JournalCorrections").fetchone() == (2,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalAllocations").fetchone() == (3,)
    with ProfileStore.open(path, read_only=True) as store:
        entries = {
            key: json.loads(payload)
            for key, payload in store.connection.execute("SELECT key,payload FROM JournalEntries")
        }
        assert entries[original]["posting_date"] == "2026-03-16"
        assert entries[corrected]["posting_date"] == "2026-04-01"
        assert entries[recategorized]["posting_date"] == "2026-04-01"
        assert store.load_import(evidence.source_sha256).evidence == evidence


def test_printed_post_date_card_purchase_needs_no_assumption_toggle(tmp_path: Path) -> None:
    evidence = from_anchored_card(CITI_DEFINITION, *citi_channels())
    path = tmp_path / "printed.db"
    with ProfileStore.create(path) as store:
        store.import_source(CITI_SOURCE, CITI_DEFINITION, evidence, suffix=".pdf")
        add_test_financial_account(store, FinancialAccount("card", "Card", "liability", "citi"))
        store.add_category_account("expense:travel", "Travel", "expense")
        source_account = evidence.payload.accounts[0]
        store.bind_source_account(
            evidence.source_sha256, source_account.source_identity, source_account.source_identity_form, "card"
        )
        rows = store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())
        assert rows[0].status == "Ready for purpose review" and rows[0].purpose is None
        assert rows[1].date_provenance == "derived" and rows[1].status == "Ready for purpose review"
        key = store.post_reviewed_card_purchase(
            rows[1].row_id, "expense:travel", reason="Reviewed purchase", preferences=Preferences()
        )
        assert key.startswith("review:card:expense:")
        assert store._active_consumed() == {rows[1].row_id: -1000}


def test_card_review_dialog_preserves_saved_date_when_staging_category(
    tmp_path: Path, monkeypatch, qapp, owned_windows
) -> None:
    """Store date restatement stays distinct from the UI's date-preserving category change."""
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QMessageBox

    app = qapp
    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    with ProfileStore.open(path) as store:
        source_account = evidence.payload.accounts[0]
        store.bind_source_account(
            evidence.source_sha256, source_account.source_identity, source_account.source_identity_form, "card"
        )
    workspace = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    confirmations = []

    def confirm(_parent, _title, message):
        confirmations.append(message)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    window = owned_windows(WorkspaceWindow(workspace))
    wait_for_inventory(window)
    dialog = owned_windows(CardPurchaseReview(workspace, evidence.source_sha256, window))
    wait_for_review(dialog)

    def warning(_parent, title, message):
        pytest.fail(f"{title}: {message}")

    monkeypatch.setattr(QMessageBox, "warning", warning)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        assert window.card_review_button.isEnabled()
        dialog.show()
        dialog.table.selectRow(0)
        app.processEvents()
        assert not review_action(dialog).isEnabled()
        assert dialog.assumed_dates.isVisible()
        assert dialog.model.data(dialog.model.index(0, 1)) == "2026-03-16 (assumed)"
        dialog.assumed_dates.click()
        wait_for_review(dialog)
        assert workspace.preferences().allow_assumed_posting_dates
        assert dialog.purpose.currentData() is None and dialog.category.currentData() is None
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food"))
        review_reason(dialog).setText("Reviewed card charge")
        assert review_action(dialog).isEnabled()
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[0].status == "Posted: Food"
        assert dialog.model.rows[1].status == "Ready for purpose review" and dialog.model.rows[1].purpose is None
        with ProfileStore.open(path) as store:
            store.correct_reviewed_card_purchase(
                dialog.model.rows[0].entry_key,
                "expense:food",
                reason="Corrected posting date through its supported service",
                accounting_date=date(2026, 3, 17),
            )
        dialog.refresh(
            selected_row_id=source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id)
        )
        wait_for_review(dialog)
        assert dialog.model.rows[0].effective_date == "2026-03-17"
        assert dialog.accounting_date.isReadOnly()
        dialog.category.setCurrentIndex(dialog.category.findData("expense:travel"))
        review_reason(dialog).setText("Corrected category; retain reviewed date")
        assert review_action(dialog).isEnabled()
        stage_and_confirm(dialog)
        wait_for_review(dialog)
        assert dialog.model.rows[0].effective_date == "2026-03-17" and dialog.model.rows[0].status == "Posted: Travel"
        assert "1 reversals" in confirmations[1] and "1 new entries" in confirmations[1]
        assert "Expense / Food" in confirmations[1] and "Expense / Travel" in confirmations[1]
        assert "Accounting date: 2026-03-17" in confirmations[1]
        assert "Card $0.00" in confirmations[1]
        assert "Food -$10.00" in confirmations[1] and "Travel $10.00" in confirmations[1]
        dialog.table.selectRow(1)
        assert not review_action(dialog).isEnabled()
    finally:
        dialog.close()
        window.close()
        app.processEvents()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.connection.execute("SELECT COUNT(*) FROM JournalCorrections").fetchone() == (2,)
        assert store.load_import(evidence.source_sha256).evidence == evidence
