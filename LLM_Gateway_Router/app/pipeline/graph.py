"""LangGraph wiring for the gateway pipeline."""

from typing import Any

from langgraph.graph import END, START, StateGraph

from .nodes import GatewayNodes
from .state import GatewayState


def build_gateway_graph(nodes: GatewayNodes) -> Any:
    """Compile the request pipeline.

    START -> check_cache -(hit)-> record_usage -> END
                         -(miss)-> classify -> select_chain -> call_provider
    call_provider -(success)-> store_cache -> record_usage
                  -(retry_next)-> call_provider   (next candidate in the chain)
                  -(exhausted)-> fail -> record_usage
                  -(fatal)-> record_usage
    """
    graph = StateGraph(GatewayState)
    graph.add_node("check_cache", nodes.check_cache)
    graph.add_node("classify", nodes.classify)
    graph.add_node("select_chain", nodes.select_chain)
    graph.add_node("call_provider", nodes.call_provider)
    graph.add_node("store_cache", nodes.store_cache)
    graph.add_node("fail", nodes.fail)
    graph.add_node("record_usage", nodes.record_usage)

    graph.add_edge(START, "check_cache")
    graph.add_conditional_edges(
        "check_cache", nodes.after_cache, {"hit": "record_usage", "miss": "classify"}
    )
    graph.add_edge("classify", "select_chain")
    graph.add_edge("select_chain", "call_provider")
    graph.add_conditional_edges(
        "call_provider",
        nodes.after_call,
        {
            "success": "store_cache",
            "retry_next": "call_provider",
            "exhausted": "fail",
            "fatal": "record_usage",
        },
    )
    graph.add_edge("store_cache", "record_usage")
    graph.add_edge("fail", "record_usage")
    graph.add_edge("record_usage", END)
    return graph.compile()
