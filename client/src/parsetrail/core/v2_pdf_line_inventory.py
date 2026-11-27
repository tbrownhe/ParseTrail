"""Retain extracted PDF text lines not already located by parser evidence."""

from __future__ import annotations

from collections.abc import Iterable

from parsetrail.core.source_evidence import PdfLine, SourceDisposition, SourceLocation
from parsetrail.core.v2_pdf_text_worker import (
    MAX_LINES_PER_PAGE,
    MAX_PAGE_TEXT_BYTES,
    MAX_PAGES,
    MAX_TEXT_BYTES,
    MAX_TOTAL_LINES,
)

_LINE_BREAKS = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"


class PDFLineInventoryError(ValueError):
    """A parser location cannot be reconciled with its extracted text pages."""


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise PDFLineInventoryError("cancelled")


def index_pdf_text_lines(pages: tuple[str, ...], *, cancelled=None) -> tuple[tuple[str, ...], ...]:
    """Split bounded pages once, retaining exact Python splitlines semantics.

    Count bytes and line breaks before allocating the index. The bounds mirror
    the fixed text worker, including CRLF as one break and no final empty line.
    The returned index belongs only to its synchronous adapter operation.
    """
    _check_cancelled(cancelled)
    if not 1 <= len(pages) <= MAX_PAGES:
        raise PDFLineInventoryError("pdf_text_limit")
    result, total_bytes, total_lines = [], 0, 0
    for page in pages:
        _check_cancelled(cancelled)
        # Bound the temporary UTF-8 conversion before constructing it.
        if not isinstance(page, str) or len(page) > MAX_PAGE_TEXT_BYTES:
            raise PDFLineInventoryError("pdf_text_limit")
        size = len(page.encode("utf-8"))
        count = sum(page.count(separator) for separator in _LINE_BREAKS) - page.count("\r\n")
        count += int(bool(page) and page[-1] not in _LINE_BREAKS)
        total_bytes += size
        total_lines += count
        if (
            size > MAX_PAGE_TEXT_BYTES
            or total_bytes > MAX_TEXT_BYTES
            or count > MAX_LINES_PER_PAGE
            or total_lines > MAX_TOTAL_LINES
        ):
            raise PDFLineInventoryError("pdf_text_limit")
        result.append(tuple(page.splitlines()))
    _check_cancelled(cancelled)
    return tuple(result)


def unlocated_text_lines(
    lines: tuple[tuple[str, ...], ...], locations: Iterable[SourceLocation], *, code: str, cancelled=None
) -> tuple[SourceDisposition, ...]:
    """Inventory the adapter's existing exact line index without splitting again."""
    located: set[tuple[int, int]] = set()
    for location in locations:
        _check_cancelled(cancelled)
        if not isinstance(location, PdfLine):
            continue
        last = location.end_line or location.line
        if location.page > len(lines) or last > len(lines[location.page - 1]):
            raise PDFLineInventoryError("pdf_line_location_out_of_range")
        located.update((location.page, number) for number in range(location.line, last + 1))
    result = []
    for page, page_lines in enumerate(lines, 1):
        for number, raw in enumerate(page_lines, 1):
            _check_cancelled(cancelled)
            if raw.strip() and (page, number) not in located:
                result.append(
                    SourceDisposition(
                        code=code, location=PdfLine(kind="pdf_line", page=page, line=number), raw_values=(raw,)
                    )
                )
    return tuple(result)
