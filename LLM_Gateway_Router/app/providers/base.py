"""Provider interface, request/response models and error taxonomy."""

from typing import Any, Protocol

from pydantic import BaseModel

from app.schemas.common import FinishReason
from app.schemas.openai import ChatMessage


class ProviderRequest(BaseModel):
    model: str
    messages: list[ChatMessage]
    temperature: float = 1.0
    max_tokens: int | None = None
    top_p: float | None = None
    # JSON schema for structured output (used by the LLM judge).
    response_format: dict[str, Any] | None = None


class ProviderResponse(BaseModel):
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: FinishReason = "stop"


class ProviderError(Exception):
    """Base provider failure.

    ``transient`` errors are retried on the same model; non-transient errors move the
    fallback executor straight to the next candidate (except ``ProviderBadRequestError``,
    which aborts the chain because the request itself is invalid).
    """

    transient: bool = False
    error_type: str = "provider_error"

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderTimeoutError(ProviderError):
    transient = True
    error_type = "timeout"


class ProviderUnavailableError(ProviderError):
    transient = True
    error_type = "unavailable"


class ProviderRateLimitError(ProviderError):
    transient = True
    error_type = "rate_limited"


class ProviderModelNotFoundError(ProviderError):
    error_type = "model_not_found"


class ProviderResponseError(ProviderError):
    error_type = "invalid_response"


class ProviderBadRequestError(ProviderError):
    error_type = "bad_request"


class LLMProvider(Protocol):
    """Anything that can answer a chat request."""

    name: str

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        """Run a non-streaming chat completion."""
        ...

    async def health(self) -> bool:
        """Return True when the backend is reachable."""
        ...
