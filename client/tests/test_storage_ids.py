"""Isolated compact-schema identity and relational-ownership checks."""

import hashlib
import sqlite3
from datetime import date

import pytest
from parsetrail.core.evidence_reference import encode_derived_allocation, encode_source_allocation
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.settlements import TransferMovement
from parsetrail.core.storage_event_sides import SIDE_FACTS_SQL, insert_movement
from parsetrail.core.storage_ids import (
    ExtractionNodeRef,
    StorageIdentityError,
    archive_ids,
    digest_bytes,
    digest_hex,
    entity_ids,
    observation_ids,
)
from parsetrail.core.storage_journals import JOURNAL_SQL, configure_journal_connection, insert_journal, journal_payload
from parsetrail.core.storage_schema import ARCHIVE_SQL, FINANCIAL_SQL, RESOLUTION_SQL, TABLES, TRANSACTION_SQL


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(
        ARCHIVE_SQL
        + """
        CREATE TABLE SourceExtractions (
            id INTEGER PRIMARY KEY,source_id INTEGER NOT NULL REFERENCES Sources(id),
            canonical_sha256 BLOB NOT NULL,UNIQUE(id,source_id)
        );
        CREATE TABLE CurrentExtractions (
            source_id INTEGER PRIMARY KEY REFERENCES Sources(id),extraction_id INTEGER NOT NULL UNIQUE,
            FOREIGN KEY(extraction_id,source_id) REFERENCES SourceExtractions(id,source_id)
        );
        CREATE TABLE SourceFactNodes (
            node_id INTEGER PRIMARY KEY,extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
            logical_id BLOB NOT NULL,kind TEXT NOT NULL,UNIQUE(extraction_id,logical_id),
            UNIQUE(node_id,extraction_id)
        );
        CREATE TABLE SourceObservations (
            row_id INTEGER PRIMARY KEY,extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
            UNIQUE(row_id,extraction_id),
            FOREIGN KEY(row_id,extraction_id) REFERENCES SourceFactNodes(node_id,extraction_id)
        );
        """
        + FINANCIAL_SQL
        + RESOLUTION_SQL
        + TRANSACTION_SQL
        + SIDE_FACTS_SQL
        + JOURNAL_SQL
    )
    configure_journal_connection(connection)
    connection.execute("BEGIN")
    try:
        yield connection
    finally:
        connection.close()


def _journal(db, key, *, stage_derived=False):
    selected = db.execute("SELECT key,id FROM Accounts ORDER BY id LIMIT 1").fetchone()
    if selected is None:
        account = db.execute(
            "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES('fixture-bank','Bank','asset','USD','financial','normal') RETURNING id"
        ).fetchone()[0]
        account_key = "fixture-bank"
    else:
        account_key, account = selected
    entry = JournalEntry(
        key,
        "event:" + key,
        date(2026, 1, 5),
        "Identity boundary fixture",
        (
            Posting(
                account_key, -500, (Allocation(encode_derived_allocation("principal"), -500),) if stage_derived else ()
            ),
            Posting(account_key, 500),
        ),
        origin="manual",
        reviewed=False,
    )
    if not stage_derived:
        return insert_journal(db, entry)[0]
    # Stage a real record to exercise FK/XOR constraints before its mandatory
    # finalization. The test supplies its one valid allocation and then seals.
    event = db.execute("INSERT INTO JournalEvents(key) VALUES(?) RETURNING event_id", (entry.event_id,)).fetchone()[0]
    identifier = db.execute("SELECT COALESCE(MAX(entry_id),0)+1 FROM JournalEntries").fetchone()[0]
    db.execute(
        "INSERT INTO JournalEntries(entry_id,key,canonical_sha256,finalize_id) VALUES(?,?,?,?)",
        (identifier, key, hashlib.sha256(journal_payload(entry).encode()).digest(), identifier),
    )
    db.execute(
        "INSERT INTO JournalEntryFacts VALUES(?,?,?,?,?,?,?,?)",
        (identifier, event, "2026-01-05", entry.description, "manual", 0, "", identifier),
    )
    db.executemany(
        "INSERT INTO JournalPostings VALUES(?,?,?,?)",
        ((identifier, i, account, p.amount_minor) for i, p in enumerate(entry.postings)),
    )
    return identifier


