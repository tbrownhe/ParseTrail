"""Format-33 transaction records and mandatory common persistence projections.

These triggers are part of the format, not optional caches. Every existing
journal writer therefore produces the same relational accounting records.
"""

from __future__ import annotations

import sqlite3

SQL = """
CREATE TABLE ProfileState (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), profile_id TEXT NOT NULL UNIQUE,
    commit_revision INTEGER NOT NULL CHECK(commit_revision>=0)
);
CREATE TABLE DraftTransactions (
    draft_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
    row_id TEXT NOT NULL UNIQUE REFERENCES SourceObservations(row_id),
    recipe_version TEXT NOT NULL, candidate_kind TEXT NOT NULL,
    initial_version_id TEXT NOT NULL UNIQUE
);
CREATE TABLE DraftVersions (
    version_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES DraftTransactions(draft_id),
    prior_version_id TEXT REFERENCES DraftVersions(version_id),
    action TEXT NOT NULL CHECK(action IN ('candidate','posted','withdrawn','zero_reviewed','zero_withdrawn')),
    reason TEXT NOT NULL, entry_key TEXT REFERENCES JournalEntries(key),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE DraftHeads (
    draft_id TEXT PRIMARY KEY REFERENCES DraftTransactions(draft_id),
    version_id TEXT NOT NULL REFERENCES DraftVersions(version_id)
);
CREATE TABLE DraftEffects (
    version_id TEXT NOT NULL REFERENCES DraftVersions(version_id), effect_ordinal INTEGER NOT NULL,
    effect_role TEXT NOT NULL, account_id TEXT REFERENCES Accounts(id),
    amount_minor INTEGER, currency TEXT, effective_date TEXT, date_role TEXT NOT NULL,
    PRIMARY KEY(version_id,effect_ordinal), CHECK(amount_minor IS NULL OR typeof(amount_minor)='integer')
);
CREATE TABLE DraftSourceClaims (
    version_id TEXT NOT NULL REFERENCES DraftVersions(version_id),
    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
    claim_role TEXT NOT NULL CHECK(claim_role IN ('monetary','supporting')),
    amount_minor INTEGER, PRIMARY KEY(version_id,row_id),
    CHECK((claim_role='monetary' AND typeof(amount_minor)='integer' AND amount_minor<>0)
       OR (claim_role='supporting' AND amount_minor IS NULL))
);
CREATE TABLE DraftVersionBlockers (
    version_id TEXT NOT NULL REFERENCES DraftVersions(version_id), code TEXT NOT NULL,
    PRIMARY KEY(version_id,code)
);
CREATE TABLE SourceCandidateMembership (
    row_id TEXT PRIMARY KEY REFERENCES SourceObservations(row_id),
    draft_id TEXT REFERENCES DraftTransactions(draft_id), noncandidate_reason TEXT,
    CHECK((draft_id IS NULL)<>(noncandidate_reason IS NULL))
);
CREATE TABLE JournalEntryFacts (
    entry_key TEXT PRIMARY KEY REFERENCES JournalEntries(key), event_id TEXT NOT NULL,
    posting_date TEXT NOT NULL, description TEXT NOT NULL, origin TEXT NOT NULL,
    reviewed INTEGER NOT NULL CHECK(reviewed IN (0,1)), reason TEXT NOT NULL,
    sequence INTEGER NOT NULL UNIQUE
);
CREATE TABLE JournalPostings (
    entry_key TEXT NOT NULL REFERENCES JournalEntries(key), posting_ordinal INTEGER NOT NULL,
    account_id TEXT NOT NULL REFERENCES Accounts(id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_key,posting_ordinal)
);
CREATE TABLE JournalPostingAllocations (
    entry_key TEXT NOT NULL REFERENCES JournalEntries(key), posting_ordinal INTEGER NOT NULL,
    allocation_ordinal INTEGER NOT NULL, row_id TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_key,posting_ordinal,allocation_ordinal)
);
CREATE TABLE CurrentJournalEntries (
    entry_key TEXT PRIMARY KEY REFERENCES JournalEntries(key), active INTEGER NOT NULL CHECK(active IN (0,1))
);
CREATE TABLE DraftJournalLinks (
    entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
    draft_id TEXT NOT NULL REFERENCES DraftTransactions(draft_id),
    version_id TEXT NOT NULL REFERENCES DraftVersions(version_id),
    PRIMARY KEY(entry_key,draft_id)
);
CREATE TABLE PostingRequestReceipts (
    request_id TEXT PRIMARY KEY, request_kind TEXT NOT NULL, request_sha256 TEXT NOT NULL,
    request_payload TEXT NOT NULL,
    expected_revision INTEGER NOT NULL, committed_revision INTEGER NOT NULL,
    authorization_generation TEXT NOT NULL, result_payload TEXT NOT NULL,
    result_sha256 TEXT NOT NULL, record_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX source_observations_source_row ON SourceObservations(source_sha256,row_id);
CREATE INDEX journal_allocations_row_entry ON JournalAllocations(row_id,entry_key);
CREATE INDEX journal_postings_account_entry ON JournalPostings(account_id,entry_key);
CREATE INDEX journal_entries_date_key ON JournalEntryFacts(posting_date,entry_key);
CREATE INDEX draft_versions_draft ON DraftVersions(draft_id);
CREATE INDEX draft_links_draft_entry ON DraftJournalLinks(draft_id,entry_key);
CREATE VIEW CurrentSourceConsumption AS
    SELECT row_id,SUM(amount_minor) AS amount_minor FROM (
        SELECT a.row_id,a.amount_minor FROM JournalAllocations a JOIN CurrentJournalEntries c
            ON c.entry_key=a.entry_key AND c.active=1
        UNION ALL SELECT a.row_id,a.amount_minor FROM LoanSourceUses a JOIN CurrentJournalEntries c
            ON c.entry_key=a.entry_key AND c.active=1
        UNION ALL SELECT a.row_id,a.amount_minor FROM LoanOriginationSourceUses a JOIN CurrentJournalEntries c
            ON c.entry_key=a.entry_key AND c.active=1
    ) GROUP BY row_id;
"""


