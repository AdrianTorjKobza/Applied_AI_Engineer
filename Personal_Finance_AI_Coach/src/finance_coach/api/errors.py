"""Translate domain and LLM failures into sanitized HTTP responses (API boundary only)."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from finance_coach.core.errors import ConfigurationError, ImportValidationError, NotFoundError
from finance_coach.llm.base import LLMConfigError, LLMError, LLMOutputError, LLMTimeoutError, LLMUnavailableError

logger = logging.getLogger(__name__)

_STATUS: list[tuple[type[Exception], int, str]] = [
    (NotFoundError, 404, "not_found"),
    (ImportValidationError, 422, "invalid_statement"),
    (ConfigurationError, 500, "configuration_error"),
    (LLMUnavailableError, 503, "llm_unavailable"),
    (LLMTimeoutError, 504, "llm_timeout"),
    (LLMConfigError, 503, "llm_misconfigured"),
    (LLMOutputError, 502, "llm_invalid_output"),
]


def register_error_handlers(app: FastAPI) -> None:
    """Register one handler per mapped exception type."""
    for exc_type, status, code in _STATUS:

        async def handler(_: Request, exc: Exception, status: int = status, code: str = code) -> JSONResponse:
            if isinstance(exc, LLMError):
                logger.warning("llm_error code=%s type=%s", code, type(exc).__name__)
            return JSONResponse(status_code=status, content={"error": code, "detail": str(exc)})

        app.add_exception_handler(exc_type, handler)
