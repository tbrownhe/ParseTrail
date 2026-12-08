"""Logical evidence DTOs; database-local integers never become portable IDs."""

from dataclasses import dataclass
from typing import Literal

from parsetrail.core.source_evidence import DateValue, MoneyValue, SourceLocation, TextValue


@dataclass(frozen=True)
class SourceFacts:
    source_sha256: str
    definition_sha256: str
    evidence_sha256: str
    schema_version: int
    kind: Literal["statement", "activity_export", "structured_export"]
    suffix: str
    parser_id: str
    definition_revision: str
    engine_version: str
    extractor_version: str
    currency: str | None
    capture_verified: bool | None
    independent_balance_verified: bool | None
    coverage_verified: bool | None
    start: DateValue
    end: DateValue
    extraction_id: int = 0
    canonical_version: str = ""
    structured_accounts: tuple = ()

    @property
    def activity_start(self):
        return self.start if self.kind in {"activity_export", "structured_export"} else None

    @property
    def activity_end(self):
        return self.end if self.kind in {"activity_export", "structured_export"} else None

    @property
    def extraction_sha256(self):
        return self.evidence_sha256


@dataclass(frozen=True)
class SourceSectionFacts:
    section_id: str
    source_sha256: str
    ordinal: int
    kind: Literal["statement_account", "activity_export"]
    source_identity: str | None
    source_identity_form: str | None
    balance_scope: str | None
    identity_locations: tuple
    opening: MoneyValue | None
    closing: MoneyValue | None
    extraction_id: int = 0
    extraction_sha256: str = ""
    logical_id: str = ""


@dataclass(frozen=True)
class SourceObservationFacts:
    row_id: str
    source_sha256: str
    section_id: str
    ordinal: int
    occurrence: int
    kind: Literal["observation"]
    source_account: str | None
    source_account_form: str | None
    row_role: str
    date_role: str
    currency: str | None
    date: DateValue
    transaction_date: DateValue | None
    posting_date_guess: DateValue | None
    description: TextValue
    amount: MoneyValue
    running_balance: MoneyValue | None
    components: tuple
    fragments: tuple
    extraction_id: int = 0
    extraction_sha256: str = ""
    logical_id: str = ""


@dataclass(frozen=True)
class SourceComponentFacts:
    component_id: str
    row_id: str
    ordinal: int
    kind: Literal["component"]
    role: str
    amount: MoneyValue


@dataclass(frozen=True)
class SourceFragmentFacts:
    fragment_id: str
    row_id: str
    ordinal: int
    kind: Literal["fragment"]
    channel: str
    location: SourceLocation
    raw_values: tuple[str, ...]


@dataclass(frozen=True)
class SourceQualificationFacts:
    qualification_id: str
    source_sha256: str
    kind: Literal["source_quality", "summary_shape"]
    ordinal: int
    code: str
    classification: str | None
    message: str | None
    occurrence_count: int | None
    locations: tuple[SourceLocation, ...]


@dataclass(frozen=True)
class SourceDispositionFacts:
    disposition_id: str
    source_sha256: str
    ordinal: int
    kind: Literal["disposition"]
    code: str
    location: SourceLocation
    raw_values: tuple[str, ...]
    supporting_locations: tuple[SourceLocation, ...]


@dataclass(frozen=True)
class SourceStructuredFacts:
    fact_id: str
    logical_id: str
    source_sha256: str
    extraction_id: int
    extraction_sha256: str
    ordinal: int
    occurrence: int
    fact_kind: str
    record_type: str
    source_account: str | None
    source_account_form: str | None
    currency: str | None
    primary_date: str | None
    primary_date_role: str | None
    amount_decimal: str | None
    amount_minor: int | None
    period_start: str | None
    period_end: str | None
    external_identity_key: str | None
    observation_row_id: str | None
    noncandidate_reason: str | None
    fields: tuple


@dataclass(frozen=True)
class SourceStructuredAccountClaim:
    """Located account compatibility claims, without managed identity authority."""

    source_sha256: str
    extraction_id: int
    source_identity: str | None
    source_identity_form: str | None
    fact_count: int
    currency: str | None
    product_type: str | None
    source_locations: tuple[SourceLocation, ...]
