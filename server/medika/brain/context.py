"""The facts brief the model answers from (design §5.4: numbers come from code).

``build_context`` assembles, for one member or the whole family, a compact factual brief:
age and sex, conditions, current medicines, allergies, results with code-computed flags,
ranges and trends, vitals, documents that match the question, and the next visit. Every
item carries a short alias (``R1``, ``R2``…) that maps to its real ``record_id``; the model
cites aliases (a small model garbles 26-character ids) and the stream filter turns them
back into ``[[record:<id>]]``. Locked members are left out (L5).

The brief is token-budgeted (about 4 characters per token) and ordered by relevance to the
question: results the question names first, then anything out of range, then recent ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from medika.contracts import LabEvidence, LabPoint, LabSeries, Member, Record, SourceRef, Vault
from medika.errors import MEDIKAError
from medika.knowledge import calculators as calc
from medika.knowledge import labs

CHARS_PER_TOKEN = 4


def approx_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


# ---------------------------------------------------------------- aliases


@dataclass
class Aliases:
    """Short citation handles for records (R1…) and references (M1…), shared by the context,
    the tools and the stream filter for one answer."""

    records: dict[str, SourceRef] = field(default_factory=dict)  # "R1" -> SourceRef
    refs: dict[str, SourceRef] = field(default_factory=dict)  # "M1" -> SourceRef
    terms: dict[str, set[str]] = field(default_factory=dict)  # alias -> words that name its fact
    status: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)  # alias -> (status, ended_at)
    owner: dict[str, str] = field(default_factory=dict)  # alias -> member_id of the record
    readings: dict[str, LabEvidence] = field(default_factory=dict)
    _by_record: dict[str, str] = field(default_factory=dict)
    _by_ref: dict[str, str] = field(default_factory=dict)

    def record(self, rec: Record, label: str | None = None) -> str:
        if rec.id in self._by_record:
            return self._by_record[rec.id]
        alias = f"R{len(self.records) + 1}"
        self._by_record[rec.id] = alias
        self.records[alias] = SourceRef(
            record_id=rec.id, label=label or rec.title, kind=rec.kind,
            date=(rec.occurred_at or "")[:10] or None,
        )
        self.terms[alias] = record_terms(rec)
        self.status[alias] = (rec.status, (rec.ended_at or "")[:10] or None)
        if rec.member_id:
            self.owner[alias] = rec.member_id
        return alias

    def reference(self, ref_id: str, title: str) -> str:
        if ref_id in self._by_ref:
            return self._by_ref[ref_id]
        alias = f"M{len(self.refs) + 1}"
        self._by_ref[ref_id] = alias
        self.terms[alias] = _word_set(title)
        self.refs[alias] = SourceRef(reference_id=ref_id, label=title, kind="reference")
        return alias

    def resolve(self, alias: str) -> SourceRef | None:
        alias = alias.strip().upper()
        return self.records.get(alias) or self.refs.get(alias)


# ---------------------------------------------------------------- citation terms

_GENERIC = {
    "test", "tests", "level", "levels", "result", "results", "blood", "total", "serum", "plasma",
    "daily", "tablet", "tablets", "capsule", "once", "twice", "with", "from", "for", "the", "and",
    "mouth", "day", "days", "every", "needed", "this", "that", "your", "high", "low", "since",
    "chronic", "stage", "mild", "severe", "acute", "disease", "disorder", "essential", "type",
    "right", "left", "followed", "clinic", "between", "months", "month", "year", "years",
    "reaction", "check", "visit", "lab", "panel", "count", "ratio", "plan", "diet", "exercise",
}
# Everyday words that name the same fact as a record's medical title.
_EXPANSIONS = {
    "hypertension": {"pressure", "hypertension"},
    "hyperlipidemia": {"cholesterol", "ldl", "lipid", "lipids", "statin"},
    "kidney": {"kidney", "kidneys", "egfr", "creatinine", "filtering", "renal", "ckd"},
    "anemia": {"anemia", "anaemia", "hemoglobin", "haemoglobin", "iron", "ferritin"},
    "prediabetes": {"sugar", "glucose", "a1c", "hba1c", "prediabetes", "diabetes"},
    "diabetes": {"sugar", "glucose", "a1c", "hba1c", "diabetes", "insulin"},
    "asthma": {"asthma", "inhaler", "wheeze", "wheezing", "breathing", "albuterol"},
    "thyroid": {"thyroid", "tsh", "levothyroxine"},
    "osteoarthritis": {"arthritis", "knee", "joint", "joints", "osteoarthritis"},
    "peanut": {"peanut", "peanuts", "nut", "nuts", "allergy", "epipen"},
    "vitamin": {"vitamin"},
    "statin": {"statin", "cholesterol", "ldl"},
}


def _word_set(text: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9]+", (text or "").lower())
            if len(w) > 2 and w not in _GENERIC}


def record_terms(rec: Record) -> set[str]:
    """Words a sentence would use when it states this record's fact (for checking that a
    citation belongs to the sentence it is attached to)."""
    words = _word_set(rec.title)
    if rec.kind in ("medication", "condition", "allergy") and rec.summary:
        words |= _word_set(" ".join(rec.summary.split()[:14]))
    d = labs.canonical(rec.title, rec.code, rec.unit) if rec.kind in ("lab", "vital") else None
    if d is not None:
        words |= _word_set(d.name) | {d.key.replace("_", "")} | {
            w for syn in d.synonyms for w in _word_set(syn)}
        name = labs.display_name(d.key)
        words |= _word_set(name)
    for w in list(words):
        for stem, more in _EXPANSIONS.items():
            if w.startswith(stem[:6]) or stem.startswith(w[:6]) and len(w) >= 6:
                words |= more
    if rec.title.lower().split()[0].endswith("statin"):
        words |= _EXPANSIONS["statin"]
    if rec.title.lower().startswith("blood pressure"):
        words |= {"pressure", "systolic", "diastolic", "hypertension"}
    return words


def mentions(sentence: str, terms: set[str]) -> bool:
    """True when the sentence uses one of the fact's words (prefix match for longer words)."""
    toks = re.findall(r"[a-z][a-z0-9]+", sentence.lower())
    for t in toks:
        for w in terms:
            if t == w or (len(t) >= 5 and len(w) >= 5 and t[:5] == w[:5]):
                return True
    return False


