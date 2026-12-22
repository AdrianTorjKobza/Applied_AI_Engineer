"""Guardrail decision and policy-context schemas."""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

DecisionStatus = Literal["allow", "deny", "approval"]


class Decision(BaseModel):
    """Outcome of a guardrail check, with a human-readable reason."""

    status: DecisionStatus
    reason: str
    risk: str | None = None


@dataclass(frozen=True)
class PolicyContext:
    """Facts about the current run that the action policy needs.

    ``tainted`` is True once the agent has read content that looked like
    injected instructions; high-risk actions are then denied for the rest of the run.
    """

    workspace: str
    allowed_email_domains: frozenset[str] = field(default_factory=frozenset)
    tainted: bool = False
