"""Preserve existing loan facts while admitting explicit loan-funded expenses."""

revision = "v2_0040"
down_revision = "v2_0039"
branch_labels = None
depends_on = None

_TABLE_SQL = """CREATE TABLE OriginationTransferFacts (
    event_id INTEGER PRIMARY KEY REFERENCES LoanOriginationEvents(event_id),
    mode TEXT NOT NULL CHECK(mode IN ('acquisition','funding','bank_funding','expense')),
    effective_date TEXT NOT NULL CHECK(length(effective_date)=10),
    date_provenance TEXT NOT NULL CHECK(date_provenance IN ('observed','derived','assumed')),
    principal_minor INTEGER NOT NULL CHECK(typeof(principal_minor)='integer' AND principal_minor>0),
    acquisition_date TEXT CHECK(acquisition_date IS NULL OR length(acquisition_date)=10),
    entry_count INTEGER NOT NULL CHECK(entry_count>0),
    manifest_sha256 BLOB NOT NULL CHECK(typeof(manifest_sha256)='blob' AND length(manifest_sha256)=32),
    facts_sha256 BLOB NOT NULL CHECK(typeof(facts_sha256)='blob' AND length(facts_sha256)=32)
);"""


def upgrade():
    from alembic import op

    from parsetrail.core.transaction_schema import revision_trigger_sql

    connection = op.get_bind().connection.driver_connection
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise RuntimeError("loan_expense_migration_fk_guard_required")
    # There are no references to this projection table. Copy before its insert
    # revision trigger is reinstalled so adoption preserves financial revisions.
    before = connection.execute("SELECT * FROM OriginationTransferFacts ORDER BY event_id").fetchall()
    connection.execute("DROP TABLE OriginationTransferFacts")
    connection.execute(_TABLE_SQL)
    connection.executemany("INSERT INTO OriginationTransferFacts VALUES (?,?,?,?,?,?,?,?,?)", before)
    if connection.execute("SELECT * FROM OriginationTransferFacts ORDER BY event_id").fetchall() != before:
        raise RuntimeError("loan_expense_migration_facts_changed")
    for action in ("INSERT", "UPDATE", "DELETE"):
        connection.execute(revision_trigger_sql("OriginationTransferFacts", action))
    for action in ("UPDATE", "DELETE"):
        connection.execute(
            f"CREATE TRIGGER immutable_OriginationTransferFacts_{action.lower()} BEFORE {action} ON OriginationTransferFacts "
            "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
        )
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("loan_expense_migration_foreign_key_integrity")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
