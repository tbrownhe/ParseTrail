"""Orthogonal local transaction tag metadata; no financial history changes."""

revision = "v2_0036"
down_revision = "v2_0035"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.v2_storage_schema import TAG_SQL, TAG_TABLES, tag_revision_trigger_sql
    from parsetrail.core.v2_transaction_tags import seed

    owned = op.get_bind()
    for statement in TAG_SQL.split(";"):
        if statement.strip():
            owned.exec_driver_sql(statement)
    seed(owned.connection.driver_connection)
    for table in sorted(TAG_TABLES - {"TagState"}):
        for action in ("INSERT", "UPDATE", "DELETE"):
            owned.exec_driver_sql(tag_revision_trigger_sql(table, action))
    for action in ("UPDATE", "DELETE"):
        owned.exec_driver_sql(
            f"CREATE TRIGGER immutable_TagMutationReceipts_{action.lower()} BEFORE {action} ON TagMutationReceipts BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
        )


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
