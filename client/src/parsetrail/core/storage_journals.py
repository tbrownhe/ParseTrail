"""Compact normalized journal persistence and immutable manifest parity.

These are persistence primitives, not review authorization. Financial services
must run the exact ledger and policy checks before insertion and own the atomic
journal/source-use/correction/receipt transaction. Nothing here commits it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from parsetrail.core.command_serialization import command_fields, command_json_default
from parsetrail.core.evidence_reference import (
    decode_derived_allocation,
    decode_source_allocation,
)
from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.ledger import Allocation, JournalEntry, Posting, minor_units
from parsetrail.core.storage_ids import entity_ids, observation_ids


class JournalStorageError(ValueError):
    """Redacted malformed, conflicting, or incomplete persisted journal."""


JOURNAL_SQL = """
CREATE TRIGGER require_journal_finalization BEFORE INSERT ON JournalEntries BEGIN
    SELECT CASE WHEN NEW.finalize_id IS NULL OR NEW.finalize_id<>NEW.entry_id
        THEN RAISE(ABORT,'journal_finalization_required') END;
END;
CREATE TRIGGER finalize_journal_entry AFTER INSERT ON JournalFinalizations BEGIN
    SELECT CASE WHEN parsetrail_journal_rows_valid(NEW.entry_id) IS NOT 1
        THEN RAISE(ABORT,'journal_entry_invalid') END;
    INSERT INTO CurrentJournalEntries VALUES(NEW.entry_id,1);
END;
CREATE TRIGGER finalized_journal_facts BEFORE INSERT ON JournalEntryFacts
WHEN EXISTS(SELECT 1 FROM JournalFinalizations WHERE entry_id=NEW.entry_id)
BEGIN SELECT RAISE(ABORT,'journal_entry_finalized'); END;
CREATE TRIGGER finalized_journal_postings BEFORE INSERT ON JournalPostings
WHEN EXISTS(SELECT 1 FROM JournalFinalizations WHERE entry_id=NEW.entry_id)
BEGIN SELECT RAISE(ABORT,'journal_entry_finalized'); END;
CREATE TRIGGER finalized_journal_allocations BEFORE INSERT ON JournalPostingAllocations
WHEN EXISTS(SELECT 1 FROM JournalFinalizations WHERE entry_id=NEW.entry_id)
BEGIN SELECT RAISE(ABORT,'journal_entry_finalized'); END;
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


def _validate_record(entry: JournalEntry) -> None:
    if (
        any(type(value) is not str or not value for value in (entry.key, entry.event_id, entry.description))
        or entry.origin not in {"imported", "manual", "opening", "reversal"}
        or type(entry.reviewed) is not bool
        or type(entry.reason) is not str
        or len(entry.postings) < 2
    ):
        raise JournalStorageError("journal_entry_invalid")
    for posting in entry.postings:
        if type(posting.account_id) is not str or not posting.account_id:
            raise JournalStorageError("journal_entry_invalid")
        minor_units(posting.amount_minor)
        for allocation in posting.allocations:
            minor_units(allocation.amount_minor)
            if type(allocation.observation_id) is str and allocation.observation_id.startswith("source:"):
                decode_source_allocation(allocation.observation_id)
            else:
                decode_derived_allocation(allocation.observation_id)
    if sum(posting.amount_minor for posting in entry.postings) != 0:
        raise JournalStorageError("journal_entry_invalid")


def decode_journal(payload: str) -> JournalEntry:
    """Decode historical canonical commands/proofs, not journal storage."""
    try:
        if type(payload) is not str:
            raise ValueError
        data = json.loads(payload)
        raw_date = data["posting_date"]
        parsed_date = date.fromisoformat(raw_date)
        if parsed_date.isoformat() != raw_date:
            raise ValueError
        entry = JournalEntry(
            key=data["key"],
            event_id=data["event_id"],
            posting_date=parsed_date,
            description=data["description"],
            postings=tuple(
                Posting(p["account_id"], p["amount_minor"], tuple(Allocation(**a) for a in p["allocations"]))
                for p in data["postings"]
            ),
            origin=data["origin"],
            reviewed=data["reviewed"],
            reason=data["reason"],
        )
        _validate_record(entry)
        if journal_payload(entry) != payload:
            raise ValueError
        return entry
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, OverflowError):
        raise JournalStorageError("journal_entry_invalid") from None


