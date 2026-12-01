"""Printed source identities need explicit, reversible ledger assignments."""

from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.synchrony_source_output import from_synchrony_table
from parsetrail.core.workspace import Workspace

from devtools.parser_engine_pilot.test_synchrony_source_output import DEFINITION as CARD_DEFINITION
from devtools.parser_engine_pilot.test_synchrony_source_output import SOURCE as CARD_SOURCE
from devtools.parser_engine_pilot.test_synchrony_source_output import channels as card_channels

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory

CASH_DEFINITION = (
    Path(__file__).parents[2] / "devtools" / "source_fixtures" / "synthetic-posted-cash-definition.json"
).read_bytes()
CASH_SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Coffee,-$4.00,$996.00\n"
    b"10/02/2026,Checking B,Tea,-$3.00,$997.00\n"
)


def test_identified_export_binds_only_selected_identity_and_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "fresh.db"
    evidence = build_source_evidence(CASH_SOURCE, CASH_DEFINITION, suffix=".csv")
    source_id = evidence.source_sha256
    with ProfileStore.create(path) as store:
        store.import_source(CASH_SOURCE, CASH_DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("checking-a", "Checking A", "asset", "synthetic"))
        add_test_financial_account(store, FinancialAccount("checking-b", "Checking B", "asset", "synthetic"))
        assert store.connection.execute("SELECT role,currency FROM Accounts WHERE key='checking-a'").fetchone() == (
            "financial",
            "USD",
        )
        assert store.connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='LedgerAccounts'"
        ).fetchone() == (0,)
        bindings = store.source_account_bindings(source_id)
        assert [(binding.source_identity, binding.ledger_account_id) for binding in bindings] == [
            ("Checking A", None),
            ("Checking B", None),
        ]
        form = bindings[0].source_identity_form
        with pytest.raises(ProfileFormatError, match="source_account_missing"):
            store.bind_source_account(source_id, "Checking C", form, "checking-a")
        with pytest.raises(ProfileFormatError, match="financial_account_missing"):
            store.bind_source_account(source_id, "Checking A", form, "missing")
        store.bind_source_account(source_id, "Checking A", form, "checking-a")
        assert [(binding.ledger_account_id, binding.basis) for binding in store.account_bindings(source_id)] == [
            ("checking-a", "source"),
            (None, None),
        ]
        assert not store.import_source(CASH_SOURCE, CASH_DEFINITION, evidence, suffix=".csv")
    with ProfileStore.open(path, read_only=True) as store:
        assert store.source_account_bindings(source_id)[0].ledger_account_id == "checking-a"
        assert store.load_import(source_id).evidence == evidence
        with pytest.raises(ProfileFormatError, match="profile_read_only"):
            store.clear_source_account_binding(source_id, "Checking A", form)
    with ProfileStore.open(path) as store:
        store.clear_source_account_binding(source_id, "Checking A", form)
        assert all(binding.ledger_account_id is None for binding in store.account_bindings(source_id))
        assert store.connection.execute("SELECT count(*) FROM sqlite_master WHERE name='LedgerEntries'").fetchone() == (
            0,
        )


def test_statement_identity_can_be_bound_without_changing_evidence(tmp_path: Path) -> None:
    path = tmp_path / "statement.db"
    evidence = from_synchrony_table(CARD_DEFINITION, *card_channels())
    source_id = evidence.source_sha256
    with ProfileStore.create(path) as store:
        store.import_source(CARD_SOURCE, CARD_DEFINITION, evidence, suffix=".pdf")
        store.add_financial_account(FinancialAccount("card", "Card", "liability", "synchrony"))
        source_account = store.source_account_bindings(source_id)[0]
        assert source_account.ledger_account_id is None
        store.bind_source_account(
            source_id, source_account.source_identity, source_account.source_identity_form, "card"
        )
        assert [(binding.ledger_account_id, binding.basis) for binding in store.account_bindings(source_id)] == [
            ("card", "source")
        ]
    with ProfileStore.open(path, read_only=True) as store:
        assert store.load_import(source_id).evidence == evidence
        assert store.source_account_bindings(source_id)[0].ledger_account_id == "card"


