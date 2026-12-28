"""Deterministic financial snapshot: the single source of numeric truth for the coach (pure)."""

from collections import defaultdict
from datetime import date, timedelta

from finance_coach.domain.enums import NEEDS, NON_SPEND, WANTS, Category
from finance_coach.domain.periods import effective_as_of, month_bounds, period_of, previous_periods
from finance_coach.domain.schemas import (
    AnomalyBrief,
    CategoryBreakdown,
    FinancialSnapshot,
    Metric,
    MonthlyTrendPoint,
    ProfileData,
    RecurringItem,
)
from finance_coach.domain.views import TxnView
from finance_coach.services.aggregation import (
    baseline_average,
    category_net_spend,
    income_total,
    periods_with_data,
    project_month_end,
)
from finance_coach.services.normalization import slugify
from finance_coach.services.recurring import detect_recurring

_TREND_MONTHS = 6
_ACTIVE_RECURRING_DAYS = 40


def _label(category: Category) -> str:
    return category.value.replace("_", " ").title()


class _MetricBuilder:
    """Collects metrics with consistent rounding and units."""

    def __init__(self, currency: str) -> None:
        self.currency = currency
        self.items: list[Metric] = []

    def money(self, id_: str, label: str, value: float) -> None:
        self.items.append(Metric(id=id_, label=label, value=round(value, 2), unit=self.currency))

    def pct(self, id_: str, label: str, value: float) -> None:
        self.items.append(Metric(id=id_, label=label, value=round(value, 1), unit="%"))

    def count(self, id_: str, label: str, value: float) -> None:
        self.items.append(Metric(id=id_, label=label, value=round(value), unit="count"))


