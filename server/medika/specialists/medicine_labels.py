"""What the FDA label says: an offline medicine reference built from openFDA drug labels.

openFDA publishes the structured product labels (package inserts and Drug Facts) of US
medicines as public domain data (CC0). At install, ``medika medicines build`` downloads one
prescription label and, where there is one, one over-the-counter label for each of about
330 common medicines (``data/medicine_labels.tsv``: RxNorm ingredient → label set id), keeps
the sections a family needs, and stores them in a small SQLite file. After that nothing goes
on the network.

Two questions are answered from it, always as "what the label says", never as a verdict:

- ``lookup_medicine(name)``: the label sections for a medicine (brand or generic; the name
  is mapped to its RxNorm ingredient first).
- ``interactions_between(names)``: for every pair, the passages in one medicine's label that
  name the other medicine, one of its brand names, or a class it belongs to ("NSAIDs",
  "strong CYP3A4 inhibitors"). No passage does not mean no interaction: labels are written
  by manufacturers, are incomplete, and do not cover herbs, food or every combination.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import tempfile
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field, fields
from functools import lru_cache
from pathlib import Path

from medika import config
from medika.specialists import medicines
from medika.specialists.medicine_classes import MedicineClass, classes_of, phrase_regex

ATTRIBUTION = "Source: FDA drug labels via openFDA (public domain)."
DISCLAIMER = (
    "This is what the medicine's label says. It is not a check of your medicines and it can "
    "be incomplete. Ask your pharmacist before starting, stopping or combining medicines."
)
LABEL_LIST = Path(__file__).parent / "data" / "medicine_labels.tsv"
DB_NAME = "medicine-labels.sqlite"
API = "https://api.fda.gov/drug/label.json"
USER_AGENT = "MEDIKA/0.1 (offline medicine reference build)"
BATCH = 20  # set ids per API request (openFDA allows 1,000 requests a day without a key)

# Sections kept, in the order shown, with plain titles. Prescription labels use the first
# group; OTC "Drug Facts" use the second. Long sections are cut at a sentence end.
RX_SECTIONS: tuple[tuple[str, str, int], ...] = (
    ("boxed_warning", "Boxed warning", 4000),
    ("indications_and_usage", "What it is used for", 3000),
    ("contraindications", "Who should not take it", 3000),
    ("warnings_and_cautions", "Warnings", 12000),
    ("warnings", "Warnings", 12000),
    ("precautions", "Precautions", 8000),
    ("drug_interactions", "Interactions with other medicines", 16000),
    ("adverse_reactions", "Side effects", 2500),
    ("pregnancy", "Pregnancy", 3000),
    ("pediatric_use", "Use in children", 2000),
)
OTC_SECTIONS: tuple[tuple[str, str, int], ...] = (
    ("purpose", "Purpose", 500),
    ("indications_and_usage", "Uses", 2000),
    ("warnings", "Warnings", 6000),
    ("do_not_use", "Do not use", 2000),
    ("ask_doctor", "Ask a doctor before use if", 2000),
    ("ask_doctor_or_pharmacist", "Ask a doctor or pharmacist before use if you are", 2000),
    ("stop_use", "Stop use and ask a doctor if", 2000),
    ("pregnancy_or_breast_feeding", "Pregnancy or breast-feeding", 1000),
)
# Sections searched for interactions.
INTERACTION_SECTIONS = {
    "boxed_warning", "contraindications", "warnings_and_cautions", "warnings", "precautions",
    "drug_interactions", "do_not_use", "ask_doctor", "ask_doctor_or_pharmacist",
}
_TITLE = {k: t for k, t, _ in RX_SECTIONS + OTC_SECTIONS}


@dataclass
class LabelSection:
    key: str
    title: str
    text: str
    # tables of measurements taken out of ``text`` (each left as a "[Table …]" note), with the
    # first cell of each row, so a medicine named only in a table can still be pointed to
    tables: list[dict] = field(default_factory=list)  # {"caption": str, "rows": [str, ...]}


@dataclass
class Label:
    ingredient: str
    kind: str  # "rx" | "otc"
    set_id: str
    effective: str  # YYYYMMDD of this label version
    title: str  # brand or generic name as on the label
    manufacturer: str
    brands: list[str] = field(default_factory=list)
    sections: list[LabelSection] = field(default_factory=list)
    form: str = ""  # main form: a FORM_WORDS key or "other" ("" in references built before 2026-12-08)
    forms: list[str] = field(default_factory=list)  # every form this label covers (main first)
    extended_release: bool = False
    route: str = ""  # openFDA route, e.g. ORAL, TOPICAL, INTRAVENOUS
    alt: bool = False  # an extra label kept for another form (an oral liquid), not the default

    @property
    def url(self) -> str:
        """Public DailyMed page for this label (shown, never fetched by MEDIKA)."""
        return f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={self.set_id}"


@dataclass
class Passage:
    about: str  # the medicine whose label says it
    mentions: str  # the other medicine
    matched: str  # the words in the label that matched ("NSAIDs", "ibuprofen")
    via: str  # "name" | "brand" | class name in plain words
    section: str  # plain section title
    heading: str | None  # nearest numbered heading or table title, for context
    text: str  # the passage, verbatim from the label
    label_kind: str
    set_id: str
    effective: str
    says_no_change: bool = False  # the passage says no dose change or no effect was seen
    in_table: bool = False  # the label names it only in a table: ``text`` says so, see the full label

    @property
    def url(self) -> str:
        return f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={self.set_id}"


# ---------------------------------------------------------------- building


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind(". ", 0, limit)
    return text[: cut + 1 if cut > limit // 2 else limit].rstrip() + " …"


# Dose forms. A label's forms come from its route and the product's own words; a record's form
# from the words it was written with. Device forms first: "Epinephrine Injection, USP
# Auto-Injector" is an auto-injector, not a vial.
FORM_WORDS: dict[str, str] = {
    "autoinjector": "auto-injector", "pen": "pen injector", "inhaler": "inhaler", "nebuliser": "nebuliser solution",
    "nasal": "nasal spray", "eye": "eye drops", "ear": "ear drops", "patch": "patch", "topical": "cream or ointment",
    "injection": "injection", "liquid": "oral liquid", "chewable": "chewable tablet", "capsule": "capsule",
    "tablet": "tablet", "suppository": "suppository",
}
_DEVICE = (
    ("autoinjector", r"auto-?injectors?|epipen|auvi-?q|adrenaclick"),
    ("pen", r"\bpens?\b|flexpen|kwikpen|solostar|flextouch|pen-?injector|prefilled pen|tempo pen"),
    ("inhaler", r"inhalation aerosol|\binhalers?\b|\bhfa\b|metered[- ]dose|diskus|ellipta|respimat|"
                r"inhalation powder|redihaler|respiclick|digihaler|puffer"),
    ("nebuliser", r"inhalation solution|inhalation suspension|nebuli[sz]|\bnebs?\b"),
    ("nasal", r"\bnasal\b|nose spray"),
    ("eye", r"ophthalmic|eye ?drops?|\beyes?\b"),
    ("ear", r"\botic\b|ear ?drops?"),
    ("patch", r"transdermal|\bpatch(?:es)?\b"),
    ("suppository", r"suppositor"),
    ("topical", r"\bcreams?\b|\bointments?\b|\bgel\b|\blotions?\b|\btopical\b|\bfoam\b"),
    ("injection", r"\binjections?\b|\binjectable\b|\bvials?\b|\bsyringes?\b|\binj\b|\bshot\b|for injection"),
)
_ORAL = (
    ("liquid", (r"oral (?:solution|suspension|liquid)|for (?:oral )?suspension|\bsyrup\b|\belixir\b|"
                r"\bsuspension\b|\bsolution\b(?! for injection)|\bdrops\b|"
                r"\bliquid\b(?![- ]?(?:filled|gels?|caps))")),
    ("chewable", r"chewable"),
    ("capsule", r"\bcapsules?\b|softgels?\b|gelcaps?\b"),
    ("tablet", r"\btablets?\b|\bcaplets?\b|\btabs?\b"),
)
_ROUTE_FORMS = {  # openFDA route -> the forms a label on that route can be
    "NASAL": ("nasal",), "OPHTHALMIC": ("eye",), "AURICULAR (OTIC)": ("ear",), "TRANSDERMAL": ("patch",),
    "RESPIRATORY (INHALATION)": ("inhaler", "nebuliser"), "TOPICAL": ("topical",), "RECTAL": ("suppository",),
    "INTRAMUSCULAR": ("autoinjector", "pen", "injection"), "SUBCUTANEOUS": ("autoinjector", "pen", "injection"),
    "INTRAVENOUS": ("injection",), "ORAL": ("liquid", "chewable", "capsule", "tablet"),
}
_ER = re.compile(r"extended[- ]release|\bER\b|\bXR\b|\bXL\b|\bSR\b|sustained[- ]release|"
                 r"controlled[- ]release|modified[- ]release", re.I)


def forms_in(text: str, allowed: Sequence[str] | None = None) -> list[str]:
    """Dose forms named in ``text``, device forms first, then oral forms in page order."""
    low = (text or "").lower()
    out = [name for name, rx in _DEVICE if (allowed is None or name in allowed) and re.search(rx, low)]
    if "autoinjector" in out or "pen" in out:
        out = [f for f in out if f != "injection"]  # "Epinephrine Injection, USP Auto-Injector"
    oral = sorted((m.start(), name) for name, rx in _ORAL if (allowed is None or name in allowed)
                  for m in [re.search(rx, low)] if m)
    return out + [name for _, name in oral]


def form_in(text: str) -> str | None:
    """The main dose form named in ``text``, or None."""
    found = forms_in(text)
    return found[0] if found else None


def forms_of(rec: dict) -> tuple[list[str], bool]:
    """(forms, extended_release) a label record covers, from its routes and the product's own
    words (package label, product data, dosage forms section, names). One label can cover
    several forms (amoxicillin capsules, tablets and suspension); the first is the main one."""
    of = rec.get("openfda") or {}
    routes = [r.upper() for r in of.get("route") or []]
    allowed = sorted({f for r in routes for f in _ROUTE_FORMS.get(r, ())}) or None
    texts = [" ".join(rec.get(k) or [])[:1500] for k in
             ("package_label_principal_display_panel", "spl_product_data_elements", "dosage_forms_and_strengths")]
    texts.append(" ".join(of.get("brand_name") or []) + " " + " ".join(of.get("generic_name") or []))
    forms: list[str] = []
    for text in texts:
        for f in forms_in(text, allowed):
            if f not in forms:
                forms.append(f)
    if "autoinjector" in forms or "pen" in forms:
        forms = [f for f in forms if f != "injection"]
    if not forms and allowed and len(_ROUTE_FORMS.get(routes[0], ())) == 1:
        forms = list(_ROUTE_FORMS[routes[0]])  # route alone says it (NASAL, OPHTHALMIC, ...)
    return forms or ["other"], bool(_ER.search(" ".join(texts)))


def form_of(rec: dict) -> tuple[str, bool]:
    """(main form, extended_release) of a label record."""
    forms, er = forms_of(rec)
    return forms[0], er


_CELL = re.compile(r"<t([dh])\b[^>]*>(.*?)</t[dh]>", re.S | re.I)
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S | re.I)


def _html_text(fragment: str) -> str:
    import html

    return _clean(html.unescape(re.sub(r"<[^>]+>", " ", fragment)))


def _is_data_cell(cell: str) -> bool:
    """A cell of measurements ("40 mg SD", "1.37", "↑ 2.1-fold"), not words."""
    return bool(re.search(r"\d", cell)) and len(re.findall(r"[A-Za-z]{4,}", cell)) <= 2


def _measurement_tables(html_tables: Sequence[str]) -> list[dict]:
    """The tables of a section that are mostly numbers (pharmacokinetic tables and the like):
    caption, every cell's text in order, and the first cell of each body row. Tables of
    sentences ("Clinical Impact: … Intervention: …") are kept as text and not returned."""
    out = []
    for t in html_tables:
        cells = [_html_text(c) for _, c in _CELL.findall(t)]
        cells = [c for c in cells if c]
        body = [c for c in cells if len(c) < 200]
        if len(cells) < 6 or sum(_is_data_cell(c) for c in cells) < 0.4 * len(cells) or len(body) < len(cells) * 0.9:
            continue
        cap = re.search(r"<caption\b[^>]*>(.*?)</caption>", t, re.S | re.I)
        rows = []
        for r in _ROW.findall(t):
            first = next((_html_text(c) for _, c in _CELL.findall(r) if _html_text(c)), "")
            if re.search(r"[A-Za-z]{4,}", first):  # a name, not a number
                rows.append(first)
        out.append({"caption": _html_text(cap.group(1)) if cap else "", "cells": cells, "rows": rows})
    return out


def _take_out_tables(text: str, tables: list[dict]) -> tuple[str, list[dict]]:
    """Remove each measurement table's flattened cells from ``text`` (openFDA runs table
    cells into the section text), leaving a short note. Returns the text and the tables
    found in it ({"caption", "rows"})."""
    found = []
    for tb in tables:
        cells = tb["cells"]
        start = end = -1
        hits = 0
        pos = 0
        for c in cells:
            j = text.find(c, pos)
            if j < 0 or (end >= 0 and j - end > 60):
                continue
            if start < 0:
                start = j
            end = j + len(c)
            pos = end
            hits += 1
        if start < 0 or hits < 0.8 * len(cells):
            continue
        cap = tb["caption"]
        k = text.rfind(cap, max(0, start - len(cap) - 40), start) if cap else -1
        if k >= 0:
            start = k
        heading = _heading_before(text, start)
        note = f" [Table: {cap}. Shown in the full label.] " if cap else " [A table of measurements, shown in the full label.] "
        text = text[:start].rstrip() + note + text[end:].lstrip()
        found.append({"caption": cap or heading or "", "rows": tb["rows"]})
    return _clean(text), found


def label_from_record(ingredient: str, kind: str, rec: dict, *, alt: bool = False) -> Label:
    """Keep the useful sections of one openFDA label record."""
    of = rec.get("openfda") or {}
    spec = RX_SECTIONS if kind == "rx" else OTC_SECTIONS
    sections = []
    seen_titles: set[str] = set()
    for key, title, limit in spec:
        parts = rec.get(key)
        if not parts:
            continue
        text = _clean(" ".join(parts))
        if not text or (title in seen_titles and key == "warnings"):
            continue
        text, tables = _take_out_tables(text, _measurement_tables(rec.get(f"{key}_table") or []))
        seen_titles.add(title)
        sections.append(LabelSection(key, title, _cut(text, limit), tables))
    brands = sorted({b.strip() for b in of.get("brand_name") or [] if b.strip()})
    forms, er = forms_of(rec)
    form = forms[0]
    return Label(
        ingredient=ingredient, kind=kind, set_id=rec["set_id"], effective=rec.get("effective_time", ""),
        title=(brands[0] if brands else (of.get("generic_name") or [ingredient])[0]),
        manufacturer=(of.get("manufacturer_name") or [""])[0], brands=brands, sections=sections,
        form=form, forms=forms, extended_release=er, route=(of.get("route") or [""])[0], alt=alt,
    )


def read_label_list(path: Path | None = None) -> list[tuple[str, str, str]]:
    """(ingredient, kind, set_id) rows of the shipped list."""
    return [(ing, kind, set_id) for ing, kind, set_id, _ in _label_rows(path)]


def _label_rows(path: Path | None = None) -> list[tuple[str, str, str, bool]]:
    """(ingredient, kind, set_id, alt) rows; alt marks an extra label for another form."""
    rows = []
    for line in (path or LABEL_LIST).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            cols = line.split("\t")
            rows.append((cols[0], cols[1], cols[2], len(cols) > 7 and cols[7].strip() == "alt"))
    return rows


def _get_json(url: str, timeout: float = 60.0, tries: int = 4) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:  # openFDA answers 404 when nothing matches
                return {"results": []}
            if attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
        time.sleep(2 ** attempt)
    return {"results": []}


def fetch_records(set_ids: Sequence[str], progress: Callable[[float], None] | None = None) -> dict[str, dict]:
    """Current label records for these set ids from the openFDA API, in batches."""
    out: dict[str, dict] = {}
    for i in range(0, len(set_ids), BATCH):
        chunk = set_ids[i:i + BATCH]
        query = " ".join(f'set_id:"{s}"' for s in chunk)
        url = f"{API}?{urllib.parse.urlencode({'search': query, 'limit': len(chunk)})}"
        for rec in _get_json(url).get("results", []):
            out[rec["set_id"]] = rec
        if progress:
            progress(min(1.0, (i + len(chunk)) / len(set_ids)))
    return out


def build(dest: Path | None = None, *, records: dict[str, dict] | None = None,
          progress: Callable[[float], None] | None = None) -> Path:
    """Build the SQLite reference. ``records`` (set id → openFDA record) skips the download
    (tests, or a local openFDA dump). Returns the path of the database."""
    rows = _label_rows()
    if records is None:
        records = fetch_records([s for _, _, s, _ in rows], progress)
    dest = Path(dest) if dest else default_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".medicine-labels-", suffix=".sqlite", dir=dest.parent)
    os.close(fd)
    con = sqlite3.connect(tmp)
    con.execute("CREATE TABLE labels (ingredient TEXT, kind TEXT, set_id TEXT PRIMARY KEY, data TEXT)")
    con.execute("CREATE INDEX labels_ingredient ON labels(ingredient)")
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    n = 0
    for ing, kind, set_id, alt in rows:
        rec = records.get(set_id)
        if rec is None:
            continue
        lab = label_from_record(ing, kind, rec, alt=alt)
        con.execute("INSERT OR REPLACE INTO labels VALUES (?,?,?,?)",
                    (ing, kind, set_id, json.dumps(asdict(lab))))
        n += 1
    con.execute("INSERT INTO meta VALUES ('built_at', ?), ('labels', ?), ('listed', ?)",
                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), str(n), str(len(rows))))
    con.commit()
    con.close()
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)
    _store.cache_clear()
    return dest


def default_path(home: Path | None = None) -> Path:
    return config.models_dir(home) / "specialists" / DB_NAME


# ---------------------------------------------------------------- reading


class LabelStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        # One connection is shared by request threads. Two threads running the same cached
        # statement at once returned empty rows (seen in the installed app), so every read
        # takes this lock.
        self._lock = threading.Lock()

    def labels(self, ingredient: str) -> list[Label]:
        with self._lock:
            rows = self._con.execute(
                "SELECT data FROM labels WHERE ingredient = ? ORDER BY kind DESC", (ingredient,)
            ).fetchall()
        out = []
        for (data,) in rows:
            d = json.loads(data)
            # fields this code does not know (a reference built by newer code) are ignored
            d["sections"] = [LabelSection(**{k: v for k, v in s.items() if k in _SECTION_FIELDS})
                             for s in d["sections"]]
            out.append(Label(**{k: v for k, v in d.items() if k in _LABEL_FIELDS}))
        return out

    def ingredients(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._con.execute("SELECT DISTINCT ingredient FROM labels").fetchall()]

    def meta(self) -> dict[str, str]:
        with self._lock:
            return dict(self._con.execute("SELECT key, value FROM meta").fetchall())


_LABEL_FIELDS = {f.name for f in fields(Label)}
_SECTION_FIELDS = {f.name for f in fields(LabelSection)}


@lru_cache(maxsize=4)
def _store(path: str) -> LabelStore | None:
    p = Path(path)
    return LabelStore(p) if p.exists() else None


def store(home: Path | None = None) -> LabelStore | None:
    return _store(str(default_path(home)))


def resolve(name: str, st: LabelStore | None = None) -> str | None:
    """A medicine as written ("Advil", "SERTRALINE 50MG") → RxNorm ingredient key. A salt
    RxNorm lists as its own ingredient ("lithium carbonate") falls back to the base name
    when the reference has that ("lithium"), as the label list was built the same way."""
    n = medicines.normalise(name)
    if not n:
        return None
    ing = n.ingredient
    if st is not None and not st.labels(ing) and " / " not in ing and st.labels(ing.split()[0]):
        return ing.split()[0]
    return ing


# Brand names that say the form by themselves.
_BRAND_FORMS = {"epipen": "autoinjector", "auvi-q": "autoinjector", "auviq": "autoinjector",
                "adrenaclick": "autoinjector", "flonase": "nasal", "nasonex": "nasal", "rhinocort": "nasal",
                "nasacort": "nasal", "ventolin": "inhaler", "proair": "inhaler", "proventil": "inhaler",
                "flovent": "inhaler", "qvar": "inhaler", "symbicort": "inhaler", "advair": "inhaler",
                "spiriva": "inhaler", "lantus": "pen", "humalog": "pen", "novolog": "pen", "basaglar": "pen",
                "toujeo": "pen", "levemir": "pen", "tresiba": "pen", "ozempic": "pen", "trulicity": "pen",
                "victoza": "pen", "mounjaro": "pen", "voltaren gel": "topical", "xalatan": "eye",
                "lumigan": "eye", "timoptic": "eye"}


def wanted_form(name: str) -> str | None:
    """The dose form a medicine as written asks for ("Epinephrine auto-injector 0.15 mg" →
    autoinjector, "Amoxicillin 250 mg/5 mL suspension" → liquid, "Lisinopril 10 mg tablet" →
    tablet, "EpiPen Jr" → autoinjector), or None when it does not say."""
    low = (name or "").lower()
    form = form_in(low)
    if form is None:
        form = next((f for b, f in _BRAND_FORMS.items() if re.search(rf"\b{re.escape(b)}\b", low)), None)
    if form is None and re.search(r"\d\s*mg\s*/\s*\d*\s*ml\b", low):
        return "liquid"
    return form


def _forms(lab: Label) -> list[str]:
    return lab.forms or ([lab.form] if lab.form else [])


def _oral_solid(lab: Label) -> bool:
    return lab.route in ("ORAL", "") and (not _forms(lab) or bool({"tablet", "capsule", "chewable"} & set(_forms(lab))))


def _covers(lab: Label, form: str) -> bool:
    fs = _forms(lab)
    if not fs:  # a reference built before forms were kept: only an oral solid can be told apart
        return form in ("tablet", "capsule", "chewable") and lab.route in ("ORAL", "")
    return form in fs or (form == "tablet" and "chewable" in fs) or (form == "chewable" and "tablet" in fs)


def choose_labels(labels: Sequence[Label], form: str | None) -> list[Label]:
    """The labels to show for a medicine written with this dose form, best first, at most one
    per kind (prescription, OTC).

    When the record names a form, only labels for that form (and its route) are shown; if the
    reference has none, nothing is shown (``lookup_medicine`` then says MEDIKA has no label for
    that form) rather than another form's label: a hospital vial's label for an auto-injector
    reads as if it were about the auto-injector. With no form named: the default label, an oral
    tablet or capsule where there is one, never a liquid's or an injection's for a medicine
    usually taken by mouth."""
    if form:
        match = [lab for lab in labels if _covers(lab, form)]

        def rank(lab: Label) -> tuple:  # the label whose main form it is, then the default
            return (_forms(lab)[:1] != [form], lab.alt, lab.kind != "rx")

        best: dict[str, Label] = {}
        for lab in sorted(match, key=rank):
            best.setdefault(lab.kind, lab)
        return sorted(best.values(), key=rank)

    def rank0(lab: Label) -> tuple:
        return (lab.alt, not _oral_solid(lab), lab.kind != "rx")

    oral_solid = any(_oral_solid(x) for x in labels if not x.alt)
    best = {}
    for lab in sorted(labels, key=rank0):
        if lab.alt:
            continue  # an extra form's label only when that form was asked for
        if oral_solid and not _oral_solid(lab):
            continue  # a liquid's or an injection's label for something usually taken by mouth
        if best and lab.route != next(iter(best.values())).route:
            continue  # the other kind's label is for another route (a dental cord beside an injection)
        best.setdefault(lab.kind, lab)
    return sorted(best.values(), key=rank0)


def dailymed_search(ingredient: str, form: str | None = None) -> str:
    """DailyMed's public search for this medicine (and form), shown, never fetched by MEDIKA."""
    import urllib.parse as up

    q = ingredient + (" " + FORM_WORDS.get(form, form) if form else "")
    return "https://dailymed.nlm.nih.gov/dailymed/search.cfm?" + up.urlencode({"labeltype": "all", "query": q})


