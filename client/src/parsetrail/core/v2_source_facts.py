"""Complete immutable relational source facts for the current evidence format.

Admission and explicit audit may inspect an envelope. Ordinary readers below use
only typed SQL facts; they never access EvidenceSnapshots.content or construct a
SourceEvidence. These facts do not authorize a ledger posting.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from parsetrail.core.source_evidence import (
    DateValue,
    MoneyValue,
    SourceEvidence,
    SourceLocation,
    StatementPayload,
    TextValue,
)


class SourceFactError(ValueError):
    """Redacted admission/audit failure, without source contents."""


# One declaration produces DDL and the exact metadata checked by the profile.
TABLES: dict[str, tuple] = {}
FOREIGN_KEYS: dict[str, tuple] = {}
_DDL: list[str] = []


def _table(name, columns, references=(), checks=()):
    TABLES[name] = tuple(columns)
    primary = sorted((column[3], column[0]) for column in columns if column[3])
    definitions = []
    emitted_references = []
    for column, datatype, required, rank in columns:
        definition = f"{column} {datatype}"
        if required:
            definition += " NOT NULL"
        if rank and len(primary) == 1:
            definition += " PRIMARY KEY"
        for local, target, remote in references:
            if local == column:
                definition += f" REFERENCES {target}({remote})"
                emitted_references.append((local, target, remote))
        definitions.append(definition)
    if len(primary) > 1:
        definitions.append("PRIMARY KEY (" + ",".join(column for _, column in primary) + ")")
    definitions.extend(f"CHECK ({check})" for check in checks)
    FOREIGN_KEYS[name] = tuple(reversed(emitted_references))
    _DDL.append(f"CREATE TABLE {name} (" + ",".join(definitions) + ");")


def _value_columns(prefix, kind, *, optional=False):
    result = []
    if optional:
        result.append((prefix + "_present", "INTEGER", 1, 0))
    field, datatype = {"money": ("minor", "INTEGER"), "date": ("iso", "TEXT"), "text": ("text", "TEXT")}[kind]
    result.extend(
        (
            (prefix + "_raw", "TEXT", 0, 0),
            (prefix + "_" + field, datatype, 0, 0),
            (prefix + "_provenance", "TEXT", int(not optional), 0),
        )
    )
    return tuple(result)


_SOURCE_REF = ("source_sha256", "SourceFacts", "source_sha256")
_table(
    "SourceFacts",
    (
        ("source_sha256", "TEXT", 0, 1),
        ("definition_sha256", "TEXT", 1, 0),
        ("evidence_sha256", "TEXT", 1, 0),
        ("schema_version", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("suffix", "TEXT", 1, 0),
        ("parser_id", "TEXT", 1, 0),
        ("definition_revision", "TEXT", 1, 0),
        ("engine_version", "TEXT", 1, 0),
        ("extractor_version", "TEXT", 1, 0),
        ("currency", "TEXT", 0, 0),
        ("capture_verified", "INTEGER", 0, 0),
        ("independent_balance_verified", "INTEGER", 0, 0),
        ("coverage_verified", "INTEGER", 0, 0),
    )
    + _value_columns("start", "date")
    + _value_columns("end", "date"),
    (
        ("source_sha256", "Sources", "sha256"),
        ("definition_sha256", "Definitions", "sha256"),
        ("source_sha256", "EvidenceSnapshots", "source_sha256"),
    ),
    ("schema_version=3", "kind IN ('statement','activity_export')", "currency IS NULL"),
)
_table(
    "SourceFactNodes",
    (("node_id", "TEXT", 0, 1), ("source_sha256", "TEXT", 1, 0), ("kind", "TEXT", 1, 0)),
    (_SOURCE_REF,),
)
_table(
    "SourceSections",
    (
        ("section_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("source_identity", "TEXT", 0, 0),
        ("source_identity_form", "TEXT", 0, 0),
        ("balance_scope", "TEXT", 0, 0),
    )
    + _value_columns("opening", "money", optional=True)
    + _value_columns("closing", "money", optional=True),
    (_SOURCE_REF, ("section_id", "SourceFactNodes", "node_id")),
)
_table(
    "SourceObservations",
    (
        ("row_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("source_account", "TEXT", 0, 0),
        ("source_account_form", "TEXT", 0, 0),
        ("row_role", "TEXT", 1, 0),
        ("date_role", "TEXT", 1, 0),
        ("observed_date", "TEXT", 1, 0),
        ("amount_minor", "INTEGER", 1, 0),
        ("section_id", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("occurrence", "INTEGER", 1, 0),
        ("currency", "TEXT", 0, 0),
        ("date_raw", "TEXT", 0, 0),
        ("date_provenance", "TEXT", 1, 0),
        ("amount_raw", "TEXT", 0, 0),
        ("amount_provenance", "TEXT", 1, 0),
    )
    + _value_columns("transaction_date", "date", optional=True)
    + _value_columns("posting_date_guess", "date", optional=True)
    + _value_columns("description", "text")
    + _value_columns("running_balance", "money", optional=True),
    (_SOURCE_REF, ("row_id", "SourceFactNodes", "node_id"), ("section_id", "SourceSections", "section_id")),
    ("currency IS NULL",),
)
_table(
    "SourceObservationComponents",
    (
        ("component_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("row_id", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("role", "TEXT", 1, 0),
    )
    + _value_columns("amount", "money"),
    (_SOURCE_REF, ("component_id", "SourceFactNodes", "node_id"), ("row_id", "SourceObservations", "row_id")),
)
_table(
    "SourceObservationFragments",
    (
        ("fragment_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("row_id", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("channel", "TEXT", 1, 0),
    ),
    (_SOURCE_REF, ("fragment_id", "SourceFactNodes", "node_id"), ("row_id", "SourceObservations", "row_id")),
)
_table(
    "SourceDispositions",
    (
        ("disposition_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("code", "TEXT", 1, 0),
    ),
    (_SOURCE_REF, ("disposition_id", "SourceFactNodes", "node_id")),
)
_table(
    "SourceFactRawFields",
    (
        ("node_id", "TEXT", 1, 1),
        ("ordinal", "INTEGER", 1, 2),
        ("source_sha256", "TEXT", 1, 0),
        ("raw_value", "TEXT", 1, 0),
    ),
    (_SOURCE_REF, ("node_id", "SourceFactNodes", "node_id")),
)
_table(
    "SourceFactQualifications",
    (
        ("qualification_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("code", "TEXT", 1, 0),
        ("classification", "TEXT", 0, 0),
        ("message", "TEXT", 0, 0),
        ("occurrence_count", "INTEGER", 0, 0),
    ),
    (_SOURCE_REF, ("qualification_id", "SourceFactNodes", "node_id")),
)
_table(
    "SourceFactLocations",
    (
        ("node_id", "TEXT", 1, 1),
        ("field_name", "TEXT", 1, 2),
        ("ordinal", "INTEGER", 1, 3),
        ("source_sha256", "TEXT", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("page", "INTEGER", 0, 0),
        ("line", "INTEGER", 0, 0),
        ("end_line", "INTEGER", 0, 0),
        ("row", "INTEGER", 0, 0),
        ("column", "INTEGER", 0, 0),
        ("sheet", "TEXT", 0, 0),
        ("start", "INTEGER", 0, 0),
        ("end", "INTEGER", 0, 0),
        ("location_ordinal", "INTEGER", 0, 0),
        ("x0", "REAL", 0, 0),
        ("y0", "REAL", 0, 0),
        ("x1", "REAL", 0, 0),
        ("y1", "REAL", 0, 0),
        ("sha256", "TEXT", 0, 0),
        ("fingerprint_version", "TEXT", 0, 0),
    ),
    (_SOURCE_REF, ("node_id", "SourceFactNodes", "node_id")),
)
_INDEXES = (
    "CREATE UNIQUE INDEX source_section_order ON SourceSections(source_sha256,ordinal);",
    "CREATE UNIQUE INDEX source_observation_order ON SourceObservations(section_id,ordinal);",
    "CREATE INDEX source_observation_source ON SourceObservations(source_sha256,row_id);",
    "CREATE INDEX source_observation_date ON SourceObservations(observed_date,row_id);",
    "CREATE INDEX source_component_row ON SourceObservationComponents(row_id,ordinal);",
    "CREATE INDEX source_fragment_row ON SourceObservationFragments(row_id,ordinal);",
    "CREATE INDEX source_disposition_source ON SourceDispositions(source_sha256,ordinal);",
    "CREATE INDEX source_location_source ON SourceFactLocations(source_sha256,node_id);",
    "CREATE INDEX source_node_source ON SourceFactNodes(source_sha256,node_id);",
    "CREATE INDEX source_raw_source ON SourceFactRawFields(source_sha256,node_id);",
    "CREATE INDEX source_qualification_source ON SourceFactQualifications(source_sha256,kind,ordinal);",
)
SQL = "\n".join((*_DDL, *_INDEXES))
OBJECTS = {table: ddl.removesuffix(";") for table, ddl in zip(TABLES, _DDL, strict=True)}
OBJECTS.update({ddl.split("INDEX ", 1)[1].split(" ", 1)[0]: ddl.removesuffix(";") for ddl in _INDEXES})


def _id(source, path):
    return hashlib.sha256(f"source-fact-v1:{source}:{path}".encode()).hexdigest()


def _projection(evidence, suffix):
    """Finite, complete envelope-to-relational projection used only at admission/audit."""
    source = evidence.source_sha256
    records = {table: [] for table in TABLES}

    def add(table, values):
        records[table].append(tuple(values.get(column) for column, *_ in TABLES[table]))

    def node(identifier, kind):
        add("SourceFactNodes", {"node_id": identifier, "source_sha256": source, "kind": kind})

    def locations(identifier, field, values):
        for ordinal, location in enumerate(values):
            fields = location.model_dump()
            if "ordinal" in fields:
                fields["location_ordinal"] = fields.pop("ordinal")
            region = fields.pop("region", None)
            if region is not None:
                fields.update(zip(("x0", "y0", "x1", "y1"), region, strict=True))
            add(
                "SourceFactLocations",
                fields | {"node_id": identifier, "field_name": field, "ordinal": ordinal, "source_sha256": source},
            )

    def value(fields, identifier, name, item, kind, optional=False):
        if optional:
            fields[name + "_present"] = int(item is not None)
        if item is None:
            return
        fields[name + "_raw"] = item.raw
        fields[name + "_provenance"] = item.provenance
        key = {"money": "minor", "date": "iso", "text": "text"}[kind]
        fields[name + "_" + key] = getattr(item, key)
        locations(identifier, name, item.locations)

    def raw_fields(identifier, values):
        for ordinal, raw in enumerate(values):
            add(
                "SourceFactRawFields",
                {"node_id": identifier, "ordinal": ordinal, "source_sha256": source, "raw_value": raw},
            )

    payload = evidence.payload
    statement = isinstance(payload, StatementPayload)
    header_id = _id(source, "header")
    node(header_id, "source")
    header = {
        "source_sha256": source,
        "definition_sha256": evidence.definition_sha256,
        "evidence_sha256": hashlib.sha256(evidence.model_dump_json().encode()).hexdigest(),
        "schema_version": evidence.schema_version,
        "kind": payload.kind,
        "suffix": suffix,
        "parser_id": evidence.parser_id,
        "definition_revision": evidence.definition_revision,
        "engine_version": evidence.engine_version,
        "extractor_version": evidence.extractor_version,
        "currency": None,
        "capture_verified": int(payload.capture_verified) if statement else None,
        "independent_balance_verified": int(payload.independent_balance_verified) if statement else None,
        "coverage_verified": None if statement else int(payload.coverage_verified),
    }
    value(header, header_id, "start", payload.start if statement else payload.activity_start, "date")
    value(header, header_id, "end", payload.end if statement else payload.activity_end, "date")
    add("SourceFacts", header)
    # An activity export has an explicit unscoped section, even when empty. It
    # does not gain an invented account identity or a statement balance scope.
    sections = payload.accounts if statement else (None,)
    for ordinal, section in enumerate(sections):
        section_id = _id(source, f"section:{ordinal}")
        node(section_id, "section")
        fields = {
            "section_id": section_id,
            "source_sha256": source,
            "ordinal": ordinal,
            "kind": "statement_account" if statement else "activity_export",
            "source_identity": section.source_identity if section else None,
            "source_identity_form": section.source_identity_form if section else None,
            "balance_scope": section.balance_scope if section else None,
        }
        value(fields, section_id, "opening", section.opening if section else None, "money", True)
        value(fields, section_id, "closing", section.closing if section else None, "money", True)
        if section:
            locations(section_id, "identity", section.identity_locations)
        add("SourceSections", fields)
        for row_ordinal, row in enumerate(section.rows if section else payload.rows):
            node(row.row_id, "observation")
            fields = {
                "row_id": row.row_id,
                "source_sha256": source,
                "source_account": row.source_account,
                "source_account_form": row.source_account_form,
                "row_role": row.row_role,
                "date_role": row.date_role,
                "observed_date": row.date.iso,
                "amount_minor": row.amount.minor,
                "section_id": section_id,
                "ordinal": row_ordinal,
                "occurrence": row.occurrence,
                "currency": None,
                "date_raw": row.date.raw,
                "date_provenance": row.date.provenance,
                "amount_raw": row.amount.raw,
                "amount_provenance": row.amount.provenance,
            }
            locations(row.row_id, "date", row.date.locations)
            locations(row.row_id, "amount", row.amount.locations)
            value(fields, row.row_id, "transaction_date", row.transaction_date, "date", True)
            value(fields, row.row_id, "posting_date_guess", row.posting_date_guess, "date", True)
            value(fields, row.row_id, "description", row.description, "text")
            value(fields, row.row_id, "running_balance", row.running_balance, "money", True)
            add("SourceObservations", fields)
            for component_ordinal, component in enumerate(row.components):
                identifier = _id(source, f"row:{row.row_id}:component:{component_ordinal}")
                node(identifier, "component")
                fields = {
                    "component_id": identifier,
                    "source_sha256": source,
                    "row_id": row.row_id,
                    "ordinal": component_ordinal,
                    "role": component.role,
                }
                value(fields, identifier, "amount", component.amount, "money")
                add("SourceObservationComponents", fields)
            for fragment_ordinal, fragment in enumerate(row.fragments):
                identifier = _id(source, f"row:{row.row_id}:fragment:{fragment_ordinal}")
                node(identifier, "fragment")
                add(
                    "SourceObservationFragments",
                    {
                        "fragment_id": identifier,
                        "source_sha256": source,
                        "row_id": row.row_id,
                        "ordinal": fragment_ordinal,
                        "channel": fragment.channel,
                    },
                )
                locations(identifier, "location", (fragment.location,))
                raw_fields(identifier, fragment.raw_values)
    for ordinal, disposition in enumerate(payload.dispositions):
        identifier = _id(source, f"disposition:{ordinal}")
        node(identifier, "disposition")
        add(
            "SourceDispositions",
            {"disposition_id": identifier, "source_sha256": source, "ordinal": ordinal, "code": disposition.code},
        )
        locations(identifier, "location", (disposition.location,))
        locations(identifier, "supporting", disposition.supporting_locations)
        raw_fields(identifier, disposition.raw_values)
    # Preserve the current conservative policy at admission. Normal consumers
    # query these records rather than rerunning source-graph policy helpers.
    from parsetrail.core.v2_source_quality import source_quality_findings
    from parsetrail.core.v2_statement_summary_review import summary_shape_blockers

    for ordinal, finding in enumerate(source_quality_findings(evidence)):
        identifier = _id(source, f"quality:{ordinal}")
        node(identifier, "qualification")
        add(
            "SourceFactQualifications",
            {
                "qualification_id": identifier,
                "source_sha256": source,
                "kind": "source_quality",
                "ordinal": ordinal,
                "code": finding.code,
                "classification": finding.classification,
                "message": finding.message,
                "occurrence_count": finding.occurrence_count,
            },
        )
        locations(identifier, "locations", finding.locations)
    for ordinal, code in enumerate(summary_shape_blockers(evidence)):
        identifier = _id(source, f"summary_shape:{ordinal}")
        node(identifier, "qualification")
        add(
            "SourceFactQualifications",
            {
                "qualification_id": identifier,
                "source_sha256": source,
                "kind": "summary_shape",
                "ordinal": ordinal,
                "code": code,
            },
        )
    return records


def _validated(evidence):
    try:
        return SourceEvidence.model_validate_json(evidence.model_dump_json(warnings=False))
    except (AttributeError, TypeError, ValueError, ValidationError):
        raise SourceFactError("invalid_source_evidence") from None


def insert_source_facts(connection: sqlite3.Connection, evidence: SourceEvidence, suffix: str) -> None:
    """Write and audit facts under a savepoint; never commit a caller transaction."""
    if suffix not in {".pdf", ".csv", ".xlsx"}:
        raise SourceFactError("invalid_source_suffix")
    evidence = _validated(evidence)
    records = _projection(evidence, suffix)
    connection.execute("SAVEPOINT insert_source_facts")
    try:
        # Header precedes its nodes; the rest follow dependency order in TABLES.
        for table, rows in records.items():
            columns = ",".join(column for column, *_ in TABLES[table])
            placeholders = ",".join("?" for _ in TABLES[table])
            connection.executemany(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", rows)
        audit_source_facts(connection, evidence)
        connection.execute("RELEASE SAVEPOINT insert_source_facts")
    except BaseException:
        connection.execute("ROLLBACK TO SAVEPOINT insert_source_facts")
        connection.execute("RELEASE SAVEPOINT insert_source_facts")
        raise


def audit_source_facts(connection: sqlite3.Connection, evidence: SourceEvidence, *, cancelled=None) -> None:
    """Explicit full parity audit; checks empty/unbound sections and every child."""
    if cancelled is not None and cancelled():
        raise SourceFactError("source_fact_audit_cancelled")
    evidence = _validated(evidence)
    source = evidence.source_sha256
    suffix = connection.execute("SELECT suffix FROM Sources WHERE sha256=?", (source,)).fetchone()
    if suffix is None:
        raise SourceFactError("source_facts_missing_parent")
    snapshot = connection.execute(
        "SELECT definition_sha256,sha256 FROM EvidenceSnapshots WHERE source_sha256=?", (source,)
    ).fetchone()
    if snapshot != (evidence.definition_sha256, hashlib.sha256(evidence.model_dump_json().encode()).hexdigest()):
        raise SourceFactError("source_fact_snapshot_identity")
    expected = _projection(evidence, suffix[0])
    for table, rows in expected.items():
        if cancelled is not None and cancelled():
            raise SourceFactError("source_fact_audit_cancelled")
        actual = connection.execute(f"SELECT * FROM {table} WHERE source_sha256=?", (source,)).fetchall()
        # Every table has a primary key, so set equality cannot conceal repeats.
        if set(map(tuple, actual)) != set(rows):
            raise SourceFactError("source_fact_parity:" + table)


class _SourceFactAuditSnapshot:
    """Raw SQL parity inputs for one pinned, complete original-source audit.

    This private owner never supplies expected facts and never survives an
    audit. Only the store's freshly validated original stream may call
    ``audit_verified``; public/import audits retain their defensive validation.
    """

    def __init__(self, connection: sqlite3.Connection, *, cancelled=None):
        from parsetrail.core.v2_transactions import snapshot_generation

        self.connection = connection
        self.cancelled = cancelled
        self.generation = snapshot_generation(connection)
        self.changes = connection.total_changes
        self.closed = False
        self.sources, self.snapshots, self.records = {}, {}, {}
        self.remaining = set()
        self.source_ids = frozenset()
        try:
            self.check()
            self.sources = dict(self.rows("SELECT sha256,suffix FROM Sources"))
            self.snapshots = {
                source: (definition, evidence)
                for source, definition, evidence in self.rows(
                    "SELECT source_sha256,definition_sha256,sha256 FROM EvidenceSnapshots"
                )
            }
            self.source_ids = frozenset(self.sources)
            if self.snapshots.keys() != self.sources.keys():
                raise SourceFactError("source_fact_snapshot_identity")
            self.remaining = set(self.source_ids)
            for table, columns in TABLES.items():
                source_column = next(index for index, column in enumerate(columns) if column[0] == "source_sha256")
                grouped = self.records[table] = {}
                for row in self.rows("SELECT * FROM " + table):
                    source = row[source_column]
                    if source not in self.source_ids:
                        raise SourceFactError("source_fact_parity:" + table)
                    grouped.setdefault(source, []).append(row)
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
            raise SourceFactError("source_fact_audit_snapshot_changed")
        if self.cancelled is not None and self.cancelled():
            raise SourceFactError("source_fact_audit_cancelled")

    def rows(self, sql):
        self.check()
        cursor = self.connection.execute(sql)
        while True:
            self.check()
            batch = cursor.fetchmany(2048)
            if not batch:
                return
            yield from batch

    def audit_verified(self, evidence: SourceEvidence):
        """Compare every SQL field to the store's strict original-byte decode."""
        self.check()
        if type(evidence) is not SourceEvidence or evidence.source_sha256 not in self.remaining:
            raise SourceFactError("source_fact_audit_source_inventory")
        source = evidence.source_sha256
        expected = _projection(evidence, self.sources[source])
        # _projection computes the canonical evidence hash from this original
        # model. A rehashed, noncanonical saved envelope cannot bypass parity.
        header = expected["SourceFacts"][0]
        if self.snapshots[source] != (header[1], header[2]):
            raise SourceFactError("source_fact_snapshot_identity")
        for table, rows in expected.items():
            self.check()
            actual = self.records[table].pop(source, ())
            if set(actual) != set(rows):
                raise SourceFactError("source_fact_parity:" + table)
        self.remaining.remove(source)
        self.sources.pop(source)
        self.snapshots.pop(source)

    def finish(self):
        self.check()
        if self.remaining or self.sources or self.snapshots or any(self.records.values()):
            raise SourceFactError("source_fact_audit_source_inventory")

    def close(self):
        self.closed = True
        self.sources.clear()
        self.snapshots.clear()
        self.records.clear()
        self.remaining.clear()
        self.source_ids = frozenset()
        self.connection = self.cancelled = None


