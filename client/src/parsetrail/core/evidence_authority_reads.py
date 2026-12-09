"""Bounded scalar SQL inputs and effective evidence, without retained objects."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date

from parsetrail.core.evidence_authority import (
    EvidenceAuthorityFact,
    EvidenceAuthorityGroup,
    EvidenceAuthorityImportSummary,
    EvidenceAuthoritySnapshot,
)
from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL


def basis(store):
    return hashlib.sha256(
        f"evidence-authority-1:{store.profile_identity()}:{store.profile_revision()}".encode()
    ).hexdigest()


def structured_financial_scopes(store):
    """Finite observed bank/card account paths for already admitted USD rows."""

    def read():
        return dict(
            store.connection.execute(
                "SELECT " + REFERENCE_SQL + ",CASE WHEN EXISTS(SELECT 1 FROM SourceStructuredFields sf "
                "WHERE sf.fact_id=f.fact_id AND sf.role='account_id' AND sf.source_name='/CCACCTFROM/ACCTID') "
                "THEN 'card' WHEN EXISTS(SELECT 1 FROM SourceStructuredFields sf WHERE sf.fact_id=f.fact_id "
                "AND sf.role='account_id' AND sf.source_name='/BANKACCTFROM/ACCTID') THEN 'cash' END "
                "FROM SourceStructuredFacts f JOIN SourceObservations o ON o.row_id=f.observation_row_id "
                + OBSERVATION_JOINS
                + "WHERE f.fact_kind='monetary_activity' AND f.currency='USD' AND f.noncandidate_reason='projected_cash_observation'"
            )
        )

    return store._read_snapshot_cached("structured_financial_scopes", read)


def records(store):
    """One scalar inventory per unchanged owned SQL snapshot."""
    return store._read_snapshot_cached("evidence_authority_records", lambda: _records(store))


def _records(store):
    connection = store.connection
    from parsetrail.core.transactions import snapshot_generation

    cached_bindings = store._normal_account_bindings
    binding_key = snapshot_generation(connection), connection.total_changes
    binding_rows = (
        cached_bindings[1]
        if cached_bindings is not None and cached_bindings[0] == binding_key
        else store.current_account_bindings()
    )
    bindings = {b.row_id: b.ledger_account_id for b in binding_rows}
    accounts = {a.id: a for a in store.financial_accounts()}
    legacy_support = {
        row[0]
        for row in connection.execute(
            "SELECT CASE WHEN r.retained_row_id=r.left_row_id THEN r.right_row_id ELSE r.left_row_id END "
            "FROM SourceOverlapReviews r WHERE r.decision='repeat' AND NOT EXISTS("
            "SELECT 1 FROM SourceOverlapReviews n WHERE n.left_row_id=r.left_row_id AND n.right_row_id=r.right_row_id "
            "AND n.revision_id>r.revision_id)"
        )
    }
    pinned = {
        row[0]
        for row in connection.execute(
            "SELECT d.row_id FROM DraftTransactions d WHERE "
            "EXISTS(SELECT 1 FROM DraftVersions v WHERE v.draft_id=d.draft_id AND v.action<>'candidate') "
            "OR EXISTS(SELECT 1 FROM TransactionTagMemberships t WHERE t.draft_id=d.draft_id) "
            "UNION SELECT row_id FROM JournalAllocations UNION SELECT row_id FROM LoanSourceUses "
            "UNION SELECT row_id FROM LoanOriginationSourceUses "
            "UNION SELECT left_row_id FROM SourceOverlapReviews UNION SELECT right_row_id FROM SourceOverlapReviews "
            "UNION SELECT row_id FROM PendingTransferReviews UNION SELECT row_id FROM ZeroAmountReviews "
            "UNION SELECT row_id FROM LoanNoticeReviews "
            "UNION SELECT outgoing_row_id FROM TransferPairReviews UNION SELECT incoming_row_id FROM TransferPairReviews "
            "UNION SELECT fact_id FROM AccountClosureStructuredZeroReferences"
        )
    }
    structured = {}
    for row in connection.execute(
        "SELECT f.observation_row_id,f.external_identity_key,f.fact_kind,f.noncandidate_reason "
        "FROM SourceStructuredFacts f WHERE f.observation_row_id IS NOT NULL"
    ):
        structured[row[0]] = row[1:]
    components = defaultdict(list)
    for row, role, amount in connection.execute(
        "SELECT row_id,role,amount_minor FROM SourceObservationComponents ORDER BY row_id,ordinal"
    ):
        components[row].append((role, amount))
    result = {}
    dimensions = defaultdict(list)
    for fact_id, field_role, value in connection.execute(
        "SELECT fact_id,role,value_text FROM SourceStructuredFields WHERE role IN "
        "('security_id','security_id_type','security_name','contribution_source','fund_subaccount',"
        "'security_subaccount','plan_id','plan_wrapper_id','transaction_type') ORDER BY fact_id,role,value_text"
    ):
        dimensions[fact_id].append((field_role, value))
    for row in connection.execute(
        "SELECT " + REFERENCE_SQL + ",o.row_id,lower(hex(s.sha256)),s.suffix,x.parser_id,"
        "o.observed_date,o.date_role,o.amount_minor,o.description_text,d.draft_id,"
        "f.start_iso,f.end_iso,z.balance_scope,COALESCE(a.role,'effective'),COALESCE(a.preferred,0),"
        "a.revision_id FROM SourceObservations o"
        + OBSERVATION_JOINS
        + "JOIN SourceFacts f ON f.extraction_id=x.id JOIN SourceSections z ON z.section_id=o.section_id "
        "LEFT JOIN DraftTransactions d ON d.row_id=o.row_id "
        "LEFT JOIN CurrentEvidenceAuthorityRows a ON a.fact_id=o.row_id WHERE o.row_role='activity'"
    ):
        (
            reference,
            local,
            source,
            suffix,
            parser,
            day,
            role,
            amount,
            description,
            draft,
            start,
            end,
            scope,
            authority,
            preferred,
            revision,
        ) = row
        account = accounts.get(bindings.get(reference))
        if account is None:
            continue
        identity, _kind, noncandidate = structured.get(local, (None, None, None))
        if local in legacy_support:
            authority = "supporting"
        result[reference] = {
            "local": local,
            "account": store.canonical_account_id(account.id),
            "account_name": account.name,
            "scope": account.tracking_scope,
            "currency": "USD",
            "start": start or day,
            "end": end or day,
            "external": identity,
            "signature": (amount, day, role, "USD", tuple(components[local])),
            "revision": revision,
            "legacy_support": local in legacy_support,
            "fact": EvidenceAuthorityFact(
                reference,
                source,
                "monetary_activity",
                day,
                role,
                amount,
                "USD",
                description,
                draft,
                local in pinned,
                authority,
                bool(preferred),
                noncandidate,
                _label(parser, suffix),
            ),
        }
    # Linked cash facts are supporting provenance of the original observation,
    # never a second selectable monetary occurrence.
    for row in connection.execute(
        "SELECT " + REFERENCE_SQL + ",o.fact_id,lower(hex(s.sha256)),s.suffix,x.parser_id,"
        "o.fact_kind,o.primary_date,o.primary_date_role,o.amount_minor,o.currency,o.record_type,"
        "o.period_start,o.period_end,o.external_identity_key,o.noncandidate_reason,"
        "COALESCE(a.role,'effective'),COALESCE(a.preferred,0),a.revision_id,ac.key,ac.name,ac.tracking_scope "
        "FROM SourceStructuredFacts o JOIN SourceFactNodes n ON n.node_id=o.fact_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN CurrentExtractions h ON h.extraction_id=x.id "
        "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account "
        "AND b.source_identity_form=o.source_account_form "
        "LEFT JOIN FileAccountAssertions ff ON ff.extraction_id=x.id "
        "LEFT JOIN Accounts ac ON ac.id=COALESCE(b.ledger_account_id,"
        "CASE WHEN o.source_account IS NULL THEN ff.ledger_account_id END) "
        "LEFT JOIN CurrentEvidenceAuthorityRows a ON a.fact_id=o.fact_id "
        "WHERE o.observation_row_id IS NULL"
    ):
        (
            reference,
            local,
            source,
            suffix,
            parser,
            kind,
            day,
            role,
            amount,
            currency,
            description,
            start,
            end,
            external,
            reason,
            authority,
            preferred,
            revision,
            account,
            name,
            scope,
        ) = row
        if account is None:
            continue
        result[reference] = {
            "local": local,
            "account": store.canonical_account_id(account),
            "account_name": name,
            "scope": scope,
            "currency": currency,
            "start": start or day,
            "end": end or day,
            "external": external,
            "signature": (amount, day, role, currency),
            "dimensions": tuple(dimensions[local]),
            "revision": revision,
            "fact": EvidenceAuthorityFact(
                reference,
                source,
                kind,
                day,
                role,
                amount,
                currency,
                description,
                None,
                local in pinned,
                authority,
                bool(preferred),
                reason,
                _label(parser, suffix),
            ),
        }
    return result


def _label(parser, suffix):
    provider = "Vanguard" if "vanguard" in parser.lower() else "Fidelity" if "fidelity" in parser.lower() else None
    return f"{provider + ' ' if provider else ''}{suffix[1:].upper()} source"


def groups(store):
    return store._read_snapshot_cached("evidence_authority_groups", lambda: _groups(store))


def _connected_fact_sets(links):
    """Union candidate sets without expanding dense occurrence-pair edges."""
    parents = {}

    def root(identifier):
        while parents[identifier] != identifier:
            parents[identifier] = parents[parents[identifier]]
            identifier = parents[identifier]
        return identifier

    for identifiers in links:
        identifiers = tuple(identifiers)
        if not identifiers:
            continue
        for identifier in identifiers:
            parents.setdefault(identifier, identifier)
        retained = root(identifiers[0])
        for identifier in identifiers[1:]:
            parents[root(identifier)] = retained
    result = defaultdict(set)
    for identifier in parents:
        result[root(identifier)].add(identifier)
    return tuple(result[key] for key in sorted(result))


def _groups(store):
    data = records(store)
    legacy = {
        tuple(sorted((left, right))): decision
        for left, right, decision in store.connection.execute(
            "SELECT r.left_row_id,r.right_row_id,r.decision FROM SourceOverlapReviews r WHERE NOT EXISTS("
            "SELECT 1 FROM SourceOverlapReviews n WHERE n.left_row_id=r.left_row_id AND n.right_row_id=r.right_row_id "
            "AND n.revision_id>r.revision_id)"
        )
    }
    cohorts = defaultdict(lambda: defaultdict(list))
    for reference, item in data.items():
        fact = item["fact"]
        semantic = (
            ()
            if fact.fact_kind == "monetary_activity"
            else (fact.date, fact.date_role, fact.description, item.get("dimensions", ()))
        )
        if fact.fact_kind in {"position", "security_activity"} and not any(
            role in {"security_id", "security_name"} and value for role, value in item.get("dimensions", ())
        ):
            # An unnamed investment cannot be guessed to be the same fund.
            semantic = (*semantic, reference)
        cohorts[item["account"], fact.fact_kind, item["currency"], item["scope"], semantic][fact.source_sha256].append(
            reference
        )
    output = []
    for (account, kind, _currency, _scope, semantic), sources in sorted(cohorts.items(), key=lambda item: str(item[0])):
        intervals = []
        for source, identifiers in sources.items():
            starts = [data[i]["start"] for i in identifiers if data[i]["start"] is not None]
            ends = [data[i]["end"] for i in identifiers if data[i]["end"] is not None]
            if starts and ends:
                intervals.append((min(starts), max(ends), source, identifiers))
            elif kind != "monetary_activity":
                # Undated same-purpose observations may be explicitly compared,
                # with unknown timing; they never receive an automatic choice.
                intervals.append(("", "", source, identifiers))
        # Connected overlapping source windows, linear after sorting. Unknown
        # windows remain visible through ordinary source inspection, not guessed.
        components, active, edge = [], [], None
        for start, end, source, identifiers in sorted(intervals):
            if edge is not None and start > edge:
                components.append(active)
                active, edge = [], None
            active.append((start, end, source, identifiers))
            edge = max(edge or end, end)
        if active:
            components.append(active)
        if kind == "monetary_activity" and len(components) > 1:
            # A provider/account transaction identity is independent of an
            # export's requested window. It can reveal a changed date outside
            # intersecting windows, but never authorizes a changed signature.
            by_source = {
                source: ordinal for ordinal, component in enumerate(components) for _s, _e, source, _ids in component
            }
            provider_components = defaultdict(set)
            for identifiers in sources.values():
                for identifier in identifiers:
                    item = data[identifier]
                    source = item["fact"].source_sha256
                    if item["external"] is not None and source in by_source:
                        provider_components[item["external"]].add(by_source[source])
            links = [(ordinal,) for ordinal in range(len(components))]
            links.extend(tuple(indices) for indices in provider_components.values())
            components = [
                [item for ordinal in sorted(indices) for item in components[ordinal]]
                for indices in _connected_fact_sets(links)
            ]
        for component in components:
            if len(component) < 2:
                continue
            all_ids = tuple(i for _s, _e, _src, ids in component for i in ids)
            windows = {source: (start, end) for start, end, source, _ids in component}
            links = []

            keys = defaultdict(list)
            for identifier in all_ids:
                item = data[identifier]
                fact = item["fact"]
                if item["external"] is not None and (kind == "monetary_activity" or fact.date is not None):
                    extra = (
                        ()
                        if kind == "monetary_activity"
                        else (fact.date, fact.date_role, fact.description, fact.currency)
                    )
                    keys[("provider", item["external"], extra)].append(identifier)
                if kind == "monetary_activity" and fact.date is not None and fact.amount_minor is not None:
                    start, end = windows[fact.source_sha256]
                    if start <= fact.date <= end:
                        keys[("content", fact.date, fact.amount_minor, fact.currency)].append(identifier)
                        description = " ".join(fact.description.split()).casefold()
                        if description:
                            keys[("changed_amount", fact.date, description, fact.currency)].append(identifier)
                            keys[("changed_date", description, fact.amount_minor, fact.currency)].append(identifier)
                if item["revision"] is not None:
                    keys[("decision", item["revision"])].append(identifier)
                if kind != "monetary_activity":
                    keys[("manual_observation", semantic)].append(identifier)
            for key, matches in keys.items():
                if len({data[i]["fact"].source_sha256 for i in matches}) > 1:
                    if key[0] != "changed_date":
                        links.append(tuple(matches))
                    else:
                        by_day = defaultdict(list)
                        for identifier in matches:
                            by_day[data[identifier]["fact"].date].append(identifier)
                        days = sorted(by_day)
                        for offset, left_day in enumerate(days):
                            for right_day in days[offset + 1 :]:
                                if (date.fromisoformat(right_day) - date.fromisoformat(left_day)).days > 7:
                                    break
                                sides = []
                                for day in (left_day, right_day):
                                    sides.append(
                                        tuple(
                                            i
                                            for i in by_day[day]
                                            if windows[data[i]["fact"].source_sha256][0] <= left_day
                                            and windows[data[i]["fact"].source_sha256][1] >= right_day
                                        )
                                    )
                                if (
                                    all(sides)
                                    and len({data[i]["fact"].source_sha256 for side in sides for i in side}) > 1
                                ):
                                    links.append((*sides[0], *sides[1]))
            # Aggregate comparisons use only the actual pairwise overlap. Equal
            # whole-file totals cannot consume unique activity outside it.
            if kind == "monetary_activity":
                by_window = defaultdict(set)
                for start, end, source, _ids in component:
                    by_window[start, end].add(source)
                shared_scopes = defaultdict(set)
                ordered_windows = sorted(by_window)
                for offset, (start, end) in enumerate(ordered_windows):
                    if len(by_window[start, end]) > 1:
                        shared_scopes[start, end].update(by_window[start, end])
                    for other_start, other_end in ordered_windows[offset + 1 :]:
                        if other_start > end:
                            break
                        shared_scopes[other_start, min(end, other_end)].update(
                            by_window[start, end] | by_window[other_start, other_end]
                        )
                for (start, end), eligible_sources in shared_scopes.items():
                    totals = defaultdict(list)
                    for _s, _e, source, identifiers in component:
                        if source not in eligible_sources:
                            continue
                        scoped = tuple(
                            i
                            for i in identifiers
                            if data[i]["fact"].date is not None and start <= data[i]["fact"].date <= end
                        )
                        amounts = [data[i]["fact"].amount_minor for i in scoped]
                        if scoped and all(type(a) is int for a in amounts):
                            totals[sum(a for a in amounts if a > 0), sum(a for a in amounts if a < 0)].append(scoped)
                    for equal_sets in totals.values():
                        if len(equal_sets) > 1:
                            links.append(tuple(i for identifiers in equal_sets for i in identifiers))
            for related in _connected_fact_sets(links):
                identifiers = tuple(sorted(related))
                if not identifiers:
                    continue
                facts = tuple(data[i]["fact"] for i in identifiers)
                group_id = hashlib.sha256((account + ":" + kind + ":" + ":".join(identifiers)).encode()).hexdigest()
                revisions = {data[i]["revision"] for i in identifiers}
                resolved = None not in revisions and len(revisions) == 1
                legacy_edge_count = 0
                legacy_decided = 0
                legacy_covered = set()
                for key, matches in keys.items():
                    if key[0] != "content":
                        continue
                    matches = tuple(i for i in matches if i in related)
                    counts = defaultdict(int)
                    for identifier in matches:
                        counts[data[identifier]["fact"].source_sha256] += 1
                    edges = (len(matches) ** 2 - sum(n * n for n in counts.values())) // 2
                    legacy_edge_count += edges
                    if edges:
                        legacy_covered.update(matches)
                by_local = {data[i]["local"]: i for i in identifiers}
                for (left, right), decision in legacy.items():
                    if decision not in {"repeat", "distinct"} or left not in by_local or right not in by_local:
                        continue
                    a, b = (data[by_local[i]]["fact"] for i in (left, right))
                    if a.source_sha256 != b.source_sha256 and (a.date, a.amount_minor) == (b.date, b.amount_minor):
                        legacy_decided += 1
                legacy_resolved = (
                    bool(legacy_edge_count)
                    and legacy_decided == legacy_edge_count
                    and set(identifiers) <= legacy_covered
                )
                preferred = tuple(f.fact_id for f in facts if f.preferred)
                reason = "Retained explicit evidence choice."
                if not preferred:
                    # More located records is a useful detail default, not proof of
                    # identity/completeness and never automatic posting authority.
                    winner = max(component, key=lambda c: (len(set(c[3]) & related), c[2]))
                    preferred = tuple(sorted(set(winner[3]) & related))
                    reason = "More detailed records in this account and period; confirm represented activity."
                origins = (
                    store._read_snapshot_cached(
                        "evidence_authority_origins",
                        lambda: dict(
                            store.connection.execute(
                                "SELECT r.revision_id,q.origin FROM EvidenceAuthorityRevisions r JOIN EvidenceAuthorityRequests q "
                                "ON q.request_id=r.request_id"
                            )
                        ),
                    )
                    if resolved
                    else {}
                )
                automatic = resolved and origins.get(next(iter(revisions))) == "provider_identity"
                state = (
                    "automatic"
                    if automatic
                    else "resolved"
                    if resolved
                    else "legacy"
                    if legacy_resolved
                    else "protected"
                    if any(f.pinned for f in facts)
                    else "pending"
                )
                prior_effective = tuple(
                    f.fact_id
                    for f in facts
                    if f.current_role == "effective" and data[f.fact_id]["revision"] is not None
                )
                pinned_effective = tuple(f.fact_id for f in facts if f.pinned and f.current_role == "effective")
                if resolved or legacy_resolved:
                    current_ids = tuple(f.fact_id for f in facts if f.current_role == "effective")
                elif prior_effective or pinned_effective:
                    current_ids = tuple(sorted(set(prior_effective) | set(pinned_effective)))
                else:
                    oldest_source = min(facts, key=lambda f: data[f.fact_id]["local"]).source_sha256
                    current_ids = tuple(
                        f.fact_id for f in facts if f.source_sha256 == oldest_source and f.current_role == "effective"
                    )
                output.append(
                    EvidenceAuthorityGroup(
                        group_id,
                        account,
                        data[identifiers[0]]["account_name"],
                        kind,
                        min((f.date for f in facts if f.date), default=None),
                        max((f.date for f in facts if f.date), default=None),
                        facts,
                        state,
                        preferred,
                        reason,
                        (
                            "Equal values or matching endpoints do not establish complete history.",
                            "Within overlapping source windows, same-date description or equal description/amount within seven days can indicate changed evidence; review is required and no automatic identity is inferred.",
                            "Source controls and positions retain their own fact scope; no journals are changed.",
                            *(
                                (
                                    "Observation date is unknown; this choice establishes no position date or complete coverage.",
                                )
                                if not facts[0].date
                                else ()
                            ),
                        ),
                        current_ids,
                    )
                )
    return tuple(output)


def snapshot(store, *, account_id=None, source_sha256=None):
    from parsetrail.core.transfer_batch import profile_identity

    selected = tuple(
        g
        for g in groups(store)
        if (account_id is None or g.account_id == store.canonical_account_id(account_id))
        and (source_sha256 is None or any(f.source_sha256 == source_sha256 for f in g.facts))
    )
    data = records(store)
    grouped = defaultdict(list)
    for group in selected:
        for source in {f.source_sha256 for f in group.facts}:
            grouped[source].append(group)
    by_source = defaultdict(list)
    for item in data.values():
        fact = item["fact"]
        if (source_sha256 is None or fact.source_sha256 == source_sha256) and (
            account_id is None or item["account"] == store.canonical_account_id(account_id)
        ):
            by_source[fact.source_sha256].append(fact)
    summaries = []
    for source, facts in sorted(by_source.items()):
        pending_groups = tuple(g for g in grouped[source] if g.state in {"pending", "protected"})
        pending = {f.fact_id for g in pending_groups for f in g.facts if f.source_sha256 == source}
        automatic = {
            f.fact_id
            for g in grouped[source]
            if g.state == "automatic"
            for f in g.facts
            if f.source_sha256 == source and f.current_role == "supporting"
        }
        cash = tuple(f for f in facts if f.draft_id is not None)
        summaries.append(
            EvidenceAuthorityImportSummary(
                source,
                sum(f.current_role == "effective" and f.fact_id not in pending for f in cash),
                sum(f.current_role == "supporting" for f in cash),
                len(automatic),
                sum(f.fact_id in pending for f in cash),
                len(pending_groups),
                len(
                    {f.fact_id for g in grouped[source] for f in g.facts if f.pinned and f.current_role == "effective"}
                ),
                sum(f.draft_id is None for f in facts),
            )
        )
    return EvidenceAuthoritySnapshot(selected, basis(store), profile_identity(store), import_summaries=tuple(summaries))


def posting_blocks(store, row_ids):
    data = records(store)
    blocks = {}
    selected = set(row_ids)
    for reference in selected:
        item = data.get(reference)
        if item and item["fact"].current_role == "supporting":
            blocks[reference] = "Supporting evidence has no independent monetary capacity."
    for group in groups(store):
        if group.fact_kind != "monetary_activity" or group.state in {"resolved", "automatic", "legacy"}:
            continue
        for fact in group.facts:
            # Saved money remains correct/correctable. New competing evidence
            # cannot independently consume it before an explicit choice.
            if fact.fact_id in selected and not fact.pinned:
                blocks[fact.fact_id] = "Overlapping evidence needs an evidence choice before new posting."
    return blocks


def supporting_ids(store):
    return frozenset(key for key, item in records(store).items() if item["fact"].current_role == "supporting")


def explicit_supporting_local_ids(store):
    return store._read_snapshot_cached(
        "explicit_authority_support",
        lambda: frozenset(
            row[0]
            for row in store.connection.execute(
                "SELECT fact_id FROM CurrentEvidenceAuthorityRows WHERE role='supporting'"
            )
        ),
    )


def has_multiple_sources(store):
    return store._read_snapshot_cached(
        "authority_multi_source",
        lambda: len(store.connection.execute("SELECT source_id FROM CurrentExtractions LIMIT 2").fetchall()) > 1,
    )


def read_policy(store):
    """Distilled read exclusions and unknowns; never financial write authority.

    Pending new alternatives remain discoverable in evidence choices. The
    previous basis stays represented once, with unresolved periods qualified.
    Legacy occurrence decisions keep their existing report semantics.
    """
    data = records(store)
    excluded = {
        item["local"]
        for item in data.values()
        if item["revision"] is not None and item["fact"].current_role == "supporting"
    }
    unknown = set()
    for group in groups(store):
        if group.fact_kind != "monetary_activity" or group.state in {"resolved", "automatic", "legacy"}:
            continue
        current = set(group.current_fact_ids)
        for fact in group.facts:
            if fact.fact_id in current:
                unknown.add(data[fact.fact_id]["local"])
            else:
                excluded.add(data[fact.fact_id]["local"])
    return frozenset(excluded), frozenset(unknown)


def guard_scope_change(store, *, source_sha256=None, account_ids=()):
    """Explicit refusal until a scoped choice correction workflow is available."""
    args = []
    where = []
    if source_sha256 is not None:
        where.append("s.sha256=?")
        args.append(bytes.fromhex(source_sha256))
    if account_ids:
        import json

        members = tuple(dict.fromkeys(member for a in account_ids for member in store.account_members(a)))
        where.append("ac.key IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(members))
    if not where:
        return
    if store.connection.execute(
        "SELECT 1 FROM CurrentEvidenceAuthorityRows a JOIN SourceFactNodes n ON n.node_id=a.fact_id "
        "JOIN SourceExtractions x ON x.id=n.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN EvidenceAuthorityRevisions r ON r.revision_id=a.revision_id "
        "JOIN EvidenceAuthoritySets t ON t.set_id=r.set_id JOIN Accounts ac ON ac.id=t.account_id WHERE "
        + " AND ".join(where)
        + " LIMIT 1",
        tuple(args),
    ).fetchone():
        from parsetrail.core.evidence_authority import _error

        raise _error("evidence_authority_scope_change_requires_review")
