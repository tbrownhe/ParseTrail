"""Finite local OFX/QFX and retirement CSV adapters. Evidence never posts."""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from parsetrail.core import source_evidence as m
from parsetrail.core.ofx_records import leaves, parse_ofx
from parsetrail.core.structured_text import decode_original_text
from parsetrail.core.structured_values import exact_decimal, exact_minor, source_date, unique_field

ENGINE_VERSION = "structured-facts-v1"
OPERATIONS = {"ofx_statement_file_v1", "vanguard_activity_csv_v1", "fidelity_activity_csv_v1"}
VANGUARD_POSITIONS = ("Plan Number", "Plan Name", "Fund Name", "Shares", "Price", "Total Value", "")
VANGUARD_ACTIVITY = (
    "Account Number",
    "Trade Date",
    "Run Date",
    "Transaction Activity",
    "Transaction Description",
    "Investment Name",
    "Share Price",
    "Transaction Shares",
    "Dollar Amount",
    "",
)
FIDELITY_ACTIVITY = (
    "Date",
    "Plan name",
    "Plan number",
    "Transaction type",
    "Transaction description",
    "Investment",
    "Source",
    "Contributed by",
    "Shares/units",
    "Amount",
)


class StructuredDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal[1]
    parser_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,79}$")
    revision: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,79}$")
    suffix: Literal[".ofx", ".qfx", ".csv"]
    operation: Literal["ofx_statement_file_v1", "vanguard_activity_csv_v1", "fidelity_activity_csv_v1"]

    @model_validator(mode="after")
    def source_kind(self):
        if (self.operation == "ofx_statement_file_v1") != (self.suffix in {".ofx", ".qfx"}):
            raise ValueError("structured_definition_suffix")
        return self


def load_definition(content):
    if type(content) is not bytes or not 0 < len(content) <= 65536:
        raise ValueError("definition_size")
    return StructuredDefinition.model_validate_json(content), hashlib.sha256(content).hexdigest()


_NUMERIC_ROLES = {
    "TRNAMT": "amount",
    "TOTAL": "amount",
    "BALAMT": "amount",
    "CASHBAL": "amount",
    "MKTVAL": "amount",
    "UNITS": "units",
    "UNITPRICE": "unit_price",
    "COMMISSION": "commission",
    "FEES": "fee",
    "LOAD": "load",
    "TAXES": "tax",
    "PRETAX": "pretax_balance",
    "AFTERTAX": "aftertax_balance",
    "MATCH": "employer_match_balance",
    "PROFITSHARING": "profit_sharing_balance",
    "ROLLOVER": "rollover_balance",
    "OTHERVEST": "other_vested_balance",
    "OTHERNONVEST": "other_nonvested_balance",
    "CURRATE": "currency_rate",
}
_DATE_ROLES = {
    "DTPOSTED": "posting_date",
    "DTUSER": "activity_date",
    "DTTRADE": "trade_date",
    "DTSETTLE": "settlement_date",
    "DTASOF": "as_of_date",
    "DTPRICEASOF": "as_of_date",
    "DTSTART": "period_start",
    "DTEND": "period_end",
}
_TEXT_ROLES = {
    "ACCTID": "account_id",
    "ACCTTYPE": "account_type",
    "BROKERID": "broker_id",
    "BANKID": "bank_id",
    "BRANCHID": "branch_id",
    "FID": "institution_id",
    "ORG": "institution_name",
    "FITID": "transaction_id",
    "CORRECTFITID": "corrected_transaction_id",
    "CORRECTACTION": "correction_action",
    "REVERSALFITID": "reversal_transaction_id",
    "CURDEF": "currency",
    "CURSYM": "transaction_currency",
    "UNIQUEID": "security_id",
    "UNIQUEIDTYPE": "security_id_type",
    "SECNAME": "security_name",
    "TICKER": "symbol",
    "NAME": "description",
    "MEMO": "description",
    "TRNTYPE": "transaction_type",
    "SUBACCTFUND": "fund_subaccount",
    "SUBACCTSEC": "security_subaccount",
}
_SECRET = {
    "USERID",
    "USERPASS",
    "USERKEY",
    "SESSCOOKIE",
    "ACCESSKEY",
    "AUTHTOKEN",
    "MFAPHRASEID",
    "MFAPHRASEA",
    "INTU.USERID",
    "TOKEN",
    "PASSWORD",
    "COOKIE",
}
_SECURITY_ACTIVITY = {
    "BUYDEBT",
    "BUYMF",
    "BUYOPT",
    "BUYOTHER",
    "BUYSTOCK",
    "SELLDEBT",
    "SELLMF",
    "SELLOPT",
    "SELLOTHER",
    "SELLSTOCK",
    "CLOSUREOPT",
    "INCOME",
    "INVEXPENSE",
    "JRNLFUND",
    "JRNLSEC",
    "MARGININTEREST",
    "REINVEST",
    "RETOFCAP",
    "SPLIT",
    "TRANSFER",
}


