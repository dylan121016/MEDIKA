"""Medicine names: clean up tagger output and normalise to RxNorm ingredients. No model.

The chemical tagger (trained on PubMed abstracts) also tags lab analytes ("Glucose 128
mg/dL") and some capitalised words. These rules drop or relabel those. The RxNorm table maps
brand and salt names to the ingredient a family would recognise ("Zoloft" and "sertraline
hydrochloride" both become sertraline), with its RxCUI.

The table is built from the RxNorm Current Prescribable Content (public domain, no licence
needed) by ``data/build_rxnorm.py`` and ships with MEDIKA (about 0.7 MB).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TABLE = Path(__file__).parent / "data" / "rxnorm_names.tsv"

# Units that mark a lab value ("Glucose 128 mg/dL"); a "chemical" followed by a number in one
# of these is a test result, not a medicine.
_LAB_VALUE_AFTER = re.compile(
    r"^\s*[:=]?\s*(?:was|is|of|at)?\s*[<>]?\s*\d[\d.,]*\s*"
    r"(?:mg/dl|mmol/l|umol/l|µmol/l|meq/l|g/dl|g/l|u/l|iu/l|ng/ml|pg/ml|mcg/dl|ug/dl|miu/l|"
    r"uiu/ml|ml/min|%|x10|k/ul|cells|mm/hr|seconds|sec)",
    re.I,
)
_LAB_WORDS_BEFORE = re.compile(r"(?:serum|plasma|urine|blood|fasting|level of|levels?)\s*$", re.I)
_LAB_WORDS_AFTER = re.compile(r"^\s*(?:levels?|concentrations?|was (?:high|low|normal)|ratio)\b", re.I)

# Words the chemical tagger picks up that are never a medicine on their own.
_NOT_MEDICINE = {
    "prn", "bid", "tid", "qid", "qd", "qhs", "po", "iv", "im", "sc", "sq", "pcp", "dob", "mrn",
    "a1c", "hba1c", "ldl", "hdl", "alt", "ast", "egfr", "bmi", "bp", "hr", "tablet", "tablets",
    "capsule", "capsules", "dose", "doses", "medication", "medications", "meds", "drug", "drugs",
    "oxygen", "water", "alcohol", "food", "allergic", "allergy", "allergies",
    "mg", "mcg", "ug", "ml", "iu", "units", "unit", "puffs", "puff", "drops",
}

_TRAILING_DOSE = re.compile(r"(?:\s+(?:\d[\d.,/]*|mg|mcg|ug|ml|iu|units?|%))+$", re.I)


def trim_dose(text: str, start: int, end: int) -> int:
    """New end for a medicine span without a trailing strength: "Synthroid 88" -> "Synthroid"."""
    m = _TRAILING_DOSE.search(text[start:end])
    return start + m.start() if m and m.start() > 0 else end


@dataclass(frozen=True)
class Normalised:
    ingredient: str  # lower case, "metformin" or "amoxicillin / clavulanate"
    rxcui: str | None  # None for multi-ingredient brands with no single concept
    matched: str  # the table entry that matched


@lru_cache(maxsize=1)
def _table() -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    if not TABLE.exists():
        return rows
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, ingredient, cui, _tty = line.split("\t")
        rows[name] = (ingredient, cui)
    return rows


def normalise(mention: str) -> Normalised | None:
    """Map "Glucophage 500mg", "SERTRALINE 50MG TABLETS", "Children's Tylenol" to RxNorm."""
    t = _table()
    if not t:
        return None
    s = mention.lower().strip()
    s = re.sub(r"[®™]", "", s)
    candidates = [s]
    # strip strengths and dose forms: "sertraline 50mg tablets" -> "sertraline"
    s2 = re.sub(r"\b\d[\d.,/]*\s*(?:mg|mcg|g|ml|units?|%|iu)\b.*$", "", s).strip()
    s2 = re.sub(r"\b(?:tablets?|capsules?|oral|solution|suspension|inhaler|cream|ointment|"
                r"extended release|er|xr|sr|hfa|chewable|children'?s|infants'?|junior|"
                r"strength|extra|maximum)\b", " ", s2)
    s2 = re.sub(r"\s+", " ", s2).strip(" -,")
    candidates.append(s2)
    words = s2.split()
    # longest leading run of words that is in the table: "atorvastatin calcium" etc.
    for n in range(len(words), 0, -1):
        candidates.append(" ".join(words[:n]))
    for c in candidates:
        if c in t:
            ingredient, cui = t[c]
            return Normalised(ingredient, cui or None, c)
    return None


def classify(text: str, start: int, end: int) -> str | None:
    """Decide what a span the chemical tagger found really is: "medication", "test" (a lab
    analyte with a value or the word "level"), or None (drop it)."""
    mention = text[start:end]
    key = mention.lower().strip()
    if key in _NOT_MEDICINE or len(key) < 3 or not re.search(r"[a-z]", key):
        return None
    lab = _LAB_VALUE_AFTER.match(text[end:end + 40])
    if lab and lab.group(0).rstrip().endswith("%") and normalise(mention) is not None:
        lab = None  # "hydrocortisone 1% cream" is a strength, not a result
    if lab or _LAB_WORDS_AFTER.match(text[end:end + 30]):
        return "test"
    if _LAB_WORDS_BEFORE.search(text[max(0, start - 20):start]) and normalise(mention) is None:
        return "test"
    # an all-capitals word next to a known name field is a person ("DELGADO"), not a drug,
    # unless RxNorm knows it ("SERTRALINE")
    if mention.isupper() and normalise(mention) is None and len(mention) > 4:
        return None
    if mention[:1].isupper() and normalise(mention) is None and re.search(
        r"\b(?i:mrs?|ms|dr|mx|miss)\.?\s+(?:[A-Z][a-z]+\s+)?$", text[max(0, start - 24):start]
    ):
        return None
    return "medication"


# Vaccines are usually written by their common names, which RxNorm does not use. CVX codes
# (CDC, public domain), checked against the CDC CVX table on 2026-12-07; "unspecified
# formulation" codes where the text does not say which product.
_VACCINES: tuple[tuple[str, str, str], ...] = (
    # product names and abbreviations that only ever mean the vaccine
    (r"tdap", "tetanus, diphtheria and pertussis vaccine (Tdap)", "115"),
    (r"dtap", "diphtheria, tetanus and pertussis vaccine (DTaP)", "20"),
    (r"mmrv?", "measles, mumps and rubella vaccine (MMR)", "03"),
    (r"gardasil(?: 9)?", "HPV vaccine", "137"),
    (r"shingrix", "zoster vaccine, recombinant (Shingrix)", "187"),
    (r"prevnar(?: ?\d{2})?|pcv\d{2}|ppsv23|pneumovax", "pneumococcal vaccine", "109"),
    (r"arexvy|abrysvo", "RSV vaccine", "314"),
    (r"ipv", "polio vaccine, inactivated (IPV)", "10"),
    # disease names count only with a vaccine word: "HPV positive", "had varicella at 5"
    # and "pneumococcal pneumonia" are conditions, not vaccines
    (r"td (?:vaccine|booster|shot)|tetanus (?:vaccine|booster|shot|jab)", "tetanus and diphtheria vaccine (Td)", "139"),
    (r"(?:flu|influenza) (?:vaccine|shot|jab)", "influenza vaccine", "88"),
    (r"covid(?:-19)? (?:vaccine|booster|shot|jab)", "COVID-19 vaccine", "213"),
    (r"hpv (?:vaccine|shot|jab)", "HPV vaccine", "137"),
    (r"hep(?:atitis)? ?b (?:vaccine|shot|jab)", "hepatitis B vaccine", "45"),
    (r"hep(?:atitis)? ?a (?:vaccine|shot|jab)", "hepatitis A vaccine", "85"),
    (r"(?:varicella|chickenpox) (?:vaccine|shot|jab)", "varicella vaccine", "21"),
    (r"(?:shingles|zoster) (?:vaccine|shot|jab)", "zoster vaccine", "188"),
    (r"pneumococcal (?:vaccine|shot|jab)|pneumonia (?:vaccine|shot|jab)", "pneumococcal vaccine", "109"),
    (r"rsv (?:vaccine|shot|jab)", "RSV vaccine", "314"),
    (r"polio (?:vaccine|drops)", "polio vaccine", "89"),
    (r"rotavirus (?:vaccine|drops)", "rotavirus vaccine", "122"),
    (r"meningococcal (?:vaccine|shot|jab)|menacwy|menb|bexsero|trumenba", "meningococcal vaccine", "167"),
    (r"bcg (?:vaccine|shot|jab)", "BCG vaccine", "19"),
)
_VACCINE_RX = re.compile(r"\b(?:" + "|".join(f"(?:{p})" for p, _, _ in _VACCINES) + r")\b", re.I)


def vaccine(mention: str) -> tuple[str, str] | None:
    """(name, CVX code) when ``mention`` is a vaccine MEDIKA knows."""
    for pattern, name, cvx in _VACCINES:
        if re.fullmatch(pattern, mention.strip(), re.I):
            return name, cvx
    return None


@lru_cache(maxsize=1)
def _english_words() -> frozenset[str]:
    """Ordinary English words (macOS ships /usr/share/dict/words). Brand names that are also
    words ("Today", "Bonine", "Focus") are never matched from the table alone."""
    p = Path("/usr/share/dict/words")
    try:
        return frozenset(w.strip().lower() for w in p.read_text(encoding="utf-8", errors="ignore").splitlines())
    except OSError:
        return frozenset()


def find_known(text: str) -> list[tuple[int, int, str]]:
    """Medicine and vaccine names found by lookup alone: (start, end, kind). Only names of 5+
    letters that RxNorm lists as an ingredient or brand and that are not English words, so
    OCR capitals ("SERTRALINE 50MG") and brands the tagger misses are still found."""
    out: list[tuple[int, int, str]] = []
    for m in _VACCINE_RX.finditer(text):
        out.append((m.start(), m.end(), "vaccine"))
    t = _table()
    words = _english_words()
    if not t or not words:
        return out
    for m in re.finditer(r"[A-Za-z][A-Za-z-]{4,}", text):
        w = m.group(0).lower()
        if w in t and w not in words:
            out.append((m.start(), m.end(), "medication"))
    return out
