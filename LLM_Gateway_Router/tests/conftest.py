"""Shared fixtures: isolated settings, mocked Ollama and an in-process gateway client."""

import json
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app
from app.providers.base import LLMProvider

ROOT = Path(__file__).resolve().parents[1]
OLLAMA_URL = "http://ollama.test"
API_KEY = "test-key"

OllamaHandler = Callable[[dict[str, Any], httpx.Request], httpx.Response]


def ollama_reply(
    model: str, content: str | None = None, prompt: int = 20, completion: int = 10
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "message": {"role": "assistant", "content": content or f"answer from {model}"},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": prompt,
            "eval_count": completion,
        },
    )


def default_handler(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
    return ollama_reply(body["model"])


class OllamaMock:
    """Routes ``POST /api/chat`` through a swappable handler and records models called."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.handler: OllamaHandler = default_handler
        self.calls: list[str] = []
        router.post("/api/chat").mock(side_effect=self._dispatch)
        router.get("/api/tags").respond(200, json={"models": []})

    def _dispatch(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append(body["model"])
        return self.handler(body, request)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        api_keys=API_KEY,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        models_config_path=ROOT / "config" / "models.yaml",
        ollama_base_url=OLLAMA_URL,
        backoff_base_seconds=0,
        backoff_max_seconds=0,
        mock_cloud_latency_ms=0,
        chaos_latency_ms=0,
        log_level="WARNING",
    )


@pytest.fixture
def ollama() -> Iterator[OllamaMock]:
    with respx.mock(base_url=OLLAMA_URL, assert_all_called=False) as router:
        yield OllamaMock(router)


async def _client_for(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://gateway.test",
            headers={"Authorization": f"Bearer {API_KEY}"},
        ) as client:
            yield client


@pytest.fixture
def make_client(settings: Settings, ollama: OllamaMock) -> Callable[..., Any]:
    """Factory: ``async with make_client(**overrides) as (client, app)``."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _make(
        provider_overrides: Mapping[str, LLMProvider] | None = None, **setting_overrides: Any
    ) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI]]:
        cfg = settings.model_copy(update=setting_overrides)
        app = create_app(cfg, provider_overrides)
        async for client in _client_for(app):
            yield client, app

    return _make


@pytest.fixture
async def client(make_client: Callable[..., Any]) -> AsyncIterator[httpx.AsyncClient]:
    async with make_client() as (c, _):
        yield c


def chat_body(prompt: str, **extra: Any) -> dict[str, Any]:
    return {"model": "auto", "messages": [{"role": "user", "content": prompt}], **extra}


EASY_PROMPT = "What is the capital of France?"
HARD_PROMPT = (
    "Design a rate limiter for a multi-region API. Compare token bucket and sliding window "
    "and explain the trade-offs step by step."
)
