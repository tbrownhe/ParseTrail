"""Native time/memory limited decoding with complete typed output validation."""

import hashlib

from parsetrail.core.source_evidence import SourceEvidence, StructuredExportPayload
from parsetrail.core.worker_limits import WorkerError, WorkerLimits, run_worker


def decode_structured(source, definition, *, suffix, cancelled=None, limits=WorkerLimits()):
    if type(source) is not bytes or not 0 < len(source) <= 16 * 1024 * 1024:
        raise WorkerError("source_size")
    if type(definition) is not bytes or not 0 < len(definition) <= 65536:
        raise WorkerError("definition_size")
    if suffix not in {".csv", ".ofx", ".qfx"}:
        raise WorkerError("source_kind")
    encoded_suffix = suffix.encode("ascii")
    packet = len(definition).to_bytes(4, "big") + bytes([len(encoded_suffix)]) + definition + encoded_suffix + source
    output = run_worker("structured_source", packet, output_limit=32 * 1024 * 1024, limits=limits, cancelled=cancelled)
    try:
        result = SourceEvidence.model_validate_json(output)
        if (
            not isinstance(result.payload, StructuredExportPayload)
            or result.source_sha256 != hashlib.sha256(source).hexdigest()
            or result.definition_sha256 != hashlib.sha256(definition).hexdigest()
        ):
            raise ValueError
        return result
    except ValueError:
        raise WorkerError("invalid_structured_output") from None
