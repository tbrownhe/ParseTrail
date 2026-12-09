"""Native worker and typed SQL integration using fictitious source data."""

import hashlib
from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.bounded_structured import decode_structured
from parsetrail.core.extraction_canonical import extraction_fingerprint
from parsetrail.core.source_originals import prepare_original_view
from parsetrail.core.structured_import import parse_structured
from parsetrail.core.structured_text import original_byte_selection
from parsetrail.core.worker_limits import WorkerError, WorkerLimits

from devtools.parser_engine_pilot.structured_fixtures import bank_source, definition


def test_fixed_worker_roundtrip_and_original_utf16_selection():
    source, declaration = bank_source(xml=True), definition()
    evidence = decode_structured(source, declaration, suffix=".ofx")
    direct = parse_structured(declaration, source, suffix=".ofx")
    assert extraction_fingerprint(evidence) == extraction_fingerprint(direct)
    view = prepare_original_view(
        SimpleNamespace(source=source, definition=declaration, suffix=".ofx", evidence=evidence)
    )
    assert view.original_text == source.decode()
    assert len(view.parsed_records) == 2
    amount = next(field for field in view.parsed_records[0].fields if field.role == "amount")
    span = amount.locations[0]
    start, end = original_byte_selection(source, ".ofx", span.start, span.end)
    assert view.original_text[start:end] == "-12.3400"


def test_retained_noncash_records_do_not_show_a_missing_activity_capture_message():
    from parsetrail.core.import_warnings import evidence_import_warnings

    from devtools.parser_engine_pilot.structured_fixtures import investment_source

    evidence = parse_structured(definition(), investment_source(), suffix=".ofx")
    assert evidence.payload.facts and not evidence.payload.rows
    finding = next(w for w in evidence_import_warnings(evidence) if w.code == "no_activity_captured")
    assert finding.classification == "informational"
    assert "other parsed source records are retained" in finding.message
    assert "No activity rows" not in finding.message


def test_cancelled_worker_starts_no_import_and_timeout_is_redacted():
    with pytest.raises(WorkerError, match="cancelled"):
        decode_structured(bank_source(), definition(), suffix=".ofx", cancelled=lambda: True)
    with pytest.raises(WorkerError, match="timeout"):
        decode_structured(bank_source(), definition(), suffix=".ofx", limits=WorkerLimits(wall_seconds=0.01))


def test_relational_structured_fact_roundtrip(tmp_path):
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_facts import read_source_structured_facts

    source, declaration = bank_source(), definition()
    evidence = parse_structured(declaration, source, suffix=".ofx")
    with ProfileStore.create(tmp_path / "structured.sqlite") as store:
        assert store.import_source(source, declaration, evidence, suffix=".ofx")
        saved = store.load_import(hashlib.sha256(source).hexdigest())
        assert saved.evidence == evidence
        rows = read_source_structured_facts(store.connection, evidence.source_sha256)
        assert len(rows) == 2
        assert rows[0].amount_minor == -1234
        assert rows[0].currency == "USD"
        assert rows[0].external_identity_key


@pytest.mark.parametrize("missing", ["provider", "transaction_id"])
def test_unscoped_or_empty_provider_ids_do_not_automatically_merge_sources(tmp_path, missing):
    import re

    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.structured_values import fact_projections

    source = bank_source(xml=True)
    if missing == "provider":
        for name in ("ORG", "FID", "BANKID"):
            source = re.sub(f"<{name}>[^<]*</{name}>".encode(), b"", source)
    else:
        source = source.replace(b"<FITID>fictional-event-1</FITID>", b"<FITID></FITID>")
    with ProfileStore.create(tmp_path / "no-auto.sqlite") as store:
        store.add_financial_account(
            FinancialAccount("cash", "Fictional checking", "asset", None, product_type="checking")
        )
        for content in (source, source + b"\n"):
            evidence = parse_structured(definition(), content, suffix=".ofx")
            cash = next(fact for fact in evidence.payload.facts if fact.observation_row_id is not None)
            assert fact_projections(cash)["external_identity_key"] is None
            store.import_source(content, definition(), evidence, suffix=".ofx")
            store.bind_source_account(evidence.source_sha256, "FAKE-ACCOUNT-A", "full", "cash")
        snapshot = store.evidence_authority_snapshot()
        assert any(group.state == "pending" for group in snapshot.groups)
        assert not store.evidence_authority_history()


