"""C-CDA (R1.1, R2.0, R2.1) documents: CCDs, discharge summaries, referral notes; and zips
of them (including IHE XDM zips from patient portals).

Owner: importers. Sections are found by LOINC section code first (vendors drop or invent
template ids) and template id second. Tolerant of the usual vendor quirks: ``nullFlavor``
everywhere, names only in the narrative (``originalText/reference``), missing
``displayName`` (falls back to translations, then the narrative), odd time formats, and
"no known allergies" written as a negated entry.
"""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from medika.contracts import PatientHint
from medika.importers import safety, tagging
from medika.importers.base import BaseImporter, ImportProblem, JobContext, commit_drafts
from medika.importers.common import (
    Draft, clean_text, fact_key, hint, interp_flag, lab_flag, parse_number, parse_range,
    bp_flag_for, dose_words, frequency_words, parse_when, plausible, short_title, tidy_med_name, who,
)
from medika.importers.fhir import SYSTEMS, tidy_title

XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
MAX_XML = 64 * 1024**2

SECTION_BY_CODE = {
    "48765-2": "allergies", "10160-0": "medications", "29549-3": "medications",
    "10183-2": "medications", "75311-1": "medications", "42346-7": "medications",
    "11450-4": "problems", "11348-0": "problems", "46611-6": "problems",
    "30954-2": "results", "8716-3": "vitals", "74728-7": "vitals", "11369-6": "immunizations",
    "47519-4": "procedures", "46240-8": "encounters", "29762-2": "social",
}
SECTION_BY_TEMPLATE = {
    "2.16.840.1.113883.10.20.22.2.6": "allergies", "2.16.840.1.113883.10.20.22.2.1": "medications",
    "2.16.840.1.113883.10.20.22.2.5": "problems", "2.16.840.1.113883.10.20.22.2.3": "results",
    "2.16.840.1.113883.10.20.22.2.4": "vitals", "2.16.840.1.113883.10.20.22.2.2": "immunizations",
    "2.16.840.1.113883.10.20.22.2.7": "procedures", "2.16.840.1.113883.10.20.22.2.22": "encounters",
    "2.16.840.1.113883.10.20.22.2.17": "social",
    # C32 / CCD R1 templates
    "2.16.840.1.113883.10.20.1.2": "allergies", "2.16.840.1.113883.10.20.1.8": "medications",
    "2.16.840.1.113883.10.20.1.11": "problems", "2.16.840.1.113883.10.20.1.14": "results",
    "2.16.840.1.113883.10.20.1.16": "vitals", "2.16.840.1.113883.10.20.1.6": "immunizations",
    "2.16.840.1.113883.10.20.1.12": "procedures", "2.16.840.1.113883.10.20.1.3": "encounters",
}

# Narrative sections whose condition words are not this person's conditions, by C-CDA R2.1
# section code: what runs in the family, symptoms asked about and denied, screenings and
# vaccines due, teaching handouts and "call if" lists, goals, why the visit was booked, exam
# findings and admin. Their text is kept searchable but never tagged (D184).
NOT_TAGGED = {
    "10157-6",  # Family history
    "10187-3",  # Review of systems
    "18776-5",  # Plan of treatment (health maintenance due, orders)
    "69730-0",  # Instructions
    "8653-8",   # Hospital discharge instructions
    "61146-7",  # Goals
    "29299-5",  # Reason for visit
    "10154-3",  # Chief complaint
    "46239-0",  # Chief complaint and reason for visit
    "42349-1",  # Reason for referral
    "29545-1",  # Physical findings
    "47420-5",  # Functional status
    "10190-7",  # Mental status
    "46264-8",  # Medical equipment
    "48768-6",  # Payers
    "42348-3",  # Advance directives
    "61144-2",  # Diet and nutrition
    "85847-2",  # Care teams
}
# The record's own lists of diagnoses. When a vendor sends one as a table with no coded
# entries, its rows are read as the list they are (D184), with a status from the section.
LIST_SECTIONS = {
    "11450-4": "active",     # Problem list (a "Resolved" title or column makes a row resolved)
    "11348-0": "unknown",    # Past medical history: past, not necessarily over
    "75310-3": "active",     # Health concerns
    "11535-2": "unknown",    # Hospital discharge diagnosis
    "46241-6": "unknown",    # Hospital admission diagnosis
    "46240-8": "unknown",    # Encounters: the visit diagnoses table, dated to the visit
}
_NAME_COL = re.compile(r"(?i)\b(problem|diagnos[ie]s|condition|concern|description|name)\b")
_START_COL = re.compile(r"(?i)\b(noted|onset|date|diagnosed|start|since|entered)\b")
_END_COL = re.compile(r"(?i)\b(resolved|end|ended|stopped)\b")
_NOT_A_ROW = re.compile(r"(?i)^(none|not on file|no (known|active|current|pertinent|significant)\b|n/?a$|unknown$|"
                        r"there are no|patient has no|-+$)")


