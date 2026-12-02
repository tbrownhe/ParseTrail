"""SQL journal seals reject incomplete, reordered and post-publication mutations."""

import hashlib
import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core.storage_journals import insert_journal, journal_payload, read_journals, stored_journal_payloads

from . import test_storage_journals as journal_fixtures

profile = journal_fixtures.profile


def raw_copy(db, entry):
    """An adversarial SQL writer bypassing insert_journal's Python validation."""
    changed = replace(entry, key="adversarial")
    db.execute(
        "INSERT INTO JournalEntries(entry_id,key,canonical_sha256,finalize_id) VALUES(2,?,?,2)",
        (changed.key, hashlib.sha256(journal_payload(changed).encode()).digest()),
    )
    db.execute(
        "INSERT INTO JournalEntryFacts SELECT 2,event_id,posting_date,description,origin,reviewed,reason,2 FROM JournalEntryFacts WHERE entry_id=1"
    )
    db.execute(
        "INSERT INTO JournalPostings SELECT 2,posting_ordinal,account_id,amount_minor FROM JournalPostings WHERE entry_id=1"
    )
    db.execute(
        "INSERT INTO JournalPostingAllocations SELECT 2,posting_ordinal,allocation_ordinal,source_observation_id,derived_observation_id,amount_minor FROM JournalPostingAllocations WHERE entry_id=1"
    )


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM JournalEntryFacts WHERE entry_id=2",
        "DELETE FROM JournalPostingAllocations WHERE entry_id=2",
        "DELETE FROM JournalPostings WHERE entry_id=2 AND posting_ordinal=1",
        "UPDATE JournalPostings SET posting_ordinal=5 WHERE entry_id=2 AND posting_ordinal=1",
        "UPDATE JournalPostingAllocations SET allocation_ordinal=2 WHERE entry_id=2",
        "UPDATE JournalEntryFacts SET posting_date='20260115' WHERE entry_id=2",
        "UPDATE JournalEntries SET canonical_sha256=zeroblob(32) WHERE entry_id=2",
        "UPDATE JournalPostings SET amount_minor=104 WHERE entry_id=2 AND posting_ordinal=1",
    ],
)
def test_finalization_independently_validates_complete_typed_record(profile, damage):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    db.execute("SAVEPOINT attack")
    try:
        raw_copy(db, entry)
        db.execute(damage)
        with pytest.raises(sqlite3.IntegrityError, match="journal_entry_invalid"):
            db.execute("INSERT INTO JournalFinalizations VALUES(2)")
        assert db.execute("SELECT entry_id FROM CurrentJournalEntries").fetchall() == [(1,)]
    finally:
        db.execute("ROLLBACK TO attack")
        db.execute("RELEASE attack")
    assert read_journals(db) == (entry,)


def test_unsealed_header_cannot_be_committed_even_when_caller_catches_validation_failure(profile):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    db.commit()
    raw_copy(db, entry)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.commit()
    db.rollback()
    assert db.execute("SELECT entry_id FROM JournalEntries").fetchall() == [(1,)]
    assert db.execute("SELECT entry_id FROM CurrentJournalEntries").fetchall() == [(1,)]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO JournalPostings VALUES(1,2,1,1)",
        "INSERT INTO JournalEntryFacts SELECT entry_id,event_id,posting_date,description,origin,reviewed,reason,sequence FROM JournalEntryFacts WHERE entry_id=1",
        "INSERT INTO JournalPostingAllocations SELECT entry_id,1,0,source_observation_id,derived_observation_id,amount_minor FROM JournalPostingAllocations WHERE entry_id=1",
    ],
)
def test_sealed_record_cannot_gain_additional_children(profile, statement):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    with pytest.raises(sqlite3.IntegrityError, match="journal_entry_finalized"):
        db.execute(statement)
    assert read_journals(db) == (entry,)


def test_event_identity_is_integer_joined_once_and_historical_domain_keys_are_unchanged(profile):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    insert_journal(db, replace(entry, key="same-event-second-entry"))
    assert db.execute("SELECT event_id,key FROM JournalEvents").fetchall() == [(1, entry.event_id)]
    assert db.execute("SELECT event_id,typeof(event_id) FROM JournalEntryFacts").fetchall() == [
        (1, "integer"),
        (1, "integer"),
    ]
    assert "payload" not in {row[1] for row in db.execute("PRAGMA table_info(JournalEntries)")}
    assert db.execute("SELECT key FROM JournalEntries ORDER BY entry_id").fetchall() == [
        (entry.key,),
        ("same-event-second-entry",),
    ]


def test_canonical_inspection_owns_only_its_missing_read_snapshot(profile):
    db, _evidence, entry = profile
    insert_journal(db, entry)
    before = db.total_changes
    assert db.in_transaction
    assert stored_journal_payloads(db) == {entry.key: journal_payload(entry)}
    assert db.in_transaction and db.total_changes == before
    db.commit()
    assert stored_journal_payloads(db, (entry.key,)) == {entry.key: journal_payload(entry)}
    assert not db.in_transaction and db.total_changes == before
    db.execute("BEGIN IMMEDIATE")
    assert stored_journal_payloads(db) == {entry.key: journal_payload(entry)}
    assert db.in_transaction
    db.rollback()


def test_multi_entry_batch_prediction_counts_shared_event_identity_once(tmp_path):
    from datetime import date

    from parsetrail.core.ledger import JournalEntry, Posting
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.storage_journals import JournalStorageError, prepare_journal_inserts
    from parsetrail.core.transaction_posting import expected_journal_insert_changes
    from parsetrail.core.transactions import transaction_scope

    with ProfileStore.create(tmp_path / "profile.db") as store:
        store.add_category_account("expense:test", "Test outlays", "expense")
        store.add_category_account("income:test", "Test income", "income")
        entry = JournalEntry(
            "first",
            "shared-event",
            date(2026, 1, 15),
            "Unreviewed synthetic record",
            (Posting("expense:test", 1), Posting("income:test", -1)),
            origin="manual",
            reviewed=False,
        )
        with transaction_scope(store, write=True):
            entries = tuple(replace(entry, key=f"entry-{number}") for number in range(40))
            planned = set()
            existing = frozenset(key for (key,) in store.connection.execute("SELECT key FROM JournalEvents"))
            statements = []
            store.connection.set_trace_callback(statements.append)
            expected = sum(
                expected_journal_insert_changes(
                    store.connection, item, planned_events=planned, existing_events=existing
                )
                for item in entries
            )
            before = store.connection.total_changes
            prepared = prepare_journal_inserts(store.connection, entries)
            for item in entries:
                insert_journal(store.connection, item, prepared=prepared)
            store.connection.set_trace_callback(None)
            assert store.connection.total_changes - before == expected
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEvents").fetchone() == (1,)
            assert sum(sql.lstrip().upper().startswith("SELECT") for sql in statements) <= 50
        with transaction_scope(store, write=True):
            with pytest.raises(JournalStorageError, match="journal_preparation_obsolete"):
                insert_journal(store.connection, entries[0], prepared=prepared)
        with transaction_scope(store, write=False):
            with pytest.raises(JournalStorageError, match="journal_preparation_requires_owned_transaction"):
                prepare_journal_inserts(store.connection, entries)
