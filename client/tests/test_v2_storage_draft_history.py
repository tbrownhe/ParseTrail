"""Combined immutable draft chronology, financial heads and typed source uses."""

import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core.ledger import Allocation, Posting
from parsetrail.core.v2_evidence_reference import decode_source_allocation
from parsetrail.core.v2_storage_candidates import (
    audit_import_candidates,
    insert_import_candidates,
    read_draft_candidates,
)
from parsetrail.core.v2_storage_draft_history import SQL
from parsetrail.core.v2_storage_ids import observation_ids
from parsetrail.core.v2_storage_journals import insert_journal

from .test_v2_storage_journals import profile as profile


def install(db, evidence):
    # executescript commits, so install before opening the test's owning scope.
    db.executescript(SQL)
    db.execute("BEGIN")
    insert_import_candidates(db, evidence)


def selected_row(db, entry):
    reference = decode_source_allocation(entry.postings[0].allocations[0].observation_id)
    return observation_ids(db, (reference,))[reference]


def claim(db, entry, row):
    identifier, _ = insert_journal(db, entry)
    db.execute("INSERT INTO JournalAllocations VALUES (?,?,?)", (identifier, row, entry.postings[0].amount_minor))
    return identifier


def test_post_retire_repost_preserves_chronology_and_current_requirements(profile):
    db, evidence, entry = profile
    install(db, evidence)
    row = selected_row(db, entry)
    original = claim(db, entry, row)
    current = next(
        candidate
        for candidate in read_draft_candidates(db)
        if candidate.row_id == entry.postings[0].allocations[0].observation_id
    )
    assert current.action == "posted" and current.blockers == () and current.active_consumed_minor == -105
    inverse = replace(
        entry,
        key="inverse",
        origin="reversal",
        reason="Withdraw",
        postings=tuple(Posting(p.account_id, -p.amount_minor) for p in entry.postings),
    )
    reversal, _ = insert_journal(db, inverse)
    db.execute(
        "INSERT INTO JournalRetirements(original_id,reversal_id,reason) VALUES (?,?,'Withdraw')", (original, reversal)
    )
    withdrawn = next(candidate for candidate in read_draft_candidates(db) if candidate.row_id == current.row_id)
    assert withdrawn.action == "withdrawn" and withdrawn.active_consumed_minor == 0
    assert withdrawn.blockers == ("account_unknown", "interpretation_required")
    claim(db, replace(entry, key="repost"), row)
    draft = db.execute("SELECT draft_id FROM DraftTransactions WHERE row_id=?", (row,)).fetchone()[0]
    history = db.execute(
        "SELECT version_ordinal,action,prior_version_id,version_id FROM DraftVersions WHERE draft_id=? ORDER BY version_ordinal",
        (draft,),
    ).fetchall()
    assert [(ordinal, action) for ordinal, action, _prior, _id in history] == [
        (0, "candidate"),
        (1, "posted"),
        (2, "withdrawn"),
        (3, "posted"),
    ]
    assert all(history[index][2] == history[index - 1][3] for index in range(1, len(history)))
    audit_import_candidates(db, evidence)
    assert db.execute("SELECT COUNT(*) FROM DraftVersionBlockers").fetchone() == (0,)


def test_chronological_predecessor_stays_latest_when_head_restores_older_active_posting(profile):
    db, evidence, entry = profile
    install(db, evidence)
    row = selected_row(db, entry)
    reference = entry.postings[0].allocations[0].observation_id
    first = replace(
        entry, key="partial1", postings=(Posting("bank", -50, (Allocation(reference, -50),)), Posting("expense", 50))
    )
    second = replace(
        entry, key="partial2", postings=(Posting("bank", -55, (Allocation(reference, -55),)), Posting("expense", 55))
    )
    first_id = claim(db, first, row)
    second_id = claim(db, second, row)
    inverse = replace(
        second,
        key="inverse",
        origin="reversal",
        reason="Withdraw",
        postings=tuple(Posting(p.account_id, -p.amount_minor) for p in second.postings),
    )
    reversal, _ = insert_journal(db, inverse)
    db.execute(
        "INSERT INTO JournalRetirements(original_id,reversal_id,reason) VALUES (?,?,'Withdraw')", (second_id, reversal)
    )
    restored = db.execute(
        "SELECT v.entry_id FROM DraftHeads h JOIN DraftVersions v ON v.version_id=h.version_id JOIN DraftTransactions d ON d.draft_id=h.draft_id WHERE d.row_id=?",
        (row,),
    ).fetchone()[0]
    assert restored == first_id
    claim(db, replace(second, key="partial3"), row)
    history = db.execute(
        "SELECT v.version_id,v.prior_version_id,v.version_ordinal,v.action FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id WHERE d.row_id=? ORDER BY v.version_ordinal",
        (row,),
    ).fetchall()
    assert [record[3] for record in history] == ["candidate", "posted", "posted", "withdrawn", "posted"]
    assert history[-1][1] == history[-2][0]
    assert db.execute("SELECT amount_minor FROM CurrentSourceConsumption WHERE row_id=?", (row,)).fetchone() == (-105,)


def test_injected_later_write_failure_rolls_back_journal_claim_and_authored_head(profile):
    db, evidence, entry = profile
    install(db, evidence)
    row = selected_row(db, entry)
    before = db.execute("SELECT draft_id,version_id FROM DraftHeads ORDER BY draft_id").fetchall()
    db.execute("SAVEPOINT complete_post")
    claim(db, entry, row)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO DraftJournalLinks VALUES (999,999,999)")
    db.execute("ROLLBACK TO complete_post")
    db.execute("RELEASE complete_post")
    assert db.execute("SELECT draft_id,version_id FROM DraftHeads ORDER BY draft_id").fetchall() == before
    assert db.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    assert db.execute("SELECT COUNT(*) FROM DraftVersions WHERE action<>'candidate'").fetchone() == (0,)
