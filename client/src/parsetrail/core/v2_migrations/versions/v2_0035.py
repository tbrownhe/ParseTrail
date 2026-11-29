"""Account setup identities and exact reviewed asset acquisitions."""

revision = "v2_0035"
down_revision = "v2_0034"
branch_labels = None
depends_on = None


def upgrade():
    from alembic import op

    from parsetrail.core.v2_asset_acquisitions import backfill_financed
    from parsetrail.core.v2_profile_store import V2ProfileStore
    from parsetrail.core.v2_storage_schema import ASSET_SETUP_SQL
    from parsetrail.core.v2_transaction_schema import revision_trigger_sql

    owned = op.get_bind()
    for statement in ASSET_SETUP_SQL.split(";"):
        if statement.strip():
            owned.exec_driver_sql(statement)
    # New projection rows do not rewrite the financial revision of pre-existing
    # authored work. The normal revision triggers begin after this exact backfill.
    backfill_financed(V2ProfileStore(owned.connection.driver_connection, read_only=False))
    for table in (
        "AccountMatchingIdentities",
        "AssetAcquisitions",
        "AssetPurchaseBudgetRates",
        "AssetValueAcknowledgements",
    ):
        for action in ("INSERT", "UPDATE", "DELETE"):
            owned.exec_driver_sql(revision_trigger_sql(table, action))
        if table != "AssetPurchaseBudgetRates":
            for action in ("UPDATE", "DELETE"):
                owned.exec_driver_sql(
                    f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
                    "BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;"
                )


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
