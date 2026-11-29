"""Publish a frozen contextual category report without rereading a profile."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from parsetrail.core.v2_transaction_tags import TaggedCategoryReport


class TagReportExportError(ValueError):
    """A scoped report could not be published at the selected destination."""


HEADERS = (
    "Record type",
    "Period start (inclusive)",
    "Period end (exclusive)",
    "Report kind",
    "Tag filter",
    "Tag predicate JSON",
    "Qualifications",
    "Report total minor units",
    "Currency",
    "Accounting date",
    "Description",
    "Entry key",
    "Posting ordinal",
    "Category ID",
    "Category",
    "Amount minor units",
    "Transaction IDs",
    "Tag IDs",
    "Tags",
)


def _text(value):
    text = str(value)
    # CSV quoting alone does not prevent spreadsheet formula interpretation.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")) else text


def export_tagged_category_report(report, destination, *, cancelled=lambda: False):
    """Write exact displayed posting scope, preserving an existing destination.

    A Scope row retains filters/qualifications even for an empty result. Its
    total has a separate column so summing posting amounts cannot double it.
    Publication uses a same-directory temporary and non-replacing hard link.
    """
    if type(report) is not TaggedCategoryReport:
        raise TagReportExportError("tag_report_invalid")
    destination = Path(destination).absolute()
    if destination.suffix.lower() != ".csv":
        raise TagReportExportError("tag_report_destination_requires_csv")
    if os.path.lexists(destination):
        raise TagReportExportError("tag_report_destination_exists")
    if not destination.parent.is_dir():
        raise TagReportExportError("tag_report_destination_parent_missing")
    if cancelled():
        raise TagReportExportError("tag_report_export_cancelled")
    if sum(row.amount_minor for row in report.rows) != report.total_minor or len(
        {(row.entry_key, row.posting_ordinal) for row in report.rows}
    ) != len(report.rows):
        raise TagReportExportError("tag_report_totals_mismatch")
    kinds = {kind.id: kind.name for kind in report.kinds}
    tags = {tag.id: f"{kinds[tag.kind_id]} / {tag.name}" for tag in report.tags}
    qualifications = list(report.qualifications)
    qualifications.append(f"Matching pending transactions in period: {report.pending_transaction_count}")
    qualifications.append(
        f"Matching pending transactions with unknown date: {report.undated_pending_transaction_count}"
    )
    scope = (
        "Scope",
        report.start.isoformat(),
        report.end.isoformat(),
        report.kind,
        _text(report.filter_summary),
        json.dumps(asdict(report.tag_filter), sort_keys=True, separators=(",", ":")),
        _text("; ".join(qualifications)),
        str(report.total_minor),
        "USD",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    )
    descriptor, name = tempfile.mkstemp(prefix=f".{destination.name}.partial.", suffix=".csv", dir=destination.parent)
    partial = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADERS)
            writer.writerow(scope)
            for row in report.rows:
                if cancelled():
                    raise TagReportExportError("tag_report_export_cancelled")
                writer.writerow(
                    (
                        "Posting",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "USD",
                        row.accounting_date.isoformat(),
                        _text(row.description),
                        _text(row.entry_key),
                        row.posting_ordinal,
                        _text(row.category_id),
                        _text(row.category_name),
                        str(row.amount_minor),
                        ";".join(map(str, row.transaction_ids)),
                        ";".join(map(str, row.tag_ids)),
                        _text("; ".join(tags[tag_id] for tag_id in row.tag_ids)),
                    )
                )
            stream.flush()
            os.fsync(stream.fileno())
        if cancelled():
            raise TagReportExportError("tag_report_export_cancelled")
        try:
            os.link(partial, destination)
        except FileExistsError:
            raise TagReportExportError("tag_report_destination_exists") from None
        return destination, len(report.rows)
    finally:
        partial.unlink(missing_ok=True)
