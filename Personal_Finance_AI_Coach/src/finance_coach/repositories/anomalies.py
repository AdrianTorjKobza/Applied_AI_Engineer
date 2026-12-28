"""Anomaly persistence."""

from collections.abc import Sequence

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain.enums import AnomalyStatus
from finance_coach.domain.models import Anomaly


class AnomalyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, anomaly_id: int) -> Anomaly | None:
        return await self._session.get(Anomaly, anomaly_id)

    async def list_filtered(self, period: str | None = None, status: AnomalyStatus | None = None) -> list[Anomaly]:
        query = select(Anomaly)
        if period:
            query = query.where(Anomaly.period == period)
        if status:
            query = query.where(Anomaly.status == status)
        result = await self._session.exec(query.order_by(col(Anomaly.severity).desc(), col(Anomaly.id)))
        return list(result.all())

    async def in_periods(self, periods: Sequence[str]) -> list[Anomaly]:
        result = await self._session.exec(select(Anomaly).where(col(Anomaly.period).in_(list(periods))))
        return list(result.all())

    async def unexplained(self, period: str | None, limit: int) -> list[Anomaly]:
        query = select(Anomaly).where(col(Anomaly.explanation).is_(None), Anomaly.status != AnomalyStatus.DISMISSED)
        if period:
            query = query.where(Anomaly.period == period)
        result = await self._session.exec(query.order_by(col(Anomaly.severity).desc()).limit(limit))
        return list(result.all())

    def add(self, anomaly: Anomaly) -> None:
        self._session.add(anomaly)

    async def delete(self, anomaly: Anomaly) -> None:
        await self._session.delete(anomaly)
