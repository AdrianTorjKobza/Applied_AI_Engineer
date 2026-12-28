import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.api_client import ApiError
from ui.common import api, category_label, money, month_label, selected_period, show_error


def render() -> None:
    period = selected_period()
    if not period:
        st.title("Personal Finance AI Coach")
        st.info("No transactions yet. Load the synthetic demo dataset or upload a statement in **Data & settings**.")
        if st.button("Load demo data", type="primary"):
            with st.spinner("Importing and categorizing with the local model (first run can take a minute)..."):
                try:
                    api().seed_demo()
                    st.rerun()
                except ApiError as exc:
                    show_error(exc)
        return

    try:
        snap = api().snapshot(period)
    except ApiError as exc:
        show_error(exc)
        return
    metrics = {m["id"]: m for m in snap["metrics"]}

    st.title(f"Dashboard · {month_label(period)}")
    if snap["is_partial_month"]:
        st.caption(
            f"Month in progress: day {snap['days_elapsed']} of {snap['days_in_month']}. Projections estimate month-end."
        )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Income", money(metrics.get("total_income", {}).get("value")))
    spend = metrics.get("projected_total_spend") or metrics.get("total_spend")
    budget = metrics.get("total_budget", {}).get("value")
    delta = None if not (spend and budget) else f"{money(spend['value'] - budget)} vs budget"
    c2.metric(
        "Spending (projected)" if snap["is_partial_month"] else "Spending",
        money(spend["value"] if spend else None),
        delta=delta,
        delta_color="inverse",
    )
    rate = metrics.get("savings_rate_pct")
    goal = metrics.get("savings_goal_pct", {}).get("value", 0)
    c3.metric(
        "Savings rate",
        f"{rate['value']:.1f}%" if rate else "–",
        delta=f"{rate['value'] - goal:+.1f} pts vs {goal:.0f}% goal" if rate else None,
    )
    c4.metric("Open alerts", f"{metrics.get('anomalies_open_count', {}).get('value', 0):.0f}")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Budget vs spending by category")
        cats = [c for c in snap["categories"] if c["category"] != "housing"]
        if cats:
            names = [category_label(c["category"]) for c in cats]
            fig = go.Figure()
            fig.add_bar(name="Spent", x=names, y=[c["spend"] for c in cats], marker_color="#0F9D8A")
            if snap["is_partial_month"]:
                fig.add_bar(name="Projected", x=names, y=[c["projected"] for c in cats], marker_color="#9ADBD1")
            fig.add_scatter(
                name="Budget",
                x=names,
                y=[c["budget"] for c in cats],
                mode="markers",
                marker={"symbol": "line-ew-open", "size": 28, "color": "#E4572E", "line": {"width": 3}},
            )
            fig.update_layout(barmode="group", height=380, margin={"t": 10, "b": 10}, legend={"orientation": "h"})
            st.plotly_chart(fig, width="stretch")
            st.caption("Housing (rent) is hidden from the chart to keep the scale readable.")
    with right:
        st.subheader("6-month trend")
        trend = pd.DataFrame(snap["trend"])
        if not trend.empty:
            fig = go.Figure()
            fig.add_bar(name="Spending", x=trend["period"], y=trend["spend"], marker_color="#0F9D8A")
            fig.add_bar(name="Saved", x=trend["period"], y=trend["savings_transfers"], marker_color="#F2C14E")
            fig.add_scatter(
                name="Income", x=trend["period"], y=trend["income"], mode="lines+markers", line={"color": "#3A506B"}
            )
            fig.update_layout(barmode="stack", height=380, margin={"t": 10, "b": 10}, legend={"orientation": "h"})
            st.plotly_chart(fig, width="stretch")

    st.subheader("Category details")
    table = pd.DataFrame(
        [
            {
                "Category": category_label(c["category"]),
                "Spent": c["spend"],
                "Projected": c["projected"],
                "Budget": c["budget"],
                "Budget used": min((c["budget_used_pct"] or 0) / 100, 1.5),
                "3-mo avg": c["avg_prev_3m"],
                "vs avg": None if c["change_vs_avg_pct"] is None else c["change_vs_avg_pct"] / 100,
            }
            for c in snap["categories"]
        ]
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "Spent": st.column_config.NumberColumn(format="%.0f"),
            "Projected": st.column_config.NumberColumn(format="%.0f"),
            "Budget": st.column_config.NumberColumn(format="%.0f"),
            "3-mo avg": st.column_config.NumberColumn(format="%.0f"),
            "Budget used": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1.5),
            "vs avg": st.column_config.NumberColumn(format="percent"),
        },
    )

    if snap["recurring"]:
        with st.expander(
            f"Recurring charges ({money(metrics.get('recurring_monthly_total', {}).get('value'))} / month)"
        ):
            st.dataframe(
                [
                    {
                        "Merchant": r["merchant"].title(),
                        "Category": category_label(r["category"]),
                        "Last amount": money(r["last_amount"], 2),
                        "Last date": r["last_date"],
                        "Months": r["occurrences"],
                    }
                    for r in snap["recurring"]
                ],
                hide_index=True,
                width="stretch",
            )
