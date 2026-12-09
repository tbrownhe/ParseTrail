"""Fresh compact-profile financial schema, independent of earlier formats.

Domain keys live once on their owning entity. All relational ownership uses
integer IDs. Source extraction tables are declared by ``source_facts``;
this module owns the original archive and authored financial records only.
"""

from __future__ import annotations

import sqlite3

from parsetrail.core.account_closure_schema import SQL as ACCOUNT_CLOSURE_SQL
from parsetrail.core.account_closure_schema import STRUCTURED_SQL as ACCOUNT_CLOSURE_STRUCTURED_SQL
from parsetrail.core.account_continuity_schema import SQL as ACCOUNT_CONTINUITY_SQL
from parsetrail.core.asset_claim_schema import SQL as ASSET_CLAIM_SQL
from parsetrail.core.asset_disposition_schema import SQL as ASSET_DISPOSITION_SQL
from parsetrail.core.asset_value_schema import SQL as ASSET_VALUE_SQL
from parsetrail.core.compact_receipt_schema import COMPACT_RECEIPTS_SQL
from parsetrail.core.evidence_authority_schema import SQL as EVIDENCE_AUTHORITY_SQL
from parsetrail.core.loan_notice_schema import SQL as LOAN_NOTICE_SQL
from parsetrail.core.loan_resolution_schema import SQL as LOAN_RESOLUTION_SQL
from parsetrail.core.resolution_change_schema import SQL as RESOLUTION_CHANGES_SQL
from parsetrail.core.storage_event_sides import SIDE_FACTS_SQL

ARCHIVE_SQL = """
CREATE TABLE Sources (
    id INTEGER PRIMARY KEY,
    sha256 BLOB NOT NULL UNIQUE CHECK(typeof(sha256)='blob' AND length(sha256)=32),
    suffix TEXT NOT NULL CHECK(suffix IN ('.csv','.pdf','.ofx','.qfx')),
    size INTEGER NOT NULL CHECK(typeof(size)='integer' AND size>0 AND size<=16777216)
);
CREATE TABLE SourceOriginals (
    source_id INTEGER PRIMARY KEY REFERENCES Sources(id),
    content BLOB NOT NULL CHECK(typeof(content)='blob' AND length(content)>0 AND length(content)<=16777216)
);
CREATE TABLE Definitions (
    id INTEGER PRIMARY KEY,
    sha256 BLOB NOT NULL UNIQUE CHECK(typeof(sha256)='blob' AND length(sha256)=32),
    size INTEGER NOT NULL CHECK(typeof(size)='integer' AND size>0 AND size<=65536),
    content BLOB NOT NULL CHECK(typeof(content)='blob' AND length(content)=size)
);
"""


JOURNAL_TABLES_SQL = """
CREATE TABLE JournalEvents (
    event_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE
);
CREATE TABLE JournalEntries (
    entry_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    canonical_sha256 BLOB NOT NULL CHECK(typeof(canonical_sha256)='blob' AND length(canonical_sha256)=32),
    finalize_id INTEGER NOT NULL REFERENCES JournalFinalizations(entry_id) DEFERRABLE INITIALLY DEFERRED,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK(finalize_id=entry_id)
);
CREATE TABLE JournalFinalizations (
    entry_id INTEGER PRIMARY KEY REFERENCES JournalEntries(entry_id)
);
"""


