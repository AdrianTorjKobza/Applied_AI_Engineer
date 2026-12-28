"""FastAPI application factory and lifespan (DB, LLM client, compiled graphs, checkpointer)."""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from importlib import resources

import yaml
from fastapi import FastAPI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from finance_coach import __version__
from finance_coach.api.errors import register_error_handlers
from finance_coach.api.routers import anomalies, coach, demo, health, imports, planning, transactions
from finance_coach.core.config import Settings, get_settings
from finance_coach.core.logging import configure_logging
from finance_coach.db import create_engine, init_db, make_session_factory
from finance_coach.domain.enums import Category, RuleSource
from finance_coach.graphs.categorize import CategorizeGraph
from finance_coach.graphs.coach import CoachGraph
from finance_coach.llm.base import LLMProvider
from finance_coach.llm.factory import create_provider
from finance_coach.llm.prompts import get_prompts
from finance_coach.repositories.rules import MerchantRuleRepository

logger = logging.getLogger(__name__)


async def _seed_rules_if_empty(app: FastAPI) -> None:
    async with app.state.session_factory() as session:
        repo = MerchantRuleRepository(session)
        if await repo.count():
            return
        raw = resources.files("finance_coach.data").joinpath("seed_rules.yaml").read_text(encoding="utf-8")
        for pattern, category in yaml.safe_load(raw).items():
            await repo.upsert(pattern, Category(category), RuleSource.SEED)
        await session.commit()


def create_app(settings: Settings | None = None, llm: LLMProvider | None = None) -> FastAPI:
    """Build the app. ``llm`` can be injected (tests use a FakeProvider)."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            engine = create_engine(settings.database_url)
            stack.push_async_callback(engine.dispose)
            await init_db(engine)
            app.state.settings = settings
            app.state.session_factory = make_session_factory(engine)
            provider = llm or create_provider(settings)
            stack.push_async_callback(provider.aclose)
            app.state.llm = provider

            settings.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
            checkpointer = await stack.enter_async_context(
                AsyncSqliteSaver.from_conn_string(str(settings.checkpoint_db_path))
            )
            prompts = get_prompts()
            app.state.categorize_graph = CategorizeGraph(provider, prompts, settings)
            app.state.coach_graph = CoachGraph(provider, prompts, settings, checkpointer=checkpointer)
            await _seed_rules_if_empty(app)
            logger.info("startup_complete provider=%s model=%s", settings.llm_provider, provider.model_name)
            yield

    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    register_error_handlers(app)
    for module in (health, imports, transactions, anomalies, planning, coach):
        app.include_router(module.router)
    if settings.enable_demo_endpoints:
        app.include_router(demo.router)
    return app


app = create_app()
