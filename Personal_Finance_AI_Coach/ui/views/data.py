import pandas as pd
import streamlit as st

from ui.api_client import ApiError
from ui.common import api, category_label, show_error


def _import_section() -> None:
    st.subheader("Import a statement")
    try:
        profiles = api().profiles()
    except ApiError as exc:
        show_error(exc)
        return
    names = {p["name"]: p["display_name"] for p in profiles}
    profile = st.selectbox("Bank format", list(names), format_func=lambda n: names[n])
    upload = st.file_uploader("CSV statement", type=["csv"])
    if upload and st.button("Import", type="primary"):
        with st.spinner("Parsing, categorizing with the local model and scanning for anomalies..."):
            try:
                result = api().import_statement(upload.name, upload.getvalue(), profile)
            except ApiError as exc:
                show_error(exc)
                return
        _show_import_result(result)


def _show_import_result(result: dict) -> None:
    cat = result["categorization"]
    st.success(
        f"Imported {result['inserted']} new transactions ({result['duplicates_skipped']} duplicates skipped). "
        f"Merchants: {cat['by_rule']} by rule, {cat['by_cache']} learned, {cat['by_llm']} by AI "
        f"in {cat['llm_calls']} call(s); {cat['needs_review']} need review. New alerts: {result['anomalies_new']}."
    )
    if cat["degraded"]:
        st.warning(f"AI categorization unavailable: {cat['degraded_reason']}. Items were sent to the review queue.")


def _demo_section() -> None:
    st.subheader("Demo data")
    st.caption("Six months of synthetic AED transactions (Jul–Dec 2026) with planted anomalies. No real data.")
    c1, c2 = st.columns(2)
    if c1.button("Load demo data", type="primary", width="stretch"):
        with st.spinner("Importing and categorizing with the local model (first run can take a minute)..."):
            try:
                _show_import_result(api().seed_demo())
            except ApiError as exc:
                show_error(exc)
    if c2.button("Reset all data", width="stretch"):
        try:
            api().reset()
            for key in list(st.session_state):
                del st.session_state[key]
            st.rerun()
        except ApiError as exc:
            show_error(exc)


def _profile_section() -> None:
    st.subheader("Profile & goals")
    try:
        profile = api().profile()
    except ApiError as exc:
        show_error(exc)
        return
    with st.form("profile"):
        name = st.text_input("Display name", profile["display_name"])
        income = st.number_input(
            "Monthly income (AED)", min_value=0.0, value=float(profile["monthly_income"] or 0), step=500.0
        )
        goal = st.slider("Savings goal (% of income)", 0, 60, int(profile["savings_goal_pct"]))
        goals = st.text_area("Financial goals", profile["goals"])
        if st.form_submit_button("Save profile"):
            try:
                api().save_profile(
                    {"display_name": name, "monthly_income": income or None, "savings_goal_pct": goal, "goals": goals}
                )
                st.toast("Profile saved")
            except ApiError as exc:
                show_error(exc)


def _budget_section() -> None:
    st.subheader("Monthly budgets")
    try:
        categories = [c for c in api().categories() if c not in ("income", "savings")]
        current = {b["category"]: b["monthly_limit"] for b in api().budgets()}
    except ApiError as exc:
        show_error(exc)
        return
    df = pd.DataFrame(
        [{"category": c, "Category": category_label(c), "Monthly limit (AED)": current.get(c, 0.0)} for c in categories]
    )
    edited = st.data_editor(
        df,
        hide_index=True,
        width="stretch",
        disabled=["Category"],
        column_config={"category": None},
        key="budgets",
    )
    if st.button("Save budgets"):
        items = [
            {"category": r["category"], "monthly_limit": float(r["Monthly limit (AED)"])}
            for r in edited.to_dict("records")
            if r["Monthly limit (AED)"] and r["Monthly limit (AED)"] > 0
        ]
        try:
            api().save_budgets(items)
            st.toast("Budgets saved")
        except ApiError as exc:
            show_error(exc)


def render() -> None:
    st.title("Data & settings")
    _demo_section()
    st.divider()
    _import_section()
    st.divider()
    left, right = st.columns(2)
    with left:
        _profile_section()
    with right:
        _budget_section()
