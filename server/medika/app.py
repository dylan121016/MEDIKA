"""FastAPI assembly: services, token auth, security headers, errors, routers, the web app.

Owner: foundation. Other builders plug in through factories (docs/architecture.md §Wiring), so
nobody needs to edit this file to add a feature.
"""

from __future__ import annotations

import hmac
import importlib
import logging
import os
import secrets
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from medika import config
from medika.contracts import Brain, ImportQueue, ModelManager, Specialist, Vault
from medika.errors import MEDIKAError, error_body

log = logging.getLogger(__name__)

WEBDIST = Path(__file__).parent / "webdist"

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


# ---------------------------------------------------------------- services


@dataclass
class Services:
    """What routers reach through ``request.app.state.services``. Any of these may be None
    until its owner ships it; routers answer 501 in that case."""

    home: Path
    token: str
    shell_secret: str | None = None  # None: shell-only endpoints always answer 403
    vault: Vault | None = None
    models: ModelManager | None = None
    specialists: list[Specialist] = field(default_factory=list)
    imports: ImportQueue | None = None
    brain: Brain | None = None


def _factory(module: str, name: str) -> Callable[..., Any] | None:
    """Return ``module.name`` if that module exists and defines it, else None.

    Only a missing module or attribute means "not built yet". If the module exists but
    fails to import (a missing dependency, a syntax error), that error propagates.
    """
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name == module:
            return None
        raise
    return getattr(mod, name, None)


def build_services(
    home: Path,
    token: str,
    *,
    vault: Vault | None = None,
    model_manager: ModelManager | None = None,
    specialists: list[Specialist] | None = None,
    import_queue: ImportQueue | None = None,
    brain: Brain | None = None,
) -> Services:
    """Build each service from its owner's factory unless one was passed in (tests)."""
    if vault is None and (f := _factory("medika.db.vault", "open_vault")):
        vault = f(home)
    if model_manager is None and vault is not None and (
        f := _factory("medika.runtime", "build_model_manager")
    ):
        model_manager = f(home, vault)
    if specialists is None:
        f = _factory("medika.specialists", "load_specialists")
        specialists = list(f(home)) if f else []
    if import_queue is None and vault is not None and (
        f := _factory("medika.importers", "build_import_queue")
    ):
        import_queue = f(vault, model_manager, specialists)
    if brain is None and vault is not None and (f := _factory("medika.brain", "build_brain")):
        brain = f(vault, model_manager, specialists)
    return Services(
        home=home, token=token, vault=vault, models=model_manager,
        specialists=specialists, imports=import_queue, brain=brain,
    )


# ---------------------------------------------------------------- token auth (pure ASGI)


class TokenAuthMiddleware:
    """Accept the launch secret by header or issue a path-scoped browser session.

    Cookies are shared across ports. Each launch gets a different directory and
    an independent HttpOnly credential. Neither is the secret used by the shell.
    """

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token.encode()
        self.browser_root = "/_medika/" + secrets.token_urlsafe(24)
        self.browser_key = secrets.token_urlsafe(32)

    def _ok(self, candidate: str | None) -> bool:
        return bool(candidate) and hmac.compare_digest(candidate.encode(), self.token)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        async def send_secure(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in SECURITY_HEADERS.items():
                    headers.setdefault(k, v)
                if scope["path"].startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        headers = Headers(scope=scope)
        path: str = scope["path"]
        browser = path.startswith(self.browser_root + "/")
        if browser:
            path = path[len(self.browser_root):]
            # Consent, sample restrictions, security headers and route matching
            # must all see the same normalized application path.
            scope = {**scope, "path": path, "raw_path": quote(path).encode(),
                     "root_path": self.browser_root}
        is_api = path == "/api" or path.startswith("/api/")

        cookie_token = None
        if browser and (raw := headers.get("cookie")):
            jar = SimpleCookie()
            try:
                jar.load(raw)
            except Exception:  # malformed cookie header: treat as absent
                jar = SimpleCookie()
            if config.TOKEN_COOKIE in jar:
                cookie_token = jar[config.TOKEN_COOKIE].value

        query = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        query_token = next((v for k, v in query if k == config.TOKEN_QUERY), None)

        if (
            query_token is not None
            and not is_api and not browser
            and scope["type"] == "http"
            and scope["method"] in ("GET", "HEAD")
            and self._ok(query_token)
        ):
            rest = urlencode([(k, v) for k, v in query if k != config.TOKEN_QUERY])
            location = self.browser_root + quote(path) + (f"?{rest}" if rest else "")
            response = Response(status_code=303, headers={"Location": location, "Cache-Control": "no-store"})
            response.set_cookie(
                config.TOKEN_COOKIE, self.browser_key, httponly=True, samesite="strict",
                path=self.browser_root + "/",
            )
            await response(scope, receive, send_secure)
            return

        own_origin = f"{scope.get('scheme', 'http')}://{headers.get('host', '')}"
        browser_ok = (
            browser and cookie_token is not None
            and hmac.compare_digest(cookie_token.encode(), self.browser_key.encode())
            and headers.get("origin") in (None, own_origin)
            and headers.get("sec-fetch-site") in (None, "none", "same-origin")
        )
        if self._ok(headers.get(config.TOKEN_HEADER)) or browser_ok:
            await self.app(scope, receive, send_secure)
            return

        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401})
            return
        if is_api:
            denied: Response = JSONResponse(
                error_body("unauthorized", "This request is missing MEDIKA's key."),
                status_code=401,
            )
        else:
            denied = HTMLResponse(
                f"<!doctype html><title>{config.APP_NAME}</title>"
                f"<p>Please open {config.APP_NAME} from its app.</p>",
                status_code=401,
            )
        await denied(scope, receive, send_secure)


