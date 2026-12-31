"""FastAPI application factory and lifespan wiring."""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.api.v1 import health, reports
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory, init_db
from app.llm.base import LLMClient
from app.llm.ollama_client import OllamaClient, build_http_client
from app.llm.prompt_loader import PromptLoader
from app.rules.engine import CriticalValueRules
from app.services.parsing import DocumentParser
from app.services.report_service import ReportService
from app.workflow.graph import build_graph
from app.workflow.nodes import WorkflowNodes

logger = logging.getLogger(__name__)


async def _open_checkpointer(stack: AsyncExitStack, settings: Settings) -> BaseCheckpointSaver[Any]:
    if settings.checkpoint_db_path == ":memory:":
        return InMemorySaver()
    Path(settings.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)
    return await stack.enter_async_context(AsyncSqliteSaver.from_conn_string(settings.checkpoint_db_path))


def create_app(settings: Settings | None = None, llm_client: LLMClient | None = None) -> FastAPI:
    """Create the API. ``llm_client`` can be injected (e.g. a fake in tests)."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        async with AsyncExitStack() as stack:
            engine = create_engine(settings.database_url)
            stack.push_async_callback(engine.dispose)
            await init_db(engine)

            llm = llm_client
            if llm is None:
                http = build_http_client(settings)
                stack.push_async_callback(http.aclose)
                llm = OllamaClient(http, settings)

            nodes = WorkflowNodes(
                llm=llm,
                prompts=PromptLoader(settings.prompts_dir),
                rules=CriticalValueRules.from_yaml(settings.rules_path),
                settings=settings,
            )
            graph = build_graph(nodes, await _open_checkpointer(stack, settings))

            app.state.settings = settings
            app.state.llm = llm
            app.state.report_service = ReportService(create_session_factory(engine), graph, DocumentParser())
            logger.info("app_started", extra={"model": settings.ollama_model})
            yield
        logger.info("app_stopped")

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Local-first assistant that summarises clinical reports with Ollama + LangGraph.",
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(reports.router, prefix="/api/v1")
    return app


app = create_app()