def _field(role, name, raw, location, *, kind="text", ofx=False, csv_style=False, padded=True):
    values = {"text": None, "decimal": None, "iso": None}
    try:
        value = (
            exact_decimal(raw, csv_style=csv_style)
            if kind == "decimal"
            else source_date(raw, ofx=ofx, padded=padded)
            if kind == "date"
            else raw
        )
    except ValueError:
        kind, value, role = "text", raw, "invalid_" + role
    values[{"text": "text", "decimal": "decimal", "date": "iso"}[kind]] = value
    return m.StructuredFieldEvidence(
        role=role, source_name=name, value_kind=kind, raw=raw, locations=(location,), **values
    )


def _fact(source_hash, ordinal, record_type, kind, fields, account, currency, *, account_form="full", reason=None):
    identity = hashlib.sha256(f"{source_hash}:structured-record-v1:{ordinal}".encode()).hexdigest()
    if any(field.role.startswith("invalid_") for field in fields):
        reason = "invalid_source_field"
    fact = m.StructuredFactEvidence(
        fact_id=identity,
        occurrence=0,
        fact_kind=kind,
        record_type=record_type,
        source_account=account,
        source_account_form=account_form if account else None,
        currency=currency,
        fields=tuple(fields),
        noncandidate_reason=reason or "financial_interpretation_required",
    )
    row = None
    # Only explicitly denominated posted bank cash may become an ordinary draft.
    amount, posted = unique_field(fact, "amount", "decimal"), unique_field(fact, "posting_date", "date")
    corrections = any(
        field.role in {"corrected_transaction_id", "correction_action", "reversal_transaction_id"} for field in fields
    )
    if kind == "monetary_activity" and not any(field.role.startswith("invalid_") for field in fields):
        transaction_type = unique_field(fact, "transaction_type", "text")
        account_type = unique_field(fact, "account_type", "text")
        supported_types = {
            "CREDIT",
            "DEBIT",
            "INT",
            "DIV",
            "FEE",
            "SRVCHG",
            "DEP",
            "ATM",
            "POS",
            "XFER",
            "CHECK",
            "PAYMENT",
            "CASH",
            "DIRECTDEP",
            "DIRECTDEBIT",
            "REPEATPMT",
            "OTHER",
        }
        if account_type and account_type.text == "CREDITLINE":
            reason = "unsupported_account_product"
        elif record_type == "INVBANKTRAN":
            reason = "investment_cash_requires_review"
        elif transaction_type is None or transaction_type.text not in supported_types:
            reason = "unsupported_transaction_type"
        elif any(field.role in {"transaction_currency", "currency_rate"} for field in fields):
            reason = "transaction_currency_requires_review"
        elif currency != "USD":
            reason = "currency_unknown" if currency is None else "unsupported_currency"
        elif corrections:
            reason = "source_correction_requires_review"
        elif not amount or exact_minor(amount.decimal) is None:
            reason = "amount_not_exact_minor"
        elif not posted:
            reason = "posting_date_unknown"
        else:
            row_id = hashlib.sha256((identity + ":cash").encode()).hexdigest()
            description = next((field for field in fields if field.role == "description"), None)
            if description is None:
                description = next((field for field in fields if field.role == "transaction_type"), None)
            date = m.DateValue(raw=posted.raw, iso=posted.iso, provenance="observed", locations=posted.locations)
            row = m.ObservationEvidence(
                row_id=row_id,
                occurrence=0,
                row_role="activity",
                source_account=account,
                source_account_form=account_form if account else None,
                date_role="posting_date",
                date=date,
                description=m.TextValue(
                    raw=description.raw, text=description.text, provenance="observed", locations=description.locations
                )
                if description
                else m.TextValue(raw=None, text=None, provenance="unknown", locations=()),
                amount=m.MoneyValue(
                    raw=amount.raw, minor=exact_minor(amount.decimal), provenance="observed", locations=amount.locations
                ),
                components=(),
                fragments=(
                    m.SourceFragment(channel="structured", location=amount.locations[0], raw_values=(amount.raw,)),
                ),
            )
            fact = fact.model_copy(update={"observation_row_id": row_id})
            reason = "projected_cash_observation"
        fact = fact.model_copy(update={"noncandidate_reason": reason})
    return fact, row


