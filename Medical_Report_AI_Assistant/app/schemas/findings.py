"""Clinical content schemas: used both as LLM output contracts and API payloads."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ReportType = Literal["radiology", "lab", "discharge", "pathology", "other"]
FindingCategory = Literal["diagnosis", "lab", "imaging", "medication", "procedure", "other"]


class ReportClassification(BaseModel):
    """LLM output: the type of clinical report."""

    report_type: ReportType


class ExtractedFinding(BaseModel):
    """LLM output: one clinically relevant finding with its verbatim evidence."""

    statement: str = Field(..., description="Concise finding, max ~25 words")
    category: FindingCategory
    is_abnormal: bool
    evidence_quote: str = Field(..., description="Verbatim span copied from the report")


class FindingsExtraction(BaseModel):
    """LLM output: the list of findings for a report or report section."""

    findings: list[ExtractedFinding] = Field(default_factory=list)


class Finding(ExtractedFinding):
    """A finding enriched by the pipeline (never filled in by the LLM)."""

    section: str | None = None
    grounding_score: float | None = None


class CriticalFlag(BaseModel):
    """A deterministic, rule-based alert raised from the source text."""

    rule_id: str
    message: str
    severity: Literal["high", "medium"]
    evidence_quote: str


class ReportSummary(BaseModel):
    """LLM output: physician-facing summary built from verified findings only."""

    one_liner: str
    key_points: list[str] = Field(default_factory=list)
    follow_up_in_report: list[str] = Field(
        default_factory=list,
        description="Follow-up explicitly recommended in the report; empty if none",
    )

    @field_validator("key_points")
    @classmethod
    def _limit_key_points(cls, value: list[str]) -> list[str]:
        # Trim instead of rejecting: a 7B model occasionally over-produces.
        return [p.strip() for p in value if p.strip()][:7]


class DraftNote(BaseModel):
    """LLM output: SOAP-style documentation draft."""

    subjective: str
    objective: str
    assessment: str
    plan: str

    def to_markdown(self, report_type: str, critical_flags: list[CriticalFlag]) -> str:
        """Render the note as Markdown, putting rule-based critical results first."""
        parts = [f"# Clinical Note (draft) - {report_type.title()} report", ""]
        if critical_flags:
            parts += ["## Critical results (rule-based)"]
            parts += [f"- **{f.severity.upper()}**: {f.message}" for f in critical_flags]
            parts.append("")
        parts += [
            "## Subjective",
            self.subjective.strip(),
            "",
            "## Objective",
            self.objective.strip(),
            "",
            "## Assessment",
            self.assessment.strip(),
            "",
            "## Plan",
            self.plan.strip(),
            "",
            "---",
            "_AI-generated draft. Must be reviewed and approved by the treating clinician._",
        ]
        return "\n".join(parts)
