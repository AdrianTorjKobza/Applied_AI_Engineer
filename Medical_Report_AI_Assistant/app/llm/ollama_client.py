"""Async Ollama client with structured outputs, bounded retries and error mapping."""

import asyncio
import logging
from typing import Any

import httpx
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from app.core.config import Settings
from app.core.errors import LLMError, LLMOutputError, LLMTimeoutError, LLMUnavailableError
from app.llm.base import LLMHealth, T

logger = logging.getLogger(__name__)


class _TransientServerError(Exception):
    """Ollama returned a 5xx; worth retrying."""


# Only connection-level failures and 5xx are retried. A read timeout on a long
# local generation is NOT retried: repeating a multi-minute call rarely helps
# and would multiply the user's wait.
_RETRYABLE = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.RemoteProtocolError,
    _TransientServerError,
)


def build_http_client(settings: Settings) -> httpx.AsyncClient:
    """Create the shared HTTP client with explicit connect and request timeouts."""
    timeout = httpx.Timeout(settings.llm_request_timeout_s, connect=settings.llm_connect_timeout_s)
    return httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=timeout)


class OllamaClient:
    """Calls Ollama's ``/api/chat`` with a JSON schema in ``format``.

    A semaphore bounds concurrent generations, since a single local GPU
    serialises work anyway and parallel requests only increase latency.
    """

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._s = settings
        self._semaphore = asyncio.Semaphore(settings.llm_max_concurrency)
        self.model_name = settings.ollama_model

    async def generate_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        temperature: float | None = None,
    ) -> T:
        payload: dict[str, Any] = {
            "model": self._s.ollama_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema.model_json_schema(),
            "stream": False,
            "options": {
                "temperature": self._s.llm_temperature if temperature is None else temperature,
                "num_ctx": self._s.ollama_num_ctx,
            },
            "keep_alive": self._s.ollama_keep_alive,
        }
        async with self._semaphore:
            data = await self._post_with_retry(payload)

        content = data.get("message", {}).get("content") if isinstance(data, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMOutputError("The model returned an empty response.")
        try:
            return schema.model_validate_json(content)
        except ValidationError as exc:
            logger.warning(
                "llm_output_validation_failed",
                extra={"schema": schema.__name__, "error_count": exc.error_count()},
            )
            raise LLMOutputError("The model returned output that did not match the schema.") from exc

    async def check_health(self) -> LLMHealth:
        try:
            resp = await self._http.get("/api/tags", timeout=self._s.llm_connect_timeout_s)
            resp.raise_for_status()
            names = {m.get("name", "") for m in resp.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return LLMHealth(reachable=False, model_available=False)
        model = self._s.ollama_model
        return LLMHealth(reachable=True, model_available=model in names or f"{model}:latest" in names)

    async def _post_with_retry(self, payload: dict[str, Any]) -> dict[str, Any]:
        retrying = AsyncRetrying(
            stop=stop_after_attempt(self._s.llm_max_retries),
            wait=wait_random_exponential(multiplier=0.5, max=self._s.llm_retry_max_wait_s),
            retry=retry_if_exception_type(_RETRYABLE),
            reraise=True,
        )
        try:
            async for attempt in retrying:
                with attempt:
                    return await self._post(payload)
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
            raise LLMTimeoutError("The model did not respond in time. Try a shorter report.") from exc
        except _RETRYABLE as exc:
            raise LLMUnavailableError(
                "The local model server (Ollama) is unavailable. Is `ollama serve` running?"
            ) from exc
        raise AssertionError("unreachable")  # pragma: no cover

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        resp = await self._http.post("/api/chat", json=payload)
        if resp.status_code >= 500:
            raise _TransientServerError(resp.status_code)
        if resp.status_code == 404:
            model = self._s.ollama_model
            raise LLMUnavailableError(f"Model '{model}' is not installed. Run: ollama pull {model}")
        if resp.status_code >= 400:
            raise LLMError("The model server rejected the request.")
        try:
            data: dict[str, Any] = resp.json()
        except ValueError as exc:
            raise LLMOutputError("The model server returned a malformed response.") from exc
        return data
