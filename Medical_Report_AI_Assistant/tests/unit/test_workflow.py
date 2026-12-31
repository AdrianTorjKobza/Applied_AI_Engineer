from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.core.config import Settings
from app.core.errors import LLMOutputError, LLMUnavailableError
from app.llm.prompt_loader import PromptLoader
from app.rules.engine import CriticalValueRules
from app.schemas.findings import (
    ExtractedFinding,
    FindingsExtraction,
    ReportClassification,
    ReportSummary,
)
from app.workflow.graph import build_graph
from app.workflow.nodes import WorkflowNodes
from tests.fakes import GROUNDED_FINDINGS, HALLUCINATED_FINDING, PNEUMOTHORAX_REPORT, FakeLLM

CONFIG: RunnableConfig = {"configurable": {"thread_id": "t1"}}


def make_graph(
    llm: FakeLLM, settings: Settings, prompts: PromptLoader, rules: CriticalValueRules
) -> CompiledStateGraph:
    return build_graph(WorkflowNodes(llm, prompts, rules, settings), InMemorySaver())


async def run_to_review(graph: CompiledStateGraph, text: str = PNEUMOTHORAX_REPORT) -> dict[str, Any]:
    await graph.ainvoke({"report_id": "r1", "raw_text": text, "errors": []}, CONFIG)
    snapshot = await graph.aget_state(CONFIG)
    assert snapshot.next == ("human_review",)
    return dict(snapshot.values)


async def test_happy_path_pauses_for_review(fake_llm, settings, prompts, rules) -> None:
    values = await run_to_review(make_graph(fake_llm, settings, prompts, rules))
    assert values["report_type"] == "radiology"
    assert values["extraction_mode"] == "single"
    assert len(values["findings"]) == 3
    assert all(f["grounding_score"] >= 85 for f in values["findings"])
    assert [f["rule_id"] for f in values["critical_flags"]] == ["pneumothorax"]
    assert values["summary"]["one_liner"]
    note = values["draft_note_markdown"]
    assert note.index("Critical results") < note.index("Subjective")


async def test_approve_finalizes_with_draft(fake_llm, settings, prompts, rules) -> None:
    graph = make_graph(fake_llm, settings, prompts, rules)
    values = await run_to_review(graph)
    await graph.ainvoke(Command(resume={"decision": "approved", "reviewer": "Dr. Test"}), CONFIG)
    snapshot = await graph.aget_state(CONFIG)
    assert snapshot.next == ()
    assert snapshot.values["final_note"] == values["draft_note_markdown"]
    assert snapshot.values["reviewer"] == "Dr. Test"


async def test_edited_note_becomes_final(fake_llm, settings, prompts, rules) -> None:
    graph = make_graph(fake_llm, settings, prompts, rules)
    await run_to_review(graph)
    await graph.ainvoke(Command(resume={"decision": "edited", "edited_note": "My note"}), CONFIG)
    assert (await graph.aget_state(CONFIG)).values["final_note"] == "My note"


async def test_regenerate_loops_back_with_higher_temperature(fake_llm, settings, prompts, rules) -> None:
    graph = make_graph(fake_llm, settings, prompts, rules)
    await run_to_review(graph)
    await graph.ainvoke(Command(resume={"decision": "regenerate"}), CONFIG)
    snapshot = await graph.aget_state(CONFIG)
    assert snapshot.next == ("human_review",)
    assert snapshot.values["regenerations"] == 1
    summary_calls = fake_llm.calls_for(ReportSummary)
    assert len(summary_calls) == 2
    assert summary_calls[1].temperature == settings.llm_regeneration_temperature
    assert "regeneration #1" in summary_calls[1].user
    # Extraction is not repeated on regeneration.
    assert len(fake_llm.calls_for(FindingsExtraction)) == 1


async def test_hallucinated_finding_is_quarantined(settings, prompts, rules) -> None:
    findings = FindingsExtraction(findings=[*GROUNDED_FINDINGS.findings, HALLUCINATED_FINDING])
    llm = FakeLLM({FindingsExtraction: findings})
    values = await run_to_review(make_graph(llm, settings, prompts, rules))
    assert len(values["findings"]) == 3
    assert [f["statement"] for f in values["unsupported_findings"]] == ["Rib fracture"]
    # 1 of 4 unsupported (25%) is below the retry ratio, so no retry.
    assert len(llm.calls_for(FindingsExtraction)) == 1
    assert "Rib fracture" not in llm.calls_for(ReportSummary)[0].user


async def test_mostly_hallucinated_extraction_is_retried_with_feedback(settings, prompts, rules) -> None:
    bad = FindingsExtraction(findings=[HALLUCINATED_FINDING])
    llm = FakeLLM({FindingsExtraction: [bad, GROUNDED_FINDINGS]})
    values = await run_to_review(make_graph(llm, settings, prompts, rules))
    calls = llm.calls_for(FindingsExtraction)
    assert len(calls) == 2
    assert "could not be found in the report" in calls[1].user
    assert len(values["findings"]) == 3 and values["unsupported_findings"] == []


async def test_retry_stops_at_max_attempts(settings, prompts, rules) -> None:
    llm = FakeLLM({FindingsExtraction: FindingsExtraction(findings=[HALLUCINATED_FINDING])})
    values = await run_to_review(make_graph(llm, settings, prompts, rules))
    assert len(llm.calls_for(FindingsExtraction)) == settings.max_extraction_attempts
    assert values["findings"] == []
    # With nothing verified, the summary is deterministic and no LLM summary call happens.
    assert "Manual review required" in values["summary"]["one_liner"]
    assert llm.calls_for(ReportSummary) == []


async def test_classification_failure_degrades_to_other(settings, prompts, rules) -> None:
    llm = FakeLLM({ReportClassification: LLMOutputError("bad")})
    values = await run_to_review(make_graph(llm, settings, prompts, rules))
    assert values["report_type"] == "other"
    assert "Report type could not be classified." in values["errors"]


async def test_long_report_uses_chunked_extraction(prompts, rules, tmp_path) -> None:
    settings = Settings(ollama_num_ctx=1024, context_budget_ratio=0.1, _env_file=None)  # type: ignore[call-arg]
    long_report = PNEUMOTHORAX_REPORT + "\nCOMMENTS: " + "Additional narrative text. " * 30

    def per_section(user: str) -> FindingsExtraction:
        if "Report section: Findings" in user:
            return GROUNDED_FINDINGS
        if "Report section: Impression" in user:
            return FindingsExtraction(
                findings=[
                    ExtractedFinding(
                        statement="Large right pneumothorax",  # duplicate -> deduped
                        category="imaging",
                        is_abnormal=True,
                        evidence_quote="Large right pneumothorax.",
                    )
                ]
            )
        return FindingsExtraction(findings=[])

    llm = FakeLLM({FindingsExtraction: per_section})
    values = await run_to_review(make_graph(llm, settings, prompts, rules), long_report)
    assert values["extraction_mode"] == "chunked"
    assert len(llm.calls_for(FindingsExtraction)) > 1
    statements = [f["statement"] for f in values["findings"]]
    assert statements.count("Large right pneumothorax") == 1
    assert values["findings"][0]["section"] == "Findings"


async def test_llm_unavailable_propagates(settings, prompts, rules) -> None:
    llm = FakeLLM({FindingsExtraction: LLMUnavailableError("down")})
    graph = make_graph(llm, settings, prompts, rules)
    with pytest.raises(LLMUnavailableError):
        await graph.ainvoke({"report_id": "r1", "raw_text": PNEUMOTHORAX_REPORT, "errors": []}, CONFIG)
