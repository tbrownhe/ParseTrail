"""Add explicit same-account continuity without changing any saved history."""

revision = "v2_0049"
down_revision = "v2_0048"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.account_continuity_schema import SQL, TABLES
    from parsetrail.core.transaction_schema import revision_trigger_sql

    connection = op.get_bind().connection.driver_connection
    for statement in SQL.split(";"):
        if statement.strip():
            connection.execute(statement)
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
