import pandas as pd
import streamlit as st

from ui.api_client import ApiError
from ui.common import api, category_label, month_label, selected_period, show_error

SOURCE_LABEL = {
    "rule": "Rule",
    "cache": "Learned",
    "llm": "AI",
    "user": "You",
    "fallback": "Fallback",
    "pending": "Pending",
}


def _review_queue(categories: list[str]) -> None:
    try:
        page = api().transactions(needs_review=True, limit=500)
    except ApiError as exc:
        show_error(exc)
        return
    if not page["items"]:
        st.success("Nothing to review. Every transaction has a confident category. 🎉")
        return
    st.caption(
        "These transactions had low AI confidence or no valid answer. Fix the category and save. "
        "Your correction becomes a rule for that merchant, so future imports are categorized automatically."
    )
    df = pd.DataFrame(
        [
            {
                "id": t["id"],
                "Date": t["booked_on"],
                "Description": t["raw_description"],
                "Amount": t["amount"],
                "Suggested": t["category"],
                "AI note": t["category_reason"] or "",
                "Category": t["category"],
            }
            for t in page["items"]
        ]
    )
    edited = st.data_editor(
        df,
        hide_index=True,
        width="stretch",
        disabled=["id", "Date", "Description", "Amount", "Suggested", "AI note"],
        column_config={
            "id": None,
            "Amount": st.column_config.NumberColumn(format="%.2f"),
            "Category": st.column_config.SelectboxColumn(options=categories, required=True),
        },
        key="review_editor",
    )
    apply_all = st.checkbox("Apply to all transactions from the same merchant", value=True)
    if st.button("Save corrections", type="primary"):
        # Confirming the suggestion as-is is also a valid correction.
        changed = edited.to_dict("records")
        done = 0
        for row in changed:
            try:
                api().set_category(int(row["id"]), row["Category"], apply_all)
                done += 1
            except ApiError as exc:
                show_error(exc)
        st.toast(f"Saved {done} correction(s)")
        st.rerun()


def _all_transactions(categories: list[str]) -> None:
    period = selected_period()
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox(
        "Category", ["(all)", *categories], format_func=lambda c: c if c == "(all)" else category_label(c)
    )
    search = c2.text_input("Search merchant or description")
    try:
        page = api().transactions(
            period=period, category=None if category == "(all)" else category, q=search or None, limit=1000
        )
    except ApiError as exc:
        show_error(exc)
        return
    st.caption(f"{page['total']} transactions in {month_label(period) if period else 'all periods'}")
    st.dataframe(
        [
            {
                "Date": t["booked_on"],
                "Merchant": t["merchant"].title(),
                "Description": t["raw_description"],
                "Amount": t["amount"],
                "Category": category_label(t["category"]),
                "Source": SOURCE_LABEL.get(t["category_source"], t["category_source"]),
                "Confidence": t["confidence"],
                "Review": "⚠️" if t["needs_review"] else "",
            }
            for t in page["items"]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "Amount": st.column_config.NumberColumn(format="%.2f"),
            "Confidence": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f"),
        },
    )


def render() -> None:
    st.title("Transactions")
    try:
        categories = api().categories()
        pending = api().transactions(needs_review=True, limit=1)["total"]
    except ApiError as exc:
        show_error(exc)
        return
    review_tab, all_tab = st.tabs([f"Review queue ({pending})", "All transactions"])
    with review_tab:
        _review_queue(categories)
    with all_tab:
        _all_transactions(categories)