def test_corrupt_typed_projection_keeps_verified_original_available(tmp_path):
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_originals import read_profile_original, read_source_original

    source, declaration = bank_source(), definition()
    evidence = parse_structured(declaration, source, suffix=".ofx")
    path = tmp_path / "damaged-facts.sqlite"
    with ProfileStore.create(path) as store:
        store.import_source(source, declaration, evidence, suffix=".ofx")
        with store._atomic_write("synthetic_damaged_projection"):
            # Simulate damaged storage in this disposable fixture, then restore
            # the exact schema so Original recovery still checks a current file.
            triggers = store.connection.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='SourceStructuredFacts' AND sql LIKE '%immutable evidence%'"
            ).fetchall()
            for name, _sql in triggers:
                store.connection.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
            store.connection.execute("UPDATE SourceStructuredFacts SET amount_minor=amount_minor+1")
            for _name, sql in triggers:
                store.connection.execute(sql)
        before = store.connection.total_changes
        assert read_source_original(store.connection, evidence.source_sha256).source == source
        value = store.load_original(evidence.source_sha256)
        assert value.source == source and value.original_text == source.decode()
        assert value.parsed_records == () and value.parsed_records_unavailable
        assert store.connection.total_changes == before
    value = read_profile_original(path, evidence.source_sha256, include_parsed=True)
    assert value.source == source and value.parsed_records_unavailable


def test_healthy_optional_parsed_records_are_available_without_qualifier(tmp_path):
    from parsetrail.core.profile_store import ProfileStore

    source, declaration = bank_source(), definition()
    evidence = parse_structured(declaration, source, suffix=".ofx")
    with ProfileStore.create(tmp_path / "healthy-original.sqlite") as store:
        store.import_source(source, declaration, evidence, suffix=".ofx")
        value = store.load_original(evidence.source_sha256)
        assert len(value.parsed_records) == 2 and not value.parsed_records_unavailable


@pytest.mark.parametrize("family", ["bank", "investment", "csv"])
def test_signed_catalog_preparation_explicit_account_binding_and_restart(tmp_path, family):
    from parsetrail.core.import_accounts import ImportAccountChoice, commit_import_accounts, prepare_import_accounts
    from parsetrail.core.prepared_import import PreparedImportSession
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.structured_import import FIDELITY_ACTIVITY

    from devtools.parser_engine_pilot.structured_fixtures import csv_source, investment_source

    from .test_catalog_import import _verified_catalog

    suffix = ".csv" if family == "csv" else ".qfx"
    declaration = definition(suffix, "fidelity_activity_csv_v1" if family == "csv" else "ofx_statement_file_v1")
    source = (
        csv_source(
            FIDELITY_ACTIVITY,
            [
                (
                    "1/2/2026",
                    "Fictional plan",
                    "PLAN-FAKE",
                    "BUY",
                    "Fictional activity",
                    "Fund Z",
                    "Employee",
                    "Self",
                    "0.0123456",
                    "12.34",
                )
            ],
        )
        if family == "csv"
        else investment_source()
        if family == "investment"
        else bank_source(xml=True)
    )
    catalog = _verified_catalog((declaration,))
    path = tmp_path / (family + ".sqlite")
    account = FinancialAccount(
        "explicit-account",
        "Fictional selected account",
        "asset",
        None,
        None,
        "account_total",
        "checking" if family == "bank" else "investment",
    )
    with ProfileStore.create(path) as store:
        with PreparedImportSession(source, catalog=catalog, suffix=suffix) as prepared:
            review = prepared.review(store)
            candidate = review.recognition.candidates[0]
            assert candidate.institution_key is None
            assert review.groups and all(
                group.suggested_account_id is None and not group.automatic for group in review.groups
            )
            assert candidate.row_count >= 1
            plan = prepare_import_accounts(
                review,
                tuple(ImportAccountChoice(group.group_id, account.id) for group in review.groups),
                candidate.parser_id,
                (account,),
            )
            prepared.select(plan)
            result = commit_import_accounts(store, prepared, catalog=catalog, plan=plan)
            assert result.status == "imported"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.source_account_bindings(hashlib.sha256(source).hexdigest())[0].ledger_account_id == account.id
    with ProfileStore.open(path, read_only=True) as store:
        saved = store.load_import(hashlib.sha256(source).hexdigest())
        assert saved.source == source
        assert saved.evidence.schema_version == 4


def test_original_cursor_offsets_account_for_crlf_unicode_and_integrity():
    source = (
        bank_source(xml=True).replace(b"Fictional merchant", "Fictional 😀 merchant".encode()).replace(b"\n", b"\r\n")
    )
    evidence = parse_structured(definition(), source, suffix=".ofx")
    field = next(field for field in evidence.payload.facts[0].fields if field.role == "description")
    span = field.locations[0]
    start, end = original_byte_selection(source, ".ofx", span.start, span.end)
    normalized = source.decode().replace("\r\n", "\n").replace("\r", "\n").encode("utf-16-le")
    assert normalized[2 * start : 2 * end].decode("utf-16-le") == field.raw
    with pytest.raises(ValueError):
        prepare_original_view(SimpleNamespace(source=source, definition=b"changed", evidence=evidence, suffix=".ofx"))


