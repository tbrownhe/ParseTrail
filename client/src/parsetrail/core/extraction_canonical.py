"""Versioned portable extraction fingerprint, independent of database/JSON keys.

The v1 grammar uses one-byte type tags, decimal lengths terminated by ``:``,
UTF-8 strings, signed decimal integers terminated by ``;``, ordered sequences,
and big-endian binary64 geometry. All model fields below are explicit, including
defaults and nulls. Finite geometry zero is always positive zero. Literal text
is never normalized. No encoded extraction is retained in the database.
"""

from __future__ import annotations

import hashlib
import math
import struct

from parsetrail.core import source_evidence as models

CANONICAL_VERSION = "source-extraction-c14n-v1"

_FIELDS = {
    models.SourceEvidence: (
        "schema_version",
        "source_sha256",
        "definition_sha256",
        "parser_id",
        "definition_revision",
        "engine_version",
        "extractor_version",
        "payload",
    ),
    models.StatementPayload: (
        "kind",
        "start",
        "end",
        "accounts",
        "dispositions",
        "capture_verified",
        "independent_balance_verified",
    ),
    models.ActivityExportPayload: (
        "kind",
        "activity_start",
        "activity_end",
        "rows",
        "dispositions",
        "coverage_verified",
    ),
    models.StatementAccount: (
        "source_identity",
        "source_identity_form",
        "balance_scope",
        "identity_locations",
        "opening",
        "closing",
        "rows",
    ),
    models.ObservationEvidence: (
        "row_id",
        "occurrence",
        "row_role",
        "source_account",
        "source_account_form",
        "date_role",
        "date",
        "transaction_date",
        "posting_date_guess",
        "description",
        "amount",
        "running_balance",
        "components",
        "fragments",
    ),
    models.ComponentEvidence: ("role", "amount"),
    models.SourceFragment: ("channel", "location", "raw_values"),
    models.SourceDisposition: ("code", "location", "raw_values", "supporting_locations"),
    models.MoneyValue: ("raw", "minor", "provenance", "locations"),
    models.DateValue: ("raw", "iso", "provenance", "locations"),
    models.TextValue: ("raw", "text", "provenance", "locations"),
    models.PdfLine: ("kind", "page", "line", "end_line"),
    models.PdfTableRow: ("kind", "page", "row", "region"),
    models.PdfChars: ("kind", "page", "start", "end"),
    models.PdfAnnotation: ("kind", "page", "ordinal"),
    models.PdfRegion: ("kind", "page", "region"),
    models.PdfImage: ("kind", "page", "ordinal", "region", "sha256", "fingerprint_version"),
    models.CsvCell: ("kind", "row", "column"),
    models.CsvRow: ("kind", "row"),
    models.XlsxCell: ("kind", "sheet", "row", "column"),
    models.XlsxRow: ("kind", "sheet", "row"),
}

# These are wire tags, frozen for this codec version, not Python class names.
_MODEL_TAGS = {
    models.SourceEvidence: "extraction-v3",
    models.StatementPayload: "statement",
    models.ActivityExportPayload: "activity-export",
    models.StatementAccount: "statement-account",
    models.ObservationEvidence: "observation",
    models.ComponentEvidence: "component",
    models.SourceFragment: "fragment",
    models.SourceDisposition: "disposition",
    models.MoneyValue: "money",
    models.DateValue: "date",
    models.TextValue: "text",
    models.PdfLine: "pdf-line",
    models.PdfTableRow: "pdf-table-row",
    models.PdfChars: "pdf-chars",
    models.PdfAnnotation: "pdf-annotation",
    models.PdfRegion: "pdf-region",
    models.PdfImage: "pdf-image",
    models.CsvCell: "csv-cell",
    models.CsvRow: "csv-row",
    models.XlsxCell: "xlsx-cell",
    models.XlsxRow: "xlsx-row",
}

_FIELDS.update(
    {
        models.StructuredSpan: ("kind", "start", "end", "ordinal"),
        models.StructuredFieldEvidence: (
            "role",
            "source_name",
            "value_kind",
            "raw",
            "text",
            "decimal",
            "iso",
            "locations",
        ),
        models.StructuredFactEvidence: (
            "fact_id",
            "occurrence",
            "fact_kind",
            "record_type",
            "source_account",
            "source_account_form",
            "currency",
            "fields",
            "observation_row_id",
            "noncandidate_reason",
        ),
        models.StructuredExportPayload: (
            "kind",
            "activity_start",
            "activity_end",
            "rows",
            "facts",
            "dispositions",
            "coverage_verified",
        ),
    }
)
_MODEL_TAGS.update(
    {
        models.StructuredSpan: "structured-span",
        models.StructuredFieldEvidence: "structured-field",
        models.StructuredFactEvidence: "structured-fact",
        models.StructuredExportPayload: "structured-export",
    }
)


def canonical_bytes(value) -> bytes:
    """Encode a supported typed value under the finite v1 grammar."""
    if value is None:
        return b"N"
    if type(value) is bool:
        return b"T" if value else b"F"
    if type(value) is int:
        return b"I" + str(value).encode("ascii") + b";"
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("nonfinite_canonical_geometry")
        return b"D" + struct.pack(">d", 0.0 if value == 0 else value)
    if type(value) is str:
        raw = value.encode("utf-8", errors="strict")
        return b"S" + str(len(raw)).encode("ascii") + b":" + raw
    if type(value) in {tuple, list}:
        return b"L" + str(len(value)).encode("ascii") + b":" + b"".join(canonical_bytes(item) for item in value)
    encoding = _MODEL_ENCODING.get(type(value))
    if encoding is None:
        raise ValueError("unsupported_canonical_value")
    prefix, fields = encoding
    return prefix + b"".join(field_prefix + canonical_bytes(getattr(value, name)) for name, field_prefix in fields)


# Model/field grammar is fixed for this version. Encode those constant bytes
# once rather than constructing and recursively encoding pairs for every scalar.
# Values still follow the exact same typed grammar, including nulls and ordering.
_MODEL_ENCODING = {
    model: (
        b"M" + canonical_bytes(_MODEL_TAGS[model]) + b"L" + str(len(fields)).encode("ascii") + b":",
        tuple((name, b"L2:" + canonical_bytes(name)) for name in fields),
    )
    for model, fields in _FIELDS.items()
}


def extraction_fingerprint(evidence: models.SourceEvidence) -> bytes:
    if type(evidence) is not models.SourceEvidence or evidence.schema_version not in {3, 4}:
        raise ValueError("unsupported_canonical_extraction")
    return hashlib.sha256(CANONICAL_VERSION.encode("ascii") + b"\0" + canonical_bytes(evidence)).digest()


def digest_bytes(value: str) -> bytes:
    if type(value) is not str or len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError("invalid_logical_digest")
    return bytes.fromhex(value)


def source_observation_reference(evidence: models.SourceEvidence, row_logical_id: str) -> str:
    """Qualify an existing portable observation; this grants no write authority."""
    from parsetrail.core.evidence_reference import ExtractionNodeRef, encode_source_allocation

    digest_bytes(row_logical_id)
    rows = (
        (row for section in evidence.payload.accounts for row in section.rows)
        if isinstance(evidence.payload, models.StatementPayload)
        else iter(evidence.payload.rows)
    )
    if not any(row.row_id == row_logical_id for row in rows):
        raise ValueError("source_observation_missing")
    return encode_source_allocation(
        ExtractionNodeRef(evidence.source_sha256, extraction_fingerprint(evidence).hex(), row_logical_id)
    )
