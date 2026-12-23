import random
from collections.abc import Callable
from typing import Any

import httpx

from app.providers.base import ProviderRequest, ProviderResponse, ProviderUnavailableError
from app.providers.mock_flaky import MockFlakyProvider
from tests.conftest import EASY_PROMPT, HARD_PROMPT, OllamaMock, chat_body, ollama_reply


async def flush(app: Any) -> None:
    await app.state.runtime.tracker.flush()


async def test_easy_prompt_routes_to_small_model(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT))
    assert res.status_code == 200
    body = res.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "qwen2.5:1.5b"
    assert body["gateway"]["tier"] == "easy"
    assert body["usage"] == {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}
    assert res.headers["X-Gateway-Model"] == "qwen2.5:1.5b"
    assert res.headers["X-Gateway-Route"].startswith("easy;")
    assert "X-Request-ID" in res.headers
    assert ollama.calls == ["qwen2.5:1.5b"]


async def test_hard_prompt_routes_to_large_model(client: httpx.AsyncClient) -> None:
    res = await client.post("/v1/chat/completions", json=chat_body(HARD_PROMPT))
    assert res.json()["gateway"]["tier"] == "hard"
    assert res.json()["model"] == "qwen2.5:7b"
    assert res.headers["X-Cost-USD"] == "0.000025000"  # 20*0.5/1M + 10*1.5/1M


async def test_alias_and_explicit_model(client: httpx.AsyncClient) -> None:
    res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT, model="smart"))
    assert res.json()["model"] == "qwen2.5:7b"
    assert res.json()["gateway"]["route_reason"] == "alias:smart"
    res = await client.post(
        "/v1/chat/completions", json=chat_body(HARD_PROMPT, model="mock-premium")
    )
    assert res.json()["model"] == "mock-premium"
    assert res.json()["gateway"]["tier"] is None


async def test_repeated_deterministic_request_is_cached(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    body = chat_body(EASY_PROMPT, temperature=0)
    first = await client.post("/v1/chat/completions", json=body)
    second = await client.post("/v1/chat/completions", json=body)
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"
    assert second.headers["X-Cost-USD"] == "0"
    assert second.json()["choices"] == first.json()["choices"]
    assert ollama.calls == ["qwen2.5:1.5b"]


async def test_non_deterministic_request_bypasses_cache(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    body = chat_body(EASY_PROMPT, temperature=0.8)
    for _ in range(2):
        res = await client.post("/v1/chat/completions", json=body)
        assert res.headers["X-Cache"] == "BYPASS"
    assert len(ollama.calls) == 2
    forced = await client.post(
        "/v1/chat/completions", json=body, headers={"X-Cache-Policy": "force"}
    )
    assert forced.headers["X-Cache"] == "MISS"


async def test_timeout_falls_back_to_next_model(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    def handler(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
        if body["model"] == "qwen2.5:7b":
            raise httpx.ReadTimeout("slow", request=request)
        return ollama_reply(body["model"])

    ollama.handler = handler
    res = await client.post("/v1/chat/completions", json=chat_body(HARD_PROMPT))
    assert res.status_code == 200
    gw = res.json()["gateway"]
    assert gw["model_used"] == "mock-premium"
    assert gw["fallback_count"] == 1
    assert gw["attempts"][0] == {
        **gw["attempts"][0],
        "model": "qwen2.5:7b",
        "status": "failed",
        "error_type": "timeout",
        "tries": 3,
    }
    assert ollama.calls == ["qwen2.5:7b"] * 3  # 1 try + 2 retries


async def test_missing_model_skips_without_retry(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    def handler(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if body["model"] == "qwen2.5:1.5b":
            return httpx.Response(404, json={"error": "model not found"})
        return ollama_reply(body["model"])

    ollama.handler = handler
    res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT))
    assert res.json()["model"] == "qwen2.5:7b"
    assert res.json()["gateway"]["attempts"][0]["error_type"] == "model_not_found"
    assert ollama.calls == ["qwen2.5:1.5b", "qwen2.5:7b"]


class DownProvider:
    name = "mock_cloud"

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        raise ProviderUnavailableError("cloud down")

    async def health(self) -> bool:
        return False


async def test_all_providers_failed_returns_502(
    make_client: Callable[..., Any], ollama: OllamaMock
) -> None:
    ollama.handler = lambda body, req: httpx.Response(503)
    async with make_client({"mock_cloud": DownProvider()}, max_retries=0) as (client, app):
        res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT))
        assert res.status_code == 502
        error = res.json()["error"]
        assert error["type"] == "all_providers_failed"
        assert [a["model"] for a in error["details"]["attempts"]] == [
            "qwen2.5:1.5b",
            "qwen2.5:7b",
            "mock-premium",
        ]
        await flush(app)
        usage = (await client.get("/v1/usage")).json()
        assert usage["errors"] == 1


async def test_bad_request_from_provider_returns_400(
    client: httpx.AsyncClient, ollama: OllamaMock
) -> None:
    ollama.handler = lambda body, req: httpx.Response(400, json={"error": "bad"})
    res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT))
    assert res.status_code == 400
    assert ollama.calls == ["qwen2.5:1.5b"]


