"""Deterministic, explainable anomaly detectors (pure functions, no LLM, no DB).

Each detector returns :class:`AnomalyCandidate` objects with a stable ``fingerprint`` so
re-scans update existing findings instead of duplicating them.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise
from statistics import median
from typing import Any

from finance_coach.core.config import Settings
from finance_coach.domain.enums import NON_SPEND, AnomalyType, Category
from finance_coach.domain.periods import effective_as_of, month_bounds, period_of, previous_periods
from finance_coach.domain.views import TxnView
from finance_coach.services.aggregation import (
    baseline_average,
    category_net_spend,
    periods_with_data,
    project_month_end,
)
from finance_coach.services.recurring import detect_recurring

_MAD_TO_SIGMA = 0.6745  # scales MAD so the robust z-score is comparable to a standard z-score


@dataclass(frozen=True, slots=True)
class DetectorConfig:
    """Thresholds for all detectors (built from :class:`Settings`)."""

    currency: str = "AED"
    min_history: int = 5
    z_threshold: float = 3.5
    min_abs_deviation: float = 50.0
    duplicate_window_days: int = 2
    duplicate_min_amount: float = 100.0
    new_merchant_high_amount: float = 1000.0
    new_merchant_min_history_days: int = 60
    spike_ratio: float = 1.5
    spike_min_increase: float = 200.0
    spike_min_days_elapsed: int = 7
    subscription_change_min_pct: float = 5.0

    @classmethod
    def from_settings(cls, s: Settings) -> "DetectorConfig":
        return cls(
            currency=s.base_currency,
            min_history=s.anomaly_min_history,
            z_threshold=s.anomaly_zscore_threshold,
            min_abs_deviation=s.anomaly_min_abs_deviation,
            duplicate_window_days=s.duplicate_window_days,
            duplicate_min_amount=s.duplicate_min_amount,
            new_merchant_high_amount=s.new_merchant_high_amount,
            new_merchant_min_history_days=s.new_merchant_min_history_days,
            spike_ratio=s.category_spike_ratio,
            spike_min_increase=s.category_spike_min_increase,
            spike_min_days_elapsed=s.category_spike_min_days_elapsed,
            subscription_change_min_pct=s.subscription_change_min_pct,
        )


@dataclass(slots=True)
class AnomalyCandidate:
    fingerprint: str
    type: AnomalyType
    severity: float
    period: str
    summary: str
    merchant: str | None = None
    category: Category | None = None
    transaction_ids: list[int] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return round(max(low, min(high, value)), 2)


def _money(value: float, currency: str) -> str:
    return f"{currency} {value:,.2f}"


def _spend_txns_in(txns: list[TxnView], period: str) -> list[TxnView]:
    start, end = month_bounds(period)
    return [t for t in txns if start <= t.booked_on <= end and t.amount < 0 and t.category not in NON_SPEND]


def _is_earlier(a: TxnView, b: TxnView) -> bool:
    return (a.booked_on, a.id) < (b.booked_on, b.id)


# --------------------------------------------------------------------------------------------
def detect_amount_outliers(txns: list[TxnView], period: str, cfg: DetectorConfig) -> list[AnomalyCandidate]:
    """Flag charges far above the merchant's own history using a robust (median/MAD) z-score."""
    history: dict[str, list[TxnView]] = defaultdict(list)
    for t in txns:
        if t.amount < 0:
            history[t.merchant].append(t)

    found: list[AnomalyCandidate] = []
    for t in _spend_txns_in(txns, period):
        prior = [h.spend for h in history[t.merchant] if _is_earlier(h, t)]
        if len(prior) < cfg.min_history:
            continue  # new merchants are covered by the new-merchant detector
        med = median(prior)
        mad = median(abs(x - med) for x in prior) or max(med * 0.05, 1.0)
        z = _MAD_TO_SIGMA * (t.spend - med) / mad
        ratio = t.spend / med if med else float("inf")
        if z < cfg.z_threshold or t.spend - med < cfg.min_abs_deviation or ratio < 1.5:
            continue
        found.append(
            AnomalyCandidate(
                fingerprint=f"outlier|{t.id}",
                type=AnomalyType.AMOUNT_OUTLIER,
                severity=_clamp(0.4 + 0.125 * (ratio - 1), 0.3),
                period=period,
                merchant=t.merchant,
                category=t.category,
                transaction_ids=[t.id],
                summary=(
                    f"{_money(t.spend, cfg.currency)} at {t.merchant} on {t.booked_on:%d %b} is "
                    f"{ratio:.1f}x your usual {_money(med, cfg.currency)}."
                ),
                evidence={
                    "amount": round(t.spend, 2),
                    "usual_amount_median": round(med, 2),
                    "times_usual": round(ratio, 1),
                    "robust_z_score": round(z, 1),
                    "past_transactions_compared": len(prior),
                },
            )
        )
    return found


