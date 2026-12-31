"""knowledge/labs.py: the lab reference table, its lookups, conversions and flags."""

from __future__ import annotations

import re

import pytest

from medika.knowledge import labs
from medika.knowledge.labs import (
    LABS,
    canonical,
    convert,
    describe_direction,
    flag,
    get,
    normalise_unit,
    reference_range,
)

FLAGS = {"low", "high", "critical_low", "critical_high", "normal", None}


# ---------------------------------------------------------------- table integrity


def test_table_size_and_unique_keys() -> None:
    keys = [d.key for d in LABS]
    assert len(keys) == len(set(keys))
    assert len(LABS) >= 110
    assert all(re.fullmatch(r"[a-z0-9_]+", k) for k in keys)


def test_every_entry_is_complete_and_sane() -> None:
    sources = open(_sources_md(), encoding="utf-8").read()
    for d in LABS:
        assert d.what.strip() and d.what.endswith("."), d.key
        assert d.name.strip(), d.key
        assert d.kind in ("lab", "vital"), d.key
        assert d.source, d.key
        for key in (s.strip() for s in d.source.split(";")):
            assert f"| {key} |" in sources, f"{d.key}: source {key} missing from docs/sources.md"
        for b in d.bands:
            assert b.low is not None or b.high is not None, d.key
            if b.low is not None and b.high is not None:
                assert b.low < b.high, d.key
            assert b.sex in (None, "female", "male"), d.key
            if b.age_max is not None:
                assert b.age_min < b.age_max, d.key
        if d.critical_low is not None and d.critical_high is not None:
            assert d.critical_low < d.critical_high, d.key
        for b in d.bands:  # criticals sit outside the normal band where both apply
            if b.age_max is not None and b.age_max <= d.critical_min_age:
                continue
            if d.critical_low is not None and b.low is not None:
                assert d.critical_low < b.low, d.key
            if d.critical_high is not None and b.high is not None:
                assert d.critical_high > b.high, d.key
        for u, factor in d.units.items():
            assert factor > 0, (d.key, u)


def test_loinc_codes_are_unique_and_well_formed() -> None:
    seen: dict[str, str] = {}
    for d in LABS:
        for c in d.loinc:
            assert re.fullmatch(r"\d{1,6}-\d", c), (d.key, c)
            assert c not in seen, f"{c} on both {seen.get(c)} and {d.key}"
            seen[c] = d.key


def test_no_two_entries_share_an_ambiguous_synonym_without_unit_split() -> None:
    # Where two entries share a printed name, their units must tell them apart.
    for norm, defs in labs._INDEX.items():
        if len(defs) > 1:
            units = [labs._ACCEPTS[d.key] for d in defs]
            assert not set.intersection(*units), (norm, [d.key for d in defs])


def _sources_md() -> str:
    from pathlib import Path

    return str(Path(__file__).resolve().parents[3] / "docs" / "sources.md")


# ---------------------------------------------------------------- canonical()

