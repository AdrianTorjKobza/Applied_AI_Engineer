"""FastAPI application factory."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import routes_admin, routes_chat, routes_playground
from app.api.errors import register_exception_handlers
from app.api.middleware import request_context_middleware
from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.providers.base import LLMProvider
from app.runtime import build_runtime


def create_app(
    settings: Settings | None = None,
    provider_overrides: Mapping[str, LLMProvider] | None = None,
) -> FastAPI:
    """Build the app. Tests pass custom settings and fake providers."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime = await build_runtime(cfg, provider_overrides)
        app.state.runtime = runtime
        try:
            yield
        finally:
            await runtime.aclose()

    app = FastAPI(
        title=cfg.app_name,
        version=__version__,
        description="One OpenAI-compatible API in front of your models.",
        lifespan=lifespan,
    )
    app.middleware("http")(request_context_middleware)
    register_exception_handlers(app)
    app.include_router(routes_chat.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_playground.router)
    return app


app = create_app()