@dataclass(frozen=True)
class SourceFacts:
    source_sha256: str
    definition_sha256: str
    evidence_sha256: str
    schema_version: int
    kind: Literal["statement", "activity_export"]
    suffix: str
    parser_id: str
    definition_revision: str
    engine_version: str
    extractor_version: str
    currency: str | None
    capture_verified: bool | None
    independent_balance_verified: bool | None
    coverage_verified: bool | None
    start: DateValue
    end: DateValue

    @property
    def activity_start(self):
        return self.start if self.kind == "activity_export" else None

    @property
    def activity_end(self):
        return self.end if self.kind == "activity_export" else None


@dataclass(frozen=True)
class SourceSectionFacts:
    section_id: str
    source_sha256: str
    ordinal: int
    kind: Literal["statement_account", "activity_export"]
    source_identity: str | None
    source_identity_form: str | None
    balance_scope: str | None
    identity_locations: tuple
    opening: MoneyValue | None
    closing: MoneyValue | None


@dataclass(frozen=True)
class SourceObservationFacts:
    row_id: str
    source_sha256: str
    section_id: str
    ordinal: int
    occurrence: int
    kind: Literal["observation"]
    source_account: str | None
    source_account_form: str | None
    row_role: str
    date_role: str
    currency: str | None
    date: DateValue
    transaction_date: DateValue | None
    posting_date_guess: DateValue | None
    description: TextValue
    amount: MoneyValue
    running_balance: MoneyValue | None
    components: tuple[SourceComponentFacts, ...]
    fragments: tuple[SourceFragmentFacts, ...]


