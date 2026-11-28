"""Synthetic current-only admission, complete fact parity and SQL read boundary."""

import hashlib
import sqlite3
from dataclasses import fields

import pytest
from parsetrail.core import v2_source_facts as facts
from parsetrail.core.source_evidence import (
    ActivityExportPayload,
    ComponentEvidence,
    CsvCell,
    CsvRow,
    DateValue,
    MoneyValue,
    ObservationEvidence,
    PdfAnnotation,
    PdfChars,
    PdfImage,
    PdfLine,
    PdfRegion,
    PdfTableRow,
    SourceDisposition,
    SourceEvidence,
    SourceFragment,
    StatementAccount,
    StatementPayload,
    TextValue,
    XlsxCell,
    XlsxRow,
)
from parsetrail.core.v2_extraction_canonical import extraction_fingerprint
from parsetrail.core.v2_storage_schema import ARCHIVE_SQL


def locations():
    return (
        PdfLine(kind="pdf_line", page=1, line=2, end_line=3),
        PdfTableRow(kind="pdf_table_row", page=2, row=1, region=(1.0, 2.0, 3.0, 4.0)),
        PdfChars(kind="pdf_chars", page=1, start=1, end=9),
        PdfAnnotation(kind="pdf_annotation", page=1, ordinal=1),
        PdfRegion(kind="pdf_region", page=1, region=(0.0, 0.0, 30.0, 40.0)),
        PdfImage(
            kind="pdf_image",
            page=1,
            ordinal=2,
            region=(1.0, 2.0, 30.0, 40.0),
            sha256="e" * 64,
            fingerprint_version="synthetic-v1",
        ),
        CsvCell(kind="csv_cell", row=2, column=3),
        CsvRow(kind="csv_row", row=2),
        XlsxCell(kind="xlsx_cell", sheet="Public Sheet", row=2, column=4),
        XlsxRow(kind="xlsx_row", sheet="Public Sheet", row=2),
    )


def money(minor, *, provenance="observed"):
    return MoneyValue(
        raw=str(minor) if provenance == "observed" else None, minor=minor, provenance=provenance, locations=locations()
    )


def day(iso, provenance="observed"):
    return DateValue(
        raw=iso if provenance == "observed" else None, iso=iso, provenance=provenance, locations=locations()
    )


def envelope(family="activity", *, empty=False):
    summary = family == "summary"
    rows = (
        tuple(
            ObservationEvidence(
                row_id=character * 64,
                occurrence=ordinal,
                row_role="period_summary" if summary else "header_charge" if family == "header_charge" else "activity",
                source_account=None if family == "activity" else "1234",
                source_account_form=None if family == "activity" else "last_four",
                date_role="statement_period_end" if summary or family == "header_charge" else "activity_date",
                date=day(
                    "2026-01-31" if summary or family == "header_charge" else "2026-01-15",
                    "derived" if summary else "observed",
                ),
                transaction_date=day("2026-01-14", "derived"),
                posting_date_guess=None if summary or family == "header_charge" else day("2026-01-16", "assumed"),
                description=TextValue(
                    raw="Literal  Payment", text="Literal Payment", provenance="observed", locations=locations()
                ),
                amount=money(-105),
                running_balance=MoneyValue(raw="Unavailable", minor=None, provenance="unknown", locations=locations()),
                components=(
                    ComponentEvidence(role="principal", amount=money(-100)),
                    ComponentEvidence(role="interest", amount=money(-4)),
                    ComponentEvidence(role="fee", amount=money(-1)),
                )
                if family == "loan"
                else (),
                fragments=(
                    SourceFragment(
                        channel="synthetic", location=locations()[ordinal], raw_values=("literal", "", "literal")
                    ),
                ),
            )
            for ordinal, character in enumerate("cd")
        )
        if not empty
        else ()
    )
    dispositions = (
        SourceDisposition(
            code="unresolved_source",
            location=locations()[0],
            raw_values=("unparsed $0.05", ""),
            supporting_locations=locations()[1:],
        ),
    )
    if family == "activity":
        payload = ActivityExportPayload(
            kind="activity_export",
            activity_start=day("2026-01-01"),
            activity_end=day("2026-01-31"),
            rows=rows,
            dispositions=dispositions,
        )
    else:
        section = StatementAccount(
            source_identity="1234",
            source_identity_form="last_four",
            balance_scope={"loan": "principal_component", "cash": "cash_component"}.get(family, "account_total"),
            identity_locations=locations(),
            opening=None if family == "loan" else money(0),
            closing=money(-200, provenance="derived"),
            rows=rows,
        )
        empty_section = StatementAccount(
            source_identity="9876",
            source_identity_form="last_four",
            balance_scope="account_total",
            identity_locations=locations(),
            opening=MoneyValue(raw="Unavailable", minor=None, provenance="unknown", locations=locations()),
            closing=None,
            rows=(),
        )
        payload = StatementPayload(
            kind="statement",
            start=DateValue(raw=None, iso=None, provenance="unknown", locations=()),
            end=day("2026-01-31"),
            accounts=(section, empty_section),
            dispositions=dispositions,
            capture_verified=False,
            independent_balance_verified=False,
        )
    return SourceEvidence(
        schema_version=3,
        source_sha256="a" * 64,
        definition_sha256="b" * 64,
        parser_id="synthetic_facts",
        definition_revision="7",
        engine_version="synthetic-engine-1",
        extractor_version="synthetic-extractor-1",
        payload=payload,
    )


