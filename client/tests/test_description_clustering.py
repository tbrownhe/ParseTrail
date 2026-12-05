"""Synthetic wording suggestions never consume evidence or choose postings."""

import dataclasses
import json
import subprocess
import sys
from itertools import permutations

import pytest
from parsetrail.core import description_clustering as clustering
from parsetrail.core.analysis import AnalysisCancelled, AnalysisInputError
from parsetrail.core.description_clustering import (
    ClusterConfig,
    DescriptionClusterInput,
    cluster_descriptions,
)


def rows(*descriptions, cohort="outlays", actions=frozenset({"expense"})):
    return tuple(DescriptionClusterInput(str(index), text, cohort, actions) for index, text in enumerate(descriptions))


def memberships(result):
    return {frozenset(group.member_ids) for group in result.groups}


def assert_coverage(result, inputs):
    actual = [member for group in result.groups for member in group.member_ids]
    assert sorted(actual) == sorted(row.row_id for row in inputs)
    assert len(actual) == len(set(actual))
    by_id = {row.row_id: row for row in inputs}
    for group in result.groups:
        members = [by_id[member] for member in group.member_ids]
        assert len({member.cohort for member in members}) == 1
        assert group.common_allowed_actions == frozenset.intersection(*(member.allowed_actions for member in members))
        assert len(members) == 1 or group.common_allowed_actions
        assert group.label in {member.description for member in members}
        assert sorted(member for variant in group.variants for member in variant.member_ids) == list(group.member_ids)


def test_unicode_punctuation_references_and_original_variants():
    inputs = rows("Caf\u00e9 Example REF 123456789", "CAFE\u0301 / EXAMPLE ref 987654321")
    result = cluster_descriptions(inputs)
    assert result.fallback_reason is None
    assert memberships(result) == {frozenset({"0", "1"})}
    group = result.groups[0]
    assert {variant.description for variant in group.variants} == {row.description for row in inputs}
    assert {variant.normalized_text for variant in group.variants} == {"caf\u00e9 example"}
    assert all(variant.ignored_references for variant in group.variants)
    assert "reference numbers were ignored" in group.explanation
    assert_coverage(result, inputs)


@pytest.mark.parametrize("label", ["REF:", "REFERENCE#", "txn id=", "transaction id ", "TRACE:"])
def test_only_explicit_numeric_reference_patterns_are_masked(label):
    result = cluster_descriptions(rows(f"Acme {label}123456789012", f"Acme {label}987654321098"))
    assert len(result.groups) == 1
    assert all(variant.normalized_text == "acme" for variant in result.groups[0].variants)


def test_corpus_lookups_and_downloads_are_never_needed(monkeypatch):
    import nltk

    def forbidden(*_args, **_kwargs):
        pytest.fail("Description matching must not look up or download a corpus")

    monkeypatch.setattr(nltk.data, "find", forbidden)
    monkeypatch.setattr(nltk, "download", forbidden)
    assert len(cluster_descriptions(rows("Acme REF 123456", "Acme REF 654321")).groups) == 1


def test_card_payment_wrapper_dates_references_and_originals():
    inputs = rows(
        "Purchase authorized on 01/03 Acme Cafe V65 Seattle WA S123456789012345 Card 4321",
        "Purchase authorized on 02/15 Acme Cafe V65 Seattle WA S987654321098765 Card 4321",
    )
    result = cluster_descriptions(inputs)
    assert len(result.groups) == 1
    assert all(
        "4321" in variant.normalized_text and "v65" in variant.normalized_text for variant in result.groups[0].variants
    )
    assert all(len(variant.ignored_references) == 2 for variant in result.groups[0].variants)
    assert "Payment-wrapper dates and references" in result.groups[0].explanation
    assert_coverage(result, inputs)


def test_contextual_booking_variants_group_without_erasing_originals():
    inputs = rows(
        "AIRBNB *HMAB12CD34 415-800-5959 CA",
        "AIRBNB *TA9CRF3M 415-800-5959 CA",
        "AIRBNB HMIJ90KL12 4158005959 CA",
        "AIRBNB HMQWERZXCV 4158005959 CA",
        "AIRBNB HMRSTU78VW 4158005959CA",
        "AIRBNB HMMN34PQ56 AIRBNB.COM CA 63714988",
    )
    result = cluster_descriptions(inputs)
    assert memberships(result) == {frozenset(row.row_id for row in inputs)}
    assert {variant.normalized_text for variant in result.groups[0].variants} == {"airbnb ca"}
    assert {variant.description for variant in result.groups[0].variants} == {row.description for row in inputs}
    assert all(len(variant.ignored_references) >= 2 for variant in result.groups[0].variants)
    assert "recognized provider descriptor" in result.groups[0].explanation
    assert_coverage(result, inputs)


