"""Scoped structured investment presentation; no transaction or posting authority.

Only an explicit dated 401(k) portfolio TOTAL is an account-value observation.
Security transaction totals and units never become account-value movements.
"""

import json
from dataclasses import dataclass, replace
from datetime import date

from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.structured_values import exact_minor


@dataclass(frozen=True)
class StructuredAccountRecord:
    local_id: int
    reference: str
    source_sha256: str
    source_format: str
    account_id: str
    record_type: str
    fact_kind: str
    date: date | None
    description: str
    details: tuple[str, ...]
    portfolio_minor: int | None
    portfolio_date: date | None
    portfolio_node_reference: str | None
    effective: bool
    current: bool
    original_node_reference: str | None = None


FROM_SQL = (
    " FROM SourceStructuredFacts f JOIN SourceFactNodes n ON n.node_id=f.fact_id "
    "JOIN SourceExtractions x ON x.id=f.extraction_id JOIN Sources s ON s.id=x.source_id "
    "LEFT JOIN CurrentExtractions h ON h.extraction_id=x.id AND h.source_id=s.id "
    "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=f.source_account "
    "AND b.source_identity_form=f.source_account_form "
    "LEFT JOIN FileAccountAssertions ff ON ff.extraction_id=x.id "
    "LEFT JOIN Accounts a ON a.id=COALESCE(b.ledger_account_id,"
    "CASE WHEN f.source_account IS NULL THEN ff.ledger_account_id END) "
    "LEFT JOIN CurrentEvidenceAuthorityRows ea ON ea.fact_id=f.fact_id "
)
CURRENT_SQL = "h.extraction_id IS NOT NULL AND COALESCE(ea.role,'effective')='effective'"
SCOPED_SQL = (
    "a.key IN (SELECT value FROM json_each(?)) AND f.observation_row_id IS NULL "
    "AND a.kind='asset' AND a.product_type='investment' AND a.tracking_scope='account_total'"
    " AND s.suffix IN ('.ofx','.qfx')"
)


def activity_query():
    """Same 15 scalar columns as the existing paged Accounts activity union."""
    return (
        "SELECT 'structured:'||f.fact_id,CASE WHEN f.record_type='INV401KBAL' THEN "
        "(SELECT CASE WHEN COUNT(*)=1 THEN MAX(d.value_iso) END FROM SourceStructuredFields d "
        "WHERE d.fact_id=f.fact_id AND d.source_name='/DTASOF') ELSE f.primary_date END,"
        "CASE WHEN f.record_type='INV401KBAL' THEN 'portfolio_observation' ELSE 'investment_activity' END,"
        "f.record_type,NULL,'Evidence only; accounting unchanged',a.key,lower(hex(s.sha256)),"
        + REFERENCE_SQL
        + ",NULL,NULL,NULL,NULL,NULL,a.tracking_scope"
        + FROM_SQL
        + " WHERE "
        + SCOPED_SQL
        + " AND "
        + CURRENT_SQL
    )


_ACTIONS = {
    "BUYMF": "Mutual fund purchase",
    "BUYSTOCK": "Stock purchase",
    "BUYDEBT": "Bond purchase",
    "SELLMF": "Mutual fund sale",
    "SELLSTOCK": "Stock sale",
    "SELLDEBT": "Bond sale",
    "REINVEST": "Dividend / income reinvestment",
    "INVEXPENSE": "Investment expense",
    "INCOME": "Investment income",
    "INV401KBAL": "Observed portfolio total",
    "INVBAL": "Investment balance components",
    "TRANSFER": "Security transfer",
}


def _one(fields, name, kind):
    found = [field for field in fields if field[0] == name]
    return found[0] if len(found) == 1 and found[0][1] == kind else None


def _original_field(fields, record_type):
    """Inspect a unique record-local field, never shared account metadata."""
    for name in ("TOTAL", "TFERACTION", "UNITS", "DTTRADE"):
        matches = [
            field
            for field in fields
            if field[0].startswith("/" + record_type + "/") and field[0].rsplit("/", 1)[-1] == name
        ]
        if len(matches) == 1 and matches[0][6]:
            return matches[0][7]
    return None


