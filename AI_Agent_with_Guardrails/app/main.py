"""Application entry point and composition root.

Every object is created here, once, at startup, and handed to whoever needs it.
Run with:  python -m uvicorn app.main:app --reload
"""

import logging
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI
from langgraph.types import Checkpointer

from app.agents import Planner, build_classifier, build_planner
from app.agents.checkpointer import open_checkpointer
from app.agents.graph import build_agent_graph
from app.agents.nodes import NodeDependencies
from app.api.routes import public_router, router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.database import build_engine, init_db
from app.db.repositories import ApprovalRepository, AuditRepository, CustomerRepository, ExecutionLedger
from app.guardrails.input.classifier import InjectionClassifier
from app.guardrails.input.validator import InputGuard
from app.guardrails.output.inspector import OutputGuard
from app.prompts import SYSTEM_PROMPT_CANARY
from app.services.agent_service import AgentService
from app.services.rate_limiter import RateLimiter
from app.services.workspace import seed_workspace
from app.tools.gateway import build_default_gateway

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    planner: Planner | None = None,
    classifier: InjectionClassifier | None = None,
    checkpointer: Checkpointer | None = None,
) -> FastAPI:
    """Build the app. Tests inject fakes; production builds Ollama + SQLite/Postgres."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        settings.ensure_local_dirs()
        seeded = seed_workspace(settings.sample_workspace, settings.workspace)
        if seeded:
            logger.info("workspace_seeded files=%s", seeded)

        engine = build_engine(settings.database_url)
        init_db(engine)
        audit = AuditRepository(engine)
        gateway = build_default_gateway(
            settings.workspace,
            settings.outbox_dir,
            CustomerRepository(engine),
            ExecutionLedger(engine),
            settings.tool_timeout_seconds,
        )
        active_classifier = classifier
        if active_classifier is None and settings.input_classifier_enabled:
            active_classifier = build_classifier(settings)

        with ExitStack() as stack:
            saver = checkpointer or stack.enter_context(open_checkpointer(settings))
            graph = build_agent_graph(
                NodeDependencies(
                    planner=planner or build_planner(settings),
                    input_guard=InputGuard(active_classifier, settings.classifier_threshold),
                    output_guard=OutputGuard(SYSTEM_PROMPT_CANARY, settings.max_tool_result_chars),
                    gateway=gateway,
                    audit=audit,
                    workspace=settings.workspace,
                    allowed_email_domains=settings.email_domains,
                    max_steps=settings.max_agent_steps,
                ),
                saver,
            )
            app.state.audit = audit
            app.state.agent_service = AgentService(
                graph=graph,
                approvals=ApprovalRepository(engine),
                audit=audit,
                rate_limiter=RateLimiter(settings.rate_limit_per_minute),
                approval_ttl_seconds=settings.approval_ttl_seconds,
                max_steps=settings.max_agent_steps,
            )
            logger.info("app_started model=%s db=%s", settings.ollama_model, "sqlite" if settings.is_sqlite else "postgres")
            try:
                yield
            finally:
                gateway.close()
                engine.dispose()

    app = FastAPI(title="Agent with Guardrails - Educational POC", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(public_router)
    app.include_router(router)
    return app


app = create_app()
