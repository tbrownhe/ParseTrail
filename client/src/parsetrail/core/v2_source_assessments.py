"""Versioned derived policy runs, independent of immutable extraction content."""

from __future__ import annotations

import hashlib

from parsetrail.core.v2_extraction_canonical import canonical_bytes, extraction_fingerprint
from parsetrail.core.v2_source_fact_models import SourceQualificationFacts

POLICY_VERSION = "source-policy-v1"
ASSESSMENT_CANONICAL_VERSION = "source-assessment-c14n-v1"


def _evaluate(evidence):
    from parsetrail.core.v2_source_quality import source_quality_findings
    from parsetrail.core.v2_statement_summary_review import summary_shape_blockers

    findings = tuple(
        ("source_quality", ordinal, item.code, item.classification, item.message, item.occurrence_count, item.locations)
        for ordinal, item in enumerate(source_quality_findings(evidence))
    )
    return findings + tuple(
        ("summary_shape", ordinal, code, None, None, None, ())
        for ordinal, code in enumerate(summary_shape_blockers(evidence))
    )


def _fingerprint(extraction_hash, policy_version, findings):
    return hashlib.sha256(
        ASSESSMENT_CANONICAL_VERSION.encode("ascii")
        + b"\0"
        + canonical_bytes((extraction_hash, policy_version, findings))
    ).digest()


def insert_assessment_run(connection, extraction_id, evidence=None, *, policy_version=POLICY_VERSION, cancelled=None):
    """Reassess complete retained SQL without re-extracting any original bytes."""
    from parsetrail.core.v2_extraction_storage import (
        SourceFactError,
        _check,
        _insert,
        _validated,
        location_fields,
        read_extraction_evidence,
    )

    if not connection.in_transaction:
        raise SourceFactError("source_assessment_transaction_required")
    _check(cancelled)
    if type(policy_version) is not str or not 0 < len(policy_version) <= 80:
        raise SourceFactError("invalid_source_policy_version")
    evidence = (
        read_extraction_evidence(connection, extraction_id, cancelled=cancelled)
        if evidence is None
        else _validated(evidence)
    )
    extraction = connection.execute(
        "SELECT canonical_sha256 FROM SourceExtractions WHERE id=?", (extraction_id,)
    ).fetchone()
    if extraction is None or extraction[0] != extraction_fingerprint(evidence):
        raise SourceFactError("source_assessment_extraction_mismatch")
    findings = _evaluate(evidence)
    fingerprint = _fingerprint(extraction[0].hex(), policy_version, findings)
    connection.execute("SAVEPOINT insert_source_assessment")
    try:
        run = _insert(
            connection,
            "SourceAssessmentRuns",
            {
                "extraction_id": extraction_id,
                "policy_version": policy_version,
                "canonical_version": ASSESSMENT_CANONICAL_VERSION,
                "canonical_sha256": fingerprint,
            },
        )
        for kind, ordinal, code, classification, message, count, locations in findings:
            _check(cancelled)
            qualification = _insert(
                connection,
                "SourceFactQualifications",
                {
                    "run_id": run,
                    "kind": kind,
                    "ordinal": ordinal,
                    "code": code,
                    "classification": classification,
                    "message": message,
                    "occurrence_count": count,
                },
            )
            for location_ordinal, location in enumerate(locations):
                _insert(
                    connection,
                    "SourceAssessmentLocations",
                    {"qualification_id": qualification, "ordinal": location_ordinal, **location_fields(location)},
                )
        audit_assessment_run(connection, run, cancelled=cancelled)
        connection.execute(
            "INSERT INTO CurrentSourceAssessments VALUES (?,?) ON CONFLICT(extraction_id) DO UPDATE SET run_id=excluded.run_id",
            (extraction_id, run),
        )
        _check(cancelled)
        connection.execute("RELEASE SAVEPOINT insert_source_assessment")
        return run
    except BaseException:
        connection.execute("ROLLBACK TO SAVEPOINT insert_source_assessment")
        connection.execute("RELEASE SAVEPOINT insert_source_assessment")
        raise


def _run_findings(connection, run, *, rows=None, location_rows=None):
    from parsetrail.core.v2_extraction_storage import SourceFactError, _rows, decode_location

    locations = {}
    for row in (
        location_rows
        if location_rows is not None
        else _rows(
            connection,
            "SELECT l.* FROM SourceAssessmentLocations l JOIN SourceFactQualifications q ON q.qualification_id=l.qualification_id WHERE q.run_id=? ORDER BY l.qualification_id,l.ordinal",
            (run,),
        )
    ):
        group = locations.setdefault(row["qualification_id"], [])
        if row["ordinal"] != len(group):
            raise SourceFactError("source_assessment_location_order")
        group.append(decode_location(row))
    return tuple(
        (
            row["kind"],
            row["ordinal"],
            row["code"],
            row["classification"],
            row["message"],
            row["occurrence_count"],
            tuple(locations.get(row["qualification_id"], ())),
        )
        for row in (
            rows
            if rows is not None
            else _rows(
                connection,
                "SELECT * FROM SourceFactQualifications WHERE run_id=? ORDER BY CASE kind WHEN 'source_quality' THEN 0 ELSE 1 END,ordinal",
                (run,),
            )
        )
    )


