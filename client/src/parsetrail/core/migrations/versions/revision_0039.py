"""Preserving transfer decision history and typed selected change receipts."""

revision = "v2_0039"
down_revision = "v2_0038"
branch_labels = None
depends_on = None


def upgrade():
    import re
    import sqlite3

    from alembic import op

    from parsetrail.core import transaction_schema
    from parsetrail.core.resolution_change_schema import SQL

    connection = op.get_bind().connection.driver_connection
    pending = ""
    for line in SQL.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            connection.execute(pending)
            pending = ""
    if pending.strip():
        raise RuntimeError("resolution_migration_sql_incomplete")
    for table in re.findall(r"CREATE TABLE (\w+)", SQL):
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(transaction_schema.revision_trigger_sql(table, action))
        for action in ("UPDATE", "DELETE"):
            connection.execute(
                f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
            )


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
