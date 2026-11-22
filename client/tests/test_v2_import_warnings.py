"""Import preview requires concrete defects while retaining unfamiliar evidence."""

import pytest
from parsetrail.core.source_evidence import MoneyValue, PdfLine, SourceDisposition
from parsetrail.core.v2_automation_source_checks import automation_source_blockers
from parsetrail.core.v2_import_warnings import MAX_WARNING_LOCATIONS, evidence_import_warnings
from parsetrail.core.v2_loan_history_lines import LoanHistoryError, parse_loan_history
from parsetrail.core.v2_source_pipeline import build_source_evidence

from devtools.parser_engine_pilot.test_loan_history_lines import DEFINITION as LOAN_DEFINITION
from devtools.parser_engine_pilot.test_loan_history_lines import lines as loan_lines

from .test_v2_automation_source_checks import decoded as decoded
from .test_v2_automation_source_checks import with_account
from .test_v2_catalog_import import DEFINITION, SOURCE


def requires(evidence):
    return tuple(w for w in evidence_import_warnings(evidence) if w.classification == "requires_review")


def annotated(evidence, code, raw="Unfamiliar $10.00", count=1):
    return evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={
                    "dispositions": tuple(
                        SourceDisposition(
                            code=code, location=PdfLine(kind="pdf_line", page=1, line=index), raw_values=(raw,)
                        )
                        for index in range(1, count + 1)
                    )
                }
            )
        }
    )


@pytest.mark.parametrize(
    "code",
    [
        "unclassified_monetary_line",
        "money_unresolved",
        "unresolved_after_stop",
        "dated_unresolved",
        "hsa_exterior_unclassified",
        "summary_window_unclassified",
        "summary_window_tail_unclassified",
        "summary_extra_column",
        "unclassified_page_text",
        "future_unclassified",
        "future_unresolved",
        "future_unsupported",
        "future_incomplete",
        "future_truncated",
        "future_failed",
        "future_mismatch",
        "future_uninterpreted",
    ],
)
def test_unfamiliar_source_content_is_information_not_a_defect(decoded, code):
    evidence = annotated(decoded["happen-savings-pilot-definition.json"], code)
    before = evidence.model_dump_json()
    warning = next(w for w in evidence_import_warnings(evidence) if w.code == code)
    assert warning.classification == "informational" and not requires(evidence)
    assert "needs review" not in warning.message and "needs checking" not in warning.message
    assert warning.locations == (PdfLine(kind="pdf_line", page=1, line=1),)
    assert evidence.model_dump_json() == before
    assert any(w.code == code for w in automation_source_blockers(evidence))


def test_informational_content_preserves_counts_bounded_locations_and_full_evidence(decoded):
    evidence = annotated(decoded["happen-savings-pilot-definition.json"], "unclassified_monetary_line", count=24)
    before = evidence.model_dump_json()
    warning = next(w for w in evidence_import_warnings(evidence) if w.code == "unclassified_monetary_line")
    assert warning.classification == "informational" and warning.occurrence_count == 24
    assert len(warning.locations) == MAX_WARNING_LOCATIONS and len(evidence.payload.dispositions) == 24
    assert evidence.model_dump_json() == before


