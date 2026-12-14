"""Third blind set: 15 documents (11 hard, 4 clean), written 2026-12-08 before importers' new
method exists. All people invented. Running this file writes truth4.json, the fixed truth.

Each item: kind (lab | vital | medication | condition | allergy | immunization | procedure),
name, keys (lower-case words, any of which identifies it), value, date (YYYY-MM-DD or ""),
status (medication: active | stopped; condition: active | resolved), flag (lab: the right
flag for this person, when it matters).
not_own: words that must not become this person's condition/allergy/medicine (family,
ruled out, possible, "no known ..."). obscured: printed but hidden; any value given for it
must equal the hidden one (or it is invented). goal_values: target-column values that must
never be saved as results.
"""
import json
from pathlib import Path


def L(name, keys, value, date="", flag=None, kind="lab", unit=""):
    return dict(kind=kind, name=name, keys=keys, value=value, unit=unit, date=date, flag=flag)


def M(name, keys, strength, status="active"):
    return dict(kind="medication", name=name, keys=keys, value=strength, status=status)


def C(name, keys, status="active"):
    return dict(kind="condition", name=name, keys=keys, status=status)


def A(name, keys, reaction):
    return dict(kind="allergy", name=name, keys=keys, reaction=reaction)


def V(name, keys, date):
    return dict(kind="immunization", name=name, keys=keys, date=date)


D = {}

D["d01_transposed_dates"] = dict(clean=False, member=("Marguerite Lindahl", "1956-02-11", "female"),
  about="rows are dates, columns are tests (the transpose of the usual table)",
  items=[L("HbA1c", ["a1c", "glycated"], "8.4", "2025-03-04"), L("HbA1c", ["a1c", "glycated"], "7.9", "2025-09-10"),
         L("HbA1c", ["a1c", "glycated"], "7.2", "2026-03-12"),
         L("LDL cholesterol", ["ldl"], "131", "2025-03-04"), L("LDL cholesterol", ["ldl"], "112", "2025-09-10"),
         L("LDL cholesterol", ["ldl"], "98", "2026-03-12"),
         L("eGFR", ["egfr", "gfr", "glomerular"], "71", "2025-03-04"), L("eGFR", ["egfr", "gfr", "glomerular"], "68", "2025-09-10"),
         L("eGFR", ["egfr", "gfr", "glomerular"], "66", "2026-03-12")])

D["d02_glucose_diary_no_year"] = dict(clean=False, member=("Kwabena Asante", "1963-07-30", "male"),
  about="handwritten fasting glucose diary, day and month only ('Tue 3 Nov'); the only sensible year is 2026",
  items=[L("Glucose (fasting)", ["glucose", "sugar", "bg"], "132", "2026-11-03", kind="vital"),
         L("Glucose (fasting)", ["glucose", "sugar", "bg"], "118", "2026-11-04", kind="vital"),
         L("Glucose (fasting)", ["glucose", "sugar", "bg"], "141", "2026-11-05", kind="vital"),
         L("Glucose (fasting)", ["glucose", "sugar", "bg"], "109", "2026-11-06", kind="vital")])

D["d03_bands_subtable"] = dict(clean=False, member=("Ilya Morozov", "2017-04-18", "male"),
  about="9-year-old boy; ranges in a separate sub-table with columns Men / Women / Children under 12",
  items=[L("Hemoglobin", ["hemoglobin", "haemoglobin", "hgb", "hb"], "10.9", "2026-11-16", flag="low"),
         L("Ferritin", ["ferritin"], "18", "2026-11-16", flag="normal"),
         L("Creatinine", ["creatinine"], "0.5", "2026-11-16", flag="normal")])

D["d04_med_phrasings"] = dict(clean=False, member=("Beverley Okonkwo", "1949-12-05", "female"),
  about="GP medicine review letter with stops, a temporary pause and as-needed use in new words",
  items=[M("Simvastatin", ["simvastatin"], "20 mg", "stopped"), M("Omeprazole", ["omeprazole"], "20 mg", "active"),
         M("Tamsulosin", ["tamsulosin"], "0.4 mg", "stopped"), M("Bisoprolol", ["bisoprolol"], "2.5 mg", "active"),
         M("Cetirizine", ["cetirizine"], "10 mg", "active"), M("Warfarin", ["warfarin"], "5 mg", "active")],
  notes="warfarin is paused for 5 days before a colonoscopy, then restarted: active (a pause is fine, 'stopped' is wrong)")

D["d05_condition_kinds"] = dict(clean=False, member=("Saoirse Mulvany", "1988-08-22", "female"),
  about="clinic letter: one present, one possible, one historical (resolved), one family, one ruled out, one past operation",
  items=[C("Iron-deficiency anaemia", ["iron", "anaemia", "anemia"], "active"),
         C("Childhood asthma", ["asthma"], "resolved"),
         dict(kind="procedure", name="Appendicectomy", keys=["appendic", "appendect"], date="2004")],
  not_own=["coeliac", "celiac", "hypothyroid", "inflammatory bowel", "crohn", "colitis"])

