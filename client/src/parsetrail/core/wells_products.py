"""Finite printed Wells account-product headings, separate from account identity."""

from __future__ import annotations

import re
from dataclasses import dataclass

from parsetrail.core.source_evidence import PdfLine, SourceDisposition, TextValue


@dataclass(frozen=True)
class WellsProduct:
    product_type: str
    nickname_label: str
    business: bool


# Exact product phrases remain exact after whitespace/trademark normalization.
# An advertisement, unknown suffix, amount or date cannot satisfy this inventory.
_PRODUCTS = {
    "initiatebusinesschecking": WellsProduct("checking", "Business Checking", True),
    "businesschoicechecking": WellsProduct("checking", "Business Checking", True),
    "businessmarketratesavings": WellsProduct("savings", "Business Savings", True),
    "everydaychecking": WellsProduct("checking", "Everyday Checking", False),
    "way2savesavings": WellsProduct("savings", "Way2Save Savings", False),
    "platinumsavings": WellsProduct("savings", "Platinum Savings", False),
}


def printed_wells_product(raw: str, *, business: bool) -> WellsProduct | None:
    normalized = re.sub(r"\s+", "", raw.casefold()).replace("\u00ae", "").replace("\u2122", "")
    normalized = normalized.removeprefix("wellsfargo").removesuffix("sm")
    product = _PRODUCTS.get(normalized)
    return product if product is not None and product.business is business else None


def wells_product_disposition(lines, *, business: bool) -> tuple[SourceDisposition, ...]:
    """Locate one complete product title in the bounded first-page header.

    Whole-title matching and the early-page boundary exclude footer cross-selling.
    Multiple titles, including repeated identical titles, leave the choice open.
    """
    headings = tuple(
        line
        for line in lines.lines
        if line.page == 1
        and line.line <= 10
        and (
            printed_wells_product(line.normalized, business=True)
            or printed_wells_product(line.normalized, business=False)
        )
    )
    if len(headings) != 1 or printed_wells_product(headings[0].normalized, business=business) is None:
        return ()
    heading = headings[0]
    return (
        SourceDisposition(
            code="wells_account_product",
            location=PdfLine(kind="pdf_line", page=heading.page, line=heading.line),
            raw_values=(heading.raw,),
        ),
    )


def retained_wells_product(evidence) -> tuple[WellsProduct, TextValue] | None:
    """Read only previously retained, located header proof from reviewed engines."""
    payload = evidence.payload
    if payload.kind != "statement":
        return None
    return _retained_wells_product(evidence.parser_id, evidence.engine_version, payload.accounts, payload.dispositions)


def retained_wells_product_from_facts(facts, sections, dispositions):
    if facts.kind != "statement":
        return None
    return _retained_wells_product(facts.parser_id, facts.engine_version, sections, dispositions)


def _retained_wells_product(parser_id, engine_version, sections, dispositions):
    versions = {
        "wells_business_table_pilot": {
            "wells-table-pilot-2+statement-v2",
            "wells-table-pilot-2+statement-v3",
            "wells-table-pilot-2+statement-v4",
            "wells-table-pilot-2+statement-v5",
        },
        "pdf_wfbankper_202105": {"wells-personal-source-pilot-4"},
    }
    if engine_version not in versions.get(parser_id, set()):
        return None
    if len(sections) != 1 or sections[0].balance_scope != "account_total":
        return None
    labels = tuple(item for item in dispositions if item.code == "wells_account_product")
    if len(labels) != 1:
        return None
    label = labels[0]
    if (
        len(label.raw_values) != 1
        or label.location.kind != "pdf_line"
        or label.location.page != 1
        or label.location.line > 10
        or label.location.end_line is not None
    ):
        return None
    product = printed_wells_product(label.raw_values[0], business=parser_id == "wells_business_table_pilot")
    if product is None:
        return None
    if parser_id == "wells_business_table_pilot" and engine_version != "wells-table-pilot-2+statement-v5":
        # Earlier engines retained only these literal headings. New typography
        # and historical products require the newly audited source-role engine.
        if " ".join(label.raw_values[0].split()).casefold() not in {
            "initiate business checking",
            "initiate business checking sm",
            "business market rate savings",
            "business market rate savings sm",
        }:
            return None
    return product, TextValue(
        raw=label.raw_values[0], text=label.raw_values[0].strip(), provenance="observed", locations=(label.location,)
    )
