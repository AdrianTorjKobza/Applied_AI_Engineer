"""Shared aggregation helpers used by both metrics and anomaly detection (pure)."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from finance_coach.domain.enums import Category
from finance_coach.domain.periods import month_bounds, period_of
from finance_coach.domain.views import TxnView

# Mostly fixed monthly costs: linear projection would wildly over-estimate them
# (e.g. rent paid on the 1st), so we project them as max(actual, recent average).
FIXED_COST_CATEGORIES: frozenset[Category] = frozenset(
    {Category.HOUSING, Category.UTILITIES, Category.SUBSCRIPTIONS, Category.EDUCATION, Category.FEES}
)


def category_net_spend(txns: Iterable[TxnView], start: date, end: date) -> dict[Category, float]:
    """Net outflow per category within ``[start, end]`` (refunds reduce spend, floor 0)."""
    totals: dict[Category, float] = defaultdict(float)
    for t in txns:
        if start <= t.booked_on <= end:
            totals[t.category] += -t.amount
    return {cat: max(value, 0.0) for cat, value in totals.items()}


def income_total(txns: Iterable[TxnView], start: date, end: date) -> float:
    """Sum of inflows categorized as income within ``[start, end]``."""
    return sum(t.amount for t in txns if start <= t.booked_on <= end and t.category == Category.INCOME and t.amount > 0)


def periods_with_data(txns: Iterable[TxnView]) -> set[str]:
    """All periods that contain at least one transaction."""
    return {period_of(t.booked_on) for t in txns}


def baseline_average(
    txns: list[TxnView], category: Category, prior_periods: list[str], available: set[str]
) -> float | None:
    """Average monthly spend of ``category`` over prior periods that have data (None if <2)."""
    usable = [p for p in prior_periods if p in available]
    if len(usable) < 2:
        return None
    total = 0.0
    for p in usable:
        start, end = month_bounds(p)
        total += category_net_spend(txns, start, end).get(category, 0.0)
    return total / len(usable)


def project_month_end(
    spend: float, category: Category, days_elapsed: int, days_in_month: int, baseline: float | None
) -> float:
    """Project month-end spend for a partially elapsed month."""
    if days_elapsed >= days_in_month:
        return spend
    if category in FIXED_COST_CATEGORIES:
        return max(spend, baseline or spend)
    return spend * days_in_month / max(days_elapsed, 1)
