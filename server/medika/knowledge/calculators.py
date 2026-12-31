"""Deterministic health calculators. Owner: brain.

Every number an answer depends on is computed here, never by the model (design §5.4).
Each function is pure, documented with its source (full citations in docs/sources.md,
section "Calculators"), and unit-tested in tests/brain/test_calculators.py.

``CALCULATORS`` is the registry the model's ``calculate`` tool may call by name; nothing
else is reachable from a model (no arbitrary code). Weight-based medicine dose tables are
out of scope on purpose (design §5 safety rule 6).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from medika.knowledge import growth

Sex = Literal["female", "male"]


# ---------------------------------------------------------------- dates and age


def parse_date(value: str | date | datetime | None) -> date | None:
    """``YYYY-MM-DD`` or ISO datetime (``...Z``) → date; None when missing or unreadable."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class Age:
    years: int
    months: int  # total whole months
    days: int  # total days

    def words(self) -> str:
        """Plain words: "6 weeks", "10 months", "2 years", "45"."""
        if self.days < 0:
            return "not born yet"
        if self.days < 91:  # babies: weeks for the first three months
            weeks = self.days // 7
            return f"{self.days} days" if weeks < 1 else f"{weeks} week{'s' * (weeks != 1)}"
        if self.months < 24:
            return f"{self.months} month{'s' * (self.months != 1)}"
        return f"{self.years} years"


