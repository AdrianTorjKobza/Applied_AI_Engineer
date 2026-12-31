"""HTTP request/response models."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.findings import CriticalFlag, Finding, ReportSummary
from app.schemas.report import ReportStatus

DISCLAIMER = (
    "Research/portfolio software. Not a medical device and not intended for "
    "diagnosis or clinical decision-making. All output must be verified by a clinician."
)


class TextReportRequest(BaseModel):
    text: str = Field(..., min_length=20, max_length=200_000)
    title: str = Field("pasted-report.txt", min_length=1, max_length=200)


class ReportCreatedResponse(BaseModel):
    report_id: str
    status: ReportStatus


class ReportStatusResponse(BaseModel):
    report_id: str
    filename: str
    status: ReportStatus
    report_type: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class ReportResultResponse(ReportStatusResponse):
    source_text: str
    findings: list[Finding] = Field(default_factory=list)
    unsupported_findings: list[Finding] = Field(default_factory=list)
    critical_flags: list[CriticalFlag] = Field(default_factory=list)
    summary: ReportSummary | None = None
    draft_note: str | None = None
    final_note: str | None = None
    reviewer: str | None = None
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER


class ReviewAcceptedResponse(BaseModel):
    report_id: str
    status: ReportStatus


class AuditEventResponse(BaseModel):
    event: str
    actor: str
    detail: dict[str, Any]
    created_at: datetime


class HealthResponse(BaseModel):
    status: str
    model: str
    ollama_reachable: bool
    model_available: bool