PRINTED = [
    # (title, code, unit, expected key)
    ("LDL CHOL CALC (NIH)", None, "mg/dL", "ldl"),
    ("LDL-Cholesterol", None, "mg/dL", "ldl"),
    ("LDL Cholesterol, Direct", None, None, "ldl"),
    ("Cholesterol, Total", None, "mg/dL", "cholesterol_total"),
    ("HDL Cholesterol", None, "mg/dL", "hdl"),
    ("HDL-C", None, None, "hdl"),
    ("Non HDL Cholesterol", None, "mg/dL (calc)", None),  # unknown unit spelling: unsure
    ("Non-HDL Cholesterol", None, "mg/dL", "non_hdl"),
    ("Triglycerides", None, "mg/dL", "triglycerides"),
    ("CHOL/HDLC RATIO", None, "(calc)", None),
    ("Chol/HDLC Ratio", None, None, "chol_hdl_ratio"),
    ("VLDL Cholesterol Cal", None, "mg/dL", "vldl"),
    ("Hemoglobin A1c", None, "%", "hba1c"),
    ("HEMOGLOBIN A1c", None, "% of total Hgb", None),  # unit not recognised: unsure
    ("HbA1c", None, None, "hba1c"),
    ("A1C", None, None, "hba1c"),
    ("Estimated Average Glucose", None, "mg/dL", "eag"),
    ("Glucose", None, "mg/dL", "glucose"),
    ("GLUCOSE, FASTING", None, "mg/dL", "glucose"),
    ("Glucose, Serum", None, "mmol/L", "glucose"),
    ("BUN", None, "mg/dL", "bun"),
    ("Urea Nitrogen (BUN)", None, "mg/dL", "bun"),
    ("Creatinine", None, "mg/dL", "creatinine"),
    ("Creatinine, Serum", None, "umol/L", "creatinine"),
    ("eGFR If NonAfricn Am", None, "mL/min/1.73", "egfr"),
    ("eGFR If Africn Am", None, None, "egfr"),
    ("EGFR (CKD-EPI 2021)", None, "mL/min/1.73m2", "egfr"),
    ("BUN/Creatinine Ratio", None, None, "bun_creatinine_ratio"),
    ("Sodium", None, "mmol/L", "sodium"),
    ("Potassium", None, "mEq/L", "potassium"),
    ("Chloride", None, "mmol/L", "chloride"),
    ("Carbon Dioxide, Total", None, "mmol/L", "co2"),
    ("Calcium", None, "mg/dL", "calcium"),
    ("Calcium, Ionized", None, "mmol/L", "calcium_ionized"),
    ("Protein, Total", None, "g/dL", "total_protein"),
    ("Albumin", None, "g/dL", "albumin"),
    ("Globulin, Total", None, "g/dL", "globulin"),
    ("A/G Ratio", None, None, "ag_ratio"),
    ("Bilirubin, Total", None, "mg/dL", "bilirubin_total"),
    ("Bilirubin, Direct", None, "mg/dL", "bilirubin_direct"),
    ("Alkaline Phosphatase", None, "IU/L", "alp"),
    ("ALT (SGPT)", None, "U/L", "alt"),
    ("AST (SGOT)", None, "IU/L", "ast"),
    ("GGT", None, "U/L", "ggt"),
    ("WBC", None, "x10E3/uL", "wbc"),
    ("White Blood Cell Count", None, "Thousand/uL", "wbc"),
    ("RBC", None, "x10E6/uL", "rbc"),
    ("HGB", None, "g/dL", "hemoglobin"),
    ("Hemoglobin", None, "g/dL", "hemoglobin"),
    ("HCT", None, "%", "hematocrit"),
    ("MCV", None, "fL", "mcv"),
    ("MCH", None, "pg", "mch"),
    ("MCHC", None, "g/dL", "mchc"),
    ("RDW", None, "%", "rdw"),
    ("Platelets", None, "x10E3/uL", "platelets"),
    ("PLATELET COUNT", None, "Thousand/uL", "platelets"),
    ("Neutrophils", None, "%", "neutrophils_pct"),
    ("Neutrophils (Absolute)", None, "x10E3/uL", "neutrophils_abs"),
    ("Absolute Neutrophils", None, "cells/uL", "neutrophils_abs"),
    ("NEUT#", None, None, "neutrophils_abs"),
    ("Lymphs", None, "%", "lymphocytes_pct"),
    ("Lymphs (Absolute)", None, "x10E3/uL", "lymphocytes_abs"),
    ("Eos", None, "%", "eosinophils_pct"),
    ("Basos (Absolute)", None, "x10E3/uL", "basophils_abs"),
    ("TSH", None, "uIU/mL", "tsh"),
    ("TSH", None, "mIU/L", "tsh"),
    ("T4, Free (Direct)", None, "ng/dL", "free_t4"),
    ("Free T3", None, "pg/mL", "free_t3"),
    ("Thyroid Peroxidase (TPO) Ab", None, "IU/mL", "tpo"),
    ("Iron, Total", None, "ug/dL", "iron"),
    ("Iron Bind.Cap.(TIBC)", None, "ug/dL", "tibc"),  # bracketed abbreviation decides
    ("TIBC", None, "ug/dL", "tibc"),
    ("Ferritin", None, "ng/mL", "ferritin"),
    ("Iron Saturation", None, "%", "transferrin_sat"),
    ("Vitamin B12", None, "pg/mL", "b12"),
    ("Folate (Folic Acid), Serum", None, "ng/mL", "folate"),
    ("Folate", None, "ng/mL", "folate"),
    ("Vitamin D, 25-Hydroxy", None, "ng/mL", "vitamin_d"),
    ("VITAMIN D,25-OH,TOTAL,IA", None, "ng/mL", "vitamin_d"),
    ("Magnesium", None, "mg/dL", "magnesium"),
    ("Phosphorus", None, "mg/dL", "phosphorus"),
    ("Uric Acid", None, "mg/dL", "uric_acid"),
    ("C-Reactive Protein, Quant", None, "mg/L", "crp"),
    ("HS CRP", None, "mg/L", "hs_crp"),
    ("Sed Rate by Modified Westergren", None, "mm/hr", "esr"),  # vault title list
    ("Sed Rate (ESR)", None, "mm/hr", "esr"),
    ("ESR", None, "mm/hr", "esr"),
    ("Prothrombin Time", None, "sec", "pt"),
    ("INR", None, None, "inr"),
    ("aPTT", None, "sec", "ptt"),
    ("PSA, Total", None, "ng/mL", "psa"),
    ("Lipase", None, "U/L", "lipase"),
    ("Troponin I", None, "ng/mL", "troponin_i"),
    ("NT-proBNP", None, "pg/mL", "nt_probnp"),
    ("Lead, Blood", None, "ug/dL", "lead"),
    ("Testosterone, Total", None, "ng/dL", "testosterone"),
    ("Specific Gravity", None, None, "urine_sg"),
    ("pH, Urine", None, None, "urine_ph"),
    ("Microalbumin/Creatinine Ratio, Urine", None, "mg/g creat", "uacr"),
    ("Albumin/Creatinine Ratio, Random Urine", None, "mg/g creat", "uacr"),
    # Apple Health style
    ("Blood Pressure Systolic", None, "mmHg", "bp_systolic"),
    ("Diastolic Blood Pressure", None, "mmHg", "bp_diastolic"),
    ("Heart Rate", None, "count/min", "heart_rate"),
    ("Resting Heart Rate", None, "count/min", "resting_heart_rate"),
    ("Respiratory Rate", None, "count/min", None),  # "count/min" reads as beats: unsure
    ("Respiratory Rate", None, "breaths/min", "respiratory_rate"),
    ("Body Temperature", None, "degF", "temperature"),
    ("Oxygen Saturation", None, "%", "spo2"),
    ("Body Mass", None, "lb", "weight"),
    ("Height", None, "in", "height"),
    ("Body Mass Index", None, "count", None),
    ("Body Mass Index", None, None, "bmi"),
    ("Step Count", None, "count", "steps"),
    ("Heart Rate Variability SDNN", None, "ms", "hrv"),
    ("VO2 Max", None, "mL/kg/min", "vo2_max"),
    # by code (code wins over a confusing title)
    ("Anything at all", "13457-7", None, "ldl"),
    ("LDL", "2085-9", None, "hdl"),
    (None, "4548-4", None, "hba1c"),
    (None, "98979-8", None, "egfr"),
    (None, "8480-6", None, "bp_systolic"),
    (None, "41653-7", None, "glucose_meter"),
]


