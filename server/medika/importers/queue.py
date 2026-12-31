"""The import queue: background workers, progress events, resume, cancel, review.

Owner: importers. Built by ``medika.importers.build_import_queue`` (cheap: no loop, thread or
file work until ``start()``).

- Two lanes: ``heavy`` (Apple Health, imaging) and ``light`` (everything else), one job at a
  time in each, so a 3 GB Health export never holds up a lab PDF.
- A third worker runs the model step for documents in one batch after the lanes drain, so
  the clerk swaps in once (design §13 L3). Imports are already done and searchable before
  it; the batch only adds what the model reads. If no model is available yet the batch waits
  (the list survives restarts in ``meta``) and retries later.
- Every import row that is ``queued`` or ``reading`` when the app starts is picked up again;
  importers are idempotent, so a half-read file is simply read again.
- Failures are per import, in plain words. Nothing an importer raises stops the worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from medika.contracts import (
    Import, ImportCreate, ImportUpdate, ModelManager, PatientHint, RecordQuery, ReviewRequest, Source,
    Specialist, Vault, new_id, now_iso,
)
from medika.errors import BadRequest, Conflict, MEDIKAError, NotFound
from medika.events import EventHub
from medika.importers.base import (
    BaseImporter, Cancelled, JobContext, NeedsPassword, UnsafeAssignment, human_list, jsonable_error,
)
from medika.importers.common import contradicts, date_words, exact_match, names_agree, same_patient
from medika.importers.registry import BY_SOURCE, Unit, plan
from medika.importers.safety import unlock_zip, zip_is_locked

log = logging.getLogger(__name__)

PENDING_KEY = "importers.pending_model"
IDENTIFY_SECONDS = 60
READ_SECONDS = 180  # storing what was dropped (copying the originals into the vault)
RETRY_MODEL_SECONDS = 600
MODEL_LINGER_SECONDS = 60  # keep the model loaded while a drop's other files are still being read
HEAVY = {"apple_health", "dicom"}
WORDS = {
    "labs": ("lab result", "lab results"), "vitals": ("measurement", "measurements"),
    "medications": ("medicine", "medicines"), "conditions": ("condition", "conditions"),
    "allergies": ("allergy", "allergies"), "immunizations": ("vaccine", "vaccines"),
    "procedures": ("procedure", "procedures"), "visits": ("visit", "visits"),
    "documents": ("document", "documents"), "images": ("image", "images"),
    "notes": ("note", "notes"), "symptoms": ("symptom", "symptoms"),
}


def describe_counts(counts: dict[str, int]) -> str:
    parts = []
    for key, (one, many) in WORDS.items():
        n = counts.get(key, 0)
        if n:
            parts.append(f"{n:,} {one if n == 1 else many}")
    return ("Added " + human_list(parts) + ".") if parts else "Nothing new was found to add."


class ImportQueueImpl:
    def __init__(self, vault: Vault, models: ModelManager | None, specialists: list[Specialist] | None) -> None:
        self.vault = vault
        self.models = models
        self.specialists = list(specialists or [])
        self.hub: EventHub[Import] = EventHub()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lanes: dict[str, asyncio.Queue[str]] = {}
        self.tasks: list[asyncio.Task] = []
        self.running: dict[str, JobContext] = {}
        self.passwords: dict[str, str] = {}
        self.treat_as: dict[str, str] = {}
        self.batches: dict[str, str] = {}  # import id -> the drop it came from
        self.confirmed: set[str] = set()  # imports whose person was chosen after a caution
        self.drop_after: dict[str, list[str]] = {}  # records to remove once a re-read is saved
        self.model_wakeup: asyncio.Event | None = None
        self._start_lock: asyncio.Lock | None = None
        self._batch_lock: asyncio.Lock | None = None
        self._started = False
        self._closed = False

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if self._started or self._closed:
            return
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            if self._started:
                return
            self.loop = asyncio.get_running_loop()
            self.lanes = {"heavy": asyncio.Queue(), "light": asyncio.Queue()}
            self.model_wakeup = asyncio.Event()
            for lane in self.lanes:
                self.tasks.append(asyncio.create_task(self._lane(lane), name=f"imports-{lane}"))
            self.tasks.append(asyncio.create_task(self._model_worker(), name="imports-model"))
            self._started = True
            await self._resume()

    async def _resume(self) -> None:
        rows = await asyncio.to_thread(self.vault.list_imports, limit=1000, statuses=["queued", "reading"])
        pending = set(self._pending())
        for row in sorted(rows, key=lambda r: r.created_at):
            if row.status == "reading" and row.id in pending and row.progress >= 0.9:
                continue  # read by its lane already; only the careful read is waiting
            if row.status == "reading":
                row = await asyncio.to_thread(
                    self.vault.update_import, row.id,
                    ImportUpdate(status="queued", progress=0.0, message="Picking up where MEDIKA left off…"))
                self._publish(row)
            self._enqueue(row)
        await asyncio.to_thread(self._rescue_stranded)
        await asyncio.to_thread(self._settle_note_reviews)
        if self._pending():
            self.model_wakeup.set()  # type: ignore[union-attr]

    def _stranded(self, row: Import) -> bool:
        """A photo or scan whose careful read never happened (an older build failed it, or it
        was lost), with no review finished on it."""
        if row.source not in ("pdf", "image") or not row.file_id or row.id in self._pending():
            return False
        if not self._picture_waiting(row.id):
            return False
        return not any(getattr(r, "reviewed", False) for r in self._items(row.id) if r.kind not in ("document", "imaging"))

    def _settle_note_reviews(self) -> None:
        """On startup (design L13): a structured download held for review only because a
        note mentioned something becomes done. Proposals that are the document's own title
        (or have no sentence they were read from) go; the rest become suggestions with
        their sentence and no date (they had the download date, not the visit's)."""
        try:
            waiting = self.vault.list_imports(limit=500, statuses=["needs_review"])
        except MEDIKAError:
            return
        for row in waiting:
            if row.source != "ccda" or row.needs != "review":
                continue
            try:
                self._settle_one(row)
            except MEDIKAError:
                log.warning("could not settle note review of import %s", row.id, exc_info=True)

    def _settle_one(self, row: Import) -> None:
        from medika.contracts import RecordPatch
        from medika.importers.common import COUNT_KEYS
        from medika.importers.tagging import evidence, names_a_thing

        items = self._items(row.id)
        docs = [r for r in items if r.kind in ("document", "imaging")]

        def tagged(r) -> bool:
            d = r.detail or {}
            return (r.held and not r.reviewed and d.get("read_from") == "tagged in the text"
                    and not d.get("suggestion"))

        notes = [r for r in items if tagged(r)]
        others = [r for r in items if r.kind not in ("document", "imaging") and not r.reviewed and not tagged(r)
                  and (r.held or (r.confidence if r.confidence is not None else 1) < 1)
                  and not (r.detail or {}).get("suggestion")]
        if not notes or others:
            return  # nothing of this kind, or something else still needs the person
        titles = [row.label, *(r.title for r in docs)]
        counts = dict(row.counts or {})
        texts: dict[str, str] = {}
        for r in notes:
            key = COUNT_KEYS.get(r.kind, r.kind)
            if counts.get(key):
                counts[key] -= 1  # was counted as read; a suggestion never is
                if not counts[key]:
                    counts.pop(key)
            said = None
            mention = (r.detail or {}).get("mention") or r.title
            if not names_a_thing(r.title, titles) and r.file_id:
                if r.file_id not in texts:
                    texts[r.file_id] = self.vault.file_text(r.file_id) or ""
                text = texts[r.file_id]
                at = text.lower().find(str(mention).lower())
                if at >= 0:
                    said = evidence(text, at, at + len(str(mention)))
            if not said:
                self.vault.delete_record(r.id)
                continue
            self.vault.update_record(r.id, RecordPatch(
                occurred_at=None,
                detail={**(r.detail or {}), "suggestion": True, "evidence": said, "note_kind": "note"}))
        if docs:  # the originals were held with the review: release them
            self.vault.review_import(row.id, ReviewRequest(accept=[r.id for r in docs]))
        counts.pop("suggestions", None)
        left = self._suggestions_waiting(row.id)
        if left:
            counts["suggestions"] = left
        fixed = self.vault.update_import(row.id, ImportUpdate(
            status="done", needs=None, progress=1.0, counts=counts, message=describe_counts(counts)))
        self._publish(fixed)

    def _rescue_stranded(self) -> None:
        """On startup: put stranded reads back in the reading queue (QA pass 5)."""
        try:
            rows = self.vault.list_imports(limit=1000, statuses=["done", "needs_review"])
        except MEDIKAError:
            return
        installed = self._model_installed()
        for row in rows:
            if row.needs in ("member", "password") or not self._stranded(row):
                continue
            self._add_pending(row.id)
            if installed:
                self._publish(self.vault.update_import(row.id, ImportUpdate(
                    status="reading", needs=None, progress=0.9, finished_at=None,
                    message=self._wait_words(row.id))))

    async def aclose(self) -> None:
        self._closed = True
        from medika.importers import tables

        await asyncio.to_thread(tables.close)  # the page reader lives as long as the server
        for ctx in self.running.values():
            ctx.cancel_event.set()
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            with contextlib.suppress(BaseException):
                await t
        self.tasks.clear()
        self.hub.close()

    def events(self) -> AsyncIterator[Import]:
        return self.hub.subscribe()

    async def events_with_snapshot(self, snapshot) -> AsyncIterator[Import]:
        """Every Import change, starting with the current state of recent imports.

        The listener is registered first, then ``snapshot()`` rows are sent, then live
        changes. A screen that fetched the list and then subscribed (or reconnected) can no
        longer miss a change that happened in between (QA: rows stuck at "Checking who this
        is about…" after the server had already moved them to needs_review)."""
        sub = self.hub.subscribe()
        first = asyncio.ensure_future(anext(sub))
        await asyncio.sleep(0)  # runs the subscription up to its first wait: registered
        try:
            for row in await asyncio.to_thread(snapshot):
                yield row
            while True:
                try:
                    item = await first
                except StopAsyncIteration:
                    return
                yield item
                first = asyncio.ensure_future(anext(sub))
        finally:
            first.cancel()
            with contextlib.suppress(BaseException):
                await first
            with contextlib.suppress(Exception):
                await sub.aclose()

    def _publish(self, row: Import) -> None:
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self.hub.publish(row)
        else:
            self.loop.call_soon_threadsafe(self.hub.publish, row)

    def _enqueue(self, row: Import) -> None:
        lane = "heavy" if row.source in HEAVY else "light"
        self.lanes[lane].put_nowait(row.id)

    # ------------------------------------------------------------ submitting

    async def submit(self, path: Path, *, member_id: str | None = None, source: Source | None = None,
                     label: str | None = None) -> Import:
        rows = await self.submit_path(path, member_id=member_id, source=source, label=label)
        return rows[0]

    async def submit_path(self, path: Path, *, member_id: str | None = None, source: Source | None = None,
                          label: str | None = None, batch: str | None = None) -> list[Import]:
        """Store the original(s), create the import rows (queued) and return at once. Every
        row from one drop shares ``batch`` (one answer to "who is this for" covers them)."""
        await self.start()
        if member_id:
            await asyncio.to_thread(self.vault.get_member, member_id)  # NotFound if unknown
        batch = batch or new_id()
        try:
            rows = await asyncio.wait_for(
                asyncio.to_thread(self._create_rows, Path(path), member_id, source, label, batch),
                READ_SECONDS)
        except TimeoutError:
            # Reading the original never finished: almost always a cloud file still
            # downloading. The thread ends on its own; the person gets a plain answer now.
            raise BadRequest("MEDIKA could not read this in time. If it is in iCloud or another cloud "
                             "folder, open it once in Finder so it downloads, then add it again.") from None
        for row in rows:
            self.batches[row.id] = batch
            self._publish(row)
            if row.status == "queued":
                self._enqueue(row)
        return rows

    def _scratch(self) -> Path:
        base = Path(self.vault.home) / "run" / "imports"
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        return Path(tempfile.mkdtemp(prefix="job-", dir=base))

    def _materialize(self, file_id: str) -> tuple[Path, Path]:
        """A private plaintext copy of a stored original for one job, under
        ``MEDIKA_HOME/run/imports/`` (erase wipes it; the job deletes it when it ends).
        Returns (file, its folder)."""
        work = self._scratch()
        ref = self.vault.get_file(file_id)
        name = Path((ref.original_name or "file").replace("\\", "/")).name or "file"
        name = "".join(c for c in name if c not in "\x00/")[:180] or "file"
        dest = work / name
        reader = getattr(self.vault, "iter_file", None)
        if reader is None:  # a vault without streaming reads: copy its file
            shutil.copyfile(self.vault.file_path(file_id), dest)
        else:
            with open(dest, "wb") as out:
                for block in reader(file_id):
                    out.write(block)
        dest.chmod(0o600)
        return dest, work

    def _create_rows(self, path: Path, member_id: str | None, source: Source | None, label: str | None,
                     batch: str | None = None) -> list[Import]:
        work = self._scratch()
        try:
            try:
                units = plan(path, work, label=label or path.name, source=source)
            except MEDIKAError as exc:
                units = [Unit(path, None, label or path.name, exc.message)]
            rows = []
            for u in units:
                rows.append(self._create_one(u, member_id, batch))
            return rows
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _new_row(self, u: Unit, member_id: str | None, source: Source, file_id: str | None = None,
                 batch: str | None = None) -> Import:
        extra = {"origin": u.origin} if "origin" in ImportCreate.model_fields else {}
        if batch and "batch_id" in ImportCreate.model_fields:
            extra["batch_id"] = batch
        return self.vault.create_import(ImportCreate(member_id=member_id, source=source, label=u.label,
                                                     file_id=file_id, **extra))

    def _create_one(self, u: Unit, member_id: str | None, batch: str | None = None) -> Import:
        if u.source is None and getattr(u, "kept", False) and u.path.is_file() and u.path.stat().st_size:
            # Nothing reads it, but it is part of what the person dropped: keep the file, say
            # so plainly, and show it as a document (not a failure).
            fref = self.vault.add_file(u.path, original_name=u.label, kind="other")
            row = self._new_row(u, member_id, "manual", fref.id, batch=batch)
            if member_id:
                from medika.contracts import RecordIn

                with contextlib.suppress(MEDIKAError):
                    self.vault.upsert_record(RecordIn(
                        member_id=member_id, kind="document", title=u.label, source="manual",
                        import_id=row.id, file_id=fref.id, status="completed",
                        summary="Kept as a file. MEDIKA can't read what is in it.",
                        dedupe_key=f"file:{fref.id}:kept", confidence=1.0, reviewed=True))
            why = (u.problem or "").replace("MEDIKA does not know how to read this kind of file.", "").strip()
            return self.vault.update_import(row.id, ImportUpdate(
                status="done", progress=1.0, finished_at=now_iso(), counts={"documents": 1} if member_id else {},
                message=("Kept, but not read: MEDIKA can't read this kind of file yet." + (f" {why}" if why else ""))))
        if u.source is None:
            if u.problem is None and u.path.is_file() and u.path.stat().st_size == 0:
                u.problem = "This file is empty."
            row = self._new_row(u, member_id, "manual", batch=batch)
            return self.vault.update_import(row.id, ImportUpdate(
                status="failed", message=u.problem or "MEDIKA does not know how to read this kind of file.",
                finished_at=now_iso()))
        if u.locked:
            fref = self.vault.add_file(u.path, original_name=u.label, kind="other")
            row = self._new_row(u, member_id, u.source, fref.id, batch)
            return self.vault.update_import(row.id, ImportUpdate(
                status="needs_review", needs="password",
                message="This zip is password protected. Type its password to open it."))
        kind = {"apple_health": "apple_health", "fhir": "fhir", "ccda": "ccda", "pdf": "pdf",
                "image": "image", "dicom": "dicom", "text": "text"}.get(u.source, "other")
        fref = self.vault.add_file(u.path, original_name=u.label, kind=kind)  # type: ignore[arg-type]
        earlier = self._earlier_unread(fref.id) if u.source in ("pdf", "image") else None
        if earlier is not None:
            # The same file was added before and never produced anything: read that import
            # again rather than answer "already in MEDIKA" (QA pass 5).
            return self.vault.update_import(earlier.id, ImportUpdate(
                status="queued", progress=0.0, message=None, needs=None, finished_at=None, counts={},
                **({"member_id": member_id} if member_id else {})))
        if u.path.is_file() and u.path.stat().st_size == 0:
            row = self._new_row(u, member_id, "manual", batch=batch)
            return self.vault.update_import(row.id, ImportUpdate(
                status="failed", message="This file is empty.", finished_at=now_iso()))
        return self._new_row(u, member_id, u.source, fref.id, batch)

    def _earlier_unread(self, file_id: str) -> Import | None:
        try:
            rows = self.vault.visible_imports(limit=1000, statuses=["done", "needs_review", "failed"])
        except MEDIKAError:
            return None
        for row in rows:
            if row.file_id != file_id or row.id in self.running or row.needs == "password":
                continue
            items = self._items(row.id)
            if any(r.kind not in ("document", "imaging") for r in items):
                continue  # it produced something: the usual "already in MEDIKA"
            docs = [r for r in items if r.kind in ("document", "imaging")]
            if row.status == "failed" or not docs or any((r.detail or {}).get("reading") == "pending" for r in docs):
                self._unpend(row.id)
                return row
        return None

    # ------------------------------------------------------------ actions

    async def cancel(self, import_id: str) -> Import:
        row = await asyncio.to_thread(self.vault.get_import, import_id)
        ctx = self.running.get(import_id)
        if ctx is not None:
            ctx.cancel_event.set()
            return row  # the worker marks it when the importer stops
        if self._awaiting(row):
            self._unpend(import_id)
            await asyncio.to_thread(self._release_to_draft, import_id, "You stopped the careful read.")
            return await asyncio.to_thread(self.vault.get_import, import_id)
        if row.status in ("queued", "needs_review"):
            row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
                status="failed", message="You stopped this import.", needs=None, finished_at=now_iso()))
            self._publish(row)
        self._unpend(import_id)
        return row

    async def retry(self, import_id: str) -> Import:
        await self.start()
        row = await asyncio.to_thread(self.vault.get_import, import_id)
        if import_id in self.running or row.status in ("queued", "reading"):
            return row
        if not row.file_id:
            raise BadRequest("There is no file to read again. Please add it again.")
        row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
            status="queued", progress=0.0, message=None, needs=None, finished_at=None, counts={}))
        self._publish(row)
        self._enqueue(row)
        return row

    async def provide_password(self, import_id: str, password: str) -> Import:
        await self.start()
        row = await asyncio.to_thread(self.vault.get_import, import_id)
        if row.needs != "password":
            raise BadRequest("This import is not waiting for a password.")
        self.passwords[import_id] = password
        row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
            status="queued", needs=None, progress=0.0, message="Opening it with your password…"))
        self._publish(row)
        self._enqueue(row)
        return row

    async def review(self, import_id: str, body: ReviewRequest) -> Import:
        await self.start()
        row = await asyncio.to_thread(self.vault.get_import, import_id)
        if row.needs == "member":
            if not body.member_id:
                raise BadRequest("Choose who this is for first.")
            await asyncio.to_thread(self.vault.get_member, body.member_id)
            first = await self._assign(row, body.member_id)
            batch = self.batches.get(import_id) or getattr(row, "batch_id", None)
            if batch:  # one answer covers the rest of the drop that names the same person
                waiting = await asyncio.to_thread(self.vault.visible_imports, limit=500, statuses=["needs_review"])
                for other in waiting:
                    if (other.id != import_id and other.needs == "member"
                            and (self.batches.get(other.id) or getattr(other, "batch_id", None)) == batch
                            and same_patient(other.patient, row.patient)):
                        await self._assign(other, body.member_id)
            return first
        if body.treat_as and (row.status in ("queued", "reading") or import_id in self.running):
            raise Conflict("MEDIKA is still reading this. Here is how it stands now.")
        if (body.accept or body.reject) and row.status == "done" and not body.member_id and not body.treat_as:
            return await self._answer_suggestions(row, body)
        if body.accept or body.reject:
            # Only what is waiting now can be decided: a page opened before the careful read
            # landed (or after the review was finished) is refused, and nothing is applied.
            if row.status != "needs_review" or row.needs != "review":
                raise Conflict("This import is no longer waiting for your check. Here is how it stands now.")
            # Anything this import brought in may be decided (a portal download's records are
            # visible but unreviewed and the page lists them all); an id it no longer holds
            # means the page is stale.
            waiting = {r.id for r in await asyncio.to_thread(self._items, import_id)}
            if any(i not in waiting for i in [*body.accept, *body.reject]):
                raise Conflict("MEDIKA has read this again since the page opened. Here is what it found now; "
                               "please check again.")
        if body.member_id and body.member_id != row.member_id:
            # Moving the whole import to someone else moves every item it brought in, not
            # only the ones being accepted (QA 244).
            await asyncio.to_thread(self.vault.get_member, body.member_id)
            await asyncio.to_thread(self._move_records, import_id, body.member_id)
        if body.treat_as:
            items = await asyncio.to_thread(self._items, import_id)
            if any(r.kind == body.treat_as for r in items):
                # Already kept as that ("Keep just the picture"): keep only the original.
                return await self._keep_original(row, body, items)
            if row.source != "image":
                raise BadRequest("Only photos can be switched between a document and an image.")
            recs = await asyncio.to_thread(self.vault.list_records, RecordQuery(import_id=import_id, limit=500))
            # Removed only after the new reading is saved: deleting first would leave the
            # original with no record and the vault would let the file go.
            self.drop_after[import_id] = [r.id for r in recs.items]
            self._unpend(import_id)
            self.treat_as[import_id] = body.treat_as
            row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
                status="queued", needs=None, progress=0.0, counts={}, message=None, finished_at=None))
            self._publish(row)
            self._enqueue(row)
            return row
        before = await asyncio.to_thread(self._held_items, import_id)
        # An item MEDIKA flagged (a hand correction, a line only one reader saw, "may say to
        # stop") is kept only when the person ticked it on its own; "Keep all" leaves it
        # waiting. `checked` lists the items ticked one by one.
        reasons = await asyncio.to_thread(self._reasoned_items, import_id)
        checked = set(getattr(body, "checked", None) or [])
        skipped = [i for i in body.accept if i in reasons and i not in checked and i not in body.reject]
        if skipped:
            body = body.model_copy(update={"accept": [i for i in body.accept if i not in skipped]})
        left = len({i for i in body.reject if i in before})
        row = await asyncio.to_thread(self.vault.review_import, import_id, body)
        if body.accept and row.member_id:
            from medika.importers.base import settle_accepted

            kept = [i for i in body.accept if i not in body.reject]
            await asyncio.to_thread(settle_accepted, self.vault, row.member_id, import_id, kept)
        if left:
            await asyncio.to_thread(self._tally_left_out, import_id, left)
        row = await asyncio.to_thread(self._after_review, row, before, body, len(skipped))
        self._publish(row)
        return row

    # ------------------------------------------------------------ review wording

    def _suggestions(self, import_id: str) -> list:
        """Things a note mentioned, still waiting for a yes or no (design L13)."""
        out, cursor = [], None
        while True:
            page = self.vault.list_records(RecordQuery(import_id=import_id, held=True, limit=500, cursor=cursor))
            out += [r for r in page.items if not r.reviewed and (r.detail or {}).get("suggestion")]
            cursor = page.next_cursor
            if not cursor:
                return out

    def _suggestions_waiting(self, import_id: str) -> int:
        try:
            return len(self._suggestions(import_id))
        except MEDIKAError:
            return 0

    async def _answer_suggestions(self, row: Import, body: ReviewRequest) -> Import:
        """Yes or no to suggestions beside a finished import: it stays done, the rest wait."""
        waiting = {r.id for r in await asyncio.to_thread(self._suggestions, row.id)}
        if any(i not in waiting for i in [*body.accept, *body.reject]):
            raise Conflict("MEDIKA has read this again since the page opened. Here is what it found now; "
                           "please check again.")
        kept = [i for i in body.accept if i not in body.reject]
        await asyncio.to_thread(self.vault.review_import, row.id, ReviewRequest(
            accept=kept, reject=list(body.reject), checked=kept))
        if kept and row.member_id:
            from medika.importers.base import settle_accepted

            await asyncio.to_thread(settle_accepted, self.vault, row.member_id, row.id, kept)
        left = await asyncio.to_thread(self._suggestions_waiting, row.id)
        counts = {k: v for k, v in (row.counts or {}).items() if k != "suggestions"}
        if left:
            counts["suggestions"] = left
        row = await asyncio.to_thread(self.vault.update_import, row.id, ImportUpdate(counts=counts))
        self._publish(row)
        return row

    def _items(self, import_id: str) -> list:
        out, cursor = [], None
        while True:
            page = self.vault.list_records(RecordQuery(import_id=import_id, limit=500, cursor=cursor))
            out += page.items
            cursor = page.next_cursor
            if not cursor:
                return out

    async def _keep_original(self, row: Import, body: ReviewRequest, items: list) -> Import:
        """Keep only the file itself, as the document (or image) it already is; everything
        read from it is left out, and it is not read again."""
        from medika.contracts import RecordPatch

        read = [r.id for r in items if r.kind not in ("document", "imaging")]
        await asyncio.to_thread(self.vault.review_import, row.id, ReviewRequest(
            reject=read, member_id=body.member_id))
        if read:
            await asyncio.to_thread(self._tally_left_out, row.id, len(read))
        self._unpend(row.id)
        for r in items:
            if r.kind == body.treat_as:
                detail = dict(r.detail or {})
                if detail.get("reading") == "pending":
                    detail["reading"] = None  # never read again: the person chose the picture alone
                with contextlib.suppress(MEDIKAError):
                    await asyncio.to_thread(self.vault.update_record, r.id, RecordPatch(reviewed=True, detail=detail))
        what = ("picture" if row.source == "image" else "document") if body.treat_as == "document" else "image"
        n = len(read)
        msg = f"Kept the {what} itself." + (
            f" The {n:,} item{'s' if n != 1 else ''} MEDIKA read from it {'were' if n != 1 else 'was'} left out." if n else "")
        out = await asyncio.to_thread(self.vault.update_import, row.id, ImportUpdate(
            status="done", needs=None, progress=1.0, message=msg,
            counts={"documents" if body.treat_as == "document" else "images": 1}, finished_at=now_iso()))
        self._publish(out)
        return out

    def _tally_left_out(self, import_id: str, n: int) -> None:
        """What the person left out, kept on the document so a review in several steps can
        be described whole."""
        from medika.contracts import RecordPatch

        for r in self._items(import_id):
            if r.kind in ("document", "imaging"):
                detail = dict(r.detail or {})
                detail["left_out"] = int(detail.get("left_out") or 0) + n
                with contextlib.suppress(MEDIKAError):
                    self.vault.update_record(r.id, RecordPatch(detail=detail))
                return

    def _reasoned_items(self, import_id: str) -> dict[str, str]:
        """id -> why, for held items MEDIKA asks the person to look at one by one."""
        return {r.id: (r.detail or {}).get("review_reason") for r in self._items(import_id)
                if r.kind != "document" and getattr(r, "held", False) and (r.detail or {}).get("review_reason")}

    def _held_items(self, import_id: str) -> dict[str, str]:
        """id -> kind of the items still waiting (documents are not items)."""
        return {r.id: r.kind for r in self._items(import_id)
                if r.kind != "document" and getattr(r, "held", False)}

    def _waiting_message(self, import_id: str) -> str:
        from collections import Counter

        from medika.importers.common import COUNT_KEYS

        held = Counter(COUNT_KEYS.get(k, k) for k in self._held_items(import_id).values())
        if not held:
            return "Please check the items MEDIKA read from it."
        parts = []
        for key, (one, many) in WORDS.items():
            n = held.get(key, 0)
            if n:
                parts.append(f"{n:,} {'result' if key == 'labs' and n == 1 else 'results' if key == 'labs' else (one if n == 1 else many)}")
        return f"Read {human_list(parts)}. Waiting for you to check {'it' if sum(held.values()) == 1 else 'them'}."

    def _after_review(self, row: Import, before: dict[str, str], body: ReviewRequest, skipped: int = 0) -> Import:
        """After the person's review: show the document again, keep counts to what stayed,
        and say what was kept and left out."""
        from collections import Counter

        from medika.contracts import RecordPatch
        from medika.importers.common import COUNT_KEYS

        still = self._held_items(row.id)
        if still:
            if skipped or len(still) != len(before):
                n = len(still)
                saved = "Saved your choices. " if len(still) < len(before) else ""
                msg = (f"{saved}{n} item{'s' if n != 1 else ''} still need{'s' if n == 1 else ''} a closer look. "
                       f"Tick {'it' if n == 1 else 'each one'} to keep {'it' if n == 1 else 'them'}.")
                row = self.vault.update_import(row.id, ImportUpdate(message=msg))
            return row
        # Finished: describe the whole import (a review may have come in several steps),
        # show the original again, and never read it again (that would bring back what the
        # person left out).
        items = self._items(row.id)
        original = next((r for r in items if r.kind in ("document", "imaging")), None)
        left = int(((original.detail or {}) if original else {}).get("left_out") or 0)
        kept_recs = [r for r in items if r.kind not in ("document", "imaging")]
        kept = Counter(COUNT_KEYS.get(r.kind, r.kind) for r in kept_recs)
        self._unpend(row.id)
        if original is not None:
            detail = dict(original.detail or {})
            patch: dict[str, Any] = {"reviewed": True}
            if detail.get("reading") == "pending":
                detail["reading"] = None
                patch["detail"] = detail
            labs = [r for r in kept_recs if r.kind == "lab"]
            if left and labs:  # the summary says what was kept, not what was read
                from medika.importers import labtext

                patch["summary"] = labtext.summary_line(labtext.Parsed(header=labtext.Header()), labs)  # type: ignore[arg-type]
            elif left and not kept_recs:
                patch["summary"] = "Kept as a copy. Nothing read from it was added."
            with contextlib.suppress(MEDIKAError):
                self.vault.update_record(original.id, RecordPatch(**patch))
        thing = "picture" if row.source == "image" else "document"
        if not before and not left:
            msg = row.message
        elif not kept:
            msg = f"You left out all {left:,} item{'s' if left != 1 else ''} MEDIKA read. The {thing} is kept."
        else:
            msg = describe_counts(dict(kept)).replace("Added", "You kept", 1)
            if left:
                msg = msg.rstrip(".") + f" and left out {left:,}."
        counts = {**dict(kept), **({"documents" if original.kind == "document" else "images": 1} if original else {})}
        update = ImportUpdate(status="done", needs=None, message=msg, counts=counts)
        return self.vault.update_import(row.id, update)

    # ------------------------------------------------------------ workers

    async def _lane(self, lane: str) -> None:
        q = self.lanes[lane]
        while True:
            import_id = await q.get()
            try:
                await self._execute(import_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # never let one import stop the lane
                log.exception("import %s crashed the worker", import_id)
            finally:
                q.task_done()
                if all(qq.empty() for qq in self.lanes.values()) and self._pending():
                    self.model_wakeup.set()  # type: ignore[union-attr]

    def _ctx(self, row: Import, path: Path) -> JobContext:
        return JobContext(
            import_id=row.id, path=path, member_id=row.member_id, source=row.source,
            vault=self.vault, file_id=row.file_id,
            clerk=(lambda: self.models.ensure_loaded("clerk")) if self.models else None,  # type: ignore[misc]
            specialists=self.specialists, publish=self._publish, label=row.label,
            counts=dict(row.counts or {}), loop=self.loop,
        )

    async def _execute(self, import_id: str) -> None:
        try:
            row = await asyncio.to_thread(self.vault.get_import, import_id)
        except NotFound:
            return
        if row.status != "queued":
            return  # cancelled or already handled
        importer = BY_SOURCE.get(row.source)
        if importer is None or not row.file_id:
            await self._finish_failed(row, "MEDIKA does not know how to read this kind of file.")
            return
        try:
            path, work = await asyncio.to_thread(self._materialize, row.file_id)
        except MEDIKAError as exc:
            await self._finish_failed(row, exc.message)
            return
        try:
            await self._execute_in(row, importer, path, work)
        finally:
            await asyncio.to_thread(shutil.rmtree, work, True)  # no plaintext lingers

    async def _execute_in(self, row: Import, importer: BaseImporter, path: Path, work: Path) -> None:
        import_id = row.id
        ctx = self._ctx(row, path)
        ctx.counts = {}
        ctx.password = self.passwords.pop(import_id, None)
        ctx.treat_as = self.treat_as.pop(import_id, None)
        self.running[import_id] = ctx
        try:
            row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
                status="reading", progress=0.0, needs=None, message="Getting ready…"))
            self._publish(row)
            if await asyncio.to_thread(zip_is_locked, path):
                importer = await self._unlock(ctx, work)
                if importer is None:
                    return
                path = ctx.path
            hint = await self._identify(importer, ctx, path)
            if ctx.member_id is None:
                decided = await self._decide_member(ctx, hint)
                if decided is None:
                    return
                ctx.member_id = decided
                row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(member_id=decided))
            elif not self._is_confirmed(import_id) and await self._wrong_person(ctx, hint):
                return
            if not await asyncio.to_thread(self._reviewed_copy, ctx):
                await importer.run(ctx)
        except UnsafeAssignment as exc:
            row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
                status="failed", message=exc.message, discard_file=True, needs=None, finished_at=now_iso()))
            self._publish(row)
            return
        except NeedsPassword as exc:
            row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(
                status="needs_review", needs="password", message=exc.message, progress=0.0))
            self._publish(row)
            return
        except (Cancelled, asyncio.CancelledError) as exc:
            if self._closed and isinstance(exc, asyncio.CancelledError):
                raise  # app is shutting down: the row stays "reading" and resumes next launch
            await self._finish_failed(row, "You stopped this import.")
            return
        except MEDIKAError as exc:
            await self._finish_failed(row, exc.message)
            return
        except ImportError:
            log.exception("import %s: a reader library is missing", import_id)
            await self._finish_failed(row, "Part of MEDIKA that reads this kind of file is missing. "
                                           "Running the installer again will add it.")
            return
        except Exception as exc:
            log.exception("import %s failed", import_id)
            await self._finish_failed(row, jsonable_error(exc))
            return
        finally:
            self.running.pop(import_id, None)
        await self._finish_ok(ctx)

    def _reviewed_copy(self, ctx: JobContext) -> bool:
        """Do not propose results a person already left out of this exact file.

        Only reuse a completed review in the same profile. A new file, a
        pending review, or an explicit request to reinterpret a scan still
        goes through the reader.
        """
        if (not ctx.member_id or not ctx.file_id or ctx.treat_as
                or ctx.source not in {"pdf", "image", "text"}):
            return False
        by_file = getattr(self.vault, "records_for_file", None)
        if not by_file:
            return False
        items = by_file(ctx.file_id, member_id=ctx.member_id)
        original = next((r for r in items if r.kind in ("document", "imaging")
                         and r.source == ctx.source and r.reviewed and not r.held
                         and (r.detail or {}).get("left_out")), None)
        if not original:
            return False
        from medika.importers.common import COUNT_KEYS

        ctx.title = original.title
        ctx.note = "This copy was already reviewed. Your choices are unchanged."
        for r in items:
            if not r.held:
                key = COUNT_KEYS.get(r.kind, r.kind)
                ctx.already[key] = ctx.already.get(key, 0) + 1
                ctx.matched.append(r.id)
        return True

    async def _unlock(self, ctx: JobContext, work: Path) -> BaseImporter | None:
        """Open a password-protected zip with the password the person typed (kept in memory
        for this run only). A zip that is one thing is read in place; a mixed one becomes one
        import per file. Raises NeedsPassword when there is no password or it is wrong."""
        if not ctx.password:
            raise NeedsPassword("This zip is password protected. Type its password to open it.")
        ctx.progress(0.05, "Opening it with your password…", force=True)
        plain = await asyncio.to_thread(unlock_zip, ctx.path, ctx.password, work / "opened.zip")
        (work / "units").mkdir(mode=0o700, exist_ok=True)
        units = await asyncio.to_thread(
            lambda: plan(plain, work / "units", label=ctx.label or "the zip"))
        if len(units) == 1 and units[0].path == plain and units[0].source:
            ctx.path = plain
            return BY_SOURCE[units[0].source]
        rows = await asyncio.to_thread(lambda: [self._create_one(u, ctx.member_id) for u in units])
        for r in rows:
            self._publish(r)
            if r.status == "queued":
                self._enqueue(r)
        row = await asyncio.to_thread(self.vault.update_import, ctx.import_id, ImportUpdate(
            status="done", progress=1.0, needs=None, finished_at=now_iso(),
            message=f"Opened. Its {len(rows)} file{'s are' if len(rows) != 1 else ' is'} listed separately."))
        self._publish(row)
        return None

    async def _identify(self, importer: BaseImporter, ctx: JobContext, path: Path) -> PatientHint | None:
        """Who the file names, read before anything is written. Bounded in time: a reader
        that stalls (a busy system photo decoder) makes MEDIKA ask instead of waiting."""
        row = await asyncio.to_thread(self.vault.update_import, ctx.import_id, ImportUpdate(
            message="Checking who this is about…"))
        self._publish(row)
        import inspect

        call = importer.identify
        if "cancel" in inspect.signature(call).parameters:
            def call(p: Path, _f=importer.identify):  # noqa: E306
                return _f(p, cancel=ctx.cancel_event)
        try:
            hint = await asyncio.wait_for(asyncio.to_thread(call, path), IDENTIFY_SECONDS)
        except UnsafeAssignment:
            raise
        except Exception:  # includes the timeout; the thread finishes on its own
            hint = None
        ctx.check()  # Stop pressed while checking: stop now
        return hint

    async def _wrong_person(self, ctx: JobContext, hint: PatientHint | None) -> bool:
        """The person picked someone, but the file names someone else: ask before writing
        anything (QA: a file naming a stranger must never land silently)."""
        if hint is None:
            return False
        try:
            member = await asyncio.to_thread(self.vault.get_member, ctx.member_id)
        except MEDIKAError:
            return False
        if not contradicts(member, hint):
            return False
        suggestion = await asyncio.to_thread(self._suggest, hint)
        born = f"born {date_words(hint.birth_date)}" if hint.birth_date else None
        who = (f"{hint.name} ({born})" if hint.name and born else hint.name
               or (f"someone {born}" if born else "someone else"))
        row = await asyncio.to_thread(self.vault.update_import, ctx.import_id, ImportUpdate(
            status="needs_review", needs="member", patient=hint,
            suggested_member_id=suggestion.id if suggestion else None, progress=0.0,
            message=f"This file names {who}, not {member.name}. Who is it for?"))
        self._publish(row)
        return True

    def _suggest(self, hint: PatientHint | None):
        """The family member a file names: the vault's match, else anyone whose birth date and
        name agree ("Jane Doe" on the file, "Jane Q Doe" in the family)."""
        if hint is None:
            return None
        m = self.vault.match_member(hint.name, hint.birth_date)
        if m is not None:
            return m
        for member in self.vault.list_members():
            if exact_match(member, hint):
                return member
        return None

    async def _decide_member(self, ctx: JobContext, hint: PatientHint | None) -> str | None:
        """Who the file is for, when the person did not say. Returns None after parking the
        import to ask (never creates anyone). A file whose name and birth date both match one
        person exactly goes straight to them."""
        members = await asyncio.to_thread(self.vault.list_members)
        suggestion = None
        if hint is not None:
            suggestion = await asyncio.to_thread(self._suggest, hint)
            if suggestion is not None and exact_match(suggestion, hint):
                return suggestion.id
        if len(members) == 1:
            only = members[0]
            if hint is None or not contradicts(only, hint):
                return only.id
        # Always say why MEDIKA is asking (QA pass 5: a parent could not tell why).
        born = f" (born {date_words(hint.birth_date)})" if hint is not None and hint.birth_date else ""
        if hint is not None and hint.name and suggestion is None:
            msg = f"This page names {hint.name}{born}, and nobody in your family matches. Who is it for?"
        elif hint is not None and hint.name:
            msg = f"This page names {hint.name}{born}. Is it {suggestion.name}'s?"  # type: ignore[union-attr]
        elif suggestion is not None:
            msg = f"This page gives a birth date{born}. Is it {suggestion.name}'s?"
        elif hint is not None and hint.birth_date:
            msg = f"This page gives only a birth date{born}, and nobody in your family matches. Who is it for?"
        elif not members:
            msg = "This page has no name on it. Add the person to your family first, then choose them."
        else:
            msg = "This page has no name on it. Who is it for?"
        row = await asyncio.to_thread(self.vault.update_import, ctx.import_id, ImportUpdate(
            status="needs_review", needs="member", patient=hint,
            suggested_member_id=suggestion.id if suggestion else None, message=msg, progress=0.0))
        self._publish(row)
        return None

    async def _assign(self, row: Import, member_id: str) -> Import:
        self.confirmed.add(row.id)
        # Stored with the hint, so it lasts through the careful read and a restart
        # (Import.member_confirmed).
        hint = (row.patient.model_copy(update={"confirmed": True}) if row.patient is not None
                else PatientHint(confirmed=True))
        row = await asyncio.to_thread(self.vault.update_import, row.id, ImportUpdate(
            status="queued", member_id=member_id, needs=None, progress=0.0,
            message=None, suggested_member_id=None, patient=hint))
        self._publish(row)
        self._enqueue(row)
        return row

    def _move_records(self, import_id: str, member_id: str) -> None:
        from medika.contracts import RecordPatch

        cursor = None
        ids: list[str] = []
        while True:
            page = self.vault.list_records(RecordQuery(import_id=import_id, limit=500, cursor=cursor))
            ids += [r.id for r in page.items if r.member_id != member_id]
            cursor = page.next_cursor
            if not cursor:
                break
        for rid in ids:
            try:
                self.vault.update_record(rid, RecordPatch(member_id=member_id))
            except MEDIKAError:  # that person already has the same fact: keep theirs
                with contextlib.suppress(MEDIKAError):
                    self.vault.delete_record(rid)
        self.vault.update_import(import_id, ImportUpdate(member_id=member_id))

    async def _finish_failed(self, row: Import, message: str) -> None:
        row = await asyncio.to_thread(self.vault.update_import, row.id, ImportUpdate(
            status="failed", message=message, needs=None, finished_at=now_iso()))
        self._publish(row)

    # ------------------------------------------------------------ waiting for the careful read

    def _model_installed(self) -> bool:
        """A main helper is installed (loaded or not): a picture waits for its careful read
        instead of offering the first glance for review (QA pass 4)."""
        m = self.models
        if m is None:
            return False
        model_for = getattr(m, "model_for", None)
        if callable(model_for):
            try:
                return bool(model_for("clerk"))
            except Exception:
                return False
        return bool(getattr(m, "available", True))  # test managers

    def _picture_waiting(self, import_id: str) -> bool:
        for r in self._items(import_id):
            if r.kind == "document":
                d = r.detail or {}
                return bool(d.get("picture")) and d.get("reading") == "pending"
        return False

    def _awaiting(self, row: Import) -> bool:
        """Finished by its lane, waiting only for the careful read."""
        return row.status == "reading" and row.id not in self.running and row.id in self._pending()

    def _wait_words(self, import_id: str) -> str:
        pending = self._pending()
        ahead = pending.index(import_id) if import_id in pending else len(pending)
        if ahead == 0:
            return "Reading the picture carefully… about half a minute."
        return (f"Reading the picture carefully… {ahead} ahead of it, "
                f"about {max(1, round((ahead + 1) * 0.6))} minute{'s' if round((ahead + 1) * 0.6) > 1 else ''}.")

    def _refresh_waits(self) -> None:
        """The queue moved: every picture still waiting says its new place ("1 ahead of it"
        must not stay after the one ahead has finished)."""
        for import_id in list(self._pending()):
            try:
                row = self.vault.get_import(import_id)
            except MEDIKAError:
                continue
            if not self._awaiting(row):
                continue
            words = self._wait_words(import_id)
            if row.message != words:
                self._publish(self.vault.update_import(import_id, ImportUpdate(message=words)))

    def _release_to_draft(self, import_id: str, why: str) -> None:
        """The careful read cannot happen now: offer the first glance, every line flagged."""
        try:
            row = self.vault.get_import(import_id)
        except MEDIKAError:
            return
        if row.status != "reading" or import_id in self.running:
            return
        held = self._held_items(import_id)
        if held:
            update = ImportUpdate(status="needs_review", needs="review", progress=1.0,
                                  message=f"{why} Check every line it found at first glance.")
        else:
            # Nothing to offer: say so plainly; the file is kept and "Try again" reads it again.
            update = ImportUpdate(status="failed", needs=None, progress=1.0, finished_at=now_iso(),
                                  message=f"{why} Nothing was added from it. You can try again.")
        self._publish(self.vault.update_import(import_id, update))

    def _word_proposals(self, import_id: str) -> None:
        """A read that would change a record the person has is held as a proposal (vault);
        say plainly what it would change: "MEDIKA already has Metformin as on hold, 500 mg.
        This page says 1000 mg twice daily, being taken. Update it?" """
        from medika.contracts import RecordPatch

        def words(r) -> str:
            d = r.detail or {}
            state = ("on hold" if d.get("on_hold") else {"active": "being taken" if r.kind == "medication" else "current",
                                                          "stopped": "stopped", "resolved": "in the past"}.get(r.status or "", ""))
            if r.kind in ("lab", "vital"):
                what = f"{r.value_num:g}" if r.value_num is not None else (r.value_text or "")
                return " ".join(x for x in (what, r.unit or "") if x)
            amount = ", ".join(x for x in (d.get("dose"), d.get("frequency")) if x) or (r.summary or "")
            return ", ".join(x for x in (state, amount) if x) or "it is"

        for r in self._items(import_id):
            d = dict(r.detail or {})
            target = d.get("updates")
            if not target or "Update it?" in (d.get("review_reason") or ""):
                continue
            try:
                old = self.vault.get_record(target)
            except MEDIKAError:
                continue
            said = f"MEDIKA already has {old.title} as {words(old)}. This page says {words(r)}. Update it?"
            rest = d.get("review_reason") or ""
            if rest == "This would change a record you already have.":
                rest = ""
            d["review_reason"] = f"{said} {rest}".strip()
            with contextlib.suppress(MEDIKAError):
                self.vault.update_record(r.id, RecordPatch(detail=d))

    def _is_confirmed(self, import_id: str) -> bool:
        if import_id in self.confirmed:
            return True
        try:
            p = self.vault.get_import(import_id).patient
        except MEDIKAError:
            return False
        if p is not None and p.confirmed:
            self.confirmed.add(import_id)
            return True
        return False

    def _keep_confirmed(self, import_id: str, hint: PatientHint | None) -> PatientHint | None:
        """A re-read hint never undoes the person's answer."""
        if not self._is_confirmed(import_id):
            return hint
        return (hint.model_copy(update={"confirmed": True}) if hint is not None
                else PatientHint(confirmed=True))

    def _before_this_drop(self, ctx: JobContext) -> tuple[dict[str, int], int]:
        """Matched records split into (per kind, there before this drop) and (how many were
        repeated within this import or another import of the same drop)."""
        from medika.importers.common import COUNT_KEYS

        try:
            batch = self.batches.get(ctx.import_id) or self.vault.get_import(ctx.import_id).batch_id
        except MEDIKAError:
            batch = None
        same_drop: dict[str, bool] = {ctx.import_id: True}
        before: dict[str, int] = {}
        repeated = 0
        for rid in dict.fromkeys([*ctx.matched, *ctx.matched_held]):
            try:
                rec = self.vault.get_record(rid)
            except MEDIKAError:
                continue
            imp = rec.import_id
            if imp not in same_drop:
                try:
                    same_drop[imp] = bool(batch) and (self.batches.get(imp) or self.vault.get_import(imp).batch_id) == batch
                except MEDIKAError:
                    same_drop[imp] = False
            if imp and same_drop[imp]:
                repeated += 1
                continue
            key = COUNT_KEYS.get(rec.kind, rec.kind)
            before[key] = before.get(key, 0) + 1
        return before, repeated

    def _matched_elsewhere(self, ctx: JobContext) -> bool:
        for rid in dict.fromkeys([*ctx.matched, *ctx.matched_held]):
            try:
                if self.vault.get_record(rid).import_id != ctx.import_id:
                    return True
            except MEDIKAError:
                continue
        return False

    def _already_sentence(self, ctx: JobContext) -> str | None:
        """ "These 22 lab results were already in MEDIKA from the report you added on
        November 2." when what the file holds was already there."""
        had = {k: v for k, v in ctx.already.items() if v and k not in ("documents", "images")}
        n = sum(had.values())
        if not n:
            return None
        what = describe_counts(had).removeprefix("Added ").rstrip(".")
        source = None
        try:
            batch = self.batches.get(ctx.import_id) or self.vault.get_import(ctx.import_id).batch_id
        except MEDIKAError:
            batch = None
        for rid in dict.fromkeys([*ctx.matched, *ctx.matched_held]):
            try:
                rec = self.vault.get_record(rid)
                if rec.import_id and rec.import_id != ctx.import_id:
                    other = self.vault.get_import(rec.import_id)
                    if batch and (self.batches.get(other.id) or other.batch_id) == batch:
                        continue  # the same download: not where it was "already"
                    source = other
                    break
            except MEDIKAError:
                continue
        where = ""
        if source is not None:
            noun = {"pdf": "report", "image": "photo", "text": "file", "fhir": "health records",
                    "ccda": "health summary", "apple_health": "Apple Health export", "dicom": "scan"}.get(
                source.source, "file")
            when = date_words((source.created_at or "")[:10]) if source.created_at else None
            where = f" from the {noun} you added" + (f" on {when}" if when else "")
        return f"{'This' if n == 1 else 'These'} {what} {'was' if n == 1 else 'were'} already in MEDIKA{where}."

    def _with_already(self, ctx: JobContext, msg: str, waiting: bool) -> str:
        sentence = self._already_sentence(ctx)
        if not sentence:
            return msg
        new = {k: v for k, v in ctx.counts.items() if v and k not in ("documents", "images")}
        held = self._held_items(ctx.import_id) if waiting else {}
        if not new and not held:
            thing = "picture" if ctx.source == "image" else "document"
            return f"{sentence} Nothing new to add." + (f" Keep the {thing} as a copy?" if waiting else "")
        return f"{msg} {sentence}" if waiting else msg

    async def _finish_ok(self, ctx: JobContext) -> None:
        for rid in self.drop_after.pop(ctx.import_id, []):
            with contextlib.suppress(MEDIKAError):
                await asyncio.to_thread(self.vault.delete_record, rid)
        msg = describe_counts(ctx.counts)
        repeated = 0
        if ctx.already and (ctx.matched or ctx.matched_held):
            # "Already in MEDIKA" means there before this file was dropped. Records repeated
            # between the documents of one download (or this import's own, re-read) are not
            # news and are not counted as such (owner: a portal zip of 37 copies of a summary).
            before, repeated = await asyncio.to_thread(self._before_this_drop, ctx)
            ctx.already.clear()
            ctx.already.update(before)
        had = sum(ctx.already.values())
        if not ctx.counts and had:
            msg = "Everything in this file was already in MEDIKA, so nothing new was added."
        elif not {k: v for k, v in ctx.counts.items() if k != "documents"} and not had and repeated:
            msg = "Everything in it was also in another part of the same download, so nothing new was added."
        elif had:
            msg = msg.rstrip(".") + f". {had:,} {'was' if had == 1 else 'were'} already in MEDIKA."
        if ctx.note:
            msg = f"{msg} {ctx.note}"
        if ctx.treat_as:
            msg = ("Kept as a document." if ctx.treat_as == "document" else "Kept as a picture.") + (
                " " + describe_counts(ctx.counts).replace("Added", "It has", 1) if ctx.counts else "")
        if ctx.patient is not None and ctx.patient.name and ctx.member_id:
            try:
                member = await asyncio.to_thread(self.vault.get_member, ctx.member_id)
                if not names_agree(member.name, ctx.patient.name):
                    if self._is_confirmed(ctx.import_id):
                        msg += f" This page names {ctx.patient.name}."  # the person said whose; a quiet reminder
                    else:
                        msg += (f" This file names {ctx.patient.name}. If that is not {member.name}, "
                                "you can move these records to the right person.")
            except MEDIKAError:
                pass
        suggestion = None
        if ctx.patient is not None and ctx.member_id:
            try:
                m = await asyncio.to_thread(self.vault.match_member, ctx.patient.name, ctx.patient.birth_date)
                suggestion = m.id if m and m.id != ctx.member_id else None
            except Exception:
                suggestion = None
        update = ImportUpdate(
            status="needs_review" if ctx.review else "done", needs="review" if ctx.review else None,
            progress=1.0, message=msg, counts=dict(ctx.counts),
            patient=self._keep_confirmed(ctx.import_id, ctx.patient),
            suggested_member_id=suggestion, finished_at=now_iso(),
        )
        if ctx.review:
            update.message = await asyncio.to_thread(self._waiting_message, ctx.import_id)
            update.message = await asyncio.to_thread(self._with_already, ctx, update.message, True)
        elif ctx.already and not ctx.treat_as:
            sentence = await asyncio.to_thread(self._already_sentence, ctx)
            new = {k: v for k, v in ctx.counts.items() if v and k not in ("documents", "images")}
            if sentence and not new:
                update.message = f"{sentence} Nothing new to add."
        await asyncio.to_thread(self._word_proposals, ctx.import_id)
        gate = (ctx.wants_model and await asyncio.to_thread(self._model_installed)
                and await asyncio.to_thread(self._picture_waiting, ctx.import_id))
        if gate:
            from medika.importers import tables

            tables.warm()  # the page reader gets ready while this waits for the careful read
            # Not reviewable until the careful read lands: the first glance is shown greyed.
            await asyncio.to_thread(self._add_pending, ctx.import_id)
            update.status, update.needs, update.progress = "reading", None, 0.9
            update.message = await asyncio.to_thread(self._wait_words, ctx.import_id)
            update.finished_at = None
        waiting = await asyncio.to_thread(self._suggestions_waiting, ctx.import_id)
        if waiting:  # L13: offered beside the finished import, never part of what was added
            update.counts = {**(update.counts or {}), "suggestions": waiting}
        if "already_had" in ImportUpdate.model_fields:
            update.already_had = dict(ctx.already)  # type: ignore[attr-defined]
        if "matched_ids" in ImportUpdate.model_fields:  # what a move takes along (vault)
            update.matched_ids = list(dict.fromkeys(ctx.matched))  # type: ignore[attr-defined]
        if ctx.title and "label" in ImportUpdate.model_fields:
            update.label = ctx.title[:120]  # type: ignore[attr-defined]
        row = await asyncio.to_thread(self.vault.update_import, ctx.import_id, update)
        self._publish(row)
        if ctx.wants_model:
            self._add_pending(ctx.import_id)

    # ------------------------------------------------------------ the model batch

    def _pending(self) -> list[str]:
        try:
            raw = self.vault.get_meta(PENDING_KEY)
        except Exception:
            return []
        try:
            items = json.loads(raw) if raw else []
        except ValueError:
            items = []
        return [i for i in items if isinstance(i, str)]

    def _save_pending(self, items: list[str]) -> None:
        self.vault.set_meta(PENDING_KEY, json.dumps(items) if items else None)

    def _add_pending(self, import_id: str) -> None:
        items = self._pending()
        if import_id not in items:
            items.append(import_id)
            self._save_pending(items)
        if self.model_wakeup is not None and all(q.empty() for q in self.lanes.values()):
            self.model_wakeup.set()

    def _unpend(self, import_id: str) -> None:
        items = self._pending()
        if import_id in items:
            items.remove(import_id)
            self._save_pending(items)

    async def _model_worker(self) -> None:
        assert self.model_wakeup is not None
        while True:
            try:
                await asyncio.wait_for(self.model_wakeup.wait(), timeout=RETRY_MODEL_SECONDS)
            except TimeoutError:
                pass
            self.model_wakeup.clear()
            if not self._pending():
                continue
            await asyncio.sleep(1.0)  # let a burst of drops finish so they batch together
            if any(not q.empty() for q in self.lanes.values()) or self.running:
                continue  # the lane that empties last wakes us again
            try:
                await self.run_model_batch()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("model batch failed")

    async def _more_coming(self, linger: float | None = None) -> bool:
        """A lane is still reading something: wait for it (up to ``linger`` seconds) so its
        picture is read with the model already loaded. False when nothing is on its way."""
        def busy() -> bool:
            return bool(self.running) or any(not q.empty() for q in self.lanes.values())

        if not busy():
            return False
        loop = asyncio.get_running_loop()
        end = loop.time() + (MODEL_LINGER_SECONDS if linger is None else linger)
        while busy() and loop.time() < end:
            await asyncio.sleep(0.2)
        return not busy()

    async def run_model_batch(self) -> int:
        """Read every waiting document with the clerk (loaded once). Returns how many were read.
        One batch at a time: a second caller waits, then finds nothing left to read."""
        if self._batch_lock is None:
            self._batch_lock = asyncio.Lock()
        async with self._batch_lock:
            return await self._run_model_batch()

    async def _run_model_batch(self) -> int:
        pending = await asyncio.to_thread(self._pending)
        if not pending or self.models is None:
            return 0
        try:
            client = await self.models.ensure_loaded("clerk")
        except MEDIKAError:
            # No model now: nothing waits for it with no end; the first glance is offered,
            # flagged, and the careful read still happens later.
            for import_id in pending:
                await asyncio.to_thread(self._release_to_draft, import_id,
                                        "MEDIKA could not read the picture carefully just now.")
            return 0
        done = 0
        try:
            tried: set[str] = set()
            while True:
                batch = [i for i in await asyncio.to_thread(self._pending) if i not in tried]
                if not batch:
                    # More pictures may be on their way (a drop still being read by its lane):
                    # wait a little with the model loaded rather than unloading and reloading.
                    if await self._more_coming():
                        continue
                    break
                for import_id in batch:
                    tried.add(import_id)
                    try:
                        row = await asyncio.to_thread(self.vault.get_import, import_id)
                    except NotFound:
                        self._unpend(import_id)
                        continue
                    awaiting = self._awaiting(row)
                    if row.needs in ("member", "password") or not row.file_id or (
                            row.status in ("queued", "reading") and not awaiting):
                        continue
                    if row.status == "failed":
                        self._unpend(import_id)
                        continue
                    importer = BY_SOURCE.get(row.source)
                    if importer is None:
                        self._unpend(import_id)
                        continue
                    ctx = self._ctx(row, Path(row.label or "document"))  # reads the stored text only
                    read = False
                    try:
                        read = await importer.read_with_model(ctx, client)
                    except MEDIKAError as exc:
                        if exc.code == "model_unavailable":
                            for other in list(batch):
                                await asyncio.to_thread(self._release_to_draft, other,
                                                        "MEDIKA could not read the picture carefully just now.")
                            return done
                        log.exception("model read of %s failed: %s", import_id, exc.message)
                    except Exception:
                        log.exception("model read of %s failed", import_id)
                    self._unpend(import_id)
                    await asyncio.to_thread(self._refresh_waits)
                    if read is False:
                        if awaiting:
                            await asyncio.to_thread(self._release_to_draft, import_id,
                                                    "MEDIKA could not read the picture carefully.")
                        continue  # nothing was read (already read by an earlier batch): leave the row
                    done += 1
                    added = {k: v - (row.counts or {}).get(k, 0) for k, v in ctx.counts.items()}
                    update: dict[str, Any] = {"counts": dict(ctx.counts)}
                    if any(v > 0 for v in added.values()):
                        update["message"] = describe_counts(ctx.counts)
                    if ctx.review:
                        waiting = await asyncio.to_thread(self._waiting_message, import_id)
                        update.update(status="needs_review", needs="review", progress=1.0,
                                      message=await asyncio.to_thread(self._with_already, ctx, waiting, True))
                    elif awaiting:
                        update.update(status="done", needs=None, progress=1.0, finished_at=now_iso(),
                                      message=await asyncio.to_thread(self._with_already, ctx,
                                                                      describe_counts(ctx.counts), False))
                    await asyncio.to_thread(self._word_proposals, import_id)
                    if ctx.patient_read and row.member_id:
                        # One caution for the whole import, never one per line; after the person
                        # has said whose it is, one quiet reminder.
                        with contextlib.suppress(MEDIKAError):
                            member = await asyncio.to_thread(self.vault.get_member, row.member_id)
                            if not names_agree(member.name, ctx.patient_read):
                                msg = update.get("message") or row.message or ""
                                if f"This page names {ctx.patient_read}" not in msg:
                                    update["message"] = (f"{msg} This page names {ctx.patient_read}." + (
                                        "" if self._is_confirmed(import_id) else
                                        f" If that is not {member.name}, you can move it to the right person.")).strip()
                    kept = [r for r in await asyncio.to_thread(self._items, import_id)
                            if r.kind not in ("document", "imaging") and getattr(r, "reviewed", False)]
                    if kept and ctx.review:  # a review already done on the first glance stays as it was
                        update["message"] = (update.get("message") or "") + (
                            f" MEDIKA has now read the picture carefully; the {len(kept):,} item"
                            f"{'s' if len(kept) != 1 else ''} you already kept {'are' if len(kept) != 1 else 'is'} unchanged.")
                    row = await asyncio.to_thread(self.vault.update_import, import_id, ImportUpdate(**update))
                    self._publish(row)
        finally:
            # Unload the clerk right after the batch (L3), but never the doctor: when no clerk
            # is installed, "clerk" is the doctor and unloading it would evict the main model.
            model_for = getattr(self.models, "model_for", None)
            same = False
            with contextlib.suppress(Exception):
                same = model_for is not None and model_for("clerk") == model_for("doctor")
            if not same:
                with contextlib.suppress(Exception):
                    await self.models.unload("clerk")
        return done

    # ------------------------------------------------------------ for tests

    async def drain(self, timeout: float = 900.0) -> None:
        """Wait until both lanes are empty and nothing is running."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            if all(q.empty() and q._unfinished_tasks == 0 for q in self.lanes.values()) and not self.running:  # type: ignore[attr-defined]
                return
            await asyncio.sleep(0.05)
        raise TimeoutError("imports did not finish")
