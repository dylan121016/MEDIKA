"""The model step for documents: results, medicines, conditions, vaccines and a summary.

Owner: importers. Runs in one batch per queue drain (design §13 L3). Since lead decision
L11 the main helper does this (the separate document reader is no longer offered), and for
photos and scanned pages it reads the **picture itself**, with the OCR text alongside as a
cross-check: through OCR text alone the models saved 29 of 39 printed items in the
specialists' measurement (docs/specialists.md §8), and given the picture they found 39.

What code does with the model's answer (the model never decides what is saved):

- Lists are cleaned: names that are the person's name, a header ("Test", "Result"), a
  clinic, lab or place, or a label like "QTY: 30" are dropped.
- Each item goes to the right list: a "result" that is a medicine (RxNorm knows it, the
  lab table does not, or its unit is a dose) becomes a medicine; a medicine that is a lab
  test with no strength is dropped; vaccines (a vaccinations list, or a CVX-known name
  anywhere) become immunizations.
- Values must be plausible for their test (``common.implausible``); flags come from code.
- Picture documents: every item is held until the person confirms it. Where the picture
  and the OCR text disagree, or only one of them saw an item, the record carries the
  reason ("MEDIKA read 38 here, but the text reader saw 130"). OCR-only rows the model did
  not see are kept, held, with their reason.
- Text documents: a row whose value and name appear in the text is kept (0.9); otherwise
  it is held (0.6).
- A document is read once; re-imports keep what was read.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import re
from typing import Any

from medika.contracts import ChatMessage, ModelClient, RecordPatch, RecordQuery
from medika.importers import labtext, tables
from medika.importers.base import JobContext, commit_drafts
from medika.importers.common import (
    _MONTHS, Draft, age_at, choose_range, clean_text, fact_key, implausible, lab_flag, parse_number, parse_when,
    plausible, short_title, split_strength, tidy_med_name, value_and_flag,
)

log = logging.getLogger(__name__)

CHUNK_CHARS = 18_000
MAX_CHUNKS = 4
MAX_PAGES = 4
IMAGE_SIDE = 2000

EVIDENCE = {"type": "string", "maxLength": 160}  # the printed line, word for word

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "document_type": {"type": "string", "enum": [
            "lab_report", "discharge_summary", "visit_note", "prescription", "medicine_list",
            "medicine_label", "imaging_report", "letter", "vaccination_record", "allergy_card",
            "reading_log", "form", "other"]},
        "title": {"type": "string"},
        "date": {"type": "string"},
        "patient_name": {"type": "string"},
        "patient_evidence": EVIDENCE,
        "summary": {"type": "string"},
        "results": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "name": {"type": "string"}, "value": {"type": "string"}, "unit": {"type": "string"},
                "reference_range": {"type": "string"}, "note": {"type": "string"},
                "date": {"type": "string"}, "evidence": EVIDENCE,
                "specimen": {"type": "string", "enum": ["blood", "urine", "other"]},
            },
            "required": ["name", "value", "unit", "reference_range", "date", "evidence", "specimen"],
        }},
        "medicines": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": {"type": "string"}, "strength": {"type": "string"},
                           "how_often": {"type": "string"},
                           "status": {"type": "string", "enum": ["taking", "stopped", "on_hold"]},
                           "as_needed": {"type": "boolean"},
                           "change": {"type": "string", "enum": ["none", "new", "changed"]},
                           "evidence": EVIDENCE},
            "required": ["name", "strength", "how_often", "status", "as_needed", "evidence"],
        }},
        "conditions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": {"type": "string"},
                           "certainty": {"type": "string",
                                         "enum": ["stated", "possible", "history", "family", "ruled_out"]},
                           "evidence": EVIDENCE},
            "required": ["name", "certainty", "evidence"],
        }},
        "vaccinations": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": {"type": "string"}, "date": {"type": "string"}, "evidence": EVIDENCE},
            "required": ["name", "date", "evidence"],
        }},
        "symptoms_or_reasons": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"text": {"type": "string"}, "evidence": EVIDENCE},
            "required": ["text", "evidence"],
        }},
        "procedures": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": {"type": "string"}, "date": {"type": "string"}, "evidence": EVIDENCE},
            "required": ["name", "date", "evidence"],
        }},
        "allergies": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"substance": {"type": "string"}, "reaction": {"type": "string"}, "evidence": EVIDENCE},
            "required": ["substance", "reaction", "evidence"],
        }},
    },
    "required": ["document_type", "title", "summary", "results", "medicines", "conditions", "vaccinations",
                 "allergies"],
}

SYSTEM = (
    "You copy facts about one person from one medical document into JSON, and say what the "
    "page says about each one. For every item, 'evidence' is the printed line it came from, "
    "word for word. Copy names, numbers and units exactly as printed; never convert, calculate "
    "or guess; leave out anything you cannot read. 'results' are measured tests and readings "
    "(blood, urine, blood pressure and similar): never medicines, vaccines, headers or names. "
    "'vaccinations' are vaccines given, each dose with its own date; a vaccine is never a "
    "result or a medicine. "
    "A result's value is the person's own measurement on that row, never a goal, target or "
    "reference value; if it is hidden or unreadable, give an empty value. When a table has a "
    "column per date, give one result per date, each with its own 'date'. Dates are YYYY-MM-DD; "
    "if the page prints no year for a date, give it as MM-DD. 'specimen' is what was tested "
    "(blood, urine or other). 'patient_name' is the patient's name as printed, with its line in "
    "'patient_evidence'. 'reference_range' is copied as "
    "printed, with every sex and age band and its label, including bands printed in a separate "
    "table (copy them as 'Men: … / Women: … / Children under 12: …'). If a value is crossed out or corrected by hand, give "
    "the corrected value and copy the handwriting into 'note'. 'medicines': status is what the "
    "page says about each one now: 'taking', 'stopped' (for good), or 'on_hold' (paused for a "
    "time, to restart later); 'as_needed' is true for when-needed medicines; "
    "a medicine named only as the treatment for an allergy is not one the person takes. "
    "'conditions': certainty 'stated' when the page says the person has it, 'possible' when it "
    "only suggests, suspects or cannot exclude it, 'history' for a past problem, 'family' for a "
    "relative's, 'ruled_out' when the page says it is not present; never symptoms to watch "
    "for, instructions, what a test was for, a side effect or reason given for a medicine "
    "change, or an operation or test. 'procedures' are operations, procedures and scans the "
    "person has had (not planned or advised), with their dates: never this document's own "
    "test, report or prescription, a lab test, or a medicine. 'symptoms_or_reasons' are symptoms, side effects and "
    "the reasons given for a medicine, test or change (why it was started, stopped or "
    "ordered). 'allergies' are what the person is allergic to, with the "
    "reaction. Never list the patient's or a clinician's name, a clinic, lab, "
    "pharmacy or address, a table header, or labels like 'QTY' or 'Refills'. 'date' is when the "
    "sample was taken or the visit happened. 'title' is a short plain title such as 'Blood "
    "test results'. 'summary' is two short sentences in plain, kind words for a family member: "
    "what the document is and the main thing it shows. Do not give advice."
)
PICTURE_NOTE = (
    "Read the attached picture of one page of a medical document. Below is text a text reader "
    "got from the same page. It may have missed lines, joined columns or misread numbers: "
    "trust the picture, and use the text only to check your reading.\n\nText reader:\n"
)

HEADER_WORDS = {
    "test", "tests", "result", "results", "reference", "range", "units", "unit", "flag", "lab",
    "laboratory", "value", "name", "patient", "dob", "date", "page", "specimen", "collected",
    "reported", "ordered", "physician", "provider", "doctor", "pharmacy", "rx", "sig", "qty",
    "quantity", "refills", "refill", "chemistry", "hematology", "panel", "summary", "medications",
    "medicines", "diagnoses", "allergies", "vaccine", "vaccines", "dose", "manufacturer",
}
PLACE = re.compile(r"(?i)\b(medical group|medical center|clinic|hospital|laboratory|labs?|pharmacy|"
                   r"health system|diagnostics|street|st\.|avenue|ave|road|rd\.|suite)\b|,\s*[A-Z]{2}\b\s*\d{5}")
LABEL = re.compile(r"(?i)^\s*(qty|quantity|refills?|rx|sig|ndc|lot|exp|dob|mrn|npi)\b\s*[:#]?")
DOSE_UNITS = re.compile(r"(?i)^(mg|mcg|g|iu|units?|tablets?|capsules?|puffs?|ml|drops?)$")
VACCINE_WORDS = re.compile(r"(?i)\b(vaccine|influenza|flu shot|covid|tdap|t dap|dtap|shingrix|zoster|"
                           r"hepatitis [ab] vaccine|mmr|pneumococcal|prevnar|pneumovax|hpv|gardasil|boostrix)\b")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def value_in_text(value: str, text_n: str) -> bool:
    v = _norm(value).replace(" ", "")
    if not v:
        return False
    pat = r"(?<![\d.])" + re.escape(v) + r"(?![\d])"
    return bool(re.search(pat, text_n.replace(" ", ""))) or bool(re.search(r"(?<![\d.])" + re.escape(_norm(value)) + r"(?![\d])", text_n))


def name_in_text(name: str, text_n: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) >= 3]
    return bool(words) and sum(w in text_n for w in words) >= max(1, len(words) // 2)


def unit_plausible(unit: str, text_n: str) -> bool:
    if not unit.strip():
        return True  # unitless (ratio, index, qualitative)
    return labtext._unit_ok(unit) or _norm(unit) in text_n


# ---------------------------------------------------------------- asking


def _parse(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    try:
        data = json.loads(content)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def ask(client: ModelClient, text: str) -> dict[str, Any]:
    msgs = [ChatMessage(role="system", content=SYSTEM),
            ChatMessage(role="user", content=f"Document text:\n\n{text}")]
    res = await client.chat(msgs, json_schema=SCHEMA, thinking=False, max_tokens=4096, temperature=0)
    return _parse(res.content)


async def ask_picture(client: ModelClient, png: bytes, ocr_text: str) -> dict[str, Any]:
    msgs = [ChatMessage(role="system", content=SYSTEM),
            ChatMessage(role="user", content=PICTURE_NOTE + (ocr_text.strip()[:CHUNK_CHARS] or "(nothing)"))]
    res = await client.chat(msgs, json_schema=SCHEMA, thinking=False, max_tokens=4096, temperature=0,
                            images=[png])
    return _parse(res.content)


def _chunks(text: str) -> list[str]:
    pages = text.split("\f")
    out, cur = [], ""
    for p in pages:
        if len(cur) + len(p) > CHUNK_CHARS and cur:
            out.append(cur)
            cur = ""
        cur += p + "\n"
    if cur.strip():
        out.append(cur)
    out = [c[:CHUNK_CHARS] for c in out]
    return out[:MAX_CHUNKS]


def page_pictures(data: bytes, mime: str | None, rotate: int = 0) -> list[bytes]:
    """PNG pictures of a stored photo or the first pages of a scanned PDF (longest side
    IMAGE_SIDE), upright."""
    from PIL import Image, ImageOps

    out: list[Image.Image] = []
    if b"%PDF-" in data[:1024] and not (mime or "").startswith("image/"):
        from medika.importers.pdf_pages import document

        with document(data) as doc:
            for i in range(min(doc.count, MAX_PAGES)):
                image, _ = doc.render(i, max_side=IMAGE_SIDE)
                out.append(image)
    else:
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
            out.append(ImageOps.exif_transpose(img))
        except Exception:  # noqa: BLE001 - HEIC and the like: the photo importer's own decoder
            import tempfile
            from pathlib import Path

            from medika.importers.image import load_image

            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "photo"
                src.write_bytes(data)
                img = load_image(src, Path(tmp))
                img.load()
                out.append(img)
    pngs = []
    for im in out:
        if rotate:
            im = im.rotate(rotate, expand=True)  # upright, as the text reader found it
        im = im.convert("RGB")
        im.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        pngs.append(buf.getvalue())
    return pngs


# ---------------------------------------------------------------- cleaning the answer


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (s or "").lower()) if len(w) > 1}


class Cleaner:
    """Puts each item in its list and drops what is not a health fact."""

    def __init__(self, person_names: list[str]):
        self.names = set().union(*(_words(n) for n in person_names if n)) if person_names else set()
        self.allergies: list[dict[str, str]] = []  # filled by sort(), across every page
        self.unreadable: set[str] = set()  # tests the picture shows without a readable value
        self.procedures: list[dict[str, str]] = []  # filled by sort(), across every page
        self.reasons: list[str] = []  # symptoms and reasons: a note on the document, never records

    def junk(self, name: str) -> bool:
        n = clean_text(name)
        if len(n) < 2 or not re.search(r"[A-Za-z]{2}", n):
            return True
        w = _words(n)
        if w and w <= self.names:
            return True  # the person's own name
        if w and w <= HEADER_WORDS:
            return True
        if LABEL.match(n) or PLACE.search(n):
            return True
        return bool(re.fullmatch(r"(?i)[\w .-]*:\s*\d+", n))  # "QTY: 30"

    @staticmethod
    def is_lab(name: str) -> bool:
        from medika.db.labcatalog import lookup

        return lookup(name) is not None

    @staticmethod
    def medicine(name: str):
        try:
            from medika.specialists.medicines import normalise
        except ImportError:
            return None
        try:
            return normalise(name)
        except Exception:
            return None

    @staticmethod
    def vaccine(name: str):
        try:
            from medika.specialists.medicines import vaccine
            v = vaccine(name)
        except Exception:
            v = None
        if v:
            return v
        return (clean_text(name), None) if VACCINE_WORDS.search(name or "") else None

    def sort(self, data: dict[str, Any]) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        """Each item in its list, with the model's own evidence and classification kept."""
        results, medicines, conditions, vaccines = [], [], [], []
        vaccine_page = data.get("document_type") == "vaccination_record"

        def ev(x: dict) -> str:
            return clean_text(x.get("evidence"))[:240]

        for a in data.get("allergies") or []:
            if isinstance(a, dict):
                self._allergy(a.get("substance"), a.get("reaction"), ev(a))
        for pr in data.get("procedures") or []:
            if isinstance(pr, dict) and not self.junk(pr.get("name", "")) and len(clean_text(pr.get("name"))) <= 120:
                self.procedures.append({"name": clean_text(pr.get("name")), "date": clean_text(pr.get("date")),
                                        "evidence": ev(pr)})
        for sr in data.get("symptoms_or_reasons") or []:
            t = clean_text(sr.get("text")) if isinstance(sr, dict) else ""
            if t and t not in self.reasons and len(t) <= 160:
                self.reasons.append(t)
        imaging = data.get("document_type") == "imaging_report"
        for v in data.get("vaccinations") or []:
            if isinstance(v, dict) and not self.junk(v.get("name", "")):
                vaccines.append({"name": clean_text(v.get("name")), "date": v.get("date"), "evidence": ev(v)})
        for r in data.get("results") or []:
            if not isinstance(r, dict) or self.junk(r.get("name", "")):
                continue
            name, value, unit = clean_text(r.get("name")), clean_text(r.get("value")), clean_text(r.get("unit"))
            if name and not value:
                self.unreadable.add(short_title(name).lower())  # seen on the page, value hidden
            date_only = bool(value) and plausible(parse_when(value)) is not None and not re.search(r"[a-z]{2}", unit.lower())
            if self.vaccine(name) or self.vaccine(value) or (vaccine_page and (date_only or re.match(r"#?\d$", value))):
                vaccines.append({"name": name if not self.vaccine(value) else value,
                                 "date": value if date_only else None, "evidence": ev(r)})
                continue
            if date_only and not unit:
                continue  # a date is not a measurement
            med = self.medicine(name)
            concentration = "/" in unit or unit.lower() in ("%", "ratio", "index")
            dose_unit = bool(DOSE_UNITS.match(unit)) or bool(re.search(r"(?i)\b(mg|mcg|iu|tablet|daily|twice)\b", value))
            if med and not concentration and (dose_unit or not self.is_lab(name)):
                medicines.append({"name": name, "strength": f"{value} {unit}".strip(), "how_often": "",
                                  "status": "taking", "as_needed": False, "evidence": ev(r)})
                continue
            if not value:
                continue
            if imaging and not self.is_lab(name):
                continue  # a finding in an imaging report belongs to the report, not a test result
            results.append({"name": name, "value": value, "unit": unit,
                            "reference_range": clean_text(r.get("reference_range")), "note": clean_text(r.get("note")),
                            "date": clean_text(r.get("date")), "evidence": ev(r),
                            "specimen": r.get("specimen") if r.get("specimen") in ("blood", "urine", "other") else None})
        for m in data.get("medicines") or []:
            if not isinstance(m, dict) or self.junk(m.get("name", "")):
                continue
            name = clean_text(m.get("name"))
            if self.vaccine(name) or (vaccine_page and not m.get("strength") and not self.medicine(name)):
                vaccines.append({"name": name, "date": None, "evidence": ev(m)})
                continue
            strength = clean_text(m.get("strength") or m.get("dose"))
            if self.is_lab(name) and not self.medicine(name):
                continue  # a test name in the medicine list
            if self.is_lab(name) and not strength:
                continue
            status = m.get("status") or "taking"
            change = m.get("change") if m.get("change") in ("new", "changed") else None
            if status in ("continue", "new", "changed", "unknown"):  # older answers
                change = status if status in ("new", "changed") else change
                status = "taking"
            medicines.append({"name": name, "strength": strength, "how_often": clean_text(m.get("how_often")),
                              "status": status if status in ("taking", "stopped", "on_hold") else "taking",
                              "as_needed": bool(m.get("as_needed")), "change": change, "evidence": ev(m)})
        for c in data.get("conditions") or []:
            certainty, evidence = "stated", ""
            if isinstance(c, dict):
                certainty = {"diagnosed": "stated", "past": "history"}.get(c.get("certainty"), c.get("certainty"))
                evidence = ev(c)
                c = c.get("name")
            c = clean_text(c) if isinstance(c, str) else ""
            if re.search(r"(?i)\ballerg", c):  # "Sulfa drugs allergy" is an allergy
                self._allergy(re.sub(r"(?i)\s*\(?\b(?:allergy|allergic(?: to)?|allergies)\b\)?\s*", " ", c), None, evidence)
                continue
            if (not c or self.junk(c) or self.vaccine(c) or len(c) > 120
                    or (self.medicine(c) and not re.search(r"(?i)disease|disorder|syndrome|itis\b|osis\b", c))):
                continue
            conditions.append({"name": c, "evidence": evidence,
                               "certainty": certainty if certainty in ("stated", "possible", "history", "family",
                                                                       "ruled_out") else "stated"})
        dated = {_norm(v["name"]) for v in vaccines if v.get("date")}
        vaccines = [v for v in vaccines if v.get("date") or _norm(v["name"]) not in dated]  # one dose, once
        return results, medicines, conditions, vaccines

    def _allergy(self, substance: Any, reaction: Any, evidence: str = "") -> None:
        sub = clean_text(substance) if isinstance(substance, str) else ""
        sub = re.sub(r"(?i)^(?:allergic to|allergy to)\s+", "", sub).strip(" -:,.")
        if (not sub or self.junk(sub) or len(sub) > 80
                or re.search(r"(?i)\b(?:no known|nkda|nka|none known|no allergies)\b", f"{sub} {evidence}")):
            return  # "No known drug allergies" is not an allergy to "drug"
        if any(a["substance"].lower() == sub.lower() for a in self.allergies):
            return
        self.allergies.append({"substance": sub, "evidence": evidence,
                               "reaction": clean_text(reaction) if isinstance(reaction, str) else ""})


