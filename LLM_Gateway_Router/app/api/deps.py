"""FastAPI dependencies."""

import hashlib
from typing import Annotated

from fastapi import Depends, Header, Request

from app.api.errors import AuthenticationError
from app.runtime import GatewayRuntime


def get_runtime(request: Request) -> GatewayRuntime:
    runtime: GatewayRuntime = request.app.state.runtime
    return runtime


RuntimeDep = Annotated[GatewayRuntime, Depends(get_runtime)]


def require_api_key(
    runtime: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """Validate ``Authorization: Bearer <key>`` and return a non-reversible key id."""
    if not runtime.settings.auth_enabled:
        return "anonymous"
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or token not in runtime.settings.api_key_set:
        raise AuthenticationError("Missing or invalid API key.")
    # Never store raw keys: persist a short hash so usage can still be grouped per key.
    return hashlib.sha256(token.encode()).hexdigest()[:12]


ApiKeyDep = Annotated[str, Depends(require_api_key)]


def get_request_id(request: Request) -> str:
    request_id: str = request.state.request_id
    return request_id


RequestIdDep = Annotated[str, Depends(get_request_id)]