def _read_finalizable_journal(connection, identifier):
    """One independent SQL scan, never the caller's DTO or a cached record."""
    rows = connection.execute(
        "SELECT j.key,ev.key,f.posting_date,f.description,f.origin,f.reviewed,f.reason,f.sequence,j.canonical_sha256,"
        "p.posting_ordinal,ac.key,p.amount_minor,ac.currency,a.allocation_ordinal,"
        "CASE WHEN a.source_observation_id IS NOT NULL THEN 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
        "ELSE CASE WHEN a.derived_observation_id IS NOT NULL THEN 'derived:v1:'||d.key END END,a.amount_minor "
        "FROM JournalEntries j LEFT JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
        "LEFT JOIN JournalEvents ev ON ev.event_id=f.event_id "
        "LEFT JOIN JournalPostings p ON p.entry_id=j.entry_id LEFT JOIN Accounts ac ON ac.id=p.account_id "
        "LEFT JOIN JournalPostingAllocations a ON a.entry_id=p.entry_id AND a.posting_ordinal=p.posting_ordinal "
        "LEFT JOIN SourceObservations o ON o.row_id=a.source_observation_id "
        "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=o.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN DerivedFinancialObservations d ON d.observation_id=a.derived_observation_id "
        "WHERE j.entry_id=? ORDER BY p.posting_ordinal,a.allocation_ordinal",
        (identifier,),
    )
    metadata, records = None, []
    for row in rows:
        head, ordinal, account, amount, currency, allocation, reference, allocated = row[:9], *row[9:]
        if metadata is None:
            metadata = head
        if head != metadata or type(ordinal) is not int or ordinal < 0 or currency != "USD":
            raise JournalStorageError("journal_entry_invalid")
        if ordinal == len(records):
            records.append([account, amount, []])
        elif ordinal != len(records) - 1 or records[ordinal][:2] != [account, amount]:
            raise JournalStorageError("journal_entry_invalid")
        allocations = records[ordinal][2]
        if allocation is not None:
            if type(allocation) is not int or allocation != len(allocations) or reference is None:
                raise JournalStorageError("journal_entry_invalid")
            allocations.append(Allocation(reference, allocated))
        elif reference is not None or allocated is not None:
            raise JournalStorageError("journal_entry_invalid")
    if metadata is None:
        raise JournalStorageError("journal_entry_invalid")
    key, event, raw_day, description, origin, reviewed, reason, sequence, checksum = metadata
    parsed = date.fromisoformat(raw_day)
    if parsed.isoformat() != raw_day or sequence != identifier or type(reviewed) is not int or reviewed not in (0, 1):
        raise JournalStorageError("journal_entry_invalid")
    entry = JournalEntry(
        key,
        event,
        parsed,
        description,
        tuple(Posting(account, amount, tuple(allocations)) for account, amount, allocations in records),
        origin,
        bool(reviewed),
        reason,
    )
    _validate_record(entry)
    if type(checksum) is not bytes or hashlib.sha256(journal_payload(entry).encode()).digest() != checksum:
        raise JournalStorageError("journal_entry_invalid")
    return entry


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

    def valid_rows(identifier):
        try:
            _read_finalizable_journal(connection, identifier)
            return 1
        except (ValueError, TypeError, AttributeError, sqlite3.Error, RecursionError):
            return 0

    connection.create_function("parsetrail_journal_rows_valid", 1, valid_rows)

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


@dataclass(frozen=True)
class _PreparedJournalInserts:
    connection_id: int
    snapshot: object
    entries: dict
    identifiers: dict
    accounts: dict
    sources: dict
    derived: dict
    events: dict
    created_events: set
    existing: set
    inserted: set = field(default_factory=set)


