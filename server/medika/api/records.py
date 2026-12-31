"""Records, lab series, timeline and stored files. Owner: vault."""

from __future__ import annotations

import json
import re
import threading
from typing import Annotated, get_args
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from medika.api.deps import ERROR_RESPONSES, vault
from medika.contracts import (
    EnteredLab,
    FileRef,
    Import,
    ImportMove,
    ImportMoveResult,
    LabEntry,
    LabReport,
    LabReportRequest,
    LabSeries,
    LabTopic,
    Record,
    RecordCreate,
    RecordIn,
    RecordKind,
    RecordPage,
    RecordPatch,
    RecordQuery,
    TimelineMonth,
)
from medika.db import labcatalog
from medika.db.lab_report import lab_report
from medika.errors import BadRequest, MemberLocked, NotFound

router = APIRouter(prefix="/api", tags=["records"], responses=ERROR_RESPONSES)

# Shown inside the app; anything else downloads as a plain file (never rendered as HTML or
# SVG in MEDIKA's own origin).
INLINE_TYPES = {
    "application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/heic",
    "image/tiff", "text/plain",
}


@router.get("/records", response_model=RecordPage)
def list_records(
    request: Request,
    member_id: str | None = None,
    kind: list[RecordKind] | None = Query(None, description="Repeat for several kinds"),
    q: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    import_id: str | None = None,
    reviewed: bool | None = None,
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = None,
) -> RecordPage:
    query = RecordQuery(
        member_id=member_id, kinds=kind or None, q=q, from_=from_, to=to,
        import_id=import_id, reviewed=reviewed, limit=limit, cursor=cursor,
    )
    return vault(request).list_records(query)


@router.post("/records", response_model=Record, status_code=201)
def create_record(body: RecordCreate, request: Request) -> Record:
    v = vault(request)
    v.check_access(body.member_id)
    if body.file_id:
        v.check_file_access(body.file_id)
    rec = RecordIn(**body.model_dump(), source="manual", confidence=1.0, reviewed=True)
    return v.upsert_record(rec).record


@router.get("/records/{record_id}", response_model=Record)
def get_record(record_id: str, request: Request) -> Record:
    return vault(request).get_record(record_id)


@router.patch("/records/{record_id}", response_model=Record)
def update_record(record_id: str, body: RecordPatch, request: Request) -> Record:
    v = vault(request)
    v.get_record(record_id)  # 404 / 423 first
    if body.member_id:
        v.check_access(body.member_id)
    return v.update_record(record_id, body)


@router.delete("/records/{record_id}", status_code=204)
def delete_record(record_id: str, request: Request) -> Response:
    v = vault(request)
    v.get_record(record_id)
    v.delete_record(record_id)
    return Response(status_code=204)


@router.get("/lab-library", response_model=list[LabTopic])
def lab_library() -> list[LabTopic]:
    """Static, on-device education. Searches stay in the open window."""
    return labcatalog.library()


@router.get("/members/{member_id}/labs", response_model=list[LabSeries])
def member_labs(
    member_id: str,
    request: Request,
    kind: list[RecordKind] | None = Query(
        None, description='Default ["lab"] (Results); ["vital"] for Health trends'
    ),
    key: str | None = Query(None, description="Only this series"),
    file_id: str | None = Query(None, min_length=1, description="Series with saved results in this file"),
) -> list[LabSeries]:
    v = vault(request)
    kinds = tuple(kind or ("lab",))
    if file_id is None:
        return v.lab_series(member_id, key=key, kinds=kinds)
    generation = v.profile_session().generation
    result = v.lab_series(member_id, key=key, kinds=kinds, file_id=file_id)
    v.check_access(member_id)
    v.check_file_access(file_id)
    if generation != v.profile_session().generation:
        raise MemberLocked("The profile changed while the results were opening. Open the report again.")
    return result


@router.post("/members/{member_id}/lab-entry", response_model=list[EnteredLab])
def enter_labs(member_id: str, body: LabEntry, request: Request) -> list[EnteredLab]:
    """Preview without writes. Include the reviewed row indices in 'keep' to save."""
    from medika.importers.lab_entry import enter

    return enter(vault(request), member_id, body)


@router.post("/members/{member_id}/lab-report", response_model=LabReport)
def preview_lab_report(member_id: str, body: LabReportRequest, request: Request) -> LabReport:
    return lab_report(vault(request), member_id, body)


@router.get("/members/{member_id}/timeline", response_model=list[TimelineMonth])
def member_timeline(
    member_id: str,
    request: Request,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    kinds: str | None = Query(None, description="Comma-separated RecordKind list"),
) -> list[TimelineMonth]:
    kind_list = None
    if kinds:
        allowed = set(get_args(RecordKind))
        kind_list = [k.strip() for k in kinds.split(",") if k.strip()]
        unknown = [k for k in kind_list if k not in allowed]
        if unknown:
            raise BadRequest(f"MEDIKA does not know the record kind {unknown[0]!r}.")
    return vault(request).timeline(member_id, from_=from_, to=to, kinds=kind_list)


def _disposition(kind: str, name: str | None) -> str:
    safe = re.sub(r'[\x00-\x1f"\\/]+', "_", name or "file").strip() or "file"
    ascii_name = safe.encode("ascii", "replace").decode().replace("?", "_")
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(safe)}"


