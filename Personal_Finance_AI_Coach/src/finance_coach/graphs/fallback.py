"""Deterministic template advice used when the LLM is unavailable or fails grounding."""

from datetime import datetime

from finance_coach.domain.enums import WANTS
from finance_coach.domain.schemas import (
    EvidencedAction,
    EvidencedInsight,
    FinancialSnapshot,
    Metric,
)


def _fmt(metric: Metric) -> str:
    if metric.unit == "%":
        return f"{metric.value:.1f}%"
    if metric.unit == "count":
        return f"{metric.value:.0f}"
    return f"{metric.unit} {metric.value:,.0f}"


def _pick(metrics: dict[str, Metric], *ids: str) -> list[Metric]:
    return [metrics[i] for i in ids if i in metrics]


def template_review(snapshot: FinancialSnapshot) -> tuple[str, list[EvidencedInsight], list[EvidencedAction]]:
    """Build a factual review straight from the metrics (no generation, always grounded)."""
    m = snapshot.metric_map()
    spend_id = "projected_total_spend" if "projected_total_spend" in m else "total_spend"
    month = datetime.strptime(snapshot.period, "%Y-%m").strftime("%B %Y")
    verb = "is projected at" if snapshot.is_partial_month else "was"
    parts = [f"In {month}, spending {verb} {_fmt(m[spend_id])}"]
    if "total_budget" in m:
        parts.append(f" against a total budget of {_fmt(m['total_budget'])}")
    summary = "".join(parts) + "."
    if "savings_rate_pct" in m:
        summary += f" Your savings rate is {_fmt(m['savings_rate_pct'])} vs a goal of {_fmt(m['savings_goal_pct'])}."

    insights: list[EvidencedInsight] = []
    over = sorted((v for k, v in m.items() if k.startswith("over_budget_")), key=lambda x: -x.value)
    for metric in over[:2]:
        cat = metric.id.removeprefix("over_budget_")
        insights.append(
            EvidencedInsight(
                title=f"{cat.replace('_', ' ').title()} is heading over budget",
                detail=f"Projected to exceed its budget by {_fmt(metric)}.",
                priority="high",
                evidence=_pick(m, metric.id, f"budget_{cat}", f"projected_{cat}", f"spend_{cat}"),
            )
        )
    increases = sorted(
        (b for b in snapshot.categories if b.change_vs_avg_pct and b.change_vs_avg_pct > 20),
        key=lambda b: -(b.change_vs_avg_pct or 0),
    )
    for b in increases[:1]:
        cat = b.category.value
        insights.append(
            EvidencedInsight(
                title=f"{cat.replace('_', ' ').title()} is up vs your usual month",
                detail=f"Change vs 3-month average: {_fmt(m[f'change_vs_avg_pct_{cat}'])}.",
                priority="medium",
                evidence=_pick(m, f"change_vs_avg_pct_{cat}", f"avg3m_{cat}", f"spend_{cat}"),
            )
        )
    if snapshot.anomalies:
        insights.append(
            EvidencedInsight(
                title="Unusual transactions to review",
                detail=f"{len(snapshot.anomalies)} alert(s) need a quick check, e.g. {snapshot.anomalies[0].summary}",
                priority="medium",
                evidence=_pick(m, "anomalies_open_count"),
            )
        )
    if not insights:
        insights.append(
            EvidencedInsight(
                title="Spending is on track",
                detail="No category is projected over budget this month.",
                priority="low",
                evidence=_pick(m, spend_id, "total_budget"),
            )
        )

    actions: list[EvidencedAction] = []
    for metric in over[:2]:
        cat = metric.id.removeprefix("over_budget_")
        actions.append(
            EvidencedAction(
                action=f"Pause non-essential {cat.replace('_', ' ')} purchases for the rest of the month.",
                estimated_monthly_saving=metric.value,
                evidence=[metric],
            )
        )
    cut = [v for k, v in m.items() if k.startswith("cut20_saving_")]
    for metric in cut[:1]:
        cat = metric.id.removeprefix("cut20_saving_")
        if cat in {c.value for c in WANTS}:
            actions.append(
                EvidencedAction(
                    action=f"Set a 20% lower cap for {cat.replace('_', ' ')} next month.",
                    estimated_monthly_saving=metric.value,
                    evidence=[metric],
                )
            )
    if snapshot.anomalies:
        actions.append(
            EvidencedAction(
                action="Open the Anomalies page and confirm or dismiss each alert.",
                estimated_monthly_saving=None,
                evidence=_pick(m, "anomalies_open_count"),
            )
        )
    return summary, insights[:4], actions[:4]


def template_chat_answer(metrics: list[Metric]) -> str:
    """Factual fallback answer listing the most relevant metrics."""
    lines = [f"- {metric.label}: {_fmt(metric)}" for metric in metrics[:8]]
    return "I couldn't generate an AI answer right now, but here are the most relevant figures:\n" + "\n".join(lines)
