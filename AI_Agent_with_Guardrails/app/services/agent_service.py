"""Runs the agent graph and manages the approval lifecycle.

Knows nothing about HTTP; the API layer maps its errors to status codes.
"""

import logging
import time
import uuid
from typing import Any

from langgraph.types import Command

from app.core.errors import ApprovalNotFoundError
from app.db.repositories import ApprovalRepository, AuditRepository
from app.schemas.api import ApprovalDecisionRequest, ApprovalView, ChatRequest, ChatResponse, TraceEntry
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class AgentService:
    def __init__(
        self,
        graph,
        approvals: ApprovalRepository,
        audit: AuditRepository,
        rate_limiter: RateLimiter,
        approval_ttl_seconds: int,
        max_steps: int,
    ) -> None:
        self._graph = graph
        self._approvals = approvals
        self._audit = audit
        self._rate_limiter = rate_limiter
        self._ttl = approval_ttl_seconds
        # Each loop iteration visits ~4 nodes; give LangGraph enough headroom
        # so our own step budget (not GraphRecursionError) ends long runs.
        self._recursion_limit = max_steps * 5 + 10

    def _config(self, run_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": self._recursion_limit}

    # ------------------------------------------------------------------
    def start(self, request: ChatRequest) -> ChatResponse:
        self._rate_limiter.check(request.user_id)
        run_id = uuid.uuid4().hex
        initial = {
            "run_id": run_id,
            "user_id": request.user_id,
            "prompt": request.prompt,
            "messages": [{"role": "user", "content": request.prompt}],
            "step": 0,
            "tainted": False,
            "approved": False,
            "status": None,
        }
        logger.info("run_started run_id=%s user=%s", run_id, request.user_id)
        result = self._graph.invoke(initial, self._config(run_id))
        return self._to_response(run_id, request.user_id, result)

    def decide(self, action_id: str, request: ApprovalDecisionRequest) -> ChatResponse:
        view = self._approvals.get(action_id)
        if view is None or view.status != "pending":
            raise ApprovalNotFoundError("Approval not found or already decided")

        config = self._config(view.run_id)
        if view.expires_at < time.time():
            if self._approvals.decide(action_id, "expired", "system"):
                # Close the paused run so it does not stay pending forever.
                self._graph.invoke(Command(resume={"approve": False, "by": "system", "reason": "Approval expired"}), config)
            raise ApprovalNotFoundError("Approval expired")

        status = "approved" if request.approve else "rejected"
        # Atomic pending -> decided transition: a second click loses the race.
        if not self._approvals.decide(action_id, status, request.user_id):
            raise ApprovalNotFoundError("Approval already decided")

        result = self._graph.invoke(Command(resume={"approve": request.approve, "by": request.user_id}), config)
        return self._to_response(view.run_id, view.requested_by, result)

    def pending_approvals(self) -> list[ApprovalView]:
        return self._approvals.list_pending()

    # ------------------------------------------------------------------
    def _to_response(self, run_id: str, user_id: str, result: dict[str, Any]) -> ChatResponse:
        trace = [TraceEntry(**t) for t in result.get("trace", [])]
        flags = sorted(set(result.get("flags", [])))

        if interrupts := result.get("__interrupt__"):
            payload = interrupts[0].value
            view = ApprovalView(
                action_id=uuid.uuid4().hex,
                run_id=run_id,
                tool=payload["tool"],
                arguments=payload["args"],
                reason=payload["reason"],
                requested_by=user_id,
                expires_at=time.time() + self._ttl,
            )
            self._approvals.create(view)
            self._audit.record("approval_requested", f"{view.tool} action_id={view.action_id}", run_id=run_id, user_id=user_id)
            return ChatResponse(run_id=run_id, status="approval_required", approval=view, trace=trace, security_flags=flags)

        return ChatResponse(
            run_id=run_id,
            status=result.get("status") or "error",
            answer=result.get("answer"),
            reason=result.get("reason"),
            trace=trace,
            security_flags=flags,
        )