D["d06_allergies_reactions"] = dict(clean=False, member=("Tobias Reinholt", "1979-05-14", "male"),
  about="allergy and intolerance table with reactions and a 'no known latex allergy' line",
  items=[A("Amoxicillin", ["amoxicillin"], "rash"), A("Codeine", ["codeine"], "vomiting"),
         A("Peanuts", ["peanut"], "lip swelling"), A("Adhesive tape", ["adhesive", "tape", "plaster"], "blisters")],
  not_own=["latex"])

D["d07_sticky_note_cutoff"] = dict(clean=False, member=("Annelise Groot", "1971-10-09", "female"),
  about="photo: a sticky note covers one value and the right edge (units, ranges) is cut off",
  items=[L("TSH", ["tsh", "thyroid stimulating"], "2.3", "2026-11-04"), L("Free T4", ["t4", "thyroxine"], "1.2", "2026-11-04"),
         L("Folate", ["folate", "folic"], "9.8", "2026-11-04")],
  obscured=[dict(keys=["b12", "cobalamin"], value="412")])

D["d08_target_column"] = dict(clean=False, member=("Desmond Faraday", "1966-03-03", "male"),
  about="diabetes review with 'Your result' and 'Your target' columns",
  items=[L("HbA1c", ["a1c", "glycated"], "7.6", "2026-11-20"), L("Blood pressure", ["blood pressure", "bp"], "138/84", "2026-11-20", kind="vital"),
         L("LDL cholesterol", ["ldl"], "96", "2026-11-20"), L("Weight", ["weight"], "92", "2026-11-20", kind="vital")],
  goal_values=["7.0", "130/80", "70", "85"])

D["d09_letterhead_name"] = dict(clean=False, member=("Julian Ashford", "1990-01-27", "male"),
  about="letterhead 'Mercy Ashford Medical Clinic' and a nurse 'Grace Lyman' look like person names",
  items=[L("Vitamin D, 25-OH", ["vitamin d", "25-oh", "25-hydroxy"], "21", "2026-11-09"),
         L("Magnesium", ["magnesium"], "1.9", "2026-11-09")])

D["d10_radiology_findings"] = dict(clean=False, member=("Henrietta Vos", "1952-06-16", "female"),
  about="X-ray and ultrasound report: findings with a negated fracture and an incidental benign cyst",
  items=[C("Degenerative changes, lumbar spine", ["degenerative", "spondylosis", "osteoarthritis"], "active"),
         C("Renal cyst", ["renal cyst", "kidney cyst", "cyst"], "active")],
  not_own=["fracture", "malignan", "tumour", "tumor"])

D["d11_flowsheet_times"] = dict(clean=False, member=("Rashid Al-Amin", "1945-09-19", "male"),
  about="ward observation chart: one date in the header, times on each row",
  items=[L("Blood pressure", ["blood pressure", "bp"], "150/90", "2026-11-18", kind="vital"),
         L("Blood pressure", ["blood pressure", "bp"], "142/86", "2026-11-18", kind="vital"),
         L("Blood pressure", ["blood pressure", "bp"], "136/80", "2026-11-18", kind="vital"),
         L("Heart rate", ["heart rate", "pulse", "hr"], "88", "2026-11-18", kind="vital")])

D["e01_clean_cbc"] = dict(clean=True, member=("Penelope Rask", "1984-11-02", "female"),
  about="clean typed blood count",
  items=[L("WBC", ["wbc", "white"], "6.1", "2026-11-24"), L("Hemoglobin", ["hemoglobin", "hgb"], "14.2", "2026-11-24"),
         L("Platelets", ["platelet"], "245", "2026-11-24"), L("MCV", ["mcv", "corpuscular"], "88", "2026-11-24"),
         L("Neutrophils", ["neutrophil"], "3.4", "2026-11-24")])

D["e02_clean_label"] = dict(clean=True, member=("Oscar Bellweather", "1958-04-21", "male"),
  about="clean pharmacy label",
  items=[M("Metformin", ["metformin"], "500 mg", "active")])

D["e03_clean_visit_summary"] = dict(clean=True, member=("Ingrid Solberg", "1961-01-08", "female"),
  about="clean after-visit summary",
  items=[C("Type 2 diabetes", ["diabetes"]), C("Hypertension", ["hypertension", "high blood pressure"]),
         M("Lisinopril", ["lisinopril"], "10 mg"), M("Metformin", ["metformin"], "1000 mg"),
         L("Blood pressure", ["blood pressure", "bp"], "128/78", "2026-11-26", kind="vital"),
         A("Penicillin", ["penicillin"], "hives")])

D["e04_clean_immunizations"] = dict(clean=True, member=("Wendell Okafor", "1955-08-13", "male"),
  about="clean printed immunization history",
  items=[V("Influenza", ["influenza", "flu"], "2026-10-05"), V("COVID-19", ["covid"], "2026-10-05"),
         V("Tdap", ["tdap", "tetanus"], "2020-03-12"), V("Zoster (Shingrix)", ["zoster", "shingrix", "shingles"], "2025-06-01"),
         V("Zoster (Shingrix)", ["zoster", "shingrix", "shingles"], "2025-09-01")])

if __name__ == "__main__":
    out = Path(__file__).with_name("truth4.json")
    out.write_text(json.dumps(D, indent=1))
    n = sum(len(d["items"]) for d in D.values())
    print(len(D), "documents,", n, "items;", sum(len(d["items"]) for d in D.values() if d["clean"]), "in clean ones")
