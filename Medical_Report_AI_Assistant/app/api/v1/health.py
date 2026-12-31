"""Health endpoint, including Ollama reachability and model availability."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.v1.deps import get_llm
from app.llm.base import LLMClient
from app.schemas.api import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(llm: Annotated[LLMClient, Depends(get_llm)]) -> HealthResponse:
    result = await llm.check_health()
    healthy = result.reachable and result.model_available
    return HealthResponse(
        status="ok" if healthy else "degraded",
        model=llm.model_name,
        ollama_reachable=result.reachable,
        model_available=result.model_available,
    )
