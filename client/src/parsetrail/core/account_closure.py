"""Explicit account closure review over admitted SQL facts, never posting money."""

import json
from dataclasses import asdict, replace
from datetime import date
from hashlib import sha256

from parsetrail.core.account_closure_types import (
    ClosureEvidence,
    ClosurePreview,
    ClosureRecord,
    ClosureRequest,
    ClosureSearchResult,
    ClosureSnapshot,
)
from parsetrail.core.candidate_comparison import comparison_costs
from parsetrail.core.storage_ids import archive_ids, digest_bytes, entity_ids

MAX_SEARCH_ROWS = 20_000
MAX_LINKS = 200
SORT_ORDERS = frozenset({"suggested", "closest_date", "closest_amount"})
ZERO_REFERENCE = "User-inferred zero remaining at account closure"


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _digest(*values):
    return sha256(json.dumps(values, default=str, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _checkpoint(cancelled):
    if cancelled is not None and cancelled():
        raise _error("account_closure_cancelled")


def _account(store, account_id):
    from parsetrail.core.account_workspace import _scope

    account, members, scope = _scope(store, account_id)
    if account.product_type == "tangible_asset":
        raise _error("account_closure_tangible_unavailable")
    return account, members, scope


def _basis(store, account_id):
    return _digest("account-closure-1", store.profile_identity(), store.profile_revision(), account_id)


def _request_digest(request, basis, status_as_of=None):
    if request.date_basis == "unknown":
        return _digest(asdict(request), basis, "closed_status_as_of", status_as_of)
    return _digest(asdict(request), basis)


def _status_day():
    return date.today()


def _source_state(store, account, scope):
    from parsetrail.core.account_source_balances import source_daily_model
    from parsetrail.core.account_structured_activity import records as structured_records
    from parsetrail.core.account_workspace import _SOURCE_FROM, _SOURCE_WHERE, _all_observed, _sections, _value_rows

    sections = _sections(store, scope)
    activity = store.connection.execute(
        "SELECT MAX(CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date "
        "WHEN o.transaction_date_provenance IN ('observed','derived') THEN o.transaction_date_iso END)"
        + _SOURCE_FROM
        + " WHERE "
        + _SOURCE_WHERE,
        (scope,),
    ).fetchone()[0]
    days = [date.fromisoformat(row[5]) for row in sections if row[5] and row[7] in {"observed", "derived"}]
    days.extend(r.date for r in structured_records(store, scope) if r.date is not None)
    if activity:
        days.append(date.fromisoformat(activity))
    last = max(days, default=None)
    closure_values = {
        row[0]
        for row in store.connection.execute(
            "SELECT terminal_value_id FROM AccountClosureReviews WHERE terminal_value_id IS NOT NULL"
        )
    }
    independent_values = tuple(
        row
        for row in _value_rows(store, scope)
        if row[0] not in closure_values and row[10] == "active" and date.fromisoformat(row[2]) <= date.today()
    )
    balance_days = [date.fromisoformat(row[2]) for row in independent_values]
    if last is not None:
        balance_days.append(last)
    if not balance_days:
        return None, None, None, None, sections
    balance_cutoff = max(balance_days)
    model = source_daily_model(
        store,
        account,
        scope,
        sections,
        independent_values,
        balance_cutoff,
        "missing",
        None,
        0,
        None,
        include_closures=False,
    )
    observed, _ = _all_observed(store, account, scope, sections)
    references = model.reconstruction.anchor_points
    latest_reference = max(references or observed, key=lambda point: point.date, default=None)
    reference = latest_reference.references[0] if latest_reference and latest_reference.references else None
    amount = model.reconstruction.debit_minor
    return last, balance_cutoff if amount is not None else None, amount, reference, sections


def _evidence_rows(store, identifiers=None, *, current=True, account_id=None, start=None, end=None, description=""):
    """One projected query; no per-row ownership, source or journal reconstruction."""
    from parsetrail.core import account_consolidation as consolidation
    from parsetrail.core.account_workspace import _SOURCE_FROM
    from parsetrail.core.financial_bindings import REFERENCE_SQL
    from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS, CARD_STATEMENT_PARSERS
    from parsetrail.core.source_values import SOURCE_VALUE_RULES

    identity = consolidation.identity_map(store)
    accounts = {a.id: a for a in store.active_financial_accounts() if a.product_type != "tangible_asset"}
    supported = BANK_CASH_STATEMENT_PARSERS | CARD_STATEMENT_PARSERS | {"pdf_yamahafin_202306", "hsa_cash_line_pilot"}
    rules = tuple(
        (parser, rule.financial_kind, rule.tracking_scope)
        for parser, rule in SOURCE_VALUE_RULES.items()
        if parser in supported
    )
    from_sql = _SOURCE_FROM
    if not current:
        from_sql = from_sql.replace("JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id ", "")
    day = (
        "CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date "
        "WHEN o.transaction_date_provenance IN ('observed','derived') THEN o.transaction_date_iso END"
    )
    provenance = (
        "CASE WHEN o.date_provenance IN ('observed','derived') THEN o.date_provenance "
        "ELSE o.transaction_date_provenance END"
    )
    clauses = [
        "o.row_role='activity'",
        "o.amount_provenance IN ('observed','derived')",
        "o.amount_minor<>0",
        "a.role='financial'",
        "a.currency='USD'",
        "a.product_type IS NOT 'tangible_asset'",
        day + " IS NOT NULL",
        "(z.balance_scope IS NULL OR z.balance_scope=a.tracking_scope)",
    ]
    args = []
    if current:
        clauses.append(
            "(EXISTS(SELECT 1 FROM json_each(?) p WHERE x.parser_id=json_extract(p.value,'$[0]') "
            "AND a.kind=json_extract(p.value,'$[1]') AND a.tracking_scope=json_extract(p.value,'$[2]') "
            "AND a.tracking_scope IN ('account_total','cash_component')) OR "
            "(sf.kind='activity_export' AND a.kind='asset' AND a.tracking_scope='account_total' "
            "AND o.date_role='posting_date' AND NOT EXISTS(SELECT 1 FROM SourceObservationComponents c WHERE c.row_id=o.row_id)))"
        )
        args.append(json.dumps(rules))
    if identifiers is not None:
        clauses.append(REFERENCE_SQL + " IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(identifiers))
    if account_id is not None:
        clauses.append("a.key NOT IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(store.account_members(account_id)))
    if start is not None:
        clauses.append(day + ">=?")
        args.append(start.isoformat())
    if end is not None:
        clauses.append(day + "<=?")
        args.append(end.isoformat())
    if description.strip():
        store.connection.create_function(
            "parsetrail_closure_casefold", 1, lambda text: (text or "").casefold(), deterministic=True
        )
        clauses.append("instr(parsetrail_closure_casefold(o.description_text),?)>0")
        args.append(description.strip().casefold())
    query = (
        "SELECT "
        + REFERENCE_SQL
        + ",lower(hex(s.sha256)),a.key,"
        + day
        + ","
        + provenance
        + ",o.amount_minor,o.description_text,o.row_id"
        + from_sql
        + "JOIN SourceFacts sf ON sf.extraction_id=x.id JOIN SourceSections z ON z.section_id=o.section_id WHERE "
        + " AND ".join(clauses)
        + " ORDER BY o.row_id LIMIT ?"
    )
    rows, storage_ids = [], {}
    for key, source, owner, raw_day, prov, amount, text, storage_id in store.connection.execute(
        query, (*args, MAX_SEARCH_ROWS + 1)
    ):
        canonical = identity.get(owner, owner)
        account = accounts.get(canonical)
        if account is None:
            continue
        rows.append(
            ClosureEvidence(key, source, canonical, account.name, date.fromisoformat(raw_day), prov, amount, text or "")
        )
        storage_ids[key] = storage_id
    return tuple(rows), storage_ids


def records(store, account_id=None):
    """Stored closure facts remain distinct from current lifecycle and source state."""
    clause, args = ("", ()) if account_id is None else (" WHERE a.key=?", (account_id,))
    rows = tuple(
        store.connection.execute(
            "SELECT l.revision_id,a.key,l.effective_date,c.date_basis,c.balance_choice,l.reason,c.terminal_value_id,"
            "c.last_evidence_date,c.balance_date,c.balance_minor,c.tracking_scope,lower(hex(l.record_sha256)),"
            "lower(hex(c.request_sha256)),lower(hex(c.record_sha256)),c.baseline_source_id,l.state "
            "FROM AccountClosureReviews c JOIN AccountLifecycleDecisions l ON l.revision_id=c.lifecycle_revision_id "
            "JOIN Accounts a ON a.id=l.account_id" + clause + " ORDER BY l.revision_id DESC",
            args,
        )
    )
    if not rows:
        return ()
    from parsetrail.core.financial_bindings import REFERENCE_SQL

    links = tuple(
        store.connection.execute(
            "SELECT e.lifecycle_revision_id," + REFERENCE_SQL + ",lower(hex(s.sha256)),a.key,a.name,"
            "CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date ELSE o.transaction_date_iso END,"
            "CASE WHEN o.date_provenance IN ('observed','derived') THEN o.date_provenance ELSE o.transaction_date_provenance END,"
            "o.amount_minor,o.description_text FROM AccountClosureEvidence e JOIN SourceObservations o ON o.row_id=e.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN Accounts a ON a.id=e.account_id "
            "WHERE e.lifecycle_revision_id IN (SELECT value FROM json_each(?)) ORDER BY e.row_id",
            (json.dumps(tuple(row[0] for row in rows)),),
        )
    )
    grouped = {}
    for revision, key, source, owner, name, day, provenance, amount, description in links:
        grouped.setdefault(revision, []).append(
            ClosureEvidence(key, source, owner, name, date.fromisoformat(day), provenance, amount, description or "")
        )
    value_ids = tuple(row[6] for row in rows if row[6] is not None)
    value_facts = {
        row[0]: row[1:]
        for row in store.connection.execute(
            "SELECT v.value_id,a.key,v.value_date,v.amount_minor,v.tracking_scope,v.reference,"
            "NOT EXISTS(SELECT 1 FROM DatedValueWithdrawals w WHERE w.value_id=v.value_id) "
            "AND NOT EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id) "
            "FROM AccountDatedValues v JOIN Accounts a ON a.id=v.account_id "
            "WHERE v.value_id IN (SELECT value FROM json_each(?))",
            (json.dumps(value_ids),),
        )
    }
    from parsetrail.core.account_closure_zero import facts as zero_facts
    from parsetrail.core.account_closure_zero import read as read_zero_references

    zero_references = read_zero_references(store, tuple(row[0] for row in rows))
    result = []
    for row in rows:
        selected = tuple(sorted(grouped.get(row[0], ()), key=lambda item: item.row_id))
        proof = (*row[:13], row[14], tuple((item.row_id, item.account_id) for item in selected))
        zero, active = zero_references.get(row[0], (None, True))
        if row[4] == "observed_zero":
            if (
                zero is None
                or row[6] is not None
                or row[9] != 0
                or row[8] != zero.date.isoformat()
                or row[10] != zero.tracking_scope
            ):
                raise _error("account_closure_zero_history_integrity")
            if row[3] == "unknown" and zero.date > date.fromisoformat(row[2]):
                raise _error("account_closure_zero_history_integrity")
            proof = (*proof, zero_facts(zero))
        elif zero is not None or row[3] == "unknown":
            raise _error("account_closure_zero_history_integrity")
        if row[15] != "closed" or row[13] != _digest(*proof):
            raise _error("account_closure_history_integrity")
        if row[6] is not None:
            value = value_facts.get(row[6])
            if value is None or value[:5] != (row[1], row[2], 0, row[10], ZERO_REFERENCE):
                raise _error("account_closure_history_integrity")
        result.append(
            ClosureRecord(
                row[0],
                row[1],
                None if row[3] == "unknown" else date.fromisoformat(row[2]),
                row[3],
                row[4],
                row[5],
                selected,
                row[6],
                date.fromisoformat(row[7]) if row[7] else None,
                date.fromisoformat(row[8]) if row[8] else None,
                row[9],
                row[10],
                row[11],
                row[12],
                bool(value_facts[row[6]][5]) if row[6] is not None else active,
                status_as_of=date.fromisoformat(row[2]),
                zero_reference=zero,
            )
        )
    return tuple(result)


def current_record(store, account_id, *, as_of=None):
    as_of = as_of or date.today()
    lifecycle = store._account_lifecycle_at(account_id, as_of)
    if lifecycle is None or lifecycle.state != "closed":
        return None
    return next((item for item in records(store, account_id) if item.revision_id == lifecycle.revision_id), None)


def unknown_date_notice(store, account_id, as_of):
    """A reported closed status must not imply a known historical closing date."""
    phases = store._account_lifecycle_phases(account_id)
    reviewed = {item.revision_id: item for item in records(store, account_id)}
    for index, phase in enumerate(phases):
        record = reviewed.get(phase.revision_id)
        lower = phases[index - 1].effective_date if index else date.min
        if record and record.effective_date is None and lower <= as_of < record.status_as_of:
            return (
                f"Actual closure date is unknown; closed status was reported on {record.status_as_of}. No historical closure date is assumed.",
            )
    return ()


def attention(store, account_id, record, *, as_of=None):
    if record is None:
        return ()
    as_of = as_of or date.today()
    from parsetrail.core.account_structured_activity import records as structured_records
    from parsetrail.core.account_workspace import _SOURCE_FROM, _SOURCE_WHERE, _all_observed, _sections

    scope = json.dumps(store.account_members(account_id))
    boundary = record.zero_reference.date if record.zero_reference else record.effective_date
    source_day = (
        "CASE WHEN o.date_provenance IN ('observed','derived') THEN o.observed_date "
        "WHEN o.transaction_date_provenance IN ('observed','derived') THEN o.transaction_date_iso END"
    )
    later = store.connection.execute(
        "SELECT 1"
        + _SOURCE_FROM
        + " WHERE "
        + _SOURCE_WHERE
        + "AND o.amount_minor<>0 AND o.amount_provenance IN ('observed','derived') "
        "AND " + source_day + ">? AND " + source_day + "<=? LIMIT 1",
        (scope, boundary.isoformat(), as_of.isoformat()),
    ).fetchone()
    account = store._financial_account_index()[account_id]
    observed, _ = _all_observed(store, account, scope, _sections(store, scope))
    later_structured = any(
        r.fact_kind in {"security_activity", "monetary_activity", "account_value_movement"}
        and r.date is not None
        and boundary < r.date <= as_of
        for r in structured_records(store, scope)
    )
    notes = []
    if record.zero_reference is not None and record.zero_reference.date > as_of:
        notes.append(
            "The retained zero observation is later than this inspection date; no earlier zero balance is asserted."
        )
    if (
        later
        or later_structured
        or any(p.date > boundary and p.date <= as_of and p.debit_minor not in (None, 0) for p in observed)
    ):
        notes.append(
            "Later source evidence conflicts with this closure. Review the inferred closure; it has not been changed automatically."
        )
    if record.balance_choice == "zero" and not record.terminal_value_active:
        notes.append(
            "The closure's zero-balance assertion was corrected or withdrawn separately. Review closure before relying on its terminal balance."
        )
    if record.balance_choice == "observed_zero" and not record.terminal_value_active:
        notes.append(
            "The retained zero observation was superseded, withdrawn or rebound. Review closure before relying on it."
        )
    independent_later = store.connection.execute(
        "SELECT 1 FROM AccountDatedValues v JOIN Accounts a ON a.id=v.account_id "
        "WHERE a.key IN (SELECT value FROM json_each(?)) AND v.value_date>=? AND v.value_date<=? "
        "AND v.amount_minor<>0 AND NOT EXISTS(SELECT 1 FROM AccountClosureReviews c WHERE c.terminal_value_id=v.value_id) "
        "AND NOT EXISTS(SELECT 1 FROM DatedValueWithdrawals w WHERE w.value_id=v.value_id) "
        "AND NOT EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id) LIMIT 1",
        (scope, boundary.isoformat(), as_of.isoformat()),
    ).fetchone()
    if independent_later:
        notes.append(
            "An independent dated value on or after closure conflicts with its terminal balance. Review the account closure."
        )
    if record.evidence:
        linked, _ = _evidence_rows(store, tuple(item.row_id for item in record.evidence), account_id=account_id)
        current = {item.row_id: item.account_id for item in linked}
        from parsetrail.core.account_consolidation import identity_map

        identities = identity_map(store)
        if any(
            current.get(item.row_id) != identities.get(item.account_id, item.account_id) for item in record.evidence
        ):
            notes.append(
                "Linked closure evidence was superseded, rebound or is no longer in an eligible source scope. Review the retained closure decision."
            )
    if record.balance_choice == "unknown":
        notes.append("Remaining balance at closure is unknown; closing the account does not settle the reviewed books.")
    return tuple(notes)


def snapshot(store, account_id):
    from parsetrail.core.account_workspace import _lifecycle_rows, _opening, _totals, _value_rows

    account, members, scope = _account(store, account_id)
    last, balance_day, balance, reference, sections = _source_state(store, account, scope)
    history = records(store, account.id)
    lifecycle_history = store._read_account_lifecycle(account.id)
    lifecycle = lifecycle_history[0] if lifecycle_history else None
    current = next(
        (
            item
            for item in history
            if lifecycle and item.revision_id == lifecycle.revision_id and lifecycle.state == "closed"
        ),
        None,
    )
    status, _opening_row = _opening(
        store, account, members, scope, sections, _value_rows(store, scope), _lifecycle_rows(store, scope), date.today()
    )
    recorded = _totals(store, scope)
    from parsetrail.core.account_closure_zero import eligible

    zero_reference = eligible(store, account, scope, balance_day, balance)
    if zero_reference is not None:
        # An independent zero predating later actual movements is not a final
        # zero observation, even if later source arithmetic happens to net to0.
        candidate = ClosureRecord(
            0,
            account.id,
            zero_reference.date,
            "known",
            "observed_zero",
            "",
            (),
            None,
            last,
            balance_day,
            0,
            account.tracking_scope,
            "",
            "",
            zero_reference=zero_reference,
        )
        if attention(store, account.id, candidate):
            zero_reference = None
    return ClosureSnapshot(
        account,
        last,
        balance_day,
        balance,
        account.tracking_scope,
        reference,
        current,
        history,
        attention(store, account.id, current),
        _basis(store, account.id),
        lifecycle,
        recorded,
        recorded if status == "valid" else None,
        status,
        zero_reference=zero_reference,
    )


def search(
    store, account_id, *, start, end, description="", sort_order="suggested", page=0, page_size=100, cancelled=None
):
    _checkpoint(cancelled)
    if (
        type(start) is not date
        or type(end) is not date
        or start > end
        or type(description) is not str
        or len(description) > 500
        or type(sort_order) is not str
        or sort_order not in SORT_ORDERS
        or type(page) is not int
        or page < 0
        or type(page_size) is not int
        or not 1 <= page_size <= 200
    ):
        raise _error("account_closure_search_scope_invalid")
    state = snapshot(store, account_id)
    rows, _ = _evidence_rows(store, account_id=state.account.id, start=start, end=end, description=description)
    _checkpoint(cancelled)
    note = "Includes reviewed and unreviewed supported cash/card/register activity. Links do not change accounting. Unsupported source families/components are excluded."
    if len(rows) > MAX_SEARCH_ROWS:
        return ClosureSearchResult(
            (),
            len(rows),
            False,
            f"More than {MAX_SEARCH_ROWS:,} rows. Narrow dates or description; no suggestions are selected.",
            page,
            page_size,
            state.basis_sha256,
        )
    reference_day = state.last_evidence_date or start
    prepared = []
    for index, item in enumerate(rows):
        if index % 100 == 0:
            _checkpoint(cancelled)
        if state.balance_debit_minor not in (None, 0) and (item.amount_minor > 0) != (state.balance_debit_minor > 0):
            continue
        days, gap, score = comparison_costs(
            item.date, item.amount_minor, reference_day, state.balance_debit_minor, date_scale_days=30
        )
        candidate = replace(item, days_difference=days, amount_gap_minor=gap)
        key = (
            (abs(days), gap if gap is not None else 2**64, item.row_id)
            if sort_order == "closest_date"
            else (gap if gap is not None else 2**64, abs(days), item.row_id)
            if sort_order == "closest_amount"
            else (score, gap if gap is not None else 2**64, abs(days), item.row_id)
        )
        prepared.append((key, candidate))
    prepared.sort(key=lambda pair: pair[0])
    offset = page * page_size
    return ClosureSearchResult(
        tuple(row for _, row in prepared[offset : offset + page_size]),
        len(prepared),
        True,
        note,
        page,
        page_size,
        state.basis_sha256,
    )


def _request(store, request):
    if (
        type(request) is not ClosureRequest
        or (request.effective_date is not None and type(request.effective_date) is not date)
        or (request.effective_date is not None and request.effective_date > date.today())
        or type(request.date_basis) is not str
        or request.date_basis not in {"known", "inferred", "approximate", "unknown"}
        or type(request.balance_choice) is not str
        or request.balance_choice not in {"zero", "unknown", "observed_zero"}
        or (request.date_basis == "unknown") != (request.effective_date is None)
        or request.date_basis == "unknown"
        and request.balance_choice != "observed_zero"
        or request.balance_choice == "observed_zero"
        and bool(request.evidence_row_ids)
        or type(request.reason) is not str
        or not 0 < len(request.reason.strip()) <= 500
        or type(request.evidence_row_ids) is not tuple
        or len(request.evidence_row_ids) > MAX_LINKS
        or any(type(key) is not str or not key for key in request.evidence_row_ids)
        or len(set(request.evidence_row_ids)) != len(request.evidence_row_ids)
        or request.date_basis == "inferred"
        and not request.evidence_row_ids
    ):
        raise _error("account_closure_request_invalid")
    account, _, _ = _account(store, request.account_id)
    return replace(
        request,
        account_id=account.id,
        reason=request.reason.strip(),
        evidence_row_ids=tuple(sorted(request.evidence_row_ids)),
    )


def preview(store, request):
    request = _request(store, request)
    state = snapshot(store, request.account_id)
    if request.balance_choice == "observed_zero" and state.zero_reference is None:
        raise _error("account_closure_zero_unavailable")
    selected, _ = _evidence_rows(store, request.evidence_row_ids, account_id=request.account_id)
    by_key = {item.row_id: item for item in selected}
    if set(by_key) != set(request.evidence_row_ids):
        raise _error("account_closure_evidence_unavailable")
    selected = tuple(by_key[key] for key in request.evidence_row_ids)
    if state.balance_debit_minor not in (None, 0) and any(
        (item.amount_minor > 0) != (state.balance_debit_minor > 0) for item in selected
    ):
        raise _error("account_closure_evidence_direction")
    if any(item.date > date.today() for item in selected):
        raise _error("account_closure_future_evidence")
    if (
        request.balance_choice == "zero"
        and store.connection.execute(
            "SELECT 1 FROM AccountDatedValues v JOIN Accounts a ON a.id=v.account_id "
            "WHERE a.key IN (SELECT value FROM json_each(?)) AND v.value_date=? AND v.amount_minor<>0 "
            "AND NOT EXISTS(SELECT 1 FROM DatedValueWithdrawals w WHERE w.value_id=v.value_id) "
            "AND NOT EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id) LIMIT 1",
            (json.dumps(store.account_members(request.account_id)), request.effective_date.isoformat()),
        ).fetchone()
    ):
        raise _error("account_closure_terminal_value_conflict")
    total = sum(item.amount_minor for item in selected)
    gap = abs(state.balance_debit_minor) - abs(total) if state.balance_debit_minor is not None and selected else None
    notes = [
        "Evidence links do not classify transactions, consume them again, post transfers, or change reviewed book balances."
    ]
    status_as_of = _status_day() if request.date_basis == "unknown" else None
    if request.date_basis == "unknown":
        notes.append(
            f"Actual closure date is unknown. Closed status is reported as of {status_as_of}; no historical closing date is assumed."
        )
    elif request.date_basis != "known":
        notes.append("Closure date is a user-reviewed inference/estimate, not a date printed by the institution.")
    if request.balance_choice == "zero":
        notes.append(
            "Records a user-inferred zero dated balance for "
            + state.tracking_scope.replace("_", " ")
            + "; no journal is posted."
        )
    elif request.balance_choice == "observed_zero":
        reference = state.zero_reference
        notes.append(
            f"Reuses the {reference.origin} zero observation dated {reference.date}; no new balance value or journal is created."
        )
    else:
        notes.append("Remaining balance is unknown. The last carried source balance is not asserted after closure.")
    if state.tracking_scope != "account_total":
        notes.append(
            "This balance covers only "
            + state.tracking_scope.replace("_", " ")
            + "; other account components remain outside its scope."
        )
    if gap not in (None, 0):
        notes.append(
            "The linked total differs from the last known balance. The difference remains unexplained; no fee or adjustment is inferred."
        )
    return ClosurePreview(
        request,
        state.basis_sha256,
        _request_digest(request, state.basis_sha256, status_as_of),
        selected,
        state,
        total,
        gap,
        tuple(notes),
        status_as_of=status_as_of,
    )


def confirm(store, prepared):
    if type(prepared) is not ClosurePreview:
        raise _error("account_closure_preview_required")
    request = _request(store, prepared.request)
    if (
        prepared.request != request
        or request.date_basis == "unknown"
        and type(prepared.status_as_of) is not date
        or prepared.request_sha256 != _request_digest(request, prepared.basis_sha256, prepared.status_as_of)
    ):
        raise _error("account_closure_changed_since_preview")
    prior_receipt = store.connection.execute(
        "SELECT lifecycle_revision_id FROM AccountClosureReviews WHERE request_sha256=?",
        (digest_bytes(prepared.request_sha256),),
    ).fetchone()
    if prior_receipt:
        record = next(
            (item for item in records(store, prepared.request.account_id) if item.revision_id == prior_receipt[0]), None
        )
        current = store._read_account_lifecycle(prepared.request.account_id)
        if record is not None and current and current[0].revision_id == record.revision_id:
            return record
        raise _error("account_closure_changed_since_preview")
    actual = preview(store, prepared.request)
    if actual != prepared or actual.basis_sha256 != _basis(store, prepared.request.account_id):
        raise _error("account_closure_changed_since_preview")
    request, state = actual.request, actual.snapshot
    effective_date = actual.status_as_of if request.date_basis == "unknown" else request.effective_date
    store._anchor_write_start(request.reason)
    if state.current and state.current.terminal_value_id is not None:
        old = next(
            (v for v in store._read_dated_values(request.account_id) if v.value_id == state.current.terminal_value_id),
            None,
        )
        if old and old.state == "active":
            store.withdraw_reviewed_dated_value(
                request.account_id,
                old.value_id,
                expected_value_version=old.version,
                expected_basis_sha256=store._account_anchor_basis(),
                reason="Correct account closure: " + request.reason[:470],
            )
    terminal = None
    if request.balance_choice == "zero":
        terminal = store.record_reviewed_dated_value(
            request.account_id,
            amount_minor=0,
            value_date=request.effective_date,
            tracking_scope=state.tracking_scope,
            reference=ZERO_REFERENCE,
            reason=request.reason,
            expected_basis_sha256=store._account_anchor_basis(),
        )
    lifecycle = store._append_account_lifecycle(
        request.account_id,
        state="closed",
        effective_date=effective_date,
        reason=request.reason,
        expected_version=state.lifecycle.version if state.lifecycle else None,
        expected_basis_sha256=store._account_anchor_basis(),
    )
    reference = state.zero_reference.reference if request.balance_choice == "observed_zero" else state.balance_reference
    source = reference.source_sha256 if reference else None
    source_id = archive_ids(store.connection, "source", (source,))[source] if source else None
    fields = (
        lifecycle.revision_id,
        request.account_id,
        effective_date.isoformat(),
        request.date_basis,
        request.balance_choice,
        request.reason,
        terminal.value_id if terminal else None,
        state.last_evidence_date.isoformat() if state.last_evidence_date else None,
        state.balance_date.isoformat() if state.balance_date else None,
        state.balance_debit_minor,
        state.tracking_scope,
        lifecycle.version,
        actual.request_sha256,
    )
    proof = (*fields, source_id, tuple((item.row_id, item.account_id) for item in actual.selected_evidence))
    if request.balance_choice == "observed_zero":
        from parsetrail.core.account_closure_zero import facts as zero_facts

        proof = (*proof, zero_facts(state.zero_reference))
    checksum = _digest(*proof)
    store.connection.execute(
        "INSERT INTO AccountClosureReviews VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            lifecycle.revision_id,
            request.date_basis,
            request.balance_choice,
            terminal.value_id if terminal else None,
            fields[7],
            fields[8],
            fields[9],
            state.tracking_scope,
            source_id,
            digest_bytes(actual.request_sha256),
            digest_bytes(checksum),
        ),
    )
    _, storage_ids = _evidence_rows(store, request.evidence_row_ids)
    account_ids = (
        entity_ids(
            store.connection, "account", tuple(dict.fromkeys(item.account_id for item in actual.selected_evidence))
        )
        if actual.selected_evidence
        else {}
    )
    owners = {item.row_id: item.account_id for item in actual.selected_evidence}
    store.connection.executemany(
        "INSERT INTO AccountClosureEvidence VALUES (?,?,?)",
        ((lifecycle.revision_id, storage_ids[key], account_ids[owners[key]]) for key in request.evidence_row_ids),
    )
    if request.balance_choice == "observed_zero":
        zero = state.zero_reference
        if zero.origin == "structured":
            store.connection.execute(
                "INSERT INTO AccountClosureStructuredZeroReferences VALUES (?,?,?,?)",
                (lifecycle.revision_id, zero.structured_fact_id, zero.date.isoformat(), zero.tracking_scope),
            )
        else:
            store.connection.execute(
                "INSERT INTO AccountClosureZeroReferences VALUES (?,?,?,?,?,?)",
                (
                    lifecycle.revision_id,
                    zero.source_section_id,
                    zero.value_id,
                    zero.date.isoformat(),
                    zero.tracking_scope,
                    zero.origin,
                ),
            )
    return next(item for item in records(store, request.account_id) if item.revision_id == lifecycle.revision_id)


def reopen(store, account_id, *, effective_date, reason, expected_basis_sha256):
    account, _, _ = _account(store, account_id)
    if (
        type(effective_date) is not date
        or effective_date > date.today()
        or type(reason) is not str
        or not 0 < len(reason.strip()) <= 500
    ):
        raise _error("account_closure_request_invalid")
    history = store._read_account_lifecycle(account.id)
    if (
        history
        and history[0].state == "open"
        and history[0].effective_date == effective_date
        and history[0].reason == reason.strip()
        and type(expected_basis_sha256) is str
        and len(expected_basis_sha256) == 64
    ):
        # Exact repeat is a read of the already recorded result, never another
        # lifecycle transition or an authorization to change current evidence.
        return history[0]
    if _basis(store, account.id) != expected_basis_sha256:
        raise _error("account_closure_changed_since_preview")
    if not history or history[0].state != "closed":
        raise _error("account_closure_not_closed")
    return store.record_account_lifecycle(
        account.id,
        state="open",
        effective_date=effective_date,
        reason=reason,
        expected_version=history[0].version,
        expected_basis_sha256=store._account_anchor_basis(),
    )


def validate_records(store):
    records(store)


def unknown_references(store, account, as_of):
    """Active closed phases with unknown terminal value break stale carry-forward."""
    from parsetrail.core.account_workspace import AccountWorkspacePoint, AccountWorkspaceReference

    phases = store._account_lifecycle_phases(account.id)
    by_revision = {item.revision_id: item for item in records(store, account.id)}
    return tuple(
        AccountWorkspacePoint(
            "closure-unknown:" + str(item.revision_id),
            item.effective_date,
            None,
            "closure_reference",
            "Unknown remaining balance at user-reviewed account closure",
            status="unknown",
            tracking_scope=account.tracking_scope,
            references=(AccountWorkspaceReference("account_closure", account.id),),
        )
        for phase in phases
        if phase.state == "closed"
        and (item := by_revision.get(phase.revision_id)) is not None
        and item.balance_choice == "unknown"
        and item.effective_date <= as_of
    )
