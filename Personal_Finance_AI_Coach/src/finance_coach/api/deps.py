"""FastAPI dependency wiring (Dependency Injection for sessions, LLM and services)."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.graphs.categorize import CategorizeGraph
from finance_coach.graphs.coach import CoachGraph
from finance_coach.llm.base import LLMProvider
from finance_coach.llm.prompts import PromptLibrary, get_prompts
from finance_coach.services.anomalies import AnomalyService
from finance_coach.services.categorization import CategorizationService
from finance_coach.services.coach import CoachService
from finance_coach.services.demo import DemoService
from finance_coach.services.importer import ImportService
from finance_coach.services.insights import InsightsService
from finance_coach.services.planning import PlanningService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_llm(request: Request) -> LLMProvider:
    return request.app.state.llm  # type: ignore[no-any-return]


def get_categorize_graph(request: Request) -> CategorizeGraph:
    return request.app.state.categorize_graph  # type: ignore[no-any-return]


def get_coach_graph(request: Request) -> CoachGraph:
    return request.app.state.coach_graph  # type: ignore[no-any-return]


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
LLMDep = Annotated[LLMProvider, Depends(get_llm)]
PromptsDep = Annotated[PromptLibrary, Depends(get_prompts)]


def get_anomaly_service(session: SessionDep, llm: LLMDep, prompts: PromptsDep, settings: SettingsDep) -> AnomalyService:
    return AnomalyService(session, llm, prompts, settings)


def get_categorization_service(
    session: SessionDep, graph: Annotated[CategorizeGraph, Depends(get_categorize_graph)], settings: SettingsDep
) -> CategorizationService:
    return CategorizationService(session, graph, settings)


def get_import_service(
    session: SessionDep,
    settings: SettingsDep,
    categorization: Annotated[CategorizationService, Depends(get_categorization_service)],
    anomalies: Annotated[AnomalyService, Depends(get_anomaly_service)],
) -> ImportService:
    return ImportService(session, settings, categorization, anomalies)


def get_insights_service(session: SessionDep, settings: SettingsDep) -> InsightsService:
    return InsightsService(session, settings)


def get_planning_service(session: SessionDep) -> PlanningService:
    return PlanningService(session)


def get_coach_service(
    graph: Annotated[CoachGraph, Depends(get_coach_graph)],
    insights: Annotated[InsightsService, Depends(get_insights_service)],
) -> CoachService:
    return CoachService(graph, insights)


def get_demo_service(
    session: SessionDep,
    settings: SettingsDep,
    importer: Annotated[ImportService, Depends(get_import_service)],
    planning: Annotated[PlanningService, Depends(get_planning_service)],
) -> DemoService:
    return DemoService(session, settings, importer, planning)


AnomalyServiceDep = Annotated[AnomalyService, Depends(get_anomaly_service)]
CategorizationServiceDep = Annotated[CategorizationService, Depends(get_categorization_service)]
ImportServiceDep = Annotated[ImportService, Depends(get_import_service)]
InsightsServiceDep = Annotated[InsightsService, Depends(get_insights_service)]
PlanningServiceDep = Annotated[PlanningService, Depends(get_planning_service)]
CoachServiceDep = Annotated[CoachService, Depends(get_coach_service)]
DemoServiceDep = Annotated[DemoService, Depends(get_demo_service)]