def _ofx(source, suffix, source_hash):
    root = parse_ofx(source, suffix)
    facts, rows, dispositions = [], [], []
    # Only FI's public identifying claims escape signon. Never retain credentials.
    institutions = []
    institution_scopes = set()

    def visit(node):
        yield node
        for child in node.children:
            yield from visit(child)

    for node in visit(root):
        if node.name == "FI":
            institution_scopes.add(
                tuple((leaf.name, leaf.value) for _, leaf in leaves(node) if leaf.name in {"FID", "ORG"})
            )
            institutions.extend((path, leaf) for path, leaf in leaves(node) if leaf.name in {"FID", "ORG"})
        if node.name in {"SIGNONMSGSRSV1", "SIGNONMSGSRQV1"}:
            dispositions.append(
                m.SourceDisposition(
                    code="nonfinancial_metadata_not_distilled",
                    location=m.StructuredSpan(kind="structured_span", start=node.start, end=node.end, ordinal=1),
                )
            )
    if len(institution_scopes) > 1:
        raise ValueError("ambiguous_ofx_institution_scope")
    responses = [node for node in visit(root) if node.name in {"STMTRS", "CCSTMTRS", "INVSTMTRS"}]
    ordinal = 0
    account_scopes = {}
    for response in responses:
        accounts = [node for node in response.children if node.name in {"BANKACCTFROM", "CCACCTFROM", "INVACCTFROM"}]
        if len(accounts) != 1:
            raise ValueError("ofx_account_scope")
        context = institutions + list(leaves(accounts[0]))
        context += [("/" + node.name, node) for node in response.children if node.name in {"CURDEF", "DTASOF"}]
        account_values = [leaf.value for _, leaf in context if leaf.name == "ACCTID"]
        currency_values = [leaf.value for _, leaf in context if leaf.name == "CURDEF"]
        account = account_values[0] if len(account_values) == 1 and account_values[0] else None
        currency = (
            currency_values[0]
            if len(currency_values) == 1 and len(currency_values[0]) == 3 and currency_values[0].isupper()
            else None
        )
        scope = (
            accounts[0].name,
            currency,
            tuple((leaf.name, leaf.value) for _, leaf in leaves(accounts[0]) if leaf.name != "ACCTID"),
        )
        if account is not None and account in account_scopes and account_scopes[account] != scope:
            raise ValueError("ambiguous_ofx_account_scope")
        if account is not None:
            account_scopes[account] = scope
        records = []
        for child in response.children:
            if child.name in {"BANKTRANLIST", "INVTRANLIST", "INVPOSLIST"}:
                window = [("/" + node.name, node) for node in child.children if node.name in {"DTSTART", "DTEND"}]
                context.extend(window)
                records.extend(node for node in child.children if node.name not in {"DTSTART", "DTEND"})
            elif child.name not in {"CURDEF", "DTASOF", "BANKACCTFROM", "CCACCTFROM", "INVACCTFROM"}:
                records.append(child)
        if not records:
            # An empty export still retains its observed account/currency and
            # response window. A requested window is never activity coverage.
            records = [response]
        for record in records:
            ordinal += 1
            if ordinal > 100_000:
                raise ValueError("record_limit")
            kind = (
                "monetary_activity"
                if record.name in {"STMTTRN", "INVBANKTRAN"}
                else "security_activity"
                if record.name in _SECURITY_ACTIVITY
                else "position"
                if record.name in {"POSSTOCK", "POSMF", "POSDEBT", "POSOPT", "POSOTHER"}
                else "control_balance"
                if record.name in {"LEDGERBAL", "AVAILBAL", "INVBAL", "INV401KBAL"}
                else "unsupported"
            )
            fields = []
            record_leaves = [] if record is response else list(leaves(record))
            for path, leaf in context + record_leaves:
                if leaf.name in _SECRET or any(part in _SECRET for part in path.split("/")):
                    continue
                location = m.StructuredSpan(
                    kind="structured_span",
                    start=leaf.value_start if leaf.value else leaf.start,
                    end=leaf.value_end if leaf.value else leaf.end,
                    ordinal=ordinal,
                )
                role = (
                    _NUMERIC_ROLES.get(leaf.name) or _DATE_ROLES.get(leaf.name) or _TEXT_ROLES.get(leaf.name) or "other"
                )
                fields.append(
                    _field(
                        role,
                        path,
                        leaf.value,
                        location,
                        kind="decimal"
                        if leaf.name in _NUMERIC_ROLES
                        else "date"
                        if leaf.name in _DATE_ROLES
                        else "text",
                        ofx=True,
                    ).model_copy(update={"raw": leaf.raw_value})
                )
            if not fields:
                fields.append(
                    _field(
                        "record_type",
                        record.name,
                        record.name,
                        m.StructuredSpan(kind="structured_span", start=record.start, end=record.end, ordinal=ordinal),
                    )
                )
            fact, row = _fact(
                source_hash,
                ordinal,
                record.name,
                kind,
                fields,
                account,
                currency,
                reason="unsupported_record_type" if kind == "unsupported" else None,
            )
            facts.append(fact)
            if row:
                rows.append(row)
    if not responses:
        # Retain the local response as explicit unsupported evidence without
        # leaking signon/payment/tax fields into ordinary source facts.
        dispositions.append(
            m.SourceDisposition(
                code="unsupported_ofx_message_set",
                location=m.StructuredSpan(kind="structured_span", start=root.start, end=root.end, ordinal=1),
            )
        )
    return facts, rows, dispositions


