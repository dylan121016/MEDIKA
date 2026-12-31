"""Models: catalogue state, downloads, live status events. Owner: runtime.

Everything here is for Settings → Advanced and the first-run download (design §7, D25).
Messages in ModelStatus never name models; the ``name`` field does, and only Advanced
shows it. The main-model choice is ``Settings.doctor_model`` (``PUT /api/settings``).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from medika.api.deps import ERROR_RESPONSES, SSE_RESPONSE, model_manager
from medika.contracts import ModelStatus
from medika.errors import NotFound, NotImplementedYet
from medika.sse import MODEL, sse_response

router = APIRouter(prefix="/api/models", tags=["models"], responses=ERROR_RESPONSES)


def _status_of(request: Request, model_id: str) -> ModelStatus:
    for st in model_manager(request).status():
        if st.id == model_id:
            return st
    raise NotFound("There is no such download.")


# Declared before /{model_id} routes so "events" is never read as an id.
@router.get("/events", responses=SSE_RESPONSE)
async def model_events(request: Request):
    """SSE: one `model` event (ModelStatus) per model first (the current state), then one per
    change."""
    m = model_manager(request)

    async def events():
        for st in m.status():
            yield (MODEL, st)
        async for st in m.events():
            yield (MODEL, st)

    return sse_response(events())


class FollowupStart(BaseModel):
    """Which optional downloads the person chose (L9: nothing is fetched without this)."""

    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(default_factory=list)  # optional_followup ids to start
    confirm: bool = False  # with no ids: start every optional download offered


@router.post("/followups/start", response_model=list[ModelStatus], status_code=202)
async def start_followups(body: FollowupStart, request: Request) -> list[ModelStatus]:
    """Start the optional downloads the person picked, by id (or all of them with
    ``confirm: true``). A body naming nothing is refused (400 ``confirm_required``); before
    the main model is on disk it is refused (409 ``main_model_missing``). Returns the status
    of the ones asked for."""
    m = model_manager(request)
    start = getattr(m, "start_followups", None)
    if start is None:
        raise NotImplementedYet("Background downloads")
    return await start(body.ids or None, confirm=body.confirm)


@router.get("", response_model=list[ModelStatus])
def list_models(request: Request) -> list[ModelStatus]:
    return model_manager(request).status()


@router.post("/{model_id}/download", response_model=ModelStatus, status_code=202)
async def download_model(model_id: str, request: Request) -> ModelStatus:
    """Start or resume (a paused download picks up where it stopped)."""
    _status_of(request, model_id)
    await model_manager(request).download(model_id)
    return _status_of(request, model_id)


@router.post("/{model_id}/cancel", response_model=ModelStatus)
async def cancel_download(model_id: str, request: Request) -> ModelStatus:
    """Pause: the partial file is kept, so downloading again resumes."""
    _status_of(request, model_id)
    await model_manager(request).cancel(model_id)
    return _status_of(request, model_id)


@router.delete("/{model_id}", status_code=204)
async def delete_model(model_id: str, request: Request) -> Response:
    """Remove the files (and any partial download)."""
    _status_of(request, model_id)
    await model_manager(request).delete(model_id)
    return Response(status_code=204)
