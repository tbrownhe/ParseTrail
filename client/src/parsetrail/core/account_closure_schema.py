"""Structured account closure decisions and independent retained evidence links."""

SQL = """
CREATE TABLE AccountClosureReviews (
    lifecycle_revision_id INTEGER PRIMARY KEY REFERENCES AccountLifecycleDecisions(revision_id),
    date_basis TEXT NOT NULL CHECK(date_basis IN ('inferred','known','approximate','unknown')),
    balance_choice TEXT NOT NULL CHECK(balance_choice IN ('zero','unknown','observed_zero')),
    terminal_value_id INTEGER UNIQUE REFERENCES AccountDatedValues(value_id),
    last_evidence_date TEXT, balance_date TEXT, balance_minor INTEGER,
    tracking_scope TEXT NOT NULL CHECK(tracking_scope IN ('account_total','cash_component','principal_component')),
    baseline_source_id INTEGER REFERENCES Sources(id),
    request_sha256 BLOB NOT NULL UNIQUE CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    CHECK((balance_choice='zero' AND terminal_value_id IS NOT NULL) OR
          (balance_choice IN ('unknown','observed_zero') AND terminal_value_id IS NULL)),
    CHECK(date_basis<>'unknown' OR balance_choice='observed_zero'),
    CHECK(balance_minor IS NULL OR typeof(balance_minor)='integer')
);
CREATE TABLE AccountClosureEvidence (
    lifecycle_revision_id INTEGER NOT NULL REFERENCES AccountClosureReviews(lifecycle_revision_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    PRIMARY KEY(lifecycle_revision_id,row_id)
) WITHOUT ROWID;
CREATE INDEX account_closure_evidence_row ON AccountClosureEvidence(row_id,lifecycle_revision_id);
CREATE TABLE AccountClosureZeroReferences (
    lifecycle_revision_id INTEGER PRIMARY KEY REFERENCES AccountClosureReviews(lifecycle_revision_id),
    source_section_id INTEGER REFERENCES SourceSections(section_id),
    dated_value_id INTEGER REFERENCES AccountDatedValues(value_id),
    zero_date TEXT NOT NULL,
    tracking_scope TEXT NOT NULL CHECK(tracking_scope IN ('account_total','cash_component','principal_component')),
    origin TEXT NOT NULL CHECK(origin IN ('statement','reviewed')),
    CHECK((origin='statement' AND source_section_id IS NOT NULL AND dated_value_id IS NULL) OR
          (origin='reviewed' AND dated_value_id IS NOT NULL AND source_section_id IS NULL))
);
"""

TABLES = frozenset({"AccountClosureReviews", "AccountClosureEvidence", "AccountClosureZeroReferences"})

# Kept separate so historical migration48 continues installing its exact schema.
STRUCTURED_SQL = """
CREATE TABLE AccountClosureStructuredZeroReferences (
    lifecycle_revision_id INTEGER PRIMARY KEY REFERENCES AccountClosureReviews(lifecycle_revision_id),
    fact_id INTEGER NOT NULL REFERENCES SourceStructuredFacts(fact_id),
    zero_date TEXT NOT NULL,
    tracking_scope TEXT NOT NULL CHECK(tracking_scope='account_total')
);
CREATE INDEX account_closure_structured_zero_fact ON AccountClosureStructuredZeroReferences(fact_id,lifecycle_revision_id);
"""
STRUCTURED_TABLES = frozenset({"AccountClosureStructuredZeroReferences"})