def source(db, source_hash, extraction_hash, row_hash):
    source_id = db.execute(
        "INSERT INTO Sources(sha256,suffix,size) VALUES (?,'.csv',1) RETURNING id", (digest_bytes(source_hash),)
    ).fetchone()[0]
    db.execute("INSERT INTO SourceOriginals VALUES (?,?)", (source_id, b"x"))
    extraction = db.execute(
        "INSERT INTO SourceExtractions(source_id,canonical_sha256) VALUES (?,?) RETURNING id",
        (source_id, digest_bytes(extraction_hash)),
    ).fetchone()[0]
    db.execute("INSERT INTO CurrentExtractions VALUES (?,?)", (source_id, extraction))
    row_id = db.execute(
        "INSERT INTO SourceFactNodes(extraction_id,logical_id,kind) VALUES (?,?,'observation') RETURNING node_id",
        (extraction, digest_bytes(row_hash)),
    ).fetchone()[0]
    db.execute("INSERT INTO SourceObservations VALUES (?,?)", (row_id, extraction))
    return source_id, extraction, row_id


def test_digest_codecs_reject_noncanonical_types_and_lengths():
    assert digest_hex(digest_bytes("ab" * 32)) == "ab" * 32
    for value in ("AB" * 32, "0" * 63, b"0" * 64, None):
        with pytest.raises(StorageIdentityError, match="invalid_digest_identity"):
            digest_bytes(value)
    for value in ("a" * 32, b"a", bytearray(32), None):
        with pytest.raises(StorageIdentityError, match="invalid_stored_digest_identity"):
            digest_hex(value)


def test_archive_schema_rejects_text_digest_and_wrong_binary_length(db):
    for digest in ("a" * 32, b"a" * 31, b"a" * 33):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO Sources(sha256,suffix,size) VALUES (?,'.csv',1)", (digest,))
    assert db.execute("SELECT COUNT(*) FROM Sources").fetchone() == (0,)


def test_set_resolution_is_bounded_and_preserves_domain_keys(db):
    keys = tuple(f"account:{number}" for number in range(401))
    db.executemany(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES (?,?,'asset','USD','financial','normal')",
        ((key, key) for key in reversed(keys)),
    )
    statements = []
    db.set_trace_callback(statements.append)
    resolved = entity_ids(db, "account", (*keys, keys[0]))
    db.set_trace_callback(None)
    assert set(resolved) == set(keys)
    assert resolved[keys[0]] != 1
    assert len(statements) == 3
    assert all(type(identifier) is int for identifier in resolved.values())


def test_missing_identity_set_refuses_without_writes(db):
    before = db.total_changes
    with pytest.raises(StorageIdentityError, match="domain_identity_missing"):
        entity_ids(db, "account", ("missing",))
    assert db.total_changes == before
    with pytest.raises(StorageIdentityError, match="unknown_identity_domain"):
        entity_ids(db, "Accounts; DROP TABLE Sources", ())
    with pytest.raises(StorageIdentityError, match="invalid_domain_identity_set"):
        entity_ids(db, "account", "account:key")


def test_observation_resolution_requires_full_extraction_namespace(db):
    first = source(db, "01" * 32, "11" * 32, "ff" * 32)
    second = source(db, "02" * 32, "22" * 32, "ff" * 32)
    references = (
        ExtractionNodeRef("01" * 32, "11" * 32, "ff" * 32),
        ExtractionNodeRef("02" * 32, "22" * 32, "ff" * 32),
    )
    assert observation_ids(db, references) == {references[0]: first[2], references[1]: second[2]}
    wrong = ExtractionNodeRef("01" * 32, "22" * 32, "ff" * 32)
    with pytest.raises(StorageIdentityError, match="extraction_node_identity_missing"):
        observation_ids(db, (wrong,))
    assert archive_ids(db, "source", (references[0].source_sha256,)) == {references[0].source_sha256: first[0]}


