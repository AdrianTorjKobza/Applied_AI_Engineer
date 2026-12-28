from fastapi import APIRouter

from finance_coach.api.deps import DemoServiceDep
from finance_coach.domain.schemas import ImportResult

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/seed", response_model=ImportResult)
async def seed(service: DemoServiceDep) -> ImportResult:
    """Load the synthetic demo statement, budgets and profile."""
    return await service.seed()


@router.post("/reset", status_code=204)
async def reset(service: DemoServiceDep) -> None:
    """Delete all data (demo convenience)."""
    await service.reset()
