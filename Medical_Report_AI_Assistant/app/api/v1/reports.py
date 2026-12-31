"""Report endpoints: HTTP concerns only; business logic lives in ReportService."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Response, UploadFile, status

from app.api.v1.deps import get_app_settings, get_report_service
from app.core.config import Settings
from app.core.errors import DocumentTooLargeError
from app.db.models import Report
from app.schemas.api import (
    AuditEventResponse,
    ReportCreatedResponse,
    ReportResultResponse,
    ReportStatusResponse,
    ReviewAcceptedResponse,
    TextReportRequest,
)
from app.schemas.report import ReportStatus, ReviewDecision
from app.services.report_service import ReportService

router = APIRouter(prefix="/reports", tags=["reports"])
ServiceDep = Annotated[ReportService, Depends(get_report_service)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def _status_payload(report: Report) -> dict[str, object]:
    return {
        "report_id": report.id,
        "filename": report.filename,
        "status": report.status,
        "report_type": report.report_type,
        "error": report.error,
        "created_at": report.created_at,
        "updated_at": report.updated_at,
    }


def _to_result(report: Report) -> ReportResultResponse:
    return ReportResultResponse.model_validate(
        {
            **_status_payload(report),
            "source_text": report.raw_text,
            "findings": report.findings or [],
            "unsupported_findings": report.unsupported_findings or [],
            "critical_flags": report.critical_flags or [],
            "summary": report.summary,
            "draft_note": report.draft_note,
            "final_note": report.final_note,
            "reviewer": report.reviewer,
            "warnings": report.warnings or [],
        }
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=ReportCreatedResponse)
async def upload_report(
    background: BackgroundTasks,
    service: ServiceDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description="TXT, MD, PDF (text layer) or DOCX")],
) -> ReportCreatedResponse:
    """Upload a report file. Processing continues in the background."""
    content = await file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise DocumentTooLargeError(f"File exceeds the {settings.max_upload_mb} MB limit.")
    report = await service.create_from_upload(file.filename or "upload.txt", content)
    background.add_task(service.process_report, report.id)
    return ReportCreatedResponse(report_id=report.id, status=ReportStatus.PROCESSING)


@router.post("/text", status_code=status.HTTP_202_ACCEPTED, response_model=ReportCreatedResponse)
async def submit_text_report(
    body: TextReportRequest, background: BackgroundTasks, service: ServiceDep
) -> ReportCreatedResponse:
    """Submit pasted report text. Processing continues in the background."""
    report = await service.create_from_text(body.text, body.title)
    background.add_task(service.process_report, report.id)
    return ReportCreatedResponse(report_id=report.id, status=ReportStatus.PROCESSING)


@router.get("/{report_id}", response_model=ReportStatusResponse)
async def get_report_status(report_id: str, service: ServiceDep) -> ReportStatusResponse:
    report = await service.get_report(report_id)
    return ReportStatusResponse.model_validate(_status_payload(report))


@router.get("/{report_id}/summary", response_model=ReportResultResponse)
async def get_report_summary(report_id: str, service: ServiceDep) -> ReportResultResponse:
    """Full results. Fields are empty while the report is still processing."""
    return _to_result(await service.get_report(report_id))


@router.post(
    "/{report_id}/review",
    response_model=ReviewAcceptedResponse,
    responses={202: {"description": "Regeneration started"}},
)
async def review_report(
    report_id: str,
    review: ReviewDecision,
    background: BackgroundTasks,
    response: Response,
    service: ServiceDep,
) -> ReviewAcceptedResponse:
    """Approve, edit-and-approve (200) or request regeneration (202) of a draft."""
    await service.begin_review(report_id, review)
    if review.decision == "regenerate":
        background.add_task(service.apply_review, report_id, review)
        response.status_code = status.HTTP_202_ACCEPTED
        return ReviewAcceptedResponse(report_id=report_id, status=ReportStatus.PROCESSING)
    await service.apply_review(report_id, review)
    report = await service.get_report(report_id)
    return ReviewAcceptedResponse(report_id=report_id, status=ReportStatus(report.status))


@router.post("/{report_id}/retry", status_code=status.HTTP_202_ACCEPTED, response_model=ReportCreatedResponse)
async def retry_report(
    report_id: str, background: BackgroundTasks, service: ServiceDep
) -> ReportCreatedResponse:
    """Re-run a failed report (e.g. after Ollama was unavailable)."""
    report = await service.retry_failed(report_id)
    background.add_task(service.process_report, report.id)
    return ReportCreatedResponse(report_id=report.id, status=ReportStatus.PROCESSING)


@router.get("/{report_id}/audit", response_model=list[AuditEventResponse])
async def get_audit_trail(report_id: str, service: ServiceDep) -> list[AuditEventResponse]:
    events = await service.get_audit_trail(report_id)
    return [AuditEventResponse.model_validate(e, from_attributes=True) for e in events]