def test_historical_node_resolution_never_implicitly_uses_current_head(db):
    source_id, extraction, row = source(db, "01" * 32, "11" * 32, "ff" * 32)
    db.execute("DELETE FROM CurrentExtractions WHERE source_id=?", (source_id,))
    reference = ExtractionNodeRef("01" * 32, "11" * 32, "ff" * 32)
    with pytest.raises(StorageIdentityError, match="extraction_node_identity_missing"):
        observation_ids(db, (reference,))
    assert observation_ids(db, (reference,), current=False) == {reference: row}
    assert db.execute("SELECT extraction_id FROM SourceObservations WHERE row_id=?", (row,)).fetchone() == (extraction,)


def test_source_ownership_is_enforced_by_foreign_keys(db):
    first = source(db, "01" * 32, "11" * 32, "ff" * 32)
    second = source(db, "02" * 32, "22" * 32, "ff" * 32)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE CurrentExtractions SET extraction_id=? WHERE source_id=?", (second[1], first[0]))
    db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES ('bank','Bank','asset','USD','financial','normal')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO PendingTransferReviews(row_id,extraction_id,account_id,context_sha256,"
            "action,request_basis,reason,record_sha256,created_at) VALUES (?,?,1,?,'pending','basis','reason',?,'now')",
            (first[2], second[1], bytes(32), bytes(32)),
        )


def test_snapshot_required_and_no_whole_profile_identity_cache(db):
    db.execute("COMMIT")
    with pytest.raises(StorageIdentityError, match="identity_resolution_requires_snapshot"):
        entity_ids(db, "account", ())
    with pytest.raises(StorageIdentityError, match="identity_resolution_requires_snapshot"):
        observation_ids(db, ())


def test_financial_schema_relational_keys_are_integer():
    # Typed semantic keys are deliberate; presentation families are fixed
    # configuration names, not financial entity identifiers or hash foreign keys.
    semantic_keys = {
        ("CategoryBudgetRates", "effective_month"),
        ("AssetPurchaseBudgetRates", "effective_month"),
        ("SourceAccountBindings", "source_identity"),
        ("SourceAccountBindings", "source_identity_form"),
        ("DraftVersionBlockers", "code"),
        ("ReviewColumnLayouts", "family"),
        ("CompactReceiptJournals", "member_kind"),
        ("CompactReceiptRevisions", "result_kind"),
    }
    observed_semantic_keys = set()
    for table, columns in TABLES.items():
        for name, datatype, _required, primary in columns:
            if primary and (table, name) in semantic_keys:
                assert datatype == "TEXT", (table, name, datatype)
                observed_semantic_keys.add((table, name))
            elif primary:
                assert datatype == "INTEGER", (table, name, datatype)
    assert observed_semantic_keys == semantic_keys