# ---------------------------------------------------------------- reading one document


async def read_document(ctx: JobContext, client: ModelClient) -> bool:
    """Read the import's document with the model and save what checks out. Returns False
    when there was nothing to read (already read, or no document).

    Every item carries the printed line it came from (its evidence). Code checks that line
    is on the page and that the item's value, date and status are supported by it; the
    model then looks at the page again and says yes / no / unsure for each row. Anything not
    supported is held with the reason, so it needs its own tick in review (D163)."""
    vault = ctx.vault
    docs = await asyncio.to_thread(
        vault.list_records, RecordQuery(import_id=ctx.import_id, kinds=["document"], limit=10))
    if not docs.items:
        return False
    doc = docs.items[0]
    detail = dict(doc.detail or {})
    if detail.get("reading") not in ("pending",):
        return False
    text = (vault.file_text(doc.file_id) if doc.file_id else None) or ""
    picture = bool(detail.get("picture")) and doc.file_id
    if not picture and len(text.strip()) < 20:
        await asyncio.to_thread(vault.update_record, doc.id, RecordPatch(detail={**detail, "reading": None}))
        return False
    member = vault.get_member(ctx.member_id) if ctx.member_id else None
    names = [member.name] if member else []
    if ctx.patient and ctx.patient.name:
        names.append(ctx.patient.name)
    if detail.get("patient_named"):
        names.append(str(detail["patient_named"]))
    cleaner = Cleaner(names)
    # How far the stored original had to be turned to read it upright (the preview web shows
    # is already upright; items carry no rotation and their boxes are on that upright page).
    rotate = int(detail.get("turned") or detail.get("rotate") or 0)

    answers: list[dict[str, Any]] = []
    sources: list[tuple[bytes | None, str]] = []  # per answer: the page picture (if any) and its text
    page_rows: list[list[tables.Row]] = []  # per answer: the page's table rows (D177)
    page_pieces: list[list[tuple[str, tables.Box]]] = []  # per answer: Vision's text with boxes
    layout: list[str] = []  # per page: whether the page reader's structure was used, and why not
    if picture:
        data = await asyncio.to_thread(vault.read_file, doc.file_id)
        pages = await asyncio.to_thread(page_pictures, data, None, rotate)
        texts = text.split("\f") if "\f" in text else [text]
        for i, png in enumerate(pages):
            ctx.check()
            page_text = texts[i] if i < len(texts) else ""
            if tables.locate() is not None and not tables.is_warm():
                with contextlib.suppress(Exception):
                    if vault.get_import(ctx.import_id).status == "reading":  # only a row that is waiting
                        from medika.contracts import ImportUpdate

                        ctx.emit(vault.update_import(ctx.import_id, ImportUpdate(
                            message="Getting ready to read the page layout…")))
            rows, pieces, outcome = await asyncio.to_thread(_structure, png)
            layout.append(outcome)
            extra = tables.describe(rows)
            answers.append(await ask_picture(client, png, page_text + (f"\n\n{extra}" if extra else "")))
            sources.append((png, page_text + (f"\n{tables.row_lines(rows)}" if rows else "")))
            page_rows.append(rows)
            page_pieces.append(pieces)
    else:
        for chunk in _chunks(text):
            ctx.check()
            answers.append(await ask(client, chunk))
            sources.append((None, chunk))
            page_rows.append([])
            page_pieces.append([])
    if not answers:
        return False
    first = answers[0]
    summary = clean_text(first.get("summary")) or None
    title = clean_text(first.get("title")) or None
    date = None
    birth = member.birth_date if member else None
    if first.get("date"):
        d0, _, state0 = _printed_date(first.get("date"), text)
        date = d0 if state0 == "ok" and (d0 or "")[:10] != birth else None  # never the birth date
    if (doc.occurred_at or "")[:10] == birth:
        doc = doc.model_copy(update={"occurred_at": None})
    when = doc.occurred_at or date

    items: list[tuple[str, dict, int]] = []  # (kind, item, page)
    for page, a in enumerate(answers):
        before, before_p = len(cleaner.allergies), len(cleaner.procedures)
        r, m, c, v = cleaner.sort(a)
        items += [("lab", x, page) for x in r] + [("medication", x, page) for x in m]
        items += [("condition", x, page) for x in c] + [("immunization", x, page) for x in v]
        items += [("allergy", x, page) for x in cleaner.allergies[before:]]
        items += [("procedure", x, page) for x in cleaner.procedures[before_p:]]

    text_n = _norm(text)
    ocr_rows = {short_title(r.name).lower(): r for r in labtext.parse_rows(text)} if picture else {}
    drafts: list[Draft] = []
    reasons: dict[int, list[str]] = {}  # id(draft) -> why it needs a look
    looks: list[tuple[Draft, int, str]] = []  # what the second look checks: draft, page, row words
    notes = {"possible_conditions": [], "family_history": [], "ruled_out": []}
    base_detail: dict[str, Any] = {"read_from": "picture" if picture else "document text"}
    if picture:
        base_detail.update(ocr=True)

    def flag(d: Draft, why: str) -> None:
        if why not in reasons.setdefault(id(d), []):
            reasons[id(d)].append(why)

    def located(item: dict, page: int) -> tuple[str | None, bool]:
        """(the printed line(s) the item's evidence points to, whether evidence was given)."""
        ev = item.get("evidence") or ""
        if not ev:
            return None, False
        return find_evidence(ev, sources[page][1] or text), True

    from datetime import date as _date

    from medika.db.labcatalog import lookup
    from medika.importers.common import RefRange

    age = age_at(member.birth_date, when or _date.today().isoformat()) if member else None
    allergy_lines: set[str] = set()
    med_lines: set[str] = set()
    for kind, it, page in items:
        if kind != "allergy":
            continue
        sub = it["substance"]
        line, given = located(it, page)
        if line:
            allergy_lines.add(line)
        ok = (line is not None) if given else name_in_text(sub, text_n)
        d = Draft(
            kind="allergy", title=sub[:1].upper() + sub[1:], occurred_at=None, status="active",
            summary=("Reaction: " + it["reaction"]) if it["reaction"] else None,
            confidence=0.85 if ok else 0.6, file_id=doc.file_id, held=bool(picture) or not ok,
            detail={**base_detail, "reaction": it["reaction"] or None,
                    "reactions": [it["reaction"]] if it["reaction"] else None,
                    "evidence": line or it.get("evidence") or None, "box": _box_for(line, page_pieces[page]), "checked": ok},
            key=fact_key("allergy", None, sub, ""),
        )
        if given and line is None:
            flag(d, "MEDIKA could not find this line on the page.")
        drafts.append(d)
        looks.append((d, page, f"Allergy: {sub}" + (f" (reaction: {it['reaction']})" if it["reaction"] else "")))

    for kind, r, page in items:
        if kind != "lab":
            continue
        name, raw_v, unit = r["name"], r["value"], r["unit"] or None
        title_r = short_title(name)
        if r.get("specimen") == "urine" and not re.search(r"(?i)\burine\b|\bur\b", name):
            # a urine dipstick "Protein" is not serum total protein: resolve tests by specimen
            if lookup(name) is not None and lookup(f"urine {name}") is None:
                name = f"Urine {name[:1].lower()}{name[1:]}"
            elif lookup(f"urine {name}") is not None:
                name = f"Urine {name[:1].lower()}{name[1:]}"
            title_r = short_title(name)
        printed_v = raw_v
        num, vtext, printed_flag = value_and_flag(raw_v)  # "6.8 H" -> 6.8, high
        raw_v = f"{num:g}" if num is not None else (vtext or raw_v)
        decimals = len(m_dec.group(1)) if num is not None and (m_dec := re.search(r"\.(\d+)", printed_v or "")) else None
        unit, unit_known = _known_unit(name, unit)
        line, given = located(r, page)
        why: list[str] = []
        r_when, printed_date, date_guess = when, None, None
        if r.get("date"):
            r_when, printed_date, state = _printed_date(r["date"], sources[page][1] or text, ref=when)
            if state == "ok" and (r_when or "")[:10] == birth:
                state = "not_found"  # the birth date, not the day of the test
            if state == "no_year":
                date_guess, r_when = r_when, None
                why.append("No year on the page; check the date.")
            elif state == "not_found":
                if when:  # the report's own date (printed in its header) applies to the row
                    r_when = when
                    why.append("The date beside this result is not on the page; MEDIKA used the report's date.")
                else:
                    date_guess = plausible(parse_when(r["date"]))  # the model's reading, offered, never saved
                    r_when = None
                    why.append("MEDIKA could not find this date on the page.")
        # The page's layout, when the page reader is there: the value's own row and column
        # decide its date and range, and say whether the value is really in that row.
        # Only when the table binds the value: a row for this test that holds it. Otherwise
        # today's line logic, so the layout can never lose or wrongly flag a value.
        row, cell = tables.bind(page_rows[page], name, raw_v) if page_rows[page] else (None, None)
        struct_box = (cell.box if cell is not None else row.box) if row is not None else None
        printed_struct = tables.row_date(row, cell) if row is not None else None
        r_when, printed_date, date_guess, why = _structure_date(printed_struct, r_when, printed_date, date_guess,
                                                                why, when)
        if tables.earlier_column(cell):
            why.append(f"This value is in the page's earlier column{f' ({printed_struct})' if printed_struct else ''}; "
                       "check it is not mixed up with the latest result.")
        sex_ = member.sex if member else None
        age_ = age_at(member.birth_date, r_when or when) if member and (r_when or when) else age
        band_ = tables.band_text(page_rows[page], name) if page_rows[page] else None
        range_cell_ = tables.range_cell(row) if row is not None else None
        rr = choose_range(band_ or (range_cell_.text if range_cell_ is not None else None) or r.get("reference_range"),
                          sex=sex_, age=age_)
        if cell is not None:
            ok = True  # the layout binds the value to this test's row
        elif given:
            ok = line is not None and value_in_text(raw_v, _norm(line))
            if line is None:
                why.append("MEDIKA could not find this line on the page.")
            elif not value_in_text(raw_v, _norm(line)):
                why.append("This value is not on the line it came from; check it against the original.")
        else:
            ok = value_in_text(raw_v, text_n) and name_in_text(name, text_n) and unit_plausible(unit or "", text_n)
            old = _reason_for_result(picture, ocr_rows, text_n, name, raw_v, title_r)
            if old:
                why.append(old)
        if implausible(title_r, num, unit):
            why.append("This value is far outside what is usual for this test; check it against the original.")
            ok = False
        age_r = age_at(member.birth_date, r_when or when or _date.today().isoformat()) if member else None
        if (age_r is not None and age_r < 18 and (rr.low is not None or rr.high is not None)
                and not _child_band(rr.band) and (rr.band or ADULT_RANGES.search(sources[page][1] or text))):
            # A child is never compared with a range that is not labelled for children or
            # their age: MEDIKA's own table gives the child's range, or there is none.
            from medika.db.labcatalog import typical_range

            info = lookup(name)
            lo, hi = typical_range(info, unit, member.sex, age_r) if info else (None, None)
            rr = RefRange(lo, hi, rr.text, "child (MEDIKA's table)" if (lo is not None or hi is not None) else None)
            why.append("MEDIKA used a child's range for this." if rr.band else
                       "The printed range may be for adults, so MEDIKA did not use it for a child.")
        if r.get("note"):
            why.append(f"This value looks corrected by hand; check it. The note says “{r['note']}”.")
        if unit and unit_known is False:
            why.append(f"MEDIKA does not know the unit \u201c{unit}\u201d for this test; check it against the page.")
        if num is None and printed_flag is None:
            printed_flag = text_flag(raw_v, rr.text)
        lab = lookup(name)
        code = lab.loinc if lab else None
        if lab is None and num is None and not re.fullmatch(r"(?i)[<>≤≥]?\s*[\d.,/]+|positive|negative|"
                                                             r"detected|not detected|normal|abnormal|trace|"
                                                             r"reactive|non-?reactive|[+]{1,4}", raw_v or ""):
            why.append("MEDIKA does not know this as a test result; check it is one.")
        d = Draft(
            kind="lab", title=title_r, occurred_at=r_when, value_num=num,
            value_text=None if num is not None else raw_v, unit=unit, ref_low=rr.low,
            ref_high=rr.high, ref_text=rr.text,
            flag=lab_flag(num, rr.low, rr.high, explicit=printed_flag, title=title_r, unit=unit,  # type: ignore[arg-type]
                          sex=member.sex if member else None,
                          birth_date=member.birth_date if member else None, when=r_when or when),
            code_system="LOINC" if code else None, code=code,
            confidence=(0.85 if picture else 0.9) if ok else 0.6, file_id=doc.file_id,
            held=bool(picture) or not ok,
            detail={**base_detail, "printed_name": name if name != title_r else None, "checked": ok,
                    "note": r.get("note") or None, "evidence": line or r.get("evidence") or None,
                    "range_band": rr.band, "printed_date": printed_date, "date_guess": date_guess,
                    "decimals": decimals, "specimen": r.get("specimen") or None,
                    "box": list(struct_box) if struct_box else _value_box(raw_v, line, page_pieces[page]),
                    "page": page if len(sources) > 1 else None,
                    "range_from": "band table" if band_ else ("range column" if range_cell_ is not None else None)},
            key=fact_key("lab", code, title_r, r_when or (f"printed {printed_date}" if printed_date else None),
                         num if num is not None else raw_v, unit),
        )
        for w in why:
            flag(d, w)
        drafts.append(d)
        rng = f", usual range {rr.text}" if rr.text else ""
        looks.append((d, page, f"Result: {name} = {raw_v} {unit or ''}".rstrip()
                      + f", date {r_when or printed_date or 'not given'}{rng}"))

    seen_titles = {d.title.lower() for d in drafts}
    # the names the careful read printed, before a urine test was titled "Urine …"
    seen_titles |= {short_title(x["name"]).lower() for k, x, _ in items if k == "lab"}
    if picture:  # rows only the text reader saw: kept, held, with the reason
        for key_t, o in ocr_rows.items():
            if key_t in seen_titles or key_t in cleaner.unreadable:
                continue  # the model read it, or saw the row with its value hidden
            if o.value_num is not None and _said_by_model(o, drafts):
                continue  # the same value the picture gave under a better-read name ("HbAic")
            for d in labtext.drafts_from(labtext.Parsed(header=labtext.parse_header(text), rows=[o]),
                                         confidence=0.6, ocr=True):
                d.occurred_at = when
                d.held = True
                d.detail = {**d.detail, **base_detail, "read_from": "picture"}
                flag(d, "Only the text reader saw this; the picture did not show it clearly.")
                drafts.append(d)

    for kind, m, page in items:
        if kind != "medication":
            continue
        name, strength = m["name"], m["strength"]
        if not strength:
            name, strength, _ = split_strength(name)
        title_m = tidy_med_name(name) or name
        printed = title_m
        if "/" in title_m:  # "Amoxicilina / Amoxicillin": one name, the RxNorm one
            n0 = cleaner.medicine(title_m) or next(
                (cleaner.medicine(p) for p in title_m.split("/") if cleaner.medicine(p)), None)
            if n0 is not None:
                title_m = n0.ingredient[:1].upper() + n0.ingredient[1:]
        line, given = located(m, page)
        status = m.get("status") or "taking"
        ok = (line is not None) if given else (name_in_text(title_m, text_n) or name_in_text(printed, text_n))
        norm = cleaner.medicine(title_m)
        d = Draft(
            kind="medication", title=title_m, occurred_at=when,
            status="active" if status == "taking" else "stopped",
            summary=", ".join(x for x in (strength, m.get("how_often")) if x) or None,
            code_system="RxNorm" if norm else None, code=getattr(norm, "rxcui", None),
            confidence=0.85 if ok else 0.6, file_id=doc.file_id, held=bool(picture) or not ok,
            detail={**base_detail, "dose": strength or None, "frequency": m.get("how_often") or None,
                    "printed_name": printed if printed != title_m else None, "change": m.get("change"),
                    "on_hold": True if status == "on_hold" else None,
                    "as_needed": True if m.get("as_needed") else None,
                    "evidence": line or m.get("evidence") or None, "box": _box_for(line, page_pieces[page]), "checked": ok},
            key=fact_key("medication", None, title_m, when, "document"),
        )
        if given and line is None:
            flag(d, "MEDIKA could not find this line on the page.")
        # The model decides the status from its evidence; the printed words can only ask
        # for a check when they seem to disagree.
        says_stop = _says_stop(line) if line is not None else _stopped_in_text(printed, text)
        if status == "taking" and says_stop:
            flag(d, "The page may say to stop or pause this medicine; check whether it is still being taken.")
        elif status != "taking" and (says_stop is False or (line is not None and not _beyond_name(line, m))):
            flag(d, "Check whether this medicine is still being taken.")
        if line is not None and line in allergy_lines:
            flag(d, "This line is about an allergy; check whether this medicine is being taken.")
        if status == "stopped" and line is not None and RESUME.search(line):
            flag(d, "The page may say this is only paused; check whether it is stopped or on hold.")
        if line is not None:
            med_lines.add(line)
        if picture and not given and not ok:
            flag(d, "Only found when looking at the picture; the text reader missed this line.")
        drafts.append(d)
        looks.append((d, page, f"Medicine: {printed} {strength}".rstrip() + f", {m.get('how_often') or ''}".rstrip(", ")
                      + f", status {status.replace('_', ' ')}" + (", as needed" if m.get("as_needed") else "")))

    for kind, cond, page in items:
        if kind != "condition":
            continue
        c, certainty = cond["name"], cond["certainty"]
        if certainty in ("possible", "family", "ruled_out"):
            key = {"possible": "possible_conditions", "family": "family_history", "ruled_out": "ruled_out"}[certainty]
            notes[key].append(c)  # kept on the document, never as the person's condition
            continue
        line, given = located(cond, page)
        ok = (line is not None) if given else name_in_text(c, text_n)
        d = Draft(
            kind="condition", title=c, occurred_at=when,
            status="resolved" if certainty == "history" else "active",
            confidence=0.85 if ok else 0.6, file_id=doc.file_id, held=bool(picture) or not ok,
            detail={**base_detail, "checked": ok, "certainty": certainty,
                    "evidence": line or cond.get("evidence") or None, "box": _box_for(line, page_pieces[page])},
            key=fact_key("condition", None, c, when),
        )
        if given and line is None:
            flag(d, "MEDIKA could not find this line on the page.")
        if _hedged_in_text(c, text) or (line is not None and INDICATION.match(line)):
            flag(d, "The page may only say this is possible, or what a test was for; check it.")
        if line is not None and line in med_lines:
            flag(d, "This comes from a medicine's line; check it is a health problem the person has.")
        drafts.append(d)
        looks.append((d, page, f"Condition: {c} ({'past' if certainty == 'history' else 'has it now'})"))

    for kind, v, page in items:
        if kind != "immunization":
            continue
        dose_no = re.search(r"\s*(?:#|dose\s*)?(\d)\s*$", v["name"], re.I)
        base = v["name"][: dose_no.start()].strip() if dose_no else v["name"]
        cvx = cleaner.vaccine(base) or cleaner.vaccine(v["name"])
        vname, code = (cvx if cvx else (v["name"], None))
        vwhen, vprinted, vstate = (when, None, "ok")
        if v.get("date"):
            vwhen, vprinted, vstate = _printed_date(v["date"], sources[page][1] or text, ref=when)
            if vstate != "ok":
                vwhen = None
        line, given = located(v, page)
        ok = (line is not None) if given else name_in_text(v["name"], text_n)
        d = Draft(
            kind="immunization", title=clean_text(vname), occurred_at=vwhen, status="completed",
            code_system="CVX" if code else None, code=code, confidence=0.85, file_id=doc.file_id,
            held=bool(picture) or not ok,
            detail={**base_detail, "printed_name": v["name"], "evidence": line or v.get("evidence") or None, "box": _box_for(line, page_pieces[page]),
                    "dose_number": int(dose_no.group(1)) if dose_no else None, "printed_date": vprinted},
            key=fact_key("immunization", code, clean_text(vname), vwhen or vprinted, dose_no.group(1) if dose_no else None),
        )
        if given and line is None:
            flag(d, "MEDIKA could not find this line on the page.")
        if vstate == "no_year":
            flag(d, "No year on the page; check the date.")
        elif vstate == "not_found":
            flag(d, "MEDIKA could not find this date on the page.")
        drafts.append(d)
        looks.append((d, page, f"Vaccine: {v['name']}, date {vwhen or vprinted or 'not given'}"))

    doc_type = first.get("document_type")
    taken = {d.title.lower() for d in drafts} | {_norm(x["name"]) for k, x, _ in items if k in ("lab", "medication")}
    for kind, pr, page in items:
        if kind != "procedure":
            continue
        if (doc_type in ("lab_report", "medicine_label", "prescription", "medicine_list", "vaccination_record",
                         "reading_log", "allergy_card", "imaging_report")
                or lookup(pr["name"]) is not None or cleaner.medicine(pr["name"]) is not None
                or any(t and len(t) > 3 and t in _norm(pr["name"]) for t in taken)):
            continue  # the document's own test, a lab test or a medicine: not an operation they had
        line, given = located(pr, page)
        ok = (line is not None) if given else name_in_text(pr["name"], text_n)
        pwhen, pprinted, pstate = None, None, "none"
        if pr.get("date"):
            if re.fullmatch(r"\d{4}", pr["date"]) and pr["date"] in (sources[page][1] or text):
                pprinted, pstate = pr["date"], "year"  # "appendicectomy in 2004"
            else:
                pwhen, pprinted, pstate = _printed_date(pr["date"], sources[page][1] or text, ref=when)
                if pstate != "ok":
                    pwhen = None
        d = Draft(
            kind="procedure", title=pr["name"][:1].upper() + pr["name"][1:], occurred_at=pwhen,
            status="completed", confidence=0.85 if ok else 0.6, file_id=doc.file_id,
            held=bool(picture) or not ok,
            detail={**base_detail, "evidence": line or pr.get("evidence") or None, "box": _box_for(line, page_pieces[page]), "printed_date": pprinted,
                    "checked": ok},
            key=fact_key("procedure", None, pr["name"], pwhen or pprinted),
        )
        if given and line is None:
            flag(d, "MEDIKA could not find this line on the page.")
        if pstate == "no_year":
            flag(d, "No year on the page; check the date.")
        elif pstate == "not_found":
            flag(d, "MEDIKA could not find this date on the page.")
        drafts.append(d)
        looks.append((d, page, f"Procedure or operation: {pr['name']}, date {pwhen or pprinted or 'not given'}"))

    # From a picture, the kinds that go wrong most and matter most always get their own tick:
    # every condition and procedure, and every medicine not plainly being taken.
    if picture:
        given = (member.name.split()[0] if member and member.name else "the person")
        for d in drafts:
            if d.kind == "condition":
                flag(d, f"MEDIKA thinks this is a condition {given} {'had' if d.status == 'resolved' else 'has'}. "
                        "Check the page.")
            elif d.kind == "procedure":
                flag(d, f"MEDIKA thinks this is an operation or procedure {given} had. Check the page.")
            elif d.kind == "medication" and (d.detail or {}).get("on_hold"):
                flag(d, "MEDIKA thinks this medicine is paused for now. Check the page.")
            elif d.kind == "medication" and d.status == "stopped":
                flag(d, "MEDIKA thinks this medicine was stopped. Check the page.")
            elif d.kind == "medication" and (d.detail or {}).get("as_needed"):
                flag(d, "MEDIKA thinks this medicine is taken only when needed. Check the page.")

    if picture:
        # Picture answers map one-to-one to rendered pages. Text answers come
        # from chunks which can span pages, so never use a chunk as a page.
        for draft, page, _ in looks:
            draft.detail = {**(draft.detail or {}), "source_page": page + 1}

    # The second look: the model reads the page again against what was taken from it.
    import time

    t0 = time.monotonic()
    person = "the patient"
    if member:
        bits = []  # never the name: whose page it is was settled before (one caution, not per row)
        if member.sex:
            bits.append(member.sex)
        if age is not None:
            bits.append(f"{int(age)} years old")
        person = ", ".join(bits) or "the patient"
    for page in sorted({p for _, p, _ in looks}):
        ctx.check()
        rows = [(d, words) for d, p, words in looks if p == page][:MAX_LOOK_ROWS]
        verdicts = await second_look(client, sources[page][0], sources[page][1], [w for _, w in rows], person)
        if verdicts is None:
            continue  # the second look failed: the first checks stand
        for n, (d, _) in enumerate(rows, start=1):
            v = verdicts.get(n)
            if v is None:
                continue
            d.detail = {**d.detail, "second_look": v}
            if v["verdict"] != "yes":
                said = f" The page seems to say: “{v['page_says']}”." if v.get("page_says") else ""
                lead = ("On a second look, MEDIKA read this differently" if v["verdict"] == "no"
                        else "On a second look, MEDIKA could not confirm this")
                flag(d, f"{lead}: {(v.get('why') or 'check it against the page').rstrip('.')}." + said)
    look_seconds = round(time.monotonic() - t0, 1)
    if layout:
        used = sum(o.startswith("used") for o in layout)
        log.info("import %s: page layout used on %d of %d page(s) (%s)", ctx.import_id, used, len(layout),
                 ", ".join(layout))

    review = False
    for d in drafts:
        why = reasons.get(id(d))
        if why:
            d.held = True
            d.detail = {**d.detail, "review_reason": " ".join(why), "checked": False}
        d.detail = {k: v for k, v in d.detail.items() if v is not None}
        review = review or d.held

    if picture:
        # The picture's reading replaces what the text reader put in from the same page.
        old = await asyncio.to_thread(_ocr_items, vault, ctx.import_id)
        for rid in old:
            await asyncio.to_thread(vault.delete_record, rid)
        ctx.counts = {k: v for k, v in ctx.counts.items() if k == "documents"}  # recounted below
    if drafts:
        await asyncio.to_thread(commit_drafts, ctx, drafts)
    n_results = sum(d.kind == "lab" for d in drafts)
    try:
        before = int(detail.get("results") or 0)
    except (TypeError, ValueError):
        before = 0
    named = clean_text(first.get("patient_name"))
    if named and first.get("patient_evidence") and find_evidence(first["patient_evidence"], text):
        ctx.patient_read = named  # checked once for the whole import by the queue
    patch: dict[str, Any] = {"detail": {**detail, "reading": "done",
                                        "patient_read": getattr(ctx, "patient_read", None),
                                        "results": (n_results if picture else before + n_results) or None,
                                        **{k: v or None for k, v in notes.items()},
                                        "symptoms_or_reasons": cleaner.reasons or None,
                                        "second_look_seconds": look_seconds,
                                        "layout": layout or None}}
    if summary and member:
        # Whose record this is was settled before the read: a summary never names someone else
        # (QA pass 5: "urine test result for Imani Okeke" on Rosa's record).
        from medika.importers.common import names_agree

        for other in {n for n in (getattr(ctx.patient, "name", None), named, detail.get("patient_named")) if n}:
            if names_agree(member.name, other):
                continue
            forms = {other, " ".join(reversed([w.strip() for w in other.split(",")])) if "," in other else other}
            for form in forms:
                summary = re.sub(re.escape(form), member.name.split()[0], summary, flags=re.I)
    if summary:
        patch["summary"] = summary
    generic = ("Document", "Lab results", "Photo of a document", "Scanned document", "Photo of lab results")
    if title and (doc.title in generic or re.fullmatch(r"(?i)(img|image|scan|photo|document|file)[\s_-]*\d*", doc.title or "")):
        patch["title"] = title
    if not doc.occurred_at and date:
        patch["occurred_at"] = date
    await asyncio.to_thread(vault.update_record, doc.id, RecordPatch(**patch))
    if review:
        ctx.review = True
    return True


