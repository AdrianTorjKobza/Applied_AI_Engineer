"""Test double and offline stub for :class:`LLMProvider`.

* ``FakeProvider(handler)`` lets tests script any response, malformed output or exception.
* ``offline_stub_handler`` powers ``FC_LLM_PROVIDER=offline``: keyword categorization and
  template explanations so the UI can be explored (and CI can run) without Ollama. Advice
  generation deliberately raises ``LLMUnavailableError`` so the coach shows its
  deterministic fallback.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from finance_coach.domain.enums import Category
from finance_coach.domain.schemas import (
    AnomalyExplanation,
    CategorizationBatch,
    CategorizationItem,
    LLMHealth,
)
from finance_coach.llm.base import ChatMessage, LLMOutputError, LLMUnavailableError, T

Handler = Callable[[list[ChatMessage], type[BaseModel]], BaseModel | dict[str, Any] | str]


class FakeProvider:
    """Scriptable provider. The handler may return a model, a dict, a raw string or raise."""

    def __init__(self, handler: Handler, model_name: str = "fake-model") -> None:
        self._handler = handler
        self._model_name = model_name
        self.calls: list[tuple[list[ChatMessage], type[BaseModel]]] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    async def generate_structured(self, *, messages: list[ChatMessage], schema: type[T], temperature: float) -> T:
        self.calls.append((messages, schema))
        result = self._handler(messages, schema)
        if isinstance(result, schema):
            return result
        raw = (
            result
            if isinstance(result, str)
            else json.dumps(result.model_dump() if isinstance(result, BaseModel) else result)
        )
        try:
            return schema.model_validate_json(raw)
        except ValidationError as exc:
            raise LLMOutputError("Fake output invalid", raw_excerpt=raw) from exc

    async def health(self) -> LLMHealth:
        return LLMHealth(provider="fake", model=self._model_name, available=True, model_installed=True)

    async def aclose(self) -> None:
        return None


# --------------------------------------------------------------------------------------------
# Offline stub
# --------------------------------------------------------------------------------------------
_KEYWORDS: list[tuple[str, Category]] = [
    ("salary|payroll|remittance|refund|interest", Category.INCOME),
    ("rent|properties|district cooling|empower", Category.HOUSING),
    ("dewa|etisalat|\\bdu\\b|internet|postpaid", Category.UTILITIES),
    ("carrefour|lulu|spinneys|kibsons|grocery|supermarket|choithrams", Category.GROCERIES),
    ("talabat|deliveroo|starbucks|careem food|cafe|coffee|restaurant|burger|brunch|pizza", Category.DINING),
    ("careem|uber|salik|enoc|adnoc|eppco|rta|nol|parking|taxi", Category.TRANSPORT),
    ("amazon|noon|ikea|centrepoint|mall|watch|timepiece|electronics|sharaf", Category.SHOPPING),
    ("vox|cinema|reel|steam|playstation|ticket", Category.ENTERTAINMENT),
    ("netflix|spotify|icloud|apple com bill|osn|youtube|shahid|disney", Category.SUBSCRIPTIONS),
    ("pharmacy|clinic|hospital|fitness|gym|medcare|aster", Category.HEALTH),
    ("udemy|coursera|books|kinokuniya|school|tuition", Category.EDUCATION),
    ("airline|emirates|flydubai|booking|hotel|airbnb|expedia", Category.TRAVEL),
    ("barber|salon|spa|beauty", Category.PERSONAL_CARE),
    ("savings|standing order|invest", Category.SAVINGS),
    ("fee|charge|fine", Category.FEES),
]


def _stub_categorize(prompt: str) -> CategorizationBatch:
    items: list[CategorizationItem] = []
    for match in re.finditer(r"^\|\s*(\d+)\s*\|\s*([^|]+)\|", prompt, flags=re.MULTILINE):
        merchant_id, merchant = int(match.group(1)), match.group(2).strip().lower()
        category, confidence = Category.OTHER, 0.4
        for pattern, candidate in _KEYWORDS:
            if re.search(pattern, merchant):
                category, confidence = candidate, 0.9
                break
        items.append(
            CategorizationItem(id=merchant_id, category=category, confidence=confidence, reason="offline keyword stub")
        )
    return CategorizationBatch(items=items)


def offline_stub_handler(messages: list[ChatMessage], schema: type[BaseModel]) -> BaseModel:
    """Deterministic, dependency-free behaviour for ``FC_LLM_PROVIDER=offline``."""
    prompt = messages[-1]["content"]
    if schema is CategorizationBatch:
        return _stub_categorize(prompt)
    if schema is AnomalyExplanation:
        return AnomalyExplanation(
            explanation="Offline mode: this item was flagged by the deterministic detector. "
            "Start Ollama for a natural-language explanation.",
            suggested_action="Review the linked transactions and confirm or dismiss the alert.",
        )
    raise LLMUnavailableError("Offline mode: the AI coach needs Ollama for generated advice.")
