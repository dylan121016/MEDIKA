"""knowledge.growth: CDC BMI-for-age percentiles against the CDC's own published columns."""

from __future__ import annotations

import csv
import io
from importlib import resources

import pytest

from medika.knowledge.growth import (
    bmi_category_child,
    bmi_percentile,
    bmi_zscore,
    percent_of_95th,
)


def _rows() -> list[dict[str, str]]:
    raw = resources.files("medika.knowledge").joinpath("data", "cdc_bmiagerev.csv").read_text()
    return [r for r in csv.DictReader(io.StringIO(raw)) if r["Sex"] in ("1", "2")]


def test_every_published_percentile_column_round_trips() -> None:
    """The CDC file publishes P3..P97 BMI values for every age; our LMS maths must agree."""
    rows = _rows()
    assert len(rows) == 2 * 219
    worst = 0.0
    for r in rows:
        sex = "male" if r["Sex"] == "1" else "female"
        age = float(r["Agemos"])
        for p in (3, 5, 10, 25, 50, 75, 85, 90, 95, 97):
            got = bmi_percentile(float(r[f"P{p}"]), age, sex)
            assert got is not None
            worst = max(worst, abs(got - p))
    assert worst < 0.05


def test_worked_examples() -> None:
    # Boy, 24 months: the published 95th percentile BMI is 19.338 (row Sex=1, Agemos=24).
    assert bmi_percentile(19.33801062, 24, "male") == pytest.approx(95.0, abs=0.01)
    # Girl, 120.5 months: published median 16.862 and 85th percentile 19.984.
    assert bmi_percentile(16.86231366, 120.5, "female") == pytest.approx(50.0, abs=0.01)
    assert bmi_percentile(19.98399779, 120.5, "female") == pytest.approx(85.0, abs=0.01)
    assert bmi_zscore(16.86231366, 120.5, "female") == pytest.approx(0.0, abs=1e-6)


def test_interpolates_between_rows() -> None:
    lo = {r["Agemos"]: r for r in _rows() if r["Sex"] == "2"}
    a, b = lo["120.5"], lo["121.5"]
    p95_mid = (float(a["P95"]) + float(b["P95"])) / 2  # LMS is near-linear over one month
    assert bmi_percentile(p95_mid, 121.0, "female") == pytest.approx(95.0, abs=0.1)
    assert percent_of_95th(p95_mid, 121.0, "female") == pytest.approx(100.0, abs=0.01)


def test_edges_and_unknowns() -> None:
    assert bmi_percentile(17, 23.9, "male") is None  # under 2 years: not BMI-for-age
    assert bmi_percentile(17, 241, "male") is None
    assert bmi_percentile(17, 240.5, "male") is not None
    assert bmi_percentile(17, 24, "female") is not None
    assert bmi_percentile(17, 60, "unknown") is None
    assert bmi_percentile(17, 60, None) is None
    assert bmi_percentile(0, 60, "male") is None
    assert bmi_percentile(-3, 60, "male") is None
    assert bmi_percentile(17, 60, "F") == bmi_percentile(17, 60, "female")
    assert 0 <= bmi_percentile(10, 60, "male") < 1
    assert bmi_percentile(40, 60, "male") > 99.9


@pytest.mark.parametrize(
    ("pct", "category"),
    [(0.0, "underweight"), (4.99, "underweight"), (5.0, "healthy weight"),
     (84.9, "healthy weight"), (85.0, "overweight"), (94.99, "overweight"),
     (95.0, "obesity"), (99.9, "obesity")],
)
def test_categories(pct: float, category: str) -> None:
    assert bmi_category_child(pct) == category
