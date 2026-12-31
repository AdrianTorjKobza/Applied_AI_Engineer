"""LangGraph node implementations.

Each node is a small, focused method that reads from ``ReportState`` and
returns a partial update. External dependencies (LLM, prompts, rules) are
injected so nodes can be unit-tested with fakes.
"""

import json
import logging
import re
from typing import Any, Literal

from langgraph.types import interrupt

from app.core.config import Settings
from app.core.errors import LLMOutputError
from app.llm.base import LLMClient
from app.llm.prompt_loader import PromptLoader
from app.rules.engine import CriticalValueRules
from app.schemas.findings import (
    CriticalFlag,
    DraftNote,
    Finding,
    FindingsExtraction,
    ReportClassification,
    ReportSummary,
)
from app.schemas.report import ReviewDecision
from app.workflow.grounding import grounding_score
from app.workflow.sections import split_into_sections
from app.workflow.state import ReportState

logger = logging.getLogger(__name__)

# Conservative estimate: clinical abbreviations and numbers tokenise densely.
CHARS_PER_TOKEN = 3.5
CLASSIFY_EXCERPT_CHARS = 3000
MIN_SECTION_CHARS = 20
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _to_json(items: Any) -> str:
    return json.dumps(items, ensure_ascii=False, indent=None)


