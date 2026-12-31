"""Shared helpers for every importer: drafts, dedupe keys, dates, numbers, ranges, flags.

Owner: importers. Pure functions, no heavy imports (this module is imported at app start).

Conventions used by every importer (decisions recorded in design §12, "importers" entries):

- ``occurred_at`` keeps the time *as the source wrote it*, in ISO 8601 with its UTC offset
  (``2024-01-10T20:15:00-08:00``), or a bare date (``2024-01-10``) when the source has only
  a date or the value is a daily roll-up. Converting evening readings to UTC would move them
  to the next day on every chart; keeping the offset keeps ``occurred_at[:10]`` the local day.
- Dedupe keys never contain the file hash or the import id, so next month's export (or the
  same lab arriving as both FHIR and C-CDA) upserts the same rows instead of adding copies.
- Units are kept as the source wrote them; ``medika.db.labcatalog`` normalises and converts
  when it builds a series. Flags come from code (``labcatalog.compute_flag``), never a model.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from medika.contracts import Flag, PatientHint, RecordIn, RecordKind, RecordStatus, Source

# Plural tallies shown on the import card ({"labs": 42, "medications": 3}).
COUNT_KEYS: dict[str, str] = {
    "lab": "labs", "vital": "vitals", "medication": "medications", "condition": "conditions",
    "allergy": "allergies", "immunization": "immunizations", "procedure": "procedures",
    "encounter": "visits", "document": "documents", "imaging": "images", "note": "notes",
    "symptom": "symptoms",
}


# ---------------------------------------------------------------- drafts


@dataclass
class Draft:
    """A record before we know whose it is. ``to_record`` adds member, import and file."""

    kind: RecordKind
    title: str
    key: str  # dedupe key (already hashed or a readable stable string; hashed on output)
    summary: str | None = None
    occurred_at: str | None = None
    ended_at: str | None = None
    status: RecordStatus | None = None
    code_system: str | None = None
    code: str | None = None
    value_num: float | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    flag: Flag | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    provider: str | None = None
    file_id: str | None = None
    confidence: float | None = 1.0
    search_text: str | None = None
    held: bool = False  # waits for the person's review before it counts anywhere

    def to_record(
        self, *, member_id: str, source: Source, import_id: str | None,
        file_id: str | None = None,
    ) -> RecordIn:
        title = trim_title(self.title) or "Untitled"
        return RecordIn(
            member_id=member_id, kind=self.kind, title=title,
            summary=_clip(self.summary, 2000), occurred_at=self.occurred_at,
            ended_at=self.ended_at, status=self.status, code_system=self.code_system,
            code=self.code, value_num=_finite(self.value_num), value_text=_clip(self.value_text, 2000),
            unit=self.unit, ref_low=_finite(self.ref_low), ref_high=_finite(self.ref_high),
            ref_text=_clip(self.ref_text, 200), flag=self.flag, detail=_jsonable(self.detail),
            provider=_clip(self.provider, 300), source=source, import_id=import_id,
            file_id=self.file_id or file_id, dedupe_key=hash_key(self.key),
            confidence=self.confidence, search_text=_clip(self.search_text, 60_000),
            **({"held": self.held} if "held" in RecordIn.model_fields else {}),
        )


def _clip(s: str | None, n: int) -> str | None:
    if s is None:
        return None
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _finite(x: float | None) -> float | None:
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _jsonable(d: Any) -> Any:
    """Drop Nones and empty values from detail so detail_json stays small and readable.
    Never turns None into the string "None"."""
    if d is None:
        return None
    if isinstance(d, str) and d.strip() in ("None", "null", "nan"):
        return None
    if isinstance(d, dict):
        out = {}
        for k, v in d.items():
            v = _jsonable(v)
            if v is None or v == "" or v == [] or v == {}:
                continue
            out[str(k)] = v
        return out
    if isinstance(d, (list, tuple)):
        return [_jsonable(v) for v in d if v is not None]
    if isinstance(d, float) and not math.isfinite(d):
        return None
    if isinstance(d, (str, int, float, bool)):
        return d
    return str(d)


def hash_key(*parts: Any) -> str:
    """Stable dedupe key: sha1 of the normalised parts (32 hex chars)."""
    raw = "|".join("" if p is None else norm_key_part(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]


def norm_key_part(p: Any) -> str:
    if isinstance(p, float):
        return f"{p:.6g}"
    s = unicodedata.normalize("NFKC", str(p)).strip().casefold()
    return re.sub(r"\s+", " ", s)


def fact_key(kind: str, code: str | None, title: str, when: str | None, *extra: Any) -> str:
    """Content key shared by every structured importer, so the same lab from FHIR, C-CDA and
    a PDF lands once: kind, the source's own code (else, for labs and measurements, the lab
    table's series key, else the normalised title), the local day, then extras. Coded data
    never depends on the lab table, so editing the table cannot change its keys (D87)."""
    from medika.db.labcatalog import series_key

    if code and code.strip():
        ident = "code:" + code.strip()
    elif kind in ("lab", "vital"):
        ident = series_key(title, None)
    else:
        ident = norm_title(title)
    day = (when or "")[:10]
    return "|".join([kind, ident, day, *(norm_key_part(e) for e in extra if e is not None)])


def norm_title(title: str | None) -> str:
    if not title:
        return ""
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", t))


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    s = _CONTROL.sub(" ", str(s))
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


# ---------------------------------------------------------------- numbers


_NUM = re.compile(r"^[<>≤≥=~]*\s*[-+]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$")


def parse_number(s: Any) -> float | None:
    """'1,234.5' -> 1234.5; '6.1' -> 6.1; '<5' -> None (a comparator is not a value)."""
    if s is None:
        return None
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return _finite(float(s))
    t = str(s).strip()
    if not t or t[0] in "<>≤≥":
        return None
    t = t.lstrip("=~ ")
    if not re.fullmatch(r"[-+]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?", t) or not re.search(r"\d", t):
        return None
    return _finite(float(t.replace(",", "")))


@dataclass
class RefRange:
    low: float | None = None
    high: float | None = None
    text: str | None = None
    band: str | None = None  # the printed label of the band used ("2-6 y", "Female")


_RANGE_DASH = re.compile(
    r"(?<![\d.])(?P<lo>\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(?P<hi>\d+(?:\.\d+)?)(?![\d.])"
)
_RANGE_CMP = re.compile(r"(?P<op><=|>=|<|>|≤|≥)\s*=?\s*(?P<v>\d+(?:\.\d+)?)")


def parse_range(text: str | None) -> RefRange:
    """'4.0-5.6', '4.0 - 5.6', '<100', '>=40', '0.6 to 1.2 mg/dL' -> low/high (text kept as printed)."""
    if not text:
        return RefRange()
    t = clean_text(text)
    # "150,000-400,000" (thousands) and "3,5-5,1" (decimal commas, as on European reports)
    u = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t))
    # Keep the decimal in e.g. ".4 - 1.2", "0 - .005" and "<,5".
    u = re.sub(r"(?<![\w.,])[.,](?=\d)", "0.", u)
    m = _RANGE_DASH.search(u)
    if m:
        lo, hi = float(m["lo"].replace(",", ".")), float(m["hi"].replace(",", "."))
        if lo <= hi:
            return RefRange(lo, hi, t)
    m = _RANGE_CMP.search(u)
    if m:
        v = float(m["v"].replace(",", "."))
        if m["op"] in ("<", "<=", "≤"):
            return RefRange(None, v, t)
        return RefRange(v, None, t)
    return RefRange(None, None, t)


# Interpretation codes (HL7 v3 ObservationInterpretation, used by FHIR and C-CDA) -> flag.
_INTERP: dict[str, Flag] = {
    "H": "high", "HH": "critical_high", "HU": "critical_high", "H>": "critical_high",
    "L": "low", "LL": "critical_low", "LU": "critical_low", "L<": "critical_low",
    "N": "normal", "A": "abnormal", "AA": "abnormal", "POS": "abnormal", "DET": "abnormal",
    "NEG": "normal", "ND": "normal", ">": "high", "<": "low", "R": "abnormal",
    "HIGH": "high", "LOW": "low", "NORMAL": "normal", "ABNORMAL": "abnormal",
    "CRITICAL": "abnormal", "CRIT": "abnormal",
}


def interp_flag(code: str | None) -> Flag | None:
    if not code:
        return None
    return _INTERP.get(code.strip().upper())


def age_at(birth_date: str | None, when: str | None) -> float | None:
    """Age in years (fractional) on the day of ``when``; None when either is unknown."""
    if not birth_date or not when:
        return None
    try:
        b = date.fromisoformat(birth_date[:10])
        w = date.fromisoformat(when[:10])
    except ValueError:
        return None
    days = (w - b).days
    return days / 365.25 if days >= 0 else None


def lab_flag(
    value: float | None, low: float | None, high: float | None, *, explicit: Flag | None = None,
    title: str | None = None, code: str | None = None, unit: str | None = None,
    kind: str = "lab", sex: str | None = None, birth_date: str | None = None,
    when: str | None = None,
) -> Flag | None:
    """The report's own interpretation wins (it knows critical limits); else compare to the
    report's range; else the lab table's range for the person's age on that day and sex
    (labcatalog.compute_flag; children never get adult ranges). Never a model."""
    if explicit:
        return explicit
    if value is None:
        return None
    from medika.db.labcatalog import compute_flag

    age = age_at(birth_date, when)  # None when unknown: labcatalog owns that rule, as in charts
    f = compute_flag(value, low, high, title=title, code=code, unit=unit, kind=kind, sex=sex, age=age)
    return f  # type: ignore[return-value]


def bp_flag_for(systolic: float | None, diastolic: float | None, *, birth_date: str | None = None,
                when: str | None = None) -> Flag | None:
    """Adult blood-pressure flag, or None for a child (children's limits depend on height
    and age; the vault does the same)."""
    from medika.db.labcatalog import bp_flag

    age = age_at(birth_date, when)
    if age is not None and age < 18:
        return None
    return bp_flag(systolic, diastolic)  # type: ignore[return-value]


@dataclass
class Who:
    """The member a job writes for, as far as flags need: sex and birth date."""

    sex: str | None = None
    birth_date: str | None = None


def who(vault, member_id: str | None) -> Who:
    if not member_id:
        return Who()
    try:
        m = vault.get_member(member_id)
    except Exception:
        return Who()
    return Who(m.sex, m.birth_date)


# ---------------------------------------------------------------- dates

_TZ_TAIL = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")


def _fmt(dt: datetime) -> str:
    """ISO 8601 with the source's offset, seconds precision (``Z`` for UTC)."""
    if dt.tzinfo is None:
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    off = dt.utcoffset() or timedelta(0)
    if off == timedelta(0):
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt.isoformat(timespec="seconds")


