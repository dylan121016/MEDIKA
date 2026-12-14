"""One name for each common chronic condition, however a note writes it.

Clinicians write the same condition many ways: "HTN", "high blood pressure", "essential
hypertension". The disease tagger returns the words as written, so an importer that has
"Hypertension" on the coded problem list would ask again about "HTN" in a note. ``canonical``
maps the abbreviations and everyday wordings of about 40 common long-term conditions to one
plain name (the one a problem list uses), and leaves anything else as the lower-cased text.

Hand-made from common US/UK clinical abbreviations (ambiguous ones left out: "PE" is often a
physical exam, "PAD" a pad, "ADD" a word); names only, no codes (SNOMED CT needs a
licence to redistribute). Deliberately conservative: a wording goes in only if it means the
condition on its own ("diabetes" stays "diabetes mellitus", not type 2). Also:

- ``measure_condition``: "high cholesterol", "low potassium" (a measurement word plus an
  analyte, which the chemical tagger reads as a medicine) → the condition it names.
- ``is_service``: "Depression screening", "diabetic eye exam": a test or service named after a
  condition, not the condition.
"""

from __future__ import annotations

import re

_CANON: dict[str, tuple[str, ...]] = {
    "hypertension": ("htn", "high blood pressure", "elevated blood pressure", "raised blood pressure",
                     "essential hypertension", "essential (primary) hypertension", "primary hypertension",
                     "hypertensive disorder", "hypertensive disease", "high bp", "hbp"),
    "type 2 diabetes mellitus": ("t2dm", "t2d", "dm2", "dm 2", "dm ii", "dmii", "dm type 2", "dm type ii", "niddm",
                                 "type 2 diabetes", "type ii diabetes", "type 2 dm", "type ii dm",
                                 "diabetes mellitus type 2", "diabetes mellitus, type 2", "diabetes type 2",
                                 "type ii diabetes mellitus", "adult-onset diabetes", "adult onset diabetes",
                                 "type 2 diabetes mellitus without complication",
                                 "type 2 diabetes mellitus without complications"),
    "type 1 diabetes mellitus": ("t1dm", "t1d", "dm1", "dm 1", "dm type 1", "iddm", "type 1 diabetes", "type i diabetes",
                                 "diabetes mellitus type 1", "diabetes mellitus, type 1", "diabetes type 1",
                                 "juvenile diabetes"),
    "diabetes mellitus": ("diabetes", "dm", "sugar diabetes"),
    "hyperlipidemia": ("hld", "high cholesterol", "elevated cholesterol", "raised cholesterol", "high lipids",
                       "hypercholesterolemia", "hypercholesterolaemia", "hyperlipidaemia", "dyslipidemia",
                       "dyslipidaemia", "mixed hyperlipidemia", "pure hypercholesterolemia", "elevated lipids",
                       "lipid disorder"),
    "hypertriglyceridemia": ("high triglycerides", "elevated triglycerides", "hypertriglyceridaemia"),
    "gastroesophageal reflux disease": ("gerd", "gord", "acid reflux", "reflux disease", "gastro-oesophageal reflux disease",
                                        "gastroesophageal reflux", "gastro-oesophageal reflux", "reflux esophagitis"),
    "coronary artery disease": ("cad", "coronary heart disease", "chd", "ischemic heart disease", "ischaemic heart disease",
                                "ihd", "atherosclerotic heart disease"),
    "heart failure": ("chf", "congestive heart failure", "hf", "ccf", "congestive cardiac failure", "cardiac failure"),
    "atrial fibrillation": ("afib", "a-fib", "a fib", "af", "paroxysmal atrial fibrillation"),
    "chronic obstructive pulmonary disease": ("copd", "chronic obstructive lung disease", "coad"),
    "chronic kidney disease": ("ckd", "chronic renal disease", "chronic renal insufficiency", "chronic renal failure"),
    "obstructive sleep apnea": ("osa", "obstructive sleep apnoea", "sleep apnea", "sleep apnoea"),
    "hypothyroidism": ("underactive thyroid", "low thyroid", "hypothyroid"),
    "hyperthyroidism": ("overactive thyroid", "hyperthyroid"),
    "osteoarthritis": ("oa", "degenerative joint disease", "djd", "degenerative arthritis"),
    "rheumatoid arthritis": ("ra",),
    "benign prostatic hyperplasia": ("bph", "enlarged prostate", "benign prostatic hypertrophy"),
    "depression": ("mdd", "major depressive disorder", "major depression", "depressive disorder", "clinical depression"),
    "generalized anxiety disorder": ("gad", "generalised anxiety disorder"),
    "attention deficit hyperactivity disorder": ("adhd", "attention deficit disorder"),
    "transient ischemic attack": ("tia", "transient ischaemic attack", "mini-stroke", "mini stroke"),
    "stroke": ("cva", "cerebrovascular accident"),
    "deep vein thrombosis": ("dvt", "deep venous thrombosis"),
    "pulmonary embolism": ("pulmonary embolus",),
    "peripheral artery disease": ("peripheral arterial disease", "peripheral vascular disease", "pvd"),
    "urinary tract infection": ("uti",),
    "osteoporosis": ("brittle bones",),
    "migraine": ("migraines", "migraine headache", "migraine headaches"),
    "obesity": ("morbid obesity", "severe obesity", "obese"),
    "iron deficiency anemia": ("iron deficiency anaemia", "ida", "iron-deficiency anemia", "iron-deficiency anaemia"),
    "anemia": ("anaemia",),
    "hypokalemia": ("low potassium", "hypokalaemia"),
    "hyperkalemia": ("high potassium", "hyperkalaemia", "elevated potassium"),
    "hyponatremia": ("low sodium", "hyponatraemia"),
    "hypoglycemia": ("low blood sugar", "low sugar", "hypoglycaemia", "low glucose"),
    "hyperglycemia": ("high blood sugar", "high sugar", "hyperglycaemia", "high glucose", "elevated glucose",
                      "elevated blood sugar"),
    "vitamin d deficiency": ("low vitamin d", "vit d deficiency", "vitamin d insufficiency"),
    "vitamin b12 deficiency": ("low b12", "low vitamin b12", "b12 deficiency"),
    "asthma": ("bronchial asthma",),
    "eczema": ("atopic dermatitis",),
}
_LOOKUP = {k: k for k in _CANON} | {v: k for k, vs in _CANON.items() for v in vs}


