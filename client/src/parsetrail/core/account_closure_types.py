"""Data-only account closure review; linked evidence grants no posting authority."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class ClosureZeroReference:
    date: date
    tracking_scope: str
    origin: str
    reference: object
    source_section_id: int | None = None
    value_id: int | None = None
    basis: str = ""
    structured_fact_id: int | None = None
    source_format: str | None = None


@dataclass(frozen=True)
class ClosureEvidence:
    row_id: str
    source_sha256: str
    account_id: str
    account_name: str
    date: date
    date_provenance: str
    amount_minor: int
    description: str
    days_difference: int = 0
    amount_gap_minor: int | None = None
    review_status: str = "Evidence link only; accounting unchanged"


@dataclass(frozen=True)
class ClosureRecord:
    revision_id: int
    account_id: str
    effective_date: date | None
    date_basis: str
    balance_choice: str
    reason: str
    evidence: tuple[ClosureEvidence, ...]
    terminal_value_id: int | None
    last_evidence_date: date | None
    balance_date: date | None
    balance_debit_minor: int | None
    tracking_scope: str
    version: str
    request_sha256: str
    terminal_value_active: bool = True
    status_as_of: date | None = None
    zero_reference: ClosureZeroReference | None = None


@dataclass(frozen=True)
class ClosureSnapshot:
    account: object
    last_evidence_date: date | None
    balance_date: date | None
    balance_debit_minor: int | None
    tracking_scope: str
    balance_reference: object | None
    current: ClosureRecord | None
    history: tuple[ClosureRecord, ...]
    attention: tuple[str, ...]
    basis_sha256: str
    lifecycle: object | None
    recorded_debit_minor: int
    position_debit_minor: int | None
    opening_status: str
    currency: str = "USD"
    zero_reference: ClosureZeroReference | None = None


@dataclass(frozen=True)
class ClosureSearchResult:
    rows: tuple[ClosureEvidence, ...]
    total_count: int
    complete: bool
    limit_note: str
    page: int
    page_size: int
    basis_sha256: str


@dataclass(frozen=True)
class ClosureRequest:
    account_id: str
    effective_date: date | None
    date_basis: str
    balance_choice: str
    reason: str
    evidence_row_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClosurePreview:
    request: ClosureRequest
    basis_sha256: str
    request_sha256: str
    selected_evidence: tuple[ClosureEvidence, ...]
    snapshot: ClosureSnapshot
    linked_total_minor: int
    gap_minor: int | None
    notes: tuple[str, ...]
    status_as_of: date | None = None