@dataclass(frozen=True)
class SourceComponentFacts:
    component_id: str
    row_id: str
    ordinal: int
    kind: Literal["component"]
    role: str
    amount: MoneyValue


@dataclass(frozen=True)
class SourceFragmentFacts:
    fragment_id: str
    row_id: str
    ordinal: int
    kind: Literal["fragment"]
    channel: str
    location: SourceLocation
    raw_values: tuple[str, ...]


@dataclass(frozen=True)
class SourceQualificationFacts:
    qualification_id: str
    source_sha256: str
    kind: Literal["source_quality", "summary_shape"]
    ordinal: int
    code: str
    classification: str | None
    message: str | None
    occurrence_count: int | None
    locations: tuple[SourceLocation, ...]


@dataclass(frozen=True)
class SourceDispositionFacts:
    disposition_id: str
    source_sha256: str
    ordinal: int
    kind: Literal["disposition"]
    code: str
    location: SourceLocation
    raw_values: tuple[str, ...]
    supporting_locations: tuple[SourceLocation, ...]


_LOCATION = TypeAdapter(SourceLocation)


def _dict_rows(connection, table, source=None, order="", *, node_kinds=()):
    # Names are module-owned constants, never supplied by an external caller.
    columns = tuple(column for column, *_ in TABLES[table])
    clauses, parameters = [], []
    if source is not None:
        clauses.append("source_sha256=?")
        parameters.append(source)
    if node_kinds:
        placeholders = ",".join("?" for _ in node_kinds)
        node_source = " AND source_sha256=?" if source is not None else ""
        clauses.append(f"node_id IN (SELECT node_id FROM SourceFactNodes WHERE kind IN ({placeholders}){node_source})")
        parameters.extend(node_kinds)
        if source is not None:
            parameters.append(source)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return [
        dict(zip(columns, row, strict=True))
        for row in connection.execute(f"SELECT * FROM {table} {where} {order}", parameters)
    ]


