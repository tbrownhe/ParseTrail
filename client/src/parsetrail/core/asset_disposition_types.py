"""Data-only finite tangible ownership, disposition and proceeds operations."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class AssetReceiptSelection:
    kind: str
    identity: str


@dataclass(frozen=True)
class AssetAttribution:
    receipt_identity: str
    amount_minor: int
    asset_account_id: str | None = None
    purpose: str = ""


@dataclass(frozen=True)
class AssetEventRequest:
    kind: str
    name: str
    event_date: date
    reason: str
    asset_account_ids: tuple[str, ...] = ()
    event_id: int | None = None
    expected_version: str | None = None
    claim_status: str | None = None
    insurer: str = ""
    claim_reference: str = ""
    expected_compensation_minor: int | None = None
    receipts: tuple[AssetReceiptSelection, ...] = ()
    attributions: tuple[AssetAttribution, ...] = ()
    gift_value_minor: int | None = None
    gift_annual_rate_basis_points: int | None = None
    gift_value_date: date | None = None
    new_asset: object | None = None
    disposition_dates: tuple[tuple[str, date], ...] = ()
    gift_value_reason: str = ""
    has_claim: bool | None = None


@dataclass(frozen=True)
class AssetEventAsset:
    account_id: str
    account_name: str
    effective_date: date
    carrying_minor: int
    cost_complete: bool
    entry_key: str | None


@dataclass(frozen=True)
class AssetReceiptCandidate:
    kind: str
    identity: str
    account_id: str
    account_name: str
    accounting_date: date
    amount_minor: int
    description: str
    entry_key: str | None = None
    source_row_id: str | None = None
    principal_minor: int | None = None
    interest_minor: int | None = None
    funding_entry_key: str | None = None


@dataclass(frozen=True)
class AssetEvent:
    event_id: int
    revision_id: int
    kind: str
    name: str
    event_date: date
    reason: str
    version: str
    status: str
    claim_status: str | None
    insurer: str
    claim_reference: str
    expected_compensation_minor: int | None
    assets: tuple[AssetEventAsset, ...]
    receipts: tuple[AssetReceiptCandidate, ...]
    attributions: tuple[AssetAttribution, ...]
    gift_value_revision_id: int | None = None
    gift_value_minor: int | None = None
    gift_value_date: date | None = None
    gift_annual_rate_basis_points: int | None = None
    entry_keys: tuple[str, ...] = ()
    gift_value_reason: str = ""
    has_claim: bool | None = None

    @property
    def proceeds_minor(self):
        return sum(item.amount_minor for item in self.receipts)

    @property
    def unassigned_minor(self):
        return self.proceeds_minor - sum(item.amount_minor for item in self.attributions)


@dataclass(frozen=True)
class AssetDispositionValue:
    account_id: str
    as_of: date
    value_revision_id: int | None
    value_date: date | None
    entered_minor: int | None
    annual_rate_basis_points: int | None
    estimated_minor: int | None
    qualification: str


@dataclass(frozen=True)
class AssetReceiptSearchScope:
    reference_date: date
    start: date
    end: date
    target_amount_minor: int | None = None
    account_ids: tuple[str, ...] = ()
    description: str = ""
    sort_order: str = "suggested"


@dataclass(frozen=True)
class AssetReceiptSearchRow:
    candidate: AssetReceiptCandidate
    can_link: bool
    availability: str
    owner_kind: str | None
    owner_event_id: str | None
    days_difference: int
    amount_gap_minor: int | None
    exact_amount: bool
    suggestion_score_numerator: int
    suggestion_score_denominator: int


@dataclass(frozen=True)
class AssetReceiptSearchResult:
    scope: AssetReceiptSearchScope
    rows: tuple[AssetReceiptSearchRow, ...]
    total_count: int
    page: int
    page_size: int
    complete: bool
    limit_note: str
    accounts: tuple


@dataclass(frozen=True)
class AssetEventsSnapshot:
    events: tuple[AssetEvent, ...]
    assets: tuple
    version: str


@dataclass(frozen=True)
class AssetEventEffect:
    action: str
    account_id: str | None
    accounting_date: date
    amount_minor: int | None
    description: str
    account_name: str | None = None


@dataclass(frozen=True)
class AssetEventPreview:
    request: AssetEventRequest
    basis: str
    request_digest: str
    effects: tuple[AssetEventEffect, ...]


@dataclass(frozen=True)
class AssetEventResult:
    event_id: int
    revision_id: int
    entry_keys: tuple[str, ...]
    already_saved: bool = False
    request_digest: str = ""


@dataclass(frozen=True)
class EstimatedNetWorthRow:
    account_id: str
    account_name: str
    kind: str
    amount_minor: int | None
    basis: str
    qualification: str


@dataclass(frozen=True)
class EstimatedNetWorthSnapshot:
    as_of: date
    rows: tuple[EstimatedNetWorthRow, ...]
    known_total_minor: int
    tangible_total_minor: int
    unknown_account_ids: tuple[str, ...]
    complete: bool