# ---------------------------------------------------------------- the brief


@dataclass
class Context:
    member: Member | None  # None = whole family
    members: list[Member]  # everyone in scope (unlocked)
    text: str  # the facts brief, with aliases
    aliases: Aliases
    sources: list[SourceRef]  # what the brief was built from, for the `context` event
    numbers: set[str]  # every number that appears in the brief (for the number check)
    facts: list[LabFact] = field(default_factory=list)  # results with flags, for checks
    selected_facts: list[LabFact] = field(default_factory=list)  # exact readings shared from Health
    locked_left_out: int = 0
    age_months: int | None = None
    sex: str | None = None
    background: list[str] = field(default_factory=list)  # trusted, general reading guides

    def readings_only(self) -> Context:
        """A new citation space for an exact lab selection.

        No old aliases, treatment history or numbers from other dates
        are available to the answer, tool filter or independent check.
        """
        return Context(member=self.member, members=self.members, text="", aliases=Aliases(),
                       sources=[], numbers=set(), age_months=self.age_months, sex=self.sex)

    @property
    def age_years(self) -> int | None:
        return None if self.age_months is None else self.age_months // 12


@dataclass
class LabFact:
    alias: str
    record_id: str
    member_name: str
    key: str
    name: str
    value: float | None
    unit: str
    date: str
    flag: str | None
    range_text: str | None
    trend_text: str | None
    line: str
    value2: float | None = None  # diastolic, for blood pressure
    points: list[tuple[str, float]] = field(default_factory=list)  # oldest first
    direction: str | None = None  # latest vs the one before, in words
    note: str | None = None  # a gentle note shown instead of a flag ("common in active people")

    text: str | None = None
    previous_alias: str | None = None
    pressure_points: list[tuple[str, float, float]] = field(default_factory=list)
    comparison_note: str | None = None

    @property
    def shown_value(self) -> str:
        if self.value is None:
            return self.text or ""
        if self.value2 is not None:
            return f"{_fmt(self.value)}/{_fmt(self.value2)} {labs.display_unit(self.unit)}".strip()
        return with_unit(self.value, self.unit)


_NUM = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?")


def numbers_in(text: str) -> set[str]:
    """Numbers as normalised strings ("131", "5.7", "0.9") for the number check."""
    out: set[str] = set()
    for m in _NUM.finditer(text):
        n = norm_number(m.group(0))
        out.add(n)
        out.add(n.lstrip("-"))  # "-32 mg/dL" is also written "a 32 mg/dL decrease"
    return out


