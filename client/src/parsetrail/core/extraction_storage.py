"""Complete integer-key SQL extraction storage and independently decoded reads."""

from __future__ import annotations

import hashlib
import json

from pydantic import TypeAdapter, ValidationError

from parsetrail.core import source_evidence as m
from parsetrail.core.evidence_reference import ExtractionNodeRef, encode_source_allocation
from parsetrail.core.extraction_canonical import (
    CANONICAL_VERSION,
    canonical_bytes,
    digest_bytes,
    extraction_fingerprint,
)
from parsetrail.core.source_fact_models import (
    SourceComponentFacts,
    SourceDispositionFacts,
    SourceFacts,
    SourceFragmentFacts,
    SourceObservationFacts,
    SourceSectionFacts,
    SourceStructuredAccountClaim,
    SourceStructuredFacts,
)
from parsetrail.core.source_fact_schema import LOCATION_COLUMNS, TABLES


class SourceFactError(ValueError):
    """Redacted extraction admission/audit failure."""


FIELD_CODES = {
    name: index
    for index, name in enumerate(
        (
            "start",
            "end",
            "identity",
            "opening",
            "closing",
            "date",
            "amount",
            "transaction_date",
            "posting_date_guess",
            "description",
            "running_balance",
            "location",
            "supporting",
        ),
        1,
    )
}
FIELD_NAMES = {code: name for name, code in FIELD_CODES.items()}
_LOCATION = TypeAdapter(m.SourceLocation)
_KEYS = {
    "SourceFacts": "node_id",
    "SourceSections": "section_id",
    "SourceObservations": "row_id",
    "SourceObservationComponents": "component_id",
    "SourceObservationFragments": "fragment_id",
    "SourceDispositions": "disposition_id",
    "SourceStructuredFacts": "fact_id",
    "SourceStructuredFields": "field_id",
}


def _id(source, path):
    return hashlib.sha256(f"source-fact-v1:{source}:{path}".encode()).digest()


def _reference(row, field="logical_id"):
    return encode_source_allocation(
        ExtractionNodeRef(row["source_sha256"].hex(), row["evidence_sha256"].hex(), row[field].hex())
    )


def _check(cancelled):
    if cancelled is not None and cancelled():
        raise SourceFactError("source_fact_audit_cancelled")


def _validated(evidence):
    try:
        if type(evidence) is not m.SourceEvidence:
            raise ValueError
        return m.SourceEvidence.model_validate_json(evidence.model_dump_json(warnings=False))
    except (AttributeError, TypeError, ValueError, ValidationError):
        raise SourceFactError("invalid_source_evidence") from None


def _rows(connection, sql, parameters=(), *, check=None):
    cursor = connection.execute(sql, parameters)
    fields = tuple(item[0] for item in cursor.description)
    rows = []
    try:
        while True:
            if check is not None:
                check()
            batch = cursor.fetchmany(2048)
            if check is not None:
                check()
            if not batch:
                return rows
            rows.extend(dict(zip(fields, row, strict=True)) for row in batch)
    finally:
        cursor.close()


def _scope(source=None, extraction_id=None, *, current=True):
    join = " JOIN CurrentExtractions h ON h.extraction_id=e.id AND h.source_id=e.source_id" if current else ""
    conditions, parameters = [], []
    if source is not None:
        if type(source) is tuple:
            # Resolve a bounded-parameter source set once, then let the outer
            # fact joins use integer source IDs. An empty set never means all.
            identities = tuple(dict.fromkeys(digest_bytes(value).hex() for value in source))
            conditions.append(
                "s.id IN (SELECT id FROM Sources WHERE lower(hex(sha256)) IN (SELECT value FROM json_each(?)))"
            )
            parameters.append(json.dumps(identities))
        else:
            conditions.append("s.sha256=?")
            parameters.append(digest_bytes(source))
    if extraction_id is not None:
        conditions.append("e.id=?")
        parameters.append(extraction_id)
    return join, (" WHERE " + " AND ".join(conditions) if conditions else ""), parameters


def _entities(connection, table, source=None, *, extraction_id=None, current=True):
    key = _KEYS[table]
    head, where, parameters = _scope(source, extraction_id, current=current)
    parent = (
        "t.section_id"
        if table == "SourceObservations"
        else "t.row_id"
        if table in {"SourceObservationComponents", "SourceObservationFragments"}
        else "t.fact_id"
        if table == "SourceStructuredFields"
        else "t." + key
    )
    order = "s.sha256,t.ordinal" if "ordinal" in {column[0] for column in TABLES[table]} else "s.sha256"
    if table == "SourceObservations":
        order = "s.sha256,z.ordinal,t.ordinal"
    extra = " JOIN SourceSections z ON z.section_id=t.section_id" if table == "SourceObservations" else ""
    projection = ""
    if table == "SourceStructuredFacts":
        extra += " LEFT JOIN SourceFactNodes o ON o.node_id=t.observation_row_id"
        projection = ",o.logical_id AS observation_logical_id"
    return _rows(
        connection,
        "SELECT t.*,n.logical_id,p.logical_id AS parent_logical_id,s.sha256 AS source_sha256,s.suffix,"
        "d.sha256 AS definition_sha256,e.canonical_sha256 AS evidence_sha256,e.canonical_version,"
        "e.schema_version,e.parser_id,e.definition_revision,e.engine_version,e.extractor_version " + projection + " "
        f"FROM {table} t JOIN SourceFactNodes n ON n.node_id=t.{key} "
        f"JOIN SourceFactNodes p ON p.node_id={parent} "
        "JOIN SourceExtractions e ON e.id=t.extraction_id JOIN Sources s ON s.id=e.source_id "
        "JOIN Definitions d ON d.id=e.definition_id" + extra + head + where + " ORDER BY " + order,
        parameters,
    )


