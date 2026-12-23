"""Cheap token estimation (~4 characters per token) for routing and mocks."""

import math
from collections.abc import Iterable

from app.schemas.openai import ChatMessage


def estimate_tokens(text: str) -> int:
    """Approximate token count for ``text``; never returns less than 1."""
    return max(1, math.ceil(len(text) / 4))


def estimate_messages_tokens(messages: Iterable[ChatMessage]) -> int:
    """Approximate prompt tokens for a conversation (+4 per message for role overhead)."""
    return sum(estimate_tokens(m.content) + 4 for m in messages)