def norm_number(raw: str) -> str:
    raw = raw.replace(",", "")
    try:
        v = float(raw)
    except ValueError:
        return raw
    return str(int(v)) if v == int(v) else f"{v:g}"


def _fmt(v: float | None) -> str:
    if v is None:
        return "?"
    if v == int(v):
        return str(int(v))
    # No display rounding of a printed result and no scientific notation for tiny values.
    return format(Decimal(str(v)), "f")


def difference(new: float, old: float) -> float:
    """Subtract displayed decimals without re-rounding small changes to zero."""
    return float(Decimal(str(new)) - Decimal(str(old)))


def change_amount(delta: float, unit: str) -> str:
    if unit == "%":
        return f"{_fmt(abs(delta))} percentage point" + ("" if abs(delta) == 1 else "s")
    return with_unit(abs(delta), unit)


def _age_text(member: Member, today: date | None = None) -> tuple[str, int | None]:
    a = calc.age(member.birth_date, today)
    if a is None:
        return "age unknown", None
    return (f"{a.words()} old" if a.months < 24 else f"{a.years} years old"), a.months


def _sex_text(member: Member) -> str:
    return member.sex if member.sex and member.sex != "unknown" else "sex not recorded"


FLAG_WORDS = {
    "high": "above the usual range",
    "low": "below the usual range",
    "critical_high": "far above the usual range, which needs prompt medical attention",
    "critical_low": "far below the usual range, which needs prompt medical attention",
    "normal": "within the usual range",
    "abnormal": "marked as unusual by the lab",
}

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]


def long_date(iso: str | None) -> str:
    """"2026-11-20" → "November 20, 2026" (how people write dates)."""
    d = calc.parse_date(iso)
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}" if d else (iso or "")


def month_year(iso: str | None) -> str:
    d = calc.parse_date(iso)
    return f"{_MONTHS[d.month - 1]} {d.year}" if d else (iso or "")


def with_unit(value: float, unit: str) -> str:
    """"5.7%" (no space before %), "131 mg/dL", "126/84 mmHg"."""
    u = labs.display_unit(unit) if unit else ""
    if not u:
        return _fmt(value)
    return f"{_fmt(value)}{u}" if u == "%" else f"{_fmt(value)} {u}"


_BODY_LENGTH = {"height", "waist", "head_circumference"}


def _convert_body(value: float | None, unit: str, key: str, units: str) -> tuple[float | None, str]:
    """Body measurements and temperature in the family's chosen units (Settings.units), in
    code. Lab units stay as the lab reported them."""
    if value is None:
        return value, unit
    u = labs.normalise_unit(unit) if unit else ""
    if key == "weight":
        if units == "us" and u == "kg":
            return round(value / 0.45359237, 1), "lb"
        if units == "metric" and u == "lb":
            return round(value * 0.45359237, 1), "kg"
    elif key in _BODY_LENGTH:
        if units == "us" and u == "cm":
            return round(value / 2.54, 1), "in"
        if units == "metric" and u == "in":
            return round(value * 2.54, 1), "cm"
    elif key == "temperature":
        is_c = u in ("°C", "Cel", "C", "degC") or (not u and value < 50)
        if units == "us" and is_c:
            return round(value * 9 / 5 + 32, 1), "°F"
        if units == "metric" and not is_c:
            return round((value - 32) * 5 / 9, 1), "°C"
    return value, unit


def _in_units(series: LabSeries, key: str, units: str) -> LabSeries:
    if key not in _BODY_LENGTH | {"weight", "temperature"}:
        return series
    unit = series.unit or ""
    pts = []
    new_unit = unit
    for p in series.points:
        v, new_unit = _convert_body(p.value, unit, key, units)
        pts.append(p.model_copy(update={"value": v}))
    latest_v, _ = _convert_body(series.latest.value, unit, key, units)
    lo, _ = _convert_body(series.ref_low, unit, key, units)
    hi, _ = _convert_body(series.ref_high, unit, key, units)
    return series.model_copy(update={
        "points": pts, "unit": new_unit, "ref_low": lo, "ref_high": hi,
        "latest": series.latest.model_copy(update={"value": latest_v}),
    })


