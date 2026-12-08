"""Headless, explicit evidence-set choices over admitted relational facts.

An evidence choice never posts, transfers, reparents or corrects money. Stable
drafts own authored work; supporting source facts contribute no second capacity.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityFact:
    fact_id: str
    source_sha256: str
    fact_kind: str
    date: str | None
    date_role: str | None
    amount_minor: int | None
    currency: str | None
    description: str
    draft_id: int | None
    pinned: bool
    current_role: str
    preferred: bool = False
    noncandidate_reason: str | None = None
    source_label: str = ""


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityGroup:
    group_id: str
    account_id: str
    account_name: str
    fact_kind: str
    period_start: str | None
    period_end: str | None
    facts: tuple[EvidenceAuthorityFact, ...]
    state: str
    preferred_fact_ids: tuple[str, ...]
    preference_reason: str
    qualifications: tuple[str, ...] = ()
    current_fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EvidenceAuthoritySnapshot:
    groups: tuple[EvidenceAuthorityGroup, ...]
    basis_sha256: str
    profile_sha256: str
    qualifications: tuple[str, ...] = ()
    import_summaries: tuple[EvidenceAuthorityImportSummary, ...] = ()


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityImportSummary:
    source_sha256: str
    new_activity_count: int
    represented_activity_count: int
    automatic_activity_count: int
    pending_activity_count: int
    pending_choice_count: int
    saved_work_retained_count: int
    nonmonetary_fact_count: int


@dataclass(frozen=True, slots=True)
class EvidenceAuthoritySelection:
    group_id: str
    effective_fact_ids: tuple[str, ...]
    supporting_fact_ids: tuple[str, ...]
    preferred_fact_ids: tuple[str, ...] = ()
    acknowledge_differences: bool = False


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityImpact:
    group_id: str
    state: str
    effective_count: int
    supporting_count: int
    pinned_fact_ids: tuple[str, ...]
    effective_positive_minor: int
    effective_negative_minor: int
    supporting_positive_minor: int
    supporting_negative_minor: int
    qualifications: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityPreview:
    selections: tuple[EvidenceAuthoritySelection, ...]
    impacts: tuple[EvidenceAuthorityImpact, ...]
    blockers: tuple[str, ...]
    basis_sha256: str
    profile_sha256: str
    intent_sha256: str
    reason: str
    ui_protected_fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityReceipt:
    request_id: str
    revision_ids: tuple[int, ...]
    already_applied: bool = False


@dataclass(frozen=True, slots=True)
class EvidenceAuthorityHistory:
    group_id: str
    revision_id: int
    request_id: str
    reason: str
    origin: str
    effective_fact_ids: tuple[str, ...]
    supporting_fact_ids: tuple[str, ...]
    preferred_fact_ids: tuple[str, ...]
    created_at: str


def _error(message):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(message)


def _check(cancelled):
    if cancelled is not None and cancelled():
        raise _error("evidence_authority_cancelled")


def _intent(selections, reason, profile, ui_protected_fact_ids=()):
    values = [
        (s.group_id, s.effective_fact_ids, s.supporting_fact_ids, s.preferred_fact_ids, s.acknowledge_differences)
        for s in selections
    ]
    return hashlib.sha256(
        json.dumps(
            ("evidence-authority-1", profile, reason, values, ui_protected_fact_ids),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def preview(
    store,
    selections,
    *,
    reason,
    expected_basis_sha256,
    expected_profile_sha256,
    cancelled=None,
    ui_protected_fact_ids=(),
):
    from parsetrail.core.evidence_authority_reads import basis, groups, records
    from parsetrail.core.transfer_batch import profile_identity

    _check(cancelled)
    if expected_basis_sha256 != basis(store) or expected_profile_sha256 != profile_identity(store):
        raise _error("evidence_authority_changed_since_selection")
    if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
        raise _error("evidence_authority_reason_required")
    if type(selections) is not tuple or not 0 < len(selections) <= 2000:
        raise _error("evidence_authority_selection_invalid")
    current = {g.group_id: g for g in groups(store)}
    data = records(store)
    from collections import defaultdict

    active_members = defaultdict(set)
    for item in data.values():
        if item["revision"] is not None:
            active_members[item["revision"]].add(item["local"])
    if type(ui_protected_fact_ids) is not tuple or any(
        type(i) is not str or i not in data for i in ui_protected_fact_ids
    ):
        raise _error("evidence_authority_staged_scope_invalid")
    ui_protected_fact_ids = tuple(sorted(set(ui_protected_fact_ids)))
    normalized, impacts, blockers, selected_groups = [], [], [], set()
    for choice in selections:
        _check(cancelled)
        if (
            type(choice) is not EvidenceAuthoritySelection
            or choice.group_id not in current
            or choice.group_id in selected_groups
        ):
            raise _error("evidence_authority_selection_invalid")
        selected_groups.add(choice.group_id)
        group = current[choice.group_id]
        all_ids = {f.fact_id for f in group.facts}
        for ids in (choice.effective_fact_ids, choice.supporting_fact_ids, choice.preferred_fact_ids):
            if type(ids) is not tuple or any(type(i) is not str for i in ids) or len(set(ids)) != len(ids):
                raise _error("evidence_authority_selection_invalid")
        effective, supporting, preferred = map(
            set, (choice.effective_fact_ids, choice.supporting_fact_ids, choice.preferred_fact_ids)
        )
        if (
            not effective
            or effective & supporting
            or effective | supporting != all_ids
            or not preferred <= all_ids
            or type(choice.acknowledge_differences) is not bool
        ):
            raise _error("evidence_authority_selection_invalid")
        choice = EvidenceAuthoritySelection(
            choice.group_id,
            tuple(sorted(effective)),
            tuple(sorted(supporting)),
            tuple(sorted(preferred)),
            choice.acknowledge_differences,
        )
        normalized.append(choice)
        pinned = tuple(f.fact_id for f in group.facts if f.pinned and f.current_role != "supporting")
        removed = set(pinned) - effective
        if any(data[i].get("legacy_support", False) for i in effective):
            blockers.append(
                "A saved repeated-evidence decision keeps this row supporting. Correct that existing relationship before selecting it as effective evidence."
            )
        if set(ui_protected_fact_ids) & all_ids - effective:
            blockers.append(
                "Unsaved review choices depend on the original financial rows. Keep them effective or resolve the staged choices first."
            )
        if removed:
            blockers.append(
                "Saved reviews, tags or journal history pin the original financial rows. Keep them effective and add supporting evidence; use the existing correction or withdrawal workflow where supported."
            )

        def totals(ids):
            amounts = [data[i]["fact"].amount_minor for i in ids]
            return sum(a for a in amounts if type(a) is int and a > 0), sum(
                a for a in amounts if type(a) is int and a < 0
            )

        ep, en = totals(effective)
        sp, sn = totals(supporting)
        notes = ["Supporting facts add no monetary capacity. Original source controls and journals are retained."]
        effective_signatures = {data[i]["signature"] for i in effective}
        same_signatures = all(data[i]["signature"] in effective_signatures for i in supporting)
        changed = bool(supporting) and ((ep, en) != (sp, sn) or not same_signatures)
        if changed:
            notes.append(
                "Counts, amounts, dates or detail differ. Matching totals do not prove that the selected sets represent the same activity."
            )
            if not pinned and not same_signatures and not choice.acknowledge_differences:
                blockers.append(
                    "Review the differing amounts, dates and granularity and acknowledge the selected economic activity before changing unreviewed evidence."
                )
        # A prior set must move as a complete set, never leave shadowed members
        # granting capacity under an unrelated retained head.
        local_ids = {data[i]["local"] for i in all_ids}
        revisions = {data[i]["revision"] for i in all_ids if data[i]["revision"] is not None}
        for revision in revisions:
            prior = active_members[revision]
            if not prior <= local_ids:
                blockers.append("The selection must include every still-active member of its earlier evidence choice.")
        state = (
            "protected_impact"
            if removed
            else "benign_enrichment"
            if pinned
            else "distinct"
            if not supporting
            else "unreviewed_replacement"
        )
        impacts.append(
            EvidenceAuthorityImpact(
                group.group_id, state, len(effective), len(supporting), pinned, ep, en, sp, sn, tuple(notes)
            )
        )
    normalized = tuple(sorted(normalized, key=lambda s: s.group_id))
    return EvidenceAuthorityPreview(
        normalized,
        tuple(sorted(impacts, key=lambda i: i.group_id)),
        tuple(dict.fromkeys(blockers)),
        expected_basis_sha256,
        expected_profile_sha256,
        _intent(normalized, reason.strip(), store.profile_identity(), ui_protected_fact_ids),
        reason.strip(),
        ui_protected_fact_ids,
    )


def apply(store, submitted, *, request_id, cancelled=None, _origin="manual"):
    from parsetrail.core.evidence_authority_reads import groups, records
    from parsetrail.core.transfer_batch import profile_identity

    _check(cancelled)
    if type(submitted) is not EvidenceAuthorityPreview or type(request_id) is not str or not 0 < len(request_id) <= 200:
        raise _error("evidence_authority_request_invalid")
    digest = _intent(submitted.selections, submitted.reason, store.profile_identity(), submitted.ui_protected_fact_ids)
    if digest != submitted.intent_sha256 or submitted.profile_sha256 != profile_identity(store):
        raise _error("evidence_authority_request_invalid")
    existing = store.connection.execute(
        "SELECT intent_sha256 FROM EvidenceAuthorityRequests WHERE request_id=?", (request_id,)
    ).fetchone()
    if existing is not None:
        if existing != (bytes.fromhex(digest),):
            raise _error("evidence_authority_request_changed")
        if store.connection.execute(
            "SELECT 1 FROM EvidenceAuthorityMembers m JOIN EvidenceAuthorityRevisions r ON r.revision_id=m.revision_id "
            "LEFT JOIN CurrentEvidenceAuthorityRows c ON c.fact_id=m.fact_id WHERE r.request_id=? AND "
            "(c.revision_id IS NOT m.revision_id OR c.role IS NOT m.role OR c.preferred IS NOT m.preferred) LIMIT 1",
            (request_id,),
        ).fetchone():
            raise _error("evidence_authority_request_superseded")
        return EvidenceAuthorityReceipt(
            request_id,
            tuple(
                r[0]
                for r in store.connection.execute(
                    "SELECT revision_id FROM EvidenceAuthorityRevisions WHERE request_id=? ORDER BY revision_id",
                    (request_id,),
                )
            ),
            True,
        )
    fresh = preview(
        store,
        submitted.selections,
        reason=submitted.reason,
        expected_basis_sha256=submitted.basis_sha256,
        expected_profile_sha256=submitted.profile_sha256,
        cancelled=cancelled,
        ui_protected_fact_ids=submitted.ui_protected_fact_ids,
    )
    if fresh != submitted:
        raise _error("evidence_authority_changed_since_selection")
    if fresh.blockers:
        raise _error("evidence_authority_impact_review_required")
    data = records(store)
    current = {g.group_id: g for g in groups(store)}
    revisions = []
    with store._atomic_write("evidence_authority_apply"):
        store.connection.execute(
            "INSERT INTO EvidenceAuthorityRequests(request_id,intent_sha256,basis_sha256,reason,origin) VALUES (?,?,?,?,?)",
            (request_id, bytes.fromhex(digest), bytes.fromhex(fresh.basis_sha256), fresh.reason, _origin),
        )
        store.connection.executemany(
            "INSERT INTO EvidenceAuthorityRequestProtections VALUES (?,?)",
            ((request_id, data[i]["local"]) for i in submitted.ui_protected_fact_ids),
        )
        for selection in fresh.selections:
            _check(cancelled)
            group = current[selection.group_id]
            account = store.connection.execute(
                "SELECT id,currency,tracking_scope FROM Accounts WHERE key=?", (group.account_id,)
            ).fetchone()
            store.connection.execute(
                "INSERT OR IGNORE INTO EvidenceAuthoritySets(key,account_id,fact_kind,currency,tracking_scope,period_start,period_end) VALUES (?,?,?,?,?,?,?)",
                (
                    group.group_id,
                    account[0],
                    group.fact_kind,
                    data[group.facts[0].fact_id]["currency"] or "unknown",
                    account[2],
                    group.period_start,
                    group.period_end,
                ),
            )
            set_id = store.connection.execute(
                "SELECT set_id FROM EvidenceAuthoritySets WHERE key=?", (group.group_id,)
            ).fetchone()[0]
            prior = store.connection.execute(
                "SELECT max(revision_id) FROM EvidenceAuthorityRevisions WHERE set_id=?", (set_id,)
            ).fetchone()[0]
            revision = store.connection.execute(
                "INSERT INTO EvidenceAuthorityRevisions(set_id,prior_revision_id,request_id,acknowledge_differences) VALUES (?,?,?,?) RETURNING revision_id",
                (set_id, prior, request_id, int(selection.acknowledge_differences)),
            ).fetchone()[0]
            revisions.append(revision)
            for role, identifiers in (
                ("effective", selection.effective_fact_ids),
                ("supporting", selection.supporting_fact_ids),
            ):
                members = [
                    (revision, data[i]["local"], role, int(i in selection.preferred_fact_ids)) for i in identifiers
                ]
                store.connection.executemany("INSERT INTO EvidenceAuthorityMembers VALUES (?,?,?,?)", members)
                store.connection.executemany(
                    "INSERT INTO CurrentEvidenceAuthorityRows(fact_id,revision_id,role,preferred) VALUES (?,?,?,?) "
                    "ON CONFLICT(fact_id) DO UPDATE SET revision_id=excluded.revision_id,role=excluded.role,preferred=excluded.preferred",
                    ((local, rev, r, pref) for rev, local, r, pref in members),
                )
        _check(cancelled)
        validate(store)
    return EvidenceAuthorityReceipt(request_id, tuple(revisions))


def history(store, group_id=None):
    sql = (
        "SELECT s.key,r.revision_id,q.request_id,q.reason,q.origin,q.created_at FROM EvidenceAuthorityRevisions r "
        "JOIN EvidenceAuthoritySets s ON s.set_id=r.set_id JOIN EvidenceAuthorityRequests q ON q.request_id=r.request_id"
    )
    args = ()
    if group_id is not None:
        from parsetrail.core.evidence_authority_reads import groups, records

        current = next((g for g in groups(store) if g.group_id == group_id), None)
        if current is None:
            sql += " WHERE s.key=?"
            args = (group_id,)
        else:
            data = records(store)
            sql += (
                " WHERE s.key=? OR EXISTS(SELECT 1 FROM EvidenceAuthorityMembers m "
                "WHERE m.revision_id=r.revision_id AND m.fact_id IN (SELECT value FROM json_each(?)))"
            )
            args = (group_id, json.dumps(tuple(data[f.fact_id]["local"] for f in current.facts)))
    members = _historical_members(store)
    return tuple(
        EvidenceAuthorityHistory(
            key,
            revision,
            request,
            reason,
            origin,
            tuple(i for i, role, _pref in members[revision] if role == "effective"),
            tuple(i for i, role, _pref in members[revision] if role == "supporting"),
            tuple(i for i, _role, pref in members[revision] if pref),
            created,
        )
        for key, revision, request, reason, origin, created in store.connection.execute(
            sql + " ORDER BY r.revision_id", args
        )
    )


def _historical_members(store):
    from collections import defaultdict

    result = defaultdict(list)
    for revision, reference, role, preferred in store.connection.execute(
        "SELECT m.revision_id,'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)),"
        "m.role,m.preferred FROM EvidenceAuthorityMembers m JOIN SourceFactNodes n ON n.node_id=m.fact_id "
        "JOIN SourceExtractions x ON x.id=n.extraction_id JOIN Sources s ON s.id=x.source_id ORDER BY m.revision_id,2"
    ):
        result[revision].append((reference, role, bool(preferred)))
    return result


def validate(store):
    """Independently compare the projection and every immutable request intent."""
    connection = store.connection
    expected = connection.execute(
        "SELECT m.fact_id,m.revision_id,m.role,m.preferred FROM EvidenceAuthorityMembers m "
        "WHERE NOT EXISTS(SELECT 1 FROM EvidenceAuthorityMembers n WHERE n.fact_id=m.fact_id AND n.revision_id>m.revision_id) "
        "ORDER BY m.fact_id"
    ).fetchall()
    actual = connection.execute(
        "SELECT fact_id,revision_id,role,preferred FROM CurrentEvidenceAuthorityRows ORDER BY fact_id"
    ).fetchall()
    if actual != expected:
        raise _error("evidence_authority_projection_integrity")
    from parsetrail.core.evidence_authority_reads import records

    by_local = {item["local"]: item for item in records(store).values()}
    for local, account, kind, currency, scope in connection.execute(
        "SELECT a.fact_id,ac.key,s.fact_kind,s.currency,s.tracking_scope FROM CurrentEvidenceAuthorityRows a "
        "JOIN EvidenceAuthorityRevisions r ON r.revision_id=a.revision_id JOIN EvidenceAuthoritySets s ON s.set_id=r.set_id "
        "JOIN Accounts ac ON ac.id=s.account_id"
    ):
        item = by_local.get(local)
        if item is None or (item["account"], item["fact"].fact_kind, item["currency"] or "unknown", item["scope"]) != (
            store.canonical_account_id(account),
            kind,
            currency,
            scope,
        ):
            raise _error("evidence_authority_scope_integrity")
    members = _historical_members(store)
    for request, intent, reason in connection.execute(
        "SELECT request_id,intent_sha256,reason FROM EvidenceAuthorityRequests"
    ):
        selections = []
        for revision, key, ack in connection.execute(
            "SELECT r.revision_id,s.key,r.acknowledge_differences FROM EvidenceAuthorityRevisions r "
            "JOIN EvidenceAuthoritySets s ON s.set_id=r.set_id WHERE r.request_id=? ORDER BY s.key",
            (request,),
        ):
            rows = members[revision]
            if not rows or not any(role == "effective" for _i, role, _p in rows):
                raise _error("evidence_authority_history_integrity")
            selections.append(
                EvidenceAuthoritySelection(
                    key,
                    tuple(i for i, role, _p in rows if role == "effective"),
                    tuple(i for i, role, _p in rows if role == "supporting"),
                    tuple(i for i, _r, preferred in rows if preferred),
                    bool(ack),
                )
            )
        protections = tuple(
            row[0]
            for row in connection.execute(
                "SELECT 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
                "FROM EvidenceAuthorityRequestProtections p JOIN SourceFactNodes n ON n.node_id=p.fact_id "
                "JOIN SourceExtractions x ON x.id=n.extraction_id JOIN Sources s ON s.id=x.source_id "
                "WHERE p.request_id=? ORDER BY 1",
                (request,),
            )
        )
        if (
            not selections
            or bytes.fromhex(_intent(tuple(selections), reason, store.profile_identity(), protections)) != intent
        ):
            raise _error("evidence_authority_history_integrity")
    # The choice cannot remove actively consumed source capacity.
    if connection.execute(
        "SELECT 1 FROM CurrentEvidenceAuthorityRows a JOIN CurrentSourceConsumption c "
        "ON c.row_id=a.fact_id WHERE a.role='supporting' AND c.amount_minor<>0 LIMIT 1"
    ).fetchone():
        raise _error("evidence_authority_active_support_integrity")


def automatic_choices(store, *, cancelled=None):
    """Only provider-qualified, unambiguous, exact unreviewed equivalence."""
    from collections import defaultdict

    from parsetrail.core.evidence_authority_reads import basis, groups, records
    from parsetrail.core.transfer_batch import profile_identity

    data = records(store)
    selections = []
    for group in groups(store):
        if (
            group.state != "pending"
            or group.fact_kind != "monetary_activity"
            or any(f.pinned or f.draft_id is None or f.currency != "USD" for f in group.facts)
        ):
            continue
        cohorts = defaultdict(list)
        for fact in group.facts:
            cohorts[data[fact.fact_id]["external"]].append(fact)
        if None in cohorts:
            continue
        retained, supporting = [], []
        for _identity, facts in cohorts.items():
            if (
                len({f.source_sha256 for f in facts}) != len(facts)
                or len({data[f.fact_id]["signature"] for f in facts}) != 1
                or any(f.noncandidate_reason not in {None, "projected_cash_observation"} for f in facts)
            ):
                break
            ordered = sorted(facts, key=lambda f: (f.current_role == "supporting", data[f.fact_id]["local"]))
            retained.append(ordered[0].fact_id)
            supporting.extend(f.fact_id for f in ordered[1:])
        else:
            if supporting:
                selections.append(
                    EvidenceAuthoritySelection(group.group_id, tuple(retained), tuple(supporting), tuple(retained))
                )
    if not selections:
        return None
    proposal = preview(
        store,
        tuple(selections),
        reason="Exact unambiguous provider/account transaction identity and financial signature; no authored work.",
        expected_basis_sha256=basis(store),
        expected_profile_sha256=profile_identity(store),
        cancelled=cancelled,
    )
    if proposal.blockers:
        return None
    return apply(
        store,
        proposal,
        request_id="provider:" + proposal.intent_sha256,
        cancelled=cancelled,
        _origin="provider_identity",
    )
