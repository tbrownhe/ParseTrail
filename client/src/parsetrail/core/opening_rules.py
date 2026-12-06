"""Pure source-opening policy shared by scoped and profile-wide readers."""


def earliest_source_opening(financial, bound, reviews):
    """bound: (source, start, scope, parser, opening_minor, provenance)."""
    from parsetrail.core.cash_source_policy import admitted_statement_scope
    from parsetrail.core.profile_store import EarliestSourceOpening

    if not bound:
        return EarliestSourceOpening(
            financial.id, financial.name, financial.kind, 0, None, (), None, ("no_bound_statement",)
        )
    if any(row[1] is None for row in bound):
        return EarliestSourceOpening(
            financial.id,
            financial.name,
            financial.kind,
            len(bound),
            None,
            tuple(sorted({row[0] for row in bound})),
            None,
            ("unknown_source_period", "source_timing_unreviewed"),
        )
    earliest = min(row[1] for row in bound)
    tied = tuple(row for row in bound if row[1] == earliest)
    blockers = []
    if any(not admitted_statement_scope(row[3], row[2], financial.kind, financial.tracking_scope) for row in tied):
        blockers.append("non_account_total_scope")
    if any(row[4] is None or row[5] != "observed" for row in tied):
        blockers.append("printed_opening_unavailable")
    amounts = {row[4] for row in tied if row[5] == "observed"}
    if len(amounts) > 1:
        blockers.append("conflicting_earliest_openings")
    if len(tied) != len({row[0] for row in tied}):
        blockers.append("duplicate_earliest_source_sections")
    amount = next(iter(amounts)) if not blockers and len(amounts) == 1 else None
    by_source = {review.source_sha256: review for review in reviews}
    if any(
        (review := by_source.get(row[0])) is None or review.opening_origin != "reported" or not review.timing_confirmed
        for row in tied
    ):
        blockers.append("source_timing_unreviewed")
    return EarliestSourceOpening(
        financial.id,
        financial.name,
        financial.kind,
        len(bound),
        earliest,
        tuple(sorted({row[0] for row in tied})),
        amount,
        tuple(blockers),
    )
