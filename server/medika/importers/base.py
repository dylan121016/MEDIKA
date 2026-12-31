"""The importer seam: the job context the queue hands to an importer, and shared plumbing.

Owner: importers. Every importer implements ``contracts.Importer`` (``name``, ``source``,
``sniff``, ``run``) and, from ``BaseImporter``, two optional extras the queue uses:

- ``identify(path) -> PatientHint | None``: who the file names (cheap; no vault writes).
  Used when nobody said who the file is for.
- ``read_with_model(ctx, client)``: the model step, run later in one batch so the clerk
  swaps in once for all waiting documents (design §13 L3). Only documents need it.
"""

from __future__ import annotations

import re
import asyncio
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from medika.contracts import (
    Import, ImportContext, ImportUpdate, ModelClient, PatientHint, RecordIn, Source,
)
from medika.errors import BadRequest, MEDIKAError
from medika.importers.common import COUNT_KEYS, Draft


class ImportProblem(BadRequest):
    """A file we cannot read, with plain words for the person ("This PDF is damaged")."""

    code = "import_failed"


class UnsafeAssignment(ImportProblem):
    """Reject the whole upload before saving facts or associating the file with a profile."""


class MixedPatients(UnsafeAssignment):
    """An input with conflicting patient headers cannot be assigned to one profile."""

    def __init__(self) -> None:
        super().__init__("This file appears to name more than one person. "
                         "Add a separate file for each person. MEDIKA did not add any results.")


class NeedsPassword(MEDIKAError):
    """The file is protected; the queue parks the import with ``needs="password"``."""

    status, code = 400, "needs_password"

    def __init__(self, message: str = "This PDF is password protected. Type its password to read it."):
        super().__init__(message)


class Cancelled(Exception):
    """The person stopped this import."""


@dataclass
class JobContext(ImportContext):
    """``ImportContext`` plus what this package's queue and importers share.

    ``progress`` is throttled (at most ~4 database writes a second) and safe to call from a
    worker thread. ``password`` lives only in memory for this one run.
    """

    password: str | None = None
    treat_as: str | None = None  # "document" | "imaging": the person's override for a photo
    label: str | None = None
    patient: PatientHint | None = None  # who the file names (set by the importer)
    review: bool = False  # importer: some items need the person's look
    wants_model: bool = False  # importer: run read_with_model later (batched)
    note: str | None = None  # extra plain words for the final message
    rotate: int = 0  # degrees a photo had to be turned to read (kept for the model's look)
    patient_read: str | None = None  # the name the careful read found on the page
    title: str | None = None  # a human name for the import once read ("Lab report, Quest Diagnostics")
    already: dict[str, int] = field(default_factory=dict)  # per kind: already in the vault
    matched: list[str] = field(default_factory=list)  # ids of records that were already there
    matched_held: list[str] = field(default_factory=list)  # the same, for reads still waiting
    proposed: int = 0  # held reads that would change a record the person already has
    suggestions: int = 0  # things a note mentions, offered beside a finished import (L13)
    created: int = 0  # records new to the vault in this run
    updated: int = 0  # records that were already there (same dedupe key)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    loop: asyncio.AbstractEventLoop | None = None
    _last_progress: float = 0.0
    _last_fraction: float = -1.0

    def check(self) -> None:
        """Raise ``Cancelled`` if the person stopped the import (call in loops)."""
        if self.cancel_event.is_set():
            raise Cancelled()

    def progress(self, fraction: float, message: str | None = None, *, force: bool = False) -> Import | None:  # type: ignore[override]
        self.check()
        now = time.monotonic()
        if not force and now - self._last_progress < 0.25 and abs(fraction - self._last_fraction) < 0.05:
            return None
        self._last_progress, self._last_fraction = now, fraction
        row = self.vault.update_import(
            self.import_id,
            ImportUpdate(status="reading", progress=max(0.0, min(1.0, fraction)),
                         message=message, counts=dict(self.counts)),
        )
        self.emit(row)
        return row

    def emit(self, row: Import) -> None:
        if self.publish is None:
            return
        loop = self.loop
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if loop is not None and running is not loop:
            loop.call_soon_threadsafe(self.publish, row)
        else:
            self.publish(row)

    def tally(self, kind: str, n: int = 1) -> None:
        self.count(COUNT_KEYS.get(kind, kind), n)


