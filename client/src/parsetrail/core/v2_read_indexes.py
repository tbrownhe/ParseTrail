"""Read reuse within one owned SQLite snapshot and unchanged write epoch.

These indexes grant no posting authority and never cross a transaction boundary.
The store owns their lifetime; a write or explicit savepoint rollback expires them.
"""

from functools import wraps


def snapshot_read(method):
    """Retain a complete immutable read result, including all validated history."""

    @wraps(method)
    def read(store, *args, **kwargs):
        key = method.__name__, args, tuple(sorted(kwargs.items()))
        return store._read_snapshot_cached(key, lambda: method(store, *args, **kwargs))

    return read


def group_rows(rows):
    """Index a complete SQL inventory by its first column, retaining exact order."""
    result = {}
    for key, *values in rows:
        result.setdefault(key, []).append(tuple(values))
    return {key: tuple(values) for key, values in result.items()}
