"""Compact journal identity, atomic projections and historical parity."""

import json
import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core import v2_source_facts as facts
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.v2_evidence_reference import encode_derived_allocation
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_storage_ids import StorageIdentityError
from parsetrail.core.v2_storage_journals import (
    JOURNAL_SQL,
    JournalStorageError,
    audit_journal_projections,
    configure_journal_connection,
    decode_journal,
    insert_journal,
    journal_payload,
    read_journals,
)
from parsetrail.core.v2_storage_schema import SQL

from .test_v2_source_facts import add_parent, envelope


@pytest.fixture
def profile():
    evidence = envelope()
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SQL + facts.SQL + JOURNAL_SQL)
    configure_journal_connection(db)
    add_parent(db, evidence)
    facts.insert_source_facts(db, evidence, ".pdf")
    db.executemany(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES (?,?,?,'USD',?,'normal')",
        (
            ("bank", "Bank", "asset", "financial"),
            ("expense", "Expense", "expense", "category"),
            ("other", "Other", "expense", "category"),
        ),
    )
    ref = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    entry = JournalEntry(
        "entry",
        "event",
        date(2026, 1, 15),
        "Example",
        (Posting("bank", -105, (Allocation(ref, -105),)), Posting("expense", 105)),
        reviewed=True,
    )
    try:
        yield db, evidence, entry
    finally:
        db.close()


def test_roundtrip_uses_integer_relationships_and_three_bulk_reads(profile):
    db, _evidence, entry = profile
    identifier, inserted = insert_journal(db, entry)
    assert inserted and type(identifier) is int
    assert decode_journal(journal_payload(entry)) == entry
    assert db.execute(
        "SELECT account_id,typeof(account_id),amount_minor FROM JournalPostings ORDER BY posting_ordinal"
    ).fetchall() == [(1, "integer", -105), (2, "integer", 105)]
    statements = []
    db.set_trace_callback(statements.append)
    assert read_journals(db) == (entry,)
    db.set_trace_callback(None)
    assert len(statements) == 3
    audit_journal_projections(db)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_idempotent_retry_and_changed_same_key_refusal(profile):
    db, _evidence, entry = profile
    identifier, _ = insert_journal(db, entry)
    changes = db.total_changes
    assert insert_journal(db, entry) == (identifier, False)
    assert db.total_changes == changes
    with pytest.raises(JournalStorageError, match="journal_key_conflict"):
        insert_journal(db, replace(entry, description="Changed"))
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (1,)


def test_selected_absence_is_explicit_and_never_blesses_a_known_retry(profile):
    db, _evidence, entry = profile
    assert read_journals(db, entry_keys=(entry.key,), allow_missing=True) == ()
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        read_journals(db, entry_keys=(entry.key,))
    identifier, _ = insert_journal(db, entry)
    db.execute("DELETE FROM JournalPostingAllocations WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM JournalPostings WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM CurrentJournalEntries WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM JournalEntryFacts WHERE entry_id=?", (identifier,))
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        insert_journal(db, entry)