def prepare_journal_inserts(connection, entries):
    """Resolve immutable IDs set-wise for this one owned write snapshot only.

    The context carries no financial authority. The caller still preflights all
    effects and each stored entry undergoes independent SQL finalization.
    """
    from parsetrail.core.transactions import owns_write_transaction, snapshot_generation

    if not owns_write_transaction(connection):
        raise JournalStorageError("journal_preparation_requires_owned_transaction")
    selected = {}
    for entry in entries:
        _validate_record(entry)
        if entry.key in selected and selected[entry.key] != entry:
            raise JournalStorageError("journal_key_conflict")
        selected[entry.key] = entry
    identities = dict(
        connection.execute(
            "SELECT key,entry_id FROM JournalEntries WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(tuple(selected)),),
        )
    )
    if identities:
        actual = {entry.key: entry for entry in read_journals(connection, entry_keys=tuple(identities))}
        if any(actual[key] != selected[key] for key in identities):
            raise JournalStorageError("journal_key_conflict")
    accounts = entity_ids(
        connection, "account", (posting.account_id for entry in selected.values() for posting in entry.postings)
    )
    source_refs, derived_refs = [], []
    for entry in selected.values():
        for posting in entry.postings:
            for allocation in posting.allocations:
                if allocation.observation_id.startswith("source:"):
                    source_refs.append(decode_source_allocation(allocation.observation_id))
                else:
                    derived_refs.append(decode_derived_allocation(allocation.observation_id))
    sources, derived = (
        observation_ids(connection, source_refs),
        entity_ids(connection, "derived_observation", derived_refs),
    )
    event_keys = tuple(dict.fromkeys(entry.event_id for entry in selected.values()))
    events = dict(
        connection.execute(
            "SELECT key,event_id FROM JournalEvents WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(event_keys),),
        )
    )
    next_entry, next_event = connection.execute(
        "SELECT (SELECT COALESCE(MAX(entry_id),0)+1 FROM JournalEntries),(SELECT COALESCE(MAX(event_id),0)+1 FROM JournalEvents)"
    ).fetchone()
    known_events = set(events)
    existing = set(identities)
    for key in selected:
        if key not in identities:
            identities[key], next_entry = next_entry, next_entry + 1
    for key in event_keys:
        if key not in events:
            events[key], next_event = next_event, next_event + 1
    return _PreparedJournalInserts(
        id(connection),
        snapshot_generation(connection),
        MappingProxyType(selected),
        MappingProxyType(identities),
        MappingProxyType(accounts),
        MappingProxyType(sources),
        MappingProxyType(derived),
        MappingProxyType(events),
        known_events,
        existing,
    )