def test_draft_heads_predecessors_and_membership_reject_other_owners(db):
    first = source(db, "01" * 32, "11" * 32, "fa" * 32)
    second = source(db, "02" * 32, "22" * 32, "fb" * 32)
    draft_ids = []
    for number, (_source_id, extraction, row) in enumerate((first, second), 1):
        draft = db.execute(
            "INSERT INTO DraftTransactions(key,row_id,extraction_id,recipe_version,candidate_kind) "
            "VALUES (?,?,?,'candidate-v2','activity') RETURNING draft_id",
            (bytes([number]) * 32, row, extraction),
        ).fetchone()[0]
        draft_ids.append(draft)
        db.execute(
            "INSERT INTO DraftVersions(key,draft_id,version_ordinal,action,reason) VALUES (?,?,0,'candidate','')",
            (f"candidate:{number}", draft),
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO DraftHeads VALUES (?,2)", (draft_ids[0],))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason) "
            "VALUES ('changed',?,1,2,'withdrawn','reason')",
            (draft_ids[0],),
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO SourceCandidateMembership VALUES (?,?,NULL)", (first[2], draft_ids[1]))
    for claimed_row in (second[2],):
        with pytest.raises(sqlite3.IntegrityError, match="draft_source_claim_owner_invalid"):
            db.execute("INSERT INTO DraftSourceClaims VALUES (1,?,'monetary',-500)", (claimed_row,))
    db.execute("INSERT INTO DraftSourceClaims VALUES (1,?,'monetary',-500)", (first[2],))
    db.execute("INSERT INTO DraftHeads VALUES (?,1)", (draft_ids[0],))
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_draft_predecessors_reject_self_cycles_and_skipped_versions(db):
    _source_id, extraction, row = source(db, "01" * 32, "11" * 32, "ff" * 32)
    db.execute(
        "INSERT INTO DraftTransactions(key,row_id,extraction_id,recipe_version,candidate_kind) "
        "VALUES (?, ?,?,'candidate-v2','activity')",
        (bytes(32), row, extraction),
    )
    db.execute(
        "INSERT INTO DraftVersions(key,draft_id,version_ordinal,action,reason) VALUES ('initial',1,0,'candidate','')"
    )
    for version, ordinal, prior in ((2, 1, 2), (2, 1, 3), (2, 2, 1)):
        with pytest.raises(sqlite3.IntegrityError, match="draft_version_predecessor_invalid"):
            db.execute(
                "INSERT INTO DraftVersions(version_id,key,draft_id,version_ordinal,prior_version_id,action,reason) "
                "VALUES (?,'bad',1,?,?,'withdrawn','reason')",
                (version, ordinal, prior),
            )
    db.execute(
        "INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason) "
        "VALUES ('second',1,1,1,'withdrawn','reason')"
    )
    assert db.execute(
        "SELECT key,version_ordinal,prior_version_id FROM DraftVersions ORDER BY version_ordinal"
    ).fetchall() == [("initial", 0, None), ("second", 1, 1)]


def test_posting_allocation_requires_exactly_one_typed_target_and_real_posting(db):
    _source_id, _extraction, row = source(db, "01" * 32, "11" * 32, "ff" * 32)
    db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES ('bank','Bank','asset','USD','financial','normal')"
    )
    db.execute(
        "INSERT INTO LoanEvents(key,sequence,manifest,entry_versions,reference,reason,request_basis,record_sha256) "
        "VALUES ('event',1,'{}','[]','ref','reason','basis',?)",
        (bytes(32),),
    )
    db.execute(
        "INSERT INTO DerivedFinancialObservations(key,event_id,row_id,account_id,amount_minor,effective_date) "
        "VALUES ('principal',1,?,1,-500,'2026-01-05')",
        (row,),
    )
    _journal(db, "entry", stage_derived=True)
    for source_target, derived_target in ((None, None), (row, 1)):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO JournalPostingAllocations VALUES (1,0,0,?,?,-500)", (source_target, derived_target))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO JournalPostingAllocations VALUES (1,9,0,?,NULL,-500)", (row,))
    db.execute("INSERT INTO JournalPostingAllocations VALUES (1,0,0,NULL,1,-500)")
    db.execute("INSERT INTO JournalFinalizations VALUES(1)")
    assert db.execute(
        "SELECT source_observation_id,derived_observation_id,amount_minor FROM JournalPostingAllocations"
    ).fetchone() == (None, 1, -500)


def test_draft_journal_link_requires_its_exact_posted_version_entry(db):
    _source_id, extraction, row = source(db, "01" * 32, "11" * 32, "ff" * 32)
    db.execute(
        "INSERT INTO DraftTransactions(key,row_id,extraction_id,recipe_version,candidate_kind) "
        "VALUES (?, ?,?,'candidate-v2','activity')",
        (bytes(32), row, extraction),
    )
    db.execute(
        "INSERT INTO DraftVersions(key,draft_id,version_ordinal,action,reason) VALUES ('initial',1,0,'candidate','')"
    )
    _journal(db, "first")
    _journal(db, "other")
    db.execute(
        "INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason,entry_id) "
        "VALUES ('posted',1,1,1,'posted','reason',1)"
    )
    for entry, version in ((2, 2), (1, 1)):
        with pytest.raises(sqlite3.IntegrityError, match="draft_journal_link_owner_invalid"):
            db.execute("INSERT INTO DraftJournalLinks VALUES (?,1,?)", (entry, version))
    db.execute("INSERT INTO DraftJournalLinks VALUES (1,1,2)")
    assert db.execute("SELECT * FROM DraftJournalLinks").fetchall() == [(1, 1, 2)]