def _dedupe(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique = []
    for f in findings:
        key = _NON_ALNUM.sub(" ", f["statement"].lower()).strip()
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


class WorkflowNodes:
    """Container for node callables with their injected dependencies."""

    def __init__(
        self,
        llm: LLMClient,
        prompts: PromptLoader,
        rules: CriticalValueRules,
        settings: Settings,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._rules = rules
        self._s = settings

    # ------------------------------------------------------------------ helpers
    @property
    def char_budget(self) -> int:
        """Characters of report text that safely fit the model context."""
        return int(self._s.ollama_num_ctx * CHARS_PER_TOKEN * self._s.context_budget_ratio)

    def _fit(self, text: str, ratio: float = 1.0) -> tuple[str, bool]:
        limit = int(self.char_budget * ratio)
        return (text, False) if len(text) <= limit else (text[:limit], True)

    async def _extract(
        self, text: str, report_type: str, section_name: str, feedback: str
    ) -> list[dict[str, Any]]:
        prompt = self._prompts.render(
            "extract_findings",
            report_type=report_type,
            report_text=text,
            section_name=section_name,
            retry_feedback=feedback,
            max_findings=str(self._s.max_findings),
        )
        result = await self._llm.generate_structured(
            system=prompt.system, user=prompt.user, schema=FindingsExtraction
        )
        section = None if section_name in {"Full report", "full_text"} else section_name
        return [
            Finding(**f.model_dump(), section=section).model_dump()
            for f in result.findings[: self._s.max_findings]
        ]

    @staticmethod
    def _retry_feedback(state: ReportState) -> str:
        unsupported = state.get("unsupported_findings") or []
        if not unsupported:
            return ""
        return (
            f"IMPORTANT: Your previous answer contained {len(unsupported)} findings whose "
            "evidence_quote could not be found in the report. Copy evidence quotes exactly "
            "from the report text and do not include findings that are not in the report.\n"
        )

    # -------------------------------------------------------------------- nodes
    async def classify_report(self, state: ReportState) -> dict[str, Any]:
        prompt = self._prompts.render("classify", report_excerpt=state["raw_text"][:CLASSIFY_EXCERPT_CHARS])
        try:
            result = await self._llm.generate_structured(
                system=prompt.system, user=prompt.user, schema=ReportClassification
            )
        except LLMOutputError:
            # Classification only selects wording in later prompts; degrade gracefully.
            logger.warning("classification_failed", extra={"report_id": state["report_id"]})
            return {"report_type": "other", "errors": ["Report type could not be classified."]}
        return {"report_type": result.report_type}

    def segment_sections(self, state: ReportState) -> dict[str, Any]:
        sections = split_into_sections(state["raw_text"])
        too_long = len(state["raw_text"]) > self.char_budget
        mode: Literal["single", "chunked"] = "chunked" if too_long and len(sections) > 1 else "single"
        return {"sections": sections, "extraction_mode": mode, "extraction_attempts": 0}

    async def extract_findings(self, state: ReportState) -> dict[str, Any]:
        text, truncated = self._fit(state["raw_text"])
        findings = await self._extract(text, state["report_type"], "Full report", self._retry_feedback(state))
        attempts = state.get("extraction_attempts", 0) + 1
        update: dict[str, Any] = {"findings": findings, "extraction_attempts": attempts}
        if truncated and attempts == 1:
            update["errors"] = ["Report exceeded the model context and was truncated."]
        return update

    async def extract_findings_chunked(self, state: ReportState) -> dict[str, Any]:
        """Map step over sections followed by a de-duplicating reduce step."""
        feedback = self._retry_feedback(state)
        collected: list[dict[str, Any]] = []
        for name, body in state["sections"].items():
            if len(body.strip()) < MIN_SECTION_CHARS:
                continue
            text, _ = self._fit(body)
            collected.extend(await self._extract(text, state["report_type"], name, feedback))
        return {
            "findings": _dedupe(collected)[: self._s.max_findings * 2],
            "extraction_attempts": state.get("extraction_attempts", 0) + 1,
        }

    def verify_grounding(self, state: ReportState) -> dict[str, Any]:
        source = state["raw_text"]
        verified: list[dict[str, Any]] = []
        unsupported: list[dict[str, Any]] = []
        for finding in state.get("findings", []):
            score = grounding_score(finding["evidence_quote"], source)
            enriched = {**finding, "grounding_score": round(score, 1)}
            (verified if score >= self._s.grounding_threshold else unsupported).append(enriched)
        if unsupported:
            logger.info(
                "ungrounded_findings_removed",
                extra={"report_id": state["report_id"], "count": len(unsupported)},
            )
        return {"findings": verified, "unsupported_findings": unsupported}

    def route_after_verify(self, state: ReportState) -> Literal["retry_single", "retry_chunked", "continue"]:
        verified = len(state.get("findings", []))
        unsupported = len(state.get("unsupported_findings", []))
        total = verified + unsupported
        too_many_unsupported = total > 0 and unsupported / total > self._s.max_unsupported_ratio
        if too_many_unsupported and state.get("extraction_attempts", 0) < self._s.max_extraction_attempts:
            return "retry_chunked" if state.get("extraction_mode") == "chunked" else "retry_single"
        return "continue"

    def flag_critical(self, state: ReportState) -> dict[str, Any]:
        flags = self._rules.evaluate(state["raw_text"])
        return {"critical_flags": [f.model_dump() for f in flags]}

    async def summarize(self, state: ReportState) -> dict[str, Any]:
        findings = state.get("findings", [])
        flags = state.get("critical_flags", [])
        if not findings:
            # Never let the model summarise from nothing: that invites hallucination.
            summary = ReportSummary(
                one_liner="No findings could be verified against the source report. Manual review required.",
                key_points=[f["message"] for f in flags] or ["No verifiable findings were extracted."],
            )
            return {"summary": summary.model_dump()}

        regenerations = state.get("regenerations", 0)
        hint = (
            f"This is regeneration #{regenerations}: rephrase and reprioritise for clarity "
            "while staying strictly faithful to the findings."
            if regenerations
            else ""
        )
        prompt = self._prompts.render(
            "summarize",
            report_type=state["report_type"],
            critical_flags=_to_json([f["message"] for f in flags]) if flags else "None",
            findings=_to_json(
                [{k: f[k] for k in ("statement", "category", "is_abnormal")} for f in findings]
            ),
            variation_hint=hint,
        )
        summary = await self._llm.generate_structured(
            system=prompt.system,
            user=prompt.user,
            schema=ReportSummary,
            temperature=self._s.llm_regeneration_temperature if regenerations else None,
        )
        return {"summary": summary.model_dump()}

    async def draft_note(self, state: ReportState) -> dict[str, Any]:
        flags = [CriticalFlag(**f) for f in state.get("critical_flags", [])]
        report_text, _ = self._fit(state["raw_text"], ratio=0.6)
        prompt = self._prompts.render(
            "draft_note",
            report_type=state["report_type"],
            summary=_to_json(state.get("summary", {})),
            findings=_to_json([f["statement"] for f in state.get("findings", [])]),
            critical_flags=_to_json([f.message for f in flags]) if flags else "None",
            report_text=report_text,
        )
        note = await self._llm.generate_structured(system=prompt.system, user=prompt.user, schema=DraftNote)
        return {
            "draft_note": note.model_dump(),
            "draft_note_markdown": note.to_markdown(state["report_type"], flags),
        }

    def human_review(self, state: ReportState) -> dict[str, Any]:
        """Pause for clinician review. Code before ``interrupt`` re-runs on resume, so keep it pure."""
        raw = interrupt({"report_id": state["report_id"], "action": "clinician_review_required"})
        review = ReviewDecision.model_validate(raw)
        update: dict[str, Any] = {
            "review_decision": review.decision,
            "edited_note": review.edited_note,
            "reviewer": review.reviewer,
        }
        if review.decision == "regenerate":
            update["regenerations"] = state.get("regenerations", 0) + 1
        return update

    @staticmethod
    def route_after_review(state: ReportState) -> Literal["regenerate", "finalize"]:
        return "regenerate" if state.get("review_decision") == "regenerate" else "finalize"

    @staticmethod
    def finalize(state: ReportState) -> dict[str, Any]:
        if state.get("review_decision") == "edited" and state.get("edited_note"):
            return {"final_note": state["edited_note"]}
        return {"final_note": state.get("draft_note_markdown", "")}
