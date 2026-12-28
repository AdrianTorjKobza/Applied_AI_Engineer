"""Ollama implementation of :class:`LLMProvider` using JSON-schema constrained decoding."""

import logging
from typing import Any

import httpx
import ollama
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from finance_coach.core.config import Settings
from finance_coach.domain.schemas import LLMHealth
from finance_coach.llm.base import (
    ChatMessage,
    LLMConfigError,
    LLMOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    T,
)

logger = logging.getLogger(__name__)

# HTTP statuses that indicate a transient server-side condition worth retrying.
_TRANSIENT_STATUS = {408, 429, 500, 502, 503, 504}


class OllamaProvider:
    """Talks to a local Ollama server (default model ``qwen2.5:7b``).

    Structured output: the Pydantic JSON schema is passed via Ollama's ``format`` parameter
    (constrained decoding), and the answer is validated again with Pydantic.
    """

    def __init__(self, settings: Settings, client: ollama.AsyncClient | None = None) -> None:
        self._settings = settings
        self._client = client or ollama.AsyncClient(
            host=settings.ollama_host,
            timeout=httpx.Timeout(settings.llm_request_timeout_s, connect=settings.llm_connect_timeout_s),
        )

    @property
    def model_name(self) -> str:
        return self._settings.ollama_model

    async def generate_structured(self, *, messages: list[ChatMessage], schema: type[T], temperature: float) -> T:
        retrying = AsyncRetrying(
            stop=stop_after_attempt(self._settings.llm_max_attempts),
            wait=wait_exponential_jitter(initial=1, max=10),
            # Only transient transport problems are retried; schema problems are repaired
            # by the LangGraph workflows with feedback, config errors are permanent.
            retry=retry_if_exception_type((LLMUnavailableError, LLMTimeoutError)),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                content = await self._chat(messages, schema, temperature)
        try:
            return schema.model_validate_json(content)
        except ValidationError as exc:
            raise LLMOutputError(
                f"Output did not match schema {schema.__name__}: {exc.error_count()} error(s)",
                raw_excerpt=content,
            ) from exc

    async def _chat(self, messages: list[ChatMessage], schema: type[T], temperature: float) -> str:
        options: dict[str, Any] = {"temperature": temperature, "num_ctx": self._settings.ollama_num_ctx}
        try:
            response = await self._client.chat(
                model=self._settings.ollama_model,
                messages=list(messages),
                format=schema.model_json_schema(),
                options=options,
                keep_alive=self._settings.ollama_keep_alive,
            )
        except httpx.TimeoutException as exc:
            logger.warning("ollama_timeout model=%s", self._settings.ollama_model)
            raise LLMTimeoutError("The local model did not respond in time.") from exc
        except (ConnectionError, httpx.TransportError) as exc:
            logger.warning("ollama_unreachable host=%s", self._settings.ollama_host)
            raise LLMUnavailableError("Ollama is not reachable. Is `ollama serve` running?") from exc
        except ollama.ResponseError as exc:
            if exc.status_code == 404:
                raise LLMConfigError(
                    f"Model '{self._settings.ollama_model}' is not available. "
                    f"Run: ollama pull {self._settings.ollama_model}"
                ) from exc
            if exc.status_code in _TRANSIENT_STATUS:
                raise LLMUnavailableError(f"Ollama is busy (status {exc.status_code}).") from exc
            raise LLMConfigError(f"Ollama rejected the request (status {exc.status_code}).") from exc
        return response.message.content or ""

    async def health(self) -> LLMHealth:
        try:
            listing = await self._client.list()
        except (ConnectionError, httpx.HTTPError, ollama.ResponseError) as exc:
            return LLMHealth(
                provider="ollama",
                model=self.model_name,
                available=False,
                detail=type(exc).__name__,
            )
        installed = {m.model for m in listing.models if m.model}
        wanted = self.model_name if ":" in self.model_name else f"{self.model_name}:latest"
        return LLMHealth(
            provider="ollama",
            model=self.model_name,
            available=True,
            model_installed=wanted in installed,
            detail=None if wanted in installed else f"Run: ollama pull {self.model_name}",
        )

    async def aclose(self) -> None:
        # ollama.AsyncClient wraps an httpx.AsyncClient.
        inner = getattr(self._client, "_client", None)
        if isinstance(inner, httpx.AsyncClient):
            await inner.aclose()