MAX_LOOK_ROWS = 40
LOOK_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "properties": {"rows": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "properties": {"n": {"type": "integer"}, "page_says": {"type": "string", "maxLength": 160},
                       "verdict": {"type": "string", "enum": ["yes", "no", "unsure"]},
                       "why": {"type": "string", "maxLength": 160}},
        "required": ["n", "page_says", "verdict", "why"],
    }}},
    "required": ["rows"],
}
LOOK_SYSTEM = (
    "You check another reader's work on one page of a medical document. Whose page it is has "
    "already been settled: never judge the patient's name. For each numbered "
    "row, find it on the page, copy what the page says for it in 'page_says', and answer "
    "'yes' only if the row is exactly what the page says for this person: the name, value, "
    "unit and date (a value from another row or column, or a goal or reference value, is "
    "'no'), a medicine's status (taking, stopped, on hold, as needed), and whether a condition "
    "is the person's own and stated rather than possible, past, ruled out or a relative's, "
    "and a health problem at all (not an operation, a test or a reason for a medicine "
    "change). A usual range must be the one the page gives for this person's age and sex. "
    "Answer 'no' only when something in the row is wrong or belongs to something else, with "
    "the reason in 'why'; details the row leaves out (a duration, a dose, a note) are not "
    "wrong. Answer 'unsure' when you cannot see it clearly. Keep 'why' short and plain."
)


