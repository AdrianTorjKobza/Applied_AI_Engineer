from types import SimpleNamespace

import httpx
import ollama
import pytest

from finance_coach.core.config import Settings
from finance_coach.domain.schemas import AnomalyExplanation
from finance_coach.llm.base import LLMConfigError, LLMOutputError, LLMTimeoutError, LLMUnavailableError
from finance_coach.llm.ollama_provider import OllamaProvider

MESSAGES = [{"role": "user", "content": "hi"}]


class ScriptedClient:
    def __init__(self, *effects) -> None:
        self.effects = list(effects)
        self.calls = 0

    async def chat(self, **kwargs):
        self.calls += 1
        effect = self.effects.pop(0)
        if isinstance(effect, Exception):
            raise effect
        return SimpleNamespace(message=SimpleNamespace(content=effect))


def _provider(client, attempts: int = 3) -> OllamaProvider:
    return OllamaProvider(Settings(llm_max_attempts=attempts), client=client)  # type: ignore[arg-type]


async def _call(provider):
    return await provider.generate_structured(messages=MESSAGES, schema=AnomalyExplanation, temperature=0)


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    async def instant(_seconds):
        return None

    monkeypatch.setattr("asyncio.sleep", instant)


async def test_success_parses_schema() -> None:
    result = await _call(_provider(ScriptedClient('{"explanation": "a", "suggested_action": "b"}')))
    assert result.suggested_action == "b"


async def test_transient_timeout_is_retried_then_succeeds() -> None:
    client = ScriptedClient(httpx.ReadTimeout("t"), '{"explanation": "a", "suggested_action": "b"}')
    await _call(_provider(client))
    assert client.calls == 2


async def test_retry_exhaustion_raises_timeout() -> None:
    client = ScriptedClient(*[httpx.ReadTimeout("t")] * 3)
    with pytest.raises(LLMTimeoutError):
        await _call(_provider(client))
    assert client.calls == 3


async def test_connection_error_maps_to_unavailable() -> None:
    with pytest.raises(LLMUnavailableError):
        await _call(_provider(ScriptedClient(ConnectionError("x")), attempts=1))


async def test_model_not_found_is_not_retried() -> None:
    client = ScriptedClient(ollama.ResponseError("model not found", 404))
    with pytest.raises(LLMConfigError, match="ollama pull"):
        await _call(_provider(client))
    assert client.calls == 1


async def test_rate_limit_is_transient() -> None:
    client = ScriptedClient(ollama.ResponseError("busy", 429), '{"explanation": "a", "suggested_action": "b"}')
    await _call(_provider(client))
    assert client.calls == 2


async def test_malformed_json_raises_output_error_without_retry() -> None:
    client = ScriptedClient('{"explanation": 1')
    with pytest.raises(LLMOutputError):
        await _call(_provider(client))
    assert client.calls == 1
