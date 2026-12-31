"""Reading results out of report text without a model: US lab layouts (Quest, Labcorp and
the generic "name, result, flag, units, range" table most hospital labs print), the header
facts (patient, birth date, collection date), and the lists in a discharge summary.

Owner: importers. Pure functions over text. The text comes from a PDF's text layer in
layout mode, or from OCR lines rebuilt with wide gaps between columns (``ocr.py``), so
cells are separated by two or more spaces either way.

Every row is checked before it is kept: a plausible test name, a result, and a unit or a
reference range. Anything doubtful is left for the clerk model (``clerk.py``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from medika.importers.common import (
    Draft, clean_text, fact_key, hint, interp_flag, lab_flag, parse_number, parse_range,
    parse_when, plausible, short_title,
)

_DECIMAL = r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\d*,\d{1,2}|\.\d+)"
VALUE = rf"(?:(?:[<>]=?|[≤≥])\s*)?{_DECIMAL}"
_VALUE_UNIT = re.compile(rf"(?P<value>{VALUE})\s+(?P<unit>\S+)")
FLAG_WORDS = {
    "H": "high", "L": "low", "HH": "critical_high", "LL": "critical_low", "A": "abnormal",
    "AA": "abnormal", "HIGH": "high", "LOW": "low", "ABNORMAL": "abnormal", "ABN": "abnormal",
    "CRITICAL HIGH": "critical_high", "CRITICAL LOW": "critical_low", "CRIT": "abnormal",
    "CRITICAL": "abnormal", "H*": "high", "L*": "low", "*": "abnormal", "!": "abnormal",
}
_VALUE_CELL = re.compile(rf"^(?P<v>{VALUE})\s*(?P<f>HH|LL|H\*?|L\*?|AA|A|High|Low|Abnormal|Critical(?: High| Low)?|\*|!)?$", re.I)
_FLAG_CELL = re.compile(r"^(HH|LL|H|L|AA|A|High|Low|Abnormal|Critical(?: High| Low)?)$", re.I)
_RANGE_CORE = re.compile(
    rf"(?:[<>]=?|≤|≥)\s*(?:OR\s*=\s*)?{_DECIMAL}(?![\d.,])|"
    rf"(?<![\d.,]){_DECIMAL}\s*(?:-|–|to)\s*{_DECIMAL}(?![\d.,])", re.I)
_DATE_CELL = re.compile(r"^(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})$")
_HISTORY_HEADER = re.compile(
    r"\bcurrent\s+result(?:\s+(?:(?:and|&)\s+)?flag)?\s+(?:previous|prior)\s+result"
    r"\s+(?:(?:and|&)\s+)?date\s*units?\b", re.I)
_LABCODE = re.compile(r"\s+(?:\d{2}|[A-Z]{2}\d?)$")
QUALITATIVE = {
    "negative", "positive", "not detected", "detected", "reactive", "non-reactive",
    "nonreactive", "normal", "abnormal", "clear", "cloudy", "hazy", "yellow", "amber",
    "straw", "none seen", "few", "rare", "trace", "moderate", "large", "small", "absent",
    "present", "see note", "indeterminate", "equivocal", "pending",
}
UNIT_RE = re.compile(
    r"^(?:%|[a-zA-Zµμ][a-zA-Z0-9µμ/\^\*\.\(\)%{}\-]*(?:/[a-zA-Z0-9\.\^\*µμ{}]+)*|x10E\d/u?L|"
    r"x?10\^?\*?E?\d+/[a-zA-Z]+|10\*\d/[a-zA-Z]+)$")
KNOWN_UNITS = {
    "mg/dl", "g/dl", "mmol/l", "meq/l", "u/l", "iu/l", "ng/ml", "pg/ml", "ng/dl", "ug/dl",
    "mcg/dl", "miu/l", "uiu/ml", "miu/ml", "%", "fl", "pg", "x10e3/ul", "x10e6/ul", "10^3/ul",
    "10^6/ul", "thousand/ul", "million/ul", "k/ul", "m/ul", "cells/ul", "/ul", "ml/min/1.73",
    "ml/min/1.73m2", "mg/l", "g/l", "umol/l", "nmol/l", "pmol/l", "mm/hr", "mm/h", "sec",
    "seconds", "ratio", "index", "mosm/kg", "mg/g", "mg/24h", "ug/l", "mcg/l", "u/ml",
    "mg/g creat", "ng/ml rbc", "titer", "copies/ml", "iu/ml", "kg/m2", "mmhg", "bpm", "/hpf",
    "/lpf", "ug/ml", "mcg/ml", "ng/l", "mlu/ml", "mu/l", "ml/min", "nmol/min/ml", "units/l",
    "x10^9/l", "x10^12/l", "10*3/ul", "10*6/ul", "s", "ph", "g/24h", "mg/dl (calc)",
}
NOISE_NAMES = re.compile(
    r"^(page|phone|fax|tel|dob|date|patient|account|acct|specimen|collected|received|reported|"
    r"client|physician|provider|ordering|npi|age|sex|gender|id|mrn|address|suite|ste|lab|"
    r"report|status|final|comment|note|order|requisition|fasting|time|total pages|printed|"
    r"result|test name|tests? ordered|reference|units?|flag|in range|out of range|current|"
    r"previous|copy|director|clia|ph:|po box|street|city|insurance|medical director)\b", re.I)


@dataclass
class LabRow:
    name: str
    value_num: float | None
    value_text: str | None
    unit: str | None
    low: float | None
    high: float | None
    ref_text: str | None
    flag: str | None
    raw: str
    panel: str | None = None
    page: int | None = None
    review_reason: str | None = None
    previous: Previous | None = None


@dataclass(frozen=True)
class Previous:
    value: str
    date: str


@dataclass
class Header:
    vendor: str | None = None  # "quest" | "labcorp" | None
    patient: str | None = None
    birth_date: str | None = None
    sex: str | None = None
    collected: str | None = None
    reported: str | None = None
    ordering: str | None = None
    kind: str | None = None  # "lab" | "discharge" | None


@dataclass
class Parsed:
    header: Header
    rows: list[LabRow] = field(default_factory=list)
    medications: list[str] = field(default_factory=list)
    diagnoses: list[str] = field(default_factory=list)
    page_headers: dict[int, Header] = field(default_factory=dict)
    allergies: list[tuple[str, str]] = field(default_factory=list)  # (substance, reaction)


# ---------------------------------------------------------------- header facts


def _grab(text: str, *labels: str, span: int = 60) -> str | None:
    for lab in labels:
        m = re.search(rf"(?im)\b{lab}\s*[:#]?\s*(.{{1,{span}}}?)(?:\s{{2,}}|$|\|)", text)
        if m and clean_text(m[1]):
            return clean_text(m[1])
    return None


_NOT_A_NAME = re.compile(
    r"(?i)information|report|summary|profile|record|medication|list|history|chart|results|details|"
    r"instructions|education|portal|copy")


# A field label is never a name ("Date of birth", "DOB", "Sex", "Collected", "Ordered by").
_LABEL_WORD = (r"(?:date|of|birth|dob|d\.o\.b|sex|gender|age|collected|received|reported|printed|ordered|by|"
               r"patient|name|mrn|id|account|phone|address|physician|provider|doctor|specimen|time|visit|"
               r"result|results|units?|flag|reference|range|test|clinician|referred|female|male)")
_ONLY_LABELS = re.compile(rf"(?i){_LABEL_WORD}(?:[\s/,&-]+{_LABEL_WORD})*")


def _patient_names(text: str, *, explicit_only: bool = False) -> Iterator[str]:
    """A name only from a labelled field: "Patient: …", "Name: …", "Patient Name: …" (the
    label followed by a colon, or alone at the start of a line with a wide gap after it), or
    the line under Quest's and Labcorp's "Patient
    Information". A title line ("New Patient Health Questionnaire", "PATIENT MEDICATION
    PROFILE") has no colon after the label, so it is never taken as a name."""
    def under(label: str) -> list[str]:
        # a label then a colon ("Patient: …"), or a label alone at the start of a line with a
        # wide gap after it, as in a two-column block ("Patient   Elena Rivera")
        out = [clean_text(m[1]) for m in re.finditer(rf"(?im){label}\s*[:#]\s*(.{{1,120}}?)(?:\s{{2,}}|$|\|)", text)]
        out += [clean_text(m[1]) for m in re.finditer(
            rf"(?im)^\W*{label}(?:\s{{2,}}|\t)\s*(.{{1,120}}?)(?:\s{{2,}}|$|\|)", text)]
        return out

    cands = under(r"\bPatient Name") + under(r"\bPatient")
    cands += [m[1] for m in re.finditer(
        r"(?im)^\s*Patient (?:Information|Details)\b.*\n\s*([A-Z][A-Za-z'\-]+,\s*[A-Z][A-Za-z'\-]+(?:\s+[A-Z]\b)?)",
        text)]
    # "OSEI, HARRIET DOB 04/02/1958": a name labelled by the birth date that follows it
    cands += [m[1] for m in re.finditer(
        r"(?m)^\W*([A-Z][A-Za-z'\-]+,\s*[A-Z][A-Za-z'\-]+(?:\s+[A-Z]\.?)?)\s+(?:DOB|D\.O\.B\.?|Date of birth|Born)\b",
        text)]
    if not explicit_only:
        cands += under(r"(?<!Test )(?<!Drug )(?<!Product )(?<!Brand )(?<!Generic )\bName")
    for name in cands:
        if not name:
            continue
        name = re.split(r"(?i)\s+(?:DOB|Date of Birth|Date|Born|Fecha|Age|Sex|MRN|ID|Gender|Patient ID|"
                        r"Collected|Received|Printed)\b|\s+/\s+|\s+\|", name)[0].strip(" ,:")
        if (re.search(r"[A-Za-z]{2}", name) and not _NOT_A_NAME.search(name) and len(name.split()) <= 5
                and not _ONLY_LABELS.fullmatch(name.strip(" .:"))
                and not re.search(r"\d|^(?:ID|MRN|#)\b", name)):
            yield name


