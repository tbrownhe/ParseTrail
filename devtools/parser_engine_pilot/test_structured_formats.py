"""Finite adapters, exact source facts and adversarial local file refusals."""

import pytest
from parsetrail.core.extraction_canonical import extraction_fingerprint
from parsetrail.core.structured_import import FIDELITY_ACTIVITY, parse_structured
from parsetrail.core.structured_values import exact_decimal, exact_minor

from devtools.parser_engine_pilot.structured_fixtures import (
    bank_source,
    csv_source,
    definition,
    investment_position_source,
    investment_source,
)


@pytest.mark.parametrize("xml", [False, True])
def test_ofx_cash_is_exact_located_and_distinct_from_control_balance(xml):
    source = bank_source(xml=xml, records=2)
    evidence = parse_structured(definition(), source, suffix=".ofx")
    assert evidence.schema_version == 4
    assert len(evidence.payload.rows) == 2
    cash = [fact for fact in evidence.payload.facts if fact.fact_kind == "monetary_activity"]
    assert [row.amount.minor for row in evidence.payload.rows] == [-1234, -1234]
    assert len({fact.fact_id for fact in cash}) == 2
    assert [fact.occurrence for fact in cash] == [0, 1]
    assert len([fact for fact in evidence.payload.facts if fact.fact_kind == "control_balance"]) == 1
    assert not evidence.payload.coverage_verified
    for fact in cash:
        field = next(field for field in fact.fields if field.role == "amount")
        span = field.locations[0]
        assert source[span.start : span.end].decode() == field.raw == "-12.3400"
        assert field.decimal == "-12.3400"
    assert "SYNTHETIC_SECRET_MUST_NOT_DISTILL" not in evidence.model_dump_json()


@pytest.mark.parametrize(
    ("amount", "currency", "correction", "reason"),
    [
        ("1.2300", "USD", False, "projected_cash_observation"),
        ("-10.0000", "USD", False, "projected_cash_observation"),
        ("1.234", "USD", False, "amount_not_exact_minor"),
        ("1.23", None, False, "currency_unknown"),
        ("1.23", "EUR", False, "unsupported_currency"),
        ("1.23", "USD", True, "source_correction_requires_review"),
        ("1e999999999", "USD", False, "invalid_source_field"),
    ],
)
def test_no_rounding_currency_inference_or_automatic_correction(amount, currency, correction, reason):
    evidence = parse_structured(
        definition(), bank_source(amount=amount, currency=currency, correction=correction), suffix=".ofx"
    )
    fact = evidence.payload.facts[0]
    assert fact.noncandidate_reason == reason
    assert bool(evidence.payload.rows) == (reason == "projected_cash_observation")
    if correction:
        assert {field.role for field in fact.fields} >= {
            "transaction_id",
            "corrected_transaction_id",
            "correction_action",
        }


def test_investment_total_is_never_cash_and_quantity_is_exact():
    evidence = parse_structured(definition(), investment_source(), suffix=".ofx")
    assert not evidence.payload.rows
    fact = evidence.payload.facts[0]
    assert fact.fact_kind == "security_activity"
    assert next(field.decimal for field in fact.fields if field.role == "units") == "2.000001"
    assert next(field.decimal for field in fact.fields if field.role == "unit_price") == "6.169996915"


def test_qfx_positions_remain_distinct_from_cash_and_do_not_supply_activity_dates():
    result = parse_structured(definition(".qfx"), investment_position_source(), suffix=".qfx")
    fact = result.payload.facts[0]
    assert fact.fact_kind == "position" and fact.source_account_form == "full"
    assert fact.currency == "USD" and not result.payload.rows
    assert result.payload.activity_start.provenance == "unknown"
    assert next(field.decimal for field in fact.fields if field.role == "amount") == "100000.00"


def test_fidelity_csv_plan_wrapper_remains_nonposting():
    source = csv_source(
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
                "(12.34)",
            )
        ],
    )
    result = parse_structured(definition(".csv", "fidelity_activity_csv_v1"), source, suffix=".csv")
    assert result.payload.activity_start.iso == "2026-01-02"
    assert next(field.decimal for field in result.payload.facts[0].fields if field.role == "amount") == "-12.34"