class BaseImporter:
    name: str = "base"
    source: Source = "manual"
    heavy: bool = False  # heavy jobs share one lane so they never run two at a time

    def sniff(self, path: Path) -> float:  # pragma: no cover - overridden
        return 0.0

    def identify(self, path: Path) -> PatientHint | None:
        return None

    async def run(self, ctx: JobContext) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    async def read_with_model(self, ctx: JobContext, client: ModelClient) -> bool:
        return False


# ---------------------------------------------------------------- writing records


_WORD = re.compile(r"[a-z0-9]+")


class _SameFact:
    """One condition or medicine across sources (an Apple Health export and a MyChart
    download): the same code, or for conditions one name inside the other with the same onset
    (the more specific name kept), or for medicines the same ingredient (a missing dose filled
    in). Never merges different conditions: codes decide when both have one."""

    def __init__(self, ctx: JobContext) -> None:
        self.ctx = ctx
        self._have: dict[str, list[Any]] | None = None

    def _existing(self, kind: str) -> list[Any]:
        if self._have is None:
            from medika.contracts import RecordQuery

            self._have = {"condition": [], "medication": [], "allergy": []}
            for k in ("condition", "medication", "allergy"):
                cursor = None
                while True:
                    page = self.ctx.vault.list_records(RecordQuery(member_id=self.ctx.member_id, kinds=[k],
                                                                   held=False, limit=500, cursor=cursor))
                    self._have[k] += [r for r in page.items if r.import_id != self.ctx.import_id]
                    cursor = page.next_cursor
                    if not cursor:
                        break
        return self._have.get(kind, [])

    @staticmethod
    def _words(s: str | None) -> list[str]:
        return _WORD.findall((s or "").lower())

    def covered(self, d: Draft) -> bool:
        if d.kind not in ("condition", "medication", "allergy") or not self.ctx.member_id:
            return False
        try:
            have = self._existing(d.kind)
        except Exception:  # noqa: BLE001 - a lookup must never stop an import
            return False
        maybe: Any = None
        for r in have:
            if (r.status or "active") != (d.status or "active"):
                continue  # a stopped course and a new one, or a past and a current problem
            if d.kind == "allergy":
                # the same substance, coded by one source and not the other (a CCD and its PDF)
                if " ".join(self._words(d.title)) == " ".join(self._words(r.title)):
                    return self._merge(d, r)
                continue
            if d.kind == "medication":
                # the same ingredient is the same medicine, whatever RxNorm level each source
                # coded ("atorvastatin" and "atorvastatin 20 mg tablet")
                ing = _ingredient(d.title)
                if ing is None or ing != _ingredient(r.title):
                    continue
                sd, sr = _strength(d.title, d.detail, d.summary), _strength(r.title, r.detail, r.summary)
                if sd and sr and sd != sr:
                    maybe = maybe or r  # 10 mg here, 20 mg there: the person decides
                    continue
                return self._merge(d, r)
            if d.code and r.code and d.code_system == r.code_system and d.code == r.code:
                return self._merge(d, r)
            a, b = " ".join(self._words(d.title)), " ".join(self._words(r.title))
            inside = bool(a and b) and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")
            if not inside:
                continue
            same_onset = bool(d.occurred_at and r.occurred_at) and d.occurred_at[:10] == r.occurred_at[:10]
            coded_apart = bool(d.code and r.code and d.code_system == r.code_system and d.code != r.code)
            if same_onset and not coded_apart:
                return self._merge(d, r)
            maybe = maybe or r  # "Asthma" beside "Mild intermittent asthma": the person decides
        if maybe is not None and not d.held:
            when = f" (since {maybe.occurred_at[:10]})" if maybe.occurred_at else ""
            d.detail = {**(d.detail or {}), "same_as": maybe.id,
                        "same_as_reason": f"This may be the same as \u201c{maybe.title}\u201d{when}."}
        return False

    def _merge(self, d: Draft, r: Any) -> bool:
        """The same fact as a record the person has. Nothing new: count it as already there.
        Something new (a more specific name, a dose): fill it in only on a record no person
        has confirmed or typed; on one they have, never change it, offer it instead (the new
        record is kept, marked as maybe the same)."""
        if d.held:
            return False  # an unchecked read never changes a record: the vault proposes instead
        from medika.contracts import RecordPatch

        patch: dict[str, Any] = {}
        if d.kind == "condition" and len(self._words(d.title)) > len(self._words(r.title)):
            patch["title"] = d.title  # keep the more specific name
        if d.kind == "medication":
            detail = dict(r.detail or {})
            new = dict(d.detail or {})
            if not new.get("dose"):
                new["dose"] = _strength(d.title, d.detail, d.summary)
            filled = {k: v for k, v in new.items() if k in ("dose", "frequency") and v and not detail.get(k)
                      and not (k == "dose" and _strength(r.title, r.detail, r.summary))}
            if filled:
                patch["detail"] = {**detail, **filled}
                if not r.summary and d.summary:
                    patch["summary"] = d.summary
        if patch:
            if getattr(r, "reviewed", False) or getattr(r, "source", None) == "manual":
                d.detail = {**(d.detail or {}), "same_as": r.id,
                            "same_as_reason": f"This may be the same as \u201c{r.title}\u201d"
                                              f"{f' (since {r.occurred_at[:10]})' if r.occurred_at else ''}."}
                return False  # the person's own record stands; they can merge the two
            try:
                self.ctx.vault.update_record(r.id, RecordPatch(**patch))
            except Exception:  # noqa: BLE001
                return False
        self.ctx.matched.append(r.id)
        key = COUNT_KEYS.get(d.kind, d.kind)
        self.ctx.already[key] = self.ctx.already.get(key, 0) + 1
        return True


