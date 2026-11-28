"""Compact normalized journal persistence and immutable manifest parity.

These are persistence primitives, not review authorization. Financial services
must run the exact ledger and policy checks before insertion and own the atomic
journal/source-use/correction/receipt transaction. Nothing here commits it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date

from parsetrail.core.ledger import Allocation, JournalEntry, Posting, minor_units
from parsetrail.core.v2_command_serialization import command_fields, command_json_default
from parsetrail.core.v2_evidence_reference import (
    decode_derived_allocation,
    decode_source_allocation,
)
from parsetrail.core.v2_financial_bindings import REFERENCE_SQL
from parsetrail.core.v2_storage_ids import entity_ids, observation_ids


class JournalStorageError(ValueError):
    """Redacted malformed, conflicting, or incomplete persisted journal."""


JOURNAL_SQL = """
CREATE TRIGGER materialize_journal_entry AFTER INSERT ON JournalEntries BEGIN
    SELECT CASE WHEN parsetrail_journal_manifest_valid(NEW.payload,NEW.key) IS NOT 1
        THEN RAISE(ABORT,'journal_entry_invalid') END;
    INSERT INTO JournalEntryFacts VALUES(NEW.entry_id,json_extract(NEW.payload,'$.event_id'),
        json_extract(NEW.payload,'$.posting_date'),json_extract(NEW.payload,'$.description'),
        json_extract(NEW.payload,'$.origin'),json_extract(NEW.payload,'$.reviewed'),
        json_extract(NEW.payload,'$.reason'),NEW.entry_id);
    INSERT INTO JournalPostings
        SELECT NEW.entry_id,CAST(p.key AS INTEGER),a.id,json_extract(p.value,'$.amount_minor')
        FROM json_each(NEW.payload,'$.postings') p
        LEFT JOIN Accounts a ON a.key=json_extract(p.value,'$.account_id');
    INSERT INTO JournalPostingAllocations
        SELECT NEW.entry_id,CAST(p.key AS INTEGER),CAST(a.key AS INTEGER),o.row_id,d.observation_id,
            json_extract(a.value,'$.amount_minor')
        FROM json_each(NEW.payload,'$.postings') p,json_each(p.value,'$.allocations') a
        LEFT JOIN Sources s ON s.sha256=unhex(substr(json_extract(a.value,'$.observation_id'),11,64))
            AND substr(json_extract(a.value,'$.observation_id'),1,10)='source:v1:'
            AND length(json_extract(a.value,'$.observation_id'))=204
        LEFT JOIN SourceExtractions x ON x.source_id=s.id
            AND x.canonical_sha256=unhex(substr(json_extract(a.value,'$.observation_id'),76,64))
        LEFT JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id
        LEFT JOIN SourceFactNodes n ON n.extraction_id=h.extraction_id
            AND n.logical_id=unhex(substr(json_extract(a.value,'$.observation_id'),141,64))
        LEFT JOIN SourceObservations o ON o.row_id=n.node_id AND o.extraction_id=x.id
        LEFT JOIN DerivedFinancialObservations d ON d.key=substr(json_extract(a.value,'$.observation_id'),12)
            AND substr(json_extract(a.value,'$.observation_id'),1,11)='derived:v1:';
    INSERT INTO CurrentJournalEntries VALUES(NEW.entry_id,1);
END;
CREATE TRIGGER materialize_journal_correction AFTER INSERT ON JournalCorrections BEGIN
    UPDATE CurrentJournalEntries SET active=0 WHERE entry_id IN (NEW.original_id,NEW.reversal_id);
END;
CREATE TRIGGER materialize_journal_retirement AFTER INSERT ON JournalRetirements BEGIN
    UPDATE CurrentJournalEntries SET active=0 WHERE entry_id IN (NEW.original_id,NEW.reversal_id);
