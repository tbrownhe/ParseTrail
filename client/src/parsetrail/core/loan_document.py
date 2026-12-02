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
            states = tuple((item.id, "matched" if item.id in matched else item.status) for item in items)
            origination = origination_snapshot(store, source_sha256, include_bank=False, _basis_sha256=basis)
            check()
            setup = setup_snapshot(store, source_sha256, include_receipts=False, _basis_sha256=basis)
            check()
            from parsetrail.core.loan_activity import activity_kind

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
            )