def database(evidence):
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(ARCHIVE_SQL + facts.SQL)
    add_parent(connection, evidence)
    return connection


def add_parent(connection, evidence):
    connection.execute(
        "INSERT INTO Sources(sha256,suffix,size) VALUES (?,?,?)", (bytes.fromhex(evidence.source_sha256), ".pdf", 1)
    )
    connection.execute(
        "INSERT OR IGNORE INTO Definitions(sha256,size,content) VALUES (?,?,?)",
        (bytes.fromhex(evidence.definition_sha256), 1, b"x"),
    )


def test_schema_metadata_matches_actual_sqlite_tables_and_foreign_keys():
    connection = database(envelope())
    actual_objects = dict(connection.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
    assert all(actual_objects[name] == ddl for name, ddl in facts.OBJECTS.items())
    for table, columns in facts.TABLES.items():
        assert (
            tuple((row[1], row[2], row[3], row[5]) for row in connection.execute(f"PRAGMA table_info({table})"))
            == columns
        )
        assert (
            tuple((row[3], row[2], row[4]) for row in connection.execute(f"PRAGMA foreign_key_list({table})"))
            == facts.FOREIGN_KEYS[table]
        )
    connection.close()


@pytest.mark.parametrize("family", ("activity", "statement", "loan", "summary", "cash", "header_charge"))
@pytest.mark.parametrize("empty", (False, True))
def test_exact_all_family_value_location_identity_and_empty_section_parity(family, empty):
    evidence = envelope(family, empty=empty)
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")
    facts.audit_source_facts(connection, evidence)
    header = facts.read_source_facts(connection, evidence.source_sha256)
    assert header.kind == evidence.payload.kind
    assert header.currency is None
    assert (header.parser_id, header.definition_revision, header.engine_version, header.extractor_version) == (
        evidence.parser_id,
        evidence.definition_revision,
        evidence.engine_version,
        evidence.extractor_version,
    )
    assert header.evidence_sha256 == extraction_fingerprint(evidence).hex()
    assert not hasattr(header, "payload")
    assert not isinstance(header, SourceEvidence)
    sections = facts.read_source_sections(connection, evidence.source_sha256)
    if family == "activity":
        expected_rows = evidence.payload.rows
        assert len(sections) == 1
        assert sections[0].source_identity is sections[0].balance_scope is None
        assert header.coverage_verified is False and header.capture_verified is None
    else:
        assert len(sections) == 2
        assert header.capture_verified is False and header.coverage_verified is None
        assert header.start.iso is None and header.start.provenance == "unknown"
        expected_rows = tuple(row for account in evidence.payload.accounts for row in account.rows)
        for section, original in zip(sections, evidence.payload.accounts, strict=True):
            assert (
                section.source_identity,
                section.source_identity_form,
                section.balance_scope,
                section.opening,
                section.closing,
                section.identity_locations,
            ) == (
                original.source_identity,
                original.source_identity_form,
                original.balance_scope,
                original.opening,
                original.closing,
                original.identity_locations,
            )
    rows = facts.read_source_observations(connection, evidence.source_sha256)
    assert len(rows) == len(expected_rows)
    for row, original in zip(rows, expected_rows, strict=True):
        for field in fields(row):
            if field.name in {
                "row_id",
                "logical_id",
                "extraction_id",
                "extraction_sha256",
                "source_sha256",
                "section_id",
                "ordinal",
                "kind",
                "currency",
                "components",
                "fragments",
            }:
                continue
            assert getattr(row, field.name) == getattr(original, field.name)
        assert row.kind == "observation" and row.currency is None
        assert tuple((component.role, component.amount) for component in row.components) == tuple(
            (component.role, component.amount) for component in original.components
        )
        assert tuple((fragment.channel, fragment.location, fragment.raw_values) for fragment in row.fragments) == tuple(
            (fragment.channel, fragment.location, fragment.raw_values) for fragment in original.fragments
        )
    disposition = facts.read_source_dispositions(connection, evidence.source_sha256)[0]
    assert disposition.supporting_locations == evidence.payload.dispositions[0].supporting_locations
    assert disposition.raw_values == evidence.payload.dispositions[0].raw_values
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    connection.close()


@pytest.mark.parametrize(
    "table,column",
    (
        ("SourceExtractions", "parser_id"),
        ("SourceSections", "balance_scope"),
        ("SourceObservations", "description_text"),
        ("SourceFactNodes", "kind"),
        ("SourceObservationComponents", "role"),
        ("SourceObservationFragments", "channel"),
        ("SourceDispositions", "code"),
        ("SourceFactRawFields", "raw_value"),
        ("SourceFactQualifications", "code"),
        ("SourceFactLocations", "fingerprint_version"),
    ),
)
def test_full_audit_detects_each_fact_table_corruption(table, column):
    evidence = envelope("loan")
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")
    connection.execute("PRAGMA ignore_check_constraints=ON")
    connection.execute(f"UPDATE {table} SET {column}='corrupt'")
    with pytest.raises(facts.SourceFactError):
        facts.audit_source_facts(connection, evidence)
    connection.close()


def test_rows_keep_source_section_order_and_repeated_occurrence_identity():
    evidence = envelope("statement")
    first, second = evidence.payload.accounts
    repeated = first.rows[0].model_copy(
        update={
            "row_id": "f" * 64,
            "source_account": second.source_identity,
            "source_account_form": second.source_identity_form,
            "occurrence": 8,
        }
    )
    evidence = evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={
                    "accounts": (first, second.model_copy(update={"rows": (repeated,)})),
                }
            )
        }
    )
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")
    rows = facts.read_source_observations(connection, evidence.source_sha256)
    assert tuple(row.logical_id for row in rows) == ("c" * 64, "d" * 64, "f" * 64)
    assert tuple(row.occurrence for row in rows) == (0, 1, 8)
    assert rows[-1].source_account == second.source_identity
    connection.close()


