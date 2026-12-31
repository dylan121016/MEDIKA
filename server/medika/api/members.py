"""Family members, the per-person overview, and profile passcodes (L5). Owner: vault."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from medika.api.deps import ERROR_RESPONSES, require_shell, vault
from medika.errors import BadRequest
from medika.contracts import (
    LockRemove,
    LockSet,
    LockStatus,
    Member,
    MemberCreate,
    MemberPatch,
    MemberPurge,
    Overview,
    ResetNonce,
    UnlockRequest,
)

router = APIRouter(prefix="/api/members", tags=["family"], responses=ERROR_RESPONSES)


@router.get("", response_model=list[Member])
def list_members(request: Request, include_archived: bool = False) -> list[Member]:
    return [m.for_display() for m in vault(request).list_members(include_archived=include_archived)]


@router.post("", response_model=Member, status_code=201)
def create_member(body: MemberCreate, request: Request) -> Member:
    v = vault(request)
    if body.photo_file_id:
        v.check_file_access(body.photo_file_id)
    return v.create_member(body)


# Declared before /{member_id} so "archived" is never read as an id.
@router.get("/archived", response_model=list[Member])
def list_archived(request: Request) -> list[Member]:
    """People removed from the family list (kept, with their records), newest first."""
    return sorted((m.for_display() for m in vault(request).archived_members()),
                  key=lambda m: m.archived_at or "", reverse=True)


@router.get("/{member_id}", response_model=Member)
def get_member(member_id: str, request: Request) -> Member:
    return vault(request).get_member(member_id).for_display()


@router.patch("/{member_id}", response_model=Member)
def update_member(member_id: str, body: MemberPatch, request: Request) -> Member:
    v = vault(request)
    v.check_access(member_id)
    if body.photo_file_id:
        v.check_file_access(body.photo_file_id)
    return v.update_member(member_id, body)


@router.delete("/{member_id}", status_code=204)
def delete_member(
    member_id: str,
    request: Request,
    purge: bool = Query(False, description="Delete their records too, instead of archiving"),
    confirm: str | None = Query(None, description='Required with purge: "delete"'),
) -> Response:
    """Archive (default; ``POST /{id}/restore`` brings them back) or, with
    ``?purge=true&confirm=delete``, delete for good (same as ``POST /{id}/purge``)."""
    v = vault(request)
    v.check_access(member_id)
    if purge and confirm != "delete":
        raise BadRequest('Deleting someone for good needs confirm="delete".', code="confirmation_required")
    v.delete_member(member_id, purge=purge)
    return Response(status_code=204)


@router.post("/{member_id}/restore", response_model=Member)
def restore_member(member_id: str, request: Request) -> Member:
    """Bring an archived person back to the family list, with all their records."""
    v = vault(request)
    v.check_access(member_id)
    return v.unarchive_member(member_id)


@router.post("/{member_id}/purge", status_code=204)
def purge_member(member_id: str, body: MemberPurge, request: Request) -> Response:
    """Delete a person and everything of theirs for good: records, documents, previews,
    conversations, visits and imports. A profile with a passcode must be unlocked first."""
    v = vault(request)
    v.check_access(member_id)
    v.delete_member(member_id, purge=True)
    return Response(status_code=204)


@router.get(
    "/{member_id}/fhir",
    responses={200: {"content": {"application/fhir+json": {}}, "description": "FHIR R4 Bundle"}},
)
def member_fhir(member_id: str, request: Request) -> Response:
    """Everything MEDIKA holds for one person as a FHIR R4 Bundle (a download), for taking
    records to a new doctor or another app."""
    import json
    import re

    v = vault(request)
    bundle = v.fhir_bundle(member_id)
    name = re.sub(r"[^A-Za-z0-9]+", "-", v.get_member(member_id).name).strip("-") or "member"
    return Response(
        json.dumps(bundle, ensure_ascii=False, indent=1).encode(),
        media_type="application/fhir+json",
        headers={"Content-Disposition": f'attachment; filename="{name}-health-records.fhir.json"'},
    )


@router.get("/{member_id}/overview", response_model=Overview)
def member_overview(member_id: str, request: Request) -> Overview:
    return vault(request).overview(member_id)


# ---------------------------------------------------------------- profile passcode (L5)
# A soft lock that keeps casual eyes out; not separate encryption. Unlocking lasts until
# MEDIKA quits.


@router.put("/{member_id}/lock", response_model=LockStatus)
def set_lock(member_id: str, body: LockSet, request: Request) -> LockStatus:
    """Set or change a passcode (scrypt; member_locks table)."""
    return vault(request).set_lock(member_id, body.passcode, current=body.current)


@router.post("/{member_id}/unlock", response_model=LockStatus)
def unlock(member_id: str, body: UnlockRequest, request: Request) -> LockStatus:
    """Open the profile for this launch only. Wrong passcode: 403 wrong_passcode."""
    return vault(request).unlock(member_id, body.passcode)


@router.post("/{member_id}/relock", response_model=LockStatus)
def relock(member_id: str, request: Request) -> LockStatus:
    """"Lock now": close an unlocked profile again for this launch (no passcode needed).
    A profile without a passcode stays as it is (locked: false)."""
    return vault(request).lock_again(member_id)


@router.delete("/{member_id}/lock", response_model=LockStatus)
def remove_lock(member_id: str, body: LockRemove, request: Request) -> LockStatus:
    """Remove the passcode with the current passcode or a one-time reset nonce."""
    return vault(request).remove_lock(
        member_id, passcode=body.passcode, reset_nonce=body.reset_nonce
    )


@router.post(
    "/{member_id}/lock/reset-nonce",
    response_model=ResetNonce,
    dependencies=[Depends(require_shell)],
)
def reset_nonce(member_id: str, request: Request) -> ResetNonce:
    """Shell only (X-MEDIKA-Shell), after Touch ID or the Mac password succeeded."""
    return vault(request).create_reset_nonce(member_id)
