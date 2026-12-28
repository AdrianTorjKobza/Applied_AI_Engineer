from fastapi import APIRouter

from finance_coach import __version__
from finance_coach.api.deps import LLMDep
from finance_coach.domain.schemas import HealthStatus

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthStatus)
async def health(llm: LLMDep) -> HealthStatus:
    llm_health = await llm.health()
    ok = llm_health.available and llm_health.model_installed is not False
    return HealthStatus(status="ok" if ok else "degraded", version=__version__, llm=llm_health)
