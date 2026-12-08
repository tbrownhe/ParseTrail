"""Compact immutable extraction DDL and exact SQLite metadata."""

from parsetrail.core.structured_facts_schema import install as _install_structured

TABLES = {}
FOREIGN_KEYS = {}
OBJECTS = {}
_DDL = []


def table(name, columns, references=(), checks=(), unique=(), *, without_rowid=False):
    TABLES[name] = tuple(columns)
    primary = sorted((rank, column) for column, _, _, rank in columns if rank)
    parts = []
    for column, datatype, required, rank in columns:
        part = f"{column} {datatype}" + (" NOT NULL" if required else "")
        if rank and len(primary) == 1:
            part += " PRIMARY KEY"
        parts.append(part)
    if len(primary) > 1:
        parts.append("PRIMARY KEY (" + ",".join(column for _, column in primary) + ")")
    groups = []
    for local, target, remote in references:
        local = (local,) if isinstance(local, str) else local
        remote = (remote,) if isinstance(remote, str) else remote
        parts.append(f"FOREIGN KEY({','.join(local)}) REFERENCES {target}({','.join(remote)})")
        groups.append(tuple((left, target, right) for left, right in zip(local, remote, strict=True)))
    FOREIGN_KEYS[name] = tuple(item for group in reversed(groups) for item in group)
    parts.extend("UNIQUE (" + ",".join(fields) + ")" for fields in unique)
    parts.extend("CHECK (" + check + ")" for check in checks)
    sql = f"CREATE TABLE {name} (" + ",".join(parts) + ")" + (" WITHOUT ROWID" if without_rowid else "")
    OBJECTS[name] = sql
    _DDL.append(sql + ";")


def columns(*names, datatype="TEXT", required=1):
    return tuple((name, datatype, required, 0) for name in names)


def value_columns(prefix, kind, *, optional=False):
    field, datatype = {"money": ("minor", "INTEGER"), "date": ("iso", "TEXT"), "text": ("text", "TEXT")}[kind]
    return ((prefix + "_present", "INTEGER", 1, 0),) * int(optional) + (
        (prefix + "_raw", "TEXT", 0, 0),
        (prefix + "_" + field, datatype, 0, 0),
        (prefix + "_provenance", "TEXT", int(not optional), 0),
    )


BLOB_CHECK = "typeof({0})='blob' AND length({0})=32"
EXTRACTION_REF = ("extraction_id", "SourceExtractions", "id")
NODE_REF = (("node_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id"))
LOCATION_COLUMNS = (
    ("kind", "TEXT", 1, 0),
    *columns("page", "line", "end_line", "row", "column", datatype="INTEGER", required=0),
    ("sheet", "TEXT", 0, 0),
    *columns("start", "end", "location_ordinal", datatype="INTEGER", required=0),
    *columns("x0", "y0", "x1", "y1", datatype="REAL", required=0),
    ("sha256", "BLOB", 0, 0),
    ("fingerprint_version", "TEXT", 0, 0),
)