async def second_look(client: ModelClient, png: bytes | None, page_text: str, rows: list[str],
                      person: str) -> dict[int, dict[str, str]] | None:
    """The model's yes / no / unsure for each row, by row number; None when it failed."""
    if not rows:
        return {}
    listing = "\n".join(f"{n}. {w}" for n, w in enumerate(rows, start=1))
    user = f"The person: {person}.\n\nRows to check:\n{listing}"
    if png is None:
        user = f"The page:\n\n{page_text[:CHUNK_CHARS]}\n\n" + user
    msgs = [ChatMessage(role="system", content=LOOK_SYSTEM), ChatMessage(role="user", content=user)]
    try:
        res = await client.chat(msgs, json_schema=LOOK_SCHEMA, thinking=False, max_tokens=2048, temperature=0,
                                images=[png] if png is not None else None)
    except Exception:
        return None
    data = _parse(res.content)
    out: dict[int, dict[str, str]] = {}
    for r in data.get("rows") or []:
        if isinstance(r, dict) and isinstance(r.get("n"), int) and r.get("verdict") in ("yes", "no", "unsure"):
            out[r["n"]] = {"verdict": r["verdict"], "page_says": clean_text(r.get("page_says"))[:160],
                           "why": clean_text(r.get("why"))[:160]}
    return out if out else None