def location_fields(location):
    fields = location.model_dump()
    if "ordinal" in fields:
        fields["location_ordinal"] = fields.pop("ordinal")
    region = fields.pop("region", None)
    if region is not None:
        fields.update(zip(("x0", "y0", "x1", "y1"), (0.0 if value == 0 else value for value in region), strict=True))
    if fields.get("sha256") is not None:
        fields["sha256"] = digest_bytes(fields["sha256"])
    return fields


def decode_location(row):
    fields = {
        column: row[column]
        for column, *_ in LOCATION_COLUMNS
        if row[column] is not None and column not in {"x0", "y0", "x1", "y1", "location_ordinal"}
    }
    if "sha256" in fields:
        fields["sha256"] = fields["sha256"].hex()
    if row["location_ordinal"] is not None:
        fields["ordinal"] = row["location_ordinal"]
    coordinates = tuple(row[column] for column in ("x0", "y0", "x1", "y1"))
    if any(value is not None for value in coordinates):
        fields["region"] = coordinates
    return _LOCATION.validate_python(fields)


def _read_locations(connection, source=None, *, node_kinds=(), extraction_id=None, current=True):
    head, where, parameters = _scope(source, extraction_id, current=current)
    if node_kinds:
        where += (" AND " if where else " WHERE ") + "n.kind IN (" + ",".join("?" for _ in node_kinds) + ")"
        parameters.extend(node_kinds)
    rows = _rows(
        connection,
        "SELECT l.* FROM SourceFactLocations l JOIN SourceFactNodes n ON n.node_id=l.node_id "
        "JOIN SourceExtractions e ON e.id=n.extraction_id JOIN Sources s ON s.id=e.source_id"
        + head
        + where
        + " ORDER BY l.node_id,l.field_code,l.ordinal",
        parameters,
    )
    result = {}
    for row in rows:
        key = (row["node_id"], FIELD_NAMES[row["field_code"]])
        group = result.setdefault(key, [])
        if row["ordinal"] != len(group):
            raise SourceFactError("source_fact_location_order")
        group.append(decode_location(row))
    return {key: tuple(values) for key, values in result.items()}


def _raw_values(connection, source=None, *, node_kinds=(), extraction_id=None, current=True):
    head, where, parameters = _scope(source, extraction_id, current=current)
    if node_kinds:
        where += (" AND " if where else " WHERE ") + "n.kind IN (" + ",".join("?" for _ in node_kinds) + ")"
        parameters.extend(node_kinds)
    result = {}
    for row in _rows(
        connection,
        "SELECT r.* FROM SourceFactRawFields r JOIN SourceFactNodes n ON n.node_id=r.node_id "
        "JOIN SourceExtractions e ON e.id=n.extraction_id JOIN Sources s ON s.id=e.source_id"
        + head
        + where
        + " ORDER BY r.node_id,r.ordinal",
        parameters,
    ):
        group = result.setdefault(row["node_id"], [])
        if row["ordinal"] != len(group):
            raise SourceFactError("source_fact_raw_order")
        group.append(row["raw_value"])
    return {key: tuple(values) for key, values in result.items()}


def _value(row, name, kind, locations, node_id, optional=False):
    if optional:
        if row[name + "_present"] not in {0, 1}:
            raise SourceFactError("source_fact_optional_presence")
        if not row[name + "_present"]:
            if any(
                row[name + suffix] is not None
                for suffix in ("_raw", "_provenance", {"money": "_minor", "date": "_iso", "text": "_text"}[kind])
            ):
                raise SourceFactError("source_fact_absent_value")
            return None
    field, model = {"money": ("minor", m.MoneyValue), "date": ("iso", m.DateValue), "text": ("text", m.TextValue)}[kind]
    return model(
        raw=row[name + "_raw"],
        **{field: row[name + "_" + field]},
        provenance=row[name + "_provenance"],
        locations=locations.get((node_id, name), ()),
    )


def read_source_headers(connection, *, _extraction_id=None, _current=True, _source_sha256s=None):
    rows = _entities(connection, "SourceFacts", _source_sha256s, extraction_id=_extraction_id, current=_current)
    locations = _read_locations(
        connection, _source_sha256s, node_kinds=("source",), extraction_id=_extraction_id, current=_current
    )
    return tuple(_header(row, locations) for row in rows)


def _header(row, locations):
    values = {
        name: row[name]
        for name in SourceFacts.__dataclass_fields__
        if name not in {"start", "end", "structured_accounts"}
    }
    for field in ("source_sha256", "definition_sha256", "evidence_sha256"):
        values[field] = values[field].hex()
    for field in ("capture_verified", "independent_balance_verified", "coverage_verified"):
        if row[field] not in {None, 0, 1}:
            raise SourceFactError("source_fact_boolean")
        values[field] = bool(row[field]) if row[field] is not None else None
    return SourceFacts(
        **values,
        start=_value(row, "start", "date", locations, row["node_id"]),
        end=_value(row, "end", "date", locations, row["node_id"]),
    )


def read_source_facts(connection, source_sha256):
    rows = _entities(connection, "SourceFacts", source_sha256)
    locations = _read_locations(connection, source_sha256, node_kinds=("source",))
    if len(rows) != 1:
        raise SourceFactError("source_facts_missing")
    return _header(rows[0], locations)


def read_source_sections(connection, source_sha256=None, *, _extraction_id=None, _current=True):
    rows = _entities(connection, "SourceSections", source_sha256, extraction_id=_extraction_id, current=_current)
    locations = _read_locations(
        connection, source_sha256, node_kinds=("section",), extraction_id=_extraction_id, current=_current
    )
    return tuple(
        SourceSectionFacts(
            section_id=_reference(row),
            source_sha256=row["source_sha256"].hex(),
            **{
                field: row[field]
                for field in ("ordinal", "kind", "source_identity", "source_identity_form", "balance_scope")
            },
            identity_locations=locations.get((row["section_id"], "identity"), ()),
            extraction_id=row["extraction_id"],
            extraction_sha256=row["evidence_sha256"].hex(),
            logical_id=row["logical_id"].hex(),
            opening=_value(row, "opening", "money", locations, row["section_id"], True),
            closing=_value(row, "closing", "money", locations, row["section_id"], True),
        )
        for row in rows
    )


