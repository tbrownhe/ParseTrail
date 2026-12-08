"""Strict 2.0 parser output, before any profile or ledger write.

Source evidence contains no account mapping, category, verification or posting.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SHA256 = r"^[0-9a-f]{64}$"
IDENTIFIER = r"^[a-z][a-z0-9_.-]{0,79}$"
MAX_MINOR = 9_000_000_000_000_000


class EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class PdfLine(EvidenceModel):
    kind: Literal["pdf_line"]
    page: int = Field(ge=1, le=100)
    line: int = Field(ge=1, le=20_000)
    end_line: int | None = Field(default=None, ge=1, le=20_000)

    @model_validator(mode="after")
    def ordered(self) -> PdfLine:
        if self.end_line is not None and self.end_line < self.line:
            raise ValueError("invalid PDF line span")
        return self


class PdfTableRow(EvidenceModel):
    kind: Literal["pdf_table_row"]
    page: int = Field(ge=1, le=100)
    row: int = Field(ge=1, le=20_000)
    region: tuple[float, float, float, float] | None = None

    @model_validator(mode="after")
    def valid_region(self) -> PdfTableRow:
        if self.region is not None:
            import math

            x0, y0, x1, y1 = self.region
            if not all(math.isfinite(value) for value in self.region) or not (0 <= x0 < x1 and 0 <= y0 < y1):
                raise ValueError("invalid PDF region")
        return self


class PdfChars(EvidenceModel):
    kind: Literal["pdf_chars"]
    page: int = Field(ge=1, le=100)
    start: int = Field(ge=0, le=200_000)
    end: int = Field(ge=1, le=200_000)

    @model_validator(mode="after")
    def ordered(self) -> PdfChars:
        if self.end <= self.start:
            raise ValueError("invalid PDF character span")
        return self


class PdfAnnotation(EvidenceModel):
    kind: Literal["pdf_annotation"]
    page: int = Field(ge=1, le=100)
    ordinal: int = Field(ge=1, le=1000)


class PdfRegion(EvidenceModel):
    """A decoded visual region in PDF points; not an observed text line."""

    kind: Literal["pdf_region"]
    page: int = Field(ge=1, le=100)
    region: tuple[float, float, float, float]

    @model_validator(mode="after")
    def valid_region(self) -> PdfRegion:
        import math

        x0, y0, x1, y1 = self.region
        if not all(math.isfinite(value) for value in self.region) or not (
            0 <= x0 < x1 <= 20_000 and 0 <= y0 < y1 <= 20_000
        ):
            raise ValueError("invalid PDF region")
        return self


class PdfImage(EvidenceModel):
    """Located image identity under an explicit decoder fingerprint recipe."""

    kind: Literal["pdf_image"]
    page: int = Field(ge=1, le=100)
    ordinal: int = Field(ge=1, le=1000)
    region: tuple[float, float, float, float]
    sha256: str = Field(pattern=SHA256)
    fingerprint_version: str = Field(pattern=IDENTIFIER)

    @model_validator(mode="after")
    def valid_region(self) -> PdfImage:
        PdfRegion(kind="pdf_region", page=self.page, region=self.region)
        return self


class CsvCell(EvidenceModel):
    kind: Literal["csv_cell"]
    row: int = Field(ge=1, le=100_000)
    column: int = Field(ge=1, le=64)


class CsvRow(EvidenceModel):
    kind: Literal["csv_row"]
    row: int = Field(ge=1, le=100_000)


class XlsxCell(EvidenceModel):
    kind: Literal["xlsx_cell"]
    sheet: str = Field(min_length=1, max_length=100)
    row: int = Field(ge=1, le=100_000)
    column: int = Field(ge=1, le=64)


class XlsxRow(EvidenceModel):
    kind: Literal["xlsx_row"]
    sheet: str = Field(min_length=1, max_length=100)
    row: int = Field(ge=1, le=100_000)


class StructuredSpan(EvidenceModel):
    """Exact half-open byte span in the immutable original; ordinal is a record."""

    kind: Literal["structured_span"]
    start: int = Field(ge=0, le=16 * 1024 * 1024)
    end: int = Field(gt=0, le=16 * 1024 * 1024)
    ordinal: int = Field(ge=1, le=100_000)

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("invalid structured byte span")
        return self


SourceLocation = Annotated[
    PdfLine
    | PdfTableRow
    | PdfChars
    | PdfAnnotation
    | PdfRegion
    | PdfImage
    | CsvCell
    | CsvRow
    | XlsxCell
    | XlsxRow
    | StructuredSpan,
    Field(discriminator="kind"),
]


class MoneyValue(EvidenceModel):
    raw: str | None = Field(max_length=4096)
    minor: int | None
    provenance: Literal["observed", "derived", "unknown"]
    locations: tuple[SourceLocation, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def consistent(self) -> MoneyValue:
        if self.minor is not None and abs(self.minor) > MAX_MINOR:
            raise ValueError("money range")
        if self.provenance == "observed" and (self.raw is None or self.minor is None or not self.locations):
            raise ValueError("observed money needs source and exact value")
        if self.provenance == "derived" and (self.raw is not None or self.minor is None or not self.locations):
            raise ValueError("derived money needs inputs, not a printed value")
        if self.provenance == "unknown" and self.minor is not None:
            raise ValueError("unknown money cannot have a value")
        return self


class DateValue(EvidenceModel):
    """Observed is printed, derived follows source facts, assumed estimates an unprinted date."""

    raw: str | None = Field(max_length=80)
    iso: str | None = Field(max_length=10)
    provenance: Literal["observed", "derived", "assumed", "unknown"]
    locations: tuple[SourceLocation, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def consistent(self) -> DateValue:
        if self.iso is not None:
            try:
                if date.fromisoformat(self.iso).isoformat() != self.iso:
                    raise ValueError
            except ValueError:
                raise ValueError("invalid evidence date") from None
        if self.provenance == "observed" and (self.raw is None or self.iso is None or not self.locations):
            raise ValueError("observed date needs source and value")
        if self.provenance in {"derived", "assumed"} and (
            self.raw is not None or self.iso is None or not self.locations
        ):
            raise ValueError("inferred date needs inputs")
        if self.provenance == "unknown" and self.iso is not None:
            raise ValueError("unknown date cannot have a value")
        return self


class TextValue(EvidenceModel):
    raw: str | None = Field(max_length=4096)
    text: str | None = Field(max_length=4096)
    provenance: Literal["observed", "derived", "unknown"]
    locations: tuple[SourceLocation, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def consistent(self) -> TextValue:
        if self.provenance == "observed" and (self.raw is None or self.text is None or not self.locations):
            raise ValueError("observed text needs source and value")
        if self.provenance == "derived" and (self.raw is not None or self.text is None or not self.locations):
            raise ValueError("derived text needs inputs")
        if self.provenance == "unknown" and self.text is not None:
            raise ValueError("unknown text cannot have a value")
        return self


class SourceFragment(EvidenceModel):
    channel: str = Field(pattern=IDENTIFIER)
    location: SourceLocation
    raw_values: tuple[str, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def bounded(self) -> SourceFragment:
        if any(len(value) > 4096 for value in self.raw_values):
            raise ValueError("raw source field limit")
        return self


class SourceDisposition(EvidenceModel):
    code: str = Field(pattern=IDENTIFIER)
    location: SourceLocation
    raw_values: tuple[str, ...] = Field(default=(), max_length=16)
    supporting_locations: tuple[SourceLocation, ...] = Field(
        default=(), max_length=16, exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def bounded(self) -> SourceDisposition:
        if any(len(value) > 4096 for value in self.raw_values):
            raise ValueError("raw source field limit")
        return self


class ComponentEvidence(EvidenceModel):
    role: Literal["principal", "interest", "fee"]
    amount: MoneyValue


class ObservationEvidence(EvidenceModel):
    row_id: str = Field(pattern=SHA256)
    occurrence: int = Field(ge=0, le=100_000)
    row_role: Literal["activity", "period_summary", "header_charge"]
    source_account: str | None = Field(min_length=1, max_length=4096)
    source_account_form: Literal["full", "last_four", "opaque"] | None
    date_role: Literal["posting_date", "activity_date", "statement_period_end"]
    date: DateValue
    transaction_date: DateValue | None = None
    posting_date_guess: DateValue | None = None
    description: TextValue
    amount: MoneyValue
    running_balance: MoneyValue | None = None
    components: tuple[ComponentEvidence, ...] = Field(max_length=3)
    fragments: tuple[SourceFragment, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def consistent(self) -> ObservationEvidence:
        if (self.row_role in {"period_summary", "header_charge"}) != (self.date_role == "statement_period_end"):
            raise ValueError("period-end row date role")
        if self.posting_date_guess is not None and (
            self.date_role != "activity_date" or self.posting_date_guess.provenance != "assumed"
        ):
            raise ValueError("posting guess requires an activity date and assumed provenance")
        if (self.source_account is None) != (self.source_account_form is None):
            raise ValueError("source account identity pair")
        if self.source_account_form == "last_four" and (
            len(self.source_account) != 4 or not self.source_account.isdigit()
        ):
            raise ValueError("invalid abbreviated account identifier")
        if self.amount.minor is None or self.date.iso is None:
            raise ValueError("observation needs a date and amount")
        roles = [item.role for item in self.components]
        if len(set(roles)) != len(roles):
            raise ValueError("duplicate component role")
        if self.components and any(item.amount.minor is None for item in self.components):
            raise ValueError("component amount unknown")
        if self.components and sum(item.amount.minor for item in self.components) != self.amount.minor:
            raise ValueError("component equation")
        return self


class StatementAccount(EvidenceModel):
    source_identity: str = Field(min_length=1, max_length=4096)
    source_identity_form: Literal["full", "last_four", "opaque"]
    balance_scope: Literal["account_total", "cash_component", "principal_component"]
    identity_locations: tuple[SourceLocation, ...] = Field(min_length=1, max_length=16)
    opening: MoneyValue | None
    closing: MoneyValue | None
    rows: tuple[ObservationEvidence, ...] = Field(max_length=100_000)

    @model_validator(mode="after")
    def rows_belong_to_account(self) -> StatementAccount:
        if any(
            row.source_account != self.source_identity or row.source_account_form != self.source_identity_form
            for row in self.rows
        ):
            raise ValueError("statement row account")
        if self.source_identity_form == "last_four" and (
            len(self.source_identity) != 4 or not self.source_identity.isdigit()
        ):
            raise ValueError("invalid abbreviated account identifier")
        return self


class StatementPayload(EvidenceModel):
    kind: Literal["statement"]
    start: DateValue
    end: DateValue
    accounts: tuple[StatementAccount, ...] = Field(min_length=1, max_length=100)
    dispositions: tuple[SourceDisposition, ...] = Field(max_length=100_000)
    capture_verified: bool
    independent_balance_verified: bool

    @model_validator(mode="after")
    def consistent(self) -> StatementPayload:
        if self.end.iso is None or (self.start.iso is not None and self.start.iso >= self.end.iso):
            raise ValueError("statement period")
        if len({account.source_identity for account in self.accounts}) != len(self.accounts):
            raise ValueError("duplicate source account")
        if any(
            row.date_role != "activity_date"
            and ((self.start.iso is not None and row.date.iso < self.start.iso) or row.date.iso > self.end.iso)
            for account in self.accounts
            for row in account.rows
        ):
            raise ValueError("statement row date outside period")
        if self.independent_balance_verified:
            for account in self.accounts:
                if account.balance_scope == "principal_component":
                    if any(
                        not row.components
                        or any(component.amount.provenance != "observed" for component in row.components)
                        for row in account.rows
                    ):
                        raise ValueError("independent principal balance needs printed components")
                    balance_change = sum(
                        component.amount.minor
                        for row in account.rows
                        for component in row.components
                        if component.role == "principal"
                    )
                else:
                    balance_change = sum(row.amount.minor for row in account.rows)
                if (
                    account.opening is None
                    or account.closing is None
                    or account.opening.provenance != "observed"
                    or account.closing.provenance != "observed"
                    or any(row.amount.provenance != "observed" for row in account.rows)
                    or account.opening.minor + balance_change != account.closing.minor
                ):
                    raise ValueError("independent statement balance equation")
        return self


class ActivityExportPayload(EvidenceModel):
    kind: Literal["activity_export"]
    activity_start: DateValue
    activity_end: DateValue
    rows: tuple[ObservationEvidence, ...] = Field(max_length=100_000)
    dispositions: tuple[SourceDisposition, ...] = Field(max_length=100_000)
    coverage_verified: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self) -> ActivityExportPayload:
        if (
            self.activity_start.iso is None
            or self.activity_end.iso is None
            or self.activity_start.iso > self.activity_end.iso
            or any(row.date.iso < self.activity_start.iso or row.date.iso > self.activity_end.iso for row in self.rows)
        ):
            raise ValueError("activity span")
        return self


class StructuredFieldEvidence(EvidenceModel):
    role: str = Field(pattern=IDENTIFIER)
    source_name: str = Field(min_length=1, max_length=1024)
    value_kind: Literal["text", "decimal", "date"]
    raw: str = Field(max_length=4096)
    text: str | None = Field(default=None, max_length=4096)
    decimal: str | None = Field(default=None, max_length=80)
    iso: str | None = Field(default=None, max_length=10)
    locations: tuple[SourceLocation, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def typed_value(self):
        import re

        values = {"text": self.text, "decimal": self.decimal, "date": self.iso}
        if values[self.value_kind] is None or any(v is not None for k, v in values.items() if k != self.value_kind):
            raise ValueError("structured field type")
        if self.decimal is not None and re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", self.decimal) is None:
            raise ValueError("structured decimal")
        if self.iso is not None and date.fromisoformat(self.iso).isoformat() != self.iso:
            raise ValueError("structured date")
        return self


class StructuredFactEvidence(EvidenceModel):
    fact_id: str = Field(pattern=SHA256)
    occurrence: int = Field(ge=0, le=100_000)
    fact_kind: Literal[
        "monetary_activity",
        "security_activity",
        "position",
        "control_balance",
        "account_value_movement",
        "security_metadata",
        "unsupported",
    ]
    record_type: str = Field(min_length=1, max_length=80)
    source_account: str | None = Field(default=None, min_length=1, max_length=4096)
    source_account_form: Literal["full", "last_four", "opaque"] | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    fields: tuple[StructuredFieldEvidence, ...] = Field(min_length=1, max_length=256)
    observation_row_id: str | None = Field(default=None, pattern=SHA256)
    noncandidate_reason: str | None = Field(default=None, pattern=IDENTIFIER)

    @model_validator(mode="after")
    def account_pair(self):
        if (self.source_account is None) != (self.source_account_form is None):
            raise ValueError("structured account identity pair")
        if self.observation_row_id is not None and (
            self.fact_kind != "monetary_activity"
            or self.currency != "USD"
            or self.noncandidate_reason != "projected_cash_observation"
        ):
            raise ValueError("structured cash projection")
        return self


class StructuredExportPayload(EvidenceModel):
    kind: Literal["structured_export"]
    activity_start: DateValue
    activity_end: DateValue
    rows: tuple[ObservationEvidence, ...] = Field(max_length=100_000)
    facts: tuple[StructuredFactEvidence, ...] = Field(max_length=100_000)
    dispositions: tuple[SourceDisposition, ...] = Field(max_length=100_000)
    coverage_verified: Literal[False] = False

    @model_validator(mode="after")
    def links(self):
        identifiers = [fact.fact_id for fact in self.facts]
        projected = [fact.observation_row_id for fact in self.facts if fact.observation_row_id is not None]
        if len(set(identifiers)) != len(identifiers) or len(set(projected)) != len(projected):
            raise ValueError("duplicate structured identity")
        if set(projected) != {row.row_id for row in self.rows}:
            raise ValueError("structured cash link inventory")
        return self


SourcePayload = Annotated[
    StatementPayload | ActivityExportPayload | StructuredExportPayload, Field(discriminator="kind")
]


class SourceEvidence(EvidenceModel):
    schema_version: Literal[3, 4]
    source_sha256: str = Field(pattern=SHA256)
    definition_sha256: str = Field(pattern=SHA256)
    parser_id: str = Field(pattern=IDENTIFIER)
    definition_revision: str = Field(min_length=1, max_length=80)
    engine_version: str = Field(min_length=1, max_length=80)
    extractor_version: str = Field(min_length=1, max_length=80)
    payload: SourcePayload

    @model_validator(mode="after")
    def unique_rows(self) -> SourceEvidence:
        if (self.schema_version == 4) != isinstance(self.payload, StructuredExportPayload):
            raise ValueError("evidence schema payload")
        if isinstance(self.payload, StatementPayload):
            rows = (row for account in self.payload.accounts for row in account.rows)
        else:
            rows = iter(self.payload.rows)
        identifiers = [row.row_id for row in rows]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("duplicate source row identity")
        return self