@pytest.mark.parametrize("qualifier", ["refund", "fee", "interest", "not", "no", "without"])
def test_booking_normalization_keeps_financial_qualifiers(qualifier):
    inputs = rows(
        "AIRBNB *HMAB12CD34 415-800-5959 CA",
        f"AIRBNB HMIJ90KL12 AIRBNB.COM CA 63714988 {qualifier}",
    )
    result = cluster_descriptions(inputs, ClusterConfig(preset="very_broad", merchant_variants=True))
    assert len(result.groups) == 2
    assert qualifier in {
        word for group in result.groups for variant in group.variants for word in variant.normalized_text.split()
    }
    assert_coverage(result, inputs)


@pytest.mark.parametrize(
    "description",
    [
        "AIRBNB HMUNKNOWN product 123",
        "AIRBNB HMAB12CD34 card 4321 CA",
        "AIRBNB product HMAB12CD34 4158005959 CA",
        "AIRBNB HMAB12CD34 1234 CA",
        "AIRBNB HMAB12CD34 AIRBNB.ORG CA 63714988",
        "AIRBNB HMAB12CD34 AIRBNB.COM CA 123",
        "AIRBNB HMREFUND12 4158005959 CA",
        "AIRBNB HMAB12CD34 4158005959 CA product 123",
        "OTHER HMAB12CD34 4158005959 CA",
        "Acme item IPHONE15PRO model 1234",
    ],
)
def test_booking_normalization_requires_complete_finite_descriptor(description):
    result = cluster_descriptions(rows(description, description))
    assert all(not variant.ignored_references for group in result.groups for variant in group.variants)
    assert_coverage(result, rows(description, description))


def test_reference_option_preserves_codes_dates_and_all_opaque_numbers_when_disabled():
    inputs = rows(
        "AIRBNB *HMAB12CD34 415-800-5959 CA",
        "AIRBNB HMIJ90KL12 4158005959 CA",
        "Acme REF 123456789",
        "Acme REF 987654321",
        "Purchase authorized on 01/03 Acme Cafe S123456789012345 Card 4321",
        "Purchase authorized on 02/15 Acme Cafe S987654321098765 Card 4321",
        *(f"{4000 + index} TST Acme Cafe Seattle WA" for index in range(8)),
    )
    result = cluster_descriptions(
        inputs, ClusterConfig(preset="very_broad", ignore_references=False, merchant_variants=True)
    )
    assert len(result.groups) == len(inputs)
    assert not any(variant.ignored_references for group in result.groups for variant in group.variants)
    assert_coverage(result, inputs)


def test_phone_format_canonicalization_retains_numeric_identity_without_reference_masking():
    inputs = rows("Acme 415-800-5959", "Acme 4158005959", "Acme 4158001234")
    result = cluster_descriptions(inputs, ClusterConfig(preset="very_broad", ignore_references=False))
    assert memberships(result) == {frozenset({"0", "1"}), frozenset({"2"})}
    assert not any(variant.ignored_references for group in result.groups for variant in group.variants)
    assert_coverage(result, inputs)


def test_merchant_wording_option_is_explicit_and_preserves_protected_tokens():
    inputs = rows("Acme North Market Seattle", "North Acme Market Seattle")
    assert len(cluster_descriptions(inputs, ClusterConfig(preset="very_broad")).groups) == 2
    result = cluster_descriptions(inputs, ClusterConfig(preset="very_broad", merchant_variants=True))
    assert len(result.groups) == 1
    assert_coverage(result, inputs)
    for left, right in (
        ("PayPal Alice Jane Smith", "Smith Jane Bob PayPal"),
        ("PayPal Alice Smith", "PayPal Alice Jones"),
        ("PayPal Alice Smith", "Square Alice Smith"),
        ("TST Alice Cafe", "TST Alice Market"),
        ("Acme North Market 76", "North Acme Market 99"),
        ("Acme North Market refund", "North Acme Market fee"),
        ("Alice Smith", "Smith Bob"),
    ):
        assert (
            len(
                cluster_descriptions(
                    rows(left, right), ClusterConfig(preset="very_broad", merchant_variants=True)
                ).groups
            )
            == 2
        )


