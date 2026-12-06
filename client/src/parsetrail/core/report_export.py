"""Spreadsheet presentation for a reviewed 2.0 journal snapshot."""

from __future__ import annotations

import os
import tempfile
from itertools import chain
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from parsetrail.core.profile_store import ReviewedJournalExport


class ReportExportError(ValueError):
    """The reviewed report cannot be published at the chosen path."""


def _sheet(workbook: Workbook, name: str, headers: tuple[str, ...], rows: list[tuple]) -> None:
    if len(rows) > 1_048_575:
        raise ReportExportError("report_sheet_row_limit")
    sheet = workbook.create_sheet(name)
    for row_number, values in enumerate(chain((headers,), rows), start=1):
        for column_number, value in enumerate(values, start=1):
            if isinstance(value, str) and len(value) > 32_767:
                raise ReportExportError("report_cell_too_long")
            cell = sheet.cell(row_number, column_number, value)
            if isinstance(value, str):
                cell.data_type = "s"  # Source descriptions and authored names must not become Excel formulas.
            if row_number == 1:
                cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        letter = column[0].column_letter
        width = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[letter].width = min(max(width + 2, 12), 64)


def _asset_event_metadata(workbook: Workbook, report: ReviewedJournalExport) -> list[str]:
    """Retained authored history is context, never a second monetary total."""
    history = report.asset_event_history
    if not history:
        return []
    workbook["Scope"].append(
        (
            "Asset ownership and disposition history",
            "Full-profile revision history, independently of the journal period. These sheets are non-additive: "
            "money is included once in active Posting Lines. Gifts and valuations do not create purchases or income. "
            "Unknown cost or proceeds is not zero; a loss needs no insurance claim. "
            "Source receipts retain their own dates. Existing lender payments are reused, not paid twice. "
            "Claim existence is an explicit Yes/No assertion; Not recorded in older history does not mean No. "
            "Gift given and retirement remove recorded carrying amounts without receipts or another ordinary spending charge; "
            "loans, original purchase-budget usage and independent value history remain unchanged.",
        )
    )
    _sheet(
        workbook,
        "Asset Events",
        (
            "Event",
            "Revision",
            "Kind",
            "Name",
            "Authored event date",
            "Revision status",
            "Reason",
            "Claim status",
            "Insurer",
            "Claim reference",
            "Expected compensation minor units",
            "Version",
            "Gift value revision",
            "Journal references",
            "Explicit insurance claim choice",
        ),
        [
            (
                event.event_id,
                event.revision_id,
                event.kind,
                event.name,
                event.event_date.isoformat(),
                event.status,
                event.reason,
                event.claim_status,
                event.insurer,
                event.claim_reference,
                str(event.expected_compensation_minor) if event.expected_compensation_minor is not None else None,
                event.version,
                event.gift_value_revision_id,
                "\n".join(event.entry_keys),
                "Not applicable"
                if event.kind not in {"theft", "total_loss"}
                else "Yes"
                if event.has_claim is True
                else "No"
                if event.has_claim is False
                else "Not recorded",
            )
            for event in history
        ],
    )
    _sheet(
        workbook,
        "Asset Event Holdings",
        (
            "Event",
            "Revision",
            "Kind",
            "Asset account",
            "Asset name",
            "Ownership or disposition date",
            "Recorded carrying amount minor units",
            "Complete purchase cost",
            "Disposition entry",
        ),
        [
            (
                event.event_id,
                event.revision_id,
                event.kind,
                asset.account_id,
                asset.account_name,
                asset.effective_date.isoformat(),
                str(asset.carrying_minor),
                asset.cost_complete,
                asset.entry_key,
            )
            for event in history
            for asset in event.assets
        ],
    )
    _sheet(
        workbook,
        "Asset Event Receipts",
        (
            "Event",
            "Revision",
            "Kind",
            "Receipt kind",
            "Receipt identity",
            "Account",
            "Account name",
            "Accounting date",
            "Observed gross minor units",
            "Description",
            "Source row",
            "Journal entry",
            "Evidenced principal minor units",
            "Evidenced interest minor units",
            "External insurer funding entry",
        ),
        [
            (
                event.event_id,
                event.revision_id,
                event.kind,
                receipt.kind,
                receipt.identity,
                receipt.account_id,
                receipt.account_name,
                receipt.accounting_date.isoformat(),
                str(receipt.amount_minor),
                receipt.description,
                receipt.source_row_id,
                receipt.entry_key,
                str(receipt.principal_minor) if receipt.principal_minor is not None else None,
                str(receipt.interest_minor) if receipt.interest_minor is not None else None,
                receipt.funding_entry_key,
            )
            for event in history
            for receipt in event.receipts
        ],
    )
    _sheet(
        workbook,
        "Asset Event Attributions",
        ("Event", "Revision", "Receipt identity", "Asset account", "Other compensation purpose", "USD minor units"),
        [
            (
                event.event_id,
                event.revision_id,
                part.receipt_identity,
                part.asset_account_id,
                part.purpose,
                str(part.amount_minor),
            )
            for event in history
            for part in event.attributions
        ],
    )
    return ["Asset Events", "Asset Event Holdings", "Asset Event Receipts", "Asset Event Attributions"]


