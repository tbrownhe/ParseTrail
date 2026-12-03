"""Finite source labels for loan-review navigation, never posting authority."""

MOHELA_PARSERS = frozenset({"mohela_account_history_export", "mohela_detailed_export"})


def guided_resolution_supported(parser_id, description):
    """Finite navigation capability; posting still requires the complete proof."""
    return parser_id in MOHELA_PARSERS and activity_kind(parser_id, description) in {"payment", "disbursement"}


def activity_kind(parser_id, description):
    label = (description or "").strip().casefold()
    if parser_id in MOHELA_PARSERS:
        return {
            "payment": "payment",
            "disbursement": "disbursement",
            "capitalized interest": "capitalization",
        }.get(label, "unsupported")
    if parser_id == "pdf_capitaloneauto_202402" and label == "amount financed":
        return "origination"
    return "payment"


def unreviewed_status(parser_id, description):
    return {
        "payment": "Unreviewed loan payment",
        "disbursement": "Unreviewed loan disbursement",
        "capitalization": "Unreviewed interest capitalization · requires loan-specific review",
    }.get(activity_kind(parser_id, description), "Unreviewed loan activity · unsupported evidence")