def _csv(source, operation, source_hash):
    text = decode_original_text(source, ".csv")
    if len(text) > 16 * 1024 * 1024:
        raise ValueError("source_size")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    facts, dispositions = [], []
    header = None
    ordinal = 0
    for row_number, values in enumerate(reader, 1):
        if row_number > 100_000 or len(values) > 64 or any(len(value) > 4096 for value in values):
            raise ValueError("csv_resource_limit")
        if not values or not any(values):
            dispositions.append(
                m.SourceDisposition(code="blank_row", location=m.CsvRow(kind="csv_row", row=row_number))
            )
            continue
        row = tuple(values)
        supported = (
            (VANGUARD_POSITIONS, VANGUARD_ACTIVITY) if operation == "vanguard_activity_csv_v1" else (FIDELITY_ACTIVITY,)
        )
        if row in supported:
            header = row
            dispositions.append(
                m.SourceDisposition(code="structured_table_header", location=m.CsvRow(kind="csv_row", row=row_number))
            )
            continue
        if header is None or len(row) != len(header) or (header[-1] == "" and row[-1] != ""):
            raise ValueError("csv_header_or_width")
        ordinal += 1
        position = header == VANGUARD_POSITIONS
        fields = []
        for column, (name, raw) in enumerate(zip(header, row, strict=True), 1):
            if not name:
                continue
            role = {
                "Plan Number": "plan_id",
                "Plan number": "plan_id",
                "Plan Name": "plan_name",
                "Plan name": "plan_name",
                "Account Number": "plan_wrapper_id",
                "Trade Date": "trade_date",
                "Run Date": "run_date",
                "Date": "activity_date",
                "Shares": "units",
                "Transaction Shares": "units",
                "Shares/units": "units",
                "Price": "unit_price",
                "Share Price": "unit_price",
                "Total Value": "amount",
                "Dollar Amount": "amount",
                "Amount": "amount",
                "Transaction Activity": "transaction_type",
                "Transaction type": "transaction_type",
                "Transaction Description": "description",
                "Transaction description": "description",
                "Fund Name": "security_name",
                "Investment Name": "security_name",
                "Investment": "security_name",
                "Source": "contribution_source",
                "Contributed by": "contributor",
            }.get(name, "other")
            kind = (
                "decimal"
                if role in {"units", "unit_price", "amount"}
                else "date"
                if role in {"trade_date", "run_date", "activity_date"}
                else "text"
            )
            # Empty source fields stay exact unknown text, never zero.
            if not raw:
                kind, role = "text", "unknown_" + role
            fields.append(
                _field(
                    role,
                    name,
                    raw,
                    m.CsvCell(kind="csv_cell", row=row_number, column=column),
                    kind=kind,
                    csv_style=True,
                    padded=operation == "vanguard_activity_csv_v1",
                )
            )
        account_field = next((field for field in fields if field.role in {"plan_id", "plan_wrapper_id"}), None)
        account = account_field.text if account_field else None
        fact, _ = _fact(
            source_hash,
            ordinal,
            "csv_position" if position else "csv_investment_activity",
            "position" if position else "security_activity",
            fields,
            account,
            None,
            account_form="opaque",
            reason="investment_interpretation_required",
        )
        facts.append(fact)
    if header is None:
        raise ValueError("csv_header")
    return facts, [], dispositions


