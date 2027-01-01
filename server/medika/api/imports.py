"""Import: uploads, local paths, progress events, password, review, cancel, retry.

Owner: importers. Design §7 plus two additions (design §12, importers entries):
``POST /api/imports/{id}/cancel`` and ``POST /api/imports/{id}/retry``.
"""

from __future__ import annotations

import asyncio
import os
import sys
import re
import shutil
import stat
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from medika import config
from medika.api.deps import ERROR_RESPONSES, SSE_RESPONSE, import_queue, require_shell, services, vault
from medika.contracts import Import, new_id, ImportPasswordRequest, ImportPathRequest, ReviewRequest, Source
from medika.errors import BadRequest, Conflict, error_body
from medika.sse import sse_response

router = APIRouter(prefix="/api/imports", tags=["import"], responses=ERROR_RESPONSES)

UPLOAD_CHUNK = 1024 * 1024
MAX_UPLOAD_BYTES = 32 * 1024**3


def _queue(request: Request):
    return import_queue(request)


async def _started(request: Request):
    q = _queue(request)
    start = getattr(q, "start", None)
    if start is not None:
        await start()
    return q


def _safe_filename(name: str | None) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip() or "file"
    base = re.sub(r"[\x00-\x1f/]", "", base)[:180]
    return base if base not in (".", "..") else "file"


def _staging(request: Request) -> Path:
    home = Path(services(request).home)
    d = home / "run" / "imports"  # erase wipes it; each request removes its own folder
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return Path(tempfile.mkdtemp(prefix="up-", dir=d))


@router.post("/iphone", response_model=Import)
async def receive_iphone(request: Request, member_id: str) -> Import:
    """Only the native receive sheet can submit a reviewed HealthKit snapshot."""
    from medika.importers import iphone

    require_shell(request)
    v = vault(request)
    v.get_member(member_id)
    v.check_access(member_id)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > iphone.MAX_BYTES:
            raise BadRequest("Send fewer readings at once.")
        payload.extend(chunk)
    records = await asyncio.to_thread(iphone.records, payload, member_id)
    return await asyncio.to_thread(v.import_iphone, member_id, records)


@router.post("", response_model=list[Import], status_code=202)
async def create_imports(
    request: Request,
    files: list[UploadFile] = File(..., alias="files[]"),
    member_id: str | None = Form(None),
    source: Source | None = Form(None),
) -> list[Import]:
    """Multipart field name is ``files[]`` (design §7), one part per file."""
    q = await _started(request)
    if member_id:
        vault(request).get_member(member_id)
        vault(request).check_access(member_id)
    if not files:
        raise BadRequest("Choose a file to add.")
    stage = _staging(request)
    out: list[Import] = []
    try:
        staged: list[tuple[Path, str]] = []
        for i, up in enumerate(files):
            name = _safe_filename(up.filename)
            dest = stage / f"{i}" / name
            dest.parent.mkdir(mode=0o700)
            size = 0
            with open(dest, "wb") as fh:
                while chunk := await up.read(UPLOAD_CHUNK):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise BadRequest("This file is too large to add.")
                    await asyncio.to_thread(fh.write, chunk)
            os.chmod(dest, 0o600)
            staged.append((dest, name))
        # Slices of one scan dropped together (a browser sends a folder's files one by one)
        # stay one study: gather the DICOM parts into one folder and add that.
        dicom = [(p, n) for p, n in staged if source in (None, "dicom") and _is_dicom(p)]
        if len(dicom) >= 2:
            group = stage / "imaging"
            group.mkdir(mode=0o700)
            for k, (p, n) in enumerate(dicom):
                p.rename(group / f"{k:05d}-{n}")
            staged = [(p, n) for p, n in staged if (p, n) not in dicom]
            staged.insert(0, (group, f"{len(dicom)} images"))
        # Files dragged out of an unzipped portal download (DOC0001.XML, DOC0002.XML, its PDF)
        # are one record, as the zip would be: gather them and add them as one folder.
        def _is_cda(p: Path) -> bool:
            from medika.importers.ccda import is_cda_head

            try:
                with open(p, "rb") as fh:
                    return p.is_file() and is_cda_head(fh.read(16384))
            except OSError:
                return False

        def _copy_name(n: str, cda_stems: set[str]) -> bool:
            # Epic's readable copy ("! My Health Summary.PDF", "1 of 1 - My Health Summary.PDF";
            # Duke's MyChart guide) or a PDF named like its XML (Oracle Health's pair). Any
            # other PDF dropped beside them (a VA Blue Button report) is read on its own.
            low = n.lower()
            return low.endswith(".pdf") and ("my health summary" in low or low.rsplit(".", 1)[0] in cda_stems)

        cdas_ = [(p, n) for p, n in staged if p.is_file() and _is_cda(p)]
        stems = {n.lower().rsplit(".", 1)[0] for _, n in cdas_}
        loose = cdas_ + [(p, n) for p, n in staged if p.is_file() and (p, n) not in cdas_ and _copy_name(n, stems)]
        if source is None and cdas_ and len(loose) >= 2:
            together = stage / "download"
            together.mkdir(mode=0o700)
            for p, n in loose:
                target = together / n
                if target.exists():
                    target = together / f"{p.parent.name}-{n}"
                p.rename(target)
            staged = [(p, n) for p, n in staged if (p, n) not in loose]
            staged.append((together, f"{len(loose)} files"))
        submit = getattr(q, "submit_path", None)
        batch = new_id()  # every file of one upload is one drop
        for dest, name in staged:
            if submit is not None:
                out.extend(await submit(dest, member_id=member_id, source=source, label=name, batch=batch))
            else:
                out.append(await q.submit(dest, member_id=member_id, source=source, label=name))
    finally:
        await asyncio.to_thread(shutil.rmtree, stage, True)
    return out


