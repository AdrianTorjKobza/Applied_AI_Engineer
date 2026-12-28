import streamlit as st

from ui.api_client import ApiError
from ui.common import TYPE_LABEL, api, month_label, selected_period, severity_icon, show_error


def _card(a: dict) -> None:
    with st.container(border=True):
        head, actions = st.columns([5, 2])
        with head:
            st.markdown(f"{severity_icon(a['severity'])} **{TYPE_LABEL.get(a['type'], a['type'])}** · `{a['status']}`")
            st.write(a["summary"])
            if a["explanation"]:
                st.info(
                    f"**AI explanation:** {a['explanation']}\n\n**Suggested next step:** {a['suggested_action']}",
                    icon="🤖",
                )
            with st.expander("Evidence"):
                st.json(a["evidence"], expanded=True)
                st.caption(f"Transaction ids: {a['transaction_ids']}")
        with actions:
            if not a["explanation"] and st.button("Explain with AI", key=f"exp{a['id']}", width="stretch"):
                with st.spinner("Asking the local model..."):
                    try:
                        api().explain(a["id"])
                        st.rerun()
                    except ApiError as exc:
                        show_error(exc)
            if a["status"] != "confirmed" and st.button("✅ Looks right", key=f"ok{a['id']}", width="stretch"):
                api().set_anomaly_status(a["id"], "confirmed")
                st.rerun()
            if a["status"] != "dismissed" and st.button("🙈 Dismiss", key=f"dis{a['id']}", width="stretch"):
                api().set_anomaly_status(a["id"], "dismissed")
                st.rerun()


def render() -> None:
    period = selected_period()
    st.title(f"Unusual spending · {month_label(period)}" if period else "Unusual spending")
    st.caption(
        "Detected with transparent statistics (robust z-scores, duplicate windows, 3-month baselines, price changes). "
        "The AI only explains the findings."
    )
    c1, c2, c3 = st.columns([2, 1, 1])
    status = c1.radio("Show", ["new", "confirmed", "dismissed", "all"], horizontal=True)
    if c2.button("Explain all with AI", width="stretch"):
        with st.spinner("Generating explanations with the local model..."):
            try:
                result = api().explain_all(period)
                if result.get("degraded_reason"):
                    st.warning(f"Stopped early: {result['degraded_reason']}")
                st.toast(f"Explained {result['explained']} alert(s)")
            except ApiError as exc:
                show_error(exc)
    if c3.button("Re-scan", width="stretch"):
        try:
            res = api().scan(period)
            st.toast(f"Scan complete: {res['new']} new, {res['updated']} updated")
        except ApiError as exc:
            show_error(exc)

    try:
        items = api().anomalies(period=period, status=None if status == "all" else status)
    except ApiError as exc:
        show_error(exc)
        return
    if not items:
        st.success("No alerts in this view.")
    for a in items:
        _card(a)