FINANCIAL_SQL = (
    """
CREATE TABLE Institutions (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL
);
CREATE TABLE Accounts (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('asset','liability','equity','income','expense')),
    currency TEXT NOT NULL CHECK(currency='USD'),
    role TEXT NOT NULL CHECK(role IN ('financial','category','internal')),
    purpose TEXT NOT NULL CHECK(purpose IN ('normal','clearing','opening_equity','suspense')),
    institution_id INTEGER REFERENCES Institutions(id), full_account_number TEXT,
    tracking_scope TEXT NOT NULL DEFAULT 'account_total'
        CHECK(tracking_scope IN ('account_total','principal_component','cash_component')),
    product_type TEXT CHECK(product_type IN ('checking','savings','credit_card','loan','hsa','investment','cash','tangible_asset')),
    CHECK((role='financial' AND kind IN ('asset','liability') AND purpose='normal')
       OR (role='category' AND kind IN ('income','expense') AND purpose='normal'
           AND institution_id IS NULL AND full_account_number IS NULL)
       OR (role='internal' AND institution_id IS NULL AND full_account_number IS NULL))
);
CREATE TABLE CategoryBudgetRates (
    category_id INTEGER NOT NULL REFERENCES Accounts(id), effective_month TEXT NOT NULL,
    amount_minor INTEGER CHECK(amount_minor IS NULL OR (typeof(amount_minor)='integer' AND amount_minor>=0)),
    PRIMARY KEY(category_id,effective_month)
) WITHOUT ROWID;
CREATE TABLE FileAccountAssertions (
    extraction_id INTEGER PRIMARY KEY REFERENCES SourceExtractions(id),
    ledger_account_id INTEGER NOT NULL REFERENCES Accounts(id)
);
CREATE TABLE RowAccountAssignments (
    row_id INTEGER PRIMARY KEY REFERENCES SourceObservations(row_id),
    ledger_account_id INTEGER NOT NULL REFERENCES Accounts(id)
);
CREATE TABLE SourceAccountBindings (
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), source_identity TEXT NOT NULL,
    source_identity_form TEXT NOT NULL CHECK(source_identity_form IN ('full','last_four','opaque')),
    ledger_account_id INTEGER NOT NULL REFERENCES Accounts(id),
    PRIMARY KEY(extraction_id,source_identity,source_identity_form)
) WITHOUT ROWID;
"""
    + JOURNAL_TABLES_SQL
    + """CREATE TABLE JournalAllocations (
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_id,row_id)
) WITHOUT ROWID;
CREATE TABLE LoanEvents (
    event_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, sequence INTEGER NOT NULL UNIQUE,
    manifest TEXT NOT NULL, entry_versions TEXT NOT NULL, reference TEXT NOT NULL, reason TEXT NOT NULL,
    request_basis TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE LoanEventActions (
    action_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE REFERENCES LoanEvents(event_id),
    expected_version TEXT NOT NULL, replacement_event_id INTEGER REFERENCES LoanEvents(event_id),
    reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE LoanSourceUses (
    event_id INTEGER NOT NULL REFERENCES LoanEvents(event_id),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(event_id,row_id)
) WITHOUT ROWID;
CREATE TABLE DerivedFinancialObservations (
    observation_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    event_id INTEGER NOT NULL REFERENCES LoanEvents(event_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer'), effective_date TEXT NOT NULL
);
CREATE TABLE JournalDerivedAllocations (
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    observation_id INTEGER NOT NULL REFERENCES DerivedFinancialObservations(observation_id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_id,observation_id)
) WITHOUT ROWID;
CREATE TABLE JournalCorrections (
    original_id INTEGER PRIMARY KEY REFERENCES JournalEntries(entry_id),
    reversal_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id),
    replacement_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id), reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK(original_id<>reversal_id AND original_id<>replacement_id AND reversal_id<>replacement_id)
);
CREATE TABLE JournalRetirements (
    original_id INTEGER PRIMARY KEY REFERENCES JournalEntries(entry_id),
    reversal_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id), reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), CHECK(original_id<>reversal_id)
);
CREATE TABLE StatementSourceReviews (
    revision_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
    opening_origin TEXT NOT NULL CHECK(opening_origin IN ('reported','unestablished')),
    closing_origin TEXT NOT NULL CHECK(closing_origin IN ('reported','unestablished')),
    timing_confirmed INTEGER NOT NULL CHECK(timing_confirmed IN (0,1)),
    posting_dates TEXT NOT NULL CHECK(posting_dates IN ('reported','estimated','unverified')),
    source_reference TEXT NOT NULL, note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    source_identity TEXT NOT NULL,
    source_identity_form TEXT NOT NULL CHECK(source_identity_form IN ('full','last_four','opaque'))
);
CREATE TABLE OpeningDecisions (
    account_id INTEGER PRIMARY KEY REFERENCES Accounts(id), basis_sha256 BLOB NOT NULL CHECK(typeof(basis_sha256)='blob' AND length(basis_sha256)=32),
    amount_minor INTEGER CHECK(amount_minor IS NULL OR typeof(amount_minor)='integer'), cutoff_date TEXT,
    entry_id INTEGER REFERENCES JournalEntries(entry_id), decision_sha256 BLOB NOT NULL CHECK(typeof(decision_sha256)='blob' AND length(decision_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    origin TEXT NOT NULL, state TEXT NOT NULL, tracking_scope TEXT NOT NULL,
    reference TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL
);
CREATE TABLE OpeningDecisionRevisions (
    revision_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id), prior_version TEXT NOT NULL,
    basis_sha256 BLOB NOT NULL CHECK(typeof(basis_sha256)='blob' AND length(basis_sha256)=32), amount_minor INTEGER CHECK(amount_minor IS NULL OR typeof(amount_minor)='integer'),
    cutoff_date TEXT, entry_id INTEGER REFERENCES JournalEntries(entry_id), reason TEXT NOT NULL,
    decision_sha256 BLOB NOT NULL CHECK(typeof(decision_sha256)='blob' AND length(decision_sha256)=32), created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    origin TEXT NOT NULL, state TEXT NOT NULL, tracking_scope TEXT NOT NULL,
    reference TEXT NOT NULL, request_basis TEXT NOT NULL, UNIQUE(account_id,prior_version)
);
CREATE TABLE AccountDatedValues (
    value_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id), value_date TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer'), tracking_scope TEXT NOT NULL,
    reference TEXT NOT NULL, reason TEXT NOT NULL,
    corrects_value_id INTEGER UNIQUE REFERENCES AccountDatedValues(value_id), request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    origin TEXT NOT NULL, source_proof TEXT, allow_conflict INTEGER NOT NULL CHECK(allow_conflict IN (0,1)),
    UNIQUE(value_id,account_id),
    FOREIGN KEY(corrects_value_id,account_id) REFERENCES AccountDatedValues(value_id,account_id)
);
CREATE TABLE DatedValueWithdrawals (
    withdrawal_id INTEGER PRIMARY KEY, value_id INTEGER NOT NULL UNIQUE REFERENCES AccountDatedValues(value_id),
    prior_version TEXT NOT NULL, request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE AccountLifecycleDecisions (
    revision_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id),
    state TEXT NOT NULL, effective_date TEXT NOT NULL, reason TEXT NOT NULL, prior_version TEXT,
    request_basis TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE SourceOverlapReviews (
    revision_id INTEGER PRIMARY KEY, left_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    right_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    decision TEXT NOT NULL CHECK(decision IN ('pending','distinct','repeat')),
    retained_row_id INTEGER REFERENCES SourceObservations(row_id), basis_sha256 BLOB NOT NULL CHECK(typeof(basis_sha256)='blob' AND length(basis_sha256)=32), reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK(left_row_id<right_row_id),
    CHECK((decision='repeat' AND retained_row_id IS NOT NULL AND retained_row_id IN (left_row_id,right_row_id))
       OR (decision<>'repeat' AND retained_row_id IS NULL))
);
CREATE TABLE ReconciliationDecisions (
    decision_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), cutoff_date TEXT NOT NULL,
    rule TEXT NOT NULL, input_version TEXT NOT NULL, check_payload TEXT NOT NULL, journal_versions TEXT NOT NULL,
    snapshot_sha256 BLOB NOT NULL CHECK(typeof(snapshot_sha256)='blob' AND length(snapshot_sha256)=32), reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(account_id,extraction_id,rule,input_version)
);
CREATE TABLE TransferEvents (
    event_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, sequence INTEGER NOT NULL UNIQUE,
    outgoing_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    incoming_row_id INTEGER REFERENCES SourceObservations(row_id), pair_payload TEXT NOT NULL,
    entry_versions TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE TransferEventActions (
    event_id INTEGER PRIMARY KEY REFERENCES TransferEvents(event_id),
    action TEXT NOT NULL CHECK(action IN ('cancel','replace')),
    replacement_event_id INTEGER REFERENCES TransferEvents(event_id), request_basis TEXT NOT NULL,
    reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK((action='cancel' AND replacement_event_id IS NULL) OR (action='replace' AND replacement_event_id IS NOT NULL))
);
CREATE TABLE TransferPairReviews (
    revision_id INTEGER PRIMARY KEY, outgoing_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    incoming_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), pair_payload TEXT NOT NULL,
    context_sha256 BLOB NOT NULL CHECK(typeof(context_sha256)='blob' AND length(context_sha256)=32), decision TEXT NOT NULL CHECK(decision IN ('dismiss','reopen')),
    request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE SourceInterpretationActions (
    action_id INTEGER PRIMARY KEY, row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    entry_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id),
    reversal_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id),
    kind TEXT NOT NULL CHECK(kind IN ('withdraw','repeat_repair')), request_basis TEXT NOT NULL,
    original_sha256 BLOB NOT NULL CHECK(typeof(original_sha256)='blob' AND length(original_sha256)=32), inverse_sha256 BLOB NOT NULL CHECK(typeof(inverse_sha256)='blob' AND length(inverse_sha256)=32), reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE PostedRepeatRepairs (
    repair_id INTEGER PRIMARY KEY, retained_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    redundant_row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    retained_entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    redundant_entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    action_id INTEGER NOT NULL UNIQUE REFERENCES SourceInterpretationActions(action_id),
    review_revision_id INTEGER NOT NULL UNIQUE REFERENCES SourceOverlapReviews(revision_id),
    request_basis TEXT NOT NULL, retained_sha256 BLOB NOT NULL CHECK(typeof(retained_sha256)='blob' AND length(retained_sha256)=32), review_sha256 BLOB NOT NULL CHECK(typeof(review_sha256)='blob' AND length(review_sha256)=32),
    reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE BindingCorrections (
    correction_id INTEGER PRIMARY KEY, extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
    target_payload TEXT NOT NULL, prior_payload TEXT NOT NULL, new_payload TEXT NOT NULL,
    invalidations_payload TEXT NOT NULL, request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE PendingTransferReviews (
    revision_id INTEGER PRIMARY KEY, row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    context_sha256 BLOB NOT NULL CHECK(typeof(context_sha256)='blob' AND length(context_sha256)=32),
    prior_revision_id INTEGER REFERENCES PendingTransferReviews(revision_id),
    action TEXT NOT NULL CHECK(action IN ('pending','withdrawn')), request_basis TEXT NOT NULL,
    reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL,
    FOREIGN KEY(row_id,extraction_id) REFERENCES SourceObservations(row_id,extraction_id),
    UNIQUE(revision_id,row_id),
    FOREIGN KEY(prior_revision_id,row_id) REFERENCES PendingTransferReviews(revision_id,row_id)
);
"""
)