def _is_dicom(p: Path) -> bool:
    from medika.importers.dicom import _file_is_dicom

    return _file_is_dicom(p)


MAX_FILES_PER_ADD = 2_000
# Where a person's own files live: their home folder and external drives or discs. Never
# system locations, and never the app data in ~/Library (QA: "/etc" queued 278 files).
REFUSED = ("/etc", "/System", "/Library", "/private", "/usr", "/bin", "/sbin", "/var", "/dev",
           "/opt", "/cores", "/Applications", "/tmp")


def _allowed_roots() -> list[Path]:
    if sys.platform == "win32":
        # Home folder plus any other drive letter (D:\, E:\ …): that is where a Windows
        # user keeps documents, USB sticks and external disks.
        drives = [Path(f"{c}:\\") for c in "DEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{c}:\\").exists()]
        roots = [Path.home(), *drives]
        extra = os.environ.get("MEDIKA_IMPORT_ALLOW", "")
        roots += [Path(x) for x in extra.split(os.pathsep) if x]
        return [r.resolve() if r.exists() else r for r in roots]
    roots = [Path.home(), Path("/Volumes")]
    extra = os.environ.get("MEDIKA_IMPORT_ALLOW", "")  # tests only: extra allowed folders
    roots += [Path(x) for x in extra.split(os.pathsep) if x]
    return [r.resolve() if r.exists() else r for r in roots]


def _check_location(real: Path) -> None:
    home = Path.home().resolve()
    roots = _allowed_roots()
    extra = roots[2:]
    if any(_inside(real, r) for r in extra):
        return
    if real == home:
        raise BadRequest("That is your whole home folder. Choose the folder that holds your records.")
    cloud = [home / "Library" / "Mobile Documents", home / "Library" / "CloudStorage"]
    if any(_inside(real, c) for c in cloud):
        return  # iCloud Drive and File Provider folders (Dropbox, Google Drive, OneDrive)
    if _inside(real, home / "Library") or real.name == "Library" and real.parent == home:
        raise BadRequest("That folder holds your Mac's app data, not health records. Choose another one.")
    if not any(_inside(real, r) for r in roots[:2]) or any(
            _inside(real, Path(x).resolve()) for x in REFUSED if Path(x).exists()) and not _inside(real, home):
        raise BadRequest("MEDIKA only adds files from your own folders or an external drive or disc.")


def _more_files_than(root: Path, n: int) -> bool:
    count = 0
    for _dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        count += len(filenames)
        if count > n:
            return True
    return False


def _inside(p: Path, root: Path) -> bool:
    try:
        return p.is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


@router.post("/path", response_model=list[Import], status_code=202)
async def import_path(body: ImportPathRequest, request: Request) -> list[Import]:
    """Used by the native shell's open panel and drag-drop: a file or folder on this Mac.

    Only readable regular files and folders; never the vault (or the models folder) itself.
    Folders are walked without following symlinks.
    """
    q = await _started(request)
    if body.member_id:
        vault(request).check_access(body.member_id)
    raw = (body.path or "").strip()
    if not raw or "\x00" in raw:
        raise BadRequest("Choose a file or folder to add.")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise BadRequest("MEDIKA needs the full location of the file.")
    try:
        st = os.lstat(p)
    except OSError:
        raise BadRequest("That file or folder could not be found.") from None
    if stat.S_ISLNK(st.st_mode):
        p = p.resolve()
        try:
            st = os.stat(p)
        except OSError:
            raise BadRequest("That file or folder could not be found.") from None
    real = p.resolve()
    if stat.S_ISDIR(st.st_mode):
        # Only folders are limited to the person's own folders and drives: a single file
        # they chose or opened with MEDIKA (from Mail, Messages, or an app's temporary copy)
        # is added wherever it is, except from MEDIKA's own storage (below).
        _check_location(real)
    home = Path(services(request).home)
    for root in (home, config.models_dir(home)):
        if _inside(real, root):
            raise BadRequest("That is MEDIKA's own storage. Choose a file from somewhere else.")
        try:
            if root.resolve().is_relative_to(real):
                raise BadRequest("That folder holds MEDIKA's own storage. Choose a smaller folder.")
        except (OSError, ValueError):
            pass
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise BadRequest("MEDIKA can only add files and folders.")
    if not os.access(real, os.R_OK):
        raise BadRequest("MEDIKA is not allowed to open that. Check its permissions and try again.")
    if stat.S_ISDIR(st.st_mode) and await asyncio.to_thread(_more_files_than, real, MAX_FILES_PER_ADD):
        raise BadRequest(f"This folder has more than {MAX_FILES_PER_ADD:,} files. "
                         "Add smaller folders, one at a time.")
    submit = getattr(q, "submit_path", None)
    if submit is not None:
        return await submit(real, member_id=body.member_id, label=real.name)
    return [await q.submit(real, member_id=body.member_id, label=real.name)]


