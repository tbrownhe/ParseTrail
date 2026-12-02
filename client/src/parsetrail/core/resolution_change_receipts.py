"""Typed selected authority for transfer changes and independently checked retries."""

from __future__ import annotations

import re
from dataclasses import asdict, replace
from datetime import date

from parsetrail.core.resolution import canonical, error, validate_history
from parsetrail.core.resolution_decisions import RULE, digest, read_decisions
from parsetrail.core.storage_ids import digest_bytes, digest_hex, entity_ids

HEADER = "id request_id preview_sha256 plan_sha256 profile_sha256 basis_sha256 preferences_sha256 matching_rule max_day_gap reason expected_revision committed_revision request_sha256 result_sha256 authorization_generation record_sha256 created_at".split()
MEMBERS = (
    "ResolutionChangePairs",
    "ResolutionChangeLinks",
    "ResolutionChangeMovements",
    "ResolutionChangePolicies",
    "ResolutionChangeScopes",
    "ResolutionChangeControls",
)


def _require(value):
    if not value:
        raise error("resolution_change_receipt_integrity")


def _header_hash(values):
    return digest(
        {
            key: value.hex() if type(value) is bytes else value
            for key, value in values.items()
            if key not in {"id", "record_sha256"}
        }
    )


def _logical_result(result, decision_records):
    return {
        "links": [link.link_id for link in result.links],
        "withdrawn_link_ids": result.withdrawn_link_ids,
        "added_entry_keys": result.added_entry_keys,
        "decision_revision_ids": result.decision_revision_ids,
        "decision_records": decision_records,
    }


def _rows(store, receipt_id, table):
    _require(table in MEMBERS)
    order = "group_sha256" if table == "ResolutionChangeScopes" else "ordinal"
    return store.connection.execute(
        f"SELECT * FROM {table} WHERE receipt_id=? ORDER BY {order}", (receipt_id,)
    ).fetchall()


def record_receipt(store, preview, result, policies, *, authorization, expected_revision):
    from parsetrail.core.resolution_changes import affected_groups, selected_authority

    request = selected_authority(preview)
    connection = store.connection
    pair_rows = []
    links = entity_ids(
        connection,
        "transfer_resolution",
        tuple(link.link_id for link in result.links)
        + tuple(link.link_id for link in (*preview.withdraw_links, *preview.retained_links)),
    )
    for index, (pair, link) in enumerate(zip(preview.pairs, result.links, strict=True)):
        pair_rows.append(
            (
                index,
                links[link.link_id],
                int(pair.outgoing_id.startswith("row:")),
                int(pair.incoming_id.startswith("row:")),
                pair.day_gap,
                int(pair.automatic),
                int((pair.outgoing_id, pair.incoming_id) in preview.manual_pairs),
            )
        )
    link_rows = []
    for link in preview.withdraw_links:
        action = connection.execute(
            "SELECT action_id FROM TransferResolutionActions WHERE link_id=?", (links[link.link_id],)
        ).fetchone()[0]
        link_rows.append((len(link_rows), links[link.link_id], "withdrawn", digest_bytes(link.version), action))
    for link in preview.retained_links:
        link_rows.append((len(link_rows), links[link.link_id], "retained", digest_bytes(link.version), None))
    event_keys = tuple(key.removesuffix(":leg") for key in result.added_entry_keys)
    events = entity_ids(connection, "unresolved_transfer", event_keys)
    movement_rows = [
        (
            index,
            events[key],
            connection.execute(
                "SELECT record_sha256 FROM UnresolvedTransferLegs WHERE event_id=?", (events[key],)
            ).fetchone()[0],
        )
        for index, key in enumerate(event_keys)
    ]
    policy_rows = [
        (index, decision.revision_id, digest_bytes(group)) for index, (decision, group) in enumerate(policies)
    ]
    scope_rows = [
        (
            digest_bytes(group.group_id),
            digest_bytes(group.evidence_sha256),
            digest_bytes(group.candidate_evidence_sha256),
        )
        for group in affected_groups(preview)
    ]
    control_rows = []
    for action, identifier, version in request["controls"]:
        control_rows.append(
            (
                len(control_rows),
                action,
                digest_bytes(identifier) if action == "keep" else None,
                None if action == "keep" else links[identifier],
                None if version is None else digest_bytes(version),
            )
        )
    members = (pair_rows, link_rows, movement_rows, policy_rows, scope_rows, control_rows)
    current = store.profile_revision()
    created = connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    fields = [
        "resolution-change:" + preview.preview_sha256,
        digest_bytes(preview.preview_sha256),
        digest_bytes(preview.plan.plan_sha256),
        digest_bytes(preview.plan.profile_sha256),
        digest_bytes(preview.plan.snapshot.basis_sha256),
        digest_bytes(request["preferences"]),
        RULE,
        preview.plan.snapshot.max_day_gap,
        preview.reason,
        expected_revision,
        current + 1 + sum(map(len, members)),
        digest_bytes(digest(request)),
        digest_bytes(
            digest(
                _logical_result(
                    result, [(decision.revision_id, decision.version, group) for decision, group in policies]
                )
            )
        ),
        authorization,
        None,
        created,
    ]
    header = dict(zip(HEADER[1:], fields, strict=True))
    header["record_sha256"] = digest_bytes(_header_hash(header))
    receipt = connection.execute(
        "INSERT INTO ResolutionChangeReceipts("
        + ",".join(HEADER[1:])
        + ") VALUES ("
        + ",".join("?" for _ in fields)
        + ") RETURNING id",
        tuple(header[key] for key in HEADER[1:]),
    ).fetchone()[0]
    for table, rows in zip(MEMBERS, members, strict=True):
        if rows:
            connection.executemany(
                f"INSERT INTO {table} VALUES ({','.join('?' for _ in range(len(rows[0]) + 1))})",
                ((receipt, *row) for row in rows),
            )
    _require(store.profile_revision() == header["committed_revision"])
    _read_checked(store, header | {"id": receipt})


