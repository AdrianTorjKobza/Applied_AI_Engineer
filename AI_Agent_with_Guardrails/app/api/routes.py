"""HTTP routes. Thin by design: validate, delegate, map domain errors."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_agent_service, get_audit, verify_api_key
from app.core.errors import ApprovalNotFoundError, RateLimitExceededError
from app.db.repositories import AuditRepository
from app.schemas.api import (
    ApprovalDecisionRequest,
    ApprovalView,
    AuditEventView,
    AuditVerification,
    ChatRequest,
    ChatResponse,
    MetricsView,
)
from app.services.agent_service import AgentService

router = APIRouter(dependencies=[Depends(verify_api_key)])
public_router = APIRouter()

# Sync handlers on purpose: Ollama, SQLite and the LangGraph checkpointer are
# blocking. FastAPI runs sync handlers in a thread pool, keeping the event loop free.


@public_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/chat", response_model=ChatResponse, response_model_exclude_none=True)
def chat(request: ChatRequest, service: AgentService = Depends(get_agent_service)) -> ChatResponse:
    try:
        return service.start(request)
    except RateLimitExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc


@router.get("/approvals", response_model=list[ApprovalView])
def list_approvals(service: AgentService = Depends(get_agent_service)) -> list[ApprovalView]:
    return service.pending_approvals()


@router.post("/approvals/{action_id}", response_model=ChatResponse, response_model_exclude_none=True)
def decide_approval(
    action_id: str, request: ApprovalDecisionRequest, service: AgentService = Depends(get_agent_service)
) -> ChatResponse:
    try:
        return service.decide(action_id, request)
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/audit", response_model=list[AuditEventView])
def audit_events(
    limit: int = Query(default=100, ge=1, le=1000),
    run_id: str | None = Query(default=None, max_length=64),
    audit: AuditRepository = Depends(get_audit),
) -> list[AuditEventView]:
    return audit.recent(limit=limit, run_id=run_id)


@router.get("/audit/verify", response_model=AuditVerification)
def verify_audit(audit: AuditRepository = Depends(get_audit)) -> AuditVerification:
    return audit.verify_chain()


@router.get("/metrics", response_model=MetricsView)
def metrics(
    audit: AuditRepository = Depends(get_audit), service: AgentService = Depends(get_agent_service)
) -> MetricsView:
    return MetricsView(events=audit.counts_by_event(), pending_approvals=len(service.pending_approvals()))