@dataclass
class MedicineInfo:
    query: str
    ingredient: str | None
    labels: list[Label]
    attribution: str = ATTRIBUTION
    disclaimer: str = DISCLAIMER
    form: str | None = None  # the form the record names, if any
    note: str | None = None  # e.g. "MEDIKA has no label for this form of epinephrine (auto-injector)."
    search_url: str | None = None  # DailyMed search when MEDIKA has no label for the form


def lookup_medicine(name: str, home: Path | None = None) -> MedicineInfo:
    st = store(home)
    ing = resolve(name, st)
    labels: list[Label] = []
    form = wanted_form(name)
    if st and ing:
        all_labels = st.labels(ing)
        labels = choose_labels(all_labels, form)
        if not all_labels and " / " in ing:  # a combination without its own label: its parts
            for part in ing.split(" / "):
                labels += choose_labels(st.labels(part), form)
        elif not labels and form and all_labels:
            return MedicineInfo(
                name, ing, [], form=form,
                note=f"MEDIKA has no label for this form of {ing} ({FORM_WORDS.get(form, form)}). "
                     "The label of another form can say different things, so none is shown.",
                search_url=dailymed_search(ing, form))
    return MedicineInfo(name, ing, labels, form=form)


# ---------------------------------------------------------------- interactions