def read_source_observations(connection, source_sha256=None, *, _extraction_id=None, _current=True):
    options = {"extraction_id": _extraction_id, "current": _current}
    locations = _read_locations(
        connection, source_sha256, node_kinds=("observation", "component", "fragment"), **options
    )
    raw = _raw_values(connection, source_sha256, node_kinds=("fragment",), **options)
    components, fragments = {}, {}
    for row in _entities(connection, "SourceObservationComponents", source_sha256, **options):
        components.setdefault(row["row_id"], []).append(
            SourceComponentFacts(
                component_id=_reference(row),
                row_id=_reference(row, "parent_logical_id"),
                ordinal=row["ordinal"],
                kind="component",
                role=row["role"],
                amount=_value(row, "amount", "money", locations, row["component_id"]),
            )
        )
    for row in _entities(connection, "SourceObservationFragments", source_sha256, **options):
        fragments.setdefault(row["row_id"], []).append(
            SourceFragmentFacts(
                fragment_id=_reference(row),
                row_id=_reference(row, "parent_logical_id"),
                ordinal=row["ordinal"],
                kind="fragment",
                channel=row["channel"],
                location=locations[(row["fragment_id"], "location")][0],
                raw_values=raw[row["fragment_id"]],
            )
        )
    result = []
    for row in _entities(connection, "SourceObservations", source_sha256, **options):
        node = row["row_id"]
        result.append(
            SourceObservationFacts(
                row_id=_reference(row),
                source_sha256=row["source_sha256"].hex(),
                section_id=_reference(row, "parent_logical_id"),
                extraction_id=row["extraction_id"],
                extraction_sha256=row["evidence_sha256"].hex(),
                logical_id=row["logical_id"].hex(),
                **{
                    field: row[field]
                    for field in (
                        "ordinal",
                        "occurrence",
                        "source_account",
                        "source_account_form",
                        "row_role",
                        "date_role",
                        "currency",
                    )
                },
                kind="observation",
                date=m.DateValue(
                    raw=row["date_raw"],
                    iso=row["observed_date"],
                    provenance=row["date_provenance"],
                    locations=locations.get((node, "date"), ()),
                ),
                amount=m.MoneyValue(
                    raw=row["amount_raw"],
                    minor=row["amount_minor"],
                    provenance=row["amount_provenance"],
                    locations=locations.get((node, "amount"), ()),
                ),
                transaction_date=_value(row, "transaction_date", "date", locations, node, True),
                posting_date_guess=_value(row, "posting_date_guess", "date", locations, node, True),
                description=_value(row, "description", "text", locations, node),
                running_balance=_value(row, "running_balance", "money", locations, node, True),
                components=tuple(components.get(node, ())),
                fragments=tuple(fragments.get(node, ())),
            )
        )
    return tuple(result)


def read_source_dispositions(connection, source_sha256=None, *, _extraction_id=None, _current=True):
    options = {"extraction_id": _extraction_id, "current": _current}
    locations = _read_locations(connection, source_sha256, node_kinds=("disposition",), **options)
    raw = _raw_values(connection, source_sha256, node_kinds=("disposition",), **options)
    return tuple(
        SourceDispositionFacts(
            disposition_id=_reference(row),
            source_sha256=row["source_sha256"].hex(),
            ordinal=row["ordinal"],
            code=row["code"],
            kind="disposition",
            location=locations[(row["disposition_id"], "location")][0],
            raw_values=raw.get(row["disposition_id"], ()),
            supporting_locations=locations.get((row["disposition_id"], "supporting"), ()),
        )
        for row in _entities(connection, "SourceDispositions", source_sha256, **options)
    )


def _insert(connection, table, values):
    fields = tuple(values)
    return connection.execute(
        f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})", tuple(values.values())
    ).lastrowid


def read_source_structured_facts(connection, source_sha256=None, *, _extraction_id=None, _current=True):
    from parsetrail.core.structured_values import fact_projections

    options = {"extraction_id": _extraction_id, "current": _current}
    locations = _read_locations(connection, source_sha256, node_kinds=("structured_field",), **options)
    fields = {}
    for row in _entities(connection, "SourceStructuredFields", source_sha256, **options):
        group = fields.setdefault(row["fact_id"], [])
        if row["ordinal"] != len(group):
            raise SourceFactError("structured_field_order")
        group.append(
            m.StructuredFieldEvidence(
                role=row["role"],
                source_name=row["source_name"],
                value_kind=row["value_kind"],
                raw=row["raw"],
                text=row["value_text"],
                decimal=row["value_decimal"],
                iso=row["value_iso"],
                locations=locations.get((row["field_id"], "location"), ()),
            )
        )
    result = []
    for row in _entities(connection, "SourceStructuredFacts", source_sha256, **options):
        model = m.StructuredFactEvidence(
            fact_id=row["logical_id"].hex(),
            occurrence=row["occurrence"],
            fact_kind=row["fact_kind"],
            record_type=row["record_type"],
            source_account=row["source_account"],
            source_account_form=row["source_account_form"],
            currency=row["currency"],
            fields=tuple(fields.pop(row["fact_id"], ())),
            observation_row_id=row["observation_logical_id"].hex() if row["observation_logical_id"] else None,
            noncandidate_reason=row["noncandidate_reason"],
        )
        projections = fact_projections(model)
        if any(row[name] != value for name, value in projections.items()):
            raise SourceFactError("structured_fact_projection")
        result.append(
            SourceStructuredFacts(
                fact_id=_reference(row),
                logical_id=model.fact_id,
                source_sha256=row["source_sha256"].hex(),
                extraction_id=row["extraction_id"],
                extraction_sha256=row["evidence_sha256"].hex(),
                ordinal=row["ordinal"],
                occurrence=model.occurrence,
                fact_kind=model.fact_kind,
                record_type=model.record_type,
                source_account=model.source_account,
                source_account_form=model.source_account_form,
                currency=model.currency,
                **{
                    **projections,
                    "external_identity_key": projections["external_identity_key"].hex()
                    if projections["external_identity_key"]
                    else None,
                },
                observation_row_id=model.observation_row_id,
                noncandidate_reason=model.noncandidate_reason,
                fields=model.fields,
            )
        )
    if fields:
        raise SourceFactError("structured_fact_field_inventory")
    return tuple(result)