def insert_journal(connection: sqlite3.Connection, entry: JournalEntry, *, prepared=None) -> tuple[int, bool]:
    """Publish one immutable SQL record; its deferred seal FK forbids partial commit."""
    if not connection.in_transaction:
        raise JournalStorageError("journal_write_requires_transaction")
    try:
        _validate_record(entry)
    except (ValueError, TypeError, AttributeError):
        raise JournalStorageError("journal_entry_invalid") from None
    if prepared is not None:
        from parsetrail.core.transactions import snapshot_generation

        if (
            type(prepared) is not _PreparedJournalInserts
            or prepared.connection_id != id(connection)
            or prepared.snapshot is not snapshot_generation(connection)
            or prepared.snapshot is None
            or prepared.entries.get(entry.key) != entry
        ):
            raise JournalStorageError("journal_preparation_obsolete")
        if entry.key in prepared.existing or entry.key in prepared.inserted:
            if read_journals(connection, entry_keys=(entry.key,)) != (entry,):
                raise JournalStorageError("journal_key_conflict")
            return prepared.identifiers[entry.key], False
        accounts, sources, derived = prepared.accounts, prepared.sources, prepared.derived
        event_id, identifier = prepared.events[entry.event_id], prepared.identifiers[entry.key]
        if entry.event_id not in prepared.created_events:
            connection.execute("INSERT INTO JournalEvents(event_id,key) VALUES (?,?)", (event_id, entry.event_id))
            prepared.created_events.add(entry.event_id)
    else:
        prior = connection.execute("SELECT entry_id FROM JournalEntries WHERE key=?", (entry.key,)).fetchone()
        if prior is not None:
            if read_journals(connection, entry_keys=(entry.key,)) != (entry,):
                raise JournalStorageError("journal_key_conflict")
            return prior[0], False
        accounts = entity_ids(connection, "account", (p.account_id for p in entry.postings))
        source_refs, derived_refs = [], []
        for posting in entry.postings:
            for allocation in posting.allocations:
                if allocation.observation_id.startswith("source:"):
                    source_refs.append(decode_source_allocation(allocation.observation_id))
                else:
                    derived_refs.append(decode_derived_allocation(allocation.observation_id))
        sources = observation_ids(connection, source_refs)
        derived = entity_ids(connection, "derived_observation", derived_refs)
        event = connection.execute("SELECT event_id FROM JournalEvents WHERE key=?", (entry.event_id,)).fetchone()
        event_id = (
            event[0]
            if event is not None
            else connection.execute(
                "INSERT INTO JournalEvents(key) VALUES (?) RETURNING event_id", (entry.event_id,)
            ).fetchone()[0]
        )
        identifier = connection.execute("SELECT COALESCE(MAX(entry_id),0)+1 FROM JournalEntries").fetchone()[0]
    canonical = hashlib.sha256(journal_payload(entry).encode()).digest()
    connection.execute(
        "INSERT INTO JournalEntries(entry_id,key,canonical_sha256,finalize_id) VALUES (?,?,?,?)",
        (identifier, entry.key, canonical, identifier),
    )
    connection.execute(
        "INSERT INTO JournalEntryFacts VALUES (?,?,?,?,?,?,?,?)",
        (
            identifier,
            event_id,
            entry.posting_date.isoformat(),
            entry.description,
            entry.origin,
            int(entry.reviewed),
            entry.reason,
            identifier,
        ),
    )
    connection.executemany(
        "INSERT INTO JournalPostings VALUES (?,?,?,?)",
        ((identifier, ordinal, accounts[p.account_id], p.amount_minor) for ordinal, p in enumerate(entry.postings)),
    )
    allocations = []
    for posting_ordinal, posting in enumerate(entry.postings):
        for ordinal, allocation in enumerate(posting.allocations):
            if allocation.observation_id.startswith("source:"):
                source = sources[decode_source_allocation(allocation.observation_id)]
                target = None
            else:
                source = None
                target = derived[decode_derived_allocation(allocation.observation_id)]
            allocations.append((identifier, posting_ordinal, ordinal, source, target, allocation.amount_minor))
    connection.executemany("INSERT INTO JournalPostingAllocations VALUES (?,?,?,?,?,?)", allocations)
    connection.execute("INSERT INTO JournalFinalizations(entry_id) VALUES (?)", (identifier,))
    if prepared is not None:
        prepared.inserted.add(entry.key)
    return identifier, True


def _selection(keys):
    if keys is None:
        return "", ()
    if type(keys) not in {tuple, list} or any(type(key) is not str or not key for key in keys):
        raise JournalStorageError("journal_entry_keys_invalid")
    return " WHERE j.key IN (SELECT value FROM json_each(?))", (json.dumps(tuple(dict.fromkeys(keys))),)


def read_journals(
    connection: sqlite3.Connection, *, entry_keys=None, active_only=False, allow_missing=False, _allow_unfinalized=False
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
        canonical_digest,
        finalized,
    ) in connection.execute(
        "SELECT j.key,ev.key,e.posting_date,e.description,e.origin,e.reviewed,e.reason,j.entry_id,e.sequence,c.active,"
        + expected_active
        + ",j.canonical_sha256,z.entry_id "
        "FROM JournalEntries j LEFT JOIN JournalEntryFacts e ON e.entry_id=j.entry_id "
        "LEFT JOIN JournalEvents ev ON ev.event_id=e.event_id LEFT JOIN JournalFinalizations z ON z.entry_id=j.entry_id "
        "LEFT JOIN CurrentJournalEntries c ON c.entry_id=j.entry_id "
        "LEFT JOIN JournalCorrections co ON co.original_id=j.entry_id "
        "LEFT JOIN JournalCorrections ci ON ci.reversal_id=j.entry_id "
        "LEFT JOIN JournalRetirements ro ON ro.original_id=j.entry_id "
        "LEFT JOIN JournalRetirements ri ON ri.reversal_id=j.entry_id" + where + " ORDER BY j.entry_id",
        args,
    ):
        if type(sequence) is not int or sequence != identifier:
            raise JournalStorageError("journal_projection_integrity")
        if not _allow_unfinalized and (type(active) is not int or active != expected or finalized != identifier):
            raise JournalStorageError("journal_current_integrity")
        selected_postings = tuple(postings.get(key, ()))
        if (
            len(selected_postings) < 2
            or any(type(p.amount_minor) is not int or p.amount_minor == 0 for p in selected_postings)
            or sum(p.amount_minor for p in selected_postings) != 0
        ):
            raise JournalStorageError("journal_projection_integrity")
        try:
            parsed_date = date.fromisoformat(day)
            if parsed_date.isoformat() != day or reviewed not in (0, 1):
                raise ValueError
            entry = JournalEntry(
                key, event, parsed_date, description, selected_postings, origin, bool(reviewed), reason
            )
            _validate_record(entry)
            if (
                type(canonical_digest) is not bytes
                or hashlib.sha256(journal_payload(entry).encode()).digest() != canonical_digest
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise JournalStorageError("journal_projection_integrity") from None
        entries.append(entry)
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
    normalized = read_journals(connection)
    if len(normalized) != connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0]:
        raise JournalStorageError("journal_projection_integrity")
    if connection.execute("SELECT COUNT(*) FROM JournalFinalizations").fetchone()[0] != len(normalized):
        raise JournalStorageError("journal_finalization_integrity")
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