def _cell_date(text: str | None) -> str | None:
    t = (text or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", t)  # "03/2021"
    if m:
        t = f"{m.group(2)}-{int(m.group(1)):02d}"
    return plausible(parse_when(t)) if t else None


# ---------------------------------------------------------------- safe parsing


def parse_xml(data: bytes) -> ET.Element:
    """Parse a CDA without any DTD or entity processing (CDAs never need them)."""
    head = data[:4096]
    if b"<!DOCTYPE" in head or b"<!ENTITY" in data[:65536]:
        data = re.sub(rb"<!DOCTYPE[^\[>]*(\[.*?\])?\s*>", b"", data, count=1, flags=re.S)
        if b"<!ENTITY" in data[:65536]:
            raise ImportProblem("This file uses features MEDIKA does not open, for safety.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ImportProblem("This file looks damaged, so MEDIKA could not read it.") from exc
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def is_cda_head(head: bytes) -> bool:
    return b"ClinicalDocument" in head and (b"urn:hl7-org:v3" in head or b"<ClinicalDocument" in head)


# ---------------------------------------------------------------- small readers


def attr(el: ET.Element | None, name: str) -> str | None:
    if el is None:
        return None
    v = el.get(name)
    return v.strip() if v and v.strip() else None


def first(el: ET.Element | None, path: str) -> ET.Element | None:
    return None if el is None else el.find(path)


_BLOCKS = {"paragraph", "tr", "item", "caption", "list", "table", "thead", "tbody", "tfoot"}
_CELLS = {"td", "th"}


def _lines_of(el: ET.Element) -> list[str]:
    """A narrative block as lines: one per paragraph, table row and list item, cells joined
    with " | ". Kept apart so a reader never runs one row or paragraph into the next."""
    parts: list[str] = []

    def walk(e: ET.Element) -> None:
        tag = e.tag if isinstance(e.tag, str) else ""
        if tag in _BLOCKS:
            parts.append("\n")
        if tag == "br":
            parts.append("\n")
        if e.text:
            parts.append(e.text)
        for c in e:
            walk(c)
            if isinstance(c.tag, str) and c.tag in _CELLS:
                parts.append(" | ")
            if c.tail:
                parts.append(c.tail)
        if tag in _BLOCKS:
            parts.append("\n")

    walk(el)
    out = []
    for ln in "".join(parts).split("\n"):
        ln = clean_text(ln).strip(" |")
        if ln:
            out.append(ln)
    return out


class Narrative:
    """ID -> text map for one section's narrative block (resolves originalText references)."""

    def __init__(self, section: ET.Element) -> None:
        self.by_id: dict[str, str] = {}
        txt = section.find("text")
        self.el = txt
        if txt is not None:
            for el in txt.iter():
                i = el.get("ID") or el.get("id")
                if i:
                    self.by_id[i] = clean_text("".join(el.itertext()))
        self.text = clean_text(" ".join(txt.itertext())) if txt is not None else ""

    @property
    def lines(self) -> list[str]:
        return _lines_of(self.el) if self.el is not None else []

    def table_rows(self) -> Iterator[tuple[list[str], list[str]]]:
        """(header cells, row cells) of each table row, header in lower case."""
        if self.el is None:
            return
        for table in self.el.iter("table"):
            rows = list(table.iter("tr"))
            if not rows:
                continue
            head_tr = next((r for r in rows if r.find("th") is not None), None)
            head = ([clean_text("".join(c.itertext())).lower() for c in head_tr if c.tag in _CELLS]
                    if head_tr is not None else [])
            for r in rows:
                if r is head_tr:
                    continue
                cells = [clean_text("".join(c.itertext())) for c in r if c.tag in _CELLS]
                if any(cells):
                    yield head, cells

    def list_items(self) -> list[str]:
        if self.el is None:
            return []
        return [t for it in self.el.iter("item") if (t := clean_text("".join(it.itertext())))]

    def ref(self, el: ET.Element | None) -> str | None:
        if el is None:
            return None
        r = el.find("reference")
        if r is not None and (v := r.get("value")):
            return self.by_id.get(v.lstrip("#")) or None
        t = clean_text("".join(el.itertext()))
        return t or None


def code_of(el: ET.Element | None, nar: Narrative | None = None) -> tuple[str | None, str | None, str | None]:
    """(system label, code, display) of a CD/CE/code element, with translation and narrative
    fallbacks."""
    if el is None:
        return None, None, None
    system = SYSTEMS.get(f"urn:oid:{el.get('codeSystem')}") if el.get("codeSystem") else None
    code = attr(el, "code")
    disp = attr(el, "displayName")
    if not disp:
        ot = el.find("originalText")
        if ot is not None:
            disp = nar.ref(ot) if nar else clean_text("".join(ot.itertext())) or None
    for tr in el.findall("translation"):
        tsys = SYSTEMS.get(f"urn:oid:{tr.get('codeSystem')}") if tr.get("codeSystem") else None
        if not disp and attr(tr, "displayName"):
            disp = attr(tr, "displayName")
        if (not code or el.get("nullFlavor")) and attr(tr, "code"):
            code, system = attr(tr, "code"), tsys
    if el.get("nullFlavor") and not disp:
        return None, None, None
    return system, code, tidy_title(disp) if disp else None


def time_of(el: ET.Element | None) -> tuple[str | None, str | None]:
    """(start, end) of an effectiveTime: @value, or low/high, or center."""
    if el is None:
        return None, None
    if attr(el, "value"):
        return plausible(parse_when(el.get("value"))), None
    lo, hi = el.find("low"), el.find("high")
    start = plausible(parse_when(attr(lo, "value"))) if lo is not None else None
    end = plausible(parse_when(attr(hi, "value"))) if hi is not None else None
    if start is None and (c := el.find("center")) is not None:
        start = plausible(parse_when(attr(c, "value")))
    return start, end


def eff_times(el: ET.Element) -> tuple[str | None, str | None]:
    for et in el.findall("effectiveTime"):
        t = et.get(XSI_TYPE) or ""
        if "PIVL" in t or "EIVL" in t:
            continue
        s, e = time_of(et)
        if s or e:
            return s, e
    return None, None


def value_of(el: ET.Element | None, nar: Narrative | None) -> tuple[float | None, str | None, str | None]:
    """(number, text, unit) of an observation's value."""
    if el is None:
        return None, None, None
    t = (el.get(XSI_TYPE) or "").split(":")[-1].upper()
    if t in ("PQ", "INT", "REAL", "MO") or (t == "" and el.get("unit")):
        raw = attr(el, "value")
        n = parse_number(raw)
        unit = attr(el, "unit")
        if unit in ("1", "{none}"):
            unit = None
        if n is None and raw:
            return None, raw, unit
        return n, None, unit
    if t in ("CD", "CE", "CO", "CV"):
        _, code, disp = code_of(el, nar)
        return None, disp or code, None
    if t == "IVL_PQ":
        lo, hi = el.find("low"), el.find("high")
        txt = f"{attr(lo, 'value') or ''}-{attr(hi, 'value') or ''}"
        return None, txt, attr(lo, "unit") or attr(hi, "unit")
    if t in ("ST", "ED", "") or True:
        txt = nar.ref(el) if nar else clean_text("".join(el.itertext()))
        return None, txt or attr(el, "value"), None


def person_name_el(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    given = " ".join(clean_text(g.text) for g in el.findall("given") if g.text)
    fam = " ".join(clean_text(f.text) for f in el.findall("family") if f.text)
    full = " ".join(x for x in (given, fam) if x)
    return full or clean_text("".join(el.itertext())) or None


def _status(el: ET.Element | None) -> str | None:
    return attr(first(el, "statusCode"), "code")


# ---------------------------------------------------------------- mapping


@dataclass
class CdaResult:
    drafts: list[Draft] = field(default_factory=list)
    patient: PatientHint | None = None
    title: str | None = None
    when: str | None = None
    visit_when: str | None = None  # the visit the document is about (never its print date)
    author: str | None = None
    text: str = ""
    sections: list[str] = field(default_factory=list)
    free_text: list[str] = field(default_factory=list)  # narrative sections with no entries
    # (section title, section code, lines) of each clinician's narrative that may be tagged
    notes: list[tuple[str | None, str | None, str]] = field(default_factory=list)
    listed: list[Draft] = field(default_factory=list)  # rows of the record's own lists (tables)


class CdaMapper:
    def __init__(self, root: ET.Element, *, sex: str | None = None, birth_date: str | None = None) -> None:
        self.root = root
        self.sex = sex
        self.birth = birth_date
        self.out = CdaResult()

    def run(self) -> CdaResult:
        r = self.root
        pat = r.find("recordTarget/patientRole/patient")
        if pat is not None:
            self.out.patient = hint(person_name_el(pat.find("name")),
                                    attr(pat.find("birthTime"), "value"),
                                    attr(pat.find("administrativeGenderCode"), "code"))
        self.out.title = clean_text(r.findtext("title")) or None
        self.out.when = plausible(parse_when(attr(r.find("effectiveTime"), "value")))
        self.out.visit_when = self.visit_date(r)
        org = r.find("custodian/assignedCustodian/representedCustodianOrganization/name")
        auth_org = r.find("author/assignedAuthor/representedOrganization/name")
        self.out.author = clean_text("".join((org if org is not None else auth_org).itertext())) if (
            org is not None or auth_org is not None) else None
        texts: list[str] = []
        for sec in r.iter("section"):
            kind = self.section_kind(sec)
            nar = Narrative(sec)
            title = clean_text(sec.findtext("title"))
            if nar.text:
                texts.append(f"{title}\n{nar.text}" if title else nar.text)
            code = attr(sec.find("code"), "code")
            has_entries = bool(sec.findall("entry"))
            if not has_entries and code in LIST_SECTIONS and nar.text:
                rows = self.listed_rows(nar, code, title)
                self.out.listed += rows
                if not rows and code != "46240-8":
                    self._note(title, code, nar)  # a list written as prose: read like a note
            if kind is None:
                if nar.text and not has_entries and code not in NOT_TAGGED and code not in LIST_SECTIONS:
                    self._note(title, code, nar)
                continue
            self.out.sections.append(kind)
            for entry in sec.findall("entry"):
                try:
                    getattr(self, f"s_{kind}")(entry, nar)
                except (TypeError, ValueError, AttributeError):
                    continue
        self.out.text = "\n\n".join(texts)
        return self.out

    @staticmethod
    def visit_date(r: ET.Element) -> str | None:
        """The day of the visit a document is about: its encounter's time, else a service
        event of one day. Never the document's own time, which for a portal download is the
        day it was downloaded (owner: every suggestion was dated the download date)."""
        enc = r.find("componentOf/encompassingEncounter/effectiveTime")
        if enc is not None:
            start, _ = time_of(enc)
            if start:
                return start
        ev = r.find("documentationOf/serviceEvent/effectiveTime")
        if ev is not None:
            start, end = time_of(ev)
            if start and (not end or end[:10] == start[:10]):
                return start
        return None

    def _note(self, title: str | None, code: str | None, nar: Narrative) -> None:
        text = "\n".join(nar.lines)
        if text:
            self.out.free_text.append(text)
            self.out.notes.append((title or None, code, text))

    def listed_rows(self, nar: Narrative, code: str, title: str | None) -> list[Draft]:
        """The rows of a list section sent as a table (or a bulleted list): one condition per
        row, named by the problem/diagnosis column. Tables without such a column (an
        encounter's date, place and clinician) are not lists of conditions."""
        resolved_section = bool(re.search(r"(?i)\bresolved|inactive|past\b", title or ""))
        status = "resolved" if resolved_section and code == "11450-4" else LIST_SECTIONS[code]
        visit = code == "46240-8"
        out: list[Draft] = []
        seen: set[str] = set()

        def add(name: str, start: str | None, end: str | None) -> None:
            name = tidy_title(re.sub(r"\s*-\s*Primary$", "", name, flags=re.I).strip(" -,;"))
            if not name or _NOT_A_ROW.search(name) or len(name) > 120 or name.lower() in seen:
                return
            seen.add(name.lower())
            st = "resolved" if end else status
            when = start or (self.out.visit_when if visit else None)
            out.append(Draft(
                kind="condition", title=name, occurred_at=when, ended_at=end, status=st,  # type: ignore[arg-type]
                detail={"read_from": "the record's list", "section": title},
                key=fact_key("condition", None, name, when),
            ))

        for head, cells in nar.table_rows():
            col = next((i for i, h in enumerate(head) if _NAME_COL.search(h)), None)
            if col is None or col >= len(cells):
                continue
            if visit and "diagnos" not in head[col]:
                continue
            sc = next((i for i, h in enumerate(head) if i != col and _START_COL.search(h)), None)
            ec = next((i for i, h in enumerate(head) if i != col and _END_COL.search(h)), None)
            start = _cell_date(cells[sc]) if sc is not None and sc < len(cells) else None
            end = _cell_date(cells[ec]) if ec is not None and ec < len(cells) else None
            add(cells[col], start, end)
        if not out and not visit and nar.el is not None and nar.el.find(".//table") is None:
            for item in nar.list_items():
                add(item, None, None)
        return out

    @staticmethod
    def section_kind(sec: ET.Element) -> str | None:
        code = attr(sec.find("code"), "code")
        if code in SECTION_BY_CODE:
            return SECTION_BY_CODE[code]
        for t in sec.findall("templateId"):
            root = t.get("root") or ""
            if root in SECTION_BY_TEMPLATE:
                return SECTION_BY_TEMPLATE[root]
        return None

    def add(self, d: Draft) -> None:
        self.out.drafts.append(d)

    # -- results and vitals share the observation reader
    def _observations(self, entry: ET.Element) -> Iterator[ET.Element]:
        for org in entry.findall("organizer"):
            for comp in org.findall("component"):
                obs = comp.find("observation")
                if obs is not None:
                    yield obs
        for obs in entry.findall("observation"):
            yield obs

    def _obs(self, entry: ET.Element, nar: Narrative, kind: str) -> None:
        panel = None
        org = entry.find("organizer")
        if org is not None:
            panel = code_of(org.find("code"), nar)[2]
        pending: dict[str, tuple] = {}
        for obs in self._observations(entry):
            if obs.get("negationInd") == "true" or obs.get("nullFlavor"):
                continue
            system, code, title = code_of(obs.find("code"), nar)
            if not title:
                title = code
            if not title:
                continue
            when, _ = eff_times(obs)
            if when is None and org is not None:
                when, _ = eff_times(org)
            v, vt, unit = value_of(obs.find("value"), nar)
            if v is None and vt is None:
                continue
            lo = hi = None
            rtxt = None
            rr = obs.find("referenceRange/observationRange")
            if rr is not None:
                rv = rr.find("value")
                if rv is not None:
                    lo = parse_number(attr(rv.find("low"), "value"))
                    hi = parse_number(attr(rv.find("high"), "value"))
                rtxt = clean_text("".join(rr.findtext("text") or "")) or None
                if rtxt and lo is None and hi is None:
                    pr = parse_range(rtxt)
                    lo, hi = pr.low, pr.high
                if rtxt is None and (lo is not None or hi is not None):
                    rtxt = f"{lo:g}-{hi:g}" if lo is not None and hi is not None else (
                        f">={lo:g}" if lo is not None else f"<={hi:g}")
            explicit = interp_flag(attr(obs.find("interpretationCode"), "code"))
            k = kind
            if code in ("8480-6", "8462-4"):
                pending[code] = (when, v, obs)
                continue
            title = short_title(title, code)
            if vt is not None and len(vt) > 300:
                # A whole report in a result's value (pathology, imaging): keep it as a document.
                self.add(Draft(
                    kind="document", title=title.title() if title.isupper() else title,
                    summary=clean_text(vt)[:400], occurred_at=when, status="completed",
                    search_text=vt[:60_000], detail={"panel": panel},
                    key=fact_key("document", code, title, when, vt[:200]),
                ))
                continue
            self.add(Draft(
                kind=k, title=title, occurred_at=when, code_system=system, code=code,  # type: ignore[arg-type]
                value_num=v, value_text=vt, unit=unit, ref_low=lo, ref_high=hi, ref_text=rtxt,
                flag=lab_flag(v, lo, hi, explicit=explicit, title=title, code=code, unit=unit, kind=k, sex=self.sex,
                                birth_date=self.birth, when=when),
                detail={"panel": panel},
                key=fact_key(k, code, title, when, v if v is not None else vt, unit),
            ))
        if "8480-6" in pending or "8462-4" in pending:
            s = pending.get("8480-6", (None, None))[1]
            d = pending.get("8462-4", (None, None))[1]
            when = (pending.get("8480-6") or pending.get("8462-4"))[0]
            text = f"{s:g}/{d:g}" if s is not None and d is not None else None
            self.add(Draft(
                kind="vital", title="Blood pressure", code_system="LOINC", code="85354-9",
                occurred_at=when, value_num=s, value_text=text, unit="mmHg",
                flag=bp_flag_for(s, d, birth_date=self.birth, when=when),
                detail={"systolic": s, "diastolic": d},
                key=fact_key("vital", "85354-9", "Blood pressure", when, text),
            ))

    def s_results(self, entry: ET.Element, nar: Narrative) -> None:
        self._obs(entry, nar, "lab")

    def s_vitals(self, entry: ET.Element, nar: Narrative) -> None:
        self._obs(entry, nar, "vital")

    def s_problems(self, entry: ET.Element, nar: Narrative) -> None:
        act = entry.find("act")
        if act is not None and act.get("nullFlavor"):
            return  # "Not on file"
        obs_list = act.findall("entryRelationship/observation") if act is not None else entry.findall("observation")
        for obs in obs_list:
            if obs.get("negationInd") == "true" or obs.get("nullFlavor") or _support(obs):
                continue
            val = obs.find("value")
            system, code, title = code_of(val, nar)
            if not title:
                _, _, title = code_of(obs.find("code"), nar)
                if title and title.lower() in ("problem", "diagnosis", "condition", "complaint", "finding"):
                    title = nar.ref(obs.find("text")) if obs.find("text") is not None else None
            if not title:
                continue
            start, end = eff_times(obs)
            if start is None and act is not None:
                start, end = eff_times(act)
            st = None
            for er in obs.findall("entryRelationship/observation"):
                if attr(er.find("code"), "code") == "33999-4":
                    st = (code_of(er.find("value"), nar)[2] or "").lower()
            status = ("resolved" if (st and ("resolved" in st or "inactive" in st)) or end
                      else "active")
            if _status(act) == "completed" and not st and end:
                status = "resolved"
            self.add(Draft(
                kind="condition", title=title, occurred_at=start, ended_at=end, status=status,  # type: ignore[arg-type]
                code_system=system, code=code, key=fact_key("condition", code, title, start),
            ))

    def s_allergies(self, entry: ET.Element, nar: Narrative) -> None:
        act = entry.find("act")
        if act is not None and act.get("nullFlavor"):
            return
        obs_list = act.findall("entryRelationship/observation") if act is not None else entry.findall("observation")
        for obs in obs_list:
            if obs.get("negationInd") == "true" or obs.get("nullFlavor") or _support(obs):
                continue  # "No known allergies", or a severity/status/reaction helper
            pe = obs.find("participant/participantRole/playingEntity")
            system, code, title = code_of(pe.find("code") if pe is not None else None, nar)
            if not title and pe is not None:
                title = clean_text(pe.findtext("name")) or None
            if not title:
                system, code, title = code_of(obs.find("value"), nar)
                if title and title.lower() in ("allergy to substance", "drug allergy", "food allergy",
                                               "propensity to adverse reactions"):
                    title = None
            if not title:
                continue
            reactions, severity = [], None
            for er in obs.findall("entryRelationship"):
                o = er.find("observation")
                if o is None:
                    continue
                c = attr(o.find("code"), "code")
                if er.get("typeCode") == "MFST" or any(
                    t.get("root") == "2.16.840.1.113883.10.20.22.4.9" for t in o.findall("templateId")
                ):
                    r = code_of(o.find("value"), nar)[2]
                    if r:
                        reactions.append(r)
                    for er2 in o.findall("entryRelationship/observation"):
                        if attr(er2.find("code"), "code") == "SEV":
                            severity = code_of(er2.find("value"), nar)[2]
                elif c == "SEV":
                    severity = code_of(o.find("value"), nar)[2]
            start, end = eff_times(obs)
            status = "resolved" if end else "active"
            self.add(Draft(
                kind="allergy", title=title, status=status, occurred_at=start,  # type: ignore[arg-type]
                code_system=system, code=code,
                summary=("Reaction: " + ", ".join(dict.fromkeys(reactions))) if reactions else None,
                detail={"reactions": list(dict.fromkeys(reactions)) or None, "severity": severity},
                key=fact_key("allergy", code, title, ""),
            ))

    def _consumable(self, sa: ET.Element, nar: Narrative) -> tuple[str | None, str | None, str | None]:
        mm = sa.find("consumable/manufacturedProduct/manufacturedMaterial")
        if mm is None:
            mm = sa.find("consumable/manufacturedProduct/manufacturedLabeledDrug")
        if mm is None:
            return None, None, None
        system, code, title = code_of(mm.find("code"), nar)
        if not title:
            title = clean_text(mm.findtext("name")) or None
        return system, code, title

    def s_medications(self, entry: ET.Element, nar: Narrative) -> None:
        for sa in entry.findall("substanceAdministration"):
            if sa.get("negationInd") == "true" or sa.get("nullFlavor"):
                continue
            system, code, title = self._consumable(sa, nar)
            title = tidy_med_name(title)
            if not title:
                continue
            start, end = eff_times(sa)
            freq = None
            for et in sa.findall("effectiveTime"):
                if "PIVL" in (et.get(XSI_TYPE) or ""):
                    p = et.find("period")
                    if p is not None and attr(p, "value"):
                        freq = frequency_words(1, attr(p, "value"), attr(p, "unit")) or \
                            f"every {attr(p, 'value')} {attr(p, 'unit') or ''}".strip()
            dose = sa.find("doseQuantity")
            dose_txt = None
            if dose is not None and attr(dose, "value"):
                u = attr(dose, "unit")
                dose_txt = dose_words(attr(dose, "value"), u)
            route = code_of(sa.find("routeCode"), nar)[2]
            sig = nar.ref(sa.find("text")) if sa.find("text") is not None else None
            st = (_status(sa) or "").lower()
            status = ("active" if st in ("active", "new", "held") or (st == "" and not end)
                      else "completed" if st == "completed" else "stopped" if st in ("aborted", "cancelled", "suspended", "nullified") else "unknown")
            if st == "completed" and not end:
                status = "completed"
            summary = ", ".join(x for x in (dose_txt, freq, route) if x) or sig
            self.add(Draft(
                kind="medication", title=title, summary=summary, occurred_at=start, ended_at=end,
                status=status, code_system=system, code=code,  # type: ignore[arg-type]
                detail={"dose": dose_txt, "frequency": freq, "route": route, "instructions": sig},
                key=fact_key("medication", code, title, start, "ccda"),
            ))

    def s_immunizations(self, entry: ET.Element, nar: Narrative) -> None:
        for sa in entry.findall("substanceAdministration"):
            if sa.get("negationInd") == "true" or sa.get("moodCode") == "INT":
                continue
            system, code, title = self._consumable(sa, nar)
            if not title:
                continue
            when, _ = eff_times(sa)
            lot = clean_text(sa.findtext("consumable/manufacturedProduct/manufacturedMaterial/lotNumberText")) or None
            self.add(Draft(
                kind="immunization", title=title, occurred_at=when, status="completed",
                code_system=system, code=code, detail={"lot": lot},
                key=fact_key("immunization", code, title, when),
            ))

    def s_procedures(self, entry: ET.Element, nar: Narrative) -> None:
        for tag in ("procedure", "act", "observation"):
            for p in entry.findall(tag):
                if p.get("moodCode") not in (None, "EVN") or p.get("negationInd") == "true":
                    continue
                system, code, title = code_of(p.find("code"), nar)
                if not title:
                    continue
                when, end = eff_times(p)
                self.add(Draft(
                    kind="procedure", title=title, occurred_at=when, ended_at=end, status="completed",
                    code_system=system, code=code, key=fact_key("procedure", code, title, when),
                ))

    def s_encounters(self, entry: ET.Element, nar: Narrative) -> None:
        for enc in entry.findall("encounter"):
            system, code, title = code_of(enc.find("code"), nar)
            when, end = eff_times(enc)
            reasons = []
            for o in enc.iter("observation"):
                r = code_of(o.find("value"), nar)[2]
                if r:
                    reasons.append(r)
            who = person_name_el(enc.find("performer/assignedEntity/assignedPerson/name"))
            place_el = enc.find("participant/participantRole/playingEntity/name")
            place = clean_text("".join(place_el.itertext())) if place_el is not None else None
            title = title or "Visit"
            reason = ", ".join(dict.fromkeys(reasons)) or None
            self.add(Draft(
                kind="encounter", title=title, occurred_at=when, ended_at=end, status="completed",
                code_system=system, code=code, summary=f"Reason: {reason}" if reason else None,
                provider=" · ".join(x for x in (who, place) if x) or None,
                detail={"reason": reason, "clinician": who, "place": place},
                key=fact_key("encounter", None, title, when),
            ))

    def s_social(self, entry: ET.Element, nar: Narrative) -> None:
        for obs in entry.findall("observation"):
            system, code, title = code_of(obs.find("code"), nar)
            v, vt, unit = value_of(obs.find("value"), nar)
            if not title or (v is None and not vt):
                continue
            if title.lower() in ("assertion",):
                title = "Smoking status"
            when, _ = eff_times(obs)
            val = vt if vt is not None else f"{v:g} {unit or ''}".strip()
            self.add(Draft(
                kind="note", title=title, summary=f"{title}: {val}", occurred_at=when,
                code_system=system, code=code, value_text=vt, value_num=v, unit=unit,
                key=fact_key("note", code, title, None, val),
            ))


_SUPPORT_TEMPLATES = {
    "2.16.840.1.113883.10.20.22.4.8",  # severity
    "2.16.840.1.113883.10.20.22.4.9",  # reaction
    "2.16.840.1.113883.10.20.22.4.28",  # allergy status
    "2.16.840.1.113883.10.20.22.4.6",  # problem status
    "2.16.840.1.113883.10.20.22.4.5",  # health status
    "2.16.840.1.113883.10.20.22.4.31",  # age observation
}


def _support(obs: ET.Element) -> bool:
    if any(t.get("root") in _SUPPORT_TEMPLATES for t in obs.findall("templateId")):
        return True
    return attr(obs.find("code"), "code") in ("SEV", "33999-4", "445584004", "11323-3")


def check_targets(files: Iterable[tuple[str, bytes]]) -> PatientHint | None:
    """Check each recordTarget in the package before saving its first entry."""
    from medika.importers.identity import PatientCheck

    check = PatientCheck()
    for _, data in files:
        for role in parse_xml(data).findall("recordTarget/patientRole"):
            for identifier in role.findall("id"):
                check.identifier(attr(identifier, "root"), attr(identifier, "extension"))
            for pat in role.findall("patient"):
                check.observe(hint(person_name_el(pat.find("name")), attr(pat.find("birthTime"), "value"),
                                   attr(pat.find("administrativeGenderCode"), "code")))
    return check.patient


def map_cda(data: bytes, *, sex: str | None = None, birth_date: str | None = None) -> CdaResult:
    if len(data) > MAX_XML:
        raise ImportProblem("This record file is too large for MEDIKA to read.")
    root = parse_xml(data)
    if root.tag != "ClinicalDocument":
        raise ImportProblem("This XML file is not a health record MEDIKA knows how to read.")
    return CdaMapper(root, sex=sex, birth_date=birth_date).run()


def document_draft(res: CdaResult, file_sha: str | None) -> Draft:
    """The document itself, so the original sits on the timeline and its text is searchable."""
    title = res.title or "Health summary"
    if re.search(r"(?i)c-?cda|ccd\b|r2\.1|:|\d", title):
        title = "Health summary"  # "C-CDA R2.1 Patient Record: Dan465 ..." is format talk, not a title
    author = res.author
    if author and author.isupper():
        author = " ".join(w if len(w) <= 3 and w.isalpha() and w not in ("THE", "AND") else w.capitalize()
                          for w in author.split())
    if author and author.lower() not in title.lower():
        title = f"{title} from {author}"
    counts: dict[str, int] = {}
    for d in res.drafts:
        counts[d.kind] = counts.get(d.kind, 0) + 1
    return Draft(
        kind="document", title=title, occurred_at=res.when, status="completed",
        provider=res.author, search_text=res.text[:60_000],
        summary=None, detail={"format": "C-CDA", "sections": sorted(set(res.sections))},
        key=f"document|{file_sha}" if file_sha else fact_key("document", None, title, res.when),
    )


def iter_cda_files(path: Path) -> Iterator[tuple[str, bytes]]:
    """(name, bytes) of each CDA in a file, folder or zip."""
    if path.is_dir():
        for p in safety.walk_folder(path):
            if p.suffix.lower() == ".xml":
                with open(p, "rb") as f:
                    if is_cda_head(f.read(16384)):
                        yield p.name, p.read_bytes()
        return
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic == b"PK\x03\x04":
        zf = safety.open_zip(path)
        with zf:
            for e in safety.entries(zf):
                if (e.name.lower().endswith(".xml") and not _xdm_wrapping(e.name)
                        and is_cda_head(safety.head_of_entry(zf, e, 16384))):
                    yield e.basename, safety.read_entry(zf, e, MAX_XML)
        return
    yield path.name, path.read_bytes()


class CcdaImporter(BaseImporter):
    name = "ccda"
    source = "ccda"

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            return 0.0
        try:
            with open(path, "rb") as f:
                head = f.read(16384)
        except OSError:
            return 0.0
        if head[:4] == b"PK\x03\x04":
            return sniff_zip(path)
        if is_cda_head(head):
            return 0.95
        return 0.0

    def identify(self, path: Path) -> PatientHint | None:
        return check_targets(iter_cda_files(path))

    async def run(self, ctx: JobContext) -> None:
        import hashlib

        ctx.progress(0.05, "Reading your records…", force=True)
        w = who(ctx.vault, ctx.member_id)

        def work() -> int:
            n = 0
            files = list(iter_cda_files(ctx.path))
            if not files:
                raise ImportProblem("MEDIKA could not find a health record in this file.")
            ctx.patient = check_targets(files)
            # What the person already has, and what any document of this download lists: a
            # mention in a note is not news when the record lists it anywhere (a portal's 37
            # documents must not each propose "Asthma" again). So every document is read
            # first, and notes are tagged after (D184).
            known: list[str] = _known_facts(ctx)
            notes: list[tuple[CdaResult, str | None]] = []
            for i, (name, data) in enumerate(files):
                ctx.check()
                res = map_cda(data, sex=w.sex, birth_date=w.birth_date)
                if ctx.patient is None:
                    ctx.patient = res.patient
                sha = hashlib.sha256(data).hexdigest()
                # The CDA itself is the stored original when it is the dropped file; a CDA
                # inside a zip is stored as its own file so it can be opened on its own.
                fid = ctx.file_id
                if len(files) > 1 or ctx.path.suffix.lower() == ".zip" or ctx.path.is_dir():
                    fref = ctx.vault.add_file(data, original_name=name, mime="application/xml", kind="ccda")
                    fid = fref.id
                    ctx.vault.set_file_text(fid, res.text[:200_000])
                elif fid:
                    ctx.vault.set_file_text(fid, res.text[:200_000])
                doc = document_draft(res, sha)
                doc.file_id = fid
                ctx.title = ctx.title or doc.title
                known += [d.title for d in res.drafts if d.kind in ("condition", "medication")]
                listed = []
                for d in res.listed:  # the record's own list, once per condition for the download
                    if not any(tagging.same_fact("condition", d.title, k) for k in known):
                        listed.append(d)
                        known.append(d.title)
                commit_drafts(ctx, [doc, *res.drafts, *listed])
                n += len(res.drafts) + len(listed)
                if res.notes:
                    notes.append((res, fid))
                ctx.progress(0.1 + 0.6 * (i + 1) / len(files), "Reading your records…")
            # Dated visit notes first, so a suggestion carries the date of a visit it was said
            # at rather than none (the whole-record summary has no visit).
            notes.sort(key=lambda x: (x[0].visit_when is None, x[0].visit_when or ""))
            for j, (res, fid) in enumerate(notes):
                ctx.check()
                tagged: list[Draft] = []
                for title, code, text in res.notes:
                    # Suggestions beside a finished import (L13), dated to the visit or not at all
                    found = tagging.propose_sync(
                        ctx, text, when=res.visit_when, file_id=fid, existing=list(known), section=title,
                        section_code=code, suggest=True,
                        not_names=[res.title, res.author, document_draft(res, None).title])
                    known += [d.title for d in found]
                    tagged += found
                if tagged:
                    commit_drafts(ctx, tagged)
                ctx.progress(0.7 + 0.25 * (j + 1) / len(notes), "Reading the notes…")
            store_package_pdfs(ctx)
            return n

        await asyncio.to_thread(work)


def _known_facts(ctx: JobContext) -> list[str]:
    """Titles of the conditions and medicines the person already has (never held ones)."""
    if not ctx.member_id:
        return []
    from medika.contracts import RecordQuery

    out: list[str] = []
    try:
        for kind in ("condition", "medication"):
            cursor = None
            while True:
                page = ctx.vault.list_records(RecordQuery(member_id=ctx.member_id, kinds=[kind], held=False,
                                                          limit=500, cursor=cursor))
                out += [r.title for r in page.items]
                cursor = page.next_cursor
                if not cursor:
                    break
    except Exception:  # noqa: BLE001 - only a hint for the tagger
        return out
    return out


def _is_xdm(names: list[str]) -> bool:
    return any("ihe_xdm/" in n.lower() for n in names)


def iter_package_pdfs(path: Path) -> Iterator[tuple[str, bytes]]:
    """The printable PDFs that come beside the structured documents of one download: an
    Epic XDM's "! My Health Summary.PDF", Oracle Health's "PDF plus C-CDA", an athena or
    NextGen zip's summary. They repeat the structured record, so they are kept as documents
    and never read for results (they would count the same facts twice)."""
    if path.is_dir():
        files = list(safety.walk_folder(path))
        rels = [f.relative_to(path).as_posix() for f in files]
        cdas = [r for f, r in zip(files, rels, strict=True) if r.lower().endswith(".xml")
                and is_cda_head(f.read_bytes()[:16384])]
        for f, r in zip(files, rels, strict=True):
            if r.lower().endswith(".pdf") and is_copy_beside(cdas, r):
                yield f.name, f.read_bytes()
        return
    with open(path, "rb") as fh:
        if fh.read(4) != b"PK\x03\x04":
            return
    zf = safety.open_zip(path)
    with zf:
        items = safety.entries(zf)
        cdas = [e.name for e in items if e.name.lower().endswith(".xml") and not _xdm_wrapping(e.name)
                and is_cda_head(safety.head_of_entry(zf, e, 16384))]
        for e in items:
            if e.name.lower().endswith(".pdf") and is_copy_beside(cdas, e.name):
                yield e.basename, safety.read_entry(zf, e)


def store_package_pdfs(ctx: JobContext) -> None:
    """Keep a portal download's summary PDF as a document (text searchable, a preview) but
    do not read results out of it: it repeats the structured record already imported."""
    import hashlib
    import re

    from medika.importers import pdf as pdfmod

    drafts = []
    for name, data in iter_package_pdfs(ctx.path):
        ctx.check()
        fref = ctx.vault.add_file(data, original_name=name, mime="application/pdf", kind="pdf")
        try:
            text = pdfmod.quick_text(data)
        except Exception:
            text = ""
        if text.strip():
            ctx.vault.set_file_text(fref.id, text[:500_000])
        png = pdfmod.render_preview(data)
        if png:
            ctx.vault.set_file_preview(fref.id, png)
        title = re.sub(r"\.pdf$", "", name, flags=re.I).strip(" !_-") or "Health summary"
        drafts.append(Draft(
            kind="document", title=title, status="completed", file_id=fref.id,
            summary="A printable copy of the health record in this download.",
            search_text=text[:60_000] or None, detail={"copy_of_structured_record": True},
            key="document|" + hashlib.sha256(data).hexdigest(),
        ))
    if drafts:
        commit_drafts(ctx, drafts)


def sniff_zip(path: Path) -> float:
    try:
        zf = safety.open_zip(path)
    except ImportProblem:
        return 0.0
    with zf:
        try:
            items = safety.entries(zf)
        except ImportProblem:
            return 0.0
        xmls = [e for e in items if e.name.lower().endswith(".xml") and not _xdm_wrapping(e.name)]
        heads = [e for e in xmls[:50] if is_cda_head(safety.head_of_entry(zf, e, 16384))]
        if not heads:
            return 0.0
        # Everything else is the portal's wrapping (XDM metadata, stylesheets, readme, a
        # viewer page) or, in an XDM download, the printable copy of the same record. In an
        # XDM download every document XML is part of the one record, even one whose first
        # bytes are a long comment: the download stays one import, never a row per document.
        xdm = _is_xdm([e.name for e in items])
        cdas = [e for e in xmls if "ihe_xdm/" in e.name.lower()] if xdm else heads
        if xdm and len({_xdm_person(e.name) for e in cdas}) > 1:
            return 0.0  # several people's records (a proxy's download): one import per person
        others = [e for e in items if e not in cdas and not _xdm_wrapping(e.name)
                  and not skipped_quietly(e.name) and not viewer_asset(e.name)
                  and not copy_of_document([c.name for c in cdas], e.name)
                  and not e.name.lower().endswith((".htm", ".html"))
                  and not (e.name.lower().endswith(".pdf") and is_copy_beside([c.name for c in cdas], e.name))]
        return 0.85 if not others else 0.0


# Files that come with a download but are not records: viewers and their parts, installers,
# autorun files, stylesheets, icons, the Mac's and Windows's own droppings. Skipped quietly
# wherever they are (portal zips, imaging discs, unzipped folders).
SKIP_EXT = (".exe", ".dll", ".inf", ".ini", ".ico", ".js", ".css", ".bat", ".cmd", ".sh", ".jar", ".cfg",
            ".lic", ".plist", ".xsl", ".xslt", ".url", ".lnk", ".sys", ".msi", ".dmg", ".pkg", ".com",
            ".so", ".dylib", ".class", ".manifest", ".cab", ".swf", ".woff", ".woff2", ".ttf", ".otf")
SKIP_NAMES = {"thumbs.db", ".ds_store", "desktop.ini", "autorun.inf", "autorun.ini", "icon\r"}


def _xdm_person(name: str) -> str:
    """The submission-set folder under IHE_XDM: Epic names one per person ("ALEX1", "SAM1")."""
    low = name.replace("\\", "/")
    i = low.lower().find("ihe_xdm/")
    rest = low[i + 8:] if i >= 0 else low
    return rest.split("/", 1)[0] if "/" in rest else ""


def copy_of_document(cda_paths: list[str], path: str) -> bool:
    """FollowMyHealth's full export keeps an .html and a .txt copy of each C-CDA beside it
    with the same name (yourphr issue #1088), and writes "Content not available" .txt
    placeholders: neither is a record of its own."""
    low = path.replace("\\", "/").lower()
    if not low.endswith((".html", ".htm", ".txt")):
        return False
    stem = low.rsplit(".", 1)[0]
    return any(c.replace("\\", "/").lower().rsplit(".", 1)[0] == stem for c in cda_paths)


def is_copy_beside(cda_paths: list[str], pdf_path: str) -> bool:
    """A PDF is the printable copy of the structured record when it sits in the folder of
    one of the C-CDA documents, or (an XDM download) in the folder that holds IHE_XDM. A lab
    PDF elsewhere in a family zip is its own record."""
    d = pdf_path.replace("\\", "/").lower().rsplit("/", 1)[0] if "/" in pdf_path else ""
    for c in cda_paths:
        cd = c.replace("\\", "/").lower().rsplit("/", 1)[0] if "/" in c else ""
        if cd == d:
            return True
        if "ihe_xdm/" in cd:
            outer = cd.split("ihe_xdm/")[0].rstrip("/")  # the folder holding IHE_XDM
            # the PDF beside IHE_XDM, or above it (Epic's 2015 layout put IHE_XDM inside
            # MachineReadable_XDMFormat/ and "My Health Summary.pdf" at the top; maisa-parser)
            if d == outer or d == "" or outer.startswith(d + "/"):
                return True
    return False


def viewer_asset(name: str) -> bool:
    """Epic's current summary zip ships its INDEX.HTM viewer's pictures and stylesheets in
    HTML/IMAGES/*.png and HTML/STYLE/*.css (care-coordinator, mychartMarkdown listings):
    never photos to read."""
    parts = name.replace("\\", "/").lower().split("/")[:-1]
    return "html" in parts


def skipped_quietly(name: str) -> bool:
    low = name.replace("\\", "/").lower()
    parts = low.split("/")
    base = parts[-1]
    if base in SKIP_NAMES or base.startswith("._") or low.endswith(SKIP_EXT):
        return True
    if any(p == "__macosx" or p.endswith(".app") for p in parts[:-1]):
        return True
    return bool(re.fullmatch(r"read ?me[^/]*\.(txt|rtf|md)|license[^/]*\.(txt|rtf)|licence[^/]*\.txt", base))


def _xdm_wrapping(name: str) -> bool:
    low = name.lower()
    base = low.rsplit("/", 1)[-1]
    return (base in ("metadata.xml", "index.htm", "index.html", "readme.txt", "cda.xsl")
            or low.endswith((".xsl", ".xslt", ".css", ".js", ".gif", ".png", ".jpg", ".htm", ".html", ".txt"))
            and "ihe_xdm" in low or low.endswith((".xsl", ".xslt", ".css")))
