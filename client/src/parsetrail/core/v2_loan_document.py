"""Coherent source landing data without preparing unused financial candidates."""

from __future__ import annotations

import re
from dataclasses import dataclass

from parsetrail.core.v2_loan_payments import LOAN_PARSERS, LoanReviewSnapshot
from parsetrail.core.v2_loan_setup import LoanSetupSnapshot
from parsetrail.core.v2_origination import OriginationSnapshot
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import ProfileFormatError


@dataclass(frozen=True)
class LoanDocumentSnapshot:
    loan: LoanReviewSnapshot
    resolution_states: tuple[tuple[str, str], ...]
    origination: OriginationSnapshot
    setup: LoanSetupSnapshot
    source_sha256: str


def snapshot(store, preferences, *, source_sha256, cancelled=None):
    from parsetrail.core.v2_loan_setup import snapshot as setup_snapshot
    from parsetrail.core.v2_origination import snapshot as origination_snapshot
    from parsetrail.core.v2_resolution import validate_history

    if type(source_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None:
        raise ProfileFormatError("loan_document_source_invalid")
    if type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
        raise ProfileFormatError("loan_preferences_invalid")
    if store.connection.in_transaction:
        raise ProfileFormatError("loan_requires_committed_snapshot")
    store.connection.execute("BEGIN")
    try:
        with (
            store._verified_transfer_operation(cancelled),
            store._verified_source_operation(cancelled, retained_sources=frozenset()),
        ):

            def check():
                if cancelled is not None and cancelled():
                    raise ProfileFormatError("loan_document_cancelled")

            check()
            source = store.load_import(source_sha256).evidence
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
            return LoanDocumentSnapshot(loan, states, origination, setup, source_sha256)
    finally:
        store.connection.execute("ROLLBACK")
