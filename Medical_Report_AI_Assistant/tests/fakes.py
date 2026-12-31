"""Test doubles."""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.llm.base import LLMHealth, T
from app.schemas.findings import (
    DraftNote,
    ExtractedFinding,
    FindingsExtraction,
    ReportClassification,
    ReportSummary,
)

PNEUMOTHORAX_REPORT = """\
CHEST X-RAY, PA AND LATERAL
Patient: Test Patient A
MRN: SYN-000123
INDICATION: Acute shortness of breath and right-sided chest pain.
COMPARISON: None.
FINDINGS: There is a large right-sided pneumothorax with approximately 2 cm apical separation.
The heart size is mildly enlarged. No pleural effusion. No focal consolidation.
IMPRESSION:
1. Large right pneumothorax.
2. Mild cardiomegaly.
Recommend urgent clinical correlation.
"""

GROUNDED_FINDINGS = FindingsExtraction(
    findings=[
        ExtractedFinding(
            statement="Large right pneumothorax",
            category="imaging",
            is_abnormal=True,
            evidence_quote="There is a large right-sided pneumothorax",
        ),
        ExtractedFinding(
            statement="Mild cardiomegaly",
            category="imaging",
            is_abnormal=True,
            evidence_quote="The heart size is mildly enlarged.",
        ),
        ExtractedFinding(
            statement="No pleural effusion",
            category="imaging",
            is_abnormal=False,
            evidence_quote="No pleural effusion.",
        ),
    ]
)

HALLUCINATED_FINDING = ExtractedFinding(
    statement="Rib fracture",
    category="imaging",
    is_abnormal=True,
    evidence_quote="Displaced fracture of the left seventh rib",
)

DEFAULT_RESPONSES: dict[type[BaseModel], Any] = {
    ReportClassification: ReportClassification(report_type="radiology"),
    FindingsExtraction: GROUNDED_FINDINGS,
    ReportSummary: ReportSummary(
        one_liner="Large right pneumothorax with mild cardiomegaly.",
        key_points=["Large right pneumothorax", "Mild cardiomegaly", "No pleural effusion"],
        follow_up_in_report=["Urgent clinical correlation"],
    ),
    DraftNote: DraftNote(
        subjective="Acute shortness of breath and right-sided chest pain.",
        objective="Large right pneumothorax. Mild cardiomegaly. No pleural effusion.",
        assessment="Large right pneumothorax; mild cardiomegaly.",
        plan="Urgent clinical correlation as recommended in the report.",
    ),
}


@dataclass
class Call:
    schema: str
    system: str
    user: str
    temperature: float | None


class FakeLLM:
    """Scriptable LLM. A response may be a model, an exception, a callable(user)
    or a list (consumed in order; the last item repeats)."""

    model_name = "fake-model"

    def __init__(
        self,
        responses: dict[type[BaseModel], Any] | None = None,
        health: LLMHealth | None = None,
    ) -> None:
        self.responses: dict[type[BaseModel], Any] = {**DEFAULT_RESPONSES, **(responses or {})}
        self.health = health or LLMHealth(reachable=True, model_available=True)
        self.calls: list[Call] = []

    def calls_for(self, schema: type[BaseModel]) -> list[Call]:
        return [c for c in self.calls if c.schema == schema.__name__]

    async def generate_structured(
        self, *, system: str, user: str, schema: type[T], temperature: float | None = None
    ) -> T:
        self.calls.append(Call(schema.__name__, system, user, temperature))
        response = self.responses[schema]
        if isinstance(response, list):
            response = response.pop(0) if len(response) > 1 else response[0]
        if isinstance(response, Exception):
            raise response
        if callable(response) and not isinstance(response, BaseModel):
            response = response(user)
        assert isinstance(response, schema)
        return response

    async def check_health(self) -> LLMHealth:
        return self.health
