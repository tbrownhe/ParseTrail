"""Scalar admitted report facts, deliberately separate from printed evidence.

Reports need dates, signed amounts and principal component roles. They do not
need every printed fragment/location. Full selected-source/history inspection
and independent admission continue to use source_facts' complete readers.
"""

from dataclasses import dataclass
from datetime import date

from parsetrail.core.source_evidence import MAX_MINOR


@dataclass(frozen=True, slots=True)
class ReportDate:
    raw: str | None
    iso: str | None
    provenance: str

    def __post_init__(self):
        if self.raw is not None and (type(self.raw) is not str or len(self.raw) > 80):
            raise ValueError("financial_report_date_invalid")
        if self.iso is not None and (type(self.iso) is not str or date.fromisoformat(self.iso).isoformat() != self.iso):
            raise ValueError("financial_report_date_invalid")
        if self.provenance == "observed":
            valid = self.raw is not None and self.iso is not None
        elif self.provenance in {"derived", "assumed"}:
            valid = self.raw is None and self.iso is not None
        else:
            valid = self.provenance == "unknown" and self.iso is None
        if not valid:
            raise ValueError("financial_report_date_invalid")


@dataclass(frozen=True, slots=True)
class ReportMoney:
    raw: str | None
    minor: int | None
    provenance: str

    def __post_init__(self):
        if self.raw is not None and (type(self.raw) is not str or len(self.raw) > 4096):
            raise ValueError("financial_report_money_invalid")
        if self.minor is not None and (type(self.minor) is not int or abs(self.minor) > MAX_MINOR):
            raise ValueError("financial_report_money_invalid")
        if self.provenance == "observed":
            valid = self.raw is not None and self.minor is not None
        elif self.provenance == "derived":
            valid = self.raw is None and self.minor is not None
        else:
            valid = self.provenance == "unknown" and self.minor is None
        if not valid:
            raise ValueError("financial_report_money_invalid")


@dataclass(frozen=True, slots=True)
class ReportComponent:
    role: str
    amount: ReportMoney

    def __post_init__(self):
        if self.role not in {"principal", "interest", "fee"}:
            raise ValueError("financial_report_component_role_invalid")


@dataclass(frozen=True, slots=True)
class ReportObservation:
    row_id: str
    source_sha256: str
    section_id: str
    row_role: str
    date_role: str
    date: ReportDate
    transaction_date: ReportDate | None
    posting_date_guess: ReportDate | None
    amount: ReportMoney
    components: tuple[ReportComponent, ...]

    def __post_init__(self):
        if self.row_role not in {"activity", "period_summary", "header_charge"} or self.date_role not in {
            "posting_date",
            "activity_date",
            "statement_period_end",
        }:
            raise ValueError("financial_report_observation_role_invalid")
        if (self.row_role in {"period_summary", "header_charge"}) != (self.date_role == "statement_period_end"):
            raise ValueError("financial_report_observation_role_invalid")
        if self.posting_date_guess is not None and (
            self.date_role != "activity_date" or self.posting_date_guess.provenance != "assumed"
        ):
            raise ValueError("financial_report_posting_guess_invalid")
        if len(self.components) > 3:
            raise ValueError("financial_report_components_invalid")


def read_report_observations(connection, *, excluded_row_ids=(), unknown_row_ids=()):
    """Two explicit SQL projections; no fragment/location or retained blob read."""
    if not connection.in_transaction:
        raise ValueError("financial_report_requires_snapshot")
    import json

    components = {}
    unknown_row_ids = frozenset(unknown_row_ids)
    for row_id, role, raw, minor, provenance in connection.execute(
        "SELECT c.row_id,c.role,c.amount_raw,c.amount_minor,c.amount_provenance "
        "FROM SourceObservationComponents c JOIN CurrentExtractions h ON h.extraction_id=c.extraction_id "
        "ORDER BY c.row_id,c.ordinal"
    ):
        components.setdefault(row_id, []).append(ReportComponent(role, ReportMoney(raw, minor, provenance)))
    result = {}
    for row in connection.execute(
        "SELECT 'source:v1:'||lower(hex(b.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)),"
        "lower(hex(b.sha256)),"
        "'source:v1:'||lower(hex(b.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(z.logical_id)),"
        "o.row_role,o.date_role,"
        "o.date_raw,o.observed_date,o.date_provenance,"
        "o.transaction_date_present,o.transaction_date_raw,o.transaction_date_iso,o.transaction_date_provenance,"
        "o.posting_date_guess_present,o.posting_date_guess_raw,o.posting_date_guess_iso,o.posting_date_guess_provenance,"
        "o.amount_raw,o.amount_minor,o.amount_provenance,o.row_id "
        "FROM SourceObservations o JOIN SourceSections s ON s.section_id=o.section_id "
        "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceFactNodes z ON z.node_id=s.section_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources b ON b.id=x.source_id "
        "JOIN CurrentExtractions h ON h.extraction_id=x.id AND h.source_id=x.source_id "
        "WHERE o.row_id NOT IN (SELECT value FROM json_each(?)) "
        "ORDER BY b.sha256,s.ordinal,o.ordinal",
        (json.dumps(tuple(excluded_row_ids)),),
    ):
        row_id, source, section, role, date_role, *values, storage_row_id = row
        (
            day_raw,
            day,
            day_provenance,
            actual_present,
            actual_raw,
            actual,
            actual_provenance,
            guess_present,
            guess_raw,
            guess,
            guess_provenance,
            amount_raw,
            amount,
            amount_provenance,
        ) = values
        if actual_present not in {0, 1} or guess_present not in {0, 1}:
            raise ValueError("financial_report_optional_date_invalid")
        observation = ReportObservation(
            row_id,
            source,
            section,
            role,
            date_role,
            ReportDate(day_raw, day, day_provenance),
            ReportDate(actual_raw, actual, actual_provenance) if actual_present else None,
            ReportDate(guess_raw, guess, guess_provenance) if guess_present else None,
            ReportMoney(None, None, "unknown")
            if storage_row_id in unknown_row_ids
            else ReportMoney(amount_raw, amount, amount_provenance),
            tuple(components.get(storage_row_id, ())),
        )
        result.setdefault(source, []).append(observation)
    return {source: tuple(rows) for source, rows in result.items()}