def test_every_breadth_level_is_usable_and_preserves_existing_thresholds():
    inputs = rows("Acme alpha beta", "Acme alpha beta gamma")
    distances = []
    for preset, label in clustering.MATCH_BREADTH_PRESETS:
        result = cluster_descriptions(inputs, ClusterConfig(preset=preset))
        distances.append(result.similarity_distance)
        assert result.fallback_reason is None and label
        assert_coverage(result, inputs)
    assert distances == sorted(set(distances)) and len(distances) == 7
    assert cluster_descriptions(inputs, ClusterConfig(preset="stricter")).similarity_distance == 0.2
    assert cluster_descriptions(inputs, ClusterConfig(preset="standard")).similarity_distance == 0.3
    assert cluster_descriptions(inputs, ClusterConfig(preset="broader")).similarity_distance == 0.5


@pytest.mark.parametrize("override", [{"ignore_references": 1}, {"merchant_variants": "yes"}])
def test_matching_options_require_typed_booleans(override):
    with pytest.raises(AnalysisInputError):
        cluster_descriptions(rows("Acme"), ClusterConfig(**override))


@pytest.mark.parametrize(
    "left,right",
    [
        ("Acme Cafe 76", "Acme Cafe 99"),
        ("Acme branch 1234", "Acme branch 9876"),
        ("PayPal Alice Smith", "PayPal Bob Smith"),
        ("SQ *Alice Smith", "SQ *Bob Smith"),
        ("TST *Alice Cafe", "TST *Bob Cafe"),
        ("Acme Cafe fee", "Acme Cafe refund"),
    ],
)
def test_payment_wrapper_does_not_remove_identity_or_qualifiers(left, right):
    inputs = rows(
        f"Purchase authorized on 01/03 {left} S123456789012345 Card 4321",
        f"Purchase authorized on 02/15 {right} S987654321098765 Card 4321",
    )
    assert len(cluster_descriptions(inputs, ClusterConfig(preset="broader")).groups) == 2


@pytest.mark.parametrize("invalid", ["02/30", "02/31", "04/31", "06/31", "09/31", "11/31"])
def test_payment_wrapper_preserves_impossible_calendar_dates(invalid):
    inputs = rows(
        f"Purchase authorized on {invalid} Acme Cafe S123456789012345 Card 4321",
        "Purchase authorized on 03/01 Acme Cafe S987654321098765 Card 4321",
    )
    result = cluster_descriptions(inputs)
    assert memberships(result) == {frozenset({"0"}), frozenset({"1"})}
    invalid_variant = next(
        variant for group in result.groups for variant in group.variants if variant.member_ids == ("0",)
    )
    assert not invalid_variant.ignored_references
    assert_coverage(result, inputs)


def test_payment_wrapper_accepts_possible_leap_day_without_a_printed_year():
    result = cluster_descriptions(
        rows(
            "Purchase authorized on 02/29 Acme Cafe S123456789012345 Card 4321",
            "Purchase authorized on 03/01 Acme Cafe S987654321098765 Card 4321",
        )
    )
    assert memberships(result) == {frozenset({"0", "1"})}


def test_payment_wrapper_preserves_distinct_card_endings_and_nonwrappers():
    inputs = rows(
        "Purchase authorized on 01/03 Acme Cafe S123456789012345 Card 4321",
        "Purchase authorized on 02/15 Acme Cafe S987654321098765 Card 9876",
        "Acme branch 01/03 S123456789012345",
        "Acme branch 02/15 S987654321098765",
    )
    result = cluster_descriptions(inputs, ClusterConfig(preset="broader"))
    assert len(result.groups) == 4
    assert all(
        not variant.ignored_references
        for group in result.groups
        for variant in group.variants
        if variant.description.startswith("Acme branch")
    )