def read_source_structured_account_claims(connection, source_sha256=None):
    """One grouped SQL projection; no originals, fields graphs or model replay."""
    head, where, parameters = _scope(source_sha256)
    product = (
        "CASE WHEN f.record_type IN ('csv_position','csv_investment_activity') "
        "OR p.source_name LIKE '/INVACCTFROM/%' THEN 'investment' "
        "WHEN p.source_name LIKE '/CCACCTFROM/%' THEN 'credit_card' "
        "WHEN p.role='account_type' AND p.value_text='CHECKING' THEN 'checking' "
        "WHEN p.role='account_type' AND p.value_text IN ('SAVINGS','MONEYMRKT') THEN 'savings' "
        "WHEN p.role='account_type' AND p.value_text='CREDITLINE' THEN 'loan' END"
    )
    rows = _rows(
        connection,
        "WITH claims AS (SELECT s.sha256 AS source_sha256,e.id AS extraction_id,"
        "f.source_account,f.source_account_form,COUNT(DISTINCT f.fact_id) AS fact_count,"
        "CASE WHEN COUNT(f.currency)=COUNT(*) AND MIN(f.currency)=MAX(f.currency) THEN MIN(f.currency) END AS currency,"
        "CASE WHEN MIN(" + product + ")=MAX(" + product + ") THEN MIN(" + product + ") END AS product_type,"
        "COALESCE(MIN(CASE WHEN p.role IN ('account_id','plan_id','plan_wrapper_id') THEN p.field_id END),MIN(p.field_id)) AS identity_field "
        "FROM SourceStructuredFacts f JOIN SourceExtractions e ON e.id=f.extraction_id "
        "JOIN Sources s ON s.id=e.source_id LEFT JOIN SourceStructuredFields p ON p.fact_id=f.fact_id"
        + head
        + where
        + " GROUP BY s.sha256,e.id,f.source_account,f.source_account_form) "
        "SELECT c.*,l.* FROM claims c LEFT JOIN SourceFactLocations l ON l.node_id=c.identity_field AND l.field_code=? "
        "ORDER BY c.source_sha256,c.source_account,c.source_account_form,l.ordinal",
        (*parameters, FIELD_CODES["location"]),
    )
    grouped = {}
    for row in rows:
        key = row["source_sha256"], row["extraction_id"], row["source_account"], row["source_account_form"]
        claim, locations = grouped.setdefault(key, (row, []))
        if row["node_id"] is not None:
            locations.append(decode_location(row))
    return tuple(
        SourceStructuredAccountClaim(
            source_sha256=row["source_sha256"].hex(),
            extraction_id=row["extraction_id"],
            source_identity=row["source_account"],
            source_identity_form=row["source_account_form"],
            fact_count=row["fact_count"],
            currency=row["currency"],
            product_type=row["product_type"],
            source_locations=tuple(locations),
        )
        for row, locations in grouped.values()
    )


def _structured_model(row):
    return m.StructuredFactEvidence(
        **{
            "fact_id": row.logical_id,
            **{field: getattr(row, field) for field in m.StructuredFactEvidence.model_fields if field != "fact_id"},
        }
    )


def _node_specs(evidence):
    """Ordered finite graph, separate from canonical field encoding."""
    source, payload = evidence.source_sha256, evidence.payload
    statement = isinstance(payload, m.StatementPayload)
    yield _id(source, "header"), "source", payload, None, 0
    for ordinal, section in enumerate(payload.accounts if statement else (None,)):
        section_key = _id(source, f"section:{ordinal}")
        yield section_key, "section", section, None, ordinal
        for row_ordinal, row in enumerate(section.rows if section else payload.rows):
            yield digest_bytes(row.row_id), "observation", row, section_key, row_ordinal
            for component_ordinal, component in enumerate(row.components):
                yield (
                    _id(source, f"row:{row.row_id}:component:{component_ordinal}"),
                    "component",
                    component,
                    digest_bytes(row.row_id),
                    component_ordinal,
                )
            for fragment_ordinal, fragment in enumerate(row.fragments):
                yield (
                    _id(source, f"row:{row.row_id}:fragment:{fragment_ordinal}"),
                    "fragment",
                    fragment,
                    digest_bytes(row.row_id),
                    fragment_ordinal,
                )
    for ordinal, disposition in enumerate(payload.dispositions):
        yield _id(source, f"disposition:{ordinal}"), "disposition", disposition, None, ordinal
    if isinstance(payload, m.StructuredExportPayload):
        for ordinal, fact in enumerate(payload.facts):
            key = digest_bytes(fact.fact_id)
            yield key, "structured_fact", fact, None, ordinal
            for field_ordinal, field in enumerate(fact.fields):
                yield (
                    _id(source, f"fact:{fact.fact_id}:field:{field_ordinal}"),
                    "structured_field",
                    field,
                    key,
                    field_ordinal,
                )


