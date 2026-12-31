"""Router helpers (owner: foundation). Use these instead of touching ``app.state`` directly."""

from __future__ import annotations

from typing import NoReturn

import hmac

from fastapi import Request

from medika import config

from medika.app import Services
from medika.contracts import Brain, ImportQueue, ModelManager, Vault
from medika.errors import Forbidden, NotImplementedYet

# Standard OpenAPI entries so every route documents the error shape.
ERROR_RESPONSES = {
    400: {"description": "Bad request"},
    404: {"description": "Not found"},
    501: {"description": "Not built yet"},
}
SSE_RESPONSE = {200: {"content": {"text/event-stream": {}}, "description": "SSE stream"}}


def services(request: Request) -> Services:
    return request.app.state.services


def vault(request: Request) -> Vault:
    v = services(request).vault
    if v is None:
        raise NotImplementedYet("The vault")
    return v


def model_manager(request: Request) -> ModelManager:
    m = services(request).models
    if m is None:
        raise NotImplementedYet("Getting MEDIKA ready")
    return m


def import_queue(request: Request) -> ImportQueue:
    q = services(request).imports
    if q is None:
        raise NotImplementedYet("Importing")
    return q


def brain(request: Request) -> Brain:
    b = services(request).brain
    if b is None:
        raise NotImplementedYet("Asking")
    return b


def require_shell(request: Request) -> None:
    """Allow only the native shell (header ``X-MEDIKA-Shell`` = the launch secret), else 403."""
    secret = services(request).shell_secret
    given = request.headers.get(config.SHELL_HEADER)
    if not secret or not given or not hmac.compare_digest(given.encode(), secret.encode()):
        raise Forbidden("Only the MEDIKA app can do that.")


def stub(what: str) -> NoReturn:
    """Body of an endpoint that is declared but not built: HTTP 501, standard error shape."""
    raise NotImplementedYet(what)