def feet_inches(cm: float) -> str:
    inches = round(cm / 2.54)
    return f"{inches // 12} ft {inches % 12} in"


def _revision_note(p: LabPoint) -> str | None:
    if p.revision == "unknown":
        return "The final status of this result is unknown. Check the original report."
    if p.revision:
        return f"The source marked this result as {p.revision}. Check for an older version before comparing."
    return None


def _comparable_tail(series: LabSeries) -> tuple[list[LabPoint], str | None]:
    """Don't draw a trend across a different lab, method, non-number or ambiguous date."""
    last = series.latest
    if revision := _revision_note(last):
        return [last], revision
    if not last.date:
        return [], "The test date is missing."
    points = [last]
    reason = None
    provider, code = last.provider, last.test_code
    for p in reversed(series.points[:-1]):
        if p.revision:
            reason = "Check the status of the earlier report before comparing results."
            break
        if p.value is None or not p.date:
            break
        if p.date == points[-1].date:
            if len(points) > 1:
                points.pop()  # exclude this day rather than choosing an arbitrary reading
            reason = "There are several readings on the same day."
            break
        if provider and p.provider and provider.strip().casefold() != p.provider.strip().casefold():
            reason = "Earlier records list a different provider. Check whether the labs are comparable."
            break
        if code and p.test_code and code != p.test_code:
            reason = "Earlier records use a different test code. Check whether the tests are comparable."
            break
        provider, code = provider or p.provider, code or p.test_code
        points.append(p)
    return list(reversed(points)), reason


def comparison_caution(s: LabSeries, points: list[LabPoint]) -> str | None:
    if any(p.revision for p in points):
        return "Check the latest version of each report before comparing these results."
    if any(not p.date for p in points):
        return "A test date is missing."
    if any(p.value is None for p in points):
        return "A result is in words or includes a limit. It cannot be plotted as an exact number."
    if not s.unit:
        return "The unit is missing."
    if len(points) < 2:
        return "Only one reading is available here."
    _, reason = _comparable_tail(s.model_copy(update={"points": points, "latest": points[-1]}))
    return reason


def reading_snapshot(s: LabSeries, p: LabPoint, *, comparable: bool, calculated: bool = False) -> LabEvidence:
    return LabEvidence(
        key=s.key, title=s.title, value=p.value, text=p.text,
        unit=(s.display_unit or s.unit) if p.value is not None else p.original_unit,
        original_unit=p.original_unit, original_value=p.original_value,
        flag=p.flag, ref_low=p.ref_low, ref_high=p.ref_high, ref_text=p.ref_text, range_source=p.range_source,
        revision=p.revision, comparable=comparable, calculated=calculated,
    )