def _proof_fields(kind, item):
    if kind == "source":
        return (
            ("start", item.start if isinstance(item, m.StatementPayload) else item.activity_start),
            ("end", item.end if isinstance(item, m.StatementPayload) else item.activity_end),
        )
    if kind == "section":
        return (("opening", item.opening), ("closing", item.closing)) if item else ()
    if kind == "observation":
        return tuple(
            (field, getattr(item, field))
            for field in ("date", "amount", "transaction_date", "posting_date_guess", "description", "running_balance")
        )
    return (("amount", item.amount),) if kind == "component" else ()


def _proof_locations(kind, item):
    result = [(field, value.locations) for field, value in _proof_fields(kind, item) if value is not None]
    if kind == "section" and item:
        result.append(("identity", item.identity_locations))
    if kind in {"fragment", "disposition"}:
        result.append(("location", (item.location,)))
    if kind == "disposition":
        result.append(("supporting", item.supporting_locations))
    if kind == "structured_field":
        result.append(("location", item.locations))
    return result


def insert_source_facts(connection, evidence, suffix, *, cancelled=None):
    if not connection.in_transaction:
        raise SourceFactError("source_fact_transaction_required")
    if suffix not in {".pdf", ".csv", ".xlsx", ".ofx", ".qfx"}:
        raise SourceFactError("invalid_source_suffix")
    evidence = _validated(evidence)
    fingerprint = extraction_fingerprint(evidence)  # Independent, before SQL projection.
    _check(cancelled)
    parent = connection.execute(
        "SELECT s.id,d.id FROM Sources s CROSS JOIN Definitions d WHERE s.sha256=? AND d.sha256=? AND s.suffix=?",
        (digest_bytes(evidence.source_sha256), digest_bytes(evidence.definition_sha256), suffix),
    ).fetchone()
    if parent is None:
        raise SourceFactError("source_facts_missing_parent")
    if connection.execute("SELECT 1 FROM SourceExtractions WHERE source_id=?", (parent[0],)).fetchone():
        raise SourceFactError("replacement_extraction_unavailable")
    connection.execute("SAVEPOINT insert_source_facts")
    try:
        extraction = _insert(
            connection,
            "SourceExtractions",
            {
                "source_id": parent[0],
                "definition_id": parent[1],
                "canonical_sha256": fingerprint,
                "canonical_version": CANONICAL_VERSION,
                **{
                    field: getattr(evidence, field)
                    for field in (
                        "schema_version",
                        "parser_id",
                        "definition_revision",
                        "engine_version",
                        "extractor_version",
                    )
                },
            },
        )
        specs = tuple(_node_specs(evidence))
        nodes = {}
        for logical, kind, _, _, _ in specs:
            _check(cancelled)
            nodes[logical] = _insert(
                connection, "SourceFactNodes", {"extraction_id": extraction, "logical_id": logical, "kind": kind}
            )
        for logical, kind, item, parent_key, ordinal in specs:
            _check(cancelled)
            node = nodes[logical]
            fields = {"extraction_id": extraction}
            if kind == "source":
                statement = isinstance(item, m.StatementPayload)
                fields.update(
                    node_id=node,
                    kind=item.kind,
                    currency=None,
                    capture_verified=int(item.capture_verified) if statement else None,
                    independent_balance_verified=int(item.independent_balance_verified) if statement else None,
                    coverage_verified=None if statement else int(item.coverage_verified),
                )
                table = "SourceFacts"
            elif kind == "section":
                fields.update(
                    section_id=node,
                    ordinal=ordinal,
                    kind="statement_account" if item else "activity_export",
                    source_identity=item.source_identity if item else None,
                    source_identity_form=item.source_identity_form if item else None,
                    balance_scope=item.balance_scope if item else None,
                )
                table = "SourceSections"
                if item is None:
                    fields.update(opening_present=0, closing_present=0)
            elif kind == "observation":
                fields.update(
                    row_id=node,
                    section_id=nodes[parent_key],
                    ordinal=ordinal,
                    currency=None,
                    **{
                        field: getattr(item, field)
                        for field in ("occurrence", "source_account", "source_account_form", "row_role", "date_role")
                    },
                )
                table = "SourceObservations"
            elif kind in {"component", "fragment"}:
                table = "SourceObservationComponents" if kind == "component" else "SourceObservationFragments"
                fields.update(
                    {
                        kind + "_id": node,
                        "row_id": nodes[parent_key],
                        "ordinal": ordinal,
                        "role" if kind == "component" else "channel": item.role
                        if kind == "component"
                        else item.channel,
                    }
                )
            elif kind == "structured_fact":
                from parsetrail.core.structured_values import fact_projections

                table = "SourceStructuredFacts"
                fields.update(
                    fact_id=node,
                    ordinal=ordinal,
                    **{
                        name: getattr(item, name)
                        for name in (
                            "occurrence",
                            "fact_kind",
                            "record_type",
                            "source_account",
                            "source_account_form",
                            "currency",
                            "noncandidate_reason",
                        )
                    },
                    **fact_projections(item),
                    observation_row_id=nodes[digest_bytes(item.observation_row_id)]
                    if item.observation_row_id
                    else None,
                )
            elif kind == "structured_field":
                table = "SourceStructuredFields"
                fields.update(
                    field_id=node,
                    fact_id=nodes[parent_key],
                    ordinal=ordinal,
                    role=item.role,
                    source_name=item.source_name,
                    value_kind=item.value_kind,
                    raw=item.raw,
                    value_text=item.text,
                    value_decimal=item.decimal,
                    value_iso=item.iso,
                )
            else:
                table = "SourceDispositions"
                fields.update(disposition_id=node, ordinal=ordinal, code=item.code)
            for name, value in _proof_fields(kind, item):
                optional = kind == "section" or name in {"transaction_date", "posting_date_guess", "running_balance"}
                if optional:
                    fields[name + "_present"] = int(value is not None)
                if value is not None:
                    fields[name + "_raw"] = value.raw
                    fields[name + "_provenance"] = value.provenance
                    value_name = (
                        "minor"
                        if isinstance(value, m.MoneyValue)
                        else "iso"
                        if isinstance(value, m.DateValue)
                        else "text"
                    )
                    column = (
                        "observed_date"
                        if kind == "observation" and name == "date"
                        else "amount_minor"
                        if kind == "observation" and name == "amount"
                        else name + "_" + value_name
                    )
                    fields[column] = getattr(value, value_name)
            _insert(connection, table, fields)
            for field, locations in _proof_locations(kind, item):
                for location_ordinal, location in enumerate(locations):
                    _insert(
                        connection,
                        "SourceFactLocations",
                        {
                            "node_id": node,
                            "field_code": FIELD_CODES[field],
                            "ordinal": location_ordinal,
                            **location_fields(location),
                        },
                    )
            if kind in {"fragment", "disposition"}:
                connection.executemany(
                    "INSERT INTO SourceFactRawFields VALUES (?,?,?)",
                    ((node, raw_ordinal, raw) for raw_ordinal, raw in enumerate(item.raw_values)),
                )
        reconstructed = read_extraction_evidence(connection, extraction, cancelled=cancelled)
        if extraction_fingerprint(reconstructed) != fingerprint:
            raise SourceFactError("source_fact_canonical_mismatch")
        from parsetrail.core.source_assessments import insert_assessment_run

        insert_assessment_run(connection, extraction, reconstructed, cancelled=cancelled)
        _insert(
            connection,
            "ExtractionActivations",
            {"source_id": parent[0], "extraction_id": extraction, "prior_extraction_id": None, "action": "initial"},
        )
        _insert(connection, "CurrentExtractions", {"source_id": parent[0], "extraction_id": extraction})
        _check(cancelled)
        connection.execute("RELEASE SAVEPOINT insert_source_facts")
        return extraction
    except BaseException:
        connection.execute("ROLLBACK TO SAVEPOINT insert_source_facts")
        connection.execute("RELEASE SAVEPOINT insert_source_facts")
        raise


