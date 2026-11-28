"""Portable financial proof identities include their complete extraction scope."""

from dataclasses import replace

import pytest
from parsetrail.core.v2_evidence_reference import (
    EvidenceReferenceError,
    ExtractionNodeRef,
    decode_derived_allocation,
    decode_source_allocation,
    encode_derived_allocation,
    encode_source_allocation,
)

REFERENCE = ExtractionNodeRef("a" * 64, "b" * 64, "c" * 64)


def test_source_reference_has_fixed_portable_encoding_and_lossless_scope():
    value = "source:v1:" + "a" * 64 + ":" + "b" * 64 + ":" + "c" * 64
    assert encode_source_allocation(REFERENCE) == value
    assert decode_source_allocation(value) == REFERENCE
    assert (
        len(
            {
                value,
                encode_source_allocation(replace(REFERENCE, source_sha256="d" * 64)),
                encode_source_allocation(replace(REFERENCE, extraction_sha256="d" * 64)),
                encode_source_allocation(replace(REFERENCE, logical_id="d" * 64)),
            }
        )
        == 4
    )


@pytest.mark.parametrize("field", ["source_sha256", "extraction_sha256", "logical_id"])
@pytest.mark.parametrize("invalid", [None, 42, b"a" * 64, "A" * 64, "a" * 63, "a" * 64 + "\n"])
def test_source_encoding_refuses_invalid_identity_fields(field, invalid):
    with pytest.raises(EvidenceReferenceError):
        encode_source_allocation(replace(REFERENCE, **{field: invalid}))


@pytest.mark.parametrize("invalid", [None, 1, "a" * 64, "source:v2:" + "a" * 194, "derived:v1:principal:x"])
def test_no_bare_hash_implicit_namespace_or_unknown_version_is_accepted(invalid):
    with pytest.raises(EvidenceReferenceError):
        decode_source_allocation(invalid)
    with pytest.raises(EvidenceReferenceError):
        encode_source_allocation(invalid)


def test_derived_reference_is_distinct_and_retains_domain_identity():
    key = "principal:loan-event:source-row"
    encoded = encode_derived_allocation(key)
    assert encoded == "derived:v1:" + key
    assert decode_derived_allocation(encoded) == key
    with pytest.raises(EvidenceReferenceError):
        decode_source_allocation(encoded)
    with pytest.raises(EvidenceReferenceError):
        decode_derived_allocation(encode_source_allocation(REFERENCE))


@pytest.mark.parametrize("invalid", [None, 1, "", "a" * 1025, "line\nbreak", "embedded\0null"])
def test_invalid_derived_keys_never_acquire_an_encoded_identity(invalid):
    with pytest.raises(EvidenceReferenceError):
        encode_derived_allocation(invalid)


@pytest.mark.parametrize("invalid", [None, 1, "principal:x", "derived:v2:x", "derived:v1:", "derived:v1:x\n"])
def test_invalid_derived_reference_is_not_reinterpreted(invalid):
    with pytest.raises(EvidenceReferenceError):
        decode_derived_allocation(invalid)
