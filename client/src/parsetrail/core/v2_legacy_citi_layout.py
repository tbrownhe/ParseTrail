"""Finite dated credit-term and adjacent-column proofs for older Citi layout.

These source roles retain context; they never produce or repair activity.
Unrecognized dated starts and parallel amounts remain the caller's refusals.
"""

from __future__ import annotations

import re
from datetime import datetime

from parsetrail.core.source_evidence import PdfLine, SourceDisposition

_FULL_DATE = re.compile(r"\d{2}/\d{2}/(?:\d{2}|\d{4})\Z")
_ANNUAL_PURCHASES = re.compile(
    r"Minimum annual purchases:\s+\$(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)(?:\.\d{2})?", re.I
)


def _location(line):
    return PdfLine(kind="pdf_line", page=line.page, line=line.line)


def _indent(line):
    return len(line.raw) - len(line.raw.lstrip())


def _valid_date(raw):
    if _FULL_DATE.fullmatch(raw) is None:
        return False
    try:
        datetime.strptime(raw, "%m/%d/%y" if len(raw) == 8 else "%m/%d/%Y")
    except ValueError:
        return False
    return True


def dated_credit_terms(lines, table_header, money_pattern):
    """Bind only the reviewed ended-offer continuation or three-line APR notice."""
    ended = re.compile(
        rf"\d{{2}}/\d{{2}}\s+(?:\d{{2}}/\d{{2}}\s+)?"
        rf"OFFER \d{{1,3}} PROMOTIONAL APR ENDED {money_pattern}",
        re.I,
    )
    result = []
    for page in sorted({line.page for line in lines.lines}):
        nonempty = [line for line in lines.lines if line.page == page and line.normalized]
        headers = [
            line
            for line in nonempty
            if all(word in line.normalized.casefold().split() for word in table_header.casefold().split())
        ]
        if len(headers) != 1:
            continue
        header = headers[0]
        description_column = header.raw.casefold().find("description")
        if description_column < 0:
            continue
        for index, line in enumerate(nonempty):
            if index == 0 or not _valid_date(line.normalized.split()[0]):
                continue
            previous = nonempty[index - 1]
            supports = None
            if (
                _FULL_DATE.fullmatch(line.normalized)
                and ended.fullmatch(previous.normalized)
                and header.line < previous.line < line.line
                and line.line - previous.line <= 2
                and _indent(line) == description_column
            ):
                supports = (previous, header)
            elif index + 1 < len(nonempty):
                following = nonempty[index + 1]
                if (
                    line.line < header.line
                    and line.line - previous.line <= 2
                    and following.line - line.line <= 2
                    and len(line.normalized) <= 1024
                    and re.match(r"^Cash advances\b", previous.normalized, re.I)
                    and "$" not in previous.normalized
                    and re.match(r"^\d{2}/\d{2}/\d{4}\s+.*\bAPR\b.*\bcash advances\b", line.normalized, re.I)
                    and re.match(r"^\d{1,2}\.\d{2}%\s+.*\bAPR\b", following.normalized, re.I)
                    and _indent(previous) == _indent(line) == _indent(following) < description_column
                ):
                    supports = (previous, following, header)
            if supports is not None:
                result.append(
                    SourceDisposition(
                        code="citi_credit_terms",
                        location=_location(line),
                        raw_values=(line.raw,),
                        supporting_locations=tuple(_location(item) for item in supports),
                    )
                )
    return tuple(result)


def annual_purchase_tail(trailing, fragments, header, financial_amount, money_pattern):
    """Separate the exact sidebar label only after a located complete row amount."""
    if _ANNUAL_PURCHASES.fullmatch(trailing) is None or len(fragments) != 1:
        return None
    line = fragments[0]
    labels = tuple(re.finditer(r"Minimum\s+annual\s+purchases:", line.raw, re.I))
    amount = re.search(money_pattern, line.raw)
    if (
        header.page != line.page
        or header.line >= line.line
        or len(labels) != 1
        or amount is None
        or amount.group() != financial_amount
        or labels[0].start() <= header.raw.casefold().index("amount") + len("amount")
        or amount.end() >= labels[0].start()
        or " ".join(line.raw[labels[0].start() :].split()) != trailing
    ):
        return None
    return SourceDisposition(
        code="citi_credit_terms",
        location=_location(line),
        raw_values=(trailing,),
        supporting_locations=(_location(header),),
    )