# Derive the strict metadata from this one current DDL. Referenced tables need
# not exist to inspect SQLite column/FK declarations; no profile is opened here.
def _metadata():
    with sqlite3.connect(":memory:") as connection:
        # The two measured indexes reference common tables owned by the store.
        connection.executescript(
            "CREATE TABLE SourceObservations(row_id TEXT,source_sha256 TEXT);"
            "CREATE TABLE JournalAllocations(row_id TEXT,entry_key TEXT);" + SQL
        )
        names = tuple(
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if row[0] not in {"SourceObservations", "JournalAllocations"}
        )
        tables = {
            name: tuple((r[1], r[2], r[3], r[5]) for r in connection.execute(f"PRAGMA table_info({name})"))
            for name in names
        }
        foreign_keys = {
            name: tuple((r[3], r[2], r[4]) for r in connection.execute(f"PRAGMA foreign_key_list({name})"))
            for name in names
        }
        objects = dict(
            connection.execute(
                "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT IN ('SourceObservations','JournalAllocations')"
            )
        )
    return tables, foreign_keys, objects


TABLES, FOREIGN_KEYS, OBJECTS = _metadata()
IMMUTABLE_TABLES = tuple(name for name in TABLES if name not in {"ProfileState", "DraftHeads", "CurrentJournalEntries"})