def _consolidation_metadata(workbook: Workbook, report: ReviewedJournalExport) -> list[str]:
    if not report.account_consolidations:
        return []
    workbook["Scope"].append(
        (
            "Account consolidations",
            "Profile-wide same-obligation history, not additional money. Original account IDs in postings and proofs "
            "remain unchanged. Resolve absorbed records to their continuing account when grouping; do not add "
            "duplicate carried-forward balances. Consolidation does not certify complete history.",
        )
    )
    _sheet(
        workbook,
        "Account Consolidations",
        (
            "Consolidation ID",
            "Kept account ID",
            "Absorbed account ID",
            "Original member account IDs",
            "Review reference",
            "Reason",
            "Created at",
            "Preflight basis",
            "History SHA-256",
        ),
        [
            (
                item.consolidation_id,
                item.kept_account_id,
                item.absorbed_account_id,
                ", ".join(item.member_account_ids),
                item.reference,
                item.reason,
                item.created_at,
                item.basis_sha256,
                item.record_sha256,
            )
            for item in report.account_consolidations
        ],
    )
    return ["Account Consolidations"]


def _guided_loan_metadata(workbook: Workbook, report: ReviewedJournalExport) -> list[str]:
    if not report.loan_resolution_reviews:
        return []
    workbook["Scope"].append(
        (
            "Guided loan context",
            "Profile-wide authored explanation history and nonposting amount relationships; these sheets add no money "
            "to the selected journal period. Unexplained amounts are not inferred expenses. Coverage is the scope "
            "available at confirmation, not proof that all relevant accounts or transactions were captured.",
        )
    )
    _sheet(
        workbook,
        "Loan Explanations",
        (
            "Review",
            "Prior review",
            "Action",
            "Status",
            "Loan source row",
            "Search from",
            "Search through",
            "Searched accounts",
            "Reason",
            "Saved at",
            "Scoped evidence",
            "Acknowledged evidence",
        ),
        [
            (
                r.review_id,
                r.prior_review_id,
                r.action,
                r.status,
                r.focus_row_id,
                str(r.scope.start),
                str(r.scope.end),
                "\n".join(r.scope.account_ids),
                r.reason,
                r.created_at,
                r.evidence_sha256,
                r.acknowledged_evidence_sha256,
            )
            for r in report.loan_resolution_reviews
        ],
    )
    _sheet(
        workbook,
        "Loan Related Evidence",
        ("Review", "Loan row", "Related row", "Authored reason", "Financial effect"),
        [
            (r.review_id, a.loan_row_id, a.related_row_id, a.reason, "Association only; no posting or allocation")
            for r in report.loan_resolution_reviews
            for a in r.selection.associations
        ],
    )
    _sheet(
        workbook,
        "Loan Amount Allocations",
        ("Review", "Outgoing endpoint", "Incoming endpoint", "Loan row", "Bank row", "USD minor units", "Active"),
        [
            (a.review_id, a.outgoing_id, a.incoming_id, a.loan_row_id, a.bank_row_id, str(a.amount_minor), a.active)
            for a in report.loan_clearing_allocations
        ],
    )
    _sheet(
        workbook,
        "Loan School Uses",
        (
            "Review",
            "Loan endpoint",
            "Loan row",
            "Expense category",
            "USD minor units",
            "Accounting date",
            "Date provenance",
            "Authored reference",
            "Authored note",
            "Journal entry",
            "Active",
        ),
        [
            (
                u.review_id,
                u.endpoint_id,
                u.loan_row_id,
                u.category_id,
                str(u.amount_minor),
                str(u.accounting_date),
                u.date_provenance,
                u.reference,
                u.note,
                u.entry_key,
                u.active,
            )
            for u in report.loan_direct_school_uses
        ],
    )
    _sheet(
        workbook,
        "Loan Search Coverage",
        (
            "Review",
            "Account",
            "State",
            "Source",
            "Extraction",
            "Section",
            "From",
            "Through",
            "Start provenance",
            "End provenance",
            "Qualification",
        ),
        [
            (
                r.review_id,
                c.account_id,
                c.state,
                c.source_sha256,
                c.extraction_sha256,
                c.section_id,
                str(c.start) if c.start else None,
                str(c.end) if c.end else None,
                c.start_provenance,
                c.end_provenance,
                c.note,
            )
            for r in report.loan_resolution_reviews
            for c in r.coverage
        ],
    )
    return [
        "Loan Explanations",
        "Loan Related Evidence",
        "Loan Amount Allocations",
        "Loan School Uses",
        "Loan Search Coverage",
    ]


