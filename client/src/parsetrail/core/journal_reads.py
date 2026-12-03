"""Normalized current journal reads. Full manifests belong to audit only."""

import json
import sqlite3
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

# Supporting provenance is distinct from raw-source consumption. Direct-school
# use and its inverse reference the lender evidence without consuming it twice.
ROW_ENTRY_SUPPORT_SQL = (
    "SELECT row_id,entry_id FROM JournalAllocations UNION "
    "SELECT row_id,entry_id FROM LoanSourceUses UNION SELECT row_id,entry_id FROM LoanOriginationSourceUses UNION "
    "SELECT loan_row_id,entry_id FROM LoanDirectSchoolUses UNION "
    "SELECT d.loan_row_id,r.reversal_id FROM LoanDirectSchoolUses d JOIN JournalRetirements r ON r.original_id=d.entry_id"
)


def selected_journal_entries(store, keys):
    """Complete selected entries, shared only within the unchanged read snapshot."""
    keys = tuple(dict.fromkeys(keys))
    cached = store._read_snapshot_cached("selected_journal_entries", dict)
    missing = tuple(dict.fromkeys(key for key in keys if key not in cached))
    if missing:
        try:
            found = {entry.key: entry for entry in read_journal_entries(store.connection, entry_keys=missing)}
        except ValueError:
            from parsetrail.core.profile_store import ProfileFormatError

            raise ProfileFormatError("journal_projection_integrity") from None
        cached.update((key, found.get(key)) for key in missing)
    return {key: cached[key] for key in keys if cached.get(key) is not None}


def exact_grouped_postings(connection, *, start, end, account_kind=None, financial=False, openings=()):
    """SQL grouped minor units with an exact integer overflow fallback.

    SQLite SUM refuses intermediate overflow. A refused aggregate is retried as
    scoped signed integers and accumulated with Python's arbitrary precision;
    no conversion through REAL or floating TOTAL is permitted.
    """
    where = " WHERE e.posting_date>=? AND e.posting_date<? AND e.reviewed=1"
    args = [start.isoformat(), end.isoformat()]
    if financial:
        where += " AND a.role='financial'"
    else:
        where += " AND a.role='category' AND a.kind=?"
        args.append(account_kind)
    scope = (
        " FROM JournalEntryFacts e JOIN JournalPostings p ON p.entry_id=e.entry_id "
        "JOIN JournalEntries j ON j.entry_id=e.entry_id "
        "JOIN Accounts a ON a.id=p.account_id" + where
    )
    opening_set = frozenset(openings)
    if opening_set:
        marker = "j.key IN (SELECT value FROM json_each(?))"
        arguments = [json.dumps(tuple(opening_set)), *args]
    else:
        marker, arguments = "0", args
    try:
        return tuple(
            connection.execute("SELECT a.key," + marker + ",SUM(p.amount_minor)" + scope + " GROUP BY 1,2", arguments)
        )
    except sqlite3.OperationalError as exc:
        if "integer overflow" not in str(exc):
            raise
    totals = {}
    for account, key, amount in connection.execute("SELECT a.key,j.key,p.amount_minor" + scope, args):
        group = account, int(key in opening_set)
        totals[group] = totals.get(group, 0) + amount
    return tuple((account, opening, amount) for (account, opening), amount in totals.items())


@dataclass(frozen=True)
class AccountJournalIndex:
    """Exact dated posting totals and complete detail for one canonical account."""

    dates: tuple
    rows: tuple
    prefix: tuple
    unreviewed_dates: tuple = ()

    def before(self, day):
        return self.prefix[bisect_left(self.dates, day)]

    def through(self, day):
        return self.prefix[bisect_right(self.dates, day)]

    def period(self, start, end):
        return self.rows[bisect_left(self.dates, start) : bisect_right(self.dates, end)]

    def unreviewed_through(self, day):
        return bool(self.unreviewed_dates and self.unreviewed_dates[0] <= day)


def account_journal_index(store):
    def build():
        from parsetrail.core.account_consolidation import identity_map

        canonical = identity_map(store)
        grouped = {}
        journal = journal_index(store)
        for entry in journal.entries.values():
            for posting in entry.postings:
                account = canonical.get(posting.account_id, posting.account_id)
                grouped.setdefault(account, []).append((entry, posting))
        result = {}
        for account, rows in grouped.items():
            rows.sort(key=lambda row: (row[0].posting_date, row[0].key))
            prefix = [0]
            for _entry, posting in rows:
                prefix.append(prefix[-1] + posting.amount_minor)
            result[account] = AccountJournalIndex(
                tuple(entry.posting_date for entry, _posting in rows),
                tuple(rows),
                tuple(prefix),
                tuple(
                    entry.posting_date for entry, _posting in rows if not entry.reviewed and entry.key in journal.active
                ),
            )
        return result

    return store._read_snapshot_cached("account_journal_index", build)


EMPTY_ACCOUNT_JOURNAL = AccountJournalIndex((), (), (0,))


def read_journal_entries(connection, *, active_only=False, entry_keys=None):
    """Read complete existing members; a not-yet-created lookup key is absent.

    Known-entry retry/audit uses the storage reader's strict default instead.
    """
    from parsetrail.core.storage_journals import read_journals

    return read_journals(connection, active_only=active_only, entry_keys=entry_keys, allow_missing=True)


@dataclass
class JournalIndex:
    entries: dict
    active: dict
    by_row: dict
    consumption: dict


def journal_index(store):
    connection = store.connection
    if not connection.in_transaction:
        from parsetrail.core.transactions import transaction_scope

        with transaction_scope(store):
            return journal_index(store)
    epoch = connection.total_changes
    # The public command scope pins one snapshot. Its fresh token avoids a
    # revision SELECT for every selected row; total_changes still sees rollback.
    from parsetrail.core.transactions import snapshot_generation

    scope = snapshot_generation(connection)
    revision = scope if scope is not None else store.profile_revision()
    cached = getattr(store, "_normal_journal_index", None)
    if connection.in_transaction and cached is not None and cached[:2] == (epoch, revision):
        return cached[2]
    entries = {entry.key: entry for entry in read_journal_entries(connection)}
    active_keys = {
        key
        for (key,) in connection.execute(
            "SELECT j.key FROM CurrentJournalEntries c JOIN JournalEntries j ON j.entry_id=c.entry_id WHERE c.active=1"
        )
    }
    active = {key: entry for key, entry in entries.items() if key in active_keys}
    by_row = {}
    for row_id, key in connection.execute(
        "WITH uses(row_id,entry_id) AS (" + ROW_ENTRY_SUPPORT_SQL + ") "
        "SELECT 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)),j.key "
        "FROM uses u JOIN SourceFactNodes n ON n.node_id=u.row_id "
        "JOIN SourceExtractions x ON x.id=n.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN JournalEntries j ON j.entry_id=u.entry_id"
    ):
        if key in active:
            by_row.setdefault(row_id, []).append(active[key])
    index = JournalIndex(
        entries,
        active,
        by_row,
        dict(
            connection.execute(
                "SELECT 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)),c.amount_minor "
                "FROM CurrentSourceConsumption c JOIN SourceFactNodes n ON n.node_id=c.row_id "
                "JOIN SourceExtractions x ON x.id=n.extraction_id JOIN Sources s ON s.id=x.source_id"
            )
        ),
    )
    if connection.in_transaction:
        store._normal_journal_index = (epoch, revision, index)
    return index