def audit_assessment_run(connection, run_id, *, cancelled=None):
    from parsetrail.core.v2_extraction_storage import SourceFactError, _check

    _check(cancelled)
    row = connection.execute(
        "SELECT r.policy_version,r.canonical_version,r.canonical_sha256,e.canonical_sha256 FROM SourceAssessmentRuns r JOIN SourceExtractions e ON e.id=r.extraction_id WHERE r.id=?",
        (run_id,),
    ).fetchone()
    if (
        row is None
        or row[1] != ASSESSMENT_CANONICAL_VERSION
        or _fingerprint(row[3].hex(), row[0], _run_findings(connection, run_id)) != row[2]
    ):
        raise SourceFactError("source_assessment_canonical_mismatch")
    _check(cancelled)


def audit_all_assessments(connection, *, cancelled=None):
    """Audit every historical policy run in four queries, without policy replay."""
    from parsetrail.core.v2_extraction_storage import SourceFactError, _check, _rows

    _check(cancelled)
    runs = _rows(
        connection,
        "SELECT r.*,e.canonical_sha256 AS extraction_sha256 FROM SourceAssessmentRuns r JOIN SourceExtractions e ON e.id=r.extraction_id",
    )
    qualifications, locations = {}, {}
    for row in _rows(
        connection,
        "SELECT * FROM SourceFactQualifications ORDER BY run_id,CASE kind WHEN 'source_quality' THEN 0 ELSE 1 END,ordinal",
    ):
        qualifications.setdefault(row["run_id"], []).append(row)
    for row in _rows(
        connection,
        "SELECT l.*,q.run_id FROM SourceAssessmentLocations l JOIN SourceFactQualifications q ON q.qualification_id=l.qualification_id ORDER BY l.qualification_id,l.ordinal",
    ):
        locations.setdefault(row["run_id"], []).append(row)
    heads = dict(connection.execute("SELECT extraction_id,run_id FROM CurrentSourceAssessments"))
    run_by_id = {row["id"]: row for row in runs}
    if any(
        run_id not in run_by_id or run_by_id[run_id]["extraction_id"] != extraction
        for extraction, run_id in heads.items()
    ):
        raise SourceFactError("source_assessment_head_mismatch")
    for row in runs:
        _check(cancelled)
        findings = _run_findings(
            connection, row["id"], rows=qualifications.pop(row["id"], ()), location_rows=locations.pop(row["id"], ())
        )
        if (
            row["canonical_version"] != ASSESSMENT_CANONICAL_VERSION
            or _fingerprint(row["extraction_sha256"].hex(), row["policy_version"], findings) != row["canonical_sha256"]
        ):
            raise SourceFactError("source_assessment_canonical_mismatch")
    if qualifications or locations or set(heads) != {row["extraction_id"] for row in runs}:
        raise SourceFactError("source_assessment_inventory")
    return frozenset(heads)


def read_source_qualifications(connection, source_sha256=None):
    from parsetrail.core.v2_extraction_storage import _rows, _scope, decode_location

    head, where, parameters = _scope(source_sha256)
    join = (
        " FROM SourceFactQualifications q JOIN SourceAssessmentRuns r ON r.id=q.run_id JOIN CurrentSourceAssessments a ON a.run_id=r.id AND a.extraction_id=r.extraction_id JOIN SourceExtractions e ON e.id=r.extraction_id JOIN Sources s ON s.id=e.source_id"
        + head
    )
    locations = {}
    for row in _rows(
        connection,
        "SELECT l.*"
        + join
        + " JOIN SourceAssessmentLocations l ON l.qualification_id=q.qualification_id"
        + where
        + " ORDER BY l.qualification_id,l.ordinal",
        parameters,
    ):
        locations.setdefault(row["qualification_id"], []).append(decode_location(row))
    return tuple(
        SourceQualificationFacts(
            qualification_id=hashlib.sha256(
                canonical_bytes((row["canonical_sha256"].hex(), row["kind"], row["ordinal"]))
            ).hexdigest(),
            source_sha256=row["source_sha256"].hex(),
            **{
                field: row[field]
                for field in ("kind", "ordinal", "code", "classification", "message", "occurrence_count")
            },
            locations=tuple(locations.get(row["qualification_id"], ())),
        )
        for row in _rows(
            connection,
            "SELECT q.*,s.sha256 AS source_sha256,r.canonical_sha256"
            + join
            + where
            + " ORDER BY s.sha256,q.kind,q.ordinal",
            parameters,
        )
    )
