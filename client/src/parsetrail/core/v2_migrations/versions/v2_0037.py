"""Independent review layouts and tag colors; existing authority is unchanged."""

revision = "v2_0037"
down_revision = "v2_0036"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.v2_review_presentation import seed
    from parsetrail.core.v2_storage_schema import (
        PRESENTATION_SQL,
        PRESENTATION_TABLES,
        presentation_revision_trigger_sql,
    )

    owned = op.get_bind()
    # The one trigger body contains semicolons; execute SQLite complete statements.
    import sqlite3

    pending = ""
    for line in PRESENTATION_SQL.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            owned.exec_driver_sql(pending)
            pending = ""
    if pending.strip():
        raise RuntimeError("review_presentation_migration_sql_incomplete")
    seed(owned.connection.driver_connection)
    for table in sorted(PRESENTATION_TABLES - {"ReviewPresentationState"}):
        for action in ("INSERT", "UPDATE", "DELETE"):
            owned.exec_driver_sql(presentation_revision_trigger_sql(table, action))


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
