import json

import httpx
import pytest

from app.llm import (
    LLMOutputError,
    LLMRequestError,
    LLMUnavailableError,
    OllamaClient,
    inline_json_schema,
)
from app.schemas import DraftRubric, LLMEvaluation

pytestmark = pytest.mark.anyio
VALID = {"job_title": "Engineer", "requirements": [{"description": "Python", "type": "must_have"}]}


def client_with(handler, settings) -> OllamaClient:
    return OllamaClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), settings)


def ok(content: dict | str) -> httpx.Response:
    body = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={"message": {"role": "assistant", "content": body}})


async def test_sends_schema_and_parses_response(settings):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok(VALID)

    result = await client_with(handler, settings).generate(system="s", user="u", schema=DraftRubric)
    assert result.job_title == "Engineer"
    assert seen["format"]["type"] == "object" and seen["options"]["temperature"] == 0.0
    assert seen["stream"] is False


async def test_retries_transient_errors_then_succeeds(settings):
    responses = iter([httpx.Response(503), httpx.Response(429), ok(VALID)])
    result = await client_with(lambda r: next(responses), settings).generate(
        system="s", user="u", schema=DraftRubric)
    assert result.requirements[0].description == "Python"


async def test_timeout_exhaustion_raises_unavailable(settings):
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMUnavailableError):
        await client_with(handler, settings).generate(system="s", user="u", schema=DraftRubric)
    assert len(calls) == settings.llm_max_retries + 1


async def test_missing_model_is_not_retried(settings):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, json={"error": "model not found"})

    with pytest.raises(LLMRequestError, match="ollama pull"):
        await client_with(handler, settings).generate(system="s", user="u", schema=DraftRubric)
    assert len(calls) == 1


async def test_invalid_output_raises_output_error(settings):
    with pytest.raises(LLMOutputError):
        await client_with(lambda r: ok("not json"), settings).generate(
            system="s", user="u", schema=DraftRubric)


def test_schema_is_inlined_for_ollama():
    schema = inline_json_schema(LLMEvaluation)
    assert "$defs" not in json.dumps(schema) and "$ref" not in json.dumps(schema)
