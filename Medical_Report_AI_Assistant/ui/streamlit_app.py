"""Streamlit front-end for the Medical Report Assistant API.

Run:  streamlit run ui/streamlit_app.py
"""

import html
import os
import re
import time
from typing import Any

import httpx
import streamlit as st

API_URL = os.getenv("MRA_API_URL", "http://localhost:8000/api/v1").rstrip("/")
POLL_SECONDS = 3

st.set_page_config(page_title="Medical Report Assistant", page_icon="🩺", layout="wide")


# ----------------------------------------------------------------- API helpers
def call_api(method: str, path: str, **kwargs: Any) -> httpx.Response | None:
    try:
        return httpx.request(method, f"{API_URL}{path}", timeout=60, **kwargs)
    except httpx.HTTPError:
        st.error(f"Cannot reach the API at {API_URL}. Is the backend running?")
        return None


def error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text
    if isinstance(body, dict) and "error" in body:
        return str(body["error"]["message"])
    return str(body.get("detail", body)) if isinstance(body, dict) else str(body)


@st.cache_data(ttl=30, show_spinner=False)
def fetch_health() -> dict[str, Any] | None:
    try:
        return httpx.get(f"{API_URL}/health", timeout=5).json()
    except (httpx.HTTPError, ValueError):
        return None


def highlight_evidence(source: str, quotes: list[str]) -> str:
    """HTML-escape the report and wrap verbatim evidence quotes in <mark>."""
    escaped = html.escape(source)
    for quote in sorted({q.strip() for q in quotes if len(q.strip()) > 3}, key=len, reverse=True):
        pattern = re.compile(re.escape(html.escape(quote)), re.IGNORECASE)
        escaped = pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", escaped)
    return (
        "<div style='white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:0.85rem;"
        "line-height:1.5;padding:0.75rem;border:1px solid rgba(128,128,128,0.3);border-radius:8px;"
        f"max-height:520px;overflow-y:auto'>{escaped}</div>"
    )


# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🩺 Report Assistant")
    health = fetch_health()
    if health is None:
        st.error("API offline")
    elif health["status"] == "ok":
        st.success(f"Model ready: {health['model']}")
    elif not health["ollama_reachable"]:
        st.warning("Ollama is not reachable")
    else:
        st.warning(f"Model '{health['model']}' not installed")

    if st.button("New report", width="stretch"):
        st.session_state.pop("report_id", None)
        st.rerun()

    existing = st.text_input("Open report by ID")
    if existing and st.button("Open", width="stretch"):
        st.session_state["report_id"] = existing.strip()
        st.rerun()


# ----------------------------------------------------------------- views
def render_submit() -> None:
    st.header("Summarize a clinical report")
    upload_tab, paste_tab = st.tabs(["Upload file", "Paste text"])
    with upload_tab:
        file = st.file_uploader("Report file", type=["txt", "md", "pdf", "docx"])
        if file and st.button("Analyze report", type="primary"):
            resp = call_api("POST", "/reports", files={"file": (file.name, file.getvalue())})
            handle_created(resp)
    with paste_tab:
        text = st.text_area("Report text", height=300)
        if st.button("Analyze text", type="primary", disabled=len(text.strip()) < 20):
            resp = call_api("POST", "/reports/text", json={"text": text, "title": "pasted-report.txt"})
            handle_created(resp)


def handle_created(resp: httpx.Response | None) -> None:
    if resp is None:
        return
    if resp.status_code == 202:
        st.session_state["report_id"] = resp.json()["report_id"]
        st.rerun()
    st.error(error_text(resp))