def test_varying_leading_reference_requires_eight_distinct_prefixes_and_rich_tail():
    inputs = rows(*(f"{4000 + index} TST Acme Cafe V65 Seattle WA" for index in range(8)))
    result = cluster_descriptions(inputs)
    assert len(result.groups) == 1
    assert len(result.groups[0].variants) == 8
    assert "scope-based suggestion" in result.groups[0].variants[0].ignored_references[0]
    assert "repeated wording in this scope" in result.groups[0].explanation
    assert len(cluster_descriptions(inputs[:7]).groups) == 7
    assert cluster_descriptions(tuple(reversed(inputs))) == result
    assert_coverage(result, inputs)


def test_leading_reference_inference_stays_in_its_compatible_cohort():
    rich = rows(*(f"{4000 + index} TST Acme Cafe Seattle WA" for index in range(8)))
    thin = tuple(dataclasses.replace(row, row_id="other-" + row.row_id, cohort="receipts") for row in rich[:2])
    result = cluster_descriptions(rich + thin)
    assert len(result.groups) == 3
    assert all(
        not variant.ignored_references
        for group in result.groups
        if "other-0" in group.member_ids or "other-1" in group.member_ids
        for variant in group.variants
    )
    assert_coverage(result, rich + thin)


@pytest.mark.parametrize(
    "tail", ["Cafe", "Acme Cafe", "Main Street Seattle", "Acme branch Seattle", "Acme account Seattle"]
)
def test_varying_leading_prefix_does_not_erase_thin_merchants_or_addresses(tail):
    inputs = rows(*(f"{4000 + index} {tail}" for index in range(8)))
    result = cluster_descriptions(inputs, ClusterConfig(preset="broader"))
    assert len(result.groups) == 8
    assert not any(variant.ignored_references for group in result.groups for variant in group.variants)


def test_merchant_years_and_different_numbered_stores_survive():
    years = rows(*(f"{2000 + index} Acme Vintage Cafe" for index in range(8)))
    assert len(cluster_descriptions(years, ClusterConfig(preset="broader")).groups) == 8
    inputs = rows(*(f"{4000 + index} Acme Cafe #{100 + store} Seattle WA" for store in range(2) for index in range(8)))
    result = cluster_descriptions(inputs, ClusterConfig(preset="broader"))
    assert len(result.groups) == 2
    assert {group.variants[0].normalized_text.split()[2] for group in result.groups} == {"100", "101"}


def test_generic_store_and_processor_only_text_fall_back_to_exact_originals():
    result = cluster_descriptions(rows("Store", "STORE", "SQ", "sq", "Cafe", "CAFE"))
    assert len(result.groups) == 6


@pytest.mark.parametrize("name,variant", [("7-Eleven", "7 Eleven"), ("76 Gas", "76 GAS"), ("99 Ranch", "99 RANCH")])
def test_numeric_merchant_names_are_retained(name, variant):
    result = cluster_descriptions(rows(name, variant))
    assert len(result.groups) == 1
    assert result.groups[0].variants[0].normalized_text.split()[0] in {"7", "76", "99"}


@pytest.mark.parametrize(
    "left,right",
    [
        ("PayPal Alice Smith", "PayPal Bob Smith"),
        ("Stripe North Shop", "Stripe South Shop"),
        ("Square Alice gift", "Square Bob gift"),
        ("7 Eleven", "8 Eleven"),
        ("76 Gas", "77 Gas"),
        ("99 Ranch", "98 Ranch"),
        ("Acme branch 1234", "Acme branch 9876"),
        ("Acme REF 76", "Acme REF 99"),
        ("Acme reference refund123456", "Acme reference interest123456"),
    ],
)
def test_merchant_identity_and_ambiguous_numbers_do_not_disappear(left, right):
    result = cluster_descriptions(rows(left, right), ClusterConfig(preset="broader"))
    assert len(result.groups) == 2
    assert all(not variant.ignored_references for group in result.groups for variant in group.variants)


@pytest.mark.parametrize(
    "qualifier", ["refund", "reversal", "fee", "interest", "transfer", "not", "no", "without", "don't", "can't"]
)
def test_meaningful_financial_qualifiers_are_protected(qualifier):
    result = cluster_descriptions(
        rows("Acme subscription service", f"Acme subscription service {qualifier}"), ClusterConfig(preset="broader")
    )
    assert len(result.groups) == 2
    assert qualifier in {
        word for group in result.groups for variant in group.variants for word in variant.normalized_text.split()
    }