END;
"""


def journal_payload(entry: JournalEntry) -> str:
    payload = command_fields(entry)
    payload["posting_date"] = entry.posting_date.isoformat()
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=command_json_default, allow_nan=False)


def decode_journal(payload: str) -> JournalEntry:
    try:
        if type(payload) is not str:
            raise ValueError
        data = json.loads(payload)
        entry = JournalEntry(
            key=data["key"],
            event_id=data["event_id"],
            posting_date=date.fromisoformat(data["posting_date"]),
            description=data["description"],
            postings=tuple(
                Posting(p["account_id"], p["amount_minor"], tuple(Allocation(**a) for a in p["allocations"]))
                for p in data["postings"]
            ),
            origin=data["origin"],
            reviewed=data["reviewed"],
            reason=data["reason"],
        )
        if (
            any(type(value) is not str or not value for value in (entry.key, entry.event_id, entry.description))
            or entry.origin not in {"imported", "manual", "opening", "reversal"}
            or type(entry.reviewed) is not bool
            or type(entry.reason) is not str
            or len(entry.postings) < 2
        ):
            raise ValueError
        for posting in entry.postings:
            if type(posting.account_id) is not str or not posting.account_id:
                raise ValueError
            minor_units(posting.amount_minor)
            for allocation in posting.allocations:
                minor_units(allocation.amount_minor)
                if type(allocation.observation_id) is str and allocation.observation_id.startswith("source:"):
                    decode_source_allocation(allocation.observation_id)
                else:
                    decode_derived_allocation(allocation.observation_id)
        if sum(p.amount_minor for p in entry.postings) != 0 or journal_payload(entry) != payload:
            raise ValueError
        return entry
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, OverflowError):
        raise JournalStorageError("journal_entry_invalid") from None


def configure_journal_connection(connection: sqlite3.Connection) -> None:
    """Install the mandatory exact manifest guard on each writer connection.

    The callback returns a boolean, never a possibly overflowing aggregate.
    An unconfigured connection cannot insert through the mandatory trigger.
    """

    def valid(payload, key):
        try:
            return int(decode_journal(payload).key == key)
        except (TypeError, ValueError):
            return 0

    connection.create_function("parsetrail_journal_manifest_valid", 2, valid, deterministic=True)

    class ExactBalance:
        def __init__(self):
            self.total = 0
            self.valid = True

        def step(self, amount):
            if type(amount) is not int or not -(2**63) < amount < 2**63 or amount == 0:
                self.valid = False
            else:
                self.total += amount

        def finalize(self):
            return int(self.valid and self.total == 0)

    connection.create_aggregate("parsetrail_exact_balance", 1, ExactBalance)


def insert_journal(connection: sqlite3.Connection, entry: JournalEntry) -> tuple[int, bool]:
    """Insert a canonical manifest after complete set identity resolution.

    The caller owns financial validation and transaction completion. An exact
    retry returns its existing storage ID; a changed same-key entry refuses.
    """
    if not connection.in_transaction:
        raise JournalStorageError("journal_write_requires_transaction")
    payload = journal_payload(entry)
    if decode_journal(payload) != entry:
        raise JournalStorageError("journal_entry_invalid")
    prior = connection.execute("SELECT entry_id FROM JournalEntries WHERE key=?", (entry.key,)).fetchone()
    if prior is not None:
        # Admission verifies the immutable manifest. Routine retry uses the
        # mandatory normalized projection and never opens the cold payload.
        if read_journals(connection, entry_keys=(entry.key,)) != (entry,):
            raise JournalStorageError("journal_key_conflict")
        return prior[0], False
    entity_ids(connection, "account", (p.account_id for p in entry.postings))
    source_refs = []
    derived = []
    for posting in entry.postings:
        for allocation in posting.allocations:
            if allocation.observation_id.startswith("source:"):
                source_refs.append(decode_source_allocation(allocation.observation_id))
            else:
                derived.append(decode_derived_allocation(allocation.observation_id))
    observation_ids(connection, source_refs)
    entity_ids(connection, "derived_observation", derived)
    identifier = connection.execute(
        "INSERT INTO JournalEntries(key,payload) VALUES (?,?) RETURNING entry_id", (entry.key, payload)
    ).fetchone()[0]
    return identifier, True


def _selection(keys):
    if keys is None:
        return "", ()
    if type(keys) not in {tuple, list} or any(type(key) is not str or not key for key in keys):
        raise JournalStorageError("journal_entry_keys_invalid")
    return " WHERE j.key IN (SELECT value FROM json_each(?))", (json.dumps(tuple(dict.fromkeys(keys))),)


def read_journals(
    connection: sqlite3.Connection, *, entry_keys=None, active_only=False, allow_missing=False
) -> tuple[JournalEntry, ...]:
    """Read complete normalized entries in three queries, with boundary joins."""
    if not connection.in_transaction:
        raise JournalStorageError("journal_read_requires_snapshot")
    selected, args = _selection(entry_keys)
    if entry_keys is not None and not entry_keys:
        return ()
    allocations = {}
    for key, posting, ordinal, reference, amount in connection.execute(
        "SELECT j.key,a.posting_ordinal,a.allocation_ordinal,CASE WHEN a.source_observation_id IS NOT NULL "
        "THEN 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
        "ELSE 'derived:v1:'||d.key END,a.amount_minor "
        "FROM JournalPostingAllocations a JOIN JournalEntries j ON j.entry_id=a.entry_id "
        "LEFT JOIN SourceObservations o ON o.row_id=a.source_observation_id "
        "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=o.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN DerivedFinancialObservations d ON d.observation_id=a.derived_observation_id"
        + selected
        + " ORDER BY a.entry_id,a.posting_ordinal,a.allocation_ordinal",
        args,
    ):
        bucket = allocations.setdefault((key, posting), [])
        if type(ordinal) is not int or ordinal != len(bucket) or reference is None:
            raise JournalStorageError("journal_projection_integrity")
        bucket.append(Allocation(reference, amount))
    postings = {}
    coordinates = set()
    for key, ordinal, account, amount in connection.execute(
        "SELECT j.key,p.posting_ordinal,a.key,p.amount_minor FROM JournalPostings p "
        "JOIN JournalEntries j ON j.entry_id=p.entry_id JOIN Accounts a ON a.id=p.account_id"
        + selected
        + " ORDER BY p.entry_id,p.posting_ordinal",
        args,
    ):
        bucket = postings.setdefault(key, [])
        if type(ordinal) is not int or ordinal != len(bucket):
            raise JournalStorageError("journal_projection_integrity")
        coordinates.add((key, ordinal))
        bucket.append(Posting(account, amount, tuple(allocations.get((key, ordinal), ()))))
    if set(allocations) - coordinates:
        raise JournalStorageError("journal_projection_integrity")
    expected_active = (
        "(co.original_id IS NULL AND ci.reversal_id IS NULL AND ro.original_id IS NULL AND ri.reversal_id IS NULL)"
    )
    where = selected + (
        (" AND " if selected else " WHERE ")
        + "(e.entry_id IS NULL OR c.entry_id IS NULL OR c.active=1 OR "
        + expected_active
        + ")"
        if active_only
        else ""
    )
    entries = []
    for (
        key,
        event,
        day,
        description,
        origin,
        reviewed,
        reason,
        identifier,
        sequence,
        active,
        expected,
    ) in connection.execute(
        "SELECT j.key,e.event_id,e.posting_date,e.description,e.origin,e.reviewed,e.reason,j.entry_id,e.sequence,c.active,"
        + expected_active
        + " "
        "FROM JournalEntries j LEFT JOIN JournalEntryFacts e ON e.entry_id=j.entry_id "
        "LEFT JOIN CurrentJournalEntries c ON c.entry_id=j.entry_id "
        "LEFT JOIN JournalCorrections co ON co.original_id=j.entry_id "
        "LEFT JOIN JournalCorrections ci ON ci.reversal_id=j.entry_id "
        "LEFT JOIN JournalRetirements ro ON ro.original_id=j.entry_id "
        "LEFT JOIN JournalRetirements ri ON ri.reversal_id=j.entry_id" + where + " ORDER BY j.entry_id",
        args,
    ):
        if type(sequence) is not int or sequence != identifier:
            raise JournalStorageError("journal_projection_integrity")
        if type(active) is not int or active != expected:
            raise JournalStorageError("journal_current_integrity")
        selected_postings = tuple(postings.get(key, ()))
        if (
            len(selected_postings) < 2
            or any(type(p.amount_minor) is not int or p.amount_minor == 0 for p in selected_postings)
            or sum(p.amount_minor for p in selected_postings) != 0
        ):
            raise JournalStorageError("journal_projection_integrity")
        entries.append(
            JournalEntry(
                key,
                event,
                date.fromisoformat(day),
                description,
                selected_postings,
                origin,
                bool(reviewed),
                reason,
            )
        )
    entries = tuple(entries)
    if not active_only and (
        set(postings) - {entry.key for entry in entries}
        or (not allow_missing and entry_keys is not None and {entry.key for entry in entries} != set(entry_keys))
    ):
        raise JournalStorageError("journal_projection_integrity")
    return entries


def audit_journal_projections(connection: sqlite3.Connection) -> None:
    """Compare SQL records with independently decoded immutable manifests."""
    if connection.execute(
        "SELECT 1 FROM JournalEntries j LEFT JOIN JournalEntryFacts e ON e.entry_id=j.entry_id "
        "WHERE e.sequence IS NULL OR typeof(e.sequence)<>'integer' OR e.sequence<>j.entry_id LIMIT 1"
    ).fetchone():
        raise JournalStorageError("journal_projection_integrity")
    normalized = {entry.key: entry for entry in read_journals(connection)}
    expected = {
        key: decode_journal(payload)
        for key, payload in connection.execute("SELECT key,payload FROM JournalEntries ORDER BY entry_id")
    }
    if expected != normalized:
        raise JournalStorageError("journal_projection_integrity")
    expected_active = {identifier for (identifier,) in connection.execute("SELECT entry_id FROM JournalEntries")}
    for original, reversal in connection.execute(
        "SELECT original_id,reversal_id FROM JournalCorrections UNION ALL SELECT original_id,reversal_id FROM JournalRetirements"
    ):
        expected_active.discard(original)
        expected_active.discard(reversal)
    current = dict(connection.execute("SELECT entry_id,active FROM CurrentJournalEntries"))
    if current != {
        identifier: int(identifier in expected_active)
        for (identifier,) in connection.execute("SELECT entry_id FROM JournalEntries")
    }:
        raise JournalStorageError("journal_current_integrity")


def read_source_uses(connection, table="JournalAllocations", *, active_only=False, entry_keys=None):
    """Exact source consumption with integer joins and portable evidence keys."""
    if table not in {"JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"}:
        raise JournalStorageError("invalid_source_use_table")
    if not connection.in_transaction:
        raise JournalStorageError("journal_read_requires_snapshot")
    selected, args = _selection(entry_keys)
    if entry_keys is not None and not entry_keys:
        return ()
    where = selected + ((" AND " if selected else " WHERE ") + "c.active=1" if active_only else "")
    return tuple(
        connection.execute(
            "SELECT j.key," + REFERENCE_SQL + ",u.amount_minor FROM " + table + " u "
            "JOIN JournalEntries j ON j.entry_id=u.entry_id JOIN CurrentJournalEntries c ON c.entry_id=u.entry_id "
            "JOIN SourceObservations o ON o.row_id=u.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
            + where
            + " ORDER BY u.entry_id,u.row_id",
            args,
        )
    )


def read_current_consumption(connection):
    if not connection.in_transaction:
        raise JournalStorageError("journal_read_requires_snapshot")
    return dict(
        connection.execute(
            "SELECT " + REFERENCE_SQL + ",c.amount_minor FROM CurrentSourceConsumption c "
            "JOIN SourceObservations o ON o.row_id=c.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
        )
    )