def _loan_metadata(workbook: Workbook, report: ReviewedJournalExport, derived_allocations: list[tuple]) -> list[str]:
    """Full raw-row use and derived principal support are distinct audit dimensions."""
    if not report.loan_events:
        return []
    workbook["Scope"].append(
        (
            "Loan metadata",
            "Loan event/source-use/component history covers all dates, including retired events. It adds no money "
            "to the period's entries. Source Allocations retains raw financial rows; Derived Allocations identifies "
            "canonical principal effects. Whole raw payment use must not be summed as principal allocation. "
            "Lender accounting dates are explicitly reviewed assumptions based on retained activity dates.",
        )
    )
    _sheet(
        workbook,
        "Derived Allocations",
        (
            "Entry key",
            "Posting line",
            "Derived observation ID",
            "Parent source row ID",
            "Source SHA-256",
            "Signed principal USD",
            "Signed principal minor units",
            "Normalization rule",
        ),
        derived_allocations,
    )
    _sheet(
        workbook,
        "Loan Events",
        (
            "Event ID",
            "State",
            "Bank account ID",
            "Bank source row ID",
            "Bank source SHA-256",
            "Bank date",
            "Loan account ID",
            "Captured loan name",
            "Tracking scope",
            "Gross payment minor units",
            "Principal debit minor units",
            "Interest expense minor units",
            "Reference",
            "Reason",
            "Entry keys",
            "Replacement event",
            "Created at",
            "Version",
        ),
        [
            (
                event.event_id,
                event.status,
                event.manifest.bank.account_id if event.manifest.bank else "Bank leg stored separately / see Transfers",
                event.manifest.bank.row_id if event.manifest.bank else None,
                event.manifest.bank.source_sha256 if event.manifest.bank else None,
                event.manifest.bank.posting_date if event.manifest.bank else None,
                event.manifest.components[0].account_id,
                event.manifest.components[0].account_name,
                event.manifest.components[0].tracking_scope,
                str(sum(p.gross_minor for p in event.manifest.components)),
                str(event.manifest.principal_minor),
                str(event.manifest.interest_minor),
                event.reference,
                event.reason,
                "\n".join(event.entry_keys),
                event.replacement_event_id,
                event.created_at,
                event.version,
            )
            for event in report.loan_events
        ],
    )
    _sheet(
        workbook,
        "Loan Source Uses",
        (
            "Event ID",
            "Entry key",
            "Raw source row ID",
            "Source SHA-256",
            "Loan account ID",
            "Active use",
            "Raw signed payment minor units",
            "Derived principal observation ID",
            "Principal debit minor units",
            "Interest expense minor units",
            "Source activity date",
            "Accounting date",
            "Accounting date provenance",
            "Parser ID",
            "Sign factor",
            "Tracking scope",
        ),
        [
            (
                link.event_id,
                link.entry_key,
                link.row_id,
                link.source_sha256,
                link.account_id,
                link.active,
                str(link.raw_amount_minor),
                link.derived_observation_id,
                str(link.principal_minor),
                str(link.interest_minor),
                link.activity_date,
                link.effective_date,
                link.date_provenance,
                link.proof.parser_id,
                link.proof.sign_factor,
                link.proof.tracking_scope,
            )
            for link in report.loan_source_links
        ],
    )
    component_rows, locations = [], []
    for link in report.loan_source_links:
        for field in link.proof.printed_fields:
            if field.name not in {"activity date", "description"}:
                component_rows.append(
                    (link.event_id, link.row_id, field.name, str(field.minor), field.raw, field.provenance, "USD")
                )
            for ordinal, location in enumerate(field.locations, start=1):
                locations.append((link.event_id, link.row_id, field.name, ordinal, location))
    _sheet(
        workbook,
        "Loan Components",
        ("Event ID", "Source row ID", "Field", "Raw signed minor units", "Printed text", "Provenance", "Currency"),
        component_rows,
    )
    _sheet(
        workbook,
        "Loan Source Locations",
        ("Event ID", "Source row ID", "Field", "Location ordinal", "Exact location JSON"),
        locations,
    )
    _sheet(
        workbook,
        "Loan Actions",
        ("Action ID", "Event ID", "Expected event version", "Replacement event", "Reason", "Created at"),
        [
            (
                row.action_id,
                row.event_id,
                row.expected_event_version,
                row.replacement_event_id,
                row.reason,
                row.created_at,
            )
            for row in report.loan_actions
        ],
    )
    return [
        "Derived Allocations",
        "Loan Events",
        "Loan Source Uses",
        "Loan Components",
        "Loan Source Locations",
        "Loan Actions",
    ]


