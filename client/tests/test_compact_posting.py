"""Actual compact-store ordinary posting, correction and audited reopen."""

from datetime import date

from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.storage_journals import read_journals
from parsetrail.core.transactions import transaction_scope

from .institution_helpers import add_test_financial_account
from .test_reviewed_journal import DEFINITION, SOURCE


def test_post_correction_and_audited_reopen_preserve_exact_source_once(tmp_path):
    path = tmp_path / "compact-ledger.db"
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.create(path) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:other", "Other", "expense")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        before = store.connection.total_changes
        key = store.post_reviewed_cash_category(row, "expense:food", reason="Reviewed")
        # Exact schema-38 DML includes event identity, finalization and typed receipt members.
        assert store.connection.total_changes - before == 36
        with transaction_scope(store):
            assert store._active_consumed() == {row: -400}
            assert [(p.account_id, p.amount_minor) for p in read_journals(store.connection)[0].postings] == [
                ("cash", -400),
                ("expense:food", 400),
            ]
        before = store.connection.total_changes
        assert store.post_reviewed_cash_category(row, "expense:food", reason="Reviewed") == key
        assert store.connection.total_changes == before
        before = store.connection.total_changes
        replacement = store.correct_reviewed_cash_category(key, "expense:other", reason="Correct category")
        assert store.connection.total_changes - before == 58
        with transaction_scope(store):
            assert store._active_consumed() == {row: -400}
            assert len(read_journals(store.connection)) == 3
            assert [entry.key for entry in read_journals(store.connection, active_only=True)] == [replacement]
    with ProfileStore.open(path, read_only=True) as store:
        with transaction_scope(store):
            assert store._active_consumed() == {row: -400}
        summary = store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert summary.total_minor == 400
        documents = store.document_summaries()
        assert len(documents) == 1
        assert documents[0].source_sha256 == evidence.source_sha256
        assert (documents[0].row_count, documents[0].pending_activity_rows, documents[0].unassigned_activity_rows) == (
            2,
            1,
            0,
        )
        assert documents[0].associated_account_ids == ("cash",)
        with transaction_scope(store):
            movements = store._transfer_movements(Preferences())
        assert [(movement.row_id, movement.amount_minor) for movement in movements] == [
            (source_observation_reference(evidence, evidence.payload.rows[1].row_id), 1000)
        ]
