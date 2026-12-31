"""PDFs: lab reports (Quest, Labcorp, hospital labs), discharge summaries, letters, scans.

Owner: importers. Steps, in order, each one optional for the next:

1. Open with ``pypdf``. A protected file with an empty user password opens by itself; one
   with a real password parks the import (``needs="password"``) until the person types it
   (``POST /api/imports/{id}/password``). The password lives in memory for that run only.
2. Text layer in layout mode (keeps table columns apart). Pages with almost no text are
   rendered with ``pypdfium2`` and read by macOS Vision (``ocr.py``).
3. A preview of page one for the viewer.
4. Deterministic readers (``labtext.py``) for lab tables and summary lists.
5. The original always becomes a ``document`` record with its text indexed. If no table
   was found, or for the plain-words summary, the clerk model reads it later in one batch
   (``clerk.py``); until then the import is done and searchable.
"""

from __future__ import annotations

import asyncio
import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from medika.contracts import ModelClient, PatientHint
from medika.importers import labtext, ocr, tagging
from medika.importers.base import BaseImporter, ImportProblem, JobContext, NeedsPassword, commit_drafts
from medika.importers.common import Draft, who

MIN_CHARS_PER_PAGE = 40  # fewer than this on a page: it is a picture of text, so OCR it
MAX_PAGES = 200
OCR_SCALE = 2.5  # ~180 dpi


# ---------------------------------------------------------------- opening


def open_reader(src: Path | bytes, password: str | None = None):
    from pypdf import PdfReader
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    try:
        reader = PdfReader(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else str(src), strict=False)
    except PdfReadError as exc:
        raise ImportProblem("This PDF looks damaged, so MEDIKA could not open it. Try downloading it again.") from exc
    except Exception as exc:  # pypdf raises a variety of errors on broken files
        raise ImportProblem("This PDF looks damaged, so MEDIKA could not open it. Try downloading it again.") from exc
    if reader.is_encrypted:
        ok = False
        for pw in ([password] if password else []) + [""]:
            try:
                if reader.decrypt(pw):
                    ok = True
                    break
            except (FileNotDecryptedError, PdfReadError, ValueError, NotImplementedError):
                continue
            except Exception as exc:
                if "AES" in str(exc) or "crypt" in str(exc).lower():
                    raise ImportProblem("This PDF uses a kind of protection MEDIKA cannot open yet.") from exc
                continue
        if not ok:
            if password:
                raise NeedsPassword("That password did not open the PDF. Please check it and try again.")
            raise NeedsPassword()
    return reader


def page_texts(reader) -> list[str]:
    out = []
    for i, page in enumerate(reader.pages):
        if i >= MAX_PAGES:
            break
        try:
            t = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
        out.append(_tidy_layout(t))
    return out


def _tidy_layout(t: str) -> str:
    lines = [ln.rstrip() for ln in t.splitlines()]
    # layout mode pads with blank lines; keep at most one in a row
    out: list[str] = []
    for ln in lines:
        if not ln.strip() and out and not out[-1].strip():
            continue
        out.append(ln)
    return "\n".join(out).strip("\n")


def quick_text(data: bytes) -> str:
    """Text layer only (no OCR, no password): for PDFs embedded in FHIR documents."""
    reader = open_reader(data)
    return "\n\f".join(page_texts(reader))


def render_preview(src: Path | bytes, password: str | None = None, *, width: int = 1400) -> bytes | None:
    from medika.importers.pdf_pages import document

    try:
        with document(src, password) as pages:
            img, _ = pages.render(0, width=width)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue()
    except Exception:
        return None


def ocr_pages(src: Path | bytes, password: str | None, pages: list[int], ctx: JobContext | None = None) -> dict[int, str]:
    from medika.importers.pdf_pages import document

    out: dict[int, str] = {}
    with document(src, password) as doc:
        for n, i in enumerate(pages):
            if ctx:
                ctx.check()
                ctx.progress(0.15 + 0.45 * n / max(len(pages), 1), "Reading the scanned pages…")
            if i >= doc.count:
                continue
            img, _ = doc.render(i, scale=OCR_SCALE)
            out[i] = ocr.recognise(img).text
    return out


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append("   ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _HTMLText()
    try:
        p.feed(html)
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.parts)).strip()


# ---------------------------------------------------------------- shared with photos


@dataclass
class DocText:
    text: str
    ocr_used: bool = False
    pages: int = 1
    ocr_confidence: float | None = None


def doc_title(parsed: labtext.Parsed, fallback: str, *, photo: bool = False) -> str:
    h = parsed.header
    if h.kind == "discharge":
        return "Discharge summary"
    if h.vendor == "quest":
        return "Lab results from Quest Diagnostics"
    if h.vendor == "labcorp":
        return "Lab results from Labcorp"
    if parsed.rows:
        return "Photo of lab results" if photo else "Lab results"
    return fallback


