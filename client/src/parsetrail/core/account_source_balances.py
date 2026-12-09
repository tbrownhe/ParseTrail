"""Sparse, source-date balance projections. No journal or posting authority.

Each statement is an alternative observation of the account, never an extra
cash flow to add to another statement. Source rows retain their captured dates
and signs independently of subsequent transaction review.
"""

import json
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta

MAX_EXPORT_IDENTITY_EDGES = 100000


@dataclass(frozen=True)
class SourceDailyModel:
    reconstruction: object
    movement_dates: tuple[date, ...] = ()
    events: tuple = ()
    changes: tuple = ()

    def point(self, day):
        index = bisect_right(self.movement_dates, day) - 1
        return self.events[index] if index >= 0 else None

    def amount(self, day):
        point = self.point(day)
        return point.debit_minor if point is not None else None


@dataclass
class _Curve:
    key: tuple
    start: date
    end: date
    changes: dict
    references: tuple
    anchor: object = None
    initial: int | None = None
    valid: bool = True
    kind: str = "statement"


def _export_union(store, curves, source_rows, export_rows, movement_rows, account, check):
    """Union export occurrences using admitted identity decisions, not journals.

    Reuse the finite nearby-source relation and inspect supporting members too.
    A bounded ambiguity search refuses the affected movement rather than guessing.
    """
    from parsetrail.core.source_overlap import NearbySourceIndex, SourceOverlapRow

    if not export_rows:
        return None, {}, {}
    identifiers = json.dumps(tuple(source_rows))
    reviews = {}
    for left, right, decision, retained in store.connection.execute(
        "SELECT r.left_row_id,r.right_row_id,r.decision,r.retained_row_id FROM SourceOverlapReviews r "
        "WHERE r.left_row_id IN (SELECT value FROM json_each(?)) "
        "AND r.right_row_id IN (SELECT value FROM json_each(?)) "
        "AND NOT EXISTS(SELECT 1 FROM SourceOverlapReviews newer WHERE newer.left_row_id=r.left_row_id "
        "AND newer.right_row_id=r.right_row_id AND newer.revision_id>r.revision_id)",
        (identifiers, identifiers),
    ):
        reviews[tuple(sorted((left, right)))] = decision, retained
    rows = {
        identifier: SourceOverlapRow(
            identifier, item[0], account.id, account.name, item[1], item[2], item[3], item[4], "", (), 0, False
        )
        for identifier, item in source_rows.items()
        if item[4] is not None
    }
    index = NearbySourceIndex(rows.values())
    aliases = {}
    for pair, (decision, retained) in reviews.items():
        if decision == "repeat" and retained in pair:
            aliases[pair[1] if retained == pair[0] else pair[0]] = retained
    supporters = {}
    for excluded, root in aliases.items():
        supporters.setdefault(root, []).append(excluded)
    changes, references = {}, []
    unresolved = {}
    bounded = {}
    edge_budget = MAX_EXPORT_IDENTITY_EDGES
    roots = tuple(dict.fromkeys(aliases.get(identifier, identifier) for identifier in export_rows))
    for identifier in roots:
        check()
        record = movement_rows.get(identifier)
        if record is None:
            # A repeat decision can retain a currently unsupported source
            # shape. Preserve the occurrence but never invent its scoped delta.
            record = next(export_rows[member] for member in supporters.get(identifier, ()) if member in export_rows)
            key, day, _amount = record
            amount = None
        else:
            key, day, amount = record
        members = (identifier, *supporters.get(identifier, ()))
        ambiguous = any(member not in rows or member in aliases and aliases[member] != identifier for member in members)
        resource_limit = False
        for member in members:
            if ambiguous or member not in rows:
                break
            for other in index.iter_neighbors(member):
                edge_budget -= 1
                if edge_budget < 0:
                    ambiguous = resource_limit = True
                    break
                if (
                    other not in members
                    and reviews.get(tuple(sorted((member, other))), ("pending", None))[0] != "distinct"
                ):
                    ambiguous = True
                    break
            if ambiguous:
                break
        if ambiguous:
            # The retained source can lack a supported normalized movement.
            # Preserve its effective fallback date separately from the movement
            # index so downstream uncertainty metadata never assumes a delta.
            (bounded if resource_limit else unresolved)[identifier] = day
            amount = None
        prior = changes.get(day, 0)
        changes[day] = None if prior is None or amount is None else prior + amount
        references.extend(curves[key].references)
    export_curves = [curve for curve in curves.values() if curve.kind in {"activity_export", "structured_export"}]
    if not changes:
        return None, unresolved, bounded
    return (
        _Curve(
            ("export-union",),
            min(curve.start for curve in export_curves),
            max(curve.end for curve in export_curves),
            changes,
            tuple(dict.fromkeys(references)),
            kind="activity_export",
        ),
        unresolved,
        bounded,
    )


