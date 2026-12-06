"""Complete contextual receipt discovery; suggestions grant no posting authority."""

import json
from dataclasses import replace
from datetime import date

from parsetrail.core.asset_disposition_types import (
    AssetReceiptCandidate,
    AssetReceiptSearchResult,
    AssetReceiptSearchRow,
    AssetReceiptSearchScope,
)
from parsetrail.core.candidate_comparison import comparison_costs
from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
from parsetrail.core.resolution import error
from parsetrail.core.transactions import transaction_scope

MAX_SEARCH_ROWS = 20_000
SORT_ORDERS = frozenset({"suggested", "closest_date", "closest_amount"})


def _casefold(value):
    return value.casefold() if isinstance(value, str) else ""


def _scope(store, scope, page, page_size, event_id):
    if (
        type(scope) is not AssetReceiptSearchScope
        or any(type(value) is not date for value in (scope.reference_date, scope.start, scope.end))
        or scope.start > scope.end
        or type(scope.description) is not str
        or len(scope.description) > 500
        or type(scope.sort_order) is not str
        or scope.sort_order not in SORT_ORDERS
        or type(scope.account_ids) is not tuple
        or any(type(value) is not str or not value for value in scope.account_ids)
        or len(set(scope.account_ids)) != len(scope.account_ids)
        or scope.target_amount_minor is not None
        and (type(scope.target_amount_minor) is not int or not 0 < scope.target_amount_minor < 2**63)
        or type(page) is not int
        or page < 0
        or type(page_size) is not int
        or not 1 <= page_size <= 200
        or event_id is not None
        and (type(event_id) is not int or event_id <= 0)
    ):
        raise error("asset_receipt_search_scope_invalid")
    accounts = tuple(
        a for a in store.active_financial_accounts() if a.kind == "asset" and a.product_type != "tangible_asset"
    )
    allowed = {a.id for a in accounts}
    canonical = tuple(dict.fromkeys(store.canonical_account_id(value) for value in scope.account_ids))
    if set(canonical) - allowed:
        raise error("asset_receipt_search_account_unavailable")
    return replace(scope, account_ids=canonical), accounts


def search(store, scope, *, event_id=None, page=0, page_size=100, cancelled=None):
    from parsetrail.core.preferences import Preferences
    from parsetrail.core.profile_review import ProfileReviewItem
    from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS
    from parsetrail.core.transaction_reads import ordinary_review_rows

    def checkpoint():
        if cancelled is not None and cancelled():
            raise error("asset_receipt_search_cancelled")

    checkpoint()
    with transaction_scope(store):
        scope, accounts = _scope(store, scope, page, page_size, event_id)
        store.connection.create_function("parsetrail_search_casefold", 1, _casefold, deterministic=True)
        bindings = (
            " LEFT JOIN RowAccountAssignments ra ON ra.row_id=o.row_id "
            "LEFT JOIN SourceAccountBindings sb ON sb.extraction_id=x.id AND sb.source_identity=o.source_account "
            "AND sb.source_identity_form=o.source_account_form LEFT JOIN FileAccountAssertions fa ON fa.extraction_id=x.id "
            "LEFT JOIN Accounts a ON a.id=COALESCE(ra.ledger_account_id,sb.ledger_account_id,"
            "CASE WHEN o.source_account IS NULL THEN fa.ledger_account_id END) "
        )
        clauses = [
            "o.amount_minor>0",
            "o.date_role='posting_date'",
            "o.amount_provenance='observed'",
            "o.row_role='activity'",
            "o.observed_date>=?",
            "o.observed_date<=?",
            "(x.parser_id IN (SELECT value FROM json_each(?)) OR EXISTS(SELECT 1 FROM SourceFacts sf WHERE sf.extraction_id=x.id AND sf.kind='activity_export'))",
            "(a.id IS NULL OR (a.kind='asset' AND a.role='financial' AND a.product_type IS NOT 'tangible_asset'))",
        ]
        args = [scope.start.isoformat(), scope.end.isoformat(), json.dumps(tuple(BANK_CASH_STATEMENT_PARSERS))]
        if scope.description.strip():
            clauses.append("instr(parsetrail_search_casefold(o.description_text),?)>0")
            args.append(scope.description.casefold().strip())
        if scope.account_ids:
            members = sorted({member for account in scope.account_ids for member in store.account_members(account)})
            clauses.append("a.key IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(members))
        source_sql = " FROM SourceObservations o" + OBSERVATION_JOINS + bindings + " WHERE " + " AND ".join(clauses)
        count = store.connection.execute("SELECT COUNT(*)" + source_sql, args).fetchone()[0]
        checkpoint()
        if count > MAX_SEARCH_ROWS:
            return AssetReceiptSearchResult(
                scope,
                (),
                count,
                page,
                page_size,
                False,
                f"{count:,} source rows exceed the {MAX_SEARCH_ROWS:,}-row complete-search limit. Narrow dates, account or description.",
                accounts,
            )
        identifiers = frozenset(
            row[0] for row in store.connection.execute("SELECT " + REFERENCE_SQL + source_sql, args)
        )
        raw, _ = ordinary_review_rows(store, preferences=Preferences(), row_ids=identifiers)
        prepared = []
        for number, row in enumerate(raw):
            if number % 100 == 0:
                checkpoint()
            item = ProfileReviewItem(*row)
            if item.kind != "cash" or item.amount_minor is None or item.amount_minor <= 0 or item.posting_date is None:
                continue
            owner = item.owner
            can_link = (
                item.financial_account_id is not None
                and owner is None
                and bool(item.row.allowed_purposes)
                and item.row.purpose != "asset_purchase_return"
            )
            availability = (
                "Available; replaces existing category review"
                if can_link and item.row.entry_key
                else "Available"
                if can_link
                else owner.label
                if owner is not None
                else "Purchase return requires its original review"
                if item.row.purpose == "asset_purchase_return"
                else item.row.status
            )
            candidate = AssetReceiptCandidate(
                "bank",
                item.row_id,
                item.financial_account_id or "",
                item.financial_account or "Unassigned account",
                date.fromisoformat(item.posting_date),
                item.amount_minor,
                item.description or "",
                item.row.entry_key,
                item.row_id,
            )
            days, gap, score = comparison_costs(
                candidate.accounting_date,
                candidate.amount_minor,
                scope.reference_date,
                scope.target_amount_minor,
                date_scale_days=30,
            )
            enriched = AssetReceiptSearchRow(
                candidate,
                can_link,
                availability,
                owner.owner_kind if owner else None,
                owner.event_id if owner else None,
                days,
                gap,
                gap == 0,
                score.numerator,
                score.denominator,
            )
            date_cost, amount_cost = abs(days), gap if gap is not None else 2**64
            stable = (candidate.accounting_date, candidate.account_id, candidate.identity)
            if scope.sort_order == "closest_date":
                key = (date_cost, amount_cost, *stable)
            elif scope.sort_order == "closest_amount":
                key = (amount_cost, date_cost, *stable)
            else:
                key = (gap != 0 if gap is not None else False, not can_link, score, date_cost, amount_cost, *stable)
            prepared.append((key, enriched))
        checkpoint()
        ranked = tuple(row for _key, row in sorted(prepared, key=lambda pair: pair[0]))
        start = page * page_size
        return AssetReceiptSearchResult(
            scope,
            ranked[start : start + page_size],
            len(ranked),
            page,
            page_size,
            True,
            "Complete selected scope ranked before paging; suggestions require an explicit selection.",
            accounts,
        )
