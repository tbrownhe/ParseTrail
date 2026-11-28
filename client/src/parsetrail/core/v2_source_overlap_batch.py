"""Immutable, atomic occurrence decisions; source evidence and money are untouched."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace

from parsetrail.core.v2_evidence_reference import EvidenceReferenceError, decode_source_allocation
from parsetrail.core.v2_profile_store import ProfileFormatError
from parsetrail.core.v2_source_overlap import OVERLAP_RULE, nearby_source_pair, pairwise_source_group
from parsetrail.core.v2_storage_ids import StorageIdentityError, digest_bytes, observation_ids
from parsetrail.core.v2_transactions import owns_transaction, transaction_scope
from parsetrail.core.v2_transfer_batch import profile_identity


@dataclass(frozen=True)
class SourceOverlapSelection:
    left_row_id: str
    right_row_id: str
    decision: str
    retained_row_id: str | None = None


@dataclass(frozen=True)
class SourceOverlapBatchPreview:
    selections: tuple[SourceOverlapSelection, ...]
    candidates: tuple
    results: tuple
    reason: str
    basis_sha256: str
    profile_sha256: str
    rule: str
    prior_revision_ids: tuple[int | None, ...]
    revision_ids: tuple[int, ...]
    request_sha256: str
    preview_sha256: str

    @property
    def changed_pair_count(self):
        return len(self.selections)


@dataclass(frozen=True)
class SourceOverlapBatchResult:
    candidates: tuple
    revision_ids: tuple[int, ...]
    already_saved: bool = False


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _request(preview):
    return _digest(
        [
            "source-occurrence-set-1",
            preview.rule,
            [asdict(item) for item in preview.selections],
            preview.reason,
            preview.basis_sha256,
            preview.profile_sha256,
            preview.prior_revision_ids,
            preview.revision_ids,
        ]
    )


def preview_digest(preview):
    fields = asdict(preview)
    fields.pop("preview_sha256")
    return _digest(["source-occurrence-preview-1", fields])


def _reason(reason):
    if type(reason) is not str or not 0 < len(reason.strip()) <= 410:
        raise ProfileFormatError("source_overlap_batch_reason_required")
    return reason.strip()


def _saved_reason(preview):
    return f"{preview.reason}\n[Occurrence set {preview.request_sha256}]"


def _display_reason(reason):
    return re.sub(r"\n\[Occurrence set [0-9a-f]{64}\]$", "", reason)


def _check(cancelled):
    if cancelled is not None and cancelled():
        raise ProfileFormatError("source_overlap_batch_cancelled")


def _selections(selections):
    if type(selections) is not tuple or not 1 <= len(selections) <= 2000:
        raise ProfileFormatError("source_overlap_batch_selection_invalid")
    result, seen = [], set()
    for item in selections:
        if (
            type(item) is not SourceOverlapSelection
            or type(item.left_row_id) is not str
            or type(item.right_row_id) is not str
            or item.left_row_id == item.right_row_id
            or item.decision not in {"distinct", "repeat", "pending"}
            or (item.decision == "repeat" and item.retained_row_id not in (item.left_row_id, item.right_row_id))
            or (item.decision != "repeat" and item.retained_row_id is not None)
        ):
            raise ProfileFormatError("source_overlap_review_invalid")
        left, right = sorted((item.left_row_id, item.right_row_id))
        if (left, right) in seen:
            raise ProfileFormatError("source_overlap_batch_duplicate_pair")
        seen.add((left, right))
        result.append(replace(item, left_row_id=left, right_row_id=right))
    return tuple(sorted(result, key=lambda item: (item.left_row_id, item.right_row_id)))


def _shadow(store, selections, rows, reviews, revision_ids, cancelled):
    """Evaluate the whole final graph, independent of selected pair order."""
    shadow = dict(reviews)
    selected = {(item.left_row_id, item.right_row_id): item for item in selections}
    raw_sources = {}
    for item, revision in zip(selections, revision_ids, strict=True):
        _check(cancelled)
        pair = item.left_row_id, item.right_row_id
        left, right = rows.get(pair[0]), rows.get(pair[1])
        if left is None or right is None or not nearby_source_pair(left, right):
            raise ProfileFormatError("source_overlap_pair_unavailable")
        if item.decision == "repeat":
            components = []
            for row in (left, right):
                if row.source_sha256 not in raw_sources:
                    from parsetrail.core.v2_source_facts import read_source_observations

                    raw_sources[row.source_sha256] = {
                        raw.row_id: raw for raw in read_source_observations(store.connection, row.source_sha256)
                    }
                components.append(
                    tuple(
                        (part.role, part.amount.minor) for part in raw_sources[row.source_sha256][row.row_id].components
                    )
                )
            if components[0] != components[1]:
                raise ProfileFormatError("source_overlap_component_conflict")
        shadow[pair] = revision, item.decision, item.retained_row_id
    aliases = {}
    for (left, right), (revision, decision, retained) in shadow.items():
        if decision != "repeat":
            continue
        excluded = right if retained == left else left
        if excluded in aliases or retained not in (left, right):
            raise ProfileFormatError("source_overlap_chain_or_conflict")
        aliases[excluded] = retained, revision
    if any(root in aliases for root, _revision in aliases.values()):
        raise ProfileFormatError("source_overlap_chain_or_conflict")
    for excluded in aliases:
        row = rows[excluded]
        if row.active_allocated_minor or (row.has_journal_history and not row.repeat_support_history_validated):
            raise ProfileFormatError("source_overlap_excluded_has_journal_history")
    groups = store._source_overlap_groups(rows, aliases)
    for members in groups.values():
        if len(members) < 2:
            continue
        sources = [rows[row_id].source_sha256 for row_id in members]
        if len(set(sources)) != len(sources):
            raise ProfileFormatError("source_overlap_occurrence_multiplicity")
        if not pairwise_source_group(rows[row_id] for row_id in members):
            raise ProfileFormatError("source_overlap_group_not_pairwise_eligible")
        if any(
            decision == "distinct" and set(pair) <= members for pair, (_revision, decision, _retained) in shadow.items()
        ):
            raise ProfileFormatError("source_overlap_conflicts_with_distinct")
    for pair, item in selected.items():
        if (
            item.decision != "repeat"
            and aliases.get(pair[0], (pair[0], None))[0] == aliases.get(pair[1], (pair[1], None))[0]
        ):
            raise ProfileFormatError("source_overlap_clear_repeat_first")
    return shadow, aliases


def _build(store, selections, reason, expected_basis, expected_profile, cancelled, *, index=None, basis=None):
    _check(cancelled)
    if profile_identity(store) != expected_profile:
        raise ProfileFormatError("source_overlap_profile_changed")
    basis = store._source_overlap_basis() if basis is None else basis
    if type(expected_basis) is not str or basis != expected_basis:
        raise ProfileFormatError("source_overlap_changed_since_selection")
    rows, _nearby, reviews, aliases = store._source_overlap_index() if index is None else index
    next_revision = store.connection.execute(
        "SELECT coalesce(max(revision_id),0)+1 FROM SourceOverlapReviews"
    ).fetchone()[0]
    revisions = tuple(range(next_revision, next_revision + len(selections)))
    prior = tuple(reviews.get((item.left_row_id, item.right_row_id), (None, None, None))[0] for item in selections)
    shadow, after_aliases = _shadow(store, selections, rows, reviews, revisions, cancelled)
    before = tuple(
        store._source_overlap_candidate(rows[item.left_row_id], rows[item.right_row_id], reviews, aliases, basis)
        for item in selections
    )
    after = tuple(
        store._source_overlap_candidate(rows[item.left_row_id], rows[item.right_row_id], shadow, after_aliases, basis)
        for item in selections
    )
    preview = SourceOverlapBatchPreview(
        selections, before, after, reason, basis, expected_profile, OVERLAP_RULE, prior, revisions, "", ""
    )
    preview = replace(preview, request_sha256=_request(preview))
    return replace(preview, preview_sha256=preview_digest(preview))


def preview(store, selections, *, reason, expected_basis_sha256, expected_profile_sha256, cancelled=None):
    selections, reason = _selections(selections), _reason(reason)
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("source_overlap_requires_committed_snapshot")
    with transaction_scope(store, write=False):
        with (
            store._verified_transfer_operation(cancelled),
            store._verified_source_operation(cancelled, retained_sources=frozenset()),
        ):
            return _build(store, selections, reason, expected_basis_sha256, expected_profile_sha256, cancelled)


def _apply(store, preview, cancelled):
    reason = _saved_reason(preview)
    try:
        references = {
            key: decode_source_allocation(key)
            for item in preview.selections
            for key in (item.left_row_id, item.right_row_id)
        }
        identifiers = observation_ids(store.connection, references.values())
    except (EvidenceReferenceError, StorageIdentityError):
        raise ProfileFormatError("source_overlap_pair_unavailable") from None
    epoch = store.connection.total_changes
    for item, revision in zip(preview.selections, preview.revision_ids, strict=True):
        _check(cancelled)
        if store.connection.total_changes != epoch:
            raise ProfileFormatError("source_overlap_unexpected_write")
        store.connection.execute(
            "INSERT INTO SourceOverlapReviews(revision_id,left_row_id,right_row_id,decision,retained_row_id,basis_sha256,reason) VALUES (?,?,?,?,?,?,?)",
            (
                revision,
                *sorted((identifiers[references[item.left_row_id]], identifiers[references[item.right_row_id]])),
                item.decision,
                identifiers[references[item.retained_row_id]] if item.retained_row_id is not None else None,
                digest_bytes(preview.basis_sha256),
                reason,
            ),
        )
        # The mandatory current-format revision trigger records this decision
        # in the same transaction. No other side effects are admitted here.
        if store.connection.total_changes != epoch + 2:
            raise ProfileFormatError("source_overlap_unexpected_write")
        epoch = store.connection.total_changes
    _check(cancelled)
    if store.connection.total_changes != epoch:
        raise ProfileFormatError("source_overlap_unexpected_write")
    # Rebuild mutable review/group/history state after writes. Only immutable
    # source verification survives this transaction's first changed write epoch.
    rows, _nearby, reviews, aliases = store._source_overlap_index()
    basis = store._source_overlap_basis()
    candidates = tuple(
        store._source_overlap_candidate(rows[item.left_row_id], rows[item.right_row_id], reviews, aliases, basis)
        for item in preview.selections
    )
    _check(cancelled)
    return SourceOverlapBatchResult(candidates, preview.revision_ids)


def post(store, preview, *, cancelled=None):
    store._require_writable()
    if (
        type(preview) is not SourceOverlapBatchPreview
        or preview.rule != OVERLAP_RULE
        or _selections(preview.selections) != preview.selections
        or _reason(preview.reason) != preview.reason
        or preview.request_sha256 != _request(preview)
        or preview.preview_sha256 != preview_digest(preview)
    ):
        raise ProfileFormatError("source_overlap_batch_preview_invalid")
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("source_overlap_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            with (
                store._verified_transfer_operation(cancelled),
                store._verified_source_operation(cancelled, retained_sources=frozenset()),
            ):
                if profile_identity(store) != preview.profile_sha256:
                    raise ProfileFormatError("source_overlap_profile_changed")
                index = store._source_overlap_index()
                rows, _nearby, reviews, aliases = index
                reason = _saved_reason(preview)
                retry = len(preview.revision_ids) == len(preview.selections) and all(
                    reviews.get((item.left_row_id, item.right_row_id))
                    == (revision, item.decision, item.retained_row_id)
                    and store.connection.execute(
                        "SELECT basis_sha256,reason FROM SourceOverlapReviews WHERE revision_id=?", (revision,)
                    ).fetchone()
                    == (digest_bytes(preview.basis_sha256), reason)
                    for item, revision in zip(preview.selections, preview.revision_ids, strict=True)
                )
                if retry:
                    basis = store._source_overlap_basis()
                    candidates = tuple(
                        store._source_overlap_candidate(
                            rows[item.left_row_id], rows[item.right_row_id], reviews, aliases, basis
                        )
                        for item in preview.selections
                    )
                    _check(cancelled)
                    return SourceOverlapBatchResult(candidates, preview.revision_ids, True)
                current = _build(
                    store,
                    preview.selections,
                    preview.reason,
                    preview.basis_sha256,
                    preview.profile_sha256,
                    cancelled,
                    index=index,
                )
                if current != preview:
                    raise ProfileFormatError("source_overlap_batch_preview_changed")
                result = _apply(store, preview, cancelled)
                return result
        except BaseException:
            raise


def record_one(store, left, right, *, decision, retained_row_id, reason, expected_basis_sha256):
    """Keep the existing single-pair service, using one owning verification pass."""
    store._require_writable()
    selections = _selections((SourceOverlapSelection(left, right, decision, retained_row_id),))
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise ProfileFormatError("source_overlap_review_invalid")
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise ProfileFormatError("source_overlap_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            with store._verified_transfer_operation(), store._verified_source_operation(retained_sources=frozenset()):
                if len(reason.strip()) > 410:
                    result = store._record_source_overlap_review(
                        left,
                        right,
                        decision=decision,
                        retained_row_id=retained_row_id,
                        reason=reason,
                        expected_basis_sha256=expected_basis_sha256,
                        _owns_transaction=False,
                    )
                else:
                    index = store._source_overlap_index()
                    basis = store._source_overlap_basis()
                    if basis != expected_basis_sha256:
                        raise ProfileFormatError("source_overlap_changed_since_selection")
                    rows, _nearby, reviews, aliases = index
                    item = selections[0]
                    pair = item.left_row_id, item.right_row_id
                    old = reviews.get(pair)
                    saved = (
                        store.connection.execute(
                            "SELECT reason FROM SourceOverlapReviews WHERE revision_id=?", (old[0],)
                        ).fetchone()
                        if old
                        else None
                    )
                    if (
                        old
                        and all(row_id in rows for row_id in pair)
                        and old[1:] == (decision, retained_row_id)
                        and saved
                        and _display_reason(saved[0]) == reason.strip()
                    ):
                        candidate = store._source_overlap_candidate(
                            rows[pair[0]], rows[pair[1]], reviews, aliases, basis
                        )
                        if candidate.state == decision and candidate.retained_row_id == retained_row_id:
                            return candidate
                    prepared = _build(
                        store,
                        selections,
                        _reason(reason),
                        expected_basis_sha256,
                        profile_identity(store),
                        None,
                        index=index,
                        basis=basis,
                    )
                    result = _apply(store, prepared, None).candidates[0]
                return result
        except BaseException:
            raise
