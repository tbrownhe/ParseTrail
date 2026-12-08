"""Exact finite structured-field projections; no account or posting authority."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, localcontext


def exact_decimal(raw: str, *, csv_style=False) -> str:
    value = raw.strip()
    if csv_style:
        if value.startswith("(") and value.endswith(")"):
            match = re.fullmatch(r"\(\$?([0-9][0-9,]*(?:\.[0-9]+)?)\)", value)
            if match is None:
                raise ValueError("invalid_decimal")
            value = "-" + match[1]
        else:
            match = re.fullmatch(r"([+-]?\$?|\$[+-]?)([0-9][0-9,]*(?:\.[0-9]+)?)", value)
            if match is None:
                raise ValueError("invalid_decimal")
            value = match[1].replace("$", "") + match[2]
        if "," in value:
            if re.fullmatch(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", value) is None:
                raise ValueError("invalid_decimal")
            value = value.replace(",", "")
    if len(value) > 60 or re.fullmatch(r"[+-]?(?:[0-9]+)(?:\.[0-9]+)?", value) is None:
        raise ValueError("invalid_decimal")
    number = Decimal(value)
    result = format(number, "f")
    if result.startswith("-") and not number:
        result = result[1:]
    major, dot, fraction = result.partition(".")
    negative = major.startswith("-")
    major = major.lstrip("-").lstrip("0") or "0"
    return ("-" if negative else "") + major + (dot + fraction if dot else "")


def exact_minor(value: str | None) -> int | None:
    if value is None:
        return None
    with localcontext() as context:
        context.prec = 100
        number = Decimal(value) * 100
    if number != number.to_integral_value() or abs(number) > 9_000_000_000_000_000:
        return None
    return int(number)


def source_date(raw: str, *, ofx=False, padded=True) -> str:
    if ofx:
        match = re.fullmatch(
            r"([0-9]{8})(?:([0-9]{2})(?:([0-9]{2})(?:([0-9]{2})(?:\.([0-9]{1,9}))?)?)?)?(?:\[([+-]?[0-9]{1,2}(?:\.[0-9]+)?)(?::[^\[\]<>]{1,20})?\])?",
            raw,
        )
        if match is None:
            raise ValueError("invalid_ofx_date")
        stamp, hour, minute, second, _, offset = match.groups()
        if offset is not None and not -12 <= Decimal(offset) <= 12:
            raise ValueError("invalid_ofx_offset")
        value = datetime(
            int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]), int(hour or 0), int(minute or 0), int(second or 0)
        )
        return value.date().isoformat()
    pattern = r"[0-9]{2}/[0-9]{2}/[0-9]{4}" if padded else r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}"
    if re.fullmatch(pattern, raw) is None:
        raise ValueError("invalid_csv_date")
    month, day, year = map(int, raw.split("/"))
    return date(year, month, day).isoformat()


def unique_field(fact, role, kind=None):
    fields = [field for field in fact.fields if field.role == role and (kind is None or field.value_kind == kind)]
    return fields[0] if len(fields) == 1 else None


def fact_product(fact):
    """Source compatibility, never institution or account identity authority."""
    if any("/INVACCTFROM/" in field.source_name for field in fact.fields) or fact.record_type.startswith("csv_"):
        return "investment"
    if any("/CCACCTFROM/" in field.source_name for field in fact.fields):
        return "credit_card"
    account_type = unique_field(fact, "account_type", "text")
    return {"CHECKING": "checking", "SAVINGS": "savings", "MONEYMRKT": "savings", "CREDITLINE": "loan"}.get(
        account_type.text if account_type else None
    )


def fact_projections(fact):
    primary = next(
        (
            field
            for role in ("posting_date", "trade_date", "activity_date", "as_of_date", "run_date", "settlement_date")
            if (field := unique_field(fact, role, "date")) is not None
        ),
        None,
    )
    amount = unique_field(fact, "amount", "decimal")
    start, end = unique_field(fact, "period_start", "date"), unique_field(fact, "period_end", "date")
    external = unique_field(fact, "transaction_id", "text")
    institution = tuple(
        (field.role, field.text)
        for field in fact.fields
        if field.role in {"institution_id", "institution_name", "broker_id", "bank_id", "account_type"}
    )
    key = None
    provider_observed = any(
        role in {"institution_id", "institution_name", "broker_id", "bank_id"} and value is not None and value.strip()
        for role, value in institution
    )
    if external and external.text and external.text.strip() and provider_observed and fact.source_account:
        key = hashlib.sha256(
            json.dumps(
                (institution, fact.source_account, fact.currency, external.text),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).digest()
    return {
        "primary_date": primary.iso if primary else None,
        "primary_date_role": primary.role if primary else None,
        "amount_decimal": amount.decimal if amount else None,
        "amount_minor": exact_minor(amount.decimal) if amount else None,
        "period_start": start.iso if start else None,
        "period_end": end.iso if end else None,
        "external_identity_key": key,
    }
