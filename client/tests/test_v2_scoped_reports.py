"""Report monetary scope is selected before detail construction, with exact sums."""

import sqlite3
from datetime import date

import pytest
from parsetrail.core import v2_journal_reads, v2_storage_journals
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_batch import OrdinaryCategorySelection
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_report_drilldown import reviewed_entry_drilldown_from_store
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_ordinary_batch import _preview, _profile
from .test_v2_resolution_batch import prepared


def test_empty_period_totals_and_detail_construct_no_unrelated_journals(tmp_path, monkeypatch):
    path = tmp_path / "empty-period.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        store.post_reviewed_ordinary_batch(_preview(store, evidence))

        def no_detail(*_args, **_kwargs):
            raise AssertionError("Empty monetary scope constructed an unrelated journal")

        monkeypatch.setattr(v2_storage_journals, "JournalEntry", no_detail)
        start, end = date(2026, 11, 1), date(2026, 11, 2)
        assert store.reviewed_category_summary(kind="expense", start=start, end=end).total_minor == 0
        assert store.monthly_budget_summary(start).total_reviewed_spending_minor == 0
        assert all(
            row.nonopening_change_minor == 0 for row in store.financial_journal_summary(start=start, end=end).accounts
        )
        detail = reviewed_entry_drilldown_from_store(store, "expense:food", start=start, end=end)
        assert detail.entries == detail.audit_entries == detail.report.source_rows == ()


def test_empty_period_keeps_global_pending_source_qualification(tmp_path):
    path = tmp_path / "pending.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        row = evidence.payload.rows[0]
        store.post_reviewed_ordinary_batch(
            _preview(
                store,
                evidence,
                selections=(
                    OrdinaryCategorySelection(
                        source_observation_reference(evidence, row.row_id), "expense:food", "expense"
                    ),
                ),
            )
        )
        summary = store.reviewed_category_summary(kind="expense", start=date(2027, 1, 1), end=date(2027, 2, 1))
        assert summary.total_minor == 0
        assert summary.activity_rows_without_full_allocation == 2
        assert summary.sources_with_incomplete_activity == 1


def test_selected_detail_keeps_complete_entries_and_reuses_related_detail(tmp_path, monkeypatch):
    path = tmp_path / "selected.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        preview = _preview(store, evidence)
        store.post_reviewed_ordinary_batch(preview)
        calls = []
        original = v2_storage_journals.JournalEntry

        def constructed(*args, **kwargs):
            calls.append(args[0])
            return original(*args, **kwargs)

        monkeypatch.setattr(v2_storage_journals, "JournalEntry", constructed)
        detail = reviewed_entry_drilldown_from_store(
            store, "expense:food", start=date(2026, 10, 1), end=date(2026, 11, 1)
        )
        assert len(calls) == len(set(calls)) == len(detail.entries) == 2
        assert all(sum(posting.amount_minor for posting in entry.postings) == 0 for entry in detail.entries)
        assert {row[0] for row in detail.report.source_rows} == {
            source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2]
        }
        with transaction_scope(store):
            keys = tuple(entry.key for entry in preview.entries)
            selected = v2_journal_reads.selected_journal_entries(store, (key for key in keys))
            assert tuple(selected) == keys


def test_sqlite_sum_overflow_falls_back_to_exact_signed_integers():
    # Projection-only fixture: individually valid signed integers, without
    # widening a parser's finite amount limits or authorizing profile postings.
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(
            "CREATE TABLE Accounts(id INTEGER,key TEXT,kind TEXT,role TEXT);"
            "CREATE TABLE JournalEntries(entry_id INTEGER,key TEXT);"
            "CREATE TABLE JournalEntryFacts(entry_id INTEGER,posting_date TEXT,reviewed INTEGER);"
            "CREATE TABLE JournalPostings(entry_id INTEGER,account_id INTEGER,amount_minor INTEGER);"
            "INSERT INTO Accounts VALUES (1,'cash','asset','financial'),(2,'food','expense','category');"
            "INSERT INTO JournalEntries VALUES (1,'one'),(2,'two');"
            "INSERT INTO JournalEntryFacts VALUES (1,'2026-10-01',1),(2,'2026-10-02',1);"
        )
        connection.executemany(
            "INSERT INTO JournalPostings VALUES (?,?,?)",
            [
                (key, account, amount)
                for key in (1, 2)
                for account, amount in ((1, -5_000_000_000_000_000_000), (2, 5_000_000_000_000_000_000))
            ],
        )
        scope = {"start": date(2026, 10, 1), "end": date(2026, 11, 1)}
        assert v2_journal_reads.exact_grouped_postings(connection, account_kind="expense", **scope) == (
            ("food", 0, 10_000_000_000_000_000_000),
        )
        assert v2_journal_reads.exact_grouped_postings(connection, financial=True, **scope) == (
            ("cash", 0, -10_000_000_000_000_000_000),
        )


def test_off_period_malformed_resolution_history_still_refuses_report(tmp_path):
    path = tmp_path / "malformed.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        trigger = store.connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_UnresolvedTransferLegs_update'"
        ).fetchone()[0]
        store.connection.execute("DROP TRIGGER immutable_UnresolvedTransferLegs_update")
        store.connection.execute("UPDATE UnresolvedTransferLegs SET reason='Changed without a valid record hash'")
        store.connection.execute(trigger)
        with pytest.raises(ProfileFormatError, match="resolution_history_integrity"):
            store.reviewed_category_summary(kind="expense", start=date(2040, 1, 1), end=date(2040, 2, 1))


def test_format_34_date_index_is_used_and_required_and_33_is_refused(tmp_path):
    path = tmp_path / "current.db"
    with V2ProfileStore.create(path) as store:
        assert store.connection.execute("PRAGMA user_version").fetchone() == (34,)
        plan = tuple(
            store.connection.execute(
                "EXPLAIN QUERY PLAN SELECT entry_id FROM JournalEntryFacts WHERE posting_date>=? AND posting_date<?",
                ("2026-10-01", "2026-11-01"),
            )
        )
        assert any("USING COVERING INDEX journal_entries_date_entry" in row[3] for row in plan)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP INDEX journal_entries_date_entry")
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="profile_schema_mismatch"):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version=33")
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before