def _build(row, fields):
    (
        local,
        reference,
        source,
        suffix,
        owner,
        kind,
        record_type,
        primary,
        currency,
        account_kind,
        product,
        scope,
        effective,
        current,
    ) = row
    labels = []
    for name, label in (
        ("TOTAL", "Source total"),
        ("UNITS", "Units"),
        ("UNITPRICE", "Unit price"),
        ("DTTRADE", "Trade date"),
        ("DTSETTLE", "Settlement date"),
        ("TFERACTION", "Transfer direction"),
        ("INV401KSOURCE", "Contribution source"),
        ("INCOMETYPE", "Income type"),
        ("UNIQUEID", "Security identifier"),
    ):
        matching = [field for field in fields if field[0].rsplit("/", 1)[-1] == name]
        labels.extend(label + ": " + (field[3] or field[2] or field[4] or field[5]) for field in matching)
    total = _one(fields, "/INV401KBAL/TOTAL", "decimal")
    as_of = _one(fields, "/DTASOF", "date")
    investment = _one(fields, "/INVACCTFROM/ACCTID", "text")
    minor = exact_minor(total[2]) if total is not None and total[6] else None
    portfolio_date = date.fromisoformat(as_of[3]) if as_of is not None and as_of[6] else None
    portfolio = (
        kind == "control_balance"
        and record_type == "INV401KBAL"
        and currency == "USD"
        and account_kind == "asset"
        and product == "investment"
        and scope == "account_total"
        and total is not None
        and as_of is not None
        and minor is not None
        and portfolio_date is not None
        and investment is not None
        and investment[6]
        and bool(investment[4].strip())
        and not any(
            f[0].rsplit("/", 1)[-1]
            in {
                "CORRECTFITID",
                "CORRECTACTION",
                "REVERSALFITID",
                "CURSYM",
                "CURRATE",
            }
            for f in fields
        )
    )
    # There is no implicit currency conversion or rounding into chartable cents.
    if not portfolio:
        minor, portfolio_date = None, None
    description = _ACTIONS.get(record_type, record_type.replace("_", " ").capitalize())
    transfer = next((f[4] for f in fields if f[0].endswith("/TFERACTION")), None)
    if record_type == "TRANSFER" and transfer in {"IN", "OUT"}:
        description = "Security transfer " + transfer.lower()
    security = next((f[4] for f in fields if f[0].endswith("/UNIQUEID")), None)
    if security:
        description += " · " + security
    if record_type == "INV401KBAL" and not portfolio:
        description = "401(k) balance record; portfolio total unavailable"
    if currency:
        labels.append("Source currency: " + currency)
    if portfolio:
        labels.append("Portfolio value observed as of " + portfolio_date.isoformat() + "; no journal posted")
    else:
        labels.append(
            "Source evidence only; amounts and units are not posted cash. No account-balance movement applied."
        )
    return StructuredAccountRecord(
        local,
        reference,
        source,
        suffix[1:].upper(),
        owner,
        record_type,
        kind,
        portfolio_date if portfolio else date.fromisoformat(primary) if primary else None,
        description,
        tuple(labels),
        minor,
        portfolio_date,
        total[7] if portfolio else None,
        bool(effective),
        bool(current),
        _original_field(fields, record_type),
    )


