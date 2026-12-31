"""FastAPI dependency providers."""

from fastapi import Request

from app.core.config import Settings
from app.llm.base import LLMClient
from app.services.report_service import ReportService


def get_report_service(request: Request) -> ReportService:
    service: ReportService = request.app.state.report_service
    return service


def get_llm(request: Request) -> LLMClient:
    llm: LLMClient = request.app.state.llm
    return llm


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings
