"""Durable import candidates. Proposals never contribute to posted totals."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

RECIPE_VERSION = "transaction-candidate-v1"


def _error(code):
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _identity(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def candidate_records(evidence):
    """Pure, deterministic import derivation, also used by independent audit.

    Source dates are retained as source dates. An activity/assumed date does not
    acquire permission to post merely because it can be represented in SQL.
    Parent amounts claim the source once; components are supporting proof only.
    """
    payload = evidence.payload
    rows = (
        (row for section in payload.accounts for row in section.rows) if payload.kind == "statement" else payload.rows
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
        if row.row_role != "activity":
            records["SourceCandidateMembership"].append((row.row_id, None, "nonactivity:" + row.row_role))
            continue
        draft_id = _identity(RECIPE_VERSION, evidence.source_sha256, evidence.definition_sha256, row.row_id)
        version_id = _identity(draft_id, "candidate")
        kind = "zero" if row.amount.minor == 0 else "component_activity" if row.components else "activity"
        records["DraftTransactions"].append(
            (draft_id, evidence.source_sha256, row.row_id, RECIPE_VERSION, kind, version_id)
        )
        records["DraftVersions"].append((version_id, draft_id, None, "candidate", "", None))
        records["DraftHeads"].append((draft_id, version_id))
        records["SourceCandidateMembership"].append((row.row_id, draft_id, None))
        if row.amount.minor:
            records["DraftEffects"].append(
                (version_id, 0, "source_movement", None, row.amount.minor, None, row.date.iso, row.date_role)
            )
            records["DraftSourceClaims"].append((version_id, row.row_id, "monetary", row.amount.minor))
            blockers = ["account_unknown", "purpose_unknown", "counter_effect_unknown", "currency_not_declared"]
            if row.components:
                blockers.append("component_interpretation_required")
            if row.date_role != "posting_date" or row.date.provenance != "observed":
                blockers.append("posting_date_authorization_required")
        else:
            records["DraftSourceClaims"].append((version_id, row.row_id, "supporting", None))
            blockers = ["zero_review_required"]
        records["DraftVersionBlockers"].extend((version_id, blocker) for blocker in blockers)
    return records


_SELECTS = {
    "DraftTransactions": "draft_id,source_sha256,row_id,recipe_version,candidate_kind,initial_version_id",
    "DraftVersions": "version_id,draft_id,prior_version_id,action,reason,entry_key",
    "DraftHeads": "draft_id,version_id",
    "DraftEffects": "version_id,effect_ordinal,effect_role,account_id,amount_minor,currency,effective_date,date_role",
    "DraftSourceClaims": "version_id,row_id,claim_role,amount_minor",
    "DraftVersionBlockers": "version_id,code",
    "SourceCandidateMembership": "row_id,draft_id,noncandidate_reason",
}


def insert_import_candidates(connection, evidence):
    for table, rows in candidate_records(evidence).items():
        if rows:
            connection.executemany(
                f"INSERT INTO {table}({_SELECTS[table]}) VALUES ({','.join('?' for _ in rows[0])})", rows
            )
    audit_import_candidates(connection, evidence)


def audit_import_candidates(connection, evidence):
    """Exact inventory, including unsupported/zero/nonactivity occurrences."""
    expected = candidate_records(evidence)
    source = evidence.source_sha256
    actual_drafts = connection.execute(
        f"SELECT {_SELECTS['DraftTransactions']} FROM DraftTransactions WHERE source_sha256=?", (source,)
    ).fetchall()
    if set(actual_drafts) != set(expected["DraftTransactions"]):
        raise _error("draft_candidate_inventory_mismatch")
    memberships = connection.execute(
        "SELECT m.row_id,m.draft_id,m.noncandidate_reason FROM SourceCandidateMembership m "
        "JOIN SourceObservations o ON o.row_id=m.row_id WHERE o.source_sha256=?",
        (source,),
    ).fetchall()
    if set(memberships) != set(expected["SourceCandidateMembership"]):
        raise _error("draft_candidate_inventory_mismatch")
    for table in ("DraftVersions", "DraftEffects", "DraftSourceClaims", "DraftVersionBlockers"):
        columns = ",".join("r." + column for column in _SELECTS[table].split(","))
        actual = connection.execute(
            f"SELECT {columns} FROM {table} r JOIN DraftTransactions d "
            "ON r.version_id=d.initial_version_id WHERE d.source_sha256=?",
            (source,),
        ).fetchall()
        if set(actual) != set(expected[table]):
            raise _error("draft_candidate_inventory_mismatch")
    if connection.execute(
        "SELECT 1 FROM DraftTransactions d LEFT JOIN DraftHeads h USING(draft_id) "
        "LEFT JOIN DraftVersions v ON v.version_id=h.version_id "
        "WHERE d.source_sha256=? AND (v.version_id IS NULL OR v.draft_id<>d.draft_id) LIMIT 1",
        (source,),
    ).fetchone():
        raise _error("draft_head_integrity")


class _InitialCandidateAuditSnapshot:
    """Read each immutable initial-candidate inventory once per complete audit."""

    def __init__(self, connection, source_ids, *, cancelled=None):
        from parsetrail.core.v2_transactions import snapshot_generation

        self.connection = connection
        self.cancelled = cancelled
        self.generation = snapshot_generation(connection)
        self.changes = connection.total_changes
        self.closed = False
        self.source_ids = frozenset(source_ids)
        self.remaining = set(source_ids)
        self.records = {}
        self.bad_heads = set()
        try:
            self.check()
            self.collect(
                "DraftTransactions",
                "SELECT source_sha256," + _SELECTS["DraftTransactions"] + " FROM DraftTransactions",
            )
            # LEFT JOIN retains malformed ownership for explicit rejection;
            # initial rows are never inferred from the facts being audited.
            self.collect(
                "SourceCandidateMembership",
                "SELECT o.source_sha256,m.row_id,m.draft_id,m.noncandidate_reason "
                "FROM SourceCandidateMembership m LEFT JOIN SourceObservations o ON o.row_id=m.row_id",
            )
            for table in ("DraftVersions", "DraftEffects", "DraftSourceClaims", "DraftVersionBlockers"):
                columns = ",".join("r." + column for column in _SELECTS[table].split(","))
                self.collect(
                    table,
                    f"SELECT d.source_sha256,{columns} FROM {table} r JOIN DraftTransactions d "
                    "ON r.version_id=d.initial_version_id",
                )
            for (source,) in self.rows(
                "SELECT d.source_sha256 FROM DraftTransactions d LEFT JOIN DraftHeads h USING(draft_id) "
                "LEFT JOIN DraftVersions v ON v.version_id=h.version_id "
                "WHERE v.version_id IS NULL OR v.draft_id<>d.draft_id"
            ):
                if source not in self.source_ids:
                    raise _error("draft_candidate_inventory_mismatch")
                self.bad_heads.add(source)
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        from parsetrail.core.v2_transactions import snapshot_generation

        if (
            self.closed
            or self.generation is None
            or not self.connection.in_transaction
            or self.connection.total_changes != self.changes
            or snapshot_generation(self.connection) is not self.generation
        ):
            raise _error("draft_audit_snapshot_changed")
        if self.cancelled is not None and self.cancelled():
            raise _error("profile_audit_cancelled")

    def rows(self, sql):
        self.check()
        cursor = self.connection.execute(sql)
        while True:
            self.check()
            batch = cursor.fetchmany(2048)
            if not batch:
                return
            yield from batch

    def collect(self, table, sql):
        grouped = self.records[table] = {}
        for source, *row in self.rows(sql):
            if source not in self.source_ids:
                raise _error("draft_candidate_inventory_mismatch")
            grouped.setdefault(source, []).append(tuple(row))

    def audit_verified(self, evidence):
        self.check()
        source = evidence.source_sha256
        if source not in self.remaining:
            raise _error("draft_candidate_inventory_mismatch")
        expected = candidate_records(evidence)
        for table, grouped in self.records.items():
            self.check()
            if set(grouped.pop(source, ())) != set(expected[table]):
                raise _error("draft_candidate_inventory_mismatch")
        if source in self.bad_heads:
            raise _error("draft_head_integrity")
        self.remaining.remove(source)

    def finish(self):
        self.check()
        if self.remaining or self.bad_heads or any(self.records.values()):
            raise _error("draft_candidate_inventory_mismatch")

    def close(self):
        self.closed = True
        self.records.clear()
        self.bad_heads.clear()
        self.remaining.clear()
        self.source_ids = frozenset()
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
    """Bounded-query current SQL DTOs; never read retained evidence."""
    where, args = ("", ()) if source_sha256 is None else (" WHERE d.source_sha256=?", (source_sha256,))
    rows = connection.execute(
        "SELECT d.draft_id,d.source_sha256,d.row_id,d.candidate_kind,h.version_id,v.action,COALESCE(c.amount_minor,0) "
        "FROM DraftTransactions d JOIN DraftHeads h USING(draft_id) JOIN DraftVersions v ON v.version_id=h.version_id "
        "LEFT JOIN CurrentSourceConsumption c ON c.row_id=d.row_id" + where + " ORDER BY d.row_id",
        args,
    ).fetchall()
    blockers = {}
    for version, code in connection.execute(
        "SELECT b.version_id,b.code FROM DraftVersionBlockers b JOIN DraftHeads h ON h.version_id=b.version_id "
        "JOIN DraftTransactions d ON d.draft_id=h.draft_id" + where + " ORDER BY b.code",
        args,
    ):
        blockers.setdefault(version, []).append(code)
    return tuple(DraftCandidate(*row, tuple(blockers.get(row[4], ()))) for row in rows)
