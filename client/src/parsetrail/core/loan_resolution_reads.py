"""Scoped SQL discovery and coverage for guided loan review; no source BLOB replay."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date, timedelta

from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
from parsetrail.core.loan_activity import MOHELA_PARSERS, activity_kind
from parsetrail.core.loan_resolution_presentation import (
    SORT_ORDERS,
    LoanCoverageAccount,
    LoanCoverageSource,
    rank_candidates,
    summarize_coverage,
)
from parsetrail.core.loan_resolution_types import (
    LoanCoverageBasis,
    LoanResolutionResidual,
    LoanResolutionReview,
    LoanResolutionScope,
)
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import CategoryAccount, FinancialAccount, ProfileFormatError


@dataclass(frozen=True)
class LoanResolutionRow:
    row_id: str
    source_sha256: str
    account_id: str | None
    account_name: str
    activity_date: date | None
    amount_minor: int | None
    description: str
    kind: str
    principal_minor: int | None = None
    interest_minor: int | None = None
    remaining_minor: int | None = None
    owner_entry_keys: tuple[str, ...] = ()
    owner_event_id: str | None = None
    blocker: str = ""
    date_provenance: str = "unknown"
    correction_entry_keys: tuple[str, ...] = ()
    allocated_minor: int | None = None
    # Presentation only: released solely by the explicit whole-owner correction
    # identified in correction_entry_keys; a preview still revalidates authority.
    correction_capacity_minor: int | None = None
    financial_blocker: str = ""


@dataclass(frozen=True)
class LoanResolutionCandidate:
    row_id: str
    source_sha256: str
    account_id: str
    account_name: str
    source_date: date | None
    accounting_date: date | None
    date_provenance: str
    amount_minor: int | None
    description: str
    saved_choice: str
    owner_entry_keys: tuple[str, ...] = ()
    remaining_minor: int | None = None
    action_blocker: str = ""
    direction: str = ""
    correction_entry_keys: tuple[str, ...] = ()
    allocated_minor: int | None = None
    days_difference: int | None = None
    amount_gap_minor: int | None = None
    direction_compatible: bool = False
    suggestion_score_numerator: int = 0
    suggestion_score_denominator: int = 1
    financial_blocker: str = ""


@dataclass(frozen=True)
class LoanResolutionSnapshot:
    focus: LoanResolutionRow
    loan_choices: tuple[LoanResolutionRow, ...]
    candidates: tuple[LoanResolutionCandidate, ...]
    accounts: tuple[FinancialAccount, ...]
    categories: tuple[CategoryAccount, ...]
    scope: LoanResolutionScope
    coverage: tuple[LoanCoverageBasis, ...]
    page: int
    page_size: int
    total_count: int
    basis_sha256: str
    history: tuple[LoanResolutionReview, ...] = ()
    current_review: LoanResolutionReview | None = None
    needs_reconsideration: bool = False
    evidence_sha256: str = ""
    selected_candidates: tuple[LoanResolutionCandidate, ...] = ()
    current_residuals: tuple[LoanResolutionResidual, ...] = ()
    coverage_accounts: tuple[LoanCoverageAccount, ...] = ()
    sort_order: str = "suggested"


_BINDINGS = (
    " LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
    "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account "
    "AND b.source_identity_form=o.source_account_form LEFT JOIN FileAccountAssertions fa ON fa.extraction_id=x.id "
    "LEFT JOIN Accounts a ON a.id=COALESCE(r.ledger_account_id,b.ledger_account_id,"
    "CASE WHEN o.source_account IS NULL THEN fa.ledger_account_id END) "
)


def _day(value):
    return date.fromisoformat(value) if value else None


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def _presentation_cached(store, name, build):
    """Bounded read-only DTO reuse; mutation services always compute their own authority."""
    from parsetrail.core.transactions import owns_write_transaction

    if store._audit_in_progress or owns_write_transaction(store.connection):
        return build()
    generation = (
        store.profile_revision(),
        store.connection.execute("PRAGMA data_version").fetchone()[0],
        store.connection.total_changes,
    )
    cached = getattr(store, "_guided_loan_presentation", None)
    if cached is None or cached[0] != generation:
        cached = store._guided_loan_presentation = generation, {}
    if name not in cached[1]:
        if len(cached[1]) >= 4:
            cached[1].clear()
        cached[1][name] = build()
    return cached[1][name]


def _accounts(store):
    # Includes historical accounts; consolidation identity is snapshot-cached.
    return tuple(
        account
        for account in store.active_financial_accounts()
        if account.tracking_scope in {"account_total", "cash_component"}
        and account.product_type not in {"tangible_asset", "investment"}
    )


def normalize_scope(store, scope):
    if type(scope) is not LoanResolutionScope or type(scope.start) is not date or type(scope.end) is not date:
        raise ProfileFormatError("loan_resolution_scope_invalid")
    if scope.start > scope.end or type(scope.all_accounts) is not bool or type(scope.account_ids) is not tuple:
        raise ProfileFormatError("loan_resolution_scope_invalid")
    available = {account.id for account in _accounts(store)}
    if any(type(key) is not str or not key for key in scope.account_ids):
        raise ProfileFormatError("loan_resolution_account_scope_invalid")
    selected = available if scope.all_accounts else {store.canonical_account_id(key) for key in scope.account_ids}
    if not selected <= available:
        raise ProfileFormatError("loan_resolution_account_scope_invalid")
    return LoanResolutionScope(tuple(sorted(selected)), scope.start, scope.end, scope.all_accounts)


def _source_rows(store, *, start=None, end=None, row_ids=()):
    clauses = ["o.row_role='activity'"]
    params = []
    if row_ids:
        # Public references remain qualified by the current extraction join.
        refs = tuple(decode_source_allocation(key) for key in row_ids)
        values = [(ref.source_sha256, ref.extraction_sha256, ref.logical_id) for ref in refs]
        clauses.append(
            "(lower(hex(s.sha256)),lower(hex(x.canonical_sha256)),lower(hex(n.logical_id))) IN "
            "(SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]') FROM json_each(?))"
        )
        params.append(json.dumps(values))
    else:
        if start is not None:
            clauses.append("o.observed_date>=?")
            params.append(start.isoformat())
        if end is not None:
            clauses.append("o.observed_date<=?")
            params.append(end.isoformat())
    records = store.connection.execute(
        "SELECT " + REFERENCE_SQL + ",o.row_id,lower(hex(s.sha256)),x.parser_id,a.key,a.name,a.kind,a.tracking_scope,"
        "o.observed_date,o.date_provenance,o.amount_minor,COALESCE(o.currency,sf.currency,'USD'),o.description_text,"
        "COALESCE(z.balance_scope,CASE WHEN sf.kind='activity_export' THEN 'account_total' END),x.id "
        "FROM SourceObservations o"
        + OBSERVATION_JOINS
        + _BINDINGS
        + "JOIN SourceSections z ON z.section_id=o.section_id JOIN SourceFacts sf ON sf.extraction_id=x.id WHERE "
        + " AND ".join(clauses)
        + " ORDER BY o.observed_date,o.row_id",
        params,
    ).fetchall()
    return tuple(records)


def _coverage_bindings(store):
    # Bound section periods, not first/last transaction dates, establish intervals.
    return store._read_snapshot_cached(
        "guided_loan_coverage_periods",
        lambda: tuple(
            store.connection.execute(
                "SELECT DISTINCT a.key,lower(hex(s.sha256)),lower(hex(x.canonical_sha256)),lower(hex(sn.logical_id)),"
                "f.kind,f.start_iso,f.end_iso,f.start_provenance,f.end_provenance,f.capture_verified,f.coverage_verified,"
                "f.independent_balance_verified,z.balance_scope "
                "FROM SourceSections z JOIN SourceFactNodes sn ON sn.node_id=z.section_id "
                "LEFT JOIN SourceObservations co ON co.section_id=z.section_id AND z.source_identity IS NULL "
                "JOIN SourceExtractions x ON x.id=z.extraction_id JOIN Sources s ON s.id=x.source_id "
                "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
                "JOIN SourceFacts f ON f.extraction_id=x.id "
                "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=COALESCE(z.source_identity,co.source_account) "
                "AND b.source_identity_form=COALESCE(z.source_identity_form,co.source_account_form) LEFT JOIN FileAccountAssertions fa ON fa.extraction_id=x.id "
                "JOIN Accounts a ON a.id=COALESCE(b.ledger_account_id,CASE WHEN z.source_identity IS NULL AND co.source_account IS NULL THEN fa.ledger_account_id END)"
            ).fetchall()
        ),
    )


def _coverage(store, scope):
    result = []
    selected = set(scope.account_ids)
    by_account = {key: [] for key in selected}
    for (
        key,
        source,
        extraction,
        section,
        kind,
        start,
        end,
        sp,
        ep,
        capture,
        _verified,
        _balance_check,
        _balance_scope,
    ) in _coverage_bindings(store):
        canonical = store.canonical_account_id(key)
        if canonical not in selected:
            continue
        if end and _day(end) < scope.start or start and _day(start) > scope.end:
            continue
        state = "statement_period" if kind == "statement" and start and end else "period_unknown"
        item = LoanCoverageBasis(
            canonical,
            state,
            source,
            extraction,
            section,
            _day(start),
            _day(end),
            sp,
            ep,
            f"Capture {'verified' if capture else 'not verified'}; calendar coverage is not reconciliation.",
        )
        by_account[canonical].append(item)
    for key in sorted(selected):
        items = sorted(
            by_account[key], key=lambda item: (item.start or date.min, item.end or date.max, item.source_sha256 or "")
        )
        result.extend(items)
        intervals = [
            (max(item.start, scope.start), min(item.end, scope.end))
            for item in items
            if item.state == "statement_period"
        ]
        cursor = scope.start.toordinal()
        for start, end in intervals:
            if start.toordinal() > cursor:
                result.append(
                    LoanCoverageBasis(
                        key,
                        "gap",
                        start=date.fromordinal(cursor),
                        end=start - timedelta(days=1),
                        note="No imported statement period for this interval.",
                    )
                )
            cursor = max(cursor, end.toordinal() + 1)
        if cursor <= scope.end.toordinal():
            result.append(
                LoanCoverageBasis(
                    key,
                    "gap" if intervals else "no_statement",
                    start=date.fromordinal(cursor),
                    end=scope.end,
                    note="No imported statement for this window; missing statements can hide related activity.",
                )
            )
    return tuple(result)


def _coverage_accounts(store, accounts, scope, activity_date):
    sources = {}
    for (
        key,
        source,
        extraction,
        section,
        kind,
        start,
        end,
        sp,
        ep,
        capture,
        verified,
        balance_check,
        balance_scope,
    ) in _coverage_bindings(store):
        canonical = store.canonical_account_id(key)
        sources.setdefault(canonical, []).append(
            LoanCoverageSource(
                source,
                extraction,
                section,
                kind,
                _day(start),
                _day(end),
                sp,
                ep,
                None if capture is None else bool(capture),
                None if verified is None else bool(verified),
                None if balance_check is None else bool(balance_check),
                balance_scope,
            )
        )
    return summarize_coverage(
        tuple((account.id, store.effective_account_name(account.id)) for account in accounts),
        set(scope.account_ids),
        activity_date=activity_date,
        start=scope.start,
        end=scope.end,
        sources_by_account=sources,
    )


def resolution_basis(store, scope, loan_row_ids, preferences, *, _records=None, _owner_rows=None):
    if type(preferences) is not Preferences:
        raise ProfileFormatError("loan_preferences_invalid")
    scope = normalize_scope(store, scope)
    selected = set(scope.account_ids)
    records = (
        _source_rows(store, start=scope.start, end=scope.end)
        if _records is None
        else tuple(row for row in _records if row[8] and scope.start.isoformat() <= row[8] <= scope.end.isoformat())
    )
    relevant = tuple(
        row for row in records if store.canonical_account_id(row[4]) in selected or row[3] in MOHELA_PARSERS
    )
    loans = (
        (_source_rows(store, row_ids=tuple(loan_row_ids)) if loan_row_ids else ())
        if _records is None
        else tuple(row for row in _records if row[0] in loan_row_ids)
    )
    coverage = _coverage(store, scope)
    # Candidate/source context only. Acknowledgments/financial review rows are not
    # included, so saving Keep cannot invalidate its own evidence fingerprint.
    needed = {str(row[1]) for row in (*relevant, *loans)}
    owners = (
        _owners(store, tuple(row[1] for row in (*relevant, *loans)))
        if _owner_rows is None
        else {key: value for key, value in _owner_rows.items() if key in needed}
    )
    stable_owners = {key: value[:4] for key, value in owners.items()}

    def stable(records):
        return tuple((*row[:5], *row[6:]) for row in records)

    return _digest((scope, stable(relevant), stable(loans), coverage, stable_owners)), coverage


def attention(store, preferences, *, source_sha256=None):
    """Coalesce current saved-review notices over one source/ownership projection."""
    from parsetrail.core.loan_resolution import history

    reviews = tuple(
        review
        for review in history(store)
        if review.status in {"active", "incomplete", "fully_allocated"}
        and (source_sha256 is None or decode_source_allocation(review.focus_row_id).source_sha256 == source_sha256)
    )
    if not reviews:
        return ()
    records = _source_rows(store, start=min(r.scope.start for r in reviews), end=max(r.scope.end for r in reviews))
    missing = {row_id for review in reviews for row_id in review.selection.loan_row_ids} - {row[0] for row in records}
    if missing:
        records = tuple(
            sorted(
                (*records, *_source_rows(store, row_ids=tuple(sorted(missing)))), key=lambda row: (row[8] or "", row[1])
            )
        )
    owners = _owners(store, tuple(row[1] for row in records))
    return tuple(
        review.focus_row_id
        for review in reviews
        if review.acknowledged_evidence_sha256
        != resolution_basis(
            store, review.scope, review.selection.loan_row_ids, preferences, _records=records, _owner_rows=owners
        )[0]
    )


def _owners(store, physical_ids):
    if not physical_ids:
        return {}
    rows = store.connection.execute(
        "WITH uses AS (SELECT row_id,entry_id,'ordinary' kind,NULL event_key FROM JournalAllocations UNION "
        "SELECT u.row_id,u.entry_id,'loan',e.key FROM LoanSourceUses u JOIN LoanEvents e ON e.event_id=u.event_id UNION "
        "SELECT u.row_id,u.entry_id,'origination',e.key FROM LoanOriginationSourceUses u JOIN LoanOriginationEvents e ON e.event_id=u.event_id) "
        "SELECT u.row_id,j.key,f.posting_date,u.kind,u.event_key,a.kind,a.name FROM uses u "
        "JOIN CurrentJournalEntries c ON c.entry_id=u.entry_id AND c.active=1 "
        "JOIN JournalEntries j ON j.entry_id=u.entry_id JOIN JournalEntryFacts f ON f.entry_id=u.entry_id "
        "LEFT JOIN JournalPostings p ON p.entry_id=u.entry_id LEFT JOIN Accounts a ON a.id=p.account_id AND a.role='category' "
        "WHERE u.row_id IN (SELECT value FROM json_each(?)) ORDER BY u.row_id,j.key,a.name",
        (json.dumps(tuple(sorted(set(physical_ids)))),),
    ).fetchall()
    grouped = {}
    for physical, entry, day, kind, event, category_kind, category in rows:
        item = grouped.setdefault(physical, [set(), day, kind, event, set()])
        item[0].add(entry)
        if category:
            item[4].add(f"{category_kind.title()}: {category}")
    return {str(key): (tuple(sorted(value[0])), *value[1:4], tuple(sorted(value[4]))) for key, value in grouped.items()}


def _parts(store, rows):
    physical = tuple(row[1] for row in rows)
    parts = {}
    if physical:
        for row_id, role, amount in store.connection.execute(
            "SELECT row_id,role,amount_minor FROM SourceObservationComponents "
            "WHERE row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(physical),),
        ):
            parts.setdefault(row_id, {})[role] = amount
    return parts


def _source_capabilities(store, rows):
    identifiers = tuple({row[1] for row in rows})
    if not identifiers:
        return {}
    return {
        row[0]: row[1:]
        for row in store.connection.execute(
            "SELECT o.row_id,f.kind,o.date_role,o.amount_provenance,count(c.component_id),"
            "sum(CASE WHEN c.component_id IS NOT NULL AND c.amount_provenance<>'observed' THEN 1 ELSE 0 END) "
            "FROM SourceObservations o JOIN SourceFacts f ON f.extraction_id=o.extraction_id "
            "LEFT JOIN SourceObservationComponents c ON c.row_id=o.row_id "
            "WHERE o.row_id IN (SELECT value FROM json_each(?)) GROUP BY o.row_id",
            (json.dumps(identifiers),),
        )
    }


def _school_correction_owners(store, rows):
    identifiers = tuple({row[1] for row in rows})
    if not identifiers:
        return {}
    return {
        row: (event, principal)
        for row, event, principal in store.connection.execute(
            "SELECT e.row_id,e.key,f.principal_minor FROM LoanOriginationEvents e "
            "JOIN OriginationTransferFacts f ON f.event_id=e.event_id "
            "WHERE f.mode='expense' AND f.entry_count=1 AND e.row_id IN (SELECT value FROM json_each(?)) "
            "AND NOT EXISTS(SELECT 1 FROM LoanOriginationActions a WHERE a.event_id=e.event_id)",
            (json.dumps(identifiers),),
        )
    }


def _loan_row(store, row, owners, parts, by_row, source_capabilities, school_owners, preferences):
    (
        key,
        physical,
        source,
        parser,
        account,
        name,
        financial_kind,
        tracking,
        day,
        provenance,
        amount,
        currency,
        description,
        _balance_scope,
        _extraction,
    ) = row
    owner = owners.get(str(physical), ((), None, "", None, ()))
    capacity = by_row.get(key)
    kind = activity_kind(parser, description)
    blockers = []
    if parser not in MOHELA_PARSERS or kind not in {"payment", "disbursement"}:
        blockers.append("This source shape is available as context only.")
    if account is None or financial_kind != "liability" or tracking != "principal_component":
        blockers.append("Assign a loan account tracking principal before a financial review.")
    if currency != "USD" or amount is None or day is None:
        blockers.append("A dated USD amount is required.")
    values = parts.get(physical, {})
    _source_kind, date_role, amount_provenance, component_count, unobserved_components = source_capabilities[physical]
    finite_parts = (
        date_role == "activity_date"
        and provenance == amount_provenance == "observed"
        and component_count == 3
        and not unobserved_components
        and set(values) == {"principal", "interest", "fee"}
        and values["fee"] == 0
        and all(type(value) is int for value in values.values())
        and type(amount) is int
        and (
            (
                kind == "payment"
                and amount < 0
                and values["principal"] <= 0
                and values["interest"] <= 0
                and values["principal"] + values["interest"] == amount
            )
            or (kind == "disbursement" and amount > 0 and values["principal"] == amount and values["interest"] == 0)
        )
    )
    if not finite_parts:
        blockers.append("These source components do not support the finite payment/disbursement workflow.")
    correctable = (
        kind == "disbursement"
        and not blockers
        and owner[2] == "origination"
        and owner[4]
        and school_owners.get(physical) == (owner[3], amount)
    )
    correction_keys = owner[0] if correctable else ()
    correction_capacity = amount if correctable else None
    if owner[0] and capacity is None and not correctable:
        blockers.append(
            "An existing complete lender or specialist event owns this source; review that whole event first."
        )
    financial_blocker = " ".join(blockers)
    if capacity is None and not preferences.allow_assumed_posting_dates:
        blockers.append("New lender postings require permission to use assumed accounting dates.")
    factor = -1 if kind == "payment" else 1
    return LoanResolutionRow(
        key,
        source,
        store.canonical_account_id(account) if account else None,
        store.effective_account_name(account) if account else name or "Unassigned loan",
        _day(day),
        amount,
        description or "Loan activity",
        kind,
        values.get("principal") * factor if values.get("principal") is not None else None,
        values.get("interest") * factor if values.get("interest") is not None else None,
        capacity.remaining_minor if capacity else (0 if owner[0] else abs(amount)) if amount is not None else None,
        owner[0],
        capacity.endpoint_id if capacity else owner[3],
        " ".join(blockers),
        provenance,
        correction_keys,
        capacity.allocated_minor if capacity else (abs(amount) if owner[0] else 0) if amount is not None else None,
        correction_capacity,
        financial_blocker,
    )


def snapshot(
    store,
    preferences,
    *,
    focus_row_id,
    scope=None,
    search="",
    page=0,
    page_size=50,
    sort_order="suggested",
    cancelled=None,
):
    from parsetrail.core.cash_source_policy import HSA_CASH_PARSER, cash_accounting_description, cash_tracking_scope
    from parsetrail.core.clearing_allocations import capacities
    from parsetrail.core.loan_resolution import history, request_status
    from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS

    if type(page) is not int or page < 0 or type(page_size) is not int or not 1 <= page_size <= 100:
        raise ProfileFormatError("loan_resolution_page_invalid")
    if type(search) is not str or len(search) > 500:
        raise ProfileFormatError("loan_resolution_search_invalid")
    if type(sort_order) is not str or sort_order not in SORT_ORDERS:
        raise ProfileFormatError("loan_resolution_sort_invalid")
    if cancelled and cancelled():
        raise ProfileFormatError("loan_resolution_cancelled")
    focus_rows = _source_rows(store, row_ids=(focus_row_id,))
    if len(focus_rows) != 1 or focus_rows[0][3] not in MOHELA_PARSERS:
        raise ProfileFormatError("loan_resolution_source_unsupported")
    center = _day(focus_rows[0][8])
    if center is None:
        raise ProfileFormatError("loan_resolution_date_unknown")
    scope = normalize_scope(
        store, scope or LoanResolutionScope((), center - timedelta(days=30), center + timedelta(days=30))
    )
    reviews = history(store, loan_row_id=focus_row_id)
    current = next(
        (review for review in reversed(reviews) if review.status in {"active", "incomplete", "fully_allocated"}), None
    )
    records = _source_rows(store, start=scope.start, end=scope.end)
    saved_loan_ids = set(current.selection.loan_row_ids) if current else set()
    saved_bank_ids = (
        (
            {item.bank_row_id for item in current.selection.allocations}
            | {item.related_row_id for item in current.selection.associations}
        )
        if current
        else set()
    )
    missing_saved = (saved_loan_ids | saved_bank_ids) - {row[0] for row in records}
    if missing_saved:
        records = (*records, *_source_rows(store, row_ids=tuple(sorted(missing_saved))))
    loan_records = tuple(row for row in records if row[3] in MOHELA_PARSERS)
    if focus_row_id not in {row[0] for row in loan_records}:
        loan_records = (*focus_rows, *loan_records)
    owner_rows = _owners(store, tuple(row[1] for row in (*records, *focus_rows)))
    source_capabilities = _source_capabilities(store, (*records, *focus_rows))
    by_row = {
        key: item
        for item in _presentation_cached(store, "capacities", lambda: capacities(store))
        for key in item.row_ids
    }
    parts = _parts(store, loan_records)
    school_owners = _school_correction_owners(store, loan_records)
    loan_rows = tuple(
        _loan_row(store, row, owner_rows, parts, by_row, source_capabilities, school_owners, preferences)
        for row in loan_records
    )
    focus = next(row for row in loan_rows if row.row_id == focus_row_id)
    selected = set(scope.account_ids)
    candidates = []
    needle = search.casefold().strip()
    for row in records:
        (
            key,
            physical,
            source,
            parser,
            account,
            _name,
            kind,
            tracking,
            day,
            provenance,
            amount,
            currency,
            description,
            balance_scope,
            _extraction,
        ) = row
        canonical = store.canonical_account_id(account) if account else None
        is_saved = key in saved_bank_ids
        if canonical not in selected and not is_saved:
            continue
        name = store.effective_account_name(canonical)
        owner = owner_rows.get(str(physical), ((), None, "", None, ()))
        choice = " / ".join(owner[4]) or ("Loan/transfer recorded" if owner[0] else "Unreviewed")
        absolute = abs(amount or 0)
        amount_text = f"{absolute // 100}.{absolute % 100:02d}"
        if (
            not is_saved
            and needle
            and needle not in f"{description or ''} {name} {choice} {amount or ''} {amount_text}".casefold()
        ):
            continue
        capacity = by_row.get(key)
        blocker = ""
        if (
            kind != "asset"
            or tracking not in {"account_total", "cash_component"}
            or currency != "USD"
            or amount in (None, 0)
        ):
            blocker = "Context only: requires a nonzero USD bank/cash asset movement."
        elif balance_scope not in {"account_total", "cash_component"}:
            blocker = "Context only: source account scope does not establish this bank movement."
        source_kind, date_role, amount_provenance, component_count, _bad_components = source_capabilities[physical]
        if not blocker and (
            day is None
            or provenance not in {"observed", "derived", "assumed"}
            or date_role != "posting_date"
            or amount_provenance != "observed"
            or component_count
            or tracking != cash_tracking_scope(parser)
            or not (source_kind == "activity_export" or parser in BANK_CASH_STATEMENT_PARSERS | {HSA_CASH_PARSER})
            or cash_accounting_description(parser, cash_tracking_scope(parser), description) is None
        ):
            blocker = "Context only: this source does not establish an eligible dated bank movement."
        if not blocker and owner[0] and capacity is None and not owner[4]:
            blocker = "An existing specialist payment or transfer owns this movement; review that whole event first."
        financial_blocker = blocker
        if not blocker and capacity is None and provenance == "assumed" and not preferences.allow_assumed_posting_dates:
            blocker = "Permission to use the assumed bank accounting date is required."
        if not blocker and capacity is not None and capacity.remaining_minor == 0:
            blocker = "This movement is already fully allocated; review its existing relationships."
        candidates.append(
            LoanResolutionCandidate(
                key,
                source,
                canonical,
                name,
                _day(day),
                _day(owner[1]),
                provenance,
                amount,
                description or "Description unknown",
                choice,
                owner[0],
                capacity.remaining_minor if capacity else abs(amount) if amount is not None else None,
                blocker,
                "incoming" if amount is not None and amount > 0 else "outgoing",
                owner[0] if owner[2] == "ordinary" and owner[4] else (),
                capacity.allocated_minor if capacity else (0 if amount is not None else None),
                financial_blocker=financial_blocker,
            )
        )
    # Global ordering precedes paging; hints never select or grant authority.
    candidates = rank_candidates(
        candidates,
        activity_date=center,
        loan_amount_minor=focus.amount_minor,
        loan_kind=focus.kind,
        sort_order=sort_order,
    )
    selected_candidates = tuple(row for row in candidates if row.row_id in saved_bank_ids)
    candidates = [
        row
        for row in candidates
        if row.source_date is not None
        and scope.start <= row.source_date <= scope.end
        and row.account_id in selected
        and (
            not needle
            or needle
            in f"{row.description} {row.account_name} {row.saved_choice} {abs(row.amount_minor or 0) // 100}.{abs(row.amount_minor or 0) % 100:02d}".casefold()
        )
    ]
    basis, coverage = resolution_basis(store, scope, (focus_row_id,), preferences)
    needs_review = bool(
        current
        and current.acknowledged_evidence_sha256
        != resolution_basis(store, current.scope, current.selection.loan_row_ids, preferences)[0]
    )
    if cancelled and cancelled():
        raise ProfileFormatError("loan_resolution_cancelled")
    saved_result = request_status(store, current.request_id) if current else None
    current_residuals = (
        tuple(
            replace(
                row,
                allocated_minor=by_row[row.row_id].allocated_minor,
                remaining_minor=by_row[row.row_id].remaining_minor,
                status="fully_allocated" if by_row[row.row_id].remaining_minor == 0 else "incomplete",
            )
            if row.row_id in by_row
            else row
            for row in saved_result.residuals
        )
        if saved_result
        else ()
    )
    accounts = _accounts(store)
    return LoanResolutionSnapshot(
        focus,
        tuple(row for row in loan_rows if row.kind in {"payment", "disbursement"}),
        tuple(candidates[page * page_size : (page + 1) * page_size]),
        accounts,
        store.category_accounts(),
        scope,
        coverage,
        page,
        page_size,
        len(candidates),
        store._source_overlap_basis(),
        reviews,
        current,
        needs_review,
        basis,
        selected_candidates,
        current_residuals,
        _coverage_accounts(store, accounts, scope, center),
        sort_order,
    )
