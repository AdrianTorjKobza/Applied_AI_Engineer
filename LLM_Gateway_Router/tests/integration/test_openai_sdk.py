"""The gateway must be a drop-in replacement for the OpenAI API."""

from collections.abc import Callable
from typing import Any

import httpx
from openai import AsyncOpenAI

from tests.conftest import API_KEY, HARD_PROMPT, OllamaMock


async def test_openai_sdk_compatibility(
    make_client: Callable[..., Any], ollama: OllamaMock
) -> None:
    async with make_client() as (_, app):
        http_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app))
        sdk = AsyncOpenAI(
            base_url="http://gateway.test/v1", api_key=API_KEY, http_client=http_client
        )
        completion = await sdk.chat.completions.create(
            model="auto", messages=[{"role": "user", "content": HARD_PROMPT}], temperature=0
        )
        assert completion.model == "qwen2.5:7b"
        assert completion.choices[0].message.content == "answer from qwen2.5:7b"
        assert completion.usage is not None and completion.usage.total_tokens == 30
        await http_client.aclose()
