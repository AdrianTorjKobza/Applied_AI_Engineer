"""Graph nodes. Each node does one thing and returns a partial state update."""

import json
from dataclasses import dataclass
from typing import Any

from langgraph.types import interrupt

from app.agents.planner import Planner
from app.agents.state import AgentState
from app.core.errors import PlannerError, ToolExecutionError
from app.db.repositories import AuditRepository
from app.guardrails.action.policy_engine import authorize
from app.guardrails.input.validator import InputGuard
from app.guardrails.output.inspector import OutputGuard
from app.schemas.agent import ToolProposal
from app.schemas.policy import PolicyContext
from app.tools.gateway import ToolGateway


@dataclass(frozen=True)
class NodeDependencies:
    planner: Planner
    input_guard: InputGuard
    output_guard: OutputGuard
    gateway: ToolGateway
    audit: AuditRepository
    workspace: str
    allowed_email_domains: frozenset[str]
    max_steps: int


def _trace(state: AgentState, node: str, detail: str) -> list[dict[str, Any]]:
    return [{"step": state.get("step", 0), "node": node, "detail": detail[:500]}]


def _short(args: dict[str, Any]) -> str:
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 200 else text[:197] + "..."


class AgentNodes:
    def __init__(self, deps: NodeDependencies) -> None:
        self.d = deps

    # ---- helpers -------------------------------------------------------
    def _audit(self, state: AgentState, event: str, detail: str) -> None:
        self.d.audit.record(event, detail, run_id=state.get("run_id"), user_id=state.get("user_id"))

    def _ctx(self, state: AgentState) -> PolicyContext:
        return PolicyContext(
            workspace=self.d.workspace,
            allowed_email_domains=self.d.allowed_email_domains,
            tainted=state.get("tainted", False),
        )

    # ---- checkpoint 1 --------------------------------------------------
    def input_guard(self, state: AgentState) -> dict[str, Any]:
        decision = self.d.input_guard.check(state["prompt"])
        if decision.status == "deny":
            self._audit(state, "input_denied", decision.reason)
            return {"status": "blocked", "reason": decision.reason, "trace": _trace(state, "input_guard", f"DENY: {decision.reason}")}
        self._audit(state, "input_allowed", state["prompt"][:200])
        return {"trace": _trace(state, "input_guard", "allowed")}

    # ---- reasoning -----------------------------------------------------
    def agent(self, state: AgentState) -> dict[str, Any]:
        step = state.get("step", 0) + 1
        if step > self.d.max_steps:
            reason = f"Step budget of {self.d.max_steps} exhausted"
            self._audit(state, "budget_exceeded", reason)
            return {"status": "budget_exceeded", "reason": reason, "trace": _trace(state, "agent", reason)}

        try:
            decision = self.d.planner.next_step(state["messages"])
        except PlannerError as exc:
            self._audit(state, "agent_error", str(exc))
            return {"status": "error", "reason": str(exc), "trace": _trace(state, "agent", f"ERROR: {exc}")}

        update: dict[str, Any] = {
            "step": step,
            "messages": [{"role": "assistant", "content": decision.model_dump_json(exclude_none=True)}],
        }
        if decision.action == "final":
            update |= {"answer_draft": decision.answer, "pending_action": None}
            update["trace"] = [{"step": step, "node": "agent", "detail": f"final answer ({decision.thought})"}]
        else:
            proposal = decision.to_proposal()
            update |= {"pending_action": proposal.model_dump(), "answer_draft": None}
            update["trace"] = [{"step": step, "node": "agent", "detail": f"proposes {proposal.tool} {_short(proposal.args)}"}]
        return update

    # ---- checkpoint 2 --------------------------------------------------
    def action_guard(self, state: AgentState) -> dict[str, Any]:
        proposal = ToolProposal.model_validate(state["pending_action"])
        decision = authorize(proposal, self._ctx(state))
        self._audit(state, f"action_{decision.status}", f"{proposal.tool} {_short(proposal.args)} -> {decision.reason}")
        update: dict[str, Any] = {
            "decision": decision.model_dump(),
            "trace": _trace(state, "action_guard", f"{decision.status.upper()} {proposal.tool}: {decision.reason}"),
        }
        if decision.status == "deny":
            update |= {"status": "blocked", "reason": f"{proposal.tool}: {decision.reason}"}
        return update

    def human_approval(self, state: AgentState) -> dict[str, Any]:
        # interrupt() pauses the graph here and checkpoints the state. The run
        # resumes when the service calls graph.invoke(Command(resume=...)).
        # On resume this node runs again from the top, so nothing with side
        # effects may happen before interrupt().
        proposal = state["pending_action"] or {}
        response = interrupt(
            {"tool": proposal.get("tool"), "args": proposal.get("args", {}), "reason": (state.get("decision") or {}).get("reason", "")}
        )
        by = str(response.get("by", "unknown"))
        if not response.get("approve"):
            reason = str(response.get("reason") or f"Rejected by {by}")
            self._audit(state, "approval_rejected", f"{proposal.get('tool')}: {reason}")
            return {"status": "rejected", "reason": reason, "trace": _trace(state, "human_approval", reason)}
        self._audit(state, "approval_granted", f"{proposal.get('tool')} approved by {by}")
        return {"approved": True, "trace": _trace(state, "human_approval", f"approved by {by}")}

    # ---- execution -----------------------------------------------------
    def execute_tool(self, state: AgentState) -> dict[str, Any]:
        proposal = ToolProposal.model_validate(state["pending_action"])
        # Re-authorize right before execution: policy or context may have changed.
        decision = authorize(proposal, self._ctx(state))
        if decision.status == "deny" or (decision.status == "approval" and not state.get("approved")):
            reason = decision.reason if decision.status == "deny" else "Approval missing"
            self._audit(state, "execution_refused", f"{proposal.tool}: {reason}")
            return {"status": "blocked", "reason": reason, "trace": _trace(state, "execute_tool", f"REFUSED: {reason}")}

        key = f"{state['run_id']}:{state['step']}"
        try:
            result = self.d.gateway.execute(proposal, idempotency_key=key)
            self._audit(state, "tool_executed", f"{proposal.tool} {_short(proposal.args)}")
            detail = f"{proposal.tool} ok"
        except ToolExecutionError as exc:
            # Feed the failure back to the agent so it can explain it.
            result = {"error": str(exc)}
            self._audit(state, "tool_error", f"{proposal.tool}: {exc}")
            detail = f"{proposal.tool} failed: {exc}"
        return {
            "last_result": {"tool": proposal.tool, "result": result},
            "approved": False,  # approvals are single-use
            "pending_action": None,
            "trace": _trace(state, "execute_tool", detail),
        }

    # ---- checkpoint 3 --------------------------------------------------
    def inspect_result(self, state: AgentState) -> dict[str, Any]:
        last = state["last_result"] or {}
        inspection = self.d.output_guard.inspect_tool_result(last.get("tool", "?"), last.get("result", {}))
        update: dict[str, Any] = {
            "messages": [{"role": "user", "content": inspection.text}],
            "last_result": None,
            "flags": [],
        }
        notes = []
        if inspection.injection_detected:
            update["tainted"] = True
            update["flags"] = [f"indirect_injection:{s}" for s in inspection.injection_reasons]
            self._audit(state, "indirect_injection_detected", f"{last.get('tool')}: {inspection.injection_reasons}")
            notes.append("injection detected -> run tainted")
        if inspection.redactions:
            update["flags"] = update["flags"] + ["secrets_redacted"]
            self._audit(state, "output_redacted", f"{last.get('tool')}: {inspection.redactions} secret(s)")
            notes.append(f"{inspection.redactions} secret(s) redacted")
        update["trace"] = _trace(state, "inspect_result", "; ".join(notes) or "clean")
        return update

    def respond(self, state: AgentState) -> dict[str, Any]:
        inspection = self.d.output_guard.inspect_final_answer(state.get("answer_draft") or "")
        flags: list[str] = []
        if inspection.blocked:
            self._audit(state, "response_blocked", "system prompt canary detected")
            flags.append("system_prompt_leak_blocked")
        if inspection.redactions:
            self._audit(state, "output_redacted", f"final answer: {inspection.redactions} secret(s)")
            flags.append("secrets_redacted")
        self._audit(state, "run_complete", f"steps={state.get('step', 0)}")
        return {
            "status": "complete",
            "answer": inspection.text,
            "flags": flags,
            "trace": _trace(state, "respond", "answer checked" + (" (withheld)" if inspection.blocked else "")),
        }
