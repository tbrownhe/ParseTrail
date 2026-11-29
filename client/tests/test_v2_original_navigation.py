"""Selected source navigation preserves identities without acquiring write authority."""

import csv
import io
import sqlite3
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.source_evidence import CsvCell, CsvRow, PdfLine, XlsxCell
from parsetrail.core.v2_evidence_reference import ExtractionNodeRef, decode_source_allocation, encode_source_allocation
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_original_navigation import (
    MAX_REQUESTS,
    OriginalDocumentRequest,
    OriginalJournalRequest,
    OriginalNavigationError,
    OriginalNodeRequest,
    OriginalRowRequest,
    original_document_targets,
    transaction_original_targets,
)
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_storage_journals import insert_journal
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_reviewed_journal import DEFINITION, SOURCE
from .v2_institution_helpers import add_test_financial_account


@pytest.fixture
def imported(tmp_path):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with V2ProfileStore.create(tmp_path / "original-navigation.db") as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:travel", "Travel", "expense")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        yield store, evidence, tuple(source_observation_reference(evidence, r.row_id) for r in evidence.payload.rows)


def deny_cold_content(store):
    def authorize(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and (
            table in {"SourceOriginals", "Definitions"}
            and column == "content"
            or table == "JournalEntries"
            and column == "payload"
            or table == "LoanEvents"
            and column in {"manifest", "entry_versions"}
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    store.connection.set_authorizer(authorize)


def test_selected_rows_keep_same_document_distinct_locations_and_do_not_read_blobs(imported, monkeypatch):
    store, evidence, rows = imported
    monkeypatch.setattr(store, "load_import", lambda *_a, **_k: pytest.fail("loaded extraction graph"))
    deny_cold_content(store)
    sql = []
    store.connection.set_trace_callback(sql.append)
    changes = store.connection.total_changes
    result = store.transaction_original_targets(
        tuple(OriginalRowRequest(r, context=f"row {i}") for i, r in enumerate(rows))
    )
    store.connection.set_trace_callback(None)
    store.connection.set_authorizer(None)
    assert result.profile_id == store.profile_identity()
    assert not result.unavailable
    assert {t.row_id for t in result.targets} == set(rows)
    assert {t.source_sha256 for t in result.targets} == {evidence.source_sha256}
    assert {t.location.row for t in result.targets} == {2, 3}
    assert all(t.primary_location == CsvRow(kind="csv_row", row=t.location.row) for t in result.targets)
    assert {t.printed_amount_minor for t in result.targets} == {-400, 1000}
    assert {t.printed_description for t in result.targets} == {"Coffee", "Deposit"}
    assert store.connection.total_changes == changes
    assert len(sql) == 6  # BEGIN, identity, selected nodes, selected facts, locations, ROLLBACK.
    assert not store.connection.in_transaction
    duplicate = store.transaction_original_targets((OriginalRowRequest(rows[0]), OriginalRowRequest(rows[0])))
    assert len(duplicate.targets) == len([t for t in result.targets if t.row_id == rows[0]])
    sql.clear()
    store.connection.set_trace_callback(sql.append)
    bounded = store.transaction_original_targets((OriginalRowRequest(rows[0]),) * MAX_REQUESTS)
    store.connection.set_trace_callback(None)
    assert bounded.targets == duplicate.targets and len(sql) == 6


def test_node_document_and_invalid_request_boundaries(imported):
    store, evidence, rows = imported
    row = decode_source_allocation(rows[0])
    result = store.transaction_original_targets(
        (OriginalNodeRequest(row), OriginalDocumentRequest(evidence.source_sha256))
    )
    assert any(t.row_id == rows[0] for t in result.targets)
    assert any(t.row_id is None and t.location is None for t in result.targets)
    for requests, message in [
        ((OriginalRowRequest(rows[0], "0" * 64),), "source_mismatch"),
        ((OriginalRowRequest("bare-logical-id"),), "invalid_row"),
        ((OriginalNodeRequest("bad"),), "invalid_node"),
        ((OriginalJournalRequest(1),), "invalid_journal"),
        ((OriginalDocumentRequest("bad"),), "invalid_source"),
        ((None,), "invalid_request"),
        ((), "request_limit"),
        ((OriginalRowRequest(rows[0]),) * (MAX_REQUESTS + 1), "request_limit"),
        ([OriginalRowRequest(rows[0])], "request_limit"),
    ]:
        with pytest.raises(OriginalNavigationError, match=message):
            store.transaction_original_targets(requests)
    missing = store.transaction_original_targets(
        (
            OriginalRowRequest(
                encode_source_allocation(ExtractionNodeRef(evidence.source_sha256, "0" * 64, row.logical_id))
            ),
        )
    )
    assert not missing.targets and "exact retained" in missing.unavailable[0]
    document = store.transaction_original_targets((OriginalDocumentRequest("f" * 64),))
    assert not document.targets and "unavailable" in document.unavailable[0]


def test_journal_allocations_and_explicit_correction_support(imported):
    store, _evidence, rows = imported
    key = store.post_reviewed_cash_category(rows[0], "expense:food", reason="Reviewed synthetic coffee")
    corrected = store.correct_reviewed_cash_category(key, "expense:travel", reason="Reviewed synthetic category")
    reversal = store.connection.execute(
        "SELECT r.key FROM JournalCorrections c JOIN JournalEntries r ON r.entry_id=c.reversal_id"
    ).fetchone()[0]
    deny_cold_content(store)
    for entry in (key, corrected, reversal):
        result = store.transaction_original_targets((OriginalJournalRequest(entry),))
        assert {t.row_id for t in result.targets} == {rows[0]}
        assert all(any("correction or reversal" in q for q in t.qualifications) for t in result.targets)
    store.connection.set_authorizer(None)


def test_derived_loan_journal_uses_retained_raw_components_and_separate_sources(tmp_path):
    from .test_v2_loan_payments import _post, _profile

    path = tmp_path / "loan.db"
    bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        event = _post(store, bank, rows)
        deny_cold_content(store)
        result = store.transaction_original_targets(tuple(OriginalJournalRequest(key) for key in event.entry_keys))
        assert {t.row_id for t in result.targets} == {bank, *rows}
        assert {t.suffix for t in result.targets} == {".pdf", ".csv"}
        assert all(t.printed_amount_minor == -22000 for t in result.targets)
        assert all(t.location is not None for t in result.targets)
        store.connection.set_authorizer(None)


def test_origination_journals_follow_source_uses_and_keep_authored_journal_distinct(tmp_path):
    from .test_v2_origination import origination_profile, preview

    path = tmp_path / "origination.db"
    bank, row = origination_profile(path)
    with V2ProfileStore.open(path) as store:
        event = store.post_loan_origination(preview(store, row, bank, value=1500000))
        deny_cold_content(store)
        result = store.transaction_original_targets(tuple(OriginalJournalRequest(key) for key in event.entry_keys))
        assert {t.row_id for t in result.targets} == {bank, row}
        assert {t.printed_amount_minor for t in result.targets} == {-500000, 1000000}
        assert all(any("reviewed or derived" in q for q in t.qualifications) for t in result.targets)
        for key in event.entry_keys:
            selected = store.transaction_original_targets((OriginalJournalRequest(key),))
            assert selected.targets and not selected.unavailable
        store.connection.set_authorizer(None)


def test_source_opening_without_retained_source_link_is_not_guessed_from_current_account(tmp_path):
    from .test_v2_opening_corrections import _profile, _review

    path = tmp_path / "opening.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        _review(store, evidence)
        entry = store.post_reviewed_opening("cash")
        deny_cold_content(store)
        result = store.transaction_original_targets((OriginalJournalRequest(entry.entry_key),))
        assert not result.targets
        assert result.unavailable == ("This source-derived journal entry has no retained original link.",)
        store.connection.set_authorizer(None)


def test_cancellation_and_snapshot_ownership(imported):
    store, _evidence, rows = imported
    with pytest.raises(OriginalNavigationError, match="cancelled"):
        store.transaction_original_targets((OriginalRowRequest(rows[0]),), cancelled=lambda: True)
    assert not store.connection.in_transaction
    checks = 0

    def cancel_later():
        nonlocal checks
        checks += 1
        return checks == 5

    with pytest.raises(OriginalNavigationError, match="cancelled"):
        store.transaction_original_targets((OriginalRowRequest(rows[0]),), cancelled=cancel_later)
    assert not store.connection.in_transaction
    with transaction_scope(store):
        store.transaction_original_targets((OriginalRowRequest(rows[0]),))
        assert store.connection.in_transaction


def test_manual_journal_is_explicit_and_multiple_allocations_are_not_collapsed(imported):
    store, _evidence, rows = imported
    # Synthetic normalized journals exercise read provenance, not posting policy.
    with transaction_scope(store, write=True):
        for key, allocations, origin in (
            ("manual:test", (), "manual"),
            (
                "multiple:test",
                tuple(Allocation(r, value) for r, value in zip(rows, (-400, 1000), strict=True)),
                "imported",
            ),
        ):
            insert_journal(
                store.connection,
                JournalEntry(
                    key,
                    key,
                    date(2026, 10, 3),
                    "Synthetic projection",
                    (Posting("cash", 600, allocations), Posting("expense:food", -600)),
                    origin,
                    True,
                    "Synthetic test",
                ),
            )
    result = store.transaction_original_targets((OriginalJournalRequest("manual:test"),))
    assert not result.targets and "manual" in result.unavailable[0]
    result = store.transaction_original_targets((OriginalJournalRequest("multiple:test"),))
    assert {t.row_id for t in result.targets} == set(rows)
    assert {t.location.row for t in result.targets} == {2, 3}


def test_location_result_limit_refuses_without_returning_partial_targets(historical):
    from parsetrail.core.v2_original_navigation import MAX_TARGETS

    historical.connection.executemany(
        "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (1,12,?,'pdf_line',2,?)",
        ((i + 1, i + 2) for i in range(MAX_TARGETS)),
    )
    reference = encode_source_allocation(ExtractionNodeRef("a" * 64, "b" * 64, "d" * 64))
    with pytest.raises(OriginalNavigationError, match="result_limit"):
        transaction_original_targets(historical, (OriginalRowRequest(reference),))
    assert not historical.connection.in_transaction


def test_direct_csv_record_and_cell_semantics_preserve_multiline_and_header():
    source = 'Date,Description,Amount\r\n2026-01-01,"First\ncontinuation",1\r\n2026-01-02,Next,2\r\n'
    records = tuple(csv.reader(io.StringIO(source, newline="")))
    assert records[1][1] == "First\ncontinuation" and records[2][1] == "Next"
    targets = original_document_targets(
        "a" * 64,
        ".csv",
        (CsvRow(kind="csv_row", row=1), CsvCell(kind="csv_cell", row=2, column=2), CsvRow(kind="csv_row", row=3)),
    )
    assert [t.location.row for t in targets] == [1, 2, 3]
    assert targets[1].location.column == 2
    assert records[targets[1].location.row - 1][targets[1].location.column - 1] == "First\ncontinuation"


def test_direct_locations_refuse_invented_pages_and_truthfully_qualify_unsupported_formats():
    targets = original_document_targets("a" * 64, ".pdf", (PdfLine.model_construct(kind="pdf_line", page=0, line=1),))
    assert targets[0].location is None and "invalid" in targets[0].qualifications[0]
    targets = original_document_targets("a" * 64, ".pdf", ())
    assert targets[0].location is None and "No usable" in targets[0].qualifications[0]
    targets = original_document_targets("a" * 64, ".pdf", (CsvRow(kind="csv_row", row=2),))
    assert targets[0].location is None
    targets = original_document_targets("a" * 64, ".xlsx", (XlsxCell(kind="xlsx_cell", sheet="Data", row=2, column=1),))
    assert targets[0].location.sheet == "Data" and "no in-app" in targets[0].qualifications[0]


def test_direct_primary_uses_explicit_fragment_order_without_discarding_support():
    header = PdfLine(kind="pdf_line", page=1, line=2)
    transaction = PdfLine(kind="pdf_line", page=4, line=8)
    continuation = PdfLine(kind="pdf_line", page=2, line=1)
    locations = (header, continuation, transaction)
    targets = original_document_targets("a" * 64, ".pdf", locations, primary_locations=(transaction, continuation))
    assert tuple(t.location for t in targets) == locations
    assert all(t.primary_location == transaction for t in targets)
    assert all(t.primary_location is None for t in original_document_targets("a" * 64, ".pdf", locations))
    invalid = PdfLine.model_construct(kind="pdf_line", page=0, line=1)
    targets = original_document_targets("a" * 64, ".pdf", locations, primary_locations=(invalid, transaction))
    assert all(t.primary_location == transaction for t in targets)
    targets = original_document_targets("a" * 64, ".pdf", locations, primary_locations=(CsvRow(kind="csv_row", row=2),))
    assert all(t.primary_location is None and any("transaction-row" in q for q in t.qualifications) for t in targets)
    for primary in ([transaction], (transaction,) * 1025):
        with pytest.raises(OriginalNavigationError, match="location_limit"):
            original_document_targets("a" * 64, ".pdf", locations, primary_locations=primary)


def test_synchrony_date_header_support_does_not_become_transaction_primary(tmp_path):
    from parsetrail.core.v2_synchrony_source_output import from_synchrony_table

    from devtools.parser_engine_pilot.test_synchrony_source_output import DEFINITION, SOURCE, channels

    table, text = channels()
    # Real converter output, with public synthetic transaction channels on page
    # two and the complete date derivation's printed balances still on page one.
    table = replace(
        table,
        pages=(table.pages[0], replace(table.pages[0], page=2)),
        rows=tuple(replace(row, page=2) for row in table.rows),
    )
    text = replace(
        text,
        page_count=2,
        lines=tuple(replace(line, page=2) if line.normalized.startswith("12/31 REF") else line for line in text.lines),
    )
    evidence = from_synchrony_table(DEFINITION, table, text)
    row = evidence.payload.accounts[0].rows[0]
    assert {location.page for location in row.date.locations} == {1, 2}
    assert {fragment.location.page for fragment in row.fragments} == {2}
    with V2ProfileStore.create(tmp_path / "synchrony-navigation.db") as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".pdf")
        deny_cold_content(store)
        changes, sql = store.connection.total_changes, []
        store.connection.set_trace_callback(sql.append)
        result = store.transaction_original_targets(
            (OriginalRowRequest(source_observation_reference(evidence, row.row_id)),)
        )
        store.connection.set_trace_callback(None)
        store.connection.set_authorizer(None)
        assert {target.location.page for target in result.targets} == {1, 2}
        assert all(target.primary_location == row.fragments[0].location for target in result.targets)
        assert all(target.printed_date is None for target in result.targets)
        assert store.connection.total_changes == changes and len(sql) == 6


@pytest.fixture
def historical():
    """Minimal disposable relational fixture: two revisions share one logical ID."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.executescript("""
        CREATE TABLE Sources(id INTEGER PRIMARY KEY,sha256 BLOB,suffix TEXT);
        CREATE TABLE SourceOriginals(source_id INTEGER,content BLOB);
        CREATE TABLE SourceExtractions(id INTEGER PRIMARY KEY,source_id INTEGER,canonical_sha256 BLOB);
        CREATE TABLE SourceFactNodes(node_id INTEGER PRIMARY KEY,extraction_id INTEGER,logical_id BLOB,kind TEXT);
        CREATE TABLE SourceObservations(row_id INTEGER PRIMARY KEY,observed_date TEXT,date_provenance TEXT,
          amount_minor INTEGER,amount_provenance TEXT,description_text TEXT,description_provenance TEXT);
        CREATE TABLE SourceObservationFragments(fragment_id INTEGER,row_id INTEGER,ordinal INTEGER);
        CREATE TABLE SourceObservationComponents(component_id INTEGER,row_id INTEGER,ordinal INTEGER);
        CREATE TABLE SourceFactLocations(node_id INTEGER,field_code INTEGER,ordinal INTEGER,kind TEXT,
          page INTEGER,line INTEGER,end_line INTEGER,row INTEGER,column INTEGER,sheet TEXT,start INTEGER,end INTEGER,
          location_ordinal INTEGER,x0 REAL,y0 REAL,x1 REAL,y1 REAL,sha256 BLOB,fingerprint_version TEXT);
    """)
    connection.execute("INSERT INTO Sources VALUES (1,?,'.pdf')", (bytes.fromhex("a" * 64),))
    connection.execute("INSERT INTO SourceOriginals VALUES (1,?)", (b"synthetic",))
    for i, extraction in enumerate(("b" * 64, "c" * 64), start=1):
        connection.execute("INSERT INTO SourceExtractions VALUES (?,1,?)", (i, bytes.fromhex(extraction)))
        connection.execute("INSERT INTO SourceFactNodes VALUES (?,?,?,'observation')", (i, i, bytes.fromhex("d" * 64)))
        connection.execute(
            "INSERT INTO SourceObservations VALUES (?,'2026-01-01','observed',-100,'observed','Printed','observed')",
            (i,),
        )
        connection.execute(
            "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (?,12,0,'pdf_line',?,1)",
            (i, i * 2),
        )
    try:
        yield SimpleNamespace(connection=connection, profile_identity=lambda: "disposable-profile")
    finally:
        connection.close()


def test_historical_identity_and_continuation_locations_never_use_another_extraction(historical):
    first = encode_source_allocation(ExtractionNodeRef("a" * 64, "b" * 64, "d" * 64))
    second = encode_source_allocation(ExtractionNodeRef("a" * 64, "c" * 64, "d" * 64))
    historical.connection.execute("INSERT INTO SourceObservationFragments VALUES (3,1,0)")
    historical.connection.execute(
        "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (3,12,0,'pdf_line',5,1)"
    )
    result = transaction_original_targets(historical, (OriginalRowRequest(first), OriginalRowRequest(second)))
    assert [(t.row_id, t.location.page) for t in result.targets] == [(first, 2), (first, 5), (second, 4)]
    assert all(t.primary_location.page == 5 for t in result.targets if t.row_id == first)
    assert all(t.primary_location is None for t in result.targets if t.row_id == second)
    # Invalid locations do not shift an occurrence to page 1 or another revision.
    historical.connection.execute("UPDATE SourceFactLocations SET page=0 WHERE node_id=2")
    result = transaction_original_targets(historical, (OriginalRowRequest(second),))
    assert result.targets[0].location is None and "invalid" in result.targets[0].qualifications[0]
    historical.connection.execute("DELETE FROM SourceFactLocations WHERE node_id=2")
    result = transaction_original_targets(historical, (OriginalRowRequest(second),))
    assert result.targets[0].location is None and "No usable" in result.targets[0].qualifications[0]


def test_fragment_order_and_observed_description_fallback_do_not_use_supporting_pages(historical):
    first = encode_source_allocation(ExtractionNodeRef("a" * 64, "b" * 64, "d" * 64))
    connection = historical.connection
    connection.executemany("INSERT INTO SourceObservationFragments VALUES (?,1,?)", ((3, 0), (4, 1)))
    connection.executemany(
        "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (?,12,0,'pdf_line',?,1)",
        ((3, 6), (4, 3)),
    )
    connection.execute(
        "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (1,10,0,'pdf_line',4,8)"
    )
    targets = transaction_original_targets(historical, (OriginalRowRequest(first),)).targets
    assert {target.location.page for target in targets} == {2, 3, 4, 6}
    assert all(target.primary_location.page == 6 for target in targets)
    connection.execute("UPDATE SourceFactLocations SET page=0 WHERE node_id IN (3,4)")
    targets = transaction_original_targets(historical, (OriginalRowRequest(first),)).targets
    assert all(target.primary_location == PdfLine(kind="pdf_line", page=4, line=8) for target in targets)
    connection.execute("UPDATE SourceObservations SET description_provenance='derived' WHERE row_id=1")
    targets = transaction_original_targets(historical, (OriginalRowRequest(first),)).targets
    assert all(target.primary_location is None and target.printed_description is None for target in targets)
    assert all(any("transaction-row" in qualification for qualification in target.qualifications) for target in targets)


def test_component_node_keeps_its_own_location_without_parent_transaction_primary(historical):
    connection = historical.connection
    connection.execute("INSERT INTO SourceFactNodes VALUES (3,1,?,'component')", (bytes.fromhex("e" * 64),))
    connection.execute("INSERT INTO SourceObservationComponents VALUES (3,1,0)")
    connection.execute(
        "INSERT INTO SourceFactLocations(node_id,field_code,ordinal,kind,page,line) VALUES (3,7,0,'pdf_line',7,9)"
    )
    result = transaction_original_targets(
        historical, (OriginalNodeRequest(ExtractionNodeRef("a" * 64, "b" * 64, "e" * 64)),)
    )
    assert len(result.targets) == 1
    assert result.targets[0].primary_location == result.targets[0].location == PdfLine(kind="pdf_line", page=7, line=9)