def _read_checked(store, header):
    """Reconstruct selected authority solely from immutable typed members."""
    try:
        from parsetrail.core.resolution_changes import ResolutionChangeResult
        from parsetrail.core.storage_event_sides import read_movements

        _require(header["record_sha256"] == digest_bytes(_header_hash(header)))
        _require(header["matching_rule"] == RULE and 0 <= header["max_day_gap"] <= 31)
        _require(0 <= header["expected_revision"] < header["committed_revision"] <= store.profile_revision())
        _require(header["request_id"] == "resolution-change:" + digest_hex(header["preview_sha256"]))
        _require(
            header["authorization_generation"]
            and header["reason"] == header["reason"].strip()
            and 0 < len(header["reason"]) <= 500
        )
        items, history = validate_history(store)
        by_id, by_link = {item.id: item for item in items}, {link.link_id: link for link in history}
        physical_links = {
            row[0]: row[1] for row in store.connection.execute("SELECT link_id,key FROM TransferResolutionLinks")
        }
        receipt = header["id"]
        rows = {table: _rows(store, receipt, table) for table in MEMBERS}
        for table in MEMBERS:
            if table != "ResolutionChangeScopes":
                _require([row[1] for row in rows[table]] == list(range(len(rows[table]))))
        event_ids = tuple(row[2] for row in rows["ResolutionChangeMovements"])
        movements = read_movements(store.connection, "UnresolvedTransferLegs", event_ids)
        event_records = {
            row[0]: row[1:]
            for row in store.connection.execute(
                "SELECT event_id,key,record_sha256,request_basis,reason FROM UnresolvedTransferLegs"
            )
        }
        added, keys, owned_ids = [], [], set()
        for _receipt, _index, event, checksum in rows["ResolutionChangeMovements"]:
            key, actual_checksum, basis, reason = event_records[event]
            _require(checksum == actual_checksum and basis == digest_hex(header["basis_sha256"]))
            added.append(movements[event])
            keys.append(key + ":leg")
            owned_ids.add(key)
        pairs, added_links, pair_modes, used = [], [], {}, set()
        requested_raw = set()
        for _receipt, _index, physical, out_added, in_added, gap, automatic, manual in rows["ResolutionChangePairs"]:
            link_id = physical_links[physical]
            link = by_link[link_id]
            outgoing, incoming = by_id[link.outgoing_id], by_id[link.incoming_id]
            _require(out_added in (0, 1) and in_added in (0, 1) and automatic in (0, 1) and manual in (0, 1))
            _require(manual or automatic)
            actual_ids = (link.outgoing_id, link.incoming_id)
            _require(not used.intersection(actual_ids))
            used.update(actual_ids)
            original = []
            versions = []
            for item, is_added in ((outgoing, out_added), (incoming, in_added)):
                _require(bool(is_added) == (item.id in owned_ids))
                original.append("row:" + item.row_ids[0] if is_added else item.id)
                versions.append("" if is_added else item.version)
                if is_added:
                    requested_raw.add(item.id)
            out_dates = [date.fromisoformat(day).toordinal() for day, _ in outgoing.source_dates]
            in_dates = [date.fromisoformat(day).toordinal() for day, _ in incoming.source_dates]
            actual_gap = max(abs(min(out_dates) - max(in_dates)), abs(max(out_dates) - min(in_dates)))
            _require(gap == actual_gap and 0 <= gap <= header["max_day_gap"])
            pairs.append((tuple(original), tuple(versions), gap, bool(automatic), bool(manual)))
            added_links.append(link)
            pair_modes[link_id] = "manual" if manual else "automatic"
        _require(requested_raw == owned_ids)
        withdrawn, retained, expected_actions, withdrawal_reasons = [], [], {}, []
        for _receipt, _index, physical, effect, version, action in rows["ResolutionChangeLinks"]:
            link = by_link[physical_links[physical]]
            _require(link.version == digest_hex(version))
            if effect == "withdrawn":
                actual = store.connection.execute(
                    "SELECT link_id,expected_version,reason FROM TransferResolutionActions WHERE action_id=?", (action,)
                ).fetchone()
                _require(actual is not None and actual[:2] == (physical, link.version))
                withdrawal_reasons.append(actual[2])
                withdrawn.append((link.link_id, link.version))
            else:
                _require(effect == "retained" and action is None)
                retained.append((link.link_id, link.version))
        _require(
            not {key for key, _ in withdrawn} & ({link.link_id for link in added_links} | {key for key, _ in retained})
        )
        _require(not {key for key, _ in retained} & {link.link_id for link in added_links})
        controls = []
        for _receipt, _index, action, group, physical, version in rows["ResolutionChangeControls"]:
            if action == "keep":
                _require(group is not None and physical is None and version is None)
                controls.append((action, digest_hex(group), None))
            else:
                _require(action in {"pin", "unpin"} and group is None and physical is not None and version is not None)
                link_id = physical_links[physical]
                controls.append((action, link_id, digest_hex(version)))
                _require(link_id not in expected_actions)
                expected_actions[link_id] = (action, digest_hex(version))
        scopes = sorted(
            (digest_hex(group), digest_hex(evidence), digest_hex(candidates))
            for _receipt, group, evidence, candidates in rows["ResolutionChangeScopes"]
        )
        _require(
            all(
                identifier in {group for group, _full, _candidates in scopes}
                for action, identifier, _ in controls
                if action == "keep"
            )
        )
        request = {
            "format": 1,
            "preview": digest_hex(header["preview_sha256"]),
            "plan": digest_hex(header["plan_sha256"]),
            "profile": digest_hex(header["profile_sha256"]),
            "basis": digest_hex(header["basis_sha256"]),
            "preferences": digest_hex(header["preferences_sha256"]),
            "rule": RULE,
            "gap": header["max_day_gap"],
            "reason": header["reason"],
            "pairs": pairs,
            "movements": tuple(added),
            "withdrawn": withdrawn,
            "retained": retained,
            "controls": controls,
            "scopes": scopes,
        }
        _require(digest_bytes(digest(request)) == header["request_sha256"])
        saved_reason = (
            f"{header['reason']}\n[Selected authorization {digest(request)}]\n[Resolution change {request['preview']}]"
        )
        for event in event_ids:
            key, _checksum, basis, reason = event_records[event]
            _require(reason == saved_reason)
            _require(key == "review:unresolved:" + digest([canonical(asdict(movements[event])), basis, reason]))
        for link in added_links:
            _require(link.reason == saved_reason)
        _require(all(reason == saved_reason for reason in withdrawal_reasons))
        read_decisions(store, history)  # complete revision chains and origin immutability
        revisions, revisions_by_link, decision_records = [], {}, []
        for _receipt, _index, revision, group in rows["ResolutionChangePolicies"]:
            record = store.connection.execute(
                "SELECT l.key,d.prior_revision_id,d.origin,d.protected,d.action,d.request_id,d.reason,p.record_sha256,d.authority_sha256,d.record_sha256,d.acknowledged_evidence_sha256,d.matching_rule,d.max_day_gap "
                "FROM ResolutionDecisionRevisions d JOIN TransferResolutionLinks l ON l.link_id=d.link_id "
                "LEFT JOIN ResolutionDecisionRevisions p ON p.revision_id=d.prior_revision_id WHERE d.revision_id=?",
                (revision,),
            ).fetchone()
            (
                link_id,
                prior,
                origin,
                protected,
                action,
                request_id,
                reason,
                prior_version,
                authority,
                checksum,
                acknowledged,
                rule,
                gap,
            ) = record
            _require(request_id == header["request_id"] and reason == header["reason"])
            _require(authority == header["request_sha256"])
            scope = next((scope for scope in scopes if scope[0] == digest_hex(group)), None)
            _require(scope is not None and rule == header["matching_rule"] and gap == header["max_day_gap"])
            keep_groups = {identifier for operation, identifier, _ in controls if operation == "keep"}
            _require(acknowledged == digest_bytes(scope[1] if action == "keep" else scope[2]))
            _require(link_id not in revisions_by_link)
            if link_id in pair_modes:
                _require(
                    prior is None
                    and action == "created"
                    and origin == pair_modes[link_id]
                    and bool(protected) == (origin != "automatic")
                )
            else:
                _require(link_id in {key for key, _ in retained})
                expected, version = expected_actions.get(
                    link_id, ("keep" if scope[0] in keep_groups else "reconsider", None)
                )
                _require(action == expected)
                if version is not None:
                    _require(
                        version
                        == (digest_hex(prior_version) if prior_version is not None else by_link[link_id].version)
                    )
            revisions.append(revision)
            revisions_by_link[link_id] = revision
            decision_records.append((revision, digest_hex(checksum), digest_hex(group)))
        _require(set(revisions_by_link) == set(pair_modes) | {key for key, _ in retained})
        result = ResolutionChangeResult(
            tuple(added_links), tuple(key for key, _ in withdrawn), tuple(keys), tuple(revisions)
        )
        _require(digest_bytes(digest(_logical_result(result, decision_records))) == header["result_sha256"])
        return request, result
    except (ValueError, TypeError, KeyError, IndexError, StopIteration, AttributeError):
        raise error("resolution_change_receipt_integrity") from None


