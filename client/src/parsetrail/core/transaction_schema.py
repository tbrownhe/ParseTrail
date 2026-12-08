"""Current compact transaction DDL and mandatory projection declarations."""

from __future__ import annotations

import re
import sqlite3

from parsetrail.core import storage_schema as storage
from parsetrail.core.asset_claim_schema import TABLES as ASSET_CLAIM_TABLES
from parsetrail.core.asset_disposition_schema import TABLES as ASSET_EVENT_TABLES
from parsetrail.core.loan_resolution_schema import FINANCIAL_INPUT_TABLES
from parsetrail.core.storage_draft_history import DRAFT_SQL, claim_trigger_sql
from parsetrail.core.storage_journals import JOURNAL_SQL

SQL = storage.TRANSACTION_SQL
TABLES = {name: storage.TABLES[name] for name in re.findall(r"CREATE TABLE (\w+)", SQL)}
FOREIGN_KEYS = {name: storage.FOREIGN_KEYS[name] for name in TABLES}
OBJECTS = {name: sql for name, sql in storage.OBJECTS.items() if sql in SQL}
IMMUTABLE_TABLES = tuple(name for name in TABLES if name not in {"ProfileState", "DraftHeads", "CurrentJournalEntries"})
JOURNAL_TRIGGER_SQL = JOURNAL_SQL + DRAFT_SQL

# Saved checks are outputs. Only their actual source/accounting dependencies
# advance this input generation; saving another check cannot stale a current one.
RECONCILIATION_INPUT_TABLES = (
    frozenset(
        {
            "Sources",
            "SourceExtractions",
            "CurrentExtractions",
            "CurrentSourceAssessments",
            "Accounts",
            "Institutions",
            "AccountConsolidations",
            "AccountContinuityApprovals",
            "AccountContinuityAliases",
            "SourceAccountBindings",
            "FileAccountAssertions",
            "RowAccountAssignments",
            "BindingCorrections",
            "JournalEntries",
            "JournalEntryFacts",
            "JournalPostings",
            "JournalPostingAllocations",
            "CurrentJournalEntries",
            "JournalAllocations",
            "JournalCorrections",
            "JournalRetirements",
            "StatementSourceReviews",
            "OpeningDecisions",
            "OpeningDecisionRevisions",
            "AccountDatedValues",
            "DatedValueWithdrawals",
            "AccountLifecycleDecisions",
            "LoanEvents",
            "LoanEventActions",
            "LoanSourceUses",
            "DerivedFinancialObservations",
            "JournalDerivedAllocations",
            "LoanOriginationEvents",
            "LoanOriginationActions",
            "LoanOriginationSourceUses",
            "TransferEvents",
            "TransferEventActions",
            "TransferPairReviews",
            "SourceInterpretationActions",
            "PostedRepeatRepairs",
            "SourceOverlapReviews",
            "EvidenceAuthoritySets",
            "EvidenceAuthorityRequests",
            "EvidenceAuthorityRevisions",
            "EvidenceAuthorityMembers",
            "EvidenceAuthorityRequestProtections",
            "CurrentEvidenceAuthorityRows",
        }
    )
    | FINANCIAL_INPUT_TABLES
    | ASSET_EVENT_TABLES
    | ASSET_CLAIM_TABLES
)


def revision_trigger_sql(table: str, action: str) -> str:
    if table in storage.PRESENTATION_TABLES:
        return storage.presentation_revision_trigger_sql(table, action)
    if table in storage.TAG_TABLES:
        return storage.tag_revision_trigger_sql(table, action)
    reconciliation = (
        ",reconciliation_revision=reconciliation_revision+1" if table in RECONCILIATION_INPUT_TABLES else ""
    )
    return (
        f"CREATE TRIGGER revision_{table}_{action.lower()} AFTER {action} ON {table} BEGIN "
        f"UPDATE ProfileState SET commit_revision=commit_revision+1{reconciliation} WHERE singleton=1; END;"
    )


def expected_objects(connection, *, revision_tables):
    """Required code-owned financial projection bodies, never profile copies."""
    with sqlite3.connect(":memory:") as expected:
        for (sql,) in connection.execute("SELECT sql FROM sqlite_master WHERE type='table'"):
            expected.execute(sql)
        expected.executescript(JOURNAL_TRIGGER_SQL)
        for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
            expected.executescript(claim_trigger_sql(table))
        for table in revision_tables:
            for action in ("INSERT", "UPDATE", "DELETE"):
                expected.execute(revision_trigger_sql(table, action))
        return dict(expected.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
