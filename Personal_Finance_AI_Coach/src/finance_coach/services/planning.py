"""Budgets and profile use-cases."""

from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain.schemas import BudgetItem, ProfileData
from finance_coach.repositories.planning import BudgetRepository, ProfileRepository


class PlanningService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._budgets = BudgetRepository(session)
        self._profiles = ProfileRepository(session)

    async def budgets(self) -> list[BudgetItem]:
        return sorted(
            (BudgetItem.model_validate(b) for b in await self._budgets.list_all()), key=lambda b: b.category.value
        )

    async def replace_budgets(self, items: list[BudgetItem]) -> list[BudgetItem]:
        unique = {item.category: item.monthly_limit for item in items}  # last value wins
        await self._budgets.replace_all(list(unique.items()))
        await self._session.commit()
        return await self.budgets()

    async def profile(self) -> ProfileData:
        return ProfileData.model_validate(await self._profiles.get_or_create())

    async def update_profile(self, data: ProfileData) -> ProfileData:
        profile = await self._profiles.get_or_create()
        for key, value in data.model_dump().items():
            setattr(profile, key, value)
        self._session.add(profile)
        await self._session.commit()
        return ProfileData.model_validate(profile)