def _value_metadata(workbook: Workbook, report: ReviewedJournalExport, accounts: dict) -> list[str]:
    """Nonposting points and their full source/audit context add no entry totals."""
    if not report.dated_values:
        return []
    workbook["Scope"].append(
        (
            "Dated value metadata",
            "Nonposting points filtered by value date, including superseded/withdrawn history. Creation/withdrawal "
            "dates do not add money. Current points can conflict; values and total/component scopes are never summed "
            "into entries, balances or certified net worth.",
        )
    )
    _sheet(
        workbook,
        "Dated Values",
        (
            "Value ID",
            "Account ID",
            "Account name",
            "Value date",
            "Origin",
            "Tracking scope",
            "Reviewed debit minor units",
            "State",
            "Reference",
            "Reason",
            "Corrects value",
            "Superseded by",
            "Withdrawal ID",
            "Created at",
            "Version",
            "Conflicting value acknowledged",
            "Source review changed since recording",
        ),
        [
            (
                value.value_id,
                value.account_id,
                accounts[value.account_id].name,
                value.value_date.isoformat(),
                value.origin,
                value.tracking_scope,
                str(value.amount_minor),
                value.state,
                value.reference,
                value.reason,
                value.corrects_value_id,
                value.superseded_by_value_id,
                value.withdrawal.withdrawal_id if value.withdrawal else None,
                value.created_at,
                value.version,
                value.allow_conflict,
                value.source_review_changed,
            )
            for value in report.dated_values
        ],
    )
    _sheet(
        workbook,
        "Dated Value Withdrawals",
        ("Withdrawal ID", "Value ID", "Account ID", "Prior value version", "Reason", "Created at", "Version"),
        [
            (
                row.withdrawal_id,
                row.value_id,
                row.account_id,
                row.prior_version,
                row.reason,
                row.created_at,
                row.version,
            )
            for row in report.dated_value_withdrawals
        ],
    )
    names = ["Dated Values", "Dated Value Withdrawals"]
    source_values = tuple(value for value in report.dated_values if value.source_proof is not None)
    if source_values:
        _sheet(
            workbook,
            "Source Value Proofs",
            (
                "Value ID",
                "Source SHA-256",
                "Evidence SHA-256",
                "Definition SHA-256",
                "Source section ID",
                "Parser ID",
                "Definition revision",
                "Source section identity",
                "Identity form",
                "Financial kind",
                "Tracking scope",
                "Sign rule",
                "Extracted closing minor units",
                "Extracted closing raw text",
                "Closing provenance",
                "Source endpoint",
                "Endpoint raw text",
                "Endpoint provenance",
                "Captured authored review JSON",
            ),
            [
                (
                    value.value_id,
                    proof.source_sha256,
                    proof.evidence_sha256,
                    proof.definition_sha256,
                    proof.section_id,
                    proof.parser_id,
                    proof.definition_revision,
                    proof.source_identity,
                    proof.source_identity_form,
                    proof.financial_kind,
                    proof.tracking_scope,
                    proof.sign_rule,
                    str(proof.closing.minor),
                    proof.closing.raw,
                    proof.closing.provenance,
                    proof.value_date.iso,
                    proof.value_date.raw,
                    proof.value_date.provenance,
                    proof.review_annotation.model_dump_json() if proof.review_annotation else None,
                )
                for value in source_values
                for proof in (value.source_proof,)
            ],
        )
        _sheet(
            workbook,
            "Value Source Locations",
            ("Value ID", "Source field", "Location ordinal", "Exact location JSON"),
            [
                (
                    value.value_id,
                    field,
                    ordinal,
                    location.model_dump_json(),
                )
                for value in source_values
                for field, locations in (
                    ("closing", value.source_proof.closing.locations),
                    ("endpoint", value.source_proof.value_date.locations),
                )
                for ordinal, location in enumerate(locations, start=1)
            ],
        )
        names.extend(("Source Value Proofs", "Value Source Locations"))
    return names