def test_missing_or_malformed_evidence_refuses_before_writing(profile):
    db, evidence, entry = profile
    malformed = replace(
        entry,
        postings=(Posting("bank", -105, (Allocation(evidence.payload.rows[0].row_id, -105),)), Posting("expense", 105)),
    )
    before = db.total_changes
    with pytest.raises(JournalStorageError, match="journal_entry_invalid"):
        insert_journal(db, malformed)
    reference = entry.postings[0].allocations[0].observation_id
    nonexistent = reference[:75] + "0" * 64 + reference[139:]
    missing = replace(
        entry, postings=(Posting("bank", -105, (Allocation(nonexistent, -105),)), Posting("expense", 105))
    )
    with pytest.raises(StorageIdentityError, match="extraction_node_identity_missing"):
        insert_journal(db, missing)
    assert db.total_changes == before
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_failed_trigger_and_outer_rollback_leave_no_partial_journal(profile):
    db, _evidence, entry = profile
    unbalanced = journal_payload(replace(entry, postings=(Posting("bank", -105), Posting("expense", 104))))
    with pytest.raises(sqlite3.IntegrityError, match="journal_entry_invalid"):
        db.execute("INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, unbalanced))
    for table in (
        "JournalEntries",
        "JournalEntryFacts",
        "JournalPostings",
        "JournalPostingAllocations",
        "CurrentJournalEntries",
    ):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    db.execute("SAVEPOINT test_atomic")
    insert_journal(db, entry)
    db.execute("ROLLBACK TO test_atomic")
    db.execute("RELEASE test_atomic")
    assert read_journals(db) == ()


def test_correction_retains_original_inverse_and_replacement(profile):
    db, _evidence, entry = profile
    original, _ = insert_journal(db, entry)
    inverse = replace(
        entry,
        key="inverse",
        origin="reversal",
        description="Reversal",
        reason="Correct category",
        postings=tuple(Posting(p.account_id, -p.amount_minor) for p in entry.postings),
    )
    reversal, _ = insert_journal(db, inverse)
    replacement = replace(
        entry, key="replacement", postings=(entry.postings[0], Posting("other", 105)), reason="Correct category"
    )
    replacement_id, _ = insert_journal(db, replacement)
    db.execute(
        "INSERT INTO JournalCorrections(original_id,reversal_id,replacement_id,reason) VALUES (?,?,?,'Correct category')",
        (original, reversal, replacement_id),
    )
    assert read_journals(db) == (entry, inverse, replacement)
    assert read_journals(db, active_only=True) == (replacement,)
    audit_journal_projections(db)


def test_derived_principal_target_is_distinct_from_imported_evidence(profile):
    db, _evidence, entry = profile
    row = db.execute("SELECT row_id FROM SourceObservations ORDER BY row_id LIMIT 1").fetchone()[0]
    db.execute(
        "INSERT INTO LoanEvents(key,sequence,manifest,entry_versions,reference,reason,request_basis,record_sha256) VALUES ('loan',1,'{}','[]','reference','reason','basis',?)",
        (bytes(32),),
    )
    db.execute(
        "INSERT INTO DerivedFinancialObservations(key,event_id,row_id,account_id,amount_minor,effective_date) VALUES ('principal',1,?,1,-105,'2026-01-15')",
        (row,),
    )
    derived = replace(
        entry,
        postings=(
            Posting("bank", -105, (Allocation(encode_derived_allocation("principal"), -105),)),
            Posting("expense", 105),
        ),
    )
    insert_journal(db, derived)
    assert db.execute(
        "SELECT source_observation_id,derived_observation_id FROM JournalPostingAllocations"
    ).fetchone() == (None, 1)
    assert read_journals(db) == (derived,)
    audit_journal_projections(db)


def test_retry_and_audit_reject_changed_normalized_projection(profile):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    db.execute("UPDATE JournalEntryFacts SET description='Changed'")
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        audit_journal_projections(db)
    with pytest.raises(JournalStorageError, match="journal_key_conflict"):
        insert_journal(db, entry)


def test_audit_rejects_swapped_journal_chronology(profile):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    insert_journal(db, replace(entry, key="second"))
    db.execute("UPDATE JournalEntryFacts SET sequence=99 WHERE entry_id=1")
    db.execute("UPDATE JournalEntryFacts SET sequence=1 WHERE entry_id=2")
    db.execute("UPDATE JournalEntryFacts SET sequence=2 WHERE entry_id=1")
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        audit_journal_projections(db)
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        insert_journal(db, entry)


def test_exact_retry_and_active_read_reject_changed_current_state(profile):
    db, _evidence, entry = profile
    identifier, _ = insert_journal(db, entry)
    db.execute("UPDATE CurrentJournalEntries SET active=0 WHERE entry_id=?", (identifier,))
    with pytest.raises(JournalStorageError, match="journal_current_integrity"):
        insert_journal(db, entry)
    with pytest.raises(JournalStorageError, match="journal_current_integrity"):
        read_journals(db, active_only=True)


@pytest.mark.parametrize("postings", [None, {}, "wrong", 1, True, []])
def test_raw_manifest_writer_refuses_missing_null_and_wrong_posting_array(profile, postings):
    db, _evidence, entry = profile
    data = json.loads(journal_payload(entry))
    data["postings"] = postings
    for payload in (data, {key: value for key, value in data.items() if key != "postings"}):
        with pytest.raises(sqlite3.IntegrityError, match="journal_entry_invalid"):
            db.execute(
                "INSERT INTO JournalEntries(key,payload) VALUES (?,?)",
                (entry.key, json.dumps(payload, sort_keys=True, separators=(",", ":"))),
            )
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_exact_balance_guard_accepts_intermediate_sql_sum_overflow(profile):
    db, _evidence, entry = profile
    amount = 2**62
    large = replace(
        entry,
        origin="manual",
        reason="Explicit",
        postings=(
            Posting("bank", amount),
            Posting("bank", amount),
            Posting("expense", -amount),
            Posting("expense", -amount),
        ),
    )
    insert_journal(db, large)
    assert read_journals(db) == (large,)
    audit_journal_projections(db)
    invalid = replace(large, key="unbalanced", postings=(*large.postings[:-1], Posting("expense", -amount + 1)))
    with pytest.raises(sqlite3.IntegrityError, match="journal_entry_invalid"):
        db.execute("INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (invalid.key, journal_payload(invalid)))
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (1,)


def test_missing_guard_registration_fails_closed(profile):
    db, _evidence, entry = profile
    db.create_function("parsetrail_journal_manifest_valid", 2, None)
    with pytest.raises(sqlite3.OperationalError):
        db.execute("INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, journal_payload(entry)))
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("active_only", [False, True])
def test_allow_missing_still_rejects_known_entry_with_missing_projections(profile, active_only):
    db, _evidence, entry = profile
    identifier, _ = insert_journal(db, entry)
    db.execute("DELETE FROM JournalPostingAllocations WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM JournalPostings WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM JournalEntryFacts WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM CurrentJournalEntries WHERE entry_id=?", (identifier,))
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        read_journals(db, entry_keys=(entry.key, "absent"), allow_missing=True, active_only=active_only)


def test_insert_and_exact_retry_do_not_read_retained_manifest(profile):
    db, _evidence, entry = profile

    def authorizer(action, table, column, _database, trigger):
        return (
            sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ
            and table == "JournalEntries"
            and column == "payload"
            and trigger != "materialize_journal_entry"
            else sqlite3.SQLITE_OK
        )

    db.set_authorizer(authorizer)
    assert insert_journal(db, entry) == (1, True)
    assert insert_journal(db, entry) == (1, False)
    assert read_journals(db) == (entry,)


def test_selected_reader_rejects_known_header_without_mandatory_postings(profile):
    db, _evidence, entry = profile
    identifier, _ = insert_journal(db, entry)
    db.execute("DELETE FROM JournalPostingAllocations WHERE entry_id=?", (identifier,))
    db.execute("DELETE FROM JournalPostings WHERE entry_id=?", (identifier,))
    with pytest.raises(JournalStorageError, match="journal_projection_integrity"):
        read_journals(db, entry_keys=(entry.key,), allow_missing=True)