_TOKEN = re.compile(r"[a-z0-9]+(?:[.,]\d+)?")


def _tokens(s: str) -> set[str]:
    from medika.importers.common import latin_lookalikes

    return set(_TOKEN.findall(latin_lookalikes(s or "").lower()))


def find_evidence(evidence: str, page_text: str) -> str | None:
    """The printed line (or two or three lines, for wrapped text) that the model's quote
    points to, or None when no part of the page carries most of its words."""
    want = _tokens(evidence)
    if not want:
        return None
    lines = [ln.strip() for ln in (page_text or "").splitlines() if ln.strip()]
    best, best_cover = None, 0.0
    for span in (1, 2, 3):  # the shortest stretch that carries the quote best
        for i in range(len(lines) - span + 1):
            win = " ".join(lines[i:i + span])
            cover = len(want & _tokens(win)) / len(want)
            if cover > best_cover + 0.05:  # a longer stretch must carry clearly more of it
                best, best_cover = win, cover
    return best if best_cover >= 0.6 else None


def _says_stop(line: str | None) -> bool | None:
    """Phrase cross-check only: does this printed line seem to say to stop or pause?"""
    if line is None:
        return None
    from medika.importers.labtext import STOPPED

    return bool(STOPPED.search(line)) and not _TAPER.search(line)


