"""CategorizeGraph: rules -> batched LLM classification -> validation/repair -> confidence routing.

The graph is DB-agnostic: it receives merchant contexts and rules, and returns decisions.
Persistence is the responsibility of :class:`CategorizationService`.
"""

import logging
from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from finance_coach.core.config import Settings
from finance_coach.domain.enums import CATEGORY_DESCRIPTIONS, Category, CategorySource, RuleSource
from finance_coach.domain.schemas import CategorizationBatch
from finance_coach.llm.base import LLMError, LLMOutputError, LLMProvider
from finance_coach.llm.prompts import PromptLibrary

logger = logging.getLogger(__name__)


class MerchantContext(BaseModel):
    """What the model sees about one merchant (no account numbers, no balances)."""

    id: int
    merchant: str
    example: str
    direction: Literal["in", "out"]
    typical_amount: float
    count: int


@dataclass(frozen=True, slots=True)
class RuleView:
    pattern: str
    category: Category
    source: RuleSource


class MerchantDecision(BaseModel):
    merchant: str
    category: Category
    source: CategorySource
    confidence: float | None = None
    reason: str | None = None
    needs_review: bool = False


class CategorizeOutcome(BaseModel):
    decisions: dict[str, MerchantDecision]
    llm_calls: int
    degraded_reason: str | None = None


class CategorizeState(TypedDict, total=False):
    merchants: list[MerchantContext]
    rules: list[RuleView]
    decisions: dict[str, MerchantDecision]
    queue: list[list[MerchantContext]]
    current: list[MerchantContext]
    output: CategorizationBatch | None
    feedback: list[str]
    attempt: int
    llm_calls: int
    degraded_reason: str | None


def match_rule(merchant: str, rules: list[RuleView]) -> RuleView | None:
    """Exact match first, then the longest prefix rule (``"careem"`` matches ``"careem ride"``)."""
    best: RuleView | None = None
    for rule in rules:
        if merchant == rule.pattern:
            return rule
        if merchant.startswith(rule.pattern + " ") and (best is None or len(rule.pattern) > len(best.pattern)):
            best = rule
    return best