@pytest.mark.parametrize("left,right", [("", " "), ("12345", "67890"), ("PAYPAL", "paypal"), ("payment", "PAYMENT")])
def test_weak_text_only_uses_exact_original_matches(left, right):
    inputs = rows(left, right, left)
    result = cluster_descriptions(inputs)
    assert memberships(result) == {frozenset({"0", "2"}), frozenset({"1"})}
    assert_coverage(result, inputs)


def test_duplicate_weights_and_original_variant_counts():
    inputs = rows("Acme REF 123456", "Acme REF 987654", "Acme REF 123456", "other unique")
    result = cluster_descriptions(inputs)
    group = next(group for group in result.groups if "0" in group.member_ids)
    assert group.member_ids == ("0", "1", "2")
    assert sorted(len(variant.member_ids) for variant in group.variants) == [1, 2]
    assert group.label == "Acme REF 123456"
    assert_coverage(result, inputs)


def test_full_transaction_multiplicity_reaches_dbscan_and_tfidf(monkeypatch):
    import numpy as np
    from sklearn.cluster import DBSCAN
    from sklearn.feature_extraction.text import TfidfVectorizer

    observed = {}
    original_fit = DBSCAN.fit_predict
    original_transform = TfidfVectorizer.transform

    def fit(self, features, *, sample_weight):
        observed["weights"] = sample_weight.copy()
        return original_fit(self, features, sample_weight=sample_weight)

    def transform(self, texts):
        observed["idf"] = dict(zip(self.get_feature_names_out(), self.idf_, strict=True))
        return original_transform(self, texts)

    monkeypatch.setattr(DBSCAN, "fit_predict", fit)
    monkeypatch.setattr(TfidfVectorizer, "transform", transform)
    inputs = rows("Acme alpha", "Acme alpha", "Acme alpha", "Acme beta")
    result = cluster_descriptions(inputs)
    assert observed["weights"].tolist() == [3, 1]
    assert observed["idf"]["alpha"] == pytest.approx(np.log(5 / 4) + 1)
    assert observed["idf"]["beta"] == pytest.approx(np.log(5 / 2) + 1)
    assert_coverage(result, inputs)


def test_cohorts_and_whole_group_action_intersection():
    inputs = (
        DescriptionClusterInput("a", "Acme", "ready", frozenset({"a", "b"})),
        DescriptionClusterInput("b", "Acme", "ready", frozenset({"b", "c"})),
        DescriptionClusterInput("c", "Acme", "ready", frozenset({"a", "c"})),
        DescriptionClusterInput("d", "Acme", "attention", frozenset({"a", "b"})),
        DescriptionClusterInput("e", "Acme", "ready", frozenset()),
    )
    result = cluster_descriptions(inputs)
    assert not any({"a", "b", "c"} <= set(group.member_ids) for group in result.groups)
    assert any(len(group.member_ids) == 2 for group in result.groups)
    assert_coverage(result, inputs)


def test_stable_membership_labels_keys_and_explanations_across_input_order():
    inputs = rows("Acme REF 123456", "ACME ref 654321", "other unique", "Acme REF 123456")
    expected = cluster_descriptions(inputs)
    for permutation in permutations(inputs):
        assert cluster_descriptions(permutation) == expected
    with pytest.raises(dataclasses.FrozenInstanceError):
        expected.groups[0].label = "changed"


def test_complete_link_refinement_splits_dbscan_chain():
    import numpy as np
    from sklearn.cluster import DBSCAN
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_distances

    inputs = rows("Acme alpha beta gamma", "Acme alpha beta gamma delta", "Acme beta gamma delta")
    texts = sorted(row.description.casefold() for row in inputs)
    distances = cosine_distances(TfidfVectorizer().fit_transform(texts))
    # This fixture is a real transitive DBSCAN chain at Standard strength.
    labels = DBSCAN(eps=0.3, min_samples=2, metric="precomputed").fit_predict(distances)
    assert len(set(labels)) == 1 and labels[0] != -1
    assert np.max(distances) > 0.3
    result = cluster_descriptions(inputs)
    assert len(result.groups) >= 2
    by_text = {text: index for index, text in enumerate(texts)}
    by_id = {row.row_id: by_text[row.description.casefold()] for row in inputs}
    for group in result.groups:
        indexes = [by_id[member] for member in group.member_ids]
        assert np.max(distances[np.ix_(indexes, indexes)]) <= 0.3 + 1e-12
    assert_coverage(result, inputs)


