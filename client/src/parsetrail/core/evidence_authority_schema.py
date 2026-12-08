"""Authored cross-document evidence choices; immutable sources remain separate."""

SQL = """
CREATE TABLE EvidenceAuthoritySets (
    set_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    account_id INTEGER NOT NULL REFERENCES Accounts(id), fact_kind TEXT NOT NULL,
    currency TEXT NOT NULL, tracking_scope TEXT NOT NULL,
    period_start TEXT, period_end TEXT
);
CREATE TABLE EvidenceAuthorityRequests (
    request_id TEXT PRIMARY KEY, intent_sha256 BLOB NOT NULL CHECK(length(intent_sha256)=32),
    basis_sha256 BLOB NOT NULL CHECK(length(basis_sha256)=32), reason TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('manual','provider_identity')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE EvidenceAuthorityRevisions (
    revision_id INTEGER PRIMARY KEY, set_id INTEGER NOT NULL REFERENCES EvidenceAuthoritySets(set_id),
    prior_revision_id INTEGER REFERENCES EvidenceAuthorityRevisions(revision_id),
    request_id TEXT NOT NULL REFERENCES EvidenceAuthorityRequests(request_id),
    acknowledge_differences INTEGER NOT NULL CHECK(acknowledge_differences IN (0,1)),
    UNIQUE(set_id,request_id)
);
CREATE TABLE EvidenceAuthorityRequestProtections (
    request_id TEXT NOT NULL REFERENCES EvidenceAuthorityRequests(request_id),
    fact_id INTEGER NOT NULL REFERENCES SourceFactNodes(node_id),
    PRIMARY KEY(request_id,fact_id)
) WITHOUT ROWID;
CREATE TABLE EvidenceAuthorityMembers (
    revision_id INTEGER NOT NULL REFERENCES EvidenceAuthorityRevisions(revision_id),
    fact_id INTEGER NOT NULL REFERENCES SourceFactNodes(node_id),
    role TEXT NOT NULL CHECK(role IN ('effective','supporting')),
    preferred INTEGER NOT NULL CHECK(preferred IN (0,1)),
    PRIMARY KEY(revision_id,fact_id)
) WITHOUT ROWID;
CREATE INDEX evidence_authority_members_fact_revision ON EvidenceAuthorityMembers(fact_id,revision_id);
CREATE TABLE CurrentEvidenceAuthorityRows (
    fact_id INTEGER PRIMARY KEY REFERENCES SourceFactNodes(node_id),
    revision_id INTEGER NOT NULL REFERENCES EvidenceAuthorityRevisions(revision_id),
    role TEXT NOT NULL CHECK(role IN ('effective','supporting')),
    preferred INTEGER NOT NULL CHECK(preferred IN (0,1)),
    FOREIGN KEY(revision_id,fact_id) REFERENCES EvidenceAuthorityMembers(revision_id,fact_id)
);
CREATE VIEW CurrentEffectiveOccurrences AS
    SELECT d.draft_id,d.row_id,d.extraction_id,COALESCE(a.role,'effective') AS authority_role,
        a.revision_id,COALESCE(a.preferred,0) AS preferred
    FROM DraftTransactions d LEFT JOIN CurrentEvidenceAuthorityRows a ON a.fact_id=d.row_id;
CREATE VIEW CurrentEffectiveEvidenceFacts AS
    SELECT n.node_id AS fact_id,n.extraction_id,n.kind,COALESCE(a.role,'effective') AS authority_role,
        a.revision_id,COALESCE(a.preferred,0) AS preferred
    FROM SourceFactNodes n LEFT JOIN CurrentEvidenceAuthorityRows a ON a.fact_id=n.node_id
    WHERE n.kind IN ('observation','structured_fact');
"""

TABLES = frozenset(
    {
        "EvidenceAuthoritySets",
        "EvidenceAuthorityRequests",
        "EvidenceAuthorityRevisions",
        "EvidenceAuthorityMembers",
        "CurrentEvidenceAuthorityRows",
        "EvidenceAuthorityRequestProtections",
    }
)
MUTABLE_TABLES = frozenset({"CurrentEvidenceAuthorityRows"})
