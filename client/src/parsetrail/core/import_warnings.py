"""Import preview interrupts only for explicit financial defects.

Unfamiliar document content and absent verification are retained information.
Automatic financial actions use their separate conservative source guard.
"""

from __future__ import annotations

from dataclasses import replace

from parsetrail.core.source_evidence import SourceEvidence, StatementPayload
from parsetrail.core.source_quality import (
    MAX_WARNING_LOCATIONS as MAX_WARNING_LOCATIONS,
)
from parsetrail.core.source_quality import (
    ImportWarning as ImportWarning,
)
from parsetrail.core.source_quality import (
    WarningClassification as WarningClassification,
)
from parsetrail.core.source_quality import (
    source_quality_findings,
)

# Explicit semantics, never severity inferred from a substring in a code.
# Most activity/ambiguity defects already refuse admission upstream; naming
# them here also preserves their meaning if an adapter retains one as a finding.
_REVIEW_DEFECT_MESSAGES = {
    "source_balance_mismatch": "Printed opening plus extracted changes does not equal closing",
    "source_total_mismatch": "A printed financial total disagrees with extracted activity",
    "incomplete_activity_row": "An identified transaction row is missing required financial fields",
    "unresolved_dated_table_row": "An identified dated transaction row could not be extracted",
    "ambiguous_row_amount": "A transaction amount has conflicting interpretations",
    "ambiguous_transaction_date": "A transaction date has conflicting interpretations",
}
_INFORMATION_MESSAGES = {
    "unclassified_monetary_line": "Additional amount-bearing source content is retained without interpretation",
    "money_unresolved": "Additional amount-bearing source content is retained without interpretation",
    "unresolved_after_stop": "Additional content after the activity table is retained without interpretation",
    "dated_unresolved": "Additional dated source content is retained without interpretation",
    "hsa_exterior_unclassified": "Additional content outside the cash table is retained without interpretation",
    "summary_window_unclassified": "Additional summary content is retained without interpretation",
    "summary_window_tail_unclassified": "Additional content after the summary is retained without interpretation",
    "summary_extra_column": "An additional summary column is retained without interpretation",
}


def evidence_import_warnings(evidence: SourceEvidence) -> tuple[ImportWarning, ...]:
    """Project findings into preview policy without changing source evidence."""
    collected = {}
    seen_codes = set()

    def add(warning):
        key = (warning.code, warning.classification, warning.message)
        seen_codes.add(warning.code)
        previous = collected.get(key)
        if previous is None:
            collected[key] = replace(warning, locations=tuple(dict.fromkeys(warning.locations))[:MAX_WARNING_LOCATIONS])
            return
        locations = tuple(dict.fromkeys((*previous.locations, *warning.locations)))[:MAX_WARNING_LOCATIONS]
        collected[key] = replace(
            previous, locations=locations, occurrence_count=previous.occurrence_count + warning.occurrence_count
        )

    for finding in source_quality_findings(evidence):
        if evidence.payload.kind == "structured_export" and finding.code == "no_activity_captured":
            add(
                replace(
                    finding,
                    classification="informational",
                    message="No ordinary cash/card rows are eligible for review; other parsed source records are retained",
                )
            )
            continue
        # The shared conservative guard combines optional running balances and
        # required financial amounts. Preview distinguishes them below.
        if finding.code == "source_amount_unknown":
            continue
        if finding.code in _REVIEW_DEFECT_MESSAGES:
            add(
                replace(
                    finding,
                    classification="requires_review",
                    message=finding.message
                    if finding.code == "source_balance_mismatch"
                    else _REVIEW_DEFECT_MESSAGES[finding.code],
                )
            )
            continue
        message = _INFORMATION_MESSAGES.get(finding.code)
        if message is None:
            message = (
                "Additional source detail is retained without interpretation"
                if finding.classification == "requires_review"
                and finding.code
                not in {"no_activity_captured", "source_balance_check_unavailable", "source_balance_check_unverified"}
                else finding.message
            )
        add(replace(finding, classification="informational", message=message))

    payload = evidence.payload
    rows = (
        tuple(row for account in payload.accounts for row in account.rows)
        if isinstance(payload, StatementPayload)
        else payload.rows
    )
    for row in rows:
        fallback = tuple(fragment.location for fragment in row.fragments)
        for value in (row.amount, *(part.amount for part in row.components)):
            if value.provenance == "unknown" or value.minor is None:
                add(
                    ImportWarning(
                        "source_amount_unknown",
                        "requires_review",
                        "A required transaction amount is unknown",
                        value.locations or fallback,
                    )
                )
        if row.date.iso is None or row.date.provenance == "unknown":
            add(
                ImportWarning(
                    "source_date_unknown",
                    "requires_review",
                    "A required transaction date is unknown",
                    row.date.locations or fallback,
                )
            )
        value = row.running_balance
        if value is not None and (value.provenance == "unknown" or value.minor is None):
            add(
                ImportWarning(
                    "source_running_balance_unknown",
                    "informational",
                    "An optional running balance is unavailable",
                    value.locations or fallback,
                )
            )

    # Concrete retained defects are explicit even if the conservative inventory
    # has no generic rule for their names. Do not infer a transaction from a
    # dated or monetary exterior line; those remain information.
    for disposition in payload.dispositions:
        if disposition.code in _REVIEW_DEFECT_MESSAGES and disposition.code not in seen_codes:
            matching = tuple(item for item in payload.dispositions if item.code == disposition.code)
            add(
                ImportWarning(
                    disposition.code,
                    "requires_review",
                    _REVIEW_DEFECT_MESSAGES[disposition.code],
                    tuple(dict.fromkeys(item.location for item in matching))[:MAX_WARNING_LOCATIONS],
                    len(matching),
                )
            )
    return tuple(collected.values())
