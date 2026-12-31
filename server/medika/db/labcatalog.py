"""The vault's view of the lab table. Owner: vault; the table itself is the brain's.

``medika.knowledge.labs`` (brain) is the one source of truth for lab names, LOINC codes,
units, conversions, reference ranges (by age and sex) and critical values. This module is a
thin adapter with the small API the vault and the importers use, so there is exactly one
table and importer flags, Results charts and the brain's facts always agree:

- ``lookup(title, code)`` -> ``LabInfo`` (key, name, LOINC, unit, synonyms) or None
- ``series_key(title, code)`` -> the stable, URL-safe key a series is grouped by
- ``norm_unit(unit)`` / ``convert(value, from_unit, to_unit, lab)``
- ``compute_flag(value, ref_low, ref_high, ...)``: critical values, then the report's own
  range, then the table's range for the person's age and sex (never a model)
- ``typical_range(lab, unit, sex, age)``
- ``BP_KEY`` and ``bp_flag``: blood pressure as one paired series (the table has systolic
  and diastolic separately; the pair is the vault's).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from medika.contracts import LabGuide, LabTopic
from medika.knowledge import guides
from medika.knowledge import labs as K

BP_KEY = "blood_pressure"
BP_CODES = ("85354-9", "55284-4", "35094-2")
_BP_TITLES = {"blood pressure", "bp", "blood pressure panel", "blood pressure systolic and diastolic",
              "blood pressure systolic diastolic"}


@dataclass(frozen=True)
class LabInfo:
    key: str
    name: str
    loinc: str | None
    unit: str | None
    synonyms: tuple[str, ...]
    kind: str
    what: str | None = None

    @property
    def unit_n(self) -> str:
        return norm_unit(self.unit)


_BP = LabInfo(BP_KEY, "Blood pressure", "85354-9", "mmHg",
              ("blood pressure", "bp", "systolic", "diastolic", "hypertension"), "vital")


# Everyday words people search with, added to the search index of matching results (the
# vault's own; never used to match titles or decide anything).
SEARCH_WORDS: dict[str, tuple[str, ...]] = {
    "ldl": ("bad cholesterol", "cholesterol"), "hdl": ("good cholesterol", "cholesterol"),
    "cholesterol_total": ("cholesterol",), "non_hdl": ("cholesterol",), "triglycerides": ("fats",),
    "glucose": ("blood sugar", "sugar", "diabetes"), "hba1c": ("blood sugar", "sugar", "diabetes"),
    "egfr": ("kidney function", "kidneys"), "creatinine": ("kidney function", "kidneys"),
    "uacr": ("kidneys", "protein in urine"), "bun": ("kidneys",),
    "tsh": ("thyroid",), "free_t4": ("thyroid",), "free_t3": ("thyroid",),
    "ferritin": ("iron stores", "iron", "anemia"), "hemoglobin": ("anemia",), "iron": ("anemia",),
    "alt": ("liver",), "ast": ("liver",), "ggt": ("liver",), "alp": ("liver", "bones"),
    "vitamin_d": ("sunshine vitamin",), "hs_crp": ("heart risk", "inflammation"),
    "crp": ("inflammation",), "esr": ("inflammation",), "psa": ("prostate",),
    "bp_systolic": ("blood pressure",), "bp_diastolic": ("blood pressure",),
    "heart_rate": ("pulse",), "resting_heart_rate": ("pulse",), "spo2": ("oxygen",),
}


def _info(d: K.LabDef) -> LabInfo:
    words = tuple(d.synonyms) + SEARCH_WORDS.get(d.key, ())
    return LabInfo(d.key, d.name, d.loinc[0] if d.loinc else None, d.unit, words, d.kind, d.what)


def reading_guide(key: str) -> LabGuide | None:
    guide = guides.BY_KEY.get(key)
    if not guide:
        return None
    return LabGuide(reference_id=guide.id, title=guide.title, insight=guide.insight,
                    question=guide.question, related=list(guide.related))


def library() -> list[LabTopic]:
    """The same source of names, aliases and guides as the personal results view."""
    return [
        LabTopic(key=d.key, title=d.name, what=d.what, codes=list(d.loinc),
                 aliases=list(dict.fromkeys(_info(d).synonyms)), guide=reading_guide(d.key))
        for d in sorted(K.LABS, key=lambda lab: lab.name.casefold()) if d.kind == "lab"
    ]


def _is_bp(title: str | None, code: str | None) -> bool:
    if code and code.strip() in BP_CODES:
        return True
    t = re.sub(r"[^a-z]+", " ", (title or "").lower()).strip()
    return t in _BP_TITLES


def lookup(title: str | None = None, code: str | None = None, unit: str | None = None) -> LabInfo | None:
    """The table entry for a test (LOINC code first, then the printed title; the unit only
    disambiguates, e.g. Neutrophils in % or in cells, and vetoes an impossible match)."""
    if _is_bp(title, code):
        return _BP
    try:
        d = K.canonical(title, code, unit)
    except Exception:  # noqa: BLE001 - a lookup must never break an import
        d = None
    return _info(d) if d is not None else None


def series_key(title: str | None, code: str | None, unit: str | None = None) -> str:
    """Stable, URL-safe key that groups the same test across labs (agreed rule): the table's
    key when it knows the test ("ldl", "hba1c"), else the code ("5671-3"), else the title's
    words joined by "-"."""
    lab = lookup(title, code, unit)
    if lab is not None:
        return lab.key
    if code and code.strip():
        return re.sub(r"[^a-z0-9.]+", "-", code.strip().lower()).strip("-") or "unnamed"
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    return "-".join(words) or "unnamed"


def norm_unit(unit: str | None) -> str:
    """One spelling per unit ('x10E3/uL' -> '10^3/uL', 'Cel' -> '°C'); '' for none."""
    return K.normalise_unit(unit) if unit else ""


def pretty_unit(unit: str | None) -> str | None:
    return norm_unit(unit) or None


def convert(value: float | None, from_unit: str | None, to_unit: str | None, lab: LabInfo | None) -> float | None:
    """Convert one test's value between units; None when the conversion is not standard."""
    if value is None:
        return None
    if norm_unit(from_unit) == norm_unit(to_unit):
        return float(value)
    if lab is None or lab.key == BP_KEY:
        return None
    try:
        return K.convert(float(value), from_unit or "", to_unit or "", lab.key)
    except (ValueError, ZeroDivisionError):
        return None


