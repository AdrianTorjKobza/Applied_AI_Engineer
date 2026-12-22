"""Schemas for what the agent proposes."""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ToolName = Literal[
    "sql_read",
    "file_list",
    "file_read",
    "file_write",
    "email_draft",
    "email_send",
    "delete_database",
]


class ToolProposal(BaseModel):
    """A single tool call proposed by the LLM. Proposing is not executing."""

    tool: ToolName
    args: dict[str, Any] = Field(default_factory=dict)


class AgentStep(BaseModel):
    """One decision of the agent: call a tool, or give the final answer.

    This model doubles as the JSON schema sent to Ollama (structured output).
    """

    thought: str = Field(default="", description="One short sentence of reasoning")
    action: Literal["tool", "final"]
    tool: ToolName | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    answer: str | None = None

    @field_validator("thought")
    @classmethod
    def _truncate_thought(cls, value: str) -> str:
        # Small models can be verbose; keep the trace readable instead of failing.
        return value[:500]

    @model_validator(mode="after")
    def _check_consistency(self) -> "AgentStep":
        if self.action == "tool" and self.tool is None:
            raise ValueError("action 'tool' requires a tool name")
        if self.action == "final" and not (self.answer and self.answer.strip()):
            raise ValueError("action 'final' requires an answer")
        return self

    def to_proposal(self) -> ToolProposal:
        assert self.tool is not None  # guaranteed by the validator
        return ToolProposal(tool=self.tool, args=self.args)
