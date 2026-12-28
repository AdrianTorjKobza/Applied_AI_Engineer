from fastapi import APIRouter

from finance_coach.api.deps import InsightsServiceDep, PlanningServiceDep
from finance_coach.domain.periods import Period
from finance_coach.domain.schemas import BudgetItem, FinancialSnapshot, ProfileData

router = APIRouter(tags=["planning"])


@router.get("/budgets", response_model=list[BudgetItem])
async def get_budgets(service: PlanningServiceDep) -> list[BudgetItem]:
    return await service.budgets()


@router.put("/budgets", response_model=list[BudgetItem])
async def replace_budgets(items: list[BudgetItem], service: PlanningServiceDep) -> list[BudgetItem]:
    return await service.replace_budgets(items)


@router.get("/profile", response_model=ProfileData)
async def get_profile(service: PlanningServiceDep) -> ProfileData:
    return await service.profile()


@router.put("/profile", response_model=ProfileData)
async def update_profile(body: ProfileData, service: PlanningServiceDep) -> ProfileData:
    return await service.update_profile(body)


@router.get("/insights/snapshot", response_model=FinancialSnapshot)
async def snapshot(insights: InsightsServiceDep, period: Period | None = None) -> FinancialSnapshot:
    return await insights.get_snapshot(period or await insights.latest_period())