class CategorizeGraph:
    """Builds and runs the categorization workflow."""

    def __init__(self, llm: LLMProvider, prompts: PromptLibrary, settings: Settings) -> None:
        self._llm = llm
        self._prompts = prompts
        self._settings = settings
        self._graph = self._build()

    # ---------------------------------------------------------------- public API
    async def run(self, merchants: list[MerchantContext], rules: list[RuleView]) -> CategorizeOutcome:
        batches = -(-len(merchants) // self._settings.categorize_batch_size)
        steps_per_batch = 3 + 2 * (self._settings.graph_max_repair_attempts + 1)
        state = await self._graph.ainvoke(
            {"merchants": merchants, "rules": rules, "decisions": {}, "llm_calls": 0, "degraded_reason": None},
            config={"recursion_limit": 10 + batches * steps_per_batch},
        )
        return CategorizeOutcome(
            decisions=state["decisions"], llm_calls=state["llm_calls"], degraded_reason=state.get("degraded_reason")
        )

    # ---------------------------------------------------------------- graph
    def _build(self):  # type: ignore[no-untyped-def]
        g = StateGraph(CategorizeState)
        g.add_node("apply_rules", self._apply_rules)
        g.add_node("next_batch", self._next_batch)
        g.add_node("classify", self._classify)
        g.add_node("validate", self._validate)
        g.add_node("accept", self._accept)
        g.add_node("degrade_remaining", self._degrade_remaining)

        g.add_edge(START, "apply_rules")
        g.add_conditional_edges("apply_rules", self._has_queue, {"more": "next_batch", "done": END})
        g.add_edge("next_batch", "classify")
        g.add_edge("classify", "validate")
        g.add_conditional_edges(
            "validate",
            self._route_after_validate,
            {"accept": "accept", "retry": "classify", "degrade": "degrade_remaining"},
        )
        g.add_conditional_edges("accept", self._has_queue, {"more": "next_batch", "done": END})
        g.add_edge("degrade_remaining", END)
        return g.compile()

    # ---------------------------------------------------------------- nodes
    def _apply_rules(self, state: CategorizeState) -> dict:
        decisions = dict(state["decisions"])
        unmatched: list[MerchantContext] = []
        for ctx in state["merchants"]:
            rule = match_rule(ctx.merchant, state["rules"])
            if rule is None:
                unmatched.append(ctx)
                continue
            source = CategorySource.CACHE if rule.source == RuleSource.LLM else CategorySource.RULE
            decisions[ctx.merchant] = MerchantDecision(
                merchant=ctx.merchant,
                category=rule.category,
                source=source,
                confidence=1.0,
                reason=f"{rule.source.value} rule '{rule.pattern}'",
            )
        size = self._settings.categorize_batch_size
        queue = [unmatched[i : i + size] for i in range(0, len(unmatched), size)]
        return {"decisions": decisions, "queue": queue}

    def _next_batch(self, state: CategorizeState) -> dict:
        queue = state["queue"]
        return {"current": queue[0], "queue": queue[1:], "attempt": 0, "feedback": [], "output": None}

    async def _classify(self, state: CategorizeState) -> dict:
        currency = self._settings.base_currency
        messages = [
            {
                "role": "system",
                "content": self._prompts.render(
                    "categorize_system",
                    country=self._settings.country,
                    currency=currency,
                    categories=[(c.value, d) for c, d in CATEGORY_DESCRIPTIONS.items()],
                ),
            },
            {
                "role": "user",
                "content": self._prompts.render(
                    "categorize_user",
                    merchants=state["current"],
                    currency=currency,
                    feedback=state.get("feedback") or [],
                ),
            },
        ]
        calls = state["llm_calls"] + 1
        try:
            output = await self._llm.generate_structured(
                messages=messages,  # type: ignore[arg-type]
                schema=CategorizationBatch,
                temperature=self._settings.categorizer_temperature,
            )
        except LLMOutputError as exc:
            logger.info("categorize_invalid_output attempt=%s", state["attempt"])
            return {"output": None, "feedback": [f"Invalid JSON for the schema ({exc})."], "llm_calls": calls}
        except LLMError as exc:  # unavailable / timeout / config: no point retrying per batch
            logger.warning("categorize_llm_failed error=%s", type(exc).__name__)
            return {"output": None, "degraded_reason": str(exc), "llm_calls": calls}
        return {"output": output, "feedback": [], "llm_calls": calls}

    def _validate(self, state: CategorizeState) -> dict:
        output = state.get("output")
        if output is None:
            return {"attempt": state["attempt"] + 1}
        expected = {m.id for m in state["current"]}
        returned = [item.id for item in output.items]
        feedback: list[str] = []
        if missing := sorted(expected - set(returned)):
            feedback.append(f"Missing ids: {missing}. Return exactly one item per id.")
        if unknown := sorted(set(returned) - expected):
            feedback.append(f"Unknown ids: {unknown}. Only use ids from the table.")
        if len(returned) != len(set(returned)):
            feedback.append("Duplicate ids found. Return each id once.")
        return {"feedback": feedback, "attempt": state["attempt"] + (1 if feedback else 0)}

    def _accept(self, state: CategorizeState) -> dict:
        decisions = dict(state["decisions"])
        output = state.get("output")
        by_id = {item.id: item for item in output.items} if output else {}
        threshold = self._settings.categorize_confidence_threshold
        for ctx in state["current"]:
            item = by_id.get(ctx.id)
            if item is None:
                decisions[ctx.merchant] = self._fallback(ctx.merchant, "model returned no valid answer")
                continue
            decisions[ctx.merchant] = MerchantDecision(
                merchant=ctx.merchant,
                category=item.category,
                source=CategorySource.LLM,
                confidence=round(item.confidence, 2),
                reason=item.reason[:200],
                needs_review=item.confidence < threshold,
            )
        return {"decisions": decisions}

    def _degrade_remaining(self, state: CategorizeState) -> dict:
        decisions = dict(state["decisions"])
        reason = state.get("degraded_reason") or "LLM unavailable"
        for ctx in [*state["current"], *(m for batch in state["queue"] for m in batch)]:
            decisions[ctx.merchant] = self._fallback(ctx.merchant, reason)
        return {"decisions": decisions, "queue": []}

    # ---------------------------------------------------------------- routing
    @staticmethod
    def _has_queue(state: CategorizeState) -> str:
        return "more" if state.get("queue") else "done"

    def _route_after_validate(self, state: CategorizeState) -> str:
        if state.get("degraded_reason"):
            return "degrade"
        if not state.get("feedback") and state.get("output") is not None:
            return "accept"
        if state["attempt"] <= self._settings.graph_max_repair_attempts:
            return "retry"
        return "accept"  # accept partial output; missing merchants go to the review queue

    @staticmethod
    def _fallback(merchant: str, reason: str) -> MerchantDecision:
        return MerchantDecision(
            merchant=merchant,
            category=Category.OTHER,
            source=CategorySource.FALLBACK,
            confidence=None,
            reason=reason[:200],
            needs_review=True,
        )
