"""FastAPI dependencies: authentication and access to app-scoped services."""

import secrets

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings
from app.db.repositories import AuditRepository
from app.services.agent_service import AgentService


def get_app_settings(request: Request) -> Settings:
    """Settings the app was built with (not a global), so tests can override them."""
    return request.app.state.settings


def verify_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_app_settings),
) -> None:
    # compare_digest avoids leaking key information through timing.
    if not secrets.compare_digest(x_api_key or "", settings.api_key):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")


def get_agent_service(request: Request) -> AgentService:
    return request.app.state.agent_service


def get_audit(request: Request) -> AuditRepository:
    return request.app.state.audit