RESOLUTION_SQL = """
CREATE TABLE UnresolvedTransferLegs (
    event_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id), reason TEXT NOT NULL,
    request_basis TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL,
    FOREIGN KEY(row_id,extraction_id) REFERENCES SourceObservations(row_id,extraction_id)
);
CREATE TABLE UnresolvedTransferActions (
    action_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE REFERENCES UnresolvedTransferLegs(event_id),
    expected_version TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL
);
CREATE TABLE ResolutionEndpoints (
    id INTEGER PRIMARY KEY,
    unresolved_event_id INTEGER UNIQUE REFERENCES UnresolvedTransferLegs(event_id),
    loan_event_id INTEGER UNIQUE REFERENCES LoanEvents(event_id),
    origination_event_id INTEGER UNIQUE REFERENCES LoanOriginationEvents(event_id),
    CHECK((unresolved_event_id IS NOT NULL)+(loan_event_id IS NOT NULL)+(origination_event_id IS NOT NULL)=1)
);
CREATE TABLE TransferResolutionLinks (
    link_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    outgoing_id INTEGER NOT NULL REFERENCES ResolutionEndpoints(id),
    incoming_id INTEGER NOT NULL REFERENCES ResolutionEndpoints(id),
    outgoing_version TEXT NOT NULL, incoming_version TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL,
    CHECK(outgoing_id<>incoming_id)
);
CREATE TABLE TransferResolutionActions (
    action_id INTEGER PRIMARY KEY, link_id INTEGER NOT NULL UNIQUE REFERENCES TransferResolutionLinks(link_id),
    expected_version TEXT NOT NULL, reason TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL
);
CREATE TABLE AccountImportOrigins (
    account_id INTEGER PRIMARY KEY REFERENCES Accounts(id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), institution_id INTEGER REFERENCES Institutions(id),
    product_type TEXT, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32)
);
CREATE TABLE ZeroAmountReviews (
    revision_id INTEGER PRIMARY KEY, row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    category_id INTEGER NOT NULL REFERENCES Accounts(id), purpose TEXT NOT NULL,
    prior_revision_id INTEGER REFERENCES ZeroAmountReviews(revision_id),
    action TEXT NOT NULL CHECK(action IN ('reviewed','withdrawn')), reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL,
    FOREIGN KEY(row_id,extraction_id) REFERENCES SourceObservations(row_id,extraction_id),
    UNIQUE(revision_id,row_id),
    FOREIGN KEY(prior_revision_id,row_id) REFERENCES ZeroAmountReviews(revision_id,row_id)
);
CREATE TABLE LoanOriginationEvents (
    event_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    destination_account_id INTEGER REFERENCES Accounts(id), bank_row_id INTEGER REFERENCES SourceObservations(row_id),
    manifest TEXT NOT NULL, entry_versions TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL
);
CREATE TABLE LoanOriginationActions (
    action_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE REFERENCES LoanOriginationEvents(event_id),
    expected_version TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL
);
CREATE TABLE LoanOriginationSourceUses (
    event_id INTEGER NOT NULL REFERENCES LoanOriginationEvents(event_id),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id), row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0), PRIMARY KEY(event_id,row_id)
) WITHOUT ROWID;
CREATE TABLE TangibleAssetValues (
    revision_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id), value_date TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer'),
    annual_rate_basis_points INTEGER CHECK(annual_rate_basis_points IS NULL OR typeof(annual_rate_basis_points)='integer'),
    reason TEXT NOT NULL, record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL
);
CREATE TABLE AccountConsolidations (
    consolidation_id INTEGER PRIMARY KEY, kept_account_id INTEGER NOT NULL REFERENCES Accounts(id),
    absorbed_account_id INTEGER NOT NULL UNIQUE REFERENCES Accounts(id), members_payload TEXT NOT NULL,
    request_basis TEXT NOT NULL, profile_sha256 BLOB NOT NULL CHECK(typeof(profile_sha256)='blob' AND length(profile_sha256)=32),
    reason TEXT NOT NULL, reference TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32), created_at TEXT NOT NULL,
    CHECK(kept_account_id<>absorbed_account_id)
);
"""