JOURNAL_TRIGGER_SQL = """
CREATE TRIGGER materialize_journal_entry AFTER INSERT ON JournalEntries BEGIN
    SELECT CASE WHEN json_valid(NEW.payload)<>1 OR json_extract(NEW.payload,'$.key')<>NEW.key
        OR json_type(NEW.payload,'$.postings')<>'array'
        OR json_array_length(NEW.payload,'$.postings')<2
        OR json_type(NEW.payload,'$.reviewed') NOT IN ('true','false')
        THEN RAISE(ABORT,'journal_entry_invalid') END;
    SELECT CASE WHEN EXISTS (SELECT 1 FROM json_each(NEW.payload,'$.postings') p
        WHERE json_type(p.value,'$.amount_minor')<>'integer' OR json_extract(p.value,'$.amount_minor')=0)
        OR (SELECT SUM(json_extract(p.value,'$.amount_minor')) FROM json_each(NEW.payload,'$.postings') p)<>0
        THEN RAISE(ABORT,'journal_entry_invalid') END;
    INSERT INTO JournalEntryFacts VALUES(NEW.key,json_extract(NEW.payload,'$.event_id'),
        json_extract(NEW.payload,'$.posting_date'),json_extract(NEW.payload,'$.description'),
        json_extract(NEW.payload,'$.origin'),json_extract(NEW.payload,'$.reviewed'),
        json_extract(NEW.payload,'$.reason'),(SELECT COALESCE(MAX(sequence),0)+1 FROM JournalEntryFacts));
    INSERT INTO JournalPostings SELECT NEW.key,CAST(p.key AS INTEGER),
        json_extract(p.value,'$.account_id'),json_extract(p.value,'$.amount_minor')
        FROM json_each(NEW.payload,'$.postings') p;
    INSERT INTO JournalPostingAllocations SELECT NEW.key,CAST(p.key AS INTEGER),CAST(a.key AS INTEGER),
        json_extract(a.value,'$.observation_id'),json_extract(a.value,'$.amount_minor')
        FROM json_each(NEW.payload,'$.postings') p,json_each(p.value,'$.allocations') a;
    INSERT INTO CurrentJournalEntries VALUES(NEW.key,1);
END;
CREATE TRIGGER materialize_journal_correction AFTER INSERT ON JournalCorrections BEGIN
    UPDATE CurrentJournalEntries SET active=0 WHERE entry_key IN (NEW.original_key,NEW.reversal_key);
END;
CREATE TRIGGER materialize_journal_retirement AFTER INSERT ON JournalRetirements BEGIN
    UPDATE CurrentJournalEntries SET active=0 WHERE entry_key IN (NEW.original_key,NEW.reversal_key);
END;
CREATE TRIGGER materialize_draft_inactive AFTER UPDATE OF active ON CurrentJournalEntries
WHEN OLD.active=1 AND NEW.active=0 BEGIN
    INSERT INTO DraftVersions(version_id,draft_id,prior_version_id,action,reason,entry_key)
        SELECT 'inactive:'||NEW.entry_key||':'||l.draft_id,l.draft_id,h.version_id,'withdrawn',
            COALESCE((SELECT reason FROM JournalRetirements WHERE original_key=NEW.entry_key),
                     (SELECT reason FROM JournalCorrections WHERE original_key=NEW.entry_key),''),NEW.entry_key
        FROM DraftJournalLinks l JOIN DraftHeads h ON h.draft_id=l.draft_id
        WHERE l.entry_key=NEW.entry_key;
    INSERT INTO DraftVersionBlockers
        SELECT v.version_id,b.code FROM DraftVersions v JOIN DraftTransactions d USING(draft_id)
        JOIN DraftVersionBlockers b ON b.version_id=d.initial_version_id
        WHERE v.version_id='inactive:'||NEW.entry_key||':'||v.draft_id;
    UPDATE DraftHeads SET version_id=COALESCE(
        (SELECT l.version_id FROM DraftJournalLinks l JOIN CurrentJournalEntries c ON c.entry_key=l.entry_key
            JOIN JournalEntryFacts j ON j.entry_key=l.entry_key
            WHERE l.draft_id=DraftHeads.draft_id AND c.active=1 ORDER BY j.sequence DESC LIMIT 1),
        'inactive:'||NEW.entry_key||':'||draft_id)
        WHERE EXISTS(SELECT 1 FROM DraftVersions v
            WHERE v.version_id='inactive:'||NEW.entry_key||':'||DraftHeads.draft_id);
END;
CREATE TRIGGER materialize_draft_zero AFTER INSERT ON ZeroAmountReviews BEGIN
    INSERT INTO DraftVersions(version_id,draft_id,prior_version_id,action,reason,entry_key)
        SELECT 'zero:'||NEW.revision_id||':'||d.draft_id,d.draft_id,h.version_id,
            CASE WHEN NEW.action='reviewed' THEN 'zero_reviewed' ELSE 'zero_withdrawn' END,NEW.reason,NULL
        FROM DraftTransactions d JOIN DraftHeads h USING(draft_id) WHERE d.row_id=NEW.row_id;
    INSERT INTO DraftSourceClaims
        SELECT 'zero:'||NEW.revision_id||':'||draft_id,NEW.row_id,'supporting',NULL
        FROM DraftTransactions WHERE row_id=NEW.row_id;
    INSERT INTO DraftVersionBlockers
        SELECT 'zero:'||NEW.revision_id||':'||draft_id,'zero_review_required'
        FROM DraftTransactions WHERE row_id=NEW.row_id AND NEW.action='withdrawn';
    UPDATE DraftHeads SET version_id='zero:'||NEW.revision_id||':'||draft_id
        WHERE draft_id IN (SELECT draft_id FROM DraftTransactions WHERE row_id=NEW.row_id);
END;
"""


