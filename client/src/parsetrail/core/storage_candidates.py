"""Extraction-qualified immutable import candidates and semantic inventory audit.

Candidates preserve pending work; their existence is never posting authority.
Import recipes are versioned separately from extraction and current readiness.
Generic readiness is queried from current facts rather than copied per version.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from parsetrail.core.evidence_reference import ExtractionNodeRef, encode_source_allocation
from parsetrail.core.extraction_canonical import extraction_fingerprint
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.storage_ids import digest_bytes, observation_ids

RECIPE_VERSION = "transaction-candidate-v2"


class CandidateStorageError(ValueError):
    """Invalid, incomplete, or changed immutable import candidate inventory."""


def _identity(*values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _validated(evidence):
    try:
        return SourceEvidence.model_validate_json(evidence.model_dump_json(warnings=False))
    except (AttributeError, TypeError, ValueError):
        raise CandidateStorageError("invalid_source_evidence") from None


def candidate_records(evidence):
    """Derive portable expected facts independently of stored local IDs."""
    evidence = _validated(evidence)
    fingerprint = extraction_fingerprint(evidence).hex()
    return _candidate_records(evidence, fingerprint)


def _candidate_records(evidence, fingerprint):
    """Derive from an already validated immutable extraction and its fingerprint."""
    rows = (
        (row for section in evidence.payload.accounts for row in section.rows)
        if evidence.payload.kind == "statement"
        else evidence.payload.rows
    )
    records = {
        name: []
        for name in (
            "DraftTransactions",
            "DraftVersions",
            "DraftHeads",
            "DraftEffects",
            "DraftSourceClaims",
            "DraftVersionBlockers",
            "SourceCandidateMembership",
        )
    }
    for row in rows:
        reference = encode_source_allocation(ExtractionNodeRef(evidence.source_sha256, fingerprint, row.row_id))
        if row.row_role != "activity":
            records["SourceCandidateMembership"].append((reference, None, "nonactivity:" + row.row_role))
            continue
        draft = _identity(RECIPE_VERSION, evidence.source_sha256, fingerprint, evidence.definition_sha256, row.row_id)
        version = "candidate:v2:" + _identity(draft, "candidate")
        kind = "zero" if row.amount.minor == 0 else "component_activity" if row.components else "activity"
        records["DraftTransactions"].append((draft, reference, RECIPE_VERSION, kind))
        records["DraftVersions"].append((version, draft, 0, None, "candidate", "", None))
        records["DraftHeads"].append((draft, version))
        records["SourceCandidateMembership"].append((reference, draft, None))
        if row.amount.minor:
            records["DraftEffects"].append(
                (version, 0, "source_movement", None, row.amount.minor, None, row.date.iso, row.date_role)
            )
            records["DraftSourceClaims"].append((version, reference, "monetary", row.amount.minor))
        else:
            records["DraftSourceClaims"].append((version, reference, "supporting", None))
    return records


def insert_import_candidates(connection: sqlite3.Connection, evidence) -> None:
    if not connection.in_transaction:
        raise CandidateStorageError("candidate_write_requires_transaction")
    records = candidate_records(evidence)
    fingerprint = extraction_fingerprint(evidence)
    extraction = connection.execute(
        "SELECT x.id FROM SourceExtractions x JOIN Sources s ON s.id=x.source_id "
        "JOIN CurrentExtractions c ON c.source_id=s.id AND c.extraction_id=x.id "
        "WHERE s.sha256=? AND x.canonical_sha256=?",
        (digest_bytes(evidence.source_sha256), fingerprint),
    ).fetchone()
    if extraction is None:
        raise CandidateStorageError("candidate_extraction_missing")
    from parsetrail.core.evidence_reference import decode_source_allocation

    references = {row: decode_source_allocation(row) for row, _draft, _reason in records["SourceCandidateMembership"]}
    local = observation_ids(connection, references.values())
    rows = {key: local[reference] for key, reference in references.items()}
    connection.executemany(
        "INSERT INTO DraftTransactions(key,row_id,extraction_id,recipe_version,candidate_kind) VALUES (?,?,?,?,?)",
        (
            (digest_bytes(key), rows[row], extraction[0], recipe, kind)
            for key, row, recipe, kind in records["DraftTransactions"]
        ),
    )
    drafts = {
        key.hex(): identifier
        for key, identifier in connection.execute(
            "SELECT key,draft_id FROM DraftTransactions WHERE extraction_id=?", extraction
        )
    }
    connection.executemany(
        "INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason,entry_id) VALUES (?,?,?,?,?,?,?)",
        (
            (key, drafts[draft], ordinal, prior, action, reason, entry)
            for key, draft, ordinal, prior, action, reason, entry in records["DraftVersions"]
        ),
    )
    versions = dict(
        connection.execute(
            "SELECT v.key,v.version_id FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id WHERE d.extraction_id=? AND v.version_ordinal=0",
            extraction,
        )
    )
    connection.executemany(
        "INSERT INTO DraftHeads VALUES (?,?)",
        ((drafts[draft], versions[version]) for draft, version in records["DraftHeads"]),
    )
    connection.executemany(
        "INSERT INTO DraftEffects VALUES (?,?,?,?,?,?,?,?)",
        ((versions[version], *rest) for version, *rest in records["DraftEffects"]),
    )
    connection.executemany(
        "INSERT INTO DraftSourceClaims VALUES (?,?,?,?)",
        ((versions[version], rows[row], role, amount) for version, row, role, amount in records["DraftSourceClaims"]),
    )
    connection.executemany(
        "INSERT INTO SourceCandidateMembership VALUES (?,?,?)",
        (
            (rows[row], drafts[draft] if draft else None, reason)
            for row, draft, reason in records["SourceCandidateMembership"]
        ),
    )
    audit_import_candidates(connection, evidence)


_REF = "'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id))"
_BASE = (
    " JOIN SourceObservations o ON o.row_id=d.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
    "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
)
_QUERIES = {
    "DraftTransactions": "SELECT s.sha256,lower(hex(d.key)),"
    + _REF
    + ",d.recipe_version,d.candidate_kind FROM DraftTransactions d"
    + _BASE,
    "DraftVersions": "SELECT s.sha256,v.key,lower(hex(d.key)),v.version_ordinal,p.key,v.action,v.reason,j.key "
    "FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id"
    + _BASE
    + "LEFT JOIN DraftVersions p ON p.version_id=v.prior_version_id LEFT JOIN JournalEntries j ON j.entry_id=v.entry_id WHERE v.version_ordinal=0",
    "DraftEffects": "SELECT s.sha256,v.key,f.effect_ordinal,f.effect_role,a.key,f.amount_minor,f.currency,f.effective_date,f.date_role "
    "FROM DraftEffects f JOIN DraftVersions v ON v.version_id=f.version_id JOIN DraftTransactions d ON d.draft_id=v.draft_id"
    + _BASE
    + "LEFT JOIN Accounts a ON a.id=f.account_id WHERE v.version_ordinal=0",
    "DraftSourceClaims": "SELECT s.sha256,v.key,'source:v1:'||lower(hex(cs.sha256))||':'||lower(hex(cx.canonical_sha256))||':'||lower(hex(cn.logical_id)),f.claim_role,f.amount_minor FROM DraftSourceClaims f "
    "JOIN DraftVersions v ON v.version_id=f.version_id JOIN DraftTransactions d ON d.draft_id=v.draft_id"
    + _BASE
    + " JOIN SourceObservations claimed ON claimed.row_id=f.row_id JOIN SourceFactNodes cn ON cn.node_id=claimed.row_id "
    "JOIN SourceExtractions cx ON cx.id=claimed.extraction_id JOIN Sources cs ON cs.id=cx.source_id WHERE v.version_ordinal=0",
    "DraftVersionBlockers": "SELECT s.sha256,v.key,b.code FROM DraftVersionBlockers b JOIN DraftVersions v ON v.version_id=b.version_id "
    "JOIN DraftTransactions d ON d.draft_id=v.draft_id" + _BASE + " WHERE v.version_ordinal=0",
    "SourceCandidateMembership": "SELECT s.sha256,"
    + _REF
    + ",lower(hex(d.key)),m.noncandidate_reason FROM SourceCandidateMembership m "
    "JOIN SourceObservations o ON o.row_id=m.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
    "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
    "LEFT JOIN DraftTransactions d ON d.draft_id=m.draft_id",
}


def _collect(connection, source=None, *, check=None):
    result = {}
    for table, sql in _QUERIES.items():
        if check is not None:
            check()
        if source is not None:
            sql += (" AND " if " WHERE " in sql else " WHERE ") + "s.sha256=?"
        records = {}
        cursor = connection.execute(sql, () if source is None else (digest_bytes(source),))
        while True:
            if check is not None:
                check()
            batch = cursor.fetchmany(2048)
            if not batch:
                break
            for source_hash, *row in batch:
                # SQLite hex(NULL) is ''; preserve the semantic absence explicitly.
                if table == "SourceCandidateMembership" and row[1] == "":
                    row[1] = None
                records.setdefault(source_hash.hex(), []).append(tuple(row))
        result[table] = records
    return result


def _head_errors(connection, source=None):
    sql = (
        "SELECT s.sha256 FROM DraftTransactions d JOIN SourceExtractions x ON x.id=d.extraction_id "
        "JOIN Sources s ON s.id=x.source_id LEFT JOIN DraftHeads h ON h.draft_id=d.draft_id "
        "LEFT JOIN DraftVersions v ON v.version_id=h.version_id "
        "WHERE (v.version_id IS NULL OR v.draft_id<>d.draft_id)"
    )
    if source is not None:
        sql += " AND s.sha256=?"
    return {row[0].hex() for row in connection.execute(sql, () if source is None else (digest_bytes(source),))}


def audit_import_candidates(connection, evidence):
    expected = candidate_records(evidence)
    source = evidence.source_sha256
    actual = _collect(connection, source)
    for table, groups in actual.items():
        if set(groups.get(source, ())) != set(expected[table]):
            raise CandidateStorageError("draft_candidate_inventory_mismatch")
    if _head_errors(connection, source):
        raise CandidateStorageError("draft_head_integrity")


class _InitialCandidateAuditSnapshot:
    """Bounded-query initial inventory owned only by one complete audit snapshot."""

    def __init__(self, connection, source_ids, *, cancelled=None, verified_sources=None):
        from parsetrail.core.transactions import snapshot_generation

        self.connection, self.cancelled = connection, cancelled
        self.generation, self.changes = snapshot_generation(connection), connection.total_changes
        self.closed = False
        self.source_ids = frozenset(source_ids)
        self.remaining = set(source_ids)
        self.records = {}
        self.bad_heads = set()
        self.verified_sources = verified_sources
        try:
            self.check()
            if verified_sources is not None:
                from parsetrail.core.extraction_storage import _SourceFactAuditSnapshot

                if (
                    type(verified_sources) is not _SourceFactAuditSnapshot
                    or verified_sources.connection is not connection
                    or verified_sources.source_ids != self.source_ids
                ):
                    raise CandidateStorageError("draft_audit_snapshot_changed")
                verified_sources.check()
            self.records = _collect(connection, check=self.check)
            self.bad_heads = _head_errors(connection)
            if (
                any(set(groups) - self.source_ids for groups in self.records.values())
                or self.bad_heads - self.source_ids
            ):
                raise CandidateStorageError("draft_candidate_inventory_mismatch")
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        from parsetrail.core.transactions import snapshot_generation

        if (
            self.closed
            or self.generation is None
            or not self.connection.in_transaction
            or self.connection.total_changes != self.changes
            or snapshot_generation(self.connection) is not self.generation
        ):
            raise CandidateStorageError("draft_audit_snapshot_changed")
        if self.cancelled is not None and self.cancelled():
            raise CandidateStorageError("profile_audit_cancelled")

    def audit_verified(self, evidence):
        self.check()
        source = evidence.source_sha256
        if source not in self.remaining:
            raise CandidateStorageError("draft_candidate_inventory_mismatch")
        if self.verified_sources is None:
            expected = candidate_records(evidence)
        else:
            expected = _candidate_records(evidence, self.verified_sources._verified_fingerprint(evidence).hex())
        for table, groups in self.records.items():
            self.check()
            if set(groups.pop(source, ())) != set(expected[table]):
                raise CandidateStorageError("draft_candidate_inventory_mismatch")
        if source in self.bad_heads:
            raise CandidateStorageError("draft_head_integrity")
        self.remaining.remove(source)

    def finish(self):
        self.check()
        if self.remaining or self.bad_heads or any(self.records.values()):
            raise CandidateStorageError("draft_candidate_inventory_mismatch")

    def close(self):
        self.closed = True
        self.records.clear()
        self.bad_heads.clear()
        self.remaining.clear()
        self.source_ids = frozenset()
        self.verified_sources = None
        self.connection = self.cancelled = None


@dataclass(frozen=True)
class DraftCandidate:
    draft_id: str
    source_sha256: str
    row_id: str
    candidate_kind: str
    version_id: str
    action: str
    active_consumed_minor: int
    blockers: tuple[str, ...]


def read_draft_candidates(connection, source_sha256=None):
    """Current requirements summary; posting authority stays with shared preflight.

    Source-date consent, purpose/category compatibility, overlap and consumption
    completeness are evaluated by the ordinary/specialist preview that owns the
    proposed action. This summary deliberately does not invent those decisions.
    """
    if not connection.in_transaction:
        raise CandidateStorageError("candidate_read_requires_snapshot")
    where, args = ("", ()) if source_sha256 is None else (" WHERE s.sha256=?", (digest_bytes(source_sha256),))
    records = connection.execute(
        "SELECT lower(hex(d.key)),lower(hex(s.sha256))," + _REF + ",d.candidate_kind,v.key,v.action,"
        "COALESCE(c.amount_minor,0),COALESCE(r.ledger_account_id,b.ledger_account_id,"
        "CASE WHEN o.source_account IS NULL THEN f.ledger_account_id END),"
        "EXISTS(SELECT 1 FROM SourceObservationComponents p WHERE p.row_id=o.row_id),v.version_id "
        "FROM DraftTransactions d JOIN DraftHeads h ON h.draft_id=d.draft_id "
        "JOIN DraftVersions v ON v.version_id=h.version_id"
        + _BASE
        + "JOIN CurrentExtractions head ON head.source_id=s.id AND head.extraction_id=x.id "
        "LEFT JOIN CurrentSourceConsumption c ON c.row_id=o.row_id "
        "LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
        "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account "
        "AND b.source_identity_form=o.source_account_form "
        "LEFT JOIN FileAccountAssertions f ON f.extraction_id=x.id"
        + where
        + " ORDER BY s.sha256,o.section_id,o.ordinal",
        args,
    ).fetchall()
    saved = {}
    for version, code in connection.execute(
        "SELECT b.version_id,b.code FROM DraftVersionBlockers b JOIN DraftHeads h ON h.version_id=b.version_id "
        "JOIN DraftTransactions d ON d.draft_id=h.draft_id JOIN SourceExtractions x ON x.id=d.extraction_id "
        "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions head ON head.source_id=s.id AND head.extraction_id=x.id"
        + where
        + " ORDER BY b.code",
        args,
    ):
        saved.setdefault(version, []).append(code)
    result = []
    acknowledged = {
        row[0]
        for row in connection.execute(
            "SELECT " + _REF + " FROM LoanNoticeReviews r JOIN SourceObservations o ON o.row_id=r.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions current ON current.extraction_id=x.id "
            "WHERE r.action='reviewed' AND NOT EXISTS "
            "(SELECT 1 FROM LoanNoticeReviews later WHERE later.prior_revision_id=r.revision_id)"
        )
    }
    for draft, source, row, kind, version, action, consumed, account, components, local_version in records:
        requirements = set(saved.get(local_version, ()))
        if action not in {"posted", "zero_reviewed"} and row not in acknowledged:
            requirements.add("zero_review_required" if kind == "zero" else "interpretation_required")
            if components and kind != "zero":
                requirements.add("component_interpretation_required")
            if account is None:
                requirements.add("account_unknown")
        result.append(DraftCandidate(draft, source, row, kind, version, action, consumed, tuple(sorted(requirements))))
    return tuple(result)