@lru_cache(maxsize=1)
def _brands_by_ingredient() -> dict[str, tuple[str, ...]]:
    """Brand names per single ingredient, from the RxNorm table (5+ letters, not English
    words, so "Today" or "Focus" never match)."""
    words = medicines._english_words()
    out: dict[str, list[str]] = {}
    for name, (ing, _cui) in medicines._table().items():
        if name != ing and " " not in name and len(name) >= 5 and name not in words and "/" not in ing:
            if name.replace("-", "").isalpha() and not name.startswith(ing.split()[0]):
                out.setdefault(ing, []).append(name)
    return {k: tuple(v) for k, v in out.items()}


def _terms(ingredient: str, extra_brands: Iterable[str] = ()) -> list[tuple[re.Pattern[str], str]]:
    """(pattern, via) to find mentions of ``ingredient`` in another label."""
    terms: list[tuple[re.Pattern[str], str]] = []
    parts = [p.strip() for p in ingredient.split(" / ")]
    for p in parts:
        terms.append((phrase_regex(re.escape(p)), "name"))
    for b in set(_brands_by_ingredient().get(ingredient, ())) | {b.lower() for b in extra_brands}:
        if len(b) >= 5 and b.lower() not in parts:
            terms.append((phrase_regex(re.escape(b)), "brand"))
    for cls in classes_of(ingredient):
        for ph in cls.phrases:
            terms.append((phrase_regex(ph), cls.name))
    return terms


