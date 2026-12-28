"""Coach use-cases on top of the compiled CoachGraph."""

from uuid import uuid4

from finance_coach.domain.schemas import (
    AdviceResponse,
    ChatHistory,
    ChatRequest,
    ChatResponse,
    ChatTurn,
)
from finance_coach.graphs.coach import CoachContext, CoachGraph, fresh_turn_state
from finance_coach.services.insights import InsightsService


class CoachService:
    def __init__(self, coach: CoachGraph, insights: InsightsService) -> None:
        self._graph = coach.graph
        self._insights = insights

    async def review(self, period: str | None) -> AdviceResponse:
        period = period or await self._insights.latest_period()
        state = await self._graph.ainvoke(
            {"mode": "review", "period": period, "question": "", "history": [], **fresh_turn_state()},
            config={"configurable": {"thread_id": f"review-{uuid4().hex}"}},
            context=CoachContext(data_source=self._insights),
        )
        return AdviceResponse.model_validate(state["result"])

    async def chat(self, request: ChatRequest) -> ChatResponse:
        thread_id = request.thread_id or f"chat-{uuid4().hex}"
        period = request.period or await self._insights.latest_period()
        state = await self._graph.ainvoke(
            {
                "mode": "chat",
                "period": period,
                "question": request.question,
                "history": [{"role": "user", "content": request.question}],
                **fresh_turn_state(),
            },
            config={"configurable": {"thread_id": thread_id}},
            context=CoachContext(data_source=self._insights),
        )
        return ChatResponse.model_validate({**state["result"], "thread_id": thread_id})

    async def history(self, thread_id: str) -> ChatHistory:
        snapshot = await self._graph.aget_state({"configurable": {"thread_id": thread_id}})
        turns = [ChatTurn.model_validate(t) for t in (snapshot.values or {}).get("history", [])]
        return ChatHistory(thread_id=thread_id, turns=turns)
