"""Fresh transaction records, atomic import and independent admission checks."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import v2_transaction_drafts
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transaction_drafts import read_draft_candidates
from parsetrail.core.v2_transaction_posting import (
    expected_journal_insert_changes,
    expected_source_allocation_insert_changes,
)
from parsetrail.core.v2_transactions import command_transaction

from .v2_institution_helpers import add_test_financial_account

DEFINITION = (Path(__file__).parents[2] / "devtools/v2_fresh_slice/synthetic-posted-cash-definition.json").read_bytes()
SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Coffee,-$5.01,Unavailable\n"
    b"10/01/2026,Checking A,Coffee,-$5.01,Unavailable\n"
    b"10/02/2026,Checking A,Zero,$0.00,Unavailable\n"
)


def _import(store):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
    return evidence


def _setup(store):
    evidence = _import(store)
    add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
    store.add_category_account("expense:food", "Food", "expense")
    store.add_category_account("expense:travel", "Travel", "expense")
    store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return evidence


def _tamper(connection, table, sql, args=()):
    triggers = connection.execute(
        "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)
    ).fetchall()
    for name, _ in triggers:
        connection.execute(f"DROP TRIGGER {name}")
    connection.execute(sql, args)
    for _, body in triggers:
        connection.execute(body)


def test_fresh_durable_occurrences_unknowns_zero_and_exact_retry(tmp_path):
    with V2ProfileStore.create(tmp_path / "new.db") as store:
        evidence = _import(store)
        candidates = read_draft_candidates(store.connection)
        assert len(candidates) == 3 and len({row.draft_id for row in candidates}) == 3
        assert sorted(row.candidate_kind for row in candidates) == ["activity", "activity", "zero"]
        assert all(row.action == "candidate" and row.active_consumed_minor == 0 for row in candidates)
        monetary = [row for row in candidates if row.candidate_kind == "activity"]
        assert all("account_unknown" in row.blockers and "counter_effect_unknown" in row.blockers for row in monetary)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT amount_minor,currency,account_id FROM DraftEffects").fetchall() == [
            (-501, None, None),
            (-501, None, None),
        ]
        revision = store.profile_revision()
        assert not store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        assert store.profile_revision() == revision
        assert read_draft_candidates(store.connection) == candidates
        store.audit_profile()


@pytest.mark.parametrize("stage", range(1, 6))
def test_cancel_each_import_boundary_rolls_back_complete_slice(tmp_path, stage):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with V2ProfileStore.create(tmp_path / "cancel.db") as store:
        revision = store.profile_revision()
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls == stage

        with pytest.raises(ProfileFormatError, match="import_cancelled"):
            store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv", cancelled=cancelled)
        for table in (
            "Sources",
            "Definitions",
            "EvidenceSnapshots",
            "SourceFacts",
            "SourceSections",
            "SourceObservations",
            "DraftTransactions",
            "DraftVersions",
            "DraftEffects",
        ):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert store.profile_revision() == revision
        store.audit_profile()


def test_failure_after_fact_and_candidate_insert_is_atomic(tmp_path, monkeypatch):
    with V2ProfileStore.create(tmp_path / "failed.db") as store:
        revision = store.profile_revision()
        original = v2_transaction_drafts.insert_import_candidates

        def failed(connection, evidence):
            original(connection, evidence)
            raise RuntimeError("synthetic failure after candidates")

        monkeypatch.setattr(v2_transaction_drafts, "insert_import_candidates", failed)
        with pytest.raises(RuntimeError, match="synthetic failure"):
            _import(store)
        assert store.source_ids() == ()
        assert store.connection.execute("SELECT count(*) FROM DraftTransactions").fetchone() == (0,)
        assert store.profile_revision() == revision


def test_summary_keeps_reason_without_spending_candidate(tmp_path):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    raw = evidence.model_dump(mode="json")
    raw["payload"]["rows"][0].update(row_role="period_summary", date_role="statement_period_end")
    revised = SourceEvidence.model_validate_json(json.dumps(raw))
    with V2ProfileStore.create(tmp_path / "summary.db") as store:
        store.import_source(SOURCE, DEFINITION, revised, suffix=".csv")
        assert len(read_draft_candidates(store.connection)) == 2
        assert store.connection.execute(
            "SELECT noncandidate_reason FROM SourceCandidateMembership WHERE row_id=?",
            (revised.payload.rows[0].row_id,),
        ).fetchone() == ("nonactivity:period_summary",)
        store.audit_profile()


def test_changed_same_source_retry_is_conflict(tmp_path):
    with V2ProfileStore.create(tmp_path / "retry.db") as store:
        evidence = _import(store)
        raw = evidence.model_dump(mode="json")
        raw["extractor_version"] += "-changed"
        revision = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="source_import_conflict"):
            store.import_source(SOURCE, DEFINITION, SourceEvidence.model_validate_json(json.dumps(raw)), suffix=".csv")
        assert store.profile_revision() == revision


def test_supported_post_and_correction_materialize_exact_history(tmp_path):
    path = tmp_path / "post.db"
    with V2ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = evidence.payload.rows[0]
        # Explicit actor ownership is shared, with no nested BEGIN/COMMIT.
        store.connection.execute("BEGIN IMMEDIATE")
        before_changes = store.connection.total_changes
        with command_transaction(store.connection, write=True):
            source_row, financial_id, _accounts, description = store._cash_category_source(row.row_id)

            entry = JournalEntry(
                "review:cash:expense:" + row.row_id,
                "source:" + row.row_id,
                date.fromisoformat(source_row.date.iso),
                description,
                (Posting(financial_id, -501, (Allocation(row.row_id, -501),)), Posting("expense:food", 501)),
                reviewed=True,
                reason="Reviewed coffee",
            )
            expected_changes = expected_journal_insert_changes(entry) + expected_source_allocation_insert_changes(
                store.connection, entry, row.row_id
            )
            original = store.post_reviewed_cash_category(row.row_id, "expense:food", reason="Reviewed coffee")
            assert store.connection.in_transaction
            assert store.connection.total_changes - before_changes == expected_changes
        store.connection.execute("COMMIT")
        assert store.connection.execute(
            "SELECT amount_minor FROM JournalPostings ORDER BY posting_ordinal"
        ).fetchall() == [(-501,), (501,)]
        assert store._active_consumed() == {row.row_id: -501}
        revision = store.profile_revision()
        assert store.post_reviewed_cash_category(row.row_id, "expense:food", reason="Reviewed coffee") == original
        assert store.profile_revision() == revision
        replacement = store.correct_reviewed_cash_category(original, "expense:travel", reason="Corrected category")
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (3,)
        assert store.connection.execute("SELECT entry_key FROM CurrentJournalEntries WHERE active=1").fetchall() == [
            (replacement,)
        ]
        assert store._active_consumed() == {row.row_id: -501}
        candidate = next(item for item in read_draft_candidates(store.connection) if item.row_id == row.row_id)
        assert candidate.action == "posted" and candidate.active_consumed_minor == -501
        store.audit_profile()
    with V2ProfileStore.open(path, read_only=True) as reopened:
        assert reopened._active_consumed() == {row.row_id: -501}


@pytest.mark.parametrize(
    "table,sql",
    [
        ("SourceObservations", "UPDATE SourceObservations SET description_text='changed'"),
        ("DraftEffects", "UPDATE DraftEffects SET amount_minor=-502"),
        ("SourceCandidateMembership", "DELETE FROM SourceCandidateMembership"),
        ("JournalPostings", "UPDATE JournalPostings SET amount_minor=-502 WHERE posting_ordinal=0"),
        ("CurrentJournalEntries", "UPDATE CurrentJournalEntries SET active=0"),
    ],
)
def test_admission_rejects_changed_facts_candidates_and_current_books(tmp_path, table, sql):
    path = tmp_path / "damaged.db"
    with V2ProfileStore.create(path) as store:
        evidence = _setup(store)
        store.post_reviewed_cash_category(evidence.payload.rows[0].row_id, "expense:food", reason="Reviewed")
    with sqlite3.connect(path) as connection:
        _tamper(connection, table, sql)
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before


def test_revision_rolls_back_and_required_trigger_body_is_checked(tmp_path):
    path = tmp_path / "trigger.db"
    with V2ProfileStore.create(path) as store:
        before = store.profile_revision()
        store.connection.execute("BEGIN IMMEDIATE")
        store.add_category_account("expense:synthetic", "Synthetic", "expense")
        assert store.profile_revision() > before
        store.connection.execute("ROLLBACK")
        assert store.profile_revision() == before
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER materialize_journal_entry")
        connection.execute(
            "CREATE TRIGGER materialize_journal_entry AFTER INSERT ON JournalEntries BEGIN SELECT 1; END"
        )
    with pytest.raises(ProfileFormatError, match="profile_schema_mismatch"):
        V2ProfileStore.open(path)


@pytest.mark.parametrize("damage", ["invented_zero", "rewound_head", "extra_claim", "changed_claim", "changed_blocker"])
def test_audit_derives_authored_versions_claims_and_current_heads(tmp_path, damage):
    path = tmp_path / "authored.db"
    with V2ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = evidence.payload.rows[0]
        key = store.post_reviewed_cash_category(row.row_id, "expense:food", reason="Explicit review")
        draft_id, initial = store.connection.execute(
            "SELECT draft_id,initial_version_id FROM DraftTransactions WHERE row_id=?", (row.row_id,)
        ).fetchone()
        posted = "journal:" + key + ":" + draft_id
    with sqlite3.connect(path) as connection:
        if damage == "invented_zero":
            connection.execute(
                "INSERT INTO DraftVersions(version_id,draft_id,prior_version_id,action,reason) VALUES (?,?,?,'zero_reviewed','forged')",
                ("forged-zero", draft_id, posted),
            )
            connection.execute("UPDATE DraftHeads SET version_id='forged-zero' WHERE draft_id=?", (draft_id,))
        elif damage == "rewound_head":
            connection.execute("UPDATE DraftHeads SET version_id=? WHERE draft_id=?", (initial, draft_id))
        elif damage == "extra_claim":
            connection.execute(
                "INSERT INTO DraftSourceClaims VALUES (?,?,'supporting',NULL)",
                (posted, evidence.payload.rows[1].row_id),
            )
        elif damage == "changed_claim":
            _tamper(
                connection,
                "DraftSourceClaims",
                "UPDATE DraftSourceClaims SET amount_minor=-500 WHERE version_id=?",
                (posted,),
            )
        else:
            connection.execute("INSERT INTO DraftVersionBlockers VALUES (?,'fabricated')", (posted,))
    with pytest.raises(ProfileFormatError, match="draft_(history|head)_integrity"):
        V2ProfileStore.open(path)