def parse_header(text: str) -> Header:
    h = Header()
    low = text.lower()
    if "quest diagnostics" in low or "questdiagnostics" in low:
        h.vendor = "quest"
    elif "labcorp" in low or "laboratory corporation of america" in low:
        h.vendor = "labcorp"
    if re.search(r"(?i)discharge summary|discharge instructions|hospital course", text):
        h.kind = "discharge"
    h.patient = next(_patient_names(text), None)
    from medika.importers.common import fold_ocr_digits

    text = fold_ocr_digits(text)  # dates below: "Collected |1/16/2026" is 11/16/2026
    dob = _grab(text, r"DOB", r"Date of Birth", r"Birth Date", span=20)
    if dob:
        m = re.search(r"\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}", dob)
        h.birth_date = (parse_when(m[0]) or "")[:10] or None if m else None
    sex = _grab(text, r"Sex", r"Gender", span=10)
    if sex:
        s = sex.strip().lower()[:1]
        h.sex = {"f": "female", "m": "male"}.get(s)
    for labels, attr in (
        ((r"Date Collected", r"Collection Date", r"Collected", r"Date/Time Collected", r"Specimen Collected",
          r"Date of visit", r"Visit date", r"Date of service"), "collected"),
        ((r"Date Reported", r"Report Date", r"Reported", r"Date of Report", r"Final Report Date"), "reported"),
        ((r"Discharge Date", r"Date of Discharge"), "reported"),
        ((r"Admission Date", r"Date of Admission"), "collected"),
    ):
        if getattr(h, attr):
            continue
        v = _grab(text, *labels, span=30)
        if v:
            m = re.search(r"\d{1,2}/\d{1,2}/\d{2,4}(?:\s+\d{1,2}:\d{2}(?:\s*[AP]M)?)?|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}", v)
            if m:
                setattr(h, attr, plausible(parse_when(m[0])))
    if not (h.collected or h.reported):
        # a page dated by a bare "Date" field ("Date   12/03/2026", "Date: 12/03/2026") at the
        # start of a line; never "Date of birth"
        m = re.search(r"(?im)^\W*(?:date|dated|visit|seen on)(?!\s+of\b)\s*(?::|\s{2,}|\t)\s*"
                      r"(\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4})", text)
        if m:
            h.reported = plausible(parse_when(m[1]))
    if not (h.collected or h.reported):
        # a letter dated on a line of its own near the top ("November 25, 2026")
        for line in text.splitlines()[:10]:
            t = line.strip().rstrip(".")
            if re.fullmatch(r"(?:[A-Za-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [A-Za-z]{3,9},? \d{4}|"
                            r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})", t):
                h.reported = plausible(parse_when(t))
                if h.reported:
                    break
    h.ordering = _grab(text, r"Ordering Physician", r"Ordering Provider", r"Attending", span=40)
    if h.kind is None and h.vendor:
        h.kind = "lab"
    return h