@pytest.mark.parametrize("parser_id", ["ofx_local_file", "qfx_local_file", "fidelity_retirement_csv"])
def test_all_committed_declarations_signed_workspace_interactive_and_unbound_import(tmp_path, parser_id):
    from pathlib import Path

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from parsetrail.core.data_catalog import key_id_for_public_key
    from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.structured_import import FIDELITY_ACTIVITY
    from parsetrail.core.workspace import Workspace
    from scripts.catalog_release import signed_catalog_bytes

    from devtools.parser_engine_pilot.structured_fixtures import csv_source, investment_source

    from .scoped_preferences_helpers import isolated_preferences

    fixtures = Path(__file__).parents[2] / "devtools/parser_engine_pilot/structured_definitions"
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    snapshot, signature, _ = signed_catalog_bytes(fixtures, private, release_sequence=1, source_revision="a" * 40)
    suffix = ".ofx" if parser_id == "ofx_local_file" else ".qfx" if parser_id == "qfx_local_file" else ".csv"
    source = (
        bank_source()
        if suffix == ".ofx"
        else investment_source()
        if suffix == ".qfx"
        else csv_source(
            FIDELITY_ACTIVITY,
            [
                (
                    "1/2/2026",
                    "Fictional plan",
                    "PLAN-FICTION",
                    "BUY",
                    "Fictional activity",
                    "Fund Z",
                    "Employee",
                    "Self",
                    "0.0123456",
                    "12.34",
                )
            ],
        )
    )
    product = "checking" if suffix == ".ofx" else "investment"

    def create(label):
        root = tmp_path / label
        root.mkdir()
        workspace = Workspace.create(
            root / "profile.db",
            root / "catalog",
            trusted_keys={key_id_for_public_key(public): public},
            preferences_paths=isolated_preferences(root / "preferences.json"),
        )
        workspace.catalog_cache.activate(snapshot, signature)
        path = root / ("fictitious" + suffix)
        path.write_bytes(source)
        return workspace, path

    workspace, path = create("interactive")

    def choose(_path, review):
        assert len(review.recognition.candidates) == 1
        assert review.recognition.candidates[0].parser_id == parser_id
        account = FinancialAccount("selected", "Fictional account", "asset", None, None, "account_total", product)
        return prepare_import_accounts(
            review,
            tuple(ImportAccountChoice(group.group_id, account.id) for group in review.groups),
            parser_id,
            (account,),
        )

    result = workspace.import_file(path, review_import=choose)
    assert result.status == "imported"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.load_import(result.source_sha256).source == source
        assert store.source_account_bindings(result.source_sha256)[0].ledger_account_id == "selected"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        queries = []
        store.connection.set_trace_callback(queries.append)
        (summary,) = store.document_summaries()
        store.connection.set_trace_callback(None)
        assert summary.document_kind == "structured_export"
        assert summary.bound_account_names == ("Fictional account",)
        assert summary.associated_account_ids == ("selected",)
        assert summary.has_identified_accounts and summary.association_complete
        expected_start = date(2026, 12, 1) if suffix in {".ofx", ".qfx"} else date(2026, 1, 2)
        assert summary.start == expected_start
        assert not any("SourceOriginals" in query for query in queries)
    workspace, path = create("unbound")
    result = workspace.import_file(path)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.load_import(result.source_sha256).source == source
        assert not store.financial_accounts()
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        (summary,) = store.document_summaries()
        assert summary.unassigned_source_accounts == 1
        assert not summary.association_complete


def test_ofx_card_signs_remain_raw_and_review_uses_existing_liability_convention(tmp_path):
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore

    source = (
        bank_source(xml=True)
        .replace(b"<STMTRS>", b"<CCSTMTRS>")
        .replace(b"</STMTRS>", b"</CCSTMTRS>")
        .replace(b"BANKACCTFROM", b"CCACCTFROM")
    )
    # One charge and one independently located payment; no sign normalization.
    start, end = source.index(b"<STMTTRN>"), source.index(b"</STMTTRN>") + len(b"</STMTTRN>")
    payment = (
        source[start:end]
        .replace(b"-12.3400", b"12.3400")
        .replace(b">DEBIT<", b">PAYMENT<")
        .replace(b"fictional-event-1", b"fictional-payment-2")
    )
    source = source[:end] + payment + source[end:]
    evidence = parse_structured(definition(), source, suffix=".ofx")
    assert [row.amount.minor for row in evidence.payload.rows] == [-1234, 1234]
    with ProfileStore.create(tmp_path / "card.sqlite") as store:
        store.import_source(source, definition(), evidence, suffix=".ofx")
        store.add_financial_account(
            FinancialAccount("card", "Fictional card", "liability", None, None, "account_total", "credit_card")
        )
        store.bind_source_account(evidence.source_sha256, "FAKE-ACCOUNT-A", "full", "card")
        from parsetrail.core.preferences import Preferences

        rows = store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())
        assert len(rows) == 2
        assert rows[0].amount_minor == -1234 and "expense" in rows[0].allowed_purposes
        assert rows[1].amount_minor == 1234 and "expense" not in rows[1].allowed_purposes
        assert rows[0].posting_candidate == "2026-12-01" and rows[0].date_provenance == "observed"