def parse_structured(definition, source, *, suffix):
    declaration, definition_hash = load_definition(definition)
    if declaration.suffix != suffix or type(source) is not bytes or not 0 < len(source) <= 16 * 1024 * 1024:
        raise ValueError("source_kind_or_size")
    source_hash = hashlib.sha256(source).hexdigest()
    facts, rows, dispositions = (
        _ofx(source, suffix, source_hash)
        if declaration.operation == "ofx_statement_file_v1"
        else _csv(source, declaration.operation, source_hash)
    )
    # Equal contents remain separate located occurrences. External IDs never
    # replace these immutable IDs or implicitly mutate a previous source.
    seen = Counter()
    for index, fact in enumerate(facts):
        key = tuple((field.role, field.raw) for field in fact.fields)
        occurrence = seen[key]
        seen[key] += 1
        facts[index] = fact.model_copy(update={"occurrence": occurrence})
    projected_occurrences = {fact.observation_row_id: fact.occurrence for fact in facts if fact.observation_row_id}
    rows = [row.model_copy(update={"occurrence": projected_occurrences[row.row_id]}) for row in rows]
    dates = [
        field
        for fact in facts
        for field in fact.fields
        if field.value_kind == "date" and field.role in {"posting_date", "trade_date", "activity_date"}
    ]

    def endpoint(first):
        if not dates:
            return m.DateValue(raw=None, iso=None, provenance="unknown", locations=())
        field = (min if first else max)(dates, key=lambda item: item.iso)
        return m.DateValue(raw=None, iso=field.iso, provenance="derived", locations=field.locations)

    return m.SourceEvidence(
        schema_version=4,
        source_sha256=source_hash,
        definition_sha256=definition_hash,
        parser_id=declaration.parser_id,
        definition_revision=declaration.revision,
        engine_version=ENGINE_VERSION,
        extractor_version="finite-ofx-records-v1" if suffix in {".ofx", ".qfx"} else "python-csv-structured-v1",
        payload=m.StructuredExportPayload(
            kind="structured_export",
            activity_start=endpoint(True),
            activity_end=endpoint(False),
            rows=tuple(rows),
            facts=tuple(facts),
            dispositions=tuple(dispositions),
        ),
    )
