"""Frozen contextual CSVs preserve exact scope, amounts and safe publication."""

import csv
import json
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.v2_tag_report_export import TagReportExportError, export_tagged_category_report
from parsetrail.core.v2_transaction_tags import (
    TagFilter,
    TaggedCategoryPosting,
    TaggedCategoryReport,
    TaggedCategoryTotal,
    TagKind,
    TransactionTag,
)


def report():
    return TaggedCategoryReport(
        start=date(2026, 1, 1),
        end=date(2027, 1, 1),
        kind="expense",
        tag_filter=TagFilter(include_tag_ids=(1, 2)),
        categories=(TaggedCategoryTotal("food", "Restaurants", 80),),
        total_minor=80,
        rows=(
            TaggedCategoryPosting(
                "purchase", 1, date(2026, 3, 1), '=HYPERLINK("bad")', "food", "@name", 100, (1,), (1, 2)
            ),
            TaggedCategoryPosting("refund", 1, date(2026, 3, 2), "Refund", "food", "Restaurants", -20, (2,), (1,)),
        ),
        pending_transaction_count=7,
        undated_pending_transaction_count=2,
        qualifications=("Incomplete source coverage",),
        kinds=(TagKind(1, "Travel", False), TagKind(2, "Business", False)),
        tags=(TransactionTag(1, 1, "Japan 2026", False), TransactionTag(2, 2, "Aiku Apothecary", False)),
        filter_summary="Any: Travel / Japan 2026; Business / Aiku Apothecary",
    )


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_frozen_export_keeps_exact_scope_and_never_multiplies_overlapping_tags(tmp_path):
    value = report()
    path, count = export_tagged_category_report(value, tmp_path / "trip.csv")
    rows = read(path)
    assert count == 2 and len(rows) == 3
    scope, *postings = rows
    assert scope["Record type"] == "Scope"
    assert scope["Period end (exclusive)"] == "2027-01-01"
    assert scope["Tag filter"] == value.filter_summary
    assert json.loads(scope["Tag predicate JSON"])["include_tag_ids"] == [1, 2]
    assert scope["Report total minor units"] == "80" and scope["Amount minor units"] == ""
    assert "Incomplete source coverage" in scope["Qualifications"]
    assert "Matching pending transactions in period: 7" in scope["Qualifications"]
    assert "Matching pending transactions with unknown date: 2" in scope["Qualifications"]
    assert sum(int(row["Amount minor units"]) for row in postings) == value.total_minor
    assert postings[0]["Tags"] == "Travel / Japan 2026; Business / Aiku Apothecary"
    assert postings[0]["Description"].startswith("'=HYPERLINK")
    assert postings[0]["Category"] == "'@name"
    assert postings[1]["Amount minor units"] == "-20"
    assert all(None not in row for row in rows)


def test_empty_export_still_explains_scope(tmp_path):
    predicate = TagFilter(
        include_tag_ids=(1, 2), include_mode="all", exclude_tag_ids=(2,), exclude_kind_ids=(2,), untagged=True
    )
    value = replace(report(), rows=(), categories=(), total_minor=0, tag_filter=predicate)
    path, count = export_tagged_category_report(value, tmp_path / "empty.csv")
    assert count == 0 and read(path)[0]["Report total minor units"] == "0"
    assert read(path)[0]["Tag filter"] == value.filter_summary
    assert json.loads(read(path)[0]["Tag predicate JSON"]) == {
        "include_tag_ids": [1, 2],
        "include_mode": "all",
        "exclude_tag_ids": [2],
        "exclude_kind_ids": [2],
        "untagged": True,
    }


def test_existing_destination_and_racing_publication_are_preserved(tmp_path, monkeypatch):
    import parsetrail.core.v2_tag_report_export as module

    destination = tmp_path / "keep.csv"
    destination.write_bytes(b"keep")
    with pytest.raises(TagReportExportError, match="destination_exists"):
        export_tagged_category_report(report(), destination)
    assert destination.read_bytes() == b"keep"
    destination = tmp_path / "racing.csv"

    def raced(_source, target):
        target.write_bytes(b"concurrent user file")
        raise FileExistsError()

    monkeypatch.setattr(module.os, "link", raced)
    with pytest.raises(TagReportExportError, match="destination_exists"):
        export_tagged_category_report(report(), destination)
    assert destination.read_bytes() == b"concurrent user file"
    assert list(tmp_path.glob("*.partial.*")) == []


def test_cancellation_and_failure_publish_nothing_and_remove_partial(tmp_path, monkeypatch):
    import parsetrail.core.v2_tag_report_export as module

    destination = tmp_path / "cancel.csv"
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= 3

    with pytest.raises(TagReportExportError, match="cancelled"):
        export_tagged_category_report(report(), destination, cancelled=cancelled)
    assert not destination.exists() and not list(tmp_path.glob("*.partial.*"))

    def failed(_source, _target):
        raise OSError("Synthetic publish failure")

    monkeypatch.setattr(module.os, "link", failed)
    with pytest.raises(OSError, match="Synthetic publish failure"):
        export_tagged_category_report(report(), destination)
    assert not destination.exists() and not list(tmp_path.glob("*.partial.*"))


def test_invalid_scope_totals_or_destination_refuse_before_publication(tmp_path):
    with pytest.raises(TagReportExportError, match="totals_mismatch"):
        export_tagged_category_report(replace(report(), total_minor=81), tmp_path / "wrong.csv")
    value = report()
    with pytest.raises(TagReportExportError, match="totals_mismatch"):
        export_tagged_category_report(
            replace(value, rows=(value.rows[0],) * 2, total_minor=200), tmp_path / "duplicate.csv"
        )
    with pytest.raises(TagReportExportError, match="requires_csv"):
        export_tagged_category_report(value, tmp_path / "wrong.xlsx")
    assert list(tmp_path.iterdir()) == []
