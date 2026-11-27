"""Citi output keeps both source channels and refuses changed printed money."""

import hashlib
import json
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_channel_occurrences import Candidate
from parsetrail.core.v2_citi_channels import CitiResolution, ResolvedRow
from parsetrail.core.v2_citi_evidence import CitiEvidence
from parsetrail.core.v2_citi_layout import EVIDENCE_ENGINE_VERSION
from parsetrail.core.v2_citi_source_dispositions import DatedLineDisposition
from parsetrail.core.v2_citi_source_output import CitiOutputError, from_citi
from parsetrail.core.v2_citi_statement_header import CitiStatementHeader, PrintedBalance
from parsetrail.core.v2_citi_table import CitiTableEvidence, CitiTablePage, CitiTableRow
from parsetrail.core.v2_citi_table_candidates import CitiTableCandidates
from parsetrail.core.v2_table_continuations import JoinedTableRow, RawTableRow

from devtools.parser_engine_pilot.citi_authoring import DEFINITION_BYTES, DEFINITION_SHA256


def sample() -> CitiEvidence:
    raw_period = "Billing Period: 01/01/26-01/31/26"
    cells = ("01/02", "01/02", "SHOP", "$10.00")
    day = date(2026, 1, 2)
    table = Candidate(day, day, -1000, "SHOP", "table", 1, 1)
    text = Candidate(day, day, -1000, "SHOP", "text", 1, 1)
    return CitiEvidence(
        source_sha256="a" * 64,
        definition_sha256=DEFINITION_SHA256,
        engine_version=EVIDENCE_ENGINE_VERSION,
        simple_text_pages=("01/02 01/02 SHOP $10.00",),
        header=CitiStatementHeader(
            date(2026, 1, 1),
            date(2026, 1, 31),
            (0, len(raw_period)),
            "1234",
            ((1, 1),),
            PrintedBalance(1, 1, "$100.00", -10000),
            PrintedBalance(1, 1, "$110.00", -11000),
        ),
        table_evidence=CitiTableEvidence(
            1,
            "a" * 64,
            "test",
            "test-pdfplumber",
            raw_period,
            (CitiTablePage(1, "table", (0.0, 0.0, 10.0, 10.0), (0.0, 2.0, 4.0, 6.0, 10.0), False),),
            (CitiTableRow(1, 1, (0.0, 0.0, 10.0, 10.0), None, cells, "table"),),
            False,
            False,
        ),
        table_candidates=CitiTableCandidates(
            (table,),
            (JoinedTableRow((RawTableRow(1, 1, cells),), "SHOP", "$10.00"),),
        ),
        text_candidates=(text,),
        fee_candidates=(),
        resolution=CitiResolution((ResolvedRow(table, (table, text), "table"),), (), 0, True),
        dated_lines=(DatedLineDisposition(1, 1, 1, "simple_text"),),
        money_lines=(),
        dated_start_row_bijection=True,
    )


def test_statement_output_roundtrip_preserves_source_copies() -> None:
    output = from_citi(sample(), DEFINITION_BYTES)
    assert SourceEvidence.model_validate_json(output.model_dump_json()) == output
    account = output.payload.accounts[0]
    assert account.source_identity_form == "last_four"
    assert account.identity_locations[0].page == 1
    assert output.payload.capture_verified is False
    assert output.payload.independent_balance_verified is True
    assert account.opening.minor == -10000 and account.closing.minor == -11000
    row = account.rows[0]
    assert row.amount.raw == "$10.00" and row.amount.minor == -1000
    assert row.date.provenance == "derived"
    assert [fragment.channel for fragment in row.fragments] == ["table", "text"]
    assert row.fragments[0].raw_values == ("01/02", "01/02", "SHOP", "$10.00")
    assert [item.code for item in output.payload.dispositions] == ["dated_simple_text"]


