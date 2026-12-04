"""Explicit reported-zero loan-notice reviews, never financial interpretations.

These decisions acknowledge only the admitted notice's reported zero values.
They establish neither historical interest nor reconciliation and reserve no
source amount. Original facts and independent loan journals remain unchanged.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.loan_activity import MOHELA_PARSERS, activity_kind
from parsetrail.core.loan_payments import digest
from parsetrail.core.read_indexes import snapshot_read
from parsetrail.core.resolution import error, now, reason_text
from parsetrail.core.storage_ids import digest_bytes, digest_hex
from parsetrail.core.transactions import require_transaction_start, transaction_scope

MAX_SELECTION = 2000


@dataclass(frozen=True)
class LoanNoticeReview:
    revision_id: int
    row_id: str
    source_sha256: str
    account_id: str
    prior_revision_id: int | None
    action: str
    reason: str
    request_basis: str
    version: str
    created_at: str


@dataclass(frozen=True)
class _NoticeSource:
    row_id: str
    source_sha256: str
    account_id: str | None
    storage_row_id: int
    extraction_id: int
    storage_account_id: int | None
    current: bool


def eligible_zero_notice(parser_id, row):
    """Source-only capability hint; current account/write guards remain separate.

    Source currency is undeclared in this evidence format. The write path requires
    the finite supported parser and a USD principal account, without relabeling
    source currency or deriving missing component values.
    """
    return bool(
        parser_id in MOHELA_PARSERS
        and activity_kind(parser_id, row.description.text) == "capitalization"
        and row.row_role == "activity"
        and row.currency is None
        and type(row.amount.minor) is int
        and row.amount.minor == 0
        and row.amount.provenance == "observed"
        and len(row.components) == 3
        and {part.role for part in row.components} == {"principal", "interest", "fee"}
        and all(
            type(part.amount.minor) is int and part.amount.minor == 0 and part.amount.provenance == "observed"
            for part in row.components
        )
    )


def _sources(store, row_ids=None, *, current=True, bound=True):
    where, args = (
        ("", ())
        if row_ids is None
        else (" AND " + REFERENCE_SQL + " IN (SELECT value FROM json_each(?))", (json.dumps(row_ids),))
    )
    query = (
        "SELECT " + REFERENCE_SQL + ",lower(hex(s.sha256)),a.key,o.row_id,o.extraction_id,a.id,"
        "EXISTS(SELECT 1 FROM CurrentExtractions h WHERE h.source_id=s.id AND h.extraction_id=x.id) "
        "FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
        "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account AND b.source_identity_form=o.source_account_form "
        "LEFT JOIN FileAccountAssertions f ON f.extraction_id=x.id "
        "LEFT JOIN Accounts a ON a.id=COALESCE(r.ledger_account_id,b.ledger_account_id,CASE WHEN o.source_account IS NULL THEN f.ledger_account_id END) "
        "WHERE x.parser_id IN ('mohela_account_history_export','mohela_detailed_export') "
        "AND lower(trim(o.description_text))='capitalized interest' AND o.row_role='activity' "
        "AND o.currency IS NULL AND o.amount_minor=0 AND o.amount_provenance='observed' "
        "AND (SELECT count(*) FROM SourceObservationComponents c WHERE c.row_id=o.row_id)=3 "
        "AND (SELECT count(DISTINCT c.role) FROM SourceObservationComponents c WHERE c.row_id=o.row_id "
        "AND c.role IN ('principal','interest','fee') AND c.amount_minor=0 AND c.amount_provenance='observed')=3"
        + (
            " AND EXISTS(SELECT 1 FROM CurrentExtractions h WHERE h.source_id=s.id AND h.extraction_id=x.id)"
            if current
            else ""
        )
        + (
            " AND a.role='financial' AND a.kind='liability' AND a.tracking_scope='principal_component' AND a.currency='USD'"
            if bound
            else ""
        )
        + where
        + " ORDER BY o.row_id"
    )
    return {
        record[0]: _NoticeSource(*record[:-1], bool(record[-1])) for record in store.connection.execute(query, args)
    }


def qualifying_rows(store, row_ids=None):
    """Set-based current source eligibility; original bytes/locations are not read."""
    with transaction_scope(store):
        return _sources(store, row_ids)


def _version(review):
    return digest(
        [
            "reported-zero-loan-notice-1",
            review.revision_id,
            review.row_id,
            review.source_sha256,
            review.account_id,
            review.prior_revision_id,
            review.action,
            review.reason,
            review.request_basis,
            review.created_at,
        ]
    )


@snapshot_read
def _all_history(store):
    records = store.connection.execute(
        "SELECT v.revision_id," + REFERENCE_SQL + ",lower(hex(s.sha256)),a.key,v.prior_revision_id,"
        "v.action,v.reason,v.request_basis,v.record_sha256,v.created_at "
        "FROM LoanNoticeReviews v JOIN SourceObservations o ON o.row_id=v.row_id AND o.extraction_id=v.extraction_id "
        "JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN Accounts a ON a.id=v.account_id ORDER BY v.revision_id"
    ).fetchall()
    if len(records) != store.connection.execute("SELECT count(*) FROM LoanNoticeReviews").fetchone()[0]:
        raise error("loan_notice_history_integrity")
    if not records:
        return ()
    sources = _sources(store, tuple(record[1] for record in records), current=False, bound=False)
    accounts = dict(
        store.connection.execute(
            "SELECT key,1 FROM Accounts WHERE role='financial' AND kind='liability' AND tracking_scope='principal_component' AND currency='USD'"
        )
    )
    result, latest = [], {}
    try:
        for record in records:
            review = LoanNoticeReview(*record[:7], digest_hex(record[7]), digest_hex(record[8]), record[9])
            prior = latest.get(review.row_id)
            source = sources.get(review.row_id)
            if (
                type(review.revision_id) is not int
                or review.revision_id <= 0
                or source is None
                or source.source_sha256 != review.source_sha256
                or review.account_id not in accounts
                or review.reason != reason_text(review.reason)
                or review.action not in {"reviewed", "reopened"}
                or review.version != _version(review)
                or review.prior_revision_id != (prior.revision_id if prior else None)
                or review.action == "reopened"
                and (prior is None or prior.action != "reviewed")
                or prior is not None
                and prior.account_id != review.account_id
                and review.action == "reopened"
            ):
                raise ValueError
            latest[review.row_id] = review
            result.append(review)
        for review in latest.values():
            source = sources[review.row_id]
            if review.action == "reviewed" and source.current and source.account_id != review.account_id:
                raise ValueError
    except (ValueError, TypeError):
        raise error("loan_notice_history_integrity") from None
    return tuple(result)


def history(store, row_ids=None):
    with transaction_scope(store):
        selected = None if row_ids is None else frozenset(row_ids)
        return tuple(review for review in _all_history(store) if selected is None or review.row_id in selected)


def current_review_map(store):
    """Latest active acknowledgments for current sources; one set-based history read."""
    with transaction_scope(store):
        latest = {review.row_id: review for review in _all_history(store)}
        current = _sources(store, tuple(latest)) if latest else {}
        return {row: review for row, review in latest.items() if review.action == "reviewed" and row in current}


def write(store, row_ids, *, reason, expected_basis_sha256, expected_revisions, action="reviewed", cancelled=None):
    """Atomically acknowledge/reopen exactly selected notices, with stable retry."""
    reason = reason_text(reason)
    if (
        type(row_ids) is not tuple
        or not 0 < len(row_ids) <= MAX_SELECTION
        or any(type(row) is not str for row in row_ids)
        or len(set(row_ids)) != len(row_ids)
        or type(expected_revisions) is not tuple
        or len(expected_revisions) != len(row_ids)
        or any(
            type(item) is not tuple
            or len(item) != 2
            or type(item[0]) is not str
            or item[1] is not None
            and (type(item[1]) is not int or item[1] <= 0)
            for item in expected_revisions
        )
        or len(dict(expected_revisions)) != len(row_ids)
        or set(dict(expected_revisions)) != set(row_ids)
        or type(action) is not str
        or action not in {"reviewed", "reopened"}
        or type(expected_basis_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
    ):
        raise error("loan_notice_selection_invalid")
    store._require_writable()
    require_transaction_start(store, "loan_notice_requires_committed_snapshot")

    def check():
        if cancelled is not None and cancelled():
            raise error("loan_notice_cancelled")

    with transaction_scope(store, write=True):
        check()
        latest = {review.row_id: review for review in _all_history(store)}
        expected = dict(expected_revisions)
        if all(
            row in latest
            and latest[row].prior_revision_id == expected[row]
            and latest[row].request_basis == expected_basis_sha256
            and latest[row].reason == reason
            and latest[row].action == action
            for row in row_ids
        ):
            check()
            return tuple(latest[row] for row in row_ids)
        store._require_source_interpretation_basis(expected_basis_sha256, required=True)
        sources = _sources(store, row_ids)
        if set(sources) != set(row_ids):
            raise error("loan_notice_source_unsupported")
        for row in row_ids:
            prior = latest.get(row)
            if expected[row] != (prior.revision_id if prior else None) or (
                action == "reopened" and (prior is None or prior.action != "reviewed")
            ):
                raise error("loan_notice_changed_since_selection")
        number = store.connection.execute("SELECT COALESCE(max(revision_id),0)+1 FROM LoanNoticeReviews").fetchone()[0]
        created = now(store)
        for offset, row in enumerate(row_ids):
            check()
            source = sources[row]
            review = LoanNoticeReview(
                number + offset,
                row,
                source.source_sha256,
                source.account_id,
                expected[row],
                action,
                reason,
                expected_basis_sha256,
                "",
                created,
            )
            store.connection.execute(
                "INSERT INTO LoanNoticeReviews VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    review.revision_id,
                    source.storage_row_id,
                    source.extraction_id,
                    source.storage_account_id,
                    review.prior_revision_id,
                    action,
                    reason,
                    digest_bytes(expected_basis_sha256),
                    digest_bytes(_version(review)),
                    created,
                ),
            )
        check()
        saved = {review.row_id: review for review in _all_history(store)}
        check()
        return tuple(saved[row] for row in row_ids)