def build_snapshot(
    txns: list[TxnView],
    *,
    period: str,
    today: date,
    currency: str,
    budgets: dict[Category, float],
    profile: ProfileData,
    anomalies: list[AnomalyBrief],
) -> FinancialSnapshot:
    """Compute every metric the UI and the coach can use for ``period``."""
    start, end = month_bounds(period)
    as_of = effective_as_of(period, today)
    days_in_month = (end - start).days + 1
    days_elapsed = (as_of - start).days + 1
    is_partial = as_of < end
    available = periods_with_data(txns)
    prior = previous_periods(period, 3)

    spend_by_cat = category_net_spend(txns, start, as_of)
    counts: dict[Category, int] = defaultdict(int)
    merchant_spend: dict[str, float] = defaultdict(float)
    for t in txns:
        if start <= t.booked_on <= as_of:
            counts[t.category] += 1
            if t.amount < 0 and t.category not in NON_SPEND:
                merchant_spend[t.merchant] += t.spend

    income = income_total(txns, start, as_of)
    savings_transfers = spend_by_cat.get(Category.SAVINGS, 0.0)
    spending_cats = [c for c in Category if c not in NON_SPEND]
    total_spend = sum(spend_by_cat.get(c, 0.0) for c in spending_cats)

    m = _MetricBuilder(currency)
    breakdown: list[CategoryBreakdown] = []
    projected_total = 0.0
    for cat in spending_cats:
        spend = spend_by_cat.get(cat, 0.0)
        budget = budgets.get(cat)
        avg = baseline_average(txns, cat, prior, available)
        if spend <= 0 and not budget and not avg:
            continue
        projected = project_month_end(spend, cat, days_elapsed, days_in_month, avg)
        projected_total += projected
        used_pct = spend / budget * 100 if budget else None
        change = (projected - avg) / avg * 100 if avg else None
        breakdown.append(
            CategoryBreakdown(
                category=cat,
                spend=round(spend, 2),
                transactions=counts.get(cat, 0),
                budget=budget,
                budget_used_pct=None if used_pct is None else round(used_pct, 1),
                projected=round(projected, 2),
                avg_prev_3m=None if avg is None else round(avg, 2),
                change_vs_avg_pct=None if change is None else round(change, 1),
            )
        )
        name = _label(cat)
        m.money(f"spend_{cat.value}", f"{name} spend to date", spend)
        if is_partial:
            m.money(f"projected_{cat.value}", f"{name} projected month-end spend", projected)
        if budget:
            m.money(f"budget_{cat.value}", f"{name} monthly budget", budget)
            m.pct(f"budget_used_pct_{cat.value}", f"{name} budget used", used_pct or 0.0)
            if projected > budget:
                m.money(f"over_budget_{cat.value}", f"{name} projected amount over budget", projected - budget)
        if avg:
            m.money(f"avg3m_{cat.value}", f"{name} 3-month average", avg)
            m.pct(f"change_vs_avg_pct_{cat.value}", f"{name} change vs 3-month average", change or 0.0)
    breakdown.sort(key=lambda b: b.projected, reverse=True)

    total_budget = sum(budgets.get(c, 0.0) for c in spending_cats)
    m.money("total_income", "Income received", income)
    m.money("total_spend", "Total spending to date (excl. savings transfers)", total_spend)
    if is_partial:
        m.money("projected_total_spend", "Projected month-end spending", projected_total)
    if total_budget:
        m.money("total_budget", "Total monthly budget", total_budget)
    m.money("savings_transfers", "Transfers to savings/investments", savings_transfers)
    m.money("net_cashflow", "Income minus spending and savings transfers", income - total_spend - savings_transfers)
    if income > 0:
        needs = sum(spend_by_cat.get(c, 0.0) for c in NEEDS)
        wants = sum(spend_by_cat.get(c, 0.0) for c in WANTS)
        m.pct("savings_rate_pct", "Savings rate (income not spent)", (income - total_spend) / income * 100)
        m.pct("needs_pct", "Needs as % of income (50/30/20 rule)", needs / income * 100)
        m.pct("wants_pct", "Wants as % of income (50/30/20 rule)", wants / income * 100)
    m.pct("savings_goal_pct", "Savings goal", profile.savings_goal_pct)

    # Savings opportunities: 20% cut on the three largest discretionary categories.
    wants_ranked = sorted((b for b in breakdown if b.category in WANTS and b.projected > 0), key=lambda b: -b.projected)
    for b in wants_ranked[:3]:
        m.money(
            f"cut20_saving_{b.category.value}",
            f"Monthly saving if {_label(b.category)} is cut by 20%",
            b.projected * 0.2,
        )

    for merchant, value in sorted(merchant_spend.items(), key=lambda kv: -kv[1])[:5]:
        m.money(f"merchant_spend_{slugify(merchant)}", f"Spend at {merchant} this month", value)

    recurring_items: list[RecurringItem] = []
    for series in detect_recurring(t for t in txns if t.booked_on <= as_of):
        if series.last.booked_on >= as_of - timedelta(days=_ACTIVE_RECURRING_DAYS):
            recurring_items.append(
                RecurringItem(
                    merchant=series.merchant,
                    category=series.category,
                    last_amount=round(series.last.spend, 2),
                    last_date=series.last.booked_on,
                    occurrences=len(series.txns),
                )
            )
    recurring_items.sort(key=lambda r: -r.last_amount)
    m.money("recurring_monthly_total", "Recurring monthly charges", sum(r.last_amount for r in recurring_items))
    m.count(
        "subscriptions_count",
        "Active subscriptions",
        sum(1 for r in recurring_items if r.category == Category.SUBSCRIPTIONS),
    )
    m.count("anomalies_open_count", "Open unusual-spending alerts", len(anomalies))
    m.count("days_elapsed", "Days elapsed in month", days_elapsed)
    m.count("days_in_month", "Days in month", days_in_month)

    trend: list[MonthlyTrendPoint] = []
    for p in reversed([period, *previous_periods(period, _TREND_MONTHS - 1)]):
        if p not in available:
            continue
        p_start, p_end = month_bounds(p)
        p_end = min(p_end, as_of) if p == period_of(as_of) else p_end
        cats = category_net_spend(txns, p_start, p_end)
        trend.append(
            MonthlyTrendPoint(
                period=p,
                income=round(income_total(txns, p_start, p_end), 2),
                spend=round(sum(v for c, v in cats.items() if c not in NON_SPEND), 2),
                savings_transfers=round(cats.get(Category.SAVINGS, 0.0), 2),
            )
        )

    return FinancialSnapshot(
        period=period,
        as_of=as_of,
        currency=currency,
        is_partial_month=is_partial,
        days_elapsed=days_elapsed,
        days_in_month=days_in_month,
        metrics=m.items,
        categories=breakdown,
        trend=trend,
        recurring=recurring_items,
        anomalies=anomalies,
    )