def _valid_date(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_when(s: Any) -> str | None:
    """Any date or time a health file uses -> ISO 8601 (offset kept) or a bare date.

    Handles FHIR (``2020``, ``2020-03``, ``2020-03-04``, ``2020-03-04T09:30:00-05:00``),
    HL7 v3 TS (``20200304``, ``202003040930-0500``, ``20200304093000.000+0000``), Apple
    Health (``2024-01-10 08:00:05 -0800``), DICOM (``20200304`` + ``093000``), and the dates
    printed on US reports (``03/04/2025``, ``3/4/25``, ``Mar 4, 2025``, ``04-Mar-2025``).
    Partial dates are completed to the first of the month/year. Returns None if unsure.
    """
    if s is None:
        return None
    t = clean_text(str(s))
    if not t:
        return None
    # Apple Health: "2024-01-10 08:00:05 -0800"
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})?", t)
    if m:
        y, mo, d, hh, mi = (int(m[i]) for i in range(1, 6))
        ss = int(m[6] or 0)
        tz = _tz(m[7])
        try:
            return _fmt(datetime(y, mo, d, hh, mi, min(ss, 59), tzinfo=tz))
        except ValueError:
            return _valid_date(y, mo, d)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return _valid_date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{4})-(\d{2})", t)
    if m:
        return _valid_date(int(m[1]), int(m[2]), 1)
    m = re.fullmatch(r"(\d{4})", t)
    if m and 1900 <= int(m[1]) <= 2100:
        return f"{m[1]}-01-01"
    # HL7 TS: YYYYMMDD[HHMM[SS[.SSSS]]][+/-ZZZZ]
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:(\d{2})(\d{2})(?:(\d{2})(?:\.\d+)?)?)?([+-]\d{4})?", t)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        if m[4] is None:
            return _valid_date(y, mo, d)
        try:
            return _fmt(datetime(y, mo, d, int(m[4]), int(m[5]), min(int(m[6] or 0), 59), tzinfo=_tz(m[7])))
        except ValueError:
            return _valid_date(y, mo, d)
    m = re.fullmatch(r"(\d{4})(\d{2})", t)
    if m:
        return _valid_date(int(m[1]), int(m[2]), 1)
    # US numeric: 03/04/2025, 3/4/25 (month first), optionally followed by a time
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?", t)
    if m:
        mo, d, y = int(m[1]), int(m[2]), int(m[3])
        if y < 100:
            y += 2000 if y < 50 else 1900
        day = _valid_date(y, mo, d)
        if day and m[4]:
            hh = int(m[4]) % 12 + (12 if (m[7] or "").lower() == "pm" else 0) if m[7] else int(m[4])
            try:
                return datetime(y, mo, d, hh, int(m[5]), int(m[6] or 0)).strftime("%Y-%m-%dT%H:%M:%S")
            except ValueError:
                return day
        return day
    # "Mar 4, 2025", "March 4 2025", "04-Mar-2025", "4 Mar 2025"
    m = re.match(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", t)
    if m and m[1][:3].lower() in _MONTHS:
        return _valid_date(int(m[3]), _MONTHS[m[1][:3].lower()], int(m[2]))
    m = re.match(r"^(\d{1,2})[-\s]([A-Za-z]{3,9})[-\s,]+(\d{4})", t)
    if m and m[2][:3].lower() in _MONTHS:
        return _valid_date(int(m[3]), _MONTHS[m[2][:3].lower()], int(m[1]))
    # Python's own ISO parser as a last resort (fractions, odd offsets)
    try:
        return _fmt(datetime.fromisoformat(t.replace("Z", "+00:00")))
    except ValueError:
        return None


def _tz(s: str | None) -> timezone | None:
    if not s:
        return None
    if s == "Z":
        return UTC
    s = s.replace(":", "")
    sign = -1 if s[0] == "-" else 1
    try:
        return timezone(sign * timedelta(hours=int(s[1:3]), minutes=int(s[3:5])))
    except ValueError:
        return None


def to_date(s: Any) -> str | None:
    w = parse_when(s)
    return w[:10] if w else None


def plausible(when: str | None) -> str | None:
    """Drop dates no health record can have (before 1900 or more than a year ahead)."""
    if not when:
        return None
    y = int(when[:4]) if when[:4].isdigit() else 0
    if y < 1900 or y > datetime.now(UTC).year + 1:
        return None
    return when


# ---------------------------------------------------------------- people


def person_name(given: Any = None, family: Any = None, text: Any = None) -> str | None:
    """'Jane Q', 'Doe' -> 'Jane Q Doe'. Accepts lists for given names."""
    if text and clean_text(text):
        return clean_text(text)
    if isinstance(given, (list, tuple)):
        given = " ".join(str(g) for g in given if g)
    parts = [clean_text(given), clean_text(family)]
    name = " ".join(p for p in parts if p)
    return name or None


def tidy_name(name: str | None) -> str | None:
    """'DOE^JANE^Q' or 'DOE, JANE' -> 'Jane Q Doe'; strips the digits Synthea appends."""
    if not name:
        return None
    n = clean_text(name)
    if "^" in n:
        parts = [p for p in n.split("^") if p]
        n = " ".join(parts[1:] + parts[:1]) if len(parts) > 1 else parts[0] if parts else ""
    elif "," in n and n.count(",") == 1:
        last, first = (p.strip() for p in n.split(","))
        n = f"{first} {last}".strip()
    n = re.sub(r"(?<=[A-Za-z])\d+\b", "", n)  # Synthea: "Dan465 Hansen121"
    n = re.sub(r"\s+", " ", n).strip()
    if n.isupper() or n.islower():
        n = " ".join(w.capitalize() for w in n.split())
    return n or None


_SEX = {"f": "female", "female": "female", "m": "male", "male": "male",
        "hkbiologicalsexfemale": "female", "hkbiologicalsexmale": "male",
        "o": "unknown", "other": "unknown", "u": "unknown", "un": "unknown", "unknown": "unknown",
        "hkbiologicalsexother": "unknown", "hkbiologicalsexnotset": None}


def norm_sex(s: Any) -> str | None:
    if not s:
        return None
    return _SEX.get(str(s).strip().lower())


def hint(name: str | None = None, birth_date: str | None = None, sex: str | None = None) -> PatientHint | None:
    name = tidy_name(name)
    bd = to_date(birth_date) if birth_date else None
    sx = norm_sex(sex)
    if not (name or bd):
        return None
    return PatientHint(name=name, birth_date=bd, sex=sx)  # type: ignore[arg-type]


def names_agree(a: str | None, b: str | None) -> bool:
    """True when two names plausibly name the same person (shared word of 2+ letters)."""
    def toks(x: str | None) -> set[str]:
        x = unicodedata.normalize("NFKD", x or "").encode("ascii", "ignore").decode().lower()
        return {t for t in re.findall(r"[a-z]+", x) if len(t) > 1}
    ta, tb = toks(a), toks(b)
    return bool(ta and tb and ta & tb)


# ---------------------------------------------------------------- titles

_LOINC_NOISE = re.compile(
    r"\s*\[[^\]]*\]|\s+in\s+(?:serum,?\s+plasma\s+or\s+blood|serum\s+or\s+plasma|blood|serum|plasma|"
    r"urine|arterial blood|venous blood|capillary blood|body fluid|cerebral spinal fluid)\b.*$|"
    r"\s+by\s+(?:automated count|manual count|calculation|creatinine-based formula).*$",
    re.I,
)


def short_title(title: str, code: str | None = None) -> str:
    """A plain test name: labcatalog's name when it knows the test, else the long LOINC name
    without its bracketed property and specimen ('Cholesterol [Mass/volume] in Serum or
    Plasma' -> 'Cholesterol')."""
    from medika.db.labcatalog import lookup

    lab = lookup(title, code)
    if lab is not None:
        return lab.name
    t = _LOINC_NOISE.sub("", title or "").strip(" ,;")
    return t or title


def trim_title(title: str | None, limit: int = 90) -> str:
    """Keep titles short enough for a timeline row; long billing-code descriptions are cut at
    their first clause ("Office or other outpatient visit for ..., which requires ...")."""
    t = clean_text(title)
    if len(t) <= limit:
        return t
    for sep in (", which", ". ", "; ", " - ", ", "):
        i = t.find(sep)
        if 12 <= i <= limit:
            return t[:i]
    cut = t[:limit].rsplit(" ", 1)[0]
    return cut + "…"


def implausible(title: str | None, value: float | None, unit: str | None, code: str | None = None) -> bool:
    """True when a value is wildly outside anything a person could have (more than ten times
    beyond the typical range): the sign of a misread row, not of an unusual result."""
    if value is None:
        return False
    from medika.db.labcatalog import lookup, typical_range

    lab = lookup(title, code, unit)
    if lab is None:
        return False
    try:
        lo, hi = typical_range(lab, unit)
    except Exception:
        return False
    if hi is not None and hi > 0 and value > hi * 10:
        return True
    return bool(lo is not None and lo > 0 and value < lo / 10)


def _given(name: str | None) -> set[str]:
    return {t for t in re.findall(r"[a-z]+", unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore")
                                  .decode().lower()) if len(t) > 1}


def contradicts(member, hint) -> bool:
    """True when a file plainly names someone other than ``member``: a different birth date,
    or (when the family member has a full name) a different first name. A member called just
    "Mom" can only be ruled out by birth date."""
    if hint is None:
        return False
    if hint.birth_date and member.birth_date and hint.birth_date[:10] != member.birth_date[:10]:
        return True
    m = (member.name or "").split()
    if hint.name and len(m) >= 2:
        mt, ht = _given(member.name), _given(hint.name)
        first_m = _given(m[0])
        first_h = _given(hint.name.split()[0]) if hint.name.split() else set()
        return not ((first_m & ht) or (first_h & mt))
    return False


def exact_match(member, hint) -> bool:
    """The file's name and birth date both match this member."""
    return bool(hint and hint.name and hint.birth_date and member.birth_date
                and hint.birth_date[:10] == member.birth_date[:10] and not contradicts(member, hint)
                and names_agree(member.name, hint.name))


def same_patient(a, b) -> bool:
    """Two files name the same person (or neither names anyone)."""
    if a is None or b is None:
        return a is None and b is None
    if a.birth_date and b.birth_date and a.birth_date[:10] != b.birth_date[:10]:
        return False
    if a.name and b.name:
        return _given(a.name) == _given(b.name) or (names_agree(a.name, b.name) and bool(a.birth_date))
    return bool(a.birth_date and a.birth_date == b.birth_date) or (not a.name and not b.name)


# ---------------------------------------------------------------- medicines

_UNITS_LOWER = {"MG": "mg", "MCG": "mcg", "ML": "mL", "G": "g", "UNT": "units", "MEQ": "mEq", "HR": "hr"}


def tidy_med_name(name: str | None) -> str:
    """Prescription database names made readable: 'NDA020983 200 ACTUAT albuterol 0.09
    MG/ACTUAT Metered Dose Inhaler' -> 'Albuterol 0.09 mg per puff Metered Dose Inhaler
    (200 puffs)'; 'lisinopril 10 MG Oral Tablet' -> 'Lisinopril 10 mg Oral Tablet'."""
    n = clean_text(name)
    if not n or n.lower() in ("none", "null"):
        return ""
    n = re.sub(r"\b(?:NDA|ANDA|BLA)\d{4,}\b\s*", "", n)
    puffs = re.search(r"\b(\d+)\s+ACTUAT\b", n)
    n = re.sub(r"\b\d+\s+ACTUAT\b\s*", "", n)
    shouting = n.isupper()
    n = re.sub(r"/ACTUAT\b", " per puff", n)
    n = re.sub(r"\b(MG|MCG|ML|G|UNT|MEQ|HR)\b", lambda m: _UNITS_LOWER[m.group(1)], n)
    n = re.sub(r"\s+", " ", n).strip(" ,")
    if shouting:  # "ATORVASTATIN 10 MG TABLET" -> "Atorvastatin 10 mg Tablet"
        n = " ".join(w if w in _UNITS_LOWER.values() or not w.isalpha() else w.capitalize() for w in n.split())
    if puffs:
        n += f" ({puffs.group(1)} puffs)"
    if n and n[0].islower():
        n = n[0].upper() + n[1:]
    return n


_STRENGTH = re.compile(
    r"(?P<nums>\d+(?:\.\d+)?(?:\s*[-/]\s*\d+(?:\.\d+)?)*)\s*(?P<unit>mg|mcg|g|ml|units?|iu|%|meq)\b", re.I)


def split_strength(text: str) -> tuple[str, str | None, str]:
    """'Amoxicillin-clavulanate 875-125 mg tablet, take 1 by mouth' ->
    ('Amoxicillin-clavulanate', '875 mg / 125 mg', 'tablet, take 1 by mouth')."""
    t = clean_text(text)
    m = _STRENGTH.search(t)
    if not m:
        return t, None, ""
    unit = m["unit"].lower().replace("ml", "mL")
    parts = [p for p in re.split(r"\s*[-/]\s*", m["nums"]) if p]
    strength = " / ".join(f"{p} {unit}" for p in parts)
    return t[: m.start()].strip(" ,"), strength, t[m.end():].strip(" ,")


_NUM_WORDS = {1: "once", 2: "twice", 3: "three times", 4: "four times"}
_PERIOD = {"d": "day", "h": "hour", "wk": "week", "mo": "month", "min": "minute", "a": "year"}


def frequency_words(frequency: Any, period: Any, unit: str | None) -> str | None:
    """FHIR timing in words: (1, 1, 'd') -> 'once a day'; (1, 8, 'h') -> 'every 8 hours'."""
    try:
        f = int(float(frequency))
        p = float(period)
    except (TypeError, ValueError):
        return None
    word = _PERIOD.get((unit or "").strip())
    if not word or f <= 0 or p <= 0:
        return None
    p_txt = f"{p:g}"
    if p == 1:
        return f"{_NUM_WORDS.get(f, f'{f} times')} a {word}"
    if f == 1:
        return f"every {p_txt} {word}s"
    return f"{_NUM_WORDS.get(f, f'{f} times')} every {p_txt} {word}s"


def dose_words(value: Any, unit: str | None) -> str | None:
    v = parse_number(value)
    if v is None:
        return None
    u = clean_text(unit)
    u = {"{tbl}": "tablet", "tab": "tablet", "{puff}": "puff"}.get(u.lower(), u)
    if u.lower() in ("none", "1", "{unit}"):
        u = ""
    if u in ("tablet", "capsule", "puff") and v != 1:
        u += "s"
    return f"{v:g} {u}".strip()


def date_words(d: str | None) -> str:
    """'1984-03-09' -> 'March 9, 1984' (what people read; the raw form is for machines)."""
    try:
        x = date.fromisoformat((d or "")[:10])
    except ValueError:
        return d or ""
    return f"{x.strftime('%B')} {x.day}, {x.year}"


# ---------------------------------------------------------------- ranges by sex and age

_LABEL_WORDS = (r"(?:adult\s+)?(?:male|female|men|women|man|woman|boys?|girls?|m|f|child(?:ren)?|infant|"
                r"newborn|adult|adolescent|pediatric|paediatric)")
_BAND = r"\d+(?:\.\d+)?\s*(?:-|–|to)\s*\d+(?:\.\d+)?\s*(?:y|yr|yrs|years?|mo|months?)\b"
_LABEL_START = re.compile(rf"(?i)^\s*(?:{_LABEL_WORDS}\b|{_BAND})")


class _Seg:
    def __init__(self, label: str, rng: str) -> None:
        self._d = {"label": label, "range": rng}

    def __getitem__(self, k: str) -> str:
        return self._d[k]


def _seg(s: str) -> _Seg | None:
    """'Female: 12.0-15.5', 'Child 6-12 y: 11.5-15.5', 'Male 0.74-1.35' -> label + range."""
    if not _LABEL_START.match(s):
        return None
    if ":" in s or "=" in s:
        label, rng = re.split(r"\s*[:=]\s*", s, maxsplit=1)
    else:
        m = re.search(r"[<>≤≥]?\s*\d", s)
        if not m:
            return None
        label, rng = s[: m.start()], s[m.start():]
    return _Seg(label.strip(), rng.strip())


_AGE_BRACKET = re.compile(r"(?i)(?P<lo>\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<hi>\d+(?:\.\d+)?)\s*(?P<u>y|yr|yrs|years?|mo|months?)\b")
_AGE_OVER = re.compile(r"(?i)(?:>|over|≥|>=)\s*(?P<n>\d+)\s*(?:y|yr|yrs|years?)\b")


def choose_range(text: str | None, *, sex: str | None = None, age: float | None = None) -> RefRange:
    """The reference range that applies to this person when a report prints several
    ("Male: 13.5-17.5 / Female: 12.0-15.5 / Child 6-12 y: 11.5-15.5"). Age brackets are never
    read as the range. With several ranges and nothing to choose by, no range is used (the
    text is kept), so nobody is flagged against someone else's range."""
    if not text:
        return RefRange()
    t = clean_text(text).translate(_CYRILLIC_LOOKALIKE)  # OCR's "2-6 у" is "2-6 y"
    segs = [s for s in re.split(rf"(?i)\s*(?:/|;|\||\n|,(?=\s))\s*(?=[A-Za-z]|{_BAND})"
                                rf"|\s+(?=(?:{_LABEL_WORDS})\b[^:\d]{{0,20}}(?:{_BAND})?\s*:)", t) if s.strip()]
    labelled = [m for m in (_seg(s) for s in segs) if m]
    if len(labelled) < 2:
        m = _seg(t)
        if m and (b := _AGE_BRACKET.search(m["label"])):  # one age band: only if it is theirs
            lo, hi = float(b["lo"]), float(b["hi"])
            if b["u"].lower().startswith("m"):
                lo, hi = lo / 12, hi / 12
            if age is None or not (lo <= age <= hi + 0.999):
                return RefRange(None, None, t)
        core = m["range"] if m else t
        band = m["label"] if m else None
        core = _AGE_BRACKET.sub("", core) if _AGE_BRACKET.search(m["label"] if m else "") else core
        rr = parse_range(core)
        return RefRange(rr.low, rr.high, t, band)
    best = None
    best_score = -1
    for m in labelled:
        label = m["label"].lower()
        score = 0
        is_child = bool(re.search(r"child|infant|newborn|boy|girl|adolescent|pediatric|paediatric", label))
        b = _AGE_BRACKET.search(label)
        over = _AGE_OVER.search(label)
        if age is not None:
            if b:
                lo, hi = float(b["lo"]), float(b["hi"])
                if b["u"].lower().startswith("m"):
                    lo, hi = lo / 12, hi / 12
                if not (lo <= age <= hi + 0.999):
                    continue
                score += 4
            elif over:
                if age < float(over["n"]):
                    continue
                score += 3
            elif is_child and age >= 18:
                continue
            elif "adult" in label and age < 18:
                continue
            elif is_child and age < 18:
                score += 3
        elif b or is_child:
            continue  # an age-specific range with no age to compare
        is_f = bool(re.search(r"\b(female|women|woman|girls?|f)\b", label))
        is_m = bool(re.search(r"\b(male|men|man|boys?|m)\b", label)) and not is_f
        if is_f or is_m:
            if sex not in ("female", "male"):
                continue
            if (sex == "female") != is_f:
                continue
            score += 2
        if score > best_score:
            best, best_score = m, score
    if best is None:
        return RefRange(None, None, t)
    rng = _AGE_BRACKET.sub("", best["range"]) if _AGE_BRACKET.search(best["label"]) is None else best["range"]
    rr = parse_range(rng)
    return RefRange(rr.low, rr.high, t, best["label"])


_VALUE_FLAG = re.compile(r"^\s*(?P<v>[<>]?\s*[-+]?\d[\d,]*(?:\.\d+)?)\s*\*?\s*(?P<f>HH|LL|H|L|A|AA|High|Low|Abnormal|Crit(?:ical)?)?\s*\*?\s*$", re.I)


def value_and_flag(raw: str | None) -> tuple[float | None, str | None, Flag | None]:
    """'6.8 H' -> (6.8, None, 'high'); '5.9H' -> (5.9, None, 'high'); '<5' -> (None, '<5', None);
    'Negative' -> (None, 'Negative', None)."""
    t = clean_text(raw)
    m = _VALUE_FLAG.match(t)
    if not m:
        return None, (t or None), None
    v = m["v"].replace(" ", "")
    f = interp_flag(m["f"]) if m["f"] else None
    if v[0] in "<>":
        return None, v, f
    return parse_number(v), None, f


# Vision sometimes returns Cyrillic look-alike letters in Latin text ("ТРО" for "TPO").
_CYRILLIC_LOOKALIKE = str.maketrans("АВСЕНКМОРТХаеорсухіЅѕІјԁ", "ABCEHKMOPTXaeopcyxiSsIjd")


def fold_ocr_digits(text: str) -> str:
    """OCR reads "1" as "|", "l" or "I" and "0" as "O" beside digits ("Collected |1/16/2026").
    For finding dates and numbers only; never for names or words."""
    text = re.sub(r"(?<=[\d/.-])[|lI]|[|lI](?=[\d/.-])", "1", text or "")
    return re.sub(r"(?<=\d)O|O(?=\d)", "0", text)


def latin_lookalikes(text: str) -> str:
    """Map Cyrillic look-alikes to Latin in lines that are otherwise Latin ("ТРО antibodies"),
    and leave real Cyrillic text alone."""
    out = []
    for line in text.split("\n"):
        cyr = sum(1 for c in line if "\u0400" <= c <= "\u04ff")
        lat = sum(1 for c in line if c.isascii() and c.isalpha())
        if cyr and lat > 2 * cyr:
            line = line.translate(_CYRILLIC_LOOKALIKE)
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------- one condition, many wordings

# Words that qualify a diagnosis without changing which one it is (ICD-10 style display
# names: "Hypertension, unspecified type", "Type 2 diabetes mellitus without complication").
_QUALIFIERS = {"unspecified", "nos", "essential", "primary", "without", "complication", "complications",
               "mellitus", "disorder", "the", "of", "and", "with", "a", "an", "long", "term", "current",
               "use", "insulin", "site"}


def condition_words(title: str | None) -> frozenset[str]:
    """The words that say which condition a title names, in any order. "type" counts only
    with its number ("Type 2 diabetes"); bracketed glosses count ("HTN (hypertension)")."""
    words = norm_title(title).split()
    out = set()
    for i, w in enumerate(words):
        if w == "type" and not (i + 1 < len(words) and words[i + 1].isdigit()):
            continue
        if w in _QUALIFIERS:
            continue
        out.add(w)
    return frozenset(out)


def same_condition(a: str | None, b: str | None) -> bool:
    """One title's words inside the other's, order ignored: "Diabetes mellitus type 2" and
    "Type 2 diabetes mellitus without complication"; "Acute cough" and "Cough". Different
    conditions stay apart ("Breast cancer", "Colon cancer"). Abbreviations are not expanded
    here ("HTN"); bracketed expansions are ("HTN (hypertension)" names hypertension)."""
    wa, wb = condition_words(a), condition_words(b)
    if not wa or not wb:
        return False
    if wa <= wb or wb <= wa:
        return True
    ga, gb = _gloss(a), _gloss(b)
    return any(x and y and (x <= y or y <= x) for x in (wa, ga) for y in (wb, gb) if (x, y) != (wa, wb))


def _gloss(title: str | None) -> frozenset[str]:
    """The words inside brackets ("HTN (hypertension)" -> hypertension), or empty."""
    m = re.search(r"\(([^)]+)\)", title or "")
    return condition_words(m.group(1)) if m else frozenset()
