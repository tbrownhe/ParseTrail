"""Add finite tangible ownership/disposition without rewriting existing data."""

revision = "v2_0043"
down_revision = "v2_0042"
branch_labels = None
depends_on = None


def upgrade():
    import sqlite3

    from alembic import op

    from parsetrail.core.migrations.frozen_0043_asset_events import SQL, TABLES
    from parsetrail.core.transaction_schema import revision_trigger_sql

    connection = op.get_bind().connection.driver_connection
    pending = ""
    for line in SQL.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            connection.execute(pending)
            pending = ""
    if pending.strip():
        raise RuntimeError("asset_event_migration_sql_incomplete")
    for table in sorted(TABLES):
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(revision_trigger_sql(table, action))
        for action in ("UPDATE", "DELETE"):
            connection.execute(
                f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
            )


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
