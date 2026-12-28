"""LLM provider abstraction (Dependency Inversion: graphs depend on this Protocol, not on Ollama)."""

from typing import Literal, Protocol, TypedDict, TypeVar

from pydantic import BaseModel

from finance_coach.domain.schemas import LLMHealth

T = TypeVar("T", bound=BaseModel)


class ChatMessage(TypedDict):
    """A single chat message sent to the model."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMError(Exception):
    """Base class for LLM failures. Messages are sanitized (no prompts, no data)."""


class LLMUnavailableError(LLMError):
    """The provider could not be reached or is temporarily overloaded (transient)."""


class LLMTimeoutError(LLMError):
    """The provider did not answer within the configured timeout (transient)."""


class LLMConfigError(LLMError):
    """Permanent misconfiguration, e.g. the model is not pulled. Never retried."""


class LLMOutputError(LLMError):
    """The model answered, but the output is not valid JSON for the requested schema."""

    def __init__(self, message: str, raw_excerpt: str = "") -> None:
        super().__init__(message)
        # Kept short and only used as repair feedback for the model, never logged in full.
        self.raw_excerpt = raw_excerpt[:300]


class LLMProvider(Protocol):
    """Minimal interface the application needs from a language model."""

    @property
    def model_name(self) -> str:
        """Human-readable model identifier (shown as ``generated_by``)."""
        ...

    async def generate_structured(self, *, messages: list[ChatMessage], schema: type[T], temperature: float) -> T:
        """Return a response parsed and validated against ``schema``.

        Raises:
            LLMUnavailableError, LLMTimeoutError: transient failures (after internal retries).
            LLMConfigError: permanent misconfiguration.
            LLMOutputError: malformed or schema-invalid output.
        """
        ...

    async def health(self) -> LLMHealth:
        """Report provider reachability and whether the configured model is installed."""
        ...

    async def aclose(self) -> None:
        """Release network resources."""
        ...