def lab_fact(series: LabSeries, member: Member, aliases: Aliases, vault: Vault,
             age_years: float | None, units: str = "us") -> LabFact | None:
    """One result line with a code-computed flag, the range in words and the trend."""
    lab_def0 = labs.canonical(series.title, series.code, series.unit)
    if lab_def0 is not None:
        series = _in_units(series, lab_def0.key, units)
    latest = series.latest
    # Children's ranges change with age: judge the result by the age on the test date.
    at_test = calc.age(member.birth_date, latest.date) if member.birth_date else None
    if at_test is not None and at_test.days >= 0:
        age_years = at_test.days / 365.25
    lab_def = lab_def0
    key = lab_def.key if lab_def else series.key
    unit = series.unit or ""
    try:
        rec = vault.get_record(latest.record_id) if latest.record_id else None
    except MEDIKAError:
        rec = None
    if rec is None or rec.member_id != member.id or rec.held:
        return None
    name = (labs.display_name(lab_def.key) if lab_def else None) or series.title
    when = long_date(latest.date) or "date unknown"
    alias = aliases.record(rec, label=f"{name}, {when}")
    if rec.kind == "lab" and latest.value2 is None:
        aliases.readings[alias] = reading_snapshot(series, latest, comparable=False)
    if latest.value is None:
        if not latest.text:
            return None
        # Keep "<5" distinct from "5". Do not append the series' converted unit.
        text = re.sub(r"[\[\]|\x60]", "", " ".join(latest.text.split()))[:160]
        if rec.unit and re.match(r"^[<>≤≥=~]?\s*[0-9]", text):
            text += " " + rec.unit.strip()
        line = f'[{alias}] {name}, {when}: reported as “{text}”. Do not turn this into an exact number.'
        if latest.flag:
            line += f" Recorded flag: {latest.flag}."
        revision = _revision_note(latest)
        if revision:
            line += " " + revision
        return LabFact(alias=alias, record_id=rec.id, member_name=member.name, key=key,
                       name=name, value=None, text=text, unit=rec.unit or "", date=latest.date,
                       flag=latest.flag, range_text=None, trend_text=None, line=line, comparison_note=revision)
    # The vault resolved this flag before rounding or changing units. Never
    # re-judge a displayed number against a different range or assumed unit.
    flag = latest.flag
    lo, hi = series.ref_low, series.ref_high
    if lo is not None and hi is not None:
        range_text = f"{_fmt(lo)} to {with_unit(hi, unit)}" if lo else f"up to {with_unit(hi, unit)}"
    elif hi is not None:
        range_text = f"up to {with_unit(hi, unit)}"
    elif lo is not None:
        range_text = f"{with_unit(lo, unit)} or more"
    else:
        range_text = None
    note = latest.note
    value2 = latest.value2 if getattr(latest, "value2", None) is not None else None
    shown = (f"{_fmt(latest.value)}/{_fmt(value2)} {labs.display_unit(unit)}".strip()
             if value2 is not None else with_unit(latest.value, unit))
    gloss = lab_def.what.rstrip(".") if lab_def and lab_def.what else ""
    head = f"[{alias}] {name}"
    sentence = (f"{head}: latest {shown} on {when}" if latest.date
                else f"{head}: {shown}, test date unknown")
    if value2 is not None and (age_years is None or age_years >= 13):
        # Blood pressure is judged on both numbers (2017 ACC/AHA): the category decides.
        category = calc.bp_category(latest.value, value2, age_years=age_years)
        flag = "normal" if category == "normal" else "high"
        range_text = "under 120/80 mmHg"
        sentence += f", {category} (the usual range is under 120/80 mmHg)"
        note = None
        parts = [sentence + "."]
    elif note:
        sentence += f", {note[:1].lower() + note[1:].rstrip('.')}"
    elif flag and range_text:
        sentence += f", {FLAG_WORDS.get(flag, flag)} of {range_text}"
    elif flag:
        sentence += f", {FLAG_WORDS.get(flag, flag)}"
    elif range_text:
        sentence += f" (usual range {range_text})"
    if value2 is None or (age_years is not None and age_years < 13):
        parts = [sentence + "."]
    trend_text = None
    direction = None
    pts, comparison_note = _comparable_tail(series)
    previous_alias = None
    if len(pts) >= 2:
        if pts[-2].record_id:
            try:
                previous = vault.get_record(pts[-2].record_id)
            except MEDIKAError:
                return None
            if previous.member_id != member.id or previous.held:
                return None
            previous_alias = aliases.record(previous, label=f"{name}, {long_date(pts[-2].date)}")
            if alias in aliases.readings and previous.kind == "lab":
                can_compare = bool(unit)
                aliases.readings[alias].comparable = can_compare
                aliases.readings[previous_alias] = reading_snapshot(series, pts[-2], comparable=can_compare)
        shown_pts = pts if len(pts) <= 5 else [pts[0], *pts[-3:]]
        if value2 is not None:
            earlier = ", ".join(f"{_fmt(p.value)}/{_fmt(p.value2)} on {long_date(p.date)}"
                                for p in shown_pts[:-1] if p.value2 is not None)
        else:
            earlier = ", ".join(f"{_fmt(p.value)} in {month_year(p.date)}" for p in shown_pts[:-1])
        if previous_alias:
            earlier += f" [{previous_alias}]"
        direction = (labs.describe_direction(key, pts[-2].value, pts[-1].value)
                     if lab_def else _plain_direction(pts[-2].value, pts[-1].value))
        prev, last = pts[-2].value, pts[-1].value
        delta = difference(last, prev)
        step = (("-" if delta < 0 else "") + change_amount(delta, unit)) + (
            f", {round(100 * (last - prev) / abs(prev), 1):+g}%" if prev else "")
        label = "Earlier readings" if value2 is not None else "Earlier results"
        subject = "latest top number" if value2 is not None else "latest"
        trend_text = f"{label}: {earlier}. Compared with the one before, the {subject} is {direction} ({step})."
        try:
            t = calc.trend([(p.date, p.value) for p in pts])
            trend_text += (f" Since the first result in {month_year(pts[0].date)} it changed by "
                           f"{with_unit(t.change, unit)}"
                           + (f" ({t.percent_change:+g}%)" if t.percent_change is not None else "") + ".")
        except ValueError:
            pass
        from medika.brain.records_section import trend_phrase, trend_shape

        shape = trend_shape([p.value for p in pts])
        phrase = trend_phrase([(p.date, p.value) for p in pts])
        if shape and phrase:
            # The phrase only: the model quoted an internal label ("mixed") back (Q8 pass 5).
            trend_text += f" Overall: {phrase} (use these words for the trend, not others)."
        parts.append(trend_text)
    if comparison_note:
        parts.append(comparison_note)
    if latest.range_source == "guide":
        parts.append("This is a general reference, not the lab's own interval.")
    if gloss:
        parts.append(f"What it measures: {gloss[:1].lower() + gloss[1:]}.")
    line = " ".join(parts)
    return LabFact(alias=alias, record_id=rec.id, member_name=member.name, key=key, name=name,
                   value=latest.value, unit=unit, date=latest.date, flag=flag,
                   range_text=range_text, trend_text=trend_text, line=line, value2=value2,
                   points=[(p.date, p.value) for p in pts], direction=direction, note=note,
                   pressure_points=[(p.date, p.value, p.value2) for p in pts if p.value2 is not None],
                   previous_alias=previous_alias, comparison_note=comparison_note)