def ingest_text(ctx: JobContext, doc: DocText, *, file_id: str | None, fallback_title: str,
                photo: bool = False) -> None:
    """Text -> document record + whatever the deterministic readers find. Runs in a thread."""
    text = doc.text
    parsed = labtext.parse_report(text)
    if doc.ocr_used and parsed.page_headers:
        raise ImportProblem("This scan lists several dates. Add one report at a time so the dates stay separate.")
    if file_id:
        ctx.vault.set_file_text(file_id, text[:500_000])
    ctx.patient = labtext.patient_hint(parsed)
    w = who(ctx.vault, ctx.member_id)
    # OCR text is less certain than a text layer: rows read from a photo get a lower score
    # and the import asks for a look unless every value checks out against the text.
    confidence = 0.95 if not doc.ocr_used else 0.85
    drafts = labtext.drafts_from(parsed, confidence=confidence, sex=w.sex, birth_date=w.birth_date,
                                 ocr=doc.ocr_used)
    h = parsed.header
    title = doc_title(parsed, fallback_title, photo=photo)
    summary = labtext.summary_line(parsed, drafts)
    when = h.collected or h.reported
    # The clerk is only worth loading when the layout readers found nothing to keep; a lab
    # table already read gets a factual summary from code instead.
    needs_model = bool(text.strip()) and not (parsed.rows or parsed.medications or parsed.diagnoses
                                              or parsed.allergies)
    if doc.ocr_used:
        # A picture (photo or scan) is always read by the main helper looking at the picture
        # itself: OCR drops shaded lines, joins columns and misreads numbers under glare, so
        # what the text pass found here is only a held first draft (L11).
        # A later background read has no password. Keep the OCR draft for
        # review without saving a secret or queueing a read that cannot open it.
        needs_model = not bool(getattr(ctx, "password", None))
    document = Draft(
        kind="document", title=title, summary=summary, occurred_at=when, status="completed",
        provider={"quest": "Quest Diagnostics", "labcorp": "Labcorp"}.get(h.vendor or "") or h.ordering,
        file_id=file_id, search_text=text[:60_000],
        detail={"pages": doc.pages, "ocr": doc.ocr_used or None, "picture": doc.ocr_used or None,
                # degrees the stored original is turned (PIL, counter-clockwise) to read it
                # upright; the preview is already upright, so web never rotates anything
                "turned": getattr(ctx, "rotate", 0) or None,
                "results": len(parsed.rows) or None,
                "reading": "pending" if needs_model else None, "kind": h.kind,
                "patient_named": h.patient},
        key=f"document|file|{file_id}" if file_id else f"document|{title}|{when}",
    )
    if carry_over(ctx, document):
        needs_model = False
    is_lab_report = bool(parsed.rows) and h.kind != "discharge"
    if doc.ocr_used:
        # A first glance at a picture: only what has a clear kind on the page (table rows of
        # results, a headed allergy list), every line flagged. Lists of medicines and
        # conditions, and words a tagger finds in OCR text, are left to the careful read:
        # a first glance never says a medicine is being taken or that someone has a
        # condition (QA pass 4).
        drafts = [d for d in drafts if d.kind in ("lab", "allergy")]
        for d in drafts:
            d.held = True
            d.detail = {**(d.detail or {}), "first_glance": True,
                        "review_reason": "Read by the simple text reader only. Check every line."}
    elif not is_lab_report:
        # Conditions and medicines mentioned in the prose (the tagger, when installed). A lab
        # report lists results, not what the person takes or has, so it is never tagged.
        kinds = [k for k, found in (("condition", parsed.diagnoses), ("medication", parsed.medications)) if not found]
        drafts += tagging.propose_sync(
            ctx, tagging.without_table_rows(text, parsed.rows), when=when, file_id=file_id, kinds=kinds,
            existing=[d.title for d in drafts if d.kind in ("condition", "medication")]
            + parsed.medications + parsed.diagnoses)
    if (doc.ocr_used and (needs_model or drafts)) or any(d.held for d in drafts):
        # The document waits with its items: its summary names results the person has not
        # confirmed yet, so it is not in Records or search until the review (QA).
        document.held = True
    commit_drafts(ctx, [document, *drafts], file_id=file_id)
    ctx.title = import_title(parsed, document.title, doc.pages, photo=photo)
    if any(d.held for d in drafts):
        # Picture values and ambiguous numbers need an explicit check.
        ctx.review = True
    if doc.ocr_used and not needs_model:
        ctx.note = ("MEDIKA read the scan with text recognition only. Check it against the original.")
    elif doc.ocr_used and drafts:
        ctx.note = ("Read from a picture: please check each item against it. Lines that were hard "
                    "to read may be missing until MEDIKA has looked at the picture itself.")
    elif doc.ocr_used and needs_model:
        ctx.note = ("Saved the picture. What it says may be missing until MEDIKA has looked at the "
                    "picture itself.")
    ctx.wants_model = needs_model


