"""Resolution component metadata from the one compact physical declaration."""

from parsetrail.core.v2_storage_schema import RESOLUTION_SQL as SQL
from parsetrail.core.v2_storage_schema import metadata

TABLES, FOREIGN_KEYS, OBJECTS = metadata(SQL)
