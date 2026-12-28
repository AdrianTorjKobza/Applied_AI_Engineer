"""CoachGraph: grounded monthly reviews and multi-turn Q&A.

Flow: load_profile -> compute_snapshot -> (review: select_focus | chat: retrieve_for_question)
      -> generate -> validate_grounding -> finalize | generate (repair) | fallback

* Numbers come from the deterministic snapshot; the LLM only explains them.
* Retrieval is deterministic (keyword routing to predefined data functions) instead of free
  tool-calling, which is more reliable with a 7B model.
* State is JSON-serializable so the SQLite checkpointer can persist chat threads.
* Request-scoped dependencies (DB-backed data source) are passed via LangGraph runtime context.
"""

import logging
import operator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Checkpointer

from finance_coach.core.config import Settings
from finance_coach.domain.enums import Category
from finance_coach.domain.periods import previous_periods
from finance_coach.domain.schemas import (
    EvidencedAction,
    EvidencedInsight,
    FinancialSnapshot,
    LLMAdvice,
    LLMChatAnswer,
    Metric,
    ProfileData,
)
from finance_coach.graphs.fallback import template_chat_answer, template_review
from finance_coach.graphs.grounding import validate_grounding
from finance_coach.llm.base import ChatMessage, LLMError, LLMOutputError, LLMProvider
from finance_coach.llm.prompts import PromptLibrary
from finance_coach.services.normalization import slugify

logger = logging.getLogger(__name__)

_OVERVIEW_IDS = (
    "total_income",
    "total_spend",
    "projected_total_spend",
    "total_budget",
    "savings_transfers",
    "net_cashflow",
    "savings_rate_pct",
    "savings_goal_pct",
    "needs_pct",
    "wants_pct",
    "recurring_monthly_total",
    "subscriptions_count",
    "anomalies_open_count",
)
_CATEGORY_METRIC_PREFIXES = (
    "spend_",
    "projected_",
    "budget_",
    "budget_used_pct_",
    "over_budget_",
    "avg3m_",
    "change_vs_avg_pct_",
    "cut20_saving_",
)
_SYNONYMS: dict[str, tuple[Category, ...]] = {
    "food": (Category.DINING, Category.GROCERIES),
    "eating out": (Category.DINING,),
    "restaurant": (Category.DINING,),
    "delivery": (Category.DINING,),
    "coffee": (Category.DINING,),
    "rent": (Category.HOUSING,),
    "taxi": (Category.TRANSPORT,),
    "car": (Category.TRANSPORT,),
    "fuel": (Category.TRANSPORT,),
    "subscription": (Category.SUBSCRIPTIONS,),
    "streaming": (Category.SUBSCRIPTIONS,),
    "bills": (Category.UTILITIES,),
    "gym": (Category.HEALTH,),
    "holiday": (Category.TRAVEL,),
    "flight": (Category.TRAVEL,),
}
_HISTORY_TURNS_IN_PROMPT = 6


class CoachDataSource(Protocol):
    """Read-only data access the coach needs (implemented by ``InsightsService``)."""

    async def get_profile(self) -> ProfileData: ...
    async def get_snapshot(self, period: str) -> FinancialSnapshot: ...
    async def list_merchants(self) -> list[str]: ...
    async def merchant_monthly_spend(self, merchant: str, periods: list[str]) -> dict[str, float]: ...


@dataclass
class CoachContext:
    """Per-invocation runtime context (not checkpointed)."""

    data_source: CoachDataSource


class CoachState(TypedDict, total=False):
    mode: Literal["review", "chat"]
    period: str
    question: str
    history: Annotated[list[dict[str, str]], operator.add]
    profile: dict[str, Any]
    snapshot: dict[str, Any]
    extra_metrics: list[dict[str, Any]]
    focus: list[str]
    prompt_metric_ids: list[str]
    draft: dict[str, Any] | None
    feedback: list[str]
    attempts: int
    degraded_reason: str | None
    result: dict[str, Any]