@pytest.mark.parametrize(
    "override,reason",
    [
        ({"max_rows": 1}, "row_limit"),
        ({"max_unique_texts": 1}, "unique_text_limit"),
        ({"max_total_characters": 1}, "total_character_limit"),
        ({"max_description_characters": 1}, "description_length_limit"),
        ({"max_features": 1}, "feature_limit"),
        ({"max_neighbor_edges": 1}, "neighbor_edge_limit"),
        ({"max_refinement_comparisons": 1}, "refinement_comparison_limit"),
    ],
)
def test_explicit_resource_fallback_preserves_every_row(override, reason):
    inputs = rows("Acme alpha beta", "Acme alpha beta gamma", "Acme alpha beta delta", "Acme alpha beta")
    result = cluster_descriptions(inputs, ClusterConfig(preset="broader", **override))
    assert result.fallback_reason == reason
    assert all(group.method in {"exact", "singleton"} for group in result.groups)
    assert_coverage(result, inputs)


def test_dependency_failure_exact_fallback_does_not_drop_rows(monkeypatch):
    def missing():
        raise ImportError("synthetic dependency refusal")

    monkeypatch.setattr(clustering, "_normalizer", missing)
    inputs = rows("Acme", "ACME", "Acme")
    result = cluster_descriptions(inputs)
    assert result.fallback_reason == "dependency_unavailable"
    assert memberships(result) == {frozenset({"0", "2"}), frozenset({"1"})}
    assert_coverage(result, inputs)


def test_dense_neighborhood_falls_back_with_bounded_chunks(monkeypatch):
    import sklearn.metrics

    original = sklearn.metrics.pairwise_distances_chunked
    shapes = []

    def chunks(*args, **kwargs):
        for chunk in original(*args, **kwargs):
            shapes.append(chunk.shape)
            yield chunk

    monkeypatch.setattr(sklearn.metrics, "pairwise_distances_chunked", chunks)
    shared = "Acme " + "shared alpha beta gamma delta " * 20
    inputs = rows(*(f"{shared} marker{index}" for index in range(600)))
    result = cluster_descriptions(
        inputs, ClusterConfig(preset="broader", max_neighbor_edges=1000, working_memory_mib=1)
    )
    assert result.fallback_reason == "neighbor_edge_limit"
    assert shapes and all(height < len(inputs) and width == len(inputs) for height, width in shapes)
    assert all(height * width * 8 <= 1024**2 for height, width in shapes)
    assert_coverage(result, inputs)


@pytest.mark.parametrize("checkpoint", [1, 5, 12, 20, 30])
def test_cancellation_never_publishes_partial_groups(checkpoint):
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= checkpoint

    inputs = rows(*(f"Acme synthetic merchant {index}" for index in range(20)))
    with pytest.raises(AnalysisCancelled):
        cluster_descriptions(inputs, cancelled=cancelled)


def test_cancellation_inside_neighbor_chunks(monkeypatch):
    original = clustering._neighbors
    cancelled_now = False

    def neighbors(features, config, cancelled):
        nonlocal cancelled_now
        cancelled_now = True
        return original(features, config, cancelled)

    monkeypatch.setattr(clustering, "_neighbors", neighbors)
    with pytest.raises(AnalysisCancelled):
        cluster_descriptions(rows("Acme alpha", "Acme beta"), cancelled=lambda: cancelled_now)


def test_no_financial_global_cache_or_heavy_import_at_startup():
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys,json; import parsetrail.core.description_clustering; print(json.dumps([x for x in ('nltk','numpy','scipy','sklearn','pandas','PySide6','sqlite3') if x in sys.modules]))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(completed.stdout) == []


def test_empty_scope_and_invalid_frozen_input():
    assert cluster_descriptions(()).groups == ()
    for inputs in ([*rows("Acme")], rows("Acme") * 2):
        with pytest.raises(AnalysisInputError):
            cluster_descriptions(inputs)
    with pytest.raises(AnalysisInputError):
        cluster_descriptions(rows("Acme"), ClusterConfig(preset="unknown"))
    with pytest.raises(AnalysisInputError):
        cluster_descriptions(rows("Acme"), ClusterConfig(max_rows=0))
