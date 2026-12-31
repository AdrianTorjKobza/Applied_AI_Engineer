"""LangGraph state schema.

Values are kept as plain JSON-compatible dicts so checkpoints serialise
safely; Pydantic models validate data at node boundaries.
"""

import operator
from typing import Annotated, Any, Literal, TypedDict


class ReportState(TypedDict, total=False):
    report_id: str
    raw_text: str
    report_type: str
    sections: dict[str, str]
    extraction_mode: Literal["single", "chunked"]
    extraction_attempts: int
    findings: list[dict[str, Any]]
    unsupported_findings: list[dict[str, Any]]
    critical_flags: list[dict[str, Any]]
    summary: dict[str, Any]
    draft_note: dict[str, Any]
    draft_note_markdown: str
    regenerations: int
    review_decision: Literal["approved", "edited", "regenerate"]
    edited_note: str | None
    reviewer: str
    final_note: str
    errors: Annotated[list[str], operator.add]  # warnings accumulated across nodes
