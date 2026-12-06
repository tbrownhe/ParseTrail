"""Admit noncash ownership ends while preserving the complete event subgraph."""

revision = "v2_0046"
down_revision = "v2_0045"
branch_labels = None
depends_on = None

_TABLES = (
    "AssetEventRevisions",
    "AssetEventAssets",
    "AssetEventReceipts",
    "AssetEventAttributions",
    "AssetEventJournalLinks",
    "AssetEventMutationReceipts",
    "AssetEventClaimChoices",
)
_DROP_ORDER = (
    "AssetEventAttributions",
    "AssetEventAssets",
    "AssetEventJournalLinks",
    "AssetEventMutationReceipts",
    "AssetEventClaimChoices",
    "AssetEventReceipts",
    "AssetEventRevisions",
)
_CHECKS = {
    "AssetEventRevisions": (
        "CHECK(kind IN ('gift','sale','theft','total_loss'))",
        "CHECK(kind IN ('gift','sale','theft','total_loss','gift_given','retirement'))",
    ),
    "AssetEventJournalLinks": (
        "CHECK(purpose IN ('sale_cost','asset_loss','sale_proceeds','insurance_recovery','insurer_funding','reused_loan'))",
        "CHECK(purpose IN ('sale_cost','asset_loss','sale_proceeds','insurance_recovery','insurer_funding','reused_loan','gift_disposition','asset_retirement'))",
    ),
}


def upgrade():
    from alembic import op

    connection = op.get_bind().connection.driver_connection
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise RuntimeError("asset_noncash_migration_fk_guard_required")
    # Rebuild the finite referenced subgraph leaf-first with FK checks enabled.
    # Never rename its parent: SQLite would rewrite references to the temp name.
    objects = tuple(
        row
        for row in connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name"
        )
        if row[2] in _TABLES
    )
    rows = {}
    for table in _TABLES:
        info = connection.execute(f"PRAGMA table_info({table})").fetchall()
        keys = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
        rows[table] = connection.execute(f"SELECT * FROM {table} ORDER BY {','.join(keys)}").fetchall()
    for kind, name, _table, _sql in objects:
        if kind == "trigger":
            connection.execute(f"DROP TRIGGER {name}")
    for table in _DROP_ORDER:
        connection.execute(f"DROP TABLE {table}")
    for table in _TABLES:
        sql = next(row[3] for row in objects if row[0] == "table" and row[1] == table)
        if table in _CHECKS:
            before, after = _CHECKS[table]
            if sql.count(before) != 1:
                raise RuntimeError("asset_noncash_migration_schema_invalid")
            sql = sql.replace(before, after)
        connection.execute(sql)
    for kind, _name, _table, sql in objects:
        if kind == "index":
            connection.execute(sql)
    for table, values in rows.items():
        if values:
            parameters = ",".join("?" for _ in values[0])
            connection.executemany(f"INSERT INTO {table} VALUES ({parameters})", values)
    # Install immutable and revision triggers only after restoring all exact rows.
    for kind, _name, _table, sql in objects:
        if kind == "trigger":
            connection.execute(sql)
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("asset_noncash_migration_foreign_key_integrity")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
