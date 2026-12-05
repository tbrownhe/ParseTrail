"""Bounded, local description suggestions. No accounting decisions or store access.

Fit one frozen caller-owned scope. Search and sort must not alter these inputs.
All caches and NLP objects belong to this call; importing this module is cheap.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Literal

from parsetrail.core.analysis import AnalysisInputError, CancellationCheck, check_cancelled
from parsetrail.core.english_stopwords import ENGLISH_STOP_WORDS

MATCH_BREADTH_PRESETS = (
    ("very_narrow", "Very narrow"),
    ("stricter", "Narrow"),
    ("standard", "Standard"),
    ("moderate", "Moderately broad"),
    ("broader", "Broad"),
    ("broad", "Very broad"),
    ("very_broad", "Widest"),
)
_DISTANCES = {
    "very_narrow": 0.1,
    "stricter": 0.2,
    "standard": 0.3,
    "moderate": 0.4,
    "broader": 0.5,
    "broad": 0.65,
    "very_broad": 0.8,
}
_QUALIFIERS = frozenset(
    "refund refunded refunds reversal reversed reversals fee fees interest transfer transfers "
    "chargeback chargebacks no nor not never without cannot isnt wasnt didnt dont wont "
    "don't doesn't didn't isn't wasn't weren't won't can't couldn't wouldn't shouldn't "
    "hasn't haven't hadn't aren't mustn't needn't".split()
)
_STOPWORDS = ENGLISH_STOP_WORDS - _QUALIFIERS
_CONTEXT = frozenset(
    "payment payments paid purchase purchases debit credit card pos online visa mastercard "
    "paypal square stripe tst sq pp ach transaction transactions recurring pending processor "
    "authorized store shop cafe caf\u00e9".split()
)
# Preserve unrecognized numbers. A reference label or a specific payment wrapper
# is required, except for the bounded corpus-supported leading-code rule below.
_REFERENCE = re.compile(
    r"\b(?:ref(?:erence)?|(?:txn|trn|transaction)\s+id)(?:\s*[:#=\-]\s*|\s+)"
    r"(?P<value>[a-z0-9]+(?:[-/][a-z0-9]+)*)\b",
    re.IGNORECASE,
)
_TRACE = re.compile(r"\btrace(?:\s*[:#=\-]\s*|\s+)(?P<value>\d{12,15})\b", re.IGNORECASE)
_CARD_PAYMENT = re.compile(
    r"\b(?P<kind>purchase|recurring\s+payment|payment)\s+authorized\s+on\s+"
    r"(?P<date>(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01]))\s+"
    r"(?P<merchant>.+?)\s+(?P<reference>[a-z]\d{12,17})\s+(?P<card>card\s+\d{4})\b"
)
_LEADING_CODE = re.compile(r"^\s*(?P<value>\d{4})\s+(?P<tail>.+?)\s*$")
_ADDRESS_CONTEXT = frozenset(
    "street st avenue ave road rd drive dr lane ln suite unit route building apartment apt "
    "branch location outlet account card".split()
)
_RECIPIENT_CONTEXT = frozenset({"paypal", "pp", "square", "sq", "stripe", "tst", "venmo", "zelle", "cashapp"})
_PHONE = re.compile(r"(?<![\w\d])\(?(\d{3})\)?[-. ]+(\d{3})[-. ]+(\d{4})(?![\w\d])")
_AIRBNB_BOOKING = re.compile(
    r"^\s*airbnb(?:\s*\*\s*|\s+)(?P<booking>(?:hm|ta)[a-z0-9]{6,12})\s+"
    r"(?:(?P<phone>\d{10})\s*(?P<phone_region>[a-z]{2})"
    r"|(?P<site>(?:www\.)?airbnb\.com)\s+(?P<site_region>[a-z]{2})(?:\s+(?P<reference>\d{6,12}))?)"
    r"(?P<qualifiers>(?:\s+(?:"
    + "|".join(re.escape(word) for word in sorted(_QUALIFIERS, key=lambda word: (-len(word), word)))
    + r"))*)\s*$"
)


@dataclass(frozen=True)
class DescriptionClusterInput:
    row_id: str
    description: str
    cohort: str
    allowed_actions: frozenset[str]


@dataclass(frozen=True)
class ClusterConfig:
    preset: Literal["very_narrow", "stricter", "standard", "moderate", "broader", "broad", "very_broad"] = "standard"
    ignore_references: bool = True
    merchant_variants: bool = False
    max_rows: int = 100_000
    max_unique_texts: int = 20_000
    max_total_characters: int = 8_000_000
    max_description_characters: int = 4096
    max_features: int = 50_000
    max_neighbor_edges: int = 1_000_000
    max_refinement_comparisons: int = 2_000_000
    working_memory_mib: int = 4


@dataclass(frozen=True)
class DescriptionVariant:
    description: str
    member_ids: tuple[str, ...]
    normalized_text: str
    ignored_references: tuple[str, ...]


@dataclass(frozen=True)
class DescriptionGroup:
    key: str
    label: str
    member_ids: tuple[str, ...]
    variants: tuple[DescriptionVariant, ...]
    common_allowed_actions: frozenset[str]
    shared_words: tuple[str, ...]
    explanation: str
    method: Literal["similar", "exact", "singleton"]


@dataclass(frozen=True)
class DescriptionClusteringResult:
    groups: tuple[DescriptionGroup, ...]
    preset: str
    similarity_distance: float
    fallback_reason: str | None
    normalized_variant_count: int


@dataclass(frozen=True)
class _Normalized:
    text: str
    tokens: tuple[str, ...]
    anchor: str
    qualifiers: tuple[str, ...]
    references: tuple[str, ...]
    merchant_words: frozenset[str]
    recipient_context: bool

    @property
    def informative(self):
        return bool(self.anchor) and any(
            any(character.isalpha() for character in token)
            for token in self.tokens
            if token not in _CONTEXT and token not in _QUALIFIERS
        )


class _Limit(Exception):
    pass


def _varying_leading_references(rows, cancelled):
    """Recognize only strongly repeated exact tails, never arbitrary four digits.

    This is a scope-local wording heuristic, not certified transaction identity.
    A merchant year, street address or thin generic tail is insufficient evidence.
    """
    families = defaultdict(lambda: defaultdict(set))
    for row in rows:
        check_cancelled(cancelled)
        text = unicodedata.normalize("NFKC", row.description).casefold()
        match = _LEADING_CODE.fullmatch(text)
        if not match:
            continue
        tail = " ".join(match["tail"].split())
        words = set(re.findall(r"[^\W\d_]+", tail))
        meaningful = {word for word in words - _STOPWORDS - _CONTEXT - _QUALIFIERS if len(word) >= 2}
        if len(meaningful) < 2 or words & _ADDRESS_CONTEXT:
            continue
        families[row.cohort, tail][match["value"]].add(row.description)
    recognized = set()
    for (cohort, _tail), variants in families.items():
        check_cancelled(cancelled)
        if len(variants) < 8 or all(1900 <= int(value) <= 2099 for value in variants):
            continue
        recognized.update((cohort, description) for originals in variants.values() for description in originals)
    return recognized


def _normalizer():
    # Corpus-free: no nltk.data lookup or download, including on first use.
    from nltk.tokenize import RegexpTokenizer

    tokenizer = RegexpTokenizer(r"[^\W_]+(?:['’][^\W_]+)*")

    def normalize(original, *, varying_leading_reference=False, ignore_references=True):
        text = unicodedata.normalize("NFKC", original).casefold().replace("\u2019", "'")
        # Preserve every digit, merely giving phone-shaped contact formatting one
        # representation. A compact unknown number is never discarded by this.
        text = _PHONE.sub(lambda match: "".join(match.groups()), text)
        references = []

        booking = _AIRBNB_BOOKING.fullmatch(text) if ignore_references else None
        if booking is not None and not any(word in booking["booking"] for word in _QUALIFIERS):
            # A finite provider descriptor, not a rule that arbitrary mixed
            # letters/numbers are references. Product models and bare Airbnb
            # numbers outside this complete shape retain their meaning.
            references.append("Booking reference: " + booking["booking"])
            references.append("Booking contact: " + (booking["phone"] or booking["site"]))
            if booking["reference"]:
                references.append("Booking payment reference: " + booking["reference"])
            region = booking["phone_region"] or booking["site_region"]
            text = "airbnb " + region + booking["qualifiers"]

        if ignore_references and varying_leading_reference:
            leading = _LEADING_CODE.fullmatch(text)
            if leading:
                references.append("Varying leading reference (scope-based suggestion): " + leading["value"])
                text = leading["tail"]

        def card_payment(match):
            try:
                month, day = (int(part) for part in match["date"].split("/"))
                # A year is absent: February 29 is possible, February 31 is not.
                date(2000, month, day)
            except ValueError:
                return match.group()
            references.append("Payment date: " + match["date"])
            references.append("Payment reference: " + match["reference"])
            # Retain account/card endings, merchant numbers and all financial
            # qualifiers. The wrapper is not a payee or an accounting decision.
            return match["kind"] + " " + match["merchant"] + " " + match["card"]

        if ignore_references:
            text = _CARD_PAYMENT.sub(card_payment, text)

        def mask(match):
            value = match.group("value")
            compact = re.sub(r"[-/]", "", value)
            if len(compact) < 6 or sum(character.isdigit() for character in compact) < 3:
                return match.group()
            # Never hide a financial qualifier embedded in an alleged ID.
            if any(word in compact for word in _QUALIFIERS):
                return match.group()
            references.append("Labelled reference: " + match.group())
            return " "

        if ignore_references:
            text = _TRACE.sub(mask, _REFERENCE.sub(mask, text))
        tokens = tuple(token for token in tokenizer.tokenize(text) if token not in _STOPWORDS)
        anchors = tuple(token for token in tokens if token not in _CONTEXT and token not in _QUALIFIERS)
        return _Normalized(
            " ".join(tokens),
            tokens,
            anchors[0] if anchors else "",
            tuple(
                sorted(
                    (set(tokens) & _QUALIFIERS) | {token for token in tokens if any(char.isdigit() for char in token)}
                )
            ),
            tuple(references),
            frozenset(token for token in anchors if token.isalpha()),
            bool(set(tokens) & _RECIPIENT_CONTEXT),
        )

    return normalize


def _group(rows, normalized, *, method, preset):
    rows = tuple(sorted(rows, key=lambda row: row.row_id))
    originals = defaultdict(list)
    for row in rows:
        originals[row.description].append(row.row_id)
    variants = tuple(
        DescriptionVariant(
            description,
            tuple(ids),
            normalized[rows[0].cohort, description].text
            if (rows[0].cohort, description) in normalized
            else description,
            normalized[rows[0].cohort, description].references if (rows[0].cohort, description) in normalized else (),
        )
        for description, ids in sorted(originals.items())
    )
    label = min(variants, key=lambda variant: (-len(variant.member_ids), variant.description)).description
    common = frozenset.intersection(*(row.allowed_actions for row in rows))
    token_sets = [
        set(normalized[rows[0].cohort, description].tokens)
        for description in originals
        if (rows[0].cohort, description) in normalized
    ]
    shared = tuple(sorted(set.intersection(*token_sets))) if token_sets else ()
    actual_method = "singleton" if len(rows) == 1 else method
    explanation = {
        "similar": f"Suggested by description similarity at {dict(MATCH_BREADTH_PRESETS)[preset]} breadth; originals are preserved.",
        "exact": "Exact original descriptions; originals are preserved.",
        "singleton": "No compatible description group; original is preserved.",
    }[actual_method]
    ignored = tuple(reference for variant in variants for reference in variant.ignored_references)
    if actual_method == "similar" and ignored:
        if any(reference.startswith("Labelled reference:") for reference in ignored):
            explanation += " Explicitly labelled reference numbers were ignored for matching."
        if any(reference.startswith("Payment date:") for reference in ignored):
            explanation += " Payment-wrapper dates and references were ignored for matching."
        if any(reference.startswith("Varying leading reference") for reference in ignored):
            explanation += (
                " Varying leading references were ignored using repeated wording in this scope; inspect originals."
            )
        if any(reference.startswith("Booking reference:") for reference in ignored):
            explanation += " Booking references and contact details in a recognized provider descriptor were ignored."
    identity = json.dumps([rows[0].cohort, [row.row_id for row in rows]], ensure_ascii=False, separators=(",", ":"))
    return DescriptionGroup(
        hashlib.sha256(identity.encode()).hexdigest(),
        label,
        tuple(row.row_id for row in rows),
        variants,
        common,
        shared,
        explanation,
        actual_method,
    )


def _exact(rows, config, reason, cancelled, normalized=None):
    """Never lose noise or merge different low-information original strings."""
    buckets = defaultdict(list)
    for row in rows:
        check_cancelled(cancelled)
        buckets[row.cohort, row.description].append(row)
    groups = []
    for bucket in buckets.values():
        # Intersect the whole group's actions, not just each pair's actions.
        by_actions = defaultdict(list)
        for row in bucket:
            if not row.allowed_actions:
                groups.append(_group((row,), normalized or {}, method="singleton", preset=config.preset))
            else:
                by_actions[row.allowed_actions].append(row)
        compatible = []
        for allowed, rows_with_actions in sorted(by_actions.items(), key=lambda item: tuple(sorted(item[0]))):
            check_cancelled(cancelled)
            for members, actions in compatible:
                if actions & allowed:
                    members.extend(rows_with_actions)
                    actions.intersection_update(allowed)
                    break
            else:
                compatible.append((list(rows_with_actions), set(allowed)))
        groups.extend(
            _group(members, normalized or {}, method="exact", preset=config.preset) for members, _ in compatible
        )
    return DescriptionClusteringResult(
        tuple(sorted(groups, key=lambda group: group.member_ids)),
        config.preset,
        _DISTANCES[config.preset],
        reason,
        len({value.text for value in (normalized or {}).values()}),
    )


def _neighbors(features, config, cancelled):
    """One bounded dense chunk at a time; only the capped sparse graph survives."""
    import numpy as np
    from scipy.sparse import csr_matrix
    from sklearn.metrics import pairwise_distances_chunked
    from sklearn.neighbors import sort_graph_by_row_values

    indptr, indices, values = [0], [], []
    distance = _DISTANCES[config.preset]
    for chunk in pairwise_distances_chunked(features, metric="cosine", working_memory=config.working_memory_mib):
        check_cancelled(cancelled)
        for row in chunk:
            selected = np.flatnonzero(row <= distance + 1e-12)
            if len(indices) + len(selected) > config.max_neighbor_edges:
                raise _Limit("neighbor_edge_limit")
            indices.extend(selected.tolist())
            values.extend(row[selected].tolist())
            indptr.append(len(indices))
    check_cancelled(cancelled)
    graph = csr_matrix((values, indices, indptr), shape=(features.shape[0], features.shape[0]))
    return sort_graph_by_row_values(graph, copy=False, warn_when_not_sorted=False)


def _merchant_compatible(left, right, *, variants):
    if left.recipient_context or right.recipient_context:
        # A wider cosine radius must not turn a shared first/last name into a
        # shared recipient. Matching intermediary and full informative wording
        # remain required even when the generic merchant anchor happens to agree.
        return bool(
            left.recipient_context
            and right.recipient_context
            and set(left.tokens) & _RECIPIENT_CONTEXT == set(right.tokens) & _RECIPIENT_CONTEXT
            and left.merchant_words == right.merchant_words
            and (left.anchor == right.anchor or variants)
        )
    if left.anchor == right.anchor:
        return True
    # An explicit wording option permits a shared multiword merchant identity,
    # never a shared processor or one common surname. Unknown numbers and
    # financial qualifiers are checked independently before this comparison.
    return bool(variants and len(left.merchant_words & right.merchant_words) >= 2)


def _cluster_cohort(rows, normalized, config, cancelled, comparisons):
    import numpy as np
    from sklearn.cluster import DBSCAN
    from sklearn.feature_extraction.text import TfidfVectorizer

    by_text = defaultdict(list)
    weak = []
    for row in rows:
        value = normalized[row.cohort, row.description]
        if value.informative and row.allowed_actions:
            by_text[value.text].append(row)
        else:
            weak.append(row)
    groups = list(_exact(weak, config, None, cancelled, normalized).groups)
    if not by_text:
        return groups
    texts = sorted(by_text)
    # max_features+1 detects the cap; never silently discard informative tokens.
    vectorizer = TfidfVectorizer(
        tokenizer=str.split,
        token_pattern=None,
        lowercase=False,
        max_features=config.max_features + 1,
    )
    check_cancelled(cancelled)
    features = vectorizer.fit_transform(texts)
    if len(vectorizer.vocabulary_) > config.max_features:
        raise _Limit("feature_limit")
    weights = np.array([len(by_text[text]) for text in texts], dtype=np.float64)
    # Preserve full transaction document frequency while storing only unique texts.
    frequencies = np.asarray((features > 0).T @ weights).ravel()
    vectorizer.idf_ = np.log((1 + weights.sum()) / (1 + frequencies)) + 1
    check_cancelled(cancelled)
    features = vectorizer.transform(texts)
    graph = _neighbors(features, config, cancelled)
    check_cancelled(cancelled)
    labels = DBSCAN(eps=_DISTANCES[config.preset], min_samples=2, metric="precomputed", n_jobs=1).fit_predict(
        graph,
        sample_weight=weights,
    )
    check_cancelled(cancelled)
    neighborhoods = [set(graph.indices[graph.indptr[index] : graph.indptr[index + 1]]) for index in range(len(texts))]
    clusters = defaultdict(list)
    for index, text in enumerate(texts):
        # Noise stays visible, separately for each unique normalized text.
        cluster_key = int(labels[index]) if labels[index] >= 0 else -index - 1
        # Action sets are units, preserving duplicate weights without O(rows²).
        by_actions = defaultdict(list)
        for row in by_text[text]:
            by_actions[row.allowed_actions].append(row)
        for actions, members in sorted(by_actions.items(), key=lambda item: tuple(sorted(item[0]))):
            clusters[cluster_key].append((index, members, actions))
    for cluster in clusters.values():
        refined = []
        for index, members, actions in cluster:
            check_cancelled(cancelled)
            value = normalized[members[0].cohort, members[0].description]
            for units, common, anchor, qualifiers in refined:
                if (
                    not common & actions
                    or qualifiers != value.qualifiers
                    or (not config.merchant_variants and anchor != value.anchor)
                ):
                    continue
                coherent = True
                for other_index, other_members in units:
                    comparisons[0] += 1
                    if comparisons[0] > config.max_refinement_comparisons:
                        raise _Limit("refinement_comparison_limit")
                    other = normalized[other_members[0].cohort, other_members[0].description]
                    if other_index not in neighborhoods[index] or not _merchant_compatible(
                        value, other, variants=config.merchant_variants
                    ):
                        coherent = False
                        break
                if coherent:
                    units.append((index, members))
                    common.intersection_update(actions)
                    break
            else:
                refined.append(([(index, members)], set(actions), value.anchor, value.qualifiers))
        groups.extend(
            _group(
                [row for _, members in units for row in members],
                normalized,
                method="similar",
                preset=config.preset,
            )
            for units, _, _, _ in refined
        )
    return groups


def cluster_descriptions(
    rows: tuple[DescriptionClusterInput, ...],
    config: ClusterConfig = ClusterConfig(),
    *,
    cancelled: CancellationCheck = None,
) -> DescriptionClusteringResult:
    """Suggest groups without mutating inputs; cancellation raises AnalysisCancelled.

    ``cohort`` encodes the caller's compatible queue/state/kind scope. No group
    crosses cohorts or lacks a common allowed action (except visible singletons).
    Resource/dependency refusal falls back to compatible exact original matches.
    ``fallback_reason`` is a stable machine-readable reason for the UI.
    """
    check_cancelled(cancelled)
    if config.preset not in _DISTANCES:
        raise AnalysisInputError("Unknown description matching strength.")
    if type(config.ignore_references) is not bool or type(config.merchant_variants) is not bool:
        raise AnalysisInputError("Description reference and merchant options must be booleans.")
    for name, value in vars(config).items():
        if name not in {"preset", "ignore_references", "merchant_variants"} and (type(value) is not int or value < 1):
            raise AnalysisInputError("Description grouping limits must be positive integers.")
    if not isinstance(rows, tuple):
        raise AnalysisInputError("Description grouping needs a frozen tuple of rows.")
    seen, total = set(), 0
    reason = "row_limit" if len(rows) > config.max_rows else None
    for row in rows:
        check_cancelled(cancelled)
        if (
            not isinstance(row, DescriptionClusterInput)
            or not isinstance(row.row_id, str)
            or not row.row_id
            or row.row_id in seen
            or not isinstance(row.description, str)
            or not isinstance(row.cohort, str)
            or not isinstance(row.allowed_actions, frozenset)
            or any(not isinstance(action, str) or not action for action in row.allowed_actions)
        ):
            raise AnalysisInputError("Description rows need unique IDs, text, cohort and frozen allowed actions.")
        seen.add(row.row_id)
        total += len(row.description)
        if len(row.description) > config.max_description_characters:
            reason = reason or "description_length_limit"
    rows = tuple(sorted(rows, key=lambda row: (row.cohort, row.description, row.row_id)))
    if total > config.max_total_characters:
        reason = reason or "total_character_limit"
    if reason:
        return _exact(rows, config, reason, cancelled)
    if not rows:
        return DescriptionClusteringResult((), config.preset, _DISTANCES[config.preset], None, 0)
    normalized = {}
    try:
        normalize = _normalizer()
        varying_leading = _varying_leading_references(rows, cancelled) if config.ignore_references else set()
        for row in rows:
            check_cancelled(cancelled)
            key = row.cohort, row.description
            if key not in normalized:
                normalized[key] = normalize(
                    row.description,
                    varying_leading_reference=key in varying_leading,
                    ignore_references=config.ignore_references,
                )
                if len(normalized) > config.max_unique_texts:
                    raise _Limit("unique_text_limit")
        if len({value.text for value in normalized.values()}) > config.max_unique_texts:
            raise _Limit("unique_text_limit")
        cohorts = defaultdict(list)
        for row in rows:
            cohorts[row.cohort].append(row)
        groups, comparisons = [], [0]
        for cohort in cohorts.values():
            check_cancelled(cancelled)
            groups.extend(_cluster_cohort(cohort, normalized, config, cancelled, comparisons))
        check_cancelled(cancelled)
        return DescriptionClusteringResult(
            tuple(sorted(groups, key=lambda group: group.member_ids)),
            config.preset,
            _DISTANCES[config.preset],
            None,
            len({value.text for value in normalized.values()}),
        )
    except ImportError:
        return _exact(rows, config, "dependency_unavailable", cancelled, normalized)
    except _Limit as error:
        return _exact(rows, config, str(error), cancelled, normalized)
