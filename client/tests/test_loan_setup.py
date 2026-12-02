"""Synthetic deferred loan setup never treats a statement position as funding."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.wells_loan_lines import parse_wells_loan

from devtools.parser_engine_pilot import test_wells_loan_lines as wells

from .institution_helpers import add_test_financial_account


def setup_profile(path, *, receipt=10000, day="01/15/2026", bank=True, provenance="observed"):
    evidence = parse_wells_loan(wells.DEFINITION, wells.empty_register_lines())
    definition = (
        Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    ).read_bytes()
    raw = f"Date,Account,Description,Amount,ReportedBalance\n{day},Checking A,Loan proceeds,${receipt // 100}.{receipt % 100:02d},Unavailable\n".encode()
    cash = build_source_evidence(raw, definition, suffix=".csv")
    if provenance != "observed":
        row = cash.payload.rows[0]
        amended = row.date.model_copy(
            update={"raw": None, "provenance": provenance, "iso": None if provenance == "unknown" else row.date.iso}
        )
        cash = cash.model_copy(
            update={
                "payload": cash.payload.model_copy(
                    update={
                        "rows": (row.model_copy(update={"date": amended}),),
                    }
                )
            }
        )
    with ProfileStore.create(path) as store:
        store.import_source(b"%PDF-synthetic-empty-loan", wells.DEFINITION, evidence, suffix=".pdf")
        add_test_financial_account(
            store,
            FinancialAccount(
                "loan",
                "Personal loan",
                "liability",
                "synthetic",
                full_account_number="12345678901234",
                tracking_scope="principal_component",
            ),
        )
        store.bind_source_account(evidence.source_sha256, "12345678901234", "full", "loan")
        if bank:
            store.import_source(raw, definition, cash, suffix=".csv")
            add_test_financial_account(store, FinancialAccount("bank", "Checking", "asset", "synthetic"))
            store.bind_source_account(cash.source_sha256, "Checking A", "opaque", "bank")
    return evidence.source_sha256, source_observation_reference(cash, cash.payload.rows[0].row_id)


def preview(store, row_id):
    state = store.loan_setup_snapshot()
    return store.preview_loan_setup_funding(
        state.rows[0].setup_id,
        row_id,
        expected_basis_sha256=state.basis_sha256,
        reason="Confirmed dated borrowing receipt",
    )


def test_pending_survives_restart_without_date_or_journal(tmp_path):
    path = tmp_path / "pending.db"
    source, _ = setup_profile(path, bank=False)
    with ProfileStore.open(path) as store:
        row = store.loan_setup_snapshot(source).rows[0]
        assert (row.balance_minor, row.balance_as_of, row.accounting_date, row.status) == (
            10000,
            "2026-01-31",
            None,
            "waiting_for_funding",
        )
        assert store.connection.execute("SELECT * FROM JournalEntries").fetchall() == []
        assert store.document_summaries()[0].pending_loan_setups == 1
    with ProfileStore.open(path) as store:
        assert store.loan_setup_snapshot(source).rows == (row,)


@pytest.mark.parametrize("posted", [False, True])
def test_exact_receipt_posts_one_borrowing_and_cash_once_with_retry_backup(tmp_path, posted):
    path = tmp_path / "funded.db"
    source, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        if posted:
            store.post_unresolved_transfer(
                bank,
                preferences=Preferences(),
                expected_basis_sha256=store.loan_setup_snapshot().basis_sha256,
                reason="Transfer receipt",
            )
        request = preview(store, bank)
        event = store.post_loan_setup_funding(request)
        assert store.post_loan_setup_funding(request) == event
        assert (event.mode, event.effective_date, event.date_provenance) == (
            "bank_funding",
            date(2026, 1, 15),
            "observed",
        )
        assert store._active_consumed() == {bank: 10000}
        assert store.connection.execute("SELECT * FROM LoanOriginationSourceUses").fetchall() == []
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (2,)
        assert store.connection.execute("SELECT COUNT(*) FROM TransferResolutionLinks").fetchone() == (1,)
        assert store.document_summaries()[0].pending_loan_setups == 0
        exported = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert event in exported.origination_events
        assert store.loan_setup_snapshot(source).rows[0].status == "reviewed"
        positions = {
            a.account_id: a.recorded_debit_minor for a in store.account_positions(as_of=date(2026, 1, 31)).accounts
        }
        assert positions["bank"] == 10000 and positions["loan"] == -10000
        assert (
            store.reviewed_category_summary(kind="income", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 0
        )
    backup = tmp_path / "backup.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup) as store:
        assert store.loan_setup_snapshot(source).rows[0].status == "reviewed"


def test_mismatch_future_receipt_stale_and_forged_preview_are_refused(tmp_path):
    path = tmp_path / "mismatch.db"
    _, bank = setup_profile(path, receipt=9999)
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match="principal_mismatch"):
            preview(store, bank)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()
    path = tmp_path / "future.db"
    _, bank = setup_profile(path, day="02/01/2026")
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match="after_statement_balance"):
            preview(store, bank)
    path = tmp_path / "stale.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        request = preview(store, bank)
        with pytest.raises(ProfileFormatError, match="preview_invalid"):
            store.post_loan_setup_funding(replace(request, principal_minor=1))
        store.add_category_account("expense:test", "Test", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_loan_setup_funding(request)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()


@pytest.mark.parametrize("preexisting_receipt", [False, True])
def test_whole_withdraw_preserves_only_preexisting_cash_and_all_history(tmp_path, preexisting_receipt):
    path = tmp_path / "withdraw.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        if preexisting_receipt:
            store.post_unresolved_transfer(
                bank,
                preferences=Preferences(),
                expected_basis_sha256=store.loan_setup_snapshot().basis_sha256,
                reason="Reviewed bank receipt",
            )
        request = preview(store, bank)
        event = store.post_loan_setup_funding(request)
        store.withdraw_loan_setup_funding(event.event_id, expected_version=event.version, reason="Correct borrowing")
        store.withdraw_loan_setup_funding(event.event_id, expected_version=event.version, reason="Correct borrowing")
        with pytest.raises(ProfileFormatError, match="event_retired"):
            store.post_loan_setup_funding(request)
        assert store._active_consumed() == ({bank: 10000} if preexisting_receipt else {})
        positions = {
            a.account_id: a.recorded_debit_minor for a in store.account_positions(as_of=date(2026, 1, 31)).accounts
        }
        assert positions["loan"] == 0 and positions["bank"] == (10000 if preexisting_receipt else 0)
        replacement = store.post_loan_setup_funding(preview(store, bank))
        assert replacement.event_id != event.event_id
        assert store.loan_setup_snapshot().rows[0].event_id == replacement.event_id
        assert len(store.origination_snapshot().events) == 2


def test_atomic_failure_leaves_no_receipt_or_borrowing(tmp_path):
    path = tmp_path / "atomic.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        request = preview(store, bank)
        store.connection.execute(
            "CREATE TEMP TRIGGER fail_setup BEFORE INSERT ON TransferResolutionLinks BEGIN SELECT RAISE(ABORT,'synthetic_failure'); END"
        )
        with pytest.raises(Exception, match="synthetic_failure"):
            store.post_loan_setup_funding(request)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()
        assert not store.connection.execute("SELECT * FROM UnresolvedTransferLegs").fetchall()
        assert not store.connection.execute("SELECT * FROM LoanOriginationEvents").fetchall()


@pytest.mark.parametrize(
    "provenance,blocker", [("assumed", "date_unproven"), ("unknown", "unavailable_or_unsupported")]
)
def test_estimated_or_missing_receipt_date_does_not_date_a_borrowing(tmp_path, provenance, blocker):
    path = tmp_path / "date.db"
    if provenance == "unknown":
        # The evidence admission boundary already refuses completely undated
        # activity; it cannot become a funding candidate through this service.
        with pytest.raises(ProfileFormatError, match="invalid_evidence"):
            setup_profile(path, provenance=provenance)
        return
    _, bank = setup_profile(path, provenance=provenance)
    with ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match=blocker):
            preview(store, bank)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()


def test_income_receipt_is_not_reused_and_existing_opening_blocks_borrowing(tmp_path):
    from .test_account_anchors import manual

    path = tmp_path / "income.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        store.add_category_account("income:test", "Income", "income")
        store.post_reviewed_cash_category(bank, "income:test", reason="Previously reviewed as income")
        with pytest.raises(ProfileFormatError, match="unavailable_or_unsupported"):
            preview(store, bank)
    path = tmp_path / "opening.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        manual(store, account="loan", amount=-10000)
        assert store.loan_setup_snapshot().rows[0].blockers == ("loan_setup_opening_already_established",)
        with pytest.raises(ProfileFormatError, match="opening_already_established"):
            preview(store, bank)
        assert (
            next(s for s in store.document_summaries() if s.parser_id == "pdf_wfloanper_202306").pending_loan_setups
            == 1
        )


def test_posted_borrowing_locks_endpoint_binding_and_rejects_new_opening(tmp_path):
    from .test_account_anchors import manual

    path = tmp_path / "locked.db"
    source, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        store.post_loan_setup_funding(preview(store, bank))
        with pytest.raises(ProfileFormatError, match="source_backed_borrowing_anchor"):
            store.clear_source_account_binding(source, "12345678901234", "full")
        with pytest.raises(ProfileFormatError, match="borrowing_already_established"):
            manual(store, account="loan", amount=-10000, day=date(2025, 12, 1))


def test_stale_binding_and_cross_profile_preview_leave_no_posting(tmp_path):
    path = tmp_path / "original.db"
    source, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        request = preview(store, bank)
    backup = tmp_path / "copy.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup) as store:
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            store.post_loan_setup_funding(request)
    with ProfileStore.open(path) as store:
        store.clear_source_account_binding(source, "12345678901234", "full")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_loan_setup_funding(request)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()


def test_unlink_cannot_free_receipt_while_borrowing_is_active(tmp_path):
    path = tmp_path / "receipt-ownership.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        request = preview(store, bank)
        event = store.post_loan_setup_funding(request)
        state = store.resolution_snapshot(preferences=Preferences())
        link = state.links[0]
        receipt = next(i for i in state.items if i.kind == "transfer")
        with pytest.raises(ProfileFormatError, match="withdraw_borrowing_before_match"):
            store.withdraw_transfer_resolution(link.link_id, expected_version=link.version, reason="Check funding link")
        with pytest.raises(ProfileFormatError, match="unlink_before_correction|withdraw_borrowing_before_receipt"):
            store.withdraw_unresolved_transfer(receipt.id, expected_version=receipt.version, reason="Remove receipt")
        store.add_category_account("income:test", "Income", "income")
        with pytest.raises(ProfileFormatError):
            store.post_reviewed_cash_category(bank, "income:test", reason="Cannot reuse funding as income")
        assert store._active_consumed() == {bank: 10000}
        assert store.loan_setup_snapshot().rows[0].event_id == event.event_id
        store.withdraw_loan_setup_funding(
            event.event_id, expected_version=event.version, reason="Correct whole borrowing"
        )
        assert store._active_consumed() == {}


def test_failed_whole_withdrawal_keeps_loan_cash_and_link_active(tmp_path):
    path = tmp_path / "atomic-withdrawal.db"
    _, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_setup_funding(preview(store, bank))
        store.connection.execute(
            "CREATE TEMP TRIGGER fail_setup_withdraw BEFORE INSERT ON LoanOriginationActions BEGIN SELECT RAISE(ABORT,'synthetic_failure'); END"
        )
        with pytest.raises(Exception, match="synthetic_failure"):
            store.withdraw_loan_setup_funding(
                event.event_id, expected_version=event.version, reason="Correct whole borrowing"
            )
        assert store._active_consumed() == {bank: 10000}
        assert store.loan_setup_snapshot().rows[0].event_id == event.event_id
        assert store.resolution_snapshot(preferences=Preferences()).links[0].status == "active"
        assert not store.connection.execute("SELECT * FROM JournalRetirements").fetchall()


def import_earlier_statement(store):
    raw = b"%PDF-synthetic-earlier-loan"
    text = "\n".join(line.raw.replace("01/31/26", "12/31/25") for line in wells.empty_register_lines().lines)
    evidence = parse_wells_loan(
        wells.DEFINITION, page_lines(raw, [text], extraction_library="pdfplumber-bounded-simple-v1")
    )
    store.import_source(raw, wells.DEFINITION, evidence, suffix=".pdf")
    store.bind_source_account(evidence.source_sha256, "12345678901234", "full", "loan")
    return evidence.source_sha256


@pytest.mark.parametrize("posted", [False, True])
def test_earlier_import_changes_pending_source_but_preserves_reviewed_source_and_correction(tmp_path, posted):
    path = tmp_path / "import-order.db"
    original, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_setup_funding(preview(store, bank)) if posted else None
        earlier = import_earlier_statement(store)
        expected_source = original if posted else earlier
        row = store.loan_setup_snapshot().rows[0]
        assert (row.source_sha256, row.event_id) == (expected_source, event.event_id if event else None)
        assert row.status == ("reviewed" if posted else "waiting_for_funding")
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == ((2,) if posted else (0,))
    with ProfileStore.open(path) as store:
        rows = store.loan_setup_snapshot().rows
        assert len(rows) == 1 and rows[0].source_sha256 == expected_source
        if posted:
            assert store.loan_setup_snapshot(original).rows[0].event_id == event.event_id
            store.withdraw_loan_setup_funding(
                event.event_id, expected_version=event.version, reason="Correct visible reviewed setup"
            )
            assert store.loan_setup_snapshot().rows[0].source_sha256 == earlier
            assert store._active_consumed() == {}


def test_discovery_uses_admitted_facts_without_loading_evidence(tmp_path, monkeypatch):
    from parsetrail.core.loan_setup import discover

    path = tmp_path / "discovery.db"
    loan_source, _ = setup_profile(path)
    with ProfileStore.open(path) as store:
        loaded = []
        original_load = store.load_import

        def tracked(source):
            loaded.append(source)
            return original_load(source)

        monkeypatch.setattr(store, "load_import", tracked)
        rows = discover(store)
        assert len(rows) == 1 and rows[0].source_sha256 == loan_source
        assert loaded == []
