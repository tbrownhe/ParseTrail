"""Immutable commands and exact financial outcomes for guided loan resolution.

Source references identify immutable extraction-qualified observations. Association
and clearing allocation amounts are judgments, never new observed source facts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from parsetrail.core.ledger import JournalEntry
from parsetrail.core.preferences import Preferences


@dataclass(frozen=True)
class LoanResolutionScope:
    account_ids: tuple[str, ...]
    start: date
    end: date
    all_accounts: bool = True


@dataclass(frozen=True)
class LoanCoverageBasis:
    account_id: str
    state: str
    source_sha256: str | None = None
    extraction_sha256: str | None = None
    section_id: str | None = None
    start: date | None = None
    end: date | None = None
    start_provenance: str = "unknown"
    end_provenance: str = "unknown"
    note: str = ""


@dataclass(frozen=True)
class LoanAssociationSelection:
    loan_row_id: str
    related_row_id: str
    reason: str


@dataclass(frozen=True)
class LoanClearingSelection:
    loan_row_id: str
    bank_row_id: str
    amount_minor: int


@dataclass(frozen=True)
class LoanDirectSchoolSelection:
    loan_row_id: str
    category_id: str
    amount_minor: int
    reference: str
    note: str
    accounting_date: date


@dataclass(frozen=True)
class LoanResolutionSelection:
    loan_row_ids: tuple[str, ...]
    associations: tuple[LoanAssociationSelection, ...] = ()
    allocations: tuple[LoanClearingSelection, ...] = ()
    direct_school: tuple[LoanDirectSchoolSelection, ...] = ()
    correct_entry_keys: tuple[str, ...] = ()
    replace_review_id: str | None = None
    expected_review_version: str | None = None


@dataclass(frozen=True)
class LoanResolutionEffect:
    kind: str
    row_id: str
    label: str
    entry_keys: tuple[str, ...] = ()
    amount_minor: int = 0
    accounting_date: date | None = None


@dataclass(frozen=True)
class LoanResolutionResidual:
    row_id: str
    endpoint_id: str | None
    gross_minor: int
    allocated_minor: int
    remaining_minor: int
    direction: str
    status: str


@dataclass(frozen=True)
class LoanResolutionPreview:
    selection: LoanResolutionSelection
    scope: LoanResolutionScope
    preferences: Preferences
    reason: str
    basis_sha256: str
    profile_sha256: str
    evidence_sha256: str
    coverage: tuple[LoanCoverageBasis, ...]
    entries: tuple[JournalEntry, ...]
    effects: tuple[LoanResolutionEffect, ...]
    residuals: tuple[LoanResolutionResidual, ...]
    request_id: str
    request_sha256: str
    preview_sha256: str
    action: str = "save"


@dataclass(frozen=True)
class LoanResolutionResult:
    review_id: str
    version: str
    request_id: str
    entry_keys: tuple[str, ...]
    residuals: tuple[LoanResolutionResidual, ...]
    status: str
    already_saved: bool = False


@dataclass(frozen=True)
class LoanResolutionReview:
    review_id: str
    prior_review_id: str | None
    action: str
    focus_row_id: str
    selection: LoanResolutionSelection
    scope: LoanResolutionScope
    coverage: tuple[LoanCoverageBasis, ...]
    evidence_sha256: str
    acknowledged_evidence_sha256: str
    reason: str
    version: str
    created_at: str
    request_id: str
    status: str
    entry_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClearingCapacity:
    endpoint_id: str
    row_ids: tuple[str, ...]
    account_id: str
    direction: str
    gross_minor: int
    allocated_minor: int
    remaining_minor: int
    version: str
    status: str


@dataclass(frozen=True)
class LoanDirectSchoolUse:
    review_id: str
    endpoint_id: str
    loan_row_id: str
    category_id: str
    amount_minor: int
    accounting_date: date
    date_provenance: str
    reference: str
    note: str
    entry_key: str
    active: bool


@dataclass(frozen=True)
class LoanClearingAllocation:
    review_id: str
    outgoing_id: str
    incoming_id: str
    loan_row_id: str
    bank_row_id: str
    amount_minor: int
    active: bool
