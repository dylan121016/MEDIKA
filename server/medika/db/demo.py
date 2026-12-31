"""A believable fictional family for screenshots, demos and manual testing. Owner: vault.

``seed(vault)`` adds the Rivera household (every name, number and place is invented):

- **Elena Rivera**, 38: low iron and low vitamin D, both treated and improving.
- **Daniel Rivera**, 41: LDL cholesterol rising for two years, then improving on
  atorvastatin; HbA1c drifting into the prediabetes range and coming back down.
- **Lucy Rivera**, 9: mild asthma, a peanut allergy, childhood vaccines, growth checks.
- **Rosa Delgado**, 72 (Elena's mother): high blood pressure, chronic kidney disease stage
  3a (eGFR from her creatinine with the brain's own CKD-EPI 2021 calculator and her age in
  whole years, as labs do, so MEDIKA's numbers always agree), mild anaemia, several medicines.

Three and a half years of labs, measurements, medicines, conditions, allergies,
immunizations, encounters and visits, with dates counted back from today. For the README
screenshots it also has: real public-domain or CC0 scans with short fictional reports
(Rosa: head CT and chest X-ray; Daniel: liver ultrasound; Elena: knee X-ray; Lucy: ankle
X-ray; provenance in ``demo_assets/README.md``); documents with previews linked to the
records read from them (Daniel's latest lab report, Rosa's discharge summary, Lucy's vaccine
card, drawn at seed time so their dates match); Lucy's full childhood vaccine history,
growth since age 2 and an asthma action plan; and six months of Apple Health style daily
data for Elena (steps, resting heart rate, sleep, weight, blood pressure). Nothing waits for
review and nobody is archived. Safe to run again: it reuses members by name and updates the
same records (fixed dedupe keys).
"""

from __future__ import annotations

import io
import math
import random
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from medika.db import demo_report
from medika.contracts import (
    MemberCreate,
    RecordIn,
    VisitCreate,
    VisitPatch,
)
from medika.knowledge.calculators import egfr_ckd_epi_2021

CLINIC = "Maple Grove Family Medicine"
LAB = "Riverside Clinical Lab"
KIDNEY = "Lakeside Kidney Care"
PEDS = "Sunnyvale Children's Clinic"


def _ago(today: date, days: int) -> str:
    return (today - timedelta(days=days)).isoformat()


def _years_ago(today: date, years: float) -> date:
    return today - timedelta(days=round(years * 365.25))


def whole_years(born: date, on: date) -> int:
    """Age in whole years on a date, as labs print it (and use for eGFR)."""
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


@dataclass
class _Person:
    key: str
    member_id: str
    birth: date
    female: bool


class _Builder:
    def __init__(self, vault: Any, today: date) -> None:
        self.vault = vault
        self.today = today
        self.records: list[RecordIn] = []

    def member(self, key: str, data: MemberCreate) -> _Person:
        existing = next((m for m in self.vault.list_members(include_archived=True) if m.name == data.name), None)
        if existing is not None and existing.archived_at:
            existing = self.vault.unarchive_member(existing.id)  # nobody archived in the demo
        m = existing or self.vault.create_member(data)
        return _Person(key, m.id, date.fromisoformat(data.birth_date), data.sex == "female")

    def add(self, p: _Person, key: str, **fields: Any) -> None:
        fields.setdefault("source", "fhir")
        fields.setdefault("confidence", 1.0)
        fields.setdefault("reviewed", True)  # nothing in the demo waits for review
        self.records.append(RecordIn(member_id=p.member_id, dedupe_key=f"demo:{p.key}:{key}", **fields))

    def lab(self, p: _Person, key: str, i: int, when: date, title: str, code: str, value: float,
            unit: str, lo: float | None, hi: float | None, **kw: Any) -> None:
        if kw.get("file_id") and key in demo_report.EVIDENCE:
            kw["detail"] = demo_report.EVIDENCE[key]
        self.add(
            p, f"{key}:{i}", kind="lab", title=title, code_system="LOINC", code=code,
            value_num=round(value, 2), unit=unit, ref_low=lo, ref_high=hi,
            occurred_at=when.isoformat(), provider=kw.pop("provider", LAB), **kw,
        )

    def vital(self, p: _Person, key: str, i: int, when: date, title: str, code: str, value: float,
              unit: str, **kw: Any) -> None:
        self.add(
            p, f"{key}:{i}", kind="vital", title=title, code_system="LOINC", code=code,
            value_num=round(value, 1), unit=unit, occurred_at=when.isoformat() + "T08:00:00Z",
            source=kw.pop("source", "apple_health"), **kw,
        )

    def bp(self, p: _Person, i: int, when: date, sys_v: int, dia_v: int, source: str = "apple_health") -> None:
        self.add(
            p, f"bp:{i}", kind="vital", title="Blood pressure", code_system="LOINC", code="85354-9",
            value_num=sys_v, value_text=f"{sys_v}/{dia_v}", unit="mmHg",
            detail={"systolic": sys_v, "diastolic": dia_v}, occurred_at=when.isoformat() + "T08:00:00Z",
            source=source,
        )

    def med(self, p: _Person, key: str, title: str, rxnorm: str, dose: str, frequency: str, reason: str,
            start: date, end: date | None = None, prescriber: str = CLINIC) -> None:
        self.add(
            p, f"med:{key}", kind="medication", title=title, code_system="RxNorm", code=rxnorm,
            status="stopped" if end else "active", occurred_at=start.isoformat(),
            ended_at=end.isoformat() if end else None,
            summary=f"{dose}, {frequency}. For {reason}.",
            detail={"dose": dose, "frequency": frequency, "reason": reason, "route": "by mouth"},
            provider=prescriber,
        )

    def condition(self, p: _Person, key: str, title: str, snomed: str, onset: date, status: str = "active",
                  summary: str | None = None) -> None:
        self.add(p, f"cond:{key}", kind="condition", title=title, code_system="SNOMED", code=snomed,
                 status=status, occurred_at=onset.isoformat(), summary=summary, provider=CLINIC)

    def allergy(self, p: _Person, key: str, title: str, reaction: str, severity: str, noted: date) -> None:
        self.add(p, f"allergy:{key}", kind="allergy", title=title, status="active",
                 occurred_at=noted.isoformat(), summary=f"Reaction: {reaction}.",
                 detail={"reaction": reaction, "severity": severity}, provider=CLINIC)

    def vaccine(self, p: _Person, key: str, title: str, cvx: str, when: date, provider: str = CLINIC) -> None:
        self.add(p, f"imm:{key}", kind="immunization", title=title, code_system="CVX", code=cvx,
                 status="completed", occurred_at=when.isoformat(), provider=provider)

    def encounter(self, p: _Person, key: str, title: str, when: date, summary: str, provider: str = CLINIC) -> None:
        self.add(p, f"enc:{key}", kind="encounter", title=title, status="completed",
                 occurred_at=when.isoformat(), summary=summary, provider=provider)


