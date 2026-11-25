"""Source eligibility for standing financial automation, independent of preview."""

from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_source_facts import read_source_qualifications
from parsetrail.core.v2_source_quality import ImportWarning, source_quality_findings


def automation_source_blockers(evidence: SourceEvidence) -> tuple[ImportWarning, ...]:
    """Keep the existing strict automation guard when import preview is quieter."""
    return tuple(
        finding for finding in source_quality_findings(evidence) if finding.classification == "requires_review"
    )


def admitted_automation_source_blockers(connection, source_sha256: str):
    """Use the exact conservative policy findings captured at admission."""
    return tuple(
        finding
        for finding in read_source_qualifications(connection, source_sha256)
        if finding.kind == "source_quality" and finding.classification == "requires_review"
    )