def _balance_evidence_policy(store, projected_rows, account, structured_scopes):
    """Keep observed statement alternatives until an explicit authority choice.

    Posting ambiguity does not invalidate an agreeing statement-local balance
    curve. Existing export identity checks own same-day occurrence ambiguity;
    only new set/changed-value alternatives need the additional uncertainty here.
    """
    from collections import defaultdict

    from parsetrail.core.evidence_authority_reads import explicit_supporting_local_ids, groups
    from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS, CARD_STATEMENT_PARSERS

    excluded = explicit_supporting_local_ids(store) & {row[24] for row in projected_rows}
    has_exports = any(row[5] in {"activity_export", "structured_export"} for row in projected_rows)
    if not excluded and not has_exports:
        return frozenset(), frozenset(), frozenset()
    by_reference = {row[25]: row for row in projected_rows}
    authority = (
        store._read_snapshot_cached(
            "balance_authority_roles",
            lambda: {
                identifier: (revision, role)
                for identifier, revision, role in store.connection.execute(
                    "SELECT fact_id,revision_id,role FROM CurrentEvidenceAuthorityRows"
                )
            },
        )
        if excluded
        else {}
    )
    effective_members = defaultdict(set)
    effective_movements = defaultdict(Counter)
    statement_movements = defaultdict(Counter)
    supported_statement_rows = []
    for identifier, (revision, role) in authority.items():
        if role == "effective":
            effective_members[revision].add(identifier)
    admitted_members = defaultdict(set)
    for row in projected_rows:
        selected = authority.get(row[24])
        if (
            selected is None
            or row[11] is None
            or row[12] not in {"observed", "derived"}
            or row[16] is None
            or row[17] not in {"observed", "derived"}
            or account.tracking_scope != "account_total"
            or row[8] not in {None, "account_total"}
        ):
            continue
        cash = account.kind == "asset" and (
            row[5] == "activity_export"
            and row[13] == "posting_date"
            and not row[23]
            or row[5] == "structured_export"
            and row[13] == "posting_date"
            and structured_scopes.get(row[25]) == "cash"
            or row[5] == "statement"
            and row[4] in BANK_CASH_STATEMENT_PARSERS
        )
        card = account.kind == "liability" and (
            row[5] == "structured_export"
            and row[13] == "posting_date"
            and structured_scopes.get(row[25]) == "card"
            or row[5] == "statement"
            and row[4] in CARD_STATEMENT_PARSERS
        )
        if cash or card:
            revision, role = selected
            movement = row[11], row[16]
            if role == "effective":
                effective_movements[revision][movement] += 1
                admitted_members[revision].add(row[24])
            if row[5] == "statement":
                statement_key = row[0], row[3], revision
                statement_movements[statement_key][movement] += 1
                if role == "supporting":
                    supported_statement_rows.append((row[24], statement_key, revision))
    # A curve may retain its original statement proof only when the complete
    # selected set has the same dated occurrences, including multiplicity. This
    # grants no financial capacity and does not claim 3-to-11 correspondence.
    curve_only_support = frozenset(
        identifier
        for identifier, statement_key, revision in supported_statement_rows
        if admitted_members[revision] == effective_members[revision]
        and statement_movements[statement_key] == effective_movements[revision]
    )
    unknown = set()
    for group in groups(store) if has_exports else ():
        if group.fact_kind != "monetary_activity" or group.state in {"resolved", "automatic", "legacy"}:
            continue
        facts = tuple(
            fact
            for fact in group.facts
            if fact.fact_id in by_reference and by_reference[fact.fact_id][24] not in excluded
        )
        if not any(by_reference[fact.fact_id][5] in {"activity_export", "structured_export"} for fact in facts):
            continue
        peers = defaultdict(set)
        for fact in facts:
            peers[fact.date, fact.amount_minor].add(fact.source_sha256)
        if all(
            fact.date is not None and fact.amount_minor is not None and len(peers[fact.date, fact.amount_minor]) > 1
            for fact in facts
        ):
            # Preserve _export_union's exact legacy decisions, bounded fallback
            # dates and actionable source-overlap reference.
            continue
        unknown.update(by_reference[fact.fact_id][24] for fact in facts)
    return excluded, frozenset(unknown), curve_only_support