def _resolution_metadata(workbook: Workbook, report: ReviewedJournalExport) -> list[str]:
    names = []
    if not (
        report.resolution_items
        or report.origination_events
        or report.zero_reviews
        or report.tangible_asset_value_history
        or report.asset_acquisitions
    ):
        return names
    workbook["Scope"].append(
        (
            "Resolution and acquisition history",
            "Resolution and value decision histories cover the full profile independently of the selected journal period. "
            "Asset Purchase History is scoped to the selected accounting period; a referenced original acquisition may fall outside it. "
            "Matching and acquisition status are current, not an inferred historical state. "
            "Each posted source leg retains its own date; links add no money. Zero reviews and asset value estimates create no journal entries. "
            "Acquisition movements do not establish an unknown prior opening. Asset acquisition values and subsequent valuations are distinct.",
        )
    )
    if report.resolution_items:
        _sheet(
            workbook,
            "Resolution Legs",
            (
                "Event ID",
                "Kind",
                "Source rows",
                "Source SHA-256",
                "Account",
                "Captured account name",
                "Accounting date",
                "Accounting date provenance",
                "All component accounting dates / provenance",
                "Gross minor units",
                "Direction",
                "Current status",
                "Reason",
                "Entry keys",
                "Version",
                "Expected receipt account",
            ),
            [
                (
                    item.id,
                    item.kind,
                    "\n".join(item.row_ids),
                    item.source_sha256,
                    item.account_id,
                    item.account_name,
                    item.posting_date,
                    item.date_provenance,
                    "\n".join(f"{day} ({provenance})" for day, provenance in item.source_dates),
                    str(item.gross_minor),
                    item.direction,
                    item.status,
                    item.reason,
                    "\n".join(item.entry_keys),
                    item.version,
                    item.expected_destination_account_id,
                )
                for item in report.resolution_items
            ],
        )
        names.append("Resolution Legs")
    if report.resolution_links:
        _sheet(
            workbook,
            "Resolution Links",
            ("Link ID", "Outgoing event", "Incoming event", "Current status", "Reason", "Created at", "Version"),
            [
                (
                    link.link_id,
                    link.outgoing_id,
                    link.incoming_id,
                    link.status,
                    link.reason,
                    link.created_at,
                    link.version,
                )
                for link in report.resolution_links
            ],
        )
        names.append("Resolution Links")
    if report.origination_events:
        _sheet(
            workbook,
            "Loan Originations",
            (
                "Event ID",
                "Source row",
                "Source SHA-256",
                "Loan account",
                "Reviewed destination account/category (see mode and entries)",
                "Authored asset allocation / acquisition date",
                "Known total acquisition cost minor units",
                "Printed financed principal minor units",
                "Bank down payment row",
                "Status",
                "Reason",
                "Entry keys",
                "Version",
                "Mode",
                "Borrowing accounting date",
                "Borrowing date provenance",
                "Inspected destination reference",
                "Withdrawal reason",
            ),
            [
                (
                    event.event_id,
                    event.row_id,
                    event.source_sha256,
                    event.account_id,
                    event.destination_account_id,
                    event.acquisition_date.isoformat() if event.acquisition_date is not None else None,
                    str(event.total_acquisition_cost_minor) if event.total_acquisition_cost_minor is not None else None,
                    str(event.principal_minor),
                    event.bank_downpayment_row_id,
                    event.status,
                    event.reason,
                    "\n".join(event.entry_keys),
                    event.version,
                    event.mode,
                    event.effective_date.isoformat(),
                    event.date_provenance,
                    getattr(event, "destination_reference", None),
                    getattr(event, "withdrawal_reason", None),
                )
                for event in report.origination_events
            ],
        )
        names.append("Loan Originations")
    if report.zero_reviews:
        _sheet(
            workbook,
            "Zero Amount Reviews",
            (
                "Revision",
                "Source row",
                "Source SHA-256",
                "Account",
                "Category",
                "Purpose",
                "Action",
                "Prior revision",
                "Reason",
                "Created at",
                "Version",
            ),
            [
                (
                    review.revision_id,
                    review.row_id,
                    review.source_sha256,
                    review.account_id,
                    review.category_id,
                    review.purpose,
                    review.action,
                    review.prior_revision_id,
                    review.reason,
                    review.created_at,
                    review.version,
                )
                for review in report.zero_reviews
            ],
        )
        names.append("Zero Amount Reviews")
    if report.tangible_asset_value_history:
        value_revisions = {
            revision.revision_id: (observation, revision)
            for observation in report.tangible_asset_observations
            for revision in observation.revisions
        }

        def value_status(number):
            pair = value_revisions.get(number)
            if pair is None:
                return (None, "Not supplied in snapshot", None, None, None, None, None, None)
            observation, revision = pair
            return (
                observation.observation_id,
                revision.status,
                revision.prior_revision_id,
                observation.current_revision_id,
                revision.provenance,
                observation.eligible,
                observation.qualification
                + ("; Value review required after purchase return" if observation.valuation_review_required else ""),
                observation.valuation_review_required,
            )

        _sheet(
            workbook,
            "Asset Value History",
            (
                "Revision",
                "Account",
                "Value date",
                "Authored value minor units",
                "Annual value change basis points",
                "Reason",
                "Version",
                "Created at",
                "Observation",
                "Revision status",
                "Prior revision",
                "Current observation revision",
                "Provenance",
                "Observation eligible for valuation",
                "Observation qualification",
                "Value review required after purchase return",
            ),
            [
                (number, account, day, str(amount), rate, reason, version, created, *value_status(number))
                for number, account, day, amount, rate, reason, version, created in report.tangible_asset_value_history
            ],
        )
        names.append("Asset Value History")
        workbook["Scope"].append(
            (
                "Tangible valuation history",
                "All retained observations and revisions are included. Corrected and withdrawn revisions do not drive estimates. "
                "Eligibility describes the observation, not each historical revision; the current eligible point on or before "
                "an estimate date is selected by value date and revision. Ownership and purchase-return qualifications apply separately. "
                "Valuation corrections create no journal entry and do not change purchase cost or ownership.",
            )
        )
    if report.tangible_asset_value_actions:
        _sheet(
            workbook,
            "Asset Value Actions",
            (
                "Action",
                "Observation",
                "Kind",
                "Prior revision",
                "Replacement revision",
                "Reason",
                "Version",
                "Created at",
                "Request",
            ),
            [
                (
                    action.action_id,
                    action.observation_id,
                    action.action,
                    action.prior_revision_id,
                    action.replacement_revision_id,
                    action.reason,
                    action.version,
                    action.created_at,
                    action.request_id,
                )
                for action in report.tangible_asset_value_actions
            ],
        )
        names.append("Asset Value Actions")
    if report.asset_acquisitions:
        _sheet(
            workbook,
            "Asset Purchase History",
            (
                "Acquisition",
                "Journal entry",
                "Asset account",
                "Asset name",
                "Source row",
                "Funding account",
                "Accounting date",
                "Recorded cost minor units",
                "Remaining refundable minor units",
                "Interpretation",
                "Current status",
                "Original acquisition",
                "Cost qualification",
                "Original document SHA-256",
            ),
            [
                (
                    item.acquisition_id,
                    item.entry_key,
                    item.asset_account_id,
                    item.asset_name,
                    item.source_row_id,
                    item.source_account_id,
                    item.accounting_date.isoformat(),
                    str(item.amount_minor),
                    str(item.remaining_minor),
                    item.kind,
                    item.status,
                    item.return_acquisition_id,
                    item.cost_qualification,
                    item.source_sha256,
                )
                for item in report.asset_acquisitions
            ],
        )
        names.append("Asset Purchase History")
    return names