def _observation_model(row):
    values = {
        field: getattr(row, field)
        for field in m.ObservationEvidence.model_fields
        if field not in {"components", "fragments"}
    }
    values["row_id"] = row.logical_id
    return m.ObservationEvidence(
        **values,
        components=tuple(m.ComponentEvidence(role=item.role, amount=item.amount) for item in row.components),
        fragments=tuple(
            m.SourceFragment(channel=item.channel, location=item.location, raw_values=item.raw_values)
            for item in row.fragments
        ),
    )


def _assert_inventory(connection, extraction, evidence, *, records=None):
    specs = tuple(_node_specs(evidence))
    expected_nodes = {(logical, kind) for logical, kind, *_ in specs}
    actual_nodes = (
        records["SourceFactNodes"]
        if records is not None
        else _rows(
            connection, "SELECT node_id,logical_id,kind FROM SourceFactNodes WHERE extraction_id=?", (extraction,)
        )
    )
    if {(row["logical_id"], row["kind"]) for row in actual_nodes} != expected_nodes or len(actual_nodes) != len(specs):
        raise SourceFactError("source_fact_node_inventory")
    node_map = {row["node_id"]: row["logical_id"] for row in actual_nodes}
    expected_locations, expected_raw = {}, {}
    for logical, kind, item, _, _ in specs:
        for field, locations in _proof_locations(kind, item):
            for ordinal, location in enumerate(locations):
                expected_locations[(logical, FIELD_CODES[field], ordinal)] = canonical_bytes(location)
        if kind in {"fragment", "disposition"}:
            for ordinal, raw in enumerate(item.raw_values):
                expected_raw[(logical, ordinal)] = raw
    actual_locations = (
        records["SourceFactLocations"]
        if records is not None
        else _rows(
            connection,
            "SELECT l.* FROM SourceFactLocations l JOIN SourceFactNodes n ON n.node_id=l.node_id WHERE n.extraction_id=?",
            (extraction,),
        )
    )
    if {
        (node_map[row["node_id"]], row["field_code"], row["ordinal"]): canonical_bytes(decode_location(row))
        for row in actual_locations
    } != expected_locations:
        raise SourceFactError("source_fact_location_inventory")
    actual_raw = (
        records["SourceFactRawFields"]
        if records is not None
        else _rows(
            connection,
            "SELECT r.* FROM SourceFactRawFields r JOIN SourceFactNodes n ON n.node_id=r.node_id WHERE n.extraction_id=?",
            (extraction,),
        )
    )
    if {(node_map[row["node_id"]], row["ordinal"]): row["raw_value"] for row in actual_raw} != expected_raw:
        raise SourceFactError("source_fact_raw_inventory")
    by_kind = {
        "source": "SourceFacts",
        "section": "SourceSections",
        "observation": "SourceObservations",
        "component": "SourceObservationComponents",
        "fragment": "SourceObservationFragments",
        "disposition": "SourceDispositions",
        "structured_fact": "SourceStructuredFacts",
        "structured_field": "SourceStructuredFields",
    }
    for kind, table in by_kind.items():
        rows = (
            records[table]
            if records is not None
            else _rows(
                connection,
                f"SELECT t.*,n.logical_id,n.kind AS node_kind FROM {table} t JOIN SourceFactNodes n ON n.node_id=t.{_KEYS[table]} WHERE t.extraction_id=?",
                (extraction,),
            )
        )
        expected = [
            (logical, ordinal, parent) for logical, expected_kind, _, parent, ordinal in specs if expected_kind == kind
        ]
        parent_field = (
            "section_id"
            if kind == "observation"
            else "row_id"
            if kind in {"component", "fragment"}
            else "fact_id"
            if kind == "structured_field"
            else None
        )
        if (
            {
                (row["logical_id"], row.get("ordinal", 0), node_map.get(row[parent_field]) if parent_field else None)
                for row in rows
            }
            != set(expected)
            or any(row["node_kind"] != kind for row in rows)
            or len(rows) != len(expected)
        ):
            raise SourceFactError("source_fact_entity_inventory:" + table)