def settle_accepted(vault: Any, member_id: str, import_id: str, record_ids: list[str]) -> int:
    """Records kept through a review get the same treatment as ones written directly: the
    same condition or medicine already there is merged (the kept copy removed), or the kept
    record is marked "may be the same". Returns how many were merged."""
    from types import SimpleNamespace

    from medika.contracts import RecordPatch

    ctx = SimpleNamespace(vault=vault, member_id=member_id, import_id=import_id, matched=[], already={})
    same = _SameFact(ctx)  # type: ignore[arg-type]
    merged = 0
    for rid in record_ids:
        try:
            r = vault.get_record(rid)
        except Exception:  # noqa: BLE001
            continue
        if r.kind not in ("condition", "medication", "allergy") or getattr(r, "held", False):
            continue
        d = SimpleNamespace(kind=r.kind, title=r.title, status=r.status, code=r.code, code_system=r.code_system,
                            occurred_at=r.occurred_at, held=False, detail=dict(r.detail or {}), summary=r.summary)
        try:
            if same.covered(d):  # type: ignore[arg-type]
                vault.delete_record(rid)  # the record already there stands (filled in where allowed)
                merged += 1
            elif d.detail.get("same_as") and d.detail != (r.detail or {}):
                vault.update_record(rid, RecordPatch(detail=d.detail))
        except Exception:  # noqa: BLE001 - tidying never fails a review
            continue
    return merged


def _strength(title: str | None, detail: dict | None, summary: str | None) -> str | None:
    text = " ".join(x for x in ((detail or {}).get("dose"), title, summary) if isinstance(x, str))
    m = re.search(r"(?i)(\d+(?:\.\d+)?)\s*(mg|mcg|µg|g|iu|units?|ml)\b", text)
    return f"{float(m[1]):g} {m[2].lower()}" if m else None


def _ingredient(title: str | None) -> str | None:
    try:
        from medika.specialists.medicines import normalise

        n = normalise(title or "")
        return getattr(n, "ingredient", None) if n is not None else None
    except Exception:  # noqa: BLE001
        return None


