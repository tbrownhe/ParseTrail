"""Portable, versioned allocation references independent of local storage IDs.

Decoding an identity grants no correspondence, admission or posting authority.
SQL resolution must check complete extraction ownership in its pinned snapshot.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_SOURCE = re.compile(r"source:v1:([0-9a-f]{64}):([0-9a-f]{64}):([0-9a-f]{64})\Z")
_DERIVED_PREFIX = "derived:v1:"
_MAX_DERIVED_KEY = 1024


class EvidenceReferenceError(ValueError):
    """A malformed or unsupported portable reference, without private content."""


@dataclass(frozen=True, slots=True)
class ExtractionNodeRef:
    source_sha256: str
    extraction_sha256: str
    logical_id: str


def encode_source_allocation(reference: ExtractionNodeRef) -> str:
    if type(reference) is not ExtractionNodeRef:
        raise EvidenceReferenceError("invalid_source_allocation_reference")
    values = (reference.source_sha256, reference.extraction_sha256, reference.logical_id)
    if any(type(value) is not str or _DIGEST.fullmatch(value) is None for value in values):
        raise EvidenceReferenceError("invalid_source_allocation_reference")
    return "source:v1:" + ":".join(values)


def decode_source_allocation(value: str) -> ExtractionNodeRef:
    match = _SOURCE.fullmatch(value) if type(value) is str else None
    if match is None:
        raise EvidenceReferenceError("invalid_source_allocation_reference")
    return ExtractionNodeRef(*match.groups())


def _derived_key(value):
    if type(value) is not str or not 0 < len(value) <= _MAX_DERIVED_KEY or any(ord(char) < 32 for char in value):
        raise EvidenceReferenceError("invalid_derived_allocation_reference")
    return value


def encode_derived_allocation(key: str) -> str:
    return _DERIVED_PREFIX + _derived_key(key)


def decode_derived_allocation(value: str) -> str:
    if type(value) is not str or not value.startswith(_DERIVED_PREFIX):
        raise EvidenceReferenceError("invalid_derived_allocation_reference")
    return _derived_key(value[len(_DERIVED_PREFIX) :])
