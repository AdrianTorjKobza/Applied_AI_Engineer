"""Async gateway to the local Ollama API."""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from eval_harness.config import Settings
from eval_harness.errors import OllamaRequestError, OllamaResponseError, OllamaUnavailableError

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def normalize_model_name(name: str) -> str:
    """Ollama treats ``qwen2.5`` as ``qwen2.5:latest``."""
    return name if ":" in name else f"{name}:latest"


class OllamaClient:
    """Thin client for ``/api/chat`` and ``/api/tags``.

    * Every request has connect and overall timeouts (set on the ``httpx.AsyncClient``).
    * Only temporary failures are retried: transport errors, timeouts, 429 and 5xx.
      Generation has no side effects, so retrying ``/api/chat`` is safe.
    * A semaphore caps in-flight requests so judge votes cannot overload Ollama.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: Settings,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._http = http
        self._s = settings
        self._sem = asyncio.Semaphore(settings.max_concurrent_requests)
        self._sleep = sleep

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> str:
        """Run a non-streaming chat completion and return the message content."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": self._s.temperature,
                "seed": self._s.seed if seed is None else seed,
                "num_ctx": self._s.num_ctx,
            },
        }
        if schema is not None:
            payload["format"] = schema  # Ollama structured outputs (JSON schema)

        data = await self._request("POST", "/api/chat", payload)
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise OllamaResponseError("Ollama /api/chat response has no message content")
        return content

    async def list_models(self) -> dict[str, str]:
        """Return ``{model_name: digest}`` for all locally available models."""
        data = await self._request("GET", "/api/tags")
        models = data.get("models")
        digests: dict[str, str] = {}
        for entry in models if isinstance(models, list) else []:
            if not isinstance(entry, dict):
                continue
            digest = str(entry.get("digest", ""))
            for key in ("name", "model"):
                if isinstance(entry.get(key), str):
                    digests[entry[key]] = digest
        return digests

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        attempts = self._s.max_retries
        last_error = "unknown error"
        for attempt in range(1, attempts + 1):
            retry_after: float | None = None
            try:
                async with self._sem:
                    response = await self._http.request(method, path, json=payload)
            except httpx.TimeoutException as exc:
                last_error = f"timeout ({type(exc).__name__})"
            except httpx.TransportError as exc:
                last_error = f"connection error ({type(exc).__name__})"
            else:
                if response.status_code in RETRYABLE_STATUS:
                    last_error = f"HTTP {response.status_code}"
                    retry_after = _parse_retry_after(response)
                elif response.is_error:
                    raise OllamaRequestError(
                        f"Ollama rejected {method} {path} (HTTP {response.status_code}): "
                        f"{_error_detail(response)}"
                    )
                else:
                    return _json_object(response, path)

            if attempt < attempts:
                delay = self._backoff(attempt, retry_after)
                logger.warning(
                    "Ollama %s %s failed (%s); retry %d/%d in %.1fs",
                    method, path, last_error, attempt, attempts - 1, delay,
                )
                await self._sleep(delay)

        raise OllamaUnavailableError(
            f"Ollama {method} {path} failed after {attempts} attempt(s): {last_error}. "
            f"Is Ollama running at {self._s.ollama_base_url}?"
        )

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        """Exponential backoff with full jitter, honouring Retry-After when present."""
        ceiling = min(self._s.retry_max_wait_s, self._s.retry_backoff_s * 2 ** (attempt - 1))
        delay = random.uniform(0, ceiling)
        if retry_after is not None:
            delay = max(delay, min(retry_after, self._s.retry_max_wait_s))
        return delay


def _parse_retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict) and "error" in body:
        return str(body["error"])
    return str(body)[:200]


def _json_object(response: httpx.Response, path: str) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as exc:
        raise OllamaResponseError(f"Ollama {path} returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise OllamaResponseError(f"Ollama {path} returned unexpected JSON")
    return body


def build_http_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """Create the shared HTTP client with explicit timeouts."""
    timeout = httpx.Timeout(settings.request_timeout_s, connect=settings.connect_timeout_s)
    return httpx.AsyncClient(
        base_url=settings.ollama_base_url, timeout=timeout, transport=transport
    )