# ---------------------------------------------------------------- lab rows


def _cells(line: str) -> list[str]:
    out = []
    for c in re.split(r"\s{2,}|\t|\s\|\s", line.strip()):
        # OCR leaves stray marks: "•High", "6.1 .", "0-99."
        # In ".5" and ",5" the punctuation is part of the number.
        c = re.sub(r"^[•·*;:\s]+(?=[A-Za-z<>≤≥\d.,])", "", c.strip())
        c = re.sub(r"(?<=[\dA-Za-z%)])\s*[.,:;•·]+$", "", c)
        if c:
            out.append(c)
    return out


def _unit_ok(u: str | None) -> bool:
    if not u:
        return False
    from medika.db.labcatalog import norm_unit

    n = u.strip().lower().replace("µ", "u").replace("μ", "u")
    return n in KNOWN_UNITS or norm_unit(u) in KNOWN_UNITS or bool(re.fullmatch(r"[a-z]{1,5}/[a-z0-9.]{1,8}", n))


_OCR_UNITS = {"ulu/ml": "uIU/mL", "uiu/ml": "uIU/mL", "mlu/l": "mIU/L", "miu/l": "mIU/L",
              "mg/dl": "mg/dL", "x10e3/ul": "x10E3/uL", "x10e6/ul": "x10E6/uL"}


