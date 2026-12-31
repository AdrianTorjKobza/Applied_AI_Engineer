"""Data-access layer for reports and audit events."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Report


class ReportRepository:
    """Thin repository; transaction boundaries are owned by the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, report: Report) -> None:
        self._session.add(report)

    async def get(self, report_id: str) -> Report | None:
        return await self._session.get(Report, report_id)

    async def update(self, report_id: str, **fields: Any) -> Report | None:
        report = await self.get(report_id)
        if report is not None:
            for key, value in fields.items():
                setattr(report, key, value)
        return report

    def add_audit(
        self, report_id: str, event: str, actor: str = "system", detail: dict[str, Any] | None = None
    ) -> None:
        self._session.add(AuditEvent(report_id=report_id, event=event, actor=actor, detail=detail or {}))

    async def list_audit(self, report_id: str) -> list[AuditEvent]:
        result = await self._session.scalars(
            select(AuditEvent).where(AuditEvent.report_id == report_id).order_by(AuditEvent.id)
        )
        return list(result)
