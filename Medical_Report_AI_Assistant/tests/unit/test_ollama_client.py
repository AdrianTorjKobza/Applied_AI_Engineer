import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import LLMError, LLMOutputError, LLMTimeoutError, LLMUnavailableError
from app.llm.ollama_client import OllamaClient
from app.schemas.findings import ReportClassification

Handler = Callable[[httpx.Request], httpx.Response]


def make_client(settings: Settings, handler: Handler) -> tuple[OllamaClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(recording))
    return OllamaClient(http, settings), seen


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})


async def classify(client: OllamaClient) -> ReportClassification:
    return await client.generate_structured(system="s", user="u", schema=ReportClassification)


async def test_success_sends_schema_and_options(settings: Settings) -> None:
    client, seen = make_client(settings, lambda r: chat_response('{"report_type": "lab"}'))
    result = await classify(client)
    assert result.report_type == "lab"
    body = json.loads(seen[0].content)
    assert body["model"] == settings.ollama_model
    assert body["format"]["properties"]["report_type"]["enum"]
    assert body["options"] == {"temperature": settings.llm_temperature, "num_ctx": settings.ollama_num_ctx}
    assert body["stream"] is False


async def test_temperature_override(settings: Settings) -> None:
    client, seen = make_client(settings, lambda r: chat_response('{"report_type": "lab"}'))
    await client.generate_structured(system="s", user="u", schema=ReportClassification, temperature=0.7)
    assert json.loads(seen[0].content)["options"]["temperature"] == 0.7


@pytest.mark.parametrize("content", ["not json", '{"report_type": "xray"}', ""])
async def test_invalid_output_raises(settings: Settings, content: str) -> None:
    client, _ = make_client(settings, lambda r: chat_response(content))
    with pytest.raises(LLMOutputError):
        await classify(client)


async def test_connection_errors_retried_then_unavailable(settings: Settings) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client, seen = make_client(settings, refuse)
    with pytest.raises(LLMUnavailableError):
        await classify(client)
    assert len(seen) == settings.llm_max_retries


async def test_transient_5xx_then_success(settings: Settings) -> None:
    responses = iter([httpx.Response(503), chat_response('{"report_type": "radiology"}')])
    client, seen = make_client(settings, lambda r: next(responses))
    assert (await classify(client)).report_type == "radiology"
    assert len(seen) == 2


async def test_read_timeout_is_not_retried(settings: Settings) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client, seen = make_client(settings, slow)
    with pytest.raises(LLMTimeoutError):
        await classify(client)
    assert len(seen) == 1


async def test_missing_model_is_unavailable_without_retry(settings: Settings) -> None:
    client, seen = make_client(settings, lambda r: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(LLMUnavailableError, match="ollama pull"):
        await classify(client)
    assert len(seen) == 1


async def test_bad_request_is_permanent(settings: Settings) -> None:
    client, seen = make_client(settings, lambda r: httpx.Response(400))
    with pytest.raises(LLMError):
        await classify(client)
    assert len(seen) == 1


async def test_cancellation_propagates(settings: Settings) -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return chat_response("{}")

    http = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(hang))
    task = asyncio.create_task(classify(OllamaClient(http, settings)))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_health_reports_model_availability(settings: Settings) -> None:
    tags = {"models": [{"name": "qwen2.5:7b"}, {"name": "llama3:latest"}]}
    client, _ = make_client(settings, lambda r: httpx.Response(200, json=tags))
    health = await client.check_health()
    assert health.reachable and health.model_available


async def test_health_unreachable(settings: Settings) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client, _ = make_client(settings, refuse)
    health = await client.check_health()
    assert not health.reachable and not health.model_available
