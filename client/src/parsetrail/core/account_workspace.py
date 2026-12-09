"""Selected-account, exact data projections; no GUI or mutation authority.

Dates are accounting/calendar dates and amounts are signed debit minor units.
Source observations, reviewed dated values and journal positions remain separate.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from types import SimpleNamespace

from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL


@dataclass(frozen=True)
class AccountWorkspaceReference:
    route: str
    account_id: str
    source_sha256: str | None = None
    row_id: str | None = None
    entry_key: str | None = None
    value_id: int | None = None
    event_id: str | None = None
    structured_node_reference: str | None = None


@dataclass(frozen=True)
class AccountWorkspacePoint:
    point_id: str
    date: date
    debit_minor: int | None
    series: str
    basis: str
    status: str = "known"
    tracking_scope: str = "account_total"
    references: tuple[AccountWorkspaceReference, ...] = ()
    annual_rate_basis_points: int | None = None
    segment_id: str | None = None
    mandatory: bool = True


@dataclass(frozen=True)
class AccountWorkspaceSeries:
    series_id: str
    label: str
    points: tuple[AccountWorkspacePoint, ...]
    total_count: int
    minimum_debit_minor: int | None
    maximum_debit_minor: int | None
    reduced: bool = False
    limited: bool = False
    qualification: str = ""


@dataclass(frozen=True)
class AccountWorkspaceInterval:
    start: date | None
    end: date | None
    kind: str
    references: tuple[AccountWorkspaceReference, ...] = ()


@dataclass(frozen=True)
class AccountWorkspaceAttention:
    code: str
    message: str
    reference: AccountWorkspaceReference | None = None


@dataclass(frozen=True)
class AccountDailyBalanceResidual:
    reference: AccountWorkspacePoint
    reconstructed_debit_minor: int
    difference_debit_minor: int


@dataclass(frozen=True)
class AccountDailyBalanceReferenceChange:
    reference: AccountWorkspacePoint
    reconstructed_debit_minor: int | None
    difference_debit_minor: int | None


@dataclass(frozen=True)
class AccountDailyBalanceReconstruction:
    status: str
    as_of: date
    debit_minor: int | None
    anchor_points: tuple[AccountWorkspacePoint, ...] = ()
    earliest_date: date | None = None
    residuals: tuple[AccountDailyBalanceResidual, ...] = ()
    qualifications: tuple[str, ...] = ()
    reference_changes: tuple[AccountDailyBalanceReferenceChange, ...] = ()
    uncertainty_reference: AccountWorkspaceReference | None = None


@dataclass(frozen=True)
class AccountOverviewSnapshot:
    account: object
    account_id: str
    member_account_ids: tuple[str, ...]
    as_of: date
    profile_revision: int
    currency: str
    tracking_scope: str
    capabilities: tuple[str, ...]
    latest_observed: tuple[AccountWorkspacePoint, ...]
    observed_status: str
    latest_reviewed_values: tuple[AccountWorkspacePoint, ...]
    reviewed_value_status: str
    recorded_debit_minor: int
    position_debit_minor: int | None
    opening_status: str
    opening_date: date | None
    pending_activity_all_dates: int
    latest_activity_date: date | None
    latest_source_cutoff: date | None
    lifecycle_state: str
    coverage: tuple[AccountWorkspaceInterval, ...]
    attention: tuple[AccountWorkspaceAttention, ...]
    ownership_start: date | None = None
    ownership_end: date | None = None
    recorded_cost_minor: int | None = None
    cost_qualification: str = ""
    estimated_value_minor: int | None = None
    acquisition_dates: tuple[date, ...] = ()
    institution_name: str | None = None
    reconstruction: AccountDailyBalanceReconstruction | None = None
    closure: object | None = None
    closure_attention: tuple[str, ...] = ()


@dataclass(frozen=True)
class AccountHistorySnapshot:
    account_id: str
    account_name: str
    account_kind: str
    product_type: str
    currency: str
    tracking_scope: str
    start: date
    end: date
    as_of: date
    profile_revision: int
    series: tuple[AccountWorkspaceSeries, ...]
    intervals: tuple[AccountWorkspaceInterval, ...]
    total_point_count: int
    returned_point_count: int
    limited: bool
    qualifications: tuple[str, ...] = ()
    reconstruction: AccountDailyBalanceReconstruction | None = None


@dataclass(frozen=True)
class AccountActivityRow:
    row_id: str
    date: date | None
    kind: str
    description: str
    debit_minor: int | None
    status: str
    references: tuple[AccountWorkspaceReference, ...] = ()
    recorded_at: str | None = None
    nominal_event_date: date | None = None
    tracking_scope: str = "account_total"
    source_details: tuple[str, ...] = ()


@dataclass(frozen=True)
class AccountActivityPage:
    account_id: str
    profile_revision: int
    rows: tuple[AccountActivityRow, ...]
    total_count: int
    offset: int
    limit: int
    next_offset: int | None
    unknown_date_count: int = 0
    qualifications: tuple[str, ...] = ()


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _cancel(cancelled):
    if cancelled is not None and cancelled():
        raise _error("account_workspace_cancelled")


def _day(value):
    if type(value) is not date:
        raise _error("account_workspace_date_invalid")
    return value


def _scope(store, account_id):
    canonical = store.canonical_account_id(account_id)
    account = store._financial_account_index().get(canonical)
    if account is None:
        raise _error("financial_account_missing")
    members = store.account_members(canonical)
    return account, members, json.dumps(members)


# Every source row is associated by precisely the existing row/source/file
# precedence. Consumption is the materialized active signed source use; supporting
# repeat evidence remains pending unless that particular occurrence is consumed.
_SOURCE_FROM = (
    " FROM SourceObservations o " + OBSERVATION_JOINS + " LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
    "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account "
    "AND b.source_identity_form=o.source_account_form "
    "LEFT JOIN FileAccountAssertions f ON f.extraction_id=x.id "
    "JOIN Accounts a ON a.id=COALESCE(r.ledger_account_id,b.ledger_account_id,"
    "CASE WHEN o.source_account IS NULL THEN f.ledger_account_id END) "
)
_SOURCE_WHERE = (
    " a.key IN (SELECT value FROM json_each(?)) AND o.row_role='activity' "
    "AND NOT EXISTS(SELECT 1 FROM CurrentEvidenceAuthorityRows ea WHERE ea.fact_id=o.row_id AND ea.role='supporting') "
)
# Correlated indexed source uses keep unrelated accounts out of routine reads.
# These signed sums are bounded by the admitted unique-consumption invariant.
_PENDING = (
    "((SELECT SUM(amount_minor) FROM ("
    "SELECT u.amount_minor FROM JournalAllocations u JOIN CurrentJournalEntries c ON c.entry_id=u.entry_id "
    "WHERE u.row_id=o.row_id AND c.active=1 UNION ALL "
    "SELECT u.amount_minor FROM LoanSourceUses u JOIN CurrentJournalEntries c ON c.entry_id=u.entry_id "
    "WHERE u.row_id=o.row_id AND c.active=1 UNION ALL "
    "SELECT u.amount_minor FROM LoanOriginationSourceUses u JOIN CurrentJournalEntries c ON c.entry_id=u.entry_id "
    "WHERE u.row_id=o.row_id AND c.active=1)) IS NOT o.amount_minor OR o.amount_minor IS NULL)"
)
_JOURNAL_FROM = (
    " FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
    "JOIN JournalEntryFacts e ON e.entry_id=p.entry_id "
    "JOIN JournalEntries j ON j.entry_id=e.entry_id "
)
_MEMBERS = "a.key IN (SELECT value FROM json_each(?))"


def _totals(store, members_json, *, start=None, end=None, grouped=False, exclude_openings=False):
    """Selected prefix once / selected dated changes once; exact overflow retry."""
    where, args = " WHERE " + _MEMBERS + " AND e.reviewed=1", [members_json]
    if exclude_openings:
        where += (
            " AND e.origin<>'opening' AND NOT EXISTS(SELECT 1 FROM JournalRetirements r "
            "JOIN JournalEntryFacts original ON original.entry_id=r.original_id "
            "WHERE r.reversal_id=e.entry_id AND original.origin='opening')"
        )
    if start is not None:
        where += " AND e.posting_date>=?"
        args.append(start.isoformat())
    if end is not None:
        where += " AND e.posting_date<?"
        args.append(end.isoformat())
    projection = "e.posting_date," if grouped else ""
    query = "SELECT " + projection + "SUM(p.amount_minor)" + _JOURNAL_FROM + where
    if grouped:
        query += " GROUP BY e.posting_date ORDER BY e.posting_date"
    try:
        rows = tuple(store.connection.execute(query, args))
        return tuple((date.fromisoformat(day), amount) for day, amount in rows) if grouped else (rows[0][0] or 0)
    except sqlite3.OperationalError as exc:
        if "integer overflow" not in str(exc):
            raise
    totals = {}
    for day, amount in store.connection.execute("SELECT e.posting_date,p.amount_minor" + _JOURNAL_FROM + where, args):
        key = date.fromisoformat(day) if grouped else None
        totals[key] = totals.get(key, 0) + amount
    return tuple(sorted(totals.items())) if grouped else totals.get(None, 0)


def _sections(store, members_json):
    """Normalized scalars plus location-existence proofs, never printed models."""
    return tuple(
        store.connection.execute(
            "SELECT a.key,lower(hex(s.sha256)),x.parser_id,z.balance_scope,f.start_iso,f.end_iso,"
            "f.start_provenance,f.end_provenance,z.opening_minor,z.opening_provenance,"
            "z.closing_minor,z.closing_provenance,f.capture_verified,z.source_identity,z.source_identity_form,"
            "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=z.section_id AND l.field_code=5),"
            "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=f.node_id AND l.field_code=2) "
            "FROM SourceAccountBindings b JOIN Accounts a ON a.id=b.ledger_account_id "
            "JOIN SourceExtractions x ON x.id=b.extraction_id JOIN Sources s ON s.id=x.source_id "
            "JOIN CurrentExtractions h ON h.extraction_id=x.id AND h.source_id=s.id "
            "JOIN SourceFacts f ON f.extraction_id=x.id "
            "JOIN SourceSections z ON z.extraction_id=x.id AND z.source_identity=b.source_identity "
            "AND z.source_identity_form=b.source_identity_form WHERE "
            + _MEMBERS
            + " AND f.kind='statement' ORDER BY f.start_iso,f.end_iso,s.sha256,z.ordinal",
            (members_json,),
        )
    )


def _observed(account, sections):
    from parsetrail.core.source_values import SOURCE_VALUE_RULES

    points, unsupported = [], 0
    for row in sections:
        owner, source, parser, scope, _start, end, _sp, ep, _op, _opp, amount, provenance = row[:12]
        rule = SOURCE_VALUE_RULES.get(parser)
        if (
            rule is None
            or (rule.financial_kind, rule.tracking_scope) != (account.kind, account.tracking_scope)
            or scope != rule.tracking_scope
            or amount is None
            or end is None
            or provenance not in {"observed", "derived"}
            or ep not in {"observed", "derived"}
            or not row[15]
            or not row[16]
        ):
            unsupported += 1
            continue
        points.append(
            AccountWorkspacePoint(
                "source:" + source + ":" + row[13],
                date.fromisoformat(end),
                -amount if rule.sign_rule == "positive-owed-negate-1" else amount,
                "source_observed",
                "Imported statement closing; " + provenance,
                tracking_scope=scope,
                references=(AccountWorkspaceReference("original", owner, source),),
            )
        )
    return _mark_conflicts(points), unsupported


def _all_observed(store, account, scope, sections):
    from parsetrail.core.account_structured_activity import observed_points

    points, unsupported = _observed(account, sections)
    return _mark_conflicts((*points, *observed_points(store, account, scope))), unsupported


def _mark_conflicts(points):
    from dataclasses import replace

    amounts = {}
    for point in points:
        amounts.setdefault((point.date, point.tracking_scope), set()).add(point.debit_minor)
    return tuple(
        replace(point, status="conflict") if len(amounts[point.date, point.tracking_scope]) > 1 else point
        for point in sorted(points, key=lambda p: (p.date, p.point_id))
    )


def _coverage(sections):
    """Recompute the union relationships after canonical member consolidation."""
    result, latest = [], None
    for row in sorted(sections, key=lambda r: (r[4] or "9999", r[5] or "9999", r[1])):
        owner, source, _parser, _scope, raw_start, raw_end = row[:6]
        start = date.fromisoformat(raw_start) if raw_start else None
        end = date.fromisoformat(raw_end) if raw_end else None
        ref = (AccountWorkspaceReference("original", owner, source),)
        result.append(AccountWorkspaceInterval(start, end, "source_period", ref))
        if start is None or end is None:
            result.append(AccountWorkspaceInterval(start, end, "unknown_coverage", ref))
            continue
        if latest is not None:
            if start <= latest:
                result.append(AccountWorkspaceInterval(start, min(latest, end), "overlap", ref))
            elif (start - latest).days > 1:
                result.append(AccountWorkspaceInterval(latest + timedelta(days=1), start, "gap", ref))
        latest = max(latest, end) if latest is not None else end
    return tuple(result)


def _uncovered_intervals(ranges, start, end, kind="gap"):
    """Complement inclusive source ranges in the requested half-open window."""
    cursor = start
    result = []
    for first, last in sorted(ranges):
        if first > last or last < start or first >= end:
            continue
        first = max(start, first)
        after = end if last >= end else last + timedelta(days=1)
        if first > cursor:
            result.append(AccountWorkspaceInterval(cursor, first, kind))
        cursor = max(cursor, after)
    if cursor < end:
        result.append(AccountWorkspaceInterval(cursor, end, kind))
    return tuple(result)


def _chart_source_coverage(store, scope, sections, start, end):
    """Chart context only: inferred exports never become verified statements."""
    intervals = [item for item in _coverage(sections) if item.kind != "gap"]
    ranges = [
        (date.fromisoformat(row[4]), date.fromisoformat(row[5]))
        for row in sections
        if row[4] and row[5] and row[6] in {"observed", "derived"} and row[7] in {"observed", "derived"}
    ]
    uncertain_sources = {
        row[1]: row
        for row in sections
        if (not row[4] or row[6] not in {"observed", "derived"}) and row[5] and row[7] in {"observed", "derived"}
    }
    evidence_dates = [date.fromisoformat(row[5]) for row in uncertain_sources.values()]
    uncertain_references = tuple(
        AccountWorkspaceReference("original", row[0], row[1]) for row in uncertain_sources.values()
    )
    for row in sections:
        if row[4] and row[5] and (row[6] not in {"observed", "derived"} or row[7] not in {"observed", "derived"}):
            intervals.append(
                AccountWorkspaceInterval(
                    None, None, "unknown_coverage", (AccountWorkspaceReference("original", row[0], row[1]),)
                )
            )
    for owner, source, kind, first, last, unknown in store.connection.execute(
        "SELECT MIN(a.key),lower(hex(s.sha256)),sf.kind,"
        "MIN(CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date END),"
        "MAX(CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date END),"
        "SUM(CASE WHEN o.observed_date IS NULL OR o.date_provenance NOT IN ('observed','derived') THEN 1 ELSE 0 END)"
        + _SOURCE_FROM
        + " JOIN SourceFacts sf ON sf.extraction_id=x.id WHERE "
        + _SOURCE_WHERE
        + " AND (sf.kind='activity_export' OR (sf.kind='statement' AND "
        "(sf.start_iso IS NULL OR sf.start_provenance NOT IN ('observed','derived')))) GROUP BY s.sha256,sf.kind",
        (scope,),
    ):
        references = (AccountWorkspaceReference("original", owner, source),)
        if kind == "statement":
            if source in uncertain_sources and first is not None:
                closing = date.fromisoformat(uncertain_sources[source][5])
                evidence_dates.append(min(date.fromisoformat(first), closing))
            continue
        if first is not None and last is not None:
            first, last = date.fromisoformat(first), date.fromisoformat(last)
            ranges.append((first, last))
            intervals.append(AccountWorkspaceInterval(first, last, "activity_span", references))
        if unknown:
            intervals.append(AccountWorkspaceInterval(None, None, "unknown_coverage", references))
    uncertain_start = min(evidence_dates, default=None)
    uncertain_end = max((date.fromisoformat(row[5]) for row in uncertain_sources.values()), default=None)
    for item in _uncovered_intervals(ranges, start, end):
        # A dated document history is uncertain context, never a manufactured
        # monthly statement period. Established source ranges take precedence.
        first = max(item.start, uncertain_start) if uncertain_start else item.end
        after = (end if uncertain_end >= end else uncertain_end + timedelta(days=1)) if uncertain_end else item.start
        last = min(item.end, after)
        if first < last:
            if item.start < first:
                intervals.append(AccountWorkspaceInterval(None if item.start == date.min else item.start, first, "gap"))
            intervals.append(AccountWorkspaceInterval(first, last, "uncertain_coverage", uncertain_references))
            if last < item.end:
                intervals.append(AccountWorkspaceInterval(last, item.end, "gap"))
        else:
            intervals.append(
                AccountWorkspaceInterval(None if item.start == date.min else item.start, item.end, item.kind)
            )
    if evidence_dates:
        intervals.append(
            AccountWorkspaceInterval(
                min(evidence_dates),
                max(date.fromisoformat(row[5]) for row in uncertain_sources.values()),
                "uncertain_statement_history",
                uncertain_references,
            )
        )
    return intervals


def _tangible_chart_intervals(facts, start, end, as_of):
    """Evidence shading does not assert a new ownership or valuation fact."""
    owned_start, owned_end = facts["ownership_start"], facts["ownership_end"]
    first = owned_start
    before_kind = "before_ownership_evidence"
    if first is None and not facts["inactive_gift"]:
        first = min(
            (p.date for p in facts["observed"] if p.date <= as_of and (owned_end is None or p.date < owned_end)),
            default=None,
        )
        before_kind = "before_asset_evidence"
    result = [AccountWorkspaceInterval(owned_start, owned_end, "ownership")]
    boundary = min(end, owned_end or end, first or end)
    if start < boundary:
        result.append(
            AccountWorkspaceInterval(
                None if start == date.min else start, boundary, before_kind if first else "ownership_unknown"
            )
        )
    if owned_end is not None and max(start, owned_end) < end:
        result.append(AccountWorkspaceInterval(max(start, owned_end), end, "ownership_ended"))
    return result


def _value_rows(store, members_json):
    # Admitted immutable decisions: routine projection does not re-admit a saved
    # source proof or reconstruct its location graph. Explicit editing still does.
    return tuple(
        store.connection.execute(
            "SELECT v.value_id,a.key,v.value_date,v.amount_minor,v.tracking_scope,v.reference,v.reason,"
            "v.created_at,v.origin,json_extract(v.source_proof,'$.source_sha256'),"
            "CASE WHEN w.value_id IS NOT NULL THEN 'withdrawn' "
            "WHEN EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id) "
            "THEN 'superseded' ELSE 'active' END,"
            "json_extract(v.source_proof,'$.source_identity'),"
            "json_extract(v.source_proof,'$.source_identity_form') "
            "FROM AccountDatedValues v JOIN Accounts a ON a.id=v.account_id "
            "LEFT JOIN DatedValueWithdrawals w ON w.value_id=v.value_id WHERE "
            + _MEMBERS
            + " ORDER BY v.value_date,v.value_id",
            (members_json,),
        )
    )


def _reviewed_points(rows):
    return _mark_conflicts(
        tuple(
            AccountWorkspacePoint(
                "value:" + str(row[0]),
                date.fromisoformat(row[2]),
                row[3],
                "reviewed_value",
                "Reviewed " + row[8] + " dated value: " + row[5],
                tracking_scope=row[4],
                references=(AccountWorkspaceReference("dated_value", row[1], row[9], value_id=row[0]),),
            )
            for row in rows
            if row[10] == "active"
        )
    )


def _latest(points, as_of):
    eligible = tuple(point for point in points if point.date <= as_of)
    if not eligible:
        return (), "missing"
    latest = max(point.date for point in eligible)
    current = tuple(point for point in eligible if point.date == latest)
    return current, "conflict" if len({point.debit_minor for point in current}) > 1 else "known"


def _lifecycle_rows(store, members_json):
    return tuple(
        store.connection.execute(
            "SELECT v.revision_id,a.key,v.state,v.effective_date,v.reason,v.created_at,c.date_basis "
            "FROM AccountLifecycleDecisions v JOIN Accounts a ON a.id=v.account_id "
            "LEFT JOIN AccountClosureReviews c ON c.lifecycle_revision_id=v.revision_id WHERE "
            + _MEMBERS
            + " ORDER BY v.revision_id",
            (members_json,),
        )
    )


def _financial_ending_points(lifecycle, start, end, tracking_scope):
    """Restated lifecycle phases, including historical closures before reopening.

    An unknown closure's stored lifecycle date is only its reported-status date;
    it must never become an actual closure cutoff or a zero-valued observation.
    """
    phases = {}
    for row in lifecycle:
        account_phases = phases.setdefault(row[1], [])
        if account_phases and account_phases[-1][2] == row[2]:
            account_phases.pop()
        account_phases.append(row)
    for account_phases in phases.values():
        for row in account_phases:
            day = date.fromisoformat(row[3])
            if row[2] != "closed" or not start <= day < end:
                continue
            basis = row[6] or "known"
            label = (
                f"Closed by {day.isoformat()} · actual date unknown"
                if basis == "unknown"
                else "Closed"
                if basis == "known"
                else f"Closed ({basis})"
            )
            yield AccountWorkspacePoint(
                "account-ending:" + str(row[0]),
                day,
                None,
                "account_ending",
                label,
                basis,
                tracking_scope,
                references=(
                    AccountWorkspaceReference(
                        "account_closure" if row[6] else "account_edit", row[1], event_id=str(row[0])
                    ),
                ),
            )


def _manual_conflict(store, owner, cutoff, sections, values, lifecycle):
    """Same boundary comparisons as _manual_opening_history_conflict, in SQL."""
    scope = json.dumps((owner,))
    if store.connection.execute(
        "SELECT 1"
        + _SOURCE_FROM
        + " WHERE "
        + _SOURCE_WHERE
        + "AND ((o.observed_date<=? AND o.date_provenance IN ('observed','derived')) "
        "OR (o.transaction_date_iso<=? AND o.transaction_date_provenance IN ('observed','derived'))) LIMIT 1",
        (scope, cutoff.isoformat(), cutoff.isoformat()),
    ).fetchone():
        return True
    if store.connection.execute(
        "SELECT 1"
        + _JOURNAL_FROM
        + "JOIN CurrentJournalEntries c ON c.entry_id=e.entry_id WHERE "
        + _MEMBERS
        + " AND c.active=1 AND e.origin<>'opening' AND e.posting_date<=? LIMIT 1",
        (scope, cutoff.isoformat()),
    ).fetchone():
        return True
    for row in sections:
        if row[0] != owner:
            continue
        if row[4] and row[6] in {"observed", "derived"} and cutoff >= date.fromisoformat(row[4]):
            return True
        if row[4] is None and row[5] and row[7] in {"observed", "derived"} and cutoff > date.fromisoformat(row[5]):
            return True
    phases = []
    for row in lifecycle:
        if row[1] != owner:
            continue
        if phases and phases[-1][2] == row[2]:
            phases.pop()
        phases.append(row)
    return any(
        row[1] == owner and row[10] == "active" and cutoff > date.fromisoformat(row[2]) for row in values
    ) or any(cutoff > date.fromisoformat(row[3]) for row in phases)


def _opening(store, account, members, scope, sections, values, lifecycle, as_of):
    """Current admitted opening with current source basis and history boundaries."""
    saved = tuple(
        store.connection.execute(
            "WITH decisions AS (SELECT 0 revision_id,account_id,amount_minor,cutoff_date,entry_id,origin,state,"
            "basis_sha256 FROM OpeningDecisions UNION ALL SELECT revision_id,account_id,amount_minor,cutoff_date,"
            "entry_id,origin,state,basis_sha256 FROM OpeningDecisionRevisions) "
            "SELECT a.key,d.amount_minor,d.cutoff_date,j.key,d.origin,d.state,lower(hex(d.basis_sha256)) "
            "FROM decisions d JOIN Accounts a ON a.id=d.account_id LEFT JOIN JournalEntries j ON j.entry_id=d.entry_id "
            "WHERE " + _MEMBERS + " AND d.revision_id=(SELECT MAX(n.revision_id) FROM decisions n "
            "WHERE n.account_id=d.account_id) ORDER BY a.key",
            (scope,),
        )
    )
    active = tuple(row for row in saved if row[5] == "active")
    row = active[0] if active else next((row for row in saved if row[0] == account.id), None)
    if row is None:
        return "missing", None
    if row[5] == "withdrawn":
        return "withdrawn", row
    cutoff = date.fromisoformat(row[2])
    stale = False
    if row[4] == "manual":
        stale = _manual_conflict(store, row[0], cutoff, sections, values, lifecycle)
    else:
        from parsetrail.core.opening_rules import earliest_source_opening

        reviews = _opening_reviews(store, row[0], sections)
        owner = store._financial_account_index()[row[0]]
        bound = tuple(
            (r[1], date.fromisoformat(r[4]) if r[4] else None, r[3], r[2], r[8], r[9])
            for r in sections
            if r[0] == row[0]
        )
        candidate = earliest_source_opening(owner, bound, reviews)
        stale = bool(candidate.blockers) or row[6] != store._opening_basis(candidate, reviews)
    if stale:
        return "stale", row
    if cutoff > as_of:
        return "future", row
    if len(active) > 1 or any(
        _manual_conflict(store, member, cutoff, sections, values, lifecycle) for member in members if member != row[0]
    ):
        return "conflict", row
    if store.connection.execute(
        "SELECT 1" + _JOURNAL_FROM + "JOIN CurrentJournalEntries c ON c.entry_id=e.entry_id "
        "WHERE " + _MEMBERS + " AND c.active=1 AND e.posting_date<=? AND j.key<>? LIMIT 1",
        (scope, cutoff.isoformat(), row[3] or ""),
    ).fetchone():
        return "conflict", row
    return "valid", row


def _opening_reviews(store, owner, sections):
    rows = store.connection.execute(
        "SELECT r.revision_id,lower(hex(s.sha256)),r.opening_origin,r.timing_confirmed,r.source_identity,"
        "r.source_identity_form FROM StatementSourceReviews r JOIN Accounts a ON a.id=r.account_id "
        "JOIN SourceExtractions x ON x.id=r.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
        "WHERE a.key=? ORDER BY r.revision_id DESC",
        (owner,),
    )
    bound = {}
    for r in sections:
        if r[0] == owner:
            bound.setdefault(r[1], []).append((r[13], r[14]))
    latest = {}
    for revision, source, origin, timing, identity, form in rows:
        if source not in latest and bound.get(source) == [(identity, form)]:
            latest[source] = SimpleNamespace(
                revision_id=revision, source_sha256=source, opening_origin=origin, timing_confirmed=bool(timing)
            )
    return tuple(latest[key] for key in sorted(latest))


def _daily_balance_model(
    store, account, scope, sections, values, as_of, opening_status, opening, *, pending=None, cancelled=None
):
    """One source-date projection per committed account/cutoff snapshot."""
    from parsetrail.core.account_source_balances import source_daily_model

    def build():
        _cancel(cancelled)
        pending_count = pending
        if pending_count is None:
            pending_count = store.connection.execute(
                "SELECT COUNT(*)" + _SOURCE_FROM + " WHERE " + _SOURCE_WHERE + " AND " + _PENDING, (scope,)
            ).fetchone()[0]
        return source_daily_model(
            store, account, scope, sections, values, as_of, opening_status, opening, pending_count, cancelled
        )

    return store._read_snapshot_cached(("account_daily_balance", account.id, as_of), build)


def _daily_balance_series(model, start, end, budget, cancelled):
    """Render exact right steps without allocating repeated daily closes."""
    from dataclasses import replace

    reconstruction = model.reconstruction
    qualification = "; ".join(
        (
            *reconstruction.qualifications,
            "Exact step rendering retains all balance changes; repeated daily closes omitted",
        )
    )
    if reconstruction.earliest_date is None or start >= end:
        return _series("daily_reconstructed", "Reconstructed daily balance", (), budget, qualification)
    start = max(start, reconstruction.earliest_date)
    if start >= end:
        return _series("daily_reconstructed", "Reconstructed daily balance", (), budget, qualification)
    last = end - timedelta(days=1)
    mandatory = {start, last}
    previous = model.point(start)
    for event in model.events:
        _cancel(cancelled)
        if event.date <= start:
            continue
        if event.date >= end:
            break
        prior_state = previous.debit_minor, previous.status, previous.segment_id
        state = event.debit_minor, event.status, event.segment_id
        if state != prior_state:
            mandatory.add(event.date)
            # A right-step path already locates ordinary value changes exactly.
            # Only a path break needs the previous day's endpoint to preserve
            # the last known close without connecting across the discontinuity.
            if event.segment_id != previous.segment_id or event.debit_minor is None or previous.debit_minor is None:
                mandatory.add(event.date - timedelta(days=1))
        previous = event
    for change in model.changes:
        _cancel(cancelled)
        day = change.reference.date
        if start <= day < end:
            mandatory.add(day)
            if day > start and change.difference_debit_minor != 0:
                mandatory.add(day - timedelta(days=1))
    for residual in reconstruction.residuals:
        if start <= residual.reference.date < end:
            mandatory.add(residual.reference.date)
    total = (end - start).days
    if len(mandatory) > budget:
        amounts = tuple(amount for day in mandatory if (amount := model.amount(day)) is not None)
        return AccountWorkspaceSeries(
            "daily_reconstructed",
            "Reconstructed daily balance",
            (),
            total,
            min(amounts, default=None),
            max(amounts, default=None),
            True,
            True,
            qualification + "; mandatory movement/reference days exceed point budget; narrow the range or use Activity",
        )
    points = []
    for day in sorted(mandatory):
        _cancel(cancelled)
        event = model.point(day)
        points.append(
            replace(event, point_id="daily-reconstructed:" + day.isoformat(), date=day, mandatory=day in mandatory)
        )
    result = _series("daily_reconstructed", "Reconstructed daily balance", points, budget, qualification)
    return replace(result, total_count=total, reduced=len(result.points) != total)


def _daily_reference_update_series(model, start, end, budget, cancelled):
    from dataclasses import replace

    changes = tuple(
        change
        for change in model.changes
        if start <= change.reference.date < end and change.difference_debit_minor not in (None, 0)
    )
    qualification = "Derived reference disagreements; no journal entries or balancing transactions"
    if len(changes) > budget:
        amounts = tuple(change.reference.debit_minor for change in changes)
        return AccountWorkspaceSeries(
            "reference_update",
            "Balance reference updates",
            (),
            len(changes),
            min(amounts),
            max(amounts),
            True,
            True,
            qualification + "; mandatory updates exceed point budget; narrow the range",
        )
    points = []
    for change in changes:
        _cancel(cancelled)
        points.append(
            replace(
                change.reference,
                point_id="reference-update:" + change.reference.date.isoformat(),
                series="reference_update",
                segment_id=None,
                basis="Balance reference update / unexplained difference; no journal entry",
            )
        )
    return _series("reference_update", "Balance reference updates", points, budget, qualification)


def overview(store, account_id, *, as_of):
    _day(as_of)
    account, members, scope = _scope(store, account_id)
    sections, values, lifecycle = _sections(store, scope), _value_rows(store, scope), _lifecycle_rows(store, scope)
    observed, unsupported = _all_observed(store, account, scope, sections)
    latest_observed, observed_status = _latest(observed, as_of)
    latest_values, value_status = _latest(_reviewed_points(values), as_of)
    coverage = _coverage(sections)
    pending, latest_activity = store.connection.execute(
        "SELECT COALESCE(SUM(CASE WHEN "
        + _PENDING
        + " THEN 1 ELSE 0 END),0),MAX(o.observed_date)"
        + _SOURCE_FROM
        + " WHERE "
        + _SOURCE_WHERE,
        (scope,),
    ).fetchone()
    from parsetrail.core.account_structured_activity import records as structured_records

    structured = structured_records(store, scope)
    structured_last = max(
        (
            r.date
            for r in structured
            if r.date is not None
            and r.fact_kind in {"security_activity", "monetary_activity", "account_value_movement"}
        ),
        default=None,
    )
    if structured_last is not None and (latest_activity is None or structured_last.isoformat() > latest_activity):
        latest_activity = structured_last.isoformat()
    next_day = as_of + timedelta(days=1) if as_of < date.max else None
    recorded = _totals(store, scope, end=next_day)
    opening_status, opening = _opening(store, account, members, scope, sections, values, lifecycle, as_of)
    state = "open"
    phases = []
    for row in lifecycle:
        if row[1] != account.id:
            continue
        if phases and phases[-1][2] == row[2]:
            phases.pop()
        phases.append(row)
    for row in phases:
        if date.fromisoformat(row[3]) <= as_of:
            state = row[2]
    cutoff = max((date.fromisoformat(r[5]) for r in sections if r[5]), default=None)
    attention = []
    for code, message, route in (
        (opening_status != "valid", "Opening " + opening_status + "; reviewed book position is unknown", "opening"),
        (observed_status == "conflict", "Conflicting statement observations at the latest date", "dated_value"),
        (value_status == "conflict", "Conflicting active reviewed dated values", "dated_value"),
        (
            unsupported,
            "Some statement closings lack supported sign, scope or dated proof; inspect Documents",
            "documents",
        ),
        (pending, "Pending source activity covers all saved dates", "activity"),
    ):
        if code:
            attention.append(
                AccountWorkspaceAttention(route + ":" + message, message, AccountWorkspaceReference(route, account.id))
            )
    for kind, message in (
        ("gap", "Saved statement periods have a gap"),
        ("overlap", "Saved statement periods overlap"),
        ("unknown_coverage", "Statement coverage has unknown boundaries"),
    ):
        if any(interval.kind == kind for interval in coverage):
            attention.append(AccountWorkspaceAttention(kind, message))
    if any(not r[12] for r in sections):
        attention.append(
            AccountWorkspaceAttention(
                "capture_incomplete", "Source capture is incomplete; endpoints do not prove complete history"
            )
        )
    if cutoff is None:
        attention.append(AccountWorkspaceAttention("no_statement_coverage", "No saved statement coverage"))
    elif cutoff < as_of:
        attention.append(
            AccountWorkspaceAttention(
                "source_cutoff_before_as_of", "Latest captured source ends before the inspection cutoff"
            )
        )
    elif cutoff > as_of:
        attention.append(
            AccountWorkspaceAttention(
                "source_period_extends_after_as_of",
                "Captured source cutoff includes saved dates after the inspection cutoff",
            )
        )
    tangible = account.product_type == "tangible_asset"
    extra = {}
    reconstruction = None
    if not tangible:
        reconstruction = _daily_balance_model(
            store, account, scope, sections, values, as_of, opening_status, opening, pending=pending
        ).reconstruction
        from parsetrail.core.account_closure import attention as closure_attention
        from parsetrail.core.account_closure import current_record, unknown_date_notice

        closure = current_record(store, account.id, as_of=as_of)
        unknown_closure_date = unknown_date_notice(store, account.id, as_of)
        closure_notes = closure_attention(store, account.id, closure, as_of=as_of) + unknown_closure_date
        if unknown_closure_date:
            state = "unknown"
        attention.extend(
            AccountWorkspaceAttention("account_closure", note, AccountWorkspaceReference("account_closure", account.id))
            for note in closure_notes
        )
        extra.update(closure=closure, closure_attention=closure_notes)
    if tangible:
        facts = _tangible_facts(store, account, scope, as_of)
        # Tangible observations use the existing deterministic (date, revision)
        # selection. Independent same-date entries are not a new conflict policy.
        entered = max(
            (p for p in facts["observed"] if p.date <= as_of),
            key=lambda p: (p.date, p.references[0].value_id),
            default=None,
        )
        latest_observed, observed_status = ((entered,), "known") if entered is not None else ((), "missing")
        extra = {
            key: facts[key]
            for key in (
                "ownership_start",
                "ownership_end",
                "recorded_cost_minor",
                "cost_qualification",
                "estimated_value_minor",
                "acquisition_dates",
            )
        }
        attention = [item for item in attention if item.reference is None or item.reference.route != "opening"]
        attention = [item for item in attention if item.code != "no_statement_coverage"]
        if facts["ownership_end"] is not None and as_of >= facts["ownership_end"]:
            state = "ended"
            attention.append(
                AccountWorkspaceAttention("ownership_ended", "Ownership ended; no current holding estimate")
            )
        elif facts["inactive_gift"]:
            state = "unconfirmed acquisition"
        elif facts["ownership_start"] is not None and as_of < facts["ownership_start"]:
            state = "not yet owned"
        elif facts["ownership_start"] is None:
            state = "ownership start unknown"
        else:
            state = "held from recorded evidence"
        if extra["estimated_value_minor"] is None:
            attention.append(
                AccountWorkspaceAttention(
                    "estimate_unknown",
                    "Holding estimate is unknown at the inspection cutoff",
                    AccountWorkspaceReference("valuation", account.id),
                )
            )
        if facts["valuation_review_required"]:
            attention.append(
                AccountWorkspaceAttention(
                    "valuation_review_required",
                    "A recorded purchase return requires explicit value review; the entered estimate may be stale",
                    AccountWorkspaceReference("valuation", account.id),
                )
            )
        attention.append(
            AccountWorkspaceAttention(
                "acquisition_basis",
                "Ownership start follows recorded acquisition evidence; actual purchase dates may be unknown",
            )
        )
    institution = (
        store.connection.execute("SELECT name FROM Institutions WHERE key=?", (account.institution_key,)).fetchone()
        if account.institution_key
        else None
    )
    return AccountOverviewSnapshot(
        account,
        account.id,
        members,
        as_of,
        store.profile_revision(),
        "USD",
        account.tracking_scope,
        ("overview", "activity", "valuation", "asset_event", "account_edit")
        if tangible
        else ("overview", "activity", "documents", "opening", "dated_value", "account_edit"),
        latest_observed,
        observed_status,
        latest_values,
        value_status,
        recorded,
        recorded if opening_status == "valid" else None,
        opening_status,
        date.fromisoformat(opening[2]) if opening and opening[2] else None,
        pending,
        date.fromisoformat(latest_activity) if latest_activity else None,
        cutoff,
        state,
        coverage,
        tuple(attention),
        institution_name=institution[0] if institution else None,
        reconstruction=reconstruction,
        **extra,
    )


def _tangible_inventory(store, scope):
    points = tuple(
        store.connection.execute(
            "SELECT v.revision_id,a.key,v.value_date,v.amount_minor,v.annual_rate_basis_points,v.reason,v.created_at "
            "FROM TangibleAssetValues v JOIN Accounts a ON a.id=v.account_id WHERE "
            + _MEMBERS
            + " ORDER BY v.revision_id",
            (scope,),
        )
    )
    actions = tuple(
        store.connection.execute(
            "SELECT t.observation_revision_id,t.prior_revision_id,t.replacement_revision_id,t.action "
            "FROM TangibleAssetValueActions t JOIN TangibleAssetValues v ON v.revision_id=t.observation_revision_id "
            "JOIN Accounts a ON a.id=v.account_id WHERE " + _MEMBERS + " ORDER BY t.action_id",
            (scope,),
        )
    )
    roots = {point[0]: point[0] for point in points}
    heads, replacements = {}, set()
    for root, _prior, replacement, action in actions:
        heads[root] = replacement
        if action == "correct":
            roots[replacement] = root
            replacements.add(replacement)
    heads = {root: heads.get(root, root) for root in roots if root not in replacements}
    events = tuple(
        store.connection.execute(
            "SELECT r.event_id,r.revision_id,r.kind,r.name,r.event_date,r.reason,r.status,r.created_at,"
            "r.gift_value_revision_id,a.key,p.effective_date,"
            "NOT EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=r.revision_id) "
            "FROM AssetEventAssets p JOIN Accounts a ON a.id=p.account_id "
            "JOIN AssetEventRevisions r ON r.revision_id=p.revision_id WHERE " + _MEMBERS + " ORDER BY r.revision_id",
            (scope,),
        )
    )
    gift_roots = {roots.get(row[8], row[8]) for row in events if row[8] is not None}
    active_gifts = {
        roots.get(row[8], row[8]) for row in events if row[8] is not None and row[11] and row[6] == "active"
    }
    excluded = gift_roots - active_gifts
    acquisitions = tuple(
        store.connection.execute(
            "SELECT q.key,j.key,a.key,e.posting_date,p.amount_minor,q.kind,q.cost_qualification,c.active,"
            "CASE WHEN o.row_id IS NULL THEN NULL ELSE " + REFERENCE_SQL + " END,lower(hex(s.sha256)),j.created_at "
            "FROM AssetAcquisitions q JOIN Accounts a ON a.id=q.asset_account_id "
            "JOIN JournalEntries j ON j.entry_id=q.entry_id JOIN JournalEntryFacts e ON e.entry_id=j.entry_id "
            "JOIN JournalPostings p ON p.entry_id=j.entry_id AND p.account_id=a.id "
            "JOIN CurrentJournalEntries c ON c.entry_id=j.entry_id "
            "LEFT JOIN SourceObservations o ON o.row_id=q.source_row_id "
            "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id LEFT JOIN SourceExtractions x ON x.id=o.extraction_id "
            "LEFT JOIN Sources s ON s.id=x.source_id WHERE " + _MEMBERS + " ORDER BY q.id",
            (scope,),
        )
    )
    return points, roots, heads, excluded, events, acquisitions


def _tangible_facts(store, _account, scope, as_of):
    from decimal import DecimalException

    from parsetrail.core.origination import project_tangible_value

    points, roots, heads, excluded, events, acquisitions = _tangible_inventory(store, scope)
    active = set(heads.values()) - {None}
    eligible = tuple(point for point in points if point[0] in active and roots[point[0]] not in excluded)
    current_events = tuple(row for row in events if row[11] and row[6] == "active")
    acquisition_dates = tuple(
        sorted({date.fromisoformat(row[3]) for row in acquisitions if row[7] and row[5] != "return"})
    )
    starts = [date.fromisoformat(row[10]) for row in current_events if row[2] == "gift"]
    # Matches ownership_index: active acquisition accounting dates establish the
    # beginning, without treating those dates as a claimed actual purchase date.
    starts += [date.fromisoformat(row[3]) for row in acquisitions if row[7]]
    ends = [date.fromisoformat(row[10]) for row in current_events if row[2] != "gift"]
    start, end = min(starts, default=None), min(ends, default=None)
    inactive_gift = any(row[2] == "gift" for row in events) and start is None
    allowed = not inactive_gift and (start is None or as_of >= start) and (end is None or as_of < end)
    observed = tuple(
        AccountWorkspacePoint(
            "valuation:" + str(point[0]),
            date.fromisoformat(point[2]),
            point[3],
            "tangible_observed",
            "Entered valuation: " + point[5],
            references=(AccountWorkspaceReference("valuation", point[1], value_id=point[0]),),
            annual_rate_basis_points=point[4],
        )
        for point in eligible
    )
    current = max(
        (point for point in eligible if date.fromisoformat(point[2]) <= as_of), key=lambda p: (p[2], p[0]), default=None
    )
    estimate = None
    if current is not None and allowed:
        try:
            estimate = project_tangible_value(current[3], current[4], date.fromisoformat(current[2]), as_of)
        except (DecimalException, OverflowError):
            pass
    eligible_costs = tuple(row for row in acquisitions if row[7] and date.fromisoformat(row[3]) <= as_of)
    cost = sum(row[4] for row in eligible_costs)
    qualification = (
        "No recorded purchase cost through cutoff; unknown actual acquisition"
        if not eligible_costs
        else (
            "Recorded purchase costs; completeness not established"
            if any(row[6] != "complete" for row in eligible_costs)
            else "Complete recorded purchase costs"
        )
    )
    returns = tuple(
        store.connection.execute(
            "SELECT e.posting_date,e.sequence FROM AssetAcquisitions q JOIN Accounts a ON a.id=q.asset_account_id "
            "JOIN CurrentJournalEntries c ON c.entry_id=q.entry_id AND c.active=1 "
            "JOIN JournalEntryFacts e ON e.entry_id=q.entry_id WHERE "
            + _MEMBERS
            + " AND q.kind='return' AND e.posting_date<=?",
            (scope, as_of.isoformat()),
        )
    )
    acknowledged = (
        store.connection.execute(
            "SELECT MAX(f.sequence) FROM AssetValueAcknowledgements k "
            "JOIN JournalEntryFacts f ON f.entry_id=k.through_return_entry_id WHERE k.value_revision_id=?",
            (current[0] if current else None,),
        ).fetchone()[0]
        or 0
    )
    review_required = any(current is None or day > current[2] or acknowledged < sequence for day, sequence in returns)
    return {
        "observed": observed,
        "points": points,
        "roots": roots,
        "heads": heads,
        "excluded": excluded,
        "events": events,
        "acquisitions": acquisitions,
        "eligible": eligible,
        "ownership_start": start,
        "ownership_end": end,
        "recorded_cost_minor": cost if eligible_costs else None,
        "cost_qualification": qualification,
        "estimated_value_minor": estimate,
        "acquisition_dates": acquisition_dates,
        "inactive_gift": inactive_gift,
        "valuation_review_required": review_required,
    }


def _series(series_id, label, points, budget, qualification=""):
    """Exact extents precede reduction; never discard a mandatory point silently."""
    points = tuple(sorted(points, key=lambda p: (p.date, p.point_id)))
    amounts = tuple(point.debit_minor for point in points if point.debit_minor is not None)
    mandatory = {index for index, point in enumerate(points) if point.mandatory}
    if points:
        mandatory.update((0, len(points) - 1))
    if amounts:
        mandatory.update(
            (
                min(
                    range(len(points)),
                    key=lambda i: points[i].debit_minor if points[i].debit_minor is not None else max(amounts) + 1,
                ),
                max(
                    range(len(points)),
                    key=lambda i: points[i].debit_minor if points[i].debit_minor is not None else min(amounts) - 1,
                ),
            )
        )
    limited = len(mandatory) > budget
    if len(points) <= budget:
        selected = points
    elif limited:
        # Explicit refusal of the plotted scope; the paged Activity retains all
        # mandatory observation/event rows. Empty is safer than a misleading line.
        selected = ()
        qualification += "; mandatory events exceed point budget; narrow the range or use paged Activity"
    else:
        remaining = [i for i in range(len(points)) if i not in mandatory]
        slots = budget - len(mandatory)
        picks = {remaining[(i * len(remaining)) // slots] for i in range(slots)} if slots else set()
        selected = tuple(point for i, point in enumerate(points) if i in mandatory or i in picks)
    return AccountWorkspaceSeries(
        series_id,
        label,
        selected,
        len(points),
        min(amounts, default=None),
        max(amounts, default=None),
        len(selected) != len(points),
        limited,
        qualification.strip("; "),
    )


def history(store, account_id, *, start, end, as_of=None, point_budget=1000, cancelled=None):
    _day(start)
    _day(end)
    as_of = _day(date.today() if as_of is None else as_of)
    if start >= end or type(point_budget) is not int or not 16 <= point_budget <= 10000:
        raise _error("account_workspace_range_invalid")
    _cancel(cancelled)
    account, members, scope = _scope(store, account_id)
    sections = _sections(store, scope)
    upper = min(end, as_of + timedelta(days=1)) if as_of < date.max else end
    intervals = []
    values, lifecycle = _value_rows(store, scope), _lifecycle_rows(store, scope)
    series = []
    reconstruction = None
    qualifications = [
        "Current corrections restate accounting-date history; this is not knowledge-at-the-time history",
        "Statement endpoints and reviewed books do not establish complete history",
    ]
    if account.product_type == "tangible_asset":
        facts = _tangible_facts(store, account, scope, as_of)
        observed = tuple(p for p in facts["observed"] if start <= p.date < upper)
        series.append(_series("tangible_observed", "Entered valuation observations", observed, point_budget))
        audit = []
        active = set(facts["heads"].values())
        for point in facts["points"]:
            day = date.fromisoformat(point[2])
            if not start <= day < upper or (point[0] in active and facts["roots"][point[0]] not in facts["excluded"]):
                continue
            status = (
                "excluded"
                if facts["roots"][point[0]] in facts["excluded"]
                else "withdrawn"
                if facts["heads"].get(facts["roots"][point[0]]) is None
                else "corrected"
            )
            audit.append(
                AccountWorkspacePoint(
                    "valuation-audit:" + str(point[0]),
                    day,
                    point[3],
                    "tangible_audit",
                    "Historical valuation; excluded from active estimate",
                    status,
                    references=(AccountWorkspaceReference("valuation", point[1], value_id=point[0]),),
                )
            )
        series.append(
            _series("tangible_audit", "Valuation audit history (excluded from active curve)", audit, point_budget)
        )
        ownership, endings = [], []
        ending_labels = {
            "sale": "Sold",
            "theft": "Theft",
            "total_loss": "Total loss",
            "gift_given": "Gift given",
            "retirement": "Retired",
        }
        for event in facts["events"]:
            day = date.fromisoformat(event[10])
            if event[11] and event[6] == "active" and start <= day < upper:
                ownership.append(
                    AccountWorkspacePoint(
                        "event:" + str(event[1]),
                        day,
                        None,
                        "ownership",
                        event[2] + ": " + event[3],
                        "event",
                        references=(AccountWorkspaceReference("asset_event", event[9], event_id=str(event[0])),),
                    )
                )
                if event[2] in ending_labels:
                    endings.append(
                        AccountWorkspacePoint(
                            "asset-ending:" + str(event[1]) + ":" + event[9],
                            day,
                            None,
                            "account_ending",
                            ending_labels[event[2]],
                            "known",
                            references=(AccountWorkspaceReference("asset_event", event[9], event_id=str(event[0])),),
                        )
                    )
        series.insert(0, _series("account_ending", "Account endings", endings, point_budget))
        series.append(_series("ownership", "Ownership events", ownership, point_budget))
        intervals.extend(_tangible_chart_intervals(facts, start, upper, as_of))
        projections = _projection_points(facts, start, upper, cancelled, point_budget)
        series.append(
            _series(
                "tangible_estimated",
                "Annual-rate estimates",
                projections,
                point_budget,
                "Existing Decimal annual rate; 365.2425 days/year; rounded to cents; ownership end exclusive",
            )
        )
        qualifications.append(facts["cost_qualification"])
        if facts["valuation_review_required"]:
            qualifications.append(
                "A recorded purchase return requires explicit value review; the entered estimate may be stale"
            )
    else:
        series.append(
            _series(
                "account_ending",
                "Account endings",
                _financial_ending_points(lifecycle, start, upper, account.tracking_scope),
                point_budget,
                "Closed status does not establish zero balance, settlement or complete history; "
                "unknown actual dates mark reported status only",
            )
        )
        intervals.extend(_chart_source_coverage(store, scope, sections, start, upper))
        observed, unsupported = _all_observed(store, account, scope, sections)
        series.append(
            _series(
                "source_observed",
                "Imported statement observations",
                (p for p in observed if start <= p.date < upper),
                point_budget,
            )
        )
        series.append(
            _series(
                "reviewed_value",
                "Reviewed dated values (separate from books)",
                (p for p in _reviewed_points(values) if start <= p.date < upper),
                point_budget,
            )
        )
        if unsupported:
            qualifications.append("Unsupported or undated statement closing facts remain available in Documents")
        status, opening = _opening(store, account, members, scope, sections, values, lifecycle, as_of)
        prefix = _totals(store, scope, end=start)
        changes = _totals(store, scope, start=start, end=upper, grouped=True) if start < upper else ()
        book = []
        opening_day = date.fromisoformat(opening[2]) if opening and opening[2] else None
        if status == "valid" and opening_day is not None:
            event_refs = {}
            for raw_day, owner, key in store.connection.execute(
                "SELECT DISTINCT e.posting_date,a.key,j.key"
                + _JOURNAL_FROM
                + " WHERE "
                + _MEMBERS
                + " AND e.reviewed=1 AND e.posting_date>=? AND e.posting_date<? ORDER BY e.posting_date,j.key",
                (scope, start.isoformat(), upper.isoformat()),
            ):
                event_refs.setdefault(date.fromisoformat(raw_day), []).append(
                    AccountWorkspaceReference("review", owner, entry_key=key)
                )
            segment = "book:" + str(opening[0]) + ":" + opening_day.isoformat()
            if start >= opening_day and start < upper and (not changes or changes[0][0] != start):
                book.append(
                    AccountWorkspacePoint(
                        "book:prefix", start, prefix, "book", "Reviewed opening-based position", segment_id=segment
                    )
                )
            if start <= opening_day < upper and not any(day == opening_day for day, _ in changes):
                book.append(
                    AccountWorkspacePoint(
                        "book:opening",
                        opening_day,
                        opening[1],
                        "book",
                        "Reviewed opening-based position; explicit zero needs no journal",
                        references=(AccountWorkspaceReference("opening", opening[0]),),
                        segment_id=segment,
                    )
                )
            running = prefix
            for day, change in changes:
                _cancel(cancelled)
                running += change
                if day >= opening_day:
                    book.append(
                        AccountWorkspacePoint(
                            "book:" + day.isoformat(),
                            day,
                            running,
                            "book",
                            "Reviewed opening-based position; accounting-date corrections applied",
                            references=tuple(event_refs.get(day, ())),
                            segment_id=segment,
                        )
                    )
            if upper > start and book and book[-1].date < upper - timedelta(days=1):
                book.append(
                    AccountWorkspacePoint(
                        "book:end",
                        upper - timedelta(days=1),
                        running,
                        "book",
                        "Reviewed opening-based position",
                        segment_id=segment,
                    )
                )
        series.append(
            _series(
                "book",
                "Reviewed book position",
                book,
                point_budget,
                "Opening " + status + "; journal movements are not observed statement balances",
            )
        )
        if status != "valid":
            qualifications.append("Reviewed book position unknown: opening " + status)
        _cancel(cancelled)
        daily = _daily_balance_model(
            store, account, scope, sections, values, as_of, status, opening, cancelled=cancelled
        )
        reconstruction = daily.reconstruction
        daily_budget = max(point_budget // 2, point_budget - sum(len(item.points) for item in series))
        series.insert(1, _daily_balance_series(daily, start, upper, daily_budget, cancelled))
        series.insert(2, _daily_reference_update_series(daily, start, upper, point_budget, cancelled))
    # point_budget is for the whole snapshot, not multiplied by series count.
    from dataclasses import replace

    remaining = point_budget
    bounded = []
    for item in series:
        if len(item.points) > remaining:
            reduced = _series(item.series_id, item.label, item.points, remaining, item.qualification)
            item = replace(
                reduced,
                total_count=item.total_count,
                minimum_debit_minor=item.minimum_debit_minor,
                maximum_debit_minor=item.maximum_debit_minor,
            )
        remaining -= len(item.points)
        bounded.append(item)
    series = bounded
    _cancel(cancelled)
    return AccountHistorySnapshot(
        account.id,
        account.name,
        account.kind,
        account.product_type or "",
        "USD",
        account.tracking_scope,
        start,
        end,
        as_of,
        store.profile_revision(),
        tuple(series),
        tuple(intervals),
        sum(s.total_count for s in series),
        sum(len(s.points) for s in series),
        any(s.limited for s in series),
        tuple(qualifications),
        reconstruction,
    )


def _projection_points(facts, start, end, cancelled, point_budget):
    from decimal import DecimalException

    from parsetrail.core.origination import project_tangible_value

    # Same-date observation selection is (value_date, revision_id), while all
    # eligible observations remain dots. Each later selected head starts a segment.
    selected = {}
    for point in facts["eligible"]:
        day = date.fromisoformat(point[2])
        if day not in selected or point[0] > selected[day][0]:
            selected[day] = point
    days = sorted(selected)
    result = []
    for i, day in enumerate(days):
        _cancel(cancelled)
        point = selected[day]
        segment_start = max(day, start, facts["ownership_start"] or date.min)
        segment_end = min(end, days[i + 1] if i + 1 < len(days) else end, facts["ownership_end"] or date.max)
        if facts["inactive_gift"] or segment_start >= segment_end:
            continue
        last = segment_end - timedelta(days=1)
        # Regular samples are display-only; exact monotonic-segment
        # endpoints/extents are mandatory and never inferred using float math.
        samples = {segment_start, last}
        mandatory = set(samples)
        regular_count = min(512, point_budget) // max(1, len(days))
        length = (last - segment_start).days
        if point[4] is not None and regular_count:
            samples.update(
                segment_start + timedelta(days=(i * length) // (regular_count + 1)) for i in range(1, regular_count + 1)
            )
        if point[4] is None and day < last:
            samples.add(max(segment_start, day + timedelta(days=1)))
            mandatory.update(samples)
        # A positive-rate segment can exceed the existing projection limit.
        # Preserve its exact last known cent value and first unknown date, not
        # just an earlier regular sample. Projection is monotonic within a segment.
        if point[4] is not None and point[4] > 0:

            def admitted_projection(target, point=point, day=day):
                try:
                    return project_tangible_value(point[3], point[4], day, target)
                except (DecimalException, OverflowError):
                    return None

            if admitted_projection(segment_start) is not None and admitted_projection(last) is None:
                low, high = segment_start.toordinal(), last.toordinal()
                while high - low > 1:
                    _cancel(cancelled)
                    middle = (low + high) // 2
                    if admitted_projection(date.fromordinal(middle)) is None:
                        high = middle
                    else:
                        low = middle
                boundary = {date.fromordinal(low), date.fromordinal(high)}
                samples.update(boundary)
                mandatory.update(boundary)
        for target in sorted(samples):
            _cancel(cancelled)
            try:
                amount = project_tangible_value(point[3], point[4], day, target)
            except (DecimalException, OverflowError):
                amount = None
            result.append(
                AccountWorkspacePoint(
                    f"estimate:{point[0]}:{target.isoformat()}",
                    target,
                    amount,
                    "tangible_estimated",
                    f"Annual-rate estimate from {day.isoformat()}; 365.2425 days/year; cent rounding",
                    "known" if amount is not None else "unknown",
                    references=(AccountWorkspaceReference("valuation", point[1], value_id=point[0]),),
                    annual_rate_basis_points=point[4],
                    segment_id="estimate:" + str(point[0]),
                    mandatory=target in mandatory,
                )
            )
    return tuple(result)


def _activity_queries(scope, tangible):
    queries = []

    def add(query):
        queries.append((query, scope))

    # A fixed scalar projection supports SQL filtering, stable ordering and
    # paging. Full journals and original evidence are only read after handoff.
    # Columns: id,date,kind,description,amount,status,owner,source,row,entry,value,
    # event,recorded_at,nominal_event_date,tracking_scope.
    if not tangible:
        from parsetrail.core.account_structured_activity import activity_query

        add(activity_query())
        add(
            "SELECT 'source:'||o.row_id id,o.observed_date day,'source_activity' kind,"
            "COALESCE(o.description_text,'Description not printed') description,o.amount_minor amount,"
            "CASE WHEN " + _PENDING + " THEN 'pending' ELSE 'reviewed' END status,a.key owner,"
            "lower(hex(s.sha256)) source," + REFERENCE_SQL + " row_ref,NULL entry,NULL value,NULL event,"
            "NULL recorded,NULL nominal,a.tracking_scope scope" + _SOURCE_FROM + " WHERE " + _SOURCE_WHERE
        )
        add(
            "SELECT 'journal:'||j.key||':'||a.key||':'||p.posting_ordinal,e.posting_date,'journal','Posting: '||e.description,p.amount_minor,"
            "CASE WHEN EXISTS(SELECT 1 FROM JournalRetirements t WHERE t.original_id=e.entry_id) THEN 'retired' "
            "WHEN EXISTS(SELECT 1 FROM JournalRetirements t WHERE t.reversal_id=e.entry_id) THEN 'retirement_reversal' "
            "WHEN EXISTS(SELECT 1 FROM JournalCorrections t WHERE t.reversal_id=e.entry_id) THEN 'reversal' "
            "WHEN EXISTS(SELECT 1 FROM JournalCorrections t WHERE t.original_id=e.entry_id) THEN 'superseded' "
            "WHEN EXISTS(SELECT 1 FROM JournalCorrections t WHERE t.replacement_id=e.entry_id) THEN 'replacement' "
            "WHEN e.reviewed=1 THEN 'reviewed' ELSE 'unreviewed' END,a.key,NULL,NULL,j.key,NULL,NULL,j.created_at,NULL,a.tracking_scope"
            + _JOURNAL_FROM
            + " WHERE "
            + _MEMBERS
        )
        add(
            "SELECT 'dated-value:'||v.value_id,v.value_date,'dated_value',v.reference,v.amount_minor,"
            "CASE WHEN EXISTS(SELECT 1 FROM DatedValueWithdrawals w WHERE w.value_id=v.value_id) THEN 'withdrawn' "
            "WHEN EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id) THEN 'superseded' "
            "ELSE 'active' END,a.key,json_extract(v.source_proof,'$.source_sha256'),NULL,NULL,v.value_id,NULL,"
            "v.created_at,NULL,v.tracking_scope FROM AccountDatedValues v JOIN Accounts a ON a.id=v.account_id WHERE "
            + _MEMBERS
        )
        add(
            "SELECT 'lifecycle:'||v.revision_id,CASE WHEN c.date_basis='unknown' THEN NULL ELSE v.effective_date END,"
            "'lifecycle',v.state||CASE WHEN c.date_basis='unknown' THEN ' (date unknown; status reported '||v.effective_date||')' ELSE '' END||': '||v.reason,NULL,"
            "CASE WHEN EXISTS(SELECT 1 FROM AccountLifecycleDecisions n WHERE n.account_id=v.account_id "
            "AND n.revision_id>v.revision_id) THEN 'historical' ELSE 'current' END,a.key,NULL,NULL,NULL,NULL,CAST(c.lifecycle_revision_id AS TEXT),"
            "v.created_at,NULL,a.tracking_scope FROM AccountLifecycleDecisions v JOIN Accounts a ON a.id=v.account_id "
            "LEFT JOIN AccountClosureReviews c ON c.lifecycle_revision_id=v.revision_id WHERE " + _MEMBERS
        )
        add(
            "SELECT 'opening:'||a.key||':'||v.revision_id,v.cutoff_date,'opening',v.reason,v.amount_minor,"
            "CASE WHEN EXISTS(SELECT 1 FROM OpeningDecisionRevisions n WHERE n.account_id=v.account_id "
            "AND n.revision_id>v.revision_id) THEN 'superseded' ELSE v.state END,"
            "a.key,NULL,NULL,j.key,NULL,NULL,v.created_at,NULL,a.tracking_scope FROM "
            "(SELECT 0 revision_id,account_id,cutoff_date,amount_minor,state,reason,entry_id,created_at FROM OpeningDecisions "
            "UNION ALL SELECT revision_id,account_id,cutoff_date,amount_minor,state,reason,entry_id,created_at "
            "FROM OpeningDecisionRevisions) v JOIN Accounts a ON a.id=v.account_id "
            "LEFT JOIN JournalEntries j ON j.entry_id=v.entry_id WHERE " + _MEMBERS
        )
    else:
        add(
            "SELECT 'acquisition:'||q.key,e.posting_date,'acquisition',q.kind||' ('||q.cost_qualification||' cost)',"
            "p.amount_minor,CASE WHEN c.active=1 THEN 'active' ELSE 'retired' END,a.key,lower(hex(s.sha256)),"
            "CASE WHEN o.row_id IS NULL THEN NULL ELSE "
            + REFERENCE_SQL
            + " END,j.key,NULL,NULL,j.created_at,NULL,a.tracking_scope "
            "FROM AssetAcquisitions q JOIN Accounts a ON a.id=q.asset_account_id "
            "JOIN JournalEntries j ON j.entry_id=q.entry_id JOIN JournalEntryFacts e ON e.entry_id=j.entry_id "
            "JOIN JournalPostings p ON p.entry_id=j.entry_id AND p.account_id=a.id "
            "JOIN CurrentJournalEntries c ON c.entry_id=j.entry_id "
            "LEFT JOIN SourceObservations o ON o.row_id=q.source_row_id "
            "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id LEFT JOIN SourceExtractions x ON x.id=o.extraction_id "
            "LEFT JOIN Sources s ON s.id=x.source_id WHERE " + _MEMBERS
        )
        root = (
            "COALESCE((SELECT t.observation_revision_id FROM TangibleAssetValueActions t "
            "WHERE t.replacement_revision_id=v.revision_id AND t.action='correct'),v.revision_id)"
        )
        gift_root = (
            "COALESCE((SELECT t.observation_revision_id FROM TangibleAssetValueActions t "
            "WHERE t.replacement_revision_id=g.gift_value_revision_id AND t.action='correct'),g.gift_value_revision_id)"
        )
        excluded = (
            "EXISTS(SELECT 1 FROM AssetEventRevisions g WHERE " + gift_root + "=" + root + ") "
            "AND NOT EXISTS(SELECT 1 FROM AssetEventRevisions g WHERE g.status='active' AND "
            "NOT EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=g.revision_id) AND "
            + gift_root
            + "="
            + root
            + ")"
        )
        add(
            "SELECT 'valuation:'||v.revision_id,v.value_date,'valuation',v.reason,v.amount_minor,"
            "CASE WHEN " + excluded + " THEN 'excluded' ELSE "
            "COALESCE((SELECT CASE WHEN t.action='withdraw' THEN 'withdrawn' ELSE 'corrected' END "
            "FROM TangibleAssetValueActions t WHERE t.prior_revision_id=v.revision_id),'active') END,"
            "a.key,NULL,NULL,NULL,v.revision_id,NULL,v.created_at,NULL,a.tracking_scope "
            "FROM TangibleAssetValues v JOIN Accounts a ON a.id=v.account_id WHERE " + _MEMBERS
        )
        add(
            "SELECT 'ownership:'||r.revision_id||':'||a.key,p.effective_date,'ownership',r.kind||': '||r.name,NULL,"
            "CASE WHEN EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=r.revision_id) "
            "THEN 'superseded' ELSE r.status END,a.key,NULL,NULL,NULL,NULL,CAST(r.event_id AS TEXT),"
            "r.created_at,r.event_date,a.tracking_scope "
            "FROM AssetEventAssets p JOIN Accounts a ON a.id=p.account_id "
            "JOIN AssetEventRevisions r ON r.revision_id=p.revision_id WHERE " + _MEMBERS
        )
    return queries


def activity_page(
    store, account_id, *, start=None, end=None, as_of=None, offset=0, limit=100, kinds=(), cancelled=None
):
    if start is not None:
        _day(start)
    if end is not None:
        _day(end)
    if as_of is not None:
        _day(as_of)
    allowed = {
        "source_activity",
        "journal",
        "dated_value",
        "lifecycle",
        "opening",
        "acquisition",
        "valuation",
        "ownership",
        "investment_activity",
        "portfolio_observation",
    }
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 500
        or not isinstance(kinds, (tuple, list))
        or any(kind not in allowed for kind in kinds)
        or start is not None
        and end is not None
        and start >= end
    ):
        raise _error("account_workspace_page_invalid")
    _cancel(cancelled)
    account, _members, scope = _scope(store, account_id)
    queries = _activity_queries(scope, account.product_type == "tangible_asset")
    cte = (
        "WITH activity(id,day,kind,description,amount,status,owner,source,row_ref,entry,value,event,recorded,nominal,scope) AS ("
        + " UNION ALL ".join(q for q, _ in queries)
        + ") "
    )
    args = [arg for _q, arg in queries]
    filters = []
    if start is not None:
        filters.append("(day>=? OR day IS NULL)")
        args.append(start.isoformat())
    if end is not None:
        filters.append("(day<? OR day IS NULL)")
        args.append(end.isoformat())
    if as_of is not None:
        filters.append("(day<=? OR day IS NULL)")
        args.append(as_of.isoformat())
    if kinds:
        filters.append("kind IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(kinds))
    where = " WHERE " + " AND ".join(filters) if filters else ""
    total, unknown = store.connection.execute(
        cte + "SELECT COUNT(*),COALESCE(SUM(day IS NULL),0) FROM activity" + where, args
    ).fetchone()
    _cancel(cancelled)
    rows = []
    structured_by_reference = None
    for row in store.connection.execute(
        cte + "SELECT * FROM activity" + where + " ORDER BY day DESC,id ASC LIMIT ? OFFSET ?", (*args, limit, offset)
    ):
        (
            identity,
            day,
            kind,
            description,
            amount,
            status,
            owner,
            source,
            source_row,
            entry,
            value,
            event,
            recorded,
            nominal,
            tracking_scope,
        ) = row
        references = []
        details = ()
        if kind in {"investment_activity", "portfolio_observation"}:
            if structured_by_reference is None:
                from parsetrail.core.account_structured_activity import records as structured_records

                structured_by_reference = {r.reference: r for r in structured_records(store, scope)}
            record = structured_by_reference[source_row]
            description, details = record.description, record.details
            amount = record.portfolio_minor
            if amount is not None:
                day = record.portfolio_date.isoformat()
                status = "Observed portfolio total; not a posting"
            references.append(
                AccountWorkspaceReference(
                    "original",
                    owner,
                    source,
                    structured_node_reference=record.original_node_reference,
                )
            )
            source = None
        if source:
            references.append(AccountWorkspaceReference("original", owner, source, source_row, entry))
        if kind == "source_activity":
            references.append(AccountWorkspaceReference("review", owner, source, source_row, entry))
        elif kind in {"dated_value", "opening", "lifecycle", "valuation", "ownership"}:
            route = {"ownership": "asset_event", "lifecycle": "account_edit"}.get(kind, kind)
            if kind == "lifecycle" and event is not None:
                route = "account_closure"
            references.append(AccountWorkspaceReference(route, owner, source, source_row, entry, value, event))
        elif kind in {"journal", "acquisition"}:
            references.append(AccountWorkspaceReference("review", owner, source, source_row, entry))
        rows.append(
            AccountActivityRow(
                identity,
                date.fromisoformat(day) if day else None,
                kind,
                description,
                amount,
                status,
                tuple(references),
                recorded,
                date.fromisoformat(nominal) if nominal else None,
                tracking_scope,
                details,
            )
        )
    _cancel(cancelled)
    return AccountActivityPage(
        account.id,
        store.profile_revision(),
        tuple(rows),
        total,
        offset,
        limit,
        offset + len(rows) if offset + len(rows) < total else None,
        unknown,
        ("Undated rows remain visible through date filters",) if unknown else (),
    )
