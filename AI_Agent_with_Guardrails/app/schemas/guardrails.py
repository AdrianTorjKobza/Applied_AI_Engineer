"""Schemas returned by detectors, classifiers and the output guard."""

from typing import Literal

from pydantic import BaseModel, Field


class ClassifierResult(BaseModel):
    """Structured verdict from the LLM safety classifier (also its JSON schema)."""

    verdict: Literal["safe", "injection", "unsafe"]
    confidence: float = Field(ge=0, le=1)
    reason: str = ""


class InspectionResult(BaseModel):
    """What the output guard did to a piece of text."""

    text: str
    injection_detected: bool = False
    injection_reasons: list[str] = Field(default_factory=list)
    redactions: int = 0
    blocked: bool = False