def read_receipt(store, request_id, selected, authorization):
    row = store.connection.execute(
        "SELECT " + ",".join(HEADER) + " FROM ResolutionChangeReceipts WHERE request_id=?", (request_id,)
    ).fetchone()
    if row is None:
        return None
    header = dict(zip(HEADER, row, strict=True))
    request, result = _read_checked(store, header)
    if digest(request) != digest(selected) or authorization != header["authorization_generation"]:
        raise error("posting_request_conflict")
    return result


def retry_result(store, result, *, cancelled=None):
    from parsetrail.core.ordinary_batch import check_cancelled

    items, history = validate_history(store)
    active = {link.link_id: link for link in history if link.status == "active"}
    by_item = {item.id: item for item in items}
    latest = {decision.link_id: decision for decision in read_decisions(store, history)}
    for link in result.links:
        if link.link_id not in active or any(
            by_item[identifier].status == "withdrawn" for identifier in (link.outgoing_id, link.incoming_id)
        ):
            raise error("resolution_change_retired")
    for revision in result.decision_revision_ids:
        link_id = store.connection.execute(
            "SELECT l.key FROM ResolutionDecisionRevisions d JOIN TransferResolutionLinks l ON l.link_id=d.link_id WHERE revision_id=?",
            (revision,),
        ).fetchone()[0]
        if link_id not in active or latest[link_id].revision_id != revision:
            raise error("resolution_change_superseded")
    check_cancelled(cancelled)
    return replace(result, already_saved=True)