def _key(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").lower()).strip(" .,;:")
    return re.sub(r"\s*\(disorder\)$|, unspecified$|,? not otherwise specified$|,? nos$", "", t)


def canonical(text: str) -> str:
    """The condition's plain name ("HTN" → "hypertension", "Elevated cholesterol" →
    "hyperlipidemia"), or the lower-cased text when it is not one of the common ones."""
    k = _key(text)
    return _LOOKUP.get(k) or _LOOKUP.get(k.replace("-", " ")) or k


def is_known(text: str) -> bool:
    k = _key(text)
    return k in _LOOKUP or k.replace("-", " ") in _LOOKUP


# A measurement word and an analyte: the chemical tagger reads "cholesterol" in "high
# cholesterol" as a medicine (cholesterol is an RxNorm ingredient).
_MEASURE_BEFORE = re.compile(r"\b(high|elevated|raised|increased|low|decreased|borderline high)\s+(?:blood\s+)?$", re.I)


def measure_condition(text: str, start: int, end: int) -> tuple[int, str] | None:
    """(new start, condition name) when ``text[start:end]`` is an analyte after "high" or "low"
    that together name a known condition ("high cholesterol" → hyperlipidemia), else None."""
    m = _MEASURE_BEFORE.search(text[max(0, start - 30):start])
    if not m:
        return None
    s = start - (len(text[max(0, start - 30):start]) - m.start())
    phrase = text[s:end]
    if not is_known(phrase):
        return None
    return s, canonical(phrase)


# A condition word directly followed by one of these names a test or a service ("Depression
# screening", "diabetic eye exam", "diabetes education"), not the person's condition.
_SERVICE_AFTER = re.compile(
    r"^[\s-]{0,3}(?:(?:eye|foot|retinal|skin|kidney|lab|blood)\s+)?"
    r"(?:screening|screen|exam(?:ination)?s?|education|teaching|class(?:es)?|test(?:ing|s)?|panel|"
    r"check(?:-?up)?|assessment|questionnaire|counsel(?:l)?ing|clinic|program(?:me)?|consult(?:ation)?|"
    r"referral|follow-?up|management plan|prevention|risk assessment|vaccin(?:e|ation)s?|immuni[sz]ation|"
    r"shot|booster)\b",
    re.I,
)


def is_service(text: str, end: int) -> bool:
    """Whether the condition words ending at ``end`` name a test or service instead."""
    return bool(_SERVICE_AFTER.match(text[end:end + 40]))
