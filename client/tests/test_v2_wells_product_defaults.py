"""Located Wells product titles supply defaults; filenames and ads do not."""

import hashlib
from pathlib import Path

import pytest
from parsetrail.core.v2_account_creation import suggest_account_creation
from parsetrail.core.v2_data_catalog import (
    CatalogAccountContext,
    DefinitionIdentity,
    VerifiedCatalog,
    VerifiedDefinition,
)
from parsetrail.core.v2_format_recognition import FormatRecognition, candidate_from_evidence, catalog_digest
from parsetrail.core.v2_import_accounts import build_import_account_review
from parsetrail.core.v2_pdf_lines import page_lines
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_source_account_context import verified_source_account_context
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_wells_loan_lines import parse_wells_loan
from parsetrail.core.v2_wells_products import retained_wells_product, wells_product_disposition
from parsetrail.gui.v2_batch_import import ImportAccountReviewRequest
from parsetrail.gui.v2_import_account_review import V2ImportAccountReview

from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, table_page, text_page
from devtools.parser_engine_pilot.test_wells_loan_lines import DEFINITION as LOAN_DEFINITION
from devtools.parser_engine_pilot.test_wells_loan_lines import lines as loan_lines

from .qt_journey_helpers import JourneyArtifacts, choose_combo
from .test_v2_statement_summary_desktop import dispose

PILOT = Path(__file__).parents[2] / "devtools/parser_engine_pilot"


def public_source(title, *, business):
    definition = (
        PILOT / ("wells-table-pilot-definition.json" if business else "wells-personal-table-pilot-definition.json")
    ).read_bytes()
    source = pdf_document(
        (
            text_page(
                title,
                "October 31, 2026 Page 1 of 1",
                "Statement period activity summary Account number: 1234567890",
                "Beginning balance on 10/1 $100.00",
                "Ending balance on 10/31 $101.00",
            )
            + table_page(
                (
                    "Date",
                    "Description",
                    "Credits" if business else "Additions",
                    "Debits" if business else "Subtractions",
                    "balance",
                ),
                (("10/1", "Printed", "$1.00", "", "$101.00"),),
                (20, 100, 400, 600, 800),
            ),
        )
    )
    evidence = build_source_evidence(source, definition, suffix=".pdf")
    return source, definition, evidence


def verified_catalog(definition, evidence):
    entry = VerifiedDefinition(
        DefinitionIdentity(evidence.parser_id, evidence.definition_revision, ".pdf"),
        definition,
        hashlib.sha256(definition).hexdigest(),
        CatalogAccountContext(
            institution_key="wellsfargo",
            kind="asset" if evidence.payload.accounts[0].balance_scope == "account_total" else "liability",
        ),
    )
    return VerifiedCatalog(1, "a" * 40, "synthetic", b"", b"", (entry,))


@pytest.mark.parametrize(
    "title,business,product,nickname",
    [
        ("Initiate Business CheckingSM", True, "checking", "Business Checking"),
        ("Business Choice Checking", True, "checking", "Business Checking"),
        ("Business Market Rate Savings SM", True, "savings", "Business Savings"),
        ("Wells Fargo Everyday Checking", False, "checking", "Everyday Checking"),
        ("Wells Fargo Way2Save Savings", False, "savings", "Way2Save Savings"),
    ],
)
def test_real_bounded_title_default_preserves_financial_facts(title, business, product, nickname):
    _source, definition, evidence = public_source(title, business=business)
    before = evidence.model_dump_json()
    catalog = verified_catalog(definition, evidence)
    context = verified_source_account_context(evidence, catalog)
    section = evidence.payload.accounts[0]
    draft = suggest_account_creation(
        evidence, catalog=catalog, source_identity=section.source_identity, source_form="full"
    )
    assert context.product_type == draft.product_type == product
    assert draft.name == f"Wells Fargo {nickname} 7890"
    assert draft.product_label.raw == title
    assert draft.product_label.provenance == "observed" and draft.product_label.locations[0].page == 1
    assert draft.full_account_number == "1234567890"
    assert evidence.model_dump_json() == before
    assert not evidence.payload.capture_verified and evidence.payload.independent_balance_verified


