"""Children's BMI-for-age percentile from the CDC 2000 growth charts. Owner: brain.

Data: ``data/cdc_bmiagerev.csv``, the CDC's BMI-for-age LMS parameters for ages 2 to 20
(24 to 240.5 months), shipped unchanged (public domain, U.S. government work; see
docs/sources.md). Sex code 1 = male, 2 = female. Ages are in months; the file's rows sit at
24, 24.5, 25.5, ... 240.5 and values between rows are interpolated linearly.

Method (CDC): z = ((BMI / M) ** L - 1) / (L * S), or ln(BMI / M) / S when L is 0; the
percentile is the standard normal CDF of z. Categories (CDC): under 5th underweight, 5th to
under 85th healthy weight, 85th to under 95th overweight, 95th and over obesity.

Above the 97th percentile the LMS curves are known to be imprecise; the CDC's 2022 extended
charts describe severe obesity as a percentage of the 95th percentile instead
(``percent_of_95th``: 120% or more is severe obesity). Numbers here are computed in code and
handed to the model as facts (design §5.4).
"""

from __future__ import annotations

import csv
import io
import math
import threading
from bisect import bisect_right
from dataclasses import dataclass
from importlib import resources

DATA_FILE = "cdc_bmiagerev.csv"
MIN_MONTHS = 24.0
MAX_MONTHS = 240.5

_SEX_CODE = {"male": 1, "m": 1, "boy": 1, "1": 1, "female": 2, "f": 2, "girl": 2, "2": 2}


@dataclass(frozen=True)
class _Row:
    agemos: float
    L: float
    M: float
    S: float
    p95: float


_lock = threading.Lock()
_table: dict[int, list[_Row]] | None = None


def _load() -> dict[int, list[_Row]]:
    global _table
    with _lock:
        if _table is None:
            raw = resources.files("medika.knowledge").joinpath("data", DATA_FILE).read_text("utf-8")
            table: dict[int, list[_Row]] = {1: [], 2: []}
            for rec in csv.DictReader(io.StringIO(raw)):
                if rec.get("Sex") not in ("1", "2"):  # the file repeats its header row
                    continue
                table[int(rec["Sex"])].append(
                    _Row(float(rec["Agemos"]), float(rec["L"]), float(rec["M"]),
                         float(rec["S"]), float(rec["P95"]))
                )
            for rows in table.values():
                rows.sort(key=lambda r: r.agemos)
            _table = table
        return _table


def _sex_code(sex: str | None) -> int | None:
    return _SEX_CODE.get((sex or "").strip().lower())


def _lms(age_months: float, sex: str | None) -> tuple[float, float, float, float] | None:
    code = _sex_code(sex)
    if code is None or age_months is None or not (MIN_MONTHS <= age_months <= MAX_MONTHS):
        return None
    rows = _load()[code]
    ages = [r.agemos for r in rows]
    i = bisect_right(ages, age_months) - 1
    lo = rows[max(i, 0)]
    if lo.agemos == age_months or i + 1 >= len(rows):
        return lo.L, lo.M, lo.S, lo.p95
    hi = rows[i + 1]
    t = (age_months - lo.agemos) / (hi.agemos - lo.agemos)

    def mix(a: float, b: float) -> float:
        return a + (b - a) * t

    return mix(lo.L, hi.L), mix(lo.M, hi.M), mix(lo.S, hi.S), mix(lo.p95, hi.p95)


def bmi_zscore(bmi: float, age_months: float, sex: str | None) -> float | None:
    """BMI-for-age z-score, or None outside 2 to 20 years, for unknown sex or a bad BMI."""
    lms = _lms(age_months, sex)
    if lms is None or bmi is None or not bmi > 0:
        return None
    L, M, S, _ = lms
    if abs(L) < 1e-12:
        return math.log(bmi / M) / S
    return ((bmi / M) ** L - 1.0) / (L * S)


def bmi_percentile(bmi: float, age_months: float, sex: str | None) -> float | None:
    """BMI-for-age percentile (0 to 100), or None outside 24 to 240.5 months or unknown sex."""
    z = bmi_zscore(bmi, age_months, sex)
    if z is None:
        return None
    return 50.0 * (1.0 + math.erf(z / math.sqrt(2.0)))


def bmi_category_child(percentile: float) -> str:
    """CDC weight category for a BMI-for-age percentile."""
    if percentile < 5:
        return "underweight"
    if percentile < 85:
        return "healthy weight"
    if percentile < 95:
        return "overweight"
    return "obesity"


def percent_of_95th(bmi: float, age_months: float, sex: str | None) -> float | None:
    """BMI as a percentage of the 95th percentile for age and sex (120 or more: severe obesity)."""
    lms = _lms(age_months, sex)
    if lms is None or bmi is None or not bmi > 0:
        return None
    return 100.0 * bmi / lms[3]
