"""Async client for a local Ollama server with structured (JSON-schema) outputs."""

import asyncio
import json
import logging
import random
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """Base class for LLM failures."""


class LLMUnavailableError(LLMError):
    """Ollama could not be reached or kept failing after retries (transient)."""


class LLMRequestError(LLMError):
    """Permanent request error, e.g. the model is not pulled. Not retried."""


class LLMOutputError(LLMError):
    """The model answered, but the output is not valid JSON for the requested schema."""


class LLMClient(Protocol):
    """Abstraction used by the graph, so tests can inject a fake model."""

    model_name: str

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T: ...


def inline_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return the model JSON schema with ``$ref``/``$defs`` resolved inline.

    Inlining keeps the schema simple for Ollama's grammar-constrained decoding.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            return {k: resolve(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)


class OllamaClient:
    """Calls ``POST /api/chat`` with ``format=<json schema>`` and validates the reply."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http_client
        self._settings = settings
        self._semaphore = asyncio.Semaphore(settings.llm_concurrency)
        self.model_name = settings.ollama_model

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        """Generate a structured response and parse it into ``schema``.

        Raises:
            LLMUnavailableError: Ollama unreachable / timing out after retries.
            LLMRequestError: permanent error such as a missing model.
            LLMOutputError: response is not valid for ``schema``.
        """
        payload = {
            "model": self._settings.ollama_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "format": inline_json_schema(schema),
            "options": {
                "temperature": self._settings.llm_temperature,
                "num_ctx": self._settings.llm_num_ctx,
            },
        }
        async with self._semaphore:
            data = await self._post_with_retries(payload)

        content = (data.get("message") or {}).get("content", "")
        try:
            return schema.model_validate_json(content)
        except ValidationError as exc:
            # Do not log the content itself: it can contain personal data from the CV.
            logger.warning("LLM output failed validation for %s: %s errors",
                           schema.__name__, exc.error_count())
            raise LLMOutputError(f"Model output did not match {schema.__name__}") from exc

    async def _post_with_retries(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        attempts = self._settings.llm_max_retries + 1
        last_error: Exception | None = None

        for attempt in range(attempts):
            try:
                response = await self._http.post(url, json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except json.JSONDecodeError as exc:
                        raise LLMOutputError("Ollama returned a non-JSON body") from exc
                if response.status_code not in RETRYABLE_STATUS:
                    raise LLMRequestError(self._describe_error(response))
                last_error = LLMUnavailableError(f"Ollama returned HTTP {response.status_code}")

            if attempt < attempts - 1:
                delay = self._settings.llm_backoff_base_seconds * (2**attempt)
                await asyncio.sleep(delay + random.uniform(0, delay / 2 if delay else 0))
                logger.info("Retrying Ollama call (attempt %s/%s)", attempt + 2, attempts)

        raise LLMUnavailableError(
            f"Ollama at {self._settings.ollama_base_url} is unavailable: {last_error!s}"
        ) from last_error

    def _describe_error(self, response: httpx.Response) -> str:
        try:
            detail = response.json().get("error", response.text)
        except json.JSONDecodeError:
            detail = response.text
        if response.status_code == 404:
            return (f"Model '{self._settings.ollama_model}' not found. "
                    f"Run: ollama pull {self._settings.ollama_model}")
        return f"Ollama request failed (HTTP {response.status_code}): {detail[:200]}"


def build_http_client(settings: Settings) -> httpx.AsyncClient:
    """Create the shared HTTP client with explicit, configurable timeouts."""
    timeout = httpx.Timeout(settings.llm_request_timeout_seconds,
                            connect=settings.llm_connect_timeout_seconds)
    return httpx.AsyncClient(timeout=timeout)


async def check_ollama(http_client: httpx.AsyncClient, settings: Settings) -> dict[str, Any]:
    """Return Ollama reachability and whether the configured model is pulled."""
    try:
        response = await http_client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags",
                                         timeout=settings.llm_connect_timeout_seconds)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        return {"ollama_reachable": False, "model": settings.ollama_model,
                "model_available": False, "detail": str(exc)}
    names = {m.get("name", "") for m in response.json().get("models", [])}
    available = settings.ollama_model in names or f"{settings.ollama_model}:latest" in names
    return {"ollama_reachable": True, "model": settings.ollama_model, "model_available": available}