def test_retired_vanguard_intake_refuses_but_admitted_sql_evidence_remains_auditable(tmp_path, monkeypatch):
    from parsetrail.core import source_evidence as m
    from parsetrail.core import source_pipeline, structured_import
    from parsetrail.core.catalog_admission import admit_pilot_definition
    from parsetrail.core.format_recognition import recognize_catalog_source
    from parsetrail.core.profile_store import ProfileStore

    from devtools.parser_engine_pilot.structured_fixtures import csv_source

    from .test_catalog_import import _verified_catalog

    # Frozen synthetic output from the retired adapter, not a compatibility
    # parser. Its pre-retirement fingerprint protects the exact stored shape.
    columns = (
        ("Plan Number", "plan_id", "PLAN-FAKE", "text"),
        ("Plan Name", "plan_name", "Fictional plan", "text"),
        ("Fund Name", "security_name", "Fictional fund", "text"),
        ("Shares", "units", "2.000001", "decimal"),
        ("Price", "unit_price", "50.25", "decimal"),
        ("Total Value", "amount", "100000.00", "decimal"),
    )
    source = csv_source(
        tuple(name for name, *_ in columns) + ("",),
        [tuple(raw for _, _, raw, _ in columns) + ("",)],
    )
    declaration = definition(".csv", "vanguard_activity_csv_v1")
    digest = hashlib.sha256(source).hexdigest()
    unknown = m.DateValue(raw=None, iso=None, provenance="unknown", locations=())
    evidence = m.SourceEvidence(
        schema_version=4,
        source_sha256=digest,
        definition_sha256=hashlib.sha256(declaration).hexdigest(),
        parser_id="synthetic_structured_csv",
        definition_revision="1",
        engine_version="structured-facts-v1",
        extractor_version="python-csv-structured-v1",
        payload=m.StructuredExportPayload(
            kind="structured_export",
            activity_start=unknown,
            activity_end=unknown,
            rows=(),
            facts=(
                m.StructuredFactEvidence(
                    fact_id=hashlib.sha256(f"{digest}:structured-record-v1:1".encode()).hexdigest(),
                    occurrence=0,
                    fact_kind="position",
                    record_type="csv_position",
                    source_account="PLAN-FAKE",
                    source_account_form="opaque",
                    fields=tuple(
                        m.StructuredFieldEvidence(
                            role=role,
                            source_name=name,
                            value_kind=kind,
                            raw=raw,
                            **{kind: raw},
                            locations=(m.CsvCell(kind="csv_cell", row=2, column=column),),
                        )
                        for column, (name, role, raw, kind) in enumerate(columns, 1)
                    ),
                    noncandidate_reason="investment_interpretation_required",
                ),
            ),
            dispositions=(
                m.SourceDisposition(code="structured_table_header", location=m.CsvRow(kind="csv_row", row=1)),
            ),
        ),
    )
    fingerprint = extraction_fingerprint(evidence)
    assert fingerprint.hex() == "d705f711030db974d80fd3a1fe99ec4f78b3d21adc8274854e19d25e5cf6866c"
    path = tmp_path / "previously-admitted.db"
    with ProfileStore.create(path) as store:
        store.import_source(source, declaration, evidence, suffix=".csv")

    with pytest.raises(ValueError):
        admit_pilot_definition(declaration)
    with pytest.raises(ValueError):
        parse_structured(declaration, source, suffix=".csv")
    catalog = _verified_catalog((definition(".csv", "fidelity_activity_csv_v1"),))
    assert not recognize_catalog_source(source, catalog=catalog, suffix=".csv").candidates

    def no_decoder(*_args, **_kwargs):
        raise AssertionError("Retained SQL evidence must not invoke any parser")

    monkeypatch.setattr(structured_import, "parse_structured", no_decoder)
    monkeypatch.setattr(source_pipeline, "build_source_evidence", no_decoder)
    with ProfileStore.open(path, read_only=True) as store:
        saved = store.load_import(digest)
        assert saved.source == source and saved.definition == declaration
        assert saved.evidence == evidence and extraction_fingerprint(saved.evidence) == fingerprint
        original = store.load_original(digest)
        assert original.source == source and len(original.parsed_records) == 1
        assert original.parsed_records[0].record_type == "csv_position"
        assert len(original.parsed_records[0].fields) == 6
        assert not original.parsed_records_unavailable
        store.audit_profile()
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