def test_statement_overlap_uses_explicit_account_and_printed_period(tmp_path: Path, qapp) -> None:
    path = tmp_path / "overlap.db"
    original = from_synchrony_table(CARD_DEFINITION, *card_channels())
    account = original.payload.accounts[0]
    payload = original.payload.model_copy(
        update={"accounts": (account.model_copy(update={"rows": ()}),), "independent_balance_verified": False}
    )

    def source_variant(
        label: bytes, *, starts: str = "2026-01-01", ends: str = "2026-01-31", opening_minor: int | None = None
    ):
        source = CARD_SOURCE + label
        period = payload.model_copy(
            update={
                "start": payload.start.model_copy(update={"iso": starts, "raw": starts}),
                "end": payload.end.model_copy(update={"iso": ends, "raw": ends}),
                "accounts": (
                    account.model_copy(
                        update={
                            "rows": (),
                            "opening": account.opening.model_copy(
                                update={
                                    "minor": opening_minor,
                                    "raw": f"${abs(opening_minor) // 100}.{abs(opening_minor) % 100:02d}",
                                }
                            )
                            if opening_minor is not None
                            else account.opening,
                        }
                    ),
                ),
            }
        )
        evidence = original.model_copy(update={"source_sha256": sha256(source).hexdigest(), "payload": period})
        return source, evidence

    first, first_evidence = source_variant(b" first")
    overlapping, overlapping_evidence = source_variant(b" overlapping", starts="2026-01-15", ends="2026-02-15")
    adjacent, adjacent_evidence = source_variant(b" adjacent", starts="2026-02-16", ends="2026-02-28")
    disjoint, disjoint_evidence = source_variant(
        b" disjoint", starts="2026-03-01", ends="2026-03-31", opening_minor=account.closing.minor
    )
    gapped, gapped_evidence = source_variant(b" gapped", starts="2026-04-02", ends="2026-04-30")
    with ProfileStore.create(path) as store:
        store.add_financial_account(FinancialAccount("card", "Card", "liability", "synchrony"))
        store.add_financial_account(FinancialAccount("other", "Other card", "liability", "synchrony"))
        for source, evidence in (
            (first, first_evidence),
            (overlapping, overlapping_evidence),
            (adjacent, adjacent_evidence),
            (disjoint, disjoint_evidence),
            (gapped, gapped_evidence),
        ):
            store.import_source(source, CARD_DEFINITION, evidence, suffix=".pdf")
        identity = account.source_identity
        form = account.source_identity_form
        store.bind_source_account(first_evidence.source_sha256, identity, form, "card")
        assert store.overlapping_statement_sources(first_evidence.source_sha256) == ()
        store.bind_source_account(overlapping_evidence.source_sha256, identity, form, "other")
        assert store.overlapping_statement_sources(first_evidence.source_sha256) == ()
        store.bind_source_account(overlapping_evidence.source_sha256, identity, form, "card")
        store.bind_source_account(adjacent_evidence.source_sha256, identity, form, "card")
        store.bind_source_account(disjoint_evidence.source_sha256, identity, form, "card")
        store.bind_source_account(gapped_evidence.source_sha256, identity, form, "card")
    with ProfileStore.open(path, read_only=True) as store:
        coverage = store.statement_coverage()
        assert [row.relation_to_known_periods for row in coverage] == [
            "first_known",
            "overlap",
            "adjacent",
            "adjacent",
            "gap",
        ]
        assert [row.source_sha256 for row in coverage] == [
            first_evidence.source_sha256,
            overlapping_evidence.source_sha256,
            adjacent_evidence.source_sha256,
            disjoint_evidence.source_sha256,
            gapped_evidence.source_sha256,
        ]
        assert coverage[0].period_start.isoformat() == "2026-01-01"
        assert coverage[0].opening == account.opening
        assert all(not row.independent_balance_verified for row in coverage)
        assert [row.endpoint_comparison for row in coverage] == [
            "not_adjacent",
            "not_adjacent",
            "different",
            "same",
            "not_adjacent",
        ]
        assert coverage[2].compared_source_sha256 == overlapping_evidence.source_sha256
        assert coverage[3].compared_source_sha256 == adjacent_evidence.source_sha256
        assert store.overlapping_statement_sources(first_evidence.source_sha256) == (
            overlapping_evidence.source_sha256,
        )
        assert store.overlapping_statement_sources(overlapping_evidence.source_sha256) == (
            first_evidence.source_sha256,
        )
        assert store.overlapping_statement_sources(disjoint_evidence.source_sha256) == ()
        assert store.connection.execute("SELECT count(*) FROM sqlite_master WHERE name='LedgerEntries'").fetchone() == (
            0,
        )
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.evidence_preview import _money
    from parsetrail.gui.statement_coverage import StatementCoverageDialog
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QLabel, QTabWidget

    app = qapp
    workspace = Workspace.open(
        path, tmp_path / "catalog", preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        dialog = StatementCoverageDialog(path, window)
        wait_for_jobs(dialog)
        tabs = dialog.findChild(QTabWidget)
        assert [tabs.tabText(index) for index in range(tabs.count())] == [
            "Saved periods",
            "Printed openings",
            "Journal comparison",
            "Reconciliation check",
            "Saved reconciliations",
        ]
        assert dialog.model.rowCount() == 5
        assert dialog.model.data(dialog.model.index(2, 2)) == "Adjacent dates"
        assert dialog.model.data(dialog.model.index(4, 2)) == "Calendar gap"
        assert dialog.model.data(dialog.model.index(2, 8)) == "Different printed amounts"
        assert dialog.model.data(dialog.model.index(3, 8)) == "Same printed amount"
        assert dialog.opening_model.rowCount() == 2
        card_opening = next(index for index, row in enumerate(dialog.opening_model.rows) if row.account_id == "card")
        candidate = dialog.opening_model.rows[card_opening]
        assert candidate.printed_opening_minor is not None
        assert dialog.opening_model.data(dialog.opening_model.index(card_opening, 4)) == _money(
            -candidate.printed_opening_minor
        )
        assert "Source timing unreviewed" in dialog.opening_model.data(dialog.opening_model.index(card_opening, 5))
        assert any("do not establish" in label.text() for label in dialog.findChildren(QLabel))
        dialog.close()
        assert window.sources.select_source(first_evidence.source_sha256)
        assert "Possible period overlap" in window.selected_details.text()
        assert overlapping_evidence.source_sha256 in window.document_technical_details.toPlainText()
        assert disjoint_evidence.source_sha256[:16] not in window.selected_details.text()
        with ProfileStore.open(path) as store:
            store.clear_source_account_binding(overlapping_evidence.source_sha256, identity, form)
        window.refresh(select_source=first_evidence.source_sha256)
        wait_for_inventory(window)
        assert "Possible period overlap" not in window.selected_details.text()
    finally:
        window.close()
        app.processEvents()


def test_source_account_review_assigns_and_clears_without_posting(tmp_path: Path, qapp) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.source_account_review import SourceAccountReview

    app = qapp
    path = tmp_path / "review.db"
    evidence = build_source_evidence(CASH_SOURCE, CASH_DEFINITION, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(CASH_SOURCE, CASH_DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("checking-a", "Checking A", "asset", "synthetic"))
    workspace = Workspace.open(
        path, tmp_path / "catalog", preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    dialog = SourceAccountReview(workspace, evidence.source_sha256)
    wait_for_jobs(dialog)
    try:
        assert dialog.identities.count() == 2
        assert "2 of 2" in dialog.status.text()
        assert not dialog.assign_button.isEnabled()
        dialog.account_combo.setCurrentIndex(1)
        assert dialog.assign_button.isEnabled()
        dialog.assign_button.click()
        wait_for_jobs(dialog)
        assert "1 of 2" in dialog.status.text()
        with ProfileStore.open(path, read_only=True) as store:
            assert store.account_bindings(evidence.source_sha256)[0].basis == "source"
        dialog.clear_button.click()
        wait_for_jobs(dialog)
        assert "2 of 2" in dialog.status.text()
    finally:
        dialog.close()
        app.processEvents()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.load_import(evidence.source_sha256).evidence == evidence
        assert all(binding.ledger_account_id is None for binding in store.account_bindings(evidence.source_sha256))


def test_source_account_review_explains_posted_assignment_lock(tmp_path: Path, monkeypatch, qapp) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.source_account_review import SourceAccountReview
    from PySide6.QtWidgets import QMessageBox

    app = qapp
    path = tmp_path / "review.db"
    evidence = build_source_evidence(CASH_SOURCE, CASH_DEFINITION, suffix=".csv")
    row = evidence.payload.rows[0]
    with ProfileStore.create(path) as store:
        store.import_source(CASH_SOURCE, CASH_DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("checking-a", "Checking A", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.bind_source_account(evidence.source_sha256, row.source_account, row.source_account_form, "checking-a")
    workspace = Workspace.open(
        path, tmp_path / "catalog", preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    stale_dialog = SourceAccountReview(workspace, evidence.source_sha256)
    wait_for_jobs(stale_dialog)
    assert stale_dialog.clear_button.isEnabled()
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: messages.append(message))
    with ProfileStore.open(path) as store:
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, row.row_id), "expense:food", reason="Reviewed coffee"
        )
        assert source_observation_reference(evidence, row.row_id) in store.journal_history_row_ids(
            evidence.source_sha256
        )
    stale_dialog.clear_button.click()
    wait_for_jobs(stale_dialog)
    assert "Choices retained" in stale_dialog.status.text()
    assert not stale_dialog.clear_button.isEnabled()
    stale_dialog._reload()
    wait_for_jobs(stale_dialog)
    assert "posted journal history" in stale_dialog.lock_notice.text()
    dialog = SourceAccountReview(workspace, evidence.source_sha256)
    wait_for_jobs(dialog)
    try:
        selected = next(
            index for index, binding in enumerate(dialog.bindings) if binding.source_identity == row.source_account
        )
        dialog.identities.setCurrentRow(selected)
        dialog.account_combo.setCurrentIndex(1)
        assert "Locked by posted entries" in dialog.identities.currentItem().text()
        assert "posted journal history" in dialog.lock_notice.text()
        assert not dialog.assign_button.isEnabled()
        assert not dialog.clear_button.isEnabled()
    finally:
        dialog.close()
        stale_dialog.close()
        app.processEvents()


def test_suggested_account_remains_pending_until_explicit_confirmation(tmp_path: Path, qapp):
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from parsetrail.gui.source_account_review import SourceAccountReview

    from .test_signed_account_context import _workspace

    app = qapp
    workspace = _workspace(tmp_path)
    workspace.set_allow_abbreviated_account_matching(True)
    source_id = workspace.source_ids()[0]
    before = sha256(workspace.profile_path.read_bytes()).hexdigest()
    dialog = SourceAccountReview(workspace, source_id)
    wait_for_jobs(dialog)
    card = CardPurchaseReview(workspace, source_id)
    wait_for_jobs(card)
    card.navigation.status_filter.setCurrentIndex(card.navigation.status_filter.findData("all"))
    wait_for_jobs(card)
    try:
        assert "1 of 1" in dialog.status.text()
        assert "Suggested account: Card A" in dialog.identities.item(0).text()
        assert dialog.account_combo.currentData() == "card-a"
        assert dialog.assign_button.isEnabled()
        assert card.model.rows[0].financial_account is None
        assert sha256(workspace.profile_path.read_bytes()).hexdigest() == before
        dialog.assign_button.click()
        wait_for_jobs(dialog)
        card.refresh()
        wait_for_jobs(card)
        assert "0 of 1" in dialog.status.text()
        assert "Assigned: Card A" in dialog.identities.item(0).text()
        assert card.model.rows[0].financial_account == "Card A"
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        dialog.close()
        card.close()
        app.processEvents()
