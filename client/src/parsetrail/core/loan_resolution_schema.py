"""Normalized append-only guided loan decisions and nonposting allocations."""

import re

SQL = """
CREATE TABLE LoanResolutionReviews (
    review_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    prior_review_id INTEGER UNIQUE REFERENCES LoanResolutionReviews(review_id),
    base_review_id INTEGER REFERENCES LoanResolutionReviews(review_id),
    action TEXT NOT NULL CHECK(action IN ('save','keep','withdraw')),
    focus_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    rule TEXT NOT NULL CHECK(rule='guided-mohela-1'), reason TEXT NOT NULL,
    start_date TEXT NOT NULL CHECK(length(start_date)=10), end_date TEXT NOT NULL CHECK(length(end_date)=10),
    all_accounts INTEGER NOT NULL CHECK(all_accounts IN (0,1)),
    evidence_sha256 BLOB NOT NULL CHECK(typeof(evidence_sha256)='blob' AND length(evidence_sha256)=32),
    acknowledged_evidence_sha256 BLOB NOT NULL CHECK(typeof(acknowledged_evidence_sha256)='blob' AND length(acknowledged_evidence_sha256)=32),
    request_basis TEXT NOT NULL, profile_sha256 BLOB NOT NULL CHECK(typeof(profile_sha256)='blob' AND length(profile_sha256)=32),
    preferences_sha256 BLOB NOT NULL CHECK(typeof(preferences_sha256)='blob' AND length(preferences_sha256)=32),
    authorization_generation TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE,
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    preview_sha256 BLOB NOT NULL CHECK(typeof(preview_sha256)='blob' AND length(preview_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL,
    CHECK(start_date<=end_date),
    CHECK((action='save' AND base_review_id IS NULL) OR (action<>'save' AND base_review_id IS NOT NULL))
);
CREATE TABLE LoanResolutionScopeAccounts (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    PRIMARY KEY(review_id,ordinal), UNIQUE(review_id,account_id)
) WITHOUT ROWID;
CREATE TABLE LoanResolutionCoverage (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    account_id INTEGER NOT NULL REFERENCES Accounts(id), state TEXT NOT NULL,
    source_id INTEGER REFERENCES Sources(id), extraction_id INTEGER REFERENCES SourceExtractions(id),
    section_id INTEGER REFERENCES SourceSections(section_id), start_date TEXT, end_date TEXT,
    start_provenance TEXT NOT NULL CHECK(start_provenance IN ('observed','derived','assumed','unknown')),
    end_provenance TEXT NOT NULL CHECK(end_provenance IN ('observed','derived','assumed','unknown')), note TEXT NOT NULL,
    PRIMARY KEY(review_id,ordinal)
) WITHOUT ROWID;
CREATE TABLE LoanResolutionMembers (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    PRIMARY KEY(review_id,ordinal), UNIQUE(review_id,row_id)
) WITHOUT ROWID;
CREATE TABLE LoanSourceAssociations (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    loan_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), related_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    reason TEXT NOT NULL, PRIMARY KEY(review_id,ordinal), UNIQUE(review_id,loan_row_id,related_row_id),
    CHECK(loan_row_id<>related_row_id)
) WITHOUT ROWID;
CREATE TABLE ClearingAllocationSets (
    set_id INTEGER PRIMARY KEY, review_id INTEGER NOT NULL UNIQUE REFERENCES LoanResolutionReviews(review_id)
);
CREATE TABLE ClearingAllocations (
    allocation_id INTEGER PRIMARY KEY, set_id INTEGER NOT NULL REFERENCES ClearingAllocationSets(set_id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), outgoing_id INTEGER NOT NULL REFERENCES ResolutionEndpoints(id),
    incoming_id INTEGER NOT NULL REFERENCES ResolutionEndpoints(id), amount_minor INTEGER NOT NULL
        CHECK(typeof(amount_minor)='integer' AND amount_minor>0 AND amount_minor<9223372036854775807),
    currency TEXT NOT NULL CHECK(currency='USD'), outgoing_version TEXT NOT NULL, incoming_version TEXT NOT NULL,
    loan_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), bank_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    UNIQUE(set_id,ordinal), UNIQUE(set_id,loan_row_id,bank_row_id), CHECK(outgoing_id<>incoming_id)
);
CREATE TABLE ClearingAllocationSetActions (
    set_id INTEGER PRIMARY KEY REFERENCES ClearingAllocationSets(set_id),
    by_review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id)
);
CREATE TABLE LoanDirectSchoolUses (
    use_id INTEGER PRIMARY KEY, review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), endpoint_id INTEGER NOT NULL REFERENCES ResolutionEndpoints(id),
    endpoint_version TEXT NOT NULL, loan_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    category_id INTEGER NOT NULL REFERENCES Accounts(id), amount_minor INTEGER NOT NULL
        CHECK(typeof(amount_minor)='integer' AND amount_minor>0 AND amount_minor<9223372036854775807),
    currency TEXT NOT NULL CHECK(currency='USD'), accounting_date TEXT NOT NULL CHECK(length(accounting_date)=10),
    date_provenance TEXT NOT NULL CHECK(date_provenance='assumed'), reference TEXT NOT NULL, note TEXT NOT NULL,
    entry_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id),
    UNIQUE(review_id,ordinal)
);
CREATE TABLE LoanResolutionRetirements (
    review_id INTEGER PRIMARY KEY REFERENCES LoanResolutionReviews(review_id),
    by_review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id)
);
CREATE TABLE LoanResolutionEntryLinks (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id), role TEXT NOT NULL
        CHECK(role IN ('created','reused','retired','reversal','direct_school')),
    PRIMARY KEY(review_id,ordinal), UNIQUE(review_id,entry_id,role)
) WITHOUT ROWID;
CREATE TABLE LoanResolutionCorrections (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    original_entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    PRIMARY KEY(review_id,ordinal), UNIQUE(review_id,original_entry_id)
) WITHOUT ROWID;
CREATE TABLE LoanResolutionResiduals (
    review_id INTEGER NOT NULL REFERENCES LoanResolutionReviews(review_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), endpoint_id INTEGER REFERENCES ResolutionEndpoints(id),
    gross_minor INTEGER NOT NULL CHECK(typeof(gross_minor)='integer' AND gross_minor>0),
    allocated_minor INTEGER NOT NULL CHECK(typeof(allocated_minor)='integer' AND allocated_minor>=0),
    remaining_minor INTEGER NOT NULL CHECK(typeof(remaining_minor)='integer' AND remaining_minor>=0),
    direction TEXT NOT NULL CHECK(direction IN ('outgoing','incoming')), status TEXT NOT NULL,
    PRIMARY KEY(review_id,ordinal), CHECK(gross_minor=allocated_minor+remaining_minor)
) WITHOUT ROWID;
CREATE INDEX loan_reviews_focus ON LoanResolutionReviews(focus_row_id,review_id);
CREATE INDEX loan_reviews_account ON LoanResolutionReviews(account_id,review_id);
CREATE INDEX loan_associations_related ON LoanSourceAssociations(related_row_id,review_id);
CREATE INDEX loan_members_source ON LoanResolutionMembers(row_id,review_id);
CREATE INDEX clearing_allocation_outgoing ON ClearingAllocations(outgoing_id,set_id);
CREATE INDEX clearing_allocation_incoming ON ClearingAllocations(incoming_id,set_id);
CREATE INDEX direct_school_endpoint ON LoanDirectSchoolUses(endpoint_id,review_id);
CREATE INDEX direct_school_category_date ON LoanDirectSchoolUses(category_id,accounting_date,use_id);
"""

TABLES = frozenset(re.findall(r"CREATE TABLE (\w+)", SQL))
FINANCIAL_INPUT_TABLES = frozenset(
    {
        "ClearingAllocationSets",
        "ClearingAllocations",
        "ClearingAllocationSetActions",
        "LoanDirectSchoolUses",
        "LoanResolutionRetirements",
    }
)
