"""App: status, consent, settings, export, erase. Owner: vault (status + consent by foundation)."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from medika import config
from medika.api.deps import ERROR_RESPONSES, services, stub, vault
from medika.contracts import (
    ConsentRequest,
    ConsentResponse,
    OnboardingRequest,
    EraseRequest,
    ExportRequest,
    ProfileSessionRequest,
    ProfileSessionStatus,
    Settings,
    SettingsPatch,
    Status,
    VaultUsage,
    now_iso,
)
from medika.errors import BadRequest, MemberLocked

router = APIRouter(prefix="/api", tags=["app"], responses=ERROR_RESPONSES)


def _get_meta(request: Request, key: str) -> str | None:
    return vault(request).get_meta(key)


def _set_meta(request: Request, key: str, value: str | None) -> None:
    vault(request).set_meta(key, value)


@router.get("/status", response_model=Status)
def get_status(request: Request) -> Status:
    svc = services(request)
    vault_info = vault(request).info()
    return Status(
        app=config.APP_NAME,
        version=config.VERSION,
        sample=request.app.state.sample,
        consent_accepted=_get_meta(request, "consent_accepted_at") is not None,
        onboarding_done=_get_meta(request, "onboarding_done") == "1",
        vault=vault_info,
        ready=svc.models is not None and any(
            m.role == "doctor" and m.state in ("ready", "loading", "loaded")
            for m in svc.models.status()
        ),
        memory_gb=config.system_memory_gb(),
    )


@router.post("/consent", response_model=ConsentResponse)
def post_consent(body: ConsentRequest, request: Request) -> ConsentResponse:
    if not body.accepted:
        raise BadRequest(
            f"{config.APP_NAME} needs you to accept the agreement before it can help.",
            code="consent_required",
        )
    accepted_at = _get_meta(request, "consent_accepted_at")
    if accepted_at is None:
        accepted_at = now_iso()
        _set_meta(request, "consent_accepted_at", accepted_at)
    return ConsentResponse(consent_accepted=True, accepted_at=accepted_at)


@router.post("/onboarding", response_model=Status)
def post_onboarding(body: OnboardingRequest, request: Request) -> Status:
    """Mark the Welcome flow finished (or not, to show it again)."""
    _set_meta(request, "onboarding_done", "1" if body.done else None)
    return get_status(request)


@router.get("/settings", response_model=Settings)
def get_settings(request: Request) -> Settings:
    return vault(request).get_settings()


@router.put("/settings", response_model=Settings)
def put_settings(body: SettingsPatch, request: Request) -> Settings:
    """Only the fields sent change; send null to go back to the default."""
    return vault(request).update_settings(body)


@router.get("/profile-session", response_model=ProfileSessionStatus)
def get_profile_session(request: Request) -> ProfileSessionStatus:
    """A read-only status check never extends the session."""
    return vault(request).profile_session()


@router.post("/profile-session", response_model=ProfileSessionStatus)
def profile_session(body: ProfileSessionRequest, request: Request) -> ProfileSessionStatus:
    """Check the deadline, record interaction, or close all protected profiles."""
    return vault(request).profile_session(body.action)


@router.get("/vault/usage", response_model=VaultUsage)
def vault_usage(request: Request) -> VaultUsage:
    """What is on disk and the offline proof: Vault.usage() + medika.events.network."""
    return vault(request).usage()


def _require_open_profiles(request: Request) -> None:
    """A whole-vault action also exports or replaces removed family members."""
    for member in vault(request).list_members(include_archived=True):
        if member.locked and not member.unlocked:
            raise MemberLocked("Unlock all profiles in Family, including anyone removed from the list, "
                               "before backing up, replacing or deleting the whole vault.")


def _work_dir(request: Request) -> Path:
    d = config.run_dir(vault(request).home) / "transfer"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


@router.post(
    "/vault/export",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def export_vault(body: ExportRequest, request: Request):
    """One passphrase-protected file with every record, document and setting."""
    from medika.db.backup import backup_filename

    v = vault(request)
    _require_open_profiles(request)
    work = Path(tempfile.mkdtemp(dir=_work_dir(request)))
    dest = work / backup_filename()
    try:
        await asyncio.to_thread(v.export_zip, dest, passphrase=body.passphrase)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return FileResponse(
        dest, media_type="application/octet-stream", filename=dest.name,
        background=BackgroundTask(shutil.rmtree, work, ignore_errors=True),
    )


@router.post("/vault/restore", status_code=204)
async def restore_vault(
    request: Request,
    file: UploadFile = File(...),
    passphrase: str | None = Form(None),
) -> Response:
    """Replace everything with a backup made by /vault/export (multipart ``file`` and
    ``passphrase``). Wrong passphrase: 400 ``wrong_passphrase``."""
    v = vault(request)
    _require_open_profiles(request)
    fd, tmp_name = tempfile.mkstemp(dir=_work_dir(request), suffix=".backup")
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        await asyncio.to_thread(v.restore_zip, Path(tmp_name), passphrase=passphrase)
    finally:
        Path(tmp_name).unlink(missing_ok=True)
    return Response(status_code=204)


@router.post("/vault/erase", status_code=204)
async def erase_vault(
    body: EraseRequest,
    request: Request,
    models: bool = Query(False, description="Also delete the downloaded models"),
    include_models: bool = Query(False, description="Same as models"),
) -> Response:
    """Delete the vault (database, originals, previews, key) and start fresh and empty.
    The install (app, venv, bin, runtime, tools, cache) is never touched. With
    ``?models=true`` the downloaded models go too (Settings, "Delete everything")."""
    v = vault(request)
    _require_open_profiles(request)
    with_models = models or include_models
    manager = services(request).models
    if with_models and manager is not None:  # stops their servers and removes the files
        for m in manager.status():
            if m.state != "missing":
                await manager.delete(m.id)
    await asyncio.to_thread(lambda: v.erase(include_models=with_models))
    return Response(status_code=204)
