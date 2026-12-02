"""Append-only transfer decisions and selected change authority; never a saved graph."""

SQL = """
CREATE TABLE ResolutionChangeReceipts (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
    preview_sha256 BLOB NOT NULL CHECK(typeof(preview_sha256)='blob' AND length(preview_sha256)=32),
    plan_sha256 BLOB NOT NULL CHECK(typeof(plan_sha256)='blob' AND length(plan_sha256)=32),
    profile_sha256 BLOB NOT NULL CHECK(typeof(profile_sha256)='blob' AND length(profile_sha256)=32),
    basis_sha256 BLOB NOT NULL CHECK(typeof(basis_sha256)='blob' AND length(basis_sha256)=32),
    preferences_sha256 BLOB NOT NULL CHECK(typeof(preferences_sha256)='blob' AND length(preferences_sha256)=32),
    matching_rule TEXT NOT NULL, max_day_gap INTEGER NOT NULL CHECK(max_day_gap BETWEEN 0 AND 31),
    reason TEXT NOT NULL, expected_revision INTEGER NOT NULL CHECK(expected_revision>=0),
    committed_revision INTEGER NOT NULL CHECK(committed_revision>expected_revision),
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    result_sha256 BLOB NOT NULL CHECK(typeof(result_sha256)='blob' AND length(result_sha256)=32),
    authorization_generation TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL
);
CREATE TABLE ResolutionDecisionRevisions (
    revision_id INTEGER PRIMARY KEY, link_id INTEGER NOT NULL REFERENCES TransferResolutionLinks(link_id),
    prior_revision_id INTEGER UNIQUE REFERENCES ResolutionDecisionRevisions(revision_id),
    origin TEXT NOT NULL CHECK(origin IN ('automatic','manual','historical')),
    protected INTEGER NOT NULL CHECK(protected IN (0,1)),
    action TEXT NOT NULL CHECK(action IN ('created','keep','pin','unpin','reconsider')),
    acknowledged_evidence_sha256 BLOB NOT NULL CHECK(typeof(acknowledged_evidence_sha256)='blob' AND length(acknowledged_evidence_sha256)=32),
    matching_rule TEXT NOT NULL, max_day_gap INTEGER NOT NULL CHECK(max_day_gap BETWEEN 0 AND 31),
    request_id TEXT NOT NULL, reason TEXT NOT NULL,
    authority_sha256 BLOB NOT NULL CHECK(typeof(authority_sha256)='blob' AND length(authority_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL
);
CREATE INDEX resolution_decision_link_revision ON ResolutionDecisionRevisions(link_id,revision_id);
CREATE TABLE ResolutionChangePairs (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), link_id INTEGER NOT NULL REFERENCES TransferResolutionLinks(link_id),
    outgoing_added INTEGER NOT NULL CHECK(outgoing_added IN (0,1)),
    incoming_added INTEGER NOT NULL CHECK(incoming_added IN (0,1)),
    day_gap INTEGER NOT NULL CHECK(day_gap>=0), automatic INTEGER NOT NULL CHECK(automatic IN (0,1)),
    manual INTEGER NOT NULL CHECK(manual IN (0,1)),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,link_id)
) WITHOUT ROWID;
CREATE TABLE ResolutionChangeLinks (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), link_id INTEGER NOT NULL REFERENCES TransferResolutionLinks(link_id),
    effect TEXT NOT NULL CHECK(effect IN ('withdrawn','retained')),
    expected_version BLOB NOT NULL CHECK(typeof(expected_version)='blob' AND length(expected_version)=32),
    withdrawal_action_id INTEGER REFERENCES TransferResolutionActions(action_id),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,link_id),
    CHECK((effect='withdrawn' AND withdrawal_action_id IS NOT NULL) OR (effect='retained' AND withdrawal_action_id IS NULL))
) WITHOUT ROWID;
CREATE TABLE ResolutionChangeMovements (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), event_id INTEGER NOT NULL REFERENCES UnresolvedTransferLegs(event_id),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,event_id)
) WITHOUT ROWID;
CREATE TABLE ResolutionChangePolicies (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    revision_id INTEGER NOT NULL REFERENCES ResolutionDecisionRevisions(revision_id),
    group_sha256 BLOB NOT NULL CHECK(typeof(group_sha256)='blob' AND length(group_sha256)=32),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,revision_id)
) WITHOUT ROWID;
CREATE TABLE ResolutionChangeScopes (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    group_sha256 BLOB NOT NULL CHECK(typeof(group_sha256)='blob' AND length(group_sha256)=32),
    evidence_sha256 BLOB NOT NULL CHECK(typeof(evidence_sha256)='blob' AND length(evidence_sha256)=32),
    candidate_sha256 BLOB NOT NULL CHECK(typeof(candidate_sha256)='blob' AND length(candidate_sha256)=32),
    PRIMARY KEY(receipt_id,group_sha256)
) WITHOUT ROWID;
CREATE TABLE ResolutionChangeControls (
    receipt_id INTEGER NOT NULL REFERENCES ResolutionChangeReceipts(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), action TEXT NOT NULL CHECK(action IN ('keep','pin','unpin')),
    group_sha256 BLOB CHECK(group_sha256 IS NULL OR (typeof(group_sha256)='blob' AND length(group_sha256)=32)),
    link_id INTEGER REFERENCES TransferResolutionLinks(link_id),
    expected_version BLOB CHECK(expected_version IS NULL OR (typeof(expected_version)='blob' AND length(expected_version)=32)),
    PRIMARY KEY(receipt_id,ordinal),
    CHECK((action='keep' AND group_sha256 IS NOT NULL AND link_id IS NULL AND expected_version IS NULL)
       OR (action IN ('pin','unpin') AND group_sha256 IS NULL AND link_id IS NOT NULL AND expected_version IS NOT NULL))
) WITHOUT ROWID;
"""
