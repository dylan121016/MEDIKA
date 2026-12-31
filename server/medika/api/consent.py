"""Nothing but the agreement before the agreement (design §5 safety 1). Owner: vault.

``ConsentGate`` is a pure ASGI middleware: until ``meta.consent_accepted_at`` is set, every
``/api`` request answers 403 ``consent_required`` except the few the Welcome screen needs
to show the agreement (``OPEN``), and restoring a backup into a fresh vault
(``FRESH_ONLY``). Static files (the web app itself) are never gated.
Wire it inside the token check: ``app.add_middleware(ConsentGate)`` before
``TokenAuthMiddleware`` is added, so a request without the key still gets 401 first.
"""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from medika import config
from medika.errors import error_body

OPEN: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/api/status"),
    ("HEAD", "/api/status"),
    ("POST", "/api/consent"),
    ("GET", "/api/settings"),
    ("GET", "/api/openapi.json"),
})


# First-run restore: "Restore from a backup" on Welcome comes before the agreement. Allowed
# only while the vault is fresh (nothing of the family's yet), so it can never overwrite
# data without consent. The backup brings back its own consent; if it has none, Welcome's
# agreement step still shows.
FRESH_ONLY: frozenset[tuple[str, str]] = frozenset({("POST", "/api/vault/restore")})


def _fresh(app) -> bool:
    v = getattr(getattr(app.state, "services", None), "vault", None)
    return v is not None and v.is_fresh()


def consent_accepted(app) -> bool:
    services = getattr(app.state, "services", None)
    v = getattr(services, "vault", None)
    if v is None:  # no vault, nothing to protect (and nothing to write)
        return True
    return v.get_meta("consent_accepted_at") is not None


class ConsentGate:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path: str = scope["path"]
            method: str = scope["method"]
            if (
                (path == "/api" or path.startswith("/api/"))
                and method != "OPTIONS"
                and (method, path.rstrip("/") or path) not in OPEN
                and not consent_accepted(scope["app"])
                and not ((method, path.rstrip("/")) in FRESH_ONLY and _fresh(scope["app"]))
            ):
                response = JSONResponse(
                    error_body(
                        "consent_required",
                        f"Please read and accept {config.APP_NAME}'s agreement first.",
                    ),
                    status_code=403,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
