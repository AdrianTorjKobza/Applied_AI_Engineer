"""Small stateless LangGraph analysis workflow with structured Ollama output."""
import json
from pathlib import Path
from typing import TypedDict
import httpx
from langgraph.graph import StateGraph, START, END
from backend.app.core import settings
from backend.app.schemas import MaintenanceReport

class State(TypedDict, total=False):
    evidence: dict
    question: str
    report: dict
    error: str

def validate_evidence(state: State) -> State:
    if not state.get("evidence"):
        return {"error": "No prediction evidence available"}
    return {}

async def analyze(state: State) -> State:
    prompt = Path(__file__).parent.joinpath("prompts/maintenance.md").read_text()
    payload = {"model": settings.ollama_model, "stream": False, "format": MaintenanceReport.model_json_schema(), "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps({"evidence": state["evidence"], "question": state.get("question", "Explain the maintenance risk")})},
    ], "options": {"temperature": 0}}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=5)) as client:
            response = await client.post(settings.ollama_url.rstrip("/") + "/api/chat", json=payload)
            response.raise_for_status()
        report = MaintenanceReport.model_validate_json(response.json()["message"]["content"])
        return {"report": report.model_dump()}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return {"error": f"AI explanation unavailable ({type(exc).__name__})"}

def route(state: State) -> str:
    return "end" if state.get("error") else "analyze"

builder = StateGraph(State)
builder.add_node("validate", validate_evidence)
builder.add_node("analyze", analyze)
builder.add_edge(START, "validate")
builder.add_conditional_edges("validate", route, {"analyze": "analyze", "end": END})
builder.add_edge("analyze", END)
graph = builder.compile()