def records(store, scope):
    """One scoped scalar/field query, shared within an owned verified revision."""
    # Every account-workspace entry already resolves this owned revision's
    # account index. Ordinary bank/loan journeys must not query investment facts.
    accounts = store._financial_account_index()
    if not any(
        account is not None
        and (account.kind, account.product_type, account.tracking_scope) == ("asset", "investment", "account_total")
        for account in (accounts.get(key) for key in json.loads(scope))
    ):
        return ()

    def read():
        rows, fields = {}, {}
        query = (
            "SELECT f.fact_id," + REFERENCE_SQL + ",lower(hex(s.sha256)),s.suffix,a.key,f.fact_kind,"
            "f.record_type,f.primary_date,f.currency,a.kind,a.product_type,a.tracking_scope,"
            "COALESCE(ea.role,'effective')='effective',h.extraction_id IS NOT NULL,"
            "sf.source_name,sf.value_kind,sf.value_decimal,sf.value_iso,sf.value_text,sf.raw,"
            "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=sf.field_id),"
            "'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(fn.logical_id))"
            + FROM_SQL
            + "LEFT JOIN SourceStructuredFields sf ON sf.fact_id=f.fact_id AND (sf.role IN "
            "('amount','units','unit_price','trade_date','settlement_date','as_of_date','security_id') "
            "OR sf.source_name LIKE '%/TFERACTION' OR sf.source_name LIKE '%/INV401KSOURCE' "
            "OR sf.source_name LIKE '%/INCOMETYPE' OR sf.source_name IN ('/INV401KBAL/TOTAL','/DTASOF','/INVACCTFROM/ACCTID') "
            "OR sf.source_name LIKE '%/TOTAL' OR sf.source_name LIKE '%/UNITS' OR sf.source_name LIKE '%/DTTRADE' "
            "OR sf.source_name LIKE '%/CURSYM' OR sf.source_name LIKE '%/CURRATE' "
            "OR sf.role IN ('corrected_transaction_id','correction_action','reversal_transaction_id')) "
            "LEFT JOIN SourceFactNodes fn ON fn.node_id=sf.field_id WHERE "
            + SCOPED_SQL
            + " AND "
            + CURRENT_SQL
            + " ORDER BY f.fact_id,sf.ordinal"
        )
        for row in store.connection.execute(query, (scope,)):
            rows[row[0]] = row[:14]
            if row[14] is not None:
                fields.setdefault(row[0], []).append(row[14:])
        return tuple(_build(row, fields.get(local, ())) for local, row in rows.items())

    return store._read_snapshot_cached("account_structured:" + scope, read)


def observed_points(store, account, scope):
    from parsetrail.core.account_workspace import AccountWorkspacePoint, AccountWorkspaceReference

    return tuple(
        AccountWorkspacePoint(
            "structured-value:" + record.reference,
            record.portfolio_date,
            record.portfolio_minor,
            "source_observed",
            record.source_format + " observed portfolio TOTAL at its stated as-of date",
            tracking_scope=account.tracking_scope,
            references=(
                AccountWorkspaceReference(
                    "original",
                    account.id,
                    record.source_sha256,
                    structured_node_reference=record.portfolio_node_reference,
                ),
            ),
        )
        for record in records(store, scope)
        if record.portfolio_minor is not None
    )


def historical_zeros(store, local_ids):
    """Validate immutable proof facts separately from current use and binding."""
    query = (
        "SELECT f.fact_id," + REFERENCE_SQL + ",lower(hex(s.sha256)),s.suffix,a.key,f.fact_kind,"
        "f.record_type,f.primary_date,f.currency,a.kind,a.product_type,a.tracking_scope,"
        "COALESCE(ea.role,'effective')='effective',h.extraction_id IS NOT NULL,"
        "sf.source_name,sf.value_kind,sf.value_decimal,sf.value_iso,sf.value_text,sf.raw,"
        "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=sf.field_id),"
        "'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(fn.logical_id))"
        + FROM_SQL
        + "LEFT JOIN SourceStructuredFields sf ON sf.fact_id=f.fact_id "
        "LEFT JOIN SourceFactNodes fn ON fn.node_id=sf.field_id "
        "WHERE f.fact_id IN (SELECT value FROM json_each(?)) ORDER BY f.fact_id,sf.ordinal"
    )
    rows, fields = {}, {}
    for row in store.connection.execute(query, (json.dumps(local_ids),)):
        rows[row[0]] = row[:14]
        fields.setdefault(row[0], []).append(row[14:])
    result = {}
    for local, row in rows.items():
        # Historical proof admission records account_total investment use. Later
        # product/scope/binding changes invalidate current use, not original facts.
        compatible = row[9:12] == ("asset", "investment", "account_total")
        historical = (*row[:9], "asset", "investment", "account_total", *row[12:])
        result[local] = replace(_build(historical, fields[local]), current=bool(row[13] and compatible))
    return result
