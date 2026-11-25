"""Normalized current journal reads. Full manifests belong to audit only."""

import json
from dataclasses import dataclass
from datetime import date

from parsetrail.core.ledger import Allocation, JournalEntry, Posting


def read_journal_entries(connection, *, active_only=False, entry_keys=None):
    """Read complete entries in three queries, optionally for an exact key set.

    Filtering never trims a selected entry's postings or allocations. The
    default remains the complete normalized inventory used by common readers.
    """
    if entry_keys is not None:
        if type(entry_keys) not in {tuple, list} or any(type(key) is not str or not key for key in entry_keys):
            raise ValueError("journal_entry_keys_invalid")
        if not entry_keys:
            return ()
        arguments = (json.dumps(tuple(dict.fromkeys(entry_keys)), separators=(",", ":")),)
        selected = " WHERE entry_key IN (SELECT value FROM json_each(?))"
    else:
        arguments, selected = (), ""
    allocations = {}
    for key, posting, ordinal, row_id, amount in connection.execute(
        "SELECT entry_key,posting_ordinal,allocation_ordinal,row_id,amount_minor "
        "FROM JournalPostingAllocations" + selected + " ORDER BY entry_key,posting_ordinal,allocation_ordinal",
        arguments,
    ):
        bucket = allocations.setdefault((key, posting), [])
        if entry_keys is not None and (type(ordinal) is not int or ordinal != len(bucket)):
            raise ValueError("journal_projection_integrity")
        bucket.append(Allocation(row_id, amount))
    postings = {}
    posting_coordinates = set() if entry_keys is not None else None
    for key, ordinal, account, amount in connection.execute(
        "SELECT entry_key,posting_ordinal,account_id,amount_minor FROM JournalPostings"
        + selected
        + " ORDER BY entry_key,posting_ordinal",
        arguments,
    ):
        bucket = postings.setdefault(key, [])
        if entry_keys is not None and (type(ordinal) is not int or ordinal != len(bucket)):
            raise ValueError("journal_projection_integrity")
        if posting_coordinates is not None:
            posting_coordinates.add((key, ordinal))
        bucket.append(Posting(account, amount, tuple(allocations.get((key, ordinal), ()))))
    if entry_keys is not None and set(allocations) - posting_coordinates:
        raise ValueError("journal_projection_integrity")
    clauses = ["c.active=1"] if active_only else []
    if entry_keys is not None:
        clauses.append("e.entry_key IN (SELECT value FROM json_each(?))")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    result = tuple(
        JournalEntry(
            key,
            event,
            date.fromisoformat(day),
            description,
            tuple(postings.get(key, ())),
            origin,
            bool(reviewed),
            reason,
        )
        for key, event, day, description, origin, reviewed, reason in connection.execute(
            "SELECT e.entry_key,e.event_id,e.posting_date,e.description,e.origin,e.reviewed,e.reason "
            "FROM JournalEntryFacts e JOIN CurrentJournalEntries c ON c.entry_key=e.entry_key"
            + where
            + " ORDER BY e.sequence",
            arguments,
        )
    )
    if entry_keys is not None and not active_only and set(postings) - {entry.key for entry in result}:
        raise ValueError("journal_projection_integrity")
    return result


@dataclass
class JournalIndex:
    entries: dict
    active: dict
    by_row: dict
    consumption: dict


def journal_index(store):
    connection = store.connection
    epoch = connection.total_changes
    # The public command scope pins one snapshot. Its fresh token avoids a
    # revision SELECT for every selected row; total_changes still sees rollback.
    from parsetrail.core.v2_transactions import snapshot_generation

    scope = snapshot_generation(connection)
    revision = scope if scope is not None else store.profile_revision()
    cached = getattr(store, "_normal_journal_index", None)
    if connection.in_transaction and cached is not None and cached[:2] == (epoch, revision):
        return cached[2]
    entries = {entry.key: entry for entry in read_journal_entries(connection)}
    active_keys = {key for (key,) in connection.execute("SELECT entry_key FROM CurrentJournalEntries WHERE active=1")}
    active = {key: entry for key, entry in entries.items() if key in active_keys}
    by_row = {}
    for row_id, key in connection.execute(
        "SELECT row_id,entry_key FROM JournalAllocations UNION "
        "SELECT row_id,entry_key FROM LoanSourceUses UNION "
        "SELECT row_id,entry_key FROM LoanOriginationSourceUses"
    ):
        if key in active:
            by_row.setdefault(row_id, []).append(active[key])
    index = JournalIndex(
        entries, active, by_row, dict(connection.execute("SELECT row_id,amount_minor FROM CurrentSourceConsumption"))
    )
    if connection.in_transaction:
        store._normal_journal_index = (epoch, revision, index)
    return index