def test_failed_insert_rolls_back_all_partial_facts_and_preserves_parent_transaction(monkeypatch):
    evidence = envelope("loan")
    connection = database(evidence)
    from parsetrail.core import v2_extraction_storage as storage

    original = storage.read_extraction_evidence

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(storage, "read_extraction_evidence", fail)
    with pytest.raises(RuntimeError, match="injected audit failure"):
        facts.insert_source_facts(connection, evidence, ".pdf")
    assert connection.in_transaction
    assert connection.execute("SELECT count(*) FROM Sources").fetchone() == (1,)
    for table in facts.TABLES:
        assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    connection.close()


def test_normal_readers_never_read_archives_or_construct_full_evidence(monkeypatch):
    evidence = envelope("loan")
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")

    def refuse_evidence(*_args, **_kwargs):
        raise AssertionError("ordinary reader decoded evidence")

    monkeypatch.setattr(SourceEvidence, "model_validate_json", refuse_evidence)

    def authorize(action, table, column, _database, _trigger):
        if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    connection.set_authorizer(authorize)
    assert facts.read_source_facts(connection, evidence.source_sha256).kind == "statement"
    assert facts.read_source_headers(connection)[0].kind == "statement"
    assert len(facts.read_source_sections(connection, evidence.source_sha256)) == 2
    assert len(facts.read_source_sections(connection)) == 2
    assert len(facts.read_source_observations(connection)) == 2
    assert len(facts.read_source_dispositions(connection, evidence.source_sha256)) == 1
    assert facts.read_source_qualifications(connection, evidence.source_sha256)
    connection.close()