@pytest.mark.parametrize("title,code,unit,expected", PRINTED)
def test_canonical_printed_titles(title, code, unit, expected) -> None:
    got = canonical(title, code, unit)
    assert (got.key if got else None) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Comment", "Comments", "Specimen", "Hemoglobin A1c interpretation", "Please note",
        "Glucose, Urine", "Protein, Urine", "Ketones, Urine", "pH", "Albumin, Urine",
        "LDL Particle Number", "LDL Small", "Fasting status", "Total", "", "   ", "Hemolysis index",
        "CSF Glucose", "Calcium, 24 hour urine", "Bilirubin, Urine", "Report status",
    ],
)
def test_canonical_negatives(title: str) -> None:
    assert canonical(title) is None


def test_canonical_rejects_incompatible_unit() -> None:
    assert canonical("Albumin", unit="mg/L") is None  # urine microalbumin, not serum albumin
    assert canonical("LDL", unit="nmol/L") is None  # LDL particle number
    assert canonical("Neutrophils") is None  # % or count: unsure without a unit


def test_canonical_unknown_code_falls_back_to_title() -> None:
    assert canonical("Ferritin", "99999-9", "ng/mL").key == "ferritin"


def test_canonical_is_fast() -> None:
    import time

    t0 = time.perf_counter()
    for _ in range(200):
        for title, code, unit, _exp in PRINTED:
            canonical(title, code, unit)
    per_call = (time.perf_counter() - t0) / (200 * len(PRINTED))
    assert per_call < 0.0002  # well under a millisecond


# ---------------------------------------------------------------- units


