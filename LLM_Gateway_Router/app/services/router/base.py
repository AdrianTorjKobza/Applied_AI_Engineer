"""Complexity classifier interface (Strategy pattern)."""

from collections.abc import Sequence
from typing import Protocol

from app.schemas.gateway import RouteDecision
from app.schemas.openai import ChatMessage


class ComplexityClassifier(Protocol):
    async def classify(self, messages: Sequence[ChatMessage]) -> RouteDecision:
        """Decide whether a conversation is an 'easy' or 'hard' prompt."""
        ...