def _beyond_name(line: str, m: dict) -> bool:
    """A stopped or on-hold medicine's line has words beyond its name, strength and how
    often: the instruction that stops it."""
    own = _tokens(" ".join(str(m.get(k) or "") for k in ("name", "strength", "how_often")))
    rest = [t for t in _tokens(line) - own if re.search(r"[a-z]{3}", t)]
    return len(rest) >= 2


def _reason_for_result(picture, ocr_rows, text_n, name, raw_v, title_r) -> str | None:
    """Without evidence (older answers): compare with what the text reader saw."""
    if not picture:
        return None
    o = ocr_rows.get(title_r.lower())
    if o is not None:
        seen = o.value_num if o.value_num is not None else o.value_text
        if seen is not None and parse_number(raw_v) != (o.value_num if o.value_num is not None else parse_number(seen)):
            shown = f"{seen:g}" if isinstance(seen, float) else seen
            return f"MEDIKA read {raw_v} here, but the text reader saw {shown}; check it against the picture."
        return None
    if not name_in_text(name, text_n):
        return "Only found when looking at the picture; the text reader missed this line."
    if not value_in_text(raw_v, text_n):
        return "The text reader could not read this value clearly; check it against the picture."
    return None


HEDGE_BEFORE = re.compile(r"(?i)(?:consistent with|suggest(?:s|ive of|ing)?|possible|possibly|probable|"
                          r"likely|rule out|\br/o\b|query|\?|could be|(?:cannot|can'?t|could not|unable to)\s+(?:\w+\s+){0,2}(?:be\s+)?(?:exclude[d]?|rule[d]? out)|not\s+(?:\w+\s+)?(?:be\s+)?(?:excluded|ruled out)|"
                          r"may (?:be|represent|indicate)|suspect(?:ed)?|concern(?:ing)? for|"
                          r"differential(?: diagnosis)?(?: includes)?|versus|vs\.?)\W+(?:\w+\W+){0,3}$")