@router.get("", response_model=list[Import])
async def list_imports(request: Request, limit: int = 50) -> list[Import]:
    await _started(request)
    # A locked person's imports are left out (L5; vault visible_imports).
    return await asyncio.to_thread(vault(request).visible_imports, limit=max(1, min(limit, 500)))


# Declared before /{import_id} so "events" is never read as an id.
@router.get("/events", responses=SSE_RESPONSE)
async def import_events(request: Request):
    """SSE: one `import` event (Import) per change."""
    q = await _started(request)
    v = vault(request)

    async def gen() -> AsyncIterator[tuple[str, Import]]:
        with_snapshot = getattr(q, "events_with_snapshot", None)
        stream = (with_snapshot(lambda: v.visible_imports(limit=50)) if with_snapshot is not None
                  else q.events())
        async for row in stream:
            if v.import_visible(row):  # never stream a locked person's import (L5)
                yield ("import", row)

    return sse_response(gen())


def review_tag(v, imp: Import) -> str:
    """What a review page was showing: the import's state and the items waiting in it. A
    careful read that lands while the page is open changes it (QA pass 4, stale review)."""
    import hashlib

    from medika.contracts import RecordQuery

    ids: list[str] = []
    cursor = None
    while True:
        page = v.list_records(RecordQuery(import_id=imp.id, limit=500, cursor=cursor))
        ids += [f"{r.id}:{int(bool(getattr(r, 'held', False)))}" for r in page.items]
        cursor = page.next_cursor
        if not cursor:
            break
    raw = "|".join([imp.status, imp.needs or "", *sorted(ids)])
    return '"' + hashlib.sha1(raw.encode()).hexdigest()[:16] + '"'


@router.get("/{import_id}", response_model=Import)
async def get_import(import_id: str, request: Request, response: Response) -> Import:
    await _started(request)
    v = vault(request)
    imp = await asyncio.to_thread(v.get_import_checked, import_id)  # 423 if locked
    response.headers["ETag"] = await asyncio.to_thread(review_tag, v, imp)
    return imp


@router.post("/{import_id}/password", response_model=Import)
async def import_password(import_id: str, body: ImportPasswordRequest, request: Request) -> Import:
    """Open a password-protected file (Import.needs == "password") and carry on reading it.
    The password is kept in memory for that one read and never stored."""
    q = await _started(request)
    await asyncio.to_thread(vault(request).get_import_checked, import_id)
    return await q.provide_password(import_id, body.password)


@router.post("/{import_id}/review", response_model=Import)
async def review_import(import_id: str, body: ReviewRequest, request: Request) -> Import:
    """Answer what an import is waiting for: who it is for (``member_id`` when
    ``needs == "member"``), photo vs document (``treat_as``), or accept/reject the items
    MEDIKA read (``needs == "review"``)."""
    q = await _started(request)
    v = vault(request)
    imp = await asyncio.to_thread(v.get_import_checked, import_id)
    if body.member_id:
        v.check_access(body.member_id)
    want = request.headers.get("if-match")
    if want and want.strip() != await asyncio.to_thread(review_tag, v, imp):
        return _stale(imp, v)
    try:
        return await q.review(import_id, body)
    except Conflict as exc:
        return _stale(await asyncio.to_thread(v.get_import_checked, import_id), v, exc.message)


def _stale(imp: Import, v, message: str | None = None) -> JSONResponse:
    """409 with the import as it is now, so the page can show the new state."""
    body = error_body("conflict", message or "MEDIKA has finished reading this since the page opened. "
                      "Here is what it found now; please check again.")
    body["import"] = imp.model_dump(mode="json")
    return JSONResponse(body, status_code=409, headers={"ETag": review_tag(v, imp)})


@router.post("/{import_id}/cancel", response_model=Import)
async def cancel_import(import_id: str, request: Request) -> Import:
    q = await _started(request)
    await asyncio.to_thread(vault(request).get_import_checked, import_id)
    return await q.cancel(import_id)


@router.post("/{import_id}/retry", response_model=Import)
async def retry_import(import_id: str, request: Request) -> Import:
    q = await _started(request)
    await asyncio.to_thread(vault(request).get_import_checked, import_id)
    return await q.retry(import_id)