def _plain_direction(old: float, new: float) -> str:
    if old == new or (old and abs(new - old) / abs(old) <= 0.03):
        return "about the same"
    return "higher" if new > old else "lower"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _relevance(series: LabSeries, question_words: set[str]) -> int:
    if not question_words:
        return 0
    lab_def = labs.canonical(series.title, series.code, series.unit)
    names = {series.title.lower(), series.key.lower()}
    if lab_def:
        names |= {lab_def.name.lower(), lab_def.key.lower(), *lab_def.synonyms}
    score = 0
    for n in names:
        nw = _words(n) | ({n} if len(n) >= 2 else set())
        if nw & question_words:
            score = max(score, 2 + len(nw & question_words))
    return score


def _record_line(alias: str, rec: Record, extra: str = "") -> str:
    when = (rec.occurred_at or "")[:10]
    bits = [f"[{alias}] {rec.title}"]
    detail = rec.detail or {}
    if rec.summary:
        bits.append(rec.summary.rstrip("."))
    else:
        dose = " ".join(str(detail[k]) for k in ("dose", "frequency", "route") if detail.get(k))
        if dose:
            bits.append(dose)
    if rec.value_text and rec.kind not in ("document", "note"):
        bits.append(rec.value_text)
    if when:
        bits.append(f"Recorded {long_date(when)}" if rec.kind in ("medication", "condition") else long_date(when))
    if rec.status and rec.status not in ("active",):
        bits.append(rec.status.capitalize())
    if extra:
        bits.append(extra)
    return ". ".join(b.rstrip(".") for b in bits) + "."


@dataclass
class _Budget:
    chars: int
    used: int = 0

    def take(self, line: str) -> bool:
        if self.used + len(line) + 1 > self.chars:
            return False
        self.used += len(line) + 1
        return True