# What the test was for, not what it found ("CLINICAL HISTORY: Changing pigmented lesion").
INDICATION = re.compile(r"(?i)^\W*(?:clinical (?:history|information|details|indication)|indications?|"
                        r"reason for (?:test|exam|examination|referral|biopsy|study|request)|specimen|"
                        r"provisional|working diagnosis|referral reason|history of present illness)\b")
# Cross-check only: a stopped medicine whose line speaks of starting again.
RESUME = re.compile(r"(?i)\b(?:re-?start|resume|start (?:it )?again|until|for \d+ days?|then (?:take|start))\b")
HEDGE_ANYWHERE = re.compile(r"(?i)repeat (?:\w+ )?to confirm|needs? confirm|to be confirmed|not confirmed")


def _printed_date(raw: Any, text: str, ref: str | None = None) -> tuple[str | None, str | None, str]:
    """A date the model gave, checked against the page: (date, as printed, state).
    state "ok": the page prints it with its year (the page's year wins over the model's).
    "no_year": the page prints the day without a year ("11/20"); the date returned is only
    a guess (on or before ``ref`` or today) for the review screen to offer, never saved.
    "not_found": the page does not show this date."""
    from datetime import date as _date

    t = clean_text(str(raw or ""))
    m = re.fullmatch(r"(?:\d{4}-)?(\d{1,2})[-/](\d{1,2})", t) if not re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", t) else None
    if m:
        y, mo, d = None, int(m[1]), int(m[2])
    else:
        iso = plausible(parse_when(t))
        if not iso:
            return None, None, "not_found"
        y, mo, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    names = [k for k, v in _MONTHS.items() if v == mo]
    pats = [rf"(?<![\d/])0?{mo}[/.-]0?{d}(?:[/.-](\d{{2,4}}))?(?![\d/])",
            rf"(?<!\d)0?{d}[/.-]0?{mo}[/.-](\d{{2,4}})(?!\d)",
            rf"\b(\d{{4}})[-/.]0?{mo}[-/.]0?{d}\b"]
    pats += [rf"(?i)\b{n}[a-z]*\.?[\s-]+0?{d}(?:st|nd|rd|th)?\b(?:,?[\s-]+(\d{{4}}))?" for n in names]
    pats += [rf"(?i)\b0?{d}(?:st|nd|rd|th)?[\s-]+{n}[a-z]*\.?(?:,?[\s-]+(\d{{4}}))?" for n in names]
    from medika.importers.common import fold_ocr_digits

    text = fold_ocr_digits(text)  # "Collected |1/16/2026"
    years: list[int] = []
    printed = None
    for p in pats:
        for hit in re.finditer(p, text or ""):
            printed = printed or hit[0]
            if hit.lastindex and hit[hit.lastindex]:
                yy = int(hit[hit.lastindex])
                years.append(yy + 2000 if yy < 50 else yy + 1900 if yy < 100 else yy)
    if printed is None:
        return None, None, "not_found"
    if years:
        yy = y if y in years else years[0]
        return plausible(f"{yy:04d}-{mo:02d}-{d:02d}"), printed, "ok"
    anchor = (ref or "")[:10] or _date.today().isoformat()
    guess = f"{int(anchor[:4]):04d}-{mo:02d}-{d:02d}"
    if guess > anchor:
        guess = f"{int(anchor[:4]) - 1:04d}-{mo:02d}-{d:02d}"
    return plausible(guess), printed, "no_year"


# A page that also prints adult ranges ("Male: 13.5-17.5", "Men  Women  Children under 12"):
# an unlabelled range on a child's row may be one of them.
ADULT_RANGES = re.compile(r"(?i)\b(?:adults?|men|women|males?|females?)\b\s*:?\s*[<>]?\d|"
                          r"\b(?:men|women|adults?)\b.*\bchild(?:ren)?\b")


NORMAL_WORDS = re.compile(r"(?i)^\s*(?:neg(?:ative)?|not detected|none(?: seen)?|non-?reactive|absent|"
                          r"normal|nil|within normal limits|wnl|no growth)\s*\.?$")
ABNORMAL_WORDS = re.compile(r"(?i)^\s*(?:pos(?:itive)?|detected|reactive|present|trace|small|moderate|large|"
                            r"few|many|\+{1,4}|1\+|2\+|3\+|4\+|abnormal)\b")


def text_flag(value: str | None, ref: str | None) -> str | None:
    """A word result's flag ("Nitrite Positive", "Leukocyte esterase Small"): abnormal when
    it says something was found, normal when it says nothing was; None for colours and the
    like. Never a model."""
    v = clean_text(value)
    if not v:
        return None
    if ref and clean_text(ref).lower() == v.lower():
        return "normal"
    if NORMAL_WORDS.match(v):
        return "normal"
    if ABNORMAL_WORDS.match(v):
        return "abnormal"
    return None


def _known_unit(name: str, unit: str | None) -> tuple[str | None, bool | None]:
    """(unit, known): an OCR look-alike of a unit the catalog knows for this test is read as
    that unit ("mg/dI" -> "mg/dl"); known is None when the catalog does not know the test."""
    from medika.db.labcatalog import convert, lookup

    info = lookup(name)
    if not unit or info is None or not info.unit:
        return unit, None
    def ok(u: str) -> bool:
        return convert(1.0, u, info.unit, info) is not None
    if ok(unit):
        return unit, True
    for v in (unit.replace("I", "l").replace("|", "l"), re.sub(r"(?<=[a-zA-Z/])1|1(?=[a-zA-Z])", "l", unit),
              unit.replace("0", "O"), unit.replace("u", "µ"), unit.replace("µ", "u"), unit.replace(" ", "")):
        if v != unit and ok(v):
            return v, True
    return unit, False


