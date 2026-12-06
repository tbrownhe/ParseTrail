"""Explicit claim decisions, separate from historical claim metadata absence."""

SQL = """
CREATE TABLE AssetEventClaimChoices (
    revision_id INTEGER PRIMARY KEY REFERENCES AssetEventRevisions(revision_id),
    has_claim INTEGER NOT NULL CHECK(typeof(has_claim)='integer' AND has_claim IN (0,1))
);
"""

TABLES = frozenset({"AssetEventClaimChoices"})
