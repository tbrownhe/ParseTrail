"""Independent SQL verification of immutable ordinary-change receipt effects.

This reader never trusts preparation caches, current review-row projections, or
the fact that an envelope checksum is valid. Historical receipts remain valid
after subsequent corrections; current-head retry authority is checked separately.
"""

from __future__ import annotations

import hashlib
import json

from parsetrail.core.v2_command_serialization import command_payload


def validate_receipt_effects(connection, payload, result, decode_journal, *, entries=None):
    from parsetrail.core.v2_profile_store import ProfileFormatError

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


def _selected(connection, table, id_column, ids, columns="*"):
    return connection.execute(
        f"SELECT {columns} FROM {table} WHERE {id_column} IN (SELECT value FROM json_each(?))",
        (json.dumps(tuple(ids)),),
    ).fetchall()


def _validate(connection, payload, result, *, oracle=None):
    from parsetrail.core.v2_journal_reads import read_journal_entries
    from parsetrail.core.v2_loan_payments import digest
    from parsetrail.core.v2_pending_transfers import _digest as pending_digest
    from parsetrail.core.v2_profile_store import (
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
    _require(type(result) is dict and set(result) == fields)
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
    sources = {
        row[0]: row[1:]
        for row in _selected(
            connection,
            "SourceObservations",
            "row_id",
            row_ids,
            "row_id,source_sha256,amount_minor,row_role,amount_provenance",
        )
    }
    _require(set(sources) == set(row_ids))
    accounts = dict(connection.execute("SELECT id,kind FROM Accounts WHERE role='category'"))
    _validate_selected_reviews(connection, row_ids, sources, accounts)
    allocations = {}
    for key, row, amount in _selected(
        connection, "JournalAllocations", "entry_key", keys, "entry_key,row_id,amount_minor"
    ):
        allocations.setdefault(key, []).append((row, amount))
    corrections = {
        row[0]: row[1:]
        for row in _selected(
            connection,
            "JournalCorrections",
            "original_key",
            original_keys,
            "original_key,reversal_key,replacement_key,reason",
        )
    }
    retirements = {
        row[0]: row[1:]
        for row in _selected(
            connection, "JournalRetirements", "original_key", original_keys, "original_key,reversal_key,reason"
        )
    }
    pending = {
        row[0]: row
        for row in _selected(
            connection, "PendingTransferReviews", "revision_id", result["pending_transfer_revision_ids"]
        )
    }
    zeros = {
        row[0]: row
        for row in _selected(connection, "ZeroAmountReviews", "revision_id", result["zero_review_revision_ids"])
    }
    actions = {
        row[0]: row
        for row in _selected(
            connection, "SourceInterpretationActions", "action_id", result["source_interpretation_action_ids"]
        )
    }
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
        _require(selection["expected_entry_key"] == effect["before_entry_key"])
        if selection["action"] == "needs_review":
            _require(purpose is None and category is None)
        else:
            _require(purpose == (selection["purpose"] or effect["before_purpose"]))
            _require(category == (selection["category_id"] if purpose != "transfer" else None))
            _require(purpose == "transfer" or accounts.get(category) == CATEGORY_PURPOSE_KINDS[purpose])
        expected = [entries[entry["key"]] for entry in effect["entries"]]
        original = entries.get(effect["before_entry_key"])
        correction = original is not None and selection["action"] == "classify" and purpose == effect["before_purpose"]
        if original is not None:
            _require(len(original.postings) == 2 and original.origin == "imported" and original.reviewed is True)
            _require(original.key.startswith(f"review:{effect['kind']}:"))
            _require(allocations.get(original.key) == [(row_id, amount)])
            _require(original.postings[0].amount_minor == amount and original.postings[1].amount_minor == -amount)
            _require(original.postings[1].account_id == effect["before_category_id"])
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
        monetary = amount != 0 and purpose in CATEGORY_PURPOSE_KINDS
        _require(len(expected) == int(original is not None) + int(monetary))
        if monetary:
            entry = expected[-1]
            _require(entry.origin == "imported" and entry.reviewed is True and entry.reason == payload["reason"])
            _require(entry.key.startswith(f"review:{effect['kind']}:"))
            _require(entry.event_id == f"source:{row_id}" and len(entry.postings) == 2)
            _require(entry.posting_date.isoformat() == effect["accounting_date"])
            _require(entry.postings[0].amount_minor == amount and entry.postings[1].amount_minor == -amount)
            _require(entry.postings[1].account_id == category and not entry.postings[1].allocations)
            _require([(a.observation_id, a.amount_minor) for a in entry.postings[0].allocations] == [(row_id, amount)])
            _require(allocations.get(entry.key) == [(row_id, amount)])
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


def _validate_selected_reviews(connection, row_ids, sources, accounts):
    """Retry verifies selected immutable decision chains without global scans."""
    from parsetrail.core.v2_loan_payments import digest
    from parsetrail.core.v2_pending_transfers import _digest as pending_digest
    from parsetrail.core.v2_profile_store import CATEGORY_PURPOSE_KINDS

    zeros = sorted(_selected(connection, "ZeroAmountReviews", "row_id", row_ids))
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
    pending = sorted(_selected(connection, "PendingTransferReviews", "row_id", row_ids))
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
        _require(movement["tracking_scope"] == "account_total" and movement["date_allowed"] is True)
        if action == "withdrawn":
            _require(before is not None and before[7] == "pending" and record[1:6] == before[1:6])
        _require(checksum == pending_digest(["pending-transfer-1", *record[:10], created]))
        previous[row] = record