@pytest.mark.parametrize(
    "raw,norm",
    [
        ("mg/dl", "mg/dL"), ("MG/DL", "mg/dL"), ("mmol/l", "mmol/L"), ("µmol/L", "umol/L"),
        ("μmol/L", "umol/L"), ("mcg/dL", "ug/dL"), ("10^3/uL", "10^3/uL"), ("K/uL", "10^3/uL"),
        ("x10E3/uL", "10^3/uL"), ("10*3/uL", "10^3/uL"), ("Thousand/uL", "10^3/uL"),
        ("x10E6/uL", "10^6/uL"), ("M/uL", "10^6/uL"), ("10*9/L", "10^9/L"), ("cells/mcL", "/uL"),
        ("IU/L", "U/L"), ("u/l", "U/L"), ("uIU/mL", "uIU/mL"), ("µIU/mL", "uIU/mL"),
        ("mIU/L", "mIU/L"), ("mEq/L", "mEq/L"), ("mm/hr", "mm/h"), ("sec", "s"),
        ("mm[Hg]", "mmHg"), ("count/min", "bpm"), ("degF", "°F"), ("Cel", "°C"),
        ("[lb_av]", "lb"), ("mg/g creat", "mg/g"), ("mL/min/{1.73_m2}", "mL/min/1.73m2"),
        ("mL/min/1.73 m2", "mL/min/1.73m2"), ("", ""), (None, ""), ("weird unit", "weird unit"),
    ],
)
def test_normalise_unit(raw, norm) -> None:
    assert normalise_unit(raw) == norm


@pytest.mark.parametrize(
    "key,value,from_unit,to_unit,expected,tol",
    [
        ("glucose", 5.5, "mmol/L", "mg/dL", 99.1, 0.1),
        ("glucose", 99, "mg/dL", "mmol/L", 5.5, 0.01),
        ("ldl", 2.59, "mmol/L", "mg/dL", 100.2, 0.1),
        ("triglycerides", 1.69, "mmol/L", "mg/dL", 149.7, 0.1),
        ("creatinine", 88.4, "umol/L", "mg/dL", 1.0, 1e-9),
        ("bun", 2.14, "mmol/L", "mg/dL", 6.0, 0.01),
        ("calcium", 2.20, "mmol/L", "mg/dL", 8.82, 0.01),
        ("hemoglobin", 138, "g/L", "g/dL", 13.8, 1e-9),
        ("wbc", 4500, "/uL", "10^3/uL", 4.5, 1e-9),
        ("wbc", 4.5, "10^9/L", "K/uL", 4.5, 1e-9),
        ("vitamin_d", 75, "nmol/L", "ng/mL", 30.0, 0.1),
        ("free_t4", 10.3, "pmol/L", "ng/dL", 0.80, 0.01),
        ("testosterone", 8.6, "nmol/L", "ng/dL", 248, 1),
        ("temperature", 38.0, "°C", "°F", 100.4, 1e-9),
        ("temperature", 98.6, "degF", "Cel", 37.0, 1e-9),
        ("hba1c", 39, "mmol/mol", "%", 5.72, 0.01),
        ("weight", 154, "lb", "kg", 69.85, 0.01),
        ("height", 70, "in", "cm", 177.8, 1e-9),
        ("crp", 0.3, "mg/dL", "mg/L", 3.0, 1e-9),
        ("lead", 0.17, "umol/L", "ug/dL", 3.52, 0.01),
        ("uacr", 3.4, "mg/mmol", "mg/g", 30.06, 0.01),
    ],
)
def test_convert(key, value, from_unit, to_unit, expected, tol) -> None:
    assert convert(value, from_unit, to_unit, key) == pytest.approx(expected, abs=tol)


@pytest.mark.parametrize("d", LABS, ids=lambda d: d.key)
def test_convert_round_trips(d) -> None:
    for unit in list(d.units) + [u for (k, u) in labs._AFFINE if k == d.key]:
        there = convert(123.0, d.unit, unit, d.key)
        assert convert(there, unit, d.unit, d.key) == pytest.approx(123.0)


def test_convert_rejects_impossible() -> None:
    with pytest.raises(ValueError):
        convert(5, "mg/dL", "%", "ldl")
    with pytest.raises(ValueError):
        convert(5, "mg/dL", "mmol/L", "no_such_lab")
    assert convert(5, "mg/dl", "mg/dL", "ldl") == 5


# ---------------------------------------------------------------- reference ranges


