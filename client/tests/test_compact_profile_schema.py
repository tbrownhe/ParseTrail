"""Current compact head preserves the frozen baseline and rejects earlier pilots."""

import sqlite3

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.profile_store import (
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


def test_fresh_ddl_matches_independently_frozen_head_and_retains_baseline(schema):
    assert SCHEMA_VERSION == 49
    assert migrations.BASELINE_REVISION == "v2_0034"
    assert migrations.BASELINE.schema_sha256 == "d7fd87c42455f9cf97ea6f60740744fc58cec43af90b014ad91fe397d6519993"
    assert migrations.REVISIONS[1] == migrations.SchemaRevision(
        "v2_0035", 35, "0dae7abc4e5769f57dd2561b9ce756fe751db36fd755d95a67de9d5fd02975b4"
    )
    assert migrations.REVISIONS[2] == migrations.SchemaRevision(
        "v2_0036", 36, "5d8e1aef8ababf342a5db376c934dacaf8b291d5627a31da0ccdfbbdc8f2a7b8"
    )
    assert migrations.REVISIONS[3] == migrations.SchemaRevision(
        "v2_0037", 37, "49e2ec5229f177c55f9e66a13575306bab76af74bc304c019caaf1fdbf922e83"
    )
    assert migrations.REVISIONS[4] == migrations.SchemaRevision(
        "v2_0038", 38, "2280ce4c0fa1d7e46365ecf710c64527dea53a38fdd6f22b507ad99352e937f3"
    )
    assert migrations.REVISIONS[5] == migrations.SchemaRevision(
        "v2_0039", 39, "39e64a1404f59ec6421b892a7617f42077a26a7a68ed8611faf631c45fb506b9"
    )
    expected = "8198ab18e035b4932cbfdee0d50737afd7f1ea02411fa96f6c7e6b65c9dc9448"
    assert migrations.REVISIONS[-1] == migrations.SchemaRevision("v2_0049", 49, expected)
    assert migrations.schema_fingerprint(schema) == expected
    # Unstamped current-shaped files are not admitted as the historical baseline.
    with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
        migrations.require_current(schema, allow_unstamped=True)
    schema.execute(migrations._VERSION_SQL)
    schema.execute(f"INSERT INTO {migrations.VERSION_TABLE} VALUES (?)", (migrations.REVISIONS[-1].revision,))
    assert migrations.inspect_revision(schema) == migrations.REVISIONS[-1].revision
    assert migrations.require_current(schema) == migrations.REVISIONS[-1].revision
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
    assert sorted(
        path.stem for path in (migrations.MIGRATIONS_PATH / "versions").glob("*.py") if path.stem != "__init__"
    ) == [
        "baseline_0034",
        "revision_0035",
        "revision_0036",
        "revision_0037",
        "revision_0038",
        "revision_0039",
        "revision_0040",
        "revision_0041",
        "revision_0042",
        "revision_0043",
        "revision_0044",
        "revision_0045",
        "revision_0046",
        "revision_0047",
        "revision_0048",
        "revision_0049",
    ]


def test_import_account_revision_covers_all_binding_and_extraction_dependencies(schema):
    dependencies = {
        "Sources",
        "SourceOriginals",
        "CurrentExtractions",
        "CurrentSourceAssessments",
        "Accounts",
        "Institutions",
        "AccountConsolidations",
        "AccountContinuityApprovals",
        "AccountContinuityAliases",
        "SourceAccountBindings",
        "FileAccountAssertions",
        "RowAccountAssignments",
    }
    assert dependencies <= set(REVISION_TABLES)
    triggers = {row[0] for row in schema.execute("SELECT name FROM sqlite_schema WHERE type='trigger'")}
    for table in dependencies:
        for action in ("insert", "update", "delete"):
            assert f"revision_{table}_{action}" in triggers
