"""Transfer decision history and complete, revision-independent evidence groups."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from parsetrail.core.command_serialization import command_json_default
from parsetrail.core.resolution import error, now, reason_text
from parsetrail.core.storage_ids import digest_bytes, entity_ids

RULE = "resolution-full-window-date-1"
MAX_COMPONENT_LEGS = 64
MAX_COMPONENT_EDGES = 512


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=command_json_default).encode()
    ).hexdigest()


@dataclass(frozen=True)
class ResolutionDecision:
    link_id: str
    origin: str
    protected: bool
    revision_id: int | None
    version: str
    acknowledged_evidence_sha256: str | None
    action: str = "historical"
    matching_rule: str = RULE
    max_day_gap: int = 7


@dataclass(frozen=True)
class ResolutionGroup:
    group_id: str
    item_ids: tuple[str, ...]
    candidate_keys: tuple[tuple[str, str], ...]
    proposed_keys: tuple[tuple[str, str], ...]
    current_link_ids: tuple[str, ...]
    status: str
    explanation: str
    evidence_sha256: str
    needs_review: bool = False
    candidate_evidence_sha256: str = ""


def read_decisions(store, history, *, all_revisions=False, link_id=None):
    """Unproven historical decisions are protected; text never establishes origin."""
    result = {
        link.link_id: ResolutionDecision(link.link_id, "historical", True, None, link.version, None) for link in history
    }
    seen = {}
    records = []
    for row in store.connection.execute(
        "SELECT d.revision_id,l.key,d.prior_revision_id,d.origin,d.protected,d.action,"
        "lower(hex(d.acknowledged_evidence_sha256)),d.matching_rule,d.max_day_gap,d.request_id,d.reason,"
        "lower(hex(d.authority_sha256)),lower(hex(d.record_sha256)),d.created_at FROM ResolutionDecisionRevisions d "
        "JOIN TransferResolutionLinks l ON l.link_id=d.link_id ORDER BY d.revision_id"
    ):
        (
            revision,
            link,
            prior,
            origin,
            protected,
            action,
            ack,
            rule,
            gap,
            request,
            reason,
            authority,
            version,
            created,
        ) = row
        previous = result.get(link)
        if (
            previous is None
            or prior != seen.get(link)
            or origin not in {"automatic", "manual", "historical"}
            or protected not in (0, 1)
            or action not in {"created", "keep", "pin", "unpin", "reconsider"}
            or (prior is not None and origin != previous.origin)
            or (action == "created" and prior is not None)
            or (action == "pin" and protected != 1)
            or (action == "unpin" and protected != 0)
            or (action in {"keep", "reconsider"} and bool(protected) != previous.protected)
            or (action != "created" and prior is None and origin != "historical")
            or rule != RULE
            or type(gap) is not int
            or not 0 <= gap <= 31
            or reason != reason_text(reason)
            or version != digest([*row[:12], created])
            or len(ack) != 64
            or not request
        ):
            raise error("resolution_decision_integrity")
        result[link] = ResolutionDecision(link, origin, bool(protected), revision, version, ack, action, rule, gap)
        records.append(result[link])
        seen[link] = revision
    return tuple(
        decision
        for decision in (records if all_revisions else result.values())
        if link_id is None or decision.link_id == link_id
    )


def append_decision(
    store, link_id, *, previous, origin, protected, action, evidence_sha256, gap, request_id, reason, authority_sha256
):
    if not store.connection.in_transaction:
        raise error("resolution_requires_transaction")
    reason = reason_text(reason)
    link = entity_ids(store.connection, "transfer_resolution", (link_id,))[link_id]
    prior = previous.revision_id if previous is not None else None
    revision = store.connection.execute(
        "SELECT COALESCE(MAX(revision_id),0)+1 FROM ResolutionDecisionRevisions"
    ).fetchone()[0]
    created = now(store)
    logical = [
        revision,
        link_id,
        prior,
        origin,
        int(protected),
        action,
        evidence_sha256,
        RULE,
        gap,
        request_id,
        reason,
        authority_sha256,
    ]
    version = digest([*logical, created])
    store.connection.execute(
        "INSERT INTO ResolutionDecisionRevisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            revision,
            link,
            prior,
            origin,
            int(protected),
            action,
            digest_bytes(evidence_sha256),
            RULE,
            gap,
            request_id,
            reason,
            digest_bytes(authority_sha256),
            digest_bytes(version),
            created,
        ),
    )
    return ResolutionDecision(link_id, origin, protected, revision, version, evidence_sha256, action, RULE, gap)


def groups_for_snapshot(store, snapshot, preferences, decisions, *, cancelled=None):
    """Full graph first, then protected choices constrain the exact proposal solver."""
    from parsetrail.core.bipartite_matching import maximum_weight_matching
    from parsetrail.core.ordinary_batch import check_cancelled
    from parsetrail.core.pending_transfers import read_history

    def check():
        check_cancelled(cancelled)

    items = {item.id: item for item in snapshot.items}
    candidates = {(pair.outgoing_id, pair.incoming_id): pair for pair in snapshot.candidates}
    current = {link.link_id: link for link in snapshot.links if link.status == "active"}
    modes = {decision.link_id: decision for decision in decisions}
    pending_versions = {"row:" + review.row_id: review.version for review in read_history(store)}
    adjacent = {}
    for outgoing, incoming in [*candidates, *((link.outgoing_id, link.incoming_id) for link in current.values())]:
        adjacent.setdefault(outgoing, set()).add(incoming)
        adjacent.setdefault(incoming, set()).add(outgoing)
    visible = set(adjacent) | {
        item.id for item in snapshot.items if item.status in {"unmatched", "unposted", "stale", "blocked"}
    }
    result, visited = [], set()
    for first in sorted(visible):
        if first in visited:
            continue
        check()
        waiting, members = [first], set()
        while waiting:
            identifier = waiting.pop()
            if identifier in members:
                continue
            members.add(identifier)
            waiting.extend(adjacent.get(identifier, ()) - members if identifier in adjacent else ())
        visited.update(members)
        member_ids = tuple(sorted(members))
        keys = tuple(sorted(key for key in candidates if key[0] in members))
        saved = tuple(sorted(link_id for link_id, link in current.items() if link.outgoing_id in members))
        group_id = digest(["resolution-group-1", member_ids])
        # No global revision, acknowledgment revision or entire unrelated source
        # inventory enters this footprint. Saving Keep cannot reopen itself.
        footprint = digest(
            [
                RULE,
                asdict(preferences),
                snapshot.max_day_gap,
                [
                    (
                        identifier,
                        items[identifier].version,
                        items[identifier].account_id,
                        store.canonical_account_id(items[identifier].account_id),
                        items[identifier].gross_minor,
                        items[identifier].source_dates,
                        items[identifier].posting_allowed,
                        items[identifier].expected_destination_account_id,
                        pending_versions.get(identifier),
                    )
                    for identifier in member_ids
                ],
                [
                    (key, candidates[key].day_gap, candidates[key].posting_allowed, candidates[key].automatic)
                    for key in keys
                ],
                [
                    (link_id, current[link_id].version, modes[link_id].origin, modes[link_id].protected)
                    for link_id in saved
                ],
            ]
        )

        def candidate_identity(identifier):
            item = items[identifier]
            return "row:" + item.row_ids[0] if item.kind in {"source", "transfer"} else identifier

        # A generic source side retains its exact claim across the pending /
        # posted boundary. Financial/link history and protection stay in the
        # separate full footprint used by an explicit Keep decision.
        candidate_footprint = digest(
            [
                RULE,
                asdict(preferences),
                snapshot.max_day_gap,
                sorted(
                    (
                        candidate_identity(identifier),
                        "generic" if items[identifier].kind in {"source", "transfer"} else items[identifier].kind,
                        "" if items[identifier].kind in {"source", "transfer"} else items[identifier].version,
                        items[identifier].row_ids,
                        items[identifier].account_id,
                        store.canonical_account_id(items[identifier].account_id),
                        items[identifier].gross_minor,
                        items[identifier].direction,
                        items[identifier].source_dates,
                        items[identifier].posting_allowed,
                        items[identifier].expected_destination_account_id,
                        items[identifier].kind != "source" or identifier in snapshot.pending_raw_item_ids,
                        pending_versions.get(candidate_identity(identifier)),
                    )
                    for identifier in member_ids
                ),
                # Posting changes eligibility without changing evidence. Authored
                # designation revisions above still detect later purpose changes.
                sorted(
                    (
                        (candidate_identity(key[0]), candidate_identity(key[1])),
                        candidates[key].day_gap,
                        candidates[key].posting_allowed,
                    )
                    for key in keys
                ),
            ]
        )
        fixed = {
            identifier
            for link_id in saved
            if modes[link_id].protected
            for identifier in (current[link_id].outgoing_id, current[link_id].incoming_id)
        }
        available = {key: candidates[key] for key in keys if not (set(key) & fixed)}
        proposed = ()
        blocked = any(items[identifier].status in {"stale", "blocked"} for identifier in member_ids)
        assumed = any(
            provenance == "assumed" for identifier in member_ids for _day, provenance in items[identifier].source_dates
        )
        if snapshot.candidate_limit_reason is not None:
            status, explanation = "blocked", snapshot.candidate_limit_reason
        elif len(member_ids) > MAX_COMPONENT_LEGS or len(keys) > MAX_COMPONENT_EDGES:
            status, explanation = (
                "conflict",
                "Group exceeds the exact proposal limit; all alternatives remain available for explicit review.",
            )
        elif blocked:
            status, explanation = (
                "blocked",
                "A saved designation has stale or unavailable source context; review its designation.",
            )
        elif assumed and len(keys) > 1:
            status, explanation = (
                "conflict",
                "Estimated-date competitors remain visible; this group is not date-ranked.",
            )
        elif available:
            weights = {key: snapshot.max_day_gap + 1 - pair.day_gap for key, pair in available.items()}
            score, chosen = maximum_weight_matching(weights, check_cancelled=check)
            forced = tuple(
                key
                for key in chosen
                if maximum_weight_matching(weights, excluded=key, check_cancelled=check)[0] < score
            )
            proposed = tuple(key for key in forced if available[key].automatic and available[key].posting_allowed)
            status = "ready" if proposed and len(forced) == len(chosen) else "conflict"
            explanation = (
                "Proposed matches occur in every optimum of the complete date graph; confirm once to save."
                if status == "ready"
                else "Equal or unconfirmed alternatives remain unresolved; review the complete group."
            )
        elif saved:
            status, explanation = "protected", "Saved protected choices are retained until explicitly changed."
        else:
            status, explanation = (
                "waiting",
                "No admissible counterpart is available; the transfer designation is retained.",
            )
        needs_review = any(
            not modes[link_id].protected
            and modes[link_id].acknowledged_evidence_sha256
            != (footprint if modes[link_id].action == "keep" else candidate_footprint)
            for link_id in saved
        )
        if needs_review:
            status, explanation = (
                "attention",
                "Relevant evidence changed since this automatic group was reviewed. Saved matches remain active until confirmation.",
            )
        result.append(
            ResolutionGroup(
                group_id,
                member_ids,
                keys,
                proposed,
                saved,
                status,
                explanation,
                footprint,
                needs_review,
                candidate_footprint,
            )
        )
    return tuple(result)
