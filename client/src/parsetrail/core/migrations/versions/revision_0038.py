"""Lossless SQL journal authority, typed sides and selected-operation receipts."""

revision = "v2_0038"
down_revision = "v2_0037"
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
        raise RuntimeError("normalization_migration_sql_incomplete")


def upgrade():
    import hashlib

    from alembic import op

    from parsetrail.core import storage_schema, transaction_schema
    from parsetrail.core.compact_receipt_schema import COMPACT_RECEIPTS_SQL
    from parsetrail.core.migrations.frozen_0038_side_facts import SQL as SIDE_FACTS_SQL
    from parsetrail.core.storage_event_sides import backfill_side_facts
    from parsetrail.core.storage_journals import JOURNAL_SQL, JournalStorageError, capture_legacy_journal_rows

    connection = op.get_bind().connection.driver_connection
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,) or connection.execute(
        "PRAGMA defer_foreign_keys"
    ).fetchone() != (1,):
        raise RuntimeError("normalization_migration_fk_guard_required")
    original_tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # Decode the prior immutable record and compare every independent typed
    # field/ordered member before removing its redundant serialized copy.
    try:
        headers, facts = capture_legacy_journal_rows(connection)
    except JournalStorageError as exc:
        from parsetrail.core.profile_store import ProfileFormatError

        raise ProfileFormatError(str(exc)) from None
    for name in ("materialize_journal_correction", "materialize_journal_retirement"):
        connection.execute(f"DROP TRIGGER {name}")
    connection.execute("DROP TABLE JournalEntryFacts")
    connection.execute("DROP TABLE JournalEntries")
    _execute(connection, storage_schema.JOURNAL_TABLES_SQL)
    _execute(connection, storage_schema.JOURNAL_FACTS_SQL)
    events = {}
    for _entry, key, *_rest in facts:
        if key not in events:
            events[key] = connection.execute(
                "INSERT INTO JournalEvents(key) VALUES (?) RETURNING event_id", (key,)
            ).fetchone()[0]
    connection.executemany(
        "INSERT INTO JournalEntries(entry_id,key,canonical_sha256,finalize_id,created_at) VALUES (?,?,?,?,?)",
        (
            (identifier, key, hashlib.sha256(payload.encode()).digest(), identifier, created)
            for identifier, key, payload, created in headers
        ),
    )
    connection.executemany(
        "INSERT INTO JournalEntryFacts VALUES (?,?,?,?,?,?,?,?)",
        ((row[0], events[row[1]], *row[2:]) for row in facts),
    )
    connection.executemany("INSERT INTO JournalFinalizations VALUES (?)", ((row[0],) for row in headers))
    connection.execute("CREATE INDEX journal_entries_date_entry ON JournalEntryFacts(posting_date,entry_id)")
    _execute(connection, SIDE_FACTS_SQL)
    backfill_side_facts(connection)
    connection.execute("ALTER TABLE PendingTransferReviews DROP COLUMN movement_payload")
    connection.execute("ALTER TABLE UnresolvedTransferLegs DROP COLUMN movement_payload")
    _execute(connection, COMPACT_RECEIPTS_SQL)
    _execute(connection, JOURNAL_SQL)
    own_tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    changed = (own_tables - original_tables) | {"JournalEntries", "JournalEntryFacts"}
    for table in sorted(changed):
        for action in ("INSERT", "UPDATE", "DELETE"):
            connection.execute(transaction_schema.revision_trigger_sql(table, action))
        if table in storage_schema.IMMUTABLE_TABLES:
            for action in ("UPDATE", "DELETE"):
                connection.execute(
                    f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                    "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
                )
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("normalization_migration_foreign_key_integrity")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