def fix_unit(u: str | None) -> str | None:
    if not u:
        return u
    return _OCR_UNITS.get(u.lower(), u) if u.lower() in ("ulu/ml", "mlu/l") else u


def _split_range_unit(cell: str) -> tuple[str | None, str | None]:
    """'<200 mg/dL (calc)' -> ('<200', 'mg/dL'); '65-99 mg/dL' -> ('65-99', 'mg/dL');
    '> OR = 40 mg/dL' -> ('>=40', 'mg/dL')."""
    c = re.sub(r"\((?:calc|calculated|fasting)\)", "", cell, flags=re.I).strip()
    c = re.sub(r"(?i)([<>])\s*OR\s*=\s*", r"\1=", c)
    m = _RANGE_CORE.search(c)
    if not m:
        return None, (c if _unit_ok(c) else None)
    rng = re.sub(r"\s+", "", m[0]).replace("–", "-")
    rest = (c[: m.start()] + " " + c[m.end():]).strip()
    unit = rest if rest and _unit_ok(rest) else None
    if unit is None and rest:
        first_tok = rest.split()[0]  # "% of total Hgb" -> "%"
        unit = first_tok if _unit_ok(first_tok) else None
    return rng, unit


def _row_from_cells(cells: list[str], raw: str) -> LabRow | None:
    if len(cells) < 2:
        return None
    name = _LABCODE.sub("", cells[0]).strip(" .:")
    if len(re.findall(r"[A-Za-z]", name)) < 2 or NOISE_NAMES.match(name) or len(name) > 70:
        return None
    if re.search(r"\d{3}-\d{3}-\d{4}|\(\d{3}\)", raw):
        return None  # phone numbers
    value = vtext = unit = rng = None
    flag = reason = None
    seen_value = False
    for i, c in enumerate(cells[1:], 1):
        # Some exports print the value and unit together in the result cell.
        pair = _VALUE_UNIT.fullmatch(c) if i == 1 else None
        if pair and _unit_ok(pair["unit"]):
            c, unit = pair["value"], pair["unit"]
        m = _VALUE_CELL.match(c)
        nxt = cells[i + 1] if i + 1 < len(cells) else ""
        if m and not seen_value and (rng is not None or _DATE_CELL.match(nxt) or re.fullmatch(r"0\d", c)):
            # after the range, before a date (a previous result), or a lab code like "01":
            # never the current result
            if _DATE_CELL.match(nxt):
                break  # the current result is missing from this row; do not guess
            continue
        if m and not seen_value:
            # Labcorp prints "previous result  date" after the current one: only the first counts
            seen_value = True
            raw_v = m["v"].replace(" ", "")
            if re.fullmatch(r"\d{1,3},\d{3}", raw_v):
                vtext = raw_v
                reason = "The comma could separate decimals or thousands. Check the value on the report."
            elif raw_v[0] in "<>≤≥":
                vtext = raw_v
            elif re.fullmatch(r"\d*,\d{1,2}", raw_v):
                value = parse_number(raw_v.replace(",", "."))
            else:
                value = parse_number(raw_v)
            if m["f"]:
                flag = FLAG_WORDS.get(m["f"].upper())
            continue
        if not seen_value and c.lower() in QUALITATIVE:
            seen_value = True
            vtext = c
            continue
        if _DATE_CELL.match(c) or (seen_value and _VALUE_CELL.match(c) and i + 1 < len(cells) and _DATE_CELL.match(cells[i + 1])):
            continue
        if _FLAG_CELL.match(c) and seen_value and flag is None:
            flag = FLAG_WORDS.get(c.upper())
            continue
        if re.fullmatch(r"\d{2}|[A-Z]{2}\d?", c) and i == len(cells) - 1:
            continue  # performing-lab code at the end of the row
        r, u = _split_range_unit(c)
        if r and rng is None:
            rng = r
            unit = unit or u
            continue
        if u and unit is None and seen_value:
            unit = u
            continue
        if c.lower() in QUALITATIVE and rng is None:
            rng = c  # "Negative" as the reference for a qualitative test
    if not seen_value:
        return None
    if value is None and vtext is None:
        return None
    if value is not None and rng is None and unit is None:
        return None  # a bare number next to words is not a result
    rr = parse_range(rng) if rng else None
    return LabRow(
        name=name, value_num=value, value_text=vtext, unit=fix_unit(unit),
        low=rr.low if rr else None, high=rr.high if rr else None,
        ref_text=rr.text if rr else None, flag=flag, raw=raw, review_reason=reason,
    )