def _destination(destination_path: Path) -> Path:
    destination = destination_path.expanduser()
    if destination.suffix.lower() != ".xlsx":
        raise ReportExportError("report_destination_requires_xlsx")
    if destination.is_symlink():
        raise ReportExportError("report_destination_exists")
    destination = destination.resolve()
    if destination.exists():
        raise ReportExportError("report_destination_exists")
    if not destination.parent.is_dir():
        raise ReportExportError("report_destination_parent_missing")
    return destination


def _publish(workbook: Workbook, destination: Path, expected_sheets: list[str]) -> Path:
    descriptor, partial_name = tempfile.mkstemp(
        prefix=f".{destination.name}.partial.", suffix=".xlsx", dir=destination.parent
    )
    os.close(descriptor)
    partial = Path(partial_name)
    try:
        workbook.save(partial)
        verified = load_workbook(partial, read_only=True, data_only=False)
        try:
            if verified.sheetnames != expected_sheets:
                raise ReportExportError("report_workbook_integrity")
        finally:
            verified.close()
        try:
            os.link(partial, destination)
        except FileExistsError:
            raise ReportExportError("report_destination_exists") from None
        return destination
    finally:
        workbook.close()
        partial.unlink(missing_ok=True)


def write_estimated_net_worth_workbook(report, destination_path: Path) -> Path:
    """Format a frozen estimate snapshot without reading a profile or inventing values."""
    destination = _destination(destination_path)
    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(
        workbook,
        "Scope",
        ("Field", "Value"),
        [
            ("Report", "ParseTrail estimated net worth"),
            ("As of inclusive", report.as_of.isoformat()),
            ("Accounts in selected scope", len(report.rows)),
            ("Accounts without usable amounts", len(report.unknown_account_ids)),
            ("Estimate complete for selected scope", report.complete),
            ("Known subtotal minor units", str(report.known_total_minor)),
            ("Estimated tangible subtotal minor units", str(report.tangible_total_minor)),
            (
                "Basis",
                "Each owned tangible estimate substitutes for its book balance; they are never added together. "
                "Gifts and estimates create no purchase, income or cash movement. Disposed holdings contribute zero "
                "from their effective date without asserting a zero former valuation.",
            ),
            (
                "Unknowns and coverage",
                "Blank amounts are unknown, not zero. Known subtotal is incomplete when any selected account lacks "
                "a usable amount. Pending activity and coverage may also make the estimate incomplete. "
                "Estimates and reviewed book positions retain row qualifications; this is not "
                "certified complete net worth or bank reconciliation.",
            ),
            ("Precision", "Signed integer minor-unit text preserves exact USD contributions."),
        ],
    )
    _sheet(
        workbook,
        "Estimated Positions",
        ("Account", "Name", "Kind", "Signed contribution minor units", "Basis", "Qualification"),
        [
            (
                row.account_id,
                row.account_name,
                row.kind,
                str(row.amount_minor) if row.amount_minor is not None else None,
                row.basis,
                row.qualification,
            )
            for row in report.rows
        ],
    )
    return _publish(workbook, destination, ["Scope", "Estimated Positions"])