def claim_trigger_sql(table: str) -> str:
    """All source consumption paths save the authored interpretation/effects."""
    return f"""
CREATE TRIGGER materialize_draft_{table} AFTER INSERT ON {table} BEGIN
    INSERT OR IGNORE INTO DraftVersions(version_id,draft_id,prior_version_id,action,reason,entry_key)
        SELECT 'journal:'||NEW.entry_key||':'||d.draft_id,d.draft_id,h.version_id,'posted',j.reason,NEW.entry_key
        FROM DraftTransactions d JOIN DraftHeads h USING(draft_id)
        JOIN JournalEntryFacts j ON j.entry_key=NEW.entry_key WHERE d.row_id=NEW.row_id;
    INSERT OR IGNORE INTO DraftEffects
        SELECT v.version_id,p.posting_ordinal,'posting',p.account_id,p.amount_minor,a.currency,j.posting_date,'posting_date'
        FROM DraftTransactions d JOIN DraftVersions v ON v.version_id='journal:'||NEW.entry_key||':'||d.draft_id
        JOIN JournalPostings p ON p.entry_key=NEW.entry_key JOIN Accounts a ON a.id=p.account_id
        JOIN JournalEntryFacts j ON j.entry_key=NEW.entry_key WHERE d.row_id=NEW.row_id;
    INSERT OR IGNORE INTO DraftSourceClaims
        SELECT 'journal:'||NEW.entry_key||':'||draft_id,NEW.row_id,'monetary',NEW.amount_minor
        FROM DraftTransactions WHERE row_id=NEW.row_id;
    INSERT OR IGNORE INTO DraftJournalLinks
        SELECT NEW.entry_key,draft_id,'journal:'||NEW.entry_key||':'||draft_id
        FROM DraftTransactions WHERE row_id=NEW.row_id;
    UPDATE DraftHeads SET version_id='journal:'||NEW.entry_key||':'||draft_id
        WHERE draft_id IN (SELECT draft_id FROM DraftTransactions WHERE row_id=NEW.row_id);
END;
"""


def revision_trigger_sql(table: str, action: str) -> str:
    return (
        f"CREATE TRIGGER revision_{table}_{action.lower()} AFTER {action} ON {table} BEGIN "
        "UPDATE ProfileState SET commit_revision=commit_revision+1 WHERE singleton=1; END;"
    )


def expected_objects(connection, *, revision_tables):
    """Read the canonical required SQL without trusting a profile's trigger bodies."""
    with sqlite3.connect(":memory:") as expected:
        # Clone only table definitions, then install the *code-owned* projections.
        for (sql,) in connection.execute("SELECT sql FROM sqlite_master WHERE type='table'"):
            expected.execute(sql)
        expected.executescript(JOURNAL_TRIGGER_SQL)
        for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
            expected.executescript(claim_trigger_sql(table))
        for table in revision_tables:
            for action in ("INSERT", "UPDATE", "DELETE"):
                expected.execute(revision_trigger_sql(table, action))
        return dict(expected.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
