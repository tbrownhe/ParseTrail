"""Preserve closures while adding honest unknown dates and retained zero proofs."""

revision = "v2_0048"
down_revision = "v2_0047"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.account_closure_schema import SQL, TABLES
    from parsetrail.core.transaction_schema import revision_trigger_sql

    connection = op.get_bind().connection.driver_connection
    reviews = connection.execute("SELECT * FROM AccountClosureReviews ORDER BY lifecycle_revision_id").fetchall()
    evidence = connection.execute(
        "SELECT * FROM AccountClosureEvidence ORDER BY lifecycle_revision_id,row_id"
    ).fetchall()
    connection.execute("DROP TABLE AccountClosureEvidence")
    connection.execute("DROP TABLE AccountClosureReviews")
    for statement in SQL.split(";"):
        if statement.strip():
            connection.execute(statement)
    connection.executemany("INSERT INTO AccountClosureReviews VALUES (?,?,?,?,?,?,?,?,?,?,?)", reviews)
    connection.executemany("INSERT INTO AccountClosureEvidence VALUES (?,?,?)", evidence)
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