# ---------------------------------------------------------------- errors


_HTTP_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 423: "locked",
    405: "method_not_allowed", 409: "conflict", 413: "too_large", 415: "unsupported_type",
    422: "invalid_request", 501: "not_implemented", 503: "unavailable",
}


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(MEDIKAError)
    async def _medika(_: Request, exc: MEDIKAError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "error")
        message = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ")
        return JSONResponse(
            error_body(code, message), status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for err in exc.errors()[:3]:
            where = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query"))
            parts.append(f"{where}: {err.get('msg')}" if where else str(err.get("msg")))
        message = "Some of what was sent is not valid (" + "; ".join(parts) + ")."
        return JSONResponse(error_body("invalid_request", message), status_code=422)

    @app.exception_handler(NotImplementedError)
    async def _not_impl(_: Request, exc: NotImplementedError) -> JSONResponse:
        return JSONResponse(
            error_body("not_implemented", str(exc) or "This is not built yet."), status_code=501
        )

    @app.exception_handler(Exception)
    async def _crash(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", exc_info=exc)
        return JSONResponse(
            error_body("internal", "Something went wrong on this Mac. Please try again."),
            status_code=500,
        )


# ---------------------------------------------------------------- the web app


def _mount_web(app: FastAPI) -> None:
    root = WEBDIST.resolve()

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def web(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(
                error_body("not_found", "There is nothing here."), status_code=404
            )
        index = root / "index.html"
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                # Assets must never be pinned: earlier builds reused a filename after
                # its contents changed, and "immutable" cached the stale copy for a year.
                return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
            if "." in full_path.rsplit("/", 1)[-1]:  # looks like a file: don't fall back
                return Response(status_code=404)
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(
            f"<!doctype html><title>{config.APP_NAME}</title>"
            "<p>The interface is not built. Run <code>make web</code>.</p>",
            status_code=503,
        )


# ---------------------------------------------------------------- factory


def create_app(
    vault_dir: Path | str | None = None,
    token: str | None = None,
    model_manager: ModelManager | None = None,
    *,
    vault: Vault | None = None,
    specialists: list[Specialist] | None = None,
    import_queue: ImportQueue | None = None,
    brain: Brain | None = None,
    shell_secret: str | None = None,
    sample: bool = False,
) -> FastAPI:
    """Assemble the app. ``vault_dir`` defaults to ``config.vault_dir()`` (``MEDIKA_HOME``);
    ``token`` defaults to a fresh random one (read it back from ``app.state.services.token``).
    Keyword-only services are for tests; normally each comes from its owner's factory.
    ``shell_secret`` defaults to ``$MEDIKA_SHELL_SECRET``."""
    from medika.api import ROUTERS

    home = config.ensure_vault_dir(Path(vault_dir).expanduser() if vault_dir else None)
    token = token or secrets.token_urlsafe(32)
    services = build_services(
        home, token, vault=vault, model_manager=model_manager, specialists=specialists,
        import_queue=import_queue, brain=brain,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if services.imports is not None:
            await services.imports.start()  # resume queued imports (raises loudly if broken)
        yield
        # Stop producers first, then the store they write to.
        closable = [services.imports, services.models, *services.specialists, services.vault]
        for svc in closable:
            if svc is not None and hasattr(svc, "aclose"):
                try:
                    await svc.aclose()
                except Exception:
                    log.exception("error while shutting down %r", svc)

    app = FastAPI(
        title=config.APP_NAME,
        version=config.VERSION,
        lifespan=lifespan,
        docs_url=None,  # Swagger UI loads from a CDN; no remote requests (design §5)
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    services.shell_secret = shell_secret or os.environ.get(config.ENV_SHELL_SECRET) or None
    app.state.services = services
    _install_error_handlers(app)
    for router in ROUTERS:
        app.include_router(router)
    _mount_web(app)
    # Nothing but the agreement before the agreement (design §5 safety 1; vault D141).
    # Added before the token check, so it runs inside it: no key is still 401 first.
    from medika.api.consent import ConsentGate

    app.state.sample = sample
    if sample:
        from medika.sample import SampleGuard

        app.add_middleware(SampleGuard)
    app.add_middleware(ConsentGate)
    app.add_middleware(TokenAuthMiddleware, token=token)
    return app