@pytest.mark.parametrize("source_count", (1, 20))
def test_global_read_query_counts_are_independent_of_source_count(source_count):
    connection = None
    originals = []
    for index in range(source_count):
        evidence = envelope("loan")
        source = hashlib.sha256(f"synthetic-source:{index}".encode()).hexdigest()
        first, empty = evidence.payload.accounts
        rows = tuple(
            row.model_copy(
                update={
                    "row_id": hashlib.sha256(f"synthetic-row:{index}:{ordinal}".encode()).hexdigest(),
                }
            )
            for ordinal, row in enumerate(first.rows)
        )
        evidence = evidence.model_copy(
            update={
                "source_sha256": source,
                "payload": evidence.payload.model_copy(
                    update={"accounts": (first.model_copy(update={"rows": rows}), empty)}
                ),
            }
        )
        originals.append(evidence)
        if connection is None:
            connection = database(evidence)
        else:
            add_parent(connection, evidence)
        facts.insert_source_facts(connection, evidence, ".pdf")
    queries = []
    connection.set_trace_callback(queries.append)
    for reader, count, result_size in (
        (facts.read_source_headers, 2, source_count),
        (facts.read_source_sections, 2, source_count * 2),
        (facts.read_source_observations, 5, source_count * 2),
        (facts.read_source_dispositions, 3, source_count),
        (facts.read_source_qualifications, 2, None),
    ):
        queries.clear()
        actual = reader(connection)
        assert len(queries) == count
        if result_size is not None:
            assert len(actual) == result_size
    rows = facts.read_source_observations(connection)
    expected = {
        row.row_id: row for original in originals for section in original.payload.accounts for row in section.rows
    }
    assert {row.logical_id for row in rows} == set(expected)
    for row in rows:
        original = expected[row.logical_id]
        assert (row.amount, row.date, row.description) == (original.amount, original.date, original.description)
        assert tuple((component.role, component.amount) for component in row.components) == tuple(
            (component.role, component.amount) for component in original.components
        )
    connection.close()


def test_admission_rejects_unvalidated_old_truncated_and_malformed_envelopes():
    evidence = envelope()
    connection = database(evidence)
    for changed in (
        evidence.model_copy(update={"schema_version": 2}),
        evidence.model_copy(update={"payload": {"kind": "activity_export"}}),
    ):
        with pytest.raises(facts.SourceFactError, match="invalid_source_evidence"):
            facts.insert_source_facts(connection, changed, ".pdf")
    with pytest.raises(facts.SourceFactError, match="invalid_source_suffix"):
        facts.insert_source_facts(connection, evidence, ".unknown")
    assert connection.execute("SELECT count(*) FROM SourceFacts").fetchone() == (0,)
    connection.close()


def test_audit_cancellation_and_snapshot_hash_disagreement_are_explicit():
    evidence = envelope()
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")
    with pytest.raises(facts.SourceFactError, match="source_fact_audit_cancelled"):
        facts.audit_source_facts(connection, evidence, cancelled=lambda: True)
    connection.execute("UPDATE SourceExtractions SET canonical_sha256=?", (bytes.fromhex("f" * 64),))
    with pytest.raises(facts.SourceFactError, match="source_fact_canonical_mismatch"):
        facts.audit_source_facts(connection, evidence)
    connection.close()


def test_materialized_policy_matches_admission_policy_without_normal_recomputation(monkeypatch):
    from parsetrail.core import v2_source_quality as quality

    evidence = envelope("loan")
    expected = quality.source_quality_findings(evidence)
    connection = database(evidence)
    facts.insert_source_facts(connection, evidence, ".pdf")
    monkeypatch.setattr(quality, "source_quality_findings", lambda _: pytest.fail("normal policy replay"))
    actual = tuple(
        row
        for row in facts.read_source_qualifications(connection, evidence.source_sha256)
        if row.kind == "source_quality"
    )
    assert tuple(
        (row.code, row.classification, row.message, row.locations, row.occurrence_count) for row in actual
    ) == tuple((row.code, row.classification, row.message, row.locations, row.occurrence_count) for row in expected)
    connection.close()