def test_supported_format_canonical_outputs_are_unchanged_by_csv_retirement():
    source = csv_source(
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
                "(12.34)",
            )
        ],
    )
    cases = (
        (definition(), bank_source(), ".ofx", "04a994605d0ede0a8dbe78b24d80bfd990edc0881c7124f0cbd02812d1e20f3f"),
        (
            definition(),
            bank_source(xml=True),
            ".ofx",
            "9879e6b331d618a03dcea030f699d3931667a553e2b1f4b85d7e78b1c3451dc1",
        ),
        (
            definition(".qfx"),
            investment_source(),
            ".qfx",
            "b302b4e26246ccdce1bc1212f74ee784c18b62f31b3b0d1d6fd4fd5bf9487ad1",
        ),
        (
            definition(".csv", "fidelity_activity_csv_v1"),
            source,
            ".csv",
            "307f40b62d10c585a930e27e814d5428824abc1e8d40bf304869132a8177e678",
        ),
    )
    # Captured before retirement from all supported adapter paths.
    for declaration, content, suffix, fingerprint in cases:
        evidence = parse_structured(declaration, content, suffix=suffix)
        assert extraction_fingerprint(evidence).hex() == fingerprint


@pytest.mark.parametrize(
    "mutate",
    [
        lambda source: source[:-6],
        lambda source: source.replace(b"<OFX>", b'<!DOCTYPE OFX SYSTEM "file:///secret"><OFX>'),
        lambda source: source.replace(b"Fictional merchant", b"&external;"),
        lambda source: source.replace(b"COMPRESSION:NONE", b"COMPRESSION:GZIP"),
        lambda source: source.replace(b"<BANKACCTFROM>", b"<BANKACCTFROM attr='x'>"),
        lambda source: source + b"<SECOND></SECOND>",
    ],
)
def test_malformed_truncated_external_and_ambiguous_envelopes_refuse(mutate):
    with pytest.raises(ValueError):
        parse_structured(definition(), mutate(bank_source()), suffix=".ofx")


def test_decimal_projection_does_not_round_at_default_context_precision():
    assert exact_minor("1.230000") == 123
    assert exact_minor("123456789012345678901234567890.001") is None
    with pytest.raises(ValueError):
        exact_decimal("1e999999999")


@pytest.mark.parametrize("raw", ["1$2.34", "$$12.34", "(12.34$)", "($-12.34)", "12.34$", "-$-12.34"])
def test_malformed_csv_currency_syntax_is_not_normalized_into_a_number(raw):
    with pytest.raises(ValueError, match="invalid_decimal"):
        exact_decimal(raw, csv_style=True)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("$12.34", "12.34"),
        ("-$12.34", "-12.34"),
        ("$-12.34", "-12.34"),
        ("($1,234.50)", "-1234.50"),
        ("(12.34)", "-12.34"),
        ("+$12.34", "12.34"),
    ],
)
def test_finite_csv_currency_sign_and_parentheses_forms(raw, expected):
    assert exact_decimal(raw, csv_style=True) == expected


def test_malformed_csv_amount_retains_raw_invalid_field_without_typed_money():
    source = csv_source(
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
                "1.25",
                "1$2.34",
            )
        ],
    )
    evidence = parse_structured(definition(".csv", "fidelity_activity_csv_v1"), source, suffix=".csv")
    fact = evidence.payload.facts[0]
    amount = next(field for field in fact.fields if field.role == "invalid_amount")
    assert amount.raw == amount.text == "1$2.34" and amount.decimal is None
    assert fact.noncandidate_reason == "invalid_source_field"
    assert not evidence.payload.rows


