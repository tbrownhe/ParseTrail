"""Coherent source landing data without preparing unused financial candidates."""

from __future__ import annotations

import re
from dataclasses import dataclass

from parsetrail.core.loan_payments import LOAN_PARSERS, LoanReviewSnapshot
from parsetrail.core.loan_setup import LoanSetupSnapshot
from parsetrail.core.origination import OriginationSnapshot
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.core.source_facts import read_source_facts
from parsetrail.core.storage_ids import digest_bytes
from parsetrail.core.transactions import require_transaction_start, transaction_scope


@dataclass(frozen=True)
class LoanDocumentSnapshot:
    loan: LoanReviewSnapshot
    resolution_states: tuple[tuple[str, str], ...]
    origination: OriginationSnapshot
    setup: LoanSetupSnapshot
    source_sha256: str
    activity_kinds: tuple[tuple[str, str], ...] = ()
    source_parser_id: str = ""
    activity_start: str | None = None
    activity_end: str | None = None
    activity_range_provenance: str = "unknown"
    resolution_row_ids: tuple[str, ...] = ()
    resolution_unresolved_row_ids: tuple[str, ...] = ()
    resolution_attention_row_ids: tuple[str, ...] = ()
    resolution_review_states: tuple[tuple[str, str], ...] = ()
    notice_reviews: tuple = ()
    notice_row_ids: tuple[str, ...] = ()


def snapshot(store, preferences, *, source_sha256, cancelled=None):
    from parsetrail.core.loan_setup import snapshot as setup_snapshot
    from parsetrail.core.origination import snapshot as origination_snapshot
    from parsetrail.core.resolution import validate_history

    if type(source_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None:
        raise ProfileFormatError("loan_document_source_invalid")
    if type(preferences) is not Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
        raise ProfileFormatError("loan_preferences_invalid")
    require_transaction_start(store, "loan_requires_committed_snapshot")
    with transaction_scope(store):
        with (
            store._verified_transfer_operation(cancelled),
            store._verified_source_operation(cancelled, retained_sources=frozenset()),
        ):

            def check():
                if cancelled is not None and cancelled():
                    raise ProfileFormatError("loan_document_cancelled")

            check()
            if (
                store.connection.execute(
                    "SELECT 1 FROM Sources WHERE sha256=?", (digest_bytes(source_sha256),)
                ).fetchone()
                is None
            ):
                raise ProfileFormatError("source_missing")
            source = read_source_facts(store.connection, source_sha256)
            if source.parser_id not in LOAN_PARSERS:
                raise ProfileFormatError("loan_document_source_unsupported")
            history, actions = store._read_loan_history()
            components = store._loan_component_rows(preferences, source_sha256=source_sha256)
            # This ordinary component read still verifies complete current
            # journal/source/binding history and cross-source overlap. Only the
            # unrelated bank candidate projection is omitted.
            basis = store._source_overlap_basis()
            loan = LoanReviewSnapshot((), components, history, basis, actions, store.financial_accounts(), False)
            check()
            items, links = validate_history(store)
            matched = {
                identity
                for link in links
                if link.status == "active"
                for identity in (link.outgoing_id, link.incoming_id)
            }
            from parsetrail.core.clearing_allocations import capacity_map, has_amount_relationships

            capacities = capacity_map(store) if has_amount_relationships(store) else {}
            states = tuple(
                (
                    item.id,
                    "matched"
                    if item.id in matched
                    else "allocated"
                    if item.id in capacities
                    and capacities[item.id].allocated_minor
                    and capacities[item.id].remaining_minor == 0
                    else "partially_allocated"
                    if item.id in capacities and capacities[item.id].allocated_minor
                    else item.status,
                )
                for item in items
            )
            origination = origination_snapshot(store, source_sha256, include_bank=False, _basis_sha256=basis)
            check()
            setup = setup_snapshot(store, source_sha256, include_receipts=False, _basis_sha256=basis)
            check()
            from parsetrail.core.loan_activity import activity_kind, guided_resolution_supported

            resolution_rows = tuple(
                row.row_id
                for row in components
                if row.account_id is not None
                and row.tracking_scope == "principal_component"
                and guided_resolution_supported(source.parser_id, row.description)
            )
            by_row = {row_id: capacity for capacity in capacities.values() for row_id in capacity.row_ids}
            complete = {
                proof.row_id
                for event in history
                if event.status == "active" and event.manifest.bank is not None
                for proof in event.manifest.components
            } | {event.row_id for event in origination.events if event.status == "active" and event.mode == "expense"}
            complete.update(row_id for item in items if item.id in matched for row_id in item.row_ids)
            unresolved = {
                row_id
                for row_id in resolution_rows
                if row_id not in complete and (row_id not in by_row or by_row[row_id].remaining_minor > 0)
            }
            from parsetrail.core.loan_resolution import history as resolution_history

            review_states = {}
            for review in resolution_history(store):
                if review.status not in {"active", "incomplete", "fully_allocated"}:
                    continue
                related = (*review.selection.loan_row_ids, *(a.bank_row_id for a in review.selection.allocations))
                only_evidence = (
                    bool(review.selection.associations)
                    and not review.selection.allocations
                    and not review.selection.direct_school
                )
                incomplete = any(
                    row_id not in by_row
                    and row_id not in complete
                    or row_id in by_row
                    and by_row[row_id].remaining_minor > 0
                    for row_id in related
                )
                for row_id in set(review.selection.loan_row_ids) & set(resolution_rows):
                    review_states[row_id] = (
                        "associated" if only_evidence else "incomplete" if incomplete else "fully_allocated"
                    )
                if incomplete or only_evidence:
                    unresolved.update(set(review.selection.loan_row_ids) & set(resolution_rows))
            from parsetrail.core.loan_resolution_reads import attention

            changed_evidence = attention(store, preferences, source_sha256=source_sha256)
            unresolved.update(changed_evidence)
            from parsetrail.core.loan_notice_reviews import history as notice_history
            from parsetrail.core.loan_notice_reviews import qualifying_rows

            return LoanDocumentSnapshot(
                loan,
                states,
                origination,
                setup,
                source_sha256,
                tuple((row.row_id, activity_kind(source.parser_id, row.description)) for row in components),
                source.parser_id,
                source.start.iso,
                source.end.iso,
                source.start.provenance if source.start.provenance == source.end.provenance else "mixed",
                resolution_rows,
                tuple(row_id for row_id in resolution_rows if row_id in unresolved),
                changed_evidence,
                tuple(sorted(review_states.items())),
                notice_history(store, tuple(row.row_id for row in components)),
                tuple(qualifying_rows(store, tuple(row.row_id for row in components))),
            )
