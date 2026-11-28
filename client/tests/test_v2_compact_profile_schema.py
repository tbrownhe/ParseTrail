"""Fresh compact baseline refuses earlier development formats without mutation."""

import sqlite3

import pytest
from parsetrail.core import v2_schema_migrations as migrations
from parsetrail.core.v2_profile_store import (
    APPLICATION_ID,
    REVISION_TABLES,
    SCHEMA_VERSION,
    ProfileFormatError,
    current_profile_sql,
)


@pytest.fixture
def schema():
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(current_profile_sql())
        connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        yield connection


def test_fresh_ddl_matches_independently_frozen_compact_baseline(schema):
    assert SCHEMA_VERSION == 34
    assert migrations.BASELINE_REVISION == "v2_0034"
    assert migrations.schema_fingerprint(schema) == migrations.BASELINE.schema_sha256
    assert migrations.inspect_revision(schema) is None
    assert migrations.require_current(schema, allow_unstamped=True) is None
    tables = {row[0] for row in schema.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    assert "EvidenceSnapshots" not in tables
    assert {"SourceOriginals", "SourceExtractions", "CurrentExtractions", "SourceAssessmentRuns"} <= tables
    assert "content" not in {row[1] for row in schema.execute("PRAGMA table_info(Sources)")}
    assert {row[1]: row[2] for row in schema.execute("PRAGMA table_info(Sources)")}["id"] == "INTEGER"
    assert schema.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("older", [1, 31, 32, 33])
def test_previous_profile_formats_are_refused_before_adoption(schema, older):
    schema.execute(f"PRAGMA user_version={older}")
    before = schema.total_changes
    with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
        migrations.inspect_revision(schema)
    assert schema.total_changes == before
    assert schema.execute(f"SELECT name FROM sqlite_schema WHERE name='{migrations.VERSION_TABLE}'").fetchone() is None


def test_historical_baseline_is_not_an_active_migration_branch():
    assert migrations.HISTORICAL_BASELINE_0033.schema_sha256 == (
        "5397334a27a3526754e776bb9091f3d68fe298c42ec83b1e7d77bcc6c2e10271"
    )
    assert migrations.HISTORICAL_BASELINE_0033 not in migrations.REVISIONS
    assert [path.stem for path in (migrations.MIGRATIONS_PATH / "versions").glob("v2_*.py")] == ["v2_0034"]


def test_import_account_revision_covers_all_binding_and_extraction_dependencies(schema):
    dependencies = {
        "Sources",
        "SourceOriginals",
        "CurrentExtractions",
        "CurrentSourceAssessments",
        "Accounts",
        "Institutions",
        "AccountConsolidations",
        "SourceAccountBindings",
        "FileAccountAssertions",
        "RowAccountAssignments",
    }
    assert dependencies <= set(REVISION_TABLES)
    triggers = {row[0] for row in schema.execute("SELECT name FROM sqlite_schema WHERE type='trigger'")}
    for table in dependencies:
        for action in ("insert", "update", "delete"):
            assert f"revision_{table}_{action}" in triggers