def audit_receipts(store):
    """Inventory all receipts and every decision's selected authority."""
    receipts, covered, policies, headers = set(), set(), set(), {}
    if store.connection.execute("SELECT 1 FROM ResolutionDecisionRevisions LIMIT 1").fetchone() is not None:
        read_decisions(store, validate_history(store)[1])
    for row in store.connection.execute("SELECT " + ",".join(HEADER) + " FROM ResolutionChangeReceipts ORDER BY id"):
        header = dict(zip(HEADER, row, strict=True))
        _request, result = _read_checked(store, header)
        receipts.add(header["request_id"])
        covered.update(result.added_entry_keys)
        policies.update(result.decision_revision_ids)
        headers[header["request_id"]] = header
    for revision, request in store.connection.execute("SELECT revision_id,request_id FROM ResolutionDecisionRevisions"):
        _require(revision in policies and request in receipts)
    # Missing selected members cannot be hidden by rehashing an otherwise
    # coherent empty/partial receipt. Every generated immutable domain effect
    # independently names its selected authority and must be owned exactly once.
    for domain, primary, member, pointer in (
        ("TransferResolutionLinks", "link_id", "ResolutionChangePairs", "link_id"),
        ("UnresolvedTransferLegs", "event_id", "ResolutionChangeMovements", "event_id"),
        ("TransferResolutionActions", "action_id", "ResolutionChangeLinks", "withdrawal_action_id"),
    ):
        for identifier, reason in store.connection.execute(f"SELECT {primary},reason FROM {domain}"):
            marker = re.search(
                r"\n\[Selected authorization ([0-9a-f]{64})\]\n\[Resolution change ([0-9a-f]{64})\]\Z", reason
            )
            if marker is None:
                continue
            header = headers.get("resolution-change:" + marker[2])
            _require(header is not None and marker[1] == digest_hex(header["request_sha256"]))
            owners = store.connection.execute(
                f"SELECT receipt_id FROM {member} WHERE {pointer}=?", (identifier,)
            ).fetchall()
            _require(owners == [(header["id"],)])
    return receipts, covered
