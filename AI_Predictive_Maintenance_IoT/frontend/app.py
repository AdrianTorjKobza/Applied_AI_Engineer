import os
import httpx
import pandas as pd
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
st.set_page_config(page_title="Predictive Maintenance AI", layout="wide")
st.title("Predictive Maintenance AI")
st.caption("Local XGBoost + Isolation Forest + Qwen 2.5 7B | Demonstration only: failure-condition classifier")

def get(path):
    try:
        with httpx.Client(timeout=10) as client:
            response = client.get(API + path); response.raise_for_status(); return response.json()
    except httpx.HTTPError as exc:
        st.error(f"Backend unavailable: {exc}"); return []

page = st.sidebar.radio("Navigation", ["Fleet Overview", "Machine Health", "Maintenance Alerts", "AI Assistant"])
if st.sidebar.button("Refresh"):
    st.rerun()
predictions = get("/api/v1/predictions")
machines = get("/api/v1/machines")
alerts = get("/api/v1/alerts")
if page == "Fleet Overview":
    a, b, c = st.columns(3)
    a.metric("Machines", len(machines)); b.metric("Predictions", len(predictions)); c.metric("Open alerts", sum(x["status"] == "open" for x in alerts))
    if predictions: st.dataframe(pd.DataFrame(predictions), use_container_width=True)
    else: st.info("No predictions yet. Run the simulator after training the model.")
elif page == "Machine Health":
    if machines:
        selected = st.selectbox("Machine", [x["id"] for x in machines])
        readings = get(f"/api/v1/machines/{selected}/history")
        if readings:
            df = pd.DataFrame(readings)
            st.line_chart(df.sort_values("timestamp").set_index("timestamp")[["torque", "tool_wear", "rotational_speed"]])
            st.dataframe(df, use_container_width=True)
    else: st.info("No machines registered.")
elif page == "Maintenance Alerts":
    if alerts:
        st.dataframe(pd.DataFrame(alerts), use_container_width=True)
        alert_id = st.selectbox("Alert to update", [x["id"] for x in alerts])
        status = st.selectbox("New status", ["acknowledged", "resolved", "open"])
        if st.button("Update alert"):
            try:
                response = httpx.patch(API + f"/api/v1/alerts/{alert_id}", params={"status": status}, timeout=10)
                response.raise_for_status(); st.success("Updated"); st.rerun()
            except httpx.HTTPError as exc: st.error(str(exc))
    else: st.info("No alerts.")
else:
    if predictions:
        selected = st.selectbox("Prediction ID", [p["id"] for p in predictions])
        question = st.text_area("Question", "Explain the current risk and suggest safe inspection steps.")
        if st.button("Analyze", type="primary"):
            with st.spinner("Asking local Qwen..."):
                try:
                    response = httpx.post(API + "/api/v1/ai/analyze", json={"prediction_id": selected, "question": question}, timeout=120)
                    response.raise_for_status(); st.json(response.json())
                except httpx.HTTPError as exc: st.error(str(exc))
    else: st.info("Generate a prediction first.")
