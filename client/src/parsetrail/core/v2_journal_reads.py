"""Normalized current journal reads. Full manifests belong to audit only."""

from dataclasses import dataclass
from datetime import date

from parsetrail.core.ledger import Allocation, JournalEntry, Posting


def read_journal_entries(connection, *, active_only=False):
    allocations = {}
    for key, posting, _ordinal, row_id, amount in connection.execute(
        "SELECT entry_key,posting_ordinal,allocation_ordinal,row_id,amount_minor "
        "FROM JournalPostingAllocations ORDER BY entry_key,posting_ordinal,allocation_ordinal"
    ):
        allocations.setdefault((key, posting), []).append(Allocation(row_id, amount))
    postings = {}
    for key, ordinal, account, amount in connection.execute(
        "SELECT entry_key,posting_ordinal,account_id,amount_minor FROM JournalPostings ORDER BY entry_key,posting_ordinal"
    ):
        postings.setdefault(key, []).append(Posting(account, amount, tuple(allocations.get((key, ordinal), ()))))
    where = " WHERE c.active=1" if active_only else ""
    return tuple(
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
            + " ORDER BY e.sequence"
        )
    )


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
