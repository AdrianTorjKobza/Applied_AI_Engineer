from typing import Annotated

from fastapi import APIRouter, Query

from finance_coach.api.deps import CategorizationServiceDep, InsightsServiceDep, SessionDep
from finance_coach.domain.enums import Category
from finance_coach.domain.periods import Period
from finance_coach.domain.schemas import CategoryUpdate, CategoryUpdateResult, TransactionPage, TransactionRead
from finance_coach.repositories.transactions import TransactionRepository

router = APIRouter(tags=["transactions"])


@router.get("/categories", response_model=list[str])
async def list_categories() -> list[str]:
    return [c.value for c in Category]


@router.get("/periods", response_model=list[str])
async def list_periods(insights: InsightsServiceDep) -> list[str]:
    return await insights.periods()


@router.get("/transactions", response_model=TransactionPage)
async def list_transactions(
    session: SessionDep,
    period: Period | None = None,
    category: Category | None = None,
    needs_review: bool | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TransactionPage:
    items, total = await TransactionRepository(session).search(
        period=period, category=category, needs_review=needs_review, text=q, limit=limit, offset=offset
    )
    return TransactionPage(items=[TransactionRead.model_validate(t) for t in items], total=total)


@router.patch("/transactions/{txn_id}/category", response_model=CategoryUpdateResult)
async def update_category(txn_id: int, body: CategoryUpdate, service: CategorizationServiceDep) -> CategoryUpdateResult:
    return await service.set_category(txn_id, body)
