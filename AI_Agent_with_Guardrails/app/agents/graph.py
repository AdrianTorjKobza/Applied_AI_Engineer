"""Wires the nodes into a LangGraph state machine.

    START -> input_guard -> agent -> action_guard -> execute_tool -> inspect_result -> agent (loop)
    agent (final answer)     -> respond -> END
    action_guard (approval)  -> human_approval [interrupt] -> execute_tool

Any node that sets ``status`` ends the run.
"""

from langgraph.graph import END, START, StateGraph
from langgraph.types import Checkpointer

from app.agents.nodes import AgentNodes, NodeDependencies
from app.agents.state import AgentState


def _ended(state: AgentState) -> bool:
    return state.get("status") is not None


def route_after_input(state: AgentState) -> str:
    return END if _ended(state) else "agent"


def route_after_agent(state: AgentState) -> str:
    if _ended(state):
        return END
    return "respond" if state.get("answer_draft") else "action_guard"


def route_after_action_guard(state: AgentState) -> str:
    if _ended(state):
        return END
    return "human_approval" if (state.get("decision") or {}).get("status") == "approval" else "execute_tool"


def route_after_approval(state: AgentState) -> str:
    return END if _ended(state) else "execute_tool"


def route_after_execute(state: AgentState) -> str:
    return END if _ended(state) else "inspect_result"


def build_agent_graph(deps: NodeDependencies, checkpointer: Checkpointer):
    nodes = AgentNodes(deps)
    g = StateGraph(AgentState)
    g.add_node("input_guard", nodes.input_guard)
    g.add_node("agent", nodes.agent)
    g.add_node("action_guard", nodes.action_guard)
    g.add_node("human_approval", nodes.human_approval)
    g.add_node("execute_tool", nodes.execute_tool)
    g.add_node("inspect_result", nodes.inspect_result)
    g.add_node("respond", nodes.respond)

    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", route_after_input, ["agent", END])
    g.add_conditional_edges("agent", route_after_agent, ["respond", "action_guard", END])
    g.add_conditional_edges("action_guard", route_after_action_guard, ["human_approval", "execute_tool", END])
    g.add_conditional_edges("human_approval", route_after_approval, ["execute_tool", END])
    g.add_conditional_edges("execute_tool", route_after_execute, ["inspect_result", END])
    g.add_edge("inspect_result", "agent")
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer)