def _member_section(vault: Vault, member: Member, question: str, aliases: Aliases,
                    budget: _Budget, *, detail: str = "full",
                    today: date | None = None, units: str = "us") -> tuple[list[str], list[LabFact], int | None]:
    """Lines about one member. ``detail`` "full" for the person asked about, "brief" for the
    rest of the family."""
    lines: list[str] = []
    facts: list[LabFact] = []
    age_text, months = _age_text(member, today)
    head = f"PERSON: {member.name}"
    if member.relation:
        head += f" ({member.relation})"
    head += f", {age_text}, {_sex_text(member)}."
    measures = []
    if member.height_cm:
        measures.append(f"height {feet_inches(member.height_cm)} ({_fmt(member.height_cm)} cm)"
                        if units == "us" else f"height {_fmt(member.height_cm)} cm")
    if member.weight_kg:
        measures.append(f"weight {_fmt(round(member.weight_kg / 0.45359237))} lb"
                        if units == "us" else f"weight {_fmt(member.weight_kg)} kg")
    if member.height_cm and member.weight_kg:
        try:
            b = calc.bmi(member.weight_kg, member.height_cm, age_months=months, sex=member.sex)
            measures.append(f"BMI {b.bmi} ({b.category}"
                            + (f", {b.percentile:g}th percentile for age" if b.percentile is not None else "")
                            + ")")
        except ValueError:
            pass
    if measures:
        joined = ", ".join(measures)
        head += " " + joined[:1].upper() + joined[1:] + "."
    if member.notes:
        head += f" Family notes: {member.notes}"
    budget.take(head)
    lines.append(head)
    try:
        ov = vault.overview(member.id)
    except MEDIKAError:
        return lines, facts, months

    def section(title: str, recs: list[Record], limit: int) -> None:
        if not recs:
            return
        out = []
        for r in recs[:limit]:
            line = "- " + _record_line(aliases.record(r), r)
            if not budget.take(line):
                break
            out.append(line)
        if out:
            lines.append(title)
            lines.extend(out)

    section("CONDITIONS:", ov.conditions, 12 if detail == "full" else 6)
    section("MEDICINES (listed in the chart, current use unconfirmed):", ov.medications, 15 if detail == "full" else 8)
    section("ALLERGIES:", ov.allergies, 10)
    if not ov.allergies and detail == "full":
        lines.append("ALLERGIES: none recorded.")

    qwords = _words(question)
    age_years = None if months is None else months / 12
    try:
        series = vault.lab_series(member.id)
    except MEDIKAError:
        series = []
    # Named in the question first, then out of range, then newest.
    ranked = list(series)
    ranked.sort(key=lambda s: (-_relevance(s, qwords),
                               0 if (s.latest.flag and s.latest.flag != "normal") else 1,
                               _neg_date(s.latest.date)))
    limit = 18 if detail == "full" else 6
    result_lines: list[str] = []
    for s in ranked:
        if len(result_lines) >= limit:
            break
        if detail == "brief" and not _relevance(s, qwords) and (not s.latest.flag or s.latest.flag == "normal"):
            continue
        fact = lab_fact(s, member, aliases, vault, age_years, units)
        if fact is None:
            continue
        line = "- " + fact.line
        if not budget.take(line):
            break
        facts.append(fact)
        result_lines.append(line)
    if result_lines:
        lines.append("RESULTS (flags, ranges and trends computed by MEDIKA's code; quote these "
                     "numbers exactly and do not recalculate):")
        lines.extend(result_lines)

    try:
        vitals = vault.lab_series(member.id, kinds=("vital",))
    except MEDIKAError:
        vitals = []
    vit_lines = []
    for s in sorted(vitals, key=lambda s: (-_relevance(s, qwords), _neg_date(s.latest.date)))[: 8 if detail == "full" else 3]:
        if s.latest.value is None:
            continue
        fact = lab_fact(s, member, aliases, vault, age_years, units)
        if fact is None:
            continue
        line = "- " + fact.line
        if not budget.take(line):
            break
        facts.append(fact)
        vit_lines.append(line)
    if vit_lines:
        lines.append("MEASUREMENTS:")
        lines.extend(vit_lines)

    if detail == "full":
        section("VACCINES:", ov.immunizations, 8)
        if ov.upcoming_visit:
            v = ov.upcoming_visit
            line = f"NEXT VISIT: {v.visit_date or 'date not set'}: {v.title}" + (
                f" with {v.clinician}" if v.clinician else "") + (f"; reason: {v.reason}" if v.reason else "")
            if budget.take(line):
                lines.append(line)
    return lines, facts, months


def _neg_date(d: str) -> str:
    """Sort key that puts newer ISO dates first."""
    return "".join(chr(0x10FFFF - ord(c)) for c in (d or ""))


def document_text(vault: Vault, rec: Record) -> str:
    """Raw text belongs to the document. A checked lab line is never
    permission to send its entire source (or rejected siblings) to a model.
    """
    if (not rec.file_id or rec.held or (rec.detail or {}).get("left_out")
            or rec.kind not in ("document", "note", "imaging", "encounter", "procedure")):
        return ""
    try:
        vault.check_file_access(rec.file_id)
        return vault.file_text(rec.file_id) or ""
    except MEDIKAError:
        return ""