def stored_journal_payloads(connection, entry_keys=None):
    """Reconstruct historical canonical bytes from the authoritative typed rows."""
    owned = not connection.in_transaction
    if owned:
        connection.execute("BEGIN")
    try:
        return {entry.key: journal_payload(entry) for entry in read_journals(connection, entry_keys=entry_keys)}
    finally:
        if owned and connection.in_transaction:
            connection.execute("ROLLBACK")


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


def capture_legacy_journal_rows(connection):
    """Migration-only: prove every old manifest equals its independent typed rows."""
    headers = tuple(connection.execute("SELECT entry_id,key,payload,created_at FROM JournalEntries ORDER BY entry_id"))
    entries = {identifier: decode_journal(payload) for identifier, _key, payload, _created in headers}
    expected_facts = [
        (
            identifier,
            entry.event_id,
            entry.posting_date.isoformat(),
            entry.description,
            entry.origin,
            int(entry.reviewed),
            entry.reason,
            identifier,
        )
        for identifier, entry in entries.items()
    ]
    if list(connection.execute("SELECT * FROM JournalEntryFacts ORDER BY entry_id")) != expected_facts:
        raise JournalStorageError("journal_projection_integrity")
    expected_postings = [
        (identifier, index, posting.account_id, posting.amount_minor)
        for identifier, entry in entries.items()
        for index, posting in enumerate(entry.postings)
    ]
    actual_postings = list(
        connection.execute(
            "SELECT p.entry_id,p.posting_ordinal,a.key,p.amount_minor FROM JournalPostings p "
            "JOIN Accounts a ON a.id=p.account_id ORDER BY p.entry_id,p.posting_ordinal"
        )
    )
    if actual_postings != expected_postings:
        raise JournalStorageError("journal_projection_integrity")
    expected_allocations = [
        (identifier, index, ordinal, allocation.observation_id, allocation.amount_minor)
        for identifier, entry in entries.items()
        for index, posting in enumerate(entry.postings)
        for ordinal, allocation in enumerate(posting.allocations)
    ]
    actual_allocations = list(
        connection.execute(
            "SELECT a.entry_id,a.posting_ordinal,a.allocation_ordinal,CASE WHEN a.source_observation_id IS NOT NULL "
            "THEN 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
            "ELSE 'derived:v1:'||d.key END,a.amount_minor FROM JournalPostingAllocations a "
            "LEFT JOIN SourceObservations o ON o.row_id=a.source_observation_id "
            "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
            "LEFT JOIN SourceExtractions x ON x.id=o.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
            "LEFT JOIN DerivedFinancialObservations d ON d.observation_id=a.derived_observation_id "
            "ORDER BY a.entry_id,a.posting_ordinal,a.allocation_ordinal"
        )
    )
    if actual_allocations != expected_allocations:
        raise JournalStorageError("journal_projection_integrity")
    if any(key != entries[identifier].key for identifier, key, _payload, _created in headers):
        raise JournalStorageError("journal_entry_invalid")
    return headers, tuple(expected_facts)
