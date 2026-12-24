"""LangGraph workflows.

Main graph:      START -> build_rubric -> [Send per candidate] screen_candidate -> rank -> END
Candidate graph: START -> prepare -> evaluate -> verify_grounding -> (retry evaluate | finalize) -> END
"""

import json
import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.config import Settings
from app.grounding import find_ungrounded, is_grounded
from app.llm import LLMClient, LLMOutputError
from app.prompt_loader import load_prompt, render_prompt
from app.redaction import redact_pii
from app.schemas import (
    CandidateDocument,
    CandidateResult,
    DraftRubric,
    LLMEvaluation,
    Requirement,
    RequirementAssessment,
    Rubric,
    Verdict,
)
from app.scoring import confidence, default_weight, fit_band, fit_score, headline
from app.security import sanitize_cv_text

FLAG_UNGROUNDED = "unverified_evidence_downgraded"
FLAG_EVALUATION_FAILED = "evaluation_failed"
FLAG_MISSING_VERDICTS = "missing_verdicts"


# --------------------------------------------------------------------------------------
# State schemas
# --------------------------------------------------------------------------------------
class ScreeningState(TypedDict, total=False):
    job_description: str
    rubric: Rubric | None
    candidates: list[CandidateDocument]
    results: Annotated[list[CandidateResult], operator.add]  # merged from parallel branches
    ranked: list[CandidateResult]


class CandidateInput(TypedDict):
    rubric: Rubric
    candidate: CandidateDocument


class CandidateState(TypedDict, total=False):
    rubric: Rubric
    candidate: CandidateDocument
    clean_text: str
    flags: list[str]
    attempts: int
    evaluation: LLMEvaluation | None
    ungrounded: list[str]
    output_error: bool
    result: CandidateResult


# --------------------------------------------------------------------------------------
# Pure helpers (unit-testable without LangGraph)
# --------------------------------------------------------------------------------------
def rubric_from_draft(draft: DraftRubric) -> Rubric:
    """Assign IDs and weights in code, so the model never controls scoring weights."""
    requirements = [
        Requirement(id=f"R{i}", description=r.description.strip(), type=r.type,
                    weight=default_weight(r.type))
        for i, r in enumerate(draft.requirements[:10], start=1)
        if r.description.strip()
    ]
    return Rubric(job_title=draft.job_title.strip() or "Untitled role", requirements=requirements)


def format_requirements(rubric: Rubric) -> str:
    return json.dumps(
        [{"requirement_id": r.id, "description": r.description, "type": r.type.value}
         for r in rubric.requirements],
        indent=2,
    )


def build_assessments(rubric: Rubric, evaluation: LLMEvaluation | None,
                      source_text: str) -> tuple[list[RequirementAssessment], list[str]]:
    """Merge LLM verdicts with the rubric, keeping only verified evidence.

    A 'met'/'partial' verdict without any verified quote is downgraded to 'unknown'.
    """
    flags: list[str] = []
    by_id = {v.requirement_id.strip(): v for v in (evaluation.verdicts if evaluation else [])}
    assessments: list[RequirementAssessment] = []
    for req in rubric.requirements:
        verdict = by_id.get(req.id)
        if verdict is None:
            if evaluation is not None and FLAG_MISSING_VERDICTS not in flags:
                flags.append(FLAG_MISSING_VERDICTS)
            assessments.append(RequirementAssessment(
                requirement_id=req.id, description=req.description, type=req.type,
                verdict=Verdict.UNKNOWN, rationale="Not assessed by the model."))
            continue
        evidence = [q.strip() for q in verdict.evidence if is_grounded(q, source_text)]
        final_verdict = verdict.verdict
        if final_verdict in {Verdict.MET, Verdict.PARTIAL} and not evidence:
            final_verdict = Verdict.UNKNOWN
            if FLAG_UNGROUNDED not in flags:
                flags.append(FLAG_UNGROUNDED)
        assessments.append(RequirementAssessment(
            requirement_id=req.id, description=req.description, type=req.type,
            verdict=final_verdict, evidence=evidence, rationale=verdict.rationale))
    return assessments, flags


def rank_results(results: list[CandidateResult]) -> list[CandidateResult]:
    """Sort by score, then by number of requirements met, then name (stable, deterministic)."""
    def key(r: CandidateResult) -> tuple[float, int, str]:
        met = sum(a.verdict == Verdict.MET for a in r.assessments)
        return (-r.fit_score, -met, r.display_name.lower())

    return [r.model_copy(update={"rank": i}) for i, r in enumerate(sorted(results, key=key), 1)]