_SENT_END = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z0-9(\[•])")
_ABBREV = re.compile(r"(?:\bSt|\bDr|\bvs|e\.g|i\.e|\bNo|\bapprox|\bFig)\.$")
_SMALL = r"(?:of|that|with|the|and|or|to|in|for|on|by|can|may|from|a|an|use|drugs?)"
_HEADING = re.compile(
    rf"\b\d{{1,2}}\.\d{{1,2}}(?:\.\d{{1,2}})?\s+[A-Z][\w/-]*(?:\s(?:[A-Z][\w/-]*|{_SMALL})){{0,8}}"
    rf"|\bTable \d+[:.]?\s+[A-Z][\w/-]*(?:\s(?:[A-Z][\w/-]*|{_SMALL})){{0,10}}"
)
_HEADING_WINDOW = 900
# Words that show a passage is about taking two things together. A class or name mentioned in
# a warning without one ("not relieved by antihistamines") is not an interaction passage.
_CUE = re.compile(
    r"concomitant|co-?administ|coadminist|combination|combined|together|interact|taking|"
    r"\bwith\b|\btake\b|\bchance\b|higher|\bavoid|contraindicat|increase|decrease|potentiat|inhibit|reduc|raise|"
    r"level|concentration|exposure|absorption|risk|toxicity|monitor|dose|do not use",
    re.I,
)
_ALWAYS_ABOUT_INTERACTIONS = {"drug_interactions", "contraindications", "do_not_use",
                              "ask_doctor_or_pharmacist"}
