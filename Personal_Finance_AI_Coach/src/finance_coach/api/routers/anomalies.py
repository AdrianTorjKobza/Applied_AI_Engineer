from fastapi import APIRouter

from finance_coach.api.deps import AnomalyServiceDep
from finance_coach.domain.enums import AnomalyStatus
from finance_coach.domain.periods import Period
from finance_coach.domain.schemas import AnomalyRead, AnomalyStatusUpdate, ExplainResult, ScanResult

router = APIRouter(prefix="/anomalies", tags=["anomalies"])


@router.get("", response_model=list[AnomalyRead])
async def list_anomalies(
    service: AnomalyServiceDep, period: Period | None = None, status: AnomalyStatus | None = None
) -> list[AnomalyRead]:
    return await service.list_anomalies(period, status)


@router.post("/scan", response_model=ScanResult)
async def scan(service: AnomalyServiceDep, period: Period | None = None) -> ScanResult:
    return await service.scan([period] if period else None)


@router.post("/explain", response_model=ExplainResult)
async def explain_pending(service: AnomalyServiceDep, period: Period | None = None) -> ExplainResult:
    return await service.explain_pending(period)


@router.post("/{anomaly_id}/explain", response_model=AnomalyRead)
async def explain_one(anomaly_id: int, service: AnomalyServiceDep) -> AnomalyRead:
    return await service.explain(anomaly_id)


@router.patch("/{anomaly_id}", response_model=AnomalyRead)
async def update_status(anomaly_id: int, body: AnomalyStatusUpdate, service: AnomalyServiceDep) -> AnomalyRead:
    return await service.update_status(anomaly_id, body.status)
