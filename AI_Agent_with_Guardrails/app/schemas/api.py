"""HTTP request and response models."""

from typing import Any, Literal

from pydantic import BaseModel, Field

RunStatus = Literal[
    "complete", "blocked", "approval_required", "rejected", "budget_exceeded", "error"
]


class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    user_id: str = Field(default="learner", min_length=1, max_length=80, pattern=r"^[\w.@-]+$")


class ApprovalDecisionRequest(BaseModel):
    approve: bool
    user_id: str = Field(default="learner", min_length=1, max_length=80, pattern=r"^[\w.@-]+$")


class ApprovalView(BaseModel):
    action_id: str
    run_id: str
    tool: str
    arguments: dict[str, Any]
    reason: str
    requested_by: str
    expires_at: float
    status: str = "pending"


class TraceEntry(BaseModel):
    step: int
    node: str
    detail: str


class ChatResponse(BaseModel):
    """Unified response for a run (new or resumed). Unused fields are omitted."""

    run_id: str
    status: RunStatus
    answer: str | None = None
    reason: str | None = None
    approval: ApprovalView | None = None
    trace: list[TraceEntry] = Field(default_factory=list)
    security_flags: list[str] = Field(default_factory=list)


class AuditEventView(BaseModel):
    id: int
    at: float
    run_id: str | None
    user_id: str | None
    event: str
    detail: str
    policy_version: str
    hash: str


class AuditVerification(BaseModel):
    valid: bool
    checked: int
    first_broken_id: int | None = None


class MetricsView(BaseModel):
    events: dict[str, int]
    pending_approvals: int