JOURNAL_FACTS_SQL = """
CREATE TABLE JournalEntryFacts (
    entry_id INTEGER PRIMARY KEY REFERENCES JournalEntries(entry_id), event_id INTEGER NOT NULL REFERENCES JournalEvents(event_id),
    posting_date TEXT NOT NULL, description TEXT NOT NULL, origin TEXT NOT NULL,
    reviewed INTEGER NOT NULL CHECK(reviewed IN (0,1)), reason TEXT NOT NULL,
    sequence INTEGER NOT NULL UNIQUE CHECK(typeof(sequence)='integer' AND sequence>0)
);
"""


TRANSACTION_SQL = (
    """
CREATE TABLE ProfileState (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), profile_id TEXT NOT NULL UNIQUE,
    commit_revision INTEGER NOT NULL CHECK(typeof(commit_revision)='integer' AND commit_revision>=0),
    reconciliation_revision INTEGER NOT NULL DEFAULT 0 CHECK(typeof(reconciliation_revision)='integer' AND reconciliation_revision>=0)
);
CREATE TABLE DraftTransactions (
    draft_id INTEGER PRIMARY KEY,
    key BLOB NOT NULL UNIQUE CHECK(typeof(key)='blob' AND length(key)=32),
    row_id INTEGER NOT NULL UNIQUE REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
    recipe_version TEXT NOT NULL, candidate_kind TEXT NOT NULL,
    UNIQUE(draft_id,row_id), FOREIGN KEY(row_id,extraction_id) REFERENCES SourceObservations(row_id,extraction_id)
);
CREATE TABLE DraftVersions (
    version_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    draft_id INTEGER NOT NULL REFERENCES DraftTransactions(draft_id),
    version_ordinal INTEGER NOT NULL CHECK(typeof(version_ordinal)='integer' AND version_ordinal>=0),
    prior_version_id INTEGER,
    action TEXT NOT NULL CHECK(action IN ('candidate','posted','withdrawn','zero_reviewed','zero_withdrawn')),
    reason TEXT NOT NULL, entry_id INTEGER REFERENCES JournalEntries(entry_id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(version_id,draft_id), UNIQUE(draft_id,version_ordinal),
    FOREIGN KEY(prior_version_id,draft_id) REFERENCES DraftVersions(version_id,draft_id),
    CHECK((version_ordinal=0 AND prior_version_id IS NULL AND action='candidate')
       OR (version_ordinal>0 AND prior_version_id IS NOT NULL AND action<>'candidate'))
);
CREATE TABLE DraftHeads (
    draft_id INTEGER PRIMARY KEY REFERENCES DraftTransactions(draft_id), version_id INTEGER NOT NULL,
    FOREIGN KEY(version_id,draft_id) REFERENCES DraftVersions(version_id,draft_id)
);
CREATE TABLE DraftEffects (
    version_id INTEGER NOT NULL REFERENCES DraftVersions(version_id),
    effect_ordinal INTEGER NOT NULL CHECK(typeof(effect_ordinal)='integer' AND effect_ordinal>=0),
    effect_role TEXT NOT NULL, account_id INTEGER REFERENCES Accounts(id),
    amount_minor INTEGER CHECK(amount_minor IS NULL OR typeof(amount_minor)='integer'),
    currency TEXT, effective_date TEXT, date_role TEXT NOT NULL, PRIMARY KEY(version_id,effect_ordinal)
) WITHOUT ROWID;
CREATE TABLE DraftSourceClaims (
    version_id INTEGER NOT NULL REFERENCES DraftVersions(version_id),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    claim_role TEXT NOT NULL CHECK(claim_role IN ('monetary','supporting')), amount_minor INTEGER,
    PRIMARY KEY(version_id,row_id),
    CHECK((claim_role='monetary' AND typeof(amount_minor)='integer' AND amount_minor<>0)
       OR (claim_role='supporting' AND amount_minor IS NULL))
) WITHOUT ROWID;
CREATE TABLE DraftVersionBlockers (
    version_id INTEGER NOT NULL REFERENCES DraftVersions(version_id), code TEXT NOT NULL,
    PRIMARY KEY(version_id,code)
) WITHOUT ROWID;
CREATE TABLE SourceCandidateMembership (
    row_id INTEGER PRIMARY KEY REFERENCES SourceObservations(row_id), draft_id INTEGER UNIQUE,
    noncandidate_reason TEXT,
    FOREIGN KEY(draft_id,row_id) REFERENCES DraftTransactions(draft_id,row_id),
    CHECK((draft_id IS NULL)<>(noncandidate_reason IS NULL))
);
"""
    + JOURNAL_FACTS_SQL
    + """CREATE TABLE JournalPostings (
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    posting_ordinal INTEGER NOT NULL CHECK(typeof(posting_ordinal)='integer' AND posting_ordinal>=0),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_id,posting_ordinal)
) WITHOUT ROWID;
CREATE TABLE JournalPostingAllocations (
    entry_id INTEGER NOT NULL, posting_ordinal INTEGER NOT NULL,
    allocation_ordinal INTEGER NOT NULL CHECK(typeof(allocation_ordinal)='integer' AND allocation_ordinal>=0),
    source_observation_id INTEGER REFERENCES SourceObservations(row_id),
    derived_observation_id INTEGER REFERENCES DerivedFinancialObservations(observation_id),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    PRIMARY KEY(entry_id,posting_ordinal,allocation_ordinal),
    FOREIGN KEY(entry_id,posting_ordinal) REFERENCES JournalPostings(entry_id,posting_ordinal),
    CHECK((source_observation_id IS NULL)<>(derived_observation_id IS NULL))
) WITHOUT ROWID;
CREATE TABLE CurrentJournalEntries (
    entry_id INTEGER PRIMARY KEY REFERENCES JournalEntries(entry_id), active INTEGER NOT NULL CHECK(active IN (0,1))
);
CREATE TABLE DraftJournalLinks (
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id), draft_id INTEGER NOT NULL REFERENCES DraftTransactions(draft_id),
    version_id INTEGER NOT NULL,
    PRIMARY KEY(entry_id,draft_id), FOREIGN KEY(version_id,draft_id) REFERENCES DraftVersions(version_id,draft_id)
) WITHOUT ROWID;
CREATE TABLE PostingRequestReceipts (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE, request_kind TEXT NOT NULL,
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    request_payload TEXT NOT NULL,
    expected_revision INTEGER NOT NULL CHECK(typeof(expected_revision)='integer' AND expected_revision>=0),
    committed_revision INTEGER NOT NULL CHECK(typeof(committed_revision)='integer' AND committed_revision>expected_revision),
    authorization_generation TEXT NOT NULL, result_payload TEXT NOT NULL,
    result_sha256 BLOB NOT NULL CHECK(typeof(result_sha256)='blob' AND length(result_sha256)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TRIGGER draft_version_predecessor BEFORE INSERT ON DraftVersions
WHEN NEW.version_ordinal>0 BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM DraftVersions p WHERE p.version_id=NEW.prior_version_id
        AND p.draft_id=NEW.draft_id AND p.version_ordinal=NEW.version_ordinal-1
    ) THEN RAISE(ABORT,'draft_version_predecessor_invalid') END;
END;
CREATE TRIGGER draft_claim_owner BEFORE INSERT ON DraftSourceClaims BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id
        WHERE v.version_id=NEW.version_id AND d.row_id=NEW.row_id
    ) THEN RAISE(ABORT,'draft_source_claim_owner_invalid') END;
END;
CREATE TRIGGER draft_journal_link_owner BEFORE INSERT ON DraftJournalLinks BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM DraftVersions v WHERE v.version_id=NEW.version_id
        AND v.draft_id=NEW.draft_id AND v.entry_id=NEW.entry_id AND v.action='posted'
    ) THEN RAISE(ABORT,'draft_journal_link_owner_invalid') END;
END;
CREATE INDEX journal_allocations_row_entry ON JournalAllocations(row_id,entry_id);
CREATE INDEX journal_postings_account_entry ON JournalPostings(account_id,entry_id);
CREATE INDEX journal_entries_date_entry ON JournalEntryFacts(posting_date,entry_id);
CREATE INDEX draft_links_draft_entry ON DraftJournalLinks(draft_id,entry_id);
CREATE VIEW CurrentSourceConsumption AS
    SELECT row_id,SUM(amount_minor) AS amount_minor FROM (
        SELECT a.row_id,a.amount_minor FROM JournalAllocations a JOIN CurrentJournalEntries c
            ON c.entry_id=a.entry_id AND c.active=1
        UNION ALL SELECT a.row_id,a.amount_minor FROM LoanSourceUses a JOIN CurrentJournalEntries c
            ON c.entry_id=a.entry_id AND c.active=1
        UNION ALL SELECT a.row_id,a.amount_minor FROM LoanOriginationSourceUses a JOIN CurrentJournalEntries c
            ON c.entry_id=a.entry_id AND c.active=1
    ) GROUP BY row_id;
"""
)