table(
    "SourceExtractions",
    (
        ("id", "INTEGER", 0, 1),
        *columns("source_id", "definition_id", datatype="INTEGER"),
        ("canonical_sha256", "BLOB", 1, 0),
        ("canonical_version", "TEXT", 1, 0),
        ("schema_version", "INTEGER", 1, 0),
        *columns("parser_id", "definition_revision", "engine_version", "extractor_version"),
    ),
    (("source_id", "Sources", "id"), ("definition_id", "Definitions", "id")),
    (BLOB_CHECK.format("canonical_sha256"), "schema_version IN (3,4)"),
    (("id", "source_id"), ("source_id", "canonical_sha256")),
)
table(
    "CurrentExtractions",
    (("source_id", "INTEGER", 0, 1), ("extraction_id", "INTEGER", 1, 0)),
    (("source_id", "Sources", "id"), (("extraction_id", "source_id"), "SourceExtractions", ("id", "source_id"))),
    unique=(("extraction_id",),),
)
table(
    "ExtractionActivations",
    (
        ("id", "INTEGER", 0, 1),
        *columns("source_id", "extraction_id", datatype="INTEGER"),
        ("prior_extraction_id", "INTEGER", 0, 0),
        ("action", "TEXT", 1, 0),
    ),
    ((("extraction_id", "source_id"), "SourceExtractions", ("id", "source_id")),),
    ("action='initial'", "prior_extraction_id IS NULL"),
    (("source_id",),),
)
table(
    "SourceFactNodes",
    (
        ("node_id", "INTEGER", 0, 1),
        ("extraction_id", "INTEGER", 1, 0),
        ("logical_id", "BLOB", 1, 0),
        ("kind", "TEXT", 1, 0),
    ),
    (EXTRACTION_REF,),
    (
        BLOB_CHECK.format("logical_id"),
        "kind IN ('source','section','observation','component','fragment','disposition','structured_fact','structured_field')",
    ),
    (("extraction_id", "logical_id"), ("node_id", "extraction_id")),
)
table(
    "SourceFacts",
    (
        ("extraction_id", "INTEGER", 0, 1),
        ("node_id", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("currency", "TEXT", 0, 0),
        *columns(
            "capture_verified", "independent_balance_verified", "coverage_verified", datatype="INTEGER", required=0
        ),
        *value_columns("start", "date"),
        *value_columns("end", "date"),
    ),
    (EXTRACTION_REF, NODE_REF),
    ("kind IN ('statement','activity_export','structured_export')", "currency IS NULL"),
    (("node_id",),),
)
table(
    "SourceSections",
    (
        ("section_id", "INTEGER", 0, 1),
        ("extraction_id", "INTEGER", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        *columns("source_identity", "source_identity_form", "balance_scope", required=0),
        *value_columns("opening", "money", optional=True),
        *value_columns("closing", "money", optional=True),
    ),
    ((("section_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),),
    ("ordinal>=0",),
    (("extraction_id", "ordinal"), ("section_id", "extraction_id")),
)
table(
    "SourceObservations",
    (
        ("row_id", "INTEGER", 0, 1),
        ("extraction_id", "INTEGER", 1, 0),
        ("section_id", "INTEGER", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("occurrence", "INTEGER", 1, 0),
        *columns("source_account", "source_account_form", required=0),
        *columns("row_role", "date_role", "observed_date"),
        ("amount_minor", "INTEGER", 1, 0),
        ("currency", "TEXT", 0, 0),
        ("date_raw", "TEXT", 0, 0),
        ("date_provenance", "TEXT", 1, 0),
        ("amount_raw", "TEXT", 0, 0),
        ("amount_provenance", "TEXT", 1, 0),
        *value_columns("transaction_date", "date", optional=True),
        *value_columns("posting_date_guess", "date", optional=True),
        *value_columns("description", "text"),
        *value_columns("running_balance", "money", optional=True),
    ),
    (
        (("row_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),
        (("section_id", "extraction_id"), "SourceSections", ("section_id", "extraction_id")),
    ),
    ("currency IS NULL", "ordinal>=0", "occurrence>=0"),
    (("section_id", "ordinal"), ("row_id", "extraction_id")),
)
for name, key, extra in (
    ("SourceObservationComponents", "component_id", (("role", "TEXT", 1, 0), *value_columns("amount", "money"))),
    ("SourceObservationFragments", "fragment_id", (("channel", "TEXT", 1, 0),)),
):
    table(
        name,
        (
            (key, "INTEGER", 0, 1),
            ("extraction_id", "INTEGER", 1, 0),
            ("row_id", "INTEGER", 1, 0),
            ("ordinal", "INTEGER", 1, 0),
            *extra,
        ),
        (
            ((key, "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),
            (("row_id", "extraction_id"), "SourceObservations", ("row_id", "extraction_id")),
        ),
        ("ordinal>=0",),
        (("row_id", "ordinal"),),
    )
table(
    "SourceDispositions",
    (
        ("disposition_id", "INTEGER", 0, 1),
        ("extraction_id", "INTEGER", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("code", "TEXT", 1, 0),
    ),
    ((("disposition_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),),
    ("ordinal>=0",),
    (("extraction_id", "ordinal"),),
)
table(
    "SourceFactRawFields",
    (("node_id", "INTEGER", 1, 1), ("ordinal", "INTEGER", 1, 2), ("raw_value", "TEXT", 1, 0)),
    (("node_id", "SourceFactNodes", "node_id"),),
    ("ordinal>=0",),
    without_rowid=True,
)
table(
    "SourceFactLocations",
    (("node_id", "INTEGER", 1, 1), ("field_code", "INTEGER", 1, 2), ("ordinal", "INTEGER", 1, 3), *LOCATION_COLUMNS),
    (("node_id", "SourceFactNodes", "node_id"),),
    ("ordinal>=0", "field_code BETWEEN 1 AND 13", "sha256 IS NULL OR (" + BLOB_CHECK.format("sha256") + ")"),
    without_rowid=True,
)

# Assessments are policy output, not immutable extraction nodes or fingerprints.
table(
    "SourceAssessmentRuns",
    (
        ("id", "INTEGER", 0, 1),
        ("extraction_id", "INTEGER", 1, 0),
        ("policy_version", "TEXT", 1, 0),
        ("canonical_version", "TEXT", 1, 0),
        ("canonical_sha256", "BLOB", 1, 0),
    ),
    (EXTRACTION_REF,),
    (BLOB_CHECK.format("canonical_sha256"),),
    (("id", "extraction_id"),),
)
table(
    "CurrentSourceAssessments",
    (("extraction_id", "INTEGER", 0, 1), ("run_id", "INTEGER", 1, 0)),
    (EXTRACTION_REF, (("run_id", "extraction_id"), "SourceAssessmentRuns", ("id", "extraction_id"))),
)
table(
    "SourceFactQualifications",
    (
        ("qualification_id", "INTEGER", 0, 1),
        ("run_id", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("ordinal", "INTEGER", 1, 0),
        ("code", "TEXT", 1, 0),
        *columns("classification", "message", required=0),
        ("occurrence_count", "INTEGER", 0, 0),
    ),
    (("run_id", "SourceAssessmentRuns", "id"),),
    ("ordinal>=0", "kind IN ('source_quality','summary_shape')"),
    (("run_id", "kind", "ordinal"),),
)
table(
    "SourceAssessmentLocations",
    (("qualification_id", "INTEGER", 1, 1), ("ordinal", "INTEGER", 1, 2), *LOCATION_COLUMNS),
    (("qualification_id", "SourceFactQualifications", "qualification_id"),),
    ("ordinal>=0",),
    without_rowid=True,
)

_install_structured(table)

_INDEXES = (
    "CREATE INDEX source_observation_extraction ON SourceObservations(extraction_id,row_id)",
    "CREATE INDEX source_observation_date ON SourceObservations(observed_date,row_id)",
    "CREATE INDEX source_assessment_extraction ON SourceAssessmentRuns(extraction_id,id)",
    "CREATE INDEX source_structured_date ON SourceStructuredFacts(primary_date,fact_id)",
    "CREATE INDEX source_structured_external ON SourceStructuredFacts(external_identity_key,fact_id)",
)
for sql in _INDEXES:
    OBJECTS[sql.split("INDEX ", 1)[1].split(" ", 1)[0]] = sql
SQL = "\n".join((*_DDL, *(sql + ";" for sql in _INDEXES)))