def test_reference_range_child_vs_adult_vs_sex() -> None:
    newborn = reference_range("hemoglobin", age=0.02)
    infant = reference_range("hemoglobin", age=0.5)
    woman = reference_range("hemoglobin", age=40, sex="female")
    man = reference_range("hemoglobin", age=40, sex="male")
    assert (newborn.low, newborn.high) == (14.0, 24.0)
    assert (infant.low, infant.high) == (10.5, 13.5)  # OHSU, 6 months to 2 years
    assert (woman.low, woman.high) == (12.1, 15.1)
    assert (man.low, man.high) == (13.8, 17.2)
    # A 6-year-old gets the children's range (OHSU 6 to 12 years), never the adult one.
    six = reference_range("hemoglobin", age=6, sex="female")
    assert (six.low, six.high) == (11.5, 15.5)
    # Unknown sex: the span that is normal for either.
    either = reference_range("hemoglobin", age=40)
    assert (either.low, either.high) == (12.1, 17.2)
    assert "men and women" in either.text


def test_reference_range_age_unknown_is_adult() -> None:
    assert reference_range("phosphorus").low == 2.8
    assert reference_range("phosphorus", age=8).low == 3.0  # OHSU, 8 to 12 years
    assert reference_range("heart_rate", age=0.01).high == 190
    assert reference_range("heart_rate", age=4).high == 120
    assert reference_range("heart_rate").high == 100
    assert reference_range("respiratory_rate", age=0.5).high == 60
    assert reference_range("respiratory_rate", age=35).high == 20


def test_reference_range_lipids_children_and_text() -> None:
    adult = reference_range("ldl", age=45)
    child = reference_range("ldl", age=12)
    assert adult.text == "Under 100 mg/dL" and adult.high == 99
    assert child.text == "Under 110 mg/dL" and child.high == 109
    assert reference_range("hdl", age=45, sex="female").low == 50
    assert reference_range("hdl", age=45, sex="male").low == 40
    assert reference_range("glucose").text.startswith("70–99 mg/dL")
    assert reference_range("hba1c").text == "Under 5.7%"
    assert "prediabetes" in reference_range("hba1c").note


def test_reference_range_unknown_or_rangeless() -> None:
    assert reference_range("no_such_lab") is None
    assert reference_range("rdw") is None
    assert reference_range("troponin_i") is None


# ---------------------------------------------------------------- flags


def test_verified_facts_ldl_case() -> None:
    # docs/architecture.md: LDL 162 -> 141 -> 131 with a limit of 100; the model said the
    # latest was "below the threshold". Code must say high, and lower is better.
    for v in (162, 141, 131):
        assert flag("ldl", v, "mg/dL", ref_high=100) == "high"
        assert flag("ldl", v, "mg/dL", age=50, sex="male") == "high"
    assert describe_direction("ldl", 162, 141) == "lower (better)"
    assert describe_direction("ldl", 141, 131) == "lower (better)"
    assert flag("ldl", 99, "mg/dL", age=50) == "normal"
    assert flag("ldl", 100, "mg/dL", age=50) == "high"


def test_printed_range_beats_table() -> None:
    # The table says ALT 4–36; a lab printing 7–56 decides.
    assert flag("alt", 45, "U/L", age=40) == "high"
    assert flag("alt", 45, "U/L", age=40, ref_low=7, ref_high=56) == "normal"
    assert flag("alt", 5, "U/L", ref_low=7, ref_high=56) == "low"
    # Printed range is in the printed unit.
    assert flag("glucose", 6.5, "mmol/L", ref_low=3.9, ref_high=5.5) == "high"
    # Unknown lab with a printed range still gets a flag; with nothing, None.
    assert flag(None, 12, "U/L", ref_high=10) == "high"
    assert flag(None, 12) is None
    assert flag("rdw", 15.0, "%") is None
    assert flag("ldl", None) is None


def test_critical_wins_over_printed_range() -> None:
    assert flag("potassium", 6.8, "mmol/L", age=60, ref_low=3.5, ref_high=5.1) == "critical_high"
    assert flag("potassium", 2.5, "mEq/L", ref_low=3.5, ref_high=5.1) == "critical_low"
    assert flag("sodium", 118, "mmol/L", ref_low=135, ref_high=145) == "critical_low"
    assert flag("glucose", 40, "mg/dL") == "critical_low"
    assert flag("glucose", 2.0, "mmol/L") == "critical_low"  # converted before comparing
    assert flag("glucose", 500, "mg/dL", age=8) == "critical_high"
    assert flag("hemoglobin", 5.8, "g/dL", age=70, sex="female") == "critical_low"
    assert flag("inr", 4.5) == "critical_high"
    assert flag("bp_systolic", 185, "mmHg", age=60) == "critical_high"
    assert flag("temperature", 94.0, "°F") == "critical_low"
    assert flag("temperature", 34.0, "°C", age=3) == "critical_low"