# --------------------------------------------------------------------------------------
# Graph builders
# --------------------------------------------------------------------------------------
def build_candidate_graph(llm: LLMClient, settings: Settings):
    """Per-candidate graph: sanitise -> redact -> evaluate -> verify evidence -> score."""

    async def prepare(state: CandidateState) -> dict[str, Any]:
        cleaned, flags = sanitize_cv_text(state["candidate"].raw_text)
        return {"clean_text": redact_pii(cleaned), "flags": flags, "attempts": 0,
                "evaluation": None, "ungrounded": [], "output_error": False}

    async def evaluate(state: CandidateState) -> dict[str, Any]:
        feedback = ""
        if state.get("ungrounded"):
            quotes = "\n".join(f"- {q}" for q in state["ungrounded"][:10])
            feedback = ("\nYour previous answer quoted text that does NOT appear in the CV:\n"
                        f"{quotes}\nCopy evidence exactly from the CV, or use 'unknown'.")
        elif state.get("output_error"):
            feedback = "\nYour previous answer was not valid JSON for the schema. Try again."
        user = render_prompt("evaluate_user", requirements=format_requirements(state["rubric"]),
                             cv_text=state["clean_text"], feedback=feedback)
        attempts = state.get("attempts", 0) + 1
        try:
            evaluation = await llm.generate(system=load_prompt("evaluate_system"), user=user,
                                            schema=LLMEvaluation)
        except LLMOutputError:
            return {"attempts": attempts, "evaluation": None, "output_error": True}
        return {"attempts": attempts, "evaluation": evaluation, "output_error": False}

    async def verify_grounding(state: CandidateState) -> dict[str, Any]:
        evaluation = state.get("evaluation")
        if evaluation is None:
            return {"ungrounded": []}
        quotes = [q for v in evaluation.verdicts for q in v.evidence]
        return {"ungrounded": find_ungrounded(quotes, state["clean_text"])}

    def route_after_verify(state: CandidateState) -> str:
        can_retry = state["attempts"] <= settings.grounding_max_retries
        needs_retry = state.get("output_error") or bool(state.get("ungrounded"))
        return "evaluate" if (needs_retry and can_retry) else "finalize"

    async def finalize(state: CandidateState) -> dict[str, Any]:
        rubric, candidate = state["rubric"], state["candidate"]
        evaluation = state.get("evaluation")
        assessments, extra_flags = build_assessments(rubric, evaluation, state["clean_text"])
        flags = list(dict.fromkeys(state.get("flags", []) + extra_flags))
        if evaluation is None:
            flags.append(FLAG_EVALUATION_FAILED)
        score = fit_score(rubric.requirements, assessments)
        result = CandidateResult(
            candidate_id=candidate.candidate_id,
            display_name=candidate.display_name,
            source_file=candidate.source_file,
            fit_score=score,
            band=fit_band(score, assessments),
            confidence=confidence(assessments),
            headline=headline(assessments),
            summary=evaluation.summary.strip() if evaluation else "Automatic evaluation failed.",
            assessments=assessments,
            interview_probes=(evaluation.interview_probes[:3] if evaluation else []),
            flags=flags,
            needs_review=bool(flags),
        )
        return {"result": result}

    graph = StateGraph(CandidateState)
    graph.add_node("prepare", prepare)
    graph.add_node("evaluate", evaluate)
    graph.add_node("verify_grounding", verify_grounding)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "evaluate")
    graph.add_edge("evaluate", "verify_grounding")
    graph.add_conditional_edges("verify_grounding", route_after_verify, ["evaluate", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile()


def build_screening_graph(llm: LLMClient, settings: Settings):
    """Main graph: rubric (if not supplied) -> parallel candidate screening -> ranking."""
    candidate_graph = build_candidate_graph(llm, settings)

    async def build_rubric(state: ScreeningState) -> dict[str, Any]:
        if state.get("rubric") is not None:
            return {}  # recruiter-confirmed rubric supplied: never overwrite it
        draft = await llm.generate(
            system=load_prompt("rubric_system"),
            user=render_prompt("rubric_user", job_description=state["job_description"]),
            schema=DraftRubric,
        )
        return {"rubric": rubric_from_draft(draft)}

    def fan_out(state: ScreeningState) -> list[Send]:
        return [Send("screen_candidate", {"rubric": state["rubric"], "candidate": c})
                for c in state["candidates"]]

    async def screen_candidate(state: CandidateInput) -> dict[str, Any]:
        output = await candidate_graph.ainvoke(
            {"rubric": state["rubric"], "candidate": state["candidate"]})
        return {"results": [output["result"]]}

    async def rank(state: ScreeningState) -> dict[str, Any]:
        return {"ranked": rank_results(state.get("results", []))}

    graph = StateGraph(ScreeningState)
    graph.add_node("build_rubric", build_rubric)
    graph.add_node("screen_candidate", screen_candidate)
    graph.add_node("rank", rank)
    graph.add_edge(START, "build_rubric")
    graph.add_conditional_edges("build_rubric", fan_out, ["screen_candidate"])
    graph.add_edge("screen_candidate", "rank")
    graph.add_edge("rank", END)
    return graph.compile()
