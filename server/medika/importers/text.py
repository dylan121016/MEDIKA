"""Plain text and Markdown: notes people typed, VA Blue Button text reports, letters.

Owner: importers. A file becomes one ``note`` record (a ``document`` for a VA Blue Button
report or anything that reads like a lab report), with the whole text searchable. If an
"ner" specialist is installed and available, the conditions and medicines it finds are kept
in the record's detail as tags. Lab tables in text are read by the same layout readers as
PDFs.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from medika.contracts import ModelClient, PatientHint
from medika.importers import hl7, labcsv, labtext, tagging
from medika.importers.base import BaseImporter, ImportProblem, JobContext, commit_drafts
from medika.importers.common import Draft, clean_text, who
from medika.importers.pdf import carry_over

MAX_TEXT = 20 * 1024**2
TEXT_EXT = (".txt", ".md", ".markdown", ".text", ".rtf", *labcsv.EXTENSIONS, ".log", ".note")


def decode(data: bytes) -> str | None:
    if b"\x00" in data[:4096]:
        return None  # binary
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def is_blue_button(text: str) -> bool:
    head = text[:5000].lower()
    return "blue button" in head or "my healthevet" in head or "myhealthevet" in head


class TextImporter(BaseImporter):
    name = "text"
    source = "text"

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            return 0.0
        if _is_docx(path):
            return 0.8
        try:
            with open(path, "rb") as f:
                head = f.read(4096)
        except OSError:
            return 0.0
        if hl7.matches(path, head):
            return 0.95
        if not head.strip() or b"\x00" in head:
            return 0.0
        h = head.lstrip()
        if h[:1] in (b"{", b"[", b"<"):
            return 0.1  # JSON or XML that no structured importer claimed
        if path.suffix.lower() in TEXT_EXT:
            return 0.6
        try:
            head.decode("utf-8")
        except UnicodeDecodeError:
            return 0.0
        return 0.3

    def identify(self, path: Path) -> PatientHint | None:
        if hl7.matches(path):
            return hl7.read(path).patient
        if path.suffix.lower() in labcsv.EXTENSIONS:
            if path.stat().st_size > labcsv.MAX_BYTES:
                return None
            table = labcsv.parse(decode(path.read_bytes()) or "")
            return table.patient if table else None
        text = docx_text(path) if _is_docx(path) else (decode(path.read_bytes()[:200_000]) or "")
        return labtext.patient_hint(labtext.parse_report(text[:20_000]))

    async def run(self, ctx: JobContext) -> None:
        if hl7.matches(ctx.path):
            table = await asyncio.to_thread(hl7.read, ctx.path)
            await asyncio.to_thread(labcsv.stage, ctx, table, hl7=True)
            return
        is_word = _is_docx(ctx.path)
        is_table = ctx.path.suffix.lower() in labcsv.EXTENSIONS
        if is_table and ctx.path.stat().st_size > labcsv.MAX_BYTES:
            raise ImportProblem("Split this table into files under 4 MB with up to 1,000 results each.")
        if ctx.path.stat().st_size > MAX_TEXT and not is_word:
            raise ImportProblem("This text file is too large to add as a note.")
        if is_word:
            text = await asyncio.to_thread(docx_text, ctx.path)
        else:
            text = decode(ctx.path.read_bytes())
            if text is None:
                raise ImportProblem("MEDIKA could not read this file. It does not look like text.")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.strip("\n ") if is_table else text.strip()
        if not text:
            raise ImportProblem("This file is empty.")
        if is_table:
            table = await asyncio.to_thread(labcsv.parse, text)
            if table:
                await asyncio.to_thread(labcsv.stage, ctx, table)
                return
        if ctx.path.suffix.lower() == ".rtf" or text.startswith("{\\rtf"):
            text = _rtf_to_text(text)
        parsed = labtext.parse_report(text)
        when = parsed.header.reported or parsed.header.collected
        tagged = await tagging.propose(
            ctx, tagging.without_table_rows(text, parsed.rows), when=when, file_id=ctx.file_id,
            kinds=[k for k, found in (("condition", parsed.diagnoses), ("medication", parsed.medications)) if not found],
            existing=parsed.medications + parsed.diagnoses)

        def work() -> None:
            if ctx.file_id:
                ctx.vault.set_file_text(ctx.file_id, text)
            ctx.patient = labtext.patient_hint(parsed)
            first = next((ln for ln in text.splitlines() if ln.strip()), "Note")
            title = clean_text(re.sub(r"^#+\s*", "", first))[:90] or "Note"
            blue = is_blue_button(text)
            kind = "document" if blue or parsed.rows or is_word else "note"
            if blue:
                title = "VA Blue Button report"
            listed = parsed.rows or parsed.medications or parsed.diagnoses or parsed.allergies
            drafts = [Draft(
                kind=kind, title=title, summary=None if parsed.rows else clean_text(text)[:280],
                occurred_at=when, status="completed",
                file_id=ctx.file_id, search_text=text[:60_000],
                detail={"format": "markdown" if ctx.path.suffix.lower() in (".md", ".markdown")
                        else "word" if is_word else None,
                        "reading": "pending" if kind == "document" and not listed else None},
                key=f"{kind}|file|{ctx.file_id}" if ctx.file_id else f"{kind}|{title}",
            )]
            w = who(ctx.vault, ctx.member_id)
            read_before = carry_over(ctx, drafts[0])
            drafts += labtext.drafts_from(parsed, confidence=0.9, sex=w.sex, birth_date=w.birth_date)
            if parsed.rows:
                drafts[0].summary = labtext.summary_line(parsed, drafts[1:])
            drafts += tagged
            if any(d.held for d in drafts[1:]):
                if any(d.held and d.kind == "lab" for d in drafts[1:]):
                    ctx.review = True
                drafts[0].held = True  # the document waits with the items read from it
            commit_drafts(ctx, drafts, file_id=ctx.file_id)
            ctx.title = title if not is_word else f"Letter: {title}"
            ctx.wants_model = kind == "document" and not listed and not read_before

        await asyncio.to_thread(work)

    async def read_with_model(self, ctx: JobContext, client: ModelClient) -> bool:
        from medika.importers import clerk

        # The queue passes a display label here. Only the first pass has
        # a source path. The clerk checks the stored pending marker, which
        # structured HL7 and spreadsheet imports never set.
        return await clerk.read_document(ctx, client)


def _is_docx(p: Path) -> bool:
    from medika.importers.registry import is_docx

    return is_docx(p)


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_text(path: Path) -> str:
    """Text of a Word document (standard library only). Paragraphs become lines; table rows
    become lines with three spaces between cells, so lab tables read like a PDF's layout
    text. Headers, footers and footnotes are left out."""
    import zipfile
    import xml.etree.ElementTree as ET

    try:
        with zipfile.ZipFile(path) as zf:
            info = zf.getinfo("word/document.xml")
            if info.file_size > MAX_TEXT * 4:
                raise ImportProblem("This document is too large to add.")
            data = zf.read(info)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ImportProblem("This Word document looks damaged, so MEDIKA could not read it.") from exc
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data[:65536]:
        raise ImportProblem("This file uses features MEDIKA does not open, for safety.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ImportProblem("This Word document looks damaged, so MEDIKA could not read it.") from exc

    def para(p) -> str:
        bits = []
        for el in p.iter():
            if el.tag == W_NS + "t" and el.text:
                bits.append(el.text)
            elif el.tag in (W_NS + "tab",):
                bits.append("   ")
            elif el.tag in (W_NS + "br", W_NS + "cr"):
                bits.append("\n")
        return "".join(bits)

    lines: list[str] = []
    body = root.find(W_NS + "body")
    for block in (body if body is not None else []):
        if block.tag == W_NS + "p":
            lines.append(para(block))
        elif block.tag == W_NS + "tbl":
            for tr in block.iter(W_NS + "tr"):
                cells = [" ".join(para(p) for p in tc.iter(W_NS + "p")).strip() for tc in tr.findall(W_NS + "tc")]
                lines.append("   ".join(c for c in cells if c))
    return "\n".join(lines)


def _rtf_to_text(rtf: str) -> str:
    t = re.sub(r"\\par[d]?", "\n", rtf)
    t = re.sub(r"\{\\\*[^{}]*\}", "", t)
    t = re.sub(r"\\'[0-9a-f]{2}", "", t)
    t = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", t)
    t = t.replace("{", "").replace("}", "")
    return re.sub(r"\n{3,}", "\n\n", t).strip()