@router.get(
    "/files/{file_id}",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def get_file(file_id: str, request: Request, download: bool = False):
    """The stored original, decrypted on the fly. PDFs, pictures and plain text open in the
    app; anything else (and ``?download=true``) downloads."""
    v = vault(request)
    ref = v.get_file(file_id)
    v.check_file_access(file_id)
    mime = (ref.mime or "").split(";")[0].strip().lower()
    inline = mime in INLINE_TYPES and not download
    headers = {"Content-Disposition": _disposition("inline" if inline else "attachment", ref.original_name)}
    if ref.bytes is not None:
        headers["Content-Length"] = str(ref.bytes)
    return StreamingResponse(
        v.iter_file(file_id),
        media_type=mime if inline else "application/octet-stream",
        headers=headers,
    )


@router.get(
    "/files/{file_id}/preview",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}}},
               204: {"description": "No preview for this document (header X-MEDIKA-Preview: none)"}},
)
def get_file_preview(file_id: str, request: Request):
    v = vault(request)
    v.get_file(file_id)
    v.check_file_access(file_id)
    chunks = v.iter_preview(file_id)
    if chunks is None:
        # Typed "no preview" (Word files, text, C-CDA...): show an icon, no failed request.
        return Response(status_code=204, headers={"X-MEDIKA-Preview": "none"})
    return StreamingResponse(chunks, media_type="image/png")


class PageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    page: int = Field(ge=1, le=2**31 - 1)
    password: SecretStr | None = Field(default=None, max_length=1024)
    line: str = Field(default="", max_length=400, repr=False)
    lines: list[Annotated[str, Field(max_length=400)]] = Field(default_factory=list, max_length=48, repr=False)


# Bound the number of complete originals decrypted into memory at the same time.
_PAGE_SLOT = threading.BoundedSemaphore(2)
_PAGE_MAX_BYTES = 64 << 20


@router.post("/files/{file_id}/page", response_class=Response,
             responses={200: {"content": {"image/png": {}}}})
def get_file_page(file_id: str, body: PageRequest, request: Request):
    """One numbered page. The password and optional text to mark stay out of URLs and storage."""
    from medika.importers.pdf_pages import render_png, render_png_lines

    v = vault(request)
    generation = v.profile_session().generation
    ref = v.get_file(file_id)
    v.check_file_access(file_id)
    if ref.bytes is None or ref.bytes > _PAGE_MAX_BYTES:
        raise BadRequest("This PDF is too large to page through here. Save the original to see every page.")
    password = body.password.get_secret_value() if body.password else None
    if password and "\0" in password:
        raise BadRequest("Check the password for this PDF.")
    if body.lines and body.line:
        raise BadRequest("Choose one line or a list of lines to highlight.")
    mark = None
    marks = []
    with _PAGE_SLOT:
        v.check_file_access(file_id)
        data = v.read_file(file_id)
        if body.lines:
            png, count, marks = render_png_lines(data, body.page, password, body.lines)
        else:
            png, count, mark = render_png(data, body.page, password, body.line)
    v.check_file_access(file_id)
    if generation != v.profile_session().generation:
        raise MemberLocked("The profile changed while the page was opening. Please open it again.")
    headers = {"X-MEDIKA-Pages": str(count), "Cache-Control": "no-store"}
    if mark is not None:
        headers["X-MEDIKA-Mark"] = ",".join(f"{value:.7f}" for value in mark)
    if marks:
        # Positional only. Keep identifiers and evidence out of the response headers.
        headers["X-MEDIKA-Marks"] = json.dumps(
            [[round(n, 7) for n in box] if box else None for box in marks], separators=(",", ":"))
    return Response(png, media_type="image/png", headers=headers)


@router.get("/files/{file_id}/info", response_model=FileRef)
def get_file_info(file_id: str, request: Request) -> FileRef:
    """What a stored document is (name, type, size, ``has_preview``, ``has_text``)."""
    v = vault(request)
    ref = v.get_file(file_id)
    v.check_file_access(file_id)
    return ref


class FileText(BaseModel):
    """``GET /api/files/{id}/text``: the text MEDIKA read from a document (or OCR of a photo)."""

    text: str


@router.get("/files/{file_id}/text", response_model=FileText)
def get_file_text(file_id: str, request: Request) -> FileText:
    """The document's text, for the viewer beside the picture. 404 when there is none
    (check ``has_text`` on ``/info`` first); 423 while its person is locked."""
    v = vault(request)
    v.get_file(file_id)
    v.check_file_access(file_id)
    text = v.file_text(file_id)
    if not text:
        raise NotFound("MEDIKA has no text for this document.")
    return FileText(text=text)


# Whole-import actions (record edit screens). Declared here because they change records;
# the import list and review live in api/imports.py.
@router.post("/imports/{import_id}/move", response_model=ImportMoveResult, response_model_by_alias=True)
def move_import(import_id: str, body: ImportMove, request: Request) -> ImportMoveResult:
    """Give every record of an import to another family member (locks respected on both).
    Answers what really moved (``moved``, ``already_had``, ``message``); ``moved: 0`` means
    nothing changed."""
    return vault(request).move_import(import_id, body.member_id)


@router.delete("/imports/{import_id}", status_code=204)
def delete_import(
    import_id: str,
    request: Request,
    records: bool = Query(True, description="Also delete the records it made (default)"),
) -> Response:
    """Remove an import; by default with its records, and the document and preview when
    nothing else uses them. ``?records=false`` keeps the records."""
    vault(request).delete_import(import_id, records=records)
    return Response(status_code=204)