def test_resolution_endpoint_registry_supports_distinct_typed_owners(db):
    _source_id, extraction, row = source(db, "01" * 32, "11" * 32, "ff" * 32)
    db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES ('bank','Bank','asset','USD','financial','normal')"
    )
    _journal(db, "entry")
    db.execute(
        "INSERT INTO LoanEvents(key,sequence,manifest,entry_versions,reference,reason,request_basis,record_sha256) VALUES ('loan',1,'{}','[]','ref','reason','basis',?)",
        (bytes(32),),
    )
    db.execute(
        "INSERT INTO UnresolvedTransferLegs(key,row_id,extraction_id,account_id,entry_id,reason,request_basis,record_sha256,created_at) VALUES ('transfer',?,?,1,1,'reason','basis',?,'now')",
        (row, extraction, bytes(32)),
    )
    insert_movement(
        db,
        "UnresolvedTransferLegs",
        1,
        TransferMovement(
            encode_source_allocation(ExtractionNodeRef("01" * 32, "11" * 32, "ff" * 32)),
            "01" * 32,
            "bank",
            "Bank",
            "asset",
            "2026-01-05",
            "observed",
            True,
            -500,
            "Boundary",
        ),
    )
    db.execute(
        "INSERT INTO LoanOriginationEvents(key,row_id,extraction_id,account_id,manifest,entry_versions,reason,request_basis,record_sha256,created_at) VALUES ('origination',?,?,1,'{}','[]','reason','basis',?,'now')",
        (row, extraction, bytes(32)),
    )
    for column in ("unresolved_event_id", "loan_event_id", "origination_event_id"):
        db.execute(f"INSERT INTO ResolutionEndpoints({column}) VALUES (1)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f"INSERT INTO ResolutionEndpoints({column}) VALUES (1)")
    for values in ((None, None, None), (1, 1, None), (None, 1, 1), (1, 1, 1), (999, None, None)):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO ResolutionEndpoints(unresolved_event_id,loan_event_id,origination_event_id) VALUES (?,?,?)",
                values,
            )
    db.execute(
        "INSERT INTO TransferResolutionLinks(key,outgoing_id,incoming_id,outgoing_version,incoming_version,reason,request_basis,record_sha256,created_at) VALUES ('link',1,2,'out','in','reason','basis',?,'now')",
        (bytes(32),),
    )
    assert db.execute("SELECT outgoing_id,incoming_id FROM TransferResolutionLinks").fetchone() == (1, 2)


def test_bank_funding_anchor_and_loan_extraction_are_independently_referenced(db):
    _bank_source, bank_extraction, bank_row = source(db, "01" * 32, "11" * 32, "fa" * 32)
    _loan_source, loan_extraction, _loan_row = source(db, "02" * 32, "22" * 32, "fb" * 32)
    db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES ('loan','Loan','liability','USD','financial','normal')"
    )
    statement = (
        "INSERT INTO LoanOriginationEvents(key,row_id,extraction_id,account_id,bank_row_id,manifest,entry_versions,reason,request_basis,record_sha256,created_at) "
        "VALUES (?,?,?,1,?,'{\"mode\":\"bank_funding\"}','[]','reason','basis',?,'now')"
    )
    db.execute(statement, ("funding", bank_row, loan_extraction, bank_row, bytes(32)))
    assert bank_extraction != loan_extraction
    assert db.execute("SELECT row_id,extraction_id FROM LoanOriginationEvents").fetchone() == (
        bank_row,
        loan_extraction,
    )
    for row, extraction in ((999, loan_extraction), (bank_row, 999)):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(statement, ("invalid", row, extraction, bank_row, bytes(32)))
