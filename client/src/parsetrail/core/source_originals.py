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
    original_text: str | None = None
    parsed_records: tuple = ()
    text_encoding: str | None = None
    parsed_records_unavailable: bool = False


@dataclass(frozen=True, slots=True)
class OriginalStructuredRecord:
    fact_id: str
    record_type: str
    fact_kind: str
    source_account: str | None
    source_account_form: str | None
    currency: str | None
    primary_date: str | None
    primary_date_role: str | None
    amount_decimal: str | None
    amount_minor: int | None
    noncandidate_reason: str | None
    fields: tuple


def read_profile_original(
    profile: Path,
    source_sha256: str,
    *,
    cancelled: Callable[[], bool] | None = None,
    include_parsed: bool = False,
) -> OriginalDocumentBytes:
    """Read from a known current schema without requiring healthy parsed facts.

    This narrowly scoped recovery/view operation checks schema and original
    integrity, not financial admission. The source digest fixes the requested
    bytes even when another connection commits unrelated profile work.
    """
    from parsetrail.core.schema_migrations import require_current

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
            reader = read_structured_original if include_parsed else read_source_original
            value = reader(connection, source_sha256, cancelled=cancelled)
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
        or suffix not in {".pdf", ".csv", ".ofx", ".qfx"}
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
    if suffix in {".ofx", ".qfx"}:
        from parsetrail.core.structured_text import decode_original_text, source_encoding

        try:
            text = decode_original_text(source, suffix)
        except (ValueError, UnicodeError):
            raise SourceOriginalError("original_text_encoding") from None
        return OriginalDocumentBytes(source, suffix, source_sha256, text, (), source_encoding(source, suffix))
    return OriginalDocumentBytes(source, suffix, source_sha256)


def read_structured_original(connection, source_sha256, *, cancelled=None):
    """Add optional selected facts without making Original depend on their health."""
    from dataclasses import replace

    from parsetrail.core.extraction_storage import read_source_structured_facts

    value = read_source_original(connection, source_sha256, cancelled=cancelled)
    unavailable = False
    try:
        records = read_source_structured_facts(connection, source_sha256)
    except (ValueError, TypeError, KeyError, AttributeError, sqlite3.DatabaseError):
        # This catch covers only optional retained projections. Original reads
        # and their digest checks above remain mandatory. Never expose failed
        # models or private exception details as usable Parsed records.
        records, unavailable = (), True
    if cancelled is not None and cancelled():
        raise SourceOriginalError("original_open_cancelled")
    if value.suffix == ".csv":
        from parsetrail.core.structured_text import decode_original_text

        value = replace(
            value, original_text=decode_original_text(value.source, value.suffix), text_encoding="utf-8-sig"
        )
    return replace(value, parsed_records=records, parsed_records_unavailable=unavailable)


def prepare_original_view(saved):
    """Build selected-file Original presentation in a data-only worker."""
    from parsetrail.core.source_evidence import StructuredExportPayload
    from parsetrail.core.structured_text import source_encoding
    from parsetrail.core.structured_values import fact_projections

    source, suffix = saved.source, saved.suffix
    if (
        hashlib.sha256(source).hexdigest() != saved.evidence.source_sha256
        or hashlib.sha256(saved.definition).hexdigest() != saved.evidence.definition_sha256
    ):
        raise SourceOriginalError("saved_original_integrity")
    records = saved.evidence.payload.facts if isinstance(saved.evidence.payload, StructuredExportPayload) else ()
    records = tuple(
        OriginalStructuredRecord(
            **{
                name: getattr(fact, name)
                for name in (
                    "fact_id",
                    "record_type",
                    "fact_kind",
                    "source_account",
                    "source_account_form",
                    "currency",
                    "noncandidate_reason",
                    "fields",
                )
            },
            **{
                name: value
                for name, value in fact_projections(fact).items()
                if name in {"primary_date", "primary_date_role", "amount_decimal", "amount_minor"}
            },
        )
        for fact in records
    )
    return OriginalDocumentBytes(
        source,
        suffix,
        saved.evidence.source_sha256,
        decode_original_text(source, suffix) if suffix in {".csv", ".ofx", ".qfx"} else None,
        records,
        source_encoding(source, suffix) if suffix in {".csv", ".ofx", ".qfx"} else None,
    )


from parsetrail.core.structured_text import decode_original_text, original_byte_selection  # noqa: E402,F401
