from types import SimpleNamespace

import httpx
import pytest

from app.agents.planner import OllamaPlanner
from app.core.errors import PlannerError


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(content=reply)


MSGS = [{"role": "user", "content": "hi"}]


def test_valid_step_parsed_and_system_prompt_first():
    llm = FakeLLM(['{"action":"tool","tool":"sql_read","args":{"limit":3}}'])
    step = OllamaPlanner(llm).next_step(MSGS)
    assert step.tool == "sql_read"
    assert llm.calls[0][0][0] == "system"


def test_malformed_output_retried_once():
    llm = FakeLLM(["not json", '{"action":"final","answer":"ok"}'])
    assert OllamaPlanner(llm).next_step(MSGS).answer == "ok"
    assert len(llm.calls) == 2


def test_persistent_malformed_output_fails_closed():
    llm = FakeLLM(["nope", '{"action":"tool"}'])
    with pytest.raises(PlannerError):
        OllamaPlanner(llm).next_step(MSGS)


def test_unknown_tool_rejected_by_schema():
    llm = FakeLLM(['{"action":"tool","tool":"rm_rf","args":{}}', '{"action":"tool","tool":"shell"}'])
    with pytest.raises(PlannerError):
        OllamaPlanner(llm).next_step(MSGS)


def test_connection_error_not_retried():
    llm = FakeLLM([httpx.ConnectError("refused")])
    with pytest.raises(PlannerError, match="unavailable"):
        OllamaPlanner(llm).next_step(MSGS)
    assert len(llm.calls) == 1