def age(birth_date: str | date | None, on: str | date | None = None) -> Age | None:
    """Exact age in whole years, whole months and days on ``on`` (default today)."""
    born = parse_date(birth_date)
    if born is None:
        return None
    today = parse_date(on) or date.today()
    days = (today - born).days
    months = (today.year - born.year) * 12 + (today.month - born.month)
    if today.day < born.day:
        months -= 1
    return Age(years=months // 12 if months >= 0 else 0, months=max(months, 0), days=days)


# ---------------------------------------------------------------- body size


@dataclass(frozen=True)
class BMIResult:
    bmi: float  # one decimal
    category: str  # adult category, or the CDC child category
    percentile: float | None = None  # children and teens (2–20 years) only
    note: str | None = None


def bmi(weight_kg: float, height_cm: float, *, age_months: float | None = None,
        sex: str | None = None) -> BMIResult:
    """Body mass index (kg/m²). Adults: WHO/CDC categories. Ages 2–20: CDC BMI-for-age
    percentile (CDC 2000 growth charts, LMS method) and its category. Under 2: BMI is not
    used (CDC: WHO weight-for-length instead)."""
    if weight_kg <= 0 or height_cm <= 0:
        raise ValueError("weight and height must be positive")
    value = weight_kg / (height_cm / 100) ** 2
    shown = round(value, 1)
    if age_months is not None and age_months < 24:
        return BMIResult(shown, "not used under 2 years",
                         note="For babies, doctors use weight-for-length charts instead.")
    if age_months is not None and age_months < 240:
        pct = growth.bmi_percentile(value, age_months, sex or "") if sex in ("female", "male") else None
        if pct is None:
            return BMIResult(shown, "needs sex to compare with children of the same age")
        return BMIResult(shown, growth.bmi_category_child(pct), percentile=round(pct, 1),
                         note="For children and teens, BMI is compared with others of the same age and sex.")
    if value < 18.5:
        cat = "underweight"
    elif value < 25:
        cat = "healthy weight"
    elif value < 30:
        cat = "overweight"
    else:
        cat = "obesity"
    return BMIResult(shown, cat)


# ---------------------------------------------------------------- kidneys


def egfr_ckd_epi_2021(creatinine_mg_dl: float, age_years: float, sex: str) -> int:
    """eGFR (mL/min/1.73 m²), 2021 CKD-EPI creatinine equation, race-free.

    142 × min(Scr/κ,1)^α × max(Scr/κ,1)^−1.200 × 0.9938^age × 1.012 [female];
    κ = 0.7 (F) / 0.9 (M), α = −0.241 (F) / −0.302 (M). Adults (18+) only.
    Inker et al., NEJM 2021;385:1737–49 (docs/sources.md: ckd-epi-2021).
    """
    if age_years < 18:
        raise ValueError("this equation is for adults; children use a different one")
    if creatinine_mg_dl <= 0:
        raise ValueError("creatinine must be positive")
    female = sex == "female"
    if not female and sex != "male":
        raise ValueError("sex is needed (female or male)")
    kappa, alpha = (0.7, -0.241) if female else (0.9, -0.302)
    ratio = creatinine_mg_dl / kappa
    value = (142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.200
             * 0.9938 ** age_years * (1.012 if female else 1.0))
    return round(value)


def egfr_stage(egfr: float) -> str:
    """KDIGO G category in plain words."""
    if egfr >= 90:
        return "G1: normal or high"
    if egfr >= 60:
        return "G2: mildly decreased"
    if egfr >= 45:
        return "G3a: mildly to moderately decreased"
    if egfr >= 30:
        return "G3b: moderately to severely decreased"
    if egfr >= 15:
        return "G4: severely decreased"
    return "G5: kidney failure range"


# ---------------------------------------------------------------- lipids


@dataclass(frozen=True)
class LDLResult:
    ldl: float | None  # mg/dL, rounded to whole
    method: str
    note: str | None = None


def ldl_friedewald(total: float, hdl: float, triglycerides: float) -> LDLResult:
    """LDL = TC − HDL − TG/5 (mg/dL). Not valid when TG ≥ 400 mg/dL.
    Friedewald et al., Clin Chem 1972;18:499."""
    if triglycerides >= 400:
        return LDLResult(None, "Friedewald", "Not valid when triglycerides are 400 or more.")
    return LDLResult(round(total - hdl - triglycerides / 5), "Friedewald")


def ldl_sampson(total: float, hdl: float, triglycerides: float) -> LDLResult:
    """NIH (Sampson) equation, used only below TG 800 mg/dL (the stricter CDC reading):
    LDL = TC/0.948 − HDL/0.971 − (TG/8.56 + TG×nonHDL/2140 − TG²/16100) − 9.44.
    Sampson et al., JAMA Cardiol 2020;5:540–548. Labcorp prints it as "LDL Chol Calc (NIH)".
    """
    if triglycerides >= 800:  # CDC/NHANES reading: valid only below 800 mg/dL
        return LDLResult(None, "NIH (Sampson)", "Not valid when triglycerides are 800 or more.")
    non_hdl = total - hdl
    value = (total / 0.948 - hdl / 0.971
             - (triglycerides / 8.56 + triglycerides * non_hdl / 2140
                - triglycerides ** 2 / 16100) - 9.44)
    return LDLResult(round(value), "NIH (Sampson)")


def ldl_estimate(total: float, hdl: float, triglycerides: float) -> LDLResult:
    """The estimate MEDIKA uses when no measured LDL exists: the NIH equation (more accurate
    than Friedewald at high triglycerides and low LDL, D-brain)."""
    return ldl_sampson(total, hdl, triglycerides)


def non_hdl(total: float, hdl: float) -> float:
    """Non-HDL cholesterol = total − HDL (mg/dL)."""
    return round(total - hdl)


# ---------------------------------------------------------------- blood pressure and chemistry


def mean_arterial_pressure(systolic: float, diastolic: float) -> int:
    """MAP ≈ diastolic + (systolic − diastolic) / 3 (mmHg)."""
    return round(diastolic + (systolic - diastolic) / 3)


def bp_category(systolic: float, diastolic: float, *, age_years: float | None = None) -> str:
    """Adult blood-pressure category (2017 ACC/AHA; kept in the 2025 AHA/ACC guideline).

    Children (under 13) are judged against percentiles for age, sex and height, so this
    returns a note instead of a category.
    """
    if age_years is not None and age_years < 13:
        return "for children, compared with others of the same age, sex and height"
    if systolic > 180 or diastolic > 120:
        return "severely high (seek care the same day; now if there are symptoms)"
    if systolic >= 140 or diastolic >= 90:
        return "stage 2 high blood pressure"
    if systolic >= 130 or diastolic >= 80:
        return "stage 1 high blood pressure"
    if systolic >= 120:
        return "elevated"
    return "normal"


def corrected_calcium(calcium_mg_dl: float, albumin_g_dl: float) -> float:
    """Calcium corrected for low albumin: Ca + 0.8 × (4.0 − albumin) (mg/dL, g/dL)."""
    return round(calcium_mg_dl + 0.8 * (4.0 - albumin_g_dl), 1)


def anion_gap(sodium: float, chloride: float, bicarbonate: float) -> float:
    """Anion gap = Na − (Cl + HCO₃) (mmol/L)."""
    return round(sodium - (chloride + bicarbonate), 1)


# ---------------------------------------------------------------- fever


@dataclass(frozen=True)
class FeverResult:
    celsius: float
    fahrenheit: float
    fever: bool
    level: Literal["none", "self_care", "call_today", "seek_now"]
    advice: str


def to_celsius(value: float, unit: str | None = None) -> float:
    """Accepts °C or °F; guesses °F for values above 50 when no unit is given."""
    u = (unit or "").strip().lower().replace("°", "")
    if u in ("f", "degf", "fahrenheit") or (not u and value > 50):
        return (value - 32) * 5 / 9
    return value


def fever_check(value: float, unit: str | None = None, *, age_months: float | None = None,
                days: float | None = None) -> FeverResult:
    """Fever thresholds by age, from the verified sources (docs/sources.md "fever-aap").

    Fever is 38.0 °C / 100.4 °F or higher (rectal for babies).
    - Under 3 months: any fever needs a doctor now (AAP "When to Call the Pediatrician").
    - 3 to 6 months: 38.3 °C / 101 °F or higher, call the doctor (AAP "Fever and Your Baby").
    - Older than 6 months (babies and toddlers under 2 here): 39.4 °C / 103 °F or higher,
      call the doctor (same page).
    - Any child: above 40 °C / 104 °F (AAP: "repeatedly"; one reading is enough here, to be
      safe); more than 24 hours under 2 years; more than 3 days (72 h) from 2 years.
    - Adults (MedlinePlus "Fever"): 40.6 °C / 105 °F or higher, get care now; at or above
      39.4 °C / 103 °F, or longer than 48 to 72 hours (48 h used), call the doctor.
    """
    c = to_celsius(value, unit)
    f = c * 9 / 5 + 32
    rc, rf = round(c, 1), round(f, 1)
    if c < 38.0:
        return FeverResult(rc, rf, False, "none", "This is not a fever.")
    if age_months is not None and age_months < 3:
        return FeverResult(rc, rf, True, "seek_now",
                           "Any fever in a baby under 3 months needs a doctor right away.")
    hours = days * 24 if days is not None else None
    child = age_months is not None and age_months < 18 * 12
    if child:
        if age_months < 6 and c >= 38.3:
            return FeverResult(rc, rf, True, "call_today",
                               "For a baby 3 to 6 months old, a temperature of 38.3 °C (101 °F) or more needs a call to the doctor today.")
        if c > 40.0 or (c >= 39.4 and age_months < 24):
            return FeverResult(rc, rf, True, "call_today",
                               "A temperature this high in a young child needs a call to the doctor today.")
        if hours is not None and ((age_months < 24 and hours > 24) or hours > 72):
            return FeverResult(rc, rf, True, "call_today",
                               "A fever lasting this long in a child needs a call to the doctor today.")
        return FeverResult(rc, rf, True, "self_care",
                           "A fever at this level is usually the body fighting an infection. How the child is acting matters more than the number.")
    if c >= 40.6:
        return FeverResult(rc, rf, True, "seek_now",
                           "A temperature of 40.6 °C (105 °F) or more needs care now, unless it comes down quickly with treatment and they feel comfortable.")
    if c >= 39.4 or (hours is not None and hours > 48):
        return FeverResult(rc, rf, True, "call_today",
                           "A fever that stays at or above 39.4 °C (103 °F), or lasts longer than 2 to 3 days, is worth a call to the doctor today.")
    return FeverResult(rc, rf, True, "self_care",
                       "A mild fever is usually the body fighting an infection.")


# ---------------------------------------------------------------- trends


@dataclass(frozen=True)
class TrendResult:
    n: int
    first: float
    last: float
    change: float  # last − first
    percent_change: float | None  # vs first, one decimal; None when first is 0
    slope_per_year: float | None  # least-squares slope; None with < 2 dates
    span_days: int
    time_in_range: float | None = None  # fraction of points within [low, high], 0..1


def trend(points: Sequence[tuple[str | date, float]], *, low: float | None = None,
          high: float | None = None) -> TrendResult:
    """Change, percent change, least-squares slope per year and time in range.
    ``points`` are (date, value) in any order; values with no date are ignored."""
    pts = sorted(
        ((d, float(v)) for d0, v in points if v is not None and (d := parse_date(d0)) is not None),
        key=lambda p: p[0],
    )
    if not pts:
        raise ValueError("no dated values")
    first, last = pts[0][1], pts[-1][1]
    span = (pts[-1][0] - pts[0][0]).days
    slope = None
    if len(pts) >= 2 and span > 0:
        xs = [(d - pts[0][0]).days / 365.25 for d, _ in pts]
        ys = [v for _, v in pts]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else None
    tir = None
    if low is not None or high is not None:
        inside = sum(1 for _, v in pts
                     if (low is None or v >= low) and (high is None or v <= high))
        tir = inside / len(pts)
    pct = None if first == 0 else round(100 * (last - first) / abs(first), 1)
    return TrendResult(
        n=len(pts), first=first, last=last, change=round(last - first, 4),
        percent_change=pct, slope_per_year=None if slope is None else round(slope, 3),
        span_days=span, time_in_range=tir,
    )


# ---------------------------------------------------------------- registry for the model tool


@dataclass(frozen=True)
class Calculator:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema
    run: Callable[..., dict[str, Any]]


def _num(**props: str) -> dict[str, Any]:
    return {k: {"type": "number", "description": v} for k, v in props.items()}


def _egfr_dict(creatinine_mg_dl: float, age_years: float, sex: str) -> dict[str, Any]:
    v = egfr_ckd_epi_2021(creatinine_mg_dl, age_years, sex)
    return {"egfr": v, "unit": "mL/min/1.73m2", "stage": egfr_stage(v)}


def _as_dict(obj: Any) -> dict[str, Any]:
    return dict(obj.__dict__) if hasattr(obj, "__dict__") else {"value": obj}


CALCULATORS: dict[str, Calculator] = {
    c.name: c
    for c in (
        Calculator(
            "bmi", "Body mass index from weight and height (uses the person's age and sex).",
            {"type": "object", "properties": _num(weight_kg="kilograms", height_cm="centimetres"),
             "required": ["weight_kg", "height_cm"]},
            lambda weight_kg, height_cm, age_months=None, sex=None: _as_dict(
                bmi(weight_kg, height_cm, age_months=age_months, sex=sex)),
        ),
        Calculator(
            "egfr", "Kidney filtering estimate (eGFR, 2021 CKD-EPI) from blood creatinine.",
            {"type": "object", "properties": _num(creatinine_mg_dl="creatinine in mg/dL"),
             "required": ["creatinine_mg_dl"]},
            lambda creatinine_mg_dl, age_years, sex: _egfr_dict(creatinine_mg_dl, age_years, sex),
        ),
        Calculator(
            "ldl", "Estimated LDL cholesterol from total, HDL and triglycerides (mg/dL).",
            {"type": "object", "properties": _num(total="total cholesterol mg/dL",
                                                  hdl="HDL mg/dL", triglycerides="mg/dL"),
             "required": ["total", "hdl", "triglycerides"]},
            lambda total, hdl, triglycerides: _as_dict(ldl_estimate(total, hdl, triglycerides)),
        ),
        Calculator(
            "non_hdl", "Non-HDL cholesterol (total minus HDL), mg/dL.",
            {"type": "object", "properties": _num(total="mg/dL", hdl="mg/dL"),
             "required": ["total", "hdl"]},
            lambda total, hdl: {"non_hdl": non_hdl(total, hdl), "unit": "mg/dL"},
        ),
        Calculator(
            "map", "Mean arterial pressure from a blood pressure reading.",
            {"type": "object", "properties": _num(systolic="mmHg", diastolic="mmHg"),
             "required": ["systolic", "diastolic"]},
            lambda systolic, diastolic: {"map": mean_arterial_pressure(systolic, diastolic),
                                         "unit": "mmHg"},
        ),
        Calculator(
            "bp_category", "Blood pressure category for a reading.",
            {"type": "object", "properties": _num(systolic="mmHg", diastolic="mmHg"),
             "required": ["systolic", "diastolic"]},
            lambda systolic, diastolic, age_years=None: {
                "category": bp_category(systolic, diastolic, age_years=age_years)},
        ),
        Calculator(
            "corrected_calcium", "Calcium corrected for albumin.",
            {"type": "object", "properties": _num(calcium_mg_dl="mg/dL", albumin_g_dl="g/dL"),
             "required": ["calcium_mg_dl", "albumin_g_dl"]},
            lambda calcium_mg_dl, albumin_g_dl: {
                "corrected_calcium": corrected_calcium(calcium_mg_dl, albumin_g_dl),
                "unit": "mg/dL"},
        ),
        Calculator(
            "anion_gap", "Anion gap from sodium, chloride and bicarbonate (mmol/L).",
            {"type": "object", "properties": _num(sodium="mmol/L", chloride="mmol/L",
                                                  bicarbonate="mmol/L"),
             "required": ["sodium", "chloride", "bicarbonate"]},
            lambda sodium, chloride, bicarbonate: {
                "anion_gap": anion_gap(sodium, chloride, bicarbonate), "unit": "mmol/L"},
        ),
        Calculator(
            "fever", "Is this temperature a fever, and how soon does it need a doctor, "
            "for this person's age.",
            {"type": "object", "properties": {
                "temperature": {"type": "number"},
                "unit": {"type": "string", "enum": ["C", "F"]},
                "days": {"type": "number", "description": "how many days the fever has lasted"}},
             "required": ["temperature"]},
            lambda temperature, unit=None, days=None, age_months=None: _as_dict(
                fever_check(temperature, unit, age_months=age_months, days=days)),
        ),
    )
}

# Arguments the server fills from the member's profile (never taken from the model).
PROFILE_ARGS = ("age_years", "age_months", "sex")


def run_calculator(name: str, args: dict[str, Any], *, age_years: float | None = None,
                   age_months: float | None = None, sex: str | None = None) -> dict[str, Any]:
    """Run a named calculator with model-supplied ``args`` and profile facts from the server.

    Unknown names, missing or non-numeric arguments come back as ``{"error": "..."}``,
    never as an exception, so the model can be told plainly.
    """
    calc = CALCULATORS.get(name)
    if calc is None:
        return {"error": f"Unknown calculator. Available: {', '.join(sorted(CALCULATORS))}."}
    props = calc.parameters.get("properties", {})
    clean: dict[str, Any] = {}
    for key, spec in props.items():
        if key not in args or args[key] is None:
            continue
        val = args[key]
        try:
            if spec.get("type") == "number":
                val = float(val)
            elif spec.get("type") == "boolean":
                val = val if isinstance(val, bool) else str(val).strip().lower() in ("true", "yes", "1")
            else:
                val = str(val)
        except (TypeError, ValueError):
            return {"error": f"{key} must be a number."}
        clean[key] = val
    missing = [k for k in calc.parameters.get("required", []) if k not in clean]
    if missing:
        return {"error": f"Missing: {', '.join(missing)}."}
    import inspect

    sig = inspect.signature(calc.run)
    profile = {"age_years": age_years, "age_months": age_months, "sex": sex}
    for key in PROFILE_ARGS:
        if key in sig.parameters:
            needed = sig.parameters[key].default is inspect.Parameter.empty
            if profile[key] is None and needed:
                return {"error": f"This needs the person's {key.split('_')[0]}, which is not in their profile."}
            clean[key] = profile[key]
    try:
        return calc.run(**clean)
    except (ValueError, ZeroDivisionError) as exc:
        return {"error": str(exc)}