_SINGLE = re.compile(
    rf"^(?P<name>[A-Za-z][A-Za-z0-9 ,()/\-.+'%]*?[A-Za-z)%])\s+(?P<v>{VALUE})\s*"
    r"(?P<f>HH|LL|High|Low|H|L|A)?\s+(?P<rest>.*?(?:\d[\d.,]*\s*(?:-|–)\s*\d[\d.,]*|[<>]=?\s*\d[\d.,]*).*)$")


def _row_single_spaced(line: str) -> LabRow | None:
    m = _SINGLE.match(line.strip())
    if not m:
        return None
    rest = m["rest"]
    unit_cell = None
    rng, u = _split_range_unit(rest)
    if u is None:
        um = re.match(r"^(\S+)\s+", rest)
        if um and _unit_ok(um[1]):
            unit_cell = um[1]
            rng, _ = _split_range_unit(rest[um.end():])
    cells = [m["name"], m["v"] + (f" {m['f']}" if m["f"] else "")]
    if unit_cell:
        cells.append(unit_cell)
    cells.append((rng or "") + (f" {u}" if u else ""))
    return _row_from_cells([c for c in cells if c.strip()], line)


def is_panel_header(line: str) -> bool:
    s = line.strip()
    s_nocount = re.sub(r"\s*\(\d{1,2}\)\s*$", "", s)  # "Comp. Metabolic Panel (14)"
    if s_nocount != s and re.search(r"(?i)panel|profile|count", s_nocount):
        s = s_nocount
    if not s or len(s) > 80 or re.search(r"\d", s):
        return False
    letters = re.sub(r"[^A-Za-z]", "", s)
    return len(letters) >= 4 and (s.isupper() or bool(re.search(r"(?i)\bpanel\b|\bprofile\b|\bcount\b|\bcbc\b", s))) and len(_cells(s)) == 1


def _history_row(cells: list[str], line: str) -> LabRow | None:
    """A two-result line under the explicit current/previous/units header.

    Remove the earlier cells before reading the current result. Its flag,
    a leading lab code and the date must never slide into another column.
    A missing current value is not evidence of a current test.
    """
    dates = [i for i, c in enumerate(cells) if _DATE_CELL.fullmatch(c)]
    if not dates:
        return _row_from_cells(cells, line)
    if len(dates) != 1:
        return None
    i = dates[0]
    if i < 3 or i + 1 >= len(cells) or not _unit_ok(cells[i + 1]):
        return None
    if not _VALUE_CELL.fullmatch(cells[1]) or re.fullmatch(r"0\d", cells[1]):
        return None
    # Only a single current value and its optional separate flag may
    # precede the earlier result. Never guess across a broken column.
    if i != 3 and not (i == 4 and _FLAG_CELL.fullmatch(cells[2])):
        return None
    if not _VALUE_CELL.fullmatch(cells[i - 1]):
        return None
    row = _row_from_cells(cells[:i - 1] + cells[i + 1:], line)
    if row and row.unit and not row.review_reason:
        row.previous = Previous(cells[i - 1], cells[i])
    return row


def parse_rows(text: str) -> list[LabRow]:
    rows: list[LabRow] = []
    panel: str | None = None
    # Split on form feeds first. splitlines() would silently discard them.
    for page, section in enumerate(text.split("\f"), 1):
        history = False
        for line in section.splitlines():
            if not line.strip():
                continue
            if _HISTORY_HEADER.search(line):
                history = True
                continue
            if re.match(r"(?i)^\s*(?:test|analyte|component)\b.*\b(?:results?|units?|range)\b", line):
                history = False
            if is_panel_header(line):
                history = False
                panel = re.sub(r"\s*\(\d{1,2}\)$", "", clean_text(line))
                panel = panel.title() if panel.isupper() else panel
                continue
            cont = re.match(r"(?i)^\s*reference range\s*:\s*(.+)$", line)
            if cont and rows and rows[-1].page == page and rows[-1].low is None and rows[-1].high is None:
                rr = parse_range(cont[1])
                if rr.low is not None or rr.high is not None:
                    prev = rows[-1]
                    prev.low, prev.high, prev.ref_text = rr.low, rr.high, rr.text
                continue
            cells = _cells(line)
            row = _history_row(cells, line) if history else _row_from_cells(cells, line)
            if row is None and len(cells) < 3 and not history:
                row = _row_single_spaced(line)
            if row is not None:
                row.panel, row.page = panel, page
                rows.append(row)
    return rows


# ---------------------------------------------------------------- discharge summaries


_SECTION = re.compile(r"(?im)^\s*([A-Z][A-Za-z /&]{3,50}?)\s*:?\s*$")
_MED_LINE = re.compile(r"(?i)\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?|iu|%|meq|puffs?|tablets?|capsules?)\b")