def import_title(parsed: labtext.Parsed, doc_title_: str, pages: int, *, photo: bool = False) -> str:
    """'Lab report, Quest Diagnostics, 2 pages', 'Photo of a lab report', 'Discharge summary'."""
    h = parsed.header
    vendor = {"quest": "Quest Diagnostics", "labcorp": "Labcorp"}.get(h.vendor or "")
    if parsed.rows and h.kind != "discharge":
        base = "Photo of a lab report" if photo else "Lab report"
    else:
        base = doc_title_
    bits = [base] + ([vendor] if vendor else [])
    if not photo and pages > 1:
        bits.append(f"{pages} pages")
    return ", ".join(bits)


def carry_over(ctx: JobContext, document: Draft) -> bool:
    """When this file was imported (and read by the model) before, keep what the model
    wrote: re-imports and retries must not undo it or read the file a second time.
    Returns True when the document has already been read. Held documents count too."""
    if not document.file_id or not ctx.member_id:
        return False
    by_file = getattr(ctx.vault, "records_for_file", None)
    if by_file is not None:
        found = [r for r in by_file(document.file_id, member_id=ctx.member_id) if r.kind == document.kind]
    else:
        from medika.contracts import RecordQuery

        found, cursor = [], None
        while True:
            page = ctx.vault.list_records(RecordQuery(member_id=ctx.member_id, kinds=[document.kind],
                                                      limit=500, cursor=cursor))
            found += [r for r in page.items if r.file_id == document.file_id]
            cursor = page.next_cursor
            if not cursor:
                break
    for r in found:
        if (r.detail or {}).get("reading") == "done":
            document.summary = r.summary or document.summary
            document.title = r.title or document.title
            document.detail = {**document.detail, "reading": "done",
                               "results": (r.detail or {}).get("results") or document.detail.get("results")}
            return True
    return False


# ---------------------------------------------------------------- the importer


class PdfImporter(BaseImporter):
    name = "pdf"
    source = "pdf"

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            return 0.0
        try:
            with open(path, "rb") as f:
                head = f.read(1024)
        except OSError:
            return 0.0
        if head[:4] == b"PK\x03\x04":
            return 0.0  # a zip that happens to store a PDF uncompressed near its start
        return 0.95 if b"%PDF-" in head else 0.0

    def identify(self, path: Path) -> PatientHint | None:
        try:
            reader = open_reader(path)
        except (NeedsPassword, ImportProblem):
            return None
        texts = page_texts(reader)
        labtext.check_identity("\n\f\n".join(texts))
        return labtext.patient_hint(labtext.parse_report("\n\f\n".join(texts[:2])))

    async def run(self, ctx: JobContext) -> None:
        await asyncio.to_thread(self._run, ctx)

    def _run(self, ctx: JobContext) -> None:
        ctx.progress(0.05, "Opening the PDF…", force=True)
        reader = open_reader(ctx.path, ctx.password)
        n = len(reader.pages)
        if n == 0:
            raise ImportProblem("This PDF has no pages.")
        texts = page_texts(reader)
        ctx.progress(0.15, "Reading the PDF…", force=True)
        thin = [i for i, t in enumerate(texts) if len(t.replace(" ", "").replace("\n", "")) < MIN_CHARS_PER_PAGE]
        ocr_used = False
        conf = None
        if thin:
            if ocr.available():
                got = ocr_pages(ctx.path, ctx.password, thin[:60], ctx)
                for i, t in got.items():
                    if t.strip():
                        texts[i] = t
                        ocr_used = True
            elif len(thin) == len(texts):
                ctx.note = "This PDF is a scan, and MEDIKA could not read the text in it on this Mac."
        # Keep empty leading and trailing pages aligned with the original.
        text = "\n\f\n".join(t.replace("\f", "\n") for t in texts) if any(t.strip() for t in texts) else ""
        labtext.check_identity(text)
        if ctx.file_id:
            png = render_preview(ctx.path, ctx.password)
            if png:
                ctx.vault.set_file_preview(ctx.file_id, png)
        ctx.progress(0.65, "Finding your results…", force=True)
        name = ctx.label or ctx.path.name
        fallback = re.sub(r"\.pdf$", "", name, flags=re.I).replace("_", " ").strip() or "Document"
        if not text:
            ctx.note = ctx.note or "MEDIKA could not find any text in this PDF. It is saved so you can view it."
        ingest_text(ctx, DocText(text=text, ocr_used=ocr_used, pages=n, ocr_confidence=conf),
                    file_id=ctx.file_id, fallback_title=fallback.capitalize() if fallback.islower() else fallback)
        if not text:
            ctx.wants_model = False

    async def read_with_model(self, ctx: JobContext, client: ModelClient) -> bool:
        from medika.importers import clerk

        return await clerk.read_document(ctx, client)