def test_adult_criticals_skip_children() -> None:
    # Newborn hemoglobin of 23 is within the newborn range; the adult critical (22) is not applied.
    assert flag("hemoglobin", 23, "g/dL", age=0.01) == "normal"
    assert flag("hemoglobin", 23, "g/dL") == "critical_high"
    # Potassium adult criticals start at 16.
    assert flag("potassium", 6.3, "mmol/L", age=8, ref_high=5.5) == "high"


def test_flag_child_specific_ranges() -> None:
    assert flag("heart_rate", 150, "bpm", age=0.5) == "normal"
    assert flag("heart_rate", 150, "bpm", age=30) == "high"
    assert flag("alp", 300, "U/L", age=12) == "normal"  # children's ALP is higher: no adult flag
    assert flag("alp", 300, "U/L", age=40) == "high"
    assert flag("lead", 4.0, "ug/dL", age=3) == "high"
    assert flag("lead", 4.0, "ug/dL", age=40) == "normal"
    assert flag("temperature", 100.4, "°F", age=0.1) == "high"
    assert flag("temperature", 38.0, "°C", age=0.1) == "high"
    assert flag("temperature", 99.5, "°F") == "normal"


def test_flag_sex_specific() -> None:
    assert flag("ferritin", 20, "ng/mL", age=35, sex="female") == "normal"
    assert flag("ferritin", 20, "ng/mL", age=35, sex="male") == "low"
    assert flag("ferritin", 20, "ng/mL", age=35) == "normal"  # unknown sex: envelope
    assert flag("hdl", 45, "mg/dL", age=50, sex="female") == "low"
    assert flag("hdl", 45, "mg/dL", age=50, sex="male") == "normal"


def test_flag_values_are_contract_flags() -> None:
    for d in LABS:
        for v in (0.0, 1.0, 50.0, 500.0):
            assert flag(d.key, v, d.unit) in FLAGS


def test_flag_unconvertible_unit_uses_only_printed_range() -> None:
    assert flag("ldl", 3.0, "furlongs") is None
    assert flag("ldl", 3.0, "furlongs", ref_high=2.5) == "high"


# ---------------------------------------------------------------- direction words


@pytest.mark.parametrize(
    "key,old,new,words",
    [
        ("ldl", 141, 131, "lower (better)"),
        ("ldl", 131, 141, "higher (worse)"),
        ("hdl", 40, 50, "higher (better)"),
        ("egfr", 80, 60, "lower (worse)"),
        ("hba1c", 6.1, 6.0, "about the same"),
        ("hemoglobin", 12.0, 13.5, "higher"),
        ("hemoglobin", 13.0, 13.2, "about the same"),
        ("no_such_lab", 1, 2, "higher"),
        ("ldl", 0, 5, "higher (worse)"),
        ("ldl", 100, 100, "about the same"),
    ],
)
def test_describe_direction(key, old, new, words) -> None:
    assert describe_direction(key, old, new) == words


def test_get() -> None:
    assert get("ldl").name == "LDL cholesterol"
    assert get("nope") is None


def test_active_resting_pulse_is_a_note_not_a_flag() -> None:
    # MedlinePlus "Pulse" (mp-pulse): adults 60-100, well-trained athletes 40-60.
    assert labs.flag("resting_heart_rate", 58, "bpm", age=34) == "normal"
    assert labs.range_note("resting_heart_rate", 58, "bpm", age=34) == labs.ACTIVE_PULSE_NOTE
    assert labs.flag("resting_heart_rate", 45, "bpm", age=34) == "low"
    assert labs.range_note("resting_heart_rate", 72, "bpm", age=34) is None
    assert labs.flag("heart_rate", 55, "bpm", age=8) == "low"  # children: no such note


