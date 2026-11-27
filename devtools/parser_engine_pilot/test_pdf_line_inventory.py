"""Bounded operation-owned PDF line indexes retain exact source text."""

import pytest
from parsetrail.core.source_evidence import PdfLine
from parsetrail.core.v2_pdf_line_inventory import PDFLineInventoryError, index_pdf_text_lines, unlocated_text_lines


@pytest.mark.parametrize(
    "text",
    ("", "a", "a\n", "\r\n", "a\r\nb\r\nc", "a\v\f\x1c\x1d\x1e\x85\u2028\u2029b"),
    ids=("empty", "single", "trailing-break", "crlf-only", "mixed-crlf", "all-breaks"),
)
def test_index_preserves_all_python_line_breaks_and_raw_whitespace(text):
    assert index_pdf_text_lines((text,)) == (tuple(text.splitlines()),)


def test_inventory_reuses_exact_index_and_retains_unlocated_occurrences():
    lines = index_pdf_text_lines(("first\r\n  repeated  \n  repeated  \n",))
    result = unlocated_text_lines(lines, (PdfLine(kind="pdf_line", page=1, line=1),), code="unclassified_page_text")
    assert [(item.location.line, item.raw_values) for item in result] == [
        (2, ("  repeated  ",)),
        (3, ("  repeated  ",)),
    ]
    with pytest.raises(PDFLineInventoryError, match="pdf_line_location_out_of_range"):
        unlocated_text_lines(lines, (PdfLine(kind="pdf_line", page=1, line=4),), code="unclassified_page_text")


@pytest.mark.parametrize(
    "text",
    ("a\n" * 10001, "a" * (512 * 1024 + 1), "\u20ac" * (512 * 1024 // 3 + 1)),
    ids=("line-count", "character-count", "utf8-byte-count"),
)
def test_malformed_over_budget_text_refuses_before_splitting(text):
    class UnsplitPage(str):
        def splitlines(self):
            pytest.fail("over-budget text must refuse before its line allocation")

    with pytest.raises(PDFLineInventoryError, match="pdf_text_limit"):
        index_pdf_text_lines((UnsplitPage(text),))


def test_total_line_limit_and_cancellation_return_no_partial_index():
    page = "line\n" * 10000
    assert sum(map(len, index_pdf_text_lines((page,) * 5))) == 50000
    with pytest.raises(PDFLineInventoryError, match="pdf_text_limit"):
        index_pdf_text_lines((page,) * 6)
    with pytest.raises(PDFLineInventoryError, match="pdf_text_limit"):
        index_pdf_text_lines(("",) * 101)
    checks = 0

    def cancelled():
        nonlocal checks
        checks += 1
        return checks == 3

    with pytest.raises(PDFLineInventoryError, match="cancelled"):
        index_pdf_text_lines((page, page), cancelled=cancelled)
    with pytest.raises(PDFLineInventoryError, match="cancelled"):
        unlocated_text_lines((("line",),), (), code="unclassified_page_text", cancelled=lambda: True)