def write_reviewed_journal_workbook(report: ReviewedJournalExport, destination_path: Path) -> Path:
    """Write active reviewed entry rows, exact posting lines, provenance and scope."""
    destination = _destination(destination_path)
    accounts = {account.id: account for account in report.accounts}
    source_rows = dict(report.source_rows)
    derived_sources = {
        link.derived_observation_id: link
        for link in report.loan_source_links
        if link.derived_observation_id is not None
    }
    entries = []
    postings = []
    allocations = []
    derived_allocations = []
    for entry in report.entries:
        expense_minor = sum(
            posting.amount_minor
            for posting in entry.postings
            if accounts[posting.account_id].kind == "expense" and accounts[posting.account_id].role == "category"
        )
        income_minor = -sum(
            posting.amount_minor
            for posting in entry.postings
            if accounts[posting.account_id].kind == "income" and accounts[posting.account_id].role == "category"
        )
        entries.append(
            (
                entry.key,
                entry.event_id,
                entry.posting_date.isoformat(),
                entry.description,
                entry.origin,
                entry.reason,
                expense_minor / 100,
                str(expense_minor),
                income_minor / 100,
                str(income_minor),
            )
        )
        for line_number, posting in enumerate(entry.postings, start=1):
            account = accounts[posting.account_id]
            postings.append(
                (
                    entry.key,
                    entry.posting_date.isoformat(),
                    line_number,
                    account.id,
                    account.name,
                    account.kind,
                    posting.amount_minor / 100,
                    str(posting.amount_minor),
                )
            )
            for allocation in posting.allocations:
                if allocation.observation_id in derived_sources:
                    link = derived_sources[allocation.observation_id]
                    if link.entry_key != entry.key or link.account_id != posting.account_id:
                        raise ReportExportError("loan_allocation_source_mismatch")
                    derived_allocations.append(
                        (
                            entry.key,
                            line_number,
                            allocation.observation_id,
                            link.row_id,
                            link.source_sha256,
                            allocation.amount_minor / 100,
                            str(allocation.amount_minor),
                            f"{link.proof.parser_id}: printed principal x {link.proof.sign_factor}",
                        )
                    )
                    continue
                if allocation.observation_id not in source_rows:
                    raise ReportExportError("allocation_source_missing")
                allocations.append(
                    (
                        entry.key,
                        line_number,
                        allocation.observation_id,
                        source_rows[allocation.observation_id],
                        allocation.amount_minor / 100,
                        str(allocation.amount_minor),
                    )
                )
    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(
        workbook,
        "Scope",
        ("Field", "Value"),
        [
            ("Report", "ParseTrail 2.0 active reviewed journal"),
            ("From inclusive", report.start.isoformat()),
            ("To exclusive", report.end.isoformat()),
            ("Active reviewed entries", len(report.entries)),
            ("Posting lines", len(postings)),
            ("Unreviewed journal entries excluded in period", report.excluded_unreviewed_entries),
            ("Opening entries excluded in period", report.excluded_opening_entries),
            (
                "Activity source rows without full allocation, whole profile",
                report.activity_rows_without_full_allocation,
            ),
            ("Sources with incomplete activity, whole profile", report.sources_with_incomplete_activity),
            ("Corrections to original entries posted in period", len(report.corrections)),
            ("Retirements of original entries posted in period", len(report.retirements)),
            ("Transfer corrections affecting original events in period", len(report.transfer_actions)),
            ("Source interpretation withdrawals/repairs in period", len(report.source_actions)),
            ("Posted repeat repairs in period", len(report.repeat_repairs)),
            ("Correction presentation", "Superseded entries and reversals are omitted from active rows."),
            (
                "Retirement presentation",
                "Retired originals and their inverses are omitted; links retain history without a replacement.",
            ),
            ("Precision", "USD columns are for display; minor-unit text columns preserve exact values."),
            ("Coverage", "Source rows can overlap; these rows do not prove complete transaction coverage."),
            ("Balances", "This export does not establish reconciled balances or certified cash flow."),
            ("Openings", "Opening positions are not transaction rows and are excluded from this workbook."),
            (
                "Ordinary expense and income columns",
                "Category accounts only. Noncash disposition costs, sale proceeds and insurance recovery remain "
                "in full Posting Lines and asset history, separately from ordinary spending and earned income.",
            ),
        ],
    )
    _sheet(
        workbook,
        "Reviewed Entries",
        (
            "Entry key",
            "Event ID",
            "Posting date",
            "Description",
            "Origin",
            "Review reason",
            "Ordinary expense USD",
            "Ordinary expense minor units",
            "Ordinary income USD",
            "Ordinary income minor units",
        ),
        entries,
    )
    _sheet(
        workbook,
        "Posting Lines",
        (
            "Entry key",
            "Posting date",
            "Line",
            "Account ID",
            "Account name",
            "Account kind",
            "Signed USD",
            "Signed minor units",
        ),
        postings,
    )
    _sheet(
        workbook,
        "Source Allocations",
        ("Entry key", "Posting line", "Source row ID", "Source SHA-256", "Signed USD", "Signed minor units"),
        allocations,
    )
    _sheet(
        workbook,
        "Corrections",
        ("Original key", "Reversal key", "Replacement key", "Reason", "Created at"),
        [
            (
                correction.original_key,
                correction.reversal_key,
                correction.replacement_key,
                correction.reason,
                correction.created_at,
            )
            for correction in report.corrections
        ],
    )
    _sheet(
        workbook,
        "Retirements",
        ("Original key", "Reversal key", "Reason", "Created at"),
        [(row.original_key, row.reversal_key, row.reason, row.created_at) for row in report.retirements],
    )
    _sheet(
        workbook,
        "Transfer Reviews",
        ("Original event", "Action", "Replacement event", "Reason", "Created at"),
        [
            (row.event_id, row.action, row.replacement_event_id, row.reason, row.created_at)
            for row in report.transfer_actions
        ],
    )
    _sheet(
        workbook,
        "Source Reviews",
        ("Action", "Source row", "Original entry", "Inverse entry", "Kind", "Reason", "Created at"),
        [
            (row.action_id, row.row_id, row.entry_key, row.reversal_key, row.kind, row.reason, row.created_at)
            for row in report.source_actions
        ],
    )
    _sheet(
        workbook,
        "Repeat Repairs",
        (
            "Repair",
            "Retained row",
            "Supporting row",
            "Retained entry",
            "Retired entry",
            "Inverse",
            "Occurrence review",
            "Reason",
            "Created at",
        ),
        [
            (
                row.repair_id,
                row.retained_row_id,
                row.redundant_row_id,
                row.retained_entry_key,
                row.redundant_entry_key,
                row.reversal_key,
                row.review_revision_id,
                row.reason,
                row.created_at,
            )
            for row in report.repeat_repairs
        ],
    )
    expected_sheets = [
        "Scope",
        "Reviewed Entries",
        "Posting Lines",
        "Source Allocations",
        "Corrections",
        "Retirements",
        "Transfer Reviews",
        "Source Reviews",
        "Repeat Repairs",
    ]
    if report.settlements:
        workbook["Scope"].append(
            (
                "Settlement metadata",
                "Full reviewed manifests whose original entry dates intersect this period; may include retired events "
                "and out-of-period legs. Metadata adds no money to active reviewed rows. Remaining clearing is after "
                "all reviewed receipts, not a period-end clearing position.",
            )
        )
        _sheet(
            workbook,
            "Settlement Events",
            (
                "Event ID",
                "Status",
                "Kind",
                "Outgoing row",
                "Sent principal minor units",
                "Received gross minor units",
                "Remaining clearing minor units",
                "Review reason",
                "Created at",
                "Version",
                "Replacement event",
                "Action reason",
                "Original entry references",
                "Expected owned destination ID",
                "Expected reviewed name",
                "Expected kind",
                "Expected tracking scope",
                "Ownership acknowledged",
                "Ownership review reference",
                "Expectation qualification",
            ),
            [
                (
                    event.event_id,
                    event.status,
                    event.settlement.kind,
                    event.settlement.outgoing.row_id,
                    str(event.settlement.sent_principal_minor),
                    str(event.settlement.received_gross_minor),
                    str(event.settlement.residual_minor),
                    event.reason,
                    event.created_at,
                    event.version,
                    event.replacement_event_id,
                    event.action_reason,
                    "\n".join(event.entry_keys),
                    event.settlement.expected_destination.account_id if event.settlement.expected_destination else None,
                    event.settlement.expected_destination.account_name
                    if event.settlement.expected_destination
                    else None,
                    event.settlement.expected_destination.account_kind
                    if event.settlement.expected_destination
                    else None,
                    event.settlement.expected_destination.tracking_scope
                    if event.settlement.expected_destination
                    else None,
                    event.settlement.expected_destination.ownership_confirmed
                    if event.settlement.expected_destination
                    else None,
                    event.settlement.expected_destination.reference if event.settlement.expected_destination else None,
                    "Authored ownership expectation; no receipt evidence or destination posting"
                    if event.settlement.expected_destination
                    else None,
                )
                for event in report.settlements
            ],
        )
        _sheet(
            workbook,
            "Settlement Legs",
            (
                "Event ID",
                "Status",
                "Leg",
                "Source row",
                "Source SHA-256",
                "Account ID",
                "Account name",
                "Account kind",
                "Accounting date",
                "Date provenance",
                "Raw signed source minor units",
                "Reviewed transfer portion minor units",
                "Tracking scope",
                "Source description known",
            ),
            [
                (
                    event.event_id,
                    event.status,
                    "outgoing" if index == 0 else "receipt",
                    movement.row_id,
                    movement.source_sha256,
                    movement.account_id,
                    movement.account_name,
                    movement.account_kind,
                    movement.posting_date,
                    movement.date_provenance,
                    str(movement.amount_minor),
                    str(
                        event.settlement.sent_principal_minor
                        if index == 0
                        else movement.amount_minor
                        + sum(fee.amount_minor for fee in event.settlement.fees_for(movement.row_id))
                    ),
                    movement.tracking_scope,
                    movement.source_description_known,
                )
                for event in report.settlements
                for index, movement in enumerate(event.settlement.movements)
            ],
        )
        _sheet(
            workbook,
            "Settlement Fees",
            (
                "Event ID",
                "Status",
                "Source row",
                "Accounting date",
                "Expense category ID",
                "Category name",
                "Exact fee minor units",
                "Source/review reference",
                "Allocation reason",
            ),
            [
                (
                    event.event_id,
                    event.status,
                    fee.source_row_id,
                    next(
                        movement.posting_date
                        for movement in event.settlement.movements
                        if movement.row_id == fee.source_row_id
                    ),
                    fee.category_id,
                    accounts[fee.category_id].name,
                    str(fee.amount_minor),
                    fee.reference,
                    fee.reason,
                )
                for event in report.settlements
                for fee in event.settlement.fees
            ],
        )
        expected_sheets.extend(("Settlement Events", "Settlement Legs", "Settlement Fees"))
    expected_sheets.extend(_loan_metadata(workbook, report, derived_allocations))
    expected_sheets.extend(_value_metadata(workbook, report, accounts))
    expected_sheets.extend(_resolution_metadata(workbook, report))
    expected_sheets.extend(_consolidation_metadata(workbook, report))
    expected_sheets.extend(_guided_loan_metadata(workbook, report))
    expected_sheets.extend(_asset_event_metadata(workbook, report))
    return _publish(workbook, destination, expected_sheets)
