"""Preserve admitted source work while adding structured facts and evidence sets."""

revision = "v2_0050"
down_revision = "v2_0049"
branch_labels = None
depends_on = None


def _execute(connection, sql):
    import sqlite3

    pending = ""
    for line in sql.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            connection.execute(pending)
            pending = ""
    if pending.strip():
        raise RuntimeError("evidence_migration_sql_incomplete")


def upgrade():
    from alembic import op

    from parsetrail.core import source_facts, storage_schema, transaction_schema
    from parsetrail.core.evidence_authority_schema import SQL as AUTHORITY_SQL

    connection = op.get_bind().connection.driver_connection
    if connection.execute("PRAGMA defer_foreign_keys").fetchone() != (1,):
        raise RuntimeError("evidence_migration_fk_guard_required")
    original_tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    targets = ("Sources", "SourceExtractions", "SourceFactNodes", "SourceFacts")
    retained = {}
    attached = []
    for table in targets:
        columns = tuple(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))
        retained[table] = columns, connection.execute(f"SELECT * FROM {table}").fetchall()
        attached.extend(
            connection.execute(
                "SELECT sql FROM sqlite_master WHERE tbl_name=? AND type IN ('trigger','index') AND sql IS NOT NULL",
                (table,),
            ).fetchall()
        )
    for table in reversed(targets):
        connection.execute(f"DROP TABLE {table}")
    for table in targets:
        connection.execute((storage_schema.OBJECTS if table == "Sources" else source_facts.OBJECTS)[table])
        columns, rows = retained[table]
        connection.executemany(
            f"INSERT INTO {table}({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", rows
        )
    for (sql,) in attached:
        connection.execute(sql)
    for name, sql in source_facts.OBJECTS.items():
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is None:
            connection.execute(sql)
    _execute(connection, AUTHORITY_SQL)
    for table in sorted(
        {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")} - original_tables
    ):
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(transaction_schema.revision_trigger_sql(table, action))
        if table in storage_schema.IMMUTABLE_TABLES or table in source_facts.TABLES:
            for action in ("UPDATE", "DELETE"):
                connection.execute(
                    f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                    "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
                )
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("evidence_migration_foreign_key_integrity")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
