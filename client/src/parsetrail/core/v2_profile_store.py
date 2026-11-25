"""Fresh 2.0 SQLite profile for source evidence and authored account decisions.

This store has no reader or migration path for 1.x data. Source facts remain
immutable; imported observations start pending and unposted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from parsetrail.core import v2_account_consolidation as consolidation
from parsetrail.core.ledger import (
    AccountKind,
    Allocation,
    JournalEntry,
    LedgerAccount,
    LedgerError,
    Observation,
    Posting,
    validate_entry,
)
from parsetrail.core.source_evidence import (
    ActivityExportPayload,
    DateValue,
    MoneyValue,
    ObservationEvidence,
    SourceEvidence,
    StatementAccount,
    StatementPayload,
)
from parsetrail.core.v2_account_products import validate_product_type
from parsetrail.core.v2_builtin_categories import BUILTIN_CATEGORIES, builtin_category, is_builtin_id_reserved
from parsetrail.core.v2_cash_source_policy import (
    HSA_CASH_PARSER,
    admitted_statement_scope,
    cash_accounting_description,
    cash_tracking_scope,
)
from parsetrail.core.v2_institutions import (
    BUILTIN_INSTITUTIONS,
    Institution,
    catalog_institutions,
    merge_institutions,
    validate_institution,
)
from parsetrail.core.v2_liability_register import (
    REGISTER_PARSER,
    RegisterActivityReviewRow,
    register_posting_date,
    register_review_scopes,
)
from parsetrail.core.v2_loan_payments import (
    LOAN_PARSERS,
    LoanComponentReviewRow,
    LoanEvent,
    LoanEventAction,
    LoanPaymentManifest,
    LoanPaymentPreview,
    LoanReviewSnapshot,
    LoanSourceLink,
    component_proof,
    decode_manifest,
    manifest_payload,
    payment_entries,
    principal_id,
    validate_manifest,
)
from parsetrail.core.v2_loan_payments import (
    digest as loan_digest,
)
from parsetrail.core.v2_pending_transfers import PendingTransferReview, PendingTransferState
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_resolution_schema import FOREIGN_KEYS as RESOLUTION_FOREIGN_KEYS
from parsetrail.core.v2_resolution_schema import SQL as RESOLUTION_SQL
from parsetrail.core.v2_resolution_schema import TABLES as RESOLUTION_TABLES
from parsetrail.core.v2_review_dates import permitted_posting_date, posting_date_candidate
from parsetrail.core.v2_settlements import (
    MAX_SETTLEMENT_PAYLOAD,
    ExpectedOwnedDestination,
    SettlementFee,
    SettlementPreview,
    TransferMovement,
    TransferSettlement,
    decode_settlement,
    fee_order,
    settlement_entries,
    settlement_payload,
    validate_movement,
    validate_settlement,
)
from parsetrail.core.v2_source_overlap import (
    OVERLAP_RULE,
    NearbySourceIndex,
    SourceOverlapCandidate,
    SourceOverlapInventory,
    SourceOverlapRow,
    legacy_source_pair,
    legacy_source_reason,
    nearby_source_pair,
    nearby_source_reason,
    pairwise_source_group,
)
from parsetrail.core.v2_source_values import (
    SOURCE_VALUE_RULES,
    SourceValueProof,
    SourceValueReviewAnnotation,
    dated_value_conflicts,
    decode_source_value_proof,
    make_source_value_proof,
    proof_payload,
    source_value_candidate_id,
)
from parsetrail.core.v2_statement_summary_review import (
    SUMMARY_VALUE_PARSERS,
    StatementSummarySection,
    StatementSummarySnapshot,
    summary_shape_blockers,
    summary_value_state,
)

APPLICATION_ID = 0x50543230  # PT20
SCHEMA_VERSION = 30
TRACKING_SCOPES = {"account_total", "principal_component", "cash_component"}
CategoryPurpose = Literal["expense", "expense_refund", "income", "income_adjustment"]
CATEGORY_PURPOSE_KINDS = {
    "expense": "expense",
    "expense_refund": "expense",
    "income": "income",
    "income_adjustment": "income",
}


def _category_purposes(amount: int | None) -> tuple[CategoryPurpose, ...]:
    if type(amount) is not int or amount == 0:
        return ()
    return ("expense", "income_adjustment") if amount < 0 else ("expense_refund", "income")


def _category_purpose(amount: int, kind: str) -> CategoryPurpose:
    return next(purpose for purpose in _category_purposes(amount) if CATEGORY_PURPOSE_KINDS[purpose] == kind)


MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_DEFINITION_BYTES = 64 * 1024
MAX_EVIDENCE_BYTES = 32 * 1024 * 1024
TABLE_COLUMNS = {
    "PendingTransferReviews": (
        ("revision_id", "INTEGER", 0, 1),
        ("row_id", "TEXT", 1, 0),
        ("source_sha256", "TEXT", 1, 0),
        ("account_id", "TEXT", 1, 0),
        ("movement_payload", "TEXT", 1, 0),
        ("context_sha256", "TEXT", 1, 0),
        ("prior_revision_id", "INTEGER", 0, 0),
        ("action", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "Institutions": (("id", "TEXT", 0, 1), ("name", "TEXT", 1, 0)),
    "BindingCorrections": (
        ("correction_id", "INTEGER", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("target_payload", "TEXT", 1, 0),
        ("prior_payload", "TEXT", 1, 0),
        ("new_payload", "TEXT", 1, 0),
        ("invalidations_payload", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "Sources": (
        ("sha256", "TEXT", 0, 1),
        ("suffix", "TEXT", 1, 0),
        ("size", "INTEGER", 1, 0),
        ("content", "BLOB", 1, 0),
    ),
    "Definitions": (("sha256", "TEXT", 0, 1), ("size", "INTEGER", 1, 0), ("content", "BLOB", 1, 0)),
    "EvidenceSnapshots": (
        ("source_sha256", "TEXT", 0, 1),
        ("definition_sha256", "TEXT", 1, 0),
        ("size", "INTEGER", 1, 0),
        ("sha256", "TEXT", 1, 0),
        ("content", "BLOB", 1, 0),
    ),
    "SourceObservations": (
        ("row_id", "TEXT", 0, 1),
        ("source_sha256", "TEXT", 1, 0),
        ("source_account", "TEXT", 0, 0),
        ("source_account_form", "TEXT", 0, 0),
        ("row_role", "TEXT", 1, 0),
        ("date_role", "TEXT", 1, 0),
        ("observed_date", "TEXT", 1, 0),
        ("amount_minor", "INTEGER", 1, 0),
    ),
    "Accounts": (
        ("id", "TEXT", 0, 1),
        ("name", "TEXT", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("currency", "TEXT", 1, 0),
        ("role", "TEXT", 1, 0),
        ("purpose", "TEXT", 1, 0),
        ("institution_key", "TEXT", 0, 0),
        ("full_account_number", "TEXT", 0, 0),
        ("tracking_scope", "TEXT", 1, 0),
        ("product_type", "TEXT", 0, 0),
    ),
    "CategoryBudgetRates": (
        ("category_id", "TEXT", 1, 1),
        ("effective_month", "TEXT", 1, 2),
        ("amount_minor", "INTEGER", 0, 0),
    ),
    "FileAccountAssertions": (
        ("source_sha256", "TEXT", 0, 1),
        ("ledger_account_id", "TEXT", 1, 0),
    ),
    "RowAccountAssignments": (
        ("row_id", "TEXT", 0, 1),
        ("ledger_account_id", "TEXT", 1, 0),
    ),
    "SourceAccountBindings": (
        ("source_sha256", "TEXT", 1, 1),
        ("source_identity", "TEXT", 1, 2),
        ("source_identity_form", "TEXT", 1, 3),
        ("ledger_account_id", "TEXT", 1, 0),
    ),
    "JournalEntries": (
        ("key", "TEXT", 0, 1),
        ("payload", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "JournalAllocations": (
        ("entry_key", "TEXT", 1, 1),
        ("row_id", "TEXT", 1, 2),
        ("amount_minor", "INTEGER", 1, 0),
    ),
    "JournalCorrections": (
        ("original_key", "TEXT", 0, 1),
        ("reversal_key", "TEXT", 1, 0),
        ("replacement_key", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "JournalRetirements": (
        ("original_key", "TEXT", 0, 1),
        ("reversal_key", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "StatementSourceReviews": (
        ("revision_id", "INTEGER", 0, 1),
        ("account_id", "TEXT", 1, 0),
        ("source_sha256", "TEXT", 1, 0),
        ("opening_origin", "TEXT", 1, 0),
        ("closing_origin", "TEXT", 1, 0),
        ("timing_confirmed", "INTEGER", 1, 0),
        ("posting_dates", "TEXT", 1, 0),
        ("source_reference", "TEXT", 1, 0),
        ("note", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
        ("source_identity", "TEXT", 1, 0),
        ("source_identity_form", "TEXT", 1, 0),
    ),
    "OpeningDecisions": (
        ("account_id", "TEXT", 0, 1),
        ("basis_sha256", "TEXT", 1, 0),
        ("amount_minor", "INTEGER", 0, 0),
        ("cutoff_date", "TEXT", 0, 0),
        ("entry_key", "TEXT", 0, 0),
        ("decision_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
        ("origin", "TEXT", 1, 0),
        ("state", "TEXT", 1, 0),
        ("tracking_scope", "TEXT", 1, 0),
        ("reference", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
    ),
    "OpeningDecisionRevisions": (
        ("revision_id", "INTEGER", 0, 1),
        ("account_id", "TEXT", 1, 0),
        ("prior_version", "TEXT", 1, 0),
        ("basis_sha256", "TEXT", 1, 0),
        ("amount_minor", "INTEGER", 0, 0),
        ("cutoff_date", "TEXT", 0, 0),
        ("entry_key", "TEXT", 0, 0),
        ("reason", "TEXT", 1, 0),
        ("decision_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
        ("origin", "TEXT", 1, 0),
        ("state", "TEXT", 1, 0),
        ("tracking_scope", "TEXT", 1, 0),
        ("reference", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
    ),
    "AccountDatedValues": (
        ("value_id", "INTEGER", 0, 1),
        ("account_id", "TEXT", 1, 0),
        ("value_date", "TEXT", 1, 0),
        ("amount_minor", "INTEGER", 1, 0),
        ("tracking_scope", "TEXT", 1, 0),
        ("reference", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("corrects_value_id", "INTEGER", 0, 0),
        ("request_basis", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
        ("origin", "TEXT", 1, 0),
        ("source_proof", "TEXT", 0, 0),
        ("allow_conflict", "INTEGER", 1, 0),
    ),
    "DatedValueWithdrawals": (
        ("withdrawal_id", "INTEGER", 0, 1),
        ("value_id", "INTEGER", 1, 0),
        ("prior_version", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "AccountLifecycleDecisions": (
        ("revision_id", "INTEGER", 0, 1),
        ("account_id", "TEXT", 1, 0),
        ("state", "TEXT", 1, 0),
        ("effective_date", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("prior_version", "TEXT", 0, 0),
        ("request_basis", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "SourceOverlapReviews": (
        ("revision_id", "INTEGER", 0, 1),
        ("left_row_id", "TEXT", 1, 0),
        ("right_row_id", "TEXT", 1, 0),
        ("decision", "TEXT", 1, 0),
        ("retained_row_id", "TEXT", 0, 0),
        ("basis_sha256", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "ReconciliationDecisions": (
        ("decision_id", "INTEGER", 0, 1),
        ("account_id", "TEXT", 1, 0),
        ("source_sha256", "TEXT", 1, 0),
        ("cutoff_date", "TEXT", 1, 0),
        ("rule", "TEXT", 1, 0),
        ("input_version", "TEXT", 1, 0),
        ("check_payload", "TEXT", 1, 0),
        ("journal_versions", "TEXT", 1, 0),
        ("snapshot_sha256", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "TransferEvents": (
        ("event_id", "TEXT", 0, 1),
        ("sequence", "INTEGER", 1, 0),
        ("outgoing_row_id", "TEXT", 1, 0),
        ("incoming_row_id", "TEXT", 0, 0),
        ("pair_payload", "TEXT", 1, 0),
        ("entry_versions", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "TransferEventActions": (
        ("event_id", "TEXT", 0, 1),
        ("action", "TEXT", 1, 0),
        ("replacement_event_id", "TEXT", 0, 0),
        ("request_basis", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "TransferPairReviews": (
        ("revision_id", "INTEGER", 0, 1),
        ("outgoing_row_id", "TEXT", 1, 0),
        ("incoming_row_id", "TEXT", 1, 0),
        ("pair_payload", "TEXT", 1, 0),
        ("context_sha256", "TEXT", 1, 0),
        ("decision", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "SourceInterpretationActions": (
        ("action_id", "INTEGER", 0, 1),
        ("row_id", "TEXT", 1, 0),
        ("entry_key", "TEXT", 1, 0),
        ("reversal_key", "TEXT", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("original_sha256", "TEXT", 1, 0),
        ("inverse_sha256", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
    "PostedRepeatRepairs": (
        ("repair_id", "INTEGER", 0, 1),
        ("retained_row_id", "TEXT", 1, 0),
        ("redundant_row_id", "TEXT", 1, 0),
        ("retained_entry_key", "TEXT", 1, 0),
        ("redundant_entry_key", "TEXT", 1, 0),
        ("action_id", "INTEGER", 1, 0),
        ("review_revision_id", "INTEGER", 1, 0),
        ("request_basis", "TEXT", 1, 0),
        ("retained_sha256", "TEXT", 1, 0),
        ("review_sha256", "TEXT", 1, 0),
        ("reason", "TEXT", 1, 0),
        ("record_sha256", "TEXT", 1, 0),
        ("created_at", "TEXT", 1, 0),
    ),
}
TABLE_COLUMNS.update(
    {
        "LoanEvents": (
            ("event_id", "TEXT", 0, 1),
            ("sequence", "INTEGER", 1, 0),
            ("manifest", "TEXT", 1, 0),
            ("entry_versions", "TEXT", 1, 0),
            ("reference", "TEXT", 1, 0),
            ("reason", "TEXT", 1, 0),
            ("request_basis", "TEXT", 1, 0),
            ("record_sha256", "TEXT", 1, 0),
            ("created_at", "TEXT", 1, 0),
        ),
        "LoanEventActions": (
            ("action_id", "INTEGER", 0, 1),
            ("event_id", "TEXT", 1, 0),
            ("expected_version", "TEXT", 1, 0),
            ("replacement_event_id", "TEXT", 0, 0),
            ("reason", "TEXT", 1, 0),
            ("request_basis", "TEXT", 1, 0),
            ("record_sha256", "TEXT", 1, 0),
            ("created_at", "TEXT", 1, 0),
        ),
        "LoanSourceUses": (
            ("event_id", "TEXT", 1, 1),
            ("entry_key", "TEXT", 1, 0),
            ("row_id", "TEXT", 1, 2),
            ("amount_minor", "INTEGER", 1, 0),
        ),
        "DerivedFinancialObservations": (
            ("observation_id", "TEXT", 0, 1),
            ("event_id", "TEXT", 1, 0),
            ("row_id", "TEXT", 1, 0),
            ("account_id", "TEXT", 1, 0),
            ("amount_minor", "INTEGER", 1, 0),
            ("effective_date", "TEXT", 1, 0),
        ),
        "JournalDerivedAllocations": (
            ("entry_key", "TEXT", 1, 1),
            ("observation_id", "TEXT", 1, 2),
            ("amount_minor", "INTEGER", 1, 0),
        ),
    }
)
FOREIGN_KEYS = {
    "PendingTransferReviews": (
        ("prior_revision_id", "PendingTransferReviews", "revision_id"),
        ("account_id", "Accounts", "id"),
        ("source_sha256", "Sources", "sha256"),
        ("row_id", "SourceObservations", "row_id"),
    ),
    "DatedValueWithdrawals": (("value_id", "AccountDatedValues", "value_id"),),
    "AccountDatedValues": (("corrects_value_id", "AccountDatedValues", "value_id"), ("account_id", "Accounts", "id")),
    "AccountLifecycleDecisions": (("account_id", "Accounts", "id"),),
    "BindingCorrections": (("source_sha256", "Sources", "sha256"),),
    "Sources": (),
    "Definitions": (),
    "EvidenceSnapshots": (("definition_sha256", "Definitions", "sha256"), ("source_sha256", "Sources", "sha256")),
    "SourceObservations": (("source_sha256", "Sources", "sha256"),),
    "Institutions": (),
    "Accounts": (("institution_key", "Institutions", "id"),),
    "CategoryBudgetRates": (("category_id", "Accounts", "id"),),
    "FileAccountAssertions": (("ledger_account_id", "Accounts", "id"), ("source_sha256", "Sources", "sha256")),
    "RowAccountAssignments": (
        ("ledger_account_id", "Accounts", "id"),
        ("row_id", "SourceObservations", "row_id"),
    ),
    "SourceAccountBindings": (
        ("ledger_account_id", "Accounts", "id"),
        ("source_sha256", "Sources", "sha256"),
    ),
    "JournalEntries": (),
    "JournalAllocations": (("row_id", "SourceObservations", "row_id"), ("entry_key", "JournalEntries", "key")),
    "JournalCorrections": (
        ("replacement_key", "JournalEntries", "key"),
        ("reversal_key", "JournalEntries", "key"),
        ("original_key", "JournalEntries", "key"),
    ),
    "JournalRetirements": (("reversal_key", "JournalEntries", "key"), ("original_key", "JournalEntries", "key")),
    "StatementSourceReviews": (("source_sha256", "Sources", "sha256"), ("account_id", "Accounts", "id")),
    "OpeningDecisions": (("entry_key", "JournalEntries", "key"), ("account_id", "Accounts", "id")),
    "OpeningDecisionRevisions": (("entry_key", "JournalEntries", "key"), ("account_id", "Accounts", "id")),
    "SourceOverlapReviews": (
        ("retained_row_id", "SourceObservations", "row_id"),
        ("right_row_id", "SourceObservations", "row_id"),
        ("left_row_id", "SourceObservations", "row_id"),
    ),
    "ReconciliationDecisions": (("source_sha256", "Sources", "sha256"), ("account_id", "Accounts", "id")),
    "TransferEvents": (
        ("incoming_row_id", "SourceObservations", "row_id"),
        ("outgoing_row_id", "SourceObservations", "row_id"),
    ),
    "TransferEventActions": (
        ("replacement_event_id", "TransferEvents", "event_id"),
        ("event_id", "TransferEvents", "event_id"),
    ),
    "TransferPairReviews": (
        ("incoming_row_id", "SourceObservations", "row_id"),
        ("outgoing_row_id", "SourceObservations", "row_id"),
    ),
    "SourceInterpretationActions": (
        ("reversal_key", "JournalEntries", "key"),
        ("entry_key", "JournalEntries", "key"),
        ("row_id", "SourceObservations", "row_id"),
    ),
    "PostedRepeatRepairs": (
        ("review_revision_id", "SourceOverlapReviews", "revision_id"),
        ("action_id", "SourceInterpretationActions", "action_id"),
        ("redundant_entry_key", "JournalEntries", "key"),
        ("retained_entry_key", "JournalEntries", "key"),
        ("redundant_row_id", "SourceObservations", "row_id"),
        ("retained_row_id", "SourceObservations", "row_id"),
    ),
}

FOREIGN_KEYS.update(
    {
        "LoanEvents": (),
        "LoanEventActions": (
            ("replacement_event_id", "LoanEvents", "event_id"),
            ("event_id", "LoanEvents", "event_id"),
        ),
        "LoanSourceUses": (
            ("row_id", "SourceObservations", "row_id"),
            ("entry_key", "JournalEntries", "key"),
            ("event_id", "LoanEvents", "event_id"),
        ),
        "DerivedFinancialObservations": (
            ("account_id", "Accounts", "id"),
            ("row_id", "SourceObservations", "row_id"),
            ("event_id", "LoanEvents", "event_id"),
        ),
        "JournalDerivedAllocations": (
            ("observation_id", "DerivedFinancialObservations", "observation_id"),
            ("entry_key", "JournalEntries", "key"),
        ),
    }
)

IMMUTABLE_TABLES = (
    "PendingTransferReviews",
    "Institutions",
    "LoanEvents",
    "LoanEventActions",
    "LoanSourceUses",
    "DerivedFinancialObservations",
    "JournalDerivedAllocations",
    "DatedValueWithdrawals",
    "AccountDatedValues",
    "AccountLifecycleDecisions",
    "BindingCorrections",
    "Sources",
    "Definitions",
    "EvidenceSnapshots",
    "SourceObservations",
    "JournalEntries",
    "JournalAllocations",
    "JournalCorrections",
    "JournalRetirements",
    "StatementSourceReviews",
    "OpeningDecisions",
    "OpeningDecisionRevisions",
    "SourceOverlapReviews",
    "ReconciliationDecisions",
    "TransferEvents",
    "TransferEventActions",
    "TransferPairReviews",
    "SourceInterpretationActions",
    "PostedRepeatRepairs",
)

TABLE_COLUMNS.update(RESOLUTION_TABLES)
TABLE_COLUMNS[consolidation.TABLE] = consolidation.COLUMNS
FOREIGN_KEYS.update(RESOLUTION_FOREIGN_KEYS)
FOREIGN_KEYS[consolidation.TABLE] = consolidation.FOREIGN_KEYS
IMMUTABLE_TABLES += tuple(RESOLUTION_TABLES)
IMMUTABLE_TABLES += (consolidation.TABLE,)

_INACTIVE_JOURNAL_SQL = (
    "SELECT original_key FROM JournalCorrections UNION SELECT reversal_key FROM JournalCorrections "
    "UNION SELECT original_key FROM JournalRetirements UNION SELECT reversal_key FROM JournalRetirements"
)
_UNSET_REVIEW_REVISION = object()
_ORDINARY_BINDING_BLOCKER_ORDER = (
    "account_binding_has_pending_transfer",
    "account_binding_has_journal_history",
    "account_binding_has_overlap_review_history",
    "account_binding_has_transfer_review_history",
    "account_binding_has_correction_history",
    "account_binding_source_backed_opening_anchor",
    "account_binding_source_backed_dated_value_anchor",
)


class ProfileFormatError(ValueError):
    """A profile or saved snapshot is unsupported or damaged."""


def _ordinary_binding_blockers_from_rows(row_ids, blockers_by_row):
    ordered = sorted(row_ids)
    for offset in range(0, len(ordered), 500):
        codes = {code for row_id in ordered[offset : offset + 500] for code in blockers_by_row[row_id]}
        for code in _ORDINARY_BINDING_BLOCKER_ORDER[:3]:
            if code in codes:
                return (code,)
    codes = {code for row_id in ordered for code in blockers_by_row[row_id]}
    return tuple(code for code in _ORDINARY_BINDING_BLOCKER_ORDER[3:] if code in codes)[:1]


@dataclass(frozen=True)
class SavedImport:
    source: bytes
    definition: bytes
    evidence: SourceEvidence
    suffix: Literal[".csv", ".pdf"]


@dataclass(frozen=True)
class DocumentSummary:
    """Recognizable saved evidence and explicit review state, never a bank balance.

    Dates describe the printed/derived statement period or export activity span.
    Pending counts are conservative: supporting repeats remain pending until fully
    allocated, and a suggested account is not an explicit saved assignment.
    """

    source_sha256: str
    parser_id: str
    document_kind: Literal["statement", "activity_export"]
    institution_key: str | None
    source_accounts: tuple[str, ...]
    bound_account_names: tuple[str, ...]
    start: date | None
    end: date | None
    start_provenance: str
    end_provenance: str
    row_count: int
    pending_activity_rows: int
    unassigned_activity_rows: int
    has_unidentified_rows: bool
    has_identified_accounts: bool
    overlapping_source_ids: tuple[str, ...] = ()
    unassigned_source_accounts: int = 0
    associated_account_ids: tuple[str, ...] = ()
    association_kind: Literal["unassigned", "source", "file", "rows", "mixed"] = "unassigned"
    association_complete: bool = False
    assigned_row_count: int = 0
    pending_summary_values: int = 0
    reviewed_summary_values: int = 0
    pending_loan_setups: int = 0


@dataclass(frozen=True)
class FinancialAccount:
    id: str
    name: str
    kind: Literal["asset", "liability"]
    institution_key: str | None
    full_account_number: str | None = None
    tracking_scope: Literal["account_total", "principal_component", "cash_component"] = "account_total"
    product_type: str | None = None


@dataclass(frozen=True)
class CategoryAccount:
    id: str
    name: str
    kind: Literal["expense", "income"]


@dataclass(frozen=True)
class CategoryBudgetRate:
    category_id: str
    effective_month: date
    amount_minor: int | None


@dataclass(frozen=True)
class CategoryBudgetTarget:
    category_id: str
    name: str
    kind: Literal["expense", "income"]
    effective_month: date | None
    amount_minor: int | None


@dataclass(frozen=True)
class AccountBinding:
    row_id: str
    ledger_account_id: str | None
    basis: Literal["row", "file", "source", "automatic"] | None


@dataclass(frozen=True)
class AccountlessBindingReviewSnapshot:
    """One verified accountless review; selecting rows never reads the profile.

    The cached guards describe this read only. Mutating assignment/correction
    methods remain authoritative and recheck the current committed profile.
    """

    evidence: SourceEvidence
    rows: tuple[ObservationEvidence, ...]
    bindings: tuple[AccountBinding, ...]
    accounts: tuple[FinancialAccount, ...]
    file_eligible: bool
    posted_row_ids: frozenset[str]
    overlap_row_ids: frozenset[str]
    file_ordinary_blockers: tuple[str, ...]
    row_ordinary_blockers: tuple[tuple[str, tuple[str, ...]], ...]

    @cached_property
    def _blockers_by_row(self):
        return dict(self.row_ordinary_blockers)

    def ordinary_blockers_for_rows(self, row_ids: tuple[str, ...]) -> tuple[str, ...]:
        if (
            type(row_ids) is not tuple
            or any(type(row_id) is not str or row_id not in self._blockers_by_row for row_id in row_ids)
            or len(row_ids) != len(set(row_ids))
        ):
            raise ProfileFormatError("binding_correction_target_invalid")
        return _ordinary_binding_blockers_from_rows(row_ids, self._blockers_by_row)


@dataclass(frozen=True)
class SourceAccountBinding:
    source_identity: str
    source_identity_form: Literal["full", "last_four", "opaque"]
    ledger_account_id: str | None


@dataclass(frozen=True)
class BindingCorrectionTarget:
    source_sha256: str
    mode: Literal["source", "file", "rows"]
    source_identity: str | None = None
    source_identity_form: str | None = None
    row_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class BindingCorrection:
    correction_id: int
    target: BindingCorrectionTarget
    prior_account_ids: tuple[str | None, ...]
    new_account_ids: tuple[str | None, ...]
    prior_bindings: tuple[AccountBinding, ...]
    new_bindings: tuple[AccountBinding, ...]
    invalidated_review_ids: tuple[int, ...]
    reason: str
    created_at: str
    version: str
    invalidated_transfer_review_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class BindingAffectedReviewRow:
    row_id: str
    source_sha256: str
    source_date: str | None
    description: str | None
    account_id: str | None
    account_name: str | None


@dataclass(frozen=True)
class BindingCorrectionSnapshot:
    target: BindingCorrectionTarget
    destination_account_id: str | None
    evidence: SourceEvidence
    accounts: tuple[FinancialAccount, ...]
    current_account_ids: tuple[str | None, ...]
    current_bindings: tuple[AccountBinding, ...]
    affected_row_ids: tuple[str, ...]
    blockers: tuple[str, ...]
    ordinary_blockers: tuple[str, ...]
    opening_blocker_account_ids: tuple[str, ...]
    affected_review_pairs: tuple[tuple[str, str], ...]
    history: tuple[BindingCorrection, ...]
    basis_sha256: str
    affected_review_rows: tuple[BindingAffectedReviewRow, ...] = ()
    affected_transfer_review_ids: tuple[int, ...] = ()
    affected_transfer_reviews: tuple[TransferPairReview, ...] = ()
    source_value_anchors: tuple[ReviewedDatedValue, ...] = ()


@dataclass(frozen=True)
class EarliestSourceOpening:
    account_id: str
    account_name: str
    account_kind: Literal["asset", "liability"]
    bound_statement_sections: int
    earliest_period_start: date | None
    earliest_source_ids: tuple[str, ...]
    printed_opening_minor: int | None
    blockers: tuple[str, ...]


@dataclass(frozen=True)
class StatementSourceReview:
    revision_id: int
    account_id: str
    source_sha256: str
    opening_origin: Literal["reported", "unestablished"]
    closing_origin: Literal["reported", "unestablished"]
    timing_confirmed: bool
    posting_dates: Literal["reported", "estimated", "unverified"]
    source_reference: str
    note: str
    source_identity: str = ""
    source_identity_form: str = ""
    created_at: str = ""


@dataclass(frozen=True)
class OpeningDecision:
    account_id: str
    basis_sha256: str
    amount_minor: int | None
    cutoff_date: date | None
    entry_key: str | None
    stale: bool
    revision_id: int = 0
    version: str = ""
    origin: Literal["source", "manual"] = "source"
    state: Literal["active", "withdrawn"] = "active"
    tracking_scope: str = "account_total"
    reference: str = ""


@dataclass(frozen=True)
class OpeningDecisionHistoryRow:
    revision_id: int
    account_id: str
    basis_sha256: str
    amount_minor: int | None
    cutoff_date: date | None
    entry_key: str | None
    version: str
    prior_version: str | None
    reason: str
    created_at: str
    origin: Literal["source", "manual"] = "source"
    state: Literal["active", "withdrawn"] = "active"
    tracking_scope: str = "account_total"
    reference: str = ""
    request_basis_sha256: str = ""


@dataclass(frozen=True)
class ReviewedDatedValue:
    value_id: int
    account_id: str
    value_date: date
    amount_minor: int
    tracking_scope: str
    reference: str
    reason: str
    corrects_value_id: int | None
    created_at: str
    version: str
    origin: Literal["manual", "source"] = "manual"
    superseded_by_value_id: int | None = None
    source_proof: SourceValueProof | None = None
    withdrawal: DatedValueWithdrawal | None = None
    allow_conflict: bool = False
    source_review_changed: bool = False

    @property
    def state(self) -> Literal["active", "superseded", "withdrawn"]:
        return (
            "withdrawn"
            if self.withdrawal is not None
            else "superseded"
            if self.superseded_by_value_id is not None
            else "active"
        )


@dataclass(frozen=True)
class DatedValueWithdrawal:
    withdrawal_id: int
    value_id: int
    account_id: str
    prior_version: str
    reason: str
    created_at: str
    version: str


@dataclass(frozen=True)
class SourceClosingCandidate:
    candidate_id: str
    version: str
    account_id: str
    source_sha256: str
    source_identity: str
    source_identity_form: str
    value_date: date | None
    amount_minor: int | None
    tracking_scope: str
    proof: SourceValueProof | None
    blockers: tuple[str, ...]
    source_review: StatementSourceReview | None
    capture_verified: bool
    closing: MoneyValue | None = None
    endpoint: DateValue | None = None
    parser_id: str = ""
    definition_revision: str = ""
    sign_rule: str | None = None
    source_review_ambiguous: bool = False


@dataclass(frozen=True)
class AccountLifecycleDecision:
    revision_id: int
    account_id: str
    state: Literal["open", "closed"]
    effective_date: date
    reason: str
    prior_version: str | None
    created_at: str
    version: str


@dataclass(frozen=True)
class AccountOpeningBoundary:
    boundary_date: date
    kind: Literal["activity", "journal", "statement_start", "statement_end", "dated_value", "lifecycle"]
    allows_equal: bool
    source_sha256: str | None = None
    reference: str = ""


@dataclass(frozen=True)
class AccountAnchorSnapshot:
    account: FinancialAccount
    opening: OpeningDecision | None
    opening_history: tuple[OpeningDecisionHistoryRow, ...]
    dated_values: tuple[ReviewedDatedValue, ...]
    latest_dated_value: ReviewedDatedValue | None
    lifecycle: AccountLifecycleDecision | None
    lifecycle_history: tuple[AccountLifecycleDecision, ...]
    earliest_known_activity_date: date | None
    basis_sha256: str
    recorded_debit_minor: int
    position_debit_minor: int | None
    earliest_known_history_date: date | None = None
    opening_boundaries: tuple[AccountOpeningBoundary, ...] = ()
    source_value_candidates: tuple[SourceClosingCandidate, ...] = ()
    dated_value_withdrawals: tuple[DatedValueWithdrawal, ...] = ()
    value_status: Literal["missing", "known", "conflict"] = "missing"
    conflicting_dated_values: tuple[ReviewedDatedValue, ...] = ()
    current_dated_values: tuple[ReviewedDatedValue, ...] = ()


@dataclass(frozen=True)
class OpeningReviewSnapshot:
    candidate: EarliestSourceOpening
    reviews: tuple[StatementSourceReview, ...]
    decision: OpeningDecision | None
    basis_sha256: str
    history: tuple[OpeningDecisionHistoryRow, ...]
    sections: tuple[StatementCoverageRow, ...] = ()
    source_review_basis_sha256: str = ""


@dataclass(frozen=True)
class StatementCoverageRow:
    account_id: str
    account_name: str
    source_sha256: str
    parser_id: str
    period_start: date | None
    period_end: date
    period_start_provenance: Literal["observed", "derived", "unknown"]
    period_end_provenance: Literal["observed", "derived", "unknown"]
    relation_to_known_periods: Literal["first_known", "adjacent", "overlap", "gap", "unknown_start"]
    balance_scope: Literal["account_total", "cash_component", "principal_component"]
    opening: MoneyValue | None
    closing: MoneyValue | None
    independent_balance_verified: bool
    capture_verified: bool
    endpoint_comparison: Literal["not_adjacent", "unavailable", "ambiguous_prior", "same", "different"]
    compared_source_sha256: str | None
    source_identity: str = ""
    source_identity_form: str = ""


@dataclass(frozen=True)
class StatementSourceReviewSnapshot:
    account: FinancialAccount
    section: StatementCoverageRow
    saved: SavedImport
    payload: StatementPayload
    source_account: StatementAccount
    review: StatementSourceReview | None
    basis_sha256: str


@dataclass(frozen=True)
class StatementJournalComparison:
    account_id: str
    account_name: str
    account_kind: Literal["asset", "liability"]
    source_sha256: str
    period_start: date | None
    period_end: date
    printed_change_minor: int | None
    source_activity_change_minor: int | None
    journal_change_minor: int | None
    difference_minor: int | None
    activity_rows: int
    unallocated_rows: int
    unallocated_magnitude_minor: int
    allocations_outside_period: int
    outside_postings: int
    status: str


@dataclass(frozen=True)
class StatementReconciliationCheck:
    account_id: str
    account_name: str
    account_kind: Literal["asset", "liability"]
    source_sha256: str
    period_start: date | None
    period_end: date
    printed_opening_minor: int | None
    journal_opening_minor: int | None
    opening_difference_minor: int | None
    printed_closing_minor: int | None
    journal_closing_minor: int
    closing_difference_minor: int | None
    source_difference_minor: int | None
    exceptions: tuple[str, ...]
    coverage_warnings: tuple[str, ...]
    posted_interpretations_reviewed: bool
    reconciled: bool
    rule: str
    input_version: str
    balance_scope: str = "account_total"
    tracking_scope: str = "account_total"


@dataclass(frozen=True)
class ReconciliationDecision:
    decision_id: int
    account_id: str
    source_sha256: str
    cutoff_date: date
    rule: str
    input_version: str
    check: StatementReconciliationCheck
    journal_versions: tuple[tuple[str, str], ...]
    reason: str
    created_at: str
    stale: bool


@dataclass(frozen=True)
class ReconciliationSnapshot:
    checks: tuple[StatementReconciliationCheck, ...]
    history: tuple[ReconciliationDecision, ...]
    unavailable_reason: str | None = None


@dataclass(frozen=True)
class CashActivityReviewRow:
    row_id: str
    date: str | None
    description: str
    amount_minor: int | None
    financial_account: str | None
    status: str
    entry_key: str | None = None
    category_id: str | None = None
    purpose: CategoryPurpose | None = None
    allowed_purposes: tuple[CategoryPurpose, ...] = ()
    tracking_scope: str | None = None
    accounting_description: str | None = None
    source_description_known: bool = True
    date_provenance: Literal["observed", "derived", "assumed", "unknown"] | None = None


@dataclass(frozen=True)
class CardPurchaseReviewRow:
    row_id: str
    source_date: str | None
    posting_candidate: str | None
    date_provenance: Literal["observed", "derived", "assumed", "unknown"] | None
    effective_date: str | None
    description: str | None
    amount_minor: int | None
    financial_account: str | None
    status: str
    entry_key: str | None = None
    category_id: str | None = None
    purpose: CategoryPurpose | None = None
    allowed_purposes: tuple[CategoryPurpose, ...] = ()


@dataclass(frozen=True)
class TransferCandidate:
    outgoing: TransferMovement
    incoming: TransferMovement
    kind: Literal["asset transfer", "liability payment"]
    day_gap: int
    posting_allowed: bool


@dataclass(frozen=True)
class ReviewedTransferEvent:
    event_id: str
    pair: TransferCandidate | None
    entry_keys: tuple[str, ...]
    reason: str
    created_at: str
    version: str
    status: Literal["active", "cancelled", "replaced"]
    replacement_event_id: str | None
    action_reason: str | None
    settlement: TransferSettlement


@dataclass(frozen=True)
class TransferPairReview:
    revision_id: int
    pair: TransferCandidate
    decision: Literal["dismiss", "reopen"]
    reason: str
    created_at: str
    version: str
    context_current: bool


@dataclass(frozen=True)
class TransferReviewSnapshot:
    candidates: tuple[TransferCandidate, ...]
    events: tuple[ReviewedTransferEvent, ...]
    pair_reviews: tuple[TransferPairReview, ...]
    basis_sha256: str
    preferences: V2Preferences = V2Preferences()
    max_day_gap: int = 7
    profile_sha256: str = ""
    replacing_event_id: str | None = None
    require_pending_intents: bool = False


@dataclass(frozen=True)
class SettlementReviewSnapshot:
    movements: tuple[TransferMovement, ...]
    events: tuple[ReviewedTransferEvent, ...]
    categories: tuple[CategoryAccount, ...]
    basis_sha256: str
    accounts: tuple[FinancialAccount, ...]


@dataclass(frozen=True)
class SourceInterpretationAction:
    action_id: int
    row_id: str
    entry_key: str
    reversal_key: str
    kind: Literal["withdraw", "repeat_repair"]
    reason: str
    created_at: str
    version: str


@dataclass(frozen=True)
class PostedRepeatRepair:
    repair_id: int
    retained_row_id: str
    redundant_row_id: str
    retained_entry_key: str
    redundant_entry_key: str
    reversal_key: str
    review_revision_id: int
    reason: str
    created_at: str
    version: str


@dataclass(frozen=True)
class SourceInterpretationSnapshot:
    source_sha256: str
    kind: Literal["cash", "card", "register"]
    rows: tuple[CashActivityReviewRow | CardPurchaseReviewRow | RegisterActivityReviewRow, ...]
    categories: tuple[CategoryAccount, ...]
    entries: tuple[JournalEntry, ...]
    history: tuple[SourceInterpretationAction, ...]
    basis_sha256: str
    preferences: V2Preferences | None
    statement: bool
    overlapping_source_ids: tuple[str, ...]
    owners: tuple[SourceInterpretationOwner, ...] = ()
    pending_transfers: tuple[PendingTransferState, ...] = ()
    pending_transfer_history: tuple[PendingTransferReview, ...] = ()
    transfer_eligible_row_ids: tuple[str, ...] = ()
    zero_reviews: tuple = ()


@dataclass(frozen=True)
class SourceInterpretationOwner:
    row_id: str
    owner_kind: Literal["transfer", "settlement", "loan", "other", "resolution", "origination"]
    event_id: str
    label: str


@dataclass(frozen=True)
class ReviewedCategoryTotal:
    category_id: str
    name: str
    amount_minor: int


@dataclass(frozen=True)
class ReviewedCategorySummary:
    start: date
    end: date
    kind: Literal["expense", "income"]
    categories: tuple[ReviewedCategoryTotal, ...]
    total_minor: int
    activity_rows_without_full_allocation: int
    sources_with_incomplete_activity: int
    excluded_unreviewed_entries: int
    reviewed_entry_count: int | None = None
    unresolved_transfer_count: int = 0


@dataclass(frozen=True)
class MonthlyBudgetRow:
    category_id: str
    name: str
    target_minor: int | None
    target_effective_month: date | None
    reviewed_spending_minor: int
    remaining_minor: int | None


@dataclass(frozen=True)
class MonthlyBudgetSummary:
    month: date
    categories: tuple[MonthlyBudgetRow, ...]
    total_target_minor: int | None
    total_reviewed_spending_minor: int
    activity_rows_without_full_allocation: int
    sources_with_incomplete_activity: int
    excluded_unreviewed_expense_entries: int
    unresolved_transfer_count: int = 0


@dataclass(frozen=True)
class FinancialJournalMovement:
    account_id: str
    name: str
    kind: Literal["asset", "liability"]
    nonopening_change_minor: int
    opening_minor: int | None


@dataclass(frozen=True)
class FinancialJournalSummary:
    start: date
    end: date
    accounts: tuple[FinancialJournalMovement, ...]
    activity_rows_without_full_allocation: int
    sources_with_incomplete_activity: int
    excluded_unreviewed_financial_entries: int
    unresolved_transfer_count: int = 0


@dataclass(frozen=True)
class AccountPositionHistoryRow:
    posting_date: date
    entry_key: str
    event_id: str
    description: str
    origin: str
    debit_change_minor: int
    recorded_debit_minor: int
    position_debit_minor: int | None
    correction_role: (
        Literal["original", "reversal", "replacement", "superseded_replacement", "retired", "retirement_reversal"]
        | None
    )


@dataclass(frozen=True)
class AccountPosition:
    account_id: str
    name: str
    kind: Literal["asset", "liability"]
    currency: str
    recorded_debit_minor: int
    position_debit_minor: int | None
    opening_status: Literal["missing", "withdrawn", "stale", "future", "conflict", "valid"]
    opening_cutoff: date | None
    opening_minor: int | None
    latest_source_cutoff: date | None
    latest_activity_date: date | None
    pending_activity_rows: int
    excluded_unreviewed_entries: int
    live_reconciled_cutoff: date | None
    coverage_warnings: tuple[str, ...]
    history: tuple[AccountPositionHistoryRow, ...]
    latest_saved_reconciled_cutoff: date | None = None
    current_saved_reconciled_cutoff: date | None = None
    tracking_scope: str = "account_total"
    opening_origin: str | None = None
    latest_dated_value: ReviewedDatedValue | None = None
    lifecycle: AccountLifecycleDecision | None = None
    closure_residual_debit_minor: int | None = None
    closure_residual_unknown: bool = False
    closure_residual_date: date | None = None
    value_status: Literal["missing", "known", "conflict"] = "missing"
    conflicting_dated_values: tuple[ReviewedDatedValue, ...] = ()
    current_dated_values: tuple[ReviewedDatedValue, ...] = ()


@dataclass(frozen=True)
class AccountPositionsSummary:
    as_of: date
    currency: str
    accounts: tuple[AccountPosition, ...]
    unbound_activity_rows: int
    activity_rows_without_full_allocation: int
    sources_with_incomplete_activity: int
    transfer_clearing_debit_minor: int
    unresolved_transfer_count: int = 0
    unresolved_transfer_items: tuple = ()


@dataclass(frozen=True)
class JournalExportAccount:
    id: str
    name: str
    kind: str


@dataclass(frozen=True)
class JournalExportCorrection:
    original_key: str
    reversal_key: str
    replacement_key: str
    reason: str
    created_at: str


@dataclass(frozen=True)
class JournalExportRetirement:
    original_key: str
    reversal_key: str
    reason: str
    created_at: str


@dataclass(frozen=True)
class JournalExportTransferAction:
    event_id: str
    action: str
    replacement_event_id: str | None
    reason: str
    created_at: str


@dataclass(frozen=True)
class ReviewedJournalExport:
    start: date
    end: date
    entries: tuple[JournalEntry, ...]
    accounts: tuple[JournalExportAccount, ...]
    source_rows: tuple[tuple[str, str], ...]
    corrections: tuple[JournalExportCorrection, ...]
    activity_rows_without_full_allocation: int
    sources_with_incomplete_activity: int
    excluded_unreviewed_entries: int
    excluded_opening_entries: int
    retirements: tuple[JournalExportRetirement, ...] = ()
    transfer_actions: tuple[JournalExportTransferAction, ...] = ()
    source_actions: tuple[SourceInterpretationAction, ...] = ()
    repeat_repairs: tuple[PostedRepeatRepair, ...] = ()
    settlements: tuple[ReviewedTransferEvent, ...] = ()
    dated_values: tuple[ReviewedDatedValue, ...] = ()
    dated_value_withdrawals: tuple[DatedValueWithdrawal, ...] = ()
    loan_events: tuple[LoanEvent, ...] = ()
    loan_actions: tuple[LoanEventAction, ...] = ()
    loan_source_links: tuple[LoanSourceLink, ...] = ()
    resolution_items: tuple = ()
    resolution_links: tuple = ()
    origination_events: tuple = ()
    zero_reviews: tuple = ()
    tangible_asset_value_history: tuple = ()
    account_consolidations: tuple = ()


BANK_CASH_STATEMENT_PARSERS = frozenset(
    {
        "happen_savings_line_pilot",
        "lendingclub_savings_line_pilot",
        "pdf_lendingclublus_202506",
        "pdf_occubank_201409",
        "pdf_wfbankper_202105",
        "wells_business_table_pilot",
    }
)
CARD_STATEMENT_PARSERS = frozenset(
    {
        "chase_card_line_pilot",
        "pdf_citicc_201505",
        "pdf_citicc_202506",
        "pdf_citicc_202511",
        "pdf_occucc_201904",
        "pdf_usbankreicc_201405",
        "synchrony_amazon_store_card",
    }
)


def _cash_review_scopes(evidence: SourceEvidence) -> dict[str, bool]:
    if isinstance(evidence.payload, ActivityExportPayload):
        return {row.row_id: True for row in evidence.payload.rows}
    if isinstance(evidence.payload, StatementPayload) and evidence.parser_id in BANK_CASH_STATEMENT_PARSERS | {
        HSA_CASH_PARSER
    }:
        return {
            row.row_id: account.balance_scope == cash_tracking_scope(evidence.parser_id)
            for account in evidence.payload.accounts
            for row in account.rows
        }
    return {}


def _card_review_scopes(evidence: SourceEvidence) -> dict[str, bool]:
    if isinstance(evidence.payload, StatementPayload) and evidence.parser_id in CARD_STATEMENT_PARSERS:
        return {
            row.row_id: account.balance_scope == "account_total"
            for account in evidence.payload.accounts
            for row in account.rows
        }
    return {}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rows(evidence: SourceEvidence):
    payload = evidence.payload
    if isinstance(payload, StatementPayload):
        return tuple(row for account in payload.accounts for row in account.rows)
    return payload.rows


def _journal_payload(entry: JournalEntry) -> str:
    return json.dumps(entry.payload(), sort_keys=True, separators=(",", ":"))


def _decode_journal(payload: str) -> JournalEntry:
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
                Posting(
                    posting["account_id"],
                    posting["amount_minor"],
                    tuple(Allocation(**allocation) for allocation in posting["allocations"]),
                )
                for posting in data["postings"]
            ),
            origin=data["origin"],
            reviewed=data["reviewed"],
            reason=data["reason"],
        )
        if (
            any(
                type(value) is not str or not value
                for value in (entry.key, entry.event_id, entry.description, entry.origin)
            )
            or entry.origin not in {"imported", "manual", "opening", "reversal"}
            or type(entry.reviewed) is not bool
            or type(entry.reason) is not str
            or len(entry.postings) < 2
        ):
            raise ValueError
        for posting in entry.postings:
            if (
                type(posting.account_id) is not str
                or not posting.account_id
                or type(posting.amount_minor) is not int
                or not -(2**63) < posting.amount_minor < 2**63
                or posting.amount_minor == 0
                or any(
                    type(a.observation_id) is not str
                    or not a.observation_id
                    or type(a.amount_minor) is not int
                    or not -(2**63) < a.amount_minor < 2**63
                    or a.amount_minor == 0
                    for a in posting.allocations
                )
            ):
                raise ValueError
        if sum(posting.amount_minor for posting in entry.postings) != 0:
            raise ValueError
        return entry
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ProfileFormatError("journal_entry_invalid") from None


def _transfer_pair_payload(pair: TransferCandidate) -> str:
    return json.dumps(asdict(pair), sort_keys=True, separators=(",", ":"))


def _transfer_record_digest(*values) -> str:
    return _digest(json.dumps(values, sort_keys=True, separators=(",", ":")).encode())


def _transfer_pair_context(pair: TransferCandidate) -> str:
    return _transfer_record_digest(
        *(
            (m.row_id, m.source_sha256, m.account_id, m.account_kind, m.posting_date, m.date_provenance, m.amount_minor)
            for m in (pair.outgoing, pair.incoming)
        )
    )


def _decode_transfer_pair(payload: str) -> TransferCandidate:
    try:
        data = json.loads(payload)
        data["outgoing"] = TransferMovement(**data["outgoing"])
        data["incoming"] = TransferMovement(**data["incoming"])
        pair = TransferCandidate(**data)
        for movement in (pair.outgoing, pair.incoming):
            validate_movement(movement)
            if (
                any(
                    type(value) is not str or not value
                    for value in (
                        movement.row_id,
                        movement.source_sha256,
                        movement.account_id,
                        movement.account_name,
                        movement.posting_date,
                        movement.description,
                    )
                )
                or re.fullmatch(r"[0-9a-f]{64}", movement.source_sha256) is None
                or movement.account_kind not in {"asset", "liability"}
                or type(movement.amount_minor) is not int
                or movement.amount_minor == 0
                or movement.date_provenance not in {"observed", "derived", "assumed"}
                or type(movement.date_allowed) is not bool
                or (not movement.date_allowed and movement.date_provenance != "assumed")
            ):
                raise ValueError
            date.fromisoformat(movement.posting_date)
        gap = abs(
            (date.fromisoformat(pair.outgoing.posting_date) - date.fromisoformat(pair.incoming.posting_date)).days
        )
        if (
            pair.outgoing.account_kind != "asset"
            or pair.outgoing.amount_minor >= 0
            or pair.incoming.amount_minor != -pair.outgoing.amount_minor
            or pair.outgoing.account_id == pair.incoming.account_id
            or pair.outgoing.row_id == pair.incoming.row_id
            or pair.kind != ("liability payment" if pair.incoming.account_kind == "liability" else "asset transfer")
            or type(pair.day_gap) is not int
            or pair.day_gap != gap
            or gap > 31
            or type(pair.posting_allowed) is not bool
            or pair.posting_allowed != (pair.outgoing.date_allowed and pair.incoming.date_allowed)
        ):
            raise ValueError
        return pair
    except (TypeError, ValueError, KeyError, RecursionError):
        raise ProfileFormatError("transfer_history_integrity") from None


def _reconciliation_payload(check: StatementReconciliationCheck) -> str:
    payload = asdict(check)
    payload["period_start"] = check.period_start.isoformat() if check.period_start is not None else None
    payload["period_end"] = check.period_end.isoformat()
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


RECONCILIATION_WARNINGS = frozenset(
    {
        "confirmed_repeated_supporting_evidence",
        "cross_source_occurrence_review_pending",
        "source_capture_incomplete",
        "overlapping_bound_source_periods",
        "calendar_gap_before_source",
        "adjacent_printed_endpoints_differ",
    }
)


def _reconciliation_snapshot_digest(check_payload: str, journal_versions: str) -> str:
    """Detect accidental snapshot changes; this is not database authentication."""
    canonical = json.dumps(
        {"check": json.loads(check_payload), "journal_versions": json.loads(journal_versions)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return _digest(canonical.encode())


def _decode_reconciliation_check(payload: str) -> StatementReconciliationCheck:
    try:
        data = json.loads(payload)
        for field in ("account_id", "account_name", "source_sha256", "rule", "input_version"):
            if type(data[field]) is not str or not data[field]:
                raise ValueError
        if data["account_kind"] not in {"asset", "liability"}:
            raise ValueError
        legacy_scope = data["rule"] in {"v2-statement-reconciliation-3", "v2-statement-reconciliation-4"}
        for field in ("balance_scope", "tracking_scope"):
            if field not in data and legacy_scope:
                data[field] = "account_total"
            if data.get(field) not in TRACKING_SCOPES:
                raise ValueError
        if (
            data["rule"] in {"v2-statement-reconciliation-5", "v2-statement-reconciliation-6"}
            and data["balance_scope"] != data["tracking_scope"]
        ):
            raise ValueError
        for field in (
            "printed_opening_minor",
            "journal_opening_minor",
            "opening_difference_minor",
            "printed_closing_minor",
            "closing_difference_minor",
            "source_difference_minor",
        ):
            if data[field] is not None and type(data[field]) is not int:
                raise ValueError
        if type(data["journal_closing_minor"]) is not int:
            raise ValueError
        for field in ("posted_interpretations_reviewed", "reconciled"):
            if type(data[field]) is not bool:
                raise ValueError
        for field in ("exceptions", "coverage_warnings"):
            if type(data[field]) is not list or any(type(item) is not str for item in data[field]):
                raise ValueError
            data[field] = tuple(data[field])
        data["period_start"] = date.fromisoformat(data["period_start"]) if data["period_start"] is not None else None
        data["period_end"] = date.fromisoformat(data["period_end"])
        check = StatementReconciliationCheck(**data)
        if (
            not check.reconciled
            or not check.posted_interpretations_reviewed
            or check.exceptions
            or check.period_start is None
            or check.period_start >= check.period_end
            or check.printed_opening_minor is None
            or check.journal_opening_minor != check.printed_opening_minor
            or check.printed_closing_minor != check.journal_closing_minor
            or check.opening_difference_minor != 0
            or check.closing_difference_minor != 0
            or check.source_difference_minor != 0
            or not set(check.coverage_warnings) <= RECONCILIATION_WARNINGS
            or len(set(check.coverage_warnings)) != len(check.coverage_warnings)
            or re.fullmatch(r"[0-9a-f]{64}", check.source_sha256) is None
            or re.fullmatch(r"[0-9a-f]{64}", check.input_version) is None
        ):
            raise ValueError
        return check
    except (KeyError, TypeError, ValueError):
        raise ProfileFormatError("saved_reconciliation_integrity") from None


def _validate_institution_records(connection: sqlite3.Connection) -> tuple[Institution, ...]:
    try:
        institutions = merge_institutions(
            Institution(*row) for row in connection.execute("SELECT id,name FROM Institutions ORDER BY name,id")
        )
        current = {institution.id: institution for institution in institutions}
        if any(current.get(institution.id) != institution for institution in BUILTIN_INSTITUTIONS):
            raise ValueError("institution_identity_conflict")
    except (TypeError, ValueError):
        raise ProfileFormatError("institution_registry_integrity") from None
    return institutions


def _check_format(connection: sqlite3.Connection) -> None:
    try:
        marker = connection.execute("PRAGMA application_id").fetchone()[0]
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if marker != APPLICATION_ID or version != SCHEMA_VERSION:
            raise ProfileFormatError("unsupported_profile_format")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != TABLE_COLUMNS.keys():
            raise ProfileFormatError("profile_schema_missing")
        for table, columns in TABLE_COLUMNS.items():
            actual_columns = tuple(
                (row[1], row[2], row[3], row[5]) for row in connection.execute(f"PRAGMA table_info({table})")
            )
            if actual_columns != columns:
                raise ProfileFormatError("profile_schema_mismatch")
            actual_foreign_keys = tuple(
                (row[3], row[2], row[4]) for row in connection.execute(f"PRAGMA foreign_key_list({table})")
            )
            if actual_foreign_keys != FOREIGN_KEYS[table]:
                raise ProfileFormatError("profile_schema_mismatch")
        expected_triggers = {
            f"immutable_{table}_{action}" for table in IMMUTABLE_TABLES for action in ("update", "delete")
        }
        triggers = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        if triggers != expected_triggers:
            raise ProfileFormatError("profile_schema_mismatch")
        if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ProfileFormatError("profile_integrity")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ProfileFormatError("profile_integrity")
        _validate_institution_records(connection)
        consolidation.history(V2ProfileStore(connection, read_only=True))
        for kind, role, scope, product_type, institution, number in connection.execute(
            "SELECT kind,role,tracking_scope,product_type,institution_key,full_account_number FROM Accounts"
        ):
            try:
                if role != "financial" and product_type is not None:
                    raise ValueError
                validate_product_type(product_type, kind, scope)
                if product_type == "tangible_asset" and (institution is not None or number is not None):
                    raise ValueError
            except ValueError:
                raise ProfileFormatError("account_product_integrity") from None
    except sqlite3.DatabaseError:
        raise ProfileFormatError("profile_integrity") from None


class V2ProfileStore:
    """Open only a marked 2.0 profile; use as a context manager."""

    def __init__(self, connection: sqlite3.Connection, *, read_only: bool):
        self.connection = connection
        self.read_only = read_only
        self._transfer_mutating = False
        self._loan_mutating = False
        self._origination_mutating = False
        self._source_interpretation_mutating = False
        self._account_anchors_mutating = False
        self._transfer_verified_sources = None
        self._transfer_history_cache = None
        self._transfer_history_epoch = None
        self._source_read_evidence = None
        self._source_read_periods = None
        self._source_read_epoch = None
        self._source_read_cancelled = None
        self._source_read_retained_sources = None
        self._source_read_posting_overlap = None
        self._source_read_dated_values = None
        self._source_read_dated_inventory = None
        self._source_read_loan_history = None
        self._dated_inventory_pass_epoch = None
        self._deferred_dated_proofs = None

    @contextmanager
    def _atomic_write(self, savepoint: str):
        """Own a transaction or isolate this operation inside its caller's write."""
        self._require_writable()
        owns_transaction = not self.connection.in_transaction
        self.connection.execute("BEGIN IMMEDIATE" if owns_transaction else f"SAVEPOINT {savepoint}")
        try:
            yield
            self.connection.execute("COMMIT" if owns_transaction else f"RELEASE {savepoint}")
        except BaseException:
            if owns_transaction:
                self.connection.execute("ROLLBACK")
            else:
                self.connection.execute(f"ROLLBACK TO {savepoint}")
                self.connection.execute(f"RELEASE {savepoint}")
            raise

    @contextmanager
    def _verified_source_operation(self, cancelled=None, *, retained_sources=None):
        """Reuse requested imports and history only in an unwritten snapshot.

        The archive-wide overlap scan still streams every other import. Retaining
        its entire decoded archive would make a selected-document read consume
        archive-sized memory and increase Python collection work.
        """
        if self._source_read_evidence is not None:
            yield
            return
        if not self.connection.in_transaction:
            raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
        self._source_read_evidence = {}
        self._source_read_periods = {}
        self._source_read_epoch = self.connection.total_changes
        self._source_read_cancelled = cancelled
        self._source_read_retained_sources = retained_sources
        self._source_read_posting_overlap = None
        self._source_read_dated_values = None
        self._source_read_dated_inventory = None
        self._source_read_loan_history = None
        try:
            yield
        finally:
            self._source_read_evidence = None
            self._source_read_periods = None
            self._source_read_epoch = None
            self._source_read_cancelled = None
            self._source_read_retained_sources = None
            self._source_read_posting_overlap = None
            self._source_read_dated_values = None
            self._source_read_dated_inventory = None
            self._source_read_loan_history = None
            self._transfer_history_cache = None

    @contextmanager
    def _deferred_dated_proof_validation(self):
        """Validate value history against streamed sources without retaining PDFs.

        Only the new summary reads use this protocol. Metadata and bindings are
        validated immediately; every registered source proof must be validated
        within this unchanged read transaction before any result can escape.
        """
        if self._deferred_dated_proofs is not None or not self.connection.in_transaction:
            raise ProfileFormatError("statement_summary_read_context_invalid")
        state = (self.connection.total_changes, {}, set())
        self._deferred_dated_proofs = state
        try:
            yield
            if self.connection.total_changes != state[0] or state[1]:
                raise ProfileFormatError("account_dated_value_history_integrity")
        finally:
            self._deferred_dated_proofs = None

    def _validate_deferred_dated_source(self, source_id, evidence, digest):
        state = self._deferred_dated_proofs
        if state is None or self.connection.total_changes != state[0]:
            raise ProfileFormatError("statement_summary_read_context_invalid")
        for key, (account, proof) in state[1].pop(source_id, {}).items():
            try:
                self._validate_dated_source_proof_evidence(account, proof, evidence, digest)
            except (ProfileFormatError, TypeError, ValueError, RecursionError):
                raise ProfileFormatError("account_dated_value_history_integrity") from None
            state[2].add(key)

    def _finish_deferred_dated_proofs(self):
        state = self._deferred_dated_proofs
        if state[1]:
            self._prime_dated_source_inventory()
        while state[1]:
            source_id = next(iter(state[1]))
            saved = self.load_import(source_id, _retain_in_operation=False)
            digest = self.connection.execute(
                "SELECT sha256 FROM EvidenceSnapshots WHERE source_sha256=?", (source_id,)
            ).fetchone()[0]
            self._validate_deferred_dated_source(source_id, saved.evidence, digest)

    @contextmanager
    def _verified_transfer_operation(self, cancelled=None):
        """Reuse verified immutable evidence only within the owning transaction.

        Original bytes are streamed and discarded, not retained in the cache.
        Validated history may be reused only at the same SQLite write epoch.
        Source/binding indexes built during validation never cross that epoch.
        Transfer writes never alter the immutable tables verified by this pass.
        """
        if self._transfer_verified_sources is not None:
            yield
            return
        if not self.connection.in_transaction:
            raise ProfileFormatError("transfer_requires_committed_snapshot")
        evidence = {}
        for source_id, saved in self._iter_verified_imports():
            if cancelled is not None and cancelled():
                from parsetrail.core.v2_transfer_batch import TransferBatchCancelled

                raise TransferBatchCancelled("transfer_batch_cancelled")
            evidence[source_id] = (saved.evidence, saved.suffix)
        self._transfer_verified_sources = evidence
        self._transfer_history_epoch = self.connection.total_changes
        try:
            yield
        finally:
            self._transfer_verified_sources = None
            self._transfer_history_cache = None
            self._transfer_history_epoch = None

    @classmethod
    def create(cls, path: Path) -> V2ProfileStore:
        path = path.resolve()
        with path.open("xb"):
            pass
        connection = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executescript(f"""
                BEGIN IMMEDIATE;
                PRAGMA application_id={APPLICATION_ID};
                PRAGMA user_version={SCHEMA_VERSION};
                CREATE TABLE Sources (
                    sha256 TEXT PRIMARY KEY, suffix TEXT NOT NULL CHECK(suffix IN ('.csv','.pdf')),
                    size INTEGER NOT NULL, content BLOB NOT NULL
                );
                CREATE TABLE Definitions (
                    sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, content BLOB NOT NULL
                );
                CREATE TABLE EvidenceSnapshots (
                    source_sha256 TEXT PRIMARY KEY REFERENCES Sources(sha256),
                    definition_sha256 TEXT NOT NULL REFERENCES Definitions(sha256),
                    size INTEGER NOT NULL, sha256 TEXT NOT NULL, content BLOB NOT NULL
                );
                CREATE TABLE SourceObservations (
                    row_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    source_account TEXT,
                    source_account_form TEXT CHECK(source_account_form IN ('full','last_four','opaque')),
                    row_role TEXT NOT NULL CHECK(row_role IN ('activity','period_summary','header_charge')),
                    date_role TEXT NOT NULL CHECK(date_role IN ('posting_date','activity_date','statement_period_end')),
                    observed_date TEXT NOT NULL, amount_minor INTEGER NOT NULL,
                    CHECK((source_account IS NULL) = (source_account_form IS NULL))
                );
                CREATE TABLE Institutions (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL
                );
                CREATE TABLE Accounts (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('asset','liability','equity','income','expense')),
                    currency TEXT NOT NULL CHECK(currency='USD'),
                    role TEXT NOT NULL CHECK(role IN ('financial','category','internal')),
                    purpose TEXT NOT NULL CHECK(purpose IN ('normal','clearing','opening_equity','suspense')),
                    institution_key TEXT REFERENCES Institutions(id), full_account_number TEXT,
                    tracking_scope TEXT NOT NULL DEFAULT 'account_total' CHECK(tracking_scope IN ('account_total','principal_component','cash_component')),
                    product_type TEXT CHECK(product_type IN ('checking','savings','credit_card','loan','hsa','investment','cash','tangible_asset')),
                    CHECK(
                        (role='financial' AND kind IN ('asset','liability') AND purpose='normal')
                        OR (role='category' AND kind IN ('income','expense') AND purpose='normal'
                            AND institution_key IS NULL AND full_account_number IS NULL)
                        OR (role='internal' AND institution_key IS NULL AND full_account_number IS NULL)
                    )
                );
                CREATE TABLE CategoryBudgetRates (
                    category_id TEXT NOT NULL REFERENCES Accounts(id),
                    effective_month TEXT NOT NULL,
                    amount_minor INTEGER CHECK(amount_minor>=0),
                    PRIMARY KEY(category_id,effective_month)
                );
                CREATE TABLE FileAccountAssertions (
                    source_sha256 TEXT PRIMARY KEY REFERENCES Sources(sha256),
                    ledger_account_id TEXT NOT NULL REFERENCES Accounts(id)
                );
                CREATE TABLE RowAccountAssignments (
                    row_id TEXT PRIMARY KEY REFERENCES SourceObservations(row_id),
                    ledger_account_id TEXT NOT NULL REFERENCES Accounts(id)
                );
                CREATE TABLE SourceAccountBindings (
                    source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    source_identity TEXT NOT NULL,
                    source_identity_form TEXT NOT NULL CHECK(source_identity_form IN ('full','last_four','opaque')),
                    ledger_account_id TEXT NOT NULL REFERENCES Accounts(id),
                    PRIMARY KEY(source_sha256,source_identity,source_identity_form)
                );
                CREATE TABLE JournalEntries (
                    key TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE JournalAllocations (
                    entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
                    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    amount_minor INTEGER NOT NULL CHECK(amount_minor<>0),
                    PRIMARY KEY(entry_key,row_id)
                );
                CREATE TABLE LoanEvents (
                    event_id TEXT PRIMARY KEY, sequence INTEGER NOT NULL UNIQUE,
                    manifest TEXT NOT NULL, entry_versions TEXT NOT NULL,
                    reference TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL,
                    record_sha256 TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE LoanEventActions (
                    action_id INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES LoanEvents(event_id),
                    expected_version TEXT NOT NULL, replacement_event_id TEXT REFERENCES LoanEvents(event_id),
                    reason TEXT NOT NULL, request_basis TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE LoanSourceUses (
                    event_id TEXT NOT NULL REFERENCES LoanEvents(event_id),
                    entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
                    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id), amount_minor INTEGER NOT NULL,
                    PRIMARY KEY(event_id,row_id)
                );
                CREATE TABLE DerivedFinancialObservations (
                    observation_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES LoanEvents(event_id),
                    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id), account_id TEXT NOT NULL REFERENCES Accounts(id),
                    amount_minor INTEGER NOT NULL, effective_date TEXT NOT NULL
                );
                CREATE TABLE JournalDerivedAllocations (
                    entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
                    observation_id TEXT NOT NULL REFERENCES DerivedFinancialObservations(observation_id),
                    amount_minor INTEGER NOT NULL, PRIMARY KEY(entry_key,observation_id)
                );
                CREATE TABLE JournalCorrections (
                    original_key TEXT PRIMARY KEY REFERENCES JournalEntries(key),
                    reversal_key TEXT NOT NULL UNIQUE REFERENCES JournalEntries(key),
                    replacement_key TEXT NOT NULL UNIQUE REFERENCES JournalEntries(key),
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE JournalRetirements (
                    original_key TEXT PRIMARY KEY REFERENCES JournalEntries(key),
                    reversal_key TEXT NOT NULL UNIQUE REFERENCES JournalEntries(key),
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE StatementSourceReviews (
                    revision_id INTEGER PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES Accounts(id),
                    source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    opening_origin TEXT NOT NULL CHECK(opening_origin IN ('reported','unestablished')),
                    closing_origin TEXT NOT NULL CHECK(closing_origin IN ('reported','unestablished')),
                    timing_confirmed INTEGER NOT NULL CHECK(timing_confirmed IN (0,1)),
                    posting_dates TEXT NOT NULL CHECK(posting_dates IN ('reported','estimated','unverified')),
                    source_reference TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    source_identity TEXT NOT NULL,
                    source_identity_form TEXT NOT NULL CHECK(source_identity_form IN ('full','last_four','opaque'))
                );
                CREATE TABLE OpeningDecisions (
                    account_id TEXT PRIMARY KEY REFERENCES Accounts(id),
                    basis_sha256 TEXT NOT NULL,
                    amount_minor INTEGER,
                    cutoff_date TEXT,
                    entry_key TEXT REFERENCES JournalEntries(key),
                    decision_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    origin TEXT NOT NULL, state TEXT NOT NULL, tracking_scope TEXT NOT NULL,
                    reference TEXT NOT NULL, reason TEXT NOT NULL, request_basis TEXT NOT NULL
                );
                CREATE TABLE OpeningDecisionRevisions (
                    revision_id INTEGER PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES Accounts(id),
                    prior_version TEXT NOT NULL,
                    basis_sha256 TEXT NOT NULL, amount_minor INTEGER,
                    cutoff_date TEXT, entry_key TEXT REFERENCES JournalEntries(key),
                    reason TEXT NOT NULL,
                    decision_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    origin TEXT NOT NULL, state TEXT NOT NULL, tracking_scope TEXT NOT NULL,
                    reference TEXT NOT NULL, request_basis TEXT NOT NULL,
                    UNIQUE(account_id,prior_version)
                );
                CREATE TABLE AccountDatedValues (
                    value_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES Accounts(id),
                    value_date TEXT NOT NULL, amount_minor INTEGER NOT NULL, tracking_scope TEXT NOT NULL,
                    reference TEXT NOT NULL, reason TEXT NOT NULL,
                    corrects_value_id INTEGER UNIQUE REFERENCES AccountDatedValues(value_id),
                    request_basis TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    origin TEXT NOT NULL, source_proof TEXT,
                    allow_conflict INTEGER NOT NULL CHECK(allow_conflict IN (0,1))
                );
                CREATE TABLE DatedValueWithdrawals (
                    withdrawal_id INTEGER PRIMARY KEY, value_id INTEGER NOT NULL UNIQUE REFERENCES AccountDatedValues(value_id),
                    prior_version TEXT NOT NULL, request_basis TEXT NOT NULL, reason TEXT NOT NULL,
                    record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE AccountLifecycleDecisions (
                    revision_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES Accounts(id),
                    state TEXT NOT NULL, effective_date TEXT NOT NULL, reason TEXT NOT NULL, prior_version TEXT,
                    request_basis TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE SourceOverlapReviews (
                    revision_id INTEGER PRIMARY KEY,
                    left_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    right_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    decision TEXT NOT NULL CHECK(decision IN ('pending','distinct','repeat')),
                    retained_row_id TEXT REFERENCES SourceObservations(row_id),
                    basis_sha256 TEXT NOT NULL, reason TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    CHECK(left_row_id < right_row_id),
                    CHECK((decision='repeat' AND retained_row_id IS NOT NULL
                        AND retained_row_id IN (left_row_id,right_row_id))
                        OR (decision<>'repeat' AND retained_row_id IS NULL))
                );
                CREATE TABLE ReconciliationDecisions (
                    decision_id INTEGER PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES Accounts(id),
                    source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    cutoff_date TEXT NOT NULL, rule TEXT NOT NULL, input_version TEXT NOT NULL,
                    check_payload TEXT NOT NULL, journal_versions TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    UNIQUE(account_id,source_sha256,rule,input_version)
                );
                CREATE TABLE TransferEvents (
                    event_id TEXT PRIMARY KEY, sequence INTEGER NOT NULL UNIQUE,
                    outgoing_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    incoming_row_id TEXT REFERENCES SourceObservations(row_id),
                    pair_payload TEXT NOT NULL, entry_versions TEXT NOT NULL,
                    reason TEXT NOT NULL, request_basis TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE TransferEventActions (
                    event_id TEXT PRIMARY KEY REFERENCES TransferEvents(event_id),
                    action TEXT NOT NULL CHECK(action IN ('cancel','replace')),
                    replacement_event_id TEXT REFERENCES TransferEvents(event_id),
                    request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    CHECK((action='cancel' AND replacement_event_id IS NULL)
                        OR (action='replace' AND replacement_event_id IS NOT NULL))
                );
                CREATE TABLE TransferPairReviews (
                    revision_id INTEGER PRIMARY KEY,
                    outgoing_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    incoming_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    pair_payload TEXT NOT NULL, context_sha256 TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK(decision IN ('dismiss','reopen')),
                    request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE SourceInterpretationActions (
                    action_id INTEGER PRIMARY KEY,
                    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    entry_key TEXT NOT NULL UNIQUE REFERENCES JournalEntries(key),
                    reversal_key TEXT NOT NULL UNIQUE REFERENCES JournalEntries(key),
                    kind TEXT NOT NULL CHECK(kind IN ('withdraw','repeat_repair')),
                    request_basis TEXT NOT NULL, original_sha256 TEXT NOT NULL, inverse_sha256 TEXT NOT NULL,
                    reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE PostedRepeatRepairs (
                    repair_id INTEGER PRIMARY KEY,
                    retained_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    redundant_row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    retained_entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
                    redundant_entry_key TEXT NOT NULL REFERENCES JournalEntries(key),
                    action_id INTEGER NOT NULL UNIQUE REFERENCES SourceInterpretationActions(action_id),
                    review_revision_id INTEGER NOT NULL UNIQUE REFERENCES SourceOverlapReviews(revision_id),
                    request_basis TEXT NOT NULL, retained_sha256 TEXT NOT NULL, review_sha256 TEXT NOT NULL,
                    reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE BindingCorrections (
                    correction_id INTEGER PRIMARY KEY,
                    source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    target_payload TEXT NOT NULL, prior_payload TEXT NOT NULL, new_payload TEXT NOT NULL,
                    invalidations_payload TEXT NOT NULL, request_basis TEXT NOT NULL,
                    reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE TABLE PendingTransferReviews (
                    revision_id INTEGER PRIMARY KEY,
                    row_id TEXT NOT NULL REFERENCES SourceObservations(row_id),
                    source_sha256 TEXT NOT NULL REFERENCES Sources(sha256),
                    account_id TEXT NOT NULL REFERENCES Accounts(id),
                    movement_payload TEXT NOT NULL, context_sha256 TEXT NOT NULL,
                    prior_revision_id INTEGER REFERENCES PendingTransferReviews(revision_id),
                    action TEXT NOT NULL CHECK(action IN ('pending','withdrawn')),
                    request_basis TEXT NOT NULL, reason TEXT NOT NULL, record_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                COMMIT;
            """)
            connection.executescript("BEGIN IMMEDIATE;" + RESOLUTION_SQL + consolidation.SQL)
            connection.executemany(
                "INSERT INTO Institutions VALUES (?,?)", ((item.id, item.name) for item in BUILTIN_INSTITUTIONS)
            )
            connection.executemany(
                "INSERT INTO Accounts VALUES (?,?,?,'USD','category','normal',NULL,NULL,'account_total',NULL)",
                ((category.account_id, category.name, category.kind) for category in BUILTIN_CATEGORIES),
            )
            for table in IMMUTABLE_TABLES:
                for action in ("UPDATE", "DELETE"):
                    connection.execute(
                        f"CREATE TRIGGER immutable_{table}_{action.lower()} "
                        f"BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'immutable evidence'); END"
                    )
            _check_format(connection)
            connection.execute("COMMIT")
            return cls(connection, read_only=False)
        except BaseException:
            connection.close()
            path.unlink(missing_ok=True)
            raise

    @classmethod
    def open(cls, path: Path, *, read_only: bool = False) -> V2ProfileStore:
        path = path.resolve()
        from parsetrail.core.v2_profile_session import leased_store

        leased = leased_store(cls, path, read_only=read_only)
        if leased is not None:
            return leased
        if not path.is_file():
            raise ProfileFormatError("profile_missing")
        try:
            checked = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)
            try:
                checked.execute("PRAGMA query_only=ON")
                _check_format(checked)
            finally:
                checked.close()
            mode = "ro" if read_only else "rw"
            connection = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, isolation_level=None)
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                if read_only:
                    connection.execute("PRAGMA query_only=ON")
                _check_format(connection)
                return cls(connection, read_only=read_only)
            except BaseException:
                connection.close()
                raise
        except sqlite3.DatabaseError:
            raise ProfileFormatError("profile_integrity") from None

    @classmethod
    def snapshot_to(cls, source_path: Path, destination_path: Path) -> Path:
        """Publish a verified SQLite snapshot at a new path without overwriting files."""
        requested = destination_path.expanduser()
        if requested.is_symlink():
            raise ProfileFormatError("profile_destination_exists")
        destination = requested.resolve()
        if destination.exists():
            raise ProfileFormatError("profile_destination_exists")
        if not destination.parent.is_dir():
            raise ProfileFormatError("profile_destination_parent_missing")
        with cls.open(source_path, read_only=True) as source:
            descriptor, partial_name = tempfile.mkstemp(
                prefix=f".{destination.name}.", suffix=".partial", dir=destination.parent
            )
            os.close(descriptor)
            partial = Path(partial_name)
            try:
                target = sqlite3.connect(partial)
                try:
                    source.connection.backup(target)
                finally:
                    target.close()
                with cls.open(partial, read_only=True) as verified:
                    if verified.connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise ProfileFormatError("profile_snapshot_integrity")
                    for source_id in verified.source_ids():
                        verified.load_import(source_id)
                    verified._validate_journal_retirements()
                    for account in verified.financial_accounts():
                        verified.opening_decision_history(account.id)
                    verified._validate_transfer_history()
                    verified._validate_source_interpretation_history()
                    verified._read_binding_corrections()
                    from parsetrail.core.v2_pending_transfers import read_history

                    read_history(verified)
                    verified._validate_common_journal_read()
                    verified._source_overlap_index()
                    verified._reconciliation_history(None)
                try:
                    os.link(partial, destination)
                except FileExistsError:
                    raise ProfileFormatError("profile_destination_exists") from None
                return destination
            finally:
                partial.unlink(missing_ok=True)

    def __enter__(self) -> V2ProfileStore:
        return self

    def __exit__(self, *_args) -> None:
        lease = getattr(self, "_import_batch_lease", None)
        if lease is not None:
            lease.release()
        else:
            self.connection.close()

    @classmethod
    @contextmanager
    def import_batch_session(cls, path: Path):
        from parsetrail.core.v2_profile_session import import_batch_session

        with import_batch_session(cls, path):
            yield

    def _require_writable(self) -> None:
        if self.read_only:
            raise ProfileFormatError("profile_read_only")

    def institutions(self) -> tuple[Institution, ...]:
        """Read managed identities independently of installed document formats."""
        return _validate_institution_records(self.connection)

    def register_institution(self, institution: Institution) -> Institution:
        """Explicitly register one managed category; account writes never invent it.

        This operation also supports deliberately authored local institutions and
        isolated fixtures. Existing identity/name pairs cannot be overwritten.
        It participates in any caller-owned transaction without committing it.
        """
        self._require_writable()
        try:
            validate_institution(institution)
        except ValueError as exc:
            raise ProfileFormatError(str(exc)) from None
        owns_transaction = not self.connection.in_transaction
        if owns_transaction:
            self.connection.execute("BEGIN IMMEDIATE")
        try:
            try:
                merge_institutions(self.institutions(), (institution,))
            except ValueError as exc:
                raise ProfileFormatError(str(exc)) from None
            self.connection.execute(
                "INSERT INTO Institutions(id,name) VALUES (?,?) ON CONFLICT(id) DO NOTHING",
                (institution.id, institution.name),
            )
            if self.connection.execute("SELECT name FROM Institutions WHERE id=?", (institution.id,)).fetchone() != (
                institution.name,
            ):
                raise ProfileFormatError("institution_identity_conflict")
            if owns_transaction:
                self.connection.execute("COMMIT")
        except BaseException:
            if owns_transaction and self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise
        return institution

    def register_catalog_institutions(self, catalog) -> tuple[Institution, ...]:
        """Explicitly add authenticated catalog identities atomically, not on reads."""
        self._require_writable()
        try:
            institutions = catalog_institutions(catalog)
        except ValueError as exc:
            raise ProfileFormatError(str(exc)) from None
        owns_transaction = not self.connection.in_transaction
        if owns_transaction:
            self.connection.execute("BEGIN IMMEDIATE")
        self.connection.execute("SAVEPOINT register_catalog_institutions")
        savepoint_active = True
        try:
            for institution in institutions:
                self.register_institution(institution)
            self.connection.execute("RELEASE register_catalog_institutions")
            savepoint_active = False
            if owns_transaction:
                self.connection.execute("COMMIT")
        except BaseException:
            if savepoint_active:
                self.connection.execute("ROLLBACK TO register_catalog_institutions")
                self.connection.execute("RELEASE register_catalog_institutions")
            if owns_transaction and self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise
        return institutions

    def _require_registered_institution(self, institution_key: str | None) -> None:
        institutions = self.institutions()
        if institution_key is not None and not any(item.id == institution_key for item in institutions):
            raise ProfileFormatError("institution_not_registered")

    def add_financial_account(self, account: FinancialAccount, *, catalog=None) -> None:
        """Create one user-authored financial account before any source binding."""
        self._require_writable()
        if catalog is not None:
            owns_transaction = not self.connection.in_transaction
            if owns_transaction:
                self.connection.execute("BEGIN IMMEDIATE")
            self.connection.execute("SAVEPOINT add_financial_account")
            savepoint_active = True
            try:
                self.register_catalog_institutions(catalog)
                self.add_financial_account(account)
                self.connection.execute("RELEASE add_financial_account")
                savepoint_active = False
                if owns_transaction:
                    self.connection.execute("COMMIT")
            except BaseException:
                if savepoint_active:
                    self.connection.execute("ROLLBACK TO add_financial_account")
                    self.connection.execute("RELEASE add_financial_account")
                if owns_transaction and self.connection.in_transaction:
                    self.connection.execute("ROLLBACK")
                raise
            return
        self._validate_builtin_categories()
        name, institution_key, full_number = self._financial_account_values(account)
        self._require_registered_institution(institution_key)
        self.connection.execute(
            "INSERT INTO Accounts VALUES (?,?,?,'USD','financial','normal',?,?,?,?)",
            (
                account.id,
                name,
                account.kind,
                institution_key,
                full_number,
                account.tracking_scope,
                account.product_type,
            ),
        )

    @staticmethod
    def _financial_account_values(account: FinancialAccount) -> tuple[str, str | None, str | None]:
        if (
            not isinstance(account, FinancialAccount)
            or type(account.id) is not str
            or is_builtin_id_reserved(account.id)
            or account.id.startswith("internal:")
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_-]{0,79}", account.id) is None
            or type(account.name) is not str
            or not 0 < len(account.name.strip()) <= 200
            or account.kind not in {"asset", "liability"}
            or type(account.tracking_scope) is not str
            or account.tracking_scope not in TRACKING_SCOPES
            or (
                account.product_type == "tangible_asset"
                and (account.institution_key is not None or account.full_account_number is not None)
            )
            or (
                account.institution_key is not None
                and (
                    type(account.institution_key) is not str
                    or re.fullmatch(r"[a-z][a-z0-9_-]{2,79}", account.institution_key) is None
                )
            )
            or (
                account.full_account_number is not None
                and (
                    type(account.full_account_number) is not str
                    or not 0 < len(account.full_account_number.strip()) <= 80
                )
            )
        ):
            raise ProfileFormatError("invalid_financial_account")
        try:
            validate_product_type(account.product_type, account.kind, account.tracking_scope)
        except ValueError as exc:
            raise ProfileFormatError(str(exc)) from None
        return (
            account.name.strip(),
            account.institution_key,
            account.full_account_number.strip() if account.full_account_number is not None else None,
        )

    def update_financial_account(self, account: FinancialAccount, *, catalog=None) -> None:
        """Edit account identity labels while preserving its ledger class and ID."""
        self._require_writable()
        name, institution_key, full_number = self._financial_account_values(account)
        if self.connection.in_transaction:
            raise ProfileFormatError("account_anchor_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._require_active_account_identity(account.id)
            if len(self.account_members(account.id)) > 1:
                current = next(item for item in self.financial_accounts() if item.id == account.id)
                if (
                    account.kind,
                    account.institution_key,
                    account.tracking_scope,
                    account.product_type,
                    account.full_account_number,
                ) != (
                    current.kind,
                    current.institution_key,
                    current.tracking_scope,
                    current.product_type,
                    current.full_account_number,
                ):
                    raise ProfileFormatError("consolidated_account_identity_locked")
            lock = self.account_identity_lock(account.id)
            if lock is not None and (account.institution_key, account.product_type) != (
                lock.institution_key,
                lock.product_type,
            ):
                raise ProfileFormatError("financial_account_import_identity_locked")
            if catalog is not None:
                self.register_catalog_institutions(catalog)
            self._require_registered_institution(institution_key)
            current = self.connection.execute(
                "SELECT kind,tracking_scope,product_type FROM Accounts WHERE id=? AND role='financial'", (account.id,)
            ).fetchone()
            if current is None:
                raise ProfileFormatError("financial_account_missing")
            if current[0] != account.kind:
                raise ProfileFormatError("financial_account_kind_immutable")
            if current[1] != account.tracking_scope and self.financial_account_scope_locked(account.id):
                raise ProfileFormatError("financial_account_scope_locked")
            product_type = account.product_type if account.product_type is not None else current[2]
            if product_type == "tangible_asset" and (institution_key is not None or full_number is not None):
                raise ProfileFormatError("tangible_asset_has_no_bank_identity")
            if (product_type == "tangible_asset") != (current[2] == "tangible_asset"):
                assigned = self.connection.execute(
                    "SELECT 1 FROM SourceAccountBindings WHERE ledger_account_id=? UNION SELECT 1 FROM FileAccountAssertions WHERE ledger_account_id=? UNION SELECT 1 FROM RowAccountAssignments WHERE ledger_account_id=? LIMIT 1",
                    (account.id, account.id, account.id),
                ).fetchone()
                if assigned or self.financial_account_scope_locked(account.id):
                    raise ProfileFormatError("financial_account_product_history_locked")
            try:
                validate_product_type(product_type, account.kind, account.tracking_scope)
            except ValueError as exc:
                raise ProfileFormatError(str(exc)) from None
            self.connection.execute(
                "UPDATE Accounts SET name=?,institution_key=?,full_account_number=?,tracking_scope=?,product_type=? WHERE id=? AND role='financial'",
                (name, institution_key, full_number, account.tracking_scope, product_type, account.id),
            )
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def financial_accounts(self) -> tuple[FinancialAccount, ...]:
        self._validate_builtin_categories()
        return tuple(
            FinancialAccount(*row)
            for row in self.connection.execute(
                "SELECT id,name,kind,institution_key,full_account_number,tracking_scope,product_type FROM Accounts "
                "WHERE role='financial' ORDER BY name,id"
            )
        )

    def account_consolidation_history(self):
        return consolidation.history(self)

    def canonical_account_id(self, account_id):
        return consolidation.identity_map(self).get(account_id, account_id)

    def account_members(self, account_id):
        mapping = consolidation.identity_map(self)
        canonical = mapping.get(account_id, account_id)
        return tuple(sorted(identity for identity, target in mapping.items() if target == canonical))

    def active_financial_accounts(self):
        mapping = consolidation.identity_map(self)
        return tuple(account for account in self.financial_accounts() if mapping[account.id] == account.id)

    def effective_account_name(self, account_id):
        canonical = self.canonical_account_id(account_id)
        row = self.connection.execute("SELECT name FROM Accounts WHERE id=?", (canonical,)).fetchone()
        return row[0] if row else account_id

    def account_numbers(self, account_id):
        return consolidation.numbers(self, account_id)

    def account_source_identities(self, account_id):
        members = self.account_members(account_id)
        return tuple(
            sorted(
                {
                    (identity, form)
                    for identity, form, bound in self.connection.execute(
                        "SELECT source_identity,source_identity_form,ledger_account_id FROM SourceAccountBindings"
                    )
                    if bound in members
                }
            )
        )

    def effective_opening_account_id(self, account_id):
        return next(
            (
                identity
                for identity in self.account_members(account_id)
                if (decision := self.opening_decision(identity)) is not None and decision.state == "active"
            ),
            self.canonical_account_id(account_id),
        )

    def account_consolidation_snapshot(self, kept_account_id, absorbed_account_id):
        if self.connection.in_transaction:
            raise ProfileFormatError("account_consolidation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return consolidation.snapshot(self, kept_account_id, absorbed_account_id)
        finally:
            self.connection.execute("ROLLBACK")

    def consolidate_accounts(self, kept_account_id, absorbed_account_id, **kwargs):
        return consolidation.consolidate(self, kept_account_id, absorbed_account_id, **kwargs)

    def _require_active_account_identity(self, account_id):
        if self.canonical_account_id(account_id) != account_id:
            raise ProfileFormatError("account_consolidated_choose_continuing_account")

    def account_identity_lock(self, account_id):
        from parsetrail.core.v2_review_decisions import identity_locks

        return next((lock for lock in identity_locks(self) if lock.account_id == account_id), None)

    def create_tangible_asset(self, account, *, value_date, amount_minor, annual_rate_basis_points=None, reason):
        from parsetrail.core.v2_origination import create_asset

        return create_asset(
            self,
            account,
            value_date=value_date,
            amount_minor=amount_minor,
            annual_rate_basis_points=annual_rate_basis_points,
            reason=reason,
        )

    def origination_snapshot(self, source_sha256=None):
        from parsetrail.core.v2_origination import snapshot

        if self.connection.in_transaction:
            raise ProfileFormatError("origination_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return snapshot(self, source_sha256)
        finally:
            self.connection.execute("ROLLBACK")

    def loan_setup_snapshot(self, source_sha256=None):
        from parsetrail.core.v2_loan_setup import snapshot

        if self.connection.in_transaction:
            raise ProfileFormatError("loan_setup_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return snapshot(self, source_sha256)
        finally:
            self.connection.execute("ROLLBACK")

    def loan_setup_funding_snapshot(self):
        """Read funding candidates and complete saved history in one snapshot.

        Funding review needs origination history, without constructing the
        unrelated amount-financed rows and outgoing bank candidates.
        """
        from parsetrail.core.v2_loan_setup import snapshot
        from parsetrail.core.v2_origination import history

        if self.connection.in_transaction:
            raise ProfileFormatError("loan_setup_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return snapshot(self), history(self)
        finally:
            self.connection.execute("ROLLBACK")

    def loan_setup_tasks(self, source_sha256s=None):
        from parsetrail.core.v2_loan_setup_tasks import tasks

        if self.connection.in_transaction:
            raise ProfileFormatError("loan_setup_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return tasks(self, source_sha256s)
        finally:
            self.connection.execute("ROLLBACK")

    def preview_loan_setup_funding(self, setup_id, bank_row_id, *, expected_basis_sha256, reason):
        from parsetrail.core.v2_loan_setup import build_preview

        if self.connection.in_transaction:
            raise ProfileFormatError("loan_setup_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return build_preview(
                self, setup_id, bank_row_id, expected_basis_sha256=expected_basis_sha256, reason=reason
            )
        finally:
            self.connection.execute("ROLLBACK")

    def post_loan_setup_funding(self, preview):
        from parsetrail.core.v2_loan_setup import post

        return post(self, preview)

    def withdraw_loan_setup_funding(self, event_id, *, expected_version, reason):
        from parsetrail.core.v2_loan_setup import withdraw

        return withdraw(self, event_id, expected_version=expected_version, reason=reason)

    def preview_loan_origination(
        self,
        row_id,
        *,
        destination_account_id,
        acquisition_value_minor,
        acquisition_date,
        bank_downpayment_row_id=None,
        preferences,
        expected_basis_sha256,
        reason,
    ):
        from parsetrail.core.v2_origination import build_preview

        if self.connection.in_transaction:
            raise ProfileFormatError("origination_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return build_preview(
                self,
                row_id,
                destination_account_id=destination_account_id,
                acquisition_value_minor=acquisition_value_minor,
                acquisition_date=acquisition_date,
                bank_downpayment_row_id=bank_downpayment_row_id,
                preferences=preferences,
                expected_basis_sha256=expected_basis_sha256,
                reason=reason,
            )
        finally:
            self.connection.execute("ROLLBACK")

    def post_loan_origination(self, preview):
        from parsetrail.core.v2_origination import post

        return post(self, preview)

    def preview_loan_funding(
        self,
        row_id,
        *,
        destination_account_id=None,
        tangible_allocation_date=None,
        confirm_tangible_allocation=False,
        preferences,
        expected_basis_sha256,
        reason,
    ):
        from parsetrail.core.v2_origination import build_funding_preview

        if self.connection.in_transaction:
            raise ProfileFormatError("origination_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return build_funding_preview(
                self,
                row_id,
                destination_account_id=destination_account_id,
                tangible_allocation_date=tangible_allocation_date,
                confirm_tangible_allocation=confirm_tangible_allocation,
                preferences=preferences,
                expected_basis_sha256=expected_basis_sha256,
                reason=reason,
            )
        finally:
            self.connection.execute("ROLLBACK")

    def withdraw_loan_origination(self, event_id, *, expected_version, reason):
        from parsetrail.core.v2_origination import withdraw

        return withdraw(self, event_id, expected_version=expected_version, reason=reason)

    def set_tangible_asset_value(
        self, account_id, *, value_date, amount_minor, annual_rate_basis_points=None, reason, expected_basis_sha256=None
    ):
        from parsetrail.core.v2_origination import set_value

        return set_value(
            self,
            account_id,
            value_date=value_date,
            amount_minor=amount_minor,
            annual_rate_basis_points=annual_rate_basis_points,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
        )

    def tangible_asset_values(self, *, as_of=None):
        from parsetrail.core.v2_origination import values

        return values(self, as_of=as_of)

    def lock_pdf_import_account(self, account_id, source_sha256):
        from parsetrail.core.v2_review_decisions import lock_pdf_account

        return lock_pdf_account(self, account_id, source_sha256)

    def zero_amount_review_history(self, row_id=None):
        from parsetrail.core.v2_review_decisions import zero_history

        return zero_history(self, row_id)

    def review_zero_amount(
        self, row_id, category_id, purpose, *, reason, expected_basis_sha256, expected_revision_id=None
    ):
        from parsetrail.core.v2_review_decisions import write_zero

        return write_zero(
            self,
            row_id,
            category_id,
            purpose,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
            expected_revision_id=expected_revision_id,
        )

    def withdraw_zero_amount_review(self, row_id, *, reason, expected_basis_sha256, expected_revision_id):
        from parsetrail.core.v2_review_decisions import write_zero

        return write_zero(
            self,
            row_id,
            None,
            None,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
            expected_revision_id=expected_revision_id,
            action="withdrawn",
        )

    def financial_account_scope_locked(self, account_id: str) -> bool:
        """One policy for metadata editing and interpretation-history scope locks."""
        self._require_financial_account(account_id)
        if any(
            any(p.account_id == account_id for p in _decode_journal(payload).postings)
            for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries")
        ):
            return True
        for table in (
            "OpeningDecisions",
            "StatementSourceReviews",
            "AccountDatedValues",
            "AccountLifecycleDecisions",
            "PendingTransferReviews",
            "TangibleAssetValues",
            "ZeroAmountReviews",
        ):
            if self.connection.execute(f"SELECT 1 FROM {table} WHERE account_id=? LIMIT 1", (account_id,)).fetchone():
                return True
        if self.connection.execute(
            "SELECT 1 FROM LoanOriginationEvents WHERE destination_account_id=? LIMIT 1", (account_id,)
        ).fetchone():
            return True
        if any(
            account_id in record.prior_account_ids or account_id in record.new_account_ids
            for record in self._read_binding_corrections()
        ):
            return True
        reviewed_rows = {
            r
            for left, right in self.connection.execute("SELECT left_row_id,right_row_id FROM SourceOverlapReviews")
            for r in (left, right)
        }
        for source_id in self.source_ids():
            if any(
                b.row_id in reviewed_rows and b.ledger_account_id == account_id
                for b in self.account_bindings(source_id)
            ):
                return True
        for (payload,) in self.connection.execute("SELECT pair_payload FROM TransferPairReviews"):
            pair = _decode_transfer_pair(payload)
            if account_id in (pair.outgoing.account_id, pair.incoming.account_id):
                return True
        if any(p.account_id == account_id for e in self._read_loan_history()[0] for p in e.manifest.components):
            return True
        for event in self._read_transfer_history()[0]:
            destination = event.settlement.expected_destination
            if destination is not None and destination.account_id == account_id:
                return True
        return False

    def _require_financial_account(self, account_id: str) -> None:
        if (
            self.connection.execute("SELECT 1 FROM Accounts WHERE id=? AND role='financial'", (account_id,)).fetchone()
            is None
        ):
            raise ProfileFormatError("financial_account_missing")

    def _require_statement_account(self, account_id: str) -> None:
        self._require_financial_account(account_id)
        if self.connection.execute("SELECT product_type FROM Accounts WHERE id=?", (account_id,)).fetchone() == (
            "tangible_asset",
        ):
            raise ProfileFormatError("tangible_asset_cannot_bind_statement")

    def add_category_account(self, account_id: str, name: str, kind: Literal["expense", "income"]) -> None:
        """Create a fresh authored ledger category without source interpretation."""
        self._require_writable()
        self._validate_builtin_categories()
        if (
            type(account_id) is not str
            or is_builtin_id_reserved(account_id)
            or account_id.startswith("internal:")
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_-]{0,79}", account_id) is None
            or type(name) is not str
            or not 0 < len(name.strip()) <= 200
            or kind not in {"expense", "income"}
        ):
            raise ProfileFormatError("invalid_category_account")
        self.connection.execute(
            "INSERT INTO Accounts VALUES (?,?,?,'USD','category','normal',NULL,NULL,'account_total',NULL)",
            (account_id, name, kind),
        )

    def category_accounts(self) -> tuple[CategoryAccount, ...]:
        self._validate_builtin_categories()
        return tuple(
            CategoryAccount(*row)
            for row in self.connection.execute(
                "SELECT id,name,kind FROM Accounts WHERE role='category' ORDER BY name,id"
            )
        )

    def ensure_builtin_category(self, account_id: str) -> CategoryAccount:
        """Explicitly materialize a known fixed category; discovery never writes."""
        self._require_writable()
        category = builtin_category(account_id) if type(account_id) is str else None
        if category is None:
            raise ProfileFormatError("builtin_category_unknown")
        self._validate_builtin_categories()
        self.connection.execute(
            "INSERT INTO Accounts VALUES (?,?,?,'USD','category','normal',NULL,NULL,'account_total',NULL) "
            "ON CONFLICT(id) DO NOTHING",
            (category.account_id, category.name, category.kind),
        )
        return CategoryAccount(category.account_id, category.name, category.kind)

    def _validate_builtin_categories(self) -> None:
        present = set()
        for row in self.connection.execute("SELECT * FROM Accounts"):
            if type(row[0]) is not str:
                raise ProfileFormatError("account_identity_integrity")
            if not is_builtin_id_reserved(row[0]):
                continue
            category = builtin_category(row[0])
            if category is None or row != (
                category.account_id,
                category.name,
                category.kind,
                "USD",
                "category",
                "normal",
                None,
                None,
                "account_total",
                None,
            ):
                raise ProfileFormatError("builtin_category_integrity")
            present.add(row[0])
        if present != {category.account_id for category in BUILTIN_CATEGORIES}:
            raise ProfileFormatError("builtin_category_integrity")

    def rename_category_account(self, account_id: str, name: str) -> None:
        """Change only a category's display name; journal references use its ID."""
        self._require_writable()
        self._validate_builtin_categories()
        if type(account_id) is str and is_builtin_id_reserved(account_id):
            raise ProfileFormatError("builtin_category_immutable")
        if type(name) is not str or not 0 < len(name.strip()) <= 200:
            raise ProfileFormatError("invalid_category_name")
        cursor = self.connection.execute(
            "UPDATE Accounts SET name=? WHERE id=? AND role='category'", (name.strip(), account_id)
        )
        if cursor.rowcount != 1:
            raise ProfileFormatError("category_account_missing")

    @staticmethod
    def _budget_month(month: date) -> str:
        if type(month) is not date or month.day != 1:
            raise ProfileFormatError("budget_effective_month_invalid")
        return month.isoformat()[:7]

    def set_category_budget_rate(self, category_id: str, effective_month: date, amount_minor: int | None) -> None:
        """Set a monthly target from one month until the next authored change."""
        self._require_writable()
        self._validate_builtin_categories()
        month_key = self._budget_month(effective_month)
        if amount_minor is not None and (
            type(amount_minor) is not int or not 0 <= amount_minor < 9_000_000_000_000_000
        ):
            raise ProfileFormatError("budget_amount_invalid")
        if (
            self.connection.execute("SELECT 1 FROM Accounts WHERE id=? AND role='category'", (category_id,)).fetchone()
            is None
        ):
            raise ProfileFormatError("category_account_missing")
        self.connection.execute(
            "INSERT INTO CategoryBudgetRates(category_id,effective_month,amount_minor) VALUES (?,?,?) "
            "ON CONFLICT(category_id,effective_month) DO UPDATE SET amount_minor=excluded.amount_minor",
            (category_id, month_key, amount_minor),
        )

    def category_budget_history(self, category_id: str) -> tuple[CategoryBudgetRate, ...]:
        self._validate_builtin_categories()
        if (
            self.connection.execute("SELECT 1 FROM Accounts WHERE id=? AND role='category'", (category_id,)).fetchone()
            is None
        ):
            raise ProfileFormatError("category_account_missing")
        return tuple(
            CategoryBudgetRate(category_id, date.fromisoformat(month_key + "-01"), amount_minor)
            for month_key, amount_minor in self.connection.execute(
                "SELECT effective_month,amount_minor FROM CategoryBudgetRates "
                "WHERE category_id=? ORDER BY effective_month",
                (category_id,),
            )
        )

    def category_budget_targets(self, month: date) -> tuple[CategoryBudgetTarget, ...]:
        month_key = self._budget_month(month)
        active: dict[str, tuple[date, int | None]] = {}
        for category_id, effective_key, amount_minor in self.connection.execute(
            "SELECT category_id,effective_month,amount_minor FROM CategoryBudgetRates "
            "WHERE effective_month<=? ORDER BY category_id,effective_month",
            (month_key,),
        ):
            active[category_id] = (date.fromisoformat(effective_key + "-01"), amount_minor)
        return tuple(
            CategoryBudgetTarget(
                category.id,
                category.name,
                category.kind,
                active[category.id][0] if category.id in active else None,
                active[category.id][1] if category.id in active else None,
            )
            for category in self.category_accounts()
        )

    def _cash_category_source(self, row_id: str, *, _source_context=None):
        source_row = self.connection.execute(
            "SELECT source_sha256,row_role,date_role,observed_date,amount_minor FROM SourceObservations WHERE row_id=?",
            (row_id,),
        ).fetchone()
        if source_row is None:
            raise ProfileFormatError("source_observation_missing")
        if _source_context is None:
            evidence = self.load_import(source_row[0]).evidence
            scopes = _cash_review_scopes(evidence)
            bindings = {binding.row_id: binding.ledger_account_id for binding in self.account_bindings(source_row[0])}
            row = next((item for item in _rows(evidence) if item.row_id == row_id), None)
        else:
            evidence, rows, bindings, scopes, _card, _register = _source_context.source(self, source_row[0])
            row = rows.get(row_id)
        if not scopes.get(row_id, False):
            raise ProfileFormatError("cash_category_unsupported_source_scope")
        financial_id = bindings.get(row_id)
        if (
            row is None
            or row.row_role != "activity"
            or row.date_role != "posting_date"
            or row.date.iso is None
            or row.amount.minor is None
            or row.amount.minor == 0
            or row.amount.provenance != "observed"
            or row.components
            or cash_accounting_description(
                evidence.parser_id, cash_tracking_scope(evidence.parser_id), row.description.text
            )
            is None
            or financial_id is None
        ):
            raise ProfileFormatError("cash_category_requires_bound_posted_movement")
        if source_row[1:] != (row.row_role, row.date_role, row.date.iso, row.amount.minor):
            raise ProfileFormatError("source_observation_index_mismatch")
        financial = (
            self.connection.execute(
                "SELECT kind,role,tracking_scope FROM Accounts WHERE id=?", (financial_id,)
            ).fetchone()
            if _source_context is None
            else _source_context.financial_account(self, financial_id)
        )
        if financial != ("asset", "financial", cash_tracking_scope(evidence.parser_id)):
            raise ProfileFormatError("cash_category_requires_asset_account")
        return (
            row,
            financial_id,
            self._ledger_accounts() if _source_context is None else _source_context.ledger_accounts(self),
            cash_accounting_description(
                evidence.parser_id, cash_tracking_scope(evidence.parser_id), row.description.text
            ),
        )

    def _ledger_accounts(self) -> dict[str, LedgerAccount]:
        self._validate_builtin_categories()
        self._validate_transfer_clearing()
        account_rows = self.connection.execute("SELECT id,name,kind,currency,role,purpose FROM Accounts").fetchall()
        return {
            account_id: LedgerAccount(
                account_id,
                name,
                AccountKind(kind),
                currency,
                account_id if role == "financial" else None,
                purpose,
            )
            for account_id, name, kind, currency, role, purpose in account_rows
        }

    def _card_purchase_source(self, row_id: str, *, _register: bool = False, _source_context=None):
        source_row = self.connection.execute(
            "SELECT source_sha256,row_role,date_role,observed_date,amount_minor FROM SourceObservations WHERE row_id=?",
            (row_id,),
        ).fetchone()
        if source_row is None:
            raise ProfileFormatError("source_observation_missing")
        if _source_context is None:
            evidence = self.load_import(source_row[0]).evidence
            scopes = register_review_scopes(evidence) if _register else _card_review_scopes(evidence)
            row = next((item for item in _rows(evidence) if item.row_id == row_id), None)
            bindings = {binding.row_id: binding.ledger_account_id for binding in self.account_bindings(source_row[0])}
        else:
            evidence, rows, bindings, _cash, card_scopes, register_scopes = _source_context.source(self, source_row[0])
            scopes = register_scopes if _register else card_scopes
            row = rows.get(row_id)
        if not scopes.get(row_id, False):
            raise ProfileFormatError("card_purchase_unsupported_source_scope")
        financial_id = bindings.get(row_id)
        if (
            row is None
            or row.row_role != "activity"
            or row.amount.minor is None
            or row.amount.minor == 0
            or row.components
            or row.amount.provenance != "observed"
            or not row.description.text
            or financial_id is None
        ):
            raise ProfileFormatError("card_purchase_requires_bound_negative_movement")
        if source_row[1:] != (row.row_role, row.date_role, row.date.iso, row.amount.minor):
            raise ProfileFormatError("source_observation_index_mismatch")
        financial = (
            self.connection.execute(
                "SELECT kind,role,tracking_scope FROM Accounts WHERE id=?", (financial_id,)
            ).fetchone()
            if _source_context is None
            else _source_context.financial_account(self, financial_id)
        )
        if financial != ("liability", "financial", "account_total"):
            raise ProfileFormatError("card_purchase_requires_liability_account")
        candidate = register_posting_date(row) if _register else posting_date_candidate(row)
        if candidate is None:
            raise ProfileFormatError("card_purchase_posting_date_unavailable")
        return (
            row,
            financial_id,
            self._ledger_accounts() if _source_context is None else _source_context.ledger_accounts(self),
            candidate,
        )

    def _active_consumed(self, *, excluding: str | None = None) -> dict[str, int]:
        self._validate_journal_retirements()
        self._validate_transfer_history()
        self._validate_source_interpretation_history()
        self._validate_common_journal_read()
        query = (
            f"SELECT row_id,SUM(amount_minor) FROM JournalAllocations WHERE entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})"
        )
        parameters: tuple[str, ...] = ()
        if excluding is not None:
            query += " AND entry_key<>?"
            parameters = (excluding,)
        result = dict(self.connection.execute(query + " GROUP BY row_id", parameters))
        loan_query = (
            f"SELECT row_id,SUM(amount_minor) FROM LoanSourceUses WHERE entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})"
        )
        if excluding is not None:
            loan_query += " AND entry_key<>?"
        for row_id, amount in self.connection.execute(loan_query + " GROUP BY row_id", parameters):
            result[row_id] = result.get(row_id, 0) + amount
        origination_query = f"SELECT row_id,SUM(amount_minor) FROM LoanOriginationSourceUses WHERE entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})"
        if excluding is not None:
            origination_query += " AND entry_key<>?"
        for row_id, amount in self.connection.execute(origination_query + " GROUP BY row_id", parameters):
            result[row_id] = result.get(row_id, 0) + amount
        return result

    def _inactive_journal_keys(self) -> frozenset[str]:
        self._validate_journal_retirements()
        self._validate_transfer_history()
        self._validate_source_interpretation_history()
        self._validate_loan_history()
        return frozenset(key for (key,) in self.connection.execute(_INACTIVE_JOURNAL_SQL))

    def _validate_journal_retirements(self) -> None:
        """A persisted retirement is exactly its original's reviewed inverse."""
        rows = self.connection.execute("SELECT original_key,reversal_key,reason FROM JournalRetirements").fetchall()
        if not rows:
            return
        corrections = self.connection.execute(
            "SELECT original_key,reversal_key,replacement_key FROM JournalCorrections"
        ).fetchall()
        correction_inactive = {key for row in corrections for key in row[:2]}
        correction_keys = {key for row in corrections for key in row}
        original_keys = {row[0] for row in rows}
        inverse_keys = {row[1] for row in rows}
        if original_keys & inverse_keys or original_keys & correction_inactive or inverse_keys & correction_keys:
            raise ProfileFormatError("journal_retirement_integrity")
        for original_key, inverse_key, reason in rows:
            saved = dict(
                self.connection.execute(
                    "SELECT key,payload FROM JournalEntries WHERE key IN (?,?)", (original_key, inverse_key)
                )
            )
            try:
                original = _decode_journal(saved[original_key])
                inverse = _decode_journal(saved[inverse_key])
                if (
                    original.key != original_key
                    or inverse.key != inverse_key
                    or original.reviewed is not True
                    or inverse.reviewed is not True
                    or inverse.origin != "reversal"
                    or inverse.event_id != original.event_id
                    or inverse.posting_date != original.posting_date
                    or original.origin not in {"imported", "opening", "manual"}
                    or type(reason) is not str
                    or not 0 < len(reason.strip()) <= 500
                    or inverse.reason != reason
                    or self.connection.execute(
                        "SELECT 1 FROM JournalAllocations WHERE entry_key=? LIMIT 1", (inverse_key,)
                    ).fetchone()
                    is not None
                    or self.connection.execute(
                        "SELECT 1 FROM JournalDerivedAllocations WHERE entry_key=? LIMIT 1", (inverse_key,)
                    ).fetchone()
                    is not None
                    or self.connection.execute(
                        "SELECT 1 FROM LoanSourceUses WHERE entry_key=? LIMIT 1", (inverse_key,)
                    ).fetchone()
                    is not None
                    or len(original.postings) < 2
                    or len(original.postings) != len(inverse.postings)
                    or sum(posting.amount_minor for posting in original.postings) != 0
                    or any(
                        type(posting.amount_minor) is not int
                        or posting.amount_minor == 0
                        or type(reversal.amount_minor) is not int
                        or reversal.account_id != posting.account_id
                        or reversal.amount_minor != -posting.amount_minor
                        or reversal.allocations
                        for posting, reversal in zip(original.postings, inverse.postings, strict=True)
                    )
                ):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise ProfileFormatError("journal_retirement_integrity") from None

    def _opening_journal_keys(self) -> frozenset[str]:
        """Opening inverses retain opening scope in movement and export views."""
        self._validate_journal_retirements()
        self._validate_opening_decision_histories()
        openings = {
            key
            for key, payload in self.connection.execute("SELECT key,payload FROM JournalEntries")
            if _decode_journal(payload).origin == "opening"
        }
        openings.update(
            reversal
            for original, reversal in self.connection.execute(
                "SELECT original_key,reversal_key FROM JournalRetirements"
            )
            if original in openings
        )
        return frozenset(openings)

    def _active_journal_entries(self) -> tuple[JournalEntry, ...]:
        inactive = self._inactive_journal_keys()
        return tuple(
            _decode_journal(payload)
            for key, payload in self.connection.execute("SELECT key,payload FROM JournalEntries")
            if key not in inactive
        )

    def _require_unposted_rows(self, row_ids: tuple[str, ...]) -> None:
        from parsetrail.core.v2_pending_transfers import read_history
        from parsetrail.core.v2_review_decisions import zero_history

        zero_latest = {review.row_id: review for review in zero_history(self)}
        if any(row in zero_latest and zero_latest[row].action == "reviewed" for row in row_ids):
            raise ProfileFormatError("account_binding_has_zero_review")

        latest = {r.row_id: r for r in read_history(self)}
        if any(row in latest and latest[row].action == "pending" for row in row_ids):
            raise ProfileFormatError("account_binding_has_pending_transfer")
        for offset in range(0, len(row_ids), 500):
            batch = row_ids[offset : offset + 500]
            placeholders = ",".join("?" for _ in batch)
            if self.connection.execute(
                f"SELECT 1 FROM JournalAllocations WHERE row_id IN ({placeholders}) UNION SELECT 1 FROM LoanSourceUses WHERE row_id IN ({placeholders}) UNION SELECT 1 FROM LoanOriginationSourceUses WHERE row_id IN ({placeholders}) LIMIT 1",
                (*batch, *batch, *batch),
            ).fetchone():
                raise ProfileFormatError("account_binding_has_journal_history")
            if self.connection.execute(
                f"SELECT 1 FROM SourceOverlapReviews WHERE left_row_id IN ({placeholders}) "
                f"OR right_row_id IN ({placeholders}) LIMIT 1",
                (*batch, *batch),
            ).fetchone():
                raise ProfileFormatError("account_binding_has_overlap_review_history")
            if self.connection.execute(
                f"SELECT 1 FROM TransferPairReviews WHERE outgoing_row_id IN ({placeholders}) "
                f"OR incoming_row_id IN ({placeholders}) LIMIT 1",
                (*batch, *batch),
            ).fetchone():
                raise ProfileFormatError("account_binding_has_transfer_review_history")

    def _binding_opening_anchors(self, target: BindingCorrectionTarget, accounts) -> tuple[str, ...]:
        associated = set(accounts) - {None}
        associated.update(
            row[0]
            for row in self.connection.execute(
                "SELECT DISTINCT account_id FROM StatementSourceReviews WHERE source_sha256=?", (target.source_sha256,)
            )
        )
        return tuple(
            sorted(
                account
                for account in associated
                if (history := self.opening_decision_history(account))
                and history[0].origin == "source"
                and history[0].state == "active"
            )
        )

    def _require_ordinary_binding_change(self, target: BindingCorrectionTarget) -> None:
        _evidence, rows = self._binding_target_rows(target)
        if self._binding_loan_setup_anchor(target):
            raise ProfileFormatError("account_binding_source_backed_borrowing_anchor")
        self._require_unposted_rows(rows)
        for record in self._read_binding_corrections():
            if record.target.source_sha256 != target.source_sha256:
                continue
            _old_evidence, old_rows = self._binding_target_rows(record.target)
            if set(rows).intersection(old_rows) or record.target == target:
                raise ProfileFormatError("account_binding_has_correction_history")
        if self._binding_opening_anchors(target, self._binding_scope_accounts(target)):
            raise ProfileFormatError("account_binding_source_backed_opening_anchor")
        if self._binding_dated_value_anchors(target):
            raise ProfileFormatError("account_binding_source_backed_dated_value_anchor")

    def _binding_loan_setup_anchor(self, target: BindingCorrectionTarget) -> bool:
        if target.mode != "source":
            return False
        for (manifest,) in self.connection.execute(
            "SELECT e.manifest FROM LoanOriginationEvents e LEFT JOIN LoanOriginationActions a "
            "ON a.event_id=e.event_id WHERE e.source_sha256=? AND a.event_id IS NULL",
            (target.source_sha256,),
        ):
            data = json.loads(manifest)
            if data.get("mode") == "bank_funding" and data["proof"]["source_identity"] == target.source_identity:
                return True
        return False

    def _binding_dated_value_anchors(self, target: BindingCorrectionTarget) -> tuple[ReviewedDatedValue, ...]:
        return tuple(
            value
            for value in self._read_dated_values()
            if value.state == "active"
            and value.source_proof is not None
            and value.source_proof.source_sha256 == target.source_sha256
            and target.mode == "source"
            and (value.source_proof.source_identity, value.source_proof.source_identity_form)
            == (target.source_identity, target.source_identity_form)
        )

    def source_overlap_history_row_ids(self, source_sha256: str) -> frozenset[str]:
        """Rows whose binding is fixed by durable occurrence-review history."""
        self.load_import(source_sha256)
        return frozenset(
            row_id
            for (row_id,) in self.connection.execute(
                "SELECT o.row_id FROM SourceObservations o WHERE o.source_sha256=? AND EXISTS ("
                "SELECT 1 FROM SourceOverlapReviews r WHERE r.left_row_id=o.row_id OR r.right_row_id=o.row_id)",
                (source_sha256,),
            )
        )

    def _source_overlap_index(self, *, _source_consumer=None, _posting_only=False):
        """Build the full finite date-window index, retaining supporting rows."""
        scoped = (
            _posting_only
            and _source_consumer is None
            and self._source_read_evidence is not None
            and self.connection.in_transaction
            and self.connection.total_changes == self._source_read_epoch
            and not any(
                (
                    self._source_interpretation_mutating,
                    self._loan_mutating,
                    self._transfer_mutating,
                    self._origination_mutating,
                    self._account_anchors_mutating,
                )
            )
        )
        if scoped and self._source_read_posting_overlap is not None:
            return self._source_read_posting_overlap
        accounts = {account.id: account for account in self.financial_accounts()}
        consumed = self._active_consumed()
        proven_support = set()
        if not self._source_interpretation_mutating:
            _actions, repairs = self._read_source_interpretation_history()
            proven_support = {repair.redundant_row_id for repair in repairs}
            proven_support.update(
                p.row_id for e in self._read_loan_history()[0] if e.status != "active" for p in e.manifest.components
            )
        history = {
            row[0]
            for row in self.connection.execute(
                "SELECT row_id FROM JournalAllocations UNION SELECT row_id FROM LoanSourceUses"
            )
        }
        rows = {}
        for source_id, saved, effective_bindings in self._iter_verified_bound_imports():
            evidence = saved.evidence
            bindings = {binding.row_id: binding.ledger_account_id for binding in effective_bindings}
            if _source_consumer is not None:
                _source_consumer(source_id, evidence, effective_bindings)
            for row in _rows(evidence):
                account = accounts.get(bindings.get(row.row_id))
                if account is None or row.row_role != "activity" or not row.amount.minor:
                    continue
                item = SourceOverlapRow(
                    row.row_id,
                    source_id,
                    self.canonical_account_id(account.id),
                    self.effective_account_name(account.id),
                    row.date.iso,
                    row.date_role,
                    row.date.provenance,
                    row.amount.minor,
                    "" if _posting_only else row.description.text or "Description not printed",
                    ()
                    if _posting_only
                    else tuple(dict.fromkeys(fragment.location.model_dump_json() for fragment in row.fragments)),
                    consumed.get(row.row_id, 0),
                    row.row_id in history,
                    row.row_id in proven_support and not consumed.get(row.row_id, 0),
                )
                rows[item.row_id] = item
        reviews = {}
        for revision, left, right, decision, retained in self.connection.execute(
            "SELECT revision_id,left_row_id,right_row_id,decision,retained_row_id "
            "FROM SourceOverlapReviews ORDER BY revision_id"
        ):
            reviews[left, right] = (revision, decision, retained)
        aliases = {}
        for (left, right), (revision, decision, retained) in reviews.items():
            if decision == "repeat":
                raw_rows = {}
                for selected in (left, right):
                    source_id = self.connection.execute(
                        "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (selected,)
                    ).fetchone()[0]
                    raw_rows[selected] = next(
                        r for r in _rows(self.load_import(source_id).evidence) if r.row_id == selected
                    )
                if (
                    any(r.components for r in raw_rows.values())
                    and {tuple((p.role, p.amount.minor) for p in r.components) for r in raw_rows.values()}.__len__()
                    != 1
                ):
                    raise ProfileFormatError("source_overlap_component_conflict")
                excluded = right if retained == left else left
                if excluded in aliases or retained not in (left, right):
                    raise ProfileFormatError("source_overlap_history_integrity")
                aliases[excluded] = (retained, revision)
        groups = self._source_overlap_groups(rows, aliases)
        for root, members in groups.items():
            if any(member in aliases for member in (root,)) or any(member not in rows for member in members):
                raise ProfileFormatError("source_overlap_history_integrity")
            if not pairwise_source_group((rows[member] for member in members), legacy=True):
                raise ProfileFormatError("source_overlap_history_integrity")
            if any(review[1] == "distinct" and set(pair) <= set(members) for pair, review in reviews.items()):
                raise ProfileFormatError("source_overlap_history_integrity")
        for excluded in aliases:
            if rows[excluded].active_allocated_minor or (
                rows[excluded].has_journal_history
                and not rows[excluded].repeat_support_history_validated
                and not self._source_interpretation_mutating
            ):
                raise ProfileFormatError("source_overlap_history_integrity")
        try:
            index = NearbySourceIndex(rows.values())
        except ValueError:
            raise ProfileFormatError("source_overlap_history_integrity") from None
        result = rows, index, reviews, aliases
        if scoped and self.connection.total_changes == self._source_read_epoch:
            self._source_read_posting_overlap = result
        return result

    def _iter_verified_bound_imports(self):
        """Stream validated imports with prefetched explicit binding decisions."""
        self._read_binding_corrections()
        file_assignments = dict(
            self.connection.execute("SELECT source_sha256,ledger_account_id FROM FileAccountAssertions")
        )
        source_assignments = {}
        for source_id, identity, form, account_id in self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form,ledger_account_id FROM SourceAccountBindings"
        ):
            source_assignments.setdefault(source_id, {})[identity, form] = account_id
        row_assignments = {}
        for source_id, row_id, account_id in self.connection.execute(
            "SELECT o.source_sha256,a.row_id,a.ledger_account_id FROM RowAccountAssignments a "
            "JOIN SourceObservations o ON o.row_id=a.row_id"
        ):
            row_assignments.setdefault(source_id, {})[row_id] = account_id
        imports = (
            self._iter_verified_imports()
            if self._transfer_verified_sources is None
            else ((source_id, self.load_import(source_id)) for source_id in self._transfer_verified_sources)
        )
        for source_id, saved in imports:
            bindings = self._account_bindings_for_evidence(
                source_id,
                saved.evidence,
                _decisions=(
                    file_assignments.get(source_id),
                    row_assignments.get(source_id, {}),
                    source_assignments.get(source_id, {}),
                ),
            )
            yield source_id, saved, bindings

    @staticmethod
    def _source_overlap_groups(rows, aliases):
        groups = {row: {row} for row in rows if row not in aliases}
        for excluded, (root, _revision) in aliases.items():
            groups.setdefault(root, {root}).add(excluded)
        return groups

    def _source_overlap_basis(self) -> str:
        from parsetrail.core.v2_pending_transfers import read_history

        read_history(self)
        self._validate_account_metadata()
        self._read_binding_corrections()
        self._validate_loan_history()
        self._validate_journal_retirements()
        self._validate_transfer_history()
        self._validate_source_interpretation_history()
        digest = hashlib.sha256(OVERLAP_RULE.encode())
        for table in (
            "LoanEvents",
            "LoanEventActions",
            "LoanSourceUses",
            "DerivedFinancialObservations",
            "JournalDerivedAllocations",
            "EvidenceSnapshots",
            "SourceObservations",
            "Accounts",
            "SourceAccountBindings",
            "FileAccountAssertions",
            "RowAccountAssignments",
            "JournalEntries",
            "JournalAllocations",
            "JournalCorrections",
            "JournalRetirements",
            "OpeningDecisionRevisions",
            "OpeningDecisions",
            "AccountDatedValues",
            "DatedValueWithdrawals",
            "AccountLifecycleDecisions",
            "TransferEvents",
            "TransferEventActions",
            "TransferPairReviews",
            "SourceInterpretationActions",
            "PostedRepeatRepairs",
            "SourceOverlapReviews",
            "BindingCorrections",
            "PendingTransferReviews",
            "AccountConsolidations",
            *RESOLUTION_TABLES,
        ):
            digest.update(table.encode())
            columns = "source_sha256,definition_sha256,size,sha256" if table == "EvidenceSnapshots" else "*"
            # Order and hash the very same encoding. The former sort-key pass
            # serialized every observation a second time in growing archives.
            for encoded in sorted(
                json.dumps(row, separators=(",", ":"))
                for row in self.connection.execute(f"SELECT {columns} FROM {table}")
            ):
                digest.update(encoded.encode())
        return digest.hexdigest()

    @staticmethod
    def _source_overlap_candidate(left, right, reviews, aliases, basis):
        review = reviews.get((left.row_id, right.row_id))
        revision, decision, retained = review if review else (None, "pending", None)
        left_root = aliases.get(left.row_id, (left.row_id, None))[0]
        right_root = aliases.get(right.row_id, (right.row_id, None))[0]
        left_group = {left_root} | {row for row, (root, _revision) in aliases.items() if root == left_root}
        right_group = {right_root} | {row for row, (root, _revision) in aliases.items() if root == right_root}
        edges = tuple(
            sorted(
                tuple(sorted((row, root)))
                for row, (root, _revision) in aliases.items()
                if root in {left_root, right_root}
            )
        )
        if left_root == right_root:
            decision, retained = "repeat", left_root
            if review is None or review[1] != "repeat":
                revision = (aliases.get(left.row_id) or aliases[right.row_id])[1]
        elif decision != "distinct" and left.active_allocated_minor and right.active_allocated_minor:
            decision = "posted_conflict"
        return SourceOverlapCandidate(
            left,
            right,
            decision,
            retained,
            revision,
            basis,
            left_root,
            right_root,
            tuple(sorted(left_group)),
            tuple(sorted(right_group)),
            edges,
            nearby_source_pair(left, right),
            nearby_source_reason(left, right) or legacy_source_reason(left, right),
        )

    def source_overlap_pair(self, left_row_id: str, right_row_id: str) -> SourceOverlapCandidate:
        """Read an actual eligible pair, including saved root edges beyond list caps."""
        if type(left_row_id) is not str or type(right_row_id) is not str or left_row_id == right_row_id:
            raise ProfileFormatError("source_overlap_pair_unavailable")
        if self.connection.in_transaction:
            raise ProfileFormatError("source_overlap_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation(), self._verified_source_operation(retained_sources=frozenset()):
                rows, _index, reviews, aliases = self._source_overlap_index()
                left_id, right_id = sorted((left_row_id, right_row_id))
                left, right = rows.get(left_id), rows.get(right_id)
                if (
                    left is None
                    or right is None
                    or not (
                        nearby_source_pair(left, right)
                        or ((left_id, right_id) in reviews and legacy_source_pair(left, right))
                        or (
                            aliases.get(left_id, (left_id, None))[0] == aliases.get(right_id, (right_id, None))[0]
                            and legacy_source_pair(left, right)
                        )
                    )
                ):
                    raise ProfileFormatError("source_overlap_pair_unavailable")
                return self._source_overlap_candidate(left, right, reviews, aliases, self._source_overlap_basis())
        finally:
            self.connection.execute("ROLLBACK")

    def source_overlap_inventory(
        self, *, source_sha256: str | None = None, max_pairs: int = 2000
    ) -> SourceOverlapInventory:
        """Read a capped candidate inventory from one coherent committed snapshot."""
        if type(max_pairs) is not int or not 1 <= max_pairs <= 10_000:
            raise ProfileFormatError("source_overlap_limit_invalid")
        owns_snapshot = not self.connection.in_transaction
        if owns_snapshot:
            self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation(), self._verified_source_operation(retained_sources=frozenset()):
                from parsetrail.core.v2_transfer_batch import profile_identity

                if source_sha256 is not None:
                    self.load_import(source_sha256)
                rows, index, reviews, aliases = self._source_overlap_index()
                basis = self._source_overlap_basis()
                legacy_edges = tuple(
                    pair
                    for pair in sorted(reviews)
                    if all(row_id in rows for row_id in pair)
                    and (
                        source_sha256 is None
                        or source_sha256 in (rows[pair[0]].source_sha256, rows[pair[1]].source_sha256)
                    )
                    and not nearby_source_pair(rows[pair[0]], rows[pair[1]])
                    and legacy_source_pair(rows[pair[0]], rows[pair[1]])
                )
                candidates = []
                total = index.count_pairs(source_sha256=source_sha256) + len(legacy_edges)
                # Current unresolved discovery comes first. Saved wider reviews
                # remain visible as qualified history without widening blockers.
                for resolved in (False, True):
                    for left_id, right_id in index.pairs(source_sha256=source_sha256):
                        same_group = (
                            aliases.get(left_id, (left_id, None))[0] == aliases.get(right_id, (right_id, None))[0]
                        )
                        is_resolved = (
                            same_group or reviews.get((left_id, right_id), (None, "pending", None))[1] == "distinct"
                        )
                        if is_resolved == resolved:
                            candidates.append(
                                self._source_overlap_candidate(rows[left_id], rows[right_id], reviews, aliases, basis)
                            )
                        if len(candidates) == max_pairs:
                            break
                    if len(candidates) == max_pairs:
                        break
                for left_id, right_id in legacy_edges:
                    if len(candidates) == max_pairs:
                        break
                    candidates.append(
                        self._source_overlap_candidate(rows[left_id], rows[right_id], reviews, aliases, basis)
                    )
                return SourceOverlapInventory(
                    tuple(candidates), total > len(candidates), total, OVERLAP_RULE, basis, profile_identity(self)
                )
        finally:
            if owns_snapshot:
                self.connection.execute("ROLLBACK")

    def source_overlap_posting_blocks(self, row_ids: tuple[str, ...]) -> dict[str, str]:
        """Guard every nearby edge from every member of a retained group."""
        owns_snapshot = not self.connection.in_transaction
        if owns_snapshot:
            self.connection.execute("BEGIN")
        try:
            return self._source_overlap_posting_blocks(row_ids)
        finally:
            if owns_snapshot:
                self.connection.execute("ROLLBACK")

    def _source_overlap_posting_blocks(self, row_ids: tuple[str, ...], *, _verified_index=None) -> dict[str, str]:
        rows, index, reviews, aliases = (
            self._source_overlap_index(_posting_only=True) if _verified_index is None else _verified_index
        )
        groups = self._source_overlap_groups(rows, aliases)
        blocks = {}
        for row_id in row_ids:
            if row_id in aliases:
                blocks[row_id] = "Repeated supporting evidence; post the retained row"
                continue
            row = rows.get(row_id)
            if row is None:
                continue
            members = groups[row_id]
            if any(
                other_id not in members
                and reviews.get(tuple(sorted((member, other_id))), (None, "pending", None))[1] != "distinct"
                for member in members
                for other_id in index.iter_neighbors(member)
            ):
                blocks[row_id] = "Cross-source occurrence needs review"
        return blocks

    def _require_source_overlap_postable(self, row_ids: tuple[str, ...]) -> None:
        if self.source_overlap_posting_blocks(row_ids):
            raise ProfileFormatError("source_overlap_review_required")

    def record_source_overlap_review(
        self,
        left_row_id: str,
        right_row_id: str,
        *,
        decision: Literal["distinct", "repeat", "pending"],
        retained_row_id: str | None = None,
        reason: str,
        expected_basis_sha256: str,
    ) -> SourceOverlapCandidate:
        from parsetrail.core.v2_source_overlap_batch import record_one

        return record_one(
            self,
            left_row_id,
            right_row_id,
            decision=decision,
            retained_row_id=retained_row_id,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
        )

    def preview_source_overlap_batch(
        self, selections, *, reason, expected_basis_sha256, expected_profile_sha256, cancelled=None
    ):
        from parsetrail.core.v2_source_overlap_batch import preview

        return preview(
            self,
            selections,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
            expected_profile_sha256=expected_profile_sha256,
            cancelled=cancelled,
        )

    def post_source_overlap_batch(self, preview, *, cancelled=None):
        from parsetrail.core.v2_source_overlap_batch import post

        return post(self, preview, cancelled=cancelled)

    def _record_source_overlap_review(
        self,
        left_row_id: str,
        right_row_id: str,
        *,
        decision: Literal["distinct", "repeat", "pending"],
        retained_row_id: str | None = None,
        reason: str,
        expected_basis_sha256: str,
        _owns_transaction: bool = True,
        _repair_proof: bool = False,
    ) -> SourceOverlapCandidate:
        """Append an explicit occurrence decision without changing evidence or money."""
        self._require_writable()
        if (
            type(left_row_id) is not str
            or type(right_row_id) is not str
            or left_row_id == right_row_id
            or decision not in {"distinct", "repeat", "pending"}
            or type(reason) is not str
            or not 0 < len(reason.strip()) <= 500
            or (decision == "repeat" and retained_row_id not in (left_row_id, right_row_id))
            or (decision != "repeat" and retained_row_id is not None)
            or type(expected_basis_sha256) is not str
        ):
            raise ProfileFormatError("source_overlap_review_invalid")
        left_id, right_id = sorted((left_row_id, right_row_id))
        if _owns_transaction:
            self.connection.execute("BEGIN IMMEDIATE")
        try:
            if expected_basis_sha256 != self._source_overlap_basis():
                raise ProfileFormatError("source_overlap_changed_since_selection")
            rows, _buckets, reviews, aliases = self._source_overlap_index()
            left, right = rows.get(left_id), rows.get(right_id)
            if (
                left is None
                or right is None
                or not (
                    nearby_source_pair(left, right)
                    or ((left_id, right_id) in reviews and legacy_source_pair(left, right))
                )
            ):
                raise ProfileFormatError("source_overlap_pair_unavailable")
            old = reviews.get((left_id, right_id))
            left_root = aliases.get(left_id, (left_id, None))[0]
            right_root = aliases.get(right_id, (right_id, None))[0]
            direct_repeat = old is not None and old[1] == "repeat"
            if left_root == right_root:
                if not direct_repeat:
                    raise ProfileFormatError("source_overlap_clear_repeat_first")
            # Remove only this pair's old edge when checking a replacement decision.
            effective = dict(aliases)
            if old is not None and old[1] == "repeat":
                old_excluded = right_id if old[2] == left_id else left_id
                effective.pop(old_excluded, None)
            if (
                decision == "distinct"
                and effective.get(left_id, (left_id, None))[0] == effective.get(right_id, (right_id, None))[0]
            ):
                raise ProfileFormatError("source_overlap_clear_repeat_first")
            if decision == "repeat":
                raw_components = []
                for selected in (left_id, right_id):
                    source_id = self.connection.execute(
                        "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (selected,)
                    ).fetchone()[0]
                    row = next(r for r in _rows(self.load_import(source_id).evidence) if r.row_id == selected)
                    raw_components.append(tuple((p.role, p.amount.minor) for p in row.components))
                if raw_components[0] != raw_components[1]:
                    raise ProfileFormatError("source_overlap_component_conflict")
                excluded = right_id if retained_row_id == left_id else left_id
                proven = (
                    self._has_posted_repeat_proof(excluded)
                    or any(
                        e.status != "active" and any(p.row_id == excluded for p in e.manifest.components)
                        for e in self._read_loan_history()[0]
                    )
                    or (
                        _repair_proof
                        and self._source_interpretation_mutating
                        and self.connection.execute(
                            "SELECT 1 FROM SourceInterpretationActions WHERE row_id=? AND kind='repeat_repair'",
                            (excluded,),
                        ).fetchone()
                        is not None
                        and not self._active_consumed().get(excluded, 0)
                    )
                )
                if rows[excluded].has_journal_history and not proven:
                    raise ProfileFormatError("source_overlap_excluded_has_journal_history")
                if (
                    retained_row_id in effective
                    or excluded in effective
                    or any(retained == excluded for retained, _revision in effective.values())
                ):
                    raise ProfileFormatError("source_overlap_chain_or_conflict")
                group = {retained_row_id, excluded} | {
                    alias for alias, (retained, _revision) in effective.items() if retained == retained_row_id
                }
                sources = [rows[row_id].source_sha256 for row_id in group]
                if len(set(sources)) != len(sources):
                    raise ProfileFormatError("source_overlap_occurrence_multiplicity")
                if not pairwise_source_group((rows[row_id] for row_id in group), legacy=True):
                    raise ProfileFormatError("source_overlap_group_not_pairwise_eligible")
                if any(
                    pair != (left_id, right_id) and review[1] == "distinct" and set(pair) <= group
                    for pair, review in reviews.items()
                ):
                    raise ProfileFormatError("source_overlap_conflicts_with_distinct")
            prior_reason = (
                self.connection.execute(
                    "SELECT reason FROM SourceOverlapReviews WHERE revision_id=?", (old[0],)
                ).fetchone()
                if old is not None
                else None
            )
            if not (old is not None and old[1:] == (decision, retained_row_id) and prior_reason == (reason.strip(),)):
                self.connection.execute(
                    "INSERT INTO SourceOverlapReviews "
                    "(left_row_id,right_row_id,decision,retained_row_id,basis_sha256,reason) VALUES (?,?,?,?,?,?)",
                    (left_id, right_id, decision, retained_row_id, expected_basis_sha256, reason.strip()),
                )
            _rows_index, _buckets, reviews, aliases = self._source_overlap_index()
            result = self._source_overlap_candidate(left, right, reviews, aliases, self._source_overlap_basis())
            if _owns_transaction:
                self.connection.execute("COMMIT")
        except BaseException:
            if _owns_transaction:
                self.connection.execute("ROLLBACK")
            raise
        return result

    def _row_assignments(self, row_ids: tuple[str, ...]) -> dict[str, str]:
        assigned = {}
        for offset in range(0, len(row_ids), 500):
            batch = row_ids[offset : offset + 500]
            placeholders = ",".join("?" for _ in batch)
            assigned.update(
                self.connection.execute(
                    f"SELECT row_id,ledger_account_id FROM RowAccountAssignments WHERE row_id IN ({placeholders})",
                    batch,
                )
            )
        return assigned

    def _ordinary_category_entry(
        self, entry_key: str, *, active: bool = True, _cache: dict | None = None
    ) -> tuple[JournalEntry, str]:
        cache = {} if _cache is None else _cache
        if type(entry_key) is not str or not entry_key.startswith(("review:cash:", "review:card:", "review:register:")):
            raise ProfileFormatError("source_interpretation_unsupported")
        saved = (
            (cache["journal_payloads"][entry_key],)
            if "journal_payloads" in cache and entry_key in cache["journal_payloads"]
            else self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (entry_key,)).fetchone()
        )
        if saved is None:
            raise ProfileFormatError("source_interpretation_unsupported")
        entry = _decode_journal(saved[0])
        indexed = (
            cache["allocations"].get(entry_key, [])
            if "allocations" in cache
            else self.connection.execute(
                "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (entry_key,)
            ).fetchall()
        )
        if (
            entry.key != entry_key
            or entry.origin != "imported"
            or entry.reviewed is not True
            or len(entry.postings) != 2
            or len(indexed) != 1
            or type(indexed[0][0]) is not str
            or type(indexed[0][1]) is not int
            or indexed[0][1] == 0
            or entry.postings[0].allocations != (Allocation(*indexed[0]),)
            or entry.postings[0].amount_minor != indexed[0][1]
            or entry.postings[1].amount_minor != -indexed[0][1]
            or entry.postings[1].allocations
        ):
            raise ProfileFormatError("source_interpretation_unsupported")
        row_id, amount = indexed[0]
        source = (
            (cache["observation_sources"][row_id],)
            if "observation_sources" in cache and row_id in cache["observation_sources"]
            else self.connection.execute(
                "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (row_id,)
            ).fetchone()
        )
        if source is None:
            raise ProfileFormatError("source_interpretation_unsupported")
        evidence_by_source = cache.setdefault("evidence", {})
        if source[0] not in evidence_by_source:
            evidence_by_source[source[0]] = self.load_import(source[0]).evidence
            cache.setdefault("source_rows", {})[source[0]] = {
                row.row_id: row for row in _rows(evidence_by_source[source[0]])
            }
        evidence = evidence_by_source[source[0]]
        row = cache["source_rows"][source[0]][row_id]
        if "tracking_scopes" not in cache:
            cache["tracking_scopes"] = dict(self.connection.execute("SELECT id,tracking_scope FROM Accounts"))
        scopes = cache.setdefault("review_scopes", {})
        if source[0] not in scopes:
            scopes[source[0]] = (
                _cash_review_scopes(evidence),
                _card_review_scopes(evidence),
                register_review_scopes(evidence),
            )
        if "accounts" not in cache:
            cache["accounts"] = self._ledger_accounts()
            cache["roles"] = dict(self.connection.execute("SELECT id,role FROM Accounts"))
        accounts = cache["accounts"]
        financial = accounts.get(entry.postings[0].account_id)
        category = accounts.get(entry.postings[1].account_id)
        cash = entry_key.startswith("review:cash:")
        register = entry_key.startswith("review:register:")
        if (
            row.row_role != "activity"
            or row.components
            or row.amount.minor != amount
            or row.amount.provenance != "observed"
            or entry.description
            != (
                cash_accounting_description(
                    evidence.parser_id, cash_tracking_scope(evidence.parser_id), row.description.text
                )
                if cash
                else row.description.text
            )
            or entry.event_id != f"source:{row_id}"
            or financial is None
            or cache["tracking_scopes"].get(financial.id)
            != (cash_tracking_scope(evidence.parser_id) if cash else "account_total")
            or financial.source_account_id is None
            or category is None
            or category.source_account_id is not None
            or category.kind.value not in {"expense", "income"}
            or cache["roles"].get(category.id) != "category"
            or (
                cash
                and (
                    financial.kind != AccountKind.ASSET
                    or not scopes[source[0]][0].get(row_id, False)
                    or row.date_role != "posting_date"
                    or entry.posting_date.isoformat() != row.date.iso
                )
            )
            or (
                not cash
                and (
                    financial.kind != AccountKind.LIABILITY
                    or not scopes[source[0]][2 if register else 1].get(row_id, False)
                    or (register_posting_date(row) if register else posting_date_candidate(row)) is None
                    or (register and entry.posting_date.isoformat() != row.date.iso)
                )
            )
        ):
            raise ProfileFormatError("source_interpretation_unsupported")
        # Initial identities retain the explicitly reviewed financial purpose.
        # Corrections carry that purpose through their immutable original link.
        if not entry_key.startswith(
            ("review:cash:correction:", "review:card:correction:", "review:register:correction:")
        ):
            purpose = _category_purpose(amount, category.kind.value)
            base = f"review:{'cash' if cash else 'register' if register else 'card'}:{purpose}:{row_id}"
            if entry_key != base and re.fullmatch(re.escape(base) + r":repost:[1-9][0-9]*", entry_key) is None:
                raise ProfileFormatError("source_interpretation_unsupported")
        try:
            validate_entry(entry, accounts, {row_id: Observation(row_id, financial.id, amount, entry.posting_date)}, {})
        except LedgerError:
            raise ProfileFormatError("source_interpretation_unsupported") from None
        if active:
            if entry_key in self._inactive_journal_keys():
                raise ProfileFormatError("source_interpretation_not_active")
            bindings = {b.row_id: b.ledger_account_id for b in self.account_bindings(source[0])}
            usage = self._active_consumed()
            active_keys = self.connection.execute(
                f"SELECT entry_key FROM JournalAllocations WHERE row_id=? AND entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
                (row_id,),
            ).fetchall()
            if bindings.get(row_id) != financial.id or usage.get(row_id) != amount or active_keys != [(entry_key,)]:
                raise ProfileFormatError("source_interpretation_not_active")
        return entry, row_id

    def _read_source_interpretation_history(
        self,
    ) -> tuple[tuple[SourceInterpretationAction, ...], tuple[PostedRepeatRepair, ...]]:
        self._validate_journal_retirements()
        actions, action_details = [], {}
        for row in self.connection.execute(
            "SELECT action_id,row_id,entry_key,reversal_key,kind,request_basis,original_sha256,inverse_sha256,reason,record_sha256,created_at FROM SourceInterpretationActions ORDER BY action_id DESC"
        ):
            action_id, row_id, key, inverse, kind, basis, original_sha, inverse_sha, reason, checksum, created = row
            if (
                type(action_id) is not int
                or action_id <= 0
                or any(type(value) is not str or not value for value in row[1:])
                or kind not in {"withdraw", "repeat_repair"}
                or not 0 < len(reason.strip()) <= 500
                or any(
                    re.fullmatch(r"[0-9a-f]{64}", value) is None
                    for value in (basis, original_sha, inverse_sha, checksum)
                )
                or checksum != _transfer_record_digest(*row[:9])
            ):
                raise ProfileFormatError("source_interpretation_history_integrity")
            try:
                entry, actual_row = self._ordinary_category_entry(key, active=False)
                saved_inverse = self.connection.execute(
                    "SELECT payload FROM JournalEntries WHERE key=?", (inverse,)
                ).fetchone()
                retired = self.connection.execute(
                    "SELECT reversal_key,reason FROM JournalRetirements WHERE original_key=?", (key,)
                ).fetchone()
                if (
                    actual_row != row_id
                    or retired != (inverse, reason)
                    or saved_inverse is None
                    or original_sha != _digest(_journal_payload(entry).encode())
                    or inverse_sha != _digest(saved_inverse[0].encode())
                ):
                    raise ValueError
            except (ProfileFormatError, TypeError, ValueError):
                raise ProfileFormatError("source_interpretation_history_integrity") from None
            actions.append(SourceInterpretationAction(action_id, row_id, key, inverse, kind, reason, created, checksum))
            action_details[action_id] = row
        repairs, repair_actions = [], set()
        for row in self.connection.execute(
            "SELECT repair_id,retained_row_id,redundant_row_id,retained_entry_key,redundant_entry_key,action_id,review_revision_id,request_basis,retained_sha256,review_sha256,reason,record_sha256,created_at FROM PostedRepeatRepairs ORDER BY repair_id DESC"
        ):
            (
                repair_id,
                retained,
                redundant,
                retained_key,
                redundant_key,
                action_id,
                review_id,
                basis,
                retained_sha,
                review_sha,
                reason,
                checksum,
                created,
            ) = row
            if (
                any(type(row[index]) is not int or row[index] <= 0 for index in (0, 5, 6))
                or any(type(row[index]) is not str or not row[index] for index in (1, 2, 3, 4, 7, 8, 9, 10, 11, 12))
                or any(
                    re.fullmatch(r"[0-9a-f]{64}", value) is None
                    for value in (basis, retained_sha, review_sha, checksum)
                )
                or checksum != _transfer_record_digest(*row[:11])
            ):
                raise ProfileFormatError("source_interpretation_history_integrity")
            action = action_details.get(action_id)
            if (
                action is None
                or action[1] != redundant
                or action[2] != redundant_key
                or action[4] != "repeat_repair"
                or action[5] != basis
                or action[8] != reason
                or action_id in repair_actions
            ):
                raise ProfileFormatError("source_interpretation_history_integrity")
            try:
                retained_entry, retained_actual = self._ordinary_category_entry(retained_key, active=False)
                redundant_entry, redundant_actual = self._ordinary_category_entry(redundant_key, active=False)
                review = self.connection.execute(
                    "SELECT * FROM SourceOverlapReviews WHERE revision_id=?", (review_id,)
                ).fetchone()
                if (
                    retained_actual != retained
                    or redundant_actual != redundant
                    or retained == redundant
                    or retained_entry.postings[0].account_id != redundant_entry.postings[0].account_id
                    or retained_entry.postings[0].amount_minor != redundant_entry.postings[0].amount_minor
                    or retained_sha != _digest(_journal_payload(retained_entry).encode())
                    or review is None
                    or review[1:5] != (*sorted((retained, redundant)), "repeat", retained)
                    or review[6] != reason
                    or review_sha != _transfer_record_digest(*review)
                ):
                    raise ValueError
                if not legacy_source_pair(
                    self._historical_overlap_row(retained, retained_entry.postings[0].account_id),
                    self._historical_overlap_row(redundant, redundant_entry.postings[0].account_id),
                ):
                    raise ValueError
            except (ProfileFormatError, TypeError, ValueError):
                raise ProfileFormatError("source_interpretation_history_integrity") from None
            repairs.append(
                PostedRepeatRepair(
                    repair_id,
                    retained,
                    redundant,
                    retained_key,
                    redundant_key,
                    action[3],
                    review_id,
                    reason,
                    created,
                    checksum,
                )
            )
            repair_actions.add(action_id)
        if {a.action_id for a in actions if a.kind == "repeat_repair"} != repair_actions:
            raise ProfileFormatError("source_interpretation_history_integrity")
        return tuple(actions), tuple(repairs)

    def _validate_source_interpretation_history(self) -> None:
        if not self._source_interpretation_mutating:
            self._read_source_interpretation_history()

    def _historical_overlap_row(self, row_id: str, account_id: str) -> SourceOverlapRow:
        """Use immutable source dates and the recorded journal account, never today's binding."""
        source = self.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (row_id,)
        ).fetchone()
        if source is None:
            raise ProfileFormatError("source_interpretation_history_integrity")
        evidence = self.load_import(source[0]).evidence
        row = next((row for row in _rows(evidence) if row.row_id == row_id), None)
        if row is None or row.row_role != "activity":
            raise ProfileFormatError("source_interpretation_history_integrity")
        return SourceOverlapRow(
            row_id,
            source[0],
            account_id,
            account_id,
            row.date.iso,
            row.date_role,
            row.date.provenance,
            row.amount.minor,
            row.description.text or "",
            (),
            0,
            True,
        )

    def _validate_common_journal_read(self) -> None:
        """Validate recorded money without invoking report or active-read helpers.

        Historical effective card dates remain reviewed facts. Source decoding and
        row indexes are cached for this pass, never shared across profile versions.
        Pending manual entries receive structural checks without being classified.
        """
        self._validate_account_metadata()
        self._read_binding_corrections()
        self._validate_loan_history()
        payloads = dict(self.connection.execute("SELECT key,payload FROM JournalEntries"))
        if not self._loan_mutating and not self._origination_mutating:
            from parsetrail.core.v2_resolution import validate_history

            validate_history(self)
        from parsetrail.core.v2_review_decisions import zero_history

        zero_history(self)
        from parsetrail.core.v2_origination import history as origination_history

        if not self._origination_mutating:
            origination_history(self)
        active_usage = {}
        for table in ("JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"):
            for row_id, amount in self.connection.execute(
                f"SELECT row_id,SUM(amount_minor) FROM {table} WHERE entry_key NOT IN ({_INACTIVE_JOURNAL_SQL}) GROUP BY row_id"
            ):
                active_usage[row_id] = active_usage.get(row_id, 0) + amount
        for row_id, used in active_usage.items():
            observed = self.connection.execute(
                "SELECT amount_minor FROM SourceObservations WHERE row_id=?", (row_id,)
            ).fetchone()
            if observed is None or (
                used
                and (
                    type(observed[0]) is not int
                    or observed[0] == 0
                    or (used > 0) != (observed[0] > 0)
                    or abs(used) > abs(observed[0])
                )
            ):
                raise ProfileFormatError("financial_source_overallocated")
        if not payloads:
            return
        entries = {key: _decode_journal(payload) for key, payload in payloads.items()}
        accounts = self._ledger_accounts()
        if any(
            type(key) is not str
            or entry.key != key
            or any(posting.account_id not in accounts for posting in entry.postings)
            for key, entry in entries.items()
        ):
            raise ProfileFormatError("journal_entry_invalid")
        allocations = {}
        for key, row_id, amount in self.connection.execute(
            "SELECT entry_key,row_id,amount_minor FROM JournalAllocations"
        ):
            allocations.setdefault(key, []).append((row_id, amount))
        cache = {
            "journal_payloads": payloads,
            "accounts": accounts,
            "roles": dict(self.connection.execute("SELECT id,role FROM Accounts")),
            "allocations": allocations,
            "observation_sources": dict(self.connection.execute("SELECT row_id,source_sha256 FROM SourceObservations")),
        }
        inactive = frozenset(key for (key,) in self.connection.execute(_INACTIVE_JOURNAL_SQL))
        active_by_row = {}
        for key, rows in allocations.items():
            if key not in inactive:
                for row_id, _amount in rows:
                    active_by_row.setdefault(row_id, []).append(key)
        ordinary = {}
        bindings_by_source = {}
        try:
            for key, entry in entries.items():
                if not key.startswith(("review:cash:", "review:card:", "review:register:")):
                    continue
                ordinary[key] = self._ordinary_category_entry(key, active=False, _cache=cache)
                if key not in inactive:
                    row_id = ordinary[key][1]
                    source_id = cache["observation_sources"][row_id]
                    if source_id not in bindings_by_source:
                        bindings_by_source[source_id] = {
                            b.row_id: b.ledger_account_id for b in self.account_bindings(source_id)
                        }
                    if (
                        active_by_row.get(row_id) != [key]
                        or bindings_by_source[source_id].get(row_id) != entry.postings[0].account_id
                    ):
                        raise ValueError
            corrections = self.connection.execute(
                "SELECT original_key,reversal_key,replacement_key,reason FROM JournalCorrections"
            ).fetchall()
            links = {}
            inverse_keys = {row[1] for row in corrections}
            other_keys = {key for row in corrections for key in (row[0], row[2])}
            if inverse_keys & other_keys:
                raise ValueError
            for original_key, inverse_key, replacement_key, reason in corrections:
                if (
                    any(
                        type(value) is not str or not value
                        for value in (original_key, inverse_key, replacement_key, reason)
                    )
                    or not 0 < len(reason.strip()) <= 500
                    or original_key == replacement_key
                ):
                    raise ValueError
                original, original_row = ordinary[original_key]
                replacement, replacement_row = ordinary[replacement_key]
                inverse = entries[inverse_key]
                expected = JournalEntry(
                    key=inverse_key,
                    event_id=original.event_id,
                    posting_date=original.posting_date,
                    description="Reversal: " + original.description,
                    postings=tuple(Posting(p.account_id, -p.amount_minor) for p in original.postings),
                    origin="reversal",
                    reviewed=True,
                    reason=reason,
                )
                if (
                    inverse != expected
                    or allocations.get(inverse_key)
                    or original_row != replacement_row
                    or original.event_id != replacement.event_id
                    or original.postings[0].account_id != replacement.postings[0].account_id
                    or original.postings[0].amount_minor != replacement.postings[0].amount_minor
                    or accounts[original.postings[1].account_id].kind
                    != accounts[replacement.postings[1].account_id].kind
                    or replacement.reason != reason
                    or original.key.split(":")[1] != replacement.key.split(":")[1]
                ):
                    raise ValueError
                links[original_key] = replacement_key
            replacement_keys = set(links.values())
            if any(
                key.startswith(("review:cash:correction:", "review:card:correction:", "review:register:correction:"))
                and key not in replacement_keys
                for key in ordinary
            ):
                raise ValueError
            for key in links:
                seen = set()
                while key in links:
                    if key in seen:
                        raise ValueError
                    seen.add(key)
                    key = links[key]
        except (ProfileFormatError, KeyError, TypeError, ValueError):
            raise ProfileFormatError("ordinary_journal_integrity") from None

    def _has_posted_repeat_proof(self, row_id: str) -> bool:
        if self._active_consumed().get(row_id, 0):
            return False
        return (
            self.connection.execute(
                "SELECT 1 FROM PostedRepeatRepairs r JOIN SourceInterpretationActions a ON a.action_id=r.action_id WHERE r.redundant_row_id=? AND a.kind='repeat_repair' LIMIT 1",
                (row_id,),
            ).fetchone()
            is not None
        )

    def source_interpretation_snapshot(
        self,
        source_sha256: str,
        *,
        kind: Literal["cash", "card", "register"],
        preferences: V2Preferences | None = None,
        cancelled=None,
    ) -> SourceInterpretationSnapshot:
        if kind not in {"cash", "card", "register"} or (kind == "card" and type(preferences) is not V2Preferences):
            raise ProfileFormatError("source_interpretation_kind_invalid")
        if self.connection.in_transaction:
            raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_source_operation(cancelled):
                return self._source_interpretation_snapshot(
                    source_sha256, kind=kind, preferences=preferences, cancelled=cancelled
                )
        finally:
            self.connection.execute("ROLLBACK")

    def _source_interpretation_snapshot(self, source_sha256, *, kind, preferences=None, cancelled=None):
        """Project one source inside an already verified owning snapshot."""
        if cancelled is not None and cancelled():
            raise ProfileFormatError("source_interpretation_cancelled")
        actions, _repairs = self._read_source_interpretation_history()
        saved = self.load_import(source_sha256)
        rows = (
            self.cash_activity_review_rows(source_sha256)
            if kind == "cash"
            else self.register_activity_review_rows(source_sha256)
            if kind == "register"
            else self.card_purchase_review_rows(source_sha256, preferences=preferences)
        )
        from parsetrail.core.v2_review_decisions import zero_history, zero_source

        zero_latest = {review.row_id: review for review in zero_history(self)}
        qualified_rows = []
        for row in rows:
            if row.amount_minor == 0:
                try:
                    zero_source(self, row.row_id)
                except ProfileFormatError:
                    pass
                else:
                    decision = zero_latest.get(row.row_id)
                    active_zero = decision is not None and decision.action == "reviewed"
                    row = replace(
                        row,
                        status="Reviewed zero amount" if active_zero else "Ready for purpose review",
                        allowed_purposes=tuple(CATEGORY_PURPOSE_KINDS),
                        category_id=decision.category_id if active_zero else None,
                        purpose=decision.purpose if active_zero else None,
                    )
            qualified_rows.append(row)
        rows = tuple(qualified_rows)
        keys = tuple(dict.fromkeys(row.entry_key for row in rows if row.entry_key is not None))
        entries = tuple(self._ordinary_category_entry(key)[0] for key in keys)
        row_ids = {row.row_id for row in _rows(saved.evidence)}
        statement = isinstance(saved.evidence.payload, StatementPayload)
        owners = self._source_interpretation_owners(row_ids - {r.row_id for r in rows if r.entry_key})
        from parsetrail.core.v2_pending_transfers import read_history, states

        pending = states(self, source_sha256=source_sha256)
        # Reuse this source's already verified eligibility result. A
        # second archive-wide movement scan would reread unrelated
        # imports solely to populate a no-money editor choice.
        transfer_bindings = {b.row_id: b.ledger_account_id for b in self.account_bindings(source_sha256)}
        account_scopes = {a.id: a.tracking_scope for a in self.financial_accounts()}
        eligible_transfers = tuple(
            row.row_id
            for row in rows
            if (row.allowed_purposes or row.status == "Description needs review")
            and row.entry_key is None
            and row.amount_minor
            and account_scopes.get(transfer_bindings.get(row.row_id)) == "account_total"
        )
        return SourceInterpretationSnapshot(
            source_sha256,
            kind,
            rows,
            self.category_accounts(),
            entries,
            tuple(action for action in actions if action.row_id in row_ids),
            self._source_overlap_basis(),
            preferences,
            statement,
            self.overlapping_statement_sources(source_sha256) if statement else (),
            owners,
            pending,
            tuple(r for r in read_history(self) if r.source_sha256 == source_sha256),
            eligible_transfers,
            tuple(review for review in zero_latest.values() if review.source_sha256 == source_sha256),
        )

    def _source_interpretation_owners(self, row_ids: set[str]) -> tuple[SourceInterpretationOwner, ...]:
        """Link active consumed evidence to its verified whole-event workflow."""
        owners = {}
        from parsetrail.core.v2_origination import history as origination_history

        for event in origination_history(self):
            if event.status == "active":
                for row_id in {event.row_id, event.bank_downpayment_row_id} & row_ids:
                    owners[row_id] = SourceInterpretationOwner(
                        row_id, "origination", event.event_id, "Reviewed loan origination"
                    )
        from parsetrail.core.v2_resolution import validate_history

        resolution_items, resolution_links = validate_history(self)
        matched_ids = {
            identity
            for link in resolution_links
            if link.status == "active"
            for identity in (link.outgoing_id, link.incoming_id)
        }
        for item in resolution_items:
            if item.status != "withdrawn" and item.kind != "origination":
                for row_id in set(item.row_ids) & row_ids:
                    owners[row_id] = SourceInterpretationOwner(
                        row_id,
                        "resolution",
                        item.id,
                        "Posted transfer · matched" if item.id in matched_ids else "Posted transfer · awaiting match",
                    )
        for event in self._read_transfer_history()[0]:
            if event.status != "active":
                continue
            kind = "transfer" if event.pair is not None else "settlement"
            for row_id in set(event.settlement.row_ids) & row_ids:
                owners[row_id] = SourceInterpretationOwner(row_id, kind, event.event_id, "Reviewed " + kind)
        for event in self._read_loan_history()[0]:
            if event.status == "active":
                for row_id in set(event.manifest.row_ids) & row_ids:
                    if row_id not in owners:
                        owners[row_id] = SourceInterpretationOwner(
                            row_id, "loan", event.event_id, "Reviewed loan payment"
                        )
        for row_id, entries in self._active_reviewed_entries_for_rows(row_ids).items():
            if row_id not in owners:
                owners[row_id] = SourceInterpretationOwner(
                    row_id, "other", entries[0].event_id, "Reviewed in another activity workflow"
                )
        return tuple(owners[key] for key in sorted(owners))

    def _active_reviewed_entries_for_rows(self, row_ids: set[str]) -> dict[str, list[JournalEntry]]:
        active = {}
        ordered = sorted(row_ids)
        for offset in range(0, len(ordered), 500):
            selected = ordered[offset : offset + 500]
            placeholders = ",".join("?" for _ in selected)
            for row_id, payload in self.connection.execute(
                "SELECT a.row_id,e.payload FROM JournalAllocations a JOIN JournalEntries e ON e.key=a.entry_key "
                f"WHERE a.row_id IN ({placeholders}) AND a.entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
                selected,
            ):
                active.setdefault(row_id, []).append(_decode_journal(payload))
        return active

    def _append_source_interpretation_action(
        self, entry: JournalEntry, row_id: str, kind: str, basis: str, reason: str
    ) -> int:
        inverse = self._retire_journal_entry(entry, reason=reason)
        inverse_payload = self.connection.execute(
            "SELECT payload FROM JournalEntries WHERE key=?", (inverse,)
        ).fetchone()[0]
        action_id = self.connection.execute(
            "SELECT COALESCE(MAX(action_id),0)+1 FROM SourceInterpretationActions"
        ).fetchone()[0]
        fields = (
            action_id,
            row_id,
            entry.key,
            inverse,
            kind,
            basis,
            _digest(_journal_payload(entry).encode()),
            _digest(inverse_payload.encode()),
            reason,
        )
        self.connection.execute(
            "INSERT INTO SourceInterpretationActions(action_id,row_id,entry_key,reversal_key,kind,request_basis,original_sha256,inverse_sha256,reason,record_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (*fields, _transfer_record_digest(*fields)),
        )
        return action_id

    def withdraw_reviewed_interpretation(
        self, entry_key: str, *, expected_basis_sha256: str, reason: str
    ) -> SourceInterpretationAction:
        reason = self._transfer_write_start(reason)
        try:
            actions, _repairs = self._read_source_interpretation_history()
            prior = next((a for a in actions if a.entry_key == entry_key and a.kind == "withdraw"), None)
            if prior is not None:
                request = self.connection.execute(
                    "SELECT request_basis FROM SourceInterpretationActions WHERE action_id=?", (prior.action_id,)
                ).fetchone()[0]
                if request == expected_basis_sha256 and prior.reason == reason:
                    self.connection.execute("COMMIT")
                    return prior
                raise ProfileFormatError("source_interpretation_not_active")
            self._require_source_interpretation_basis(expected_basis_sha256, required=True)
            entry, row_id = self._ordinary_category_entry(entry_key)
            self._source_interpretation_mutating = True
            action_id = self._append_source_interpretation_action(
                entry, row_id, "withdraw", expected_basis_sha256, reason
            )
            self._source_interpretation_mutating = False
            result = next(a for a in self._read_source_interpretation_history()[0] if a.action_id == action_id)
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._source_interpretation_mutating = False

    def _require_source_interpretation_basis(self, expected: str | None, *, required: bool = False) -> None:
        if required and (type(expected) is not str or re.fullmatch(r"[0-9a-f]{64}", expected) is None):
            raise ProfileFormatError("source_interpretation_version_required")
        if expected is not None and expected != self._source_overlap_basis():
            raise ProfileFormatError("source_interpretation_changed_since_selection")

    def repair_posted_repeat(
        self, retained_row_id: str, redundant_row_id: str, *, expected_basis_sha256: str, reason: str
    ) -> PostedRepeatRepair:
        reason = self._transfer_write_start(reason)
        try:
            _actions, repairs = self._read_source_interpretation_history()
            previous = next(
                (r for r in repairs if r.retained_row_id == retained_row_id and r.redundant_row_id == redundant_row_id),
                None,
            )
            if previous is not None:
                request = self.connection.execute(
                    "SELECT request_basis FROM PostedRepeatRepairs WHERE repair_id=?", (previous.repair_id,)
                ).fetchone()[0]
                latest = self.connection.execute(
                    "SELECT revision_id,decision,retained_row_id FROM SourceOverlapReviews WHERE left_row_id=? AND right_row_id=? ORDER BY revision_id DESC LIMIT 1",
                    tuple(sorted((retained_row_id, redundant_row_id))),
                ).fetchone()
                if (
                    request == expected_basis_sha256
                    and previous.reason == reason
                    and latest == (previous.review_revision_id, "repeat", retained_row_id)
                    and not self._active_consumed().get(redundant_row_id, 0)
                ):
                    self.connection.execute("COMMIT")
                    return previous
            self._require_source_interpretation_basis(expected_basis_sha256, required=True)
            rows, _buckets, _reviews, _aliases = self._source_overlap_index()
            retained, redundant = rows.get(retained_row_id), rows.get(redundant_row_id)
            if (
                retained is None
                or redundant is None
                or not (
                    nearby_source_pair(retained, redundant)
                    or (
                        tuple(sorted((retained_row_id, redundant_row_id))) in _reviews
                        and legacy_source_pair(retained, redundant)
                    )
                )
                or retained.active_allocated_minor != retained.amount_minor
                or redundant.active_allocated_minor != redundant.amount_minor
            ):
                raise ProfileFormatError("posted_repeat_requires_two_posted_occurrences")

            def active_entry(row_id):
                keys = self.connection.execute(
                    f"SELECT entry_key FROM JournalAllocations WHERE row_id=? AND entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
                    (row_id,),
                ).fetchall()
                if len(keys) != 1:
                    raise ProfileFormatError("source_interpretation_unsupported")
                return self._ordinary_category_entry(keys[0][0])[0]

            retained_entry, redundant_entry = active_entry(retained_row_id), active_entry(redundant_row_id)
            self._source_interpretation_mutating = True
            action_id = self._append_source_interpretation_action(
                redundant_entry, redundant_row_id, "repeat_repair", expected_basis_sha256, reason
            )
            result = self._record_source_overlap_review(
                retained_row_id,
                redundant_row_id,
                decision="repeat",
                retained_row_id=retained_row_id,
                expected_basis_sha256=self._source_overlap_basis(),
                reason=reason,
                _owns_transaction=False,
                _repair_proof=True,
            )
            review = self.connection.execute(
                "SELECT * FROM SourceOverlapReviews WHERE revision_id=?", (result.revision_id,)
            ).fetchone()
            repair_id = self.connection.execute(
                "SELECT COALESCE(MAX(repair_id),0)+1 FROM PostedRepeatRepairs"
            ).fetchone()[0]
            fields = (
                repair_id,
                retained_row_id,
                redundant_row_id,
                retained_entry.key,
                redundant_entry.key,
                action_id,
                result.revision_id,
                expected_basis_sha256,
                _digest(_journal_payload(retained_entry).encode()),
                _transfer_record_digest(*review),
                reason,
            )
            self.connection.execute(
                "INSERT INTO PostedRepeatRepairs(repair_id,retained_row_id,redundant_row_id,retained_entry_key,redundant_entry_key,action_id,review_revision_id,request_basis,retained_sha256,review_sha256,reason,record_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (*fields, _transfer_record_digest(*fields)),
            )
            self._source_interpretation_mutating = False
            saved = self._read_source_interpretation_history()[1][0]
            self.connection.execute("COMMIT")
            return saved
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._source_interpretation_mutating = False

    def cash_activity_review_rows(
        self, source_sha256: str, *, _bindings=None, _overlap_blocks=None
    ) -> tuple[CashActivityReviewRow, ...]:
        """Describe source rows for explicit asset cash expense or income review."""
        saved = self.load_import(source_sha256)
        scopes = _cash_review_scopes(saved.evidence)
        bindings = (
            _bindings
            if _bindings is not None
            else {binding.row_id: binding.ledger_account_id for binding in self.account_bindings(source_sha256)}
        )
        accounts = {
            account_id: (name, kind, role)
            for account_id, name, kind, role in self.connection.execute("SELECT id,name,kind,role FROM Accounts")
        }
        tracking_scopes = dict(self.connection.execute("SELECT id,tracking_scope FROM Accounts"))
        active = self._active_reviewed_entries(source_sha256)
        overlap_blocks = (
            _overlap_blocks
            if _overlap_blocks is not None
            else self.source_overlap_posting_blocks(tuple(row.row_id for row in _rows(saved.evidence)))
        )
        result = []
        for row in _rows(saved.evidence):
            account_id = bindings.get(row.row_id)
            financial = accounts.get(account_id) if account_id is not None else None
            account_name = financial[0] if financial is not None else None
            entries = active.get(row.row_id, [])
            entry_key = None
            category_id = None
            purpose = None
            allowed_purposes = ()
            accounting_description = cash_accounting_description(
                saved.evidence.parser_id, cash_tracking_scope(saved.evidence.parser_id), row.description.text
            )
            if entries:
                status = "Already posted to the ledger"
                if len(entries) == 1:
                    entry = entries[0]
                    if (
                        entry.origin == "imported"
                        and entry.reviewed
                        and len(entry.postings) == 2
                        and entry.postings[0].account_id == account_id
                        and entry.postings[0].allocations == (Allocation(row.row_id, row.amount.minor),)
                        and accounts.get(entry.postings[1].account_id, (None, None, None))[1:]
                        in {("expense", "category"), ("income", "category")}
                    ):
                        entry_key = entry.key
                        category_id = entry.postings[1].account_id
                        purpose = _category_purpose(row.amount.minor, accounts[category_id][1])
                        allowed_purposes = (purpose,)
                        status = "Posted: " + accounts[category_id][0]
            elif row.row_id in overlap_blocks:
                status = overlap_blocks[row.row_id]
            elif not scopes.get(row.row_id, False):
                status = "Outside supported asset cash statement scope"
            elif row.row_role != "activity" or row.amount.minor is None or row.amount.minor == 0 or row.components:
                status = "Outside cash activity scope"
            elif row.amount.provenance != "observed":
                status = "Source amount not observed"
            elif row.date_role != "posting_date" or row.date.iso is None:
                status = "Posting date needs review"
            elif account_id is None:
                status = "Assign a financial account first"
            elif tracking_scopes.get(account_id) != cash_tracking_scope(saved.evidence.parser_id):
                status = "Tracking scope needs a supported source interpretation"
            elif financial is None or financial[1:] != ("asset", "financial"):
                status = "Requires a bound asset account"
            elif accounting_description is None:
                status = "Description needs review"
            else:
                status = "Ready for purpose review"
                allowed_purposes = _category_purposes(row.amount.minor)
            result.append(
                CashActivityReviewRow(
                    row.row_id,
                    row.date.iso,
                    row.description.text,
                    row.amount.minor,
                    account_name,
                    status,
                    entry_key,
                    category_id,
                    purpose,
                    allowed_purposes,
                    tracking_scopes.get(account_id),
                    accounting_description,
                    bool(row.description.text),
                    row.date.provenance,
                )
            )
        return tuple(result)

    def _active_reviewed_entries(self, source_sha256: str) -> dict[str, list[JournalEntry]]:
        self._validate_journal_retirements()
        active: dict[str, list[JournalEntry]] = {}
        for row_id, payload in self.connection.execute(
            "SELECT a.row_id,e.payload FROM JournalAllocations a JOIN JournalEntries e ON e.key=a.entry_key "
            "JOIN SourceObservations o ON o.row_id=a.row_id "
            f"WHERE o.source_sha256=? AND a.entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
            (source_sha256,),
        ):
            active.setdefault(row_id, []).append(_decode_journal(payload))
        return active

    def card_purchase_review_rows(
        self, source_sha256: str, *, preferences: V2Preferences, _bindings=None, _overlap_blocks=None
    ) -> tuple[CardPurchaseReviewRow, ...]:
        return self._liability_category_review_rows(
            source_sha256, preferences=preferences, _bindings=_bindings, _overlap_blocks=_overlap_blocks
        )

    def register_activity_review_rows(
        self, source_sha256: str, *, _bindings=None, _overlap_blocks=None
    ) -> tuple[RegisterActivityReviewRow, ...]:
        return self._liability_category_review_rows(
            source_sha256,
            preferences=V2Preferences(),
            _register=True,
            _bindings=_bindings,
            _overlap_blocks=_overlap_blocks,
        )

    def _liability_category_review_rows(
        self,
        source_sha256: str,
        *,
        preferences: V2Preferences,
        _register: bool = False,
        _bindings=None,
        _overlap_blocks=None,
    ) -> tuple[CardPurchaseReviewRow | RegisterActivityReviewRow, ...]:
        """List card source rows without interpreting positive movements as income."""
        if type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
            raise ProfileFormatError("card_purchase_preferences_invalid")
        saved = self.load_import(source_sha256)
        scopes = register_review_scopes(saved.evidence) if _register else _card_review_scopes(saved.evidence)
        bindings = (
            _bindings
            if _bindings is not None
            else {binding.row_id: binding.ledger_account_id for binding in self.account_bindings(source_sha256)}
        )
        accounts = {
            account_id: (name, kind, role)
            for account_id, name, kind, role in self.connection.execute("SELECT id,name,kind,role FROM Accounts")
        }
        tracking_scopes = dict(self.connection.execute("SELECT id,tracking_scope FROM Accounts"))
        active = self._active_reviewed_entries(source_sha256)
        overlap_blocks = (
            _overlap_blocks
            if _overlap_blocks is not None
            else self.source_overlap_posting_blocks(tuple(row.row_id for row in _rows(saved.evidence)))
        )
        result = []
        for row in _rows(saved.evidence):
            account_id = bindings.get(row.row_id)
            financial = accounts.get(account_id) if account_id is not None else None
            candidate = register_posting_date(row) if _register else posting_date_candidate(row)
            entries = active.get(row.row_id, ())
            entry_key = None
            category_id = None
            effective_date = None
            purpose = None
            allowed_purposes = ()
            if entries:
                status = "Already posted to the ledger"
                if len(entries) == 1:
                    entry = entries[0]
                    if (
                        scopes.get(row.row_id, False)
                        and entry.key.startswith("review:register:" if _register else "review:card:")
                        and entry.origin == "imported"
                        and entry.reviewed
                        and len(entry.postings) == 2
                        and entry.postings[0].account_id == account_id
                        and entry.postings[0].allocations == (Allocation(row.row_id, row.amount.minor),)
                        and accounts.get(entry.postings[1].account_id, (None, None, None))[1:]
                        in {("expense", "category"), ("income", "category")}
                    ):
                        entry_key = entry.key
                        category_id = entry.postings[1].account_id
                        purpose = _category_purpose(row.amount.minor, accounts[category_id][1])
                        allowed_purposes = (purpose,)
                        effective_date = entry.posting_date.isoformat()
                        status = "Posted: " + accounts[category_id][0]
            elif row.row_id in overlap_blocks:
                status = overlap_blocks[row.row_id]
            elif not scopes.get(row.row_id, False):
                status = (
                    "Outside supported liability register scope"
                    if _register
                    else "Outside supported card statement scope"
                )
            elif row.row_role != "activity" or row.components:
                status = "Header or summary charge needs separate review"
            elif row.amount.minor is None or row.amount.minor == 0:
                status = "Amount unavailable or zero"
            elif row.amount.provenance != "observed":
                status = "Source amount not observed"
            elif candidate is None:
                status = "Posting date unavailable"
            elif account_id is None:
                status = "Assign a financial account first"
            elif tracking_scopes.get(account_id) != "account_total":
                status = "Tracking scope needs a supported source interpretation"
            elif financial is None or financial[1:] != ("liability", "financial"):
                status = (
                    "Requires a bound account-total liability register"
                    if _register
                    else "Requires a bound card liability account"
                )
            elif not row.description.text:
                status = "Description needs review"
            elif not _register and permitted_posting_date(row, preferences) is None:
                status = "Enable assumed dates or enter a corrected date"
                allowed_purposes = _category_purposes(row.amount.minor)
            else:
                status = "Ready for purpose review"
                allowed_purposes = _category_purposes(row.amount.minor)
            source_date = row.transaction_date or row.date
            result.append(
                (RegisterActivityReviewRow if _register else CardPurchaseReviewRow)(
                    row.row_id,
                    source_date.iso,
                    candidate.iso if candidate is not None else None,
                    candidate.provenance if candidate is not None else None,
                    effective_date,
                    row.description.text,
                    row.amount.minor,
                    financial[0] if financial is not None else None,
                    status,
                    entry_key,
                    category_id,
                    purpose,
                    allowed_purposes,
                    **(
                        {
                            "transaction_date": date.fromisoformat(row.transaction_date.iso)
                            if row.transaction_date is not None and row.transaction_date.iso is not None
                            else None,
                            "transaction_date_provenance": row.transaction_date.provenance
                            if row.transaction_date is not None
                            else None,
                            "financial_account_id": account_id,
                            "financial_account_kind": financial[1] if financial else None,
                            "tracking_scope": tracking_scopes.get(account_id),
                        }
                        if _register
                        else {}
                    ),
                )
            )
        return tuple(result)

    def pending_transfer_snapshot(self, source_sha256: str | None = None):
        from parsetrail.core.v2_pending_transfers import PendingTransferSnapshot, read_history, states

        if self.connection.in_transaction:
            raise ProfileFormatError("pending_transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_source_operation():
                return PendingTransferSnapshot(
                    states(self, source_sha256=source_sha256),
                    tuple(r for r in read_history(self) if source_sha256 is None or r.source_sha256 == source_sha256),
                    self._source_overlap_basis(),
                )
        finally:
            self.connection.execute("ROLLBACK")

    def set_pending_transfer(
        self, row_id: str, *, expected_basis_sha256: str, expected_revision_id: int | None = None, reason: str
    ):
        return self._write_pending_transfer(
            row_id,
            expected_basis_sha256=expected_basis_sha256,
            expected_revision_id=expected_revision_id,
            reason=reason,
            action="pending",
        )

    def withdraw_pending_transfer(
        self, row_id: str, *, expected_basis_sha256: str, expected_revision_id: int, reason: str
    ):
        return self._write_pending_transfer(
            row_id,
            expected_basis_sha256=expected_basis_sha256,
            expected_revision_id=expected_revision_id,
            reason=reason,
            action="withdrawn",
        )

    def _write_pending_transfer(self, row_id, *, expected_basis_sha256, expected_revision_id, reason, action):
        from parsetrail.core.v2_pending_transfers import draft, insert_draft, read_history

        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("pending_transfer_reason_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("pending_transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            with self._verified_source_operation():
                history = read_history(self)
                latest = next((r for r in reversed(history) if r.row_id == row_id), None)
                if (
                    latest is not None
                    and latest.action == action
                    and latest.request_basis == expected_basis_sha256
                    and latest.prior_revision_id == expected_revision_id
                    and latest.reason == reason.strip()
                ):
                    self.connection.execute("COMMIT")
                    return latest
                self._require_source_interpretation_basis(expected_basis_sha256, required=True)
                selected = draft(self, row_id, expected_revision_id=expected_revision_id, reason=reason, action=action)
                insert_draft(self, selected, basis=expected_basis_sha256, reason=reason)
                result = read_history(self)[-1]
                self.connection.execute("COMMIT")
                return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def resolution_snapshot(self, *, preferences: V2Preferences, max_day_gap: int = 7):
        from parsetrail.core.v2_resolution import snapshot

        if self.connection.in_transaction:
            raise ProfileFormatError("resolution_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation(), self._verified_source_operation():
                return snapshot(self, preferences=preferences, max_day_gap=max_day_gap)
        finally:
            self.connection.execute("ROLLBACK")

    def post_unresolved_transfer(self, row_id, *, preferences, expected_basis_sha256, reason):
        from parsetrail.core.v2_resolution import post_leg

        return post_leg(
            self, row_id, preferences=preferences, expected_basis_sha256=expected_basis_sha256, reason=reason
        )

    def resolve_transfer(self, outgoing_id, incoming_id, *, preferences, expected_basis_sha256, reason, max_day_gap=7):
        from parsetrail.core.v2_resolution import resolve

        return resolve(
            self,
            outgoing_id,
            incoming_id,
            preferences=preferences,
            expected_basis_sha256=expected_basis_sha256,
            reason=reason,
            max_day_gap=max_day_gap,
        )

    def withdraw_transfer_resolution(self, link_id, *, expected_version, reason):
        from parsetrail.core.v2_resolution import withdraw_link

        return withdraw_link(self, link_id, expected_version=expected_version, reason=reason)

    def withdraw_unresolved_transfer(self, event_id, *, expected_version, reason):
        from parsetrail.core.v2_resolution import withdraw_leg

        return withdraw_leg(self, event_id, expected_version=expected_version, reason=reason)

    def pending_transfer_match_snapshot(self, *, preferences: V2Preferences, max_day_gap: int = 7):
        return self.transfer_review_snapshot(
            preferences=preferences, max_day_gap=max_day_gap, require_pending_intents=True
        )

    def _transfer_movements(
        self,
        preferences: V2Preferences,
        releasing_entry_keys: tuple[str, ...] = (),
        *,
        _overlap_blocks_out=None,
        _resolution=False,
    ) -> tuple[TransferMovement, ...]:
        if type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
            raise ProfileFormatError("transfer_preferences_invalid")
        accounts = {account.id: account for account in self.financial_accounts()}
        consumed = self._active_consumed()
        for key in releasing_entry_keys:
            for row_id, amount in self.connection.execute(
                "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (key,)
            ):
                consumed[row_id] = consumed.get(row_id, 0) - amount
        movements = []

        def collect(source_sha256, evidence, effective_bindings):
            cash_scope = _cash_review_scopes(evidence)
            card_scope = {**_card_review_scopes(evidence), **register_review_scopes(evidence)}
            if not cash_scope and not card_scope:
                return
            bindings = {binding.row_id: binding.ledger_account_id for binding in effective_bindings}
            for row in _rows(evidence):
                account_id = bindings.get(row.row_id)
                account = accounts.get(account_id)
                amount = row.amount.minor
                if (
                    account is None
                    or account.product_type == "tangible_asset"
                    or row.row_role != "activity"
                    or row.components
                    or type(amount) is not int
                    or amount == 0
                    or row.amount.provenance != "observed"
                    or consumed.get(row.row_id, 0)
                ):
                    continue
                if (
                    account.kind == "asset"
                    and account.tracking_scope == cash_tracking_scope(evidence.parser_id)
                    and cash_scope.get(row.row_id, False)
                ):
                    if row.date_role != "posting_date" or row.date.iso is None:
                        continue
                    candidate = row.date
                elif (
                    account.kind == "liability"
                    and account.tracking_scope == "account_total"
                    and (_resolution or amount > 0)
                    and card_scope.get(row.row_id, False)
                ):
                    candidate = (
                        register_posting_date(row)
                        if evidence.parser_id == REGISTER_PARSER
                        else posting_date_candidate(row)
                    )
                    if candidate is None:
                        continue
                else:
                    continue
                movements.append(
                    TransferMovement(
                        row.row_id,
                        source_sha256,
                        account.id,
                        account.name,
                        account.kind,
                        candidate.iso,
                        candidate.provenance,
                        candidate.provenance != "assumed" or preferences.allow_assumed_posting_dates,
                        amount,
                        row.description.text or "Description not printed",
                        account.tracking_scope,
                        bool(row.description.text),
                    )
                )

        verified_index = self._source_overlap_index(_source_consumer=collect)
        overlap_rows = verified_index[0]
        overlap_blocks = self._source_overlap_posting_blocks(tuple(overlap_rows), _verified_index=verified_index)
        if _overlap_blocks_out is not None:
            _overlap_blocks_out.update(overlap_blocks)
        return tuple(movement for movement in movements if movement.row_id not in overlap_blocks)

    def transfer_candidates(self, *, preferences: V2Preferences, max_day_gap: int = 7) -> tuple[TransferCandidate, ...]:
        owns_snapshot = not self.connection.in_transaction
        if owns_snapshot:
            self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation():
                self._validate_transfer_history()
                return self._transfer_candidates(preferences=preferences, max_day_gap=max_day_gap)
        finally:
            if owns_snapshot:
                self.connection.execute("ROLLBACK")

    def _transfer_candidates(
        self,
        *,
        preferences: V2Preferences,
        max_day_gap: int = 7,
        releasing_entry_keys: tuple[str, ...] = (),
        include_dismissed: bool = False,
        _overlap_blocks_out=None,
        require_pending_intents: bool = False,
    ) -> tuple[TransferCandidate, ...]:
        """Suggest equal, opposite owned-account movements; never infer a link."""
        if type(max_day_gap) is not int or not 0 <= max_day_gap <= 31:
            raise ProfileFormatError("transfer_window_invalid")
        movements = self._transfer_movements(preferences, releasing_entry_keys, _overlap_blocks_out=_overlap_blocks_out)
        if require_pending_intents:
            from parsetrail.core.v2_pending_transfers import states

            active_intents = {
                s.row_id
                for s in states(self, include_matches=False, releasing_entry_keys=releasing_entry_keys)
                if s.active
            }
            movements = tuple(m for m in movements if m.row_id in active_intents)
        invalidated = {
            revision
            for record in self._read_binding_corrections()
            for revision in record.invalidated_transfer_review_ids
        }
        decisions = {
            context: decision
            for revision, context, decision in self.connection.execute(
                "SELECT revision_id,context_sha256,decision FROM TransferPairReviews ORDER BY revision_id"
            )
            if revision not in invalidated
        }
        receiving: dict[int, list[TransferMovement]] = {}
        for movement in movements:
            if movement.amount_minor > 0:
                receiving.setdefault(movement.amount_minor, []).append(movement)
        candidates = []
        for outgoing in movements:
            if outgoing.account_kind != "asset" or outgoing.amount_minor >= 0:
                continue
            for incoming in receiving.get(-outgoing.amount_minor, ()):
                if self.canonical_account_id(outgoing.account_id) == self.canonical_account_id(incoming.account_id):
                    continue
                gap = abs((date.fromisoformat(outgoing.posting_date) - date.fromisoformat(incoming.posting_date)).days)
                if gap <= max_day_gap:
                    pair = TransferCandidate(
                        outgoing,
                        incoming,
                        "liability payment" if incoming.account_kind == "liability" else "asset transfer",
                        gap,
                        outgoing.date_allowed and incoming.date_allowed,
                    )
                    if include_dismissed or decisions.get(_transfer_pair_context(pair)) != "dismiss":
                        candidates.append(pair)
        return tuple(
            sorted(
                candidates, key=lambda pair: (pair.outgoing.posting_date, pair.outgoing.row_id, pair.incoming.row_id)
            )
        )

    def _post_transfer_untracked(
        self, outgoing_row_id: str, incoming_row_id: str, *, preferences: V2Preferences, reason: str, event_id: str
    ) -> str:
        """Confirm one whole-movement pair atomically, with source-dated clearing if needed."""
        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("transfer_reason_required")
        if type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
            raise ProfileFormatError("transfer_preferences_invalid")
        try:
            existing = tuple(
                _decode_journal(payload)
                for (payload,) in self.connection.execute(
                    "SELECT payload FROM JournalEntries WHERE key IN (?,?,?) ORDER BY key",
                    (event_id + ":same", event_id + ":out", event_id + ":in"),
                )
            )
            if existing:
                allocated = {
                    allocation.observation_id
                    for entry in existing
                    for posting in entry.postings
                    for allocation in posting.allocations
                }
                expected_keys = {event_id + ":same"} if len(existing) == 1 else {event_id + ":out", event_id + ":in"}
                if (
                    {entry.key for entry in existing} != expected_keys
                    or allocated != {outgoing_row_id, incoming_row_id}
                    or any(entry.reason != reason.strip() or entry.event_id != event_id for entry in existing)
                ):
                    raise ProfileFormatError("transfer_conflicts_with_prior_decision")
                return event_id
            self._require_source_overlap_postable((outgoing_row_id, incoming_row_id))
            pair = next(
                (
                    candidate
                    for candidate in self._transfer_candidates(preferences=preferences, max_day_gap=31)
                    if candidate.outgoing.row_id == outgoing_row_id and candidate.incoming.row_id == incoming_row_id
                ),
                None,
            )
            if pair is None:
                raise ProfileFormatError("transfer_pair_unavailable_or_already_posted")
            if not pair.posting_allowed:
                raise ProfileFormatError("transfer_assumed_date_disabled")
            outgoing, incoming = pair.outgoing, pair.incoming
            amount = -outgoing.amount_minor
            out_date = date.fromisoformat(outgoing.posting_date)
            in_date = date.fromisoformat(incoming.posting_date)
            clearing_id = "internal:transfer-clearing:USD"
            if out_date != in_date:
                self._ensure_transfer_clearing()
            accounts = self._ledger_accounts()
            observations = {
                outgoing.row_id: Observation(outgoing.row_id, outgoing.account_id, -amount, out_date),
                incoming.row_id: Observation(incoming.row_id, incoming.account_id, amount, in_date),
            }
            if out_date == in_date:
                entries = (
                    JournalEntry(
                        event_id + ":same",
                        event_id,
                        out_date,
                        "Reviewed owned-account transfer",
                        (
                            Posting(outgoing.account_id, -amount, (Allocation(outgoing.row_id, -amount),)),
                            Posting(incoming.account_id, amount, (Allocation(incoming.row_id, amount),)),
                        ),
                        reviewed=True,
                        reason=reason.strip(),
                    ),
                )
            else:
                entries = (
                    JournalEntry(
                        event_id + ":out",
                        event_id,
                        out_date,
                        "Transfer sent",
                        (
                            Posting(outgoing.account_id, -amount, (Allocation(outgoing.row_id, -amount),)),
                            Posting(clearing_id, amount),
                        ),
                        reviewed=True,
                        reason=reason.strip(),
                    ),
                    JournalEntry(
                        event_id + ":in",
                        event_id,
                        in_date,
                        "Transfer received",
                        (
                            Posting(clearing_id, -amount),
                            Posting(incoming.account_id, amount, (Allocation(incoming.row_id, amount),)),
                        ),
                        reviewed=True,
                        reason=reason.strip(),
                    ),
                )
            consumed = self._active_consumed()
            for entry in entries:
                usage = validate_entry(entry, accounts, observations, consumed)
                for row_id, used in usage.items():
                    consumed[row_id] = consumed.get(row_id, 0) + used
            for entry in entries:
                self.connection.execute(
                    "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
                )
                for posting in entry.postings:
                    for allocation in posting.allocations:
                        self.connection.execute(
                            "INSERT INTO JournalAllocations VALUES (?,?,?)",
                            (entry.key, allocation.observation_id, allocation.amount_minor),
                        )
            return event_id
        except BaseException as exc:
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("transfer_posting_refused") from None
            raise

    @staticmethod
    def _expected_transfer_entries(pair: TransferCandidate, event_id: str, reason: str) -> tuple[JournalEntry, ...]:
        out, incoming = pair.outgoing, pair.incoming
        amount = -out.amount_minor
        out_date, in_date = date.fromisoformat(out.posting_date), date.fromisoformat(incoming.posting_date)
        clearing = "internal:transfer-clearing:USD"
        outgoing_posting = Posting(out.account_id, -amount, (Allocation(out.row_id, -amount),))
        incoming_posting = Posting(incoming.account_id, amount, (Allocation(incoming.row_id, amount),))
        if out_date == in_date:
            return (
                JournalEntry(
                    event_id + ":same",
                    event_id,
                    out_date,
                    "Reviewed owned-account transfer",
                    (outgoing_posting, incoming_posting),
                    reviewed=True,
                    reason=reason,
                ),
            )
        return (
            JournalEntry(
                event_id + ":out",
                event_id,
                out_date,
                "Transfer sent",
                (outgoing_posting, Posting(clearing, amount)),
                reviewed=True,
                reason=reason,
            ),
            JournalEntry(
                event_id + ":in",
                event_id,
                in_date,
                "Transfer received",
                (Posting(clearing, -amount), incoming_posting),
                reviewed=True,
                reason=reason,
            ),
        )

    def _validate_transfer_pair_source(self, pair: TransferCandidate) -> None:
        self._validate_transfer_movements_source((pair.outgoing, pair.incoming))

    def _transfer_source_validation_context(self):
        """Indexes for one validation pass, after its binding corrections check."""
        file_assignments = dict(
            self.connection.execute("SELECT source_sha256,ledger_account_id FROM FileAccountAssertions")
        )
        source_assignments, row_assignments = {}, {}
        for source_id, identity, form, account_id in self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form,ledger_account_id FROM SourceAccountBindings"
        ):
            source_assignments.setdefault(source_id, {})[identity, form] = account_id
        for source_id, row_id, account_id in self.connection.execute(
            "SELECT o.source_sha256,a.row_id,a.ledger_account_id FROM RowAccountAssignments a "
            "JOIN SourceObservations o ON o.row_id=a.row_id"
        ):
            row_assignments.setdefault(source_id, {})[row_id] = account_id
        return {
            "sources": {},
            "file_assignments": file_assignments,
            "source_assignments": source_assignments,
            "row_assignments": row_assignments,
            "accounts": {
                account_id: (kind, role, scope)
                for account_id, kind, role, scope in self.connection.execute(
                    "SELECT id,kind,role,tracking_scope FROM Accounts"
                )
            },
            "observations": {
                row_id: values
                for row_id, *values in self.connection.execute(
                    "SELECT row_id,source_sha256,row_role,date_role,observed_date,amount_minor FROM SourceObservations"
                )
            },
        }

    def _transfer_source_context(self, source_sha256, context):
        sources = context["sources"]
        if source_sha256 not in sources:
            evidence = (
                self._transfer_verified_sources[source_sha256][0]
                if self._transfer_verified_sources is not None and source_sha256 in self._transfer_verified_sources
                else self.load_import(source_sha256).evidence
            )
            sources[source_sha256] = {
                "evidence": evidence,
                "rows": {row.row_id: row for row in _rows(evidence)},
                "asset_scope": _cash_review_scopes(evidence),
                "liability_scope": {**_card_review_scopes(evidence), **register_review_scopes(evidence)},
                "bindings": None,
            }
        return sources[source_sha256]

    def _transfer_current_bindings(self, source_sha256, context):
        source = self._transfer_source_context(source_sha256, context)
        if source["bindings"] is None:
            # The caller has validated all correction records once for this pass.
            source["bindings"] = {
                binding.row_id: binding.ledger_account_id
                for binding in self._account_bindings_for_evidence(
                    source_sha256,
                    source["evidence"],
                    _decisions=(
                        context["file_assignments"].get(source_sha256),
                        context["row_assignments"].get(source_sha256, {}),
                        context["source_assignments"].get(source_sha256, {}),
                    ),
                )
            }
        return source["bindings"]

    def _validate_transfer_movements_source(
        self,
        movements: tuple[TransferMovement, ...],
        *,
        _context=None,
        _resolution=False,
    ) -> None:
        for movement in movements:
            if _context is None:
                evidence = self.load_import(movement.source_sha256).evidence
                row = next((row for row in _rows(evidence) if row.row_id == movement.row_id), None)
                account = self.connection.execute(
                    "SELECT kind,role,tracking_scope FROM Accounts WHERE id=?", (movement.account_id,)
                ).fetchone()
            else:
                source = self._transfer_source_context(movement.source_sha256, _context)
                evidence = source["evidence"]
                row = source["rows"].get(movement.row_id)
                account = _context["accounts"].get(movement.account_id)
            if row is None or account != (movement.account_kind, "financial", movement.tracking_scope):
                raise ProfileFormatError("transfer_history_integrity")
            candidate = (
                row.date
                if movement.account_kind == "asset" and row.date_role == "posting_date"
                else (
                    register_posting_date(row) if evidence.parser_id == REGISTER_PARSER else posting_date_candidate(row)
                )
            )
            scope = (
                source["asset_scope" if movement.account_kind == "asset" else "liability_scope"]
                if _context is not None
                else _cash_review_scopes(evidence)
                if movement.account_kind == "asset"
                else {**_card_review_scopes(evidence), **register_review_scopes(evidence)}
            )
            if (
                not scope.get(row.row_id, False)
                or movement.tracking_scope
                != (cash_tracking_scope(evidence.parser_id) if movement.account_kind == "asset" else "account_total")
                or row.row_role != "activity"
                or row.components
                or row.amount.provenance != "observed"
                or row.amount.minor != movement.amount_minor
                or movement.description != (row.description.text or "Description not printed")
                or movement.source_description_known != bool(row.description.text)
                or candidate is None
                or candidate.iso != movement.posting_date
                or candidate.provenance != movement.date_provenance
                or (
                    tuple(_context["observations"].get(row.row_id, ()))
                    if _context is not None
                    else self.connection.execute(
                        "SELECT source_sha256,row_role,date_role,observed_date,amount_minor FROM SourceObservations WHERE row_id=?",
                        (row.row_id,),
                    ).fetchone()
                )
                != (movement.source_sha256, row.row_role, row.date_role, row.date.iso, row.amount.minor)
                or (movement.account_kind == "liability" and movement.amount_minor <= 0 and not _resolution)
            ):
                raise ProfileFormatError("transfer_history_integrity")

    def _validate_settlement_categories(self, settlement: TransferSettlement) -> None:
        for fee in settlement.fees:
            if self.connection.execute(
                "SELECT kind,role,currency FROM Accounts WHERE id=?", (fee.category_id,)
            ).fetchone() != ("expense", "category", "USD"):
                raise ProfileFormatError("settlement_fee_requires_expense_category")

    def _validate_transfer_clearing(self) -> None:
        saved = self.connection.execute("SELECT * FROM Accounts WHERE id='internal:transfer-clearing:USD'").fetchone()
        if saved is not None and saved != (
            "internal:transfer-clearing:USD",
            "Transfer clearing",
            "asset",
            "USD",
            "internal",
            "clearing",
            None,
            None,
            "account_total",
            None,
        ):
            raise ProfileFormatError("transfer_clearing_integrity")

    def _ensure_transfer_clearing(self) -> None:
        self._validate_transfer_clearing()
        self.connection.execute(
            "INSERT OR IGNORE INTO Accounts VALUES ('internal:transfer-clearing:USD','Transfer clearing','asset','USD','internal','clearing',NULL,NULL,'account_total',NULL)"
        )

    def _transfer_pair_context_current(self, pair: TransferCandidate, *, _context=None) -> bool:
        for movement in (pair.outgoing, pair.incoming):
            bindings = (
                {b.row_id: b.ledger_account_id for b in self.account_bindings(movement.source_sha256)}
                if _context is None
                else self._transfer_current_bindings(movement.source_sha256, _context)
            )
            if bindings.get(movement.row_id) != movement.account_id:
                return False
        return True

    def _read_transfer_history(self) -> tuple[tuple[ReviewedTransferEvent, ...], tuple[TransferPairReview, ...]]:
        # A read transaction cannot observe an external commit. Reuse only the
        # initial, unwritten operation epoch. Once any local DML occurs, even if
        # rolled back to a savepoint, validate afresh for the rest of the scope.
        # In particular never cache a transient, partially mutated history.
        epoch = self.connection.total_changes
        scoped = self.connection.in_transaction and (
            (self._transfer_verified_sources is not None and epoch == self._transfer_history_epoch)
            or (self._source_read_evidence is not None and epoch == self._source_read_epoch)
        )
        if scoped and self._transfer_history_cache is not None:
            cached_epoch, result = self._transfer_history_cache
            if cached_epoch == epoch:
                return result
        result = self._read_transfer_history_uncached()
        if scoped and self.connection.total_changes == epoch:
            self._transfer_history_cache = (epoch, result)
        return result

    def _read_transfer_history_uncached(
        self,
    ) -> tuple[tuple[ReviewedTransferEvent, ...], tuple[TransferPairReview, ...]]:
        self._validate_journal_retirements()
        invalidated_pair_reviews = {
            revision
            for record in self._read_binding_corrections()
            for revision in record.invalidated_transfer_review_ids
        }
        event_rows = self.connection.execute(
            "SELECT event_id,sequence,outgoing_row_id,incoming_row_id,pair_payload,entry_versions,reason,request_basis,record_sha256,created_at FROM TransferEvents ORDER BY sequence"
        ).fetchall()
        for event_id, sequence, out_id, in_id, payload, versions, reason, basis, checksum, created in event_rows:
            if (
                type(sequence) is not int
                or sequence <= 0
                or any(
                    type(value) is not str or not value
                    for value in (event_id, out_id, payload, versions, reason, basis, checksum, created)
                )
                or (in_id is not None and (type(in_id) is not str or not in_id))
            ):
                raise ProfileFormatError("transfer_history_integrity")
        action_rows = self.connection.execute(
            "SELECT event_id,action,replacement_event_id,request_basis,reason,record_sha256,created_at FROM TransferEventActions"
        ).fetchall()
        for event_id, action, replacement, request, reason, checksum, created in action_rows:
            if any(
                type(value) is not str or not value for value in (event_id, action, request, reason, checksum, created)
            ) or (replacement is not None and (type(replacement) is not str or not replacement)):
                raise ProfileFormatError("transfer_history_integrity")
        actions = {row[0]: row for row in action_rows}
        events, event_sequences = [], {}
        event_metadata = {}
        journal_rows = self.connection.execute("SELECT key,payload FROM JournalEntries").fetchall()
        decoded_journals = {key: (_decode_journal(payload), payload) for key, payload in journal_rows}
        if any(type(entry.event_id) is not str for entry, _payload in decoded_journals.values()):
            raise ProfileFormatError("journal_entry_invalid")
        journal_event_ids = {
            entry.event_id
            for entry, _payload in decoded_journals.values()
            if entry.event_id.startswith("review:transfer:") and entry.origin != "reversal"
        }
        if journal_event_ids != {row[0] for row in event_rows}:
            raise ProfileFormatError("transfer_history_integrity")
        inactive = frozenset(key for (key,) in self.connection.execute(_INACTIVE_JOURNAL_SQL))
        retired = dict(self.connection.execute("SELECT original_key,reason FROM JournalRetirements"))
        accounts = self._ledger_accounts()
        source_context = self._transfer_source_validation_context()
        journals_by_event = {}
        for key, (entry, payload) in decoded_journals.items():
            if entry.origin != "reversal":
                journals_by_event.setdefault(entry.event_id, {})[key] = payload
        allocations_by_entry, active_usage_by_row = {}, {}
        for key, row_id, amount in self.connection.execute(
            "SELECT entry_key,row_id,amount_minor FROM JournalAllocations"
        ):
            allocations_by_entry.setdefault(key, {})[row_id] = amount
            if key not in inactive:
                active_usage_by_row.setdefault(row_id, []).append((key, amount))
        for event_id, sequence, out_id, in_id, payload, versions, reason, basis, checksum, created in event_rows:
            if (
                len(payload) > MAX_SETTLEMENT_PAYLOAD
                or len(versions) > 64 * 1024
                or checksum
                != _transfer_record_digest(event_id, sequence, out_id, in_id, payload, versions, reason, basis)
            ):
                raise ProfileFormatError("transfer_history_integrity")
            try:
                generic = json.loads(payload).get("format") == "settlement-2"
                pair = None if generic else _decode_transfer_pair(payload)
                settlement = (
                    decode_settlement(payload) if generic else TransferSettlement(pair.outgoing, (pair.incoming,))
                )
                validate_settlement(settlement)
            except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
                raise ProfileFormatError("transfer_history_integrity") from None
            self._validate_transfer_movements_source(settlement.movements, _context=source_context)
            self._validate_settlement_categories(settlement)
            self._validate_expected_destination(settlement.expected_destination)
            if (
                out_id != settlement.outgoing.row_id
                or in_id != (settlement.incoming[0].row_id if settlement.incoming else None)
                or not all(m.date_allowed for m in settlement.movements)
                or type(reason) is not str
                or not 0 < len(reason.strip()) <= 500
                or re.fullmatch(r"[0-9a-f]{64}", basis) is None
                or checksum
                != _transfer_record_digest(event_id, sequence, out_id, in_id, payload, versions, reason, basis)
            ):
                raise ProfileFormatError("transfer_history_integrity")
            expected = (
                settlement_entries(settlement, event_id, reason)
                if generic
                else self._expected_transfer_entries(pair, event_id, reason)
            )
            try:
                manifest = json.loads(versions)
                expected_manifest = [[entry.key, _digest(_journal_payload(entry).encode())] for entry in expected]
                if manifest != expected_manifest:
                    raise ValueError
                event_entries = journals_by_event.get(event_id, {})
                if set(event_entries) != {entry.key for entry in expected}:
                    raise ValueError
                observations = {
                    m.row_id: Observation(m.row_id, m.account_id, m.amount_minor, date.fromisoformat(m.posting_date))
                    for m in settlement.movements
                }
                for entry in expected:
                    if event_entries[entry.key] != _journal_payload(entry):
                        raise ValueError
                    validate_entry(entry, accounts, observations, {})
                    indexed = allocations_by_entry.get(entry.key, {})
                    allocated = {a.observation_id: a.amount_minor for p in entry.postings for a in p.allocations}
                    if indexed != allocated:
                        raise ValueError
            except (ValueError, TypeError, KeyError, sqlite3.DatabaseError, RecursionError):
                raise ProfileFormatError("transfer_history_integrity") from None
            action = actions.get(event_id)
            status, replacement, action_reason = "active", None, None
            if action is None:
                if any(entry.key in inactive for entry in expected):
                    raise ProfileFormatError("transfer_history_integrity")
                for movement in settlement.movements:
                    bindings = self._transfer_current_bindings(movement.source_sha256, source_context)
                    if bindings.get(movement.row_id) != movement.account_id:
                        raise ProfileFormatError("transfer_history_integrity")
                    expected_usage = [
                        (entry.key, allocation.amount_minor)
                        for entry in expected
                        for posting in entry.postings
                        for allocation in posting.allocations
                        if allocation.observation_id == movement.row_id
                    ]
                    actual_usage = active_usage_by_row.get(movement.row_id, [])
                    if actual_usage != expected_usage:
                        raise ProfileFormatError("transfer_history_integrity")
            else:
                _, kind, replacement, request, action_reason, action_checksum, _created = action
                if (
                    kind not in {"cancel", "replace"}
                    or (kind == "cancel") != (replacement is None)
                    or type(action_reason) is not str
                    or not 0 < len(action_reason.strip()) <= 500
                    or re.fullmatch(r"[0-9a-f]{64}", request) is None
                    or action_checksum
                    != _transfer_record_digest(event_id, checksum, kind, replacement, request, action_reason)
                    or any(retired.get(entry.key) != action_reason for entry in expected)
                ):
                    raise ProfileFormatError("transfer_history_integrity")
                status = "cancelled" if kind == "cancel" else "replaced"
            events.append(
                ReviewedTransferEvent(
                    event_id,
                    pair,
                    tuple(e.key for e in expected),
                    reason,
                    created,
                    checksum,
                    status,
                    replacement,
                    action_reason,
                    settlement,
                )
            )
            event_sequences[event_id] = sequence
            event_metadata[event_id] = (basis, reason)
        if set(actions) - set(event_sequences):
            raise ProfileFormatError("transfer_history_integrity")
        for event in events:
            if event.replacement_event_id is not None and (
                event_sequences.get(event.replacement_event_id, -1) <= event_sequences[event.event_id]
                or event_metadata.get(event.replacement_event_id) != (actions[event.event_id][3], event.action_reason)
            ):
                raise ProfileFormatError("transfer_history_integrity")
        replacements = [event.replacement_event_id for event in events if event.replacement_event_id is not None]
        if len(replacements) != len(set(replacements)):
            raise ProfileFormatError("transfer_history_integrity")
        reviews = []
        for (
            revision,
            out_id,
            in_id,
            payload,
            context,
            decision,
            request,
            reason,
            checksum,
            created,
        ) in self.connection.execute(
            "SELECT revision_id,outgoing_row_id,incoming_row_id,pair_payload,context_sha256,decision,request_basis,reason,record_sha256,created_at FROM TransferPairReviews ORDER BY revision_id DESC"
        ):
            if (
                type(revision) is not int
                or revision <= 0
                or any(
                    type(value) is not str or not value
                    for value in (out_id, in_id, payload, context, decision, request, reason, checksum, created)
                )
            ):
                raise ProfileFormatError("transfer_history_integrity")
            pair = _decode_transfer_pair(payload)
            self._validate_transfer_movements_source((pair.outgoing, pair.incoming), _context=source_context)
            if (
                out_id != pair.outgoing.row_id
                or in_id != pair.incoming.row_id
                or context != _transfer_pair_context(pair)
                or decision not in {"dismiss", "reopen"}
                or type(reason) is not str
                or not 0 < len(reason.strip()) <= 500
                or re.fullmatch(r"[0-9a-f]{64}", request) is None
                or checksum
                != _transfer_record_digest(revision, out_id, in_id, payload, context, decision, request, reason)
            ):
                raise ProfileFormatError("transfer_history_integrity")
            reviews.append(
                TransferPairReview(
                    revision,
                    pair,
                    decision,
                    reason,
                    created,
                    checksum,
                    revision not in invalidated_pair_reviews
                    and self._transfer_pair_context_current(pair, _context=source_context),
                )
            )
        return tuple(reversed(events)), tuple(reviews)

    def _validate_transfer_history(self) -> None:
        if not self._transfer_mutating:
            self._read_transfer_history()

    def _transfer_review_basis(self) -> str:
        return _transfer_record_digest("v2-transfer-review-1", self._source_overlap_basis())

    def transfer_review_snapshot(
        self,
        *,
        preferences: V2Preferences,
        max_day_gap: int = 7,
        replacing_event_id: str | None = None,
        require_pending_intents: bool = False,
    ) -> TransferReviewSnapshot:
        from parsetrail.core.v2_transfer_batch import profile_identity

        if type(require_pending_intents) is not bool or (require_pending_intents and replacing_event_id is not None):
            raise ProfileFormatError("pending_transfer_match_scope_invalid")

        if self.connection.in_transaction:
            raise ProfileFormatError("transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation():
                events, reviews = self._read_transfer_history()
                releasing = ()
                if replacing_event_id is not None:
                    selected = next(
                        (e for e in events if e.event_id == replacing_event_id and e.status == "active"), None
                    )
                    if selected is None:
                        raise ProfileFormatError("transfer_event_not_active")
                    releasing = selected.entry_keys
                return TransferReviewSnapshot(
                    self._transfer_candidates(
                        preferences=preferences,
                        max_day_gap=max_day_gap,
                        releasing_entry_keys=releasing,
                        require_pending_intents=require_pending_intents,
                    ),
                    events,
                    reviews,
                    self._transfer_review_basis(),
                    preferences,
                    max_day_gap,
                    profile_identity(self),
                    replacing_event_id,
                    require_pending_intents,
                )
        finally:
            self.connection.execute("ROLLBACK")

    def transfer_history(self) -> tuple[ReviewedTransferEvent, ...]:
        return self.transfer_review_snapshot(preferences=V2Preferences(), max_day_gap=31).events

    def settlement_review_snapshot(
        self, *, preferences: V2Preferences, replacing_event_id: str | None = None
    ) -> SettlementReviewSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                releasing = self._settlement_releasing_keys(events, replacing_event_id)
                return SettlementReviewSnapshot(
                    self._transfer_movements(preferences, releasing),
                    events,
                    tuple(c for c in self.category_accounts() if c.kind == "expense"),
                    self._transfer_review_basis(),
                    self.active_financial_accounts(),
                )
        finally:
            self.connection.execute("ROLLBACK")

    @staticmethod
    def _settlement_releasing_keys(events, event_id: str | None) -> tuple[str, ...]:
        if event_id is None:
            return ()
        selected = next((e for e in events if e.event_id == event_id and e.status == "active"), None)
        if selected is None:
            raise ProfileFormatError("transfer_event_not_active")
        return selected.entry_keys

    @staticmethod
    def _settlement_request(
        outgoing_row_id: str,
        incoming_row_ids: tuple[str, ...],
        fees: tuple[SettlementFee, ...],
        expected_destination: ExpectedOwnedDestination | None = None,
    ):
        if (
            type(outgoing_row_id) is not str
            or not outgoing_row_id
            or type(incoming_row_ids) is not tuple
            or not 0 <= len(incoming_row_ids) <= 32
            or any(type(row_id) is not str or not row_id for row_id in incoming_row_ids)
            or len(set(incoming_row_ids)) != len(incoming_row_ids)
            or outgoing_row_id in incoming_row_ids
            or type(fees) is not tuple
            or len(fees) > 64
            or any(not isinstance(fee, SettlementFee) for fee in fees)
        ):
            raise ProfileFormatError("settlement_manifest_invalid")
        if expected_destination is not None and (
            not isinstance(expected_destination, ExpectedOwnedDestination)
            or type(expected_destination.account_id) is not str
            or not 0 < len(expected_destination.account_id) <= 80
            or type(expected_destination.reference) is not str
            or not 0 < len(expected_destination.reference.strip()) <= 500
            or expected_destination.reference != expected_destination.reference.strip()
            or expected_destination.ownership_confirmed is not True
            or type(expected_destination.account_name) is not str
            or expected_destination.account_kind not in {None, "asset", "liability"}
            or expected_destination.tracking_scope
            not in {None, "account_total", "cash_component", "principal_component"}
        ):
            raise ProfileFormatError("settlement_expected_destination_required")
        if not incoming_row_ids and expected_destination is None:
            raise ProfileFormatError("settlement_expected_destination_required")
        if incoming_row_ids and expected_destination is not None:
            raise ProfileFormatError("settlement_expected_destination_requires_missing_receipts")
        try:
            normalized_fees = tuple(sorted(fees, key=fee_order))
        except (TypeError, ValueError):
            raise ProfileFormatError("settlement_fee_invalid") from None
        return outgoing_row_id, tuple(sorted(incoming_row_ids)), normalized_fees, expected_destination

    @staticmethod
    def _settlement_matches(settlement: TransferSettlement, request) -> bool:
        return (settlement.outgoing.row_id, tuple(m.row_id for m in settlement.incoming), settlement.fees) == request[
            :3
        ] and (settlement.expected_destination.request_key if settlement.expected_destination else None) == (
            request[3].request_key if request[3] else None
        )

    def _capture_expected_destination(
        self, destination: ExpectedOwnedDestination | None, outgoing_account_id: str
    ) -> ExpectedOwnedDestination | None:
        if destination is None:
            return None
        self._require_active_account_identity(destination.account_id)
        saved = self.connection.execute(
            "SELECT name,kind,tracking_scope FROM Accounts WHERE id=? AND role='financial' AND currency='USD'",
            (destination.account_id,),
        ).fetchone()
        if saved is None or self.canonical_account_id(destination.account_id) == self.canonical_account_id(
            outgoing_account_id
        ):
            raise ProfileFormatError("settlement_expected_destination_invalid")
        name, kind, scope = saved
        if (
            (destination.account_name and destination.account_name != name)
            or (destination.account_kind is not None and destination.account_kind != kind)
            or (destination.tracking_scope is not None and destination.tracking_scope != scope)
        ):
            raise ProfileFormatError("settlement_expected_destination_context_changed")
        return ExpectedOwnedDestination(destination.account_id, destination.reference, True, name, kind, scope)

    def _validate_expected_destination(self, destination: ExpectedOwnedDestination | None) -> None:
        if destination is not None and self.connection.execute(
            "SELECT kind,tracking_scope,role,currency FROM Accounts WHERE id=?", (destination.account_id,)
        ).fetchone() != (destination.account_kind, destination.tracking_scope, "financial", "USD"):
            raise ProfileFormatError("transfer_history_integrity")

    def _settlement_accounts(self, settlement: TransferSettlement, *, materialize: bool) -> dict[str, LedgerAccount]:
        for fee in settlement.fees:
            if materialize and builtin_category(fee.category_id) is not None:
                self.ensure_builtin_category(fee.category_id)
        accounts = self._ledger_accounts()
        for fee in settlement.fees:
            saved = self.connection.execute(
                "SELECT kind,role,currency FROM Accounts WHERE id=?", (fee.category_id,)
            ).fetchone()
            category = builtin_category(fee.category_id)
            if saved is None and category is not None and not materialize:
                accounts[category.account_id] = LedgerAccount(
                    category.account_id, category.name, AccountKind.EXPENSE, "USD"
                )
            elif saved != ("expense", "category", "USD"):
                raise ProfileFormatError("settlement_fee_requires_expense_category")
        return accounts

    def _build_settlement(self, request, preferences: V2Preferences, releasing: tuple[str, ...]) -> TransferSettlement:
        out_id, in_ids, fees, expected_destination = request
        movements = {m.row_id: m for m in self._transfer_movements(preferences, releasing)}
        try:
            destination = self._capture_expected_destination(expected_destination, movements[out_id].account_id)
            settlement = TransferSettlement(
                movements[out_id], tuple(movements[row_id] for row_id in in_ids), fees, destination
            )
            validate_settlement(settlement)
            source_identity = self.canonical_account_id(settlement.outgoing.account_id)
            if any(self.canonical_account_id(item.account_id) == source_identity for item in settlement.incoming):
                raise ProfileFormatError("transfer_same_continuing_account")
        except KeyError:
            raise ProfileFormatError("settlement_movement_unavailable_or_already_posted") from None
        except (TypeError, ValueError) as exc:
            raise ProfileFormatError(str(exc)) from None
        if not all(m.date_allowed for m in settlement.movements):
            raise ProfileFormatError("transfer_assumed_date_disabled")
        self._require_source_overlap_postable(settlement.row_ids)
        return settlement

    def preview_reviewed_settlement(
        self,
        outgoing_row_id: str,
        incoming_row_ids: tuple[str, ...],
        *,
        fees: tuple[SettlementFee, ...] = (),
        preferences: V2Preferences,
        expected_basis_sha256: str,
        replacing_event_id: str | None = None,
        reason: str = "Preview only",
        expected_destination: ExpectedOwnedDestination | None = None,
    ) -> SettlementPreview:
        request = self._settlement_request(outgoing_row_id, incoming_row_ids, fees, expected_destination)
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("transfer_reason_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            events, _reviews = self._read_transfer_history()
            self._require_transfer_basis(expected_basis_sha256, required=True)
            releasing = self._settlement_releasing_keys(events, replacing_event_id)
            settlement = self._build_settlement(request, preferences, releasing)
            accounts = self._settlement_accounts(settlement, materialize=False)
            accounts.setdefault(
                "internal:transfer-clearing:USD",
                LedgerAccount(
                    "internal:transfer-clearing:USD", "Transfer clearing", AccountKind.ASSET, "USD", purpose="clearing"
                ),
            )
            entries = settlement_entries(settlement, "preview:settlement", reason.strip())
            self._validate_settlement_entries_for_posting(settlement, entries, accounts, releasing)
            return SettlementPreview(settlement, entries)
        finally:
            self.connection.execute("ROLLBACK")

    def _validate_settlement_entries_for_posting(self, settlement, entries, accounts, releasing=()) -> None:
        consumed = self._active_consumed()
        for key in releasing:
            for row_id, amount in self.connection.execute(
                "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (key,)
            ):
                consumed[row_id] = consumed.get(row_id, 0) - amount
        observations = {
            m.row_id: Observation(m.row_id, m.account_id, m.amount_minor, date.fromisoformat(m.posting_date))
            for m in settlement.movements
        }
        try:
            for entry in entries:
                usage = validate_entry(entry, accounts, observations, consumed)
                for row_id, amount in usage.items():
                    consumed[row_id] = consumed.get(row_id, 0) + amount
        except LedgerError:
            raise ProfileFormatError("settlement_posting_refused") from None

    def _record_settlement_event(self, settlement: TransferSettlement, reason: str, basis: str) -> str:
        self._ensure_transfer_clearing()
        accounts = self._settlement_accounts(settlement, materialize=True)
        sequence = self.connection.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM TransferEvents").fetchone()[0]
        payload = settlement_payload(settlement)
        event_id = "review:transfer:" + _digest(payload.encode()) + f":v{sequence}"
        entries = settlement_entries(settlement, event_id, reason)
        self._validate_settlement_entries_for_posting(settlement, entries, accounts)
        for entry in entries:
            self.connection.execute(
                "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
            )
            for posting in entry.postings:
                for allocation in posting.allocations:
                    self.connection.execute(
                        "INSERT INTO JournalAllocations VALUES (?,?,?)",
                        (entry.key, allocation.observation_id, allocation.amount_minor),
                    )
        manifest = json.dumps([[e.key, _digest(_journal_payload(e).encode())] for e in entries], separators=(",", ":"))
        out_id, in_id = settlement.outgoing.row_id, settlement.incoming[0].row_id if settlement.incoming else None
        checksum = _transfer_record_digest(event_id, sequence, out_id, in_id, payload, manifest, reason, basis)
        self.connection.execute(
            "INSERT INTO TransferEvents(event_id,sequence,outgoing_row_id,incoming_row_id,pair_payload,entry_versions,reason,request_basis,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, sequence, out_id, in_id, payload, manifest, reason, basis, checksum),
        )
        return event_id

    def post_reviewed_settlement(
        self,
        outgoing_row_id: str,
        incoming_row_ids: tuple[str, ...],
        *,
        fees: tuple[SettlementFee, ...] = (),
        preferences: V2Preferences,
        expected_basis_sha256: str,
        reason: str,
        expected_destination: ExpectedOwnedDestination | None = None,
    ) -> str:
        request = self._settlement_request(outgoing_row_id, incoming_row_ids, fees, expected_destination)
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                active = next(
                    (e for e in events if e.status == "active" and self._settlement_matches(e.settlement, request)),
                    None,
                )
                if active is not None:
                    original_basis = self.connection.execute(
                        "SELECT request_basis FROM TransferEvents WHERE event_id=?", (active.event_id,)
                    ).fetchone()[0]
                    if active.reason != reason:
                        raise ProfileFormatError("transfer_conflicts_with_prior_decision")
                    if expected_basis_sha256 != original_basis:
                        self._require_transfer_basis(expected_basis_sha256, required=True)
                    self.connection.execute("COMMIT")
                    return active.event_id
                basis = self._require_transfer_basis(expected_basis_sha256, required=True)
                settlement = self._build_settlement(request, preferences, ())
                self._transfer_mutating = True
                event_id = self._record_settlement_event(settlement, reason, basis)
                self._transfer_mutating = False
                self._read_transfer_history()
                self.connection.execute("COMMIT")
                return event_id
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def replace_reviewed_settlement(
        self,
        event_id: str,
        outgoing_row_id: str,
        incoming_row_ids: tuple[str, ...],
        *,
        fees: tuple[SettlementFee, ...] = (),
        preferences: V2Preferences,
        expected_basis_sha256: str,
        reason: str,
        expected_destination: ExpectedOwnedDestination | None = None,
    ) -> str:
        request = self._settlement_request(outgoing_row_id, incoming_row_ids, fees, expected_destination)
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                event = next((e for e in events if e.event_id == event_id), None)
                if event is None:
                    raise ProfileFormatError("transfer_event_missing")
                if event.status == "replaced":
                    replacement = next(e for e in events if e.event_id == event.replacement_event_id)
                    action = self.connection.execute(
                        "SELECT request_basis,reason FROM TransferEventActions WHERE event_id=?", (event_id,)
                    ).fetchone()
                    if (
                        action == (expected_basis_sha256, reason)
                        and replacement.status == "active"
                        and self._settlement_matches(replacement.settlement, request)
                    ):
                        self.connection.execute("COMMIT")
                        return replacement.event_id
                if event.status != "active":
                    raise ProfileFormatError("transfer_event_not_active")
                basis = self._require_transfer_basis(expected_basis_sha256, required=True)
                if self._settlement_matches(event.settlement, request):
                    raise ProfileFormatError("settlement_replacement_requires_changed_manifest")
                settlement = self._build_settlement(request, preferences, event.entry_keys)
                self._transfer_mutating = True
                for key in event.entry_keys:
                    payload = self.connection.execute(
                        "SELECT payload FROM JournalEntries WHERE key=?", (key,)
                    ).fetchone()[0]
                    self._retire_journal_entry(_decode_journal(payload), reason=reason)
                replacement_id = self._record_settlement_event(settlement, reason, basis)
                self._record_transfer_action(event, "replace", replacement_id, basis, reason)
                self._transfer_mutating = False
                self._read_transfer_history()
                self.connection.execute("COMMIT")
                return replacement_id
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def _transfer_write_start(self, reason: str) -> str:
        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("transfer_reason_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("transfer_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        return reason.strip()

    def _require_transfer_basis(self, expected: str | None, *, required: bool = False) -> str:
        if required and (type(expected) is not str or re.fullmatch(r"[0-9a-f]{64}", expected) is None):
            raise ProfileFormatError("transfer_review_version_required")
        basis = self._transfer_review_basis()
        if expected is not None and expected != basis:
            raise ProfileFormatError("transfer_review_changed_since_selection")
        return basis

    def _record_transfer_event(
        self, out_id: str, in_id: str, preferences: V2Preferences, reason: str, basis: str
    ) -> str:
        overlap_blocks = {}
        candidates = self._transfer_candidates(
            preferences=preferences, max_day_gap=31, _overlap_blocks_out=overlap_blocks
        )
        if out_id in overlap_blocks or in_id in overlap_blocks:
            raise ProfileFormatError("source_overlap_review_required")
        pair = next(
            (p for p in candidates if p.outgoing.row_id == out_id and p.incoming.row_id == in_id),
            None,
        )
        if pair is None:
            raise ProfileFormatError("transfer_pair_unavailable_or_already_posted")
        if not pair.posting_allowed:
            raise ProfileFormatError("transfer_assumed_date_disabled")
        return self._insert_validated_transfer_pair(pair, reason, basis)

    def _insert_validated_transfer_pair(self, pair, reason, basis, *, consumed=None, accounts=None, sequence=None):
        """Insert one pair from the current locked, verified candidate graph.

        Batch callers share validated consumption/accounts across disjoint pairs.
        No source evidence, binding or reviewed decision is changed here.
        """
        out_id, in_id = pair.outgoing.row_id, pair.incoming.row_id
        if not pair.posting_allowed:
            raise ProfileFormatError("transfer_assumed_date_disabled")
        if pair.outgoing.posting_date != pair.incoming.posting_date:
            self._ensure_transfer_clearing()
        if accounts is None:
            accounts = self._ledger_accounts()
        if consumed is None:
            consumed = self._active_consumed()
        if sequence is None:
            sequence = self.connection.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM TransferEvents").fetchone()[0]
        event_id = "review:transfer:" + _digest((out_id + ":" + in_id).encode()) + f":v{sequence}"
        entries = self._expected_transfer_entries(pair, event_id, reason)
        observations = {
            movement.row_id: Observation(
                movement.row_id, movement.account_id, movement.amount_minor, date.fromisoformat(movement.posting_date)
            )
            for movement in (pair.outgoing, pair.incoming)
        }
        try:
            for entry in entries:
                usage = validate_entry(entry, accounts, observations, consumed)
                for row_id, amount in usage.items():
                    consumed[row_id] = consumed.get(row_id, 0) + amount
        except LedgerError:
            raise ProfileFormatError("transfer_posting_refused") from None
        for entry in entries:
            self.connection.execute(
                "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
            )
            self.connection.executemany(
                "INSERT INTO JournalAllocations VALUES (?,?,?)",
                (
                    (entry.key, allocation.observation_id, allocation.amount_minor)
                    for posting in entry.postings
                    for allocation in posting.allocations
                ),
            )
        payload = _transfer_pair_payload(pair)
        manifest = json.dumps(
            [[e.key, _digest(_journal_payload(e).encode())] for e in entries],
            separators=(",", ":"),
        )
        checksum = _transfer_record_digest(event_id, sequence, out_id, in_id, payload, manifest, reason, basis)
        self.connection.execute(
            "INSERT INTO TransferEvents(event_id,sequence,outgoing_row_id,incoming_row_id,pair_payload,entry_versions,reason,request_basis,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, sequence, out_id, in_id, payload, manifest, reason, basis, checksum),
        )
        return event_id

    def post_reviewed_transfer_batch(self, plan, *, preferences: V2Preferences, reason: str, cancelled=None):
        """Atomically confirm all current graph-isolated pairs from one plan."""
        from parsetrail.core.v2_transfer_batch import (
            TransferBatchCancelled,
            TransferBatchResult,
            plan_unique_transfers,
            profile_identity,
            validate_plan,
        )

        validate_plan(plan)
        if preferences != plan.preferences or type(preferences) is not V2Preferences:
            raise ProfileFormatError("transfer_batch_preferences_changed")
        reason = self._transfer_write_start(reason)

        def check_cancelled():
            if cancelled is not None and cancelled():
                raise TransferBatchCancelled("transfer_batch_cancelled")

        try:
            check_cancelled()
            if profile_identity(self) != plan.profile_sha256:
                raise ProfileFormatError("transfer_batch_profile_changed")
            with self._verified_transfer_operation(cancelled):
                events, reviews = self._read_transfer_history()
                active = {
                    (event.pair.outgoing.row_id, event.pair.incoming.row_id): event
                    for event in events
                    if event.status == "active" and event.pair is not None
                }
                existing = [active.get((pair.outgoing.row_id, pair.incoming.row_id)) for pair in plan.pairs]
                if all(event is not None for event in existing):
                    for pair, event in zip(plan.pairs, existing, strict=True):
                        request = self.connection.execute(
                            "SELECT request_basis FROM TransferEvents WHERE event_id=?", (event.event_id,)
                        ).fetchone()[0]
                        if event.pair != pair or event.reason != reason or request != plan.basis_sha256:
                            raise ProfileFormatError("transfer_conflicts_with_prior_decision")
                    check_cancelled()
                    self.connection.execute("COMMIT")
                    return TransferBatchResult(tuple(event.event_id for event in existing), 0, len(existing))
                basis = self._require_transfer_basis(plan.basis_sha256, required=True)
                current = TransferReviewSnapshot(
                    self._transfer_candidates(
                        preferences=preferences,
                        max_day_gap=plan.max_day_gap,
                        require_pending_intents=plan.require_pending_intents,
                    ),
                    events,
                    reviews,
                    basis,
                    preferences,
                    plan.max_day_gap,
                    plan.profile_sha256,
                    require_pending_intents=plan.require_pending_intents,
                )
                if plan_unique_transfers(current) != plan:
                    raise ProfileFormatError("transfer_batch_graph_changed")
                check_cancelled()
                self._transfer_mutating = True
                consumed = self._active_consumed()
                if any(pair.outgoing.posting_date != pair.incoming.posting_date for pair in plan.pairs):
                    self._ensure_transfer_clearing()
                accounts = self._ledger_accounts()
                sequence = self.connection.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM TransferEvents").fetchone()[
                    0
                ]
                event_ids = []
                for offset, pair in enumerate(plan.pairs):
                    check_cancelled()
                    event_ids.append(
                        self._insert_validated_transfer_pair(
                            pair, reason, basis, consumed=consumed, accounts=accounts, sequence=sequence + offset
                        )
                    )
                self._transfer_mutating = False
                self._read_transfer_history()
                check_cancelled()
                self.connection.execute("COMMIT")
                return TransferBatchResult(tuple(event_ids), len(event_ids))
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def post_reviewed_transfer_selection(self, selection, *, preferences: V2Preferences, reason: str, cancelled=None):
        """Post one explicitly reviewed full-window selection atomically."""
        from parsetrail.core.v2_transfer_batch import TransferBatchCancelled, TransferBatchResult, profile_identity
        from parsetrail.core.v2_transfer_planning import (
            pair_key,
            plan_transfers,
            select_transfer_plan,
            selection_reason,
            validate_selection,
        )

        validate_selection(selection)
        plan = selection.plan
        if type(preferences) is not V2Preferences or preferences != plan.preferences:
            raise ProfileFormatError("transfer_batch_preferences_changed")
        reason = self._transfer_write_start(selection_reason(selection, reason))

        def check_cancelled():
            if cancelled is not None and cancelled():
                raise TransferBatchCancelled("transfer_batch_cancelled")

        try:
            check_cancelled()
            if profile_identity(self) != plan.profile_sha256:
                raise ProfileFormatError("transfer_batch_profile_changed")
            with self._verified_transfer_operation(cancelled):
                events, reviews = self._read_transfer_history()
                active = {
                    pair_key(event.pair): event
                    for event in events
                    if event.status == "active" and event.pair is not None
                }
                existing = tuple(active.get(pair_key(pair)) for pair in selection.pairs)
                retry = all(event is not None for event in existing)
                releasing = ()
                if retry:
                    for pair, event in zip(selection.pairs, existing, strict=True):
                        request = self.connection.execute(
                            "SELECT request_basis FROM TransferEvents WHERE event_id=?", (event.event_id,)
                        ).fetchone()[0]
                        if event.pair != pair or event.reason != reason or request != plan.basis_sha256:
                            raise ProfileFormatError("transfer_conflicts_with_prior_decision")
                    releasing = tuple(key for event in existing for key in event.entry_keys)
                    basis = plan.basis_sha256
                else:
                    basis = self._require_transfer_basis(plan.basis_sha256, required=True)
                current = TransferReviewSnapshot(
                    self._transfer_candidates(
                        preferences=preferences,
                        max_day_gap=plan.max_day_gap,
                        releasing_entry_keys=releasing,
                        require_pending_intents=plan.require_pending_intents,
                    ),
                    events,
                    reviews,
                    basis,
                    preferences,
                    plan.max_day_gap,
                    plan.profile_sha256,
                    require_pending_intents=plan.require_pending_intents,
                )
                rebuilt = plan_transfers(current, cancelled=cancelled)
                if (
                    rebuilt != plan
                    or select_transfer_plan(rebuilt, tuple(pair_key(p) for p in selection.pairs)) != selection
                ):
                    raise ProfileFormatError("transfer_planning_graph_changed")
                check_cancelled()
                if retry:
                    self.connection.execute("COMMIT")
                    return TransferBatchResult(tuple(event.event_id for event in existing), 0, len(existing))
                self._transfer_mutating = True
                consumed = self._active_consumed()
                if any(pair.outgoing.posting_date != pair.incoming.posting_date for pair in selection.pairs):
                    self._ensure_transfer_clearing()
                accounts = self._ledger_accounts()
                sequence = self.connection.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM TransferEvents").fetchone()[
                    0
                ]
                event_ids = []
                for offset, pair in enumerate(selection.pairs):
                    check_cancelled()
                    event_ids.append(
                        self._insert_validated_transfer_pair(
                            pair, reason, basis, consumed=consumed, accounts=accounts, sequence=sequence + offset
                        )
                    )
                self._transfer_mutating = False
                self._read_transfer_history()
                check_cancelled()
                self.connection.execute("COMMIT")
                return TransferBatchResult(tuple(event_ids), len(event_ids))
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def post_reviewed_transfer(
        self,
        outgoing_row_id: str,
        incoming_row_id: str,
        *,
        preferences: V2Preferences,
        reason: str,
        expected_basis_sha256: str | None = None,
        require_pending_intents: bool = False,
    ) -> str:
        if type(require_pending_intents) is not bool:
            raise ProfileFormatError("pending_transfer_match_scope_invalid")
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                active = next(
                    (
                        e
                        for e in events
                        if e.status == "active"
                        and e.pair is not None
                        and e.pair.outgoing.row_id == outgoing_row_id
                        and e.pair.incoming.row_id == incoming_row_id
                    ),
                    None,
                )
                if active is not None:
                    original_basis = self.connection.execute(
                        "SELECT request_basis FROM TransferEvents WHERE event_id=?", (active.event_id,)
                    ).fetchone()[0]
                    if active.reason != reason:
                        raise ProfileFormatError("transfer_conflicts_with_prior_decision")
                    if expected_basis_sha256 is not None and expected_basis_sha256 != original_basis:
                        self._require_transfer_basis(expected_basis_sha256)
                    self.connection.execute("COMMIT")
                    return active.event_id
                basis = self._require_transfer_basis(expected_basis_sha256)
                if require_pending_intents:
                    pair = next(
                        (
                            p
                            for p in self._transfer_candidates(
                                preferences=preferences, max_day_gap=31, require_pending_intents=True
                            )
                            if p.outgoing.row_id == outgoing_row_id and p.incoming.row_id == incoming_row_id
                        ),
                        None,
                    )
                    if pair is None:
                        raise ProfileFormatError("pending_transfer_both_designations_required")
                self._transfer_mutating = True
                event_id = self._record_transfer_event(outgoing_row_id, incoming_row_id, preferences, reason, basis)
                self._transfer_mutating = False
                self._read_transfer_history()
                self.connection.execute("COMMIT")
                return event_id
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def record_transfer_pair_review(
        self,
        outgoing_row_id: str,
        incoming_row_id: str,
        *,
        decision: Literal["dismiss", "reopen"],
        expected_basis_sha256: str,
        preferences: V2Preferences,
        reason: str,
    ) -> TransferPairReview:
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                if decision not in {"dismiss", "reopen"}:
                    raise ProfileFormatError("transfer_pair_decision_invalid")
                _events, reviews = self._read_transfer_history()
                pair = next(
                    (
                        p
                        for p in self._transfer_candidates(
                            preferences=preferences, max_day_gap=31, include_dismissed=True
                        )
                        if p.outgoing.row_id == outgoing_row_id and p.incoming.row_id == incoming_row_id
                    ),
                    None,
                )
                if pair is None:
                    raise ProfileFormatError("transfer_pair_unavailable_or_already_posted")
                context = _transfer_pair_context(pair)
                latest = next(
                    (r for r in reviews if r.context_current and _transfer_pair_context(r.pair) == context), None
                )
                if latest is not None and latest.decision == decision and latest.reason == reason:
                    request = self.connection.execute(
                        "SELECT request_basis FROM TransferPairReviews WHERE revision_id=?", (latest.revision_id,)
                    ).fetchone()[0]
                    if request == expected_basis_sha256:
                        self.connection.execute("COMMIT")
                        return latest
                basis = self._require_transfer_basis(expected_basis_sha256, required=True)
                if decision == "reopen" and (latest is None or latest.decision != "dismiss"):
                    raise ProfileFormatError("transfer_pair_not_dismissed")
                if latest is not None and latest.decision == decision:
                    raise ProfileFormatError("transfer_pair_decision_unchanged")
                revision = self.connection.execute(
                    "SELECT COALESCE(MAX(revision_id),0)+1 FROM TransferPairReviews"
                ).fetchone()[0]
                payload = _transfer_pair_payload(pair)
                checksum = _transfer_record_digest(
                    revision, outgoing_row_id, incoming_row_id, payload, context, decision, basis, reason
                )
                self.connection.execute(
                    "INSERT INTO TransferPairReviews(revision_id,outgoing_row_id,incoming_row_id,pair_payload,context_sha256,decision,request_basis,reason,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
                    (revision, outgoing_row_id, incoming_row_id, payload, context, decision, basis, reason, checksum),
                )
                saved = self._read_transfer_history()[1][0]
                self.connection.execute("COMMIT")
                return saved
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def _record_transfer_action(
        self, event: ReviewedTransferEvent, action: str, replacement: str | None, basis: str, reason: str
    ) -> None:
        checksum = _transfer_record_digest(event.event_id, event.version, action, replacement, basis, reason)
        self.connection.execute(
            "INSERT INTO TransferEventActions(event_id,action,replacement_event_id,request_basis,reason,record_sha256) VALUES (?,?,?,?,?,?)",
            (event.event_id, action, replacement, basis, reason, checksum),
        )

    def withdraw_reviewed_transfer(
        self, event_id: str, *, expected_basis_sha256: str, reason: str
    ) -> ReviewedTransferEvent:
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                event = next((e for e in events if e.event_id == event_id), None)
                if event is None:
                    raise ProfileFormatError("transfer_event_missing")
                if event.status == "cancelled":
                    action = self.connection.execute(
                        "SELECT request_basis,reason FROM TransferEventActions WHERE event_id=?", (event_id,)
                    ).fetchone()
                    if action == (expected_basis_sha256, reason):
                        self.connection.execute("COMMIT")
                        return event
                if event.status != "active":
                    raise ProfileFormatError("transfer_event_not_active")
                basis = self._require_transfer_basis(expected_basis_sha256, required=True)
                self._transfer_mutating = True
                for key in event.entry_keys:
                    payload = self.connection.execute(
                        "SELECT payload FROM JournalEntries WHERE key=?", (key,)
                    ).fetchone()[0]
                    self._retire_journal_entry(_decode_journal(payload), reason=reason)
                self._record_transfer_action(event, "cancel", None, basis, reason)
                self._transfer_mutating = False
                saved = next(e for e in self._read_transfer_history()[0] if e.event_id == event_id)
                self.connection.execute("COMMIT")
                return saved
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def replace_reviewed_transfer(
        self,
        event_id: str,
        outgoing_row_id: str,
        incoming_row_id: str,
        *,
        expected_basis_sha256: str,
        preferences: V2Preferences,
        reason: str,
    ) -> str:
        reason = self._transfer_write_start(reason)
        try:
            with self._verified_transfer_operation():
                events, _reviews = self._read_transfer_history()
                event = next((e for e in events if e.event_id == event_id), None)
                if event is None:
                    raise ProfileFormatError("transfer_event_missing")
                if event.status == "replaced":
                    replacement = next(e for e in events if e.event_id == event.replacement_event_id)
                    action = self.connection.execute(
                        "SELECT request_basis,reason FROM TransferEventActions WHERE event_id=?", (event_id,)
                    ).fetchone()
                    if (
                        action == (expected_basis_sha256, reason)
                        and replacement.status == "active"
                        and replacement.pair is not None
                        and replacement.pair.outgoing.row_id == outgoing_row_id
                        and replacement.pair.incoming.row_id == incoming_row_id
                    ):
                        self.connection.execute("COMMIT")
                        return replacement.event_id
                if event.status != "active":
                    raise ProfileFormatError("transfer_event_not_active")
                basis = self._require_transfer_basis(expected_basis_sha256, required=True)
                if event.pair is not None and (event.pair.outgoing.row_id, event.pair.incoming.row_id) == (
                    outgoing_row_id,
                    incoming_row_id,
                ):
                    raise ProfileFormatError("transfer_replacement_requires_different_pair")
                self._transfer_mutating = True
                for key in event.entry_keys:
                    payload = self.connection.execute(
                        "SELECT payload FROM JournalEntries WHERE key=?", (key,)
                    ).fetchone()[0]
                    self._retire_journal_entry(_decode_journal(payload), reason=reason)
                replacement_id = self._record_transfer_event(
                    outgoing_row_id, incoming_row_id, preferences, reason, basis
                )
                self._record_transfer_action(event, "replace", replacement_id, basis, reason)
                self._transfer_mutating = False
                self._read_transfer_history()
                self.connection.execute("COMMIT")
                return replacement_id
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._transfer_mutating = False

    def _validate_loan_history(self) -> None:
        if not self._loan_mutating:
            self._read_loan_history()

    def _loan_validate_source(self, manifest: LoanPaymentManifest, *, active: bool) -> None:
        # Keep only this manifest's admitted imports, never a decoded archive.
        # The binding check below still validates correction history and current
        # decisions, but need not decode the same immutable source a second time.
        saved_sources = {}

        def admitted_source(source_id):
            if source_id not in saved_sources:
                saved_sources[source_id] = self.load_import(source_id)
            return saved_sources[source_id]

        if manifest.bank is not None:
            self._validate_transfer_movements_source((manifest.bank,))
        for proof in manifest.components:
            saved = admitted_source(proof.source_sha256)
            row = next((r for r in _rows(saved.evidence) if r.row_id == proof.row_id), None)
            if (
                saved.evidence.parser_id != proof.parser_id
                or row is None
                or row.model_dump_json() != proof.row_evidence
                or self.connection.execute(
                    "SELECT kind,role,tracking_scope,currency FROM Accounts WHERE id=?", (proof.account_id,)
                ).fetchone()
                != ("liability", "financial", "principal_component", "USD")
            ):
                raise ProfileFormatError("loan_history_integrity")
            if isinstance(saved.evidence.payload, StatementPayload) and not any(
                a.balance_scope == "principal_component" and row in a.rows for a in saved.evidence.payload.accounts
            ):
                raise ProfileFormatError("loan_history_integrity")
        if active:
            for source_id, row_id, account_id in (
                *(
                    ((manifest.bank.source_sha256, manifest.bank.row_id, manifest.bank.account_id),)
                    if manifest.bank
                    else ()
                ),
                *((p.source_sha256, p.row_id, p.account_id) for p in manifest.components),
            ):
                evidence = admitted_source(source_id).evidence
                self._read_binding_corrections()
                bindings = self._account_bindings_for_evidence(source_id, evidence)
                if {b.row_id: b.ledger_account_id for b in bindings}.get(row_id) != account_id:
                    raise ProfileFormatError("loan_history_integrity")

    def _read_loan_history(self) -> tuple[tuple[LoanEvent, ...], tuple[LoanEventAction, ...]]:
        """Reuse fully validated history only in the owning unchanged read scope."""
        key = self._dated_value_read_key()
        cached = self._source_read_loan_history
        if key is not None and cached is not None and cached[0][0] == key[0] and cached[0][1] is key[1]:
            return cached[1]
        self._source_read_loan_history = None
        result = self._read_loan_history_uncached()
        current_key = self._dated_value_read_key()
        if key is not None and current_key is not None and current_key[0] == key[0] and current_key[1] is key[1]:
            self._source_read_loan_history = key, result
        return result

    def _read_loan_history_uncached(self) -> tuple[tuple[LoanEvent, ...], tuple[LoanEventAction, ...]]:
        """Pure persisted-shape validation; never require current reconciliation readiness."""
        if self._loan_mutating:
            return (), ()
        self._validate_journal_retirements()
        events, actions = [], []
        expected_uses, expected_derived, expected_allocations = set(), set(), set()
        expected_keys, active_uses = set(), {}
        accounts = self._ledger_accounts()
        inactive = {key for (key,) in self.connection.execute(_INACTIVE_JOURNAL_SQL)}
        action_records = {}
        try:
            for row in self.connection.execute(
                "SELECT action_id,event_id,expected_version,replacement_event_id,reason,request_basis,record_sha256,created_at FROM LoanEventActions ORDER BY action_id"
            ):
                action_id, event_id, version, replacement, reason, basis, checksum, created = row
                if (
                    type(action_id) is not int
                    or action_id <= 0
                    or any(type(v) is not str or not v for v in (event_id, version, reason, basis, checksum, created))
                    or (replacement is not None and (type(replacement) is not str or not replacement))
                    or not 0 < len(reason.strip()) <= 500
                    or re.fullmatch(r"[0-9a-f]{64}", basis) is None
                    or checksum != loan_digest(row[:6] + row[7:])
                ):
                    raise ValueError
                action_records[event_id] = row
                actions.append(LoanEventAction(action_id, event_id, version, reason, replacement, created))
            for row in self.connection.execute(
                "SELECT event_id,sequence,manifest,entry_versions,reference,reason,request_basis,record_sha256,created_at FROM LoanEvents ORDER BY sequence"
            ):
                event_id, sequence, payload, versions, reference, reason, basis, checksum, created = row
                if (
                    type(sequence) is not int
                    or sequence <= 0
                    or any(
                        type(v) is not str or not v
                        for v in (event_id, payload, versions, reference, reason, basis, checksum, created)
                    )
                    or any(not 0 < len(v.strip()) <= 500 for v in (reference, reason))
                    or re.fullmatch(r"[0-9a-f]{64}", basis) is None
                    or checksum != loan_digest(row[:7] + row[8:])
                    or event_id != f"review:loan:{sequence}:" + _digest(payload.encode())
                ):
                    raise ValueError
                manifest = decode_manifest(payload)
                entries = payment_entries(manifest, event_id, reason)
                actual_versions = json.dumps(
                    [[e.key, _digest(_journal_payload(e).encode())] for e in entries], separators=(",", ":")
                )
                if versions != actual_versions or (manifest.bank is not None and not manifest.bank.date_allowed):
                    raise ValueError
                action = action_records.get(event_id)
                if action is not None and action[2] != checksum:
                    raise ValueError
                active = action is None
                self._loan_validate_source(manifest, active=active)
                observations = (
                    {
                        manifest.bank.row_id: Observation(
                            manifest.bank.row_id,
                            manifest.bank.account_id,
                            manifest.bank.amount_minor,
                            date.fromisoformat(manifest.bank.posting_date),
                        )
                    }
                    if manifest.bank
                    else {}
                )
                for proof in manifest.components:
                    key = event_id + ":loan:" + proof.row_id
                    expected_uses.add((event_id, key, proof.row_id, proof.raw_amount_minor))
                    if proof.principal_minor:
                        oid = principal_id(event_id, proof.row_id)
                        expected_derived.add(
                            (oid, event_id, proof.row_id, proof.account_id, proof.principal_minor, proof.effective_date)
                        )
                        expected_allocations.add((key, oid, proof.principal_minor))
                        observations[oid] = Observation(
                            oid, proof.account_id, proof.principal_minor, date.fromisoformat(proof.effective_date)
                        )
                for index, entry in enumerate(entries):
                    if (
                        self.connection.execute(
                            "SELECT payload FROM JournalEntries WHERE key=?", (entry.key,)
                        ).fetchone()
                        != (_journal_payload(entry),)
                        or (entry.key in inactive) == active
                    ):
                        raise ValueError
                    expected_keys.add(entry.key)
                    indexed = self.connection.execute(
                        "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (entry.key,)
                    ).fetchall()
                    bank_entry = manifest.bank is not None and index == 0
                    if indexed != ([(manifest.bank.row_id, manifest.bank.amount_minor)] if bank_entry else []):
                        raise ValueError
                    validate_entry(
                        entry,
                        accounts,
                        observations,
                        {},
                        component_proofs=()
                        if bank_entry
                        else (manifest.components[index - (1 if manifest.bank else 0)],),
                    )
                    if action is not None and self.connection.execute(
                        "SELECT reason FROM JournalRetirements WHERE original_key=?", (entry.key,)
                    ).fetchone() != (action[4],):
                        raise ValueError
                if active:
                    for rid, amount in (
                        *(((manifest.bank.row_id, manifest.bank.amount_minor),) if manifest.bank else ()),
                        *((p.row_id, p.raw_amount_minor) for p in manifest.components),
                    ):
                        if rid in active_uses:
                            raise ValueError
                        active_uses[rid] = amount
                events.append(
                    LoanEvent(
                        event_id,
                        manifest,
                        tuple(e.key for e in entries),
                        reference,
                        reason,
                        created,
                        checksum,
                        "active" if active else "replaced" if action[3] else "cancelled",
                        action[3] if action else None,
                    )
                )
            by_id = {e.event_id: e for e in events}
            if set(action_records) - by_id.keys():
                raise ValueError
            for event in events:
                if event.replacement_event_id is not None and (
                    event.replacement_event_id not in by_id
                    or by_id[event.replacement_event_id].event_id == event.event_id
                    or list(by_id).index(event.replacement_event_id) <= list(by_id).index(event.event_id)
                ):
                    raise ValueError
            if (
                expected_uses
                != set(self.connection.execute("SELECT event_id,entry_key,row_id,amount_minor FROM LoanSourceUses"))
                or expected_derived
                != set(
                    self.connection.execute(
                        "SELECT observation_id,event_id,row_id,account_id,amount_minor,effective_date FROM DerivedFinancialObservations"
                    )
                )
                or expected_allocations
                != set(
                    self.connection.execute(
                        "SELECT entry_key,observation_id,amount_minor FROM JournalDerivedAllocations"
                    )
                )
            ):
                raise ValueError
            if {
                key
                for (key,) in self.connection.execute("SELECT key FROM JournalEntries WHERE key LIKE 'review:loan:%'")
            } != expected_keys:
                raise ValueError
            # Active raw allocations and component uses are independent, exclusive authorities.
            for rid in active_uses:
                rows = self.connection.execute(
                    f"SELECT entry_key FROM JournalAllocations WHERE row_id=? AND entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
                    (rid,),
                ).fetchall()
                expected_bank = [
                    e.entry_keys[0]
                    for e in events
                    if e.status == "active" and e.manifest.bank is not None and e.manifest.bank.row_id == rid
                ]
                if rows != [(key,) for key in expected_bank]:
                    raise ValueError
        except (TypeError, ValueError, KeyError, RecursionError, LedgerError, ValidationError):
            raise ProfileFormatError("loan_history_integrity") from None
        return tuple(reversed(events)), tuple(reversed(actions))

    def loan_history(self) -> tuple[LoanEvent, ...]:
        if self.connection.in_transaction:
            return self._read_loan_history()[0]
        self.connection.execute("BEGIN")
        try:
            self._validate_journal_retirements()
            return self._read_loan_history()[0]
        finally:
            self.connection.execute("ROLLBACK")

    def loan_actions(self) -> tuple[LoanEventAction, ...]:
        if self.connection.in_transaction:
            return self._read_loan_history()[1]
        self.connection.execute("BEGIN")
        try:
            self._validate_journal_retirements()
            return self._read_loan_history()[1]
        finally:
            self.connection.execute("ROLLBACK")

    def loan_source_links(self) -> tuple[LoanSourceLink, ...]:
        return tuple(
            LoanSourceLink(
                e.event_id,
                e.event_id + ":loan:" + p.row_id,
                p.row_id,
                p.source_sha256,
                p.account_id,
                p.activity_date,
                p.effective_date,
                p.date_provenance,
                p.raw_amount_minor,
                principal_id(e.event_id, p.row_id) if p.principal_minor else None,
                p.principal_minor,
                p.interest_minor,
                e.status == "active",
                p,
            )
            for e in self.loan_history()
            for p in e.manifest.components
        )

    def _loan_component_rows(
        self,
        preferences: V2Preferences,
        releasing: tuple[str, ...] = (),
        *,
        source_sha256: str | None = None,
        row_ids: tuple[str, ...] | None = None,
    ) -> tuple[LoanComponentReviewRow, ...]:
        if type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool:
            raise ProfileFormatError("loan_preferences_invalid")
        used = self._active_consumed()
        for key in releasing:
            for rid, amount in self.connection.execute(
                "SELECT row_id,amount_minor FROM LoanSourceUses WHERE entry_key=?", (key,)
            ):
                used[rid] = used.get(rid, 0) - amount
        accounts = {a.id: a for a in self.financial_accounts()}
        result = []
        if row_ids is not None:
            source_ids = tuple(
                sorted(
                    {
                        saved[0]
                        for row_id in row_ids
                        if (
                            saved := self.connection.execute(
                                "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (row_id,)
                            ).fetchone()
                        )
                        is not None
                    }
                )
            )
        else:
            source_ids = (source_sha256,) if source_sha256 is not None else self.source_ids()
        for source_id in source_ids:
            evidence = self.load_import(source_id).evidence
            if evidence.parser_id not in LOAN_PARSERS:
                continue
            bindings = {b.row_id: b.ledger_account_id for b in self.account_bindings(source_id)}
            for row in _rows(evidence):
                if row_ids is not None and row.row_id not in row_ids:
                    continue
                blockers, proof = [], None
                account = accounts.get(bindings.get(row.row_id))
                if account is None:
                    blockers.append("loan_account_assignment_required")
                elif account.kind != "liability" or account.tracking_scope != "principal_component":
                    blockers.append("loan_principal_scope_required")
                else:
                    try:
                        proof = component_proof(
                            row,
                            source_sha256=source_id,
                            parser_id=evidence.parser_id,
                            account_id=account.id,
                            account_name=account.name,
                        )
                    except (TypeError, ValueError):
                        blockers.append("loan_component_unsupported")
                if used.get(row.row_id, 0):
                    blockers.append("loan_source_already_used")
                if not preferences.allow_assumed_posting_dates:
                    blockers.append("loan_assumed_date_disabled")
                result.append(
                    LoanComponentReviewRow(
                        row.row_id,
                        source_id,
                        row.description.text,
                        row.amount.minor,
                        proof,
                        not blockers,
                        tuple(blockers),
                        row.date.iso,
                        account.id if account else None,
                        account.name if account else None,
                        account.tracking_scope if account else None,
                        row.model_dump_json(),
                    )
                )
        # One exact overlap pass for the whole unchanged read/write snapshot.
        # Rebuilding it for every historic loan row made each imported payment
        # repeatedly scan the growing archive.
        blocks = self.source_overlap_posting_blocks(tuple(row.row_id for row in result)) if result else {}
        return tuple(
            replace(row, eligible=False, blockers=(*row.blockers, "source_overlap_review_required"))
            if row.row_id in blocks
            else row
            for row in result
        )

    def loan_document_snapshot(self, preferences, *, source_sha256, cancelled=None):
        from parsetrail.core.v2_loan_document import snapshot

        return snapshot(self, preferences, source_sha256=source_sha256, cancelled=cancelled)

    def loan_review_snapshot(
        self, preferences: V2Preferences, *, source_sha256: str | None = None, replacing_event_id: str | None = None
    ) -> LoanReviewSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("loan_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_transfer_operation(), self._verified_source_operation(retained_sources=frozenset()):
                history, actions = self._read_loan_history()
                event = next((e for e in history if e.event_id == replacing_event_id and e.status == "active"), None)
                if replacing_event_id is not None and event is None:
                    raise ProfileFormatError("loan_event_not_active")
                releasing = event.entry_keys if event else ()
                rows = (
                    self._loan_component_rows(preferences, releasing)
                    if source_sha256 is None
                    else self._loan_component_rows(preferences, releasing, source_sha256=source_sha256)
                )
                bank = tuple(
                    m
                    for m in self._transfer_movements(preferences, releasing)
                    if m.account_kind == "asset" and m.amount_minor < 0
                )
                return LoanReviewSnapshot(
                    bank,
                    tuple(r for r in rows if source_sha256 is None or r.source_sha256 == source_sha256),
                    history,
                    self._source_overlap_basis(),
                    actions,
                    self.financial_accounts(),
                )
        finally:
            self.connection.execute("ROLLBACK")

    @staticmethod
    def _loan_request(bank_row_id: str | None, loan_row_ids: tuple[str, ...]) -> tuple[str | None, tuple[str, ...]]:
        if (
            (bank_row_id is not None and type(bank_row_id) is not str)
            or type(loan_row_ids) is not tuple
            or not 1 <= len(loan_row_ids) <= 32
            or any(type(r) is not str for r in loan_row_ids)
            or len(set(loan_row_ids)) != len(loan_row_ids)
        ):
            raise ProfileFormatError("loan_selection_invalid")
        return bank_row_id, tuple(sorted(loan_row_ids))

    def _loan_build(self, request, preferences, releasing=()) -> LoanPaymentManifest:
        bank_id, row_ids = request
        rows = {r.row_id: r for r in self._loan_component_rows(preferences, releasing, row_ids=row_ids)}
        bank = (
            {}
            if bank_id is None
            else {
                m.row_id: m
                for m in self._transfer_movements(preferences, releasing)
                if m.account_kind == "asset" and m.amount_minor < 0
            }
        )
        try:
            if any(not rows[rid].eligible for rid in row_ids) or (
                bank_id is not None and not bank[bank_id].date_allowed
            ):
                raise ProfileFormatError("loan_selection_unavailable_or_date_disabled")
            manifest = LoanPaymentManifest(
                bank[bank_id] if bank_id is not None else None, tuple(rows[rid].proof for rid in row_ids)
            )
            validate_manifest(manifest)
            manifest_payload(manifest)
            self._loan_validate_source(manifest, active=True)
            return manifest
        except (KeyError, TypeError, ValueError):
            raise ProfileFormatError("loan_selection_unavailable_or_component_mismatch") from None

    def _loan_accounts(self, *, interest: bool, materialize: bool) -> dict[str, LedgerAccount]:
        if materialize:
            self._ensure_transfer_clearing()
            if interest:
                self.ensure_builtin_category("builtin:loan-interest")
        accounts = self._ledger_accounts()
        accounts.setdefault(
            "internal:transfer-clearing:USD",
            LedgerAccount("internal:transfer-clearing:USD", "Transfer clearing", AccountKind.ASSET, purpose="clearing"),
        )
        if interest:
            accounts.setdefault(
                "builtin:loan-interest", LedgerAccount("builtin:loan-interest", "Loan interest", AccountKind.EXPENSE)
            )
        return accounts

    def _loan_validate_entries(self, manifest, entries, accounts) -> None:
        observations = (
            {
                manifest.bank.row_id: Observation(
                    manifest.bank.row_id,
                    manifest.bank.account_id,
                    manifest.bank.amount_minor,
                    date.fromisoformat(manifest.bank.posting_date),
                )
            }
            if manifest.bank
            else {}
        )
        for proof in manifest.components:
            if proof.principal_minor:
                oid = principal_id(entries[0].event_id, proof.row_id)
                observations[oid] = Observation(
                    oid, proof.account_id, proof.principal_minor, date.fromisoformat(proof.effective_date)
                )
        for index, entry in enumerate(entries):
            validate_entry(
                entry,
                accounts,
                observations,
                {},
                component_proofs=()
                if manifest.bank is not None and index == 0
                else (manifest.components[index - (1 if manifest.bank else 0)],),
            )

    def loan_payment_preview(
        self,
        bank_row_id: str | None,
        loan_row_ids: tuple[str, ...],
        *,
        preferences: V2Preferences,
        replacing_event_id: str | None = None,
        expected_basis_sha256: str | None = None,
    ) -> LoanPaymentPreview:
        request = self._loan_request(bank_row_id, loan_row_ids)
        if self.connection.in_transaction:
            raise ProfileFormatError("loan_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            basis = self._source_overlap_basis()
            if expected_basis_sha256 is not None and expected_basis_sha256 != basis:
                raise ProfileFormatError("loan_changed_since_selection")
            event = next(
                (e for e in self._read_loan_history()[0] if e.event_id == replacing_event_id and e.status == "active"),
                None,
            )
            if replacing_event_id is not None and event is None:
                raise ProfileFormatError("loan_event_not_active")
            manifest = self._loan_build(request, preferences, event.entry_keys if event else ())
            entries = payment_entries(manifest, "preview:loan", "Preview only")
            self._loan_validate_entries(
                manifest, entries, self._loan_accounts(interest=bool(manifest.interest_minor), materialize=False)
            )
            return LoanPaymentPreview(manifest, entries, basis)
        finally:
            self.connection.execute("ROLLBACK")

    def _loan_write_start(self, reason: str, reference: str | None = None) -> str:
        self._require_writable()
        if (
            type(reason) is not str
            or not 0 < len(reason.strip()) <= 500
            or (reference is not None and (type(reference) is not str or not 0 < len(reference.strip()) <= 500))
        ):
            raise ProfileFormatError("loan_reason_reference_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("loan_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        return reason.strip()

    def _loan_require_basis(self, basis: str) -> None:
        if (
            type(basis) is not str
            or re.fullmatch(r"[0-9a-f]{64}", basis) is None
            or basis != self._source_overlap_basis()
        ):
            raise ProfileFormatError("loan_changed_since_selection")

    def _loan_record(self, manifest, *, reference, reason, basis) -> str:
        accounts = self._loan_accounts(interest=bool(manifest.interest_minor), materialize=True)
        sequence = self.connection.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM LoanEvents").fetchone()[0]
        payload = manifest_payload(manifest)
        event_id = f"review:loan:{sequence}:" + _digest(payload.encode())
        entries = payment_entries(manifest, event_id, reason)
        self._loan_validate_entries(manifest, entries, accounts)
        versions = json.dumps([[e.key, _digest(_journal_payload(e).encode())] for e in entries], separators=(",", ":"))
        created = self.connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
        values = (event_id, sequence, payload, versions, reference, reason, basis)
        checksum = loan_digest(values + (created,))
        self.connection.execute("INSERT INTO LoanEvents VALUES (?,?,?,?,?,?,?,?,?)", values + (checksum, created))
        for index, entry in enumerate(entries):
            self.connection.execute(
                "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
            )
            if manifest.bank is not None and index == 0:
                self.connection.execute(
                    "INSERT INTO JournalAllocations VALUES (?,?,?)",
                    (entry.key, manifest.bank.row_id, manifest.bank.amount_minor),
                )
                continue
            proof = manifest.components[index - (1 if manifest.bank else 0)]
            self.connection.execute(
                "INSERT INTO LoanSourceUses VALUES (?,?,?,?)",
                (event_id, entry.key, proof.row_id, proof.raw_amount_minor),
            )
            if proof.principal_minor:
                oid = principal_id(event_id, proof.row_id)
                self.connection.execute(
                    "INSERT INTO DerivedFinancialObservations VALUES (?,?,?,?,?,?)",
                    (oid, event_id, proof.row_id, proof.account_id, proof.principal_minor, proof.effective_date),
                )
                self.connection.execute(
                    "INSERT INTO JournalDerivedAllocations VALUES (?,?,?)", (entry.key, oid, proof.principal_minor)
                )
        return event_id

    def post_reviewed_loan_payment(
        self,
        bank_row_id: str | None,
        loan_row_ids: tuple[str, ...],
        *,
        expected_basis_sha256: str,
        preferences: V2Preferences,
        reference: str,
        reason: str,
    ) -> LoanEvent:
        request = self._loan_request(bank_row_id, loan_row_ids)
        reason = self._loan_write_start(reason, reference)
        try:
            for event in self._read_loan_history()[0]:
                prior_basis = self.connection.execute(
                    "SELECT request_basis FROM LoanEvents WHERE event_id=?", (event.event_id,)
                ).fetchone()[0]
                if (
                    prior_basis == expected_basis_sha256
                    and (
                        event.manifest.bank.row_id if event.manifest.bank else None,
                        tuple(p.row_id for p in event.manifest.components),
                    )
                    == request
                    and event.reason == reason
                    and event.reference == reference.strip()
                ):
                    self.connection.execute("COMMIT")
                    return event
            self._loan_require_basis(expected_basis_sha256)
            manifest = self._loan_build(request, preferences)
            self._loan_mutating = True
            event_id = self._loan_record(
                manifest, reference=reference.strip(), reason=reason, basis=expected_basis_sha256
            )
            self._loan_mutating = False
            saved = next(e for e in self._read_loan_history()[0] if e.event_id == event_id)
            self.connection.execute("COMMIT")
            return saved
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._loan_mutating = False

    def _loan_record_action(self, event, *, replacement, reason, basis) -> None:
        action_id = self.connection.execute("SELECT COALESCE(MAX(action_id),0)+1 FROM LoanEventActions").fetchone()[0]
        created = self.connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
        values = (action_id, event.event_id, event.version, replacement, reason, basis)
        self.connection.execute(
            "INSERT INTO LoanEventActions VALUES (?,?,?,?,?,?,?,?)",
            values + (loan_digest(values + (created,)), created),
        )

    def withdraw_reviewed_loan(self, event_id: str, *, expected_event_version: str, reason: str) -> LoanEventAction:
        reason = self._loan_write_start(reason)
        try:
            events, actions = self._read_loan_history()
            receipt = next(
                (
                    a
                    for a in actions
                    if a.event_id == event_id
                    and a.expected_event_version == expected_event_version
                    and a.reason == reason
                    and a.replacement_event_id is None
                ),
                None,
            )
            if receipt:
                self.connection.execute("COMMIT")
                return receipt
            event = next((e for e in events if e.event_id == event_id), None)
            if event is None or event.status != "active" or event.version != expected_event_version:
                raise ProfileFormatError("loan_event_changed_since_selection")
            from parsetrail.core.v2_resolution import require_unmatched

            require_unmatched(self, event_id)
            basis = self._source_overlap_basis()
            self._loan_mutating = True
            for key in event.entry_keys:
                self._retire_journal_entry(
                    _decode_journal(
                        self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (key,)).fetchone()[0]
                    ),
                    reason=reason,
                )
            self._loan_record_action(event, replacement=None, reason=reason, basis=basis)
            self._loan_mutating = False
            receipt = self._read_loan_history()[1][0]
            self.connection.execute("COMMIT")
            return receipt
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._loan_mutating = False

    def replace_reviewed_loan(
        self,
        event_id: str,
        bank_row_id: str | None,
        loan_row_ids: tuple[str, ...],
        *,
        expected_event_version: str,
        expected_basis_sha256: str,
        preferences: V2Preferences,
        reference: str,
        reason: str,
    ) -> LoanEvent:
        request = self._loan_request(bank_row_id, loan_row_ids)
        reason = self._loan_write_start(reason, reference)
        try:
            events, actions = self._read_loan_history()
            receipt = next(
                (
                    a
                    for a in actions
                    if a.event_id == event_id
                    and a.expected_event_version == expected_event_version
                    and a.reason == reason
                    and a.replacement_event_id
                ),
                None,
            )
            if receipt:
                result = next(e for e in events if e.event_id == receipt.replacement_event_id)
                basis = self.connection.execute(
                    "SELECT request_basis FROM LoanEventActions WHERE action_id=?", (receipt.action_id,)
                ).fetchone()[0]
                if (
                    (
                        result.manifest.bank.row_id if result.manifest.bank else None,
                        tuple(p.row_id for p in result.manifest.components),
                    )
                    == request
                    and result.reference == reference.strip()
                    and expected_basis_sha256 == basis
                ):
                    self.connection.execute("COMMIT")
                    return result
            event = next((e for e in events if e.event_id == event_id), None)
            if event is None or event.status != "active" or event.version != expected_event_version:
                raise ProfileFormatError("loan_event_changed_since_selection")
            from parsetrail.core.v2_resolution import require_unmatched

            require_unmatched(self, event_id)
            self._loan_require_basis(expected_basis_sha256)
            manifest = self._loan_build(request, preferences, event.entry_keys)
            self._loan_mutating = True
            for key in event.entry_keys:
                self._retire_journal_entry(
                    _decode_journal(
                        self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (key,)).fetchone()[0]
                    ),
                    reason=reason,
                )
            replacement = self._loan_record(
                manifest, reference=reference.strip(), reason=reason, basis=expected_basis_sha256
            )
            self._loan_record_action(event, replacement=replacement, reason=reason, basis=expected_basis_sha256)
            self._loan_mutating = False
            result = next(e for e in self._read_loan_history()[0] if e.event_id == replacement)
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        finally:
            self._loan_mutating = False

    def _journal_entries_in_period(self, start: date, end: date):
        self._validate_journal_retirements()
        self._validate_opening_decision_histories()
        self._validate_transfer_history()
        self._validate_source_interpretation_history()
        self._validate_common_journal_read()
        if type(start) is not date or type(end) is not date or start >= end:
            raise ProfileFormatError("report_period_invalid")
        for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries"):
            entry = _decode_journal(payload)
            if start <= entry.posting_date < end:
                yield entry

    def _unallocated_activity_counts(self) -> tuple[int, int]:
        consumed = self._active_consumed()
        rows = tuple(
            (rid, source)
            for rid, source, amount in self.connection.execute(
                "SELECT row_id,source_sha256,amount_minor FROM SourceObservations WHERE row_role='activity'"
            )
            if consumed.get(rid, 0) != amount
        )
        return len(rows), len({source for _rid, source in rows})

    def reviewed_category_summary(
        self, *, kind: Literal["expense", "income"], start: date, end: date
    ) -> ReviewedCategorySummary:
        """Summarize reviewed category postings in the category's natural direction."""
        if kind not in {"expense", "income"}:
            raise ProfileFormatError("report_category_kind_invalid")
        categories = {category.id: category for category in self.category_accounts() if category.kind == kind}
        totals = dict.fromkeys(categories, 0)
        excluded_unreviewed = 0
        reviewed_entry_count = 0
        direction = 1 if kind == "expense" else -1
        for entry in self._journal_entries_in_period(start, end):
            if not entry.reviewed:
                excluded_unreviewed += any(posting.account_id in totals for posting in entry.postings)
                continue
            reviewed_entry_count += any(posting.account_id in totals for posting in entry.postings)
            for posting in entry.postings:
                if posting.account_id in totals:
                    totals[posting.account_id] += direction * posting.amount_minor
        unresolved_rows, unresolved_sources = self._unallocated_activity_counts()
        from parsetrail.core.v2_resolution import unmatched_items

        return ReviewedCategorySummary(
            start,
            end,
            kind,
            tuple(
                ReviewedCategoryTotal(category_id, category.name, totals[category_id])
                for category_id, category in categories.items()
            ),
            sum(totals.values()),
            unresolved_rows,
            unresolved_sources,
            excluded_unreviewed,
            reviewed_entry_count,
            len(unmatched_items(self, start=start, end=end)),
        )

    def monthly_budget_summary(self, month: date) -> MonthlyBudgetSummary:
        """Compare effective expense targets with reviewed spending in a whole month."""
        self._budget_month(month)
        if month.year == 9999 and month.month == 12:
            raise ProfileFormatError("report_period_invalid")
        next_month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        spending = self.reviewed_category_summary(kind="expense", start=month, end=next_month)
        targets = {target.category_id: target for target in self.category_budget_targets(month)}
        rows = tuple(
            MonthlyBudgetRow(
                category.category_id,
                category.name,
                targets[category.category_id].amount_minor,
                targets[category.category_id].effective_month,
                category.amount_minor,
                (
                    targets[category.category_id].amount_minor - category.amount_minor
                    if targets[category.category_id].amount_minor is not None
                    else None
                ),
            )
            for category in spending.categories
        )
        return MonthlyBudgetSummary(
            month,
            rows,
            sum(row.target_minor for row in rows if row.target_minor is not None)
            if all(row.target_minor is not None for row in rows)
            else None,
            spending.total_minor,
            spending.activity_rows_without_full_allocation,
            spending.sources_with_incomplete_activity,
            spending.excluded_unreviewed_entries,
            spending.unresolved_transfer_count,
        )

    def financial_journal_summary(self, *, start: date, end: date) -> FinancialJournalSummary:
        """Show reviewed account postings, keeping openings apart from period activity."""
        accounts = {account.id: account for account in self.active_financial_accounts()}
        nonopening = dict.fromkeys(accounts, 0)
        opening = dict.fromkeys(accounts, 0)
        opening_seen: set[str] = set()
        excluded_unreviewed = 0
        opening_keys = self._opening_journal_keys()
        for entry in self._journal_entries_in_period(start, end):
            financial_postings = tuple(
                posting for posting in entry.postings if self.canonical_account_id(posting.account_id) in accounts
            )
            if not entry.reviewed:
                excluded_unreviewed += bool(financial_postings)
                continue
            target = opening if entry.key in opening_keys else nonopening
            for posting in financial_postings:
                target[self.canonical_account_id(posting.account_id)] += posting.amount_minor
                if entry.key in opening_keys:
                    opening_seen.add(self.canonical_account_id(posting.account_id))
        unresolved_rows, unresolved_sources = self._unallocated_activity_counts()
        from parsetrail.core.v2_resolution import unmatched_items

        return FinancialJournalSummary(
            start,
            end,
            tuple(
                FinancialJournalMovement(
                    account_id,
                    account.name,
                    account.kind,
                    nonopening[account_id],
                    opening[account_id] if account_id in opening_seen else None,
                )
                for account_id, account in accounts.items()
            ),
            unresolved_rows,
            unresolved_sources,
            excluded_unreviewed,
            len(unmatched_items(self, start=start, end=end)),
        )

    def account_positions(self, *, as_of: date) -> AccountPositionsSummary:
        """Read current reviewed books through an inclusive accounting-date cutoff.

        Positions are opening-based journal amounts, never certified bank balances.
        Pending evidence counts cover all saved dates and include supporting repeats.
        Each history uses deterministic date/key order; same-day running totals do
        not imply intraday source timing. Corrections restate accounting-date history,
        rather than reconstructing what the user knew at a past date.
        """
        if type(as_of) is not date:
            raise ProfileFormatError("report_as_of_invalid")
        if self.connection.in_transaction:
            raise ProfileFormatError("positions_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            return self._account_positions(as_of)
        finally:
            self.connection.execute("ROLLBACK")

    def _account_positions(self, as_of: date) -> AccountPositionsSummary:
        self._validate_journal_retirements()
        self._validate_opening_decision_histories()
        self._validate_common_journal_read()
        accounts = self.active_financial_accounts()
        entries = tuple(
            sorted(
                (
                    _decode_journal(payload)
                    for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries")
                ),
                key=lambda entry: (entry.posting_date, entry.key),
            )
        )
        originals, reversals, replacements = set(), set(), set()
        for original, reversal, replacement in self.connection.execute(
            "SELECT original_key,reversal_key,replacement_key FROM JournalCorrections"
        ):
            originals.add(original)
            reversals.add(reversal)
            replacements.add(replacement)
        retired = dict(self.connection.execute("SELECT original_key,reversal_key FROM JournalRetirements"))
        retirement_reversals = set(retired.values())
        inactive = self._inactive_journal_keys()
        consumed = self._active_consumed()
        pending = dict.fromkeys((account.id for account in accounts), 0)
        latest_activity: dict[str, date] = {}
        unbound = 0
        counted_sources = set()

        def collect_pending(source_id, evidence, effective_bindings):
            nonlocal unbound
            counted_sources.add(source_id)
            bindings = {binding.row_id: binding.ledger_account_id for binding in effective_bindings}
            for row in _rows(evidence):
                if row.row_role != "activity":
                    continue
                account_id = self.canonical_account_id(bindings.get(row.row_id))
                if account_id not in pending:
                    unbound += 1
                    continue
                if row.date.iso is not None:
                    observed = date.fromisoformat(row.date.iso)
                    latest_activity[account_id] = max(latest_activity.get(account_id, observed), observed)
                if row.row_id not in consumed or consumed[row.row_id] != row.amount.minor:
                    pending[account_id] += 1

        coverage = self.statement_coverage()
        checks, reconciliation_unavailable = self._available_reconciliation_checks(_source_consumer=collect_pending)
        # An unavailable multi-section reconciliation can return before building
        # its overlap inventory. Pending evidence must still cover every source.
        if len(counted_sources) != len(self.source_ids()):
            for source_id, saved, bindings in self._iter_verified_bound_imports():
                if source_id not in counted_sources:
                    collect_pending(source_id, saved.evidence, bindings)
        saved_checks = self._reconciliation_history(checks)
        result = []
        for account in accounts:
            decision = self.opening_decision(self.effective_opening_account_id(account.id))
            if decision is None:
                status = "missing"
            elif decision.state == "withdrawn":
                status = "withdrawn"
            elif decision.stale:
                status = "stale"
            elif decision.cutoff_date > as_of:
                status = "future"
            elif any(
                entry.key != decision.entry_key
                and entry.key not in inactive
                and entry.posting_date <= decision.cutoff_date
                and any(self.canonical_account_id(posting.account_id) == account.id for posting in entry.postings)
                for entry in entries
            ):
                status = "conflict"
            elif any(
                self._manual_opening_history_conflict(member, decision.cutoff_date)
                for member in self.account_members(account.id)
                if member != decision.account_id
            ):
                status = "conflict"
            else:
                status = "valid"
            history = []
            recorded = 0
            excluded = 0
            for entry in entries:
                if entry.posting_date > as_of:
                    continue
                postings = tuple(
                    posting for posting in entry.postings if self.canonical_account_id(posting.account_id) == account.id
                )
                if not postings:
                    continue
                if not entry.reviewed:
                    excluded += 1
                    continue
                change = sum(posting.amount_minor for posting in postings)
                recorded += change
                role = None
                if entry.key in originals:
                    role = "superseded_replacement" if entry.key in replacements else "original"
                elif entry.key in reversals:
                    role = "reversal"
                elif entry.key in replacements:
                    role = "replacement"
                if entry.key in retired:
                    role = "retired"
                elif entry.key in retirement_reversals:
                    role = "retirement_reversal"
                history.append(
                    AccountPositionHistoryRow(
                        entry.posting_date,
                        entry.key,
                        entry.event_id,
                        entry.description,
                        entry.origin,
                        change,
                        recorded,
                        recorded if status == "valid" and entry.posting_date >= decision.cutoff_date else None,
                        role,
                    )
                )
            sections = tuple(
                section for section in coverage if self.canonical_account_id(section.account_id) == account.id
            )
            source_cutoff = max((section.period_end for section in sections), default=None)
            warnings = []
            if reconciliation_unavailable is not None:
                warnings.append("live_reconciliation_unavailable")
            if not sections:
                warnings.append("no_statement_coverage")
            if any(
                section.period_start is not None
                and section.period_start <= as_of
                and section.relation_to_known_periods == "gap"
                for section in sections
            ):
                warnings.append("source_period_gap")
            if any(
                section.period_start is not None
                and section.period_start <= as_of
                and section.relation_to_known_periods == "overlap"
                for section in sections
            ):
                warnings.append("source_period_overlap")
            if any(not section.capture_verified for section in sections):
                warnings.append("source_capture_incomplete")
            if source_cutoff is not None and source_cutoff < as_of:
                warnings.append("source_cutoff_before_as_of")
            if source_cutoff is not None and source_cutoff > as_of:
                warnings.append("source_period_extends_after_as_of")
            live_cutoff = max(
                (
                    check.period_end
                    for check in checks
                    if status == "valid"
                    and self.canonical_account_id(check.account_id) == account.id
                    and check.reconciled
                    and check.posted_interpretations_reviewed
                    and check.period_end <= as_of
                ),
                default=None,
            )
            lifecycle = self._account_lifecycle_at(account.id, as_of)
            closed = lifecycle is not None and lifecycle.state == "closed"
            value_status, latest_value, current_values = self._dated_value_point(account.id, as_of)
            result.append(
                AccountPosition(
                    account.id,
                    account.name,
                    account.kind,
                    "USD",
                    recorded,
                    recorded if status == "valid" else None,
                    status,
                    decision.cutoff_date if decision is not None else None,
                    decision.amount_minor if decision is not None else None,
                    source_cutoff,
                    latest_activity.get(account.id),
                    pending[account.id],
                    excluded,
                    live_cutoff,
                    tuple(warnings),
                    tuple(history),
                    max(
                        (
                            saved.cutoff_date
                            for saved in saved_checks
                            if self.canonical_account_id(saved.account_id) == account.id and saved.cutoff_date <= as_of
                        ),
                        default=None,
                    ),
                    max(
                        (
                            saved.cutoff_date
                            for saved in saved_checks
                            if self.canonical_account_id(saved.account_id) == account.id
                            and saved.cutoff_date <= as_of
                            and not saved.stale
                        ),
                        default=None,
                    ),
                    account.tracking_scope,
                    decision.origin if decision is not None else None,
                    latest_value,
                    lifecycle,
                    recorded if closed else None,
                    closed and status != "valid",
                    as_of if closed else None,
                    value_status,
                    current_values if value_status == "conflict" else (),
                    current_values,
                )
            )
        unresolved_rows, unresolved_sources = self._unallocated_activity_counts()
        clearing = sum(
            posting.amount_minor
            for entry in entries
            if entry.reviewed and entry.posting_date <= as_of
            for posting in entry.postings
            if posting.account_id == "internal:transfer-clearing:USD"
        )
        from parsetrail.core.v2_resolution import unmatched_items

        unmatched = unmatched_items(self, as_of=as_of)
        return AccountPositionsSummary(
            as_of,
            "USD",
            tuple(result),
            unbound,
            unresolved_rows,
            unresolved_sources,
            clearing,
            len(unmatched),
            unmatched,
        )

    def reviewed_journal_export(self, *, start: date, end: date) -> ReviewedJournalExport:
        """Read active reviewed entries with posting and source provenance for export."""
        period_entries = tuple(self._journal_entries_in_period(start, end))
        action_history, repair_history = self._read_source_interpretation_history()
        period_keys = {entry.key for entry in period_entries}
        source_actions = tuple(action for action in action_history if action.entry_key in period_keys)
        repeat_repairs = tuple(repair for repair in repair_history if repair.redundant_entry_key in period_keys)
        settlements = tuple(
            event
            for event in self._read_transfer_history()[0]
            if event.pair is None and any(key in period_keys for key in event.entry_keys)
        )
        dated_values = tuple(v for v in self._read_dated_values() if start <= v.value_date < end)
        dated_withdrawals = tuple(v.withdrawal for v in dated_values if v.withdrawal is not None)
        period_events = {entry.event_id for entry in period_entries}
        transfer_actions = tuple(
            JournalExportTransferAction(*row)
            for row in self.connection.execute(
                "SELECT event_id,action,replacement_event_id,reason,created_at FROM TransferEventActions ORDER BY created_at,event_id"
            )
            if row[0] in period_events
        )
        corrections = tuple(
            JournalExportCorrection(original_key, reversal_key, replacement_key, reason, created_at)
            for original_key, reversal_key, replacement_key, reason, created_at, payload in self.connection.execute(
                "SELECT c.original_key,c.reversal_key,c.replacement_key,c.reason,c.created_at,e.payload "
                "FROM JournalCorrections c JOIN JournalEntries e ON e.key=c.original_key "
                "ORDER BY c.created_at,c.original_key"
            )
            if start <= _decode_journal(payload).posting_date < end
        )
        retirements = tuple(
            JournalExportRetirement(original, reversal, reason, created)
            for original, reversal, reason, created, payload in self.connection.execute(
                "SELECT r.original_key,r.reversal_key,r.reason,r.created_at,e.payload "
                "FROM JournalRetirements r JOIN JournalEntries e ON e.key=r.original_key "
                "ORDER BY r.created_at,r.original_key"
            )
            if start <= _decode_journal(payload).posting_date < end
        )
        inactive = self._inactive_journal_keys()
        opening_keys = self._opening_journal_keys()
        entries = tuple(
            sorted(
                (
                    entry
                    for entry in period_entries
                    if entry.reviewed and entry.key not in opening_keys and entry.key not in inactive
                ),
                key=lambda entry: (entry.posting_date, entry.key),
            )
        )
        accounts = tuple(
            JournalExportAccount(*row)
            for row in self.connection.execute("SELECT id,name,kind FROM Accounts ORDER BY id")
        )
        account_ids = {account.id for account in accounts}
        if any(posting.account_id not in account_ids for entry in entries for posting in entry.postings):
            raise ProfileFormatError("journal_export_account_missing")
        source_rows = tuple(
            self.connection.execute("SELECT row_id,source_sha256 FROM SourceObservations ORDER BY row_id")
        )
        source_ids = {row_id for row_id, _source_id in source_rows}
        source_ids.update(
            row[0] for row in self.connection.execute("SELECT observation_id FROM DerivedFinancialObservations")
        )
        if any(
            allocation.observation_id not in source_ids
            for entry in entries
            for posting in entry.postings
            for allocation in posting.allocations
        ):
            raise ProfileFormatError("journal_export_source_row_missing")
        unresolved_rows, unresolved_sources = self._unallocated_activity_counts()
        from parsetrail.core.v2_origination import history as origination_history
        from parsetrail.core.v2_origination import value_history
        from parsetrail.core.v2_resolution import validate_history as resolution_history
        from parsetrail.core.v2_review_decisions import zero_history

        resolution_items, resolution_links = resolution_history(self)
        matched_ids = {
            identity
            for link in resolution_links
            if link.status == "active"
            for identity in (link.outgoing_id, link.incoming_id)
        }
        resolution_items = tuple(
            replace(item, status="matched") if item.id in matched_ids else item for item in resolution_items
        )
        return ReviewedJournalExport(
            start,
            end,
            entries,
            accounts,
            source_rows,
            corrections,
            unresolved_rows,
            unresolved_sources,
            sum(not entry.reviewed for entry in period_entries),
            sum(entry.reviewed and entry.key in opening_keys for entry in period_entries),
            retirements,
            transfer_actions,
            source_actions,
            repeat_repairs,
            settlements,
            dated_values,
            dated_withdrawals,
            self._read_loan_history()[0],
            self._read_loan_history()[1],
            self.loan_source_links(),
            resolution_items,
            resolution_links,
            origination_history(self),
            zero_history(self),
            value_history(self),
            tuple(self.account_consolidation_history()),
        )

    def _insert_reviewed_category(
        self,
        entry: JournalEntry,
        row_id: str,
        financial_id: str,
        amount: int,
        accounts: dict[str, LedgerAccount],
        *,
        refusal_prefix: str,
        expected_basis_sha256: str | None = None,
    ) -> str:
        payload = _journal_payload(entry)
        prior = self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (entry.key,)).fetchone()
        if prior is not None:
            if entry.key in self._inactive_journal_keys():
                active = self.connection.execute(
                    f"SELECT e.payload FROM JournalAllocations a JOIN JournalEntries e ON e.key=a.entry_key WHERE a.row_id=? AND a.entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})",
                    (row_id,),
                ).fetchall()
                if active:
                    current = _decode_journal(active[0][0])
                    if (
                        len(active) == 1
                        and current.key.startswith(entry.key + ":repost:")
                        and _journal_payload(replace(entry, key=current.key)) == active[0][0]
                    ):
                        return current.key
                    raise ProfileFormatError(f"{refusal_prefix}_already_corrected")
                generation = self.connection.execute(
                    "SELECT MAX(action_id) FROM SourceInterpretationActions WHERE row_id=?", (row_id,)
                ).fetchone()[0]
                if generation is None:
                    raise ProfileFormatError(f"{refusal_prefix}_already_corrected")
                entry = replace(entry, key=entry.key + f":repost:{generation}")
                payload = _journal_payload(entry)
            else:
                if prior[0] != payload:
                    raise ProfileFormatError(f"{refusal_prefix}_conflicts_with_prior_entry")
                return entry.key
        self._require_source_interpretation_basis(expected_basis_sha256)
        self._require_no_pending_transfer(row_id)
        self._require_source_overlap_postable((row_id,))
        validate_entry(
            entry,
            accounts,
            {row_id: Observation(row_id, financial_id, amount, entry.posting_date)},
            self._active_consumed(),
        )
        self.connection.execute("INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, payload))
        self.connection.execute("INSERT INTO JournalAllocations VALUES (?,?,?)", (entry.key, row_id, amount))
        return entry.key

    @staticmethod
    def _ordinary_batch_request(source_sha256, kind, selections, reason, preferences):
        from parsetrail.core.v2_ordinary_batch import OrdinaryCategorySelection, OrdinaryTransferSelection

        if (
            type(source_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None
            or type(kind) is not str
            or kind not in {"cash", "card", "register"}
            or type(selections) is not tuple
            or not 1 <= len(selections) <= 2000
            or any(
                type(item) not in {OrdinaryCategorySelection, OrdinaryTransferSelection}
                or type(item.row_id) is not str
                or not item.row_id
                or (
                    type(item) is OrdinaryCategorySelection
                    and (
                        type(item.category_id) is not str
                        or not item.category_id
                        or type(item.purpose) is not str
                        or item.purpose not in CATEGORY_PURPOSE_KINDS
                        or (item.accounting_date is not None and type(item.accounting_date) is not date)
                        or (
                            item.pending_transfer_revision_id is not None
                            and (
                                type(item.pending_transfer_revision_id) is not int
                                or item.pending_transfer_revision_id <= 0
                            )
                        )
                    )
                )
                or (
                    type(item) is OrdinaryTransferSelection
                    and item.expected_revision_id is not None
                    and (type(item.expected_revision_id) is not int or item.expected_revision_id <= 0)
                )
                for item in selections
            )
            or len({item.row_id for item in selections}) != len(selections)
        ):
            raise ProfileFormatError("ordinary_batch_selection_invalid")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("ordinary_batch_reason_required")
        if (kind == "card" and type(preferences) is not V2Preferences) or (
            preferences is not None
            and (type(preferences) is not V2Preferences or type(preferences.allow_assumed_posting_dates) is not bool)
        ):
            raise ProfileFormatError("ordinary_batch_preferences_invalid")

    def _ordinary_batch_entries(
        self, source_sha256, kind, selections, reason, preferences, cancelled, *, retry=False, _source_context=None
    ):
        from parsetrail.core.v2_ordinary_batch import OrdinaryTransferSelection, check_cancelled

        check_cancelled(cancelled)
        consumed = self._active_consumed() if _source_context is None else _source_context.active_consumed(self)
        inactive = self._inactive_journal_keys() if _source_context is None else _source_context.inactive_keys(self)
        accounts = self._ledger_accounts()
        entries = []
        for item in selections:
            check_cancelled(cancelled)
            if type(item) is OrdinaryTransferSelection:
                continue
            source = self.connection.execute(
                "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (item.row_id,)
            ).fetchone()
            if source != (source_sha256,):
                raise ProfileFormatError("ordinary_batch_row_outside_source")
            if self.connection.execute(
                "SELECT amount_minor FROM SourceObservations WHERE row_id=?", (item.row_id,)
            ).fetchone() == (0,):
                continue
            category = self.connection.execute(
                "SELECT kind,role FROM Accounts WHERE id=?", (item.category_id,)
            ).fetchone()
            built_in = builtin_category(item.category_id)
            if category is None and built_in is not None:
                category = (built_in.kind, "category")
                accounts[item.category_id] = LedgerAccount(
                    item.category_id, built_in.name, AccountKind(built_in.kind), "USD"
                )
            if category not in {("expense", "category"), ("income", "category")}:
                raise ProfileFormatError("ordinary_batch_category_invalid")
            if kind == "cash":
                row, financial_id, _accounts, description = self._cash_category_source(
                    item.row_id, _source_context=_source_context
                )
                posting_date = date.fromisoformat(row.date.iso)
                if item.accounting_date is not None and item.accounting_date != posting_date:
                    raise ProfileFormatError("ordinary_batch_source_date_required")
            else:
                row, financial_id, _accounts, candidate = self._card_purchase_source(
                    item.row_id, _register=kind == "register", _source_context=_source_context
                )
                description = row.description.text
                permitted = (
                    register_posting_date(row) if kind == "register" else permitted_posting_date(row, preferences)
                )
                if (
                    kind == "register"
                    and item.accounting_date is not None
                    and (permitted is None or item.accounting_date.isoformat() != permitted.iso)
                ):
                    raise ProfileFormatError("ordinary_batch_source_date_required")
                if item.accounting_date is None:
                    if permitted is None:
                        raise ProfileFormatError("card_purchase_assumed_date_disabled")
                    posting_date = date.fromisoformat(permitted.iso)
                else:
                    if permitted is None and item.accounting_date.isoformat() == candidate.iso:
                        raise ProfileFormatError("card_purchase_assumed_date_disabled")
                    posting_date = item.accounting_date
            amount = row.amount.minor
            if item.purpose not in _category_purposes(amount) or CATEGORY_PURPOSE_KINDS[item.purpose] != category[0]:
                raise ProfileFormatError("ordinary_batch_purpose_invalid")
            key = f"review:{kind}:{item.purpose}:{item.row_id}"
            if self.connection.execute("SELECT 1 FROM JournalEntries WHERE key=?", (key,)).fetchone():
                if key in inactive:
                    generation = self.connection.execute(
                        "SELECT MAX(action_id) FROM SourceInterpretationActions WHERE row_id=?", (item.row_id,)
                    ).fetchone()[0]
                    if generation is None:
                        raise ProfileFormatError("ordinary_batch_row_already_reviewed")
                    key += f":repost:{generation}"
                elif not retry:
                    raise ProfileFormatError("ordinary_batch_row_already_reviewed")
            entry = JournalEntry(
                key=key,
                event_id=f"source:{item.row_id}",
                posting_date=posting_date,
                description=description,
                postings=(
                    Posting(financial_id, amount, (Allocation(item.row_id, amount),)),
                    Posting(item.category_id, -amount),
                ),
                reviewed=True,
                reason=reason,
            )
            if retry:
                prior = self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (key,)).fetchone()
                if key in inactive or prior != (_journal_payload(entry),) or consumed.get(item.row_id) != amount:
                    raise ProfileFormatError("ordinary_batch_retry_changed")
                # The complete journal validation above has already established
                # unique active use, binding and the original source amount.
                consumed.pop(item.row_id, None)
            validate_entry(
                entry, accounts, {item.row_id: Observation(item.row_id, financial_id, amount, posting_date)}, consumed
            )
            consumed[item.row_id] = amount
            entries.append(entry)
        self._require_source_overlap_postable(tuple(item.row_id for item in selections))
        check_cancelled(cancelled)
        return tuple(entries)

    def _require_no_pending_transfer(self, row_id):
        from parsetrail.core.v2_pending_transfers import read_history

        prior = next((r for r in reversed(read_history(self)) if r.row_id == row_id), None)
        if prior is not None and prior.action == "pending":
            raise ProfileFormatError("pending_transfer_withdrawal_required")

    def _ordinary_pending_effects(self, source_sha256, kind, selections, reason, *, _source_context=None):
        from parsetrail.core.v2_ordinary_batch import OrdinaryTransferSelection
        from parsetrail.core.v2_pending_transfers import draft, read_history

        latest = (
            {r.row_id: r for r in read_history(self)}
            if _source_context is None
            else _source_context.pending_reviews(self)
        )
        pending, withdrawals = [], []
        evidence = self.load_import(source_sha256).evidence
        scopes = (
            _cash_review_scopes(evidence)
            if kind == "cash"
            else register_review_scopes(evidence)
            if kind == "register"
            else _card_review_scopes(evidence)
        )
        for item in selections:
            prior = latest.get(item.row_id)
            if type(item) is OrdinaryTransferSelection:
                if not scopes.get(item.row_id, False):
                    raise ProfileFormatError("ordinary_batch_row_outside_source")
                pending.append(
                    draft(
                        self,
                        item.row_id,
                        expected_revision_id=item.expected_revision_id,
                        reason=reason,
                        _source_context=_source_context,
                    )
                )
            elif item.pending_transfer_revision_id is not None:
                withdrawals.append(
                    draft(
                        self,
                        item.row_id,
                        expected_revision_id=item.pending_transfer_revision_id,
                        reason=reason,
                        action="withdrawn",
                        _source_context=_source_context,
                    )
                )
            elif prior is not None and prior.action == "pending":
                raise ProfileFormatError("pending_transfer_withdrawal_required")
        return tuple(pending), tuple(withdrawals)

    def _ordinary_zero_effects(self, source_sha256, selections, *, retry=False):
        from parsetrail.core.v2_ordinary_batch import OrdinaryCategorySelection
        from parsetrail.core.v2_review_decisions import ZeroReviewDraft, zero_draft, zero_history

        result = []
        latest = {r.row_id: r for r in zero_history(self)}
        for selected in selections:
            if type(selected) is not OrdinaryCategorySelection:
                continue
            if self.connection.execute(
                "SELECT amount_minor FROM SourceObservations WHERE row_id=? AND source_sha256=?",
                (selected.row_id, source_sha256),
            ).fetchone() != (0,):
                continue
            if retry and selected.row_id in latest:
                saved = latest[selected.row_id]
                result.append(
                    ZeroReviewDraft(
                        saved.row_id,
                        saved.source_sha256,
                        saved.account_id,
                        selected.category_id,
                        selected.purpose,
                        saved.prior_revision_id,
                    )
                )
            else:
                result.append(zero_draft(self, selected.row_id, selected.category_id, selected.purpose))
        return tuple(result)

    def _ordinary_transfer_entries(self, pending, *, preferences, reason, basis, retry=False, _source_context=None):
        from parsetrail.core.v2_loan_payments import digest
        from parsetrail.core.v2_resolution import canonical, leg_entry, transfer_legs

        if not pending:
            return ()
        preferences = preferences or V2Preferences()
        if retry:
            saved = (
                {item.row_ids[0]: item for item in transfer_legs(self)}
                if _source_context is None
                else _source_context.transfer_legs(self)
            )
            entries = []
            for draft in pending:
                payload = canonical(asdict(draft.movement))
                identity = "review:unresolved:" + digest([payload, basis, reason])
                item = saved.get(draft.row_id)
                if item is None or item.id != identity or item.status == "withdrawn":
                    raise ProfileFormatError("ordinary_batch_transfer_changed")
                entries.append(leg_entry(draft.movement, identity, reason))
            return tuple(entries)
        available = (
            {m.row_id: m for m in self._transfer_movements(preferences, _resolution=True)}
            if _source_context is None
            else _source_context.transfer_movements(self, preferences)
        )
        entries = []
        for draft in pending:
            movement = available.get(draft.row_id)
            if movement is None or not movement.date_allowed:
                raise ProfileFormatError("resolution_date_permission_required")
            if movement != draft.movement:
                raise ProfileFormatError("ordinary_batch_transfer_changed")
            payload = canonical(asdict(movement))
            identity = "review:unresolved:" + digest([payload, basis, reason])
            entries.append(leg_entry(movement, identity, reason))
        return tuple(entries)

    def preview_reviewed_ordinary_batch(
        self,
        source_sha256: str,
        *,
        kind: Literal["cash", "card", "register"],
        selections,
        reason: str,
        expected_basis_sha256: str,
        preferences: V2Preferences | None = None,
        cancelled=None,
    ):
        """Preview only explicitly selected eligible rows; author no account or money."""
        from parsetrail.core.v2_ordinary_batch import OrdinaryBatchPreview, preview_digest
        from parsetrail.core.v2_transfer_batch import profile_identity

        self._ordinary_batch_request(source_sha256, kind, selections, reason, preferences)
        if self.connection.in_transaction:
            raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._verified_source_operation(cancelled):
                self._require_source_interpretation_basis(expected_basis_sha256, required=True)
                entries = self._ordinary_batch_entries(
                    source_sha256, kind, selections, reason.strip(), preferences, cancelled
                )
                pending, withdrawals = self._ordinary_pending_effects(source_sha256, kind, selections, reason.strip())
                transfers = self._ordinary_transfer_entries(
                    pending, preferences=preferences, reason=reason.strip(), basis=expected_basis_sha256
                )
                zeros = self._ordinary_zero_effects(source_sha256, selections)
                preview = OrdinaryBatchPreview(
                    source_sha256,
                    kind,
                    selections,
                    entries,
                    expected_basis_sha256,
                    profile_identity(self),
                    preferences,
                    reason.strip(),
                    "",
                    pending,
                    withdrawals,
                    transfers,
                    zeros,
                )
                return replace(preview, preview_sha256=preview_digest(preview))
        except LedgerError:
            raise ProfileFormatError("ordinary_batch_refused") from None
        finally:
            self.connection.execute("ROLLBACK")

    def profile_review_snapshot(self, *, preferences, cancelled=None):
        from parsetrail.core.v2_profile_review import snapshot

        return snapshot(self, preferences=preferences, cancelled=cancelled)

    def preview_profile_review_batch(
        self, groups, *, reason, expected_basis_sha256, preferences, expected_profile_sha256, cancelled=None
    ):
        from parsetrail.core.v2_profile_review import preview

        return preview(
            self,
            groups,
            reason=reason,
            expected_basis_sha256=expected_basis_sha256,
            preferences=preferences,
            expected_profile_sha256=expected_profile_sha256,
            cancelled=cancelled,
        )

    def post_profile_review_batch(self, preview, *, cancelled=None):
        from parsetrail.core.v2_profile_review import post

        return post(self, preview, cancelled=cancelled)

    def prepare_transfer_resolutions(self, *, preferences, max_day_gap=7, cancelled=None):
        from parsetrail.core.v2_resolution_batch import prepare

        return prepare(self, preferences=preferences, max_day_gap=max_day_gap, cancelled=cancelled)

    def preview_transfer_resolutions(self, plan, pairs, *, reason, manual_pairs=(), cancelled=None):
        from parsetrail.core.v2_resolution_batch import preview

        return preview(self, plan, pairs, reason=reason, manual_pairs=manual_pairs, cancelled=cancelled)

    def post_transfer_resolutions(self, preview, *, cancelled=None):
        from parsetrail.core.v2_resolution_batch import post

        return post(self, preview, cancelled=cancelled)

    def _prepare_ordinary_batch(self, preview, *, cancelled=None, _source_context=None):
        """Validate a child completely before any member of a shared batch writes."""
        from parsetrail.core.v2_ordinary_batch import (
            OrdinaryBatchPreview,
            check_cancelled,
            preview_digest,
            validate_effect_correspondence,
        )
        from parsetrail.core.v2_pending_transfers import read_history
        from parsetrail.core.v2_review_decisions import zero_history
        from parsetrail.core.v2_transfer_batch import profile_identity

        self._require_writable()
        if (
            type(preview) is not OrdinaryBatchPreview
            or type(preview.entries) is not tuple
            or type(preview.pending_transfers) is not tuple
            or type(preview.pending_transfer_withdrawals) is not tuple
            or type(preview.transfer_entries) is not tuple
            or type(preview.zero_reviews) is not tuple
            or not (preview.entries or preview.pending_transfers or preview.zero_reviews)
            or any(type(entry) is not JournalEntry for entry in preview.entries)
            or preview.preview_sha256 != preview_digest(preview)
        ):
            raise ProfileFormatError("ordinary_batch_preview_invalid")
        self._ordinary_batch_request(
            preview.source_sha256, preview.kind, preview.selections, preview.reason, preview.preferences
        )
        validate_effect_correspondence(preview)
        check_cancelled(cancelled)
        if preview.profile_sha256 != profile_identity(self):
            raise ProfileFormatError("ordinary_batch_profile_changed")
        prior = tuple(
            self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (entry.key,)).fetchone()
            for entry in preview.entries
        )
        pending_effects = preview.pending_transfers + preview.pending_transfer_withdrawals
        latest = (
            {r.row_id: r for r in read_history(self)}
            if _source_context is None
            else _source_context.pending_reviews(self)
        )
        latest_zeros = {r.row_id: r for r in zero_history(self)}

        def saved_effect(item):
            saved = latest.get(item.row_id)
            return (
                saved is not None
                and saved.action == item.action
                and saved.movement == item.movement
                and saved.context_sha256 == item.context_sha256
                and saved.prior_revision_id == item.prior_revision_id
                and saved.request_basis == preview.basis_sha256
                and saved.reason == preview.reason
            )

        def saved_zero(item):
            saved = latest_zeros.get(item.row_id)
            return (
                saved is not None
                and saved.action == "reviewed"
                and (
                    saved.category_id,
                    saved.purpose,
                    saved.prior_revision_id,
                    saved.request_basis,
                    saved.reason,
                )
                == (
                    item.category_id,
                    item.purpose,
                    item.prior_revision_id,
                    preview.basis_sha256,
                    preview.reason,
                )
            )

        retry = (
            all(item is not None for item in prior)
            and all(saved_effect(item) for item in pending_effects)
            and all(saved_zero(item) for item in preview.zero_reviews)
        )
        if not retry:
            if _source_context is None:
                self._require_source_interpretation_basis(preview.basis_sha256, required=True)
            else:
                _source_context.require_basis(self, preview.basis_sha256)
            pending, withdrawals = self._ordinary_pending_effects(
                preview.source_sha256, preview.kind, preview.selections, preview.reason, _source_context=_source_context
            )
            if pending != preview.pending_transfers or withdrawals != preview.pending_transfer_withdrawals:
                raise ProfileFormatError("ordinary_batch_preview_changed")
        transfers = self._ordinary_transfer_entries(
            preview.pending_transfers,
            preferences=preview.preferences,
            reason=preview.reason,
            basis=preview.basis_sha256,
            retry=retry,
            _source_context=_source_context,
        )
        zeros = self._ordinary_zero_effects(preview.source_sha256, preview.selections, retry=retry)
        if transfers != preview.transfer_entries or zeros != preview.zero_reviews:
            raise ProfileFormatError("ordinary_batch_preview_changed")
        entries = self._ordinary_batch_entries(
            preview.source_sha256,
            preview.kind,
            preview.selections,
            preview.reason,
            preview.preferences,
            cancelled,
            retry=retry,
            _source_context=_source_context,
        )
        if entries != preview.entries:
            raise ProfileFormatError("ordinary_batch_preview_changed")
        return retry, entries, transfers, zeros, latest, latest_zeros, pending_effects

    def _apply_ordinary_batch(self, preview, prepared, *, cancelled=None, _defer_transfer_legs=False):
        """Apply only a freshly prepared child inside its owning write transaction."""
        from parsetrail.core.v2_ordinary_batch import (
            OrdinaryBatchResult,
            OrdinaryCategorySelection,
            check_cancelled,
        )
        from parsetrail.core.v2_pending_transfers import insert_draft
        from parsetrail.core.v2_resolution import insert_leg
        from parsetrail.core.v2_review_decisions import insert_zero

        retry, entries, transfers, zeros, latest, latest_zeros, pending_effects = prepared
        if not retry:
            zero_ids = {item.row_id for item in zeros}
            category_selections = tuple(
                i for i in preview.selections if type(i) is OrdinaryCategorySelection and i.row_id not in zero_ids
            )
            for category_id in dict.fromkeys(item.category_id for item in category_selections):
                self._category_for_posting(category_id)
            for entry, item in zip(entries, category_selections, strict=True):
                check_cancelled(cancelled)
                self.connection.execute(
                    "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (entry.key, _journal_payload(entry))
                )
                self.connection.execute(
                    "INSERT INTO JournalAllocations VALUES (?,?,?)",
                    (entry.key, item.row_id, entry.postings[0].amount_minor),
                )
            revision_ids = []
            for item in pending_effects:
                check_cancelled(cancelled)
                revision_ids.append(insert_draft(self, item, basis=preview.basis_sha256, reason=preview.reason))
            resolution_ids = (
                [entry.event_id for entry in transfers]
                if _defer_transfer_legs
                else [
                    insert_leg(self, item.movement, reason=preview.reason, basis=preview.basis_sha256)
                    for item in preview.pending_transfers
                ]
            )
            zero_ids = [insert_zero(self, item, reason=preview.reason, basis=preview.basis_sha256) for item in zeros]
        else:
            revision_ids = [latest[item.row_id].revision_id for item in pending_effects]
            resolution_ids = [entry.event_id for entry in transfers]
            zero_ids = [latest_zeros[item.row_id].revision_id for item in zeros]
        check_cancelled(cancelled)
        return OrdinaryBatchResult(
            tuple(entry.key for entry in (*entries, *transfers)),
            retry,
            tuple(revision_ids),
            tuple(resolution_ids),
            tuple(zero_ids),
        )

    def post_reviewed_ordinary_batch(self, preview, *, cancelled=None):
        """Revalidate the exact preview and commit every selected entry atomically."""
        self._require_writable()
        if self.connection.in_transaction:
            raise ProfileFormatError("source_interpretation_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            with self._verified_source_operation(cancelled):
                prepared = self._prepare_ordinary_batch(preview, cancelled=cancelled)
                result = self._apply_ordinary_batch(preview, prepared, cancelled=cancelled)
                self.connection.execute("COMMIT")
                return result
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("ordinary_batch_refused") from None
            raise

    def post_reviewed_cash_category(
        self,
        row_id: str,
        category_id: str,
        *,
        reason: str,
        expected_basis_sha256: str | None = None,
        purpose: CategoryPurpose | None = None,
    ) -> str:
        """Post one explicitly classified asset cash movement with source evidence."""
        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("cash_review_reason_required")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            expected_basis_sha256 = self._basis_before_builtin_materialization(category_id, expected_basis_sha256)
            category = self._category_for_posting(category_id)
            if category not in {("expense", "category"), ("income", "category")}:
                raise ProfileFormatError("cash_category_invalid")
            kind = category[0]
            row, financial_id, accounts, accounting_description = self._cash_category_source(row_id)
            amount = row.amount.minor
            if purpose is None:
                # Existing narrow callers explicitly review an ordinary category.
                # New adapters supply the complete purpose instead of inferring it.
                purpose = "expense" if kind == "expense" else "income"
            if purpose not in _category_purposes(amount) or CATEGORY_PURPOSE_KINDS.get(purpose) != kind:
                raise ProfileFormatError("cash_category_purpose_invalid")
            entry = JournalEntry(
                key=f"review:cash:{purpose}:{row_id}",
                event_id=f"source:{row_id}",
                posting_date=date.fromisoformat(row.date.iso),
                description=accounting_description,
                postings=(
                    Posting(financial_id, amount, (Allocation(row_id, amount),)),
                    Posting(category_id, -amount),
                ),
                reviewed=True,
                reason=reason.strip(),
            )
            key = self._insert_reviewed_category(
                entry,
                row_id,
                financial_id,
                amount,
                accounts,
                refusal_prefix="cash_review",
                expected_basis_sha256=expected_basis_sha256,
            )
            self.connection.execute("COMMIT")
            return key
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("cash_review_refused") from None
            raise

    def post_reviewed_card_purchase(
        self,
        row_id: str,
        category_id: str,
        *,
        reason: str,
        preferences: V2Preferences,
        accounting_date: date | None = None,
        expected_basis_sha256: str | None = None,
        purpose: CategoryPurpose = "expense",
    ) -> str:
        return self._post_reviewed_liability_category(
            row_id,
            category_id,
            reason=reason,
            preferences=preferences,
            accounting_date=accounting_date,
            expected_basis_sha256=expected_basis_sha256,
            purpose=purpose,
        )

    def post_reviewed_register_category(
        self,
        row_id: str,
        category_id: str,
        *,
        purpose: CategoryPurpose,
        reason: str,
        expected_basis_sha256: str | None = None,
    ) -> str:
        return self._post_reviewed_liability_category(
            row_id,
            category_id,
            reason=reason,
            preferences=V2Preferences(),
            expected_basis_sha256=expected_basis_sha256,
            purpose=purpose,
            _register=True,
        )

    def _post_reviewed_liability_category(
        self,
        row_id: str,
        category_id: str,
        *,
        reason: str,
        preferences: V2Preferences,
        accounting_date: date | None = None,
        expected_basis_sha256: str | None = None,
        purpose: CategoryPurpose = "expense",
        _register: bool = False,
    ) -> str:
        """Post one explicitly classified card movement; date overrides are explicit."""
        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("card_purchase_reason_required")
        if (
            type(preferences) is not V2Preferences
            or type(preferences.allow_assumed_posting_dates) is not bool
            or (accounting_date is not None and type(accounting_date) is not date)
        ):
            raise ProfileFormatError("card_purchase_date_decision_invalid")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            expected_basis_sha256 = self._basis_before_builtin_materialization(category_id, expected_basis_sha256)
            category = self._category_for_posting(category_id)
            if category not in {("expense", "category"), ("income", "category")}:
                raise ProfileFormatError("card_category_invalid")
            row, financial_id, accounts, candidate = self._card_purchase_source(row_id, _register=_register)
            if (
                purpose not in _category_purposes(row.amount.minor)
                or CATEGORY_PURPOSE_KINDS.get(purpose) != category[0]
            ):
                raise ProfileFormatError("card_category_purpose_invalid")
            permitted = register_posting_date(row) if _register else permitted_posting_date(row, preferences)
            if accounting_date is None:
                if permitted is None:
                    raise ProfileFormatError("card_purchase_assumed_date_disabled")
                posting_date = date.fromisoformat(permitted.iso)
            else:
                if permitted is None and accounting_date.isoformat() == candidate.iso:
                    raise ProfileFormatError("card_purchase_assumed_date_disabled")
                posting_date = accounting_date
            amount = row.amount.minor
            entry = JournalEntry(
                key=f"review:{'register' if _register else 'card'}:{purpose}:{row_id}",
                event_id=f"source:{row_id}",
                posting_date=posting_date,
                description=row.description.text,
                postings=(
                    Posting(financial_id, amount, (Allocation(row_id, amount),)),
                    Posting(category_id, -amount),
                ),
                reviewed=True,
                reason=reason.strip(),
            )
            key = self._insert_reviewed_category(
                entry,
                row_id,
                financial_id,
                amount,
                accounts,
                refusal_prefix="card_purchase",
                expected_basis_sha256=expected_basis_sha256,
            )
            self.connection.execute("COMMIT")
            return key
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("card_purchase_refused") from None
            raise

    def _category_for_posting(self, category_id: str):
        if type(category_id) is str and is_builtin_id_reserved(category_id):
            self.ensure_builtin_category(category_id)
        return self.connection.execute("SELECT kind,role FROM Accounts WHERE id=?", (category_id,)).fetchone()

    def _basis_before_builtin_materialization(self, category_id: str, expected: str | None) -> str | None:
        # A selected built-in is authored in this same transaction. Its account
        # row changes the review version, so check the original selection first.
        if (
            type(category_id) is str
            and builtin_category(category_id) is not None
            and self.connection.execute("SELECT 1 FROM Accounts WHERE id=?", (category_id,)).fetchone() is None
        ):
            self._require_source_interpretation_basis(expected)
            return None
        return expected

    def _insert_reviewed_correction(
        self,
        original: JournalEntry,
        replacement: JournalEntry,
        row_id: str,
        financial_id: str,
        amount: int,
        accounts: dict[str, LedgerAccount],
        *,
        reason: str,
        refusal_prefix: str,
    ) -> str:
        if original.key in self._inactive_journal_keys():
            raise ProfileFormatError(f"{refusal_prefix}_original_inactive")
        reversal = JournalEntry(
            key="reversal:" + hashlib.sha256(original.key.encode()).hexdigest(),
            event_id=original.event_id,
            posting_date=original.posting_date,
            description="Reversal: " + original.description,
            postings=tuple(Posting(posting.account_id, -posting.amount_minor) for posting in original.postings),
            origin="reversal",
            reviewed=True,
            reason=reason,
        )
        if self.connection.execute(
            "SELECT 1 FROM JournalEntries WHERE key IN (?,?)", (reversal.key, replacement.key)
        ).fetchone():
            raise ProfileFormatError(f"{refusal_prefix}_key_conflict")
        validate_entry(
            replacement,
            accounts,
            {row_id: Observation(row_id, financial_id, amount, replacement.posting_date)},
            self._active_consumed(excluding=original.key),
        )
        self.connection.execute(
            "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (reversal.key, _journal_payload(reversal))
        )
        self.connection.execute(
            "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (replacement.key, _journal_payload(replacement))
        )
        self.connection.execute("INSERT INTO JournalAllocations VALUES (?,?,?)", (replacement.key, row_id, amount))
        self.connection.execute(
            "INSERT INTO JournalCorrections(original_key,reversal_key,replacement_key,reason) VALUES (?,?,?,?)",
            (original.key, reversal.key, replacement.key, reason),
        )
        return replacement.key

    def correct_reviewed_cash_category(
        self, original_key: str, category_id: str, *, reason: str, expected_basis_sha256: str | None = None
    ) -> str:
        """Atomically reverse and recategorize an active reviewed cash movement."""
        self._require_writable()
        if type(original_key) is not str or not original_key or type(category_id) is not str or not category_id:
            raise ProfileFormatError("cash_correction_identity_required")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("cash_correction_reason_required")
        reason = reason.strip()
        replacement_key = (
            "review:cash:correction:" + hashlib.sha256(f"{original_key}\0{category_id}\0{reason}".encode()).hexdigest()
        )
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            prior = self.connection.execute(
                "SELECT replacement_key,reason FROM JournalCorrections WHERE original_key=?", (original_key,)
            ).fetchone()
            if prior is not None:
                if prior == (replacement_key, reason) and replacement_key not in self._inactive_journal_keys():
                    self.connection.execute("COMMIT")
                    return replacement_key
                raise ProfileFormatError("cash_correction_conflicts_with_prior_decision")
            self._require_source_interpretation_basis(expected_basis_sha256)
            if original_key in self._inactive_journal_keys():
                raise ProfileFormatError("cash_correction_original_inactive")
            original_row = self.connection.execute(
                "SELECT payload FROM JournalEntries WHERE key=?", (original_key,)
            ).fetchone()
            if original_row is None:
                raise ProfileFormatError("cash_correction_original_missing")
            original = _decode_journal(original_row[0])
            allocations = self.connection.execute(
                "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (original_key,)
            ).fetchall()
            if (
                original.key != original_key
                or original.origin != "imported"
                or not original.reviewed
                or len(original.postings) != 2
                or len(allocations) != 1
                or original.postings[0].amount_minor != allocations[0][1]
                or original.postings[0].amount_minor == 0
                or original.postings[0].allocations != (Allocation(*allocations[0]),)
                or original.postings[1].amount_minor != -allocations[0][1]
            ):
                raise ProfileFormatError("cash_correction_original_invalid")
            row_id, amount = allocations[0]
            old_category_id = original.postings[1].account_id
            old_category = self.connection.execute(
                "SELECT kind,role FROM Accounts WHERE id=?", (old_category_id,)
            ).fetchone()
            new_category = self._category_for_posting(category_id)
            kind = old_category[0] if old_category is not None else None
            row, financial_id, accounts, accounting_description = self._cash_category_source(row_id)
            if (
                original.postings[0].account_id != financial_id
                or original.event_id != f"source:{row_id}"
                or original.posting_date.isoformat() != row.date.iso
                or original.description != accounting_description
                or old_category != (kind, "category")
                or new_category != (kind, "category")
                or category_id == old_category_id
            ):
                raise ProfileFormatError("cash_correction_requires_new_same_kind_category")
            replacement = JournalEntry(
                key=replacement_key,
                event_id=original.event_id,
                posting_date=original.posting_date,
                description=original.description,
                postings=(
                    Posting(financial_id, amount, (Allocation(row_id, amount),)),
                    Posting(category_id, -amount),
                ),
                reviewed=True,
                reason=reason,
            )
            key = self._insert_reviewed_correction(
                original,
                replacement,
                row_id,
                financial_id,
                amount,
                accounts,
                reason=reason,
                refusal_prefix="cash_correction",
            )
            self.connection.execute("COMMIT")
            return key
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("cash_correction_refused") from None
            raise

    def correct_reviewed_card_purchase(
        self,
        original_key: str,
        category_id: str,
        *,
        reason: str,
        accounting_date: date | None = None,
        expected_basis_sha256: str | None = None,
    ) -> str:
        return self._correct_reviewed_liability_category(
            original_key,
            category_id,
            reason=reason,
            accounting_date=accounting_date,
            expected_basis_sha256=expected_basis_sha256,
        )

    def correct_reviewed_register_category(
        self, original_key: str, category_id: str, *, reason: str, expected_basis_sha256: str | None = None
    ) -> str:
        return self._correct_reviewed_liability_category(
            original_key, category_id, reason=reason, expected_basis_sha256=expected_basis_sha256, _register=True
        )

    def _correct_reviewed_liability_category(
        self,
        original_key: str,
        category_id: str,
        *,
        reason: str,
        accounting_date: date | None = None,
        expected_basis_sha256: str | None = None,
        _register: bool = False,
    ) -> str:
        """Reverse and replace one card expense when its category or accounting date changes."""
        self._require_writable()
        if (
            type(original_key) is not str
            or not original_key.startswith("review:register:" if _register else "review:card:")
            or type(category_id) is not str
            or not category_id
            or (accounting_date is not None and type(accounting_date) is not date)
        ):
            raise ProfileFormatError("card_correction_identity_required")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("card_correction_reason_required")
        reason = reason.strip()
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            original_row = self.connection.execute(
                "SELECT payload FROM JournalEntries WHERE key=?", (original_key,)
            ).fetchone()
            if original_row is None:
                raise ProfileFormatError("card_correction_original_missing")
            original = _decode_journal(original_row[0])
            chosen_date = accounting_date or original.posting_date
            replacement_key = (
                "review:register:correction:" if _register else "review:card:correction:"
            ) + hashlib.sha256(
                f"{original_key}\0{category_id}\0{chosen_date.isoformat()}\0{reason}".encode()
            ).hexdigest()
            prior = self.connection.execute(
                "SELECT replacement_key,reason FROM JournalCorrections WHERE original_key=?", (original_key,)
            ).fetchone()
            if prior is not None:
                if prior == (replacement_key, reason) and replacement_key not in self._inactive_journal_keys():
                    self.connection.execute("COMMIT")
                    return replacement_key
                raise ProfileFormatError("card_correction_conflicts_with_prior_decision")
            self._require_source_interpretation_basis(expected_basis_sha256)
            if original_key in self._inactive_journal_keys():
                raise ProfileFormatError("card_correction_original_inactive")
            allocations = self.connection.execute(
                "SELECT row_id,amount_minor FROM JournalAllocations WHERE entry_key=?", (original_key,)
            ).fetchall()
            if (
                original.key != original_key
                or original.origin != "imported"
                or not original.reviewed
                or len(original.postings) != 2
                or len(allocations) != 1
                or original.postings[0].amount_minor != allocations[0][1]
                or original.postings[0].amount_minor == 0
                or original.postings[0].allocations != (Allocation(*allocations[0]),)
                or original.postings[1].amount_minor != -allocations[0][1]
            ):
                raise ProfileFormatError("card_correction_original_invalid")
            row_id, amount = allocations[0]
            old_category_id = original.postings[1].account_id
            old_category = self.connection.execute(
                "SELECT kind,role FROM Accounts WHERE id=?", (old_category_id,)
            ).fetchone()
            new_category = self._category_for_posting(category_id)
            row, financial_id, accounts, _candidate = self._card_purchase_source(row_id, _register=_register)
            if (
                original.postings[0].account_id != financial_id
                or original.event_id != f"source:{row_id}"
                or original.description != row.description.text
                or old_category not in {("expense", "category"), ("income", "category")}
                or new_category != old_category
                or (category_id == old_category_id and chosen_date == original.posting_date)
            ):
                raise ProfileFormatError("card_correction_requires_changed_category_or_date")
            replacement = JournalEntry(
                key=replacement_key,
                event_id=original.event_id,
                posting_date=chosen_date,
                description=original.description,
                postings=(
                    Posting(financial_id, amount, (Allocation(row_id, amount),)),
                    Posting(category_id, -amount),
                ),
                reviewed=True,
                reason=reason,
            )
            key = self._insert_reviewed_correction(
                original,
                replacement,
                row_id,
                financial_id,
                amount,
                accounts,
                reason=reason,
                refusal_prefix="card_correction",
            )
            self.connection.execute("COMMIT")
            return key
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("card_correction_refused") from None
            raise

    def _binding_target_rows(self, target: BindingCorrectionTarget) -> tuple[SourceEvidence, tuple[str, ...]]:
        if (
            not isinstance(target, BindingCorrectionTarget)
            or type(target.source_sha256) is not str
            or type(target.mode) is not str
            or target.mode not in {"source", "file", "rows"}
            or type(target.row_ids) is not tuple
            or (target.source_identity is not None and type(target.source_identity) is not str)
            or (target.source_identity_form is not None and type(target.source_identity_form) is not str)
            or any(type(row) is not str for row in target.row_ids)
            or tuple(sorted(set(target.row_ids))) != target.row_ids
        ):
            raise ProfileFormatError("binding_correction_target_invalid")
        evidence = self.load_import(target.source_sha256).evidence
        rows = _rows(evidence)
        if target.mode == "source":
            if isinstance(evidence.payload, StatementPayload):
                identities = {(a.source_identity, a.source_identity_form) for a in evidence.payload.accounts}
            else:
                identities = {(r.source_account, r.source_account_form) for r in rows if r.source_account is not None}
            if target.row_ids or (target.source_identity, target.source_identity_form) not in identities:
                raise ProfileFormatError("binding_correction_target_invalid")
            selected = tuple(
                r.row_id
                for r in rows
                if (r.source_account, r.source_account_form) == (target.source_identity, target.source_identity_form)
            )
        else:
            if target.source_identity is not None or target.source_identity_form is not None:
                raise ProfileFormatError("binding_correction_target_invalid")
            if not isinstance(evidence.payload, ActivityExportPayload):
                raise ProfileFormatError("binding_correction_target_invalid")
            if target.mode == "file":
                if target.row_ids or not rows or any(r.source_account is not None for r in rows):
                    raise ProfileFormatError("binding_correction_target_invalid")
                selected = tuple(r.row_id for r in rows)
            else:
                if not target.row_ids or not set(target.row_ids) <= {
                    r.row_id for r in rows if r.source_account is None
                }:
                    raise ProfileFormatError("binding_correction_target_invalid")
                selected = target.row_ids
        return evidence, tuple(sorted(selected))

    def _binding_scope_accounts(self, target: BindingCorrectionTarget) -> tuple[str | None, ...]:
        if target.mode == "rows":
            assignments = self._row_assignments(target.row_ids)
            return tuple(assignments.get(row) for row in target.row_ids)
        if target.mode == "file":
            row = self.connection.execute(
                "SELECT ledger_account_id FROM FileAccountAssertions WHERE source_sha256=?", (target.source_sha256,)
            ).fetchone()
        else:
            row = self.connection.execute(
                "SELECT ledger_account_id FROM SourceAccountBindings WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                (target.source_sha256, target.source_identity, target.source_identity_form),
            ).fetchone()
        return (row[0] if row else None,)

    def _binding_affected_reviews(self, row_ids: tuple[str, ...], ceiling: int):
        latest = {}
        for row in self.connection.execute(
            "SELECT * FROM SourceOverlapReviews WHERE revision_id<=? ORDER BY revision_id", (ceiling,)
        ):
            latest[row[1], row[2]] = row
        affected = set(row_ids)
        while True:
            expanded = affected | {item for pair in latest if affected.intersection(pair) for item in pair}
            if expanded == affected:
                break
            affected = expanded
        return tuple(latest[pair] for pair in sorted(latest) if affected.intersection(pair))

    def _binding_affected_transfer_reviews(self, row_ids: tuple[str, ...], ceiling: int):
        selected = set(row_ids)
        return tuple(
            row
            for row in self.connection.execute(
                "SELECT * FROM TransferPairReviews WHERE revision_id<=? ORDER BY revision_id", (ceiling,)
            )
            if selected.intersection(row[1:3])
        )

    @staticmethod
    def _binding_context_json(accounts, bindings) -> str:
        return json.dumps(
            {"accounts": accounts, "bindings": [[b.row_id, b.ledger_account_id, b.basis] for b in bindings]},
            sort_keys=True,
            separators=(",", ":"),
        )

    def _read_binding_corrections(self) -> tuple[BindingCorrection, ...]:
        """Validate immutable recorded contexts without imposing today's mapping on history."""
        result = []
        for saved in self.connection.execute("SELECT * FROM BindingCorrections ORDER BY correction_id DESC"):
            number, source, raw_target, raw_prior, raw_new, raw_invalidations, basis, reason, checksum, created = saved
            try:
                if (
                    type(number) is not int
                    or number <= 0
                    or any(type(value) is not str or not value for value in saved[1:])
                    or any(re.fullmatch(r"[0-9a-f]{64}", value) is None for value in (source, basis, checksum))
                    or not 0 < len(reason.strip()) <= 500
                    or checksum != _transfer_record_digest(*saved[:8], created)
                ):
                    raise ValueError
                decoded = json.loads(raw_target)
                if type(decoded) is not dict or set(decoded) != {
                    "source_sha256",
                    "mode",
                    "source_identity",
                    "source_identity_form",
                    "row_ids",
                }:
                    raise ValueError
                if type(decoded["row_ids"]) is not list:
                    raise ValueError
                decoded["row_ids"] = tuple(decoded["row_ids"])
                target = BindingCorrectionTarget(**decoded)
                _evidence, rows = self._binding_target_rows(target)
                if source != target.source_sha256:
                    raise ValueError
                contexts = []
                for raw in (raw_prior, raw_new):
                    context = json.loads(raw)
                    if type(context) is not dict or set(context) != {"accounts", "bindings"}:
                        raise ValueError
                    ids, bindings = context["accounts"], context["bindings"]
                    if (
                        type(ids) is not list
                        or len(ids) != (len(target.row_ids) if target.mode == "rows" else 1)
                        or any(value is not None and type(value) is not str for value in ids)
                        or type(bindings) is not list
                        or any(type(b) is not list or len(b) != 3 for b in bindings)
                    ):
                        raise ValueError
                    for account_id in ids:
                        if account_id is not None:
                            self._require_financial_account(account_id)
                    expected = [
                        [
                            row_id,
                            ids[index if target.mode == "rows" else 0],
                            {"source": "source", "file": "file", "rows": "row"}[target.mode]
                            if ids[index if target.mode == "rows" else 0] is not None
                            else None,
                        ]
                        for index, row_id in enumerate(rows)
                    ]
                    if bindings != expected:
                        raise ValueError
                    contexts.append((tuple(ids), tuple(AccountBinding(*b) for b in bindings)))
                if contexts[0] == contexts[1] or len(set(contexts[1][0])) != 1:
                    raise ValueError
                invalidations = json.loads(raw_invalidations)
                if type(invalidations) is not dict or set(invalidations) != {
                    "review_ceiling",
                    "edges",
                    "transfer_review_ceiling",
                    "transfer_reviews",
                }:
                    raise ValueError
                ceiling, edges = invalidations["review_ceiling"], invalidations["edges"]
                if type(ceiling) is not int or ceiling < 0 or type(edges) is not list:
                    raise ValueError
                transfer_ceiling = invalidations["transfer_review_ceiling"]
                if type(transfer_ceiling) is not int or transfer_ceiling < 0:
                    raise ValueError
                transfer_reviews = self._binding_affected_transfer_reviews(rows, transfer_ceiling)
                if invalidations["transfer_reviews"] != [list(row) for row in transfer_reviews]:
                    raise ValueError
                prior_reviews = self._binding_affected_reviews(rows, ceiling)
                if len(edges) != len(prior_reviews):
                    raise ValueError
                ids = []
                for offset, (edge, prior_review) in enumerate(zip(edges, prior_reviews, strict=True), 1):
                    if type(edge) is not list or len(edge) != 2 or edge[0] != list(prior_review):
                        raise ValueError
                    pending = edge[1]
                    if (
                        type(pending) is not list
                        or len(pending) != 8
                        or type(pending[0]) is not int
                        or pending[0] != ceiling + offset
                        or pending[1:7] != [prior_review[1], prior_review[2], "pending", None, basis, reason]
                        or self.connection.execute(
                            "SELECT * FROM SourceOverlapReviews WHERE revision_id=?", (pending[0],)
                        ).fetchone()
                        != tuple(pending)
                    ):
                        raise ValueError
                    ids.append(pending[0])
                result.append(
                    BindingCorrection(
                        number,
                        target,
                        contexts[0][0],
                        contexts[1][0],
                        contexts[0][1],
                        contexts[1][1],
                        tuple(ids),
                        reason,
                        created,
                        checksum,
                        tuple(row[0] for row in transfer_reviews),
                    )
                )
            except (ProfileFormatError, TypeError, ValueError, KeyError):
                raise ProfileFormatError("binding_correction_history_integrity") from None
        checked_scopes = set()
        for record in result:
            current = self._binding_scope_accounts(record.target)
            scope_keys = record.target.row_ids if record.target.mode == "rows" else (None,)
            for key, expected, actual in zip(scope_keys, record.new_account_ids, current, strict=True):
                scope = (
                    record.target.source_sha256,
                    record.target.mode,
                    record.target.source_identity,
                    record.target.source_identity_form,
                    key,
                )
                if scope not in checked_scopes:
                    if expected != actual:
                        raise ProfileFormatError("binding_correction_history_integrity")
                    checked_scopes.add(scope)
        return tuple(result)

    def binding_correction_history(self, source_sha256: str | None = None) -> tuple[BindingCorrection, ...]:
        if self.connection.in_transaction:
            raise ProfileFormatError("binding_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            if source_sha256 is not None:
                self.load_import(source_sha256)
            return tuple(
                r
                for r in self._read_binding_corrections()
                if source_sha256 is None or r.target.source_sha256 == source_sha256
            )
        finally:
            self.connection.execute("ROLLBACK")

    def _binding_correction_snapshot(
        self, target: BindingCorrectionTarget, destination_account_id: str | None
    ) -> BindingCorrectionSnapshot:
        history = self._read_binding_corrections()
        evidence, rows = self._binding_target_rows(target)
        if destination_account_id is not None and type(destination_account_id) is not str:
            raise ProfileFormatError("binding_correction_invalid")
        if destination_account_id is not None:
            self._require_statement_account(destination_account_id)
        accounts = self._binding_scope_accounts(target)
        bindings = tuple(b for b in self.account_bindings(target.source_sha256) if b.row_id in set(rows))
        bindings = tuple(sorted(bindings, key=lambda b: b.row_id))
        blockers = []
        if (
            destination_account_id is not None
            and self.canonical_account_id(destination_account_id) != destination_account_id
        ):
            blockers.append("account_consolidated_choose_continuing_account")
        if all(account == destination_account_id for account in accounts):
            blockers.append("binding_unchanged")
        if (
            target.mode == "file"
            and self.connection.execute(
                "SELECT 1 FROM RowAccountAssignments a JOIN SourceObservations o ON o.row_id=a.row_id WHERE o.source_sha256=? LIMIT 1",
                (target.source_sha256,),
            ).fetchone()
        ):
            blockers.append("row_mode_requires_clear")
        if (
            target.mode == "rows"
            and self.connection.execute(
                "SELECT 1 FROM FileAccountAssertions WHERE source_sha256=?", (target.source_sha256,)
            ).fetchone()
        ):
            blockers.append("file_mode_requires_clear")
        consumed = self._active_consumed()
        active_rows = {
            row
            for (row,) in self.connection.execute(
                f"SELECT DISTINCT row_id FROM JournalAllocations WHERE entry_key NOT IN ({_INACTIVE_JOURNAL_SQL})"
            )
        }
        if set(rows).intersection(active_rows) or any(consumed.get(row, 0) for row in rows):
            blockers.append("active_source_consumption")
        from parsetrail.core.v2_pending_transfers import read_history

        pending_latest = {r.row_id: r for r in read_history(self)}
        if any(row in pending_latest and pending_latest[row].action == "pending" for row in rows):
            blockers.append("pending_transfer_requires_withdrawal")
        anchors = self._binding_opening_anchors(target, accounts)
        if anchors:
            blockers.append("source_backed_opening_anchor")
        value_anchors = self._binding_dated_value_anchors(target)
        if value_anchors:
            blockers.append("source_backed_dated_value_anchor")
        if self._binding_loan_setup_anchor(target):
            blockers.append("source_backed_borrowing_anchor")
        ordinary_blockers = ()
        try:
            self._require_ordinary_binding_change(target)
        except ProfileFormatError as exc:
            if str(exc) not in {
                "account_binding_has_pending_transfer",
                "account_binding_has_journal_history",
                "account_binding_has_overlap_review_history",
                "account_binding_has_transfer_review_history",
                "account_binding_has_correction_history",
                "account_binding_source_backed_opening_anchor",
                "account_binding_source_backed_dated_value_anchor",
                "account_binding_source_backed_borrowing_anchor",
            }:
                raise
            ordinary_blockers = (str(exc),)
        ceiling = self.connection.execute("SELECT coalesce(max(revision_id),0) FROM SourceOverlapReviews").fetchone()[0]
        reviews = self._binding_affected_reviews(rows, ceiling)
        transfer_ceiling = self.connection.execute(
            "SELECT coalesce(max(revision_id),0) FROM TransferPairReviews"
        ).fetchone()[0]
        transfer_reviews = self._binding_affected_transfer_reviews(rows, transfer_ceiling)
        transfer_ids = tuple(row[0] for row in transfer_reviews)
        affected_ids = {row_id for review in reviews for row_id in review[1:3]}
        affected_ids.update(row_id for review in transfer_reviews for row_id in review[1:3])
        affected_rows = []
        account_names = {account.id: account.name for account in self.financial_accounts()}
        for (source_id,) in self.connection.execute("SELECT DISTINCT source_sha256 FROM SourceObservations"):
            source_rows = [row for row in _rows(self.load_import(source_id).evidence) if row.row_id in affected_ids]
            if not source_rows:
                continue
            source_bindings = {b.row_id: b.ledger_account_id for b in self.account_bindings(source_id)}
            affected_rows.extend(
                BindingAffectedReviewRow(
                    row.row_id,
                    source_id,
                    row.date.iso,
                    row.description.text,
                    source_bindings[row.row_id],
                    account_names.get(source_bindings[row.row_id]),
                )
                for row in source_rows
            )
        basis = _transfer_record_digest(
            "v2-binding-correction-1",
            self._source_overlap_basis(),
            self.connection.execute("SELECT * FROM OpeningDecisions ORDER BY account_id").fetchall(),
            self.connection.execute("SELECT * FROM StatementSourceReviews ORDER BY revision_id").fetchall(),
            asdict(target),
            destination_account_id,
        )
        return BindingCorrectionSnapshot(
            target,
            destination_account_id,
            evidence,
            self.active_financial_accounts(),
            accounts,
            bindings,
            rows,
            tuple(blockers),
            ordinary_blockers,
            anchors,
            tuple((row[1], row[2]) for row in reviews),
            tuple(r for r in history if r.target.source_sha256 == target.source_sha256),
            basis,
            tuple(sorted(affected_rows, key=lambda row: row.row_id)),
            transfer_ids,
            tuple(review for review in self._read_transfer_history()[1] if review.revision_id in set(transfer_ids)),
            value_anchors,
        )

    def binding_correction_snapshot(
        self, target: BindingCorrectionTarget, *, destination_account_id: str | None
    ) -> BindingCorrectionSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("binding_requires_committed_snapshot")
        if (
            isinstance(target, BindingCorrectionTarget)
            and type(target.row_ids) is tuple
            and all(type(row) is str for row in target.row_ids)
        ):
            target = replace(target, row_ids=tuple(sorted(target.row_ids)))
        self.connection.execute("BEGIN")
        try:
            return self._binding_correction_snapshot(target, destination_account_id)
        finally:
            self.connection.execute("ROLLBACK")

    def correct_reviewed_binding(
        self,
        target: BindingCorrectionTarget,
        *,
        destination_account_id: str | None,
        expected_basis_sha256: str,
        reason: str,
    ) -> BindingCorrection:
        """Change only reviewed assignment state; journal/source identities remain immutable."""
        self._require_writable()
        if self.connection.in_transaction:
            raise ProfileFormatError("binding_requires_committed_snapshot")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500 or type(expected_basis_sha256) is not str:
            raise ProfileFormatError("binding_correction_invalid")
        reason = reason.strip()
        if (
            isinstance(target, BindingCorrectionTarget)
            and type(target.row_ids) is tuple
            and all(type(row) is str for row in target.row_ids)
        ):
            target = replace(target, row_ids=tuple(sorted(target.row_ids)))
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            history = self._read_binding_corrections()
            for record in history:
                saved_basis = self.connection.execute(
                    "SELECT request_basis FROM BindingCorrections WHERE correction_id=?", (record.correction_id,)
                ).fetchone()[0]
                if (
                    record.target == target
                    and record.new_account_ids == (destination_account_id,) * len(record.prior_account_ids)
                    and saved_basis == expected_basis_sha256
                    and record.reason == reason
                ):
                    self.connection.execute("COMMIT")
                    return record
            selected = self._binding_correction_snapshot(target, destination_account_id)
            if expected_basis_sha256 != selected.basis_sha256:
                raise ProfileFormatError("binding_changed_since_selection")
            if selected.blockers:
                raise ProfileFormatError("binding_correction_" + selected.blockers[0])
            ceiling = self.connection.execute(
                "SELECT coalesce(max(revision_id),0) FROM SourceOverlapReviews"
            ).fetchone()[0]
            reviews = self._binding_affected_reviews(selected.affected_row_ids, ceiling)
            transfer_ceiling = self.connection.execute(
                "SELECT coalesce(max(revision_id),0) FROM TransferPairReviews"
            ).fetchone()[0]
            transfer_reviews = self._binding_affected_transfer_reviews(selected.affected_row_ids, transfer_ceiling)
            if target.mode == "source":
                self.connection.execute(
                    "DELETE FROM SourceAccountBindings WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                    (target.source_sha256, target.source_identity, target.source_identity_form),
                )
                if destination_account_id is not None:
                    self.connection.execute(
                        "INSERT INTO SourceAccountBindings VALUES (?,?,?,?)",
                        (
                            target.source_sha256,
                            target.source_identity,
                            target.source_identity_form,
                            destination_account_id,
                        ),
                    )
            elif target.mode == "file":
                self.connection.execute(
                    "DELETE FROM FileAccountAssertions WHERE source_sha256=?", (target.source_sha256,)
                )
                if destination_account_id is not None:
                    self.connection.execute(
                        "INSERT INTO FileAccountAssertions VALUES (?,?)", (target.source_sha256, destination_account_id)
                    )
            else:
                self.connection.executemany(
                    "DELETE FROM RowAccountAssignments WHERE row_id=?", ((row,) for row in target.row_ids)
                )
                if destination_account_id is not None:
                    self.connection.executemany(
                        "INSERT INTO RowAccountAssignments VALUES (?,?)",
                        ((row, destination_account_id) for row in target.row_ids),
                    )
            edges = []
            for review in reviews:
                cursor = self.connection.execute(
                    "INSERT INTO SourceOverlapReviews (left_row_id,right_row_id,decision,retained_row_id,basis_sha256,reason) VALUES (?,?,'pending',NULL,?,?)",
                    (review[1], review[2], expected_basis_sha256, reason),
                )
                pending = self.connection.execute(
                    "SELECT * FROM SourceOverlapReviews WHERE revision_id=?", (cursor.lastrowid,)
                ).fetchone()
                edges.append((review, pending))
            number = self.connection.execute(
                "SELECT coalesce(max(correction_id),0)+1 FROM BindingCorrections"
            ).fetchone()[0]
            created = self.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
            new_accounts = (destination_account_id,) * len(selected.current_account_ids)
            new_bindings = tuple(
                AccountBinding(
                    row,
                    destination_account_id,
                    {"source": "source", "file": "file", "rows": "row"}[target.mode]
                    if destination_account_id is not None
                    else None,
                )
                for row in selected.affected_row_ids
            )
            fields = (
                number,
                target.source_sha256,
                json.dumps(asdict(target), sort_keys=True, separators=(",", ":")),
                self._binding_context_json(selected.current_account_ids, selected.current_bindings),
                self._binding_context_json(new_accounts, new_bindings),
                json.dumps(
                    {
                        "review_ceiling": ceiling,
                        "edges": edges,
                        "transfer_review_ceiling": transfer_ceiling,
                        "transfer_reviews": transfer_reviews,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                expected_basis_sha256,
                reason,
            )
            self.connection.execute(
                "INSERT INTO BindingCorrections VALUES (?,?,?,?,?,?,?,?,?,?)",
                (*fields, _transfer_record_digest(*fields, created), created),
            )
            result = next(row for row in self._read_binding_corrections() if row.correction_id == number)
            self._validate_common_journal_read()
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def source_account_bindings(self, source_sha256: str) -> tuple[SourceAccountBinding, ...]:
        """Show each identity printed by a source and its explicit ledger decision."""
        self._read_binding_corrections()
        evidence = self.load_import(source_sha256).evidence
        return self._source_account_bindings_for_evidence(source_sha256, evidence)

    def _source_account_bindings_for_evidence(
        self, source_sha256: str, evidence: SourceEvidence, *, _assignments=None
    ) -> tuple[SourceAccountBinding, ...]:
        """Resolve a source already verified in the caller's current read."""
        payload = evidence.payload
        if isinstance(payload, StatementPayload):
            identities = tuple((account.source_identity, account.source_identity_form) for account in payload.accounts)
        else:
            identities = tuple(
                dict.fromkeys(
                    (row.source_account, row.source_account_form)
                    for row in payload.rows
                    if row.source_account is not None
                )
            )
        saved = (
            {
                (identity, form): account_id
                for identity, form, account_id in self.connection.execute(
                    "SELECT source_identity,source_identity_form,ledger_account_id "
                    "FROM SourceAccountBindings WHERE source_sha256=?",
                    (source_sha256,),
                )
            }
            if _assignments is None
            else _assignments
        )
        return tuple(SourceAccountBinding(identity, form, saved.get((identity, form))) for identity, form in identities)

    def bind_source_account(
        self, source_sha256: str, source_identity: str, source_identity_form: str, account_id: str
    ) -> None:
        """Bind one printed account identity after an explicit user decision."""
        self._require_writable()
        if (source_identity, source_identity_form) not in {
            (binding.source_identity, binding.source_identity_form)
            for binding in self.source_account_bindings(source_sha256)
        }:
            raise ProfileFormatError("source_account_missing")
        self._require_statement_account(account_id)
        self._require_active_account_identity(account_id)
        with self._atomic_write("bind_source_account"):
            self._require_active_account_identity(account_id)
            prior = self.connection.execute(
                "SELECT ledger_account_id FROM SourceAccountBindings "
                "WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                (source_sha256, source_identity, source_identity_form),
            ).fetchone()
            if prior != (account_id,):
                self._require_ordinary_binding_change(
                    BindingCorrectionTarget(source_sha256, "source", source_identity, source_identity_form)
                )
                self.connection.execute(
                    "INSERT INTO SourceAccountBindings VALUES (?,?,?,?) "
                    "ON CONFLICT(source_sha256,source_identity,source_identity_form) "
                    "DO UPDATE SET ledger_account_id=excluded.ledger_account_id",
                    (source_sha256, source_identity, source_identity_form, account_id),
                )

    def clear_source_account_binding(self, source_sha256: str, source_identity: str, source_identity_form: str) -> None:
        self._require_writable()
        if (source_identity, source_identity_form) not in {
            (binding.source_identity, binding.source_identity_form)
            for binding in self.source_account_bindings(source_sha256)
        }:
            raise ProfileFormatError("source_account_missing")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            if self.connection.execute(
                "SELECT 1 FROM SourceAccountBindings WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                (source_sha256, source_identity, source_identity_form),
            ).fetchone():
                self._require_ordinary_binding_change(
                    BindingCorrectionTarget(source_sha256, "source", source_identity, source_identity_form)
                )
            self.connection.execute(
                "DELETE FROM SourceAccountBindings WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                (source_sha256, source_identity, source_identity_form),
            )
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def assert_file_account(self, source_sha256: str, account_id: str) -> None:
        """Assert that every accountless row belongs to one financial account."""
        self._require_writable()
        self._require_active_account_identity(account_id)
        self._require_statement_account(account_id)
        evidence = self.load_import(source_sha256).evidence
        payload = evidence.payload
        if (
            not isinstance(payload, ActivityExportPayload)
            or not payload.rows
            or any(row.source_account is not None for row in payload.rows)
        ):
            raise ProfileFormatError("file_account_assertion_requires_accountless_export")
        with self._atomic_write("assert_file_account"):
            self._require_active_account_identity(account_id)
            if self.connection.execute(
                "SELECT 1 FROM RowAccountAssignments a JOIN SourceObservations o ON o.row_id=a.row_id "
                "WHERE o.source_sha256=? LIMIT 1",
                (source_sha256,),
            ).fetchone():
                raise ProfileFormatError("file_account_assertion_conflicts_with_row_assignments")
            prior = self.connection.execute(
                "SELECT ledger_account_id FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,)
            ).fetchone()
            if prior != (account_id,):
                self._require_ordinary_binding_change(BindingCorrectionTarget(source_sha256, "file"))
            self.connection.execute(
                "INSERT INTO FileAccountAssertions VALUES (?,?) "
                "ON CONFLICT(source_sha256) DO UPDATE SET ledger_account_id=excluded.ledger_account_id",
                (source_sha256, account_id),
            )

    def clear_file_account_assertion(self, source_sha256: str) -> None:
        self._require_writable()
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            if self.connection.execute(
                "SELECT 1 FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,)
            ).fetchone():
                self._require_ordinary_binding_change(BindingCorrectionTarget(source_sha256, "file"))
            self.connection.execute("DELETE FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,))
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def assign_row_account(self, row_id: str, account_id: str) -> None:
        """Assign one accountless row in an export reviewed row by row."""
        self._require_writable()
        self._require_active_account_identity(account_id)
        row = self.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (row_id,)
        ).fetchone()
        if row is None:
            raise ProfileFormatError("observation_missing")
        self.assign_rows_account(row[0], (row_id,), account_id)

    def assign_rows_account(self, source_sha256: str, row_ids: tuple[str, ...], account_id: str) -> None:
        """Atomically assign selected rows in a mixed, accountless export."""
        self._require_writable()
        self._require_active_account_identity(account_id)
        self._require_statement_account(account_id)
        evidence = self.load_import(source_sha256).evidence
        payload = evidence.payload
        if (
            not isinstance(payload, ActivityExportPayload)
            or not row_ids
            or len(set(row_ids)) != len(row_ids)
            or not set(row_ids) <= {row.row_id for row in payload.rows if row.source_account is None}
        ):
            raise ProfileFormatError("row_account_assignment_requires_accountless_export")
        with self._atomic_write("assign_rows_account"):
            self._require_active_account_identity(account_id)
            if self.connection.execute(
                "SELECT 1 FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,)
            ).fetchone():
                raise ProfileFormatError("row_account_assignment_conflicts_with_file_assertion")
            prior = self._row_assignments(row_ids)
            changed = tuple(sorted(row_id for row_id in row_ids if prior.get(row_id) != account_id))
            if changed:
                self._require_ordinary_binding_change(BindingCorrectionTarget(source_sha256, "rows", row_ids=changed))
            self.connection.executemany(
                "INSERT INTO RowAccountAssignments VALUES (?,?) "
                "ON CONFLICT(row_id) DO UPDATE SET ledger_account_id=excluded.ledger_account_id",
                ((row_id, account_id) for row_id in row_ids),
            )

    def clear_row_account_assignment(self, row_id: str) -> None:
        row = self.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (row_id,)
        ).fetchone()
        if row is None:
            raise ProfileFormatError("observation_missing")
        self.clear_row_account_assignments(row[0], (row_id,))

    def clear_row_account_assignments(self, source_sha256: str, row_ids: tuple[str, ...]) -> None:
        self._require_writable()
        evidence = self.load_import(source_sha256).evidence
        if len(set(row_ids)) != len(row_ids) or not set(row_ids) <= {row.row_id for row in _rows(evidence)}:
            raise ProfileFormatError("invalid_row_assignment_selection")
        if not row_ids:
            return
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            assigned = tuple(self._row_assignments(row_ids))
            if assigned:
                self._require_ordinary_binding_change(
                    BindingCorrectionTarget(source_sha256, "rows", row_ids=tuple(sorted(assigned)))
                )
            self.connection.executemany(
                "DELETE FROM RowAccountAssignments WHERE row_id=?", ((row_id,) for row_id in row_ids)
            )
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def account_bindings(self, source_sha256: str) -> tuple[AccountBinding, ...]:
        """Show effective user decisions; unassigned rows remain unresolved."""
        evidence = self.load_import(source_sha256).evidence
        self._read_binding_corrections()
        return self._account_bindings_for_evidence(source_sha256, evidence)

    def accountless_binding_review_snapshot(self, source_sha256: str) -> AccountlessBindingReviewSnapshot:
        """Read accountless evidence, assignments and selection guards together.

        Related history is validated once for this operation. Per-row guard data
        is then derived from that validated state, without rebuilding the full
        archive/correction preview for each row or selection change.
        """
        if self.connection.in_transaction:
            raise ProfileFormatError("binding_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            evidence = self.load_import(source_sha256).evidence
            payload = evidence.payload
            if not isinstance(payload, ActivityExportPayload) or not any(
                row.source_account is None for row in payload.rows
            ):
                raise ProfileFormatError("account_review_requires_accountless_export")
            self._validate_account_metadata()
            self._active_consumed()
            self._validate_loan_history()
            corrections = self._read_binding_corrections()
            accounts = self.active_financial_accounts()
            rows = tuple(row for row in payload.rows if row.source_account is None)
            bindings = tuple(
                binding
                for row, binding in zip(
                    payload.rows, self._account_bindings_for_evidence(source_sha256, evidence), strict=True
                )
                if row.source_account is None
            )
            source_rows = {row.row_id for row in payload.rows}
            posted = frozenset(
                row_id
                for (row_id,) in self.connection.execute(
                    "SELECT row_id FROM JournalAllocations UNION SELECT row_id FROM LoanSourceUses"
                )
                if row_id in source_rows
            )
            overlap = frozenset(
                row_id
                for pair in self.connection.execute("SELECT left_row_id,right_row_id FROM SourceOverlapReviews")
                for row_id in pair
                if row_id in source_rows
            )
            transfer = frozenset(
                row_id
                for pair in self.connection.execute("SELECT outgoing_row_id,incoming_row_id FROM TransferPairReviews")
                for row_id in pair
                if row_id in source_rows
            )
            correction_rows = set()
            for correction in corrections:
                target = correction.target
                if target.source_sha256 != source_sha256:
                    continue
                if target.mode == "file":
                    correction_rows.update(source_rows)
                elif target.mode == "rows":
                    correction_rows.update(target.row_ids)
                else:
                    correction_rows.update(
                        row.row_id
                        for row in payload.rows
                        if (row.source_account, row.source_account_form)
                        == (target.source_identity, target.source_identity_form)
                    )
            source_openings = {
                account.id
                for account in accounts
                if (history := self.opening_decision_history(account.id))
                and history[0].origin == "source"
                and history[0].state == "active"
            }
            source_review_accounts = {
                account_id
                for (account_id,) in self.connection.execute(
                    "SELECT DISTINCT account_id FROM StatementSourceReviews WHERE source_sha256=?", (source_sha256,)
                )
            }
            source_opening_locked = bool(source_review_accounts.intersection(source_openings))
            row_assignments = self._row_assignments(tuple(row.row_id for row in rows))
            row_blockers = {}
            for binding in bindings:
                row_id = binding.row_id
                row_blockers[row_id] = tuple(
                    code
                    for code, blocked in (
                        ("account_binding_has_journal_history", row_id in posted),
                        ("account_binding_has_overlap_review_history", row_id in overlap),
                        ("account_binding_has_transfer_review_history", row_id in transfer),
                        ("account_binding_has_correction_history", row_id in correction_rows),
                        (
                            "account_binding_source_backed_opening_anchor",
                            source_opening_locked or row_assignments.get(row_id) in source_openings,
                        ),
                    )
                    if blocked
                )
            file_eligible = len(rows) == len(payload.rows)
            file_blockers = ()
            if file_eligible:
                file_assignment = self.connection.execute(
                    "SELECT ledger_account_id FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,)
                ).fetchone()
                file_opening_locked = source_opening_locked or (
                    file_assignment is not None and file_assignment[0] in source_openings
                )
                file_row_blockers = {
                    row_id: tuple(code for code in codes if code != "account_binding_source_backed_opening_anchor")
                    + (("account_binding_source_backed_opening_anchor",) if file_opening_locked else ())
                    for row_id, codes in row_blockers.items()
                }
                file_blockers = _ordinary_binding_blockers_from_rows(tuple(file_row_blockers), file_row_blockers)
            return AccountlessBindingReviewSnapshot(
                evidence,
                rows,
                bindings,
                accounts,
                file_eligible,
                posted,
                overlap,
                file_blockers,
                tuple(row_blockers.items()),
            )
        finally:
            self.connection.execute("ROLLBACK")

    def _account_bindings_for_evidence(
        self, source_sha256: str, evidence: SourceEvidence, *, _decisions=None
    ) -> tuple[AccountBinding, ...]:
        """Reuse verified evidence after validating binding-correction history."""
        if _decisions is None:
            file_row = self.connection.execute(
                "SELECT ledger_account_id FROM FileAccountAssertions WHERE source_sha256=?", (source_sha256,)
            ).fetchone()
            file_account_id = file_row[0] if file_row else None
            row_assignments = dict(
                self.connection.execute(
                    "SELECT a.row_id,a.ledger_account_id FROM RowAccountAssignments a "
                    "JOIN SourceObservations o ON o.row_id=a.row_id WHERE o.source_sha256=?",
                    (source_sha256,),
                )
            )
            saved_source_assignments = None
        else:
            file_account_id, row_assignments, saved_source_assignments = _decisions
        source_assignments = {
            (binding.source_identity, binding.source_identity_form): binding.ledger_account_id
            for binding in self._source_account_bindings_for_evidence(
                source_sha256, evidence, _assignments=saved_source_assignments
            )
        }
        result = []
        for row in _rows(evidence):
            if row.row_id in row_assignments:
                result.append(AccountBinding(row.row_id, row_assignments[row.row_id], "row"))
            elif row.source_account is not None and source_assignments.get(
                (row.source_account, row.source_account_form)
            ):
                result.append(
                    AccountBinding(
                        row.row_id, source_assignments[(row.source_account, row.source_account_form)], "source"
                    )
                )
            elif row.source_account is None and file_account_id is not None:
                result.append(AccountBinding(row.row_id, file_account_id, "file"))
            else:
                result.append(AccountBinding(row.row_id, None, None))
        return tuple(result)

    def journal_history_row_ids(self, source_sha256: str) -> frozenset[str]:
        """Rows whose account assignment is locked by any posted journal history."""
        self.load_import(source_sha256)
        return frozenset(
            row_id
            for (row_id,) in self.connection.execute(
                "SELECT DISTINCT a.row_id FROM JournalAllocations a "
                "JOIN SourceObservations o ON o.row_id=a.row_id WHERE o.source_sha256=? UNION SELECT a.row_id FROM LoanSourceUses a JOIN SourceObservations o ON o.row_id=a.row_id WHERE o.source_sha256=?",
                (source_sha256, source_sha256),
            )
        )

    def source_imported(self, source: bytes) -> bool:
        """Check an exact-source retry before invoking a parser."""
        if type(source) is not bytes or not 0 < len(source) <= MAX_SOURCE_BYTES:
            raise ProfileFormatError("source_size")
        return (
            self.connection.execute("SELECT 1 FROM Sources WHERE sha256=?", (_digest(source),)).fetchone() is not None
        )

    def source_ids(self) -> tuple[str, ...]:
        """List saved imports in their original insertion order, newest first."""
        return tuple(row[0] for row in self.connection.execute("SELECT sha256 FROM Sources ORDER BY rowid DESC"))

    def _summary_value_indexes(self):
        histories, current = {}, {}
        for value in self._read_dated_values():
            if value.source_proof is not None:
                proof = value.source_proof
                histories.setdefault(
                    (proof.source_sha256, proof.source_identity, proof.source_identity_form), []
                ).append(value)
            if value.state == "active":
                current.setdefault((value.account_id, value.value_date), []).append(value)
        return (
            {key: tuple(values) for key, values in histories.items()},
            {key: tuple(values) for key, values in current.items()},
        )

    def _statement_summary_proof(self, evidence, section, account_id, accounts, assigned, digest):
        blockers = list(summary_shape_blockers(evidence))
        account = accounts.get(account_id)
        if account is None:
            blockers.append("statement_summary_account_required")
        elif any(assigned.get(row.row_id) != account_id for row in section.rows):
            blockers.append("statement_summary_binding_mixed")
        proof = None
        if not blockers:
            try:
                proof = make_source_value_proof(
                    evidence,
                    section,
                    financial_kind=account.kind,
                    tracking_scope=account.tracking_scope,
                    evidence_sha256=digest,
                    review_annotation=self._source_value_annotation(
                        account_id,
                        evidence.source_sha256,
                        source_identity=section.source_identity,
                        source_identity_form=section.source_identity_form,
                    ),
                )
            except ValueError as exc:
                blockers.append(str(exc))
        return proof, tuple(blockers)

    @staticmethod
    def _statement_summary_value_state(evidence, section, account_id, proof, blockers, indexes):
        histories, current = indexes
        history = histories.get((evidence.source_sha256, section.source_identity, section.source_identity_form), ())
        points = current.get((account_id, date.fromisoformat(proof.value_date.iso)), ()) if proof is not None else ()
        return (
            *summary_value_state(
                proof, account_id=account_id, history=history, current_values=points, blockers=blockers
            ),
            history,
        )

    def statement_summary_snapshot(self, source_sha256: str) -> StatementSummarySnapshot:
        """Review one finite statement summary without inventing financial activity."""
        from parsetrail.core.v2_import_accounts import _profile_identity

        if self.connection.in_transaction:
            raise ProfileFormatError("statement_summary_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with (
                self._verified_source_operation(retained_sources=frozenset({source_sha256})),
                self._deferred_dated_proof_validation(),
            ):
                profile_identity = _profile_identity(self)
                evidence = self.load_import(source_sha256).evidence
                if evidence.parser_id not in SUMMARY_VALUE_PARSERS:
                    raise ProfileFormatError("statement_summary_family_unsupported")
                payload = evidence.payload
                if not isinstance(payload, StatementPayload):
                    raise ProfileFormatError("statement_summary_shape_unsupported")
                accounts = {account.id: account for account in self.financial_accounts()}
                assignments = {
                    (identity, form): account_id
                    for identity, form, account_id in self.connection.execute(
                        "SELECT source_identity,source_identity_form,ledger_account_id FROM SourceAccountBindings WHERE source_sha256=?",
                        (source_sha256,),
                    )
                }
                assigned = {
                    binding.row_id: binding.ledger_account_id for binding in self.account_bindings(source_sha256)
                }
                digest = self.connection.execute(
                    "SELECT sha256 FROM EvidenceSnapshots WHERE source_sha256=?", (source_sha256,)
                ).fetchone()[0]
                indexes = self._summary_value_indexes()
                basis = self._account_anchor_basis()
                reviews, sections = {}, []
                for section in payload.accounts:
                    account_id = assignments.get((section.source_identity, section.source_identity_form))
                    account = accounts.get(account_id)
                    proof, blockers = self._statement_summary_proof(
                        evidence, section, account_id, accounts, assigned, digest
                    )
                    status, active, conflicts, blockers, history = self._statement_summary_value_state(
                        evidence, section, account_id, proof, blockers, indexes
                    )
                    candidate = None
                    if account is not None and not blockers:
                        if account_id not in reviews:
                            reviews[account_id] = {
                                review.revision_id: review
                                for review in self.statement_source_review_history(account_id)
                            }
                        candidate = self._source_value_candidate(
                            account, source_sha256, section, evidence, digest, reviews[account_id]
                        )
                    sections.append(
                        StatementSummarySection(
                            section.source_identity,
                            section.source_identity_form,
                            account_id,
                            account.name if account is not None else None,
                            section.opening,
                            section.closing,
                            section.rows,
                            candidate,
                            basis if candidate is not None else None,
                            active,
                            history,
                            conflicts,
                            blockers,
                            status,
                        )
                    )
                self._finish_deferred_dated_proofs()
                if _profile_identity(self) != profile_identity:
                    raise ProfileFormatError("statement_summary_profile_changed")
                return StatementSummarySnapshot(
                    source_sha256,
                    evidence.parser_id,
                    payload.start,
                    payload.end,
                    payload.capture_verified,
                    payload.independent_balance_verified,
                    tuple(sections),
                    summary_shape_blockers(evidence),
                    profile_identity,
                )
        finally:
            self.connection.execute("ROLLBACK")

    def document_summaries(self) -> tuple[DocumentSummary, ...]:
        """Read document labels and conservative review counts in one snapshot.

        Every saved source is verified, including empty and unassigned imports.
        Labels use saved account decisions or source identities, never inferred
        ownership, missing filenames or an assertion of completed source review.
        """
        if self.connection.in_transaction:
            raise ProfileFormatError("document_summaries_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            with self._deferred_dated_proof_validation():
                return self._document_summaries()
        finally:
            self.connection.execute("ROLLBACK")

    def _document_summaries(self) -> tuple[DocumentSummary, ...]:
        accounts = {account.id: account for account in self.financial_accounts()}
        consumed = self._active_consumed()
        from parsetrail.core.v2_review_decisions import zero_history

        reviewed_zeros = {
            r.row_id for r in {r.row_id: r for r in zero_history(self)}.values() if r.action == "reviewed"
        }
        source_accounts = {}
        from parsetrail.core.v2_loan_setup import discover

        pending_setups = {}
        for setup in discover(self):
            if setup.status in {"waiting_for_funding", "blocked"}:
                pending_setups[setup.source_sha256] = pending_setups.get(setup.source_sha256, 0) + 1
        for source_id, identity, form, account_id in self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form,ledger_account_id FROM SourceAccountBindings"
        ):
            source_accounts.setdefault(source_id, {})[identity, form] = account_id
        summaries = {}
        periods = {}
        summary_indexes = None
        summary_digests = dict(self.connection.execute("SELECT source_sha256,sha256 FROM EvidenceSnapshots"))
        for source_id, saved, bindings in self._iter_verified_bound_imports():
            evidence = saved.evidence
            payload = evidence.payload
            rows = _rows(evidence)
            assigned = {binding.row_id: binding.ledger_account_id for binding in bindings}
            identities = (
                tuple((section.source_identity, section.source_identity_form) for section in payload.accounts)
                if isinstance(payload, StatementPayload)
                else tuple(dict.fromkeys((row.source_account, row.source_account_form) for row in rows))
            )
            source_account_ids = tuple(
                source_accounts[source_id][identity]
                for identity in identities
                if identity in source_accounts.get(source_id, {})
            )
            bound_accounts = tuple(
                accounts[account_id]
                for account_id in dict.fromkeys(
                    [binding.ledger_account_id for binding in bindings] + list(source_account_ids)
                )
                if account_id in accounts
            )
            identity_labels = tuple(
                f"Ending {identity[-4:]}" if form in {"full", "last_four"} else identity
                for identity, form in identities
                if identity is not None
            )
            start = payload.start if isinstance(payload, StatementPayload) else payload.activity_start
            end = payload.end if isinstance(payload, StatementPayload) else payload.activity_end
            if isinstance(payload, StatementPayload) and start.iso is not None:
                for account_id in set(source_account_ids):
                    periods.setdefault(self.canonical_account_id(account_id), []).append(
                        (start.iso, end.iso, source_id)
                    )
            activity = tuple(row for row in rows if row.row_role == "activity")
            identity_rows = {}
            for row in rows:
                if row.source_account is not None:
                    identity_rows.setdefault((row.source_account, row.source_account_form), []).append(row)
            unassigned_identities = sum(
                source_accounts.get(source_id, {}).get(identity) is None
                and (
                    not identity_rows.get(identity)
                    or any(assigned.get(row.row_id) is None for row in identity_rows[identity])
                )
                for identity in identities
                if identity[0] is not None
            )
            institutions = {account.institution_key for account in bound_accounts}
            association_bases = {binding.basis for binding in bindings if binding.ledger_account_id is not None}
            if source_account_ids:
                association_bases.add("source")
            association_kind = (
                "unassigned"
                if not association_bases
                else "mixed"
                if len(association_bases) > 1
                else {"source": "source", "file": "file", "row": "rows"}[next(iter(association_bases))]
            )
            pending_summary_values = reviewed_summary_values = 0
            if evidence.parser_id in SUMMARY_VALUE_PARSERS:
                if summary_indexes is None:
                    summary_indexes = self._summary_value_indexes()
                summary_sections = payload.accounts if isinstance(payload, StatementPayload) else ()
                for section in summary_sections:
                    account_id = source_accounts.get(source_id, {}).get(
                        (section.source_identity, section.source_identity_form)
                    )
                    proof, blockers = self._statement_summary_proof(
                        evidence, section, account_id, accounts, assigned, summary_digests[source_id]
                    )
                    status, *_rest = self._statement_summary_value_state(
                        evidence, section, account_id, proof, blockers, summary_indexes
                    )
                    reviewed_summary_values += status == "reviewed"
                pending_summary_values = max(1, len(summary_sections)) - reviewed_summary_values
            self._validate_deferred_dated_source(source_id, evidence, summary_digests[source_id])
            summaries[source_id] = DocumentSummary(
                source_id,
                evidence.parser_id,
                payload.kind,
                next(iter(institutions)) if len(institutions) == 1 else None,
                identity_labels,
                tuple(dict.fromkeys(self.effective_account_name(account.id) for account in bound_accounts)),
                date.fromisoformat(start.iso) if start.iso else None,
                date.fromisoformat(end.iso) if end.iso else None,
                start.provenance,
                end.provenance,
                len(rows),
                sum(
                    (row.row_id not in consumed or consumed[row.row_id] != row.amount.minor)
                    and row.row_id not in reviewed_zeros
                    for row in activity
                ),
                sum(assigned.get(row.row_id) is None for row in activity),
                any(row.source_account is None for row in activity),
                isinstance(payload, StatementPayload) or any(row.source_account is not None for row in rows),
                unassigned_source_accounts=unassigned_identities,
                associated_account_ids=tuple(
                    dict.fromkeys(self.canonical_account_id(account.id) for account in bound_accounts)
                ),
                association_kind=association_kind,
                association_complete=bool(bound_accounts)
                and not unassigned_identities
                and all(binding.ledger_account_id in accounts for binding in bindings),
                assigned_row_count=sum(binding.ledger_account_id in accounts for binding in bindings),
                pending_summary_values=pending_summary_values,
                reviewed_summary_values=reviewed_summary_values,
                pending_loan_setups=pending_setups.get(source_id, 0),
            )
        overlaps = {}
        for account_periods in periods.values():
            active = []
            for start, end, source_id in sorted(account_periods):
                active = [(other_end, other_id) for other_end, other_id in active if other_end >= start]
                for _other_end, other_id in active:
                    if other_id != source_id:
                        overlaps.setdefault(source_id, set()).add(other_id)
                        overlaps.setdefault(other_id, set()).add(source_id)
                active.append((end, source_id))
        for source_id, others in overlaps.items():
            summaries[source_id] = replace(summaries[source_id], overlapping_source_ids=tuple(sorted(others)))
        return tuple(summaries[source_id] for source_id in self.source_ids())

    def statement_coverage(self) -> tuple[StatementCoverageRow, ...]:
        """Compare printed periods on explicitly bound statements, without certifying coverage."""
        sections: dict[str, list[tuple[str, SourceEvidence, StatementPayload, StatementAccount]]] = {}
        saved: dict[str, SourceEvidence] = {}
        for source_id, identity, form, account_id in self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form,ledger_account_id "
            "FROM SourceAccountBindings ORDER BY source_sha256,source_identity"
        ):
            evidence = saved.get(source_id)
            if evidence is None:
                evidence = self.load_import(source_id).evidence
                saved[source_id] = evidence
            payload = evidence.payload
            if not isinstance(payload, StatementPayload):
                continue
            account = next(
                (
                    item
                    for item in payload.accounts
                    if (item.source_identity, item.source_identity_form) == (identity, form)
                ),
                None,
            )
            if account is None:
                raise ProfileFormatError("coverage_bound_source_account_missing")
            sections.setdefault(account_id, []).append((source_id, evidence, payload, account))
        rows = []
        for financial in self.financial_accounts():
            bound = sorted(
                sections.get(financial.id, ()),
                key=lambda item: (item[2].start.iso or "9999-12-31", item[2].end.iso, item[0]),
            )
            latest_end: date | None = None
            latest_closers: list[tuple[str, StatementPayload, StatementAccount]] = []
            for source_id, evidence, payload, account in bound:
                start = date.fromisoformat(payload.start.iso) if payload.start.iso is not None else None
                end = date.fromisoformat(payload.end.iso)
                if start is None:
                    relation = "unknown_start"
                elif latest_end is None:
                    relation = "first_known"
                elif start <= latest_end:
                    relation = "overlap"
                elif (start - latest_end).days > 1:
                    relation = "gap"
                else:
                    relation = "adjacent"
                comparison = "not_adjacent"
                compared_source = None
                if relation == "adjacent":
                    if len(latest_closers) != 1:
                        comparison = "ambiguous_prior"
                    else:
                        previous_source, previous_payload, previous_account = latest_closers[0]
                        compared_source = previous_source
                        if (
                            payload.start.provenance != "observed"
                            or previous_payload.end.provenance != "observed"
                            or not admitted_statement_scope(
                                evidence.parser_id, account.balance_scope, financial.kind, financial.tracking_scope
                            )
                            or not admitted_statement_scope(
                                saved[previous_source].parser_id,
                                previous_account.balance_scope,
                                financial.kind,
                                financial.tracking_scope,
                            )
                            or account.opening is None
                            or previous_account.closing is None
                            or account.opening.provenance != "observed"
                            or previous_account.closing.provenance != "observed"
                            or account.opening.minor is None
                            or previous_account.closing.minor is None
                        ):
                            comparison = "unavailable"
                        else:
                            comparison = (
                                "same" if previous_account.closing.minor == account.opening.minor else "different"
                            )
                rows.append(
                    StatementCoverageRow(
                        financial.id,
                        financial.name,
                        source_id,
                        evidence.parser_id,
                        start,
                        end,
                        payload.start.provenance,
                        payload.end.provenance,
                        relation,
                        account.balance_scope,
                        account.opening,
                        account.closing,
                        payload.independent_balance_verified,
                        payload.capture_verified,
                        comparison,
                        compared_source,
                        account.source_identity,
                        account.source_identity_form,
                    )
                )
                if start is not None and (latest_end is None or end > latest_end):
                    latest_end = end
                    latest_closers = [(source_id, payload, account)]
                elif start is not None and end == latest_end:
                    latest_closers.append((source_id, payload, account))
        return tuple(rows)

    def statement_journal_comparisons(self) -> tuple[StatementJournalComparison, ...]:
        """Compare printed period movement with journal movement without certifying reconciliation."""
        coverage = self.statement_coverage()
        consumed = self._active_consumed()
        journal = tuple(
            _decode_journal(payload) for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries")
        )
        inactive_keys = self._inactive_journal_keys()
        derived_parents = dict(
            self.connection.execute("SELECT observation_id,row_id FROM DerivedFinancialObservations")
        )
        active_dates: dict[str, list[date]] = {}
        for entry in journal:
            if entry.key in inactive_keys:
                continue
            for posting in entry.postings:
                for allocation in posting.allocations:
                    active_dates.setdefault(
                        derived_parents.get(allocation.observation_id, allocation.observation_id), []
                    ).append(entry.posting_date)
        for link in self.loan_source_links():
            if link.active:
                active_dates.setdefault(link.row_id, []).append(date.fromisoformat(link.effective_date))
        financial_accounts = {account.id: account for account in self.financial_accounts()}
        account_kinds = {account.id: account.kind for account in financial_accounts.values()}
        result = []
        for section in coverage:
            payload = self.load_import(section.source_sha256).evidence.payload
            if not isinstance(payload, StatementPayload):
                raise ProfileFormatError("statement_comparison_source_invalid")
            identities = {
                (identity, form)
                for identity, form in self.connection.execute(
                    "SELECT source_identity,source_identity_form FROM SourceAccountBindings "
                    "WHERE source_sha256=? AND ledger_account_id=?",
                    (section.source_sha256, section.account_id),
                )
            }
            matched = [
                account
                for account in payload.accounts
                if (account.source_identity, account.source_identity_form) in identities
            ]
            account = matched[0] if len(matched) == 1 else None
            activity = tuple(row for row in account.rows if row.row_role == "activity") if account else ()
            row_ids = {row.row_id for row in activity}
            remaining = tuple(
                row.amount.minor - consumed.get(row.row_id, 0) for row in activity if row.amount.minor is not None
            )
            unallocated_rows = sum(amount != 0 for amount in remaining)
            unallocated_magnitude = sum(abs(amount) for amount in remaining)
            allocations_outside_period = (
                sum(
                    any(
                        not section.period_start <= used_date <= section.period_end
                        for used_date in active_dates.get(row.row_id, ())
                    )
                    for row in activity
                )
                if section.period_start is not None
                else 0
            )
            source_change = (
                sum(row.amount.minor for row in activity)
                if account is not None
                and all(row.amount.minor is not None and row.amount.provenance == "observed" for row in activity)
                else None
            )
            if (
                account is not None
                and account.balance_scope == "principal_component"
                and self.load_import(section.source_sha256).evidence.parser_id in LOAN_PARSERS
            ):
                factor = (
                    1 if self.load_import(section.source_sha256).evidence.parser_id == "pdf_wfloanper_202306" else -1
                )
                source_change = factor * sum(
                    p.amount.minor for row in activity for p in row.components if p.role == "principal"
                )
            printed_change = (
                account.closing.minor - account.opening.minor
                if account is not None
                and self._admitted_statement_scope(section.account_id, section.source_sha256, account)
                and account.opening is not None
                and account.closing is not None
                and account.opening.provenance == "observed"
                and account.closing.provenance == "observed"
                and account.opening.minor is not None
                and account.closing.minor is not None
                else None
            )
            journal_change = None
            outside_postings = 0
            if section.period_start is not None:
                journal_change = 0
                for entry in journal:
                    if section.period_start <= entry.posting_date <= section.period_end:
                        for posting in entry.postings:
                            if self.canonical_account_id(posting.account_id) != self.canonical_account_id(
                                section.account_id
                            ):
                                continue
                            journal_change += posting.amount_minor
                            if entry.key not in inactive_keys and (
                                not entry.reviewed
                                or not posting.allocations
                                or any(
                                    derived_parents.get(allocation.observation_id, allocation.observation_id)
                                    not in row_ids
                                    for allocation in posting.allocations
                                )
                            ):
                                outside_postings += 1
            difference = (
                journal_change - printed_change if journal_change is not None and printed_change is not None else None
            )
            if account is None:
                status = "Bound source section is ambiguous"
            elif not self._admitted_statement_scope(section.account_id, section.source_sha256, account):
                status = "Outside account-total balance scope"
            elif section.period_start is None:
                status = "Source period start unavailable"
            elif printed_change is None:
                status = "Printed account endpoints unavailable"
            elif source_change is None:
                status = "Observed source activity incomplete"
            elif source_change != printed_change or not payload.independent_balance_verified:
                status = "Printed source balance equation unresolved"
            elif unallocated_rows:
                status = "Source movements awaiting allocation"
            elif allocations_outside_period:
                status = "Source allocations use dates outside this period"
            elif outside_postings:
                status = "Journal has postings outside this statement evidence"
            elif difference:
                status = "Journal differs from printed change"
            elif section.relation_to_known_periods == "overlap":
                status = "Movement agrees; source periods overlap"
            elif not payload.capture_verified:
                status = "Movement agrees; source capture incomplete"
            else:
                status = "Movement agrees; reconciliation still pending"
            result.append(
                StatementJournalComparison(
                    section.account_id,
                    section.account_name,
                    account_kinds[section.account_id],
                    section.source_sha256,
                    section.period_start,
                    section.period_end,
                    printed_change,
                    source_change,
                    journal_change,
                    difference,
                    len(activity),
                    unallocated_rows,
                    unallocated_magnitude,
                    allocations_outside_period,
                    outside_postings,
                    status,
                )
            )
        return tuple(result)

    def statement_reconciliation_checks(self) -> tuple[StatementReconciliationCheck, ...]:
        """Check bound statements in one read snapshot; never change accounting state."""
        if self.connection.in_transaction:
            raise ProfileFormatError("reconciliation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            result = self._statement_reconciliation_checks()
        finally:
            self.connection.execute("ROLLBACK")
        return result

    def _reconciliation_rule_and_version(self) -> tuple[str, str]:
        """Hash inputs without requiring any source to be ready for reconciliation."""
        self._validate_journal_retirements()
        self._validate_transfer_history()
        self._validate_source_interpretation_history()
        self._validate_common_journal_read()
        rule = "v2-statement-reconciliation-6"
        version_tables = (
            ("LoanEvents", "*"),
            ("LoanEventActions", "*"),
            ("LoanSourceUses", "*"),
            ("DerivedFinancialObservations", "*"),
            ("JournalDerivedAllocations", "*"),
            ("Sources", "sha256"),
            ("EvidenceSnapshots", "source_sha256,definition_sha256,sha256"),
            ("SourceObservations", "*"),
            ("Accounts", "*"),
            ("AccountConsolidations", "*"),
            ("SourceAccountBindings", "*"),
            ("FileAccountAssertions", "*"),
            ("RowAccountAssignments", "*"),
            ("BindingCorrections", "*"),
            ("JournalEntries", "*"),
            ("JournalAllocations", "*"),
            ("JournalCorrections", "*"),
            ("JournalRetirements", "*"),
            ("StatementSourceReviews", "*"),
            ("OpeningDecisions", "*"),
            ("OpeningDecisionRevisions", "*"),
            ("AccountDatedValues", "*"),
            ("DatedValueWithdrawals", "*"),
            ("AccountLifecycleDecisions", "*"),
            ("TransferEvents", "*"),
            ("TransferEventActions", "*"),
            ("TransferPairReviews", "*"),
            ("SourceInterpretationActions", "*"),
            ("PostedRepeatRepairs", "*"),
            ("SourceOverlapReviews", "*"),
        )
        digest = hashlib.sha256(rule.encode())
        for table, columns in version_tables:
            digest.update(table.encode())
            rows = sorted(
                self.connection.execute(f"SELECT {columns} FROM {table}").fetchall(),
                key=lambda row: json.dumps(row, separators=(",", ":")),
            )
            for row in rows:
                digest.update(json.dumps(row, separators=(",", ":")).encode())
        return rule, digest.hexdigest()

    def _statement_reconciliation_checks(self, *, _source_consumer=None) -> tuple[StatementReconciliationCheck, ...]:
        rule, version = self._reconciliation_rule_and_version()
        coverage = self.statement_coverage()
        comparisons = {(row.account_id, row.source_sha256): row for row in self.statement_journal_comparisons()}
        entries = tuple(
            _decode_journal(payload) for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries")
        )
        inactive = self._inactive_journal_keys()
        reviews = {
            account.id: {review.source_sha256: review for review in self.statement_source_reviews(account.id)}
            for account in self.financial_accounts()
        }
        raw_decisions = {account.id: self.opening_decision(account.id) for account in self.financial_accounts()}
        decisions = {}
        for account in self.active_financial_accounts():
            decisions[account.id] = next(
                (
                    raw_decisions[member]
                    for member in self.account_members(account.id)
                    if raw_decisions[member] is not None and raw_decisions[member].state == "active"
                ),
                raw_decisions[account.id],
            )
        kinds = {account.id: account.kind for account in self.financial_accounts()}
        derived_parents = dict(
            self.connection.execute("SELECT observation_id,row_id FROM DerivedFinancialObservations")
        )
        verified_overlap_index = self._source_overlap_index(_source_consumer=_source_consumer)
        overlap_rows, _buckets, _reviews, overlap_aliases = verified_overlap_index
        overlap_blocks = self._source_overlap_posting_blocks(
            tuple(overlap_rows), _verified_index=verified_overlap_index
        )
        result = []
        for section in coverage:
            comparison = comparisons[(section.account_id, section.source_sha256)]
            _payload, source_section = self._bound_statement_section(section.account_id, section.source_sha256)
            source_row_ids = {row.row_id for row in source_section.rows if row.row_role == "activity"}
            review = reviews[section.account_id].get(section.source_sha256)
            opening_decision = decisions[self.canonical_account_id(section.account_id)]
            printed_opening = (
                section.opening.minor
                if self._admitted_statement_scope(section.account_id, section.source_sha256, source_section)
                and section.opening is not None
                and section.opening.provenance == "observed"
                else None
            )
            printed_closing = (
                section.closing.minor
                if self._admitted_statement_scope(section.account_id, section.source_sha256, source_section)
                and section.closing is not None
                and section.closing.provenance == "observed"
                else None
            )
            journal_opening = None
            if section.period_start is not None:
                journal_opening = sum(
                    posting.amount_minor
                    for entry in entries
                    if entry.posting_date < section.period_start
                    for posting in entry.postings
                    if self.canonical_account_id(posting.account_id) == self.canonical_account_id(section.account_id)
                )
            journal_closing = sum(
                posting.amount_minor
                for entry in entries
                if entry.posting_date <= section.period_end
                for posting in entry.postings
                if self.canonical_account_id(posting.account_id) == self.canonical_account_id(section.account_id)
            )
            opening_difference = (
                journal_opening - printed_opening
                if journal_opening is not None and printed_opening is not None
                else None
            )
            closing_difference = journal_closing - printed_closing if printed_closing is not None else None
            source_difference = (
                comparison.source_activity_change_minor - comparison.printed_change_minor
                if comparison.source_activity_change_minor is not None and comparison.printed_change_minor is not None
                else None
            )
            exceptions = []
            if not self._admitted_statement_scope(section.account_id, section.source_sha256, source_section):
                exceptions.append("account_total_scope_unavailable")
            if section.period_start is None:
                exceptions.append("source_period_start_unavailable")
            if printed_opening is None or printed_closing is None:
                exceptions.append("reported_balance_endpoints_unavailable")
            if not section.independent_balance_verified or source_difference != 0:
                exceptions.append("source_balance_equation_unverified")
            if comparison.unallocated_rows:
                exceptions.append("unallocated_source_movements")
            if comparison.allocations_outside_period:
                exceptions.append("source_allocations_outside_period")
            unsupported_postings = any(
                entry.key not in inactive
                and section.period_start is not None
                and section.period_start <= entry.posting_date <= section.period_end
                and (
                    not posting.allocations
                    or any(
                        derived_parents.get(allocation.observation_id, allocation.observation_id) not in source_row_ids
                        for allocation in posting.allocations
                    )
                )
                for entry in entries
                for posting in entry.postings
                if self.canonical_account_id(posting.account_id) == self.canonical_account_id(section.account_id)
            )
            if unsupported_postings:
                exceptions.append("postings_outside_statement_evidence")
            if opening_difference is not None and opening_difference != 0:
                exceptions.append("opening_balance_difference")
            if closing_difference is not None and closing_difference != 0:
                exceptions.append("closing_balance_difference")
            if review is None or review.opening_origin != "reported" or review.closing_origin != "reported":
                exceptions.append("source_endpoints_not_reviewed")
            if review is None or not review.timing_confirmed:
                exceptions.append("source_period_timing_unreviewed")
            if review is None or review.posting_dates != "reported":
                exceptions.append("posting_dates_not_reported")
            if opening_decision is None or opening_decision.state != "active" or opening_decision.stale:
                exceptions.append("opening_position_unverified_or_stale")
            overlapping = any(
                self.canonical_account_id(other.account_id) == self.canonical_account_id(section.account_id)
                and other.source_sha256 != section.source_sha256
                and section.period_start is not None
                and other.period_start is not None
                and section.period_start <= other.period_end
                and other.period_start <= section.period_end
                for other in coverage
            )
            warnings = []
            if any(row_id in overlap_aliases for row_id in source_row_ids):
                warnings.append("confirmed_repeated_supporting_evidence")
            if any(row_id in overlap_blocks and row_id not in overlap_aliases for row_id in source_row_ids):
                warnings.append("cross_source_occurrence_review_pending")
            if not section.capture_verified:
                warnings.append("source_capture_incomplete")
            if overlapping:
                warnings.append("overlapping_bound_source_periods")
            if section.relation_to_known_periods == "gap":
                warnings.append("calendar_gap_before_source")
            if section.endpoint_comparison == "different":
                warnings.append("adjacent_printed_endpoints_differ")
            unreviewed = any(
                entry.key not in inactive
                and entry.posting_date <= section.period_end
                and not entry.reviewed
                and any(
                    self.canonical_account_id(posting.account_id) == self.canonical_account_id(section.account_id)
                    for posting in entry.postings
                )
                for entry in entries
            )
            result.append(
                StatementReconciliationCheck(
                    self.canonical_account_id(section.account_id),
                    self.effective_account_name(section.account_id),
                    kinds[section.account_id],
                    section.source_sha256,
                    section.period_start,
                    section.period_end,
                    printed_opening,
                    journal_opening,
                    opening_difference,
                    printed_closing,
                    journal_closing,
                    closing_difference,
                    source_difference,
                    tuple(exceptions),
                    tuple(warnings),
                    not unreviewed,
                    not exceptions,
                    rule,
                    version,
                    section.balance_scope,
                    next(a.tracking_scope for a in self.financial_accounts() if a.id == section.account_id),
                )
            )
        return tuple(result)

    def save_reconciliation_decision(
        self,
        account_id: str,
        source_sha256: str,
        *,
        expected_input_version: str,
        reason: str,
    ) -> ReconciliationDecision:
        """Explicitly retain a successful current check, without posting any money."""
        self._require_writable()
        if len(self.account_members(account_id)) > 1:
            raise ProfileFormatError("consolidated_account_saved_reconciliation_not_supported")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("reconciliation_reason_required")
        if type(expected_input_version) is not str or re.fullmatch(r"[0-9a-f]{64}", expected_input_version) is None:
            raise ProfileFormatError("reconciliation_input_version_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("reconciliation_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._require_financial_account(account_id)
            checks = self._statement_reconciliation_checks()
            check = next(
                (item for item in checks if item.account_id == account_id and item.source_sha256 == source_sha256),
                None,
            )
            if check is None:
                raise ProfileFormatError("reconciliation_check_missing")
            if check.input_version != expected_input_version:
                raise ProfileFormatError("reconciliation_changed_since_selection")
            if not check.reconciled or check.exceptions or not check.posted_interpretations_reviewed:
                raise ProfileFormatError("reconciliation_check_not_successful")
            prior = self.connection.execute(
                "SELECT decision_id FROM ReconciliationDecisions "
                "WHERE account_id=? AND source_sha256=? AND rule=? AND input_version=?",
                (account_id, source_sha256, check.rule, check.input_version),
            ).fetchone()
            if prior is None:
                journal_versions = tuple(
                    (key, _digest(payload.encode()))
                    for key, payload in self.connection.execute("SELECT key,payload FROM JournalEntries ORDER BY key")
                )
                check_payload = _reconciliation_payload(check)
                _decode_reconciliation_check(check_payload)
                versions_payload = json.dumps(journal_versions, separators=(",", ":"))
                cursor = self.connection.execute(
                    "INSERT INTO ReconciliationDecisions "
                    "(account_id,source_sha256,cutoff_date,rule,input_version,check_payload,journal_versions,snapshot_sha256,reason) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        account_id,
                        source_sha256,
                        check.period_end.isoformat(),
                        check.rule,
                        check.input_version,
                        check_payload,
                        versions_payload,
                        _reconciliation_snapshot_digest(check_payload, versions_payload),
                        reason.strip(),
                    ),
                )
                decision_id = cursor.lastrowid
            else:
                decision_id = prior[0]
            saved = next(
                item for item in self._reconciliation_history(checks, account_id) if item.decision_id == decision_id
            )
            self.connection.execute("COMMIT")
            return saved
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def reconciliation_history(self, account_id: str | None = None) -> tuple[ReconciliationDecision, ...]:
        """Read immutable saved checks and their conservative current/stale status."""
        if self.connection.in_transaction:
            raise ProfileFormatError("reconciliation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            if account_id is not None:
                self._require_financial_account(account_id)
            query = "SELECT 1 FROM ReconciliationDecisions"
            parameters = ()
            if account_id is not None:
                query += " WHERE account_id=?"
                parameters = (account_id,)
            if self.connection.execute(query + " LIMIT 1", parameters).fetchone() is None:
                return ()
            checks, _unavailable = self._available_reconciliation_checks()
            return self._reconciliation_history(checks, account_id)
        finally:
            self.connection.execute("ROLLBACK")

    def _available_reconciliation_checks(
        self, *, _source_consumer=None
    ) -> tuple[tuple[StatementReconciliationCheck, ...], str | None]:
        try:
            checks = (
                self._statement_reconciliation_checks()
                if _source_consumer is None
                else self._statement_reconciliation_checks(_source_consumer=_source_consumer)
            )
            return checks, None
        except ProfileFormatError as exc:
            if str(exc) != "statement_review_requires_one_bound_section":
                raise
            return (), str(exc)

    def reconciliation_snapshot(self) -> ReconciliationSnapshot:
        """Read live checks and saved status from the same committed profile view."""
        if self.connection.in_transaction:
            raise ProfileFormatError("reconciliation_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            checks, unavailable = self._available_reconciliation_checks()
            return ReconciliationSnapshot(checks, self._reconciliation_history(checks), unavailable)
        finally:
            self.connection.execute("ROLLBACK")

    def _reconciliation_history(
        self, checks: tuple[StatementReconciliationCheck, ...] | None, account_id: str | None = None
    ) -> tuple[ReconciliationDecision, ...]:
        live = {(check.account_id, check.source_sha256): check for check in checks or ()}
        current_rule, current_version = self._reconciliation_rule_and_version()
        journal_versions = {
            key: _digest(payload.encode())
            for key, payload in self.connection.execute("SELECT key,payload FROM JournalEntries")
        }
        query = (
            "SELECT decision_id,account_id,source_sha256,cutoff_date,rule,input_version,"
            "check_payload,journal_versions,snapshot_sha256,reason,created_at FROM ReconciliationDecisions"
        )
        parameters = ()
        if account_id is not None:
            query += " WHERE account_id=?"
            parameters = (account_id,)
        result = []
        for (
            decision_id,
            account,
            source,
            cutoff,
            rule,
            version,
            payload,
            versions,
            snapshot_sha256,
            reason,
            created,
        ) in self.connection.execute(query + " ORDER BY decision_id DESC", parameters):
            check = _decode_reconciliation_check(payload)
            try:
                if _reconciliation_snapshot_digest(payload, versions) != snapshot_sha256:
                    raise ValueError
                cutoff_date = date.fromisoformat(cutoff)
                decoded_versions = json.loads(versions)
                if type(decoded_versions) is not list:
                    raise ValueError
                entry_versions = []
                seen = set()
                for item in decoded_versions:
                    if (
                        type(item) is not list
                        or len(item) != 2
                        or type(item[0]) is not str
                        or type(item[1]) is not str
                        or re.fullmatch(r"[0-9a-f]{64}", item[1]) is None
                        or item[0] in seen
                        or journal_versions.get(item[0]) != item[1]
                    ):
                        raise ValueError
                    seen.add(item[0])
                    entry_versions.append(tuple(item))
                if (
                    check.account_id != account
                    or check.source_sha256 != source
                    or check.period_end != cutoff_date
                    or check.rule != rule
                    or check.input_version != version
                    or not check.reconciled
                    or check.exceptions
                    or not check.posted_interpretations_reviewed
                    or not reason.strip()
                    or not admitted_statement_scope(
                        self.load_import(source).evidence.parser_id,
                        check.balance_scope,
                        check.account_kind,
                        check.tracking_scope,
                    )
                ):
                    raise ValueError
            except (TypeError, ValueError):
                raise ProfileFormatError("saved_reconciliation_integrity") from None
            current = live.get((account, source))
            stale = (
                current is None
                or current.rule != rule
                or current.input_version != version
                or not current.reconciled
                or not current.posted_interpretations_reviewed
            )
            if (not stale and check != current) or (
                rule == current_rule and version == current_version and dict(entry_versions) != journal_versions
            ):
                raise ProfileFormatError("saved_reconciliation_integrity")
            result.append(
                ReconciliationDecision(
                    decision_id,
                    account,
                    source,
                    cutoff_date,
                    rule,
                    version,
                    check,
                    tuple(entry_versions),
                    reason,
                    created,
                    stale,
                )
            )
        return tuple(result)

    def statement_source_reviews(self, account_id: str) -> tuple[StatementSourceReview, ...]:
        """Latest assertions whose exact section is currently unambiguously bound."""
        self._require_financial_account(account_id)
        latest = {}
        for review in self.statement_source_review_history(account_id):
            if review.source_sha256 in latest:
                continue
            bindings = self.connection.execute(
                "SELECT source_identity,source_identity_form FROM SourceAccountBindings WHERE source_sha256=? AND ledger_account_id=?",
                (review.source_sha256, account_id),
            ).fetchall()
            if bindings == [(review.source_identity, review.source_identity_form)]:
                latest[review.source_sha256] = review
        return tuple(latest[source] for source in sorted(latest))

    def statement_source_review_history(self, account_id: str) -> tuple[StatementSourceReview, ...]:
        self._require_financial_account(account_id)
        result = []
        for row in self.connection.execute(
            "SELECT revision_id,account_id,source_sha256,opening_origin,closing_origin,timing_confirmed,posting_dates,source_reference,note,source_identity,source_identity_form,created_at FROM StatementSourceReviews WHERE account_id=? ORDER BY revision_id DESC",
            (account_id,),
        ):
            revision, account, source, opening, closing, timing, dates, reference, note, identity, form, created = row
            try:
                if (
                    type(timing) is not int
                    or timing not in {0, 1}
                    or type(source) is not str
                    or re.fullmatch(r"[0-9a-f]{64}", source) is None
                    or type(created) is not str
                    or not created
                ):
                    raise ValueError
                SourceValueReviewAnnotation(
                    revision_id=revision,
                    opening_origin=opening,
                    closing_origin=closing,
                    timing_confirmed=bool(timing),
                    posting_dates=dates,
                    source_reference=reference,
                    note=note,
                    source_identity=identity,
                    source_identity_form=form,
                )
                if not reference.strip() or reference != reference.strip() or note != note.strip():
                    raise ValueError
                payload = self.load_import(source).evidence.payload
                if not isinstance(payload, StatementPayload):
                    raise ValueError
                sections = [
                    s for s in payload.accounts if (s.source_identity, s.source_identity_form) == (identity, form)
                ]
                if len(sections) != 1:
                    raise ValueError
                section = sections[0]
                if any(
                    origin == "reported"
                    and (
                        not self._admitted_statement_scope(account_id, source, section)
                        or money is None
                        or money.provenance != "observed"
                        or money.minor is None
                    )
                    for origin, money in ((opening, section.opening), (closing, section.closing))
                ):
                    raise ValueError
                if timing and (payload.start.iso is None or payload.end.iso is None):
                    raise ValueError
                if dates == "reported" and any(
                    (candidate := posting_date_candidate(r)) is None
                    or candidate.provenance not in {"observed", "derived"}
                    for r in section.rows
                    if r.row_role == "activity"
                ):
                    raise ValueError
                result.append(
                    StatementSourceReview(
                        revision,
                        account,
                        source,
                        opening,
                        closing,
                        bool(timing),
                        dates,
                        reference,
                        note,
                        identity,
                        form,
                        created,
                    )
                )
            except (ValueError, TypeError, RecursionError):
                raise ProfileFormatError("statement_source_review_history_integrity") from None
        return tuple(result)

    def _bound_statement_section(
        self, account_id: str, source_sha256: str
    ) -> tuple[StatementPayload, StatementAccount]:
        self._require_financial_account(account_id)
        payload = self.load_import(source_sha256).evidence.payload
        if not isinstance(payload, StatementPayload):
            raise ProfileFormatError("statement_review_requires_bound_statement")
        identities = {
            (identity, form)
            for identity, form in self.connection.execute(
                "SELECT source_identity,source_identity_form FROM SourceAccountBindings "
                "WHERE source_sha256=? AND ledger_account_id=?",
                (source_sha256, account_id),
            )
        }
        sections = [
            section
            for section in payload.accounts
            if (section.source_identity, section.source_identity_form) in identities
        ]
        if len(sections) != 1:
            raise ProfileFormatError("statement_review_requires_one_bound_section")
        return payload, sections[0]

    def _admitted_statement_scope(self, account_id: str, source_id: str, section: StatementAccount) -> bool:
        financial = self.connection.execute(
            "SELECT kind,tracking_scope FROM Accounts WHERE id=? AND role='financial'", (account_id,)
        ).fetchone()
        if (
            financial == ("liability", "principal_component")
            and section.balance_scope == "principal_component"
            and self.load_import(source_id).evidence.parser_id == "pdf_wfloanper_202306"
        ):
            return True
        return financial is not None and admitted_statement_scope(
            self.load_import(source_id).evidence.parser_id, section.balance_scope, financial[0], financial[1]
        )

    def _admitted_source_opening_history(self, account: FinancialAccount, amount: int, cutoff: date) -> bool:
        if account.tracking_scope == "account_total":
            return True
        if account.kind != "asset" or account.tracking_scope != "cash_component":
            return False
        for review in self.statement_source_review_history(account.id):
            if review.opening_origin != "reported" or not review.timing_confirmed:
                continue
            evidence = self.load_import(review.source_sha256).evidence
            if (
                evidence.parser_id != HSA_CASH_PARSER
                or not isinstance(evidence.payload, StatementPayload)
                or evidence.payload.start.iso is None
            ):
                continue
            for section in evidence.payload.accounts:
                if (section.source_identity, section.source_identity_form) != (
                    review.source_identity,
                    review.source_identity_form,
                ):
                    continue
                start = date.fromisoformat(evidence.payload.start.iso)
                if (
                    admitted_statement_scope(
                        evidence.parser_id, section.balance_scope, account.kind, account.tracking_scope
                    )
                    and section.opening is not None
                    and section.opening.provenance == "observed"
                    and section.opening.minor == amount
                    and start.toordinal() > 1
                    and cutoff == date.fromordinal(start.toordinal() - 1)
                ):
                    return True
        return False

    def statement_source_review_snapshot(self, account_id: str, source_sha256: str) -> StatementSourceReviewSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("statement_source_review_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            payload, source_account = self._bound_statement_section(account_id, source_sha256)
            account = next(a for a in self.financial_accounts() if a.id == account_id)
            saved = self.load_import(source_sha256)
            section = next(
                s
                for s in self.statement_coverage()
                if s.account_id == account_id
                and s.source_sha256 == source_sha256
                and (s.source_identity, s.source_identity_form)
                == (source_account.source_identity, source_account.source_identity_form)
            )
            review = next(
                (r for r in self.statement_source_reviews(account_id) if r.source_sha256 == source_sha256), None
            )
            return StatementSourceReviewSnapshot(
                account, section, saved, payload, source_account, review, self._account_anchor_basis()
            )
        finally:
            self.connection.execute("ROLLBACK")

    def record_statement_source_review(
        self,
        account_id: str,
        source_sha256: str,
        *,
        expected_revision_id: int | None,
        opening_origin: Literal["reported", "unestablished"],
        closing_origin: Literal["reported", "unestablished"],
        timing_confirmed: bool,
        posting_dates: Literal["reported", "estimated", "unverified"],
        source_reference: str,
        note: str = "",
        expected_section: tuple[str, str] | None = None,
        expected_basis_sha256: str | None = None,
    ) -> int:
        """Append a reviewed source assertion; printed evidence stays immutable."""
        self._require_writable()
        if (
            opening_origin not in {"reported", "unestablished"}
            or closing_origin not in {"reported", "unestablished"}
            or type(timing_confirmed) is not bool
            or posting_dates not in {"reported", "estimated", "unverified"}
            or type(source_reference) is not str
            or not 0 < len(source_reference.strip()) <= 500
            or type(note) is not str
            or len(note.strip()) > 500
            or (
                expected_basis_sha256 is not None
                and (
                    type(expected_basis_sha256) is not str
                    or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
                )
            )
            or (
                expected_section is not None
                and (
                    type(expected_section) is not tuple
                    or len(expected_section) != 2
                    or any(type(v) is not str or not v for v in expected_section)
                )
            )
        ):
            raise ProfileFormatError("statement_source_review_invalid")
        payload, section = self._bound_statement_section(account_id, source_sha256)
        if opening_origin == "reported" and (
            not self._admitted_statement_scope(account_id, source_sha256, section)
            or section.opening is None
            or section.opening.provenance != "observed"
            or section.opening.minor is None
        ):
            raise ProfileFormatError("opening_reported_balance_unavailable")
        if closing_origin == "reported" and (
            not self._admitted_statement_scope(account_id, source_sha256, section)
            or section.closing is None
            or section.closing.provenance != "observed"
            or section.closing.minor is None
        ):
            raise ProfileFormatError("closing_reported_balance_unavailable")
        if posting_dates == "reported" and any(
            (candidate := posting_date_candidate(row)) is None or candidate.provenance not in {"observed", "derived"}
            for row in section.rows
            if row.row_role == "activity"
        ):
            raise ProfileFormatError("reported_posting_dates_unavailable")
        if timing_confirmed and (payload.start.iso is None or payload.end.iso is None):
            raise ProfileFormatError("statement_period_timing_unavailable")
        values = (
            opening_origin,
            closing_origin,
            timing_confirmed,
            posting_dates,
            source_reference.strip(),
            note.strip(),
        )
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            _locked_payload, locked_section = self._bound_statement_section(account_id, source_sha256)
            if expected_basis_sha256 is not None and expected_basis_sha256 != self._account_anchor_basis():
                raise ProfileFormatError("statement_source_review_changed_since_selection")
            context = (section.source_identity, section.source_identity_form)
            if (locked_section.source_identity, locked_section.source_identity_form) != context or (
                expected_section is not None and expected_section != context
            ):
                raise ProfileFormatError("statement_source_review_context_changed_since_selection")
            latest = next(
                (
                    review
                    for review in self.statement_source_reviews(account_id)
                    if review.source_sha256 == source_sha256
                ),
                None,
            )
            if (latest.revision_id if latest else None) != expected_revision_id:
                raise ProfileFormatError("statement_source_review_changed_since_selection")
            if (
                latest is not None
                and (
                    latest.opening_origin,
                    latest.closing_origin,
                    latest.timing_confirmed,
                    latest.posting_dates,
                    latest.source_reference,
                    latest.note,
                )
                == values
            ):
                self.connection.execute("COMMIT")
                return latest.revision_id
            cursor = self.connection.execute(
                "INSERT INTO StatementSourceReviews "
                "(account_id,source_sha256,opening_origin,closing_origin,timing_confirmed,posting_dates,source_reference,note,source_identity,source_identity_form) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    account_id,
                    source_sha256,
                    opening_origin,
                    closing_origin,
                    int(timing_confirmed),
                    posting_dates,
                    source_reference.strip(),
                    note.strip(),
                    section.source_identity,
                    section.source_identity_form,
                ),
            )
            self.connection.execute("COMMIT")
            return cursor.lastrowid
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def record_opening_source_review(
        self,
        account_id: str,
        source_sha256: str,
        *,
        opening_origin: Literal["reported", "unestablished"],
        timing_confirmed: bool,
        source_reference: str,
        note: str = "",
        expected_revision_id: int | None | object = _UNSET_REVIEW_REVISION,
        expected_section: tuple[str, str] | None = None,
        expected_basis_sha256: str | None = None,
    ) -> int:
        """Record a source inspection without altering its printed evidence."""
        candidate = next((item for item in self.earliest_source_openings() if item.account_id == account_id), None)
        if candidate is None or source_sha256 not in candidate.earliest_source_ids:
            raise ProfileFormatError("opening_source_not_earliest_bound")
        latest = next(
            (review for review in self.statement_source_reviews(account_id) if review.source_sha256 == source_sha256),
            None,
        )
        return self.record_statement_source_review(
            account_id,
            source_sha256,
            expected_revision_id=(latest.revision_id if latest else None)
            if expected_revision_id is _UNSET_REVIEW_REVISION
            else expected_revision_id,
            opening_origin=opening_origin,
            closing_origin=latest.closing_origin if latest else "unestablished",
            timing_confirmed=timing_confirmed,
            posting_dates=latest.posting_dates if latest else "unverified",
            source_reference=source_reference,
            note=note,
            expected_section=expected_section,
            expected_basis_sha256=expected_basis_sha256,
        )

    @staticmethod
    def _opening_basis(candidate: EarliestSourceOpening, reviews: tuple[StatementSourceReview, ...]) -> str:
        data = {
            "account_id": candidate.account_id,
            "period_start": candidate.earliest_period_start.isoformat() if candidate.earliest_period_start else None,
            "sources": candidate.earliest_source_ids,
            "amount_minor": candidate.printed_opening_minor,
            "reviews": [
                (review.source_sha256, review.revision_id)
                for review in reviews
                if review.source_sha256 in candidate.earliest_source_ids
            ],
        }
        return _digest(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())

    def opening_decision(self, account_id: str) -> OpeningDecision | None:
        self._require_financial_account(account_id)
        history = self.opening_decision_history(account_id)
        if not history:
            return None
        saved = history[0]
        stale = False
        if saved.state == "active":
            if saved.origin == "source":
                candidate = next(item for item in self.earliest_source_openings() if item.account_id == account_id)
                stale = bool(candidate.blockers) or saved.basis_sha256 != self._opening_basis(
                    candidate, self.statement_source_reviews(account_id)
                )
            else:
                stale = self._manual_opening_history_conflict(account_id, saved.cutoff_date)
        return OpeningDecision(
            account_id,
            saved.basis_sha256,
            saved.amount_minor,
            saved.cutoff_date,
            saved.entry_key,
            stale,
            saved.revision_id,
            saved.version,
            saved.origin,
            saved.state,
            saved.tracking_scope,
            saved.reference,
        )

    @staticmethod
    def _opening_decision_version(
        account_id,
        revision_id,
        basis,
        amount,
        cutoff,
        entry_key,
        prior_version=None,
        reason="Initial reviewed opening",
        origin="source",
        state="active",
        tracking_scope="account_total",
        reference="",
        request_basis=None,
        created_at=None,
    ) -> str:
        return _transfer_record_digest(
            account_id,
            revision_id,
            prior_version,
            basis,
            amount,
            cutoff,
            entry_key,
            reason,
            origin,
            state,
            tracking_scope,
            reference,
            basis if request_basis is None else request_basis,
            created_at,
        )

    @staticmethod
    def _manual_opening_basis(account_id, amount, cutoff, scope, reference):
        return _transfer_record_digest("manual-opening-1", account_id, amount, cutoff, scope, reference)

    def opening_decision_history(self, account_id: str) -> tuple[OpeningDecisionHistoryRow, ...]:
        """One immutable source/manual/withdrawal chain; zero and unknown remain distinct."""
        self._validate_journal_retirements()
        self._require_financial_account(account_id)
        account = next(a for a in self.financial_accounts() if a.id == account_id)
        saved = self.connection.execute(
            "SELECT basis_sha256,amount_minor,cutoff_date,entry_key,reason,decision_sha256,created_at,origin,state,tracking_scope,reference,request_basis FROM OpeningDecisions WHERE account_id=?",
            (account_id,),
        ).fetchone()
        revisions = self.connection.execute(
            "SELECT revision_id,prior_version,basis_sha256,amount_minor,cutoff_date,entry_key,reason,decision_sha256,created_at,origin,state,tracking_scope,reference,request_basis FROM OpeningDecisionRevisions WHERE account_id=? ORDER BY revision_id",
            (account_id,),
        ).fetchall()
        if saved is None:
            if revisions:
                raise ProfileFormatError("opening_decision_history_invalid")
            return ()
        rows = [(0, None, *saved), *revisions]
        prior = None
        result = []
        entry_reasons = {}
        for (
            revision,
            previous,
            basis,
            amount,
            cutoff,
            key,
            reason,
            stored,
            created,
            origin,
            state,
            scope,
            reference,
            request,
        ) in rows:
            try:
                if (
                    type(revision) is not int
                    or revision < 0
                    or previous != prior
                    or any(
                        type(v) is not str
                        for v in (basis, reason, stored, created, origin, state, scope, reference, request)
                    )
                    or any(re.fullmatch(r"[0-9a-f]{64}", v) is None for v in (basis, stored, request))
                    or not 0 < len(reason.strip()) <= 500
                    or len(reference) > 500
                    or not created
                    or origin not in {"source", "manual"}
                    or state not in {"active", "withdrawn"}
                    or scope not in TRACKING_SCOPES
                    or scope != account.tracking_scope
                ):
                    raise ValueError
                cutoff_date = None
                if state == "withdrawn":
                    if (
                        revision == 0
                        or amount is not None
                        or cutoff is not None
                        or key is not None
                        or basis != _transfer_record_digest("withdraw-opening-1", previous)
                    ):
                        raise ValueError
                else:
                    if (
                        type(amount) is not int
                        or not -(2**63) < amount < 2**63
                        or type(cutoff) is not str
                        or (amount == 0) != (key is None)
                    ):
                        raise ValueError
                    cutoff_date = date.fromisoformat(cutoff)
                    if cutoff_date.isoformat() != cutoff or (
                        origin == "source" and not self._admitted_source_opening_history(account, amount, cutoff_date)
                    ):
                        raise ValueError
                    if origin == "manual" and (
                        not reference.strip()
                        or basis != self._manual_opening_basis(account_id, amount, cutoff, scope, reference)
                    ):
                        raise ValueError
                if key is not None:
                    payload = self.connection.execute(
                        "SELECT payload FROM JournalEntries WHERE key=?", (key,)
                    ).fetchone()
                    entry = _decode_journal(payload[0]) if payload else None
                    entry_reasons.setdefault(key, reason)
                    if (
                        type(key) is not str
                        or entry is None
                        or entry.key != key
                        or entry.origin != "opening"
                        or entry.event_id != key
                        or entry.description != "Reviewed opening position"
                        or entry.reason != entry_reasons[key]
                        or not entry.reviewed
                        or entry.posting_date != cutoff_date
                        or len(entry.postings) != 2
                        or entry.postings[0] != Posting(account_id, amount)
                        or entry.postings[1] != Posting("internal:opening-equity:USD", -amount)
                        or self.connection.execute(
                            "SELECT 1 FROM JournalAllocations WHERE entry_key=? LIMIT 1", (key,)
                        ).fetchone()
                    ):
                        raise ValueError
                    if self.connection.execute(
                        "SELECT kind,role,purpose,currency FROM Accounts WHERE id='internal:opening-equity:USD'"
                    ).fetchone() != ("equity", "internal", "opening_equity", "USD"):
                        raise ValueError
                    validate_entry(entry, self._ledger_accounts(), {}, {})
                version = self._opening_decision_version(
                    account_id,
                    revision,
                    basis,
                    amount,
                    cutoff,
                    key,
                    previous,
                    reason,
                    origin,
                    state,
                    scope,
                    reference,
                    request,
                    created,
                )
                if stored != version:
                    raise ValueError
                result.append(
                    OpeningDecisionHistoryRow(
                        revision,
                        account_id,
                        basis,
                        amount,
                        cutoff_date,
                        key,
                        version,
                        previous,
                        reason,
                        created,
                        origin,
                        state,
                        scope,
                        reference,
                        request,
                    )
                )
                prior = version
            except (ProfileFormatError, LedgerError, TypeError, ValueError):
                raise ProfileFormatError("opening_decision_history_invalid") from None
        retirements = dict(self.connection.execute("SELECT original_key,reason FROM JournalRetirements"))
        for older, newer in zip(result, result[1:], strict=False):
            if (
                older.entry_key != newer.entry_key
                and older.entry_key is not None
                and retirements.get(older.entry_key) != newer.reason
            ):
                raise ProfileFormatError("opening_decision_history_invalid")
        if result[-1].entry_key is not None and result[-1].entry_key in self._inactive_journal_keys():
            raise ProfileFormatError("opening_decision_history_invalid")
        return tuple(reversed(result))

    def _validate_opening_decision_histories(self) -> None:
        """Validate stored decisions without demanding current source review."""
        for (account_id,) in self.connection.execute(
            "SELECT account_id FROM OpeningDecisions UNION SELECT account_id FROM OpeningDecisionRevisions"
        ).fetchall():
            self.opening_decision_history(account_id)

    def _anchor_write_start(self, reason: str) -> None:
        self._require_writable()
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("account_anchor_reason_required")
        if self.connection.in_transaction:
            raise ProfileFormatError("account_anchor_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")

    def _anchor_account(self, account_id: str, scope: str) -> FinancialAccount:
        self._require_financial_account(account_id)
        account = next(a for a in self.financial_accounts() if a.id == account_id)
        if type(scope) is not str or scope not in TRACKING_SCOPES or scope != account.tracking_scope:
            raise ProfileFormatError("account_anchor_scope_mismatch")
        return account

    @staticmethod
    def _validate_anchor_value(amount, value_date, reference):
        if (
            type(amount) is not int
            or not -(2**63) < amount < 2**63
            or type(value_date) is not date
            or type(reference) is not str
            or not 0 < len(reference.strip()) <= 500
        ):
            raise ProfileFormatError("account_anchor_value_invalid")

    def _source_value_annotation(
        self,
        account_id: str,
        source_sha256: str,
        revision_id: int | None = None,
        *,
        source_identity: str | None = None,
        source_identity_form: str | None = None,
    ) -> SourceValueReviewAnnotation | None:
        if revision_id is None:
            if source_identity is None:
                bindings = self.connection.execute(
                    "SELECT source_identity,source_identity_form FROM SourceAccountBindings WHERE source_sha256=? AND ledger_account_id=?",
                    (source_sha256, account_id),
                ).fetchall()
                if len(bindings) != 1:
                    return None
                source_identity, source_identity_form = bindings[0]
            row = self.connection.execute(
                "SELECT revision_id,opening_origin,closing_origin,timing_confirmed,posting_dates,source_reference,note,source_identity,source_identity_form FROM StatementSourceReviews WHERE account_id=? AND source_sha256=? AND source_identity=? AND source_identity_form=? ORDER BY revision_id DESC LIMIT 1",
                (account_id, source_sha256, source_identity, source_identity_form),
            ).fetchone()
        else:
            row = self.connection.execute(
                "SELECT revision_id,opening_origin,closing_origin,timing_confirmed,posting_dates,source_reference,note,source_identity,source_identity_form FROM StatementSourceReviews WHERE account_id=? AND source_sha256=? AND revision_id=?",
                (account_id, source_sha256, revision_id),
            ).fetchone()
            if row is None:
                raise ProfileFormatError("account_dated_value_source_proof_invalid")
        if row is None:
            return None
        if type(row[3]) is not int or row[3] not in {0, 1}:
            raise ProfileFormatError("account_dated_value_source_proof_invalid")
        return SourceValueReviewAnnotation(
            revision_id=row[0],
            opening_origin=row[1],
            closing_origin=row[2],
            timing_confirmed=bool(row[3]),
            posting_dates=row[4],
            source_reference=row[5],
            note=row[6],
            source_identity=row[7],
            source_identity_form=row[8],
        )

    def _validate_dated_source_proof(self, account: FinancialAccount, proof: SourceValueProof) -> None:
        self._prime_dated_source_inventory()
        saved = self.load_import(proof.source_sha256)
        digest = self.connection.execute(
            "SELECT sha256 FROM EvidenceSnapshots WHERE source_sha256=?", (proof.source_sha256,)
        ).fetchone()[0]
        self._validate_dated_source_proof_evidence(account, proof, saved.evidence, digest)

    def _validate_dated_source_proof_evidence(self, account, proof, evidence, digest):
        if evidence.source_sha256 != proof.source_sha256:
            raise ProfileFormatError("account_dated_value_source_proof_invalid")
        payload = evidence.payload
        if not isinstance(payload, StatementPayload):
            raise ProfileFormatError("account_dated_value_source_proof_invalid")
        sections = [
            s
            for s in payload.accounts
            if (s.source_identity, s.source_identity_form) == (proof.source_identity, proof.source_identity_form)
        ]
        if len(sections) != 1:
            raise ProfileFormatError("account_dated_value_source_proof_invalid")
        annotation = None
        if proof.review_annotation is not None:
            annotation = self._source_value_annotation(
                account.id, proof.source_sha256, proof.review_annotation.revision_id
            )
        expected = make_source_value_proof(
            evidence,
            sections[0],
            financial_kind=account.kind,
            tracking_scope=account.tracking_scope,
            evidence_sha256=digest,
            review_annotation=annotation,
        )
        if proof != expected:
            raise ProfileFormatError("account_dated_value_source_proof_invalid")

    def _read_dated_value_withdrawals(self, values: dict[int, ReviewedDatedValue]) -> tuple[DatedValueWithdrawal, ...]:
        result = []
        for row in self.connection.execute("SELECT * FROM DatedValueWithdrawals ORDER BY withdrawal_id DESC"):
            number, value_id, prior, request, reason, checksum, created = row
            if (
                type(number) is not int
                or number <= 0
                or type(value_id) is not int
                or value_id not in values
                or any(type(v) is not str or not v for v in row[2:])
                or not 0 < len(reason.strip()) <= 500
                or any(re.fullmatch(r"[0-9a-f]{64}", v) is None for v in (prior, request, checksum))
                or prior != values[value_id].version
                or checksum != _transfer_record_digest(*row[:5], created)
            ):
                raise ProfileFormatError("account_dated_value_history_integrity")
            result.append(
                DatedValueWithdrawal(number, value_id, values[value_id].account_id, prior, reason, created, checksum)
            )
        return tuple(result)

    def _dated_value_read_key(self):
        if (
            self._source_read_evidence is None
            or not self.connection.in_transaction
            or self.connection.total_changes != self._source_read_epoch
            or any(
                (
                    self._account_anchors_mutating,
                    self._source_interpretation_mutating,
                    self._loan_mutating,
                    self._transfer_mutating,
                    self._origination_mutating,
                )
            )
        ):
            return None
        return self.connection.total_changes, self._deferred_dated_proofs

    def _dated_value_references_source(self, source_sha256):
        """Locate possible history only; callers still validate financial claims."""
        return (
            self.connection.execute(
                "SELECT 1 FROM AccountDatedValues WHERE origin='source' AND CASE WHEN json_valid(source_proof) "
                "THEN json_extract(source_proof,'$.source_sha256') END=? LIMIT 1",
                (source_sha256,),
            ).fetchone()
            is not None
        )

    def _prime_dated_source_inventory(self, account_id=None):
        """One temporary indexed SQL pass; never retain original/PDF models."""
        epoch = self.connection.total_changes
        if self._dated_value_read_key() is None and not (
            self.connection.in_transaction and self._dated_inventory_pass_epoch == epoch
        ):
            return
        accounts = set()
        if self._source_read_dated_inventory is not None and self._source_read_dated_inventory[0] == epoch:
            accounts.update(self._source_read_dated_inventory[2])
            if account_id is None or account_id in accounts:
                return
        if account_id is not None:
            accounts.add(account_id)
        parameters = tuple(sorted(accounts))
        bound_sources = (
            (
                " UNION SELECT source_sha256 FROM SourceAccountBindings WHERE ledger_account_id IN ("
                + ",".join("?" for _ in parameters)
                + ")"
            )
            if parameters
            else ""
        )
        inventory = {}
        for source, row_id, *values in self.connection.execute(
            "WITH refs AS (SELECT DISTINCT CASE WHEN json_valid(source_proof) "
            "THEN json_extract(source_proof,'$.source_sha256') END AS source "
            "FROM AccountDatedValues WHERE origin='source'" + bound_sources + ") "
            "SELECT r.source,o.row_id,o.source_account,o.source_account_form,o.row_role,o.date_role,o.observed_date,o.amount_minor "
            "FROM refs r LEFT JOIN SourceObservations o ON o.source_sha256=r.source WHERE r.source IS NOT NULL",
            parameters,
        ):
            if type(source) is not str:
                continue
            rows = inventory.setdefault(source, set())
            if row_id is not None:
                rows.add((row_id, *values))
        self._source_read_dated_inventory = epoch, inventory, frozenset(accounts)

    def _read_dated_values(self, account_id: str | None = None) -> tuple[ReviewedDatedValue, ...]:
        key = self._dated_value_read_key()
        cached = self._source_read_dated_values
        if key is not None and cached is not None and cached[0][0] == key[0] and cached[0][1] is key[1]:
            return tuple(value for value in cached[1] if account_id is None or value.account_id == account_id)
        epoch = self.connection.total_changes
        old_pass = self._dated_inventory_pass_epoch
        old_inventory = self._source_read_dated_inventory
        self._dated_inventory_pass_epoch = epoch if self.connection.in_transaction else None
        try:
            self._prime_dated_source_inventory()
            result = self._read_dated_values_uncached()
            if self.connection.total_changes != epoch:
                raise ProfileFormatError("account_dated_value_history_integrity")
        finally:
            self._dated_inventory_pass_epoch = old_pass
            if key is None:
                self._source_read_dated_inventory = old_inventory
        current_key = self._dated_value_read_key()
        if key is not None and current_key is not None and current_key[0] == key[0] and current_key[1] is key[1]:
            self._source_read_dated_values = key, result
        return tuple(value for value in result if account_id is None or value.account_id == account_id)

    def _read_dated_values_uncached(self):
        values = []
        by_id = {}
        corrected = {}
        for row in self.connection.execute("SELECT * FROM AccountDatedValues ORDER BY value_id"):
            (
                number,
                account,
                day,
                amount,
                scope,
                reference,
                reason,
                previous,
                request,
                checksum,
                created,
                origin,
                raw_proof,
                allow_conflict,
            ) = row
            try:
                if (
                    type(number) is not int
                    or number <= 0
                    or any(type(row[i]) is not str for i in (1, 2, 4, 5, 6, 8, 9, 10))
                    or any(re.fullmatch(r"[0-9a-f]{64}", v) is None for v in (request, checksum))
                    or not 0 < len(reason.strip()) <= 500
                    or not created
                    or origin not in {"manual", "source"}
                    or type(allow_conflict) is not int
                    or allow_conflict not in {0, 1}
                    or (origin == "manual") != (raw_proof is None)
                    or checksum != _transfer_record_digest(*row[:9], created, origin, raw_proof, allow_conflict)
                ):
                    raise ValueError
                financial = self._anchor_account(account, scope)
                value_date = date.fromisoformat(day)
                self._validate_anchor_value(amount, value_date, reference)
                if value_date.isoformat() != day:
                    raise ValueError
                proof = decode_source_value_proof(raw_proof) if origin == "source" else None
                if proof is not None:
                    if self._deferred_dated_proofs is None:
                        self._validate_dated_source_proof(financial, proof)
                    else:
                        epoch, pending, validated = self._deferred_dated_proofs
                        if self.connection.total_changes != epoch:
                            raise ProfileFormatError("statement_summary_read_context_invalid")
                        key = _transfer_record_digest(financial.id, proof_payload(proof))
                        if key not in validated:
                            pending.setdefault(proof.source_sha256, {})[key] = (financial, proof)
                    if (
                        amount != proof.amount_minor
                        or value_date.isoformat() != proof.value_date.iso
                        or scope != proof.tracking_scope
                    ):
                        raise ValueError
                if previous is not None and (
                    type(previous) is not int
                    or previous not in by_id
                    or previous in corrected
                    or by_id[previous].account_id != account
                ):
                    raise ValueError
                item = ReviewedDatedValue(
                    number,
                    account,
                    value_date,
                    amount,
                    scope,
                    reference,
                    reason,
                    previous,
                    created,
                    checksum,
                    origin=origin,
                    source_proof=proof,
                    allow_conflict=bool(allow_conflict),
                    source_review_changed=proof is not None
                    and proof.review_annotation
                    != self._source_value_annotation(
                        account,
                        proof.source_sha256,
                        source_identity=proof.source_identity,
                        source_identity_form=proof.source_identity_form,
                    ),
                )
                values.append(item)
                by_id[number] = item
                if previous is not None:
                    corrected[previous] = number
            except (ProfileFormatError, TypeError, ValueError, RecursionError):
                raise ProfileFormatError("account_dated_value_history_integrity") from None
        withdrawals = {w.value_id: w for w in self._read_dated_value_withdrawals(by_id)}
        if set(withdrawals).intersection(corrected):
            raise ProfileFormatError("account_dated_value_history_integrity")
        for item in values:
            if item.value_id not in corrected and item.value_id not in withdrawals and item.source_proof is not None:
                proof = item.source_proof
                if self.connection.execute(
                    "SELECT ledger_account_id FROM SourceAccountBindings WHERE source_sha256=? AND source_identity=? AND source_identity_form=?",
                    (proof.source_sha256, proof.source_identity, proof.source_identity_form),
                ).fetchone() != (item.account_id,):
                    raise ProfileFormatError("account_dated_value_history_integrity")
        result = tuple(
            replace(
                item, superseded_by_value_id=corrected.get(item.value_id), withdrawal=withdrawals.get(item.value_id)
            )
            for item in reversed(values)
        )
        return result

    def _read_account_lifecycle(self, account_id: str | None = None) -> tuple[AccountLifecycleDecision, ...]:
        values = []
        latest = {}
        phases = {}
        for row in self.connection.execute("SELECT * FROM AccountLifecycleDecisions ORDER BY revision_id"):
            number, account, state, day, reason, previous, request, checksum, created = row
            try:
                if (
                    type(number) is not int
                    or number <= 0
                    or any(type(row[i]) is not str for i in (1, 2, 3, 4, 6, 7, 8))
                    or state not in {"open", "closed"}
                    or not 0 < len(reason.strip()) <= 500
                    or not created
                    or any(re.fullmatch(r"[0-9a-f]{64}", v) is None for v in (request, checksum))
                    or checksum != _transfer_record_digest(*row[:7], created)
                ):
                    raise ValueError
                self._require_financial_account(account)
                effective = date.fromisoformat(day)
                if effective.isoformat() != day or previous != (latest[account].version if account in latest else None):
                    raise ValueError
                events = phases.setdefault(account, [])
                if events and events[-1].state == state:
                    events.pop()
                if events and effective < events[-1].effective_date:
                    raise ValueError
                item = AccountLifecycleDecision(number, account, state, effective, reason, previous, created, checksum)
                events.append(item)
                latest[account] = item
                values.append(item)
            except (ProfileFormatError, TypeError, ValueError):
                raise ProfileFormatError("account_lifecycle_history_integrity") from None
        return tuple(item for item in reversed(values) if account_id is None or item.account_id == account_id)

    def _account_lifecycle_at(self, account_id: str, as_of: date) -> AccountLifecycleDecision | None:
        return next(
            (item for item in reversed(self._account_lifecycle_phases(account_id)) if item.effective_date <= as_of),
            None,
        )

    def _account_lifecycle_phases(self, account_id: str) -> tuple[AccountLifecycleDecision, ...]:
        phases = []
        for item in reversed(self._read_account_lifecycle(account_id)):
            if phases and phases[-1].state == item.state:
                phases.pop()
            phases.append(item)
        return tuple(phases)

    def _latest_dated_value(self, account_id: str, as_of: date) -> ReviewedDatedValue | None:
        return self._dated_value_point(account_id, as_of)[1]

    def _dated_value_point(self, account_id: str, as_of: date):
        values = tuple(
            item
            for item in self._read_dated_values()
            if item.account_id in self.account_members(account_id)
            and item.state == "active"
            and item.value_date <= as_of
        )
        if not values:
            return "missing", None, ()
        latest_date = max(item.value_date for item in values)
        current = tuple(item for item in values if item.value_date == latest_date)
        if len({item.amount_minor for item in current}) > 1:
            return "conflict", None, current
        return "known", max(current, key=lambda item: item.value_id), current

    def _validate_account_metadata(self) -> None:
        consolidation.history(self)
        self._validate_builtin_categories()
        self._validate_transfer_clearing()
        from parsetrail.core.v2_review_decisions import identity_locks

        identity_locks(self)
        from parsetrail.core.v2_origination import value_history

        value_history(self)
        if self.connection.execute(
            "SELECT 1 FROM Accounts WHERE product_type='tangible_asset' AND (institution_key IS NOT NULL OR full_account_number IS NOT NULL) LIMIT 1"
        ).fetchone():
            raise ProfileFormatError("tangible_asset_has_no_bank_identity")
        if self.connection.execute(
            "SELECT 1 FROM Accounts a JOIN (SELECT ledger_account_id FROM SourceAccountBindings UNION SELECT ledger_account_id FROM FileAccountAssertions UNION SELECT ledger_account_id FROM RowAccountAssignments) b ON a.id=b.ledger_account_id WHERE a.product_type='tangible_asset' LIMIT 1"
        ).fetchone():
            raise ProfileFormatError("tangible_asset_cannot_bind_statement")
        for (account_id,) in self.connection.execute("SELECT DISTINCT account_id FROM StatementSourceReviews"):
            self.statement_source_review_history(account_id)
        if not self._account_anchors_mutating:
            if any(
                type(scope) is not str or scope not in TRACKING_SCOPES
                for (scope,) in self.connection.execute("SELECT tracking_scope FROM Accounts")
            ):
                raise ProfileFormatError("account_tracking_scope_integrity")
            self._read_dated_values()
            self._read_account_lifecycle()
            self._validate_opening_decision_histories()

    def _source_value_candidates(
        self, account_id: str, *, source_sha256: str | None = None
    ) -> tuple[SourceClosingCandidate, ...]:
        self._require_financial_account(account_id)
        review_history = {r.revision_id: r for r in self.statement_source_review_history(account_id)}
        account = next(a for a in self.financial_accounts() if a.id == account_id)
        self._prime_dated_source_inventory(account_id)
        candidates = []
        bindings = self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form FROM SourceAccountBindings "
            "WHERE ledger_account_id=? ORDER BY source_sha256,source_identity,source_identity_form",
            (account_id,),
        ).fetchall()
        for source_id, identity, form in bindings:
            evidence = self.load_import(source_id).evidence
            if not isinstance(evidence.payload, StatementPayload):
                continue
            sections = [
                s for s in evidence.payload.accounts if (s.source_identity, s.source_identity_form) == (identity, form)
            ]
            if len(sections) != 1:
                raise ProfileFormatError("source_value_bound_section_unavailable")
            section = sections[0]
            # A hint narrows candidate construction only. All original source
            # admission and bound-section existence checks above still run.
            if source_sha256 is not None and source_id != source_sha256:
                continue
            digest = self.connection.execute(
                "SELECT sha256 FROM EvidenceSnapshots WHERE source_sha256=?", (source_id,)
            ).fetchone()[0]
            candidates.append(
                self._source_value_candidate(account, source_id, section, evidence, digest, review_history)
            )
        return tuple(candidates)

    def _source_value_candidate(self, account, source_id, section, evidence, digest, review_history):
        account_id = account.id
        identity, form = section.source_identity, section.source_identity_form
        annotation = self._source_value_annotation(
            account_id, source_id, source_identity=identity, source_identity_form=form
        )
        review = review_history.get(annotation.revision_id) if annotation is not None else None
        proof, blockers = None, ()
        try:
            proof = make_source_value_proof(
                evidence,
                section,
                financial_kind=account.kind,
                tracking_scope=account.tracking_scope,
                evidence_sha256=digest,
                review_annotation=annotation,
            )
        except ValueError as exc:
            blockers = (str(exc),)
        candidate_id = source_value_candidate_id(source_id, section)
        version = _transfer_record_digest(
            candidate_id,
            account_id,
            account.kind,
            account.tracking_scope,
            digest,
            proof_payload(proof) if proof else None,
            blockers,
            annotation.model_dump(mode="json") if annotation else None,
        )
        rule = SOURCE_VALUE_RULES.get(evidence.parser_id)
        return SourceClosingCandidate(
            candidate_id,
            version,
            account_id,
            source_id,
            identity,
            form,
            date.fromisoformat(proof.value_date.iso) if proof else None,
            proof.amount_minor if proof else None,
            section.balance_scope,
            proof,
            blockers,
            review,
            evidence.payload.capture_verified,
            section.closing,
            evidence.payload.end,
            evidence.parser_id,
            evidence.definition_revision,
            rule.sign_rule if rule else None,
            False,
        )

    def source_dated_value_snapshot(self, account_id: str, *, as_of: date | None = None) -> AccountAnchorSnapshot:
        return self.account_anchor_snapshot(account_id, as_of=as_of)

    def _account_anchor_basis(self) -> str:
        rule, version = self._reconciliation_rule_and_version()
        return _transfer_record_digest("account-anchor-1", rule, version)

    def account_anchor_snapshot(self, account_id: str, *, as_of: date | None = None) -> AccountAnchorSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("account_anchor_requires_committed_snapshot")
        if as_of is None:
            as_of = date.today()
        if type(as_of) is not date:
            raise ProfileFormatError("account_anchor_date_invalid")
        self.connection.execute("BEGIN")
        try:
            account_id = self.canonical_account_id(account_id)
            self._require_financial_account(account_id)
            members = self.account_members(account_id)
            account = next(a for a in self.financial_accounts() if a.id == account_id)
            opening_owner = self.effective_opening_account_id(account_id)
            history = self.opening_decision_history(opening_owner)
            opening = self.opening_decision(opening_owner)
            lifecycle = self._read_account_lifecycle(account_id)
            recorded = sum(
                p.amount_minor
                for (payload,) in self.connection.execute("SELECT payload FROM JournalEntries")
                for entry in (_decode_journal(payload),)
                if entry.reviewed and entry.posting_date <= as_of
                for p in entry.postings
                if p.account_id in members
            )
            earliest = min(
                (item for member in members if (item := self._earliest_known_account_activity(member)) is not None),
                default=None,
            )
            boundaries = tuple(item for member in members for item in self._account_opening_boundaries(member))
            value_status, latest_value, current_values = self._dated_value_point(account_id, as_of)
            value_history = tuple(value for value in self._read_dated_values() if value.account_id in members)
            valid = (
                opening is not None and opening.state == "active" and not opening.stale and opening.cutoff_date <= as_of
            )
            if valid and any(
                self._manual_opening_history_conflict(member, opening.cutoff_date)
                for member in members
                if member != opening.account_id
            ):
                valid = False
            if valid and any(
                entry.key != opening.entry_key
                and entry.posting_date <= opening.cutoff_date
                and any(p.account_id == account_id for p in entry.postings)
                for entry in self._active_journal_entries()
            ):
                valid = False
            return AccountAnchorSnapshot(
                account,
                opening,
                history,
                value_history,
                latest_value,
                lifecycle[0] if lifecycle else None,
                lifecycle,
                earliest,
                self._account_anchor_basis(),
                recorded,
                recorded if valid else None,
                min((item.boundary_date for item in boundaries), default=None),
                boundaries,
                tuple(value for member in members for value in self._source_value_candidates(member)),
                tuple(v.withdrawal for v in value_history if v.withdrawal is not None),
                value_status,
                current_values if value_status == "conflict" else (),
                current_values,
            )
        finally:
            self.connection.execute("ROLLBACK")

    def record_reviewed_dated_value(
        self,
        account_id: str,
        *,
        amount_minor: int,
        value_date: date,
        tracking_scope: str,
        reference: str,
        reason: str,
        expected_basis_sha256: str,
        corrects_value_id: int | None = None,
        allow_conflict: bool = False,
    ) -> ReviewedDatedValue:
        self._anchor_write_start(reason)
        try:
            result = self._append_dated_value(
                account_id,
                amount_minor=amount_minor,
                value_date=value_date,
                tracking_scope=tracking_scope,
                reference=reference,
                reason=reason,
                expected_basis_sha256=expected_basis_sha256,
                corrects_value_id=corrects_value_id,
                allow_conflict=allow_conflict,
            )
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def _append_dated_value(
        self,
        account_id,
        *,
        amount_minor,
        value_date,
        tracking_scope,
        reference,
        reason,
        expected_basis_sha256,
        corrects_value_id=None,
        allow_conflict=False,
        source_proof=None,
    ) -> ReviewedDatedValue:
        if (
            type(expected_basis_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
            or (corrects_value_id is not None and type(corrects_value_id) is not int)
            or type(allow_conflict) is not bool
        ):
            raise ProfileFormatError("account_anchor_version_required")
        if corrects_value_id is None and source_proof is None:
            self._require_active_account_identity(account_id)
        self._anchor_account(account_id, tracking_scope)
        self._validate_anchor_value(amount_minor, value_date, reference)
        origin = "source" if source_proof is not None else "manual"
        raw_proof = proof_payload(source_proof) if source_proof is not None else None
        history = self._read_dated_values(account_id)
        prior = self.connection.execute(
            "SELECT value_id FROM AccountDatedValues WHERE account_id=? AND value_date=? AND amount_minor=? AND tracking_scope=? AND reference=? AND reason=? AND corrects_value_id IS ? AND request_basis=? AND origin=? AND source_proof IS ? AND allow_conflict=?",
            (
                account_id,
                value_date.isoformat(),
                amount_minor,
                tracking_scope,
                reference.strip(),
                reason.strip(),
                corrects_value_id,
                expected_basis_sha256,
                origin,
                raw_proof,
                int(allow_conflict),
            ),
        ).fetchone()
        if prior:
            return next(v for v in history if v.value_id == prior[0])
        if self._account_anchor_basis() != expected_basis_sha256:
            raise ProfileFormatError("account_anchor_changed_since_selection")
        if corrects_value_id is not None and not any(
            v.value_id == corrects_value_id and v.state == "active" for v in history
        ):
            raise ProfileFormatError("account_dated_value_correction_unavailable")
        if (
            dated_value_conflicts(
                tuple(
                    value for value in self._read_dated_values() if value.account_id in self.account_members(account_id)
                ),
                value_date=value_date,
                amount_minor=amount_minor,
                corrects_value_id=corrects_value_id,
            )
            and not allow_conflict
        ):
            raise ProfileFormatError("account_dated_value_conflict_requires_review")
        number = self.connection.execute("SELECT coalesce(max(value_id),0)+1 FROM AccountDatedValues").fetchone()[0]
        created = self.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        fields = (
            number,
            account_id,
            value_date.isoformat(),
            amount_minor,
            tracking_scope,
            reference.strip(),
            reason.strip(),
            corrects_value_id,
            expected_basis_sha256,
        )
        checksum = _transfer_record_digest(*fields, created, origin, raw_proof, int(allow_conflict))
        self.connection.execute(
            "INSERT INTO AccountDatedValues VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (*fields, checksum, created, origin, raw_proof, int(allow_conflict)),
        )
        return next(v for v in self._read_dated_values(account_id) if v.value_id == number)

    def record_reviewed_source_value(
        self,
        account_id: str,
        candidate_id: str,
        *,
        expected_candidate_sha256: str,
        expected_basis_sha256: str,
        reference: str,
        reason: str,
        corrects_value_id: int | None = None,
        allow_conflict: bool = False,
        expected_profile_identity: str | None = None,
        source_sha256: str | None = None,
        before_write: Callable[[], None] | None = None,
        before_commit: Callable[[], None] | None = None,
    ) -> ReviewedDatedValue:
        self._anchor_write_start(reason)
        try:
            with self._verified_source_operation(
                retained_sources=frozenset({source_sha256}) if source_sha256 is not None else frozenset()
            ):

                def check_profile():
                    if expected_profile_identity is not None:
                        from parsetrail.core.v2_import_accounts import _profile_identity

                        if type(expected_profile_identity) is not str or expected_profile_identity != _profile_identity(
                            self
                        ):
                            raise ProfileFormatError("statement_summary_profile_changed")

                check_profile()
                if before_write is not None:
                    before_write()
                if (
                    type(candidate_id) is not str
                    or type(expected_candidate_sha256) is not str
                    or re.fullmatch(r"[0-9a-f]{64}", expected_candidate_sha256) is None
                    or type(expected_basis_sha256) is not str
                    or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
                    or type(allow_conflict) is not bool
                    or (corrects_value_id is not None and type(corrects_value_id) is not int)
                    or (
                        source_sha256 is not None
                        and (type(source_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None)
                    )
                ):
                    raise ProfileFormatError("account_anchor_version_required")
                if type(reference) is not str or not 0 < len(reference.strip()) <= 500:
                    raise ProfileFormatError("account_anchor_value_invalid")
                # Exact historical retry may return its old receipt after retirement,
                # never act on a newly established value of the same source point.
                for value in self._read_dated_values(account_id):
                    proof = value.source_proof
                    if (
                        proof is None
                        or (source_sha256 is not None and proof.source_sha256 != source_sha256)
                        or value.corrects_value_id != corrects_value_id
                        or value.reference != reference.strip()
                        or value.reason != reason.strip()
                        or value.allow_conflict != allow_conflict
                    ):
                        continue
                    # Candidate IDs use the same finite source/section tuple.
                    source_id = _digest(
                        json.dumps(
                            (proof.source_sha256, proof.source_identity, proof.source_identity_form),
                            separators=(",", ":"),
                        ).encode()
                    )
                    old_version = _transfer_record_digest(
                        source_id,
                        account_id,
                        proof.financial_kind,
                        proof.tracking_scope,
                        proof.evidence_sha256,
                        proof_payload(proof),
                        (),
                        proof.review_annotation.model_dump(mode="json") if proof.review_annotation else None,
                    )
                    prior_basis = self.connection.execute(
                        "SELECT request_basis FROM AccountDatedValues WHERE value_id=?", (value.value_id,)
                    ).fetchone()[0]
                    if (
                        source_id == candidate_id
                        and old_version == expected_candidate_sha256
                        and prior_basis == expected_basis_sha256
                    ):
                        if before_commit is not None:
                            before_commit()
                        check_profile()
                        self.connection.execute("COMMIT")
                        return value
                candidate = next(
                    (
                        c
                        for c in self._source_value_candidates(account_id, source_sha256=source_sha256)
                        if c.candidate_id == candidate_id
                    ),
                    None,
                )
                if candidate is None or candidate.proof is None or candidate.blockers:
                    raise ProfileFormatError("source_value_candidate_unavailable")
                if candidate.version != expected_candidate_sha256:
                    raise ProfileFormatError("source_value_candidate_changed_since_selection")
                result = self._append_dated_value(
                    account_id,
                    amount_minor=candidate.amount_minor,
                    value_date=candidate.value_date,
                    tracking_scope=candidate.tracking_scope,
                    reference=reference,
                    reason=reason,
                    expected_basis_sha256=expected_basis_sha256,
                    corrects_value_id=corrects_value_id,
                    allow_conflict=allow_conflict,
                    source_proof=candidate.proof,
                )
                if before_commit is not None:
                    before_commit()
                check_profile()
                self.connection.execute("COMMIT")
                return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def withdraw_reviewed_dated_value(
        self,
        account_id: str,
        value_id: int,
        *,
        expected_value_version: str,
        expected_basis_sha256: str,
        reason: str,
    ) -> DatedValueWithdrawal:
        self._anchor_write_start(reason)
        try:
            if type(value_id) is not int or any(
                type(v) is not str or re.fullmatch(r"[0-9a-f]{64}", v) is None
                for v in (expected_value_version, expected_basis_sha256)
            ):
                raise ProfileFormatError("account_anchor_version_required")
            history = self._read_dated_values(account_id)
            selected = next((v for v in history if v.value_id == value_id), None)
            if selected is None or selected.version != expected_value_version:
                raise ProfileFormatError("account_dated_value_changed_since_selection")
            if selected.withdrawal is not None:
                basis = self.connection.execute(
                    "SELECT request_basis FROM DatedValueWithdrawals WHERE withdrawal_id=?",
                    (selected.withdrawal.withdrawal_id,),
                ).fetchone()[0]
                if selected.withdrawal.reason == reason.strip() and basis == expected_basis_sha256:
                    self.connection.execute("COMMIT")
                    return selected.withdrawal
                raise ProfileFormatError("account_dated_value_withdrawal_unavailable")
            if selected.state != "active":
                raise ProfileFormatError("account_dated_value_withdrawal_unavailable")
            if self._account_anchor_basis() != expected_basis_sha256:
                raise ProfileFormatError("account_anchor_changed_since_selection")
            number = self.connection.execute(
                "SELECT coalesce(max(withdrawal_id),0)+1 FROM DatedValueWithdrawals"
            ).fetchone()[0]
            created = self.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
            fields = (number, value_id, selected.version, expected_basis_sha256, reason.strip())
            self.connection.execute(
                "INSERT INTO DatedValueWithdrawals VALUES (?,?,?,?,?,?,?)",
                (*fields, _transfer_record_digest(*fields, created), created),
            )
            result = next(v.withdrawal for v in self._read_dated_values(account_id) if v.value_id == value_id)
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def record_account_lifecycle(
        self,
        account_id: str,
        *,
        state: str,
        effective_date: date,
        reason: str,
        expected_version: str | None,
        expected_basis_sha256: str,
    ) -> AccountLifecycleDecision:
        self._anchor_write_start(reason)
        try:
            self._require_active_account_identity(account_id)
            if (
                type(expected_basis_sha256) is not str
                or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
                or (
                    expected_version is not None
                    and (type(expected_version) is not str or re.fullmatch(r"[0-9a-f]{64}", expected_version) is None)
                )
            ):
                raise ProfileFormatError("account_anchor_version_required")
            self._require_financial_account(account_id)
            if type(state) is not str or state not in {"open", "closed"} or type(effective_date) is not date:
                raise ProfileFormatError("account_lifecycle_invalid")
            history = self._read_account_lifecycle(account_id)
            current = history[0] if history else None
            for receipt in history:
                if (
                    receipt.prior_version == expected_version
                    and receipt.state == state
                    and receipt.effective_date == effective_date
                    and receipt.reason == reason.strip()
                ):
                    request = self.connection.execute(
                        "SELECT request_basis FROM AccountLifecycleDecisions WHERE revision_id=?",
                        (receipt.revision_id,),
                    ).fetchone()[0]
                    if request == expected_basis_sha256:
                        self.connection.execute("COMMIT")
                        return receipt
            if expected_version != (current.version if current else None):
                raise ProfileFormatError("account_lifecycle_changed_since_selection")
            if self._account_anchor_basis() != expected_basis_sha256:
                raise ProfileFormatError("account_anchor_changed_since_selection")
            phases = list(self._account_lifecycle_phases(account_id))
            if phases and phases[-1].state == state:
                phases.pop()
            if phases and effective_date < phases[-1].effective_date:
                raise ProfileFormatError("account_lifecycle_date_order")
            number = self.connection.execute(
                "SELECT coalesce(max(revision_id),0)+1 FROM AccountLifecycleDecisions"
            ).fetchone()[0]
            created = self.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
            fields = (
                number,
                account_id,
                state,
                effective_date.isoformat(),
                reason.strip(),
                expected_version,
                expected_basis_sha256,
            )
            self.connection.execute(
                "INSERT INTO AccountLifecycleDecisions VALUES (?,?,?,?,?,?,?,?,?)",
                (*fields, _transfer_record_digest(*fields, created), created),
            )
            result = self._read_account_lifecycle(account_id)[0]
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def opening_review_snapshot(self, account_id: str) -> OpeningReviewSnapshot:
        if self.connection.in_transaction:
            raise ProfileFormatError("opening_requires_committed_snapshot")
        self.connection.execute("BEGIN")
        try:
            account_id = self.effective_opening_account_id(account_id)
            self._require_financial_account(account_id)
            candidate = next(item for item in self.earliest_source_openings() if item.account_id == account_id)
            if self.opening_decision(account_id) is None and len(self.account_members(account_id)) > 1:
                member_sources = tuple(
                    item
                    for item in self.earliest_source_openings()
                    if item.account_id in self.account_members(account_id)
                    and item.account_id != account_id
                    and item.bound_statement_sections
                )
                if member_sources:
                    candidate = replace(
                        candidate,
                        blockers=candidate.blockers
                        + (
                            "Use a reviewed manual opening for consolidated history; a source-backed opening from an absorbed member is unavailable",
                        ),
                    )
            reviews = self.statement_source_reviews(account_id)
            return OpeningReviewSnapshot(
                candidate,
                reviews,
                self.opening_decision(account_id),
                self._opening_basis(candidate, reviews),
                self.opening_decision_history(account_id),
                tuple(
                    section
                    for section in self.statement_coverage()
                    if section.account_id == account_id and section.source_sha256 in candidate.earliest_source_ids
                ),
                self._account_anchor_basis(),
            )
        finally:
            self.connection.execute("ROLLBACK")

    def opening_review_basis(self, account_id: str) -> str:
        candidate = next((item for item in self.earliest_source_openings() if item.account_id == account_id), None)
        if candidate is None:
            raise ProfileFormatError("financial_account_missing")
        return self._opening_basis(candidate, self.statement_source_reviews(account_id))

    def earliest_source_openings(self) -> tuple[EarliestSourceOpening, ...]:
        """Inventory earliest explicitly bound statement openings without posting them."""
        sections: dict[str, list[tuple[str, date | None, StatementAccount]]] = {}
        saved: dict[str, SourceEvidence] = {}
        for source_id, identity, form, account_id in self.connection.execute(
            "SELECT source_sha256,source_identity,source_identity_form,ledger_account_id "
            "FROM SourceAccountBindings ORDER BY source_sha256,source_identity"
        ):
            evidence = saved.get(source_id)
            if evidence is None:
                evidence = self.load_import(source_id).evidence
                saved[source_id] = evidence
            payload = evidence.payload
            if not isinstance(payload, StatementPayload):
                continue
            source_account = next(
                (
                    account
                    for account in payload.accounts
                    if (account.source_identity, account.source_identity_form) == (identity, form)
                ),
                None,
            )
            if source_account is None:
                raise ProfileFormatError("opening_bound_source_account_missing")
            sections.setdefault(account_id, []).append(
                (
                    source_id,
                    date.fromisoformat(payload.start.iso) if payload.start.iso is not None else None,
                    source_account,
                )
            )
        result = []
        for financial in self.financial_accounts():
            bound = sections.get(financial.id, [])
            if not bound:
                result.append(
                    EarliestSourceOpening(
                        financial.id, financial.name, financial.kind, 0, None, (), None, ("no_bound_statement",)
                    )
                )
                continue
            if any(start is None for _source_id, start, _account in bound):
                result.append(
                    EarliestSourceOpening(
                        financial.id,
                        financial.name,
                        financial.kind,
                        len(bound),
                        None,
                        tuple(sorted({source_id for source_id, _start, _account in bound})),
                        None,
                        ("unknown_source_period", "source_timing_unreviewed"),
                    )
                )
                continue
            earliest = min(start for _source_id, start, _account in bound if start is not None)
            tied = [(source_id, account) for source_id, start, account in bound if start == earliest]
            blockers = []
            if any(
                not admitted_statement_scope(
                    saved[source_id].parser_id, account.balance_scope, financial.kind, financial.tracking_scope
                )
                for source_id, account in tied
            ):
                blockers.append("non_account_total_scope")
            if any(
                account.opening is None or account.opening.provenance != "observed" or account.opening.minor is None
                for _source_id, account in tied
            ):
                blockers.append("printed_opening_unavailable")
            amounts = {
                account.opening.minor
                for _source_id, account in tied
                if account.opening is not None and account.opening.provenance == "observed"
            }
            if len(amounts) > 1:
                blockers.append("conflicting_earliest_openings")
            if len(tied) != len({source_id for source_id, _account in tied}):
                blockers.append("duplicate_earliest_source_sections")
            printed_opening = next(iter(amounts)) if not blockers and len(amounts) == 1 else None
            reviews = {review.source_sha256: review for review in self.statement_source_reviews(financial.id)}
            if any(
                (review := reviews.get(source_id)) is None
                or review.opening_origin != "reported"
                or not review.timing_confirmed
                for source_id, _account in tied
            ):
                blockers.append("source_timing_unreviewed")
            result.append(
                EarliestSourceOpening(
                    financial.id,
                    financial.name,
                    financial.kind,
                    len(bound),
                    earliest,
                    tuple(sorted({source_id for source_id, _account in tied})),
                    printed_opening,
                    tuple(blockers),
                )
            )
        return tuple(result)

    def _account_activity_boundaries(self, account_id: str) -> tuple[AccountOpeningBoundary, ...]:
        bounds = []
        for source_id in self.source_ids():
            bound = {b.row_id for b in self.account_bindings(source_id) if b.ledger_account_id == account_id}
            for row in _rows(self.load_import(source_id).evidence):
                if row.row_id not in bound or row.row_role != "activity":
                    continue
                for actual in (row.transaction_date, row.date):
                    if actual is not None and actual.iso is not None and actual.provenance in {"observed", "derived"}:
                        bounds.append(
                            AccountOpeningBoundary(
                                date.fromisoformat(actual.iso), "activity", False, source_id, row.row_id
                            )
                        )
        entries = {
            key: _decode_journal(payload)
            for key, payload in self.connection.execute("SELECT key,payload FROM JournalEntries")
        }
        openings = {key for key, entry in entries.items() if entry.origin == "opening"}
        openings.update(
            inverse
            for original, inverse in self.connection.execute("SELECT original_key,reversal_key FROM JournalRetirements")
            if original in openings
        )
        inactive = frozenset(key for (key,) in self.connection.execute(_INACTIVE_JOURNAL_SQL))
        bounds.extend(
            AccountOpeningBoundary(entry.posting_date, "journal", False, reference=key)
            for key, entry in entries.items()
            if key not in inactive and key not in openings and any(p.account_id == account_id for p in entry.postings)
        )
        return tuple(set(bounds))

    def _earliest_known_account_activity(self, account_id: str) -> date | None:
        return min((bound.boundary_date for bound in self._account_activity_boundaries(account_id)), default=None)

    def _account_opening_boundaries(self, account_id: str) -> tuple[AccountOpeningBoundary, ...]:
        bounds = list(self._account_activity_boundaries(account_id))
        associated = {
            source
            for (source,) in self.connection.execute(
                "SELECT DISTINCT source_sha256 FROM SourceAccountBindings WHERE ledger_account_id=?", (account_id,)
            )
        }
        for source_id in associated:
            payload = self.load_import(source_id).evidence.payload
            if not isinstance(payload, StatementPayload):
                continue
            if payload.start.iso is not None and payload.start.provenance in {"observed", "derived"}:
                bounds.append(
                    AccountOpeningBoundary(
                        date.fromisoformat(payload.start.iso),
                        "statement_start",
                        False,
                        source_id,
                        "Known statement interval",
                    )
                )
            elif payload.end.iso is not None and payload.end.provenance in {"observed", "derived"}:
                bounds.append(
                    AccountOpeningBoundary(
                        date.fromisoformat(payload.end.iso),
                        "statement_end",
                        True,
                        source_id,
                        "First known statement endpoint",
                    )
                )
        bounds.extend(
            AccountOpeningBoundary(item.value_date, "dated_value", True, reference=str(item.value_id))
            for item in self._read_dated_values(account_id)
            if item.state == "active"
        )
        bounds.extend(
            AccountOpeningBoundary(item.effective_date, "lifecycle", True, reference=str(item.revision_id))
            for item in self._account_lifecycle_phases(account_id)
        )
        return tuple(
            sorted(
                set(bounds),
                key=lambda item: (
                    item.boundary_date,
                    item.allows_equal,
                    item.kind,
                    item.source_sha256 or "",
                    item.reference,
                ),
            )
        )

    def _manual_opening_history_conflict(self, account_id: str, cutoff: date) -> bool:
        return any(
            cutoff > bound.boundary_date or (cutoff == bound.boundary_date and not bound.allows_equal)
            for bound in self._account_opening_boundaries(account_id)
        )

    def _append_opening_decision(
        self, account_id, *, current, origin, state, amount, cutoff, basis, reference, reason, request_basis
    ):
        if current is None:
            self._require_active_account_identity(account_id)
        if state == "active":
            from parsetrail.core.v2_origination import history as origination_history

            if any(
                event.status == "active"
                and event.mode == "bank_funding"
                and event.account_id in self.account_members(account_id)
                for event in origination_history(self)
            ):
                raise ProfileFormatError("loan_setup_borrowing_already_established")
            for member in self.account_members(account_id):
                other = self.opening_decision(member)
                if member != account_id and other is not None and other.state == "active":
                    raise ProfileFormatError("continuing_account_already_has_opening")
        account = next(a for a in self.financial_accounts() if a.id == account_id)
        if state == "active":
            if origin == "manual" or len(self.account_members(account_id)) > 1:
                if any(
                    self._manual_opening_history_conflict(member, cutoff) for member in self.account_members(account_id)
                ):
                    raise ProfileFormatError("opening_earlier_activity_conflict")
            for entry in self._active_journal_entries():
                if (
                    entry.key != (current.entry_key if current else None)
                    and entry.posting_date <= cutoff
                    and any(p.account_id in self.account_members(account_id) for p in entry.postings)
                ):
                    raise ProfileFormatError("opening_earlier_posting_conflict")
        self._account_anchors_mutating = True
        try:
            key = current.entry_key if current else None
            keep = (
                current is not None
                and current.state == "active"
                and state == "active"
                and current.origin == origin
                and current.amount_minor == amount
                and current.cutoff_date == cutoff
            )
            if not keep:
                if key is not None:
                    payload = self.connection.execute(
                        "SELECT payload FROM JournalEntries WHERE key=?", (key,)
                    ).fetchone()[0]
                    self._retire_journal_entry(_decode_journal(payload), reason=reason)
                key = None
                if state == "active" and amount != 0:
                    equity = "internal:opening-equity:USD"
                    self.connection.execute(
                        "INSERT OR IGNORE INTO Accounts VALUES (?,?,?,'USD','internal','opening_equity',NULL,NULL,'account_total',NULL)",
                        (equity, "Opening equity", "equity"),
                    )
                    if current is None:
                        key = ("review:opening:" if origin == "source" else "review:opening:manual:") + account_id
                    else:
                        key = "review:opening:correction:" + _transfer_record_digest(
                            account_id, current.version, basis, reason, origin
                        )
                    entry = JournalEntry(
                        key=key,
                        event_id=key,
                        posting_date=cutoff,
                        description="Reviewed opening position",
                        postings=(Posting(account_id, amount), Posting(equity, -amount)),
                        origin="opening",
                        reviewed=True,
                        reason=reason,
                    )
                    validate_entry(entry, self._ledger_accounts(), {}, {})
                    self.connection.execute(
                        "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (key, _journal_payload(entry))
                    )
            revision = (
                0
                if current is None
                else self.connection.execute(
                    "SELECT coalesce(max(revision_id),0)+1 FROM OpeningDecisionRevisions"
                ).fetchone()[0]
            )
            previous = current.version if current else None
            cutoff_text = cutoff.isoformat() if cutoff is not None else None
            created = self.connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
            version = self._opening_decision_version(
                account_id,
                revision,
                basis,
                amount,
                cutoff_text,
                key,
                previous,
                reason,
                origin,
                state,
                account.tracking_scope,
                reference,
                request_basis,
                created,
            )
            if current is None:
                self.connection.execute(
                    "INSERT INTO OpeningDecisions (account_id,basis_sha256,amount_minor,cutoff_date,entry_key,decision_sha256,origin,state,tracking_scope,reference,reason,request_basis,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        account_id,
                        basis,
                        amount,
                        cutoff_text,
                        key,
                        version,
                        origin,
                        state,
                        account.tracking_scope,
                        reference,
                        reason,
                        request_basis,
                        created,
                    ),
                )
            else:
                self.connection.execute(
                    "INSERT INTO OpeningDecisionRevisions (revision_id,account_id,prior_version,basis_sha256,amount_minor,cutoff_date,entry_key,reason,decision_sha256,origin,state,tracking_scope,reference,request_basis,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        revision,
                        account_id,
                        previous,
                        basis,
                        amount,
                        cutoff_text,
                        key,
                        reason,
                        version,
                        origin,
                        state,
                        account.tracking_scope,
                        reference,
                        request_basis,
                        created,
                    ),
                )
        finally:
            self._account_anchors_mutating = False
        return self.opening_decision(account_id)

    def post_reviewed_opening(self, account_id: str, *, expected_basis_sha256: str | None = None) -> OpeningDecision:
        self._require_writable()
        self._require_active_account_identity(account_id)
        if self.connection.in_transaction:
            raise ProfileFormatError("opening_requires_committed_snapshot")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._require_active_account_identity(account_id)
            candidate = next((c for c in self.earliest_source_openings() if c.account_id == account_id), None)
            if (
                candidate is None
                or candidate.blockers
                or candidate.earliest_period_start is None
                or candidate.printed_opening_minor is None
            ):
                raise ProfileFormatError("opening_review_blocked")
            if candidate.earliest_period_start == date.min:
                raise ProfileFormatError("opening_cutoff_unavailable")
            basis = self._opening_basis(candidate, self.statement_source_reviews(account_id))
            if expected_basis_sha256 is not None and expected_basis_sha256 != basis:
                raise ProfileFormatError("opening_review_changed_since_selection")
            current = self.opening_decision(account_id)
            cutoff = date.fromordinal(candidate.earliest_period_start.toordinal() - 1)
            if current is not None:
                if (
                    current.origin == "source"
                    and current.state == "active"
                    and not current.stale
                    and (current.basis_sha256, current.amount_minor, current.cutoff_date)
                    == (basis, candidate.printed_opening_minor, cutoff)
                ):
                    self.connection.execute("COMMIT")
                    return current
                raise ProfileFormatError("opening_already_decided")
            result = self._append_opening_decision(
                account_id,
                current=None,
                origin="source",
                state="active",
                amount=candidate.printed_opening_minor,
                cutoff=cutoff,
                basis=basis,
                reference="",
                reason="Initial reviewed opening",
                request_basis=basis,
            )
            self.connection.execute("COMMIT")
            return result
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, LedgerError):
                raise ProfileFormatError("opening_posting_refused") from None
            raise

    def _retire_journal_entry(self, original: JournalEntry, *, reason: str) -> str:
        """Transaction-owned inverse plus link; callers admit the specific workflow."""
        if not self.connection.in_transaction:
            raise ProfileFormatError("journal_retirement_requires_transaction")
        if original.key in self._inactive_journal_keys():
            raise ProfileFormatError("journal_retirement_original_inactive")
        saved = self.connection.execute("SELECT payload FROM JournalEntries WHERE key=?", (original.key,)).fetchone()
        if saved is None or saved[0] != _journal_payload(original):
            raise ProfileFormatError("journal_retirement_original_changed")
        inverse = JournalEntry(
            key="retirement:" + _digest(original.key.encode()),
            event_id=original.event_id,
            posting_date=original.posting_date,
            description="Retirement: " + original.description,
            postings=tuple(Posting(posting.account_id, -posting.amount_minor) for posting in original.postings),
            origin="opening" if original.origin == "opening" else "manual",
            reviewed=True,
            reason=reason,
        )
        validate_entry(inverse, self._ledger_accounts(), {}, self._active_consumed())
        inverse = replace(inverse, origin="reversal")
        self.connection.execute(
            "INSERT INTO JournalEntries(key,payload) VALUES (?,?)", (inverse.key, _journal_payload(inverse))
        )
        self.connection.execute(
            "INSERT INTO JournalRetirements(original_key,reversal_key,reason) VALUES (?,?,?)",
            (original.key, inverse.key, reason),
        )
        return inverse.key

    def correct_reviewed_opening(
        self, account_id: str, *, expected_decision_version: str, expected_basis_sha256: str, reason: str
    ) -> OpeningDecision:
        if self.connection.in_transaction:
            raise ProfileFormatError("opening_requires_committed_snapshot")
        if type(reason) is not str or not 0 < len(reason.strip()) <= 500:
            raise ProfileFormatError("opening_correction_reason_required")
        if any(
            type(v) is not str or re.fullmatch(r"[0-9a-f]{64}", v) is None
            for v in (expected_decision_version, expected_basis_sha256)
        ):
            raise ProfileFormatError("opening_correction_version_required")
        self._anchor_write_start(reason)
        try:
            current = self.opening_decision(account_id)
            if current is None:
                raise ProfileFormatError("opening_correction_decision_missing")
            candidate = next(c for c in self.earliest_source_openings() if c.account_id == account_id)
            basis = self._opening_basis(candidate, self.statement_source_reviews(account_id))
            if basis != expected_basis_sha256:
                raise ProfileFormatError("opening_review_changed_since_selection")
            if candidate.blockers or candidate.earliest_period_start is None or candidate.printed_opening_minor is None:
                raise ProfileFormatError("opening_review_blocked")
            if candidate.earliest_period_start == date.min:
                raise ProfileFormatError("opening_cutoff_unavailable")
            cutoff = date.fromordinal(candidate.earliest_period_start.toordinal() - 1)
            latest = self.opening_decision_history(account_id)[0]
            if current.version != expected_decision_version:
                if (
                    latest.prior_version == expected_decision_version
                    and latest.request_basis_sha256 == basis
                    and latest.origin == "source"
                    and latest.state == "active"
                    and latest.reason == reason.strip()
                    and not current.stale
                ):
                    self.connection.execute("COMMIT")
                    return current
                raise ProfileFormatError("opening_decision_changed_since_selection")
            if (
                current.origin == "source"
                and current.state == "active"
                and (current.basis_sha256, current.amount_minor, current.cutoff_date)
                == (basis, candidate.printed_opening_minor, cutoff)
            ):
                raise ProfileFormatError("opening_correction_requires_changed_basis")
            result = self._append_opening_decision(
                account_id,
                current=current,
                origin="source",
                state="active",
                amount=candidate.printed_opening_minor,
                cutoff=cutoff,
                basis=basis,
                reference="",
                reason=reason.strip(),
                request_basis=basis,
            )
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def withdraw_reviewed_opening(
        self, account_id: str, *, expected_decision_version: str, reason: str
    ) -> OpeningDecision:
        if (
            type(expected_decision_version) is not str
            or re.fullmatch(r"[0-9a-f]{64}", expected_decision_version) is None
        ):
            raise ProfileFormatError("opening_correction_version_required")
        self._anchor_write_start(reason)
        try:
            current = self.opening_decision(account_id)
            if current is None:
                raise ProfileFormatError("opening_correction_decision_missing")
            history = self.opening_decision_history(account_id)
            for old in history:
                if (
                    old.state == "withdrawn"
                    and old.prior_version == expected_decision_version
                    and old.reason == reason.strip()
                ):
                    receipt = OpeningDecision(
                        old.account_id,
                        old.basis_sha256,
                        None,
                        None,
                        None,
                        False,
                        old.revision_id,
                        old.version,
                        old.origin,
                        old.state,
                        old.tracking_scope,
                        old.reference,
                    )
                    self.connection.execute("COMMIT")
                    return receipt
            latest = history[0]
            if (
                current.state == "withdrawn"
                and latest.prior_version == expected_decision_version
                and latest.reason == reason.strip()
            ):
                self.connection.execute("COMMIT")
                return current
            if current.version != expected_decision_version:
                raise ProfileFormatError("opening_decision_changed_since_selection")
            if current.state == "withdrawn":
                raise ProfileFormatError("opening_already_withdrawn")
            result = self._append_opening_decision(
                account_id,
                current=current,
                origin=current.origin,
                state="withdrawn",
                amount=None,
                cutoff=None,
                basis=_transfer_record_digest("withdraw-opening-1", current.version),
                reference=current.reference,
                reason=reason.strip(),
                request_basis=current.version,
            )
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def post_reviewed_manual_opening(
        self,
        account_id: str,
        *,
        amount_minor: int,
        cutoff_date: date,
        tracking_scope: str,
        reference: str,
        reason: str,
        expected_decision_version: str | None,
        expected_basis_sha256: str,
    ) -> OpeningDecision:
        if self.canonical_account_id(account_id) == account_id:
            owner = self.effective_opening_account_id(account_id)
            if owner != account_id and expected_decision_version is not None:
                account_id = owner
        self._anchor_write_start(reason)
        try:
            if (
                type(expected_basis_sha256) is not str
                or re.fullmatch(r"[0-9a-f]{64}", expected_basis_sha256) is None
                or (
                    expected_decision_version is not None
                    and (
                        type(expected_decision_version) is not str
                        or re.fullmatch(r"[0-9a-f]{64}", expected_decision_version) is None
                    )
                )
            ):
                raise ProfileFormatError("account_anchor_version_required")
            account = self._anchor_account(account_id, tracking_scope)
            self._validate_anchor_value(amount_minor, cutoff_date, reference)
            current = self.opening_decision(account_id)
            basis = self._manual_opening_basis(
                account_id, amount_minor, cutoff_date.isoformat(), account.tracking_scope, reference.strip()
            )
            if current is not None and current.version != expected_decision_version:
                latest = self.opening_decision_history(account_id)[0]
                if (
                    latest.prior_version == expected_decision_version
                    and latest.request_basis_sha256 == expected_basis_sha256
                    and latest.origin == "manual"
                    and latest.state == "active"
                    and latest.basis_sha256 == basis
                    and latest.reason == reason.strip()
                ):
                    self.connection.execute("COMMIT")
                    return current
                raise ProfileFormatError("opening_decision_changed_since_selection")
            if current is None and expected_decision_version is not None:
                raise ProfileFormatError("opening_decision_changed_since_selection")
            if self._account_anchor_basis() != expected_basis_sha256:
                raise ProfileFormatError("account_anchor_changed_since_selection")
            if (
                current is not None
                and current.state == "active"
                and current.origin == "manual"
                and current.basis_sha256 == basis
            ):
                raise ProfileFormatError("opening_correction_requires_changed_basis")
            result = self._append_opening_decision(
                account_id,
                current=current,
                origin="manual",
                state="active",
                amount=amount_minor,
                cutoff=cutoff_date,
                basis=basis,
                reference=reference.strip(),
                reason=reason.strip(),
                request_basis=expected_basis_sha256,
            )
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def overlapping_statement_sources(self, source_sha256: str) -> tuple[str, ...]:
        """Find period overlaps only for explicitly linked ledger accounts."""
        payload = self.load_import(source_sha256).evidence.payload
        if not isinstance(payload, StatementPayload) or payload.start.iso is None:
            return ()
        account_ids = tuple(
            sorted(
                {
                    binding.ledger_account_id
                    for binding in self.source_account_bindings(source_sha256)
                    if binding.ledger_account_id is not None
                }
            )
        )
        if not account_ids:
            return ()
        placeholders = ",".join("?" for _ in account_ids)
        candidates = self.connection.execute(
            "SELECT DISTINCT source_sha256 FROM SourceAccountBindings "
            f"WHERE ledger_account_id IN ({placeholders}) AND source_sha256<>? ORDER BY source_sha256",
            (*account_ids, source_sha256),
        )
        overlaps = []
        for (candidate_id,) in candidates:
            if (
                self._source_read_periods is not None
                and self.connection.total_changes == self._source_read_epoch
                and candidate_id in self._source_read_periods
            ):
                period = self._source_read_periods[candidate_id]
                if (
                    period is not None
                    and period[0] is not None
                    and payload.start.iso <= period[1]
                    and period[0] <= payload.end.iso
                ):
                    overlaps.append(candidate_id)
                continue
            other = self.load_import(candidate_id).evidence.payload
            if (
                isinstance(other, StatementPayload)
                and other.start.iso is not None
                and payload.start.iso <= other.end.iso
                and other.start.iso <= payload.end.iso
            ):
                overlaps.append(candidate_id)
        return tuple(overlaps)

    def import_source(
        self, source: bytes, definition: bytes, evidence: SourceEvidence, *, suffix: Literal[".csv", ".pdf"]
    ) -> bool:
        """Atomically save one admitted snapshot. False means exact-source retry."""
        self._require_writable()
        if (
            type(source) is not bytes
            or not 0 < len(source) <= MAX_SOURCE_BYTES
            or type(definition) is not bytes
            or not 0 < len(definition) <= MAX_DEFINITION_BYTES
            or suffix not in {".csv", ".pdf"}
        ):
            raise ProfileFormatError("source_or_definition_size")
        try:
            saved = evidence.model_dump_json().encode("utf-8")
            if not 0 < len(saved) <= MAX_EVIDENCE_BYTES:
                raise ProfileFormatError("evidence_size")
            evidence = SourceEvidence.model_validate_json(saved)
        except (AttributeError, ValidationError, ValueError):
            raise ProfileFormatError("invalid_evidence") from None
        source_hash, definition_hash = _digest(source), _digest(definition)
        if evidence.source_sha256 != source_hash or evidence.definition_sha256 != definition_hash:
            raise ProfileFormatError("evidence_hash_mismatch")
        c = self.connection
        with self._atomic_write("import_source"):
            if c.execute("SELECT 1 FROM Sources WHERE sha256=?", (source_hash,)).fetchone():
                return False
            c.execute(
                "INSERT OR IGNORE INTO Definitions VALUES (?,?,?)", (definition_hash, len(definition), definition)
            )
            c.execute("INSERT INTO Sources VALUES (?,?,?,?)", (source_hash, suffix, len(source), source))
            c.execute(
                "INSERT INTO EvidenceSnapshots VALUES (?,?,?,?,?)",
                (source_hash, definition_hash, len(saved), _digest(saved), saved),
            )
            c.executemany(
                "INSERT INTO SourceObservations VALUES (?,?,?,?,?,?,?,?)",
                (
                    (
                        row.row_id,
                        source_hash,
                        row.source_account,
                        row.source_account_form,
                        row.row_role,
                        row.date_role,
                        row.date.iso,
                        row.amount.minor,
                    )
                    for row in _rows(evidence)
                ),
            )
            return True

    def load_import(self, source_sha256: str, *, _retain_in_operation: bool = True) -> SavedImport:
        if self._transfer_verified_sources is not None:
            verified = self._transfer_verified_sources.get(source_sha256)
            if verified is None:
                raise ProfileFormatError("source_missing")
            evidence, suffix = verified
            # These immutable bytes and their observation inventory were checked
            # in this operation's owning snapshot before any journal writes.
            row = self.connection.execute(
                "SELECT s.content,d.content FROM Sources s JOIN Definitions d ON d.sha256=? WHERE s.sha256=?",
                (evidence.definition_sha256, source_sha256),
            ).fetchone()
            if row is None:
                raise ProfileFormatError("source_missing")
            return SavedImport(row[0], row[1], evidence, suffix)
        scoped = self._source_read_evidence is not None and self.connection.total_changes == self._source_read_epoch
        if scoped and source_sha256 in self._source_read_evidence:
            return self._source_read_evidence[source_sha256]
        row = self.connection.execute(
            "SELECT s.content,s.size,s.suffix,d.content,d.size,e.content,e.size,e.sha256 "
            "FROM Sources s JOIN EvidenceSnapshots e ON e.source_sha256=s.sha256 "
            "JOIN Definitions d ON d.sha256=e.definition_sha256 WHERE s.sha256=?",
            (source_sha256,),
        ).fetchone()
        if row is None:
            raise ProfileFormatError("source_missing")
        dated_inventory = self._source_read_dated_inventory
        actual = (
            dated_inventory[1].get(source_sha256)
            if (
                (
                    self._dated_value_read_key() is not None
                    or (
                        self.connection.in_transaction
                        and self._dated_inventory_pass_epoch == self.connection.total_changes
                    )
                )
                and dated_inventory is not None
                and dated_inventory[0] == self.connection.total_changes
            )
            else None
        )
        if actual is None:
            actual = set(
                self.connection.execute(
                    "SELECT row_id,source_account,source_account_form,row_role,date_role,observed_date,amount_minor "
                    "FROM SourceObservations WHERE source_sha256=?",
                    (source_sha256,),
                )
            )
        saved = self._verified_saved_import(source_sha256, row, actual)
        if (
            scoped
            and _retain_in_operation
            and (self._source_read_retained_sources is None or source_sha256 in self._source_read_retained_sources)
        ):
            self._source_read_evidence[source_sha256] = saved
        return saved

    def _iter_verified_imports(self):
        """Stream every source and its exact inventory without repeated full-table scans.

        Keep one source's raw bytes, parsed evidence and observation inventory at a
        time. Nothing is cached across calls or transactions. Callers retain their
        existing read-snapshot ownership and every unbound source is still checked.
        """
        observations = iter(
            self.connection.execute(
                "SELECT source_sha256,row_id,source_account,source_account_form,row_role,date_role,"
                "observed_date,amount_minor FROM SourceObservations ORDER BY source_sha256,row_id"
            )
        )
        observation = next(observations, None)
        sources = self.connection.execute(
            "SELECT s.sha256,s.content,s.size,s.suffix,d.content,d.size,e.content,e.size,e.sha256 "
            "FROM Sources s LEFT JOIN EvidenceSnapshots e ON e.source_sha256=s.sha256 "
            "LEFT JOIN Definitions d ON d.sha256=e.definition_sha256 ORDER BY s.sha256"
        )
        for source_sha256, *row in sources:
            if self._source_read_cancelled is not None and self._source_read_cancelled():
                from parsetrail.core.v2_ordinary_batch import OrdinaryBatchCancelled

                raise OrdinaryBatchCancelled("source_interpretation_cancelled")
            if row[-1] is None or row[3] is None:
                raise ProfileFormatError("source_missing")
            actual = set()
            if observation is not None and observation[0] < source_sha256:
                raise ProfileFormatError("observation_inventory_mismatch")
            while observation is not None and observation[0] == source_sha256:
                actual.add(observation[1:])
                observation = next(observations, None)
            cached = (
                self._source_read_evidence.get(source_sha256)
                if self._source_read_evidence is not None and self.connection.total_changes == self._source_read_epoch
                else None
            )
            saved = cached or self._verified_saved_import(source_sha256, row, actual)
            if self._source_read_periods is not None and self.connection.total_changes == self._source_read_epoch:
                payload = saved.evidence.payload
                self._source_read_periods[source_sha256] = (
                    (payload.start.iso, payload.end.iso) if isinstance(payload, StatementPayload) else None
                )
            yield source_sha256, saved
        if observation is not None:
            raise ProfileFormatError("observation_inventory_mismatch")

    @staticmethod
    def _verified_saved_import(source_sha256: str, row, actual: set[tuple]) -> SavedImport:
        """Apply the same blob, evidence and inventory checks to single/bulk reads."""
        source, source_size, suffix, definition, definition_size, content, evidence_size, evidence_hash = row
        if (
            len(source) != source_size
            or len(definition) != definition_size
            or len(content) != evidence_size
            or len(source) > MAX_SOURCE_BYTES
            or len(definition) > MAX_DEFINITION_BYTES
            or len(content) > MAX_EVIDENCE_BYTES
            or _digest(source) != source_sha256
            or _digest(content) != evidence_hash
        ):
            raise ProfileFormatError("saved_snapshot_integrity")
        try:
            evidence = SourceEvidence.model_validate_json(content)
        except ValidationError:
            raise ProfileFormatError("invalid_saved_evidence") from None
        if evidence.source_sha256 != source_sha256 or evidence.definition_sha256 != _digest(definition):
            raise ProfileFormatError("saved_evidence_mismatch")
        expected = {
            (
                item.row_id,
                item.source_account,
                item.source_account_form,
                item.row_role,
                item.date_role,
                item.date.iso,
                item.amount.minor,
            )
            for item in _rows(evidence)
        }
        if expected != actual:
            raise ProfileFormatError("observation_inventory_mismatch")
        return SavedImport(source, definition, evidence, suffix)
