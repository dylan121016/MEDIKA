"""Reference table for common labs and vitals: names, LOINC codes, synonyms, units,
reference ranges by age and sex, critical thresholds, and a plain sentence on what each
measures. Owner: brain.

This table is the source of truth for every lab number MEDIKA shows or hands to the model
(design §5.4). Every range and threshold here was checked against the public source named
in ``LabDef.source`` (see ``docs/sources.md``, accessed 2026-12-07). Where no public range
could be verified the entry has no bands, and ``flag()`` falls back to the range printed on
the lab report (or says nothing).

Conventions
- ``Band.low``/``Band.high`` are inclusive limits in the canonical unit, written the way
  US labs print them ("0–99 mg/dL" for "under 100"). ``Band.text`` gives the plain wording.
- Age limits are in years: ``age_min`` inclusive, ``age_max`` exclusive. Infants use
  fractions (1 month = 1/12).
- When age is unknown, adult bands are used (age 30). Adult-only bands start at 18 so a
  child never gets an adult range by accident.
- Critical thresholds are inclusive (value <= critical_low or >= critical_high) and apply
  from ``critical_min_age`` (default 18) or when age is unknown.
- ``units`` maps another unit (normalised) to the factor that converts it to the canonical
  unit: canonical = value * factor. Factors come from molar masses (documented inline).
- No arbitrary arithmetic happens anywhere else: callers use ``flag``, ``convert``,
  ``reference_range`` and ``describe_direction``.

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Kind = Literal["lab", "vital"]
Direction = Literal["worse", "better", "neither"]

ADULT_AGE = 30.0  # stand-in age when none is known (adult bands, adult criticals)
MONTH = 1 / 12


@dataclass(frozen=True)
class Band:
    """One reference interval (inclusive limits, canonical unit)."""

    low: float | None
    high: float | None
    sex: str | None = None  # "female" | "male" | None (both)
    age_min: float = 0.0  # years, inclusive
    age_max: float | None = None  # years, exclusive
    note: str | None = None
    text: str | None = None  # plain wording of the range, e.g. "Under 100 mg/dL"


@dataclass(frozen=True)
class LabDef:
    key: str
    name: str
    kind: Kind
    unit: str
    what: str
    loinc: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    units: dict[str, float] = field(default_factory=dict)
    bands: tuple[Band, ...] = ()
    critical_low: float | None = None
    critical_high: float | None = None
    higher_is: Direction = "neither"
    source: str = ""
    critical_min_age: float = 18.0
    note: str | None = None  # general caution shown with the range


@dataclass(frozen=True)
class Range:
    low: float | None
    high: float | None
    unit: str
    text: str
    source: str
    note: str | None = None


# ---------------------------------------------------------------- unit factors
# Molar-mass derived factors (canonical = other * factor).
GLUCOSE_MMOL = 18.016  # glucose 180.16 g/mol: 1 mmol/L = 18.016 mg/dL
CHOL_MMOL = 38.67  # cholesterol 386.65 g/mol
TG_MMOL = 88.57  # triolein-based convention, 885.7 g/mol
CREAT_UMOL = 1 / 88.4  # creatinine 113.12 g/mol: 1 mg/dL = 88.4 umol/L
UREA_N_MMOL = 2.801  # urea nitrogen (2 x 14.007): 1 mmol/L = 2.801 mg/dL
CALCIUM_MMOL = 4.008  # calcium 40.08 g/mol
MAG_MMOL = 2.431  # magnesium 24.305 g/mol
MAG_MEQ = 1.2153  # magnesium is divalent: 1 mEq/L = 0.5 mmol/L
PHOS_MMOL = 3.097  # phosphorus 30.97 g/mol
URATE_UMOL = 1 / 59.48  # uric acid 168.11 g/mol: 1 mg/dL = 59.48 umol/L
BILI_UMOL = 1 / 17.1  # bilirubin 584.66 g/mol: 1 mg/dL = 17.1 umol/L
IRON_UMOL = 5.585  # iron 55.845 g/mol: 1 umol/L = 5.585 ug/dL
B12_PMOL = 1 / 0.738  # cobalamin 1355.4 g/mol: 1 pg/mL = 0.738 pmol/L
FOLATE_NMOL = 1 / 2.266  # folic acid 441.4 g/mol: 1 ng/mL = 2.266 nmol/L
VITD_NMOL = 1 / 2.496  # 25-OH vitamin D3 400.6 g/mol: 1 ng/mL = 2.496 nmol/L
T4_PMOL = 1 / 12.87  # thyroxine 776.87 g/mol: 1 ng/dL = 12.87 pmol/L
T3_NMOL = 65.1  # triiodothyronine 650.97 g/mol: 1 nmol/L = 65.1 ng/dL
FT3_PMOL = 0.651  # 1 pmol/L = 0.651 pg/mL
CORTISOL_NMOL = 1 / 27.59  # cortisol 362.46 g/mol: 1 ug/dL = 27.59 nmol/L
TESTO_NMOL = 28.84  # testosterone 288.42 g/mol: 1 nmol/L = 28.84 ng/dL
E2_PMOL = 1 / 3.671  # estradiol 272.38 g/mol: 1 pg/mL = 3.671 pmol/L
PTH_PMOL = 9.43  # intact PTH 9425 g/mol: 1 pmol/L = 9.43 pg/mL
INSULIN_PMOL = 1 / 6.0  # 1 uIU/mL = 6.00 pmol/L (WHO standard convention)
LEAD_UMOL = 20.72  # lead 207.2 g/mol: 1 umol/L = 20.72 ug/dL
LB_KG = 0.45359237
IN_CM = 2.54

COUNT_K = {"10^9/L": 1.0, "/uL": 0.001}  # canonical 10^3/uL
COUNT_M = {"10^12/L": 1.0}  # canonical 10^6/uL
GRAM_PER_L = {"g/L": 0.1}  # canonical g/dL


# Unit conversions that are not a single factor: unit -> (a, b) with canonical = a*x + b.
_AFFINE: dict[tuple[str, str], tuple[float, float]] = {
    ("temperature", "°C"): (1.8, 32.0),
    # IFCC mmol/mol to NGSP %: % = 0.09148 * mmol/mol + 2.152 (NGSP master equation).
    ("hba1c", "mmol/mol"): (0.09148, 2.152),
}


def _b(low: float | None, high: float | None, **kw) -> Band:
    return Band(low, high, **kw)


A18 = 18.0  # adult bands start here

# ---------------------------------------------------------------- the table

LABS: tuple[LabDef, ...] = (
    # ------------------------------------------------------------ blood count (CBC)
    LabDef(
        "wbc", "White blood cells", "lab", "10^3/uL",
        "How many infection-fighting white blood cells are in the blood.",
        loinc=("6690-2",),
        synonyms=("wbc", "white blood cell count", "white blood cells", "white count",
                  "leukocytes", "leukocyte count", "wbc count", "total wbc"),
        units=dict(COUNT_K),
        bands=(_b(4.5, 11.0, age_min=A18, note="Children's counts are higher and vary with age."),),
        critical_low=1.0, critical_high=50.0, critical_min_age=0.0,
        source="mp-wbc; iowa-critical",
    ),
    LabDef(
        "rbc", "Red blood cells", "lab", "10^6/uL",
        "How many oxygen-carrying red blood cells are in the blood.",
        loinc=("789-8",),
        synonyms=("rbc", "red blood cell count", "red blood cells", "erythrocytes",
                  "erythrocyte count", "rbc count", "red cell count"),
        units=dict(COUNT_M),
        bands=(_b(4.2, 5.7, sex="male", age_min=A18), _b(3.8, 5.1, sex="female", age_min=A18)),
        source="mp-rbc",
    ),
    LabDef(
        "hemoglobin", "Hemoglobin", "lab", "g/dL",
        "The protein in red blood cells that carries oxygen; low levels are called anemia.",
        loinc=("718-7",),
        synonyms=("hemoglobin", "hgb", "hb", "haemoglobin", "hemoglobin total"),
        units=dict(GRAM_PER_L),
        bands=(
            _b(14.0, 24.0, age_max=MONTH, note="Newborn"),
            _b(9.5, 14.0, age_min=MONTH, age_max=1.0, note="Infant"),
            _b(13.8, 17.2, sex="male", age_min=A18),
            _b(12.1, 15.1, sex="female", age_min=A18),
        ),
        critical_low=6.0, critical_high=22.0,
        source="mp-hgb; iowa-critical",
    ),
    LabDef(
        "hematocrit", "Hematocrit", "lab", "%",
        "The share of the blood made up of red blood cells.",
        loinc=("4544-3",),
        synonyms=("hematocrit", "hct", "haematocrit", "packed cell volume", "pcv"),
        units={"L/L": 100.0},
        bands=(
            _b(45, 61, age_max=MONTH, note="Newborn"),
            _b(32, 42, age_min=MONTH, age_max=1.0, note="Infant"),
            _b(37, 48, sex="male", age_min=A18),
            _b(34, 43, sex="female", age_min=A18),
        ),
        critical_low=18, critical_high=55,
        source="mp-hct; iowa-critical",
    ),
    LabDef(
        "mcv", "Red cell size (MCV)", "lab", "fL",
        "The average size of the red blood cells.",
        loinc=("787-2",),
        synonyms=("mcv", "mean corpuscular volume", "mean cell volume"),
        bands=(_b(80, 100, age_min=A18),),
        source="mp-cbc",
    ),
    LabDef(
        "mch", "Hemoglobin per red cell (MCH)", "lab", "pg",
        "The average amount of hemoglobin inside each red blood cell.",
        loinc=("785-6",),
        synonyms=("mch", "mean corpuscular hemoglobin", "mean cell hemoglobin"),
        bands=(_b(27, 33, sex="male", age_min=A18), _b(26, 33, sex="female", age_min=A18)),
        source="mp-indices",
    ),
    LabDef(
        "mchc", "Hemoglobin concentration in red cells (MCHC)", "lab", "g/dL",
        "How concentrated the hemoglobin is inside the red blood cells.",
        loinc=("786-4",),
        synonyms=("mchc", "mean corpuscular hemoglobin concentration",
                  "mean cell hemoglobin concentration"),
        units=dict(GRAM_PER_L),
        bands=(_b(32, 36, age_min=A18),),
        source="mp-indices",
    ),
    LabDef(
        "rdw", "Red cell size variation (RDW)", "lab", "%",
        "How much the red blood cells vary in size.",
        loinc=("788-0",),
        synonyms=("rdw", "rdw cv", "red cell distribution width", "red blood cell distribution width",
                  "rdw-cv"),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "platelets", "Platelets", "lab", "10^3/uL",
        "How many platelets, the cells that help blood clot, are in the blood.",
        loinc=("777-3",),
        synonyms=("platelets", "platelet count", "plt", "plt count", "thrombocytes"),
        units=dict(COUNT_K),
        bands=(_b(150, 400, age_min=A18),),
        critical_low=10, critical_high=1000, critical_min_age=0.0,
        source="mp-plt; iowa-critical",
    ),
    LabDef(
        "mpv", "Platelet size (MPV)", "lab", "fL",
        "The average size of the platelets.",
        loinc=("32623-1",),
        synonyms=("mpv", "mean platelet volume"),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "neutrophils_abs", "Neutrophils (count)", "lab", "10^3/uL",
        "How many neutrophils, the white cells that fight bacteria first, are in the blood.",
        loinc=("751-8",),
        synonyms=("neutrophils abs", "abs neutrophils", "absolute neutrophil count", "anc",
                  "neutrophils", "neutrophil count", "segmented neutrophils abs", "neutrophils #",
                  "granulocytes abs"),
        units=dict(COUNT_K),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "neutrophils_pct", "Neutrophils (%)", "lab", "%",
        "The share of white blood cells that are neutrophils.",
        loinc=("770-8",),
        synonyms=("neutrophils pct", "neutrophils", "neutrophil percent", "segs", "neutrophils %",
                  "segmented neutrophils"),
        bands=(_b(40, 60, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "lymphocytes_abs", "Lymphocytes (count)", "lab", "10^3/uL",
        "How many lymphocytes, the white cells that fight viruses and make antibodies, are in the blood.",
        loinc=("731-0",),
        synonyms=("lymphocytes abs", "abs lymphocytes", "absolute lymphocyte count", "alc",
                  "lymphocytes", "lymphocyte count", "lymphs abs", "lymphocytes #"),
        units=dict(COUNT_K),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "lymphocytes_pct", "Lymphocytes (%)", "lab", "%",
        "The share of white blood cells that are lymphocytes.",
        loinc=("736-9",),
        synonyms=("lymphocytes pct", "lymphocytes", "lymphocyte percent", "lymphs", "lymphocytes %"),
        bands=(_b(20, 40, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "monocytes_abs", "Monocytes (count)", "lab", "10^3/uL",
        "How many monocytes, white cells that clean up germs and damaged cells, are in the blood.",
        loinc=("742-7",),
        synonyms=("monocytes abs", "abs monocytes", "absolute monocyte count", "monocytes",
                  "monocyte count", "monocytes #"),
        units=dict(COUNT_K),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "monocytes_pct", "Monocytes (%)", "lab", "%",
        "The share of white blood cells that are monocytes.",
        loinc=("5905-5",),
        synonyms=("monocytes pct", "monocytes", "monocyte percent", "monos", "monocytes %"),
        bands=(_b(2, 8, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "eosinophils_abs", "Eosinophils (count)", "lab", "10^3/uL",
        "How many eosinophils, white cells involved in allergies and parasites, are in the blood.",
        loinc=("711-2",),
        synonyms=("eosinophils abs", "abs eosinophils", "absolute eosinophil count", "aec",
                  "eosinophils", "eosinophil count", "eos abs", "eosinophils #"),
        units=dict(COUNT_K),
        bands=(_b(None, 0.49, text="Under 0.5 10^3/uL (under 500 cells/uL)"),),
        source="mp-eos",
    ),
    LabDef(
        "eosinophils_pct", "Eosinophils (%)", "lab", "%",
        "The share of white blood cells that are eosinophils.",
        loinc=("713-8",),
        synonyms=("eosinophils pct", "eosinophils", "eosinophil percent", "eos", "eosinophils %"),
        bands=(_b(1, 4, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "basophils_abs", "Basophils (count)", "lab", "10^3/uL",
        "How many basophils, a rare white cell involved in allergic reactions, are in the blood.",
        loinc=("704-7",),
        synonyms=("basophils abs", "abs basophils", "absolute basophil count", "basophils",
                  "basophil count", "basos abs", "basophils #"),
        units=dict(COUNT_K),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "basophils_pct", "Basophils (%)", "lab", "%",
        "The share of white blood cells that are basophils.",
        loinc=("706-2",),
        synonyms=("basophils pct", "basophils", "basophil percent", "basos", "basophils %"),
        bands=(_b(0.5, 1.0, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "bands_pct", "Band neutrophils (%)", "lab", "%",
        "The share of white blood cells that are young neutrophils, which rise with some infections.",
        synonyms=("bands", "band neutrophils", "bands pct", "band forms", "stabs"),
        bands=(_b(0, 3, age_min=A18),),
        source="mp-diff",
    ),
    LabDef(
        "reticulocytes_pct", "Reticulocytes (%)", "lab", "%",
        "The share of red blood cells that are brand new, which shows how fast the body is making them.",
        loinc=("17849-1",),
        synonyms=("reticulocytes", "reticulocyte count", "retic", "retic count", "reticulocytes pct"),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    # ------------------------------------------------------------ metabolic panel
    LabDef(
        "glucose", "Glucose", "lab", "mg/dL",
        "The amount of sugar in the blood at the time of the test.",
        loinc=("2345-7", "1558-6", "2339-0"),
        synonyms=("glucose", "blood glucose", "fasting glucose", "glucose fasting", "glucose random",
                  "random glucose", "fasting blood sugar", "blood sugar", "fbs", "fbg", "glu",
                  "glucose level", "fasting plasma glucose", "fpg"),
        units={"mmol/L": GLUCOSE_MMOL},
        bands=(_b(70, 99, text="70–99 mg/dL (fasting)",
                  note="For a fasting test. After eating, up to 125 mg/dL is usual. "
                       "100–125 fasting is the prediabetes range; 126 or higher on two "
                       "tests is the diabetes range."),),
        critical_low=50, critical_high=450, critical_min_age=MONTH,
        higher_is="neither",
        source="mp-glucose; iowa-critical",
    ),
    LabDef(
        "bun", "Urea nitrogen (BUN)", "lab", "mg/dL",
        "A waste product the kidneys clear from the blood.",
        loinc=("3094-0",),
        synonyms=("bun", "urea nitrogen", "blood urea nitrogen", "urea n", "urea nitrogen bun"),
        units={"mmol/L": UREA_N_MMOL},
        bands=(_b(6, 20, age_min=A18),),
        source="mp-bun",
    ),
    LabDef(
        "creatinine", "Creatinine", "lab", "mg/dL",
        "A waste product from muscles that the kidneys clear; it is used to judge kidney function.",
        loinc=("2160-0",),
        synonyms=("creatinine", "creat", "creatinine serum", "cr", "scr"),
        units={"umol/L": CREAT_UMOL},
        bands=(_b(0.7, 1.3, sex="male", age_min=A18), _b(0.5, 0.95, sex="female", age_min=A18)),
        source="mp-creat",
        note="Varies with body size and muscle mass; children's levels are lower.",
    ),
    LabDef(
        "egfr", "Kidney filtering rate (eGFR)", "lab", "mL/min/1.73m2",
        "An estimate of how well the kidneys filter the blood, worked out from creatinine.",
        loinc=("98979-8", "62238-1", "33914-3", "48642-3", "48643-1", "88293-6", "88294-4"),
        synonyms=("egfr", "gfr", "estimated gfr", "gfr estimated", "egfr ckd epi",
                  "glomerular filtration rate", "estimated glomerular filtration rate"),
        bands=(_b(60, None, age_min=A18, text="60 or higher",
                  note="Under 60 for three months or more can mean kidney disease. "
                       "Some sources call 90 or higher normal and 60–89 possibly early kidney "
                       "disease when there are other signs."),),
        higher_is="better",
        source="niddk-gfr",
    ),
    LabDef(
        "bun_creatinine_ratio", "BUN to creatinine ratio", "lab", "ratio",
        "Compares two kidney waste products; it can shift with fluid levels.",
        loinc=("3097-3",),
        synonyms=("bun creatinine ratio", "bun/creatinine ratio", "bun creat ratio",
                  "urea nitrogen creatinine ratio"),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "sodium", "Sodium", "lab", "mmol/L",
        "A salt in the blood that helps control fluid balance, nerves and muscles.",
        loinc=("2951-2", "2947-0"),
        synonyms=("sodium", "na", "sodium serum", "na+"),
        units={"mEq/L": 1.0},
        bands=(_b(135, 145),),
        critical_low=120, critical_high=160, critical_min_age=0.0,
        source="mp-na; iowa-critical",
    ),
    LabDef(
        "potassium", "Potassium", "lab", "mmol/L",
        "A salt in the blood that the heart and muscles need to work properly.",
        loinc=("2823-3", "6298-4"),
        synonyms=("potassium", "k", "k+", "potassium serum"),
        units={"mEq/L": 1.0},
        bands=(_b(3.7, 5.2, age_min=A18),),
        critical_low=2.8, critical_high=6.2, critical_min_age=16.0,
        source="mp-k; iowa-critical",
    ),
    LabDef(
        "chloride", "Chloride", "lab", "mmol/L",
        "A salt in the blood that works with sodium to keep fluids balanced.",
        loinc=("2075-0",),
        synonyms=("chloride", "cl", "cl-", "chloride serum"),
        units={"mEq/L": 1.0},
        bands=(_b(98, 107),),
        source="mp-cl",
    ),
    LabDef(
        "co2", "Carbon dioxide (bicarbonate)", "lab", "mmol/L",
        "Bicarbonate in the blood, which shows the body's acid balance.",
        loinc=("2028-9",),
        synonyms=("co2", "carbon dioxide", "carbon dioxide total", "total co2", "bicarbonate",
                  "hco3", "bicarb", "co2 content"),
        units={"mEq/L": 1.0},
        bands=(_b(23, 29),),
        critical_low=10, critical_high=50, critical_min_age=0.0,
        source="mp-co2; iowa-critical",
    ),
    LabDef(
        "anion_gap", "Anion gap", "lab", "mmol/L",
        "A number worked out from the blood salts that helps check the body's acid balance.",
        loinc=("33037-3", "1863-0"),
        synonyms=("anion gap", "ag", "anion gap calc"),
        units={"mEq/L": 1.0},
        source="loinc",
        note="Labs differ a lot in how they calculate it; use the range on the report.",
    ),
    LabDef(
        "calcium", "Calcium", "lab", "mg/dL",
        "Calcium in the blood, needed for bones, nerves, muscles and the heart.",
        loinc=("17861-6",),
        synonyms=("calcium", "ca", "calcium total", "total calcium", "calcium serum"),
        units={"mmol/L": CALCIUM_MMOL, "mEq/L": CALCIUM_MMOL / 2},
        bands=(_b(8.8, 10.3, age_min=A18),),
        critical_low=6.0, critical_high=13.0, critical_min_age=0.0,
        source="mp-ca; iowa-critical",
    ),
    LabDef(
        "calcium_ionized", "Calcium (ionized)", "lab", "mg/dL",
        "The active, free part of the calcium in the blood.",
        loinc=("1994-3",),
        synonyms=("ionized calcium", "calcium ionized", "ica", "ca ionized", "free calcium",
                  "calcium free"),
        units={"mmol/L": CALCIUM_MMOL},
        bands=(_b(4.8, 5.3, age_max=A18, note="Children"), _b(4.8, 5.6, age_min=A18)),
        critical_low=3.2, critical_high=5.9, critical_min_age=0.0,
        source="mp-ica; iowa-critical",
    ),
    LabDef(
        "total_protein", "Total protein", "lab", "g/dL",
        "All the protein in the blood, mostly albumin and antibodies.",
        loinc=("2885-2",),
        synonyms=("total protein", "protein total", "protein", "tp", "protein serum"),
        units=dict(GRAM_PER_L),
        bands=(_b(6.0, 8.3, age_min=A18),),
        source="mp-cmp",
    ),
    LabDef(
        "albumin", "Albumin", "lab", "g/dL",
        "The main protein made by the liver; it keeps fluid in the blood vessels.",
        loinc=("1751-7",),
        synonyms=("albumin", "alb", "albumin serum"),
        units=dict(GRAM_PER_L),
        bands=(_b(3.4, 5.4, age_min=A18),),
        source="mp-alb",
    ),
    LabDef(
        "globulin", "Globulin", "lab", "g/dL",
        "Proteins in the blood other than albumin, including antibodies.",
        loinc=("10834-0",),
        synonyms=("globulin", "globulin total", "total globulin", "glob"),
        units=dict(GRAM_PER_L),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "ag_ratio", "Albumin to globulin ratio", "lab", "ratio",
        "Compares the two main groups of blood proteins.",
        loinc=("1759-0",),
        synonyms=("a/g ratio", "ag ratio", "albumin globulin ratio", "albumin/globulin ratio"),
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "bilirubin_total", "Bilirubin (total)", "lab", "mg/dL",
        "A yellow substance made when old red blood cells break down; the liver clears it.",
        loinc=("1975-2",),
        synonyms=("bilirubin total", "total bilirubin", "bilirubin", "tbili", "t bili", "bili total"),
        units={"umol/L": BILI_UMOL},
        bands=(_b(0.1, 1.2, age_min=A18),),
        source="mp-bili",
        note="Newborns have their own ranges; ask the baby's doctor.",
    ),
    LabDef(
        "bilirubin_direct", "Bilirubin (direct)", "lab", "mg/dL",
        "The part of bilirubin the liver has already processed.",
        loinc=("1968-7",),
        synonyms=("bilirubin direct", "direct bilirubin", "conjugated bilirubin",
                  "bilirubin conjugated", "dbili", "d bili"),
        units={"umol/L": BILI_UMOL},
        bands=(_b(None, 0.29, age_min=A18, text="Under 0.3 mg/dL"),),
        source="mp-bili",
    ),
    LabDef(
        "alp", "Alkaline phosphatase (ALP)", "lab", "U/L",
        "An enzyme from the liver and bones.",
        loinc=("6768-6",),
        synonyms=("alkaline phosphatase", "alk phos", "alp", "alk phosphatase", "alkp",
                  "alkaline phosphatase total"),
        bands=(_b(40, 129, age_min=A18),),
        source="mp-alp",
        note="Much higher in growing children and teenagers, and in pregnancy; that is normal.",
    ),
    LabDef(
        "alt", "ALT (liver enzyme)", "lab", "U/L",
        "A liver enzyme that rises when liver cells are irritated or damaged.",
        loinc=("1742-6",),
        synonyms=("alt", "alt sgpt", "sgpt", "alanine aminotransferase", "alanine transaminase",
                  "alt (sgpt)"),
        bands=(_b(4, 36, age_min=A18),),
        source="mp-alt",
        note="Labs differ widely on the upper limit; the range on the report comes first.",
    ),
    LabDef(
        "ast", "AST (liver enzyme)", "lab", "U/L",
        "An enzyme found in the liver and muscles that rises when they are irritated or damaged.",
        loinc=("1920-8",),
        synonyms=("ast", "ast sgot", "sgot", "aspartate aminotransferase", "aspartate transaminase"),
        bands=(_b(8, 33, age_min=A18),),
        source="mp-ast",
    ),
    LabDef(
        "ggt", "GGT (liver enzyme)", "lab", "U/L",
        "A liver enzyme that can rise with liver or bile duct problems and with alcohol.",
        loinc=("2324-2",),
        synonyms=("ggt", "gamma glutamyl transferase", "gamma gt", "ggtp",
                  "gamma glutamyltransferase"),
        bands=(_b(5, 40, age_min=A18),),
        source="mp-ggt",
    ),
    # ------------------------------------------------------------ lipids
    LabDef(
        "cholesterol_total", "Total cholesterol", "lab", "mg/dL",
        "All the cholesterol carried in the blood.",
        loinc=("2093-3",),
        synonyms=("cholesterol", "total cholesterol", "cholesterol total", "chol", "tc",
                  "cholesterol serum"),
        units={"mmol/L": CHOL_MMOL},
        bands=(
            _b(None, 169, age_max=20, text="Under 170 mg/dL"),
            _b(None, 199, age_min=20, text="Under 200 mg/dL"),
        ),
        higher_is="worse",
        source="mp-lipids",
    ),
    LabDef(
        "ldl", "LDL cholesterol", "lab", "mg/dL",
        "The \"bad\" cholesterol that can build up in artery walls.",
        loinc=("13457-7", "2089-1", "18262-6", "69419-0"),
        synonyms=("ldl", "ldl cholesterol", "ldl c", "ldl chol", "ldl calc", "ldl direct",
                  "ldl cholesterol calc", "ldl chol calc", "ldl chol calc nih",
                  "low density lipoprotein", "ldl cholesterol direct"),
        units={"mmol/L": CHOL_MMOL},
        bands=(
            _b(None, 109, age_max=20, text="Under 110 mg/dL"),
            _b(None, 99, age_min=20, text="Under 100 mg/dL",
               note="Your doctor may set a lower goal for you, for example if you have "
                    "diabetes or heart disease."),
        ),
        higher_is="worse",
        source="mp-lipids",
    ),
    LabDef(
        "hdl", "HDL cholesterol", "lab", "mg/dL",
        "The \"good\" cholesterol that helps carry cholesterol away from the arteries.",
        loinc=("2085-9",),
        synonyms=("hdl", "hdl cholesterol", "hdl c", "hdl chol", "high density lipoprotein",
                  "hdl direct"),
        units={"mmol/L": CHOL_MMOL},
        bands=(
            _b(46, None, age_max=20, text="More than 45 mg/dL"),
            _b(40, None, sex="male", age_min=20, text="40 mg/dL or higher (60 or higher is best)"),
            _b(50, None, sex="female", age_min=20, text="50 mg/dL or higher (60 or higher is best)"),
        ),
        higher_is="better",
        source="mp-lipids; nhlbi-chol",
    ),
    LabDef(
        "triglycerides", "Triglycerides", "lab", "mg/dL",
        "A type of fat in the blood that rises after meals and with extra calories.",
        loinc=("2571-8",),
        synonyms=("triglycerides", "triglyceride", "trig", "trigs", "tg"),
        units={"mmol/L": TG_MMOL},
        bands=(_b(None, 149, age_min=A18, text="Under 150 mg/dL",
                  note="150–199 borderline high, 200–499 high, 500 or more very high."),),
        higher_is="worse",
        source="mp-tg",
    ),
    LabDef(
        "non_hdl", "Non-HDL cholesterol", "lab", "mg/dL",
        "All the cholesterol except the \"good\" HDL kind.",
        loinc=("43396-1",),
        synonyms=("non hdl cholesterol", "non hdl", "non hdl c", "cholesterol non hdl",
                  "nonhdl cholesterol"),
        units={"mmol/L": CHOL_MMOL},
        bands=(
            _b(None, 119, age_max=20, text="Under 120 mg/dL"),
            _b(None, 129, age_min=20, text="Under 130 mg/dL"),
        ),
        higher_is="worse",
        source="mp-lipids; nhlbi-chol",
    ),
    LabDef(
        "vldl", "VLDL cholesterol", "lab", "mg/dL",
        "Cholesterol carried by very-low-density particles, which also carry triglycerides.",
        loinc=("13458-5",),
        synonyms=("vldl", "vldl cholesterol", "vldl c", "vldl chol calc", "vldl cholesterol calc"),
        units={"mmol/L": CHOL_MMOL},
        bands=(_b(2, 30, age_min=A18),),
        higher_is="worse",
        source="mp-vldl",
    ),
    LabDef(
        "chol_hdl_ratio", "Cholesterol to HDL ratio", "lab", "ratio",
        "Total cholesterol divided by HDL; lower is better.",
        loinc=("9830-1",),
        synonyms=("chol hdl ratio", "cholesterol hdl ratio", "total cholesterol hdl ratio",
                  "chol/hdlc ratio", "tc hdl ratio", "chol hdlc ratio"),
        higher_is="worse",
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "apob", "Apolipoprotein B", "lab", "mg/dL",
        "Counts the particles that carry \"bad\" cholesterol.",
        loinc=("1884-6",),
        synonyms=("apolipoprotein b", "apo b", "apob", "apolipoprotein b100"),
        higher_is="worse",
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "lpa", "Lipoprotein(a)", "lab", "mg/dL",
        "An inherited type of cholesterol particle linked to heart disease.",
        loinc=("10835-7",),
        synonyms=("lipoprotein a", "lp a", "lpa", "lipoprotein little a"),
        higher_is="worse",
        source="loinc",
        note="Reported in mg/dL or nmol/L, which cannot be converted into each other; "
             "use the range on the report.",
    ),
    # ------------------------------------------------------------ blood sugar
    LabDef(
        "hba1c", "Hemoglobin A1c", "lab", "%",
        "Average blood sugar over the past 2 to 3 months.",
        loinc=("4548-4", "17856-6"),
        synonyms=("hemoglobin a1c", "hba1c", "a1c", "hb a1c", "hgb a1c", "glycated hemoglobin",
                  "glycohemoglobin", "glycosylated hemoglobin", "hemoglobin a1c total",
                  "a1c hemoglobin"),
        bands=(_b(None, 5.6, text="Under 5.7%",
                  note="5.7–6.4% is the prediabetes range; 6.5% or higher is the diabetes range. "
                       "People with diabetes often aim for under 7%, set with their doctor."),),
        higher_is="worse",
        source="mp-a1c; niddk-a1c",
    ),
    LabDef(
        "eag", "Estimated average glucose", "lab", "mg/dL",
        "Average blood sugar worked out from the A1c result.",
        loinc=("27353-2",),
        synonyms=("estimated average glucose", "eag", "est avg glucose", "estimated avg glucose",
                  "mean blood glucose"),
        units={"mmol/L": GLUCOSE_MMOL},
        higher_is="worse",
        source="loinc",
    ),
    LabDef(
        "insulin", "Insulin", "lab", "uIU/mL",
        "The hormone that moves sugar from the blood into the body's cells.",
        loinc=("20448-7",),
        synonyms=("insulin", "insulin fasting", "fasting insulin", "insulin serum"),
        units={"pmol/L": INSULIN_PMOL, "mIU/L": 1.0},
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    # ------------------------------------------------------------ thyroid
    LabDef(
        "tsh", "TSH (thyroid stimulating hormone)", "lab", "uIU/mL",
        "The brain's signal telling the thyroid how hard to work; high often means an underactive thyroid.",
        loinc=("3016-3", "11580-8"),
        synonyms=("tsh", "thyroid stimulating hormone", "thyrotropin", "tsh 3rd generation",
                  "tsh ultrasensitive", "tsh high sensitivity", "tsh reflex"),
        units={"mIU/L": 1.0},
        bands=(_b(0.4, 4.8, age_min=A18,
                  note="Some labs use a higher limit for older adults; pregnancy has its own range."),),
        source="mp-tsh",
    ),
    LabDef(
        "free_t4", "Free T4 (thyroid hormone)", "lab", "ng/dL",
        "The main thyroid hormone, the part free to act in the body.",
        loinc=("3024-7",),
        synonyms=("free t4", "t4 free", "ft4", "free thyroxine", "thyroxine free", "t4 free direct"),
        units={"pmol/L": T4_PMOL},
        bands=(_b(0.8, 1.9, age_min=A18),),
        source="mp-ft4",
    ),
    LabDef(
        "total_t4", "Total T4 (thyroid hormone)", "lab", "ug/dL",
        "All of the main thyroid hormone in the blood, bound and free.",
        loinc=("3026-2",),
        synonyms=("t4", "total t4", "t4 total", "thyroxine", "thyroxine total"),
        units={"nmol/L": T4_PMOL},
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "free_t3", "Free T3 (thyroid hormone)", "lab", "pg/mL",
        "The active thyroid hormone, the part free to act in the body.",
        loinc=("3051-0",),
        synonyms=("free t3", "t3 free", "ft3", "free triiodothyronine", "triiodothyronine free"),
        units={"pmol/L": FT3_PMOL, "pg/dL": 0.01},
        bands=(_b(2.1, 4.4, age_min=20),),
        source="mp-t3",
    ),
    LabDef(
        "total_t3", "Total T3 (thyroid hormone)", "lab", "ng/dL",
        "All of the active thyroid hormone in the blood, bound and free.",
        loinc=("3053-6",),
        synonyms=("t3", "total t3", "t3 total", "triiodothyronine", "triiodothyronine total"),
        units={"nmol/L": T3_NMOL},
        bands=(_b(78, 158, age_min=20),),
        source="mp-t3",
    ),
    LabDef(
        "tpo", "Thyroid peroxidase antibodies (TPO)", "lab", "IU/mL",
        "Antibodies against the thyroid, a sign of autoimmune thyroid disease.",
        loinc=("8099-4",),
        synonyms=("tpo", "tpo antibodies", "tpo ab", "thyroid peroxidase antibodies",
                  "thyroid peroxidase ab", "anti tpo", "thyroperoxidase antibody",
                  "antithyroid peroxidase"),
        higher_is="worse",
        source="mp-tpo",
        note="A negative result is normal; the cutoff depends on the lab.",
    ),
    # ------------------------------------------------------------ iron
    LabDef(
        "iron", "Iron", "lab", "ug/dL",
        "The amount of iron travelling in the blood right now.",
        loinc=("2498-4",),
        synonyms=("iron", "iron serum", "serum iron", "fe", "iron total"),
        units={"umol/L": IRON_UMOL},
        bands=(_b(59, 158, sex="male", age_min=A18), _b(37, 145, sex="female", age_min=A18)),
        source="mp-iron",
    ),
    LabDef(
        "tibc", "Iron binding capacity (TIBC)", "lab", "ug/dL",
        "How much iron the blood could carry; it rises when iron stores are low.",
        loinc=("2500-7",),
        synonyms=("tibc", "total iron binding capacity", "iron binding capacity", "iron binding cap"),
        units={"umol/L": IRON_UMOL},
        bands=(_b(171, 505, sex="male", age_min=A18), _b(149, 492, sex="female", age_min=A18)),
        source="mp-iron",
    ),
    LabDef(
        "ferritin", "Ferritin", "lab", "ng/mL",
        "The body's stored iron.",
        loinc=("2276-4",),
        synonyms=("ferritin", "ferritin serum"),
        units={"ug/L": 1.0},
        bands=(_b(30, 400, sex="male", age_min=A18), _b(13, 150, sex="female", age_min=A18)),
        source="mp-ferritin",
    ),
    LabDef(
        "transferrin_sat", "Iron saturation", "lab", "%",
        "How full the blood's iron carriers are.",
        loinc=("2502-3",),
        synonyms=("iron saturation", "transferrin saturation", "percent saturation", "tsat",
                  "iron sat", "iron percent saturation"),
        bands=(_b(20, 50, sex="male", age_min=A18), _b(15, 45, sex="female", age_min=A18)),
        source="mp-iron",
    ),
    # ------------------------------------------------------------ vitamins
    LabDef(
        "b12", "Vitamin B12", "lab", "pg/mL",
        "A vitamin needed for nerves and for making red blood cells.",
        loinc=("2132-9",),
        synonyms=("vitamin b12", "b12", "cobalamin", "vit b12", "vitamin b 12"),
        units={"pmol/L": B12_PMOL},
        bands=(_b(299, 1054, age_min=A18),),
        source="mp-b12",
    ),
    LabDef(
        "folate", "Folate", "lab", "ng/mL",
        "A B vitamin needed to make healthy cells, especially important in pregnancy.",
        loinc=("2284-8",),
        synonyms=("folate", "folic acid", "folate serum", "serum folate"),
        units={"nmol/L": FOLATE_NMOL},
        bands=(_b(2.7, 17.0, age_min=A18),),
        source="mp-folate",
    ),
    LabDef(
        "vitamin_d", "Vitamin D (25-hydroxy)", "lab", "ng/mL",
        "The body's vitamin D level, which matters for bones and muscles.",
        loinc=("62292-8", "1989-3", "14635-7"),
        synonyms=("vitamin d", "vitamin d 25 hydroxy", "25 hydroxy vitamin d", "25 oh vitamin d",
                  "vitamin d 25 oh", "25 hydroxyvitamin d", "vit d", "vitamin d total",
                  "25 oh d", "vitamin d 25 hydroxy total"),
        units={"nmol/L": VITD_NMOL},
        bands=(_b(30, 80, text="30–80 ng/mL",
                  note="Experts differ; some consider 20 ng/mL or more enough."),),
        source="mp-vitd",
    ),
    # ------------------------------------------------------------ minerals
    LabDef(
        "magnesium", "Magnesium", "lab", "mg/dL",
        "A mineral the body needs for muscles, nerves and heart rhythm.",
        loinc=("19123-9", "2601-3"),
        synonyms=("magnesium", "mg", "magnesium serum", "mag"),
        units={"mmol/L": MAG_MMOL, "mEq/L": MAG_MEQ},
        bands=(_b(1.7, 2.2, age_min=A18),),
        critical_low=1.0, critical_high=4.7, critical_min_age=0.0,
        source="mp-mg; iowa-critical",
    ),
    LabDef(
        "phosphorus", "Phosphorus", "lab", "mg/dL",
        "A mineral that works with calcium to build bones and teeth.",
        loinc=("2777-1",),
        synonyms=("phosphorus", "phosphate", "phos", "inorganic phosphorus", "phosphorus inorganic",
                  "po4"),
        units={"mmol/L": PHOS_MMOL},
        bands=(_b(4.0, 7.0, age_max=A18, note="Children"), _b(2.8, 4.5, age_min=A18)),
        source="mp-phos",
    ),
    LabDef(
        "uric_acid", "Uric acid", "lab", "mg/dL",
        "A waste product that can form crystals in joints (gout) when high.",
        loinc=("3084-1",),
        synonyms=("uric acid", "urate", "uric acid serum"),
        units={"umol/L": URATE_UMOL},
        bands=(_b(4.0, 8.6, sex="male", age_min=A18), _b(3.0, 7.1, sex="female", age_min=A18)),
        source="mp-urate",
    ),
    # ------------------------------------------------------------ inflammation
    LabDef(
        "crp", "C-reactive protein (CRP)", "lab", "mg/L",
        "A protein that rises with inflammation or infection anywhere in the body.",
        loinc=("1988-5",),
        synonyms=("crp", "c reactive protein", "c-reactive protein", "crp quant", "crp serum"),
        units={"mg/dL": 10.0},
        bands=(_b(None, 2.9, text="Under 3 mg/L (under 0.3 mg/dL) for most healthy adults"),),
        higher_is="worse",
        source="mp-crp",
        note="Labs set different cutoffs; the range on the report comes first.",
    ),
    LabDef(
        "hs_crp", "High-sensitivity CRP", "lab", "mg/L",
        "A sensitive test for low-level inflammation, used to judge heart risk.",
        loinc=("30522-7",),
        synonyms=("hs crp", "hscrp", "high sensitivity crp", "c reactive protein cardiac",
                  "cardio crp", "crp high sensitivity", "hs c reactive protein"),
        units={"mg/dL": 10.0},
        bands=(_b(None, 3.0, age_min=A18,
                  text="Under 1.0 mg/L lower heart risk; 1.0–3.0 average; over 3.0 higher",
                  note="Over 10 mg/L usually means an infection or other inflammation; "
                       "the test is repeated before judging heart risk."),),
        higher_is="worse",
        source="aha-cdc-hscrp",
    ),
    LabDef(
        "esr", "Sed rate (ESR)", "lab", "mm/h",
        "How fast red blood cells settle in a tube; it rises with inflammation.",
        loinc=("4537-7", "30341-2"),
        synonyms=("esr", "sed rate", "sedimentation rate", "erythrocyte sedimentation rate",
                  "westergren sed rate", "sed rate westergren"),
        bands=(
            _b(None, 2, age_max=MONTH, text="0–2 mm/h", note="Newborn"),
            _b(None, 13, age_min=MONTH, age_max=12, text="3–13 mm/h", note="Newborn to puberty"),
            _b(None, 14, sex="male", age_min=A18, age_max=50, text="Under 15 mm/h"),
            _b(None, 19, sex="male", age_min=50, text="Under 20 mm/h"),
            _b(None, 19, sex="female", age_min=A18, age_max=50, text="Under 20 mm/h"),
            _b(None, 29, sex="female", age_min=50, text="Under 30 mm/h"),
        ),
        higher_is="worse",
        source="mp-esr",
    ),
    # ------------------------------------------------------------ clotting
    LabDef(
        "pt", "Prothrombin time (PT)", "lab", "s",
        "How many seconds the blood takes to clot in one standard test.",
        loinc=("5902-2",),
        synonyms=("pt", "prothrombin time", "protime"),
        bands=(_b(11.0, 13.5, age_min=A18),),
        source="mp-pt",
    ),
    LabDef(
        "inr", "INR", "lab", "ratio",
        "A standard way of reporting clotting time; it is checked closely for people on warfarin.",
        loinc=("6301-6", "34714-6"),
        synonyms=("inr", "international normalized ratio", "pt inr", "inr pt"),
        bands=(_b(0.8, 1.1, age_min=A18,
                  note="For people taking warfarin the doctor usually aims for 2.0–3.0."),),
        critical_high=4.0, critical_min_age=0.0,
        source="mp-pt; iowa-critical",
    ),
    LabDef(
        "ptt", "Partial thromboplastin time (PTT)", "lab", "s",
        "How many seconds the blood takes to clot in a second standard test.",
        loinc=("14979-9", "3173-2"),
        synonyms=("ptt", "aptt", "partial thromboplastin time", "activated partial thromboplastin time",
                  "a ptt"),
        bands=(_b(25, 35, age_min=A18),),
        source="mp-ptt",
    ),
    LabDef(
        "fibrinogen", "Fibrinogen", "lab", "mg/dL",
        "A clotting protein made by the liver.",
        loinc=("3255-7",),
        synonyms=("fibrinogen", "fibrinogen activity"),
        units={"g/L": 100.0},
        critical_low=80, critical_min_age=0.0,
        source="iowa-critical",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "d_dimer", "D-dimer", "lab", "ug/mL FEU",
        "A protein fragment released when a blood clot breaks down.",
        loinc=("48065-7",),
        synonyms=("d dimer", "d-dimer", "ddimer", "d dimer quant", "fibrin d dimer"),
        higher_is="worse",
        source="loinc",
        note="Units and cutoffs differ between labs; use the range on the report.",
    ),
    LabDef(
        "cystatin_c", "Cystatin C", "lab", "mg/L",
        "A protein the kidneys filter; another way to estimate kidney function that depends less on muscle size.",
        synonyms=("cystatin c", "cystatin c serum", "cystatin"),
        source="mp-cystatin-c",
        note="Ranges differ between labs; use the range on the report.",
    ),
    # ------------------------------------------------------------ urine
    LabDef(
        "urine_sg", "Urine specific gravity", "lab", "ratio",
        "How concentrated the urine is.",
        loinc=("2965-2", "5811-5"),
        synonyms=("specific gravity", "urine specific gravity", "sp gr", "spec grav",
                  "specific gravity urine", "sg urine"),
        bands=(_b(1.005, 1.030),),
        source="mp-sg",
    ),
    LabDef(
        "urine_ph", "Urine pH", "lab", "pH",
        "How acidic the urine is.",
        loinc=("2756-5", "5803-2"),
        synonyms=("urine ph", "ph urine", "ph ua", "ua ph"),
        bands=(_b(4.6, 8.0),),
        source="mp-uph",
    ),
    LabDef(
        "uacr", "Urine albumin to creatinine ratio", "lab", "mg/g",
        "A small amount of protein (albumin) leaking into the urine, an early sign of kidney stress.",
        loinc=("9318-7", "14959-1", "32294-1"),
        synonyms=("albumin creatinine ratio", "urine albumin creatinine ratio", "uacr", "acr",
                  "microalbumin creatinine ratio", "microalbumin/creatinine ratio",
                  "albumin/creatinine ratio", "microalb creat ratio", "microalbumin creat ratio"),
        units={"mg/mmol": 8.84},  # 1 mg/mmol creatinine = 8.84 mg/g (113.12 g/mol)
        bands=(_b(None, 29, text="Under 30 mg/g"),),
        higher_is="worse",
        source="mp-uacr",
    ),
    # ------------------------------------------------------------ prostate
    LabDef(
        "psa", "PSA (prostate specific antigen)", "lab", "ng/mL",
        "A protein made by the prostate; it can rise with an enlarged, inflamed or cancerous prostate.",
        loinc=("2857-1",),
        synonyms=("psa", "prostate specific antigen", "psa total", "total psa", "psa screen",
                  "psa ultrasensitive"),
        units={"ug/L": 1.0},
        bands=(_b(None, 4.0, sex="male", text="4.0 ng/mL or under is the usual cutoff",
                  note="PSA rises with age; some doctors use 2.5 for younger men and 5 for older "
                       "men. Some prostate medicines lower it."),),
        higher_is="worse",
        source="nci-psa",
    ),
    LabDef(
        "psa_free", "PSA (free)", "lab", "ng/mL",
        "The part of PSA not bound to other proteins; used together with total PSA.",
        loinc=("10886-0",),
        synonyms=("free psa", "psa free", "psa free percent"),
        units={"ug/L": 1.0},
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    # ------------------------------------------------------------ pancreas
    LabDef(
        "amylase", "Amylase", "lab", "U/L",
        "An enzyme from the pancreas and salivary glands that helps digest starch.",
        loinc=("1798-8",),
        synonyms=("amylase", "amylase serum", "amylase total"),
        bands=(_b(40, 140, age_min=A18),),
        source="mp-amylase",
    ),
    LabDef(
        "lipase", "Lipase", "lab", "U/L",
        "An enzyme from the pancreas that helps digest fat.",
        loinc=("3040-3",),
        synonyms=("lipase", "lipase serum"),
        bands=(_b(None, 160, age_min=A18, text="0–160 U/L"),),
        higher_is="worse",
        source="mp-lipase",
    ),
    # ------------------------------------------------------------ muscle and heart
    LabDef(
        "ck", "Creatine kinase (CK)", "lab", "U/L",
        "An enzyme that leaks from muscles when they are strained or damaged.",
        loinc=("2157-6",),
        synonyms=("ck", "cpk", "creatine kinase", "creatine phosphokinase", "ck total", "total ck"),
        source="mp-ck",
        note="Rises after hard exercise. No range in U/L was verified; use the range on the report.",
    ),
    LabDef(
        "ldh", "LDH", "lab", "U/L",
        "An enzyme found in most body tissues; it rises when cells are damaged.",
        loinc=("2532-0", "14804-9"),
        synonyms=("ldh", "ld", "lactate dehydrogenase", "lactic dehydrogenase", "ldh total"),
        bands=(_b(125, 220, age_min=A18),),
        source="mp-ldh",
    ),
    LabDef(
        "troponin_i", "Troponin I", "lab", "ng/mL",
        "A heart muscle protein that leaks into the blood when the heart is damaged.",
        loinc=("10839-9",),
        synonyms=("troponin i", "troponin", "tni", "ctni", "cardiac troponin i", "troponin i cardiac"),
        units={"ng/L": 0.001, "pg/mL": 0.001},
        higher_is="worse",
        source="mp-troponin",
        note="Any value above the lab's cutoff needs a doctor's attention the same day; "
             "with chest pain, call emergency services.",
    ),
    LabDef(
        "troponin_i_hs", "Troponin I (high sensitivity)", "lab", "ng/L",
        "A sensitive test for a heart muscle protein that leaks into the blood when the heart is damaged.",
        loinc=("89579-7",),
        synonyms=("hs troponin i", "troponin i high sensitivity", "high sensitivity troponin i",
                  "hs tni", "hstni", "troponin i hs"),
        units={"pg/mL": 1.0, "ng/mL": 1000.0},
        higher_is="worse",
        source="mp-troponin",
        note="Any value above the lab's cutoff needs a doctor's attention the same day; "
             "with chest pain, call emergency services.",
    ),
    LabDef(
        "troponin_t", "Troponin T", "lab", "ng/mL",
        "A heart muscle protein that leaks into the blood when the heart is damaged.",
        loinc=("6598-7",),
        synonyms=("troponin t", "tnt", "ctnt", "cardiac troponin t", "troponin t cardiac"),
        units={"ng/L": 0.001, "pg/mL": 0.001},
        higher_is="worse",
        source="mp-troponin",
        note="Any value above the lab's cutoff needs a doctor's attention the same day; "
             "with chest pain, call emergency services.",
    ),
    LabDef(
        "troponin_t_hs", "Troponin T (high sensitivity)", "lab", "ng/L",
        "A sensitive test for a heart muscle protein that leaks into the blood when the heart is damaged.",
        loinc=("67151-1",),
        synonyms=("hs troponin t", "troponin t high sensitivity", "high sensitivity troponin t",
                  "hs tnt", "hstnt", "troponin t hs", "troponin t 5th gen", "troponin t gen 5"),
        units={"pg/mL": 1.0, "ng/mL": 1000.0},
        higher_is="worse",
        source="mp-troponin",
        note="Any value above the lab's cutoff needs a doctor's attention the same day; "
             "with chest pain, call emergency services.",
    ),
    LabDef(
        "bnp", "BNP", "lab", "pg/mL",
        "A hormone the heart releases when it is under strain; used to check for heart failure.",
        loinc=("30934-4",),
        synonyms=("bnp", "b type natriuretic peptide", "brain natriuretic peptide",
                  "natriuretic peptide b", "b natriuretic peptide"),
        units={"ng/L": 1.0},
        bands=(_b(None, 99, age_min=A18, text="Under 100 pg/mL",
                  note="Under 100 suggests heart failure is unlikely."),),
        higher_is="worse",
        source="mp-bnp",
    ),
    LabDef(
        "nt_probnp", "NT-proBNP", "lab", "pg/mL",
        "A heart strain hormone, related to BNP, used to check for heart failure.",
        loinc=("33762-6",),
        synonyms=("nt probnp", "nt-probnp", "ntprobnp", "pro bnp", "probnp",
                  "n terminal pro bnp", "nt pro bnp"),
        units={"ng/L": 1.0},
        higher_is="worse",
        source="loinc",
        note="The cutoff depends on age; use the range on the report.",
    ),
    # ------------------------------------------------------------ lead
    LabDef(
        "lead", "Lead (blood)", "lab", "ug/dL",
        "The amount of lead in the blood; no amount of lead is safe for children.",
        loinc=("5671-3", "77307-7"),
        synonyms=("lead", "blood lead", "lead blood", "lead venous", "pb", "lead level"),
        units={"umol/L": LEAD_UMOL},
        bands=(
            _b(None, 3.49, age_max=A18, text="Under 3.5 ug/dL (CDC blood lead reference value)"),
            _b(None, 9.9, age_min=A18, text="Under 10 ug/dL"),
        ),
        higher_is="worse",
        source="mp-lead",
    ),
    # ------------------------------------------------------------ hormones
    LabDef(
        "testosterone", "Testosterone", "lab", "ng/dL",
        "The main male sex hormone, also present at lower levels in women.",
        loinc=("2986-8",),
        synonyms=("testosterone", "testosterone total", "total testosterone", "testosterone serum",
                  "testosterone total ms"),
        units={"nmol/L": TESTO_NMOL},
        bands=(
            _b(249, 836, sex="male", age_min=17, age_max=50),
            _b(193, 740, sex="male", age_min=50),
            _b(8.4, 48.1, sex="female", age_min=17, age_max=50),
            _b(2.9, 40.1, sex="female", age_min=50),
        ),
        source="mp-testo",
    ),
    LabDef(
        "estradiol", "Estradiol", "lab", "pg/mL",
        "The main female sex hormone; levels swing through the menstrual cycle.",
        loinc=("2243-4",),
        synonyms=("estradiol", "e2", "estradiol e2", "estradiol serum", "oestradiol"),
        units={"pmol/L": E2_PMOL},
        bands=(_b(10, 50, sex="male", age_min=A18),),
        source="mp-e2",
        note="For women the range depends on the cycle and menopause (about 30–400 pg/mL "
             "before menopause, 0–30 after); use the range on the report.",
    ),
    LabDef(
        "cortisol", "Cortisol (morning)", "lab", "ug/dL",
        "The body's main stress hormone; it is highest in the morning.",
        loinc=("2143-6",),
        synonyms=("cortisol", "cortisol am", "am cortisol", "cortisol morning", "cortisol serum",
                  "cortisol total"),
        units={"nmol/L": CORTISOL_NMOL},
        bands=(_b(5, 25, age_min=A18, text="5–25 ug/dL at 8 in the morning",
                  note="Depends on the time of day the blood was taken."),),
        source="mp-cortisol",
    ),
    LabDef(
        "pth", "Parathyroid hormone (PTH)", "lab", "pg/mL",
        "The hormone that controls calcium levels in the blood.",
        loinc=("2731-8",),
        synonyms=("pth", "parathyroid hormone", "pth intact", "intact pth", "parathyrin"),
        units={"pmol/L": PTH_PMOL, "ng/L": 1.0},
        bands=(_b(10, 65, age_min=A18),),
        source="mp-pth",
    ),
    LabDef(
        "prolactin", "Prolactin", "lab", "ng/mL",
        "A hormone that makes breast milk; it can also be raised by some medicines.",
        loinc=("2842-3",),
        synonyms=("prolactin", "prl", "prolactin serum"),
        units={"ug/L": 1.0},
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "fsh", "FSH", "lab", "mIU/mL",
        "A hormone that drives the ovaries and testes; used to check fertility and menopause.",
        loinc=("15067-2",),
        synonyms=("fsh", "follicle stimulating hormone", "follitropin"),
        units={"IU/L": 1.0},
        source="loinc",
        note="Depends on sex, age and the menstrual cycle; use the range on the report.",
    ),
    LabDef(
        "lh", "LH", "lab", "mIU/mL",
        "A hormone that triggers ovulation and testosterone production.",
        loinc=("10501-5",),
        synonyms=("lh", "luteinizing hormone", "lutropin"),
        units={"IU/L": 1.0},
        source="loinc",
        note="Depends on sex, age and the menstrual cycle; use the range on the report.",
    ),
    LabDef(
        "dhea_s", "DHEA sulfate", "lab", "ug/dL",
        "A hormone from the adrenal glands that the body turns into sex hormones.",
        loinc=("2191-5",),
        synonyms=("dhea s", "dhea sulfate", "dheas", "dehydroepiandrosterone sulfate"),
        source="loinc",
        note="Depends strongly on age and sex; use the range on the report.",
    ),
    # ------------------------------------------------------------ other
    LabDef(
        "homocysteine", "Homocysteine", "lab", "umol/L",
        "An amino acid that rises when B12 or folate is low, and is linked to heart risk.",
        loinc=("13965-9",),
        synonyms=("homocysteine", "homocysteine total", "hcy"),
        higher_is="worse",
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    LabDef(
        "procalcitonin", "Procalcitonin", "lab", "ng/mL",
        "A protein that rises mainly with bacterial infections.",
        loinc=("33959-8",),
        synonyms=("procalcitonin", "pct procalcitonin"),
        units={"ug/L": 1.0},
        higher_is="worse",
        source="loinc",
        note="No public reference range was verified; use the range on the report.",
    ),
    # ------------------------------------------------------------ vitals
    LabDef(
        "bp_systolic", "Blood pressure (top number)", "vital", "mmHg",
        "The pressure in the arteries when the heart beats.",
        loinc=("8480-6",),
        synonyms=("systolic blood pressure", "systolic", "sbp", "bp systolic", "blood pressure systolic",
                  "systolic bp"),
        units={"mm[Hg]": 1.0},
        bands=(_b(None, 119, age_min=A18, text="Under 120 mmHg",
                  note="120–129 is elevated, 130–139 stage 1 high blood pressure, 140 or higher "
                       "stage 2. Over 180 is severe."),),
        critical_high=181, critical_min_age=A18,
        source="aha-bp",
        note="Children's blood pressure is judged by percentiles for age, sex and height.",
    ),
    LabDef(
        "bp_diastolic", "Blood pressure (bottom number)", "vital", "mmHg",
        "The pressure in the arteries between heartbeats.",
        loinc=("8462-4",),
        synonyms=("diastolic blood pressure", "diastolic", "dbp", "bp diastolic",
                  "blood pressure diastolic", "diastolic bp"),
        units={"mm[Hg]": 1.0},
        bands=(_b(None, 79, age_min=A18, text="Under 80 mmHg",
                  note="80–89 is stage 1 high blood pressure, 90 or higher stage 2. "
                       "Over 120 is severe."),),
        critical_high=121, critical_min_age=A18,
        source="aha-bp",
        note="Children's blood pressure is judged by percentiles for age, sex and height.",
    ),
    LabDef(
        "heart_rate", "Heart rate", "vital", "bpm",
        "How many times the heart beats in a minute.",
        loinc=("8867-4",),
        synonyms=("heart rate", "pulse", "pulse rate", "hr", "heart beat"),
        bands=(
            _b(70, 190, age_max=MONTH, note="Newborn, resting"),
            _b(80, 160, age_min=MONTH, age_max=1, note="Infant, resting"),
            _b(80, 130, age_min=1, age_max=3, note="Resting"),
            _b(80, 120, age_min=3, age_max=5, note="Resting"),
            _b(75, 115, age_min=5, age_max=7, note="Resting"),
            _b(70, 110, age_min=7, age_max=10, note="Resting"),
            _b(60, 100, age_min=10, note="Resting; well-trained athletes can be 40–60."),
        ),
        source="mp-pulse",
    ),
    LabDef(
        "resting_heart_rate", "Resting heart rate", "vital", "bpm",
        "The heart rate while sitting or lying quietly, as watches and phones record it.",
        loinc=("40443-4",),
        synonyms=("resting heart rate", "resting hr", "rhr", "heart rate resting"),
        bands=(
            _b(70, 190, age_max=MONTH),
            _b(80, 160, age_min=MONTH, age_max=1),
            _b(80, 130, age_min=1, age_max=3),
            _b(80, 120, age_min=3, age_max=5),
            _b(75, 115, age_min=5, age_max=7),
            _b(70, 110, age_min=7, age_max=10),
            _b(60, 100, age_min=10, note="Well-trained athletes can be 40–60."),
        ),
        source="mp-pulse",
    ),
    LabDef(
        "respiratory_rate", "Breathing rate", "vital", "breaths/min",
        "How many breaths are taken in a minute at rest.",
        loinc=("9279-1",),
        synonyms=("respiratory rate", "respiration rate", "respirations", "rr", "breathing rate",
                  "resp rate"),
        bands=(
            _b(30, 60, age_max=1, note="Infant"),
            _b(20, 30, age_min=1, age_max=3, note="Toddler"),
            _b(20, 25, age_min=3, age_max=6, note="Preschooler"),
            _b(14, 22, age_min=6, age_max=12, note="School age"),
            _b(12, 18, age_min=12, age_max=A18, note="Adolescent"),
            _b(12, 20, age_min=A18),
        ),
        source="openstax-resp",
        note="Age groups follow the usual life stages (toddler 1–3, preschool 3–6, school age "
             "6–12, adolescent 12–18).",
    ),
    LabDef(
        "temperature", "Body temperature", "vital", "°F",
        "How warm the body is; 100.4 °F (38 °C) or higher is a fever.",
        loinc=("8310-5",),
        synonyms=("body temperature", "temperature", "temp", "oral temperature", "body temp"),
        bands=(_b(95.0, 100.3, text="Under 100.4 °F (38 °C); usually around 98.6 °F (37 °C)",
                  note="100.4 °F (38 °C) or higher is a fever. In a baby under 3 months any fever "
                       "needs a doctor right away. Under 95 °F (35 °C) is an emergency."),),
        critical_low=94.9, critical_min_age=0.0,
        source="mp-fever; aap-fever; mp-hypothermia",
    ),
    LabDef(
        "spo2", "Blood oxygen (SpO2)", "vital", "%",
        "How much oxygen the blood is carrying, from a finger or watch sensor.",
        loinc=("59408-5", "2708-6"),
        synonyms=("oxygen saturation", "spo2", "o2 sat", "o2 saturation", "pulse ox", "pulse oximetry",
                  "blood oxygen", "sao2", "oxygen sat"),
        bands=(_b(95, 100, note="Can be somewhat lower with lung disease or at high altitude."),),
        source="mp-pulseox",
    ),
    LabDef(
        "weight", "Weight", "vital", "kg",
        "Body weight.",
        loinc=("29463-7",),
        synonyms=("weight", "body weight", "body mass", "wt"),
        units={"lb": LB_KG, "g": 0.001, "oz": LB_KG / 16},
        source="loinc",
    ),
    LabDef(
        "height", "Height", "vital", "cm",
        "Body height.",
        loinc=("8302-2",),
        synonyms=("height", "body height", "ht", "length", "stature"),
        units={"in": IN_CM, "m": 100.0, "ft": 12 * IN_CM},
        source="loinc",
    ),
    LabDef(
        "bmi", "Body mass index (BMI)", "vital", "kg/m2",
        "Weight compared with height.",
        loinc=("39156-5",),
        synonyms=("bmi", "body mass index"),
        bands=(_b(18.5, 24.9, age_min=20, text="18.5–24.9",
                  note="Under 18.5 underweight, 25–29.9 overweight, 30 or higher obesity. "
                       "Children and teens are judged by BMI percentile for age and sex."),),
        source="nhlbi-bmi",
    ),
    LabDef(
        "waist", "Waist size", "vital", "cm",
        "Waist measured around the belly.",
        loinc=("8280-0",),
        synonyms=("waist circumference", "waist", "waist size"),
        units={"in": IN_CM},
        source="loinc",
    ),
    LabDef(
        "head_circumference", "Head size", "vital", "cm",
        "Head measured around its widest part, tracked in babies and young children.",
        loinc=("9843-4",),
        synonyms=("head circumference", "head circ", "ofc", "occipital frontal circumference"),
        units={"in": IN_CM},
        source="loinc",
        note="Judged by growth-chart percentile for age and sex.",
    ),
    LabDef(
        "steps", "Steps", "vital", "steps",
        "Steps walked in a day.",
        loinc=("41950-7",),
        synonyms=("steps", "step count", "daily steps", "number of steps"),
        higher_is="better",
        source="loinc",
    ),
    LabDef(
        "sleep_hours", "Sleep", "vital", "h",
        "Hours of sleep in a night.",
        loinc=("93832-4",),
        synonyms=("sleep", "sleep duration", "sleep hours", "time asleep", "sleep analysis",
                  "hours of sleep"),
        units={"min": 1 / 60},
        source="loinc",
    ),
    LabDef(
        "hrv", "Heart rate variability", "vital", "ms",
        "How much the time between heartbeats varies; it differs a lot from person to person.",
        loinc=("80404-7",),
        synonyms=("heart rate variability", "hrv", "hrv sdnn", "heart rate variability sdnn", "sdnn"),
        source="loinc",
        note="No normal range; compare a person with their own past readings.",
    ),
    LabDef(
        "vo2_max", "Cardio fitness (VO2 max)", "vital", "mL/kg/min",
        "An estimate of how well the body uses oxygen during exercise.",
        synonyms=("vo2 max", "vo2max", "cardio fitness", "maximal oxygen consumption"),
        higher_is="better",
        source="loinc",
        note="No normal range here; it depends on age and sex.",
    ),
    LabDef(
        "glucose_meter", "Blood sugar (meter)", "vital", "mg/dL",
        "Blood sugar from a finger-prick meter or a sensor worn on the skin.",
        loinc=("41653-7",),
        synonyms=("glucose meter", "glucometer", "fingerstick glucose", "capillary glucose",
                  "poc glucose", "glucose poc", "point of care glucose", "cgm glucose",
                  "sensor glucose", "finger stick glucose"),
        units={"mmol/L": GLUCOSE_MMOL},
        critical_low=50, critical_high=450, critical_min_age=MONTH,
        source="iowa-critical; mp-glucose",
        note="Meters and sensors are less exact than a lab test from a vein.",
    ),
)


# ---------------------------------------------------------------- units

_UNIT_ALIASES: dict[str, str] = {
    # counts
    "10^3/ul": "10^3/uL", "10*3/ul": "10^3/uL", "x10e3/ul": "10^3/uL", "10e3/ul": "10^3/uL",
    "k/ul": "10^3/uL", "thou/ul": "10^3/uL", "10^3/mm3": "10^3/uL", "k/mm3": "10^3/uL",
    "x10(3)/ul": "10^3/uL", "x10^3/ul": "10^3/uL", "10(3)/ul": "10^3/uL", "thousand/ul": "10^3/uL",
    "10^9/l": "10^9/L", "10*9/l": "10^9/L", "x10e9/l": "10^9/L", "x10^9/l": "10^9/L",
    "10e9/l": "10^9/L", "giga/l": "10^9/L",
    "10^6/ul": "10^6/uL", "10*6/ul": "10^6/uL", "x10e6/ul": "10^6/uL", "x10^6/ul": "10^6/uL",
    "m/ul": "10^6/uL", "mil/ul": "10^6/uL", "million/ul": "10^6/uL", "10^6/mm3": "10^6/uL",
    "x10(6)/ul": "10^6/uL", "10e6/ul": "10^6/uL",
    "10^12/l": "10^12/L", "10*12/l": "10^12/L", "x10e12/l": "10^12/L", "x10^12/l": "10^12/L",
    "/ul": "/uL", "cells/ul": "/uL", "/mm3": "/uL", "cells/mm3": "/uL",
    # mass and moles per volume
    "mg/dl": "mg/dL", "g/dl": "g/dL", "ug/dl": "ug/dL", "ng/dl": "ng/dL", "pg/dl": "pg/dL",
    "ng/ml": "ng/mL", "pg/ml": "pg/mL", "ug/ml": "ug/mL", "ug/ml feu": "ug/mL FEU",
    "mg/l feu": "ug/mL FEU",
    "g/l": "g/L", "mg/l": "mg/L", "ug/l": "ug/L", "ng/l": "ng/L",
    "mmol/l": "mmol/L", "umol/l": "umol/L", "nmol/l": "nmol/L", "pmol/l": "pmol/L",
    "meq/l": "mEq/L", "mmol/mol": "mmol/mol", "mg/mmol": "mg/mmol",
    "mg/g": "mg/g", "mg/g creat": "mg/g", "mg/g{creat}": "mg/g", "mg/gcreat": "mg/g",
    "mg/g crt": "mg/g", "ug/mg creat": "mg/g", "ug/mg": "mg/g",
    # activity
    "u/l": "U/L", "iu/l": "U/L", "units/l": "U/L", "unit/l": "U/L",
    "miu/l": "mIU/L", "uiu/ml": "uIU/mL", "uu/ml": "uIU/mL", "uiu/l": "uIU/L",
    "miu/ml": "mIU/mL", "iu/ml": "IU/mL", "u/ml": "IU/mL", "units/ml": "IU/mL",
    "[iu]/ml": "IU/mL", "m[iu]/l": "mIU/L", "u[iu]/ml": "uIU/mL", "m[iu]/ml": "mIU/mL",
    "[iu]/l": "IU/L",
    # sizes and times
    "fl": "fL", "pg": "pg", "%": "%", "percent": "%", "l/l": "L/L",
    "s": "s", "sec": "s", "secs": "s", "second": "s", "seconds": "s",
    "mm/h": "mm/h", "mm/hr": "mm/h", "mm/hour": "mm/h",
    "ratio": "ratio", "{ratio}": "ratio", "{inr}": "ratio", "inr": "ratio", "index": "ratio",
    "ph": "pH", "[ph]": "pH",
    "ml/min/1.73m²": "mL/min/1.73m2", "ml/min/1.73m2": "mL/min/1.73m2", "ml/min/1.73m^2": "mL/min/1.73m2",
    "ml/min/{1.73_m2}": "mL/min/1.73m2", "ml/min/1.73sqm": "mL/min/1.73m2",
    "ml/min/1.73": "mL/min/1.73m2", "ml/min": "mL/min/1.73m2",
    # vitals
    "mmhg": "mmHg", "mm[hg]": "mmHg", "mm hg": "mmHg",
    "bpm": "bpm", "/min": "bpm", "beats/min": "bpm", "{beats}/min": "bpm", "count/min": "bpm",
    "beats/minute": "bpm",
    "breaths/min": "breaths/min", "{breaths}/min": "breaths/min", "breaths/minute": "breaths/min",
    "°f": "°F", "degf": "°F", "[degf]": "°F", "f": "°F", "deg f": "°F", "fahrenheit": "°F",
    "°c": "°C", "degc": "°C", "cel": "°C", "c": "°C", "deg c": "°C", "celsius": "°C",
    "kg": "kg", "lb": "lb", "lbs": "lb", "[lb_av]": "lb", "pounds": "lb", "g": "g", "oz": "oz",
    "[oz_av]": "oz",
    "cm": "cm", "in": "in", "[in_i]": "in", "inches": "in", "m": "m", "ft": "ft", "[ft_i]": "ft",
    "kg/m2": "kg/m2", "kg/m^2": "kg/m2",
    "steps": "steps", "{steps}": "steps", "count": "steps", "{count}": "steps",
    "h": "h", "hr": "h", "hrs": "h", "hours": "h", "min": "min", "minutes": "min",
    "ms": "ms", "msec": "ms",
    "ml/kg/min": "mL/kg/min", "ml/(kg.min)": "mL/kg/min",
    "ug/dl feu": "ug/mL FEU",
}


def normalise_unit(unit: str | None) -> str:
    """A unit spelled one consistent way: ``"mg/dl"`` → ``"mg/dL"``, ``"K/uL"`` → ``"10^3/uL"``.

    Unknown units come back trimmed but otherwise unchanged (with µ/mc written as u)."""
    if unit is None:
        return ""
    u = unit.strip()
    if not u:
        return ""
    u = u.replace("µ", "u").replace("μ", "u").replace("×", "x")
    low = re.sub(r"\s+", " ", u.lower())
    low = low.replace("mcg", "ug").replace("mcl", "ul").replace("mcmol", "umol")
    if low in _UNIT_ALIASES:
        return _UNIT_ALIASES[low]
    compact = low.replace(" ", "")
    if compact in _UNIT_ALIASES:
        return _UNIT_ALIASES[compact]
    return u


# ---------------------------------------------------------------- lookups

def _with_children(table: tuple[LabDef, ...]) -> tuple[LabDef, ...]:
    """Add the cited children's bands (labs_children.py) to the table.

    For these tests the table's own bands under 18 are replaced, except a first-month band
    already in the table (hemoglobin and hematocrit keep MedlinePlus's newborn band, which
    the children's source disagrees with). Adult bands (18 and over) are kept as they are.
    Bands of one sex-specific age group keep both sexes; the age a band covers is from its
    start (inclusive) to its end (exclusive)."""
    from dataclasses import replace

    from medika.knowledge.labs_children import CHILD_BANDS

    out = []
    for d in table:
        spec = CHILD_BANDS.get(d.key)
        if spec is None:
            out.append(d)
            continue
        source, rows, note = spec
        keep_newborn = d.key in ("hemoglobin", "hematocrit")
        kept = [b for b in d.bands if b.age_min >= A18 or (
            keep_newborn and b.age_max is not None and b.age_max <= MONTH)]
        start = max((b.age_max for b in kept if b.age_max is not None and b.age_max <= MONTH),
                    default=0.0)
        child = []
        for lo_age, hi_age, sex, low, high in rows:
            lo_age = max(float(lo_age), start) if keep_newborn else float(lo_age)
            hi_age = min(float(hi_age), A18)
            if hi_age <= lo_age:
                continue
            child.append(Band(low, high, sex=sex, age_min=lo_age, age_max=hi_age, note=note))
        if d.key in ("vitamin_d", "sodium"):
            # These had one all-ages band: it now applies from 18 only.
            kept = [b if b.age_min >= A18 else replace(b, age_min=A18) for b in kept or
                    [b for b in d.bands if b.age_max is None]]
        sources = d.source + ("; " if d.source else "") + source
        out.append(replace(d, bands=tuple(child) + tuple(kept), source=sources))
    return tuple(out)


LABS = _with_children(LABS)
_BY_KEY: dict[str, LabDef] = {d.key: d for d in LABS}
_BY_LOINC: dict[str, LabDef] = {}
for _d in LABS:
    for _c in _d.loinc:
        _BY_LOINC[_c] = _d


def get(key: str) -> LabDef | None:
    return _BY_KEY.get(key)


def _accepted_units(d: LabDef) -> set[str]:
    return {normalise_unit(d.unit)} | {normalise_unit(u) for u in d.units} | {
        normalise_unit(u) for (k, u) in _AFFINE if k == d.key
    }


_ACCEPTS: dict[str, set[str]] = {d.key: _accepted_units(d) for d in LABS}

# Title normalisation for canonical(): lower case, punctuation to spaces, drop noise words,
# canonicalise common abbreviations, then sort the tokens so word order does not matter.
_NOISE = {
    "serum", "plasma", "ser", "plas", "sp", "blood", "bld", "whole", "level",
    "levels", "test", "value", "result", "results", "calc", "calculated", "calculation",
    "venous", "quant", "quantitative", "measured", "lab", "panel", "the", "of", "in", "by",
    "nih", "equation", "martin", "hopkins", "sampson", "friedewald", "conc", "concentration",
    "automated", "count", "auto", "cmp", "bmp", "cbc", "with", "w", "diff", "screen", "cal",
    "random",
}
_TOKEN_MAP = {
    "absolute": "abs", "cholesterol": "chol", "platelet": "platelets", "plt": "platelets",
    "neutrophil": "neutrophils", "neut": "neutrophils", "neuts": "neutrophils",
    "neutro": "neutrophils", "lymph": "lymphocytes", "lymphs": "lymphocytes",
    "lymphocyte": "lymphocytes", "lym": "lymphocytes", "mono": "monocytes", "monos": "monocytes",
    "monocyte": "monocytes", "eos": "eosinophils", "eosinophil": "eosinophils",
    "eosin": "eosinophils", "baso": "basophils", "basos": "basophils", "basophil": "basophils",
    "percent": "pct", "percentage": "pct", "triglyceride": "triglycerides", "trig": "triglycerides",
    "trigs": "triglycerides", "hgb": "hemoglobin", "haemoglobin": "hemoglobin",
    "hct": "hematocrit", "haematocrit": "hematocrit", "bili": "bilirubin",
    "reticulocyte": "reticulocytes",
}
_REJECT = {
    "comment", "comments", "interpretation", "interp", "note", "notes", "specimen", "source",
    "method", "narrative", "reference", "see", "pdf", "report", "status", "collection",
    "collected", "received", "fasting status", "performing", "site", "risk", "category",
    "percentile", "percentiles", "centile", "zscore",  # "BMI percentile" is not the BMI
}
_OTHER_SPECIMEN = {
    "urine", "ur", "ua", "u", "csf", "fluid", "pleural", "peritoneal", "synovial", "stool",
    "feces", "fecal", "24h", "24hr", "timed", "saliva", "salivary", "sweat",
}
_URINE_KEYS = {"urine_sg", "urine_ph", "uacr"}


def _tokens(text: str) -> list[str]:
    t = text.lower().replace("%", " pct ").replace("#", " abs ").replace("+", " ")
    t = t.replace("µ", "u").replace("μ", "u")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    out = []
    for tok in t.split():
        tok = _TOKEN_MAP.get(tok, tok)
        if tok in _NOISE:
            continue
        out.append(tok)
    return out


def _norm_key(text: str) -> str:
    return " ".join(sorted(_tokens(text)))


_INDEX: dict[str, list[LabDef]] = {}
for _d in LABS:
    for _s in {_d.key.replace("_", " "), _d.name, *_d.synonyms}:
        _k = _norm_key(_s)
        if _k:
            bucket = _INDEX.setdefault(_k, [])
            if _d not in bucket:
                bucket.append(_d)

_LDL_EXCLUDE = {
    "vldl", "ratio", "particle", "particles", "p", "number", "small", "medium", "large",
    "pattern", "size", "peak", "subclass", "hdl",
}

# Families that printed titles spell too many ways for a synonym list.
_FAMILIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(e ?gfr|glomerular filtration)\b"), "egfr"),
    (re.compile(r"\b(non ?hdl)\b"), "non_hdl"),
    (re.compile(r"\b(estimated average glucose|eag|est avg glucose)\b"), "eag"),
    (re.compile(r"\b(hb ?a1c|hgb ?a1c|a1c|glycohemoglobin|glycated hemoglobin|"
                r"glycosylated hemoglobin)\b"), "hba1c"),
    (re.compile(r"\bvitamin d\b.*\b25\b|\b25\b.*\bvitamin d\b|\b25 ?oh\b.*\bd\b"), "vitamin_d"),
)


# Printed titles the token index cannot place on its own (noise words like "count" and
# "concentration" are dropped there), mapped by their whole normalised text. Added from the
# vault builder's old title list, 2026-12-07.
_EXACT_TITLES: dict[str, str] = {
    "t chol hdl ratio": "chol_hdl_ratio",
    "mean corpuscular hemoglobin": "mch",
    "mean cell hemoglobin": "mch",
    "mean corpuscular hemoglobin concentration": "mchc",
    "mean cell hemoglobin concentration": "mchc",
    "neutrophil count": "neutrophils_abs",
    "neutrophils count": "neutrophils_abs",
    "lymphocyte count": "lymphocytes_abs",
    "lymphocytes count": "lymphocytes_abs",
    "thyroxine t4 free direct": "free_t4",
    "t4 free direct": "free_t4",
    "vitamin d3 25 hydroxy": "vitamin_d",
    "25 hydroxy vitamin d3": "vitamin_d",
    "calcidiol": "vitamin_d",
    "cyanocobalamin": "b12",
    "sed rate by modified westergren": "esr",
    "sp gravity": "urine_sg",
    "heart rate average": "heart_rate",
    "resting pulse": "resting_heart_rate",
}


def _exact(title: str, unit: str | None) -> LabDef | None:
    key = _EXACT_TITLES.get(re.sub(r"[^a-z0-9]+", " ", title.lower()).strip())
    if key is None:
        return None
    d = _BY_KEY[key]
    if unit and (normalise_unit(unit) not in _ACCEPTS[d.key]
                 or (key.endswith("_abs") and normalise_unit(unit) == "%")):
        return None
    return d


def canonical(title: str | None, code: str | None = None, unit: str | None = None) -> LabDef | None:
    """The table entry a printed lab line refers to, or None when unsure.

    A LOINC ``code`` wins. Otherwise the ``title`` is matched after normalising case,
    punctuation, word order and noise ("serum", "(calc)", "NIH"...). ``unit`` only
    disambiguates (Neutrophils in % vs cells) and vetoes a match whose unit cannot be
    converted.
    """
    if code:
        d = _BY_LOINC.get(code.strip())
        if d is not None:
            return d
    if not title or not title.strip():
        return None
    exact = _exact(title, unit)
    if exact is not None:
        return exact
    raw = title.lower()
    toks = _tokens(title)
    if not toks:
        return None
    joined = " ".join(toks)
    if any(t in _REJECT for t in toks) or "fasting status" in raw:
        return None
    nunit = normalise_unit(unit) if unit else ""
    urine = any(t in _OTHER_SPECIMEN for t in toks)

    candidates = list(_INDEX.get(" ".join(sorted(toks)), ()))
    if not candidates:
        stripped = [t for t in toks if t not in _OTHER_SPECIMEN and t != "total"]
        if stripped != toks and stripped:
            candidates = list(_INDEX.get(" ".join(sorted(stripped)), ()))
    if not candidates:
        spaced = " " + joined + " "
        for pattern, key in _FAMILIES:
            if pattern.search(spaced):
                if key == "hba1c" and ("eag" in toks or "estimated" in toks):
                    continue
                candidates = [_BY_KEY[key]]
                break
    if not candidates:
        # LDL and HDL show up with many suffixes ("LDL CHOL CALC (NIH)", "HDL-C Direct").
        if "ldl" in toks and not _LDL_EXCLUDE.intersection(toks):
            candidates = [_BY_KEY["ldl"]]
        elif "hdl" in toks and "ratio" not in toks and "non" not in toks:
            candidates = [_BY_KEY["hdl"]]
    if not candidates and "(" in title:
        # "Sed Rate (ESR)", "Thyroid Peroxidase (TPO) Ab": try the words outside the brackets
        # and each bracketed part alone; accept only if they agree on one entry.
        outside = re.sub(r"\([^)]*\)", " ", title)
        inside = re.findall(r"\(([^)]*)\)", title)
        found = {
            d.key
            for part in [outside, *inside]
            for d in _INDEX.get(_norm_key(part), ())
        }
        if len(found) == 1:
            candidates = [_BY_KEY[found.pop()]]
    if not candidates:
        return None

    # Specimen: a urine/CSF/fluid line is not the blood test with the same name.
    if urine:
        candidates = [d for d in candidates if d.key in _URINE_KEYS]
    elif any(d.key in _URINE_KEYS for d in candidates) and "urine_sg" not in {
        d.key for d in candidates
    }:
        # "pH" alone could be blood gas or urine: unsure.
        candidates = [d for d in candidates if d.key not in _URINE_KEYS or d.key == "uacr"]
    if not candidates:
        return None

    if nunit:
        fitting = [d for d in candidates if nunit in _ACCEPTS[d.key]]
        if not fitting:
            return None
        candidates = fitting
    if len(candidates) == 1:
        return candidates[0]
    return None


# ---------------------------------------------------------------- ranges and flags


def _fmt(x: float) -> str:
    return f"{x:g}"


def _band_text(b: Band, unit: str) -> str:
    if b.text:
        return b.text
    if b.low is not None and b.high is not None:
        return f"{_fmt(b.low)}–{_fmt(b.high)} {unit}".strip()
    if b.high is not None:
        return f"Up to {_fmt(b.high)} {unit}".strip()
    if b.low is not None:
        return f"{_fmt(b.low)} {unit} or higher".strip()
    return ""


def _age_ok(b: Band, age: float) -> bool:
    return age >= b.age_min and (b.age_max is None or age < b.age_max)


def reference_range(key: str, age: float | None = None, sex: str | None = None) -> Range | None:
    """The table's reference range for this age (years) and sex, or None.

    Age unknown: adult bands. Sex unknown (or other) where the range differs by sex:
    the span covering both, so nothing is flagged that would be normal for either.
    """
    d = _BY_KEY.get(key)
    if d is None or not d.bands:
        return None
    a = ADULT_AGE if age is None else float(age)
    fits = [b for b in d.bands if _age_ok(b, a)]
    if not fits:
        return None
    s = sex if sex in ("female", "male") else None
    chosen: Band | None = None
    if s is not None:
        chosen = next((b for b in fits if b.sex == s), None)
    if chosen is None:
        chosen = next((b for b in fits if b.sex is None), None)
    if chosen is not None:
        return Range(chosen.low, chosen.high, d.unit, _band_text(chosen, d.unit), d.source,
                     chosen.note or d.note)
    # Only sex-specific bands and sex unknown: the envelope of both.
    lows = [b.low for b in fits]
    highs = [b.high for b in fits]
    low = None if any(x is None for x in lows) else min(lows)  # type: ignore[type-var]
    high = None if any(x is None for x in highs) else max(highs)  # type: ignore[type-var]
    env = Band(low, high)
    text = _band_text(env, d.unit) + (" (differs for boys and girls)" if a < A18
                                       else " (differs for men and women)")
    return Range(low, high, d.unit, text, d.source, d.note)


def _to_canonical(d: LabDef, value: float, unit: str) -> float:
    nu = normalise_unit(unit)
    if not nu or nu == normalise_unit(d.unit):
        return value
    for other, factor in d.units.items():
        if normalise_unit(other) == nu:
            return value * factor
    aff = _AFFINE.get((d.key, nu))
    if aff is not None:
        return aff[0] * value + aff[1]
    raise ValueError(f"cannot convert {unit!r} for {d.key}")


def _from_canonical(d: LabDef, value: float, unit: str) -> float:
    nu = normalise_unit(unit)
    if not nu or nu == normalise_unit(d.unit):
        return value
    for other, factor in d.units.items():
        if normalise_unit(other) == nu:
            return value / factor
    aff = _AFFINE.get((d.key, nu))
    if aff is not None:
        return (value - aff[1]) / aff[0]
    raise ValueError(f"cannot convert to {unit!r} for {d.key}")


def convert(value: float, from_unit: str, to_unit: str, key: str) -> float:
    """Convert ``value`` between two units this lab is reported in. ValueError if not possible."""
    d = _BY_KEY.get(key)
    if d is None:
        if normalise_unit(from_unit) == normalise_unit(to_unit):
            return value
        raise ValueError(f"unknown lab {key!r}")
    return _from_canonical(d, _to_canonical(d, value, from_unit), to_unit)


def flag(
    key: str | None,
    value: float | None,
    unit: str | None = None,
    *,
    age: float | None = None,
    sex: str | None = None,
    ref_low: float | None = None,
    ref_high: float | None = None,
) -> str | None:
    """``"low" | "high" | "critical_low" | "critical_high" | "normal"`` or None.

    Critical thresholds from the table come first. Then the range printed on the report
    (``ref_low``/``ref_high``, in ``unit``) is preferred over the table. None when nothing
    applies.
    """
    if value is None:
        return None
    d = _BY_KEY.get(key) if key else None
    canon: float | None = None
    if d is not None:
        try:
            canon = _to_canonical(d, float(value), unit or "")
        except ValueError:
            canon = None
    if d is not None and canon is not None and (age is None or age >= d.critical_min_age):
        if d.critical_low is not None and canon <= d.critical_low:
            return "critical_low"
        if d.critical_high is not None and canon >= d.critical_high:
            return "critical_high"
    if ref_low is not None or ref_high is not None:
        if ref_low is not None and value < ref_low:
            return "low"
        if ref_high is not None and value > ref_high:
            return "high"
        return "normal"
    if d is not None and canon is not None:
        r = reference_range(d.key, age, sex)
        if r is not None:
            if _active_low_pulse(d.key, canon, age):
                return "normal"  # see range_note(): common in active people
            if r.low is not None and canon < r.low:
                return "low"
            if r.high is not None and canon > r.high:
                return "high"
            return "normal"
    return None


# MedlinePlus "Pulse" (mp-pulse): adults 60 to 100; "well-trained athletes" 40 to 60.
# A resting pulse of 50 to 59 in an adult is shown as a gentle note, not a flag.
ACTIVE_PULSE_NOTE = "A little below the usual range, common in active people."


def _active_low_pulse(key: str, value: float, age: float | None) -> bool:
    return key in ("heart_rate", "resting_heart_rate") and 50 <= value < 60 and (
        age is None or age >= 18)


def range_note(key: str | None, value: float | None, unit: str | None = None, *,
               age: float | None = None) -> str | None:
    """A plain-words note to show instead of a flag, when the source supports one."""
    d = _BY_KEY.get(key) if key else None
    if d is None or value is None:
        return None
    try:
        canon = _to_canonical(d, float(value), unit or "")
    except ValueError:
        return None
    if _active_low_pulse(d.key, canon, age):
        return ACTIVE_PULSE_NOTE
    return None


# ---------------------------------------------------------------- display (one name table)

# Friendlier names than the reference table's where a lab abbreviation leads.
_DISPLAY_NAMES: dict[str, str] = {
    "bun": "Kidney waste (BUN)",
    "uacr": "Urine protein ratio (UACR)",
    "bun_creatinine_ratio": "Kidney waste ratio (BUN to creatinine)",
    "co2": "Bicarbonate (CO2)",
    "ldh": "LDH (tissue enzyme)",
    "inr": "Blood clotting time (INR)",
    "bnp": "BNP (heart strain)",
    "nt_probnp": "NT-proBNP (heart strain)",
    "ck": "Muscle enzyme (CK)",
    "eag": "Average blood sugar (eAG)",
    "glucose_meter": "Blood sugar",
}

# A home reading of something a lab also measures: keep the plain home name.
_HOME_KEYS = {"glucose": "glucose_meter", "hba1c": "hba1c"}

_DISPLAY_UNITS: dict[str, str] = {
    "10^3/uL": "thousand/µL",
    "10^6/uL": "million/µL",
    "10^9/L": "billion/L",
    "10^12/L": "trillion/L",
    "/uL": "/µL",
    "ug/dL": "µg/dL",
    "ug/L": "µg/L",
    "ug/mL FEU": "µg/mL FEU",
    "ug/mL": "µg/mL",
    "umol/L": "µmol/L",
    "uIU/mL": "µIU/mL",
    "mL/min/1.73m2": "mL/min/1.73 m²",
    "kg/m2": "kg/m²",
    "mm/h": "mm/hr",
    "s": "sec",
    "h": "hours",
    "ratio": "",
    # Tests with no unit: "Urine pH 6", not "6 pH"; "1.025", not "1.025 ratio" (QA pass 5).
    "pH": "",
    "pH units": "",
    "1": "",
    "{index}": "",
    "sg": "",
    "SG": "",
    "unitless": "",
    "no unit": "",
}


def display_name(key: str) -> str | None:
    d = _BY_KEY.get(key)
    return None if d is None else _DISPLAY_NAMES.get(key, d.name)


def display_unit(unit: str | None) -> str:
    """A unit as people read it: "10^3/uL" → "thousand/µL", "ug/dL" → "µg/dL"."""
    if not unit:
        return ""
    u = normalise_unit(unit)
    return _DISPLAY_UNITS.get(u, u)


@dataclass(frozen=True)
class Display:
    key: str | None
    name: str
    unit: str


def display(title: str | None, code: str | None = None, unit: str | None = None,
            kind: str | None = None) -> Display:
    """The one display name and unit for a printed lab or measurement, everywhere in the app
    (Today, Health, answers, briefs). Unknown tests keep their printed title. ``kind`` "vital"
    (home readings: a hand-entered "Blood sugar") keeps the plain home name."""
    raw = (title or "").strip()
    if re.search(r"\b(?:percentile|centile)s?\b", raw, re.I):
        # "BMI percentile": a rank among children of the same age, not a BMI in %.
        name = re.sub(r"[-_]+", " ", raw)
        name = name[:1].upper() + name[1:]
        return Display(key=None, name=name, unit="percentile")
    d = canonical(title, code, unit)
    if d is not None and kind == "vital" and d.kind == "lab" and d.key in _HOME_KEYS:
        d = _BY_KEY[_HOME_KEYS[d.key]]
    name = (display_name(d.key) if d else None) or (title or "").strip()
    return Display(key=d.key if d else None, name=name, unit=display_unit(unit or (d.unit if d else "")))


def describe_direction(key: str, old: float, new: float) -> str:
    """Plain words for a change: ``"lower (better)"``, ``"higher"``, ``"about the same"``.

    Within 3% of the old value counts as about the same.
    """
    if old == new:
        return "about the same"
    base = abs(old) if old else abs(new)
    if base and abs(new - old) / base < 0.03:
        return "about the same"
    word = "higher" if new > old else "lower"
    d = _BY_KEY.get(key)
    if d is None or d.higher_is == "neither":
        return word
    good = (word == "higher") == (d.higher_is == "better")
    return f"{word} ({'better' if good else 'worse'})"


__all__ = [
    "LABS", "Band", "LabDef", "Range", "canonical", "convert", "describe_direction", "flag",
    "get", "normalise_unit", "reference_range",
]