def parse_lists(text: str) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """(medications, diagnoses, allergies) from headed lists in a summary or letter."""
    meds: list[str] = []
    dx: list[str] = []
    allergies: list[tuple[str, str]] = []
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        head = re.match(r"^([A-Z][A-Za-z /&()]{3,60}?)\s*:\s*(.*)$", line)
        heading = None
        rest = ""
        if head and re.fullmatch(r"(?i)(principal|primary|secondary|other|additional)( diagnos[ie]s)?", head[1].strip()):
            head = None  # "Principal: pneumonia" is an item of the list, not a new heading
        if head and len(head[1].split()) <= 6:
            heading, rest = head[1].lower(), head[2]
        elif _SECTION.match(line) and len(line.split()) <= 6 and not re.search(r"\d", line):
            heading = line.rstrip(":").lower()
        if heading is not None:
            if "medication" in heading and not re.search(r"stop|discontinu|held|hold", heading):
                current = "meds"
            elif "diagnos" in heading or "problem" in heading:
                current = "dx"
            elif "allerg" in heading:
                current = "allergy"
            else:
                current = None
            if not rest:
                continue
            line = rest
        if current is None:
            continue
        item = re.sub(r"^\s*(?:[-•*·]|\d{1,2}[.)])\s*", "", line).strip()
        item = re.sub(r"(?i)^(principal|primary|secondary)\s*(diagnosis)?\s*:\s*", "", item)
        if not item or len(item) > 160:
            continue
        if current == "meds":
            if _MED_LINE.search(item) or re.search(r"(?i)\b(daily|twice|once|by mouth|at bedtime|as needed|inhal)", item):
                meds.append(item)
        elif current == "dx":
            if re.search(r"[A-Za-z]{3}", item) and len(item.split()) <= 14:
                dx.append(item)
        elif current == "allergy":
            if re.search(r"(?i)no known", item):
                current = None
                continue
            # "Penicillin - hives, throat swelling": the substance, then its reaction
            m = re.match(r"^(?P<s>[^:()\-–]+?)\s*(?:\s[-–]\s|:|\((?=.*\)))\s*(?P<r>.+)$", item)
            if m and len(m["s"].split()) <= 6:
                r = m["r"].strip()
                r = r[:-1].strip() if r.endswith(")") and "(" not in r else r  # "Sulfa drugs (hives)"
                allergies.append((m["s"].strip(), r[1:-1].strip() if r.startswith("(") and r.endswith(")") else r))
                continue
            for a in re.split(r"[;,]", item):
                a = a.strip()
                if a and len(a.split()) <= 6:
                    allergies.append((a, ""))
    return meds, dx, allergies


# "STOP - low sugars", "Discontinued", "D/C": the medicine is stopped. Not "stop if a rash
# appears" or "do not take with alcohol" (instructions for a medicine that continues).
STOPPED = re.compile(
    r"(?i)(?:\bstop(?:ped)?\b(?!\s+(?:if|when|taking\s+if))|\bdiscontinue[d]?\b|\bd/c\b|\bceased?\b|"
    r"\b(?:do not|don'?t|no longer)\s+take\b(?!\s+(?:with|more|it with|on an empty|at the same|together|"
    r"if|alongside|within))|\bleave\s+(?:this|it|these)(?:\s+one)?\s+out\b|\bhold\b(?!\s+(?:if|when|for\s+(?:sbp|bp|pulse|hr)))|"
    r"\bpause[d]?\b|\bnot\s+to\s+be\s+taken\b).*$")


def med_name(item: str) -> str:
    """'Metformin 500 mg by mouth twice daily' -> 'Metformin 500 mg'."""
    m = _MED_LINE.search(item)
    if m:
        return clean_text(item[: m.end()])
    return clean_text(re.split(r"(?i)\s+(?:by mouth|daily|twice|once|every|take)\b", item)[0])


# ---------------------------------------------------------------- the whole thing



_DATE_TOKEN = r"(?:\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4})"
_DOB = re.compile(rf"(?i)\b(?:D\.?O\.?B\.?|Date of birth|Birth date)\s*[:#]?\s*({_DATE_TOKEN})\b")
_COLLECTION = re.compile(
    rf"(?i)\b(?:Date(?:/Time)? Collected|Collection Date|Specimen Collected|Collected)"
    rf"\s*[:#]?\s*({_DATE_TOKEN})\b"
)


def check_identity(text: str) -> None:
    """Block conflicting explicit headers before indexing, including on later pages.

    Patient names may be reversed, use initials or omit a middle name.
    Do not treat a shared family name (or even a shared DOB) as proof.
    A generic Name field can refer to a doctor, facility or test.
    """
    from medika.importers.identity import PatientCheck

    check = PatientCheck()
    for m in _DOB.finditer(text):
        check.observe(hint(birth_date=parse_when(m[1])))
    for name in _patient_names(text, explicit_only=True):
        check.observe(hint(name=name))


