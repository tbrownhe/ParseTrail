"""Append-only independent valuation observation changes; original points stay immutable."""

SQL = """
CREATE TABLE TangibleAssetValueActions (
    action_id INTEGER PRIMARY KEY,
    observation_revision_id INTEGER NOT NULL REFERENCES TangibleAssetValues(revision_id),
    prior_revision_id INTEGER UNIQUE REFERENCES TangibleAssetValues(revision_id),
    replacement_revision_id INTEGER UNIQUE REFERENCES TangibleAssetValues(revision_id),
    action TEXT NOT NULL CHECK(action IN ('add','correct','withdraw')),
    reason TEXT NOT NULL,
    expected_version BLOB CHECK(expected_version IS NULL OR (typeof(expected_version)='blob' AND length(expected_version)=32)),
    expected_profile_revision INTEGER NOT NULL CHECK(typeof(expected_profile_revision)='integer' AND expected_profile_revision>=0),
    expected_history_sha256 BLOB NOT NULL CHECK(typeof(expected_history_sha256)='blob' AND length(expected_history_sha256)=32),
    request_id TEXT NOT NULL UNIQUE,
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL,
    CHECK((action='add' AND prior_revision_id IS NULL AND expected_version IS NULL AND replacement_revision_id=observation_revision_id)
       OR (action='correct' AND prior_revision_id IS NOT NULL AND expected_version IS NOT NULL AND replacement_revision_id IS NOT NULL)
       OR (action='withdraw' AND prior_revision_id IS NOT NULL AND expected_version IS NOT NULL AND replacement_revision_id IS NULL))
);
"""
TABLES = frozenset({"TangibleAssetValueActions"})
