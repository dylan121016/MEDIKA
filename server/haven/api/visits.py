"""Visits: preparation briefs and notes after. Owner: brain (CRUD calls the vault)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse

from haven.api.deps import ERROR_RESPONSES, SSE_RESPONSE, brain, vault
from haven.contracts import BriefStatus, Visit, VisitCreate, VisitPatch
from haven.errors import MemberLocked
from haven.sse import sse_response

router = APIRouter(prefix="/api/visits", tags=["visits"], responses=ERROR_RESPONSES)

BRIEF_CSS_PATH = "/api/visits/brief.css"


def _check(request: Request, member_id: str) -> None:
    v = vault(request)
    member = v.get_member(member_id)
    if v.is_locked(member_id):
        raise MemberLocked(f"{member.name}'s profile is locked. Enter the passcode to open it.")


@router.get("", response_model=list[Visit])
def list_visits(request: Request, member_id: str | None = None) -> list[Visit]:
    v = vault(request)
    if member_id:
        _check(request, member_id)
    return [x for x in v.list_visits(member_id=member_id) if not v.is_locked(x.member_id)]


@router.post("", response_model=Visit, status_code=201)
def create_visit(body: VisitCreate, request: Request) -> Visit:
    _check(request, body.member_id)
    return vault(request).create_visit(body)


# Declared before "/{visit_id}" so the path is not taken for a visit id.
@router.get("/brief.css", include_in_schema=False)
def brief_css() -> Response:
    from haven.brain.brief import BRIEF_CSS

    return Response(BRIEF_CSS, media_type="text/css", headers={"Cache-Control": "no-cache"})


@router.get("/{visit_id}", response_model=Visit)
def get_visit(visit_id: str, request: Request) -> Visit:
    visit = vault(request).get_visit(visit_id)
    _check(request, visit.member_id)
    return visit


@router.patch("/{visit_id}", response_model=Visit)
def update_visit(visit_id: str, body: VisitPatch, request: Request) -> Visit:
    v = vault(request)
    _check(request, v.get_visit(visit_id).member_id)
    return v.update_visit(visit_id, body)


@router.delete("/{visit_id}", status_code=204)
def delete_visit(visit_id: str, request: Request) -> Response:
    v = vault(request)
    _check(request, v.get_visit(visit_id).member_id)
    v.delete_visit(visit_id)
    return Response(status_code=204)


@router.post("/{visit_id}/brief", responses=SSE_RESPONSE)
async def make_brief(visit_id: str, request: Request):
    """SSE: status*, token*, done | error. Saves brief_md. Use brain.visit_brief."""
    b = brain(request)
    _check(request, vault(request).get_visit(visit_id).member_id)
    return sse_response(b.visit_brief(visit_id), vault=vault(request))


@router.get("/{visit_id}/brief-status", response_model=BriefStatus)
def brief_status(visit_id: str, request: Request) -> BriefStatus:
    """For the Visits screen: warn before "Prepare again" overwrites hand edits, and show
    "Out of date" when the visit changed. Shape mirrored to foundation for contracts."""
    from haven.brain.brief import brief_status as status

    v = vault(request)
    visit = v.get_visit(visit_id)
    _check(request, visit.member_id)
    return BriefStatus(**status(v, visit))


@router.get("/{visit_id}/brief.html", response_class=HTMLResponse)
def brief_html(visit_id: str, request: Request) -> HTMLResponse:
    """Print-ready one-page HTML on white paper (same CSP: no inline script or style)."""
    from haven.brain.brief import render_html

    v = vault(request)
    visit = v.get_visit(visit_id)
    _check(request, visit.member_id)
    member = v.get_member(visit.member_id)
    md = visit.brief_md or (f"# Visit brief: {member.name}\n\nNo brief yet. Use "
                            "\"Prepare a brief\" in Haven first.\n")
    css = request.scope.get("root_path", "") + BRIEF_CSS_PATH
    page = render_html(md, title=f"Visit brief: {member.name}", css_href=css)
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})
