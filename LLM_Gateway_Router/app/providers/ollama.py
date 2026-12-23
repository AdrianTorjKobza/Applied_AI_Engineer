"""Ollama provider using the native ``/api/chat`` endpoint."""

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.providers.base import (
    ProviderBadRequestError,
    ProviderModelNotFoundError,
    ProviderRateLimitError,
    ProviderRequest,
    ProviderResponse,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.services.tokens import estimate_messages_tokens, estimate_tokens


class _OllamaMessage(BaseModel):
    role: str = "assistant"
    content: str


class _OllamaChatResponse(BaseModel):
    model: str
    message: _OllamaMessage
    done_reason: str | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class OllamaProvider:
    """Talks to a local Ollama server through a shared ``httpx.AsyncClient``.

    The client (base URL + timeouts) is owned by the application lifespan.
    """

    name = "ollama"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "stream": False,
            "options": self._options(request),
        }
        if request.response_format is not None:
            payload["format"] = request.response_format

        try:
            response = await self._client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Ollama timed out for model '{request.model}'") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama is unreachable") from exc

        self._raise_for_status(response, request.model)

        try:
            parsed = _OllamaChatResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise ProviderResponseError("Ollama returned an unexpected payload") from exc

        # Ollama omits prompt_eval_count when the prompt is served from its KV cache.
        prompt_tokens = parsed.prompt_eval_count or estimate_messages_tokens(request.messages)
        completion_tokens = parsed.eval_count or estimate_tokens(parsed.message.content)
        return ProviderResponse(
            content=parsed.message.content,
            model=request.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason="length" if parsed.done_reason == "length" else "stop",
        )

    async def health(self) -> bool:
        try:
            response = await self._client.get("/api/tags", timeout=2.0)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    @staticmethod
    def _options(request: ProviderRequest) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": request.temperature}
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if request.top_p is not None:
            options["top_p"] = request.top_p
        return options

    @staticmethod
    def _raise_for_status(response: httpx.Response, model: str) -> None:
        status = response.status_code
        if status < 400:
            return
        if status == 404:
            raise ProviderModelNotFoundError(
                f"Model '{model}' is not available in Ollama (run: ollama pull {model})"
            )
        if status == 429:
            raise ProviderRateLimitError(
                "Ollama rate limited the request", retry_after=_parse_retry_after(response)
            )
        if status >= 500:
            raise ProviderUnavailableError(f"Ollama returned HTTP {status}")
        raise ProviderBadRequestError(f"Ollama rejected the request (HTTP {status})")


def _parse_retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None
