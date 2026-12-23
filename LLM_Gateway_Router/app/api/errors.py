"""Domain errors and their HTTP mapping (OpenAI-style error envelope)."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class GatewayError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class InvalidRequestError(GatewayError):
    status_code = 400
    code = "invalid_request"


class UnknownModelError(GatewayError):
    status_code = 400
    code = "unknown_model"


class AuthenticationError(GatewayError):
    status_code = 401
    code = "invalid_api_key"


class UpstreamError(GatewayError):
    status_code = 502
    code = "all_providers_failed"


class GatewayTimeoutError(GatewayError):
    status_code = 504
    code = "gateway_timeout"


def _envelope(code: str, message: str, details: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"type": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(GatewayError)
    async def _gateway_error(_: Request, exc: GatewayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code, content=_envelope(exc.code, exc.message, exc.details)
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Return location + message only: never echo the (possibly sensitive) input back.
        details = [
            {"loc": list(err.get("loc", ())), "msg": err.get("msg", "")} for err in exc.errors()
        ]
        return JSONResponse(
            status_code=400,
            content=_envelope("invalid_request", "Request validation failed.", details),
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error")
        return JSONResponse(
            status_code=500, content=_envelope("internal_error", "Unexpected gateway error.")
        )
