"""Independent canonical extraction, lossless SQL and ownership guarantees."""

import hashlib
import sqlite3

import pytest
from parsetrail.core import source_evidence as models
from parsetrail.core import v2_extraction_canonical as canonical
from parsetrail.core import v2_extraction_storage as storage
from parsetrail.core import v2_source_assessments as assessments
from parsetrail.core import v2_source_facts as facts

from .test_v2_source_facts import add_parent, database, envelope


def test_explicit_codec_covers_every_portable_model_field():
    for model, fields in canonical._FIELDS.items():
        assert tuple(model.model_fields) == fields
    assert set(canonical._MODEL_TAGS) == set(canonical._FIELDS)
    assert len(set(canonical._MODEL_TAGS.values())) == len(canonical._MODEL_TAGS)


def test_codec_typed_golden_bytes_and_signed_zero():
    assert canonical.canonical_bytes(("é", None, True, 7, -0.0)) == b"L5:S2:\xc3\xa9NTI7;D" + b"\0" * 8
    assert canonical.canonical_bytes(-0.0) == canonical.canonical_bytes(0.0)
    assert canonical.canonical_bytes(1) != canonical.canonical_bytes(1.0)
    assert canonical.canonical_bytes(" e\u0301 ") != canonical.canonical_bytes(" é ")
    for value in (float("nan"), float("inf"), float("-inf"), object()):
        with pytest.raises(ValueError):
            canonical.canonical_bytes(value)


@pytest.mark.parametrize(
    "family,expected",
    [
        ("activity", "feaf541461aa973e8b4467b5addf6b79142fb60ccb6a4d24e4f698f534c92e2a"),
        ("statement", "17bfaeaf0b79b3d068999dd0bda4152ac2156f7f4d645f7cf161d7c3c2a03c82"),
        ("loan", "d49e20a946516bec72c308a623256871ca999584210c78d4a4913fe01ba3222f"),
        ("summary", "60898b2d437d3de5772bca04e361679875ca68a0c3cc0ecc5f854e77a4e043f0"),
        ("cash", "f17d09ff8a791518c804dbc48bd5b33be996123eb28c432078cb11202c21cb1a"),
        ("header_charge", "282a8a2e91329a0080f575b35b09c5c1f79d2db84022b4b1c014450ead95369c"),
    ],
)
def test_v1_fingerprints_survive_constant_grammar_encoding_optimization(family, expected):
    assert canonical.extraction_fingerprint(envelope(family)).hex() == expected


@pytest.mark.parametrize("family", ("activity", "statement", "loan", "summary", "cash", "header_charge"))
@pytest.mark.parametrize("empty", (False, True))
def test_complete_independent_model_reconstruction_matches_preprojection_fingerprint(family, empty):
    original = envelope(family, empty=empty)
    fingerprint = canonical.extraction_fingerprint(original)
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    # No snapshot table exists, and reconstruction cannot access originals.
    assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name='EvidenceSnapshots'").fetchone()
    connection.set_authorizer(
        lambda action, table, column, *_: (
            sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content"
            else sqlite3.SQLITE_OK
        )
    )
    rebuilt = facts.read_extraction_evidence(connection, extraction)
    assert rebuilt == original
    assert canonical.extraction_fingerprint(rebuilt) == fingerprint
    assert rebuilt.model_dump_json() == original.model_dump_json()
    connection.close()


def test_sql_signed_zero_does_not_change_fingerprint_or_literal_text():
    original = envelope()
    row = original.payload.rows[0]
    region = models.PdfRegion(kind="pdf_region", page=1, region=(-0.0, 0.0, 30.25, 40.5))
    description = row.description.model_copy(update={"raw": " é \n literal \t", "locations": (region,)})
    changed = row.model_copy(update={"description": description})
    original = original.model_copy(
        update={"payload": original.payload.model_copy(update={"rows": (changed, *original.payload.rows[1:])})}
    )
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    rebuilt = facts.read_extraction_evidence(connection, extraction)
    assert rebuilt.payload.rows[0].description.raw == description.raw
    assert rebuilt.payload.rows[0].description.locations[0].region[0].hex() == "0x0.0p+0"
    assert canonical.extraction_fingerprint(rebuilt) == canonical.extraction_fingerprint(original)
    connection.close()


