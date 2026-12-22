"""LangGraph state schema.

Fields annotated with ``operator.add`` are *appended to* by each node;
all other fields are overwritten. The whole state is checkpointed after every
node, which is what lets a run pause for approval and resume later.
"""

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    run_id: str
    user_id: str
    prompt: str
    messages: Annotated[list[dict[str, str]], operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]
    flags: Annotated[list[str], operator.add]
    step: int
    pending_action: dict[str, Any] | None  # ToolProposal as dict
    decision: dict[str, Any] | None  # Decision as dict
    approved: bool
    last_result: dict[str, Any] | None
    tainted: bool
    answer_draft: str | None
    answer: str | None
    status: str | None  # set only when the run ends
    reason: str | None