def test_unknown_records_and_invalid_dates_stay_unpostable():
    source = bank_source(xml=True).replace(
        b"</BANKTRANLIST>", b"<FUTURETRN><TOTAL>7.123456</TOTAL></FUTURETRN></BANKTRANLIST>"
    )
    result = parse_structured(definition(), source, suffix=".ofx")
    unknown = next(fact for fact in result.payload.facts if fact.record_type == "FUTURETRN")
    assert unknown.fact_kind == "unsupported" and unknown.noncandidate_reason == "unsupported_record_type"
    invalid = parse_structured(
        definition(), bank_source().replace(b"20261201120000.000[-8:PST]", b"20261301120000"), suffix=".ofx"
    )
    assert not invalid.payload.rows and invalid.payload.facts[0].noncandidate_reason == "invalid_source_field"


@pytest.mark.parametrize("xml", [False, True])
def test_foreign_transaction_currency_is_retained_unpostable_in_both_encodings(xml):
    currency = (
        b"<CURRENCY><CURSYM>EUR</CURSYM><CURRATE>1.23456789</CURRATE></CURRENCY>"
        if xml
        else b"<CURRENCY><CURSYM>EUR\n<CURRATE>1.23456789\n</CURRENCY>"
    )
    foreign = bank_source(xml=xml).replace(b"</STMTTRN>", currency + b"</STMTTRN>")
    result = parse_structured(definition(), foreign, suffix=".ofx")
    assert (
        not result.payload.rows
        and result.payload.facts[0].noncandidate_reason == "transaction_currency_requires_review"
    )
    fields = result.payload.facts[0].fields
    assert next(field.text for field in fields if field.role == "transaction_currency") == "EUR"
    assert next(field.decimal for field in fields if field.role == "currency_rate") == "1.23456789"


def test_entity_raw_spans_encoding_conflict_and_depth_limit():
    source = bank_source(xml=True).replace(b"Fictional merchant", b"Fictional &amp; merchant")
    result = parse_structured(definition(), source, suffix=".ofx")
    field = next(field for field in result.payload.facts[0].fields if field.role == "description")
    assert field.raw == "Fictional &amp; merchant" and field.text == "Fictional & merchant"
    span = field.locations[0]
    assert source[span.start : span.end].decode() == field.raw
    with pytest.raises(ValueError, match="encoding_conflict"):
        parse_structured(definition(), b"\xef\xbb\xbf" + bank_source(), suffix=".ofx")
    with pytest.raises(ValueError, match="structure_limit"):
        parse_structured(
            definition(),
            bank_source(xml=True)
            .replace(b"<OFX>", b"<OFX>" + b"<NEST>" * 33)
            .replace(b"</OFX>", b"</NEST>" * 33 + b"</OFX>"),
            suffix=".ofx",
        )


def test_empty_response_preserves_request_window_without_inventing_activity():
    source = bank_source(xml=True)
    start, end = source.index(b"<STMTTRN>"), source.index(b"</STMTTRN>") + len(b"</STMTTRN>")
    source = source[:start] + source[end:]
    balance_start, balance_end = source.index(b"<LEDGERBAL>"), source.index(b"</LEDGERBAL>") + len(b"</LEDGERBAL>")
    source = source[:balance_start] + source[balance_end:]
    result = parse_structured(definition(), source, suffix=".ofx")
    assert result.payload.activity_start.iso is None and not result.payload.rows
    assert len(result.payload.facts) == 1 and result.payload.facts[0].fact_kind == "unsupported"
    assert {field.role for field in result.payload.facts[0].fields} >= {
        "period_start",
        "period_end",
        "account_id",
        "currency",
    }


def test_creditline_is_not_ordinary_cash_and_conflicting_account_scopes_refuse():
    source = bank_source(xml=True).replace(b">CHECKING<", b">CREDITLINE<")
    result = parse_structured(definition(), source, suffix=".ofx")
    assert not result.payload.rows and result.payload.facts[0].noncandidate_reason == "unsupported_account_product"
    source = bank_source(xml=True)
    start, end = source.index(b"<STMTRS>"), source.index(b"</STMTRS>") + len(b"</STMTRS>")
    second = source[start:end].replace(b">CHECKING<", b">SAVINGS<")
    with pytest.raises(ValueError, match="ambiguous_ofx_account_scope"):
        parse_structured(definition(), source[:end] + second + source[end:], suffix=".ofx")
