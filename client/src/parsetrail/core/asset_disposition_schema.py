"""Normalized immutable tangible ownership and disposition histories."""

import re

SQL = """
CREATE TABLE AssetEvents (
    event_id INTEGER PRIMARY KEY
);
CREATE TABLE AssetEventRevisions (
    revision_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES AssetEvents(event_id),
    prior_revision_id INTEGER UNIQUE REFERENCES AssetEventRevisions(revision_id),
    kind TEXT NOT NULL CHECK(kind IN ('gift','sale','theft','total_loss','gift_given','retirement')),
    name TEXT NOT NULL CHECK(length(name)>0 AND length(name)<=200),
    event_date TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(reason)>0 AND length(reason)<=500),
    status TEXT NOT NULL CHECK(status IN ('active','withdrawn')),
    claim_status TEXT CHECK(claim_status IN ('open','settled','disputed')),
    insurer TEXT NOT NULL CHECK(length(insurer)<=200),
    claim_reference TEXT NOT NULL CHECK(length(claim_reference)<=200),
    expected_compensation_minor INTEGER CHECK(expected_compensation_minor IS NULL OR
        (typeof(expected_compensation_minor)='integer' AND expected_compensation_minor>=0)),
    gift_value_revision_id INTEGER REFERENCES TangibleAssetValues(revision_id),
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL,
    UNIQUE(revision_id,event_id),
    FOREIGN KEY(prior_revision_id,event_id) REFERENCES AssetEventRevisions(revision_id,event_id),
    CHECK(kind IN ('theft','total_loss') OR (claim_status IS NULL AND insurer='' AND claim_reference='' AND expected_compensation_minor IS NULL)),
    CHECK(kind='gift' OR gift_value_revision_id IS NULL)
);
CREATE UNIQUE INDEX asset_event_first_revision ON AssetEventRevisions(event_id) WHERE prior_revision_id IS NULL;
CREATE INDEX asset_event_revision_event ON AssetEventRevisions(event_id,revision_id DESC);
CREATE TABLE AssetEventAssets (
    revision_id INTEGER NOT NULL REFERENCES AssetEventRevisions(revision_id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    effective_date TEXT NOT NULL,
    carrying_minor INTEGER NOT NULL CHECK(typeof(carrying_minor)='integer' AND carrying_minor>=0),
    cost_complete INTEGER NOT NULL CHECK(cost_complete IN (0,1)),
    entry_id INTEGER REFERENCES JournalEntries(entry_id),
    PRIMARY KEY(revision_id,account_id)
) WITHOUT ROWID;
CREATE INDEX asset_event_assets_account ON AssetEventAssets(account_id,revision_id);
CREATE TABLE AssetEventReceipts (
    revision_id INTEGER NOT NULL REFERENCES AssetEventRevisions(revision_id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    kind TEXT NOT NULL CHECK(kind IN ('bank','loan')),
    row_id INTEGER REFERENCES SourceObservations(row_id),
    endpoint_id INTEGER REFERENCES ResolutionEndpoints(id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    accounting_date TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor>0),
    description TEXT NOT NULL,
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    principal_minor INTEGER,
    interest_minor INTEGER,
    funding_entry_id INTEGER REFERENCES JournalEntries(entry_id),
    PRIMARY KEY(revision_id,ordinal),
    CHECK((kind='bank' AND row_id IS NOT NULL AND endpoint_id IS NULL AND funding_entry_id IS NULL) OR
          (kind='loan' AND row_id IS NULL AND endpoint_id IS NOT NULL AND funding_entry_id IS NOT NULL))
) WITHOUT ROWID;
CREATE INDEX asset_event_receipts_row ON AssetEventReceipts(row_id,revision_id);
CREATE INDEX asset_event_receipts_endpoint ON AssetEventReceipts(endpoint_id,revision_id);
CREATE TABLE AssetEventAttributions (
    revision_id INTEGER NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    receipt_ordinal INTEGER NOT NULL,
    account_id INTEGER REFERENCES Accounts(id),
    purpose TEXT NOT NULL CHECK(length(purpose)<=200),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor>0),
    PRIMARY KEY(revision_id,ordinal),
    FOREIGN KEY(revision_id,receipt_ordinal) REFERENCES AssetEventReceipts(revision_id,ordinal),
    CHECK(account_id IS NOT NULL OR length(purpose)>0)
) WITHOUT ROWID;
CREATE TABLE AssetEventJournalLinks (
    revision_id INTEGER NOT NULL REFERENCES AssetEventRevisions(revision_id),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    purpose TEXT NOT NULL CHECK(purpose IN ('sale_cost','asset_loss','sale_proceeds','insurance_recovery','insurer_funding','reused_loan','gift_disposition','asset_retirement')),
    PRIMARY KEY(revision_id,entry_id)
) WITHOUT ROWID;
CREATE INDEX asset_event_journals_entry ON AssetEventJournalLinks(entry_id,revision_id);
CREATE TABLE AssetEventMutationReceipts (
    request_sha256 BLOB PRIMARY KEY CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    revision_id INTEGER NOT NULL REFERENCES AssetEventRevisions(revision_id),
    authorization_generation TEXT NOT NULL
) WITHOUT ROWID;
"""

TABLES = frozenset(re.findall(r"CREATE TABLE (\w+)", SQL))