# "No dose adjustment is needed when X is co-administered with thyroid hormones": the label
# addresses the pair and says nothing needs to change. Shown, but marked as such.
_NO_CHANGE = re.compile(
    r"no (?:dose |dosage )?adjustment|no clinically (?:significant|relevant|meaningful|important)|"
    r"(?:did|does) not (?:significantly )?(?:affect|alter|change|influence)|no (?:significant |meaningful )?"
    r"(?:effect|interaction|change)s? (?:on|was|were|in|of)|not clinically (?:significant|relevant)",
    re.I,
)
# Interference with a laboratory assay is not a drug-drug interaction.
_LAB_TEST = re.compile(
    r"laboratory test interactions?|interfer\w* with .{0,60}?(?:assay|tests?\b)|radioimmunoassay|"
    r"false[- ]positive|measured by", re.I)


def _sentence_around(text: str, start: int, end: int, max_len: int = 600) -> str:
    """The sentence holding ``text[start:end]``, widened to its neighbours while short."""
    bounds = [0] + [m.end() for m in _SENT_END.finditer(text)
                    if not _ABBREV.search(text[max(0, m.start() - 6):m.start()])] + [len(text)]
    i = max(k for k, b in enumerate(bounds) if b <= start)
    j = min(k for k, b in enumerate(bounds) if b >= end)
    s, e = bounds[i], bounds[j]
    if e - s < 120 and j + 1 < len(bounds):
        e = bounds[j + 1]
    if e - s > max_len:  # a long table row or list: a window around the match, on word edges
        s = max(bounds[i], start - max_len // 2)
        e = min(bounds[j], end + max_len // 2)
        if s > bounds[i]:
            s = text.find(" ", s, start) + 1 or s
        if e < bounds[j]:
            sp = text.rfind(" ", end, e)
            e = sp if sp > end else e
        prefix = "… " if s > bounds[i] else ""
        suffix = " …" if e < bounds[j] else ""
        return prefix + text[s:e].strip() + suffix
    return text[s:e].strip()


def _heading_before(text: str, pos: int) -> str | None:
    """The nearest numbered heading or table title shortly before ``pos``, for context."""
    last = None
    for m in _HEADING.finditer(text, max(0, pos - _HEADING_WINDOW), pos):
        last = m.group(0).strip()
    if last and len(last) > 90:
        last = last[:90].rsplit(" ", 1)[0] + " …"
    return last


_NUMBER = re.compile(r"(?<![\w.])[<>≤≥±↑↓~]?\d+(?:[.,]\d+)?%?(?![\w.])")


def looks_like_table(passage: str) -> bool:
    """A run of flattened table cells ("40 mg SD 1.37 1.16 Diltiazem 240 mg QD …") rather
    than a sentence: many bare numbers for its words."""
    words = re.findall(r"[A-Za-z]{3,}", passage)
    numbers = _NUMBER.findall(passage)
    pairs = len(re.findall(r"(?<![\w.])\d+\.\d+\s+\d+(?:\.\d+)?(?![\w.])", passage))
    if pairs >= 2 or (pairs and not re.search(r"[a-z]{3,}[.!?](?:\s|$)", passage)):
        return True  # "1.1 1.3 … 1.1 0.94": ratio columns side by side, not in a sentence
    return len(numbers) >= 6 and len(numbers) >= 0.45 * max(1, len(words))


def _table_note(label: Label, other: str, matched: str, via: str, section: str, heading: str | None) -> Passage:
    where = f" ({heading})" if heading else ""
    return Passage(
        about=label.ingredient, mentions=other, matched=matched, via=via, section=section,
        heading=heading, text=f"The {label.ingredient} label lists {matched} in a table{where}. "
                              "The full label shows the table as printed.",
        label_kind=label.kind, set_id=label.set_id, effective=label.effective, in_table=True,
    )


def mentions_in(label: Label, other: str, *, limit: int = 4) -> list[Passage]:
    """Passages of ``label`` that name ``other`` (ingredient key), a brand of it, or its class.
    Sentences only: where the label names it only in a table, one passage says so (in_table)."""
    out: list[Passage] = []
    in_tables: list[Passage] = []
    seen: set[str] = set()
    terms = _terms(other)
    for sec in label.sections:
        if sec.key not in INTERACTION_SECTIONS:
            continue
        for rx, via in terms:
            for m in rx.finditer(sec.text):
                passage = _sentence_around(sec.text, m.start(), m.end())
                if passage in seen:
                    continue
                if looks_like_table(passage):
                    in_tables.append(_table_note(label, other, m.group(0), via, sec.title,
                                                 _heading_before(sec.text, m.start())))
                    continue
                if sec.key not in _ALWAYS_ABOUT_INTERACTIONS and not _CUE.search(
                    passage.replace(m.group(0), " ")
                ):
                    continue
                if _LAB_TEST.search(passage):
                    continue
                no_change = bool(_NO_CHANGE.search(passage))
                seen.add(passage)
                out.append(Passage(
                    about=label.ingredient, mentions=other, matched=m.group(0), via=via,
                    section=sec.title, heading=_heading_before(sec.text, m.start()), text=passage,
                    label_kind=label.kind, set_id=label.set_id, effective=label.effective,
                    says_no_change=no_change,
                ))
                break  # one passage per term per section
            for tb in sec.tables:
                m = next((m for row in tb.get("rows", []) for m in [rx.search(row)] if m), None)
                if m:
                    in_tables.append(_table_note(label, other, m.group(0), via, sec.title, tb.get("caption") or None))
    if not out and in_tables:  # named only in tables: say so once, by name before class
        in_tables.sort(key=lambda p: p.via not in ("name", "brand"))
        out = in_tables[:1]
    # names first, then brands, then classes; boxed warnings and contraindications first
    order = {"Boxed warning": 0, "Who should not take it": 1, "Do not use": 1}
    out.sort(key=lambda p: (p.says_no_change, p.via not in ("name", "brand"), order.get(p.section, 2)))
    return out[:limit]


@dataclass
class PairResult:
    a: str
    b: str
    passages: list[Passage]


@dataclass
class InteractionReport:
    medicines: list[tuple[str, str | None]]  # (as written, ingredient)
    pairs: list[PairResult]
    not_in_reference: list[str]  # medicines we have no label for
    attribution: str = ATTRIBUTION
    disclaimer: str = DISCLAIMER


def interactions_between(names: Sequence[str], home: Path | None = None) -> InteractionReport:
    st = store(home)
    resolved = [(n, resolve(n, st)) for n in names]
    known = []
    missing = []
    forms: dict[str, str | None] = {}
    for n, ing in resolved:
        form = wanted_form(n)
        if ing and st and (st.labels(ing) or any(st.labels(p) for p in ing.split(" / "))):
            if form and st.labels(ing) and not choose_labels(st.labels(ing), form):
                missing.append(n)  # no label for the form written: never another form's label
                continue
            if ing not in known:
                known.append(ing)
                forms[ing] = form
        else:
            missing.append(n)
    pairs = []
    for i, a in enumerate(known):
        for b in known[i + 1:]:
            passages: list[Passage] = []
            for x, y in ((a, b), (b, a)):
                labels = choose_labels(st.labels(x), forms.get(x)) or [
                    lab for p in x.split(" / ") for lab in choose_labels(st.labels(p), forms.get(x))]
                for lab in labels:
                    passages += mentions_in(lab, y)
            pairs.append(PairResult(a, b, passages))
    return InteractionReport(resolved, pairs, missing)


# ---------------------------------------------------------------- plain text, for the model


def render(info: MedicineInfo | InteractionReport, *, max_chars: int = 6000) -> str:
    """Plain text an answer can quote, with the source and the disclaimer. Used by the
    specialist's ``run`` (``SpecialistResult.text``) and handy for the brain's context."""
    lines: list[str] = []
    if isinstance(info, MedicineInfo):
        if not info.labels and info.note:
            lines.append(f"{info.note} DailyMed: {info.search_url}")
        elif not info.labels:
            lines.append(f"No label found for {info.query}.")
        for lab in info.labels:
            kind = "prescription label" if lab.kind == "rx" else "over-the-counter Drug Facts"
            lines.append(f"{lab.title} ({info.ingredient}), {kind}, version {lab.effective}:")
            for sec in lab.sections:
                lines.append(f"- {sec.title}: {sec.text}")
    else:
        names = ", ".join(n for n, _ in info.medicines)
        lines.append(f"What the labels say about taking {names} together:")
        for pair in info.pairs:
            if not pair.passages:
                lines.append(f"- {pair.a} and {pair.b}: neither label names the other or its class.")
                continue
            for p in pair.passages:
                if p.in_table:
                    lines.append(f"- {p.text} Full label: {p.url}")
                    continue
                note = " (the label says no change is needed)" if p.says_no_change else ""
                lines.append(f"- The {p.about} label ({p.section}) mentions {p.matched}{note}: \"{p.text}\"")
        if info.not_in_reference:
            lines.append("Not in the reference: " + ", ".join(info.not_in_reference) + ".")
    lines.append(info.disclaimer)
    lines.append(info.attribution)
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars].rsplit("\n", 1)[0] + "\n…\n" + info.disclaimer


# ---------------------------------------------------------------- command line


def cli_build(argv: list[str] | None = None) -> int:
    """``medika medicines build [--dest FILE]``: download the labels (about 35 MB, 19 requests)
    and write the reference (about 7 MB). Run by the installer; safe to run again."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="medika medicines build", description=cli_build.__doc__)
    parser.add_argument("--dest", type=Path, default=None, help=f"default: {default_path()}")
    args = parser.parse_args(argv)
    rows = read_label_list()

    def progress(f: float) -> None:
        print(f"\rReading medicine labels… {int(f * 100)}%", end="", file=sys.stderr, flush=True)

    try:
        records = fetch_records([s for _, _, s in rows], progress)
    except Exception as e:  # noqa: BLE001 - one plain line for the installer log
        print(f"\nCould not download the medicine labels: {e}", file=sys.stderr)
        return 1
    print(file=sys.stderr)
    if len(records) < 0.8 * len(rows):
        print(f"Only {len(records)} of {len(rows)} labels were found; keeping any older copy.", file=sys.stderr)
        return 1
    path = build(args.dest, records=records)
    print(f"Medicine reference: {len(records)} labels in {path}")
    return 0


# ---------------------------------------------------------------- the specialist


class MedicineReference:
    """Capability "medicines": what the FDA label says about a medicine, or about taking
    several together. Pure Python and SQLite; no model.

    ``run("medicines", SpecialistInput(text=...))``: one name gives the label sections; two
    or more names (one per line, or separated by commas) give the interaction passages.
    The answer is in ``SpecialistResult.text`` as plain text with the source and a
    disclaimer. Structured results: ``lookup`` and ``interactions`` (or the module functions).
    """

    name = "openfda-medicine-labels"
    capabilities = frozenset({"medicines"})

    def __init__(self, home: Path) -> None:
        self.home = home

    def available(self) -> bool:
        return default_path(self.home).exists()

    def lookup(self, name: str) -> MedicineInfo:
        return lookup_medicine(name, self.home)

    def interactions(self, names: Sequence[str]) -> InteractionReport:
        return interactions_between(names, self.home)

    async def run(self, capability, data):
        import asyncio

        from medika.contracts import SpecialistResult
        from medika.errors import BadRequest, ModelUnavailable

        if capability != "medicines":
            raise BadRequest("This add-on only looks up medicine labels.")
        if not self.available():
            raise ModelUnavailable("The medicine reference is not installed yet.")
        names = [n.strip() for n in re.split(r"[\n,;]+", data.text or "") if n.strip()]
        if not names:
            return SpecialistResult(specialist=self.name, text="")
        if len(names) == 1:
            info = await asyncio.to_thread(self.lookup, names[0])
        else:
            info = await asyncio.to_thread(self.interactions, names)
        return SpecialistResult(specialist=self.name, text=render(info))
