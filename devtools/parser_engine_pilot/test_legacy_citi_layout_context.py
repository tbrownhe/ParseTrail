"""Exact dated credit-term contexts do not admit malformed transaction starts."""

import hashlib

import pytest
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_legacy_citi_lines import LegacyCitiError, parse_legacy_citi
from parsetrail.core.v2_pdf_lines import page_lines

from devtools.parser_engine_pilot.test_legacy_citi_lines import DEFINITION

HEADER = "          Date  Date Description                   Amount"
PERIOD = (
    "Account number ending in: 1234",
    "Billing Period: 01/01/26-01/31/26",
    "Previous balance $100.00",
    "New balance $90.00",
)
OFFER = "                01/05 OFFER 01 PROMOTIONAL APR ENDED -$20.00"
EXPIRY = "                     01/05/25"
PURCHASE = "          01/10 01/09 FOREIGN PURCHASE $10.00"
NOTICE = (
    "           Cash advances on new transactions will change on",
    "           02/01/2026 , we are changing the APR for cash advances to                  Interest: $2.00",
    "           19.99% . This APR will apply to new advances",
)


def evidence(*rows, before=()):
    lines = page_lines(
        b"public-citi-layout",
        ("\n".join((*PERIOD, *before, HEADER, *rows, PURCHASE)),),
        extraction_library="pdfplumber-bounded-layout-default-v1",
    )
    return parse_legacy_citi(DEFINITION, lines), lines


def test_ended_offer_full_date_is_located_context_not_a_new_transaction():
    output, lines = evidence(OFFER, EXPIRY)
    assert SourceEvidence.model_validate_json(output.model_dump_json()) == output
    account = output.payload.accounts[0]
    assert [row.amount.minor for row in account.rows] == [2000, -1000]
    assert account.rows[0].description.text == "OFFER 01 PROMOTIONAL APR ENDED"
    (proof,) = [item for item in output.payload.dispositions if item.supporting_locations]
    assert proof.raw_values == (EXPIRY,)
    assert proof.location.line == 7
    assert [item.line for item in proof.supporting_locations] == [6, 5]
    assert output.schema_version == 3 and "geometry" not in output.extractor_version
    assert output.payload.independent_balance_verified and not output.payload.capture_verified
    # New source-role engine preserves the previous financial occurrence namespace.
    row = account.rows[0]
    expected = f"{output.definition_sha256}:legacy-citi-lines-pilot-4:{lines.lines[5].line_id}"
    assert row.row_id == hashlib.sha256(expected.encode()).hexdigest()
    assert row.fragments[0].raw_values == (lines.lines[5].raw,)


@pytest.mark.parametrize("date", ["01/05/2025", "01/05/25"])
def test_valid_ended_offer_date_typography(date):
    output, _ = evidence(OFFER, " " * 21 + date)
    assert len(output.payload.accounts[0].rows) == 2


@pytest.mark.parametrize(
    "offer,expiry",
    [
        (OFFER.replace("ENDED", "UNKNOWN"), EXPIRY),
        (OFFER, EXPIRY.lstrip()),
        (OFFER, EXPIRY.replace("01/05/25", "02/30/25")),
        (OFFER, EXPIRY + " Unknown activity"),
        (OFFER, EXPIRY + " $1.00"),
        (OFFER.replace("-$20.00", ""), EXPIRY),
    ],
)
def test_unproved_full_dates_still_refuse(offer, expiry):
    with pytest.raises(LegacyCitiError, match="unresolved_dated_start"):
        evidence(offer, expiry)


def test_apr_notice_needs_both_adjacent_anchors_before_the_header():
    output, _ = evidence("                01/05 AUTOPAY -$20.00", before=NOTICE)
    (proof,) = [item for item in output.payload.dispositions if item.supporting_locations]
    assert proof.raw_values == (NOTICE[1],) and len(proof.supporting_locations) == 3
    assert len(output.payload.accounts[0].rows) == 2
    for changed in (
        ("           Unknown account context", *NOTICE[1:]),
        (*NOTICE[:2], "           Unknown account context"),
        (NOTICE[0], NOTICE[1].replace("02/01/2026", "02/30/2026"), NOTICE[2]),
    ):
        with pytest.raises(LegacyCitiError, match="unresolved_dated_start"):
            evidence("                01/05 AUTOPAY -$20.00", before=changed)
    with pytest.raises(LegacyCitiError, match="unresolved_dated_start"):
        evidence(*NOTICE, "                01/05 AUTOPAY -$20.00")


def test_exact_parallel_annual_purchase_label_requires_the_right_column():
    financial = "          01/05 01/05 PUBLIC MERCHANT".ljust(51) + "-$20.00"
    output, _ = evidence(financial + " Minimum annual purchases: $500")
    row = output.payload.accounts[0].rows[0]
    assert row.amount.minor == 2000 and row.description.text == "PUBLIC MERCHANT"
    (proof,) = [item for item in output.payload.dispositions if item.supporting_locations]
    assert proof.raw_values == ("Minimum annual purchases: $500",)
    assert proof.supporting_locations[0].line == 5
    assert "Minimum annual purchases:" in row.fragments[0].raw_values[0]
    for tail in ("Unknown $500", "Minimum annual purchases $500", "Minimum annual purchases: $500 $2.00"):
        with pytest.raises(LegacyCitiError, match="ambiguous_parallel_money"):
            evidence(financial + " " + tail)


def test_annual_purchase_label_left_of_the_declared_amount_column_is_not_separated():
    financial = "          01/05 01/05 PUBLIC MERCHANT".ljust(51) + "-$20.00 Minimum annual purchases: $500"
    shifted_header = HEADER[: HEADER.index("Amount")].ljust(100) + "Amount"
    source = page_lines(
        b"public-column-conflict",
        ("\n".join((*PERIOD, shifted_header, financial, PURCHASE)),),
        extraction_library="pdfplumber-bounded-layout-default-v1",
    )
    with pytest.raises(LegacyCitiError, match="ambiguous_parallel_money"):
        parse_legacy_citi(DEFINITION, source)