def _wave(i: int, amp: float, period: float = 5.0) -> float:
    return amp * math.sin(i * 2 * math.pi / period)


def seed(vault: Any, *, today: date | None = None, quiet: bool = False) -> dict[str, int]:
    today = today or date.today()
    b = _Builder(vault, today)

    elena = b.member("elena", MemberCreate(
        name="Elena Rivera", relation="me", birth_date=_years_ago(today, 38.6).isoformat(), sex="female",
        pronouns="she/her", height_cm=165, weight_kg=61.5, blood_type="O+",
        notes="Runs three times a week. Vegetarian since college.",
    ))
    daniel = b.member("daniel", MemberCreate(
        name="Daniel Rivera", relation="partner", birth_date=_years_ago(today, 41.4).isoformat(), sex="male",
        pronouns="he/him", height_cm=180,
        weight_kg=88.0, blood_type="A+", notes="Desk job. Father had a heart attack at 58.",
    ))
    lucy = b.member("lucy", MemberCreate(
        name="Lucy Rivera", relation="daughter", birth_date=_years_ago(today, 9.3).isoformat(), sex="female",
        pronouns="she/her", height_cm=134, weight_kg=29.0,
        notes="Plays soccer. Uses her inhaler before games.",
    ))
    rosa = b.member("rosa", MemberCreate(
        name="Rosa Delgado", relation="mother", birth_date=_years_ago(today, 72.8).isoformat(), sex="female",
        pronouns="she/her", height_cm=158, weight_kg=70.0, blood_type="O+",
        notes="Elena's mother. Lives with the family. Prefers morning appointments.",
    ))

    # ---------------------------------------------------------------- Elena
    for i, yrs in enumerate((3.4, 2.4, 1.4, 0.9, 0.35)):
        d = _years_ago(today, yrs)
        ferritin = (34, 18, 11, 24, 38)[i]
        b.lab(elena, "ferritin", i, d, "Ferritin", "2276-4", ferritin, "ng/mL", 15, 150)
        hb = (13.1, 12.4, 11.6, 12.5, 13.0)[i]
        b.lab(elena, "hgb", i, d, "Hemoglobin", "718-7", hb, "g/dL", 11.7, 15.5)
        b.lab(elena, "mcv", i, d, "MCV", "787-2", (89, 85, 80, 84, 88)[i], "fL", 79, 97)
        b.lab(elena, "vitd", i, d, "Vitamin D, 25-Hydroxy", "62292-8", (26, 21, 19, 31, 38)[i], "ng/mL", 30, 100)
        b.lab(elena, "tsh", i, d, "TSH", "3016-3", (1.8, 2.1, 1.9, 2.3, 2.0)[i], "uIU/mL", 0.45, 4.5)
        b.lab(elena, "glu", i, d, "Glucose", "2345-7", (86, 90, 84, 88, 87)[i], "mg/dL", 65, 99)
        b.lab(elena, "ldl", i, d, "LDL Cholesterol", "13457-7", (98, 104, 101, 96, 99)[i], "mg/dL", 0, 99)
        b.lab(elena, "hdl", i, d, "HDL Cholesterol", "2085-9", (68, 71, 66, 70, 72)[i], "mg/dL", 39, None)
        b.lab(elena, "wbc", i, d, "WBC", "6690-2", (6.1, 5.4, 5.9, 6.3, 5.7)[i], "x10E3/uL", 3.4, 10.8)
        b.lab(elena, "plt", i, d, "Platelets", "777-3", (251, 238, 266, 244, 259)[i], "x10E3/uL", 150, 450)
        b.encounter(elena, f"physical:{i}", "Annual physical", d, "Routine check-up and blood tests.")
    for m in range(0, 40, 2):
        d = today - timedelta(days=30 * m + 3)
        b.vital(elena, "weight", m, d, "Body weight", "29463-7", 61.5 + _wave(m, 0.8), "kg")
        b.bp(elena, m, d, 112 + round(_wave(m, 4)), 72 + round(_wave(m + 1, 3)))
        b.vital(elena, "rhr", m, d, "Resting heart rate", "40443-4", 58 + _wave(m, 3), "/min")
    b.med(elena, "iron", "Ferrous sulfate 325 mg tablet", "310325", "325 mg", "once a day with food",
          "low iron", _years_ago(today, 1.35))
    b.med(elena, "vitd", "Vitamin D3 2,000 IU", "316778", "2,000 IU", "once a day", "low vitamin D",
          _years_ago(today, 1.35))
    b.condition(elena, "ida", "Iron deficiency anemia", "87522002", _years_ago(today, 1.4),
                summary="Low iron with mild anaemia; improving on iron tablets.")
    b.allergy(elena, "pcn", "Penicillin", "hives", "moderate", _years_ago(today, 20))
    for i, yrs in enumerate((3.2, 2.2, 1.2, 0.2)):
        b.vaccine(elena, f"flu:{i}", "Influenza vaccine", "158", _years_ago(today, yrs))
    b.vaccine(elena, "tdap", "Tdap (tetanus, diphtheria, pertussis)", "115", _years_ago(today, 5.5))
    b.vaccine(elena, "covid", "COVID-19 vaccine", "309", _years_ago(today, 0.3))

    # ---------------------------------------------------------------- Daniel
    ldl = (128, 141, 162, 151, 118, 102, 96)
    a1c = (5.6, 5.8, 6.0, 6.1, 5.9, 5.8, 5.7)
    tg = (165, 182, 210, 188, 152, 139, 131)
    hdl = (41, 39, 38, 40, 42, 44, 45)
    glu = (97, 103, 108, 109, 104, 101, 99)
    weight = (91.5, 93.0, 94.2, 93.1, 90.4, 88.6, 87.9)
    files = _demo_files(vault, today, elena, daniel, lucy, rosa)
    for i, yrs in enumerate((3.5, 2.9, 2.3, 1.75, 1.2, 0.7, 0.1)):
        d = _years_ago(today, yrs)
        pdf = i % 2 == 1  # alternate between the portal and a scanned lab PDF
        src = {"source": "pdf", "confidence": 0.97} if pdf else {}
        if i == 6:  # the latest panel came as the lab report PDF (Records shows the original)
            src = {"file_id": files["lab_report"], "source": "pdf"}
        b.lab(daniel, "ldl", i, d, "LDL Chol Calc (NIH)" if pdf else "LDL Cholesterol", "13457-7" if not pdf else None,
              ldl[i], "mg/dL", 0, 99, **src)
        b.lab(daniel, "hdl", i, d, "HDL Cholesterol", "2085-9", hdl[i], "mg/dL", 39, None, **src)
        b.lab(daniel, "tg", i, d, "Triglycerides", "2571-8", tg[i], "mg/dL", 0, 149, **src)
        b.lab(daniel, "chol", i, d, "Cholesterol, Total", "2093-3", ldl[i] + hdl[i] + tg[i] / 5, "mg/dL", 100, 199, **src)
        b.lab(daniel, "a1c", i, d, "Hemoglobin A1c", "4548-4", a1c[i], "%", 4.8, 5.6, **src)
        b.lab(daniel, "glu", i, d, "Glucose", "2345-7", glu[i], "mg/dL", 65, 99, **src)
        b.lab(daniel, "alt", i, d, "ALT (SGPT)", "1742-6", (28, 31, 35, 33, 38, 30, 27)[i], "IU/L", 0, 44, **src)
        b.lab(daniel, "creat", i, d, "Creatinine", "2160-0", (0.98, 1.01, 0.97, 1.03, 0.99, 1.0, 0.96)[i],
              "mg/dL", 0.76, 1.27, **src)
        b.vital(daniel, "weight-clinic", i, d, "Body weight", "29463-7", weight[i], "kg", source="fhir")
        b.encounter(daniel, f"visit:{i}", "Check-up" if i % 2 == 0 else "Follow-up", d,
                    ("Cholesterol and blood sugar reviewed." if i < 3 else
                     "Started atorvastatin; diet and walking plan." if i == 3 else
                     "Cholesterol improving on atorvastatin."))
    for m in range(0, 36, 2):
        d = today - timedelta(days=30 * m + 5)
        b.bp(daniel, m, d, 126 - m // 6 + round(_wave(m, 4)), 82 - m // 12 + round(_wave(m + 2, 3)))
        b.vital(daniel, "steps", m, d, "Steps", "55423-8", 6200 + m * 60 + _wave(m, 900), "steps")
    b.med(daniel, "atorva", "Atorvastatin 20 mg tablet", "617310", "20 mg", "once a day in the evening",
          "high LDL cholesterol", _years_ago(today, 1.7))
    b.med(daniel, "omega", "Fish oil 1,000 mg capsule", "1546425", "1,000 mg", "once a day",
          "triglycerides", _years_ago(today, 2.3), end=_years_ago(today, 1.2))
    b.condition(daniel, "hld", "Hyperlipidemia", "55822004", _years_ago(today, 2.3),
                summary="High LDL cholesterol; on atorvastatin since last year.")
    b.condition(daniel, "prediabetes", "Prediabetes", "714628002", _years_ago(today, 2.3),
                summary="HbA1c between 5.7% and 6.4%. Diet and exercise plan.")
    b.allergy(daniel, "pollen", "Seasonal pollen", "sneezing and itchy eyes", "mild", _years_ago(today, 15))
    for i, yrs in enumerate((3.1, 2.1, 1.1, 0.15)):
        b.vaccine(daniel, f"flu:{i}", "Influenza vaccine", "158", _years_ago(today, yrs))
    b.vaccine(daniel, "covid", "COVID-19 vaccine", "309", _years_ago(today, 0.3))

    # ---------------------------------------------------------------- Lucy
    for i, yrs in enumerate((3.0, 2.0, 1.0, 0.1)):
        d = _years_ago(today, yrs)
        b.vital(lucy, "height", i, d, "Body height", "8302-2", (119, 125.5, 130, 134)[i], "cm", source="fhir")
        b.vital(lucy, "weight", i, d, "Body weight", "29463-7", (21.8, 24.5, 26.9, 29.0)[i], "kg", source="fhir")
        b.encounter(lucy, f"wellchild:{i}", "Well-child visit", d, "Growing well. Asthma reviewed.", provider=PEDS)
    d = _years_ago(today, 1.0)
    b.lab(lucy, "hgb", 0, d, "Hemoglobin", "718-7", 12.6, "g/dL", 11.5, 15.5, provider=PEDS)
    b.lab(lucy, "lead", 0, _years_ago(today, 6.5), "Lead, blood", "5671-3", 1.2, "ug/dL", 0, 3.4, provider=PEDS)
    b.add(lucy, "spo2:sick", kind="vital", title="Oxygen saturation", code_system="LOINC", code="59408-5",
          value_num=97, unit="%", occurred_at=_years_ago(today, 0.6).isoformat(), source="fhir", provider=PEDS)
    b.add(lucy, "temp:sick", kind="vital", title="Body temperature", code_system="LOINC", code="8310-5",
          value_num=38.4, unit="Cel", occurred_at=_years_ago(today, 0.6).isoformat(), source="fhir", provider=PEDS)
    b.encounter(lucy, "sick:0", "Sick visit: fever and cough", _years_ago(today, 0.6),
                "Viral chest cold with an asthma flare. Extra inhaler puffs for a week.", provider=PEDS)
    b.condition(lucy, "asthma", "Mild intermittent asthma", "426979002", _years_ago(today, 4))
    b.med(lucy, "albuterol", "Albuterol inhaler 90 mcg", "245314", "2 puffs", "every 4 hours as needed, and before sport",
          "asthma", _years_ago(today, 4), prescriber=PEDS)
    b.allergy(lucy, "peanut", "Peanut", "hives and lip swelling", "severe", _years_ago(today, 7))
    b.med(lucy, "epipen", "Epinephrine auto-injector 0.15 mg", "1870230", "0.15 mg", "once, for a severe allergic reaction",
          "peanut allergy", _years_ago(today, 7), prescriber=PEDS)
    born = lucy.birth
    for key, title, cvx, months in (
        ("hepb1", "Hepatitis B vaccine (dose 1)", "08", 0), ("dtap1", "DTaP (dose 1)", "20", 2),
        ("dtap4", "DTaP (dose 4)", "20", 16), ("mmr1", "MMR (dose 1)", "03", 12),
        ("var1", "Varicella (dose 1)", "21", 12), ("mmr2", "MMR (dose 2)", "03", 54),
        ("var2", "Varicella (dose 2)", "21", 54), ("dtap5", "DTaP (dose 5)", "20", 55),
    ):
        b.vaccine(lucy, key, title, cvx, born + timedelta(days=round(months * 30.4)), provider=PEDS)
    for i, yrs in enumerate((2.2, 1.2, 0.2)):
        b.vaccine(lucy, f"flu:{i}", "Influenza vaccine", "158", _years_ago(today, yrs), provider=PEDS)

    # ---------------------------------------------------------------- Rosa
    creat = (1.02, 1.08, 1.12, 1.17, 1.21, 1.18, 1.22, 1.19)
    for i, yrs in enumerate((3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5, 0.05)):
        d = _years_ago(today, yrs)
        age = whole_years(rosa.birth, d)
        b.lab(rosa, "creat", i, d, "Creatinine", "2160-0", creat[i], "mg/dL", 0.57, 1.0)
        egfr = egfr_ckd_epi_2021(creat[i], age, "female")  # the brain's calculator: one formula
        b.lab(rosa, "egfr", i, d, "eGFR (CKD-EPI 2021)", "98979-8", egfr, "mL/min/1.73m2", 60, None,
              detail={"equation": "CKD-EPI 2021", "creatinine_mg_dl": creat[i], "age_years": age})
        b.lab(rosa, "k", i, d, "Potassium", "2823-3", (4.4, 4.6, 4.7, 4.9, 5.1, 4.8, 4.7, 4.8)[i], "mmol/L", 3.5, 5.2)
        b.lab(rosa, "na", i, d, "Sodium", "2951-2", (140, 139, 141, 138, 139, 140, 139, 141)[i], "mmol/L", 134, 144)
        b.lab(rosa, "bun", i, d, "BUN", "3094-0", (18, 20, 22, 24, 26, 25, 24, 25)[i], "mg/dL", 8, 27)
        b.lab(rosa, "hgb", i, d, "Hemoglobin", "718-7", (12.3, 12.1, 11.9, 11.7, 11.4, 11.6, 11.5, 11.6)[i],
              "g/dL", 11.1, 15.9)
        if i % 2 == 1:
            b.lab(rosa, "uacr", i, d, "Albumin/Creatinine Ratio, Urine", "9318-7", (28, 41, 52, 46)[i // 2],
                  "mg/g creat", 0, 29, provider=KIDNEY)
            b.lab(rosa, "ldl", i, d, "LDL Cholesterol", "13457-7", (112, 94, 88, 85)[i // 2], "mg/dL", 0, 99)
            b.lab(rosa, "a1c", i, d, "Hemoglobin A1c", "4548-4", (5.6, 5.7, 5.6, 5.7)[i // 2], "%", 4.8, 5.6)
            b.lab(rosa, "vitd", i, d, "Vitamin D, 25-Hydroxy", "62292-8", (24, 33, 36, 35)[i // 2], "ng/mL", 30, 100)
        b.encounter(rosa, f"visit:{i}", "Kidney follow-up" if i >= 3 else "Blood pressure check", d,
                    "Kidney function stable." if i >= 3 else "Blood pressure reviewed; medicines adjusted.",
                    provider=KIDNEY if i >= 3 else CLINIC)
    for w in range(0, 26):
        d = today - timedelta(days=7 * w + 1)
        b.bp(rosa, w, d, 136 - (26 - w) // 6 + round(_wave(w, 5, 4)), 82 + round(_wave(w + 1, 3, 4)), source="manual")
    for m in range(0, 36, 3):
        d = today - timedelta(days=30 * m + 9)
        b.vital(rosa, "weight", m, d, "Body weight", "29463-7", 70.5 + _wave(m, 1.2), "kg", source="fhir")
    b.med(rosa, "lisinopril", "Lisinopril 20 mg tablet", "314077", "20 mg", "once a day",
          "high blood pressure and kidney protection", _years_ago(today, 6))
    b.med(rosa, "amlodipine", "Amlodipine 5 mg tablet", "197361", "5 mg", "once a day", "high blood pressure",
          _years_ago(today, 2.6))
    b.med(rosa, "atorva", "Atorvastatin 10 mg tablet", "617312", "10 mg", "once a day", "cholesterol",
          _years_ago(today, 3.2))
    b.med(rosa, "vitd", "Vitamin D3 1,000 IU", "316777", "1,000 IU", "once a day", "low vitamin D",
          _years_ago(today, 3.0))
    b.med(rosa, "acetaminophen", "Acetaminophen 500 mg tablet", "198440", "500 mg",
          "up to 3 times a day as needed", "knee pain", _years_ago(today, 4))
    b.med(rosa, "ibuprofen", "Ibuprofen 400 mg tablet", "197806", "400 mg", "as needed",
          "knee pain", _years_ago(today, 5), end=_years_ago(today, 2.4))
    b.condition(rosa, "htn", "Essential hypertension", "59621000", _years_ago(today, 12))
    b.condition(rosa, "ckd3a", "Chronic kidney disease, stage 3a", "700378005", _years_ago(today, 2.4),
                summary="eGFR between 45 and 59. Followed by the kidney clinic every six months.")
    b.condition(rosa, "oa", "Osteoarthritis of the right knee", "239873007", _years_ago(today, 6))
    b.condition(rosa, "anemia", "Anemia in chronic kidney disease", "707323002", _years_ago(today, 1.6))
    b.allergy(rosa, "sulfa", "Sulfonamide antibiotics", "rash", "moderate", _years_ago(today, 30))
    b.vaccine(rosa, "shingrix1", "Zoster vaccine, recombinant (dose 1)", "187", _years_ago(today, 3.3))
    b.vaccine(rosa, "shingrix2", "Zoster vaccine, recombinant (dose 2)", "187", _years_ago(today, 3.0))
    b.vaccine(rosa, "pcv20", "Pneumococcal conjugate vaccine (PCV20)", "216", _years_ago(today, 2.8))
    b.vaccine(rosa, "rsv", "RSV vaccine", "305", _years_ago(today, 1.2))
    for i, yrs in enumerate((3.2, 2.2, 1.2, 0.2)):
        b.vaccine(rosa, f"flu:{i}", "Influenza vaccine, high dose", "197", _years_ago(today, yrs))

    _enrich(b, today, files, elena, daniel, lucy, rosa)
    on_card = {f"demo:lucy:imm:{k}" for k, *_ in _lucy_vaccines(lucy)[:CARD_ROWS]}
    for r in b.records:  # the vaccines on the card point at the photo of it
        if r.dedupe_key in on_card:
            r.file_id = files["vaccine_card"]
    summary = vault.upsert_records(b.records)

    # ---------------------------------------------------------------- visits
    visits = [
        (daniel, "Check-up with Dr. Okafor", "Dr. Amara Okafor", today + timedelta(days=19),
         "Cholesterol and blood sugar follow-up",
         ["Is my LDL low enough now, or should the dose change?",
          "Should I recheck my A1c in three or six months?"]),
        (rosa, "Kidney clinic follow-up", "Dr. Helen Park", today + timedelta(days=33),
         "Six-month kidney check", ["Is my potassium all right on lisinopril?",
                                    "Is acetaminophen still the safest choice for my knee?"]),
        (lucy, "Well-child visit", "Dr. Sam Okoye", today - timedelta(days=36),
         "Yearly check-up and asthma review",
         ["Does she still need the inhaler before every game?", "Is her growth on track?"]),
    ]
    existing = {(v.member_id, v.title) for v in vault.list_visits()}
    for person, title, clinician, when, reason, questions in visits:
        if (person.member_id, title) in existing:
            continue
        v = vault.create_visit(VisitCreate(member_id=person.member_id, title=title, clinician=clinician,
                                           visit_date=when.isoformat(), reason=reason))
        patch = VisitPatch(questions=questions)
        if when < today:
            patch = VisitPatch(questions=questions,
                               after_notes="Growing well. Keep the inhaler in her sports bag. "
                                           "Flu vaccine given today.")
        vault.update_visit(v.id, patch)

    result = {"members": 4, "records": len(b.records), "files": len(files),
              "created": summary.created, "updated": summary.updated}
    if not quiet:
        print(
            f"Added the Rivera family: 4 people, {len(b.records)} records "
            f"({summary.created} new, {summary.updated} updated).",
            file=sys.stderr,
        )
    return result


# ================================================================ README extras
# Files the records point to, and the extra records that make every screen worth a
# screenshot. Drawn or copied at seed time (fast, no network); see demo_assets/README.md.

ASSETS = Path(__file__).parent / "demo_assets"
CARD_ROWS = 18  # the first page of Lucy's card
HOSPITAL = "Lakeside Community Hospital"


def _when(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def _pdf_bytes(lines: list[tuple[str, str]]) -> bytes:
    """A one-page PDF of plain lines. Each line is (style, text): "h1", "h2", "b" or ""."""
    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    fonts = {"h1": ("F2", 17, 26), "h2": ("F2", 12, 20), "b": ("F2", 10.5, 15), "": ("F1", 10.5, 15)}
    ops, y = [], 770.0
    for style, text in lines:
        font, size, lead = fonts.get(style, fonts[""])
        if style == "h2":
            y -= 6
        if text:
            ops.append(f"BT /{font} {size} Tf 56 {y:.1f} Td ({esc(text)}) Tj ET")
        if style == "h1":
            ops.append(f"0.7 0.75 0.7 RG 1 w 56 {y - 9:.1f} m 556 {y - 9:.1f} l S")
            y -= 10
        y -= lead
    stream = "\n".join(ops).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def _png(img: Any, max_side: int = 1100) -> bytes:
    img = img.copy()
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _pdf_preview(data: bytes) -> bytes:
    from medika.importers.pdf_pages import document

    with document(data) as pdf:
        image, _ = pdf.render(0, scale=1.6)
    return _png(image)


def _text_of(lines: list[tuple[str, str]]) -> str:
    return "\n".join(t for _s, t in lines if t)


def _vaccine_card(lucy: _Person, shots: list[tuple[str, date]]) -> bytes:
    """A filled-in childhood immunization card (fictional), as a photo-like PNG."""
    from PIL import Image, ImageDraw, ImageFont

    rows = len(shots)
    w, h = 1000, 210 + 34 * rows
    img = Image.new("RGB", (w, h), (250, 247, 238))
    d = ImageDraw.Draw(img)
    big, mid, small = (ImageFont.load_default(size=s) for s in (34, 22, 19))
    d.rectangle([10, 10, w - 10, h - 10], outline=(48, 72, 61), width=4)
    d.text((36, 30), "Childhood Immunization Record", font=big, fill=(48, 72, 61))
    d.text((36, 80), f"Name: Lucy Rivera      Date of birth: {lucy.birth:%m/%d/%Y}", font=mid, fill=(40, 45, 42))
    d.text((36, 112), f"{PEDS} (demo card, fictional)", font=small, fill=(100, 106, 100))
    y = 150
    d.line([(30, y), (w - 30, y)], fill=(180, 170, 150), width=2)
    d.text((36, y + 8), "Vaccine", font=mid, fill=(40, 45, 42))
    d.text((640, y + 8), "Date given", font=mid, fill=(40, 45, 42))
    y += 44
    for name, when in shots:
        d.text((36, y), name, font=small, fill=(40, 45, 42))
        d.text((640, y), f"{when:%m/%d/%Y}", font=small, fill=(30, 60, 140))  # "handwritten" blue
        y += 34
    return _png(img, 1000)


def _demo_files(vault: Any, today: date, elena: _Person, daniel: _Person, lucy: _Person,
                rosa: _Person) -> dict[str, str]:
    """Store the demo's originals (with previews and text) and return their ids."""
    out: dict[str, str] = {}

    def keep(key: str, data: bytes, name: str, mime: str, kind: str, preview: bytes | None,
             text: str | None = None) -> None:
        ref = vault.add_file(data, original_name=name, mime=mime, kind=kind)
        if preview is not None:
            vault.set_file_preview(ref.id, preview)
        if text:
            vault.set_file_text(ref.id, text)
        out[key] = ref.id

    # Daniel's latest lab report (the values of his newest panel in the records)
    d = _years_ago(today, 0.1)
    pdf, text = demo_report.report(LAB, daniel.birth, d, _pdf_bytes)
    keep("lab_report", pdf, f"Lab report {d.isoformat()}.pdf", "application/pdf", "pdf",
         _pdf_preview(pdf), text)

    # Rosa's discharge summary after a fall (a short observation stay)
    fall = _years_ago(today, 1.1)
    home = fall + timedelta(days=1)
    dis = [
        ("h1", f"{HOSPITAL}: Discharge summary"),
        ("", "Demo document. Fictional patient, fictional hospital."), ("", ""),
        ("b", f"Patient: Rosa Delgado      Date of birth: {rosa.birth:%m/%d/%Y}"),
        ("", f"Admitted: {_when(fall)}      Discharged: {_when(home)}"),
        ("h2", "Reason for stay"),
        ("", "Fall at home, tripped on a rug. Small cut on the forehead. No loss of consciousness."),
        ("h2", "What we found"),
        ("", "CT head without contrast: no bleeding, no fracture. Cut closed with skin glue."),
        ("", "Blood pressure 142/84 on arrival, 128/78 the next morning. Kidney tests at her usual level."),
        ("h2", "Medicines on discharge (unchanged)"),
        ("", "Lisinopril 20 mg once a day. Amlodipine 5 mg once a day. Atorvastatin 10 mg once a day."),
        ("", "Vitamin D3 1,000 IU once a day. Acetaminophen 500 mg up to 3 times a day as needed."),
        ("h2", "Follow-up"),
        ("", "See Maple Grove Family Medicine in 1 to 2 weeks. Remove loose rugs; night lights."),
        ("", "Come back at once for a bad headache, vomiting, confusion or weakness."),
    ]
    pdf = _pdf_bytes(dis)
    keep("discharge", pdf, f"Discharge summary {home.isoformat()}.pdf", "application/pdf", "pdf",
         _pdf_preview(pdf), _text_of(dis))

    # Real, public-domain or CC0 scans for the imaging records (demo_assets/README.md)
    from PIL import Image

    for key, name, mime in (("ct", "ct_head.png", "image/png"), ("xray", "chest_xray.jpg", "image/jpeg"),
                            ("knee", "knee_xray.jpg", "image/jpeg"),
                            ("ultrasound", "liver_ultrasound.jpg", "image/jpeg"),
                            ("ankle", "ankle_xray_child.jpg", "image/jpeg")):
        data = (ASSETS / name).read_bytes()
        keep(key, data, name, mime, "image", _png(Image.open(io.BytesIO(data)).convert("L"), 900))

    # Lucy's vaccine card (a photo of the paper card)
    card = _vaccine_card(lucy, [(name, when) for _k, name, _c, when in _lucy_vaccines(lucy)][:CARD_ROWS])
    keep("vaccine_card", card, "Vaccine card.png", "image/png", "image", card)
    return out


def _lucy_vaccines(lucy: _Person) -> list[tuple[str, str, str, date]]:
    """Her whole childhood schedule (CDC): (key, title, CVX, date). The keys already in the
    base seed keep their titles and dates."""
    plan = [
        ("hepb1", "Hepatitis B vaccine (dose 1)", "08", 0), ("hepb2", "Hepatitis B vaccine (dose 2)", "08", 1),
        ("rv1", "Rotavirus vaccine (dose 1)", "116", 2), ("dtap1", "DTaP (dose 1)", "20", 2),
        ("hib1", "Hib vaccine (dose 1)", "49", 2), ("pcv1", "Pneumococcal vaccine PCV13 (dose 1)", "133", 2),
        ("ipv1", "Polio vaccine IPV (dose 1)", "10", 2),
        ("rv2", "Rotavirus vaccine (dose 2)", "116", 4), ("dtap2", "DTaP (dose 2)", "20", 4),
        ("hib2", "Hib vaccine (dose 2)", "49", 4), ("pcv2", "Pneumococcal vaccine PCV13 (dose 2)", "133", 4),
        ("ipv2", "Polio vaccine IPV (dose 2)", "10", 4),
        ("rv3", "Rotavirus vaccine (dose 3)", "116", 6), ("dtap3", "DTaP (dose 3)", "20", 6),
        ("hib3", "Hib vaccine (dose 3)", "49", 6), ("pcv3", "Pneumococcal vaccine PCV13 (dose 3)", "133", 6),
        ("hepb3", "Hepatitis B vaccine (dose 3)", "08", 6), ("ipv3", "Polio vaccine IPV (dose 3)", "10", 6),
        ("mmr1", "MMR (dose 1)", "03", 12), ("var1", "Varicella (dose 1)", "21", 12),
        ("hib4", "Hib vaccine (dose 4)", "49", 12), ("pcv4", "Pneumococcal vaccine PCV13 (dose 4)", "133", 12),
        ("hepa1", "Hepatitis A vaccine (dose 1)", "83", 12),
        ("dtap4", "DTaP (dose 4)", "20", 16), ("hepa2", "Hepatitis A vaccine (dose 2)", "83", 18),
        ("mmr2", "MMR (dose 2)", "03", 54), ("var2", "Varicella (dose 2)", "21", 54),
        ("ipv4", "Polio vaccine IPV (dose 4)", "10", 54), ("dtap5", "DTaP (dose 5)", "20", 55),
    ]
    return [(k, t, c, lucy.birth + timedelta(days=round(m * 30.4))) for k, t, c, m in plan]


def _enrich(b: _Builder, today: date, files: dict[str, str], elena: _Person, daniel: _Person,
            lucy: _Person, rosa: _Person) -> None:
    """Extra records for the README tour. Never changes a record of the base seed."""
    base_keys = {r.dedupe_key for r in b.records}

    def add(p: _Person, key: str, **fields: Any) -> None:
        if f"demo:{p.key}:{key}" not in base_keys:
            b.add(p, key, **fields)

    # -- Daniel: the lab report as a document (its results already point at the file)
    d = _years_ago(today, 0.1)
    add(daniel, "doc:labs", kind="document", title=f"Lab report from {LAB}", occurred_at=d.isoformat(),
        status="completed", source="pdf", file_id=files["lab_report"], provider=LAB,
        summary="Lipid panel, A1c, glucose, liver and kidney tests. A1c 5.7% (prediabetes range); "
                "LDL 96 mg/dL, now under 100.")

    # -- Rosa: a fall, a night in hospital, a head CT; and a chest X-ray before knee treatment
    fall = _years_ago(today, 1.1)
    add(rosa, "enc:fall", kind="encounter", title="Hospital stay: fall at home", status="completed",
        occurred_at=fall.isoformat(), ended_at=(fall + timedelta(days=1)).isoformat(), provider=HOSPITAL,
        summary="Watched overnight after a fall with a small cut on the forehead. Head CT normal.",
        file_id=files["discharge"])
    add(rosa, "doc:discharge", kind="document", title="Discharge summary", status="completed", source="pdf",
        occurred_at=(fall + timedelta(days=1)).isoformat(), file_id=files["discharge"], provider=HOSPITAL,
        summary="Fall at home; CT head normal; medicines unchanged; follow up with her family doctor.")
    sample = " (Fictional sample report; the picture is a real, public-domain scan of someone else.)"
    add(rosa, "img:ct", kind="imaging", title="CT head", status="completed", source="image",
        occurred_at=fall.isoformat(), file_id=files["ct"], provider=HOSPITAL,
        summary="CT scan of the head after her fall. No bleeding and no fracture.",
        detail={"modality": "CT", "body_part": "HEAD", "images": 4, "view": "axial slices",
                "report": "Four axial slices from skull base to vertex. No bleeding inside the skull, no "
                          "fracture, no shift of the brain. Ventricles normal in size for her age. "
                          "Impression: no injury seen." + sample})
    xr = _years_ago(today, 0.45)
    add(rosa, "img:xray", kind="imaging", title="Chest X-ray", status="completed", source="image",
        occurred_at=xr.isoformat(), file_id=files["xray"], provider=CLINIC,
        summary="Chest X-ray before knee treatment: heart size normal, lungs clear.",
        detail={"modality": "DX", "body_part": "CHEST", "view": "PA",
                "report": "Heart size within normal limits. Lungs clear. No fluid around the lungs. "
                          "Impression: normal chest." + sample})
    us = _years_ago(today, 0.9)
    add(daniel, "img:abdomen-us", kind="imaging", title="Ultrasound of the liver and gallbladder",
        status="completed", source="image", occurred_at=us.isoformat(), file_id=files["ultrasound"],
        provider=CLINIC, summary="Checked for fatty liver and gallstones: the liver looks normal.",
        detail={"modality": "US", "body_part": "ABDOMEN",
                "report": "Liver normal in size with an even texture; no fatty change. Hepatic veins "
                          "and portal vein normal. Impression: normal liver." + sample})
    kn = _years_ago(today, 0.7)
    add(elena, "img:knee", kind="imaging", title="X-ray of the right knee", status="completed",
        source="image", occurred_at=kn.isoformat(), file_id=files["knee"], provider=CLINIC,
        summary="Knee pain after running: the X-ray is normal.",
        detail={"modality": "DX", "body_part": "KNEE", "view": "AP",
                "report": "Joint space well kept. No fracture, no arthritis, no loose bodies. "
                          "Impression: normal knee." + sample})
    add(elena, "enc:knee", kind="encounter", title="Knee pain after running", status="completed",
        occurred_at=kn.isoformat(), provider=CLINIC,
        summary="Likely runner's knee. X-ray normal. Stretching, lighter runs for two weeks.")
    an = _years_ago(today, 0.3)
    add(lucy, "img:ankle", kind="imaging", title="X-ray of the left ankle", status="completed",
        source="image", occurred_at=an.isoformat(), file_id=files["ankle"], provider=PEDS,
        summary="Twisted her ankle at soccer: no broken bone.",
        detail={"modality": "DX", "body_part": "ANKLE", "view": "AP",
                "report": "No fracture. Growth plates normal for her age. Soft tissue swelling on the "
                          "outer side. Impression: ankle sprain." + sample})
    add(lucy, "enc:ankle", kind="encounter", title="Sick visit: twisted ankle at soccer", status="completed",
        occurred_at=an.isoformat(), provider=PEDS,
        summary="Mild ankle sprain. Rest, ice, an elastic wrap; back to soccer in about two weeks.")

    # -- Lucy: every childhood vaccine (with the card), growth since 2, asthma action plan
    for key, title, cvx, when in _lucy_vaccines(lucy):
        add(lucy, f"imm:{key}", kind="immunization", title=title, code_system="CVX", code=cvx,
            status="completed", occurred_at=when.isoformat(), provider=PEDS)
    for i, yrs in enumerate((7.0, 6.0, 5.0, 4.0)):  # ages about 2 to 5
        when = _years_ago(today, yrs + 0.3)
        add(lucy, f"height:early{i}", kind="vital", title="Body height", code_system="LOINC", code="8302-2",
            value_num=(87.0, 95.5, 103.0, 110.5)[i], unit="cm", occurred_at=when.isoformat() + "T08:00:00Z",
            source="fhir", provider=PEDS)
        add(lucy, f"weight:early{i}", kind="vital", title="Body weight", code_system="LOINC", code="29463-7",
            value_num=(12.4, 14.2, 16.3, 18.6)[i], unit="kg", occurred_at=when.isoformat() + "T08:00:00Z",
            source="fhir", provider=PEDS)
    add(lucy, "doc:vaccine-card", kind="document", title="Vaccine card", status="completed", source="image",
        occurred_at=_years_ago(today, 0.2).isoformat(), file_id=files["vaccine_card"], provider=PEDS,
        summary="Photo of Lucy's childhood immunization card.")
    plan = ("Green zone (well): 2 puffs of albuterol 15 minutes before sport. "
            "Yellow zone (cough, wheeze, tight chest): 2 to 4 puffs every 4 hours; call the clinic if it lasts "
            "more than a day. Red zone (very short of breath, cannot talk in sentences, lips blue, inhaler not "
            "helping): call 120 now. Triggers: colds, cold air, running. Keep the inhaler in her sports bag.")
    add(lucy, "note:asthma-plan", kind="note", title="Asthma action plan", status="active", source="manual",
        occurred_at=_years_ago(today, 0.8).isoformat(), provider=PEDS, summary=plan, search_text=plan)

    # -- Elena: six months of Apple Health style daily data (steps, resting pulse, sleep,
    # weight, blood pressure); days already used by the base seed's monthly points are skipped
    rnd = random.Random(20261208)
    taken = {30 * m + 3 for m in range(0, 40, 2)}
    for n in range(1, 200):
        if n in taken:
            continue
        day = today - timedelta(days=n)
        stamp = day.isoformat() + "T07:30:00Z"
        weekend = day.weekday() >= 5
        steps = int(rnd.gauss(10400 if weekend else 8200, 1600) + 900 * math.sin(n / 9))
        add(elena, f"ah:steps:{n}", kind="vital", title="Steps", code_system="LOINC", code="55423-8",
            value_num=max(1500, steps), unit="steps", occurred_at=stamp, source="apple_health")
        add(elena, f"ah:rhr:{n}", kind="vital", title="Resting heart rate", code_system="LOINC", code="40443-4",
            value_num=round(57 + rnd.gauss(0, 1.6) + (n % 30 == 0) * 4), unit="/min", occurred_at=stamp,
            source="apple_health")
        add(elena, f"ah:sleep:{n}", kind="vital", title="Sleep", code_system="LOINC", code="93832-4",
            value_num=round(max(5.0, rnd.gauss(7.3 if weekend else 6.9, 0.5)), 1), unit="h", occurred_at=stamp,
            source="apple_health")
        if n % 7 == 2:
            add(elena, f"ah:weight:{n}", kind="vital", title="Body weight", code_system="LOINC", code="29463-7",
                value_num=round(61.4 + 0.4 * math.sin(n / 20) + rnd.gauss(0, 0.2), 1), unit="kg",
                occurred_at=stamp, source="apple_health")
        if n % 3 == 1:
            sys_v, dia_v = round(rnd.gauss(113, 4)), round(rnd.gauss(73, 3))
            add(elena, f"ah:bp:{n}", kind="vital", title="Blood pressure", code_system="LOINC", code="85354-9",
                value_num=sys_v, value_text=f"{sys_v}/{dia_v}", unit="mmHg",
                detail={"systolic": sys_v, "diastolic": dia_v}, occurred_at=stamp, source="apple_health")