@pytest.mark.parametrize("field", ["opening", "closing"])
@pytest.mark.parametrize("kind", ["absent", "unknown", "derived"])
def test_missing_endpoint_verification_is_information(decoded, field, kind):
    evidence = decoded["happen-savings-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    old = getattr(account, field)
    value = (
        None
        if kind == "absent"
        else MoneyValue(
            raw=None,
            minor=None if kind == "unknown" else old.minor,
            provenance=kind,
            locations=old.locations,
        )
    )
    changed = with_account(evidence, account.model_copy(update={field: value}))
    before = changed.model_dump_json()
    warning = next(w for w in evidence_import_warnings(changed) if w.code == "source_balance_check_unavailable")
    assert warning.classification == "informational" and not requires(changed)
    assert changed.model_dump_json() == before


def test_unverified_matching_equation_is_information_and_actual_mismatch_requires_review(decoded):
    evidence = decoded["happen-savings-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    matching = with_account(evidence, account)
    assert not requires(matching)
    assert (
        next(
            w for w in evidence_import_warnings(matching) if w.code == "source_balance_check_unverified"
        ).classification
        == "informational"
    )
    bad = with_account(
        evidence,
        account.model_copy(update={"closing": account.closing.model_copy(update={"minor": account.closing.minor + 1})}),
    )
    assert [w.code for w in requires(bad)] == ["source_balance_mismatch"]
    assert "does not equal closing" in requires(bad)[0].message


@pytest.mark.parametrize("state", ["equal", "missing", "changed"])
def test_zero_rows_alone_do_not_require_empty_table_proof(decoded, state):
    evidence = decoded["happen-savings-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    opening = None if state == "missing" else account.closing
    if state == "changed":
        opening = opening.model_copy(update={"minor": opening.minor + 1})
    empty = with_account(evidence, account.model_copy(update={"opening": opening, "rows": ()}))
    empty = empty.model_copy(
        update={
            "engine_version": "unproved-empty-engine",
            "payload": empty.payload.model_copy(update={"dispositions": ()}),
        }
    )
    assert (
        next(w for w in evidence_import_warnings(empty) if w.code == "no_activity_captured").classification
        == "informational"
    )
    assert [w.code for w in requires(empty)] == (["source_balance_mismatch"] if state == "changed" else [])
    assert not empty.payload.capture_verified and not empty.payload.independent_balance_verified
    assert automation_source_blockers(empty)


def test_optional_running_balance_unknown_is_information_but_keeps_automation_guard(decoded):
    evidence = decoded["happen-savings-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    row = account.rows[0]
    unknown = MoneyValue(raw=None, minor=None, provenance="unknown", locations=())
    changed = evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={
                    "accounts": (
                        account.model_copy(
                            update={"rows": (row.model_copy(update={"running_balance": unknown}), *account.rows[1:])}
                        ),
                    )
                }
            )
        }
    )
    warning = next(w for w in evidence_import_warnings(changed) if w.code == "source_running_balance_unknown")
    assert warning.classification == "informational" and warning.locations == tuple(f.location for f in row.fragments)
    assert not requires(changed)
    assert "source_amount_unknown" in {w.code for w in automation_source_blockers(changed)}


def test_new_optional_field_warning_also_bounds_its_first_fragment_fallback(decoded):
    evidence = decoded["happen-savings-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    row = account.rows[0]
    fragments = tuple(
        row.fragments[0].model_copy(update={"location": PdfLine(kind="pdf_line", page=1, line=index)})
        for index in range(1, 33)
    )
    row = row.model_copy(
        update={
            "fragments": fragments,
            "running_balance": MoneyValue(raw=None, minor=None, provenance="unknown", locations=()),
        }
    )
    changed = evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={"accounts": (account.model_copy(update={"rows": (row, *account.rows[1:])}),)}
            )
        }
    )
    warning = next(w for w in evidence_import_warnings(changed) if w.code == "source_running_balance_unknown")
    assert len(warning.locations) == MAX_WARNING_LOCATIONS
    assert len(changed.payload.accounts[0].rows[0].fragments) == 32


@pytest.mark.parametrize("field", ["amount", "component", "date"])
def test_unknown_required_transaction_fields_are_defects_even_on_defensive_copies(decoded, field):
    evidence = decoded["capital-one-loan-pilot-definition.json"]
    account = evidence.payload.accounts[0]
    row = account.rows[0]
    unknown = MoneyValue(raw=None, minor=None, provenance="unknown", locations=())
    if field == "component":
        row = row.model_copy(
            update={"components": (row.components[0].model_copy(update={"amount": unknown}), *row.components[1:])}
        )
    elif field == "date":
        row = row.model_copy(
            update={"date": row.date.model_copy(update={"iso": None, "raw": None, "provenance": "unknown"})}
        )
    else:
        row = row.model_copy(update={"amount": unknown})
    changed = with_account(evidence, account.model_copy(update={"rows": (row,)}))
    assert {w.code for w in requires(changed)} == (
        {"source_date_unknown"} if field == "date" else {"source_amount_unknown"}
    )


@pytest.mark.parametrize(
    "code",
    [
        "source_total_mismatch",
        "incomplete_activity_row",
        "unresolved_dated_table_row",
        "ambiguous_row_amount",
        "ambiguous_transaction_date",
    ],
)
def test_explicit_retained_financial_defect_codes_require_attention(decoded, code):
    evidence = annotated(decoded["happen-savings-pilot-definition.json"], code, count=2)
    warnings = requires(evidence)
    assert len(warnings) == 1 and warnings[0].code == code and warnings[0].occurrence_count == 2
    assert len(warnings[0].locations) == 2


def test_csv_export_does_not_get_a_blanket_provenance_or_balance_warning():
    evidence = build_source_evidence(SOURCE, DEFINITION.read_bytes(), suffix=".csv")
    assert evidence_import_warnings(evidence) == ()


def test_concrete_parser_failure_is_not_converted_into_informational_content():
    with pytest.raises(LoanHistoryError, match="printed_component_equation"):
        parse_loan_history(
            LOAN_DEFINITION, loan_lines(changes={4: "01/15/2026 Payment Received -$200.00 -$20.00 = -$221.00"})
        )