def _assemble_evidence(header, sections, observations, dispositions, structured=()):
    expected_kind = "statement_account" if header.kind == "statement" else "activity_export"
    if any(section.kind != expected_kind for section in sections):
        raise SourceFactError("source_fact_section_kind")
    if header.currency is not None or any(row.currency is not None for row in observations):
        raise SourceFactError("source_fact_undeclared_currency")
    by_section = {}
    for row in observations:
        by_section.setdefault(row.section_id, []).append(_observation_model(row))
    if header.kind == "statement":
        payload = m.StatementPayload(
            kind="statement",
            start=header.start,
            end=header.end,
            accounts=tuple(
                m.StatementAccount(
                    source_identity=section.source_identity,
                    source_identity_form=section.source_identity_form,
                    balance_scope=section.balance_scope,
                    identity_locations=section.identity_locations,
                    opening=section.opening,
                    closing=section.closing,
                    rows=tuple(by_section.get(section.section_id, ())),
                )
                for section in sections
            ),
            dispositions=dispositions,
            capture_verified=header.capture_verified,
            independent_balance_verified=header.independent_balance_verified,
        )
        if header.coverage_verified is not None:
            raise SourceFactError("source_fact_payload_flags")
    else:
        if len(sections) != 1 or any(
            (
                sections[0].source_identity,
                sections[0].source_identity_form,
                sections[0].balance_scope,
                sections[0].opening,
                sections[0].closing,
                sections[0].identity_locations,
            )
        ):
            raise SourceFactError("source_fact_activity_section")
        if header.capture_verified is not None or header.independent_balance_verified is not None:
            raise SourceFactError("source_fact_payload_flags")
        payload_type = m.StructuredExportPayload if header.kind == "structured_export" else m.ActivityExportPayload
        payload = payload_type(
            kind=header.kind,
            activity_start=header.start,
            activity_end=header.end,
            rows=tuple(_observation_model(row) for row in observations),
            dispositions=dispositions,
            coverage_verified=header.coverage_verified,
            **(
                {"facts": tuple(_structured_model(row) for row in structured)}
                if header.kind == "structured_export"
                else {}
            ),
        )
    evidence = m.SourceEvidence(
        **{
            field: getattr(header, field)
            for field in (
                "schema_version",
                "source_sha256",
                "definition_sha256",
                "parser_id",
                "definition_revision",
                "engine_version",
                "extractor_version",
            )
        },
        payload=payload,
    )
    return evidence


def read_extraction_evidence(connection, extraction_id, *, cancelled=None, verify=True):
    """Explicit selected detail/audit only; never a routine-read dependency."""
    _check(cancelled)
    try:
        headers = read_source_headers(connection, _extraction_id=extraction_id, _current=False)
        if len(headers) != 1:
            raise SourceFactError("source_facts_missing")
        header = headers[0]
        if header.canonical_version != CANONICAL_VERSION:
            raise SourceFactError("unsupported_extraction_canonical_version")
        options = {"_extraction_id": extraction_id, "_current": False}
        sections = read_source_sections(connection, **options)
        observations = read_source_observations(connection, **options)
        dispositions = tuple(
            m.SourceDisposition(
                code=item.code,
                location=item.location,
                raw_values=item.raw_values,
                supporting_locations=item.supporting_locations,
            )
            for item in read_source_dispositions(connection, **options)
        )
        structured = read_source_structured_facts(connection, **options) if header.kind == "structured_export" else ()
        evidence = _assemble_evidence(header, sections, observations, dispositions, structured)
        _check(cancelled)
        if verify:
            if extraction_fingerprint(evidence).hex() != header.evidence_sha256:
                raise SourceFactError("source_fact_canonical_mismatch")
            _assert_inventory(connection, extraction_id, evidence)
        _check(cancelled)
        return evidence
    except SourceFactError:
        raise
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ValidationError):
        raise SourceFactError("invalid_source_facts") from None


def audit_source_facts(connection, evidence, *, cancelled=None):
    evidence = _validated(evidence)
    _check(cancelled)
    row = connection.execute(
        "SELECT e.id FROM SourceExtractions e JOIN Sources s ON s.id=e.source_id JOIN CurrentExtractions c ON c.source_id=s.id AND c.extraction_id=e.id WHERE s.sha256=?",
        (digest_bytes(evidence.source_sha256),),
    ).fetchone()
    if row is None:
        raise SourceFactError("source_facts_missing")
    saved = read_extraction_evidence(connection, row[0], cancelled=cancelled)
    if extraction_fingerprint(saved) != extraction_fingerprint(evidence):
        raise SourceFactError("source_fact_canonical_mismatch")
    from parsetrail.core.source_assessments import audit_assessment_run

    runs = connection.execute("SELECT id FROM SourceAssessmentRuns WHERE extraction_id=?", (row[0],)).fetchall()
    if (
        not runs
        or connection.execute("SELECT 1 FROM CurrentSourceAssessments WHERE extraction_id=?", (row[0],)).fetchone()
        is None
    ):
        raise SourceFactError("source_assessment_missing")
    for (run_id,) in runs:
        audit_assessment_run(connection, run_id, cancelled=cancelled)


