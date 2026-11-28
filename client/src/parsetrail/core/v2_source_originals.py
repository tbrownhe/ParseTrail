"""Read verified embedded originals without interpreting extraction facts.

The caller owns the read transaction and profile/file identity boundary. This
module grants no admission or financial authority and never commits or repairs.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

MAX_ORIGINAL_BYTES = 16 * 1024 * 1024
_HASH = re.compile(r"[0-9a-f]{64}\Z")


class SourceOriginalError(ValueError):
    """Redacted original integrity/refusal reason."""


@dataclass(frozen=True, slots=True)
class OriginalDocumentBytes:
    """Verified bytes and identity, without parsed or financial authority."""

    source: bytes
    suffix: str
    source_sha256: str


def read_profile_original(
    profile: Path,
    source_sha256: str,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> OriginalDocumentBytes:
    """Read from a known current schema without requiring healthy parsed facts.

    This narrowly scoped recovery/view operation checks schema and original
    integrity, not financial admission. The source digest fixes the requested
    bytes even when another connection commits unrelated profile work.
    """
    from parsetrail.core.v2_schema_migrations import require_current

    def identity():
        info = path.stat()
        return info.st_dev, info.st_ino

    if cancelled is not None and cancelled():
        raise SourceOriginalError("original_open_cancelled")
    path = Path(profile).expanduser().resolve(strict=True)
    before = identity()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.set_progress_handler(lambda: int(cancelled is not None and cancelled()), 1000)
        try:
            connection.execute("BEGIN")
            require_current(connection, allow_unstamped=True)
            value = read_source_original(connection, source_sha256, cancelled=cancelled)
            try:
                unchanged = identity() == before
            except OSError:
                unchanged = False
            if not unchanged:
                raise SourceOriginalError("profile_changed_during_original_read")
            return value
        except sqlite3.OperationalError:
            if cancelled is not None and cancelled():
                raise SourceOriginalError("original_open_cancelled") from None
            raise
        finally:
            connection.set_progress_handler(None, 0)
            connection.rollback()


def read_source_original(
    connection: sqlite3.Connection,
    source_sha256: str,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> OriginalDocumentBytes:
    """Read one bounded original; do not touch extraction or declaration tables."""

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise SourceOriginalError("original_open_cancelled")

    check_cancelled()
    if type(source_sha256) is not str or _HASH.fullmatch(source_sha256) is None:
        raise SourceOriginalError("original_identity_invalid")
    digest = bytes.fromhex(source_sha256)
    row = connection.execute(
        "SELECT s.id,s.suffix,s.size,"
        "CASE WHEN typeof(o.content)='blob' THEN length(o.content) END,typeof(o.content) "
        "FROM Sources s LEFT JOIN SourceOriginals o ON o.source_id=s.id WHERE s.sha256=?",
        (digest,),
    ).fetchone()
    if row is None:
        raise SourceOriginalError("source_missing")
    source_id, suffix, size, actual_size, storage_type = row
    if (
        type(source_id) is not int
        or suffix not in {".pdf", ".csv"}
        or type(size) is not int
        or not 0 < size <= MAX_ORIGINAL_BYTES
        or actual_size != size
        or storage_type != "blob"
    ):
        raise SourceOriginalError("saved_original_integrity")
    check_cancelled()
    # Read only after bounded metadata validation, with the source identity and
    # size repeated so a caller without a transaction cannot pair changed rows.
    row = connection.execute(
        "SELECT o.content FROM Sources s JOIN SourceOriginals o ON o.source_id=s.id "
        "WHERE s.id=? AND s.sha256=? AND s.size=? AND s.suffix=? "
        "AND CASE WHEN typeof(o.content)='blob' THEN length(o.content) END=?",
        (source_id, digest, size, suffix, size),
    ).fetchone()
    if row is None or type(row[0]) is not bytes:
        raise SourceOriginalError("saved_original_integrity")
    source = row[0]
    check_cancelled()
    if hashlib.sha256(source).digest() != digest:
        raise SourceOriginalError("saved_original_integrity")
    check_cancelled()
    return OriginalDocumentBytes(source, suffix, source_sha256)
