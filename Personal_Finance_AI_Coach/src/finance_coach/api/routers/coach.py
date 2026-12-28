from fastapi import APIRouter

from finance_coach.api.deps import CoachServiceDep
from finance_coach.domain.schemas import AdviceResponse, ChatHistory, ChatRequest, ChatResponse, ReviewRequest

router = APIRouter(prefix="/coach", tags=["coach"])


@router.post("/review", response_model=AdviceResponse)
async def monthly_review(body: ReviewRequest, service: CoachServiceDep) -> AdviceResponse:
    """Grounded monthly review. Falls back to template advice (``degraded=true``) if the LLM fails."""
    return await service.review(body.period)


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, service: CoachServiceDep) -> ChatResponse:
    return await service.chat(body)


@router.get("/chat/{thread_id}", response_model=ChatHistory)
async def chat_history(thread_id: str, service: CoachServiceDep) -> ChatHistory:
    return await service.history(thread_id)
