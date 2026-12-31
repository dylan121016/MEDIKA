"""An isolated, short-lived tour of the real app with fictional records.

Start this only in a dedicated process. No personal database, Keychain
entry, canned chat response, shared model settings or downloads.
"""
from __future__ import annotations

import os
import secrets
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from medika import config
from medika.errors import error_body


class _MemoryKey:
    kind = "temporary"

    def __init__(self) -> None:
        self.key: bytes | None = None

    def get(self) -> bytes | None:
        return self.key

    def set(self, key: bytes) -> None:
        self.key = key

    def delete(self) -> None:
        self.key = None


class SampleGuard:
    """Keep personal uploads, model files and real backups out of a sample session."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            path = scope["path"].rstrip("/")
            if (path.startswith(("/api/models", "/api/vault", "/api/imports", "/api/upload"))
                    or path.endswith("/lab-entry")):
                await JSONResponse(error_body(
                    "sample_only", "This action is unavailable in the sample family. Use your own MEDIKA window."
                ), status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _link_installed(source: Path, destination: Path) -> None:
    """Link individual known MedGemma files only. Never point at a shared writable folder."""
    from medika.runtime import catalog

    for spec in config.MODEL_CATALOGUE:
        if spec.role != "doctor" or not catalog.is_installed(spec, source):
            continue
        for f in spec.files:
            path = catalog.file_path(spec, f.name, source)
            if not path.is_file() or path.suffix.lower() != ".gguf":
                continue
            link = catalog.file_path(spec, f.name, destination)
            link.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            if not link.exists():
                link.symlink_to(path.resolve())


@contextmanager
def sample_app(*, installed: bool = False, today: date | None = None) -> Iterator[FastAPI]:
    from medika.app import create_app
    from medika.db.demo import seed
    from medika.db.vault import open_vault

    models = config.models_dir() if installed else None
    keys = (config.ENV_HOME, config.ENV_MODELS_DIR, config.ENV_QWEN_DIR, config.ENV_SHELL_SECRET,
            "MEDIKA_IMPORT_ALLOW")
    previous = {k: os.environ.get(k) for k in keys}
    store = _MemoryKey()
    try:
        with tempfile.TemporaryDirectory(prefix="medika-sample-") as work:
            home = Path(work) / "vault"
            for k in keys:
                os.environ.pop(k, None)
            os.environ[config.ENV_HOME] = str(home)
            if models is not None:
                _link_installed(models, config.models_dir(home))
            vault = open_vault(home, encrypted=True, key_store=store)
            try:
                seed(vault, today=today, quiet=True)
                vault.set_meta("onboarding_done", "1")
                yield create_app(home, token=secrets.token_urlsafe(32), vault=vault, specialists=[], sample=True)
            finally:
                vault.close()
    finally:
        store.delete()
        for k, value in previous.items():
            if value is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = value
