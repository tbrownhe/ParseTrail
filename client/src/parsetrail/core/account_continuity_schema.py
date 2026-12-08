"""Explicit profile-local account continuity authority, separate from source facts."""

SQL = """
CREATE TABLE AccountContinuityApprovals (
    consolidation_id INTEGER PRIMARY KEY REFERENCES AccountConsolidations(consolidation_id),
    attested_same_account INTEGER NOT NULL CHECK(attested_same_account=1),
    configured_aliases_sha256 BLOB NOT NULL CHECK(typeof(configured_aliases_sha256)='blob' AND length(configured_aliases_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32)
);
CREATE TABLE AccountContinuityAliases (
    consolidation_id INTEGER NOT NULL REFERENCES AccountContinuityApprovals(consolidation_id),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    member_account_id INTEGER NOT NULL REFERENCES Accounts(id), institution_id INTEGER NOT NULL REFERENCES Institutions(id),
    kind TEXT NOT NULL CHECK(kind IN ('asset','liability')), currency TEXT NOT NULL CHECK(currency='USD'),
    product_type TEXT NOT NULL CHECK(product_type IN ('checking','savings','credit_card','cash')),
    tracking_scope TEXT NOT NULL CHECK(tracking_scope='account_total'),
    identity_form TEXT NOT NULL CHECK(identity_form IN ('full','last_four','opaque')),
    identity TEXT NOT NULL CHECK(length(identity)>0 AND length(identity)<=200),
    provenance_kind TEXT NOT NULL CHECK(provenance_kind IN ('authored_full','authored_alias','retained_source','imported_configuration')),
    extraction_id INTEGER REFERENCES SourceExtractions(id),
    PRIMARY KEY(consolidation_id,ordinal),
    CHECK((provenance_kind='retained_source' AND extraction_id IS NOT NULL)
       OR (provenance_kind<>'retained_source' AND extraction_id IS NULL))
) WITHOUT ROWID;
"""

TABLES = frozenset({"AccountContinuityApprovals", "AccountContinuityAliases"})