def test_one_display_name_and_unit() -> None:
    assert labs.display("WBC", None, "x10E3/uL") == labs.Display("wbc", "White blood cells", "thousand/µL")
    assert labs.display("White Blood Cell Count", None, "10*3/uL").name == "White blood cells"
    assert labs.display("Vitamin D, 25-Hydroxy", None, "ng/mL").name == "Vitamin D (25-hydroxy)"
    assert labs.display("BUN", None, "mg/dL").name == "Kidney waste (BUN)"
    assert labs.display("eGFR", None, "mL/min/1.73m2").unit == "mL/min/1.73 m²"
    assert labs.display("Iron, Total", None, "ug/dL").unit == "µg/dL"
    assert labs.display("Something new", None, "mg").name == "Something new"
    for d in labs.LABS:
        assert labs.display_name(d.key)


def test_home_readings_and_percentiles_keep_their_meaning() -> None:
    # QA 2026-12-08: a hand-entered "Blood sugar" showed as "Glucose"; "BMI 64.2%".
    assert labs.display("Blood sugar", None, "mg/dL", kind="vital").name == "Blood sugar"
    assert labs.display("Glucose", None, "mg/dL", kind="lab").name == "Glucose"
    bmi_pct = labs.display("BMI percentile", None, "%", kind="vital")
    assert bmi_pct == labs.Display(None, "BMI percentile", "percentile")
    assert labs.canonical("BMI percentile", None, "%") is None
    assert labs.display("BMI", None, "kg/m2").name == "Body mass index (BMI)"



# ---------------------------------------------------------------- children's ranges (2026-12-08)

def test_lead_examples_children() -> None:
    assert flag("hemoglobin", 11.4, "g/dL", age=5) == "low"  # OHSU 2 to 6 years: 11.5-13.5
    assert flag("creatinine", 0.45, "mg/dL", age=9) == "normal"  # OHSU 9 to 11 years: 0.32-0.64
    assert flag("ferritin", 35, "ng/mL", age=9, sex="female") == "normal"  # Labcorp 6-11 y: 20-79
    assert flag("ferritin", 35, "ng/mL", age=9) == "normal"  # sex unknown: both bands
    # ALP at puberty: adult-abnormal values are normal for a 12-year-old (OHSU 11-13 y).
    assert flag("alp", 380, "U/L", age=12, sex="male") == "normal"
    assert flag("alp", 380, "U/L", age=40) == "high"
    assert flag("alp", 380, "U/L", age=12.5, sex="female") == "high"  # girls: 90-355


@pytest.mark.parametrize("key", ["hemoglobin", "hematocrit", "mcv", "wbc", "platelets", "ferritin",
                                 "creatinine", "alt", "ast", "alp", "tsh", "vitamin_d", "sodium",
                                 "potassium", "calcium", "phosphorus"])
def test_children_have_a_band_at_every_age(key: str) -> None:
    for age in (0.2, 1, 3, 5, 8, 10, 12, 14, 16, 17.9):
        for sex in ("female", "male", None):
            assert reference_range(key, age=age, sex=sex) is not None, (key, age, sex)


def test_children_bands_do_not_overlap() -> None:
    from medika.knowledge.labs import get

    for d in labs.LABS:
        for sex in ("female", "male"):
            spans = sorted((b.age_min, b.age_max if b.age_max is not None else 999)
                           for b in d.bands if b.sex in (None, sex))
            for (a1, b1), (a2, _b2) in zip(spans, spans[1:]):
                assert a2 >= b1 - 1e-9, (d.key, sex, spans)
    assert get("glucose").bands  # unchanged: 70-99 at all ages (OHSU agrees from 30 days)


def test_children_wording_and_display() -> None:
    assert "boys and girls" in reference_range("ferritin", age=9).text
    assert "men and women" in reference_range("ferritin", age=40).text
    assert labs.display("Hemoglobin", None, "g/dL").name == "Hemoglobin"  # same plain names
    assert "children" in reference_range("alp", age=12, sex="male").note.lower()
    assert "children" in reference_range("alp", age=12).note.lower()


def test_unitless_tests_show_no_unit() -> None:
    # QA pass 5: "Urine pH 6 pH" and "1.025 ratio".
    from medika.brain.context import with_unit

    assert labs.display("Urine pH", None, "pH").unit == ""
    assert labs.display("Specific gravity", None, "ratio").unit == ""
    assert with_unit(6.0, "pH") == "6" and with_unit(1.025, "ratio") == "1.025"
    assert with_unit(1.1, "{INR}") in ("1.1", "1.1 {INR}")  # left as printed when unknown
    assert labs.display_unit("mg/dL") == "mg/dL"
