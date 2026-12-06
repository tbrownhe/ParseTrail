"""Exact presentation-only date/amount distances shared by contextual searches."""

from fractions import Fraction


def comparison_costs(source_date, amount_minor, reference_date, reference_amount_minor, *, date_scale_days):
    days = (source_date - reference_date).days if source_date is not None else None
    gap = (
        abs(abs(amount_minor) - abs(reference_amount_minor))
        if amount_minor is not None and reference_amount_minor is not None
        else None
    )
    relative = Fraction(gap, max(abs(amount_minor), abs(reference_amount_minor), 1)) if gap is not None else Fraction(1)
    date_cost = Fraction(abs(days), abs(days) + date_scale_days) if days is not None else Fraction(1)
    return days, gap, relative + date_cost
