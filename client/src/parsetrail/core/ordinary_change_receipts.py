"""Independent SQL verification of immutable ordinary-change receipt effects.

This reader never trusts preparation caches, current review-row projections, or
the fact that an envelope checksum is valid. Historical receipts remain valid
after subsequent corrections; current-head retry authority is checked separately.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

from parsetrail.core.cash_source_policy import transfer_review_scope
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.storage_ids import digest_hex, observation_ids


def validate_receipt_effects(connection, payload, result, decode_journal, *, entries=None):
    from parsetrail.core.profile_store import ProfileFormatError

    try:
        # Retain the receipt-dispatch signature; admitted routine reads use the
        # authoritative normalized tables. Admission may supply its independent
        # decoded journal oracle, whose parity was audited from raw manifests.
        del decode_journal
        _validate(connection, payload, result, oracle=entries)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RecursionError, OverflowError):
        raise ProfileFormatError("ordinary_change_receipt_effects_changed") from None


def _require(condition):
    if not condition:
        raise ValueError


_SOURCE_JOINS = (
    " JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
    "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
)


def selected_observation_ids(connection, row_ids, *, current=False):
    return observation_ids(connection, tuple(map(decode_source_allocation, row_ids)), current=current)


def read_review_records(connection, kind, *, row_ids=None, revision_ids=None):
    """Read exact historical review proofs as portable canonical fields."""
    if kind not in {"pending", "zero"} or (row_ids is None) == (revision_ids is None):
        raise ValueError("invalid_review_record_scope")
    if row_ids is not None:
        ids = tuple(selected_observation_ids(connection, row_ids).values())
        where = " WHERE r.row_id IN (SELECT value FROM json_each(?))"
    else:
        ids = tuple(revision_ids)
        where = " WHERE r.revision_id IN (SELECT value FROM json_each(?))"
    common = "SELECT r.revision_id," + REFERENCE_SQL + ",lower(hex(s.sha256)),a.key,"
    if kind == "pending":
        columns = (
            "NULL,r.context_sha256,r.prior_revision_id,r.action,r.request_basis,r.reason,r.record_sha256,r.created_at"
        )
        table, category = "PendingTransferReviews", ""
    else:
        columns = "c.key,r.purpose,r.prior_revision_id,r.action,r.reason,r.request_basis,r.record_sha256,r.created_at"
        table, category = "ZeroAmountReviews", " LEFT JOIN Accounts c ON c.id=r.category_id"
    query = (
        common
        + columns
        + ",r.extraction_id,o.extraction_id FROM "
        + table
        + " r JOIN SourceObservations o ON o.row_id=r.row_id"
        + _SOURCE_JOINS
        + "LEFT JOIN Accounts a ON a.id=r.account_id"
        + category
        + where
        + " ORDER BY r.revision_id"
    )
    result = []
    physical_rows = connection.execute(query, (json.dumps(ids),)).fetchall()
    if kind == "pending":
        from parsetrail.core.storage_event_sides import canonical_movement_payloads

        movements = canonical_movement_payloads(connection, "PendingTransferReviews", (row[0] for row in physical_rows))
    for physical in physical_rows:
        if physical[-2] != physical[-1]:
            raise ValueError("review_extraction_owner_mismatch")
        record = list(physical[:-2])
        record[10] = digest_hex(record[10])
        if kind == "pending":
            record[4] = movements[record[0]]
            record[5] = digest_hex(record[5])
        result.append(tuple(record))
    return tuple(result)


def _source_facts(connection, row_ids):
    ids = selected_observation_ids(connection, row_ids)
    return {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT "
            + REFERENCE_SQL
            + ",lower(hex(s.sha256)),o.amount_minor,o.row_role,o.amount_provenance FROM SourceObservations o"
            + _SOURCE_JOINS
            + "WHERE o.row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple(ids.values())),),
        )
    }


def _source_actions(connection, action_ids):
    result = {}
    for record in connection.execute(
        "SELECT r.action_id,"
        + REFERENCE_SQL
        + ",j.key,v.key,r.kind,r.request_basis,r.original_sha256,r.inverse_sha256,r.reason,r.record_sha256,r.created_at "
        "FROM SourceInterpretationActions r JOIN SourceObservations o ON o.row_id=r.row_id"
        + _SOURCE_JOINS
        + "JOIN JournalEntries j ON j.entry_id=r.entry_id JOIN JournalEntries v ON v.entry_id=r.reversal_id "
        "WHERE r.action_id IN (SELECT value FROM json_each(?))",
        (json.dumps(tuple(action_ids)),),
    ):
        fields = list(record)
        for index in (6, 7, 9):
            fields[index] = digest_hex(fields[index])
        result[fields[0]] = tuple(fields)
    return result


def _validate(connection, payload, result, *, oracle=None):
    from parsetrail.core.journal_reads import read_journal_entries
    from parsetrail.core.loan_payments import digest
    from parsetrail.core.pending_transfers import _digest as pending_digest
    from parsetrail.core.profile_store import (
        CATEGORY_PURPOSE_KINDS,
        _category_purpose,
        _journal_payload,
        _transfer_record_digest,
    )

    fields = {
        "row_ids",
        "entry_keys",
        "pending_transfer_revision_ids",
        "zero_review_revision_ids",
        "source_interpretation_action_ids",
    }
    _require(type(result) is dict and fields <= set(result) <= fields | {"asset_value_revision_ids"})
    if "asset_value_revision_ids" in result:
        fields.add("asset_value_revision_ids")
        _require(bool(result["asset_value_revision_ids"]))
    effects = payload["effects"]
    _require(type(effects) is list and 0 < len(effects) <= 2000)
    for field in fields:
        values = result[field]
        _require(type(values) is list and len(set(values)) == len(values))
        _require(all(type(value) is (str if field in {"row_ids", "entry_keys"} else int) for value in values))
        if field not in {"row_ids", "entry_keys"}:
            _require(all(value > 0 for value in values))
    row_ids = [effect["selection"]["row_id"] for effect in effects]
    expected_entries = [entry for effect in effects for entry in effect["entries"]]
    _require(result["row_ids"] == row_ids)
    _require(result["entry_keys"] == [entry["key"] for entry in expected_entries])
    original_keys = [effect["before_entry_key"] for effect in effects if effect["before_entry_key"] is not None]
    keys = tuple(dict.fromkeys(result["entry_keys"] + original_keys))
    entries = {entry.key: entry for entry in read_journal_entries(connection, entry_keys=keys)}
    _require(set(entries) == set(keys))
    if oracle is not None:
        _require(all(oracle.get(key) == entry for key, entry in entries.items()))
    originals = {key: _journal_payload(entry) for key, entry in entries.items()}
    for expected in expected_entries:
        _require(command_payload(entries[expected["key"]]) == expected)
    sources = _source_facts(connection, row_ids)
    _require(set(sources) == set(row_ids))
    accounts = dict(connection.execute("SELECT key,kind FROM Accounts WHERE role='category'"))
    from parsetrail.core.asset_acquisitions import PURPOSES as ASSET_PURPOSES
    from parsetrail.core.asset_acquisitions import _digest, acquisition_key

    assets = {
        key
        for (key,) in connection.execute(
            "SELECT key FROM Accounts WHERE role='financial' AND kind='asset' AND product_type='tangible_asset'"
        )
    }
    asset_records = {
        record[0]: record[1:]
        for record in connection.execute(
            "SELECT j.key,q.key,a.key,q.kind,"
            + REFERENCE_SQL
            + ",parent.key,q.cost_qualification,lower(hex(q.record_sha256)) "
            "FROM AssetAcquisitions q JOIN JournalEntries j ON j.entry_id=q.entry_id JOIN Accounts a ON a.id=q.asset_account_id "
            "JOIN SourceObservations o ON o.row_id=q.source_row_id"
            + _SOURCE_JOINS
            + "LEFT JOIN AssetAcquisitions parent ON parent.id=q.return_acquisition_id WHERE j.key IN (SELECT value FROM json_each(?))",
            (json.dumps(keys),),
        )
    }
    _validate_selected_reviews(connection, row_ids, sources, accounts)
    allocations = {}
    for key, row, amount in connection.execute(
        "SELECT j.key,"
        + REFERENCE_SQL
        + ",a.amount_minor FROM JournalAllocations a JOIN JournalEntries j ON j.entry_id=a.entry_id "
        "JOIN SourceObservations o ON o.row_id=a.row_id"
        + _SOURCE_JOINS
        + "WHERE j.key IN (SELECT value FROM json_each(?))",
        (json.dumps(keys),),
    ):
        allocations.setdefault(key, []).append((row, amount))
    corrections = {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT j.key,v.key,p.key,c.reason FROM JournalCorrections c JOIN JournalEntries j ON j.entry_id=c.original_id "
            "JOIN JournalEntries v ON v.entry_id=c.reversal_id JOIN JournalEntries p ON p.entry_id=c.replacement_id WHERE j.key IN (SELECT value FROM json_each(?))",
            (json.dumps(original_keys),),
        )
    }
    retirements = {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT j.key,v.key,r.reason FROM JournalRetirements r JOIN JournalEntries j ON j.entry_id=r.original_id "
            "JOIN JournalEntries v ON v.entry_id=r.reversal_id WHERE j.key IN (SELECT value FROM json_each(?))",
            (json.dumps(original_keys),),
        )
    }
    pending = {
        row[0]: row
        for row in read_review_records(connection, "pending", revision_ids=result["pending_transfer_revision_ids"])
    }
    zeros = {
        row[0]: row for row in read_review_records(connection, "zero", revision_ids=result["zero_review_revision_ids"])
    }
    actions = _source_actions(connection, result["source_interpretation_action_ids"])
    _require(set(pending) == set(result["pending_transfer_revision_ids"]))
    _require(set(zeros) == set(result["zero_review_revision_ids"]))
    _require(set(actions) == set(result["source_interpretation_action_ids"]))
    pending_ids, zero_ids, action_ids = (
        iter(result["pending_transfer_revision_ids"]),
        iter(result["zero_review_revision_ids"]),
        iter(result["source_interpretation_action_ids"]),
    )
    used_pending, used_zeros, used_actions = [], [], []
    for effect in effects:
        selection = effect["selection"]
        row_id = selection["row_id"]
        source, amount, role, provenance = sources[row_id]
        _require(effect["source_sha256"] == source and role == "activity" and provenance == "observed")
        _require(effect["kind"] in {"cash", "card", "register"})
        _require(selection["action"] in {"classify", "needs_review"})
        purpose, category = effect["after_purpose"], effect["after_category_id"]
        before_asset = effect.get("before_asset_account_id")
        after_asset = effect.get("after_asset_account_id")
        expected_budget_effect = (-amount if purpose in ASSET_PURPOSES else 0) - (
            -amount if effect["before_purpose"] in ASSET_PURPOSES else 0
        )
        _require(
            type(effect.get("budget_effect_minor", 0)) is int
            and effect.get("budget_effect_minor", 0) == expected_budget_effect
        )
        if purpose not in ASSET_PURPOSES:
            _require(after_asset is None and effect.get("acquisition_id") is None)
        else:
            _require(type(effect.get("asset_name")) is str and 0 < len(effect["asset_name"].strip()) <= 200)
            _require(selection.get("asset_account_id") in {None, after_asset})
            _require(
                selection.get("new_asset_name") is None
                or (purpose == "asset_purchase" and selection.get("asset_account_id") == after_asset)
            )
        _require(selection["expected_entry_key"] == effect["before_entry_key"])
        if selection["action"] == "needs_review":
            _require(purpose is None and category is None)
        else:
            _require(purpose == (selection["purpose"] or effect["before_purpose"]))
            _require(category == (selection["category_id"] if purpose not in ("transfer", *ASSET_PURPOSES) else None))
            _require(
                purpose in ("transfer", *ASSET_PURPOSES) or accounts.get(category) == CATEGORY_PURPOSE_KINDS[purpose]
            )
        expected = [entries[entry["key"]] for entry in effect["entries"]]
        original = entries.get(effect["before_entry_key"])
        correction = original is not None and selection["action"] == "classify" and purpose == effect["before_purpose"]
        if original is not None:
            _require(len(original.postings) == 2 and original.origin == "imported" and original.reviewed is True)
            _require(original.key.startswith(f"review:{effect['kind']}:"))
            _require(allocations.get(original.key) == [(row_id, amount)])
            _require(original.postings[0].amount_minor == amount and original.postings[1].amount_minor == -amount)
            _require(original.postings[1].account_id == (before_asset or effect["before_category_id"]))
            if effect["before_purpose"] in ASSET_PURPOSES:
                _require(before_asset in assets and original.key in asset_records)
                _require(
                    asset_records[original.key][1:4]
                    == (
                        before_asset,
                        "return" if effect["before_purpose"] == "asset_purchase_return" else "purchase",
                        row_id,
                    )
                )
            else:
                _require(before_asset is None)
                _require(_category_purpose(amount, accounts[effect["before_category_id"]]) == effect["before_purpose"])
            _require(original.posting_date.isoformat() == effect["accounting_date"])
            _require(selection["accounting_date"] in {None, effect["accounting_date"]})
            inverse = expected[0]
            _require(inverse.origin == "reversal" and inverse.reviewed is True and inverse.reason == payload["reason"])
            _require(inverse.event_id == original.event_id and inverse.posting_date == original.posting_date)
            _require(inverse.description == ("Reversal: " if correction else "Retirement: ") + original.description)
            _require(
                inverse.key
                == ("reversal:" if correction else "retirement:") + hashlib.sha256(original.key.encode()).hexdigest()
            )
            _require(len(inverse.postings) == 2 and not allocations.get(inverse.key))
            _require(
                all(
                    p.account_id == old.account_id and p.amount_minor == -old.amount_minor and not p.allocations
                    for p, old in zip(inverse.postings, original.postings, strict=True)
                )
            )
            if correction:
                _require(corrections.get(original.key) == (inverse.key, expected[1].key, payload["reason"]))
                if purpose in ASSET_PURPOSES:
                    _require(effect["before_purpose"] == purpose)
                else:
                    _require(accounts[effect["before_category_id"]] == accounts[category])
            else:
                _require(retirements.get(original.key) == (inverse.key, payload["reason"]))
                number = next(action_ids)
                used_actions.append(number)
                action = actions[number]
                _require(action[1:6] == (row_id, original.key, inverse.key, "withdraw", payload["basis_sha256"]))
                _require(
                    action[6:9]
                    == (
                        hashlib.sha256(originals[original.key].encode()).hexdigest(),
                        hashlib.sha256(originals[inverse.key].encode()).hexdigest(),
                        payload["reason"],
                    )
                )
                _require(action[9] == _transfer_record_digest(*action[:9]))
        monetary = amount != 0 and purpose in (*CATEGORY_PURPOSE_KINDS, *ASSET_PURPOSES)
        _require(len(expected) == int(original is not None) + int(monetary))
        if monetary:
            entry = expected[-1]
            _require(entry.origin == "imported" and entry.reviewed is True and entry.reason == payload["reason"])
            _require(entry.key.startswith(f"review:{effect['kind']}:"))
            _require(entry.event_id == f"source:{row_id}" and len(entry.postings) == 2)
            _require(entry.posting_date.isoformat() == effect["accounting_date"])
            _require(entry.postings[0].amount_minor == amount and entry.postings[1].amount_minor == -amount)
            destination = effect.get("after_asset_account_id") if purpose in ASSET_PURPOSES else category
            _require(entry.postings[1].account_id == destination and not entry.postings[1].allocations)
            _require([(a.observation_id, a.amount_minor) for a in entry.postings[0].allocations] == [(row_id, amount)])
            _require(allocations.get(entry.key) == [(row_id, amount)])
            if purpose in ASSET_PURPOSES:
                _require(destination in assets and entry.key in asset_records)
                record = asset_records[entry.key]
                key, target, kind, source_row, parent, qualification, checksum = record
                expected_kind = "return" if purpose == "asset_purchase_return" else "purchase"
                _require(
                    (key, target, kind, source_row, parent)
                    == (
                        acquisition_key(entry.key),
                        destination,
                        expected_kind,
                        row_id,
                        selection.get("return_acquisition_id"),
                    )
                )
                _require(effect.get("acquisition_id") == key and qualification == "recorded")
                fields = [
                    key,
                    entry.key,
                    target,
                    kind,
                    source_row,
                    parent,
                    None,
                    qualification,
                    entry.posting_date.isoformat(),
                    -amount,
                ]
                _require(checksum == _digest(fields))
                _require((amount < 0) == (purpose == "asset_purchase"))
            else:
                _require(_category_purpose(amount, accounts[category]) == purpose)
            if original:
                _require(
                    entry.postings[0].account_id == original.postings[0].account_id
                    and entry.description == original.description
                    and entry.posting_date == original.posting_date
                )
        if amount == 0:
            _require(not expected and purpose != "transfer")
            number = next(zero_ids)
            used_zeros.append(number)
            zero = zeros[number]
            _require(zero[1:3] == (row_id, source))
            _require(
                zero[7:10]
                == (
                    "withdrawn" if selection["action"] == "needs_review" else "reviewed",
                    payload["reason"],
                    payload["basis_sha256"],
                )
            )
            if selection["action"] == "classify":
                _require(zero[4:6] == (category, purpose))
            else:
                _require(zero[4:6] == (effect["before_category_id"], effect["before_purpose"]))
            _require(zero[10] == digest(list(zero[:-2]) + [zero[-1]]))
        if purpose == "transfer" or effect["before_purpose"] == "transfer":
            number = next(pending_ids)
            used_pending.append(number)
            pending_row = pending[number]
            _require(pending_row[1:3] == (row_id, source))
            action = "pending" if purpose == "transfer" else "withdrawn"
            _require(pending_row[7:10] == (action, payload["basis_sha256"], payload["reason"]))
            movement = json.loads(pending_row[4])
            _require(
                (movement["row_id"], movement["source_sha256"], movement["amount_minor"], movement["account_id"])
                == (row_id, source, amount, pending_row[3])
            )
            if purpose == "transfer":
                _require(
                    movement["posting_date"] == effect["transfer_date"]
                    and movement["date_provenance"] == effect["transfer_date_provenance"]
                )
            _require(pending_row[10] == pending_digest(["pending-transfer-1", *pending_row[:10], pending_row[11]]))
    _require(used_pending == result["pending_transfer_revision_ids"])
    _require(used_zeros == result["zero_review_revision_ids"])
    _require(used_actions == result["source_interpretation_action_ids"])
    _validate_new_asset_values(connection, effects, result.get("asset_value_revision_ids", []))


def _validate_new_asset_values(connection, effects, revision_ids):
    """Bind initial values to exact purchase/source effects, never the latest estimate."""
    from parsetrail.core.loan_payments import digest

    drafts = {}
    for effect in effects:
        selection = effect["selection"]
        proposal = selection.get("new_asset_valuation")
        name, account = selection.get("new_asset_name"), selection.get("asset_account_id")
        if proposal is not None:
            _require(
                selection["action"] == "classify"
                and selection["purpose"] == "asset_purchase"
                and effect["after_purpose"] == "asset_purchase"
                and name is not None
                and account == effect.get("after_asset_account_id")
                and type(proposal) is dict
                and set(proposal) == {"value_date", "amount_minor", "annual_rate_basis_points", "reason"}
            )
            day, amount, rate, reason = (
                proposal["value_date"],
                proposal["amount_minor"],
                proposal["annual_rate_basis_points"],
                proposal["reason"],
            )
            _require(type(day) is str and date.fromisoformat(day).isoformat() == day)
            _require(type(amount) is int and 0 <= amount < 2**63)
            _require(rate is None or type(rate) is int and -10000 <= rate <= 100000)
            _require(type(reason) is str and 0 < len(reason.strip()) <= 500)
        if name is not None:
            metadata = (name, proposal)
            _require(drafts.setdefault(account, metadata) == metadata)
    expected = [(account, proposal) for account, (_name, proposal) in drafts.items() if proposal is not None]
    _require(len(expected) == len(revision_ids))
    if not expected:
        return
    saved = {
        row[0]: row
        for row in connection.execute(
            "WITH selected AS (SELECT v.* FROM TangibleAssetValues v "
            "WHERE v.revision_id IN (SELECT value FROM json_each(?))), "
            "first_values AS (SELECT account_id,min(revision_id) AS initial_revision FROM TangibleAssetValues "
            "WHERE account_id IN (SELECT account_id FROM selected) GROUP BY account_id) "
            "SELECT v.revision_id,a.key,v.value_date,v.amount_minor,v.annual_rate_basis_points,v.reason,"
            "lower(hex(v.record_sha256)),v.created_at,first.initial_revision FROM selected v "
            "JOIN Accounts a ON a.id=v.account_id JOIN first_values first ON first.account_id=v.account_id",
            (json.dumps(revision_ids),),
        )
    }
    _require(set(saved) == set(revision_ids))
    for number, (account, proposal) in zip(revision_ids, expected, strict=True):
        record = saved[number]
        _require(number == record[8])
        _require(
            record[1:6]
            == (
                account,
                proposal["value_date"],
                proposal["amount_minor"],
                proposal["annual_rate_basis_points"],
                proposal["reason"].strip(),
            )
        )
        _require(record[6] == digest([*record[:6], record[7]]))


def _validate_selected_reviews(connection, row_ids, sources, accounts):
    """Retry verifies selected immutable decision chains without global scans."""
    from parsetrail.core.loan_payments import digest
    from parsetrail.core.pending_transfers import _digest as pending_digest
    from parsetrail.core.profile_store import CATEGORY_PURPOSE_KINDS

    zeros = read_review_records(connection, "zero", row_ids=row_ids)
    previous = {}
    for record in zeros:
        number, row, source, account, category, purpose, prior, action, reason, basis, checksum, created = record
        before = previous.get(row)
        _require(type(number) is int and number > 0 and type(reason) is str and 0 < len(reason.strip()) <= 500)
        _require(reason == reason.strip() and sources[row] == (source, 0, "activity", "observed"))
        _require(purpose in CATEGORY_PURPOSE_KINDS and accounts.get(category) == CATEGORY_PURPOSE_KINDS[purpose])
        _require(prior == (before[0] if before else None) and action in {"reviewed", "withdrawn"})
        if action == "withdrawn":
            _require(before is not None and before[7] == "reviewed" and record[1:6] == before[1:6])
        _require(checksum == digest(list(record[:-2]) + [created]))
        previous[row] = record
    pending = read_review_records(connection, "pending", row_ids=row_ids)
    previous = {}
    for record in pending:
        number, row, source, account, movement_json, context, prior, action, basis, reason, checksum, created = record
        before = previous.get(row)
        movement = json.loads(movement_json)
        _require(type(number) is int and number > 0 and type(reason) is str and 0 < len(reason.strip()) <= 500)
        _require(reason == reason.strip() and prior == (before[0] if before else None))
        _require(action in {"pending", "withdrawn"})
        _require(
            (movement["row_id"], movement["source_sha256"], movement["amount_minor"], movement["account_id"])
            == (row, source, sources[row][1], account)
        )
        _require(sources[row] == (source, movement["amount_minor"], "activity", "observed"))
        _require(
            transfer_review_scope(movement["account_kind"], movement["tracking_scope"])
            and movement["date_allowed"] is True
        )
        if action == "withdrawn":
            _require(before is not None and before[7] == "pending" and record[1:6] == before[1:6])
        _require(checksum == pending_digest(["pending-transfer-1", *record[:10], created]))
        previous[row] = record
