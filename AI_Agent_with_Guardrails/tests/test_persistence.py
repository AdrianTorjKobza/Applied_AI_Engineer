"""Approvals survive a server restart thanks to the SQLite LangGraph checkpointer."""

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import API_KEY, ScriptedPlanner, final, tool


def test_paused_run_resumes_after_restart(settings):
    settings = settings.model_copy(update={"input_classifier_enabled": False})
    headers = {"X-API-Key": API_KEY}
    first = ScriptedPlanner()
    first.script = [tool("file_write", path="notes.txt", content="persisted")]
    # checkpointer=None -> the real SQLite checkpointer from settings
    with TestClient(create_app(settings, planner=first, classifier=None)) as c:
        r = c.post("/chat", json={"prompt": "write"}, headers=headers).json()
    assert r["status"] == "approval_required"

    second = ScriptedPlanner()
    second.script = [final("Saved after restart.")]
    with TestClient(create_app(settings, planner=second, classifier=None)) as c:
        done = c.post(f"/approvals/{r['approval']['action_id']}", json={"approve": True}, headers=headers).json()
        assert done["status"] == "complete" and done["answer"] == "Saved after restart."
        assert c.get("/audit/verify", headers=headers).json()["valid"]
