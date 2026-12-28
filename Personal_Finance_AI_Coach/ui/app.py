"""Streamlit entry point: `streamlit run ui/app.py`."""

import sys
from pathlib import Path

# Allow `from ui...` imports when launched with `streamlit run ui/app.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from ui.api_client import ApiError
from ui.common import api, month_label
from ui.views import anomalies, coach, dashboard, data, transactions

st.set_page_config(page_title="Personal Finance AI Coach", page_icon="💸", layout="wide")


def sidebar() -> None:
    with st.sidebar:
        st.markdown("## 💸 Finance AI Coach")
        st.caption("Local-first · FastAPI · LangGraph · Ollama Qwen 2.5")
        try:
            periods = api().periods()
        except ApiError as exc:
            st.error(str(exc))
            periods = []
        if periods:
            current = st.session_state.get("period")
            index = periods.index(current) if current in periods else len(periods) - 1
            st.session_state["period"] = st.selectbox("Month", periods, index=index, format_func=month_label)
        else:
            st.session_state["period"] = None
        try:
            health = api().health()["llm"]
            if health["available"] and health.get("model_installed") is not False:
                st.success(f"LLM ready: {health['model']}", icon="🟢")
            else:
                st.warning(f"LLM not ready ({health['model']}). {health.get('detail') or ''}", icon="🟠")
        except ApiError:
            st.error("API offline", icon="🔴")


sidebar()
navigation = st.navigation(
    [
        st.Page(dashboard.render, title="Dashboard", icon="📊", url_path="dashboard", default=True),
        st.Page(transactions.render, title="Transactions", icon="🧾", url_path="transactions"),
        st.Page(anomalies.render, title="Unusual spending", icon="🚨", url_path="anomalies"),
        st.Page(coach.render, title="AI Coach", icon="🤖", url_path="coach"),
        st.Page(data.render, title="Data & settings", icon="⚙️", url_path="data"),
    ]
)
navigation.run()