def detect_duplicate_charges(txns: list[TxnView], period: str, cfg: DetectorConfig) -> list[AnomalyCandidate]:
    """Flag same-merchant, same-amount charges within a short window (ignoring habitual repeats)."""
    groups: dict[tuple[str, float], list[TxnView]] = defaultdict(list)
    for t in txns:
        if t.amount < 0 and t.category not in NON_SPEND and t.spend >= cfg.duplicate_min_amount:
            groups[(t.merchant, round(t.spend, 2))].append(t)

    found: list[AnomalyCandidate] = []
    for (merchant, amount), items in groups.items():
        items.sort(key=lambda t: (t.booked_on, t.id))
        for first, second in pairwise(items):
            gap = (second.booked_on - first.booked_on).days
            if gap > cfg.duplicate_window_days or period_of(second.booked_on) != period:
                continue
            # Habitual fixed-price purchases (e.g. weekly toll top-ups) are not duplicates.
            window_start = first.booked_on - timedelta(days=90)
            habitual = sum(1 for x in items if window_start <= x.booked_on < first.booked_on)
            if habitual >= 3:
                continue
            found.append(
                AnomalyCandidate(
                    fingerprint=f"dup|{first.id}|{second.id}",
                    type=AnomalyType.DUPLICATE_CHARGE,
                    severity=0.75,
                    period=period,
                    merchant=merchant,
                    category=second.category,
                    transaction_ids=[first.id, second.id],
                    summary=(
                        f"Possible duplicate: {merchant} charged {_money(amount, cfg.currency)} twice "
                        f"({first.booked_on:%d %b} and {second.booked_on:%d %b})."
                    ),
                    evidence={
                        "amount_each": amount,
                        "days_apart": gap,
                        "first_date": first.booked_on.isoformat(),
                        "second_date": second.booked_on.isoformat(),
                    },
                )
            )
    return found


def detect_new_merchant_high_amount(txns: list[TxnView], period: str, cfg: DetectorConfig) -> list[AnomalyCandidate]:
    """Flag a first-ever purchase at a merchant above a high-amount threshold."""
    if not txns:
        return []
    data_start = min(t.booked_on for t in txns)
    first_seen: dict[str, TxnView] = {}
    for t in sorted(txns, key=lambda x: (x.booked_on, x.id)):
        first_seen.setdefault(t.merchant, t)

    found: list[AnomalyCandidate] = []
    for t in _spend_txns_in(txns, period):
        if first_seen[t.merchant].id != t.id or t.spend < cfg.new_merchant_high_amount:
            continue
        if (t.booked_on - data_start).days < cfg.new_merchant_min_history_days:
            continue  # not enough history to know the merchant is really new
        found.append(
            AnomalyCandidate(
                fingerprint=f"newm|{t.id}",
                type=AnomalyType.NEW_MERCHANT_HIGH_AMOUNT,
                severity=_clamp(0.5 + 0.1 * (t.spend / cfg.new_merchant_high_amount - 1), 0.5),
                period=period,
                merchant=t.merchant,
                category=t.category,
                transaction_ids=[t.id],
                summary=(
                    f"First-ever payment to {t.merchant}: {_money(t.spend, cfg.currency)} on {t.booked_on:%d %b}."
                ),
                evidence={
                    "amount": round(t.spend, 2),
                    "high_amount_threshold": cfg.new_merchant_high_amount,
                    "days_of_history_checked": (t.booked_on - data_start).days,
                },
            )
        )
    return found


