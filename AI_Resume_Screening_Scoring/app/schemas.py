"""Pydantic models: LLM output contracts, domain objects and API responses."""

from enum import StrEnum

from pydantic import BaseModel, Field


class RequirementType(StrEnum):
    MUST_HAVE = "must_have"
    IMPORTANT = "important"
    NICE_TO_HAVE = "nice_to_have"


class Verdict(StrEnum):
    MET = "met"
    PARTIAL = "partial"
    NOT_MET = "not_met"
    UNKNOWN = "unknown"


# --------------------------------------------------------------------------------------
# LLM structured outputs (kept flat and simple so small local models follow them reliably)
# --------------------------------------------------------------------------------------
class DraftRequirement(BaseModel):
    description: str
    type: RequirementType


class DraftRubric(BaseModel):
    job_title: str
    requirements: list[DraftRequirement]


class LLMVerdict(BaseModel):
    requirement_id: str
    verdict: Verdict
    evidence: list[str] = Field(default_factory=list)
    rationale: str = ""


class LLMEvaluation(BaseModel):
    verdicts: list[LLMVerdict]
    summary: str = ""
    interview_probes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------------------
# Domain objects
# --------------------------------------------------------------------------------------
class Requirement(BaseModel):
    id: str
    description: str
    type: RequirementType
    weight: int = Field(ge=1, le=5)


class Rubric(BaseModel):
    job_title: str
    requirements: list[Requirement] = Field(min_length=1)


class CandidateDocument(BaseModel):
    candidate_id: str
    display_name: str
    source_file: str
    raw_text: str


class RequirementAssessment(BaseModel):
    requirement_id: str
    description: str
    type: RequirementType
    verdict: Verdict
    evidence: list[str] = Field(default_factory=list)
    rationale: str = ""


class CandidateResult(BaseModel):
    candidate_id: str
    display_name: str
    source_file: str
    rank: int | None = None
    fit_score: float
    band: str
    confidence: str
    headline: str
    summary: str
    assessments: list[RequirementAssessment]
    interview_probes: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    needs_review: bool = False


class ScreeningResult(BaseModel):
    rubric: Rubric
    candidates: list[CandidateResult]
    model: str
    duration_seconds: float


class RubricRequest(BaseModel):
    job_description: str = Field(min_length=50, max_length=20_000)
