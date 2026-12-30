"""Per-case evaluation graph built with LangGraph.

    START -> generate -> (error? finalize : judge) -> finalize -> END
"""

from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from eval_harness.errors import HarnessError
from eval_harness.schemas import AggregatedVerdict, CaseResult, GoldenCase


class AnswerGenerator(Protocol):
    async def generate(self, case: GoldenCase) -> str: ...


class AnswerJudge(Protocol):
    async def score(self, case: GoldenCase, answer: str) -> AggregatedVerdict: ...


class CaseState(TypedDict, total=False):
    case: GoldenCase
    output: str
    verdict: AggregatedVerdict
    error: str
    result: CaseResult


def build_case_graph(sut: AnswerGenerator, judge: AnswerJudge) -> Any:
    """Compile the per-case graph. Dependencies are injected so nodes are testable."""

    async def generate(state: CaseState) -> CaseState:
        try:
            return {"output": await sut.generate(state["case"])}
        except HarnessError as exc:  # record and continue: one bad case must not stop the run
            return {"error": f"sut: {type(exc).__name__}: {exc}"}

    async def judge_answer(state: CaseState) -> CaseState:
        try:
            return {"verdict": await judge.score(state["case"], state["output"])}
        except HarnessError as exc:
            return {"error": f"judge: {type(exc).__name__}: {exc}"}

    def finalize(state: CaseState) -> CaseState:
        case, verdict, error = state["case"], state.get("verdict"), state.get("error")
        return {
            "result": CaseResult(
                case_id=case.id,
                critical=case.critical,
                tags=case.tags,
                output=state.get("output"),
                passed=bool(verdict and verdict.passed) and not error,
                score=verdict.score if verdict and not error else 0.0,
                agreement=verdict.agreement if verdict else 0.0,
                votes=verdict.votes if verdict else 0,
                reasoning=verdict.reasoning if verdict else None,
                error=error,
            )
        }

    def route_after_generate(state: CaseState) -> str:
        return "finalize" if state.get("error") else "judge"

    graph = StateGraph(CaseState)
    graph.add_node("generate", generate)
    graph.add_node("judge", judge_answer)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "generate")
    graph.add_conditional_edges(
        "generate", route_after_generate, {"judge": "judge", "finalize": "finalize"}
    )
    graph.add_edge("judge", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()
