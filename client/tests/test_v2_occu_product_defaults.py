"""OCCU defaults use each located section heading, with no document-wide product."""

from dataclasses import replace

import pytest
from parsetrail.core.v2_account_creation import suggest_account_creation
from parsetrail.core.v2_format_recognition import FormatRecognition, candidate_from_evidence, catalog_digest
from parsetrail.core.v2_import_accounts import (
    build_import_account_review,
    compatible_import_accounts,
    import_account_creation_draft,
    import_account_identified_product,
    import_account_profiles,
)
from parsetrail.core.v2_occu_bank_lines import parse_occu_bank
from parsetrail.core.v2_occu_products import retained_occu_product
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_source_account_context import source_account_product_type, verified_source_account_context

from devtools.parser_engine_pilot.test_occu_bank_lines import DEFINITION, lines

from .test_v2_account_creation_context import _catalog


def recognition(evidence, catalog):
    candidate = candidate_from_evidence(catalog.definitions[0], evidence, catalog)
    return FormatRecognition(evidence.source_sha256, ".pdf", catalog_digest(catalog), (candidate,))


def test_each_occu_section_drives_only_its_own_product_name_and_label(tmp_path):
    evidence = parse_occu_bank(DEFINITION, lines())
    before = evidence.model_dump_json()
    catalog = _catalog(evidence)
    recognized = recognition(evidence, catalog)
    assert verified_source_account_context(evidence, catalog).product_type is None
    assert {
        section.source_identity: section.identifying_product_type
        for section in recognized.candidates[0].source_accounts
    } == {"1234": "savings", "5678": "checking"}
    with V2ProfileStore.create(tmp_path / "new.db") as store:
        review = build_import_account_review(store, recognized, catalog)
        for group, expected, label in zip(
            review.groups, ("savings", "checking"), ("PRIMARY SAVINGS", "REMARKABLE CHECKING"), strict=True
        ):
            assert import_account_identified_product(review, group.group_id) == expected
            (profile,) = import_account_profiles(review, group.group_id)
            assert profile.product_type == expected
            draft = import_account_creation_draft(review, group.group_id, profile)
            account = next(item for item in evidence.payload.accounts if item.source_identity == group.source_identity)
            assert draft.name == f"Oregon Community Credit Union {label.title()} {group.source_identity}"
            assert draft.product_label.raw == label and draft.product_label.provenance == "observed"
            assert draft.product_label.locations == account.identity_locations
            assert draft.product_type == expected and draft.full_account_number is None
            assert draft.opening_balance is account.opening and draft.closing_balance is account.closing
            assert draft.period_start is evidence.payload.start and draft.period_end is evidence.payload.end
        assert store.source_ids() == () and store.financial_accounts() == ()
    assert evidence.model_dump_json() == before


@pytest.mark.parametrize(
    "change", ["missing", "duplicate", "unknown", "wrong_suffix", "other_section", "old_engine", "future_engine"]
)
def test_missing_stale_or_cross_section_product_proof_does_not_identify(change):
    original = parse_occu_bank(DEFINITION, lines())
    labels = [item for item in original.payload.dispositions if item.code == "occu_account_product"]
    retained = [item for item in original.payload.dispositions if item.code != "occu_account_product"]
    if change == "missing":
        labels = []
    elif change == "duplicate":
        labels.append(labels[0])
    elif change in {"unknown", "wrong_suffix"}:
        raw = (
            labels[0].raw_values[0].replace("PRIMARY SAVINGS", "UNKNOWN ACCOUNT")
            if change == "unknown"
            else labels[0].raw_values[0].replace("1234", "9999")
        )
        labels[0] = labels[0].model_copy(update={"raw_values": (raw,)})
    elif change == "other_section":
        labels[0] = labels[0].model_copy(update={"location": labels[1].location})
        labels = [labels[0]]
    evidence = original.model_copy(
        update={"payload": original.payload.model_copy(update={"dispositions": tuple(retained + labels)})}
    )
    if change.endswith("engine"):
        evidence = evidence.model_copy(
            update={
                "engine_version": "occu-bank-lines-pilot-1" if change == "old_engine" else "occu-bank-lines-pilot-99"
            }
        )
    assert retained_occu_product(evidence, "1234", "last_four") is None
    assert source_account_product_type(evidence, _catalog(evidence), "1234", "last_four") is None
    draft = suggest_account_creation(
        evidence, catalog=_catalog(evidence), source_identity="1234", source_form="last_four"
    )
    assert draft.name == "Oregon Community Credit Union 1234" and draft.product_type is draft.product_label is None


def test_compatibility_and_automatic_matching_do_not_cross_the_two_products(tmp_path):
    evidence = parse_occu_bank(DEFINITION, lines())
    catalog = _catalog(evidence)
    authored = FinancialAccount(
        "wrong-product", "My authored checking name", "asset", "occu", "888881234", product_type="checking"
    )
    with V2ProfileStore.create(tmp_path / "existing.db") as store:
        store.add_financial_account(authored)
        review = build_import_account_review(
            store, recognition(evidence, catalog), catalog, V2Preferences(allow_abbreviated_account_matching=True)
        )
        savings = next(group for group in review.groups if group.source_identity == "1234")
        assert not savings.automatic and savings.suggested_account_id is None
        assert compatible_import_accounts(review, savings.group_id) == ()
        assert store.financial_accounts() == (authored,)
        # Old/manual preview fixtures keep their optional hints absent.
        candidate = review.recognition.candidates[0]
        sections = tuple(replace(section, identifying_product_type=None) for section in candidate.source_accounts)
        fallback = replace(
            review, recognition=replace(review.recognition, candidates=(replace(candidate, source_accounts=sections),))
        )
        assert import_account_identified_product(fallback, savings.group_id) is None
        assert {profile.product_type for profile in import_account_profiles(fallback, savings.group_id)} == {
            "checking",
            "savings",
        }


def test_product_label_preserves_the_original_printed_spacing():
    evidence = parse_occu_bank(DEFINITION, lines(changes={2: "XXXXXX1234 - PRIMARY   SAVINGS ."}))
    product, label = retained_occu_product(evidence, "1234", "last_four")
    assert product == "savings"
    assert label.raw == "PRIMARY   SAVINGS" and label.text == "PRIMARY SAVINGS"