@pytest.mark.parametrize(
    "text",
    [
        "Unknown account product",
        "Open Wells Fargo Everyday Checking today",
        "Wells Fargo Everyday Checking $9.00",
        "Wells Fargo Everyday Checking 01/01/26",
        "Wells Fargo Everyday Checking\nWells Fargo Way2Save Savings",
        "Wells Fargo Everyday Checking\nWells Fargo Everyday Checking",
        "Initiate Business Checking\nWells Fargo Everyday Checking",
        "\n" * 10 + "Wells Fargo Everyday Checking",
    ],
)
def test_missing_conflicting_late_or_promotional_titles_do_not_supply_product(text):
    lines = page_lines(b"public", (text,), extraction_library="synthetic")
    assert wells_product_disposition(lines, business=False) == ()


@pytest.mark.parametrize("title", ["Wells Fargo Way2Save\u00ae Savings", "Wells Fargo Way2Save\u2122 Savings"])
def test_trademark_title_preserves_the_exact_decoded_source_label(title):
    lines = page_lines(b"public", (title,), extraction_library="synthetic")
    (disposition,) = wells_product_disposition(lines, business=False)
    assert disposition.raw_values == (title,)


def test_personal_product_requires_reviewed_engine_and_exact_catalog():
    _source, definition, evidence = public_source("Wells Fargo Everyday Checking", business=False)
    assert retained_wells_product(evidence)
    for engine in ("wells-personal-source-pilot-3", "wells-personal-source-pilot-99"):
        assert retained_wells_product(evidence.model_copy(update={"engine_version": engine})) is None
    section = evidence.payload.accounts[0]
    draft = suggest_account_creation(
        evidence, catalog=None, source_identity=section.source_identity, source_form="full"
    )
    assert draft.name == "Account 7890" and draft.product_label is None and draft.product_type is None


def test_loan_nickname_uses_distinguishing_visible_segment_but_preserves_full_identity():
    printed = loan_lines()
    # Only the synthetic account token changes; source identity remains full.
    text = [line.raw.replace("12345678901234", "12345613280001") for line in printed.lines]
    evidence = parse_wells_loan(
        LOAN_DEFINITION, page_lines(b"public-loan", ("\n".join(text),), extraction_library=printed.extraction_library)
    )
    catalog = verified_catalog(LOAN_DEFINITION, evidence)
    section = evidence.payload.accounts[0]
    draft = suggest_account_creation(
        evidence, catalog=catalog, source_identity=section.source_identity, source_form="full"
    )
    assert draft.name == "Wells Fargo Loan 1328"
    assert draft.full_account_number == draft.source_identity == "12345613280001"


@pytest.mark.parametrize(
    "title,business,expected",
    [
        ("Wells Fargo Everyday Checking", False, "Wells Fargo Everyday Checking 7890"),
        ("Wells Fargo Way2Save Savings", False, "Wells Fargo Way2Save Savings 7890"),
        ("Initiate Business CheckingSM", True, "Wells Fargo Business Checking 7890"),
        ("Business Market Rate Savings SM", True, "Wells Fargo Business Savings 7890"),
    ],
)
def test_new_account_panel_uses_retained_wells_product(
    title, business, expected, qtbot, qapp, tmp_path, journey_artifacts
):
    source, definition, evidence = public_source(title, business=business)
    catalog = verified_catalog(definition, evidence)
    candidate = candidate_from_evidence(catalog.definitions[0], evidence, catalog)
    recognition = FormatRecognition(evidence.source_sha256, ".pdf", catalog_digest(catalog), (candidate,))
    with V2ProfileStore.create(tmp_path / "empty.db") as store:
        review = build_import_account_review(store, recognition, catalog)
    path = tmp_path / "Public-account.pdf"
    path.write_bytes(source)
    request = ImportAccountReviewRequest(path, review, 1, 1)
    dialog = V2ImportAccountReview(review.institutions)
    dialog.resize(1050, 700)
    dialog.present(request)
    choose_combo(qtbot, dialog.account_choice, "__create_new_account__")
    qapp.processEvents()
    assert dialog.name.text() == expected
    assert dialog.product.currentData().product_type == ("savings" if "Savings" in title else "checking")
    assert not dialog.product.isEnabled() and not dialog.institution.isEnabled()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("wells-product-default", dialog)
    dialog.finish_queue()
    dispose(qtbot, dialog)
