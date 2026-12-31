"""LLM client abstraction so the workflow never depends on a concrete provider."""

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class LLMHealth:
    reachable: bool
    model_available: bool


class LLMClient(Protocol):
    """Minimal interface required by the workflow nodes."""

    model_name: str

    async def generate_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        temperature: float | None = None,
    ) -> T:
        """Generate a response constrained to ``schema`` and return it validated."""
        ...

    async def check_health(self) -> LLMHealth:
        """Report whether the provider is reachable and the model is installed."""
        ...
