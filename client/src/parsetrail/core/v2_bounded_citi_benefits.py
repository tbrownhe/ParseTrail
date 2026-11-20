"""Strict parent boundary for the fixed Citi artwork/geometry worker."""

from __future__ import annotations

import hashlib
import json

from parsetrail.core.v2_citi_benefits import CitiBenefitEvidence
from parsetrail.core.v2_worker_limits import WorkerError, WorkerLimits, run_worker

MAX_OUTPUT_BYTES = 256 * 1024


def decode_citi_benefits(source, *, limits=WorkerLimits(), cancelled=None):
    output = run_worker("pdf_citi_benefits", source, output_limit=MAX_OUTPUT_BYTES, limits=limits, cancelled=cancelled)
    try:
        result = CitiBenefitEvidence.from_payload(json.loads(output), hashlib.sha256(source).hexdigest())
    except (ValueError, TypeError, KeyError):
        raise WorkerError("invalid_citi_benefit_output") from None
    if cancelled is not None and cancelled():
        raise WorkerError("cancelled")
    return result
