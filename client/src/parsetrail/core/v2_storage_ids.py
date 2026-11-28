"""Explicit domain-identity resolution for the compact local profile.

Storage IDs never appear in portable proofs. These helpers resolve complete
sets inside the caller's pinned transaction; they neither cache authority nor
translate SQL or open another connection.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable

from parsetrail.core.v2_evidence_reference import ExtractionNodeRef


class StorageIdentityError(ValueError):
    """A redacted invalid, missing, or ambiguous domain identity."""


_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_BATCH = 200
_ENTITIES = {
    "account": ("Accounts", "id", "key"),
    "institution": ("Institutions", "id", "key"),
    "journal": ("JournalEntries", "entry_id", "key"),
    "loan_event": ("LoanEvents", "event_id", "key"),
    "transfer_event": ("TransferEvents", "event_id", "key"),
    "unresolved_transfer": ("UnresolvedTransferLegs", "event_id", "key"),
    "transfer_resolution": ("TransferResolutionLinks", "link_id", "key"),
    "origination": ("LoanOriginationEvents", "event_id", "key"),
    "derived_observation": ("DerivedFinancialObservations", "observation_id", "key"),
    "draft_version": ("DraftVersions", "version_id", "key"),
    "request": ("PostingRequestReceipts", "id", "request_id"),
}


def digest_bytes(value: str) -> bytes:
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        raise StorageIdentityError("invalid_digest_identity")
    return bytes.fromhex(value)


def digest_hex(value: bytes) -> str:
    if type(value) is not bytes or len(value) != 32:
        raise StorageIdentityError("invalid_stored_digest_identity")
    return value.hex()


def _require_snapshot(connection: sqlite3.Connection) -> None:
    if not connection.in_transaction:
        raise StorageIdentityError("identity_resolution_requires_snapshot")


def _keys(values: Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise StorageIdentityError("invalid_domain_identity_set")
    values = tuple(values)
    if any(type(value) is not str or not value for value in values):
        raise StorageIdentityError("invalid_domain_identity")
    return tuple(dict.fromkeys(values))


def entity_ids(connection: sqlite3.Connection, entity: str, keys: Iterable[str]) -> dict[str, int]:
    """Resolve a complete set with bounded set queries; never return a subset."""
    _require_snapshot(connection)
    if entity not in _ENTITIES:
        raise StorageIdentityError("unknown_identity_domain")
    table, primary, logical = _ENTITIES[entity]
    keys = _keys(keys)
    result = {}
    for offset in range(0, len(keys), _BATCH):
        batch = keys[offset : offset + _BATCH]
        markers = ",".join("?" for _ in batch)
        for key, identifier in connection.execute(
            f"SELECT {logical},{primary} FROM {table} WHERE {logical} IN ({markers})", batch
        ):
            if type(identifier) is not int or identifier <= 0 or key in result:
                raise StorageIdentityError("ambiguous_domain_identity")
            result[key] = identifier
    if result.keys() != set(keys):
        raise StorageIdentityError("domain_identity_missing")
    return result


def archive_ids(connection: sqlite3.Connection, kind: str, hashes: Iterable[str]) -> dict[str, int]:
    _require_snapshot(connection)
    if kind not in {"source", "definition"}:
        raise StorageIdentityError("unknown_archive_domain")
    table = "Sources" if kind == "source" else "Definitions"
    hashes = _keys(hashes)
    result = {}
    for offset in range(0, len(hashes), _BATCH):
        batch = hashes[offset : offset + _BATCH]
        markers = ",".join("?" for _ in batch)
        for digest, identifier in connection.execute(
            f"SELECT sha256,id FROM {table} WHERE sha256 IN ({markers})", tuple(map(digest_bytes, batch))
        ):
            key = digest_hex(digest)
            if type(identifier) is not int or identifier <= 0 or key in result:
                raise StorageIdentityError("ambiguous_archive_identity")
            result[key] = identifier
    if result.keys() != set(hashes):
        raise StorageIdentityError("archive_identity_missing")
    return result


def observation_ids(
    connection: sqlite3.Connection, references: Iterable[ExtractionNodeRef], *, current: bool = True
) -> dict[ExtractionNodeRef, int]:
    """Resolve extraction-qualified occurrences without ambiguous bare hashes.

    Current resolution is suitable for new review work. Historical verification
    explicitly opts out of the current-head restriction but retains the complete
    source/extraction/logical identity.
    """
    _require_snapshot(connection)
    references = tuple(references)
    if any(type(reference) is not ExtractionNodeRef for reference in references):
        raise StorageIdentityError("invalid_extraction_node_reference")
    references = tuple(dict.fromkeys(references))
    result = {}
    for offset in range(0, len(references), _BATCH):
        batch = references[offset : offset + _BATCH]
        requested = ",".join("(?,?,?)" for _ in batch)
        arguments = tuple(
            digest_bytes(value)
            for reference in batch
            for value in (reference.source_sha256, reference.extraction_sha256, reference.logical_id)
        )
        head = "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id " if current else ""
        rows = connection.execute(
            "WITH requested(source_hash,extraction_hash,logical_id) AS (VALUES " + requested + ") "
            "SELECT s.sha256,x.canonical_sha256,n.logical_id,o.row_id "
            "FROM requested q JOIN Sources s ON s.sha256=q.source_hash "
            "JOIN SourceExtractions x ON x.source_id=s.id AND x.canonical_sha256=q.extraction_hash "
            + head
            + "JOIN SourceFactNodes n ON n.extraction_id=x.id AND n.logical_id=q.logical_id "
            "JOIN SourceObservations o ON o.row_id=n.node_id AND o.extraction_id=x.id",
            arguments,
        )
        for source, extraction, logical, identifier in rows:
            reference = ExtractionNodeRef(digest_hex(source), digest_hex(extraction), digest_hex(logical))
            if reference in result or type(identifier) is not int or identifier <= 0:
                raise StorageIdentityError("ambiguous_extraction_node_identity")
            result[reference] = identifier
    if result.keys() != set(references):
        raise StorageIdentityError("extraction_node_identity_missing")
    return result
