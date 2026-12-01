"""Retained OCCU section headings identify only their own account product."""

from __future__ import annotations

import re

from parsetrail.core.source_evidence import StatementPayload, TextValue


def retained_occu_product(evidence, identity, form):
    payload = evidence.payload
    if not isinstance(payload, StatementPayload):
        return None
    return _retained_occu_product(
        evidence.parser_id, evidence.engine_version, payload.accounts, payload.dispositions, identity, form
    )


def retained_occu_product_from_facts(facts, sections, dispositions, identity, form):
    if facts.kind != "statement":
        return None
    return _retained_occu_product(facts.parser_id, facts.engine_version, sections, dispositions, identity, form)


def _retained_occu_product(parser_id, engine_version, sections, dispositions, identity, form):
    if parser_id != "pdf_occubank_201409" or engine_version != "occu-bank-lines-pilot-2" or form != "last_four":
        return None
    accounts = tuple(
        account for account in sections if (account.source_identity, account.source_identity_form) == (identity, form)
    )
    if len(accounts) != 1 or accounts[0].balance_scope != "account_total" or len(accounts[0].identity_locations) != 1:
        return None
    location = accounts[0].identity_locations[0]
    labels = tuple(item for item in dispositions if item.code == "occu_account_product" and item.location == location)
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
