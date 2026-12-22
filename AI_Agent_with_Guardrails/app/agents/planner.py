"""The Planner: decides the agent's next step.

The graph depends on the ``Planner`` protocol, not on Ollama, so tests can
inject a scripted planner and run the full graph without a model.
"""

import json
from typing import Protocol

import httpx
from ollama import ResponseError
from pydantic import ValidationError

from app.core.errors import PlannerError
from app.prompts import load_prompt
from app.schemas.agent import AgentStep

Message = dict[str, str]  # {"role": "user" | "assistant", "content": "..."}

_ROLE_MAP = {"user": "human", "assistant": "ai"}
_RETRY_HINT = (
    "Your previous reply was not valid. Reply with ONE JSON object matching the schema: "
    'either {"action": "tool", "tool": ..., "args": {...}} or {"action": "final", "answer": "..."}.'
)


class Planner(Protocol):
    def next_step(self, messages: list[Message]) -> AgentStep:
        """Raises PlannerError if the model is unavailable or keeps returning invalid output."""
        ...


def parse_step(raw: str) -> AgentStep:
    try:
        return AgentStep.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise PlannerError("Model returned invalid structured output") from exc


class OllamaPlanner:
    """Qwen 2.5 via Ollama, constrained to the ``AgentStep`` JSON schema."""

    def __init__(self, llm, max_format_retries: int = 1) -> None:
        self._llm = llm
        self._system_prompt = load_prompt("agent_system")
        self._max_retries = max_format_retries

    def next_step(self, messages: list[Message]) -> AgentStep:
        chat = [("system", self._system_prompt)] + [(_ROLE_MAP[m["role"]], m["content"]) for m in messages]
        for attempt in range(self._max_retries + 1):
            try:
                reply = self._llm.invoke(chat)
            except (httpx.HTTPError, ConnectionError, ResponseError) as exc:
                # Not retried: a local Ollama that is down will not recover in milliseconds.
                raise PlannerError("Local model unavailable") from exc
            try:
                return parse_step(str(reply.content))
            except PlannerError:
                if attempt == self._max_retries:
                    raise
                # Only malformed output is retried, once, with a corrective hint.
                chat = chat + [("ai", str(reply.content)[:2000]), ("human", _RETRY_HINT)]
        raise PlannerError("unreachable")  # pragma: no cover