def _read_locations(connection, source=None, *, node_kinds=()):
    result = {}
    for row in _dict_rows(
        connection, "SourceFactLocations", source, "ORDER BY node_id,field_name,ordinal", node_kinds=node_kinds
    ):
        fields = {
            key: row[key]
            for key in (
                "kind",
                "page",
                "line",
                "end_line",
                "row",
                "column",
                "sheet",
                "start",
                "end",
                "sha256",
                "fingerprint_version",
            )
            if row[key] is not None
        }
        if row["location_ordinal"] is not None:
            fields["ordinal"] = row["location_ordinal"]
        if row["x0"] is not None:
            fields["region"] = tuple(row[key] for key in ("x0", "y0", "x1", "y1"))
        location = _LOCATION.validate_python(fields)
        result.setdefault((row["node_id"], row["field_name"]), []).append(location)
    return {key: tuple(values) for key, values in result.items()}


def _read_value(row, name, kind, locations, identifier, optional=False):
    if optional and not row[name + "_present"]:
        return None
    key, model = {"money": ("minor", MoneyValue), "date": ("iso", DateValue), "text": ("text", TextValue)}[kind]
    return model(
        raw=row[name + "_raw"],
        **{key: row[name + "_" + key]},
        provenance=row[name + "_provenance"],
        locations=locations.get((identifier, name), ()),
    )