def render_report(report_id: str) -> None:
    resp = call_api("GET", f"/reports/{report_id}/summary")
    if resp is None:
        return
    if resp.status_code != 200:
        st.error(error_text(resp))
        return
    data = resp.json()

    st.header(data["filename"])
    st.caption(
        f"Report ID: `{report_id}` · Type: {data['report_type'] or '-'} · Status: **{data['status']}**"
    )

    if data["status"] == "processing":
        with st.spinner("Analyzing with the local model. This can take a minute..."):
            time.sleep(POLL_SECONDS)
        st.rerun()

    if data["status"] == "failed":
        st.error(data["error"] or "Processing failed.")
        if st.button("Retry"):
            retry = call_api("POST", f"/reports/{report_id}/retry")
            if retry is not None and retry.status_code != 202:
                st.error(error_text(retry))
            else:
                st.rerun()
        return

    st.warning(data["disclaimer"], icon="⚠️")
    for warning in data["warnings"]:
        st.caption(f"Note: {warning}")

    for flag in data["critical_flags"]:
        st.error(
            f"**{flag['severity'].upper()}:** {flag['message']}  \n> {flag['evidence_quote']}", icon="🚨"
        )

    left, right = st.columns([1, 1], gap="large")
    with left:
        render_summary(data)
    with right:
        st.subheader("Source report")
        quotes = [f["evidence_quote"] for f in data["findings"]]
        st.markdown(highlight_evidence(data["source_text"], quotes), unsafe_allow_html=True)

    st.divider()
    if data["status"] == "awaiting_review":
        render_review(report_id, data)
    elif data["status"] == "finalized":
        st.success(f"Finalized by {data['reviewer'] or 'clinician'}")
        st.markdown(data["final_note"] or "")
        st.download_button("Download note (.md)", data["final_note"] or "", file_name=f"note-{report_id}.md")

    with st.expander("Audit trail"):
        audit = call_api("GET", f"/reports/{report_id}/audit")
        if audit is not None and audit.status_code == 200:
            st.dataframe(audit.json(), width="stretch", hide_index=True)


def render_summary(data: dict[str, Any]) -> None:
    summary = data.get("summary")
    st.subheader("Summary")
    if summary:
        st.markdown(f"**{summary['one_liner']}**")
        st.markdown("\n".join(f"- {p}" for p in summary["key_points"]))
        if summary["follow_up_in_report"]:
            st.markdown("**Follow-up stated in report:**")
            st.markdown("\n".join(f"- {p}" for p in summary["follow_up_in_report"]))

    st.subheader("Key findings")
    if data["findings"]:
        rows = [
            {
                "Finding": f["statement"],
                "Abnormal": "Yes" if f["is_abnormal"] else "No",
                "Category": f["category"],
                "Grounding": f["grounding_score"],
            }
            for f in data["findings"]
        ]
        st.dataframe(rows, width="stretch", hide_index=True)
        st.caption("Highlighted text in the source report shows the evidence for each finding.")
    else:
        st.info("No verifiable findings were extracted.")

    removed = data["unsupported_findings"]
    if removed:
        with st.expander(f"⚠️ {len(removed)} finding(s) removed: evidence not found in the report"):
            for f in removed:
                st.markdown(f"- {f['statement']} _(claimed evidence: “{f['evidence_quote']}”)_")


def render_review(report_id: str, data: dict[str, Any]) -> None:
    st.subheader("Draft note: clinician review")
    reviewer = st.text_input("Reviewer name", value=st.session_state.get("reviewer", ""))
    note = st.text_area(
        "Edit the draft before approving",
        value=data["draft_note"] or "",
        height=380,
        key=f"note-{report_id}-{data['updated_at']}",
    )
    approve_col, regen_col, _ = st.columns([1, 1, 2])
    review: dict[str, Any] | None = None
    if approve_col.button("Approve", type="primary", width="stretch"):
        edited = note.strip() != (data["draft_note"] or "").strip()
        review = {"decision": "edited" if edited else "approved", "edited_note": note if edited else None}
    if regen_col.button("Regenerate summary", width="stretch"):
        review = {"decision": "regenerate"}
    if review is not None:
        st.session_state["reviewer"] = reviewer
        review["reviewer"] = reviewer.strip() or "clinician"
        resp = call_api("POST", f"/reports/{report_id}/review", json=review)
        if resp is not None and resp.status_code not in (200, 202):
            st.error(error_text(resp))
        else:
            st.rerun()


report_id = st.session_state.get("report_id")
if report_id:
    render_report(report_id)
else:
    render_submit()
