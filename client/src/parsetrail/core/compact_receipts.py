"""Version-two receipts own selected intent and immutable effect membership.

The old receipt table is an immutable historical format. New receipts use typed
rows and integer foreign keys, never copies of journals or a planning graph.
Resolution's old preview digest is a confirmation commitment, not a claim that
the omitted competitor graph can be reconstructed during historical audit.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields
from datetime import date

from parsetrail.core.command_serialization import command_payload
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.preferences import Preferences, preferences_bytes
from parsetrail.core.storage_ids import digest_bytes, digest_hex, observation_ids

SUPPORTED_KINDS = frozenset(
    {
        "profile_review",
        "ordinary_review",
        "category_post",
        "category_correction",
        "resolution_review",
        "ordinary_change",
    }
)
_RESULT_FIELDS = (
    "entry_keys",
    "pending_transfer_revision_ids",
    "resolution_event_ids",
    "zero_review_revision_ids",
    "row_ids",
    "source_interpretation_action_ids",
    "asset_value_revision_ids",
    "resolution_link_ids",
)
_FIELDS = {
    "CompactReceiptGroups": "ordinal source_id source_kind basis_sha256 profile_sha256 reason preview_sha256 request_sha256 original_entry_id has_preferences max_day_gap matching_rule",
    "CompactReceiptPreferences": "group_ordinal allow_abbreviated_account_matching allow_assumed_posting_dates import_preview_mode auto_post_loan_payments auto_record_statement_values show_original_for_new_accounts preparation_workers full_startup_audit",
    "CompactReceiptIntroductions": "group_ordinal ordinal identity_sha256",
    "CompactOrdinaryEffects": "ordinal row_id selection_action selection_purpose category_id expected_entry_id selection_date asset_account_id new_asset_name return_acquisition_id value_date value_minor annual_rate_basis_points value_reason kind before_purpose before_category_id before_entry_id accounting_date after_purpose after_category_id transfer_date transfer_date_provenance before_asset_account_id after_asset_account_id acquisition_id budget_effect_minor asset_name",
    "CompactReceiptSelections": "group_ordinal ordinal row_id selection_kind category_id purpose accounting_date pending_revision_id",
    "CompactReceiptJournals": "group_ordinal member_kind effect_ordinal ordinal result_ordinal entry_id journal_sha256",
    "CompactReceiptRevisions": "result_kind ordinal pending_revision_id zero_revision_id source_action_id asset_value_revision_id unresolved_event_id resolution_link_id record_sha256 group_ordinal draft_kind draft_ordinal",
    "CompactResolutionEndpoints": "ordinal endpoint_id source_row_id version_sha256",
    "CompactResolutionPairs": "ordinal outgoing_ordinal incoming_ordinal day_gap posting_allowed automatic manual_ordinal",
    "CompactResolutionMovements": "ordinal event_id record_sha256",
}
_FIELDS = {table: tuple(columns.split()) for table, columns in _FIELDS.items()}
_ORDERS = {
    "CompactReceiptGroups": "ordinal",
    "CompactReceiptPreferences": "group_ordinal",
    "CompactReceiptIntroductions": "group_ordinal,ordinal",
    "CompactOrdinaryEffects": "ordinal",
    "CompactReceiptSelections": "group_ordinal,ordinal",
    "CompactReceiptJournals": "group_ordinal,member_kind,effect_ordinal,ordinal",
    "CompactReceiptRevisions": "result_kind,ordinal",
    "CompactResolutionEndpoints": "ordinal",
    "CompactResolutionPairs": "ordinal",
    "CompactResolutionMovements": "ordinal",
}
_PREFIXES = {
    "profile_review": "profile-review:",
    "ordinary_review": "ordinary-review:",
    "category_post": "category-post:",
    "category_correction": "category-correction:",
    "resolution_review": "resolution-review:",
    "ordinary_change": "ordinary-change:",
}
_REVISION_KINDS = {
    "pending_transfer_revision_ids": ("PendingTransferReviews", "revision_id", "pending_revision_id"),
    "zero_review_revision_ids": ("ZeroAmountReviews", "revision_id", "zero_revision_id"),
    "source_interpretation_action_ids": ("SourceInterpretationActions", "action_id", "source_action_id"),
    "asset_value_revision_ids": ("TangibleAssetValues", "revision_id", "asset_value_revision_id"),
    "resolution_event_ids": ("UnresolvedTransferLegs", "event_id", "unresolved_event_id"),
    "resolution_link_ids": ("TransferResolutionLinks", "link_id", "resolution_link_id"),
}
_SOURCE_JOINS = (
    " JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
    "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
)


def _error(code="posting_receipt_integrity"):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _require(condition):
    if not condition:
        raise ValueError("compact_receipt_shape")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(_canonical(value).encode()).digest()


def _maybe_digest(value):
    return digest_bytes(value) if value is not None else None


def _hex(value):
    return digest_hex(value) if value is not None else None


def selected_request(kind, payload):
    """Retain all selected authority and discard only unselected graph context."""
    _require(kind in SUPPORTED_KINDS and type(payload) is dict)
    if kind != "resolution_review":
        return {"format_version": 2, "request_kind": kind, "request": payload}
    compact = "matching_rule" in payload
    _require(
        set(payload)
        == {"plan", "pairs", "manual_pairs", "added_movements", "reason", "preview_sha256"}
        | ({"matching_rule"} if compact else set())
    )
    plan, current = payload["plan"], payload["plan"]["snapshot"]
    _require(
        set(plan)
        - {"groups", "proposed_pairs", "decisions", "blocked_item_ids", "profile_revision", "waiting_item_ids"}
        == {"snapshot", "profile_sha256", "preferences", "plan_sha256"}
        | (set() if compact else {"ready_pairs", "conflicts", "missing_item_ids"})
    )
    _require(
        set(current)
        == {"items", "basis_sha256", "max_day_gap"}
        | (set() if compact else {"candidates", "links", "candidate_limit_reason", "pending_raw_item_ids"})
    )
    _require(not compact or payload["matching_rule"] == "resolution-plan-1")
    _require(
        all(
            set(pair) == {"outgoing_id", "incoming_id", "day_gap", "posting_allowed", "automatic"}
            for pair in payload["pairs"]
        )
    )
    endpoints = {part for pair in payload["pairs"] for part in (pair["outgoing_id"], pair["incoming_id"])}
    items = [{"id": item["id"], "version": item["version"]} for item in current["items"] if item["id"] in endpoints]
    request = {
        "plan": {
            "snapshot": {
                "items": items,
                "basis_sha256": current["basis_sha256"],
                "max_day_gap": current["max_day_gap"],
            },
            "profile_sha256": plan["profile_sha256"],
            "preferences": plan["preferences"],
            "plan_sha256": plan["plan_sha256"],
        },
        "pairs": payload["pairs"],
        "manual_pairs": payload["manual_pairs"],
        "added_movements": payload["added_movements"],
        "reason": payload["reason"],
        "preview_sha256": payload["preview_sha256"],
        "matching_rule": "resolution-plan-1",
    }
    return {"format_version": 2, "request_kind": kind, "request": request}


def resolution_reason(payload):
    """Anchor exact selected authorization into immutable new effect identities.

    The original UI preview ID remains an opaque confirmation commitment. This
    second commitment is independently reconstructable after dropping the
    unselected planning graph and cannot change while retaining saved effects.
    """
    authorization = digest_hex(_hash(selected_request("resolution_review", payload)))
    return (
        f"{payload['reason']}\n[Selected authorization {authorization}]\n[Resolution set {payload['preview_sha256']}]"
    )


def _maps(connection, keys=None, identifiers=None, *, oracle=None):
    """One transaction-owned set of immutable identifiers; no current-head joins."""
    keys = keys or {}
    identifiers = identifiers or {}
    result = {}
    for name, table, id_column, key_column in (
        ("account", "Accounts", "id", "key"),
        ("journal", "JournalEntries", "entry_id", "key"),
        ("acquisition", "AssetAcquisitions", "id", "key"),
        ("source", "Sources", "id", "lower(hex(sha256))"),
        ("unresolved", "UnresolvedTransferLegs", "event_id", "key"),
        ("link", "TransferResolutionLinks", "link_id", "key"),
    ):
        wanted_keys, wanted_ids = tuple(keys.get(name, ())), tuple(identifiers.get(name, ()))
        values = (
            connection.execute(
                f"SELECT {id_column},{key_column} FROM {table} WHERE {key_column} IN (SELECT value FROM json_each(?)) "
                f"OR {id_column} IN (SELECT value FROM json_each(?))",
                (json.dumps(wanted_keys), json.dumps(wanted_ids)),
            ).fetchall()
            if wanted_keys or wanted_ids
            else ()
        )
        result[name] = {key: identifier for identifier, key in values}
        result[name + "_reverse"] = dict(values)
    endpoints = (
        connection.execute(
            "SELECT e.id,COALESCE(u.key,l.key,o.key) FROM ResolutionEndpoints e "
            "LEFT JOIN UnresolvedTransferLegs u ON u.event_id=e.unresolved_event_id "
            "LEFT JOIN LoanEvents l ON l.event_id=e.loan_event_id "
            "LEFT JOIN LoanOriginationEvents o ON o.event_id=e.origination_event_id "
            "WHERE e.id IN (SELECT value FROM json_each(?)) "
            "OR COALESCE(u.key,l.key,o.key) IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple(identifiers.get("endpoint", ()))), json.dumps(tuple(keys.get("endpoint", ())))),
        ).fetchall()
        if identifiers.get("endpoint") or keys.get("endpoint")
        else ()
    )
    result["endpoint"] = {key: identifier for identifier, key in endpoints}
    result["endpoint_reverse"] = dict(endpoints)
    from parsetrail.core.journal_reads import read_journal_entries

    journal_keys = tuple(result["journal"])
    entries = (
        (oracle[key] for key in journal_keys)
        if oracle is not None
        else read_journal_entries(connection, entry_keys=journal_keys)
    )
    result["journal_data"] = {entry.key: command_payload(entry) for entry in entries}
    return result


def _requested_keys(value, result):
    keys = {name: set() for name in ("account", "journal", "acquisition", "source", "endpoint", "unresolved", "link")}
    account_names = {
        "category_id",
        "before_category_id",
        "after_category_id",
        "asset_account_id",
        "before_asset_account_id",
        "after_asset_account_id",
        "account_id",
    }
    journal_names = {"key", "expected_entry_key", "before_entry_key", "original_key"}

    def visit(item):
        if type(item) is dict:
            for name, child in item.items():
                if type(child) is str and child:
                    if name in account_names:
                        keys["account"].add(child)
                    elif name in journal_names:
                        keys["journal"].add(child)
                    elif name in {"acquisition_id", "return_acquisition_id"}:
                        keys["acquisition"].add(child)
                    elif name == "source_sha256":
                        keys["source"].add(child)
                visit(child)
        elif type(item) in {list, tuple}:
            for child in item:
                visit(child)

    visit(value)
    keys["journal"].update(result.get("entry_keys", ()))
    keys["unresolved"].update(result.get("resolution_event_ids", ()))
    keys["link"].update(result.get("resolution_link_ids", ()))
    keys["endpoint"].update(
        item["id"]
        for item in value.get("plan", {}).get("snapshot", {}).get("items", ())
        if not item["id"].startswith("row:")
    )
    if "plan" in value:
        from parsetrail.core.loan_payments import digest
        from parsetrail.core.resolution import canonical

        reason = resolution_reason(value)
        keys["unresolved"].update(
            "review:unresolved:" + digest([canonical(movement), value["plan"]["snapshot"]["basis_sha256"], reason])
            for movement in value["added_movements"]
        )
    return keys


def _source_maps(connection, references=(), identifiers=()):
    references = tuple(dict.fromkeys(references))
    ids = set(identifiers)
    if references:
        resolved = observation_ids(connection, tuple(map(decode_source_allocation, references)))
        ids.update(resolved.values())
    values = connection.execute(
        "SELECT o.row_id,"
        + REFERENCE_SQL
        + ",lower(hex(s.sha256)) FROM SourceObservations o"
        + _SOURCE_JOINS
        + "WHERE o.row_id IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(ids)),),
    ).fetchall()
    forward = {reference: identifier for identifier, reference, _ in values}
    reverse = {identifier: reference for identifier, reference, _ in values}
    sources = {identifier: source for identifier, _, source in values}
    _require(len(values) == len(ids) and set(references) <= forward.keys())
    return forward, reverse, sources


def _lookup(mapping, value):
    return None if value is None else mapping[value]


def _preferences(rows, group, value):
    if value is None:
        return
    _require(type(value) is dict and set(value) == {field.name for field in fields(Preferences)})
    check = dict(value)
    check["import_intro_profiles"] = tuple(check["import_intro_profiles"])
    preferences_bytes(Preferences(**check))
    names = _FIELDS["CompactReceiptPreferences"][1:]
    rows["CompactReceiptPreferences"].append(
        (group, *(int(value[name]) if type(value[name]) is bool else value[name] for name in names))
    )
    rows["CompactReceiptIntroductions"].extend(
        (group, index, digest_bytes(identity)) for index, identity in enumerate(value["import_intro_profiles"])
    )


def _group(rows, group, value, maps, *, kind):
    snapshot = value.get("plan", {}).get("snapshot", {}) if kind == "resolution_review" else {}
    plan = value.get("plan", value)
    prefs = plan.get("preferences")
    rows["CompactReceiptGroups"].append(
        (
            group,
            _lookup(maps["source"], value.get("source_sha256")),
            value.get("kind"),
            _maybe_digest(snapshot.get("basis_sha256", value.get("basis_sha256"))),
            _maybe_digest(plan.get("profile_sha256")),
            value.get("reason"),
            _maybe_digest(value.get("preview_sha256")),
            _maybe_digest(plan.get("plan_sha256") if kind == "resolution_review" else value.get("request_sha256")),
            _lookup(maps["journal"], value.get("original_key")),
            int(prefs is not None),
            snapshot.get("max_day_gap"),
            value.get("matching_rule"),
        )
    )
    _preferences(rows, group, prefs)


def _journal_rows(_connection, rows, group, member_kind, effect, entries, result, maps):
    keys = tuple(entry["key"] for entry in entries)
    actual = maps["journal_data"]
    _require(set(keys) <= actual.keys())
    for index, expected in enumerate(entries):
        _require(actual[expected["key"]] == expected)
        rows["CompactReceiptJournals"].append(
            (
                group,
                member_kind,
                effect,
                index,
                result["entry_keys"].index(expected["key"]),
                maps["journal"][expected["key"]],
                _hash(expected),
            )
        )


def _ordinary_rows(connection, rows, value, result, maps, source_ids):
    for index, effect in enumerate(value["effects"]):
        selected = effect["selection"]
        valuation = selected.get("new_asset_valuation") or {}
        rows["CompactOrdinaryEffects"].append(
            (
                index,
                source_ids[selected["row_id"]],
                selected["action"],
                selected["purpose"],
                _lookup(maps["account"], selected["category_id"]),
                _lookup(maps["journal"], selected["expected_entry_key"]),
                selected["accounting_date"],
                _lookup(maps["account"], selected.get("asset_account_id")),
                selected.get("new_asset_name"),
                _lookup(maps["acquisition"], selected.get("return_acquisition_id")),
                valuation.get("value_date"),
                valuation.get("amount_minor"),
                valuation.get("annual_rate_basis_points"),
                valuation.get("reason"),
                effect["kind"],
                effect["before_purpose"],
                _lookup(maps["account"], effect["before_category_id"]),
                _lookup(maps["journal"], effect["before_entry_key"]),
                effect["accounting_date"],
                effect["after_purpose"],
                _lookup(maps["account"], effect["after_category_id"]),
                effect["transfer_date"],
                effect["transfer_date_provenance"],
                _lookup(maps["account"], effect.get("before_asset_account_id")),
                _lookup(maps["account"], effect.get("after_asset_account_id")),
                _lookup(maps["acquisition"], effect.get("acquisition_id")),
                effect.get("budget_effect_minor", 0),
                effect.get("asset_name"),
            )
        )
        _journal_rows(connection, rows, -1, "effect", index, effect["entries"], result, maps)


def _legacy_children(kind, value):
    if kind == "profile_review":
        return tuple(enumerate(value["children"]))
    return ((-1, value),) if kind == "ordinary_review" else ()


def _legacy_rows(connection, rows, kind, value, result, maps, source_ids):
    for group, child in _legacy_children(kind, value):
        if group != -1:
            _group(rows, group, child, maps, kind="ordinary_review")
        for index, selected in enumerate(child["selections"]):
            category = "category_id" in selected
            rows["CompactReceiptSelections"].append(
                (
                    group,
                    index,
                    source_ids[selected["row_id"]],
                    "category" if category else "transfer",
                    _lookup(maps["account"], selected.get("category_id")),
                    selected.get("purpose"),
                    selected.get("accounting_date"),
                    selected.get("pending_transfer_revision_id") if category else selected.get("expected_revision_id"),
                )
            )
        _journal_rows(connection, rows, group, "entries", -1, child["entries"], result, maps)
        _journal_rows(connection, rows, group, "transfer_entries", -1, child["transfer_entries"], result, maps)


def _resolution_rows(connection, rows, value, result, maps, source_ids):
    by_key = {}
    for index, item in enumerate(value["plan"]["snapshot"]["items"]):
        identity = item["id"]
        by_key[identity] = index
        raw = identity.startswith("row:")
        rows["CompactResolutionEndpoints"].append(
            (
                index,
                None if raw else maps["endpoint"][identity],
                source_ids[identity[4:]] if raw else None,
                None if raw else digest_bytes(item["version"]),
            )
        )
        _require((raw and item["version"] == "") or not raw)
    manual = {tuple(pair): index for index, pair in enumerate(value["manual_pairs"])}
    for index, pair in enumerate(value["pairs"]):
        key = pair["outgoing_id"], pair["incoming_id"]
        rows["CompactResolutionPairs"].append(
            (
                index,
                by_key[key[0]],
                by_key[key[1]],
                pair["day_gap"],
                int(pair["posting_allowed"]),
                int(pair["automatic"]),
                manual.get(key),
            )
        )
    from parsetrail.core.loan_payments import digest
    from parsetrail.core.resolution import canonical, leg_entry
    from parsetrail.core.settlements import TransferMovement

    reason = resolution_reason(value)
    basis = value["plan"]["snapshot"]["basis_sha256"]
    entries = []
    events = [
        maps["unresolved"]["review:unresolved:" + digest([canonical(movement), basis, reason])]
        for movement in value["added_movements"]
    ]
    records = (
        dict(
            connection.execute(
                "SELECT event_id,record_sha256 FROM UnresolvedTransferLegs WHERE event_id IN (SELECT value FROM json_each(?))",
                (json.dumps(events),),
            )
        )
        if events
        else {}
    )
    for index, movement in enumerate(value["added_movements"]):
        key = "review:unresolved:" + digest([canonical(movement), basis, reason])
        event = events[index]
        rows["CompactResolutionMovements"].append((index, event, records[event]))
        entries.append(command_payload(leg_entry(TransferMovement(**movement), key, reason)))
    _journal_rows(connection, rows, -1, "added", -1, entries, result, maps)


def _revision_rows(connection, rows, kind, value, result, maps):
    positions = {}
    for group, child in _legacy_children(kind, value):
        for member_kind in ("pending_transfers", "pending_transfer_withdrawals", "zero_reviews"):
            for index, draft in enumerate(child[member_kind]):
                positions[
                    (
                        "zero_review_revision_ids"
                        if member_kind == "zero_reviews"
                        else "pending_transfer_revision_ids",
                        draft["row_id"],
                        draft["action"],
                    )
                ] = group, member_kind, index
    for result_kind, (table, identity_column, target_column) in _REVISION_KINDS.items():
        identities = tuple(result.get(result_kind, ()))
        physical_ids = [
            maps["unresolved" if result_kind == "resolution_event_ids" else "link"][identity]
            if result_kind in {"resolution_event_ids", "resolution_link_ids"}
            else identity
            for identity in identities
        ]
        saved_records = (
            dict(
                connection.execute(
                    f"SELECT {identity_column},record_sha256 FROM {table} WHERE {identity_column} IN (SELECT value FROM json_each(?))",
                    (json.dumps(physical_ids),),
                )
            )
            if physical_ids
            else {}
        )
        sources = (
            {
                identifier: (reference, action)
                for identifier, reference, action in connection.execute(
                    "SELECT r."
                    + identity_column
                    + ","
                    + REFERENCE_SQL
                    + ",r.action FROM "
                    + table
                    + " r JOIN SourceObservations o ON o.row_id=r.row_id"
                    + _SOURCE_JOINS
                    + f"WHERE r.{identity_column} IN (SELECT value FROM json_each(?))",
                    (json.dumps(physical_ids),),
                )
            }
            if physical_ids
            and result_kind in {"pending_transfer_revision_ids", "zero_review_revision_ids"}
            and positions
            else {}
        )
        for index, physical in enumerate(physical_ids):
            _require(physical in saved_records)
            group = draft_kind = draft_ordinal = None
            if result_kind in {"pending_transfer_revision_ids", "zero_review_revision_ids"} and positions:
                group, draft_kind, draft_ordinal = positions[(result_kind, *sources[physical])]
            ids = [physical if name == target_column else None for name in _FIELDS["CompactReceiptRevisions"][2:8]]
            rows["CompactReceiptRevisions"].append(
                (result_kind, index, *ids, saved_records[physical], group, draft_kind, draft_ordinal)
            )


def _build_rows(connection, kind, value, result):
    rows = {table: [] for table in _FIELDS}
    maps = _maps(connection, keys=_requested_keys(value, result))
    references = [effect["selection"]["row_id"] for effect in value.get("effects", ())]
    references.extend(
        selected["row_id"] for _, child in _legacy_children(kind, value) for selected in child["selections"]
    )
    references.extend(
        item["id"][4:]
        for item in value.get("plan", {}).get("snapshot", {}).get("items", ())
        if item["id"].startswith("row:")
    )
    source_ids, _, _ = _source_maps(connection, references)
    _group(rows, -1, value, maps, kind=kind)
    if kind == "ordinary_change":
        _ordinary_rows(connection, rows, value, result, maps, source_ids)
    elif kind in {"profile_review", "ordinary_review"}:
        _legacy_rows(connection, rows, kind, value, result, maps, source_ids)
    elif kind in {"category_post", "category_correction"}:
        _journal_rows(connection, rows, -1, "entries", -1, value["entries"], result, maps)
    elif kind == "resolution_review":
        _resolution_rows(connection, rows, value, result, maps, source_ids)
    _revision_rows(connection, rows, kind, value, result, maps)
    return rows


def _named(rows, table):
    return [dict(zip(_FIELDS[table], row, strict=True)) for row in rows[table]]


def _ordered(values, name="ordinal"):
    values = sorted(values, key=lambda value: value[name])
    _require([value[name] for value in values] == list(range(len(values))))
    return values


def _row_identifiers(rows):
    identifiers = {
        name: set() for name in ("account", "journal", "source", "acquisition", "unresolved", "link", "endpoint")
    }
    account_names = {
        "category_id",
        "before_category_id",
        "after_category_id",
        "asset_account_id",
        "before_asset_account_id",
        "after_asset_account_id",
    }
    journal_names = {"entry_id", "original_entry_id", "expected_entry_id", "before_entry_id"}
    source_rows = set()
    for table in rows:
        for value in _named(rows, table):
            for name, identifier in value.items():
                if identifier is None:
                    continue
                if name in account_names:
                    identifiers["account"].add(identifier)
                elif name in journal_names:
                    identifiers["journal"].add(identifier)
                elif name in {"acquisition_id", "return_acquisition_id"}:
                    identifiers["acquisition"].add(identifier)
                elif name == "source_id":
                    identifiers["source"].add(identifier)
                elif name in {"event_id", "unresolved_event_id"}:
                    identifiers["unresolved"].add(identifier)
                elif name == "resolution_link_id":
                    identifiers["link"].add(identifier)
                elif name == "endpoint_id":
                    identifiers["endpoint"].add(identifier)
                elif name in {"row_id", "source_row_id"}:
                    source_rows.add(identifier)
    return identifiers, source_rows


def _expanded_preferences(rows, group):
    prefs = [value for value in _named(rows, "CompactReceiptPreferences") if value["group_ordinal"] == group]
    _require(len(prefs) == 1)
    value = {name: child for name, child in prefs[0].items() if name != "group_ordinal"}
    for name in (
        "allow_abbreviated_account_matching",
        "allow_assumed_posting_dates",
        "auto_post_loan_payments",
        "auto_record_statement_values",
        "show_original_for_new_accounts",
        "full_startup_audit",
    ):
        _require(value[name] in (0, 1))
        value[name] = bool(value[name])
    introductions = _ordered(
        [item for item in _named(rows, "CompactReceiptIntroductions") if item["group_ordinal"] == group]
    )
    value["import_intro_profiles"] = [_hex(item["identity_sha256"]) for item in introductions]
    check = dict(value)
    check["import_intro_profiles"] = tuple(check["import_intro_profiles"])
    preferences_bytes(Preferences(**check))
    return value


def _group_value(rows, group, maps, *, kind):
    values = [item for item in _named(rows, "CompactReceiptGroups") if item["ordinal"] == group]
    _require(len(values) == 1)
    saved = values[0]
    value = {}
    for source, target in (
        ("basis_sha256", "basis_sha256"),
        ("profile_sha256", "profile_sha256"),
        ("preview_sha256", "preview_sha256"),
        ("request_sha256", "request_sha256"),
    ):
        if saved[source] is not None:
            value[target] = _hex(saved[source])
    if saved["source_id"] is not None:
        value["source_sha256"] = maps["source_reverse"][saved["source_id"]]
    if saved["source_kind"] is not None:
        value["kind"] = saved["source_kind"]
    if saved["reason"] is not None:
        value["reason"] = saved["reason"]
    if saved["original_entry_id"] is not None:
        value["original_key"] = maps["journal_reverse"][saved["original_entry_id"]]
    if saved["has_preferences"]:
        value["preferences"] = _expanded_preferences(rows, group)
    elif kind == "ordinary_review":
        value["preferences"] = None
    if kind == "resolution_review":
        _require(saved["matching_rule"] == "resolution-plan-1")
        value = {
            "plan": {
                "snapshot": {"basis_sha256": value["basis_sha256"], "max_day_gap": saved["max_day_gap"]},
                "profile_sha256": value["profile_sha256"],
                "preferences": value["preferences"],
                "plan_sha256": value["request_sha256"],
            },
            "reason": value["reason"],
            "preview_sha256": value["preview_sha256"],
            "matching_rule": saved["matching_rule"],
        }
    return value


def _expanded_journals(rows, maps):
    grouped = {}
    result = []
    for row in _named(rows, "CompactReceiptJournals"):
        key = maps["journal_reverse"][row["entry_id"]]
        entry = maps["journal_data"][key]
        _require(_hash(entry) == row["journal_sha256"])
        group = row["group_ordinal"], row["member_kind"], row["effect_ordinal"]
        grouped.setdefault(group, []).append({"ordinal": row["ordinal"], "entry": entry})
        result.append({"ordinal": row["result_ordinal"], "key": key})
    grouped = {key: [value["entry"] for value in _ordered(values)] for key, values in grouped.items()}
    return grouped, [value["key"] for value in _ordered(result)]


def _expanded_effects(rows, maps, source_refs, source_hashes, journals):
    effects = []
    for saved in _ordered(_named(rows, "CompactOrdinaryEffects")):
        row_id = saved["row_id"]
        selection = {
            "row_id": source_refs[row_id],
            "action": saved["selection_action"],
            "purpose": saved["selection_purpose"],
            "category_id": _lookup(maps["account_reverse"], saved["category_id"]),
            "expected_entry_key": _lookup(maps["journal_reverse"], saved["expected_entry_id"]),
            "accounting_date": saved["selection_date"],
        }
        if saved["new_asset_name"] is not None:
            selection["new_asset_name"] = saved["new_asset_name"]
        for column, field, mapping in (
            ("asset_account_id", "asset_account_id", "account_reverse"),
            ("return_acquisition_id", "return_acquisition_id", "acquisition_reverse"),
        ):
            if saved[column] is not None:
                selection[field] = maps[mapping][saved[column]]
        if saved["value_date"] is not None:
            selection["new_asset_valuation"] = {
                "value_date": saved["value_date"],
                "amount_minor": saved["value_minor"],
                "annual_rate_basis_points": saved["annual_rate_basis_points"],
                "reason": saved["value_reason"],
            }
        else:
            _require(saved["value_minor"] is saved["annual_rate_basis_points"] is saved["value_reason"] is None)
        effect = {
            "selection": selection,
            "source_sha256": source_hashes[row_id],
            "kind": saved["kind"],
            "before_purpose": saved["before_purpose"],
            "before_category_id": _lookup(maps["account_reverse"], saved["before_category_id"]),
            "before_entry_key": _lookup(maps["journal_reverse"], saved["before_entry_id"]),
            "accounting_date": saved["accounting_date"],
            "after_purpose": saved["after_purpose"],
            "after_category_id": _lookup(maps["account_reverse"], saved["after_category_id"]),
            "entries": journals.get((-1, "effect", saved["ordinal"]), []),
            "transfer_date": saved["transfer_date"],
            "transfer_date_provenance": saved["transfer_date_provenance"],
        }
        for column, field, mapping in (
            ("before_asset_account_id", "before_asset_account_id", "account_reverse"),
            ("after_asset_account_id", "after_asset_account_id", "account_reverse"),
            ("acquisition_id", "acquisition_id", "acquisition_reverse"),
        ):
            if saved[column] is not None:
                effect[field] = maps[mapping][saved[column]]
        if saved["budget_effect_minor"]:
            effect["budget_effect_minor"] = saved["budget_effect_minor"]
        if saved["asset_name"] is not None:
            effect["asset_name"] = saved["asset_name"]
        effects.append(effect)
    return effects


def _expanded_revisions(connection, rows, maps):
    from parsetrail.core.ordinary_change_receipts import read_review_records

    result = {}
    drafts = {}
    pending_ids = [
        item["pending_revision_id"]
        for item in _named(rows, "CompactReceiptRevisions")
        if item["pending_revision_id"] is not None
    ]
    zero_ids = [
        item["zero_revision_id"]
        for item in _named(rows, "CompactReceiptRevisions")
        if item["zero_revision_id"] is not None
    ]
    pending = (
        {row[0]: row for row in read_review_records(connection, "pending", revision_ids=pending_ids)}
        if pending_ids
        else {}
    )
    zeros = {row[0]: row for row in read_review_records(connection, "zero", revision_ids=zero_ids)} if zero_ids else {}
    if pending_ids:
        from parsetrail.core.storage_event_sides import read_movements

        movements = read_movements(connection, "PendingTransferReviews", pending_ids)
    else:
        movements = {}
    for kind, (table, identity_column, target_column) in _REVISION_KINDS.items():
        members = _ordered([item for item in _named(rows, "CompactReceiptRevisions") if item["result_kind"] == kind])
        ids = [item[target_column] for item in members]
        actual = (
            dict(
                connection.execute(
                    f"SELECT {identity_column},record_sha256 FROM {table} WHERE {identity_column} IN (SELECT value FROM json_each(?))",
                    (json.dumps(ids),),
                )
            )
            if ids
            else {}
        )
        values = []
        for saved in members:
            identity = saved[target_column]
            _require(actual.get(identity) == saved["record_sha256"])
            value = (
                maps["unresolved_reverse" if kind == "resolution_event_ids" else "link_reverse"][identity]
                if kind in {"resolution_event_ids", "resolution_link_ids"}
                else identity
            )
            values.append(value)
            if saved["draft_kind"] is not None:
                proof = pending[identity] if kind == "pending_transfer_revision_ids" else zeros[identity]
                if kind == "pending_transfer_revision_ids":
                    draft = {
                        "row_id": proof[1],
                        "movement": command_payload(movements[identity]),
                        "context_sha256": proof[5],
                        "prior_revision_id": proof[6],
                        "action": proof[7],
                    }
                else:
                    draft = {
                        "row_id": proof[1],
                        "source_sha256": proof[2],
                        "account_id": proof[3],
                        "category_id": proof[4],
                        "purpose": proof[5],
                        "prior_revision_id": proof[6],
                        "action": proof[7],
                    }
                drafts.setdefault((saved["group_ordinal"], saved["draft_kind"]), []).append(
                    {"ordinal": saved["draft_ordinal"], "draft": draft}
                )
        result[kind] = values
    return result, {key: [value["draft"] for value in _ordered(values)] for key, values in drafts.items()}


def _expanded_legacy(rows, group, value, maps, source_refs, journals, drafts):
    choices = []
    for item in _ordered([row for row in _named(rows, "CompactReceiptSelections") if row["group_ordinal"] == group]):
        selected = {"row_id": source_refs[item["row_id"]]}
        if item["selection_kind"] == "category":
            selected.update(
                category_id=maps["account_reverse"][item["category_id"]],
                purpose=item["purpose"],
                accounting_date=item["accounting_date"],
                pending_transfer_revision_id=item["pending_revision_id"],
            )
        else:
            _require(item["selection_kind"] == "transfer")
            selected["expected_revision_id"] = item["pending_revision_id"]
        choices.append(selected)
    value.update(
        selections=choices,
        entries=journals.get((group, "entries", -1), []),
        transfer_entries=journals.get((group, "transfer_entries", -1), []),
    )
    for kind in ("pending_transfers", "pending_transfer_withdrawals", "zero_reviews"):
        value[kind] = drafts.get((group, kind), [])
    return value


def _expanded_resolution(connection, rows, value, maps, source_refs):
    endpoints = []
    for item in _ordered(_named(rows, "CompactResolutionEndpoints")):
        raw = item["source_row_id"] is not None
        endpoints.append(
            {
                "id": "row:" + source_refs[item["source_row_id"]]
                if raw
                else maps["endpoint_reverse"][item["endpoint_id"]],
                "version": "" if raw else _hex(item["version_sha256"]),
            }
        )
    value["plan"]["snapshot"]["items"] = endpoints
    pairs, manual = [], []
    for item in _ordered(_named(rows, "CompactResolutionPairs")):
        pair = {
            "outgoing_id": endpoints[item["outgoing_ordinal"]]["id"],
            "incoming_id": endpoints[item["incoming_ordinal"]]["id"],
            "day_gap": item["day_gap"],
            "posting_allowed": bool(item["posting_allowed"]),
            "automatic": bool(item["automatic"]),
        }
        pairs.append(pair)
        if item["manual_ordinal"] is not None:
            manual.append({"ordinal": item["manual_ordinal"], "pair": [pair["outgoing_id"], pair["incoming_id"]]})
    value["pairs"] = pairs
    value["manual_pairs"] = [item["pair"] for item in _ordered(manual)]
    from parsetrail.core.storage_event_sides import read_movements

    members = _ordered(_named(rows, "CompactResolutionMovements"))
    ids = [item["event_id"] for item in members]
    actual = (
        dict(
            connection.execute(
                "SELECT event_id,record_sha256 FROM UnresolvedTransferLegs WHERE event_id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        )
        if ids
        else {}
    )
    movements = read_movements(connection, "UnresolvedTransferLegs", ids) if ids else {}
    value["added_movements"] = []
    for item in members:
        _require(actual.get(item["event_id"]) == item["record_sha256"])
        value["added_movements"].append(command_payload(movements[item["event_id"]]))
    return value


def _member_shape(kind, rows, result_mask):
    allowed = {"CompactReceiptGroups", "CompactReceiptJournals"}
    if kind not in {"category_post", "category_correction"}:
        allowed |= {"CompactReceiptPreferences", "CompactReceiptIntroductions", "CompactReceiptRevisions"}
    if kind == "ordinary_change":
        allowed.add("CompactOrdinaryEffects")
    elif kind in {"ordinary_review", "profile_review"}:
        allowed.add("CompactReceiptSelections")
    elif kind == "resolution_review":
        allowed |= {"CompactResolutionEndpoints", "CompactResolutionPairs", "CompactResolutionMovements"}
    _require(all(table in allowed or not values for table, values in rows.items()))
    groups = _named(rows, "CompactReceiptGroups")
    ordinals = {row["ordinal"] for row in groups}
    _require(-1 in ordinals and (kind == "profile_review" or ordinals == {-1}))
    controls = {
        "ordinary_change": {"basis_sha256", "profile_sha256", "reason", "preview_sha256", "request_sha256"},
        "profile_review": {"basis_sha256", "profile_sha256", "reason", "preview_sha256", "request_sha256"},
        "ordinary_review": {"source_id", "source_kind", "basis_sha256", "profile_sha256", "reason", "preview_sha256"},
        "category_post": set(),
        "category_correction": {"original_entry_id", "reason"},
        "resolution_review": {
            "basis_sha256",
            "profile_sha256",
            "reason",
            "preview_sha256",
            "request_sha256",
            "max_day_gap",
            "matching_rule",
        },
    }
    for group in groups:
        group_kind = "ordinary_review" if kind == "profile_review" and group["ordinal"] >= 0 else kind
        allowed_columns = controls[group_kind] | {"ordinal", "has_preferences"}
        _require(all(name in allowed_columns or value is None for name, value in group.items()))
    preference_groups = {row["group_ordinal"] for row in _named(rows, "CompactReceiptPreferences")}
    _require(preference_groups == {row["ordinal"] for row in groups if row["has_preferences"] == 1})
    _require(all(row["group_ordinal"] in preference_groups for row in _named(rows, "CompactReceiptIntroductions")))
    selected_results = {name for index, name in enumerate(_RESULT_FIELDS) if result_mask & (1 << index)}
    _require(all(row["result_kind"] in selected_results for row in _named(rows, "CompactReceiptRevisions")))


def _expand(connection, kind, rows, result_mask, *, oracle=None):
    _member_shape(kind, rows, result_mask)
    ids, source_ids = _row_identifiers(rows)
    maps = _maps(connection, identifiers=ids, oracle=oracle)
    _, source_refs, source_hashes = _source_maps(connection, identifiers=source_ids)
    journals, entry_keys = _expanded_journals(rows, maps)
    revisions, drafts = _expanded_revisions(connection, rows, maps)
    value = _group_value(rows, -1, maps, kind=kind)
    if kind == "ordinary_change":
        value["effects"] = _expanded_effects(rows, maps, source_refs, source_hashes, journals)
    elif kind in {"ordinary_review", "profile_review"}:
        if kind == "ordinary_review":
            value = _expanded_legacy(rows, -1, value, maps, source_refs, journals, drafts)
        else:
            children = _ordered([item for item in _named(rows, "CompactReceiptGroups") if item["ordinal"] >= 0])
            value["children"] = [
                _expanded_legacy(
                    rows,
                    child["ordinal"],
                    _group_value(rows, child["ordinal"], maps, kind="ordinary_review"),
                    maps,
                    source_refs,
                    journals,
                    drafts,
                )
                for child in children
            ]
    elif kind in {"category_post", "category_correction"}:
        value["entries"] = journals.get((-1, "entries", -1), [])
    elif kind == "resolution_review":
        value = _expanded_resolution(connection, rows, value, maps, source_refs)
    result = {}
    for index, name in enumerate(_RESULT_FIELDS):
        if result_mask & (1 << index):
            result[name] = (
                entry_keys
                if name == "entry_keys"
                else [effect["selection"]["row_id"] for effect in value["effects"]]
                if name == "row_ids"
                else revisions[name]
            )
    return {"format_version": 2, "request_kind": kind, "request": value}, result


_HEADER_FIELDS = (
    "id",
    "request_id",
    "request_kind",
    "format_version",
    "request_sha256",
    "result_sha256",
    "members_sha256",
    "expected_revision",
    "committed_revision",
    "authorization_generation",
    "result_fields",
    "record_sha256",
    "created_at",
)


def _result_mask(result):
    _require(type(result) is dict and result and set(result) <= set(_RESULT_FIELDS))
    return sum(1 << index for index, name in enumerate(_RESULT_FIELDS) if name in result)


def _safe(value):
    if type(value) is bytes:
        return value.hex()
    if type(value) in {list, tuple}:
        return [_safe(child) for child in value]
    return value


def _members_digest(rows):
    ordered = []
    for table in sorted(rows):
        indexes = tuple(_FIELDS[table].index(name) for name in _ORDERS[table].split(","))
        values = sorted(rows[table], key=lambda value: tuple(value[index] for index in indexes))
        ordered.append([table, [_safe(value) for value in values]])
    return _hash(ordered)


def _header_digest(header):
    return _hash([_safe(header[name]) for name in _HEADER_FIELDS if name not in {"id", "record_sha256"}])


def _load_rows(connection, receipt_id):
    return {
        table: connection.execute(
            "SELECT " + ",".join(columns) + " FROM " + table + " WHERE receipt_id=? ORDER BY " + _ORDERS[table],
            (receipt_id,),
        ).fetchall()
        for table, columns in _FIELDS.items()
    }


def _identity(kind, request):
    if kind == "ordinary_change" or kind == "profile_review":
        return _PREFIXES[kind] + request["request_sha256"]
    if kind == "ordinary_review":
        from parsetrail.core.transaction_posting import ordinary_request_digest

        return _PREFIXES[kind] + ordinary_request_digest(request)
    if kind == "category_post":
        return _PREFIXES[kind] + request["entries"][0]["key"]
    if kind == "category_correction":
        return _PREFIXES[kind] + request["entries"][1]["key"]
    return _PREFIXES[kind] + request["preview_sha256"]


def _verify_logical(connection, kind, logical, result, *, oracle=None):
    from parsetrail.core.profile_store import _decode_journal
    from parsetrail.core.transaction_posting import _receipt_effects, _verify_request_digests

    if kind != "resolution_review":
        _verify_request_digests(kind, logical)
    else:
        _require(logical["matching_rule"] == "resolution-plan-1")
        _require(type(logical["pairs"]) is list and logical["pairs"])
        _require(all(pair["posting_allowed"] is True for pair in logical["pairs"]))
        _require(len({tuple(pair) for pair in logical["manual_pairs"]}) == len(logical["manual_pairs"]))
        _require(
            {tuple(pair) for pair in logical["manual_pairs"]}
            <= {(pair["outgoing_id"], pair["incoming_id"]) for pair in logical["pairs"]}
        )
        _verify_resolution_window(connection, logical)
    _receipt_effects(connection, kind, logical, result, _decode_journal, entries=oracle, receipt_format=2)


def _verify_resolution_window(connection, request):
    """Prove selected date spans from historical SQL facts, without a full graph."""
    identities = [item["id"] for item in request["plan"]["snapshot"]["items"] if not item["id"].startswith("row:")]
    bounds = {}
    for key, day in connection.execute(
        "SELECT u.key,f.posting_date FROM UnresolvedTransferLegs u JOIN UnresolvedTransferFacts f ON f.event_id=u.event_id WHERE u.key IN (SELECT value FROM json_each(?)) "
        "UNION ALL SELECT e.key,c.effective_date FROM LoanEvents e JOIN LoanTransferComponents c ON c.event_id=e.event_id WHERE e.key IN (SELECT value FROM json_each(?)) "
        "UNION ALL SELECT e.key,f.effective_date FROM LoanOriginationEvents e JOIN OriginationTransferFacts f ON f.event_id=e.event_id WHERE e.key IN (SELECT value FROM json_each(?))",
        (json.dumps(identities),) * 3,
    ):
        bounds.setdefault(key, []).append(date.fromisoformat(day).toordinal())
    for movement in request["added_movements"]:
        bounds["row:" + movement["row_id"]] = [date.fromisoformat(movement["posting_date"]).toordinal()]
    maximum = request["plan"]["snapshot"]["max_day_gap"]
    _require(type(maximum) is int and 0 <= maximum <= 31)
    for pair in request["pairs"]:
        outgoing, incoming = bounds[pair["outgoing_id"]], bounds[pair["incoming_id"]]
        actual = max(abs(min(outgoing) - max(incoming)), abs(max(outgoing) - min(incoming)))
        _require(type(pair["day_gap"]) is int and actual == pair["day_gap"] and actual <= maximum)


def _checked(connection, row, *, oracle=None):
    try:
        header = dict(zip(_HEADER_FIELDS, row, strict=True))
        _require(header["format_version"] == 2 and header["request_kind"] in SUPPORTED_KINDS)
        _require(type(header["id"]) is int and header["id"] > 0)
        _require(
            type(header["expected_revision"]) is int
            and type(header["committed_revision"]) is int
            and 0 <= header["expected_revision"] < header["committed_revision"]
        )
        _require(type(header["authorization_generation"]) is str and bool(header["authorization_generation"]))
        _require(type(header["result_fields"]) is int and 0 < header["result_fields"] < 256)
        _require(header["record_sha256"] == _header_digest(header))
        rows = _load_rows(connection, header["id"])
        _require(_members_digest(rows) == header["members_sha256"])
        logical, result = _expand(connection, header["request_kind"], rows, header["result_fields"], oracle=oracle)
        _require(_hash(logical) == header["request_sha256"] and _hash(result) == header["result_sha256"])
        _require(_identity(header["request_kind"], logical["request"]) == header["request_id"])
        _verify_logical(connection, header["request_kind"], logical["request"], result, oracle=oracle)
        return header, logical, result
    except (TypeError, ValueError, KeyError, IndexError, StopIteration, AttributeError, RecursionError, OverflowError):
        raise _error() from None


def expected_insert_changes(connection, request_kind, payload, result):
    """Exact mandatory rows + revision-trigger effects for a new typed receipt."""
    del connection
    logical = selected_request(request_kind, payload)["request"]
    # Predict only the physical shape. The actual writer independently resolves
    # and proves every selected reference; predicting its row count needs no
    # second read/construction of those same immutable records.
    children = tuple(_legacy_children(request_kind, logical))
    count = 2 + sum(len(result.get(kind, ())) for kind in _REVISION_KINDS)
    groups = [logical] + ([child for _, child in children] if request_kind == "profile_review" else [])
    for group in groups:
        prefs = group.get("plan", group).get("preferences")
        if prefs is not None:
            count += 1 + len(prefs["import_intro_profiles"])
    if request_kind == "ordinary_change":
        count += len(logical["effects"]) + sum(len(effect["entries"]) for effect in logical["effects"])
    elif request_kind in {"ordinary_review", "profile_review"}:
        count += len(children) if request_kind == "profile_review" else 0
        count += sum(
            len(child["selections"]) + len(child["entries"]) + len(child["transfer_entries"]) for _, child in children
        )
    elif request_kind in {"category_post", "category_correction"}:
        count += len(logical["entries"])
    else:
        count += len(logical["plan"]["snapshot"]["items"]) + len(logical["pairs"]) + 2 * len(logical["added_movements"])
    return 2 * count


def read_request_receipt(connection, request_id, payload, *, authorization_generation):
    row = connection.execute(
        "SELECT " + ",".join(_HEADER_FIELDS) + " FROM CompactPostingReceipts WHERE request_id=?",
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    if connection.execute("SELECT 1 FROM PostingRequestReceipts WHERE request_id=?", (request_id,)).fetchone():
        raise _error("posting_receipt_identity_conflict")
    header, logical, result = _checked(connection, row)
    try:
        expected = selected_request(header["request_kind"], payload)
    except (ValueError, TypeError, KeyError, IndexError):
        raise _error("posting_request_conflict") from None
    if logical != expected or header["authorization_generation"] != authorization_generation:
        raise _error("posting_request_conflict")
    return result


def record_request_receipt(
    connection, *, request_id, request_kind, payload, expected_revision, authorization_generation, result
):
    from parsetrail.core.profile_store import _decode_journal
    from parsetrail.core.transaction_posting import _receipt_effects, _verify_request_digests

    if not connection.in_transaction:
        raise _error("posting_requires_write_transaction")
    if any(
        connection.execute(f"SELECT 1 FROM {table} WHERE request_id=?", (request_id,)).fetchone()
        for table in ("PostingRequestReceipts", "CompactPostingReceipts")
    ):
        raise _error("posting_request_conflict")
    try:
        _require(request_kind in SUPPORTED_KINDS)
        _verify_request_digests(request_kind, payload)
        _receipt_effects(connection, request_kind, payload, result, _decode_journal, receipt_format=2)
        logical = selected_request(request_kind, payload)
        rows = _build_rows(connection, request_kind, logical["request"], result)
        mask = _result_mask(result)
        expanded, actual = _expand(connection, request_kind, rows, mask)
        _require(expanded == logical and actual == result)
        _require(_identity(request_kind, logical["request"]) == request_id)
        count = 1 + sum(len(values) for values in rows.values())
        revision = connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
        _require(type(expected_revision) is int and 0 <= expected_revision <= revision)
        _require(type(authorization_generation) is str and bool(authorization_generation))
        created = connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        identifier = connection.execute("SELECT coalesce(max(id),0)+1 FROM CompactPostingReceipts").fetchone()[0]
        header = {
            "id": identifier,
            "request_id": request_id,
            "request_kind": request_kind,
            "format_version": 2,
            "request_sha256": _hash(logical),
            "result_sha256": _hash(result),
            "members_sha256": _members_digest(rows),
            "expected_revision": expected_revision,
            "committed_revision": revision + count,
            "authorization_generation": authorization_generation,
            "result_fields": mask,
            "created_at": created,
        }
        header["record_sha256"] = _header_digest(header)
        before = connection.total_changes
        connection.execute(
            "INSERT INTO CompactPostingReceipts("
            + ",".join(_HEADER_FIELDS)
            + ") VALUES ("
            + ",".join("?" for _ in _HEADER_FIELDS)
            + ")",
            tuple(header[name] for name in _HEADER_FIELDS),
        )
        for table, columns in _FIELDS.items():
            if rows[table]:
                connection.executemany(
                    "INSERT INTO "
                    + table
                    + "(receipt_id,"
                    + ",".join(columns)
                    + ") VALUES ("
                    + ",".join("?" for _ in range(len(columns) + 1))
                    + ")",
                    ((identifier, *value) for value in rows[table]),
                )
        _require(connection.total_changes - before == count * 2)
        _require(
            connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
            == header["committed_revision"]
        )
    except (TypeError, ValueError, KeyError, IndexError, StopIteration, AttributeError, RecursionError, OverflowError):
        raise _error() from None


def audit_request_receipts(connection, decode_journal, *, entries=None):
    del decode_journal
    identifiers, covered = set(), set()
    current = connection.execute("SELECT commit_revision FROM ProfileState WHERE singleton=1").fetchone()[0]
    for row in connection.execute("SELECT " + ",".join(_HEADER_FIELDS) + " FROM CompactPostingReceipts ORDER BY id"):
        header, _logical, result = _checked(connection, row, oracle=entries)
        if (
            header["committed_revision"] > current
            or connection.execute(
                "SELECT 1 FROM PostingRequestReceipts WHERE request_id=?", (header["request_id"],)
            ).fetchone()
        ):
            raise _error()
        identifiers.add(header["request_id"])
        covered.update(result.get("entry_keys", ()))
    return identifiers, covered