def metadata(sql: str) -> tuple[dict, dict, dict]:
    """Inspect only code-owned DDL in memory, never a user's profile."""
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(sql)
        names = tuple(row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        tables = {
            name: tuple((r[1], r[2], r[3], r[5]) for r in connection.execute(f"PRAGMA table_info({name})"))
            for name in names
        }
        foreign_keys = {
            name: tuple((r[3], r[2], r[4]) for r in connection.execute(f"PRAGMA foreign_key_list({name})"))
            for name in names
        }
        objects = dict(connection.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
    return tables, foreign_keys, objects


ASSET_SETUP_SQL = """
CREATE TABLE AccountMatchingIdentities (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES Accounts(id),
    institution_id INTEGER NOT NULL REFERENCES Institutions(id),
    kind TEXT NOT NULL CHECK(kind IN ('asset','liability')),
    tracking_scope TEXT NOT NULL CHECK(tracking_scope IN ('account_total','principal_component','cash_component')),
    product_type TEXT CHECK(product_type IN ('checking','savings','credit_card','loan','hsa','investment','cash')),
    identity_form TEXT NOT NULL CHECK(identity_form IN ('full','last_four','opaque')),
    identity TEXT NOT NULL CHECK(length(identity)>0 AND length(identity)<=200),
    UNIQUE(account_id,identity_form,identity)
);
CREATE TABLE AssetAcquisitions (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    entry_id INTEGER NOT NULL UNIQUE REFERENCES JournalEntries(entry_id),
    asset_account_id INTEGER NOT NULL REFERENCES Accounts(id),
    kind TEXT NOT NULL CHECK(kind IN ('purchase','return','financed')),
    source_row_id INTEGER REFERENCES SourceObservations(row_id),
    return_acquisition_id INTEGER REFERENCES AssetAcquisitions(id),
    origination_event_id INTEGER REFERENCES LoanOriginationEvents(event_id),
    cost_qualification TEXT NOT NULL CHECK(cost_qualification IN ('recorded','partial','complete')),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    CHECK((kind='financed' AND source_row_id IS NULL AND return_acquisition_id IS NULL AND origination_event_id IS NOT NULL)
       OR (kind='purchase' AND source_row_id IS NOT NULL AND return_acquisition_id IS NULL AND origination_event_id IS NULL)
       OR (kind='return' AND source_row_id IS NOT NULL AND return_acquisition_id IS NOT NULL AND origination_event_id IS NULL))
);
CREATE INDEX asset_acquisitions_asset_entry ON AssetAcquisitions(asset_account_id,entry_id);
CREATE INDEX asset_acquisitions_return ON AssetAcquisitions(return_acquisition_id);
CREATE TABLE AssetPurchaseBudgetRates (
    effective_month TEXT PRIMARY KEY,
    amount_minor INTEGER CHECK(amount_minor IS NULL OR (typeof(amount_minor)='integer' AND amount_minor>=0))
) WITHOUT ROWID;
CREATE TABLE AssetValueAcknowledgements (
    id INTEGER PRIMARY KEY,
    value_revision_id INTEGER NOT NULL REFERENCES TangibleAssetValues(revision_id),
    through_return_entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    UNIQUE(value_revision_id,through_return_entry_id)
);
"""

TAG_SQL = """
CREATE TABLE TagState (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=0)
);
CREATE TABLE TagKinds (
    id INTEGER PRIMARY KEY CHECK(id>0), name TEXT NOT NULL CHECK(length(name)>0 AND length(name)<=80),
    name_key TEXT NOT NULL UNIQUE, archived INTEGER NOT NULL CHECK(archived IN (0,1))
);
CREATE TABLE TransactionTags (
    id INTEGER PRIMARY KEY CHECK(id>0), kind_id INTEGER NOT NULL REFERENCES TagKinds(id),
    name TEXT NOT NULL CHECK(length(name)>0 AND length(name)<=120), name_key TEXT NOT NULL,
    archived INTEGER NOT NULL CHECK(archived IN (0,1)), UNIQUE(kind_id,name_key)
);
CREATE TABLE TransactionTagMemberships (
    draft_id INTEGER NOT NULL REFERENCES DraftTransactions(draft_id),
    tag_id INTEGER NOT NULL REFERENCES TransactionTags(id), PRIMARY KEY(draft_id,tag_id)
) WITHOUT ROWID;
CREATE INDEX transaction_tag_memberships_tag_draft ON TransactionTagMemberships(tag_id,draft_id);
CREATE TABLE TagMutationReceipts (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    request_payload TEXT NOT NULL, result_payload TEXT NOT NULL,
    result_sha256 BLOB NOT NULL CHECK(typeof(result_sha256)='blob' AND length(result_sha256)=32),
    authorization_generation TEXT NOT NULL,
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32)
);
"""
TAG_TABLES = frozenset({"TagState", "TagKinds", "TransactionTags", "TransactionTagMemberships", "TagMutationReceipts"})


def tag_revision_trigger_sql(table, action):
    if table not in TAG_TABLES - {"TagState"} or action not in {"INSERT", "UPDATE", "DELETE"}:
        raise ValueError("tag_revision_trigger_invalid")
    return (
        f"CREATE TRIGGER revision_{table}_{action.lower()} AFTER {action} ON {table} BEGIN "
        "UPDATE TagState SET revision=revision+1 WHERE singleton=1; END;"
    )


PRESENTATION_SQL = """
CREATE TABLE ReviewPresentationState (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=0),
    show_kind_names INTEGER NOT NULL CHECK(show_kind_names IN (0,1))
);
CREATE TABLE ReviewColumnLayouts (
    family TEXT PRIMARY KEY CHECK(family IN ('profile','statement')),
    payload TEXT NOT NULL CHECK(length(payload)>0 AND length(payload)<=8192)
) WITHOUT ROWID;
CREATE TABLE TagKindColorOverrides (
    kind_id INTEGER PRIMARY KEY REFERENCES TagKinds(id),
    color TEXT NOT NULL CHECK(length(color)=7)
);
CREATE TRIGGER revision_review_kind_names AFTER UPDATE OF show_kind_names ON ReviewPresentationState
WHEN OLD.show_kind_names<>NEW.show_kind_names BEGIN
    UPDATE ReviewPresentationState SET revision=revision+1 WHERE singleton=1;
END;
"""
PRESENTATION_TABLES = frozenset({"ReviewPresentationState", "ReviewColumnLayouts", "TagKindColorOverrides"})


def presentation_revision_trigger_sql(table, action):
    if table not in PRESENTATION_TABLES - {"ReviewPresentationState"} or action not in {"INSERT", "UPDATE", "DELETE"}:
        raise ValueError("review_presentation_revision_trigger_invalid")
    return (
        f"CREATE TRIGGER revision_{table}_{action.lower()} AFTER {action} ON {table} BEGIN "
        "UPDATE ReviewPresentationState SET revision=revision+1 WHERE singleton=1; END;"
    )


SQL = (
    ARCHIVE_SQL
    + FINANCIAL_SQL
    + RESOLUTION_SQL
    + TRANSACTION_SQL
    + ASSET_SETUP_SQL
    + TAG_SQL
    + PRESENTATION_SQL
    + SIDE_FACTS_SQL
    + COMPACT_RECEIPTS_SQL
    + RESOLUTION_CHANGES_SQL
    + LOAN_RESOLUTION_SQL
    + LOAN_NOTICE_SQL
    + ASSET_DISPOSITION_SQL
    + ASSET_CLAIM_SQL
    + ASSET_VALUE_SQL
    + ACCOUNT_CLOSURE_SQL
    + ACCOUNT_CLOSURE_STRUCTURED_SQL
    + ACCOUNT_CONTINUITY_SQL
    + EVIDENCE_AUTHORITY_SQL
)
TABLES, FOREIGN_KEYS, OBJECTS = metadata(SQL)
MUTABLE_TABLES = frozenset(
    {
        "Accounts",
        "CategoryBudgetRates",
        "FileAccountAssertions",
        "RowAccountAssignments",
        "SourceAccountBindings",
        "ProfileState",
        "DraftHeads",
        "CurrentJournalEntries",
        "AssetPurchaseBudgetRates",
        "TagState",
        "TagKinds",
        "TransactionTags",
        "TransactionTagMemberships",
        "ReviewPresentationState",
        "ReviewColumnLayouts",
        "TagKindColorOverrides",
        "CurrentEvidenceAuthorityRows",
    }
)
IMMUTABLE_TABLES = tuple(name for name in TABLES if name not in MUTABLE_TABLES)