def _separate_dates(text: str, parsed: Parsed) -> None:
    """A packet of reports may contain several collection dates. Never project
    the first date onto later results. Undated pages stay undated in a packet.
    """
    from medika.importers.base import ImportProblem

    sections = text.split("\f")
    for section in sections:
        days = {d[:10] for m in _COLLECTION.finditer(section) if (d := parse_when(m[1]))}
        if len(days) > 1:
            raise ImportProblem("This page lists more than one collection date. "
                                "Add one report per file or enter the readings by hand.")
    if len(sections) < 2:
        return
    headers = {number: parse_header(s) for number, s in enumerate(sections, 1)}
    days = {(h.collected or h.reported or "")[:10] for h in headers.values()} - {""}
    if len(days) < 2:
        return
    parsed.page_headers = headers
    parsed.header.collected = parsed.header.reported = None
    for row in parsed.rows:
        note = "Several dates in one file. Check this value and its date against the original page."
        row.review_reason = " ".join(filter(None, [row.review_reason, note]))


def parse_report(text: str) -> Parsed:
    check_identity(text)
    h = parse_header(text)
    p = Parsed(header=h)
    p.rows = parse_rows(text)
    if h.kind == "discharge" or not p.rows:
        p.medications, p.diagnoses, p.allergies = parse_lists(text)
    if p.rows and h.kind is None:
        h.kind = "lab"
    if p.rows and h.kind == "lab":
        _separate_dates(text, p)
    return p


def _prior_draft(row: LabRow, header: Header, current: Draft, birth_date: str | None) -> Draft | None:
    prev = row.previous
    if not prev or not row.unit or not header.collected or not re.search(r"\d{4}", prev.date):
        return None
    # Slash dates are month-first only for a recognized US lab or
    # when they cannot mean a day-first date.
    if "/" in prev.date and header.vendor not in ("labcorp", "quest") and int(prev.date.split("/")[1]) <= 12:
        return None
    day = plausible(parse_when(prev.date))
    if not day or day >= header.collected[:10] or any(day < dob[:10] for dob in (header.birth_date, birth_date) if dob):
        return None
    # Never copy today's flag or interval into the previous column.
    prior = _row_from_cells([row.name, prev.value, row.unit], row.raw)
    if not prior or prior.review_reason or not prior.unit:
        return None
    return Draft(
        kind="lab", title=current.title, occurred_at=day, value_num=prior.value_num,
        value_text=prior.value_text, unit=prior.unit, flag=prior.flag, code=current.code,
        code_system=current.code_system, provider=current.provider, confidence=min(current.confidence, 0.8),
        key=fact_key("lab", current.code, current.title, day,
                     prior.value_num if prior.value_num is not None else prior.value_text, prior.unit),
        detail={"panel": row.panel, "page": row.page, "source_page": row.page, "column": "previous",
                "printed_name": row.name, "printed_result": prev.value, "printed_date": prev.date,
                "read_from": "previous result column", "evidence": clean_text(row.raw),
                "review_reason": "Earlier result. Check the value, unit and date in the previous column. "
                                 "The current range does not apply to this entry."},
        held=True,
    )


