"""Alembic environment accepting only the explicit runner-owned connection."""

from alembic import context

from parsetrail.core.v2_schema_migrations import VERSION_TABLE

connection = context.config.attributes.get("connection")
if context.is_offline_mode() or connection is None or not connection.in_transaction():
    raise RuntimeError("v2_migration_requires_owned_connection")
context.configure(connection=connection, version_table=VERSION_TABLE, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
