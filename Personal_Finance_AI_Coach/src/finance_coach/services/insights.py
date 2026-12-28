"""Read-side service: snapshots for the dashboard and data access for the coach (CoachDataSource)."""

from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.domain.enums import AnomalyStatus
from finance_coach.domain.periods import month_bounds, period_of
from finance_coach.domain.schemas import AnomalyBrief, FinancialSnapshot, ProfileData
from finance_coach.repositories.anomalies import AnomalyRepository
from finance_coach.repositories.planning import BudgetRepository, ProfileRepository
from finance_coach.repositories.transactions import TransactionRepository
from finance_coach.services.metrics import build_snapshot


class InsightsService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._settings = settings
        self._txns = TransactionRepository(session)
        self._budgets = BudgetRepository(session)
        self._profile = ProfileRepository(session)
        self._anomalies = AnomalyRepository(session)

    async def periods(self) -> list[str]:
        return await self._txns.periods()

    async def latest_period(self) -> str:
        periods = await self._txns.periods()
        return periods[-1] if periods else period_of(self._settings.today())

    async def get_profile(self) -> ProfileData:
        return ProfileData.model_validate(await self._profile.get_or_create())

    async def get_snapshot(self, period: str) -> FinancialSnapshot:
        anomalies = [
            AnomalyBrief(
                id=a.id or 0,
                type=a.type,
                severity=a.severity,
                summary=a.summary,
                merchant=a.merchant,
                category=a.category,
            )
            for a in await self._anomalies.list_filtered(period=period)
            if a.status != AnomalyStatus.DISMISSED
        ]
        return build_snapshot(
            await self._txns.list_views(),
            period=period,
            today=self._settings.today(),
            currency=self._settings.base_currency,
            budgets=await self._budgets.as_map(),
            profile=await self.get_profile(),
            anomalies=anomalies,
        )

    async def list_merchants(self) -> list[str]:
        return await self._txns.merchants()

    async def merchant_monthly_spend(self, merchant: str, periods: list[str]) -> dict[str, float]:
        views = [v for v in await self._txns.list_views() if v.merchant == merchant]
        result: dict[str, float] = {}
        for period in periods:
            start, end = month_bounds(period)
            result[period] = sum(v.spend for v in views if start <= v.booked_on <= end)
        return result
