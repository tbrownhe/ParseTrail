"""Typed, selected-operation receipts; historical version-one receipts stay intact."""

COMPACT_RECEIPTS_SQL = """
CREATE TABLE CompactPostingReceipts (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
    request_kind TEXT NOT NULL CHECK(request_kind IN ('profile_review','ordinary_review','category_post','category_correction','resolution_review','ordinary_change')),
    format_version INTEGER NOT NULL CHECK(format_version=2),
    request_sha256 BLOB NOT NULL CHECK(typeof(request_sha256)='blob' AND length(request_sha256)=32),
    result_sha256 BLOB NOT NULL CHECK(typeof(result_sha256)='blob' AND length(result_sha256)=32),
    members_sha256 BLOB NOT NULL CHECK(typeof(members_sha256)='blob' AND length(members_sha256)=32),
    expected_revision INTEGER NOT NULL CHECK(typeof(expected_revision)='integer' AND expected_revision>=0),
    committed_revision INTEGER NOT NULL CHECK(typeof(committed_revision)='integer' AND committed_revision>expected_revision),
    authorization_generation TEXT NOT NULL CHECK(length(authorization_generation)>0),
    result_fields INTEGER NOT NULL CHECK(typeof(result_fields)='integer' AND result_fields>0 AND result_fields<256),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL
);
CREATE TABLE CompactReceiptGroups (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=-1),
    source_id INTEGER REFERENCES Sources(id), source_kind TEXT,
    basis_sha256 BLOB CHECK(basis_sha256 IS NULL OR (typeof(basis_sha256)='blob' AND length(basis_sha256)=32)),
    profile_sha256 BLOB CHECK(profile_sha256 IS NULL OR (typeof(profile_sha256)='blob' AND length(profile_sha256)=32)),
    reason TEXT, preview_sha256 BLOB CHECK(preview_sha256 IS NULL OR (typeof(preview_sha256)='blob' AND length(preview_sha256)=32)),
    request_sha256 BLOB CHECK(request_sha256 IS NULL OR (typeof(request_sha256)='blob' AND length(request_sha256)=32)),
    original_entry_id INTEGER REFERENCES JournalEntries(entry_id),
    has_preferences INTEGER NOT NULL CHECK(has_preferences IN (0,1)),
    max_day_gap INTEGER CHECK(max_day_gap IS NULL OR (typeof(max_day_gap)='integer' AND max_day_gap BETWEEN 0 AND 31)),
    matching_rule TEXT,
    PRIMARY KEY(receipt_id,ordinal)
) WITHOUT ROWID;
CREATE TABLE CompactReceiptPreferences (
    receipt_id INTEGER NOT NULL, group_ordinal INTEGER NOT NULL,
    allow_abbreviated_account_matching INTEGER NOT NULL CHECK(allow_abbreviated_account_matching IN (0,1)),
    allow_assumed_posting_dates INTEGER NOT NULL CHECK(allow_assumed_posting_dates IN (0,1)),
    import_preview_mode TEXT NOT NULL CHECK(import_preview_mode IN ('always','when_needed')),
    auto_post_loan_payments INTEGER NOT NULL CHECK(auto_post_loan_payments IN (0,1)),
    auto_record_statement_values INTEGER NOT NULL CHECK(auto_record_statement_values IN (0,1)),
    show_original_for_new_accounts INTEGER NOT NULL CHECK(show_original_for_new_accounts IN (0,1)),
    preparation_workers INTEGER CHECK(preparation_workers IS NULL OR (typeof(preparation_workers)='integer' AND preparation_workers>0)),
    full_startup_audit INTEGER NOT NULL CHECK(full_startup_audit IN (0,1)),
    PRIMARY KEY(receipt_id,group_ordinal),
    FOREIGN KEY(receipt_id,group_ordinal) REFERENCES CompactReceiptGroups(receipt_id,ordinal)
) WITHOUT ROWID;
CREATE TABLE CompactReceiptIntroductions (
    receipt_id INTEGER NOT NULL, group_ordinal INTEGER NOT NULL,
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    identity_sha256 BLOB NOT NULL CHECK(typeof(identity_sha256)='blob' AND length(identity_sha256)=32),
    PRIMARY KEY(receipt_id,group_ordinal,ordinal),
    FOREIGN KEY(receipt_id,group_ordinal) REFERENCES CompactReceiptPreferences(receipt_id,group_ordinal)
) WITHOUT ROWID;
CREATE TABLE CompactOrdinaryEffects (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    selection_action TEXT NOT NULL CHECK(selection_action IN ('classify','needs_review')),
    selection_purpose TEXT, category_id INTEGER REFERENCES Accounts(id),
    expected_entry_id INTEGER REFERENCES JournalEntries(entry_id), selection_date TEXT,
    asset_account_id INTEGER REFERENCES Accounts(id), new_asset_name TEXT,
    return_acquisition_id INTEGER REFERENCES AssetAcquisitions(id),
    value_date TEXT, value_minor INTEGER CHECK(value_minor IS NULL OR typeof(value_minor)='integer'),
    annual_rate_basis_points INTEGER CHECK(annual_rate_basis_points IS NULL OR typeof(annual_rate_basis_points)='integer'),
    value_reason TEXT, kind TEXT NOT NULL,
    before_purpose TEXT, before_category_id INTEGER REFERENCES Accounts(id),
    before_entry_id INTEGER REFERENCES JournalEntries(entry_id), accounting_date TEXT,
    after_purpose TEXT, after_category_id INTEGER REFERENCES Accounts(id),
    transfer_date TEXT, transfer_date_provenance TEXT,
    before_asset_account_id INTEGER REFERENCES Accounts(id), after_asset_account_id INTEGER REFERENCES Accounts(id),
    acquisition_id INTEGER REFERENCES AssetAcquisitions(id), budget_effect_minor INTEGER NOT NULL CHECK(typeof(budget_effect_minor)='integer'),
    asset_name TEXT,
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,row_id)
) WITHOUT ROWID;
CREATE TABLE CompactReceiptSelections (
    receipt_id INTEGER NOT NULL, group_ordinal INTEGER NOT NULL,
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    selection_kind TEXT NOT NULL CHECK(selection_kind IN ('category','transfer')),
    category_id INTEGER REFERENCES Accounts(id), purpose TEXT, accounting_date TEXT,
    pending_revision_id INTEGER REFERENCES PendingTransferReviews(revision_id),
    PRIMARY KEY(receipt_id,group_ordinal,ordinal),
    UNIQUE(receipt_id,group_ordinal,row_id),
    FOREIGN KEY(receipt_id,group_ordinal) REFERENCES CompactReceiptGroups(receipt_id,ordinal),
    CHECK((selection_kind='category' AND category_id IS NOT NULL AND purpose IS NOT NULL)
       OR (selection_kind='transfer' AND category_id IS NULL AND purpose IS NULL AND accounting_date IS NULL))
) WITHOUT ROWID;
CREATE TABLE CompactReceiptJournals (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id), group_ordinal INTEGER NOT NULL,
    member_kind TEXT NOT NULL CHECK(member_kind IN ('entries','transfer_entries','effect','added')),
    effect_ordinal INTEGER NOT NULL CHECK(typeof(effect_ordinal)='integer' AND effect_ordinal>=-1),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    result_ordinal INTEGER NOT NULL CHECK(typeof(result_ordinal)='integer' AND result_ordinal>=0),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    journal_sha256 BLOB NOT NULL CHECK(typeof(journal_sha256)='blob' AND length(journal_sha256)=32),
    PRIMARY KEY(receipt_id,group_ordinal,member_kind,effect_ordinal,ordinal),
    UNIQUE(receipt_id,result_ordinal), UNIQUE(receipt_id,entry_id)
) WITHOUT ROWID;
CREATE TABLE CompactReceiptRevisions (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id),
    result_kind TEXT NOT NULL CHECK(result_kind IN ('pending_transfer_revision_ids','zero_review_revision_ids','source_interpretation_action_ids','asset_value_revision_ids','resolution_event_ids','resolution_link_ids')),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    pending_revision_id INTEGER REFERENCES PendingTransferReviews(revision_id),
    zero_revision_id INTEGER REFERENCES ZeroAmountReviews(revision_id),
    source_action_id INTEGER REFERENCES SourceInterpretationActions(action_id),
    asset_value_revision_id INTEGER REFERENCES TangibleAssetValues(revision_id),
    unresolved_event_id INTEGER REFERENCES UnresolvedTransferLegs(event_id),
    resolution_link_id INTEGER REFERENCES TransferResolutionLinks(link_id),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    group_ordinal INTEGER, draft_kind TEXT CHECK(draft_kind IS NULL OR draft_kind IN ('pending_transfers','pending_transfer_withdrawals','zero_reviews')),
    draft_ordinal INTEGER CHECK(draft_ordinal IS NULL OR (typeof(draft_ordinal)='integer' AND draft_ordinal>=0)),
    PRIMARY KEY(receipt_id,result_kind,ordinal),
    CHECK((pending_revision_id IS NOT NULL)+(zero_revision_id IS NOT NULL)+(source_action_id IS NOT NULL)
          +(asset_value_revision_id IS NOT NULL)+(unresolved_event_id IS NOT NULL)+(resolution_link_id IS NOT NULL)=1),
    CHECK((result_kind='pending_transfer_revision_ids' AND pending_revision_id IS NOT NULL)
       OR (result_kind='zero_review_revision_ids' AND zero_revision_id IS NOT NULL)
       OR (result_kind='source_interpretation_action_ids' AND source_action_id IS NOT NULL)
       OR (result_kind='asset_value_revision_ids' AND asset_value_revision_id IS NOT NULL)
       OR (result_kind='resolution_event_ids' AND unresolved_event_id IS NOT NULL)
       OR (result_kind='resolution_link_ids' AND resolution_link_id IS NOT NULL)),
    CHECK((draft_kind IS NULL AND group_ordinal IS NULL AND draft_ordinal IS NULL)
       OR (draft_kind IS NOT NULL AND group_ordinal IS NOT NULL AND draft_ordinal IS NOT NULL))
) WITHOUT ROWID;
CREATE TABLE CompactResolutionEndpoints (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    endpoint_id INTEGER REFERENCES ResolutionEndpoints(id),
    source_row_id INTEGER REFERENCES SourceObservations(row_id),
    version_sha256 BLOB CHECK(version_sha256 IS NULL OR (typeof(version_sha256)='blob' AND length(version_sha256)=32)),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,endpoint_id), UNIQUE(receipt_id,source_row_id),
    CHECK((endpoint_id IS NOT NULL AND source_row_id IS NULL AND version_sha256 IS NOT NULL)
       OR (endpoint_id IS NULL AND source_row_id IS NOT NULL AND version_sha256 IS NULL))
) WITHOUT ROWID;
CREATE TABLE CompactResolutionPairs (
    receipt_id INTEGER NOT NULL, ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    outgoing_ordinal INTEGER NOT NULL, incoming_ordinal INTEGER NOT NULL,
    day_gap INTEGER NOT NULL CHECK(typeof(day_gap)='integer' AND day_gap>=0),
    posting_allowed INTEGER NOT NULL CHECK(posting_allowed IN (0,1)),
    automatic INTEGER NOT NULL CHECK(automatic IN (0,1)),
    manual_ordinal INTEGER CHECK(manual_ordinal IS NULL OR (typeof(manual_ordinal)='integer' AND manual_ordinal>=0)),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,manual_ordinal),
    FOREIGN KEY(receipt_id,outgoing_ordinal) REFERENCES CompactResolutionEndpoints(receipt_id,ordinal),
    FOREIGN KEY(receipt_id,incoming_ordinal) REFERENCES CompactResolutionEndpoints(receipt_id,ordinal),
    CHECK(outgoing_ordinal<>incoming_ordinal)
) WITHOUT ROWID;
CREATE TABLE CompactResolutionMovements (
    receipt_id INTEGER NOT NULL REFERENCES CompactPostingReceipts(id),
    ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal>=0),
    event_id INTEGER NOT NULL REFERENCES UnresolvedTransferLegs(event_id),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    PRIMARY KEY(receipt_id,ordinal), UNIQUE(receipt_id,event_id)
) WITHOUT ROWID;
"""

COMPACT_RECEIPT_TABLES = frozenset(
    {
        "CompactPostingReceipts",
        "CompactReceiptGroups",
        "CompactReceiptPreferences",
        "CompactReceiptIntroductions",
        "CompactOrdinaryEffects",
        "CompactReceiptSelections",
        "CompactReceiptJournals",
        "CompactReceiptRevisions",
        "CompactResolutionEndpoints",
        "CompactResolutionPairs",
        "CompactResolutionMovements",
    }
)
