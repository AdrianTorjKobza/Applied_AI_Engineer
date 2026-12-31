"""Domain exceptions and their mapping to HTTP responses.

Messages on these exceptions are written by us and are safe to return to
clients: they never contain report text, prompts or provider internals.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for expected, user-presentable application errors."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str = "An internal error occurred.") -> None:
        super().__init__(message)
        self.message = message


class LLMError(AppError):
    status_code = 502
    code = "llm_error"


class LLMUnavailableError(LLMError):
    status_code = 503
    code = "llm_unavailable"


class LLMTimeoutError(LLMError):
    status_code = 504
    code = "llm_timeout"


class LLMOutputError(LLMError):
    status_code = 502
    code = "llm_invalid_output"


class PromptRenderError(AppError):
    status_code = 500
    code = "prompt_render_error"


class ReportNotFoundError(AppError):
    status_code = 404
    code = "report_not_found"


class InvalidDocumentError(AppError):
    status_code = 422
    code = "invalid_document"


class DocumentTooLargeError(AppError):
    status_code = 413
    code = "document_too_large"


class InvalidStateError(AppError):
    status_code = 409
    code = "invalid_state"


def register_exception_handlers(app: FastAPI) -> None:
    """Translate domain errors into a consistent JSON error envelope."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "request_failed",
            extra={"code": exc.code, "status": exc.status_code, "path": request.url.path},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )
