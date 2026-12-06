"""Account-scoped inspection of the common active reviewed journal query."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.journal_reads import ROW_ENTRY_SUPPORT_SQL, selected_journal_entries
from parsetrail.core.ledger import JournalEntry
from parsetrail.core.profile_store import (
    JournalExportAccount,
    JournalExportCorrection,
    JournalExportRetirement,
    ProfileFormatError,
    ProfileStore,
    ReviewedJournalExport,
)
from parsetrail.core.transactions import transaction_scope


@dataclass(frozen=True)
class ReviewedEntryDrilldown:
    report: ReviewedJournalExport
    account: JournalExportAccount
    entries: tuple[JournalEntry, ...]
    total_minor: int
    corrections: tuple[JournalExportCorrection, ...]
    retirements: tuple[JournalExportRetirement, ...]
    related_keys: tuple[tuple[str, frozenset[str]], ...]
    audit_entries: tuple[JournalEntry, ...]
    member_account_ids: tuple[str, ...] = ()
    selected_entry: JournalEntry | None = None
    selected_entry_active: bool = False
    selected_inspection: bool = False
    selected_source_parents: tuple[tuple[str, str], ...] = ()
    selected_entry_exclusion: str | None = None

    def effect_minor(self, entry: JournalEntry) -> int:
        natural = -1 if self.account.kind in {"income", "liability"} else 1
        return natural * sum(
            p.amount_minor for p in entry.postings if p.account_id in (self.member_account_ids or (self.account.id,))
        )

    def entry_history(self, entry: JournalEntry):
        related = dict(self.related_keys).get(entry.key, frozenset())
        return (
            tuple(row for row in self.corrections if row.original_key in related),
            tuple(row for row in self.retirements if row.original_key in related),
        )

    def related_entries(self, entry: JournalEntry) -> tuple[JournalEntry, ...]:
        related = dict(self.related_keys).get(entry.key, frozenset())
        return tuple(item for item in self.audit_entries if item.key != entry.key and item.key in related)


def read_reviewed_entry_drilldown(
    profile: Path, account_id: str, *, start: date, end: date, focus_entry_key: str | None = None
) -> ReviewedEntryDrilldown:
    """Keep totals, posting/source references and out-of-period audit links coherent."""
    with ProfileStore.open(profile, read_only=True) as store:
        return reviewed_entry_drilldown_from_store(
            store, account_id, start=start, end=end, focus_entry_key=focus_entry_key
        )


def reviewed_entry_drilldown_from_store(store, account_id, *, start, end, focus_entry_key=None):
    with transaction_scope(store):
        if focus_entry_key is not None:
            return _selected_entry_drilldown(store, account_id, focus_entry_key, start=start, end=end)
        allowed = {account.id for account in store.financial_accounts()} | {
            account.id for account in store.category_accounts()
        }
        if account_id not in allowed:
            raise ProfileFormatError("drilldown_account_missing")
        account_id = store.canonical_account_id(account_id)
        members = store.account_members(account_id) or (account_id,)
        report = store.reviewed_journal_export(start=start, end=end, _account_ids=members)
        account = next(item for item in report.accounts if item.id == account_id)
        entries = tuple(entry for entry in report.entries if any(p.account_id in members for p in entry.postings))
        if not entries:
            # Export already performed the complete qualification/history checks.
            # An empty selected detail has no supporting source or history rows.
            return ReviewedEntryDrilldown(replace(report, source_rows=()), account, (), 0, (), (), (), (), members)
        # Related history can predate the selected report range. It provides
        # provenance only; the money above still comes from the common query.
        by_source_row: dict[str, set[str]] = {}
        for key, row_id in store.connection.execute(
            "SELECT j.key,"
            + REFERENCE_SQL
            + " FROM ("
            + ROW_ENTRY_SUPPORT_SQL
            + ") a JOIN JournalEntries j ON j.entry_id=a.entry_id "
            "JOIN SourceObservations o ON o.row_id=a.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
        ):
            by_source_row.setdefault(row_id, set()).add(key)
        for link in report.loan_source_links:
            by_source_row.setdefault(link.row_id, set()).add(link.entry_key)
            if link.derived_observation_id is not None:
                by_source_row.setdefault(link.derived_observation_id, set()).add(link.entry_key)
        sources_by_entry = {}
        for row_id, keys in by_source_row.items():
            for key in keys:
                sources_by_entry.setdefault(key, set()).add(row_id)
        all_corrections = tuple(
            JournalExportCorrection(*row)
            for row in store.connection.execute(
                "SELECT original.key,reversal.key,replacement.key,c.reason,c.created_at FROM JournalCorrections c "
                "JOIN JournalEntries original ON original.entry_id=c.original_id JOIN JournalEntries reversal ON reversal.entry_id=c.reversal_id "
                "JOIN JournalEntries replacement ON replacement.entry_id=c.replacement_id ORDER BY c.created_at,original.key"
            )
        )
        all_retirements = tuple(
            JournalExportRetirement(*row)
            for row in store.connection.execute(
                "SELECT original.key,reversal.key,r.reason,r.created_at FROM JournalRetirements r "
                "JOIN JournalEntries original ON original.entry_id=r.original_id JOIN JournalEntries reversal ON reversal.entry_id=r.reversal_id "
                "ORDER BY r.created_at,original.key"
            )
        )
        adjacency: dict[str, set[str]] = {}
        loan_events = {event.event_id: event for event in report.loan_events}
        for event in loan_events.values():
            keys = set(event.entry_keys)
            for row_id in event.manifest.row_ids:
                keys.update(by_source_row.get(row_id, ()))
            for key in keys:
                adjacency.setdefault(key, set()).update(keys)
        for action in report.loan_actions:
            if action.replacement_event_id is not None:
                keys = set(loan_events[action.event_id].entry_keys) | set(
                    loan_events[action.replacement_event_id].entry_keys
                )
                for key in keys:
                    adjacency.setdefault(key, set()).update(keys)
        asset_event_keys = {}
        for event in report.asset_event_history:
            asset_event_keys.setdefault(event.event_id, set()).update(event.entry_keys)
        for keys in asset_event_keys.values():
            # Retained revisions and reused lender payments are supporting context.
            # Only the selected active rows above contribute to the period total.
            for key in keys:
                adjacency.setdefault(key, set()).update(keys)
        for row in all_corrections:
            keys = {row.original_key, row.reversal_key, row.replacement_key}
            for key in keys:
                adjacency.setdefault(key, set()).update(keys)
        for row in all_retirements:
            adjacency.setdefault(row.original_key, set()).add(row.reversal_key)
            adjacency.setdefault(row.reversal_key, set()).add(row.original_key)
        # A posted-repeat repair can connect different source rows. Its
        # historical linkage does not turn a supporting source into money.
        for retained, redundant, reversal in store.connection.execute(
            "SELECT retained.key,redundant.key,reversal.key FROM PostedRepeatRepairs p "
            "JOIN JournalRetirements r ON r.original_id=p.redundant_entry_id "
            "JOIN JournalEntries retained ON retained.entry_id=p.retained_entry_id "
            "JOIN JournalEntries redundant ON redundant.entry_id=p.redundant_entry_id "
            "JOIN JournalEntries reversal ON reversal.entry_id=r.reversal_id"
        ):
            keys = {retained, redundant, reversal}
            for key in keys:
                adjacency.setdefault(key, set()).update(keys)
        related_keys = []
        for entry in entries:
            keys = {entry.key}
            for row_id in sources_by_entry.get(entry.key, ()):
                keys.update(by_source_row[row_id])
            for posting in entry.postings:
                for allocation in posting.allocations:
                    keys.update(by_source_row.get(allocation.observation_id, ()))
            pending = list(keys)
            while pending:
                for neighbor in adjacency.get(pending.pop(), ()):
                    if neighbor not in keys:
                        keys.add(neighbor)
                        pending.append(neighbor)
            related_keys.append((entry.key, frozenset(keys)))
        related = set().union(*(keys for _entry_key, keys in related_keys)) if related_keys else set()
        corrections = tuple(row for row in all_corrections if row.original_key in related)
        retirements = tuple(row for row in all_retirements if row.original_key in related)
        audit_entries = tuple(
            sorted(
                selected_journal_entries(store, tuple(sorted(related))).values(),
                key=lambda entry: (entry.posting_date, entry.key),
            )
        )
        natural = -1 if account.kind in {"income", "liability"} else 1
        total = natural * sum(p.amount_minor for entry in entries for p in entry.postings if p.account_id in members)
        needed_rows = {
            allocation.observation_id
            for entry in (*entries, *audit_entries)
            for posting in entry.postings
            for allocation in posting.allocations
        }
        for link in report.loan_source_links:
            if link.entry_key in related:
                needed_rows.add(link.row_id)
        needed_rows.update(row_id for key in related for row_id in sources_by_entry.get(key, ()))
        report = replace(report, source_rows=tuple(row for row in report.source_rows if row[0] in needed_rows))
        return ReviewedEntryDrilldown(
            report, account, entries, total, corrections, retirements, tuple(related_keys), audit_entries, members
        )


def _selected_entry_drilldown(store, account_id, key, *, start, end):
    """Exact selected journal and its correction chain, without a report graph.

    The selected historical record is independent from current reviewed-period
    entries/totals. No count of unknown profile-wide pending evidence is asserted
    by this inspection DTO. Original/review handoffs retain exact source identity.
    """
    import json

    if type(start) is not date or type(end) is not date or start >= end or type(key) is not str or not key:
        raise ProfileFormatError("drilldown_selection_invalid")
    canonical = store.canonical_account_id(account_id)
    members = store.account_members(canonical) or (canonical,)
    accounts = tuple(
        JournalExportAccount(*row)
        for row in store.connection.execute("SELECT key,name,kind,role FROM Accounts WHERE key=?", (canonical,))
    )
    if not accounts:
        raise ProfileFormatError("drilldown_account_missing")
    account = accounts[0]
    selected = selected_journal_entries(store, (key,)).get(key)
    if selected is None or not any(p.account_id in members for p in selected.postings):
        raise ProfileFormatError("drilldown_selected_entry_missing")
    related_cte = (
        "WITH RECURSIVE related(id) AS (SELECT entry_id FROM JournalEntries WHERE key=? "
        "UNION SELECT c.reversal_id FROM JournalCorrections c JOIN related r ON r.id=c.original_id "
        "UNION SELECT c.replacement_id FROM JournalCorrections c JOIN related r ON r.id=c.original_id "
        "UNION SELECT c.original_id FROM JournalCorrections c JOIN related r ON r.id=c.reversal_id "
        "UNION SELECT c.original_id FROM JournalCorrections c JOIN related r ON r.id=c.replacement_id "
        "UNION SELECT t.reversal_id FROM JournalRetirements t JOIN related r ON r.id=t.original_id "
        "UNION SELECT t.original_id FROM JournalRetirements t JOIN related r ON r.id=t.reversal_id) "
    )
    related = frozenset(
        row[0]
        for row in store.connection.execute(
            related_cte + "SELECT j.key FROM related r JOIN JournalEntries j ON j.entry_id=r.id", (key,)
        )
    )
    keys = json.dumps(tuple(sorted(related)))
    audit = tuple(
        sorted(selected_journal_entries(store, tuple(related)).values(), key=lambda e: (e.posting_date, e.key))
    )
    corrections = tuple(
        JournalExportCorrection(*row)
        for row in store.connection.execute(
            "SELECT o.key,r.key,p.key,c.reason,c.created_at FROM JournalCorrections c "
            "JOIN JournalEntries o ON o.entry_id=c.original_id JOIN JournalEntries r ON r.entry_id=c.reversal_id "
            "JOIN JournalEntries p ON p.entry_id=c.replacement_id "
            "WHERE o.key IN (SELECT value FROM json_each(?)) ORDER BY c.created_at,o.key",
            (keys,),
        )
    )
    retirements = tuple(
        JournalExportRetirement(*row)
        for row in store.connection.execute(
            "SELECT o.key,r.key,t.reason,t.created_at FROM JournalRetirements t "
            "JOIN JournalEntries o ON o.entry_id=t.original_id JOIN JournalEntries r ON r.entry_id=t.reversal_id "
            "WHERE o.key IN (SELECT value FROM json_each(?)) ORDER BY t.created_at,o.key",
            (keys,),
        )
    )
    posting_accounts = json.dumps(tuple({p.account_id for entry in audit for p in entry.postings} | {canonical}))
    accounts = tuple(
        JournalExportAccount(*row)
        for row in store.connection.execute(
            "SELECT key,name,kind,role FROM Accounts WHERE key IN (SELECT value FROM json_each(?)) ORDER BY key",
            (posting_accounts,),
        )
    )
    selected_support = (
        "WITH selected_ids AS (SELECT entry_id FROM JournalEntries WHERE key IN (SELECT value FROM json_each(?))), "
        "selected_events(event_key) AS (SELECT DISTINCT ev.key FROM JournalEntryFacts f "
        "JOIN JournalEvents ev ON ev.event_id=f.event_id WHERE f.entry_id IN (SELECT entry_id FROM selected_ids)), "
        "loan_ids(event_id) AS (SELECT e.event_id FROM LoanEvents e "
        "JOIN selected_events s ON s.event_key=e.key), "
        "origination_ids(event_id) AS (SELECT e.event_id FROM LoanOriginationEvents e "
        "JOIN selected_events s ON s.event_key=e.key), "
        "uses(row_id) AS (SELECT row_id FROM JournalAllocations WHERE entry_id IN (SELECT entry_id FROM selected_ids) "
        "UNION ALL SELECT row_id FROM LoanSourceUses WHERE event_id IN (SELECT event_id FROM loan_ids) "
        "AND entry_id IN (SELECT entry_id FROM selected_ids) "
        "UNION ALL SELECT row_id FROM LoanOriginationSourceUses WHERE event_id IN (SELECT event_id FROM origination_ids) "
        "AND entry_id IN (SELECT entry_id FROM selected_ids) "
        "UNION ALL SELECT loan_row_id FROM LoanDirectSchoolUses WHERE entry_id IN (SELECT entry_id FROM selected_ids) "
        "UNION ALL SELECT d.loan_row_id FROM JournalRetirements r JOIN LoanDirectSchoolUses d ON d.entry_id=r.original_id "
        "WHERE r.reversal_id IN (SELECT entry_id FROM selected_ids)) "
    )
    source_rows = tuple(
        store.connection.execute(
            selected_support + "SELECT DISTINCT " + REFERENCE_SQL + ",lower(hex(s.sha256)) FROM uses u "
            "JOIN SourceObservations o ON o.row_id=u.row_id "
            "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
            "JOIN Sources s ON s.id=x.source_id",
            (keys,),
        )
    )
    derived = tuple(
        store.connection.execute(
            "SELECT DISTINCT 'derived:v1:'||d.key," + REFERENCE_SQL + ",lower(hex(s.sha256)) "
            "FROM JournalDerivedAllocations u JOIN JournalEntries j ON j.entry_id=u.entry_id "
            "JOIN DerivedFinancialObservations d ON d.observation_id=u.observation_id "
            "JOIN SourceObservations o ON o.row_id=d.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
            "WHERE j.key IN (SELECT value FROM json_each(?))",
            (keys,),
        )
    )
    source_rows = tuple(
        dict.fromkeys(
            (
                *source_rows,
                *((d, source) for d, _raw, source in derived),
                *((raw, source) for _d, raw, source in derived),
            )
        )
    )
    active = bool(
        store.connection.execute(
            "SELECT c.active FROM CurrentJournalEntries c JOIN JournalEntries j ON j.entry_id=c.entry_id WHERE j.key=?",
            (key,),
        ).fetchone()[0]
    )
    current = active and selected.reviewed and selected.origin != "opening" and start <= selected.posting_date < end
    exclusion = (
        "inactive"
        if not active
        else "unreviewed"
        if not selected.reviewed
        else "opening"
        if selected.origin == "opening"
        else "outside_period"
        if not start <= selected.posting_date < end
        else None
    )
    entries = (selected,) if current else ()
    natural = -1 if account.kind in {"income", "liability"} else 1
    total = natural * sum(p.amount_minor for entry in entries for p in entry.postings if p.account_id in members)
    report = ReviewedJournalExport(
        start, end, entries, accounts, source_rows, corrections, 0, 0, 0, 0, retirements=retirements
    )
    return ReviewedEntryDrilldown(
        report,
        account,
        entries,
        total,
        corrections,
        retirements,
        ((key, related),),
        audit,
        members,
        selected,
        active,
        True,
        tuple((d, raw) for d, raw, _source in derived),
        exclusion,
    )