def test_single_printed_date_is_an_assumed_posting_date() -> None:
    source = sample()
    cells = ("01/02", "", "SHOP", "$10.00")
    source = replace(
        source,
        simple_text_pages=("01/02 SHOP $10.00",),
        table_evidence=replace(
            source.table_evidence,
            rows=(replace(source.table_evidence.rows[0], raw_cells=cells),),
        ),
        table_candidates=replace(
            source.table_candidates,
            groups=(JoinedTableRow((RawTableRow(1, 1, cells),), "SHOP", "$10.00"),),
        ),
    )
    row = from_citi(source, DEFINITION_BYTES).payload.accounts[0].rows[0]
    assert row.date.iso == "2026-01-02" and row.date.provenance == "assumed"
    assert row.transaction_date.iso == "2026-01-02"


def test_other_page_text_is_visible_but_unknown_money_or_dated_starts_refuse() -> None:
    source = replace(sample(), simple_text_pages=("01/02 01/02 SHOP $10.00\nGeneral notice",))
    output = from_citi(source, DEFINITION_BYTES)
    assert output.payload.capture_verified is False
    assert [(item.code, item.location.line, item.raw_values) for item in output.payload.dispositions] == [
        ("dated_simple_text", 1, ("01/02 01/02 SHOP $10.00",)),
        ("unclassified_page_text", 2, ("General notice",)),
    ]
    for extra in ("Offer $2.00", "01/03 Unresolved detail"):
        source = replace(sample(), simple_text_pages=(f"01/02 01/02 SHOP $10.00\n{extra}",))
        with pytest.raises(CitiOutputError, match="unlocated_financial_text_line"):
            from_citi(source, DEFINITION_BYTES)


def test_changed_printed_amount_is_refused() -> None:
    source = sample()
    changed = replace(
        source,
        table_evidence=replace(
            source.table_evidence,
            rows=(replace(source.table_evidence.rows[0], raw_cells=("01/02", "01/02", "SHOP", "$11.00")),),
        ),
        table_candidates=replace(
            source.table_candidates,
            groups=(JoinedTableRow((RawTableRow(1, 1, ("01/02", "01/02", "SHOP", "$11.00")),), "SHOP", "$11.00"),),
        ),
    )
    with pytest.raises(CitiOutputError, match="source_amount_mismatch"):
        from_citi(changed, DEFINITION_BYTES)


def test_supplied_citi_definition_revision_is_preserved_in_output() -> None:
    changed = json.loads(DEFINITION_BYTES)
    changed["revision"] = "pilot-3"
    definition = json.dumps(changed).encode("utf-8")
    digest = hashlib.sha256(definition).hexdigest()
    evidence = replace(sample(), definition_sha256=digest)
    with pytest.raises(CitiOutputError, match="source_contract"):
        from_citi(evidence, DEFINITION_BYTES)
    output = from_citi(evidence, definition)
    assert output.definition_revision == "pilot-3"
    assert output.definition_sha256 == digest


def test_complete_adapter_splits_each_page_once_including_exterior_inventory() -> None:
    source = sample()
    raw = "01/02 01/02 SHOP $10.00\n  General notice  \n"
    expected = from_citi(replace(source, simple_text_pages=(raw,)), DEFINITION_BYTES).model_dump_json()
    calls = []

    class CountedPage(str):
        def splitlines(self):
            calls.append(True)
            return super().splitlines()

    actual = from_citi(replace(source, simple_text_pages=(CountedPage(raw),)), DEFINITION_BYTES)
    assert actual.model_dump_json() == expected
    assert calls == [True]
    assert actual.payload.dispositions[-1].raw_values == ("  General notice  ",)


def test_adapter_checks_cancellation_during_source_copy_construction(monkeypatch) -> None:
    from parsetrail.core import v2_citi_source_output as adapter
    from parsetrail.core.v2_channel_occurrences import OccurrenceError

    stopped = False
    original = adapter._raw_line

    def stop_after_lookup(*args):
        nonlocal stopped
        value = original(*args)
        stopped = True
        return value

    monkeypatch.setattr(adapter, "_raw_line", stop_after_lookup)
    with pytest.raises(OccurrenceError, match="cancelled"):
        from_citi(sample(), DEFINITION_BYTES, cancelled=lambda: stopped)