def _read_headers(connection, source=None):
    rows = _dict_rows(connection, "SourceFacts", source, "ORDER BY source_sha256")
    locations = _read_locations(connection, source, node_kinds=("source",))
    result = []
    for row in rows:
        identifier = _id(row["source_sha256"], "header")
        values = {name: row[name] for name in SourceFacts.__dataclass_fields__ if name not in {"start", "end"}}
        for field in ("capture_verified", "independent_balance_verified", "coverage_verified"):
            values[field] = bool(row[field]) if row[field] is not None else None
        result.append(
            SourceFacts(
                **values,
                start=_read_value(row, "start", "date", locations, identifier),
                end=_read_value(row, "end", "date", locations, identifier),
            )
        )
    return tuple(result)


def read_source_facts(connection: sqlite3.Connection, source_sha256: str) -> SourceFacts:
    """Read one lightweight source header; no envelope, rows or components."""
    rows = _read_headers(connection, source_sha256)
    if not rows:
        raise SourceFactError("source_facts_missing")
    return rows[0]


def read_source_headers(connection: sqlite3.Connection) -> tuple[SourceFacts, ...]:
    """Read every lightweight header in two bulk queries, independent of source count."""
    return _read_headers(connection)


def read_source_sections(
    connection: sqlite3.Connection, source_sha256: str | None = None
) -> tuple[SourceSectionFacts, ...]:
    rows = _dict_rows(connection, "SourceSections", source_sha256, "ORDER BY source_sha256,ordinal")
    locations = _read_locations(connection, source_sha256, node_kinds=("section",))
    result = []
    for row in rows:
        identifier = row["section_id"]
        values = {
            name: row[name]
            for name in SourceSectionFacts.__dataclass_fields__
            if name not in {"identity_locations", "opening", "closing"}
        }
        result.append(
            SourceSectionFacts(
                **values,
                identity_locations=locations.get((identifier, "identity"), ()),
                opening=_read_value(row, "opening", "money", locations, identifier, True),
                closing=_read_value(row, "closing", "money", locations, identifier, True),
            )
        )
    return tuple(result)