def commit_drafts(
    ctx: JobContext, drafts: Iterable[Draft], *, file_id: str | None = None, batch: int = 500,
) -> list[str]:
    """Upsert drafts for ``ctx.member_id`` (call from a worker thread). Returns record ids."""
    assert ctx.member_id, "commit needs a member"
    ids: list[str] = []
    buf: list[RecordIn] = []
    kinds: list[str] = []
    held: list[bool] = []
    suggest: list[bool] = []

    def flush() -> None:
        if not buf:
            return
        ctx.check()
        res = ctx.vault.upsert_records(buf)
        ids.extend(res.ids)
        ctx.created += res.created
        ctx.updated += res.updated
        new_ids = getattr(res, "created_ids", None)
        if new_ids is not None:
            new = set(new_ids)
            fresh = [rid in new for rid in res.ids]
        elif res.updated == 0:
            fresh = [True] * len(kinds)
        elif res.created == 0:
            fresh = [False] * len(kinds)
        else:  # mixed, and the vault cannot say which: count as added
            fresh = [True] * len(kinds)
        for rid, is_new, h in zip(res.ids, fresh, held, strict=False):
            if not is_new and not h:  # an unchecked read never takes someone's record along on a move
                ctx.matched.append(rid)
            elif not is_new:
                ctx.matched_held.append(rid)  # only to say where it was already
        for i, (k, is_new) in enumerate(zip(kinds, fresh, strict=False)):
            if is_new and held[i] and i < len(res.ids):
                # a held read that would change a record the person has is a proposal
                # beside it (vault), not something added
                try:
                    if (ctx.vault.get_record(res.ids[i]).detail or {}).get("updates"):
                        ctx.proposed += 1
                        continue
                except Exception:  # noqa: BLE001 - counting must never fail an import
                    pass
            if held[i] and suggest[i]:
                if is_new:
                    ctx.suggestions += 1  # optional: never counted as read, added or already there
                continue
            if is_new:
                ctx.tally(k)
            else:
                key = COUNT_KEYS.get(k, k)
                ctx.already[key] = ctx.already.get(key, 0) + 1
        buf.clear()
        kinds.clear()
        held.clear()
        suggest.clear()

    seen: set[str] = set()
    same = _SameFact(ctx)
    for d in drafts:
        if same.covered(d):
            continue  # the person already has this from another source (QA pass 5)
        rec = d.to_record(member_id=ctx.member_id, source=ctx.source, import_id=ctx.import_id,
                          file_id=file_id)
        if rec.dedupe_key in seen:  # the same fact twice in one file: keep the first
            continue
        seen.add(rec.dedupe_key or "")
        buf.append(rec)
        kinds.append(d.kind)
        held.append(bool(d.held))
        suggest.append(bool((d.detail or {}).get("suggestion")))
        if len(buf) >= batch:
            flush()
    flush()
    return ids


async def commit(ctx: JobContext, drafts: Sequence[Draft], *, file_id: str | None = None) -> list[str]:
    return await asyncio.to_thread(commit_drafts, ctx, drafts, file_id=file_id)


def jsonable_error(exc: BaseException) -> str:
    """Plain words for an unexpected failure (never a stack trace)."""
    if isinstance(exc, MEDIKAError):
        return exc.message
    name = type(exc).__name__
    if name in ("BadZipFile", "LargeZipFile"):
        return "This zip file is damaged or incomplete. Try downloading it again."
    if name in ("ParseError", "ExpatError", "JSONDecodeError", "XMLSyntaxError"):
        return "This file looks damaged, so MEDIKA could not read it. Try downloading it again."
    if name in ("PermissionError",):
        return "MEDIKA is not allowed to open this file. Check its permissions and try again."
    if name in ("FileNotFoundError",):
        return "This file has moved or been deleted. Please add it again."
    if name in ("MemoryError",):
        return "This file is too large to read on this Mac."
    return "Something went wrong while reading this file. Please try again."


def human_list(items: Sequence[Any]) -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
