"""Calculators: published worked examples and edges."""

from __future__ import annotations

import pytest

from medika.knowledge import calculators as c


def test_age_words_and_months() -> None:
    a = c.age("2026-10-26", on="2026-12-07")
    assert a.months == 1 and a.words() == "6 weeks"
    assert c.age("2024-12-08", on="2026-12-07").months == 23
    assert c.age("2024-12-07", on="2026-12-07").years == 2
    assert c.age("1980-05-01", on="2026-12-07").years == 46
    assert c.age(None) is None


# The National Kidney Foundation's published test cases for implementing CKD-EPI 2021
# (kidney.org, "example IT ticket: implement 2021 CKD-EPI equation"), whole numbers.
@pytest.mark.parametrize(
    ("age", "sex", "scr", "egfr"),
    [(18, "male", 0.90, 127), (18, "male", 0.91, 125), (18, "female", 0.70, 128),
     (18, "female", 0.71, 126), (90, "male", 0.50, 97), (90, "male", 1.50, 44),
     (90, "female", 0.50, 89), (90, "female", 1.50, 33)],
)
def test_egfr_nkf_published_cases(age, sex, scr, egfr) -> None:
    assert c.egfr_ckd_epi_2021(scr, age, sex) == egfr


def test_egfr_2021() -> None:
    with pytest.raises(ValueError):
        c.egfr_ckd_epi_2021(1.0, 12, "female")
    assert c.egfr_stage(55).startswith("G3a")


def test_ldl_equations() -> None:
    assert c.ldl_friedewald(200, 50, 150).ldl == 120
    assert c.ldl_friedewald(200, 50, 450).ldl is None
    assert c.ldl_sampson(200, 50, 150).ldl == 123
    assert c.ldl_sampson(200, 50, 900).ldl is None
    assert c.ldl_sampson(200, 50, 800).ldl is None  # valid only below 800 (CDC reading)
    assert "ascvd_risk" not in c.CALCULATORS  # race-based PCE dropped (lead decision)
    assert c.non_hdl(200, 50) == 150


def test_bp_category() -> None:
    assert c.bp_category(118, 76) == "normal"
    assert c.bp_category(124, 78) == "elevated"
    assert c.bp_category(132, 78) == "stage 1 high blood pressure"
    assert c.bp_category(128, 92) == "stage 2 high blood pressure"
    assert c.bp_category(185, 100).startswith("severely high")
    assert "children" in c.bp_category(110, 70, age_years=8)
    assert c.mean_arterial_pressure(120, 80) == 93


def test_chemistry() -> None:
    assert c.corrected_calcium(8.0, 3.0) == 8.8
    assert c.anion_gap(140, 104, 24) == 12


def test_bmi_adult_and_child() -> None:
    r = c.bmi(70, 175)
    assert r.bmi == 22.9 and r.category == "healthy weight"
    child = c.bmi(20, 115, age_months=72, sex="female")
    assert child.percentile is not None and child.category in (
        "healthy weight", "overweight", "obesity", "underweight")
    assert c.bmi(8, 70, age_months=10).category.startswith("not used")


@pytest.mark.parametrize(
    ("temp", "unit", "months", "days", "level"),
    [
        (38.2, "C", 1.5, None, "seek_now"),
        (100.4, "F", 2, None, "seek_now"),
        (37.9, "C", 1, None, "none"),
        (39.0, "C", 4, None, "call_today"),
        (38.4, "C", 4, None, "call_today"),
        (38.2, "C", 5, None, "self_care"),
        (39.5, "C", 12, None, "call_today"),
        (39.5, "C", 60, None, "self_care"),
        (38.3, "C", 24, None, "self_care"),
        (40.1, "C", 60, None, "call_today"),
        (38.5, "C", 60, 4, "call_today"),
        (38.5, "C", 18, 1.5, "call_today"),
        (101, None, 40 * 12, None, "self_care"),
        (103.5, "F", 40 * 12, None, "call_today"),
        (38.5, "C", 40 * 12, 2.5, "call_today"),
        (105.2, "F", 40 * 12, None, "seek_now"),
    ],
)
def test_fever_thresholds(temp, unit, months, days, level) -> None:
    assert c.fever_check(temp, unit, age_months=months, days=days).level == level


def test_trend() -> None:
    t = c.trend([("2024-01-10", 162), ("2025-01-10", 141), ("2026-01-10", 131)], high=100)
    assert t.first == 162 and t.last == 131 and t.change == -31
    assert t.percent_change == -19.1
    assert t.slope_per_year == pytest.approx(-15.5, abs=0.1)
    assert t.time_in_range == 0.0
    with pytest.raises(ValueError):
        c.trend([])


def test_run_calculator_scope() -> None:
    out = c.run_calculator("egfr", {"creatinine_mg_dl": "1.0"}, age_years=50, sex="female")
    assert out["egfr"] == 69
    assert "error" in c.run_calculator("egfr", {"creatinine_mg_dl": 1.0})  # no profile
    assert "error" in c.run_calculator("os.system", {})
    assert "error" in c.run_calculator("ldl", {"total": "abc", "hdl": 50, "triglycerides": 1})
    # Profile facts come from the server, not the model.
    out = c.run_calculator("fever", {"temperature": 38.1, "unit": "C", "age_months": 600},
                           age_months=1)
    assert out["level"] == "seek_now"
