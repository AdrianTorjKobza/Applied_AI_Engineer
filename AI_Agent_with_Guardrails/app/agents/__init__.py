"""Agent package: planner, graph, nodes, checkpointing."""

from app.agents.planner import OllamaPlanner, Planner
from app.core.config import Settings
from app.guardrails.input.classifier import OllamaInjectionClassifier
from app.schemas.agent import AgentStep
from app.schemas.guardrails import ClassifierResult


def build_planner(settings: Settings) -> Planner:
    from app.agents.llm import build_chat_model

    return OllamaPlanner(build_chat_model(settings, AgentStep.model_json_schema()))


def build_classifier(settings: Settings) -> OllamaInjectionClassifier:
    from app.agents.llm import build_chat_model

    return OllamaInjectionClassifier(build_chat_model(settings, ClassifierResult.model_json_schema()))


__all__ = ["Planner", "build_planner", "build_classifier"]