def source_daily_model(
    store,
    account,
    scope,
    sections,
    values,
    as_of,
    opening_status,
    opening,
    pending,
    cancelled,
    *,
    include_closures=True,
):
    from parsetrail.core.account_workspace import (
        _SOURCE_FROM,
        AccountDailyBalanceReconstruction,
        AccountDailyBalanceReferenceChange,
        AccountDailyBalanceResidual,
        AccountWorkspacePoint,
        AccountWorkspaceReference,
        _all_observed,
        _cancel,
        _coverage,
        _reviewed_points,
    )
    from parsetrail.core.financial_bindings import REFERENCE_SQL
    from parsetrail.core.profile_store import BANK_CASH_STATEMENT_PARSERS, CARD_STATEMENT_PARSERS
    from parsetrail.core.source_values import SOURCE_VALUE_RULES

    def check():
        _cancel(cancelled)

    check()
    qualifications = [
        "Parsed source activity supplies daily changes independently of categorization and reviewed journals",
        "End-of-day references include that date's activity; days without captured changes carry forward",
        "Statement projections are alternatives, never added together; complete account history is not established",
    ]
    observed, _unsupported = _all_observed(store, account, scope, sections)
    reviewed = tuple(
        p for p in _reviewed_points(values) if p.tracking_scope == account.tracking_scope and p.date <= as_of
    )
    if include_closures:
        from parsetrail.core.account_closure import unknown_references

        reviewed += unknown_references(store, account, as_of)
    suppressed = {
        (row[9], row[11], row[12], row[2], row[4]) for row in values if row[8] == "source" and row[10] != "active"
    }
    raw_sections = tuple(row for row in sections if (row[1], row[13], row[14], row[5], row[3]) not in suppressed)
    raw, _unsupported = _all_observed(store, account, scope, raw_sections)
    raw = tuple(point for point in raw if point.date <= as_of)
    # Use section identities directly: source identities may themselves contain colons.
    raw_by_id = {point.point_id: point for point in raw}
    raw_by_key = {
        (row[1], row[13], row[14]): raw_by_id["source:" + row[1] + ":" + row[13]]
        for row in raw_sections
        if "source:" + row[1] + ":" + row[13] in raw_by_id
    }
    opening_day = None
    if opening_status == "valid":
        opening_day = date.fromisoformat(opening[2])
        reviewed += (
            AccountWorkspacePoint(
                "opening-reference:" + opening[0],
                opening_day,
                opening[1],
                "opening_reference",
                "Valid reviewed opening at its cutoff",
                tracking_scope=account.tracking_scope,
                references=(AccountWorkspaceReference("opening", opening[0], entry_key=opening[3]),),
            ),
        )
    reference_groups = {}
    for point in (*raw, *reviewed):
        if point.date <= as_of and (opening_day is None or point.date >= opening_day):
            reference_groups.setdefault(point.date, [[], []])[point.series != "source_observed"].append(point)
    selected_groups = {day: tuple(review or source) for day, (source, review) in reference_groups.items()}

    # One scoped relational projection, including principal proof scalars. No
    # original bytes, printed models, allocation history or per-row reads.
    query = (
        "SELECT lower(hex(s.sha256)),z.source_identity,z.source_identity_form,z.section_id,"
        "x.parser_id,sf.kind,sf.start_iso,sf.end_iso,z.balance_scope,a.key,o.row_role,"
        "o.observed_date,o.date_provenance,o.date_role,o.transaction_date_iso,o.transaction_date_provenance,"
        "o.amount_minor,o.amount_provenance,pc.amount_minor,pc.amount_provenance,ic.amount_minor,ic.amount_provenance,"
        "o.description_text,EXISTS(SELECT 1 FROM SourceObservationComponents component WHERE component.row_id=o.row_id),o.row_id,"
        + REFERENCE_SQL
        + " "
        + _SOURCE_FROM
        + " JOIN SourceSections z ON z.section_id=o.section_id "
        "JOIN SourceFacts sf ON sf.extraction_id=x.id "
        "LEFT JOIN SourceObservationComponents pc ON pc.row_id=o.row_id AND pc.role='principal' "
        "LEFT JOIN SourceObservationComponents ic ON ic.row_id=o.row_id AND ic.role='interest' "
        "WHERE a.key IN (SELECT value FROM json_each(?)) AND o.row_role IN ('activity','header_charge') "
        "ORDER BY s.sha256,z.ordinal,o.ordinal"
    )
    transaction_parsers = (
        BANK_CASH_STATEMENT_PARSERS
        | CARD_STATEMENT_PARSERS
        | {
            "pdf_yamahafin_202306",
            "hsa_cash_line_pilot",
        }
    )
    principal_parsers = {
        "pdf_capitaloneauto_202402",
        "pdf_wfloanper_202306",
        "mohela_account_history_export",
        "mohela_detailed_export",
    }
    curves = {}
    section_keys = {}
    source_rows, export_rows, movement_rows = {}, {}, {}
    projected_rows = store.connection.execute(query, (scope,)).fetchall()
    from parsetrail.core.evidence_authority_reads import structured_financial_scopes

    structured_scopes = (
        structured_financial_scopes(store) if any(r[5] == "structured_export" for r in projected_rows) else {}
    )
    authority_excluded, authority_unknown, curve_only_support = (
        _balance_evidence_policy(store, projected_rows, account, structured_scopes)
        if len({r[0] for r in projected_rows}) > 1
        else (frozenset(), frozenset(), frozenset())
    )
    authority_excluded_sources = set()
    authority_ambiguity_days = set()
    assumed_dates = transaction_dates = header_charges = unsupported_rows = 0
    for row in projected_rows:
        check()
        (
            source,
            identity,
            form,
            section_id,
            parser,
            kind,
            start,
            end,
            source_scope,
            owner,
            role,
            day,
            provenance,
            date_role,
            transaction_day,
            transaction_provenance,
            amount,
            amount_provenance,
            principal,
            principal_provenance,
            interest,
            interest_provenance,
            description,
            has_components,
            storage_id,
            portable_id,
        ) = row
        if storage_id in authority_excluded:
            authority_excluded_sources.add(source)
            if storage_id not in curve_only_support:
                continue
        if storage_id not in curve_only_support:
            source_rows[storage_id] = source, day, date_role, provenance, amount, portable_id
        cash_export = (
            kind in {"activity_export", "structured_export"}
            and (kind != "structured_export" or structured_scopes.get(portable_id) == "cash")
            and account.kind == "asset"
            and account.tracking_scope == "account_total"
            and date_role == "posting_date"
            and source_scope in {None, "account_total"}
            and not has_components
        )
        if parser in SOURCE_VALUE_RULES and parser not in transaction_parsers | principal_parsers:
            continue
        # Use the strongest captured date, never the reviewed accounting date.
        if (
            provenance == "assumed"
            and transaction_day
            and transaction_provenance in {"observed", "derived"}
            and (not start or transaction_day >= start)
            and (not end or transaction_day <= end)
        ):
            day, provenance = transaction_day, transaction_provenance
            transaction_dates += 1
        elif provenance == "assumed":
            assumed_dates += 1
        if day is None:
            unsupported_rows += 1
            continue
        day = date.fromisoformat(day)
        source_start = date.fromisoformat(start) if start else day
        source_end = date.fromisoformat(end) if end else day
        # Activity dates can precede the printed cycle start. Preserve the
        # source date in the movement interval; statement projections themselves
        # remain restricted to the declared period below.
        key = source, identity, form, section_id
        section_keys[source, identity, form] = key
        if key not in curves:
            curves[key] = _Curve(
                key,
                min(source_start, day),
                max(source_end, day),
                {},
                (AccountWorkspaceReference("original", owner, source),),
                kind=kind,
            )
        curve = curves[key]
        curve.start, curve.end = min(curve.start, day), max(curve.end, day)
        normalized = None
        if (
            account.tracking_scope == "principal_component"
            and account.kind == "liability"
            and parser in principal_parsers
            and source_scope in {None, "principal_component"}
        ):
            if principal is not None and principal_provenance in {"observed", "derived"}:
                normalized = principal * (1 if parser == "pdf_wfloanper_202306" else -1)
            elif (
                parser == "pdf_wfloanper_202306"
                and interest is not None
                and interest_provenance in {"observed", "derived"}
                and (description or "").casefold() == "interest payment"
            ):
                normalized = 0  # The finite Wells interest-only row has no principal movement.
        elif cash_export:
            if amount is not None and amount_provenance in {"observed", "derived"}:
                normalized = amount
        elif (
            kind == "structured_export"
            and structured_scopes.get(portable_id) == "card"
            and account.kind == "liability"
            and account.tracking_scope == "account_total"
            and amount is not None
            and amount_provenance == "observed"
        ):
            normalized = amount
        elif parser in transaction_parsers:
            rule = SOURCE_VALUE_RULES.get(parser)
            if (
                rule
                and (rule.financial_kind, rule.tracking_scope) == (account.kind, account.tracking_scope)
                and source_scope in {None, account.tracking_scope}
            ):
                if amount is not None and amount_provenance in {"observed", "derived"}:
                    normalized = amount
        if normalized is None:
            unsupported_rows += 1
        if storage_id in authority_unknown:
            authority_ambiguity_days.add(day)
            if kind in {"activity_export", "structured_export"}:
                normalized = None
        movement_rows[storage_id] = key, day, normalized
        if kind in {"activity_export", "structured_export"}:
            export_rows[storage_id] = key, day, normalized
        prior = curve.changes.get(day, 0)
        curve.changes[day] = None if prior is None or normalized is None else prior + normalized
        if role == "header_charge":
            header_charges += 1

    export_curve, unresolved, bounded = _export_union(
        store, curves, source_rows, export_rows, movement_rows, account, check
    )
    curves = {key: curve for key, curve in curves.items() if curve.kind not in {"activity_export", "structured_export"}}
    if export_curve is not None:
        curves[export_curve.key] = export_curve
    ambiguity_days = {day: source_rows[identifier][5] for identifier, day in unresolved.items()}
    bounded_days = set(bounded.values())
    if unresolved:
        qualifications.append(
            f"{len(unresolved)} export occurrences have unresolved cross-source identity; affected intervals remain unknown"
        )
    if bounded:
        qualifications.append(
            f"Source identity comparison exceeded its {MAX_EXPORT_IDENTITY_EDGES}-edge resource budget; affected movements are unknown; saved identity decisions are retained"
        )
    if authority_ambiguity_days:
        qualifications.append(
            "Overlapping activity differs in amount, date or detail; review evidence choices. "
            "Affected intervals remain unknown; independent dated balances remain available"
        )
    if curve_only_support:
        qualifications.append(
            "Statement balance proofs retain source rows with exactly equivalent selected activity; "
            "supporting rows provide no independent posting capacity"
        )

    # Add statement curves, including empty but explicitly captured statements.
    # Summary/market-value families only provide dated closings: their missing
    # market movement must never become an invented daily cash flow.
    market_closings = endpoint_mismatches = 0
    for section in sections:
        check()
        owner, source, parser, source_scope, start, end = section[:6]
        anchor = raw_by_key.get((source, section[13], section[14]))
        if source in authority_excluded_sources and (source, section[13], section[14]) not in section_keys:
            # All of this activity is represented by other effective evidence.
            # Retain its raw observed endpoint, not an invented empty curve.
            continue
        if parser not in transaction_parsers | principal_parsers:
            if anchor is not None:
                market_closings += 1
            continue
        rule = SOURCE_VALUE_RULES[parser]
        opening_basis = (
            anchor is None
            and end
            and date.fromisoformat(end) > as_of
            and start
            and date.fromisoformat(start) > date.min
            and date.fromisoformat(start) <= as_of
            and section[6] in {"observed", "derived"}
            and section[8] is not None
            and section[9] in {"observed", "derived"}
            and (rule.financial_kind, rule.tracking_scope) == (account.kind, account.tracking_scope)
            and source_scope == rule.tracking_scope
            and (source, section[13], section[14], end, source_scope) not in suppressed
        )
        if opening_basis:
            anchor = AccountWorkspacePoint(
                "source-opening:" + source + ":" + section[13],
                date.fromisoformat(start) - timedelta(days=1),
                section[8] * (-1 if rule.sign_rule == "positive-owed-negate-1" else 1),
                "source_opening",
                "Captured opening before the inclusive source period; first-day activity is applied once",
                tracking_scope=account.tracking_scope,
                references=(AccountWorkspaceReference("original", owner, source),),
            )
        if anchor is None:
            continue
        matching = section_keys.get((source, section[13], section[14]))
        if matching is None:
            matching = source, section[13], section[14], None
            if not start or section[6] not in {"observed", "derived"}:
                continue
            curves[matching] = _Curve(
                matching,
                date.fromisoformat(start),
                date.fromisoformat(end),
                {},
                (AccountWorkspaceReference("original", owner, source),),
            )
        curve = curves[matching]
        if not start or section[6] not in {"observed", "derived"}:
            continue
        curve.anchor = anchor
        curve.start, curve.end = date.fromisoformat(start), date.fromisoformat(end)
        curve.valid = all(amount is not None for amount in curve.changes.values())
        if any(day < curve.start or day > curve.end for day in curve.changes):
            curve.valid = False
        total = sum(amount for amount in curve.changes.values() if amount is not None)
        normalized_opening = (
            section[8] * (-1 if rule.sign_rule == "positive-owed-negate-1" else 1) if section[8] is not None else None
        )
        closing = (
            section[10] * (-1 if rule.sign_rule == "positive-owed-negate-1" else 1) if section[10] is not None else None
        )
        if (
            normalized_opening is not None
            and section[9] in {"observed", "derived"}
            and closing is not None
            and section[11] in {"observed", "derived"}
            and normalized_opening + total != closing
        ):
            curve.valid = False
            endpoint_mismatches += 1
        curve.initial = normalized_opening if opening_basis else anchor.debit_minor - total

    if transaction_dates:
        qualifications.append(
            f"{transaction_dates} activity rows use captured transaction dates where posting dates were assumed"
        )
    if assumed_dates:
        qualifications.append(
            f"{assumed_dates} activity rows retain assumed source dates; these are not reviewed accounting dates"
        )
    if header_charges:
        qualifications.append(f"{header_charges} header charges use derived statement-end dates")
    if market_closings:
        qualifications.append(
            "Market-value/summary statements provide closing references only; uncaptured market movement is unknown"
        )
    if endpoint_mismatches:
        qualifications.append(
            f"{endpoint_mismatches} statement opening/activity/closing equations disagree; interiors remain unknown"
        )
    if unsupported_rows:
        qualifications.append(
            f"{unsupported_rows} source rows lack a supported exact scoped movement; affected intervals remain unknown"
        )
    if account.tracking_scope == "principal_component":
        qualifications.append("Principal component only; excludes accrued interest and payoff fees")
    if pending:
        qualifications.append(
            f"{pending} pending source activity rows across all saved dates; categorization does not change this curve"
        )
    cutoff = max((date.fromisoformat(row[5]) for row in sections if row[5]), default=None)
    if cutoff is None:
        qualifications.append("No saved statement coverage; reference and captured activity may be incomplete")
    elif cutoff < as_of:
        qualifications.append("Latest captured source ends before the inspection cutoff")
    elif cutoff > as_of:
        qualifications.append(
            "Saved statement coverage extends after the inspection cutoff; future references excluded"
        )
    if any(not section[12] for section in sections):
        qualifications.append("Source capture is incomplete; endpoints do not prove complete history")
    if any(interval.kind == "gap" for interval in _coverage(sections)):
        qualifications.append("Statement coverage gaps carry forward under the no-captured-activity assumption")

    starts, ends, changes = {}, {}, {}
    for key, curve in curves.items():
        starts.setdefault(curve.start, []).append(key)
        if curve.end < date.max:
            ends.setdefault(curve.end + timedelta(days=1), []).append(key)
        for day, amount in curve.changes.items():
            if curve.start <= day <= curve.end:
                changes.setdefault(day, {})[key] = amount
    days = sorted(
        day
        for day in set(starts)
        | set(ends)
        | set(changes)
        | set(selected_groups)
        | ({opening_day} if opening_day else set())
        if day <= as_of
    )
    active = {}
    current_values = {}
    projections = Counter()
    invalid_projections = set()
    events, handoffs, event_deltas = [], [], []
    previous = None
    manual_override = False
    blocked = False
    segment = None
    uncertainty = None
    selected_ids = set()
    for day in days:
        check()
        for key in ends.get(day, ()):
            curve = active.pop(key, None)
            if curve and curve.anchor is not None:
                if key in invalid_projections:
                    invalid_projections.remove(key)
                else:
                    old = current_values.pop(key)
                    projections[old] -= 1
                    if not projections[old]:
                        del projections[old]
        for key in starts.get(day, ()):
            curve = active[key] = curves[key]
            if curve.anchor is not None:
                if curve.valid:
                    current_values[key] = curve.initial
                    projections[curve.initial] += 1
                else:
                    invalid_projections.add(key)
        daily = Counter({0: len(active)})
        unknown_delta = False
        for key, amount in changes.get(day, {}).items():
            if key not in active:
                continue
            daily[0] -= 1
            if amount is None:
                unknown_delta = True
            else:
                daily[amount] += 1
            curve = active[key]
            if curve.anchor is not None and curve.valid:
                old = current_values[key]
                projections[old] -= 1
                if not projections[old]:
                    del projections[old]
                current_values[key] = old + amount
                projections[old + amount] += 1
        daily = +daily
        delta = next(iter(daily)) if len(daily) == 1 and not unknown_delta else (0 if not active else None)
        prior_projection = previous + delta if previous is not None and delta is not None else None
        points = selected_groups.get(day, ())
        chosen = None
        if points:
            uncertainty = None
            selected_ids.update(point.point_id for point in points)
            if len({point.debit_minor for point in points}) > 1:
                amount, blocked, manual_override = None, True, False
                refs = tuple(dict.fromkeys(ref for point in points for ref in point.references))[:256]
                basis = "Unknown: conflicting end-of-day balance references; next resolved reference required"
            else:
                amount, blocked = points[0].debit_minor, False
                manual_override = points[0].series != "source_observed"
                refs = tuple(dict.fromkeys(ref for point in points for ref in point.references))[:256]
                chosen = replace(points[0], references=refs)
                basis = chosen.basis
        elif blocked:
            amount, refs, basis = (
                None,
                (),
                "Unknown after conflicting source/reference evidence; next resolved reference required",
            )
        elif manual_override:
            amount = prior_projection
            refs = events[-1].references if events else ()
            basis = "End-of-day reviewed reference plus captured source changes; no journal movements"
            if delta is None:
                blocked = True
        elif projections or invalid_projections:
            amount = next(iter(projections)) if len(projections) == 1 and not invalid_projections else None
            refs = tuple(
                dict.fromkeys(
                    ref for key, curve in active.items() if curve.anchor is not None for ref in curve.references
                )
            )[:256]
            basis = (
                "Captured opening before inclusive statement start plus source changes; first-day activity applied once"
                if any(
                    curve.anchor is not None and curve.anchor.series == "source_opening" for curve in active.values()
                )
                else "Statement-local closing minus later captured source changes; agreeing alternatives counted once"
            )
            if amount is None:
                blocked = True
        else:
            amount, refs = prior_projection, events[-1].references if events else ()
            basis = "Carry forward dated reference plus captured source changes; no journal movements"
            if delta is None:
                blocked = True
        if day in authority_ambiguity_days and not points:
            amount, blocked, manual_override = None, True, False
            basis = "Unknown: overlapping activity needs an evidence choice; next resolved reference required"
        if day in ambiguity_days and amount is None:
            uncertainty = AccountWorkspaceReference("source_overlap", account.id, row_id=ambiguity_days[day])
        elif day in bounded_days and amount is None:
            uncertainty = AccountWorkspaceReference("activity", account.id)
        elif day in authority_ambiguity_days and amount is None:
            uncertainty = AccountWorkspaceReference("evidence_choices", account.id)
        if opening_day is not None and day < opening_day:
            previous = None
            blocked = False
            continue
        if amount is not None and (previous is None or prior_projection != amount):
            segment = "reconstruction:" + day.isoformat()
        if amount is None:
            segment = None
        if chosen is None and amount is not None:
            chosen = AccountWorkspacePoint(
                "source-projection:" + day.isoformat(),
                day,
                amount,
                "source_projection",
                basis,
                tracking_scope=account.tracking_scope,
                references=refs,
            )
        if chosen is not None and events and (points or prior_projection != amount):
            difference = amount - prior_projection if amount is not None and prior_projection is not None else None
            handoffs.append(AccountDailyBalanceReferenceChange(chosen, prior_projection, difference))
        events.append(
            AccountWorkspacePoint(
                "daily-reconstructed:" + day.isoformat(),
                day,
                amount,
                "daily_reconstructed",
                basis,
                status="known" if amount is not None else "conflict" if blocked else "unknown",
                tracking_scope=account.tracking_scope,
                references=refs,
                segment_id=segment,
            )
        )
        event_deltas.append(delta)
        previous = amount
    # An initial manual reference may reconstruct earlier captured export
    # movements. Never cross an earlier conflicting/unsupported event or the
    # opening boundary; later references never restate an already known interval.
    first_known = next((index for index, point in enumerate(events) if point.debit_minor is not None), None)
    if first_known is not None and events[first_known].date in selected_groups:
        reference = events[first_known]
        for index in range(first_known - 1, -1, -1):
            check()
            if (
                events[index].status == "conflict"
                or event_deltas[index + 1] is None
                or any(ref.route == "account_closure" for ref in events[index].references)
            ):
                break
            events[index] = replace(
                events[index],
                debit_minor=events[index + 1].debit_minor - event_deltas[index + 1],
                status="known",
                references=reference.references,
                segment_id=reference.segment_id,
                basis="Backward reconstruction from initial end-of-day reference using captured source changes",
            )
    known = tuple(point for point in events if point.debit_minor is not None)
    latest_day = max(selected_groups, default=None)
    anchors = selected_groups.get(latest_day, ())
    if not anchors:
        anchors = tuple(curve.anchor for curve in active.values() if curve.anchor is not None)
    if latest_day is not None and anchors and len({point.debit_minor for point in anchors}) > 1:
        anchors = tuple(replace(point, status="conflict") for point in anchors)
    if len(anchors) > 256:
        qualifications.append(f"Showing 256 of {len(anchors)} latest anchor references; inspect Activity for all")
    status = "known" if previous is not None else "conflict" if blocked else "missing"
    if status == "missing":
        qualifications.insert(0, "Unknown: record a dated balance reference")
    if blocked or any(point.status == "conflict" for point in events):
        qualifications.append("Conflicting source/reference intervals remain unknown until the next resolved reference")
    if any(change.difference_debit_minor not in (None, 0) for change in handoffs):
        qualifications.append("Balance reference updates show unexplained differences; no ledger entries changed")
    if len(handoffs) > 256:
        qualifications.append(
            f"Showing latest 256 of {len(handoffs)} reference handoffs; plotted boundaries remain mandatory"
        )
    reconstruction = AccountDailyBalanceReconstruction(
        status,
        as_of,
        previous,
        tuple(anchors[:256]),
        known[0].date if known else None,
        qualifications=tuple(qualifications),
        reference_changes=tuple(handoffs[-256:]),
        uncertainty_reference=uncertainty if previous is None else None,
    )
    model = SourceDailyModel(reconstruction, tuple(point.date for point in events), tuple(events), tuple(handoffs))
    comparisons = sorted(
        (p for p in (*observed, *reviewed) if p.date <= as_of and p.point_id not in selected_ids),
        key=lambda p: (p.date, p.point_id),
    )
    if len(comparisons) > 256:
        qualifications.append(
            f"Showing latest 256 of {len(comparisons)} reference comparisons; inspect Activity for all"
        )
    residuals = tuple(
        AccountDailyBalanceResidual(p, model.amount(p.date), p.debit_minor - model.amount(p.date))
        for p in comparisons[-256:]
        if model.amount(p.date) is not None
    )
    return replace(
        model, reconstruction=replace(reconstruction, residuals=residuals, qualifications=tuple(qualifications))
    )