def test_none_and_present_unknown_optional_values_remain_distinct():
    original = envelope("statement")
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    rebuilt = facts.read_extraction_evidence(connection, extraction)
    assert rebuilt.payload.accounts[0].opening is not None
    assert rebuilt.payload.accounts[1].opening.provenance == "unknown"
    assert rebuilt.payload.accounts[1].closing is None
    changed = original.model_copy(
        update={
            "payload": original.payload.model_copy(
                update={
                    "accounts": (
                        original.payload.accounts[0],
                        original.payload.accounts[1].model_copy(
                            update={"closing": original.payload.accounts[1].opening}
                        ),
                    )
                }
            )
        }
    )
    assert canonical.extraction_fingerprint(original) != canonical.extraction_fingerprint(changed)
    connection.close()


def test_omission_in_projector_is_rejected_by_independent_codec(monkeypatch):
    original = envelope()
    connection = database(original)
    real = storage._proof_locations
    monkeypatch.setattr(
        storage,
        "_proof_locations",
        lambda kind, item: [(name, values) for name, values in real(kind, item) if name != "supporting"],
    )
    with pytest.raises(facts.SourceFactError, match="canonical_mismatch"):
        facts.insert_source_facts(connection, original, ".pdf")
    assert connection.execute("SELECT count(*) FROM SourceExtractions").fetchone() == (0,)
    connection.close()


@pytest.mark.parametrize(
    "damage",
    (
        "missing_raw",
        "extra_location",
        "extra_node",
        "logical_mapping",
        "optional_presence",
        "row_ordinal",
        "unknown_location_column",
    ),
)
def test_complete_inventory_and_mapping_corruption_refuses(damage):
    original = envelope("statement")
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    if damage == "missing_raw":
        connection.execute(
            "DELETE FROM SourceFactRawFields WHERE node_id=(SELECT MIN(node_id) FROM SourceFactRawFields)"
        )
    elif damage == "extra_location":
        connection.execute(
            "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) SELECT node_id,7,0,'pdf_line',1,1 FROM SourceFactNodes WHERE kind='source'"
        )
    elif damage == "extra_node":
        connection.execute(
            "INSERT INTO SourceFactNodes(extraction_id,logical_id,kind) VALUES (?,?,'fragment')",
            (extraction, bytes.fromhex("f" * 64)),
        )
    elif damage == "logical_mapping":
        connection.execute(
            "UPDATE SourceFactNodes SET logical_id=? WHERE kind='fragment' AND node_id=(SELECT MIN(node_id) FROM SourceFactNodes WHERE kind='fragment')",
            (bytes.fromhex("f" * 64),),
        )
    elif damage == "optional_presence":
        connection.execute("UPDATE SourceSections SET closing_present=0 WHERE closing_present=1")
    elif damage == "row_ordinal":
        connection.execute("UPDATE SourceObservations SET ordinal=ordinal+100")
    else:
        connection.execute("UPDATE SourceFactLocations SET sheet='extra' WHERE kind='pdf_line'")
    with pytest.raises(facts.SourceFactError):
        facts.read_extraction_evidence(connection, extraction)
    connection.close()


def _second_source(connection, first):
    second = first.model_copy(update={"source_sha256": hashlib.sha256(b"second-synthetic-source").hexdigest()})
    add_parent(connection, second)
    extraction = facts.insert_source_facts(connection, second, ".pdf")
    return second, extraction


def test_integer_identity_namespace_and_cross_extraction_parent_coherence():
    first = envelope("statement")
    connection = database(first)
    initial = facts.insert_source_facts(connection, first, ".pdf")
    second, other = _second_source(connection, first)
    # The same logical observation hash is valid in a distinct extraction.
    rows = facts.read_source_observations(connection)
    assert len({row.row_id for row in rows}) == 4
    assert len({row.logical_id for row in rows}) == 2
    assert all(
        row.row_id
        == canonical.source_observation_reference(first if row.extraction_id == initial else second, row.logical_id)
        for row in rows
    )
    other_section = connection.execute(
        "SELECT section_id FROM SourceSections WHERE extraction_id=? ORDER BY ordinal", (other,)
    ).fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("UPDATE SourceObservations SET section_id=? WHERE extraction_id=?", (other_section, initial))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("UPDATE CurrentExtractions SET extraction_id=? WHERE extraction_id=?", (other, initial))
    connection.close()


def test_local_allocation_order_cannot_change_extraction_fingerprint():
    first = envelope()
    fingerprints = []
    for reverse in (False, True):
        connection = database(first)
        if reverse:
            _second_source(connection, first)
        extraction = facts.insert_source_facts(connection, first, ".pdf")
        fingerprints.append(
            (extraction, canonical.extraction_fingerprint(facts.read_extraction_evidence(connection, extraction)))
        )
        connection.close()
    assert fingerprints[0][0] != fingerprints[1][0]
    assert fingerprints[0][1] == fingerprints[1][1]