async def test_chaos_mode_adds_flaky_provider_first(
    make_client: Callable[..., Any], ollama: OllamaMock
) -> None:
    always_fail = MockFlakyProvider(failure_rate=1.0, latency_ms=0, rng=random.Random(1))
    async with make_client({"mock_flaky": always_fail}, max_retries=0) as (client, _):
        toggle = await client.post("/admin/chaos", json={"enabled": True})
        assert toggle.json() == {"enabled": True}
        res = await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT))
        gw = res.json()["gateway"]
        assert gw["attempts"][0]["model"] == "mock-flaky"
        assert gw["attempts"][0]["status"] == "failed"
        assert gw["model_used"] == "qwen2.5:1.5b"
        assert gw["fallback_count"] == 1


async def test_usage_report_shows_savings(client: httpx.AsyncClient) -> None:
    for prompt in (EASY_PROMPT, EASY_PROMPT, HARD_PROMPT):
        await client.post("/v1/chat/completions", json=chat_body(prompt, temperature=0))
    await flush(client._transport.app)  # type: ignore[attr-defined]
    usage = (await client.get("/v1/usage", params={"group_by": "tier"})).json()
    assert usage["total_requests"] == 3
    assert usage["cache_hit_rate"] == round(1 / 3, 4)
    assert float(usage["savings_usd"]) > 0
    assert {g["key"] for g in usage["groups"]} == {"easy", "hard"}
    recent = (await client.get("/v1/usage/recent", params={"limit": 5})).json()
    assert len(recent) == 3


async def test_auth_and_validation_errors(client: httpx.AsyncClient) -> None:
    res = await client.post(
        "/v1/chat/completions", json=chat_body("hi"), headers={"Authorization": "Bearer nope"}
    )
    assert res.status_code == 401 and res.json()["error"]["type"] == "invalid_api_key"

    res = await client.post("/v1/chat/completions", json=chat_body("hi", model="gpt-99"))
    assert res.status_code == 400 and res.json()["error"]["type"] == "unknown_model"

    res = await client.post("/v1/chat/completions", json=chat_body("hi", stream=True))
    assert res.status_code == 400

    res = await client.post("/v1/chat/completions", json={"messages": []})
    assert res.status_code == 400 and res.json()["error"]["type"] == "invalid_request"

    res = await client.post(
        "/v1/chat/completions", json=chat_body("hi"), headers={"X-Cache-Policy": "sometimes"}
    )
    assert res.status_code == 400


async def test_models_health_cache_and_playground(client: httpx.AsyncClient) -> None:
    models = (await client.get("/v1/models")).json()
    ids = {m["id"] for m in models["data"]}
    assert {"auto", "fast", "smart", "qwen2.5:7b", "mock-premium"} <= ids

    await client.post("/v1/chat/completions", json=chat_body(EASY_PROMPT, temperature=0))
    health = (await client.get("/health")).json()
    assert health["status"] == "ok"
    assert health["cache"]["entries"] == 1
    assert health["circuits"]["qwen2.5:1.5b"]["state"] == "closed"

    assert (await client.delete("/admin/cache")).json() == {"cleared": 1}

    page = await client.get("/playground")
    assert page.status_code == 200 and "LLM Gateway" in page.text
    assert (await client.get("/")).status_code == 307
