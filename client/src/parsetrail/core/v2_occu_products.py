"""Retained OCCU section headings identify only their own account product."""

from __future__ import annotations

import re

from parsetrail.core.source_evidence import StatementPayload, TextValue


def retained_occu_product(evidence, identity, form):
    if evidence.parser_id != "pdf_occubank_201409" or evidence.engine_version != "occu-bank-lines-pilot-2":
        return None
    payload = evidence.payload
    if not isinstance(payload, StatementPayload) or form != "last_four":
        return None
    accounts = tuple(
        account
        for account in payload.accounts
        if (account.source_identity, account.source_identity_form) == (identity, form)
    )
    if len(accounts) != 1 or accounts[0].balance_scope != "account_total" or len(accounts[0].identity_locations) != 1:
        return None
    location = accounts[0].identity_locations[0]
    labels = tuple(
        item for item in payload.dispositions if item.code == "occu_account_product" and item.location == location
    )
    if (
        len(labels) != 1
        or len(labels[0].raw_values) != 1
        or location.kind != "pdf_line"
        or location.end_line is not None
    ):
        return None
    match = re.fullmatch(
        r"X{6}(?P<suffix>[0-9]{4}) - (?P<label>PRIMARY SAVINGS|REMARKABLE CHECKING) \.?",
        " ".join(labels[0].raw_values[0].split()),
    )
    if match is None or match["suffix"] != identity:
        return None
    label = match["label"]
    raw_label = re.search(r"PRIMARY\s+SAVINGS|REMARKABLE\s+CHECKING", labels[0].raw_values[0])
    if raw_label is None:
        return None
    return ("savings" if label == "PRIMARY SAVINGS" else "checking"), TextValue(
        raw=raw_label.group(), text=label, provenance="observed", locations=(location,)
    )