def test_initial_only_activation_and_cancellation_leave_no_partial_facts():
    original = envelope()
    connection = database(original)
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= 7

    with pytest.raises(facts.SourceFactError, match="cancelled"):
        facts.insert_source_facts(connection, original, ".pdf", cancelled=cancelled)
    assert connection.execute("SELECT count(*) FROM SourceExtractions").fetchone() == (0,)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    with pytest.raises(facts.SourceFactError, match="replacement_extraction_unavailable"):
        facts.insert_source_facts(connection, original, ".pdf")
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO ExtractionActivations(source_id,extraction_id,prior_extraction_id,action) SELECT source_id,id,id,'replace' FROM SourceExtractions WHERE id=?",
            (extraction,),
        )
    connection.close()


def test_assessment_updates_are_versioned_without_reparse_or_extraction_mutation(monkeypatch):
    original = envelope("loan")
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    before = tuple(connection.execute("SELECT * FROM SourceExtractions"))
    old_run = connection.execute("SELECT run_id FROM CurrentSourceAssessments").fetchone()[0]
    monkeypatch.setattr(
        assessments, "_evaluate", lambda _: (("summary_shape", 0, "synthetic_new_policy", None, None, None, ()),)
    )
    # The API reconstructs retained SQL, never invokes a parser/original reader.
    connection.set_authorizer(
        lambda action, table, column, *_: (
            sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content"
            else sqlite3.SQLITE_OK
        )
    )
    run = assessments.insert_assessment_run(connection, extraction, policy_version="synthetic-policy-v2")
    assert old_run != run
    assert tuple(connection.execute("SELECT * FROM SourceExtractions")) == before
    assert connection.execute("SELECT count(*) FROM SourceAssessmentRuns").fetchone() == (2,)
    assert tuple(item.code for item in facts.read_source_qualifications(connection)) == ("synthetic_new_policy",)
    assessments.audit_assessment_run(connection, old_run)
    assessments.audit_assessment_run(connection, run)
    connection.execute("UPDATE SourceFactQualifications SET code='damaged' WHERE run_id=?", (old_run,))
    with pytest.raises(facts.SourceFactError, match="assessment_canonical_mismatch"):
        assessments.audit_assessment_run(connection, old_run)
    connection.close()


@pytest.mark.parametrize("source_count", (1, 20))
def test_full_audit_snapshot_uses_fixed_query_count_and_rejects_stale_state(source_count):
    from parsetrail.core.v2_transactions import command_transaction

    original = envelope("loan")
    connection = database(original)
    originals = [original]
    facts.insert_source_facts(connection, original, ".pdf")
    for index in range(1, source_count):
        item = original.model_copy(update={"source_sha256": hashlib.sha256(str(index).encode()).hexdigest()})
        add_parent(connection, item)
        facts.insert_source_facts(connection, item, ".pdf")
        originals.append(item)
    connection.commit()
    connection.execute("BEGIN")
    with command_transaction(connection, write=False):
        queries = []
        connection.set_trace_callback(queries.append)
        snapshot = facts._SourceFactAuditSnapshot(connection)
        for item in originals:
            assert snapshot.evidence_for(item.source_sha256) == item
            snapshot.audit_verified(item)
        snapshot.finish()
        # Twelve model-read queries, nine inventory tables, four assessment
        # queries and four source/head/extraction/activation inventory queries.
        assert len(queries) == 29
        connection.execute("UPDATE SourceObservations SET occurrence=occurrence+1")
        with pytest.raises(facts.SourceFactError, match="snapshot_changed"):
            snapshot.evidence_for(original.source_sha256)
        snapshot.close()
    connection.rollback()
    connection.close()


@pytest.mark.parametrize("field", ("description_provenance", "end_line"))
def test_bulk_audit_malformed_sql_values_are_redacted(field):
    import traceback

    from parsetrail.core.v2_transactions import command_transaction

    original = envelope()
    connection = database(original)
    facts.insert_source_facts(connection, original, ".pdf")
    private_marker = "synthetic-private-value-must-not-enter-errors"
    if field == "description_provenance":
        connection.execute("UPDATE SourceObservations SET description_provenance=?", (private_marker,))
    else:
        connection.execute("UPDATE SourceFactLocations SET end_line=? WHERE kind='pdf_line'", (private_marker,))
    with command_transaction(connection, write=False):
        with pytest.raises(facts.SourceFactError, match="^invalid_source_facts$") as caught:
            facts._SourceFactAuditSnapshot(connection)
        assert private_marker not in "".join(traceback.format_exception(caught.value))
        assert private_marker not in repr(caught.value)
    connection.close()