def detect_category_spikes(
    txns: list[TxnView], period: str, today: date, cfg: DetectorConfig
) -> list[AnomalyCandidate]:
    """Flag categories whose (projected) monthly spend is well above the 3-month average."""
    start, end = month_bounds(period)
    as_of = effective_as_of(period, today)
    days_elapsed, days_in_month = (as_of - start).days + 1, (end - start).days + 1
    if days_elapsed < cfg.spike_min_days_elapsed:
        return []
    is_partial = days_elapsed < days_in_month
    available = periods_with_data(txns)
    prior = previous_periods(period, 3)
    current = category_net_spend(txns, start, as_of)

    found: list[AnomalyCandidate] = []
    for category, spend in current.items():
        # "other" is a heterogeneous bucket without a meaningful baseline.
        if category in NON_SPEND or category == Category.OTHER or spend <= 0:
            continue
        baseline = baseline_average(txns, category, prior, available)
        if not baseline:
            continue
        projected = project_month_end(spend, category, days_elapsed, days_in_month, baseline)
        ratio = projected / baseline
        if ratio < cfg.spike_ratio or projected - baseline < cfg.spike_min_increase:
            continue
        top = sorted(
            (t for t in txns if start <= t.booked_on <= as_of and t.category == category and t.amount < 0),
            key=lambda t: t.spend,
            reverse=True,
        )[:10]
        verb = "is projected at" if is_partial else "was"
        found.append(
            AnomalyCandidate(
                fingerprint=f"spike|{period}|{category.value}",
                type=AnomalyType.CATEGORY_SPIKE,
                severity=_clamp(0.3 + 0.25 * (ratio - 1), 0.3),
                period=period,
                category=category,
                transaction_ids=[t.id for t in top],
                summary=(
                    f"{category.value.replace('_', ' ').title()} spending {verb} "
                    f"{_money(projected, cfg.currency)} vs a 3-month average of "
                    f"{_money(baseline, cfg.currency)} (+{(ratio - 1) * 100:.0f}%)."
                ),
                evidence={
                    "spend_to_date": round(spend, 2),
                    "projected_month_end": round(projected, 2),
                    "three_month_average": round(baseline, 2),
                    "increase_pct": round((ratio - 1) * 100, 1),
                    "days_elapsed": days_elapsed,
                    "days_in_month": days_in_month,
                },
            )
        )
    return found


def detect_subscription_changes(txns: list[TxnView], period: str, cfg: DetectorConfig) -> list[AnomalyCandidate]:
    """Flag a recurring charge whose latest amount differs from a previously stable price."""
    _, end = month_bounds(period)
    found: list[AnomalyCandidate] = []
    for series in detect_recurring(t for t in txns if t.booked_on <= end):
        last = series.last
        if period_of(last.booked_on) != period or len(series.txns) < 3:
            continue
        previous = [t.spend for t in series.txns[-3:-1]]
        prev_avg = sum(previous) / len(previous)
        if prev_avg <= 0 or max(previous) - min(previous) > 0.01 * prev_avg:
            continue  # variable bills (e.g. electricity) are not "price changes"
        change_pct = (last.spend - prev_avg) / prev_avg * 100
        if abs(change_pct) < cfg.subscription_change_min_pct or abs(last.spend - prev_avg) < 1:
            continue
        found.append(
            AnomalyCandidate(
                fingerprint=f"sub|{series.merchant}|{last.id}",
                type=AnomalyType.SUBSCRIPTION_PRICE_CHANGE,
                severity=0.55 if change_pct > 0 else 0.3,
                period=period,
                merchant=series.merchant,
                category=last.category,
                transaction_ids=[t.id for t in series.txns[-3:]],
                summary=(
                    f"Recurring charge {series.merchant} changed from "
                    f"{_money(prev_avg, cfg.currency)} to {_money(last.spend, cfg.currency)} "
                    f"({change_pct:+.0f}%)."
                ),
                evidence={
                    "previous_amount": round(prev_avg, 2),
                    "new_amount": round(last.spend, 2),
                    "change_pct": round(change_pct, 1),
                    "months_observed": len(series.txns),
                },
            )
        )
    return found


def run_detectors(txns: list[TxnView], periods: list[str], today: date, cfg: DetectorConfig) -> list[AnomalyCandidate]:
    """Run every detector for each period."""
    results: list[AnomalyCandidate] = []
    for period in periods:
        results += detect_amount_outliers(txns, period, cfg)
        results += detect_duplicate_charges(txns, period, cfg)
        results += detect_new_merchant_high_amount(txns, period, cfg)
        results += detect_category_spikes(txns, period, today, cfg)
        results += detect_subscription_changes(txns, period, cfg)
    return results