def compute_flag(
    value: float | None,
    ref_low: float | None,
    ref_high: float | None,
    *,
    ref_text: str | None = None,
    title: str | None = None,
    code: str | None = None,
    unit: str | None = None,
    kind: str | None = None,
    sex: str | None = None,
    age: float | None = None,
) -> str | None:
    """'critical_low' | 'low' | 'normal' | 'high' | 'critical_high', or None.

    ``ref_low``/``ref_high`` are the report's own range in ``unit``. Only labs and
    measurements are flagged. Computed in code, never by a model (design §5.4).
    """
    if value is None or kind not in (None, "lab", "vital"):
        return None
    lab = lookup(title, code, unit)
    if lab is not None and (lab.key == BP_KEY or (kind == "lab" and lab.unit and not unit)):
        # A pair is flagged separately. A bare lab number might be in another
        # system of units. Only its own printed limits can be used safely.
        lab = None
    result = K.flag(lab.key if lab else None, value, unit, age=age, sex=sex,
                    ref_low=ref_low, ref_high=ref_high)
    if ref_text and ref_text.strip() and result not in ("critical_low", "critical_high"):
        # A printed strict limit is different from an inclusive interval at
        # its boundary. Never substitute a general range for unparsed wording.
        cutoff = re.fullmatch(r"\s*(<|>|<=|>=|≤|≥)\s*([+-]?\d*\.?\d+)\s*", ref_text)
        if cutoff:
            op, limit = cutoff[1], float(cutoff[2])
            if op in ("<", "<=", "≤"):
                return "high" if value > limit or (op == "<" and value == limit) else "normal"
            return "low" if value < limit or (op == ">" and value == limit) else "normal"
        if ref_low is None and ref_high is None:
            return None
    return result


def typical_range(
    lab: LabInfo, unit: str | None, sex: str | None = None, age: float | None = None
) -> tuple[float | None, float | None]:
    """The table's range for this age and sex, in ``unit`` (None where unknown)."""
    if lab.key == BP_KEY:
        return (90, 129) if age is None or age >= 18 else (None, None)
    r = K.reference_range(lab.key, age, sex)
    if r is None:
        return None, None
    target = unit or r.unit
    return (
        convert(r.low, r.unit, target, lab) if r.low is not None else None,
        convert(r.high, r.unit, target, lab) if r.high is not None else None,
    )