def test_bulk_audit_cancellation_retains_explicit_refusal_code():
    from parsetrail.core.v2_transactions import command_transaction

    original = envelope()
    connection = database(original)
    facts.insert_source_facts(connection, original, ".pdf")
    with command_transaction(connection, write=False):
        with pytest.raises(facts.SourceFactError, match="^source_fact_audit_cancelled$"):
            facts._SourceFactAuditSnapshot(connection, cancelled=lambda: True)
    connection.close()


@pytest.mark.parametrize("table", ("SourceObservationComponents", "SourceObservationFragments"))
def test_equal_values_cannot_hide_deterministic_parent_lineage_swap(table):
    original = envelope("loan")
    section, empty = original.payload.accounts
    first, second = section.rows
    second = second.model_copy(update={"fragments": first.fragments})
    original = original.model_copy(
        update={
            "payload": original.payload.model_copy(
                update={"accounts": (section.model_copy(update={"rows": (first, second)}), empty)}
            )
        }
    )
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    parent_ids = [row[0] for row in connection.execute("SELECT row_id FROM SourceObservations ORDER BY ordinal")]
    columns = tuple(column[0] for column in facts.TABLES[table])
    records = connection.execute("SELECT * FROM " + table).fetchall()
    parent_index = columns.index("row_id")
    replacements = {parent_ids[0]: parent_ids[1], parent_ids[1]: parent_ids[0]}
    connection.execute("DELETE FROM " + table)
    connection.executemany(
        "INSERT INTO " + table + " VALUES (" + ",".join("?" for _ in columns) + ")",
        (
            tuple(replacements[value] if index == parent_index else value for index, value in enumerate(record))
            for record in records
        ),
    )
    # Semantic extraction values remain identical, but source proof-node lineage
    # must still match its deterministic extraction/parent/ordinal identity.
    rebuilt = facts.read_extraction_evidence(connection, extraction, verify=False)
    assert canonical.extraction_fingerprint(rebuilt) == canonical.extraction_fingerprint(original)
    with pytest.raises(facts.SourceFactError, match="entity_inventory:" + table):
        facts.read_extraction_evidence(connection, extraction)
    connection.close()


@pytest.mark.parametrize("damage", ("section_kind", "header_currency", "observation_currency"))
def test_fixed_relational_shape_outside_portable_model_is_audited(damage):
    original = envelope("statement")
    connection = database(original)
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    connection.execute("PRAGMA ignore_check_constraints=ON")
    if damage == "section_kind":
        connection.execute("UPDATE SourceSections SET kind='activity_export'")
    else:
        connection.execute(
            "UPDATE " + ("SourceFacts" if damage == "header_currency" else "SourceObservations") + " SET currency='USD'"
        )
    with pytest.raises(facts.SourceFactError, match="section_kind|undeclared_currency"):
        facts.read_extraction_evidence(connection, extraction)
    connection.close()


def test_low_level_writers_refuse_autocommit_before_creating_any_records():
    original = envelope()
    connection = database(original)
    connection.commit()
    assert not connection.in_transaction
    queries = []
    connection.set_trace_callback(queries.append)
    with pytest.raises(facts.SourceFactError, match="^source_fact_transaction_required$"):
        facts.insert_source_facts(connection, original, ".pdf")
    assert not queries
    assert connection.execute("SELECT count(*) FROM SourceExtractions").fetchone() == (0,)
    assert connection.execute("SELECT count(*) FROM CurrentExtractions").fetchone() == (0,)
    assert connection.execute("SELECT count(*) FROM SourceAssessmentRuns").fetchone() == (0,)
    connection.execute("BEGIN")
    extraction = facts.insert_source_facts(connection, original, ".pdf")
    connection.commit()
    queries.clear()
    with pytest.raises(facts.SourceFactError, match="^source_assessment_transaction_required$"):
        assessments.insert_assessment_run(connection, extraction, original, policy_version="another-policy")
    assert not queries
    assert connection.execute("SELECT count(*) FROM SourceAssessmentRuns").fetchone() == (1,)
    assert connection.execute("SELECT count(*) FROM CurrentExtractions").fetchone() == (1,)
    connection.close()