def _display(metric: Metric) -> str:
    if metric.unit == "%":
        return f"{metric.value:.1f}%"
    if metric.unit == "count":
        return f"{metric.value:.0f}"
    return f"{metric.unit} {metric.value:,.2f}"


def fresh_turn_state() -> dict[str, Any]:
    """Fields reset at the start of every invocation (history is accumulated, not reset)."""
    return {"draft": None, "feedback": [], "attempts": 0, "degraded_reason": None, "extra_metrics": [], "result": {}}


class CoachGraph:
    """Builds the compiled coaching graph (compile once per app, invoke per request)."""

    def __init__(
        self, llm: LLMProvider, prompts: PromptLibrary, settings: Settings, checkpointer: Checkpointer = None
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._settings = settings
        self.graph = self._build(checkpointer)

    def _build(self, checkpointer: Checkpointer):  # type: ignore[no-untyped-def]
        g = StateGraph(CoachState, context_schema=CoachContext)
        g.add_node("load_profile", self._load_profile)
        g.add_node("compute_snapshot", self._compute_snapshot)
        g.add_node("select_focus", self._select_focus)
        g.add_node("retrieve_for_question", self._retrieve_for_question)
        g.add_node("generate", self._generate)
        g.add_node("validate_grounding", self._validate)
        g.add_node("fallback", self._fallback)
        g.add_node("finalize", self._finalize)

        g.add_edge(START, "load_profile")
        g.add_edge("load_profile", "compute_snapshot")
        g.add_conditional_edges(
            "compute_snapshot",
            lambda s: s["mode"],
            {"review": "select_focus", "chat": "retrieve_for_question"},
        )
        g.add_edge("select_focus", "generate")
        g.add_edge("retrieve_for_question", "generate")
        g.add_edge("generate", "validate_grounding")
        g.add_conditional_edges(
            "validate_grounding",
            self._route_after_validate,
            {"ok": "finalize", "retry": "generate", "fallback": "fallback"},
        )
        g.add_edge("fallback", END)
        g.add_edge("finalize", END)
        return g.compile(checkpointer=checkpointer)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _all_metrics(state: CoachState) -> dict[str, Metric]:
        snapshot = FinancialSnapshot.model_validate(state["snapshot"])
        metrics = snapshot.metric_map()
        for raw in state.get("extra_metrics") or []:
            metric = Metric.model_validate(raw)
            metrics[metric.id] = metric
        return metrics

    @staticmethod
    def _category_ids(category: str, metrics: dict[str, Metric]) -> list[str]:
        return [f"{p}{category}" for p in _CATEGORY_METRIC_PREFIXES if f"{p}{category}" in metrics]

    # ------------------------------------------------------------------ nodes
    async def _load_profile(self, state: CoachState, runtime: Runtime[CoachContext]) -> dict:
        profile = await runtime.context.data_source.get_profile()
        return {"profile": profile.model_dump(mode="json")}

    async def _compute_snapshot(self, state: CoachState, runtime: Runtime[CoachContext]) -> dict:
        snapshot = await runtime.context.data_source.get_snapshot(state["period"])
        return {"snapshot": snapshot.model_dump(mode="json")}

    def _select_focus(self, state: CoachState) -> dict:
        snapshot = FinancialSnapshot.model_validate(state["snapshot"])
        metrics = snapshot.metric_map()
        focus: list[str] = []
        over = sorted((m for k, m in metrics.items() if k.startswith("over_budget_")), key=lambda m: -m.value)
        focus += [f"{m.label}: {_display(m)}" for m in over[:3]]
        rising = sorted(
            (b for b in snapshot.categories if (b.change_vs_avg_pct or 0) > 20),
            key=lambda b: -(b.change_vs_avg_pct or 0),
        )
        focus += [f"{b.category.value} is {b.change_vs_avg_pct:.0f}% above its 3-month average" for b in rising[:2]]
        if snapshot.anomalies:
            focus.append(f"{len(snapshot.anomalies)} unusual-spending alert(s) to review")
        if "savings_rate_pct" in metrics:
            focus.append("Savings rate vs savings goal")
        ids = [i for i in _OVERVIEW_IDS if i in metrics]
        for b in snapshot.categories[:8]:
            ids += self._category_ids(b.category.value, metrics)
        ids += [k for k in metrics if k.startswith("merchant_spend_")]
        return {"focus": focus or ["General budget health"], "prompt_metric_ids": list(dict.fromkeys(ids))}

    async def _retrieve_for_question(self, state: CoachState, runtime: Runtime[CoachContext]) -> dict:
        snapshot = FinancialSnapshot.model_validate(state["snapshot"])
        metrics = snapshot.metric_map()
        question = state["question"].lower()

        mentioned: list[Category] = [c for c in Category if c.value.replace("_", " ") in question]
        for word, cats in _SYNONYMS.items():
            if word in question:
                mentioned += cats

        # Merchant lookup: deterministic match on the merchant's first word (>= 4 chars).
        extra: list[dict[str, Any]] = []
        data_source = runtime.context.data_source
        merchants = await data_source.list_merchants()
        matched = [m for m in merchants if len(m.split()[0]) >= 4 and m.split()[0] in question]
        periods = [state["period"], *previous_periods(state["period"], 5)]
        for merchant in matched[:2]:
            monthly = await data_source.merchant_monthly_spend(merchant, periods)
            for period, value in monthly.items():
                metric = Metric(
                    id=f"merchant_{slugify(merchant)}_{period.replace('-', '_')}",
                    label=f"Spend at {merchant} in {period}",
                    value=round(value, 2),
                    unit=snapshot.currency,
                )
                extra.append(metric.model_dump())

        if not mentioned and not extra:
            mentioned = [b.category for b in snapshot.categories[:5]]
        # Most specific evidence first (also drives the order of the template fallback).
        ids = [m["id"] for m in extra]
        for category in dict.fromkeys(mentioned):
            ids += self._category_ids(category.value, metrics)
        ids += [i for i in _OVERVIEW_IDS if i in metrics]
        ids += [k for k in metrics if k.startswith("merchant_spend_")]
        return {"prompt_metric_ids": list(dict.fromkeys(ids)), "extra_metrics": extra, "focus": []}

    async def _generate(self, state: CoachState) -> dict:
        metrics = self._all_metrics(state)
        snapshot = FinancialSnapshot.model_validate(state["snapshot"])
        profile = ProfileData.model_validate(state["profile"])
        rows = [
            {"id": metrics[i].id, "label": metrics[i].label, "display": _display(metrics[i])}
            for i in state["prompt_metric_ids"]
            if i in metrics
        ]
        common = {
            "period": snapshot.period,
            "is_partial": snapshot.is_partial_month,
            "days_elapsed": snapshot.days_elapsed,
            "days_in_month": snapshot.days_in_month,
            "metrics": rows,
            "anomalies": snapshot.anomalies[:6],
            "feedback": state.get("feedback") or [],
        }
        system = self._prompts.render(
            "advice_system", profile=profile, country=self._settings.country, currency=snapshot.currency
        )
        schema: type[LLMAdvice] | type[LLMChatAnswer]
        if state["mode"] == "review":
            user = self._prompts.render("advice_user", profile=profile, focus=state.get("focus") or [], **common)
            schema = LLMAdvice
        else:
            history = (state.get("history") or [])[:-1][-_HISTORY_TURNS_IN_PROMPT:]
            user = self._prompts.render("chat_user", question=state["question"], history=history, **common)
            schema = LLMChatAnswer
        messages: list[ChatMessage] = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        attempts = state.get("attempts", 0) + 1
        try:
            draft = await self._llm.generate_structured(
                messages=messages, schema=schema, temperature=self._settings.coach_temperature
            )
        except LLMOutputError as exc:
            return {"draft": None, "feedback": [f"Invalid JSON for the schema ({exc})."], "attempts": attempts}
        except LLMError as exc:
            logger.warning("coach_llm_failed error=%s", type(exc).__name__)
            return {"draft": None, "degraded_reason": str(exc), "attempts": attempts}
        return {"draft": draft.model_dump(mode="json"), "feedback": [], "attempts": attempts}

    def _validate(self, state: CoachState) -> dict:
        if state.get("draft") is None:
            return {}
        schema = LLMAdvice if state["mode"] == "review" else LLMChatAnswer
        draft = schema.model_validate(state["draft"])
        errors = validate_grounding(draft, self._all_metrics(state))
        if errors:
            logger.info("grounding_failed attempt=%s errors=%s", state["attempts"], len(errors))
        return {"feedback": errors}

    def _route_after_validate(self, state: CoachState) -> str:
        if state.get("degraded_reason"):
            return "fallback"
        if state.get("draft") is not None and not state.get("feedback"):
            return "ok"
        if state["attempts"] <= self._settings.graph_max_repair_attempts:
            return "retry"
        return "fallback"

    def _finalize(self, state: CoachState) -> dict:
        metrics = self._all_metrics(state)
        snapshot_period = state["period"]

        def evidence(ids: list[str]) -> list[dict[str, Any]]:
            return [metrics[i].model_dump() for i in dict.fromkeys(ids) if i in metrics]

        if state["mode"] == "review":
            draft = LLMAdvice.model_validate(state["draft"])
            result = {
                "period": snapshot_period,
                "summary": draft.summary,
                "insights": [
                    EvidencedInsight(
                        title=i.title,
                        detail=i.detail,
                        priority=i.priority,
                        evidence=evidence(i.metric_ids),  # type: ignore[arg-type]
                    ).model_dump()
                    for i in draft.insights[:5]
                ],
                "actions": [
                    EvidencedAction(
                        action=a.action,
                        estimated_monthly_saving=a.estimated_monthly_saving,
                        evidence=evidence(a.metric_ids),  # type: ignore[arg-type]
                    ).model_dump()
                    for a in draft.actions[:5]
                ],
                "generated_by": self._llm.model_name,
            }
            return {"result": result, "history": [{"role": "assistant", "content": draft.summary}]}

        answer = LLMChatAnswer.model_validate(state["draft"])
        result = {
            "period": snapshot_period,
            "answer": answer.answer,
            "evidence": evidence(answer.metric_ids),
            "follow_ups": answer.follow_ups[:3],
            "generated_by": self._llm.model_name,
        }
        return {"result": result, "history": [{"role": "assistant", "content": answer.answer}]}

    def _fallback(self, state: CoachState) -> dict:
        snapshot = FinancialSnapshot.model_validate(state["snapshot"])
        reason = state.get("degraded_reason") or "The AI answer did not pass the fact-check, showing verified figures."
        if state["mode"] == "review":
            summary, insights, actions = template_review(snapshot)
            result = {
                "period": snapshot.period,
                "summary": summary,
                "insights": [i.model_dump() for i in insights],
                "actions": [a.model_dump() for a in actions],
                "generated_by": "template",
                "degraded": True,
                "degraded_reason": reason,
            }
            return {"result": result, "history": [{"role": "assistant", "content": summary}]}

        metrics = self._all_metrics(state)
        relevant = [metrics[i] for i in state.get("prompt_metric_ids", []) if i in metrics]
        answer = template_chat_answer(relevant)
        result = {
            "period": snapshot.period,
            "answer": answer,
            "evidence": [m.model_dump() for m in relevant[:8]],
            "follow_ups": [],
            "generated_by": "template",
            "degraded": True,
            "degraded_reason": reason,
        }
        return {"result": result, "history": [{"role": "assistant", "content": answer}]}