def _raw_values(connection, source=None, *, node_kinds=()):
    result = {}
    for row in _dict_rows(connection, "SourceFactRawFields", source, "ORDER BY node_id,ordinal", node_kinds=node_kinds):
        result.setdefault(row["node_id"], []).append(row["raw_value"])
    return {key: tuple(values) for key, values in result.items()}


def read_source_observations(
    connection: sqlite3.Connection, source_sha256: str | None = None
) -> tuple[SourceObservationFacts, ...]:
    """Read SQL observation DTOs in five bulk queries; no per-source query loop."""
    locations = _read_locations(connection, source_sha256, node_kinds=("observation", "component", "fragment"))
    raw = _raw_values(connection, source_sha256, node_kinds=("fragment",))
    components = {}
    for row in _dict_rows(connection, "SourceObservationComponents", source_sha256, "ORDER BY row_id,ordinal"):
        components.setdefault(row["row_id"], []).append(
            SourceComponentFacts(
                component_id=row["component_id"],
                row_id=row["row_id"],
                ordinal=row["ordinal"],
                kind="component",
                role=row["role"],
                amount=_read_value(row, "amount", "money", locations, row["component_id"]),
            )
        )
    fragments = {}
    for row in _dict_rows(connection, "SourceObservationFragments", source_sha256, "ORDER BY row_id,ordinal"):
        identifier = row["fragment_id"]
        fragments.setdefault(row["row_id"], []).append(
            SourceFragmentFacts(
                fragment_id=identifier,
                row_id=row["row_id"],
                ordinal=row["ordinal"],
                kind="fragment",
                channel=row["channel"],
                location=locations[(identifier, "location")][0],
                raw_values=raw[identifier],
            )
        )
    result = []
    for row in _dict_rows(
        connection,
        "SourceObservations",
        source_sha256,
        "ORDER BY source_sha256,(SELECT ordinal FROM SourceSections s WHERE s.section_id=SourceObservations.section_id),ordinal",
    ):
        identifier = row["row_id"]
        values = {
            name: row[name]
            for name in (
                "row_id",
                "source_sha256",
                "section_id",
                "ordinal",
                "occurrence",
                "source_account",
                "source_account_form",
                "row_role",
                "date_role",
                "currency",
            )
        }
        date = DateValue(
            raw=row["date_raw"],
            iso=row["observed_date"],
            provenance=row["date_provenance"],
            locations=locations.get((identifier, "date"), ()),
        )
        amount = MoneyValue(
            raw=row["amount_raw"],
            minor=row["amount_minor"],
            provenance=row["amount_provenance"],
            locations=locations.get((identifier, "amount"), ()),
        )
        result.append(
            SourceObservationFacts(
                **values,
                kind="observation",
                date=date,
                amount=amount,
                transaction_date=_read_value(row, "transaction_date", "date", locations, identifier, True),
                posting_date_guess=_read_value(row, "posting_date_guess", "date", locations, identifier, True),
                description=_read_value(row, "description", "text", locations, identifier),
                running_balance=_read_value(row, "running_balance", "money", locations, identifier, True),
                components=tuple(components.get(identifier, ())),
                fragments=tuple(fragments.get(identifier, ())),
            )
        )
    return tuple(result)


def read_source_dispositions(
    connection: sqlite3.Connection, source_sha256: str | None = None
) -> tuple[SourceDispositionFacts, ...]:
    locations = _read_locations(connection, source_sha256, node_kinds=("disposition",))
    raw = _raw_values(connection, source_sha256, node_kinds=("disposition",))
    return tuple(
        SourceDispositionFacts(
            **row,
            kind="disposition",
            location=locations[(row["disposition_id"], "location")][0],
            supporting_locations=locations.get((row["disposition_id"], "supporting"), ()),
            raw_values=raw.get(row["disposition_id"], ()),
        )
        for row in _dict_rows(connection, "SourceDispositions", source_sha256, "ORDER BY source_sha256,ordinal")
    )


def read_source_qualifications(
    connection: sqlite3.Connection, source_sha256: str | None = None
) -> tuple[SourceQualificationFacts, ...]:
    rows = _dict_rows(connection, "SourceFactQualifications", source_sha256, "ORDER BY source_sha256,kind,ordinal")
    locations = _read_locations(connection, source_sha256, node_kinds=("qualification",))
    return tuple(
        SourceQualificationFacts(**row, locations=locations.get((row["qualification_id"], "locations"), ()))
        for row in rows
    )
