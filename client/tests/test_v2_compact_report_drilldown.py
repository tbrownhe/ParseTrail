"""Historical integer joins retain public journal/source references and totals."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.v2_profile_store import JournalExportAccount, ReviewedJournalExport
from parsetrail.core.v2_report_drilldown import reviewed_entry_drilldown_from_store
from parsetrail.core.v2_storage_journals import insert_journal

from .test_v2_compact_transaction_reads import ReadStore


class ReportStore(ReadStore):
    def category_accounts(self):
        return (SimpleNamespace(id="expense"),)

    def account_members(self, identity):
        return (identity,)

    def reviewed_journal_export(self, **_scope):
        return self.report


@pytest.mark.parametrize("history_kind", ("correction", "retirement"))
def test_drilldown_resolves_out_of_period_history_without_local_ids_or_blob_reads(history_kind):
    import sqlite3

    store = ReportStore()
    try:
        row = store.rows[0]
        original = JournalEntry(
            "original",
            "event:original",
            date(2026, 1, 15),
            "Original",
            (Posting("bank", -105, (Allocation(row.row_id, -105),)), Posting("expense", 105)),
            reviewed=True,
        )
        inverse = replace(
            original,
            key="inverse",
            event_id="event:inverse",
            origin="reversal",
            postings=tuple(Posting(posting.account_id, -posting.amount_minor) for posting in original.postings),
            reason="Corrected",
        )
        replacement = replace(
            original,
            key="replacement",
            event_id="event:replacement",
            posting_date=date(2026, 2, 15),
            description="Replacement",
            reason="Corrected",
        )
        old_id, _ = insert_journal(store.connection, original)
        inverse_id, _ = insert_journal(store.connection, inverse)
        replacement_id, _ = insert_journal(store.connection, replacement)
        storage_row = store.connection.execute(
            "SELECT row_id FROM SourceObservations ORDER BY ordinal LIMIT 1"
        ).fetchone()[0]
        store.connection.executemany(
            "INSERT INTO JournalAllocations VALUES (?,?,?)",
            ((old_id, storage_row, -105), (replacement_id, storage_row, -105)),
        )
        if history_kind == "correction":
            store.connection.execute(
                "INSERT INTO JournalCorrections(original_id,reversal_id,replacement_id,reason) VALUES (?,?,?,'Corrected')",
                (old_id, inverse_id, replacement_id),
            )
        else:
            store.connection.execute(
                "INSERT INTO JournalRetirements(original_id,reversal_id,reason) VALUES (?,?,'Corrected')",
                (old_id, inverse_id),
            )
        store.report = ReviewedJournalExport(
            date(2026, 2, 1),
            date(2026, 3, 1),
            (replacement,),
            (JournalExportAccount("bank", "Bank", "asset"), JournalExportAccount("expense", "Expense", "expense")),
            ((row.row_id, row.source_sha256), (store.rows[1].row_id, row.source_sha256)),
            (),
            0,
            0,
            0,
            0,
        )
        store.connection.commit()
        store.connection.set_authorizer(
            lambda action, table, column, *_: (
                sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_READ
                and (
                    table in {"SourceFactLocations", "SourceFactRawFields"}
                    or table in {"SourceOriginals", "Definitions"}
                    and column == "content"
                )
                else sqlite3.SQLITE_OK
            )
        )
        result = reviewed_entry_drilldown_from_store(store, "bank", start=date(2026, 2, 1), end=date(2026, 3, 1))
        assert result.entries == (replacement,)
        assert result.total_minor == -105
        assert {entry.key for entry in result.related_entries(replacement)} == {"original", "inverse"}
        if history_kind == "correction":
            assert result.corrections[0].original_key == "original"
            assert result.corrections[0].reversal_key == "inverse"
            assert result.corrections[0].replacement_key == "replacement"
        else:
            assert result.retirements[0].original_key == "original"
            assert result.retirements[0].reversal_key == "inverse"
        assert result.report.source_rows == ((row.row_id, row.source_sha256),)
    finally:
        store.connection.close()


def test_empty_account_scope_keeps_no_supporting_source_rows():
    store = ReportStore()
    try:
        store.report = ReviewedJournalExport(
            date(2026, 1, 1),
            date(2026, 2, 1),
            (),
            (JournalExportAccount("bank", "Bank", "asset"),),
            tuple((row.row_id, row.source_sha256) for row in store.rows),
            (),
            0,
            0,
            0,
            0,
        )
        store.connection.commit()
        result = reviewed_entry_drilldown_from_store(store, "bank", start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert result.entries == () and result.total_minor == 0
        assert result.report.source_rows == () and result.audit_entries == ()
    finally:
        store.connection.close()
