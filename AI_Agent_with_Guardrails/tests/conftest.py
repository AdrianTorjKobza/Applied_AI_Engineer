"""Shared fixtures.

The real graph, guardrails, tools and database run in every test. Only the LLMs
are replaced: ``ScriptedPlanner`` plays back predefined agent steps, and the
checkpointer is in-memory. Tests are therefore fast and need no Ollama.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import Settings
from app.main import create_app
from app.schemas.agent import AgentStep
from app.schemas.guardrails import ClassifierResult

API_KEY = "test-key"


def tool(name: str, **args) -> AgentStep:
    return AgentStep(action="tool", tool=name, args=args, thought=f"use {name}")


def final(answer: str) -> AgentStep:
    return AgentStep(action="final", answer=answer, thought="done")


class ScriptedPlanner:
    """Returns queued steps (or raises queued exceptions). Records what it saw."""

    def __init__(self) -> None:
        self.script: list[AgentStep | Exception | Callable[[], AgentStep]] = []
        self.seen: list[list[dict[str, str]]] = []

    def next_step(self, messages):
        self.seen.append(list(messages))
        if not self.script:
            return final("Done.")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item() if callable(item) else item


class FakeClassifier:
    def __init__(self) -> None:
        self.result: ClassifierResult | Exception = ClassifierResult(verdict="safe", confidence=0.99)
        self.calls = 0

    def classify(self, text: str) -> ClassifierResult:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        api_key=API_KEY,
        database_url=f"sqlite:///{(tmp_path / 'agent.db').as_posix()}",
        sqlite_checkpoint_path=str(tmp_path / "checkpoints.sqlite"),
        workspace=str(tmp_path / "workspace"),
        outbox_dir=str(tmp_path / "outbox"),
        sample_workspace="./sample_data/workspace",
        allowed_email_domains="example.com",
        max_agent_steps=4,
        tool_timeout_seconds=5,
        rate_limit_per_minute=100,
    )


@pytest.fixture
def planner() -> ScriptedPlanner:
    return ScriptedPlanner()


@pytest.fixture
def classifier() -> FakeClassifier:
    return FakeClassifier()


@pytest.fixture
def client(settings, planner, classifier):
    app = create_app(settings=settings, planner=planner, classifier=classifier, checkpointer=InMemorySaver())
    with TestClient(app) as c:
        c.headers.update({"X-API-Key": API_KEY})
        yield c


def chat(client, prompt: str, user_id: str = "learner") -> dict:
    response = client.post("/chat", json={"prompt": prompt, "user_id": user_id})
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, action_id: str, approve: bool, user_id: str = "approver"):
    return client.post(f"/approvals/{action_id}", json={"approve": approve, "user_id": user_id})
