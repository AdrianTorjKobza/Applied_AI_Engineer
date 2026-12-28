"""Shared UI helpers: cached API client, formatting and the global period selector."""

from datetime import datetime
from typing import Any

import streamlit as st

from ui.api_client import ApiClient, ApiError

CURRENCY = "AED"
SEVERITY_ICON = [(0.75, "🔴"), (0.5, "🟠"), (0.0, "🟡")]
TYPE_LABEL = {
    "amount_outlier": "Unusually large amount",
    "category_spike": "Category spending spike",
    "duplicate_charge": "Possible duplicate charge",
    "new_merchant_high_amount": "Large first-time payment",
    "subscription_price_change": "Subscription price change",
}
PRIORITY_ICON = {"high": "🔴", "medium": "🟠", "low": "🟢"}


@st.cache_resource
def api() -> ApiClient:
    return ApiClient()


def money(value: float | None, decimals: int = 0) -> str:
    return "–" if value is None else f"{CURRENCY} {value:,.{decimals}f}"


def month_label(period: str) -> str:
    return datetime.strptime(period, "%Y-%m").strftime("%B %Y")


def category_label(value: str | None) -> str:
    return (value or "–").replace("_", " ").title()


def severity_icon(severity: float) -> str:
    return next(icon for threshold, icon in SEVERITY_ICON if severity >= threshold)


def metric_value(metric: dict[str, Any]) -> str:
    if metric["unit"] == "%":
        return f"{metric['value']:.1f}%"
    if metric["unit"] == "count":
        return f"{metric['value']:.0f}"
    return f"{metric['unit']} {metric['value']:,.2f}"


def show_error(exc: ApiError) -> None:
    st.error(str(exc), icon="⚠️")


def selected_period() -> str | None:
    return st.session_state.get("period")


def render_evidence(evidence: list[dict[str, Any]]) -> None:
    """Show the metrics an insight relies on, so every claim is traceable."""
    if not evidence:
        st.caption("No supporting metrics cited.")
        return
    st.dataframe(
        [{"Metric": m["label"], "Value": metric_value(m), "id": m["id"]} for m in evidence],
        hide_index=True,
        width="stretch",
    )