class _SourceFactAuditSnapshot:
    """Pinned explicit-audit scope; content reconstruction never enters ordinary reads."""

    def __init__(self, connection, *, cancelled=None):
        from parsetrail.core.transactions import snapshot_generation

        self.connection, self.cancelled = connection, cancelled
        self.generation, self.changes = snapshot_generation(connection), connection.total_changes
        self.closed = False
        self.source_ids = frozenset(row[0].hex() for row in connection.execute("SELECT sha256 FROM Sources"))
        self.remaining = set(self.source_ids)
        self.evidence = {}
        self.fingerprints = {}
        try:
            self.check()
            self._read_all()
            self.check()
        except SourceFactError:
            self.close()
            raise
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            self.close()
            raise SourceFactError("invalid_source_facts") from None
        except BaseException:
            self.close()
            raise

    def _read_all(self):
        from parsetrail.core.evidence_reference import decode_source_allocation
        from parsetrail.core.source_assessments import audit_all_assessments

        connection = self.connection
        headers = read_source_headers(connection, _current=False)
        sections, observations, dispositions, structured = {}, {}, {}, {}
        if any(header.kind == "structured_export" for header in headers):
            for row in read_source_structured_facts(connection, _current=False):
                structured.setdefault(row.extraction_id, []).append(row)
        for row in read_source_sections(connection, _current=False):
            sections.setdefault(row.extraction_id, []).append(row)
        for row in read_source_observations(connection, _current=False):
            observations.setdefault(row.extraction_id, []).append(row)
        for row in read_source_dispositions(connection, _current=False):
            reference = decode_source_allocation(row.disposition_id)
            dispositions.setdefault((reference.source_sha256, reference.extraction_sha256), []).append(
                m.SourceDisposition(
                    code=row.code,
                    location=row.location,
                    raw_values=row.raw_values,
                    supporting_locations=row.supporting_locations,
                )
            )
        records = {}
        for table in ("SourceFactNodes", *_KEYS, "SourceFactLocations", "SourceFactRawFields"):
            self.check()
            if table in _KEYS:
                query = f"SELECT t.*,n.logical_id,n.kind AS node_kind FROM {table} t JOIN SourceFactNodes n ON n.node_id=t.{_KEYS[table]}"
            elif table in {"SourceFactLocations", "SourceFactRawFields"}:
                query = f"SELECT t.*,n.extraction_id FROM {table} t JOIN SourceFactNodes n ON n.node_id=t.node_id"
            else:
                query = "SELECT * FROM SourceFactNodes"
            for row in _rows(connection, query, check=self.check):
                records.setdefault(row["extraction_id"], {}).setdefault(table, []).append(row)
        active = {
            row[0].hex(): row[1]
            for row in connection.execute(
                "SELECT s.sha256,c.extraction_id FROM CurrentExtractions c JOIN Sources s ON s.id=c.source_id"
            )
        }
        declared = frozenset(row[0] for row in connection.execute("SELECT id FROM SourceExtractions"))
        if set(active) != self.source_ids or declared != {header.extraction_id for header in headers}:
            raise SourceFactError("source_fact_extraction_inventory")
        for header in headers:
            self.check()
            if header.canonical_version != CANONICAL_VERSION:
                raise SourceFactError("unsupported_extraction_canonical_version")
            evidence = _assemble_evidence(
                header,
                sections.pop(header.extraction_id, ()),
                observations.pop(header.extraction_id, ()),
                tuple(dispositions.pop((header.source_sha256, header.evidence_sha256), ())),
                structured.pop(header.extraction_id, ()),
            )
            fingerprint = extraction_fingerprint(evidence)
            if fingerprint.hex() != header.evidence_sha256:
                raise SourceFactError("source_fact_canonical_mismatch")
            inventory = records.pop(header.extraction_id, {})
            for table in ("SourceFactNodes", *_KEYS, "SourceFactLocations", "SourceFactRawFields"):
                inventory.setdefault(table, [])
            _assert_inventory(None, header.extraction_id, evidence, records=inventory)
            if active.get(header.source_sha256) == header.extraction_id:
                self.evidence[header.source_sha256] = evidence
                self.fingerprints[header.source_sha256] = fingerprint
        if sections or observations or dispositions or structured or records or set(self.evidence) != self.source_ids:
            raise SourceFactError("source_fact_extraction_inventory")
        if audit_all_assessments(connection, cancelled=self.cancelled) != declared:
            raise SourceFactError("source_assessment_inventory")
        activations = {
            (row[0].hex(), row[1])
            for row in connection.execute(
                "SELECT s.sha256,a.extraction_id FROM ExtractionActivations a JOIN Sources s ON s.id=a.source_id"
            )
        }
        if activations != set(active.items()):
            raise SourceFactError("source_fact_activation_inventory")

    def evidence_for(self, source_sha256):
        self.check()
        try:
            return self.evidence[source_sha256]
        except KeyError:
            raise SourceFactError("source_fact_audit_source_inventory") from None

    def check(self):
        from parsetrail.core.transactions import snapshot_generation

        if (
            self.closed
            or self.generation is None
            or not self.connection.in_transaction
            or self.connection.total_changes != self.changes
            or self.generation is not snapshot_generation(self.connection)
        ):
            raise SourceFactError("source_fact_audit_snapshot_changed")
        _check(self.cancelled)

    def audit_verified(self, evidence):
        self.check()
        if type(evidence) is not m.SourceEvidence or evidence.source_sha256 not in self.remaining:
            raise SourceFactError("source_fact_audit_source_inventory")
        saved = self.evidence_for(evidence.source_sha256)
        if evidence is not saved and extraction_fingerprint(evidence) != self.fingerprints[evidence.source_sha256]:
            raise SourceFactError("source_fact_canonical_mismatch")
        self.remaining.remove(evidence.source_sha256)

    def _verified_fingerprint(self, evidence):
        """Reuse only the exact frozen model verified in this still-owned snapshot."""
        self.check()
        if type(evidence) is not m.SourceEvidence or self.evidence_for(evidence.source_sha256) is not evidence:
            raise SourceFactError("source_fact_audit_source_inventory")
        return self.fingerprints[evidence.source_sha256]

    def finish(self):
        self.check()
        if self.remaining:
            raise SourceFactError("source_fact_audit_source_inventory")

    def close(self):
        self.closed = True
        self.remaining.clear()
        self.evidence.clear()
        self.fingerprints.clear()
        self.source_ids = frozenset()
        self.connection = self.cancelled = None