def _structure_date(printed: str | None, r_when: str | None, printed_date: str | None,
                    date_guess: str | None, why: list[str], page_when: str | None
                    ) -> tuple[str | None, str | None, str | None, list[str]]:
    """The table may add or correct a value's date, never remove one (lead, after the fourth
    sealed set): only a full date it found for the row (its own column's headers, spanning
    ones included, or its row label) replaces today's; a day without a year completes today's
    date when they agree, and otherwise only asks for a check."""
    if not printed:
        return r_when, printed_date, date_guess, why  # no date of its own: the page's date, as today
    d_s, p_s, st_s = _printed_date(printed, printed, ref=page_when)
    if st_s == "ok":  # a full date for this row: it decides
        return d_s, None, None, [w for w in why if "date" not in w]
    have = r_when or date_guess
    if have and d_s and have[5:10] == d_s[5:10]:
        return have, printed_date, date_guess, why  # the same day: keep today's full date
    if r_when:
        return r_when, printed_date, date_guess, [*why, f"The page shows {p_s or printed} for this value; check the date."]
    return None, p_s or printed, d_s, [*why, "No year on the page; check the date."] if not any(
        "No year" in w for w in why) else why


def _child_band(band: str | None) -> bool:
    """A printed band meant for children: "Child 6-12 y", "Children under 12", "2-6 y"."""
    from medika.importers.common import _AGE_BRACKET

    return bool(band) and bool(
        re.search(r"(?i)child|paediatric|pediatric|infant|newborn|boys?|girls?|adolescent|under\s*1[0-8]", band)
        or _AGE_BRACKET.search(band))


def _structure(png: bytes) -> tuple[list[tables.Row], list[tuple[str, tables.Box]], str]:
    """The page's table rows (when the page reader is there), Vision's text with boxes, and
    what happened with the page reader for this page."""
    from PIL import Image

    from medika.importers import ocr

    try:
        img = Image.open(io.BytesIO(png)).convert("RGB")
        pieces = ocr.text_boxes(img)
    except Exception:  # noqa: BLE001 - structure is a help, never a reason to fail a read
        pieces = []
    page, outcome = tables.read_page_outcome(png)
    try:
        rows = tables.rows_from(page, pieces)
    except Exception:  # noqa: BLE001
        log.exception("could not use the page's layout")
        return [], pieces, "page failed"
    if outcome == "used" and not rows:
        outcome = "used (no table on the page)"
    return rows, pieces, outcome


def _value_box(value: str, line: str | None, pieces: list[tuple[str, tables.Box]]) -> list[float] | None:
    """The value's own piece on its printed line, so the frame sits on the number; else the
    line's area."""
    whole = _box_for(line, pieces)
    if whole and value:
        y0, y1 = whole[1], whole[1] + whole[3]
        hit = [b for t, b in pieces if value_in_text(value, _norm(t)) and y0 - 0.005 <= b[1] + b[3] / 2 <= y1 + 0.005]
        if len(hit) == 1:
            return list(hit[0])
    return whole


def _box_for(line: str | None, pieces: list[tuple[str, tables.Box]]) -> list[float] | None:
    """Where the item's printed line is on the page (normalised, top-left origin, the page
    as shown): the Vision pieces whose words are in the line."""
    if not line or not pieces:
        return None
    want = _tokens(line)
    hit = [b for t, b in pieces if (tk := _tokens(t)) and len(tk & want) >= max(1, 0.6 * len(tk))]
    if not hit:
        return None
    box = tables.union(hit)
    return list(box) if box[2] > 0 else None


def _said_by_model(o, drafts) -> bool:
    """An OCR-only row the picture already gave under a better-read name ("HbAic" for HbA1c):
    the same value with the same unit or a similar name. Same number alone is not enough
    (Chloride 100 and Glucose 100)."""
    from difflib import SequenceMatcher

    ou, on = (o.unit or "").lower(), o.name.lower()
    return any(d.value_num == o.value_num and ((ou and ou == (d.unit or "").lower())
               or SequenceMatcher(None, on, d.title.lower()).ratio() >= 0.6)
               for d in drafts if d.value_num is not None)


def _sentences_with(name: str, text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) >= 4] or name.lower().split()[:1]
    return [sent for sent in re.split(r"(?<=[.!;])\s+|\n+", text)
            if words and all(w in sent.lower() for w in words[:2])]


def _sentence_with(name: str, text: str) -> str | None:
    found = _sentences_with(name, text)
    return found[0] if found else None


def _hedged_one(name: str, sent: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) >= 4] or name.lower().split()[:1]
    low = sent.lower()
    at = low.find(words[0])
    if HEDGE_ANYWHERE.search(sent) or INDICATION.match(sent):
        return True
    if re.match(r"\s*\?", low[at + len(words[0]):].lstrip("abcdefghijklmnopqrstuvwxyz0-9 ")[:1] or " "):
        return True  # "Asthma?"
    return bool(HEDGE_BEFORE.search(low[:at]))


def _hedged_in_text(name: str, text: str) -> bool:
    """Every sentence naming this condition only says it is possible ("consistent with
    diabetes range; repeat to confirm", "pattern suggests hypothyroidism"). The hedge has to
    come before the name ("Type 2 diabetes with possible neuropathy" is diabetes, plainly),
    and one plain mention ("Diagnosis: pneumonia") is enough to count it diagnosed."""
    family = re.compile(r"(?i)^\W*(?:family history|fhx|f/h|mother|father|mom|dad|sister|brother|"
                        r"grand(?:mother|father|parent)|aunt|uncle|sibling|parent)s?\b")
    sents = [s for s in _sentences_with(name, text) if not family.match(s)]
    return bool(sents) and all(_hedged_one(name, s) for s in sents)


_TAPER = re.compile(r"(?i)\bthen\s+(?:stop|discontinue)|\bx\s*\d+\s*(?:days?|weeks?)\b.*\bstop|until\b.*\bstop")
_STOP_FIRST = re.compile(r"(?i)^\W*(?:\d+[.)]\s*)?(?:stop(?:ped)?|discontinue[d]?|d/c|cease[d]?|hold)\b")


def _stopped_in_text(name: str, text: str) -> bool | None:
    """What the printed lines say about this medicine: True when they say to stop it
    ("Glipizide 5 mg ... STOP - low sugars", "Discontinue naproxen", a stop word wrapped onto
    the next line), False when its line is there and does not (a taper's "then stop" is not
    a stop), None when no line names it. Another medicine's line ("Naproxen ... do not take
    with apixaban") never stops this one."""
    from medika.importers.labtext import STOPPED

    first = next((w for w in re.findall(r"[a-z]+", name.lower()) if len(w) >= 4), None)
    if not first:
        return None
    lines = text.splitlines()
    seen = False
    for n, line in enumerate(lines):
        low = line.lower()
        i = low.find(first)
        if i < 0:
            continue
        lead = low[:i]
        if (_STOP_FIRST.match(lead) or re.search(r"(?i)\b(?:stop|discontinue|d/c|cease|hold)\W*$", lead)) \
                and not _TAPER.search(line):
            return True  # "STOP glipizide - low sugars", "Discontinue naproxen."
        if re.search(r"[a-z]{4,}", re.sub(r"\b(rx|#|\d+)\b", "", lead)) and not re.search(r":\s*$", lead):
            continue  # mentioned later in someone else's line ("Medicines you take: ..." is its own)
        seen = True
        m = STOPPED.search(line)
        if m and m.start() > i and not _TAPER.search(line):
            return True
        nxt = lines[n + 1] if n + 1 < len(lines) else ""
        if _STOP_FIRST.match(nxt) and not _TAPER.search(nxt):
            return True  # the stop word wrapped onto the next line
    return False if seen else None


def _ocr_items(vault, import_id: str) -> list[str]:
    """Items the first, text-only pass saved from a picture (all still held)."""
    out, cursor = [], None
    while True:
        page = vault.list_records(RecordQuery(import_id=import_id, limit=500, cursor=cursor))
        for r in page.items:
            if r.kind != "document" and (r.detail or {}).get("read_from") in (
                    "photo or scan", "document list", "tagged in the text") and getattr(r, "held", True):
                out.append(r.id)
        cursor = page.next_cursor
        if not cursor:
            return out