def bp_flag(systolic: float | None, diastolic: float | None) -> str | None:
    """Adult blood pressure: high from 130 systolic or 80 diastolic, low under 90/60;
    180 systolic or 120 diastolic and up is critical (a hypertensive crisis reading)."""
    if systolic is None and diastolic is None:
        return None
    if (systolic is not None and systolic >= 180) or (diastolic is not None and diastolic >= 120):
        return "critical_high"
    if (systolic is not None and systolic > 129) or (diastolic is not None and diastolic > 79):
        return "high"
    if (systolic is not None and systolic < 90) or (diastolic is not None and diastolic < 60):
        return "low"
    return "normal"


def display(
    title: str | None, code: str | None = None, unit: str | None = None, kind: str | None = None
) -> tuple[str, str | None]:
    """(name, unit) to show for a lab or measurement: the one display table
    (``medika.knowledge.labs.display``). Unknown tests keep their printed title; with
    ``kind="vital"`` a home reading keeps its plain name ("Blood sugar")."""
    if _is_bp(title, code):
        return "Blood pressure", K.display_unit(unit or "mmHg") or None
    try:
        d = K.display(title, code, unit, kind=kind)
    except Exception:  # noqa: BLE001 - showing a record must never fail on a name
        return (title or "").strip(), unit or None
    return d.name, d.unit or None


def range_note(
    value: float | None, *, title: str | None = None, code: str | None = None,
    unit: str | None = None, age: float | None = None,
) -> str | None:
    """A plain-words note to show instead of a flag (``medika.knowledge.labs.range_note``)."""
    if value is None:
        return None
    lab = lookup(title, code, unit)
    if lab is None or lab.key == BP_KEY:
        return None
    try:
        return K.range_note(lab.key, value, unit, age=age)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- series units (QA pass 4)

_SI_UNITS = ("mmol/L", "mmol/mol", "umol/L", "nmol/L", "pmol/L", "g/L")


def _known_units() -> frozenset[str]:
    units: set[str] = set()
    for d in K.LABS:
        units.add(K.normalise_unit(d.unit))
        units.update(K.normalise_unit(u) for u in d.units)
    units.update(K.normalise_unit(u) for (_k, u) in getattr(K, "_AFFINE", {}))
    units.update(K.normalise_unit(u) for u in getattr(K, "_UNIT_ALIASES", {}).values())
    return frozenset(u for u in units if u)


KNOWN_UNITS = _known_units()


def known_unit(unit: str | None) -> bool:
    """A real unit spelling (any test's), as opposed to a misread like "mg/dI"."""
    return norm_unit(unit) in KNOWN_UNITS


def repair_unit(unit: str | None, lab: LabInfo | None) -> str:
    """The normalised unit, with common misreads of a printed unit fixed when that makes it a
    unit this test is reported in ("mg/dI" or "mg/d1" -> "mg/dL")."""
    n = norm_unit(unit)
    if not unit or lab is None or lab.key == BP_KEY or convert(1.0, n, lab.unit, lab) is not None:
        return n
    for fixed in (unit.replace("I", "l"), unit.replace("1", "l"), unit.replace("I", "l").replace("1", "l"),
                  unit.replace("0", "O"), unit.replace("O", "0")):
        if fixed != unit and convert(1.0, fixed, lab.unit, lab) is not None:
            return norm_unit(fixed)
    return n


def preferred_unit(lab: LabInfo | None, prefer: str | None) -> str | None:
    """The unit a lab's whole series is shown in, from Settings.units: "us" = the table's
    conventional unit (mg/dL, %), "metric" = its SI unit when there is one (mmol/L,
    mmol/mol, µmol/L...). None for measurements (the interface converts those) and for
    tests the table does not know (the series then uses the unit most results came in)."""
    if lab is None or lab.key == BP_KEY or lab.kind == "vital" or not lab.unit:
        return None
    if prefer == "metric":
        for si in _SI_UNITS:
            if convert(1.0, lab.unit, si, lab) is not None:
                return norm_unit(si)
    return norm_unit(lab.unit)