def _documents(vault: Vault, question: str, member_ids: list[str], aliases: Aliases,
               budget: _Budget, seen: set[str]) -> list[str]:
    if not question.strip():
        return []
    lines: list[str] = []
    hits: list[Record] = []
    for mid in member_ids:
        try:
            hits.extend(vault.search_records(question, member_id=mid, limit=6))
        except MEDIKAError:
            continue
    for rec in hits[:8]:
        if rec.id in seen or rec.kind in ("lab", "vital"):
            continue
        seen.add(rec.id)
        excerpt = _excerpt(document_text(vault, rec), question, 500)
        line = "- " + _record_line(aliases.record(rec), rec, f'excerpt: "{excerpt}"' if excerpt else "")
        if not budget.take(line):
            break
        lines.append(line)
    if lines:
        lines.insert(0, "RECORDS THAT MATCH THE QUESTION:")
    return lines


def _excerpt(text: str, question: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    words = [w for w in _words(question) if len(w) > 3]
    best = 0
    for w in words:
        i = text.lower().find(w)
        if i >= 0:
            best = max(0, i - max_chars // 3)
            break
    return ("…" if best else "") + text[best: best + max_chars].strip() + "…"


def build_context(vault: Vault, member_id: str | None, question: str, *,
                  budget_tokens: int = 2500, today: date | None = None,
                  units: str | None = None) -> Context:
    """The brief for one member (``member_id``) or the whole family (None)."""
    aliases = Aliases()
    budget = _Budget(chars=budget_tokens * CHARS_PER_TOKEN)
    if units is None:
        try:
            units = vault.get_settings().units
        except Exception:
            units = "us"
    everyone = vault.list_members()
    locked = [m for m in everyone if vault.is_locked(m.id)]
    open_members = [m for m in everyone if not vault.is_locked(m.id)]
    lines: list[str] = [f"TODAY: {(today or date.today()).isoformat()}"]
    facts: list[LabFact] = []
    member: Member | None = None
    months: int | None = None
    if member_id is not None:
        member = vault.get_member(member_id)
        if vault.is_locked(member_id):
            # The API refuses this before we get here; never leak a locked profile.
            from medika.errors import MemberLocked

            raise MemberLocked(f"{member.name}'s profile is locked. Enter the passcode to open it.")
        part, f, months = _member_section(vault, member, question, aliases, budget, today=today,
                                          units=units)
        lines += part
        facts += f
        scope = [member]
    else:
        scope = open_members
        if not open_members:
            lines.append("No family members have been added yet.")
        names = ", ".join(m.name for m in open_members)
        if names:
            lines.append(f"FAMILY: {names}.")
        # The person the question names gets the full section; everyone else a brief one.
        from medika.brain.subject import resolve
        target = resolve(question, everyone)
        named = target if isinstance(target, Member) and target in open_members else None
        for m in ([named] if named else []) + [m for m in open_members if m is not named]:
            part, f, _ = _member_section(vault, m, question, aliases, budget,
                                         detail="full" if m is named else "brief", today=today,
                                         units=units)
            lines += part
            facts += f
        if named is not None:
            member_age = calc.age(named.birth_date, today)
            months = member_age.months if member_age else None
    if locked:
        lines.append(f"({len(locked)} profile{'s are' if len(locked) != 1 else ' is'} locked and "
                     "not included.)")
    seen = {s.record_id for s in aliases.records.values() if s.record_id}
    lines += _documents(vault, question, [m.id for m in scope], aliases, budget, seen)
    text = "\n".join(lines)
    sources = list(aliases.records.values())
    numbers = numbers_in(text) | _cutoff_numbers(facts)
    return Context(
        member=member, members=scope, text=text, aliases=aliases, sources=sources,
        numbers=numbers, facts=facts, locked_left_out=len(locked),
        age_months=months, sex=member.sex if member else None,
    )


def _cutoff_numbers(facts: list[LabFact]) -> set[str]:
    """Guideline cut-points for the results in the brief ("up to 99" is also "under 100"),
    so an answer that quotes a table cut-off is not flagged as a wrong number."""
    out: set[str] = set()
    for f in facts:
        d = labs.get(f.key)
        if d is None:
            continue
        for b in d.bands:
            for v in (b.low, b.high):
                if v is not None:
                    out.add(norm_number(str(v)))
                    out.add(norm_number(str(v + 1)) if float(v).is_integer() else norm_number(str(v)))
            out |= numbers_in(" ".join(x for x in (b.text, b.note) if x))
        for v in (d.critical_low, d.critical_high):
            if v is not None:
                out.add(norm_number(str(v)))
    return out