def drafts_from(parsed: Parsed, *, confidence: float, sex: str | None = None,
                birth_date: str | None = None, ocr: bool = False) -> list[Draft]:
    """Lab rows, medicines, diagnoses and allergies as drafts dated by the report."""
    out: list[Draft] = []
    from medika.importers.common import implausible

    for r in parsed.rows:
        h = parsed.page_headers.get(r.page or 1, parsed.header)
        when = h.collected or h.reported
        title = short_title(r.name, None)
        if r.ref_text and re.search(r"(?i)\b(male|female|child|adult|men|women|boys?|girls?)\b|"
                                    r"\d\s*(?:-|–|to)\s*\d+\s*(?:y|yr|yrs|years?|mo|months?)\b", r.ref_text):
            from medika.importers.common import age_at, choose_range

            from datetime import date as _date

            cr = choose_range(r.ref_text, sex=sex, age=age_at(birth_date, when or _date.today().isoformat()))
            r.low, r.high = cr.low, cr.high  # the range that applies to this person, or none
        row_conf = confidence
        checked = None
        if ocr and implausible(title, r.value_num, r.unit):
            # Far outside anything usual, read off a picture: most likely a value from the
            # wrong line. Kept (it could be real and urgent) but marked for a careful look.
            row_conf, checked = 0.3, False
        flag = lab_flag(r.value_num, r.low, r.high, explicit=r.flag, title=title, unit=r.unit,  # type: ignore[arg-type]
                        sex=sex, birth_date=birth_date, when=when)
        from medika.db.labcatalog import lookup

        lab = lookup(r.name)
        code = lab.loinc if lab else None
        out.append(Draft(
            kind="lab", title=title, occurred_at=when, value_num=r.value_num, value_text=r.value_text,
            unit=r.unit, ref_low=r.low, ref_high=r.high, ref_text=r.ref_text, flag=flag,
            code_system="LOINC" if code else None, code=code, confidence=row_conf,
            provider={"quest": "Quest Diagnostics", "labcorp": "Labcorp"}.get(h.vendor or ""),
            detail={"panel": r.panel, "page": r.page, "source_page": r.page,
                    "printed_name": r.name if r.name != title else None,
                    **({"review_reason": r.review_reason} if r.review_reason else {}),
                    "read_from": "photo or scan" if ocr else "report layout", "checked": checked,
                    "ocr": True if ocr else None, "evidence": clean_text(r.raw) or None},
            key=fact_key("lab", code, title, when, r.value_num if r.value_num is not None else r.value_text, r.unit),
            held=ocr or bool(r.review_reason),
        ))
        if not ocr and (prior := _prior_draft(r, h, out[-1], birth_date)):
            out[-1].detail["column"] = "current"
            out.append(prior)
    # Keep this entire table together during review. In particular an
    # older value cannot appear in a chart before the source was checked.
    if any((d.detail or {}).get("column") == "previous" for d in out):
        for d in out:
            d.held = True
    from medika.importers.common import split_strength, tidy_med_name

    h = parsed.header
    when = h.collected or h.reported
    for m in parsed.medications:
        stopped = bool(STOPPED.search(m))
        name, strength, rest = split_strength(STOPPED.sub("", m))
        name = tidy_med_name(name) or med_name(m)
        out.append(Draft(
            kind="medication", title=name, summary=", ".join(x for x in (strength, rest) if x) or None,
            occurred_at=h.reported or when, status="stopped" if stopped else "active",
            confidence=confidence * 0.95,
            detail={"dose": strength, "instructions": m, "read_from": "document list", "evidence": m,
                    "ocr": True if ocr else None},
            key=fact_key("medication", None, name, h.reported or when, "document"),
            held=ocr,
        ))
    for d in parsed.diagnoses:
        out.append(Draft(
            kind="condition", title=d, occurred_at=when, status="active", confidence=confidence * 0.95,
            detail={"read_from": "document list", "evidence": d, "ocr": True if ocr else None},
            key=fact_key("condition", None, d, when),
            held=ocr,
        ))
    for a, reaction in parsed.allergies:
        out.append(Draft(
            kind="allergy", title=a, status="active", confidence=confidence * 0.95,
            summary=("Reaction: " + reaction) if reaction else None,
            detail={"read_from": "document list", "reactions": [reaction] if reaction else None,
                    "reaction": reaction or None, "evidence": f"{a} - {reaction}" if reaction else a,
                    "ocr": True if ocr else None},
            key=fact_key("allergy", None, a, ""),
            held=ocr,
        ))
    return out


def patient_hint(parsed: Parsed):
    h = parsed.header
    return hint(h.patient, h.birth_date, h.sex)


def summary_line(parsed: Parsed, drafts: list[Draft] | None = None) -> str | None:
    """A plain, factual one-liner used until (or instead of) the model's summary. Uses the
    flags stored on the results (the same ones Health shows), never the report's letters
    alone; says "within the usual range" only when every result could be checked."""
    labs = [d for d in (drafts or []) if d.kind == "lab"]
    if labs:
        previous = [d for d in labs if (d.detail or {}).get("column") == "previous"]
        if previous:
            labs = [d for d in labs if (d.detail or {}).get("column") != "previous"]
            if not labs:
                return f"{len(previous)} earlier result{'s' if len(previous) != 1 else ''}."
        out = [d for d in labs if d.flag and d.flag != "normal"]
        n = len(labs)
        s = f"{n} result{'s' if n != 1 else ''}"
        if out:
            names = ", ".join(dict.fromkeys(d.title for d in out[:4]))
            s += f"; {len(out)} outside the usual range ({names}{', …' if len(out) > 4 else ''})."
        elif all(d.flag for d in labs):
            s += ", all within the usual range."
        else:
            s += "."
        if previous:
            s += f" Also includes {len(previous)} earlier result{'s' if len(previous) != 1 else ''}."
        return s
    bits = []
    if parsed.diagnoses:
        bits.append("Diagnoses: " + ", ".join(parsed.diagnoses[:3]) + ("…" if len(parsed.diagnoses) > 3 else ""))
    if parsed.medications:
        bits.append(f"{len(parsed.medications)} medicine{'s' if len(parsed.medications) != 1 else ''} listed")
    return ". ".join(bits) + "." if bits else None


def interp(code: str | None) -> str | None:
    return interp_flag(code)
