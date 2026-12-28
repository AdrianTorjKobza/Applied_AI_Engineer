from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from finance_coach.core.config import Settings
from finance_coach.domain.enums import Category
from finance_coach.domain.schemas import (
    AdviceAction,
    AdviceInsight,
    FinancialSnapshot,
    LLMAdvice,
    LLMChatAnswer,
    ProfileData,
)
from finance_coach.domain.views import TxnView
from finance_coach.graphs.coach import CoachContext, CoachGraph, fresh_turn_state
from finance_coach.llm.base import LLMTimeoutError
from finance_coach.llm.fake_provider import FakeProvider
from finance_coach.llm.prompts import PromptLibrary
from finance_coach.services.metrics import build_snapshot


class StubData:
    def __init__(self) -> None:
        txns = [
            TxnView(1, date(2026, 12, 1), 28000, "salary transfer", Category.INCOME),
            TxnView(2, date(2026, 12, 3), -2000, "talabat", Category.DINING),
            TxnView(3, date(2026, 11, 3), -900, "talabat", Category.DINING),
            TxnView(4, date(2026, 10, 3), -900, "talabat", Category.DINING),
        ]
        self.snapshot = build_snapshot(
            txns,
            period="2026-12",
            today=date(2026, 12, 28),
            currency="AED",
            budgets={Category.DINING: 1000},
            profile=ProfileData(),
            anomalies=[],
        )

    async def get_profile(self) -> ProfileData:
        return ProfileData()

    async def get_snapshot(self, period: str) -> FinancialSnapshot:
        return self.snapshot

    async def list_merchants(self) -> list[str]:
        return ["talabat"]

    async def merchant_monthly_spend(self, merchant: str, periods: list[str]) -> dict[str, float]:
        return {p: 900.0 for p in periods[:2]}


GOOD = LLMAdvice(
    summary="Dining is above budget.",
    insights=[
        AdviceInsight(title="Dining", detail="Dining spend is AED 2,000.", metric_ids=["spend_dining"], priority="high")
    ],
    actions=[AdviceAction(action="Plan meals.", metric_ids=["spend_dining"], estimated_monthly_saving=None)],
)
BAD = GOOD.model_copy(update={"summary": "You wasted AED 12,345 on food."})


async def _run(handler, mode="review", question="", thread="t1", saver=None):
    llm = FakeProvider(handler)
    coach = CoachGraph(
        llm, PromptLibrary(), Settings(graph_max_repair_attempts=1), checkpointer=saver or InMemorySaver()
    )
    state = await coach.graph.ainvoke(
        {
            "mode": mode,
            "period": "2026-12",
            "question": question,
            "history": [{"role": "user", "content": question}] if mode == "chat" else [],
            **fresh_turn_state(),
        },
        config={"configurable": {"thread_id": thread}},
        context=CoachContext(data_source=StubData()),
    )
    return state, llm


async def test_review_grounded_success() -> None:
    state, _ = await _run(lambda *_: GOOD)
    assert state["result"]["generated_by"] == "fake-model"
    assert state["result"]["insights"][0]["evidence"][0]["id"] == "spend_dining"


async def test_hallucinated_numbers_are_repaired_then_fall_back() -> None:
    state, llm = await _run(lambda *_: BAD)
    assert len(llm.calls) == 2  # first try + one repair
    assert "fact-checker" in llm.calls[1][0][-1]["content"]
    assert state["result"]["degraded"] and state["result"]["generated_by"] == "template"


async def test_timeout_falls_back_immediately() -> None:
    def slow(*_):
        raise LLMTimeoutError("timeout")

    state, llm = await _run(slow)
    assert len(llm.calls) == 1 and state["result"]["degraded_reason"] == "timeout"


async def test_chat_retrieves_merchant_history_and_keeps_thread() -> None:
    saver = InMemorySaver()
    answer = LLMChatAnswer(answer="You spent AED 900 at Talabat.", metric_ids=["merchant_talabat_2026_12"])
    state, llm = await _run(lambda *_: answer, mode="chat", question="How much at talabat?", saver=saver)
    assert "merchant_talabat_2026_12" in llm.calls[0][0][-1]["content"]
    assert state["result"]["evidence"][0]["id"] == "merchant_talabat_2026_12"
    state2, _ = await _run(lambda *_: answer, mode="chat", question="And last month?", saver=saver)
    assert [t["role"] for t in state2["history"]] == ["user", "assistant", "user", "assistant"]


@pytest.mark.parametrize("mode", ["review", "chat"])
async def test_prompts_render_without_missing_variables(mode: str) -> None:
    _, llm = await _run(
        lambda *_: GOOD if mode == "review" else LLMChatAnswer(answer="ok", metric_ids=[]),
        mode=mode,
        question="dining?",
    )
    assert llm.calls and "METRICS" in llm.calls[0][0][-1]["content"]
