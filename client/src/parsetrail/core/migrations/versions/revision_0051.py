"""Retain exact structured portfolio-zero evidence for explicit account closure."""

revision = "v2_0051"
down_revision = "v2_0050"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.account_closure_schema import STRUCTURED_SQL, STRUCTURED_TABLES
    from parsetrail.core.transaction_schema import revision_trigger_sql

    connection = op.get_bind().connection.driver_connection
    for statement in STRUCTURED_SQL.split(";"):
        if statement.strip():
            connection.execute(statement)
    for table in STRUCTURED_TABLES:
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(revision_trigger_sql(table, action))
        for action in ("UPDATE", "DELETE"):
            connection.execute(
                f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
            )


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
