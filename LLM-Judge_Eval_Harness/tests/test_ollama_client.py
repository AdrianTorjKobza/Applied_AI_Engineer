import asyncio
import json

import httpx
import pytest

from eval_harness.clients.ollama import OllamaClient
from eval_harness.errors import OllamaRequestError, OllamaResponseError, OllamaUnavailableError

from .conftest import chat_response, tags_response

pytestmark = pytest.mark.anyio


def _client(settings, handler, sleeps=None):
    async def fake_sleep(delay: float) -> None:
        if sleeps is not None:
            sleeps.append(delay)

    http = httpx.AsyncClient(base_url="http://ollama", transport=httpx.MockTransport(handler))
    return OllamaClient(http, settings, sleep=fake_sleep)


async def test_chat_sends_deterministic_payload(settings) -> None:
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return chat_response("hi")

    out = await _client(settings, handler).chat(
        "qwen2.5:7b", [{"role": "user", "content": "x"}], schema={"type": "object"}, seed=7
    )
    assert out == "hi"
    assert seen["stream"] is False
    assert seen["options"] == {"temperature": 0.0, "seed": 7, "num_ctx": 4096}
    assert seen["format"] == {"type": "object"}


async def test_retries_5xx_then_succeeds(settings) -> None:
    calls = iter([httpx.Response(503), chat_response("ok")])
    assert await _client(settings, lambda r: next(calls)).chat("m", []) == "ok"


async def test_timeout_then_success(settings) -> None:
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return chat_response("ok")

    assert await _client(settings, handler).chat("m", []) == "ok"
    assert attempts["n"] == 2


async def test_retry_exhaustion_raises_unavailable(settings) -> None:
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(OllamaUnavailableError, match="3 attempt"):
        await _client(settings, handler).chat("m", [])
    assert attempts["n"] == settings.max_retries == 3


async def test_4xx_is_not_retried(settings) -> None:
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        return httpx.Response(404, json={"error": "model 'x' not found"})

    with pytest.raises(OllamaRequestError, match="not found"):
        await _client(settings, handler).chat("x", [])
    assert attempts["n"] == 1


async def test_rate_limit_respects_retry_after(settings) -> None:
    settings.retry_max_wait_s = 30
    sleeps: list[float] = []
    calls = iter([httpx.Response(429, headers={"Retry-After": "5"}), chat_response("ok")])
    assert await _client(settings, lambda r: next(calls), sleeps).chat("m", []) == "ok"
    assert sleeps == [5.0]


async def test_malformed_response(settings) -> None:
    with pytest.raises(OllamaResponseError):
        await _client(settings, lambda r: httpx.Response(200, json={"nope": 1})).chat("m", [])


async def test_list_models(settings) -> None:
    models = await _client(settings, lambda r: tags_response("qwen2.5:7b")).list_models()
    assert models == {"qwen2.5:7b": "sha256:abc123"}


async def test_concurrency_is_capped(settings) -> None:
    settings.max_concurrent_requests = 2
    state = {"now": 0, "peak": 0}

    async def handler(request):
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        return chat_response("ok")

    client = _client(settings, handler)
    await asyncio.gather(*(client.chat("m", []) for _ in range(6)))
    assert state["peak"] == 2


async def test_cancellation_propagates(settings) -> None:
    async def handler(request):
        await asyncio.sleep(10)
        return chat_response("late")

    task = asyncio.create_task(_client(settings, handler).chat("m", []))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
