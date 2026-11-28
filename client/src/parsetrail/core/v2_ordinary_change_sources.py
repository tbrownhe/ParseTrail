"""Selected current SQL claims for one unchanged ordinary-edit preflight.

This is a restricted view of admitted facts, never a new authority or an audit
substitute. It uses the existing exact claim converter and financial validators.
Scope is applied in SQL before claims, bindings, journals or review DTOs are
constructed. The context is disposed before any DML; missing IDs cannot fall
back to unscoped readers or silently expand the confirmed set.
"""

from __future__ import annotations

import json

from parsetrail.core.v2_financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
from parsetrail.core.v2_ordinary_batch import OrdinarySourceContext
from parsetrail.core.v2_ordinary_change_receipts import read_review_records, selected_observation_ids


class SelectedOrdinarySourceContext(OrdinarySourceContext):
    def __init__(self, store, row_ids):
        super().__init__(store, pending_row_ids=row_ids)
        self.row_ids = row_ids
        self.claims = None
        self.reviews_checked = False

    def _load(self, store):
        from parsetrail.core.v2_cash_source_policy import HSA_CASH_PARSER, cash_tracking_scope
        from parsetrail.core.v2_liability_register import REGISTER_PARSER
        from parsetrail.core.v2_profile_store import (
            BANK_CASH_STATEMENT_PARSERS,
            CARD_STATEMENT_PARSERS,
            TransactionSource,
        )
        from parsetrail.core.v2_transaction_reads import selected_current_bindings

        self.check(store)
        if self.claims is not None:
            return
        try:
            identifiers = selected_observation_ids(store.connection, self.row_ids, current=True)
        except ValueError:
            from parsetrail.core.v2_profile_store import ProfileFormatError

            raise ProfileFormatError("source_observation_missing") from None
        args = (json.dumps(sorted(identifiers.values()), separators=(",", ":")),)
        headers = {
            source: TransactionSource(source, kind, parser)
            for source, kind, parser in store.connection.execute(
                "SELECT DISTINCT lower(hex(s.sha256)),f.kind,x.parser_id FROM SourceObservations o"
                + OBSERVATION_JOINS
                + "JOIN SourceFacts f ON f.extraction_id=x.id WHERE o.row_id IN (SELECT value FROM json_each(?))",
                args,
            )
        }
        components = {}
        for row, role, amount in store.connection.execute(
            "SELECT "
            + REFERENCE_SQL
            + ",c.role,c.amount_minor FROM SourceObservationComponents c JOIN SourceObservations o ON o.row_id=c.row_id"
            + OBSERVATION_JOINS
            + "WHERE c.row_id IN (SELECT value FROM json_each(?)) ORDER BY c.row_id,c.ordinal",
            args,
        ):
            components.setdefault(row, []).append((role, amount))
        bindings = selected_current_bindings(store.connection, self.row_ids, _storage_ids=identifiers)
        self.claims = {}
        self.sources = {source: (header, {}, {}, {}, {}, {}) for source, header in headers.items()}
        for values in store.connection.execute(
            "SELECT " + REFERENCE_SQL + ",lower(hex(s.sha256)),"
            "'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(section.logical_id)),o.row_role,o.date_role,"
            "o.date_raw,o.observed_date,o.date_provenance,"
            "o.transaction_date_present,o.transaction_date_raw,o.transaction_date_iso,o.transaction_date_provenance,"
            "o.posting_date_guess_present,o.posting_date_guess_raw,o.posting_date_guess_iso,"
            "o.posting_date_guess_provenance,o.amount_raw,o.amount_minor,o.amount_provenance,"
            "o.description_raw,o.description_text,o.description_provenance,z.balance_scope "
            "FROM SourceObservations o" + OBSERVATION_JOINS + "JOIN SourceSections z ON z.section_id=o.section_id "
            "JOIN SourceFactNodes section ON section.node_id=z.section_id AND section.extraction_id=o.extraction_id "
            "WHERE o.row_id IN (SELECT value FROM json_each(?)) ORDER BY s.sha256,z.ordinal,o.ordinal",
            args,
        ):
            row, source, scope = values[0], values[1], values[-1]
            claim = store._transaction_source_claim((values, tuple(components.get(row, ()))))
            self.claims[row] = claim
            header, rows, source_bindings, cash, card, register = self.sources[source]
            rows[row] = claim
            source_bindings[row] = bindings.get(row)
            if header.kind == "activity_export":
                cash[row] = True
            elif header.kind == "statement":
                if header.parser_id in BANK_CASH_STATEMENT_PARSERS | {HSA_CASH_PARSER}:
                    cash[row] = scope == cash_tracking_scope(header.parser_id)
                if header.parser_id in CARD_STATEMENT_PARSERS:
                    card[row] = scope == "account_total"
                if header.parser_id == REGISTER_PARSER:
                    register[row] = scope == "account_total"
        if set(self.claims) != set(self.row_ids):
            from parsetrail.core.v2_profile_store import ProfileFormatError

            raise ProfileFormatError("source_observation_missing")

    def source(self, store, source_id):
        from parsetrail.core.v2_profile_store import ProfileFormatError

        self._load(store)
        if source_id not in self.sources:
            raise ProfileFormatError("source_missing")
        return self.sources[source_id]

    def claim(self, store, row_id):
        from parsetrail.core.v2_profile_store import ProfileFormatError

        self._load(store)
        if row_id not in self.claims:
            raise ProfileFormatError("source_observation_missing")
        return self.claims[row_id]

    def _review_histories(self, store):
        from parsetrail.core.v2_ordinary_change_receipts import _validate_selected_reviews

        self._load(store)
        if self.reviews_checked:
            return
        categories = dict(store.connection.execute("SELECT key,kind FROM Accounts WHERE role='category'"))
        sources = {
            row: (claim.source_sha256, claim.amount.minor, claim.row_role, claim.amount.provenance)
            for row, claim in self.claims.items()
        }
        try:
            _validate_selected_reviews(store.connection, self.row_ids, sources, categories)
            self.reviews_checked = True
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            from parsetrail.core.v2_profile_store import ProfileFormatError

            raise ProfileFormatError("ordinary_change_review_history_integrity") from None

    def pending_reviews(self, store):
        from parsetrail.core.v2_pending_transfers import PendingTransferReview
        from parsetrail.core.v2_settlements import TransferMovement, validate_movement

        self.check(store)
        if self.latest_pending is None:
            self._review_histories(store)
            context = {
                "sources": {
                    source: {
                        "evidence": header,
                        "rows": rows,
                        "bindings": bindings,
                        "asset_scope": cash,
                        "liability_scope": {**card, **register},
                    }
                    for source, (header, rows, bindings, cash, card, register) in self.sources.items()
                },
                "accounts": {
                    row[0]: row[1:]
                    for row in store.connection.execute("SELECT key,kind,role,tracking_scope FROM Accounts")
                },
                "observations": {
                    row: (claim.source_sha256, claim.row_role, claim.date_role, claim.date.iso, claim.amount.minor)
                    for row, claim in self.claims.items()
                },
            }
            self.latest_pending = {}
            movements = []
            for record in read_review_records(store.connection, "pending", row_ids=self.row_ids):
                movement = TransferMovement(**json.loads(record[4]))
                validate_movement(movement)
                review = PendingTransferReview(*record[:4], movement, *record[5:])
                movements.append(movement)
                self.latest_pending[review.row_id] = review
            store._validate_transfer_movements_source(tuple(movements), _context=context, _resolution=True)
        return self.latest_pending

    def zero_reviews(self, store):
        from parsetrail.core.v2_profile_store import ProfileFormatError
        from parsetrail.core.v2_review_decisions import ZeroReview, zero_source

        self.check(store)
        if self.latest_zeros is None:
            self._review_histories(store)
            self.latest_zeros = {}
            financial = store._financial_account_index()
            for record in read_review_records(store.connection, "zero", row_ids=self.row_ids):
                review = ZeroReview(*record)
                source, _claim, _account = zero_source(store, review.row_id, active=False, _source_context=self)
                if source != review.source_sha256 or review.account_id not in financial:
                    raise ProfileFormatError("zero_review_history_integrity")
                self.latest_zeros[review.row_id] = review
            for review in self.latest_zeros.values():
                if (
                    review.action == "reviewed"
                    and zero_source(store, review.row_id, _source_context=self)[2] != review.account_id
                ):
                    raise ProfileFormatError("zero_review_history_integrity")
        return self.latest_zeros

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.claims = None
            self.row_ids = None
