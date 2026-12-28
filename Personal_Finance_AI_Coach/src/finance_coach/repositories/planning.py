"""Budgets and the single-user profile."""

from collections.abc import Sequence

from sqlmodel import delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain.enums import Category
from finance_coach.domain.models import Budget, UserProfile


class BudgetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[Budget]:
        return list((await self._session.exec(select(Budget))).all())

    async def as_map(self) -> dict[Category, float]:
        return {b.category: b.monthly_limit for b in await self.list_all()}

    async def replace_all(self, items: Sequence[tuple[Category, float]]) -> None:
        await self._session.exec(delete(Budget))
        self._session.add_all(Budget(category=c, monthly_limit=v) for c, v in items)


class ProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create(self) -> UserProfile:
        profile = await self._session.get(UserProfile, 1)
        if profile is None:
            profile = UserProfile(id=1)
            self._session.add(profile)
            await self._session.flush()
        return profile
