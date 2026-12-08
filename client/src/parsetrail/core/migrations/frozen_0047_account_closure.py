"""Structured account closure decisions and independent retained evidence links."""

SQL = """
CREATE TABLE AccountClosureReviews (
    lifecycle_revision_id INTEGER PRIMARY KEY REFERENCES AccountLifecycleDecisions(revision_id),
    date_basis TEXT NOT NULL CHECK(date_basis IN ('inferred','known','approximate')),
    balance_choice TEXT NOT NULL CHECK(balance_choice IN ('zero','unknown')),
    terminal_value_id INTEGER UNIQUE REFERENCES AccountDatedValues(value_id),
    last_evidence_date TEXT, balance_date TEXT, balance_minor INTEGER,
    tracking_scope TEXT NOT NULL CHECK(tracking_scope IN ('account_total','cash_component','principal_component')),
    baseline_source_id INTEGER REFERENCES Sources(id),
    request_sha256 BLOB NOT NULL UNIQUE CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    CHECK((balance_choice='zero' AND terminal_value_id IS NOT NULL) OR
          (balance_choice='unknown' AND terminal_value_id IS NULL)),
    CHECK(balance_minor IS NULL OR typeof(balance_minor)='integer')
);
CREATE TABLE AccountClosureEvidence (
    lifecycle_revision_id INTEGER NOT NULL REFERENCES AccountClosureReviews(lifecycle_revision_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    PRIMARY KEY(lifecycle_revision_id,row_id)
) WITHOUT ROWID;
CREATE INDEX account_closure_evidence_row ON AccountClosureEvidence(row_id,lifecycle_revision_id);
"""

TABLES = frozenset({"AccountClosureReviews", "AccountClosureEvidence"})
