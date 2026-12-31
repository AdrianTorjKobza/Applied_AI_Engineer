"""Assembles the LangGraph workflow."""

from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflow.nodes import WorkflowNodes
from app.workflow.state import ReportState

WorkflowGraph = CompiledStateGraph[ReportState, Any, ReportState, ReportState]


def _route_extraction_mode(state: ReportState) -> Literal["single", "chunked"]:
    return state.get("extraction_mode", "single")


def build_graph(nodes: WorkflowNodes, checkpointer: BaseCheckpointSaver[Any]) -> WorkflowGraph:
    """Build and compile the report-processing graph.

    Flow: classify -> segment -> extract (single | chunked) -> verify
    (-> retry extract) -> flag_critical -> summarize -> draft_note ->
    human_review (interrupt) -> finalize | regenerate (back to summarize).
    """
    graph = StateGraph(ReportState)

    graph.add_node("classify_report", nodes.classify_report)
    graph.add_node("segment_sections", nodes.segment_sections)
    graph.add_node("extract_findings", nodes.extract_findings)
    graph.add_node("extract_findings_chunked", nodes.extract_findings_chunked)
    graph.add_node("verify_grounding", nodes.verify_grounding)
    graph.add_node("flag_critical", nodes.flag_critical)
    graph.add_node("summarize", nodes.summarize)
    graph.add_node("draft_note", nodes.draft_note)
    graph.add_node("human_review", nodes.human_review)
    graph.add_node("finalize", nodes.finalize)

    graph.add_edge(START, "classify_report")
    graph.add_edge("classify_report", "segment_sections")
    graph.add_conditional_edges(
        "segment_sections",
        _route_extraction_mode,
        {"single": "extract_findings", "chunked": "extract_findings_chunked"},
    )
    graph.add_edge("extract_findings", "verify_grounding")
    graph.add_edge("extract_findings_chunked", "verify_grounding")
    graph.add_conditional_edges(
        "verify_grounding",
        nodes.route_after_verify,
        {
            "retry_single": "extract_findings",
            "retry_chunked": "extract_findings_chunked",
            "continue": "flag_critical",
        },
    )
    graph.add_edge("flag_critical", "summarize")
    graph.add_edge("summarize", "draft_note")
    graph.add_edge("draft_note", "human_review")
    graph.add_conditional_edges(
        "human_review",
        nodes.route_after_review,
        {"regenerate": "summarize", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=checkpointer)
