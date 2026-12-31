"""Report lifecycle and review schemas."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ReportStatus(StrEnum):
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting_review"
    FINALIZED = "finalized"
    FAILED = "failed"


class ReviewDecision(BaseModel):
    """A clinician's decision on a draft. Also the payload used to resume the graph."""

    decision: Literal["approved", "edited", "regenerate"]
    edited_note: str | None = Field(None, max_length=50_000)
    reviewer: str = Field("clinician", min_length=1, max_length=120)

    @model_validator(mode="after")
    def _edited_requires_note(self) -> "ReviewDecision":
        if self.decision == "edited" and not (self.edited_note and self.edited_note.strip()):
            raise ValueError("edited_note is required when decision is 'edited'")
        return self
