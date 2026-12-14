"""Synthetic clinical-text set for entity tagging. Written 2026-12-07, frozen before any model ran.

Every name, date and number is invented. Gold entries are (mention, label, assertion[, nth]).
`nth` picks the occurrence (0-based, case-insensitive) when a mention repeats; "*" = every
occurrence. Labels: condition, medication, procedure, test, anatomy. Assertion: present,
negated, family, historical, possible. IGNORE spans count neither as hits nor as false
positives (debatable spans: allergens that are not drugs, devices).
"""

DOCS = [
    # 1 adult GP follow-up, abbreviations, negation, family history
    dict(
        id="gp_followup",
        text=(
            "Visit note 03/14/2026. 54 y/o M with HTN and T2DM here for follow-up. Reports "
            "occasional heartburn after meals. Denies chest pain or shortness of breath. Current "
            "meds: lisinopril 20 mg daily, metformin 1000 mg BID, atorvastatin 40 mg at night. "
            "A1c today 7.4%, up from 6.9% in October. BP 142/88. Plan: increase lisinopril to "
            "40 mg, start omeprazole 20 mg before breakfast, recheck A1c and lipid panel in 3 "
            "months. Father had a heart attack at 61."
        ),
        gold=[
            ("HTN", "condition", "present"),
            ("T2DM", "condition", "present"),
            ("heartburn", "condition", "present"),
            ("chest pain", "condition", "negated"),
            ("shortness of breath", "condition", "negated"),
            ("lisinopril", "medication", "present", "*"),
            ("metformin", "medication", "present"),
            ("atorvastatin", "medication", "present"),
            ("A1c", "test", "present", "*"),
            ("BP", "test", "present"),
            ("omeprazole", "medication", "present"),
            ("lipid panel", "test", "present"),
            ("heart attack", "condition", "family"),
        ],
        ignore=[],
    ),
    # 2 child, brand name, exam anatomy
    dict(
        id="peds_ear",
        text=(
            "Lily, age 4, seen for ear pain and fever of 102.3 F for two days. Exam: right "
            "tympanic membrane red and bulging. Diagnosis: acute otitis media, right ear. "
            "Prescribed amoxicillin 400 mg/5 mL, 5 mL twice daily for 10 days. Children's "
            "Tylenol as needed for fever. No rash. Vaccines up to date; flu shot given today. "
            "Return if symptoms not improving in 48-72 hours."
        ),
        gold=[
            ("ear pain", "condition", "present"),
            ("fever", "condition", "present", "*"),
            ("tympanic membrane", "anatomy", "present"),
            ("acute otitis media", "condition", "present"),
            ("right ear", "anatomy", "present"),
            ("amoxicillin", "medication", "present"),
            ("Children's Tylenol", "medication", "present"),
            ("rash", "condition", "negated"),
            ("flu shot", "procedure", "present"),
        ],
        ignore=["Vaccines"],
    ),
    # 3 discharge summary
    dict(
        id="discharge",
        text=(
            "DISCHARGE SUMMARY\nAdmitted: 08/02/2026  Discharged: 08/05/2026\n"
            "Principal diagnosis: Community acquired pneumonia, left lower lobe.\n"
            "Secondary: COPD, atrial fibrillation on apixaban.\n"
            "Hospital course: Chest X-ray showed LLL consolidation. Treated with IV ceftriaxone "
            "and azithromycin, transitioned to oral cefpodoxime. Blood cultures negative. "
            "Echocardiogram showed normal EF.\n"
            "Discharge medications: cefpodoxime 200 mg BID x 5 days, apixaban 5 mg BID, "
            "tiotropium inhaler daily, albuterol inhaler PRN.\n"
            "Follow up with PCP in 1 week; repeat chest x-ray in 6 weeks."
        ),
        gold=[
            ("Community acquired pneumonia", "condition", "present"),
            ("left lower lobe", "anatomy", "present"),
            ("COPD", "condition", "present"),
            ("atrial fibrillation", "condition", "present"),
            ("apixaban", "medication", "present", "*"),
            ("Chest X-ray", "test", "present", "*"),
            ("LLL", "anatomy", "present"),
            ("consolidation", "condition", "present"),
            ("ceftriaxone", "medication", "present"),
            ("azithromycin", "medication", "present"),
            ("cefpodoxime", "medication", "present", "*"),
            ("Blood cultures", "test", "present"),
            ("Echocardiogram", "test", "present"),
            ("tiotropium", "medication", "present"),
            ("albuterol", "medication", "present"),
        ],
        ignore=["EF", "inhaler"],
    ),
    # 4 pharmacy label, OCR capitals
    dict(
        id="pharmacy_label",
        text=(
            "CVS pharmacy  Rx# 4471902\nMARGARET OKAFOR\nSERTRALINE 50MG TABLETS\n"
            "TAKE 1 TABLET BY MOUTH EVERY DAY\nQty: 30  Refills: 2\nDr. A. Patel\n"
            "Generic for ZOLOFT\nMay cause drowsiness. Do not drink alcohol."
        ),
        gold=[
            ("SERTRALINE", "medication", "present"),
            ("ZOLOFT", "medication", "present"),
            ("drowsiness", "condition", "possible"),
        ],
        ignore=["alcohol", "MOUTH"],
    ),
    # 5 parent's own words, brand names, lower case
    dict(
        id="parent_note",
        text=(
            "Noah had a bad wheezy night again, used his inhaler (the blue one, ventolin) 3 "
            "times. Coughing mostly at night. Gave him zyrtec for the hay fever. Doctor thinks "
            "it might be asthma, wants to do a breathing test next month. No fever this time."
        ),
        gold=[
            ("wheezy", "condition", "present"),
            ("ventolin", "medication", "present"),
            ("Coughing", "condition", "present"),
            ("zyrtec", "medication", "present"),
            ("hay fever", "condition", "present"),
            ("asthma", "condition", "possible"),
            ("breathing test", "test", "present"),
            ("fever", "condition", "negated", 1),
        ],
        ignore=["inhaler"],
    ),
    # 6 lab report text
    dict(
        id="lab_report",
        text=(
            "Comprehensive Metabolic Panel\nGlucose 128 mg/dL (H) 70-99\n"
            "Creatinine 1.4 mg/dL (H) 0.6-1.2\neGFR 52 mL/min/1.73m2 (L)\n"
            "Potassium 4.6 mmol/L 3.5-5.1\nALT 22 U/L\n"
            "Comment: Results consistent with stage 3a chronic kidney disease. Recommend urine "
            "albumin-to-creatinine ratio."
        ),
        gold=[
            ("Comprehensive Metabolic Panel", "test", "present"),
            ("Glucose", "test", "present"),
            ("Creatinine", "test", "present"),
            ("eGFR", "test", "present"),
            ("Potassium", "test", "present"),
            ("ALT", "test", "present"),
            ("chronic kidney disease", "condition", "present"),
            ("urine albumin-to-creatinine ratio", "test", "present"),
        ],
        ignore=[],
    ),
    # 7 specialist letter, history, possibility, family
    dict(
        id="memory_clinic",
        text=(
            "Dear Dr. Nguyen, I saw Mrs. Rosa Delgado (DOB 02/11/1941) today in the memory "
            "clinic. She has a history of breast cancer treated with lumpectomy in 2009 and "
            "hypothyroidism on levothyroxine 75 mcg. Her daughter reports increasing "
            "forgetfulness over the past year. MoCA score 21/30. MRI brain showed mild "
            "generalized atrophy without evidence of stroke. Impression: mild cognitive "
            "impairment, possibly early Alzheimer's disease. I have started donepezil 5 mg at "
            "bedtime. Her mother also had dementia."
        ),
        gold=[
            ("breast cancer", "condition", "historical"),
            ("lumpectomy", "procedure", "historical"),
            ("hypothyroidism", "condition", "present"),
            ("levothyroxine", "medication", "present"),
            ("forgetfulness", "condition", "present"),
            ("MoCA", "test", "present"),
            ("MRI brain", "test", "present"),
            ("atrophy", "condition", "present"),
            ("stroke", "condition", "negated"),
            ("mild cognitive impairment", "condition", "present"),
            ("Alzheimer's disease", "condition", "possible"),
            ("donepezil", "medication", "present"),
            ("dementia", "condition", "family"),
        ],
        ignore=["brain", "memory clinic"],
    ),
    # 8 emergency note
    dict(
        id="ed_note",
        text=(
            "ED note: 33F presents with sudden severe headache, worst of her life, with neck "
            "stiffness and vomiting. No head trauma. CT head without contrast negative; lumbar "
            "puncture performed. Given ondansetron 4 mg IV and morphine 2 mg IV. Hx of "
            "migraines, takes sumatriptan as needed. Allergic to penicillin (hives)."
        ),
        gold=[
            ("headache", "condition", "present"),
            ("neck stiffness", "condition", "present"),
            ("vomiting", "condition", "present"),
            ("head trauma", "condition", "negated"),
            ("CT head", "test", "present"),
            ("lumbar puncture", "procedure", "present"),
            ("ondansetron", "medication", "present"),
            ("morphine", "medication", "present"),
            ("migraines", "condition", "historical"),
            ("sumatriptan", "medication", "present"),
            ("penicillin", "medication", "present"),
            ("hives", "condition", "present"),
        ],
        ignore=["neck"],
    ),
    # 9 pregnancy
    dict(
        id="prenatal",
        text=(
            "Prenatal visit, 28 weeks. Glucose tolerance test 1 hour: 152 mg/dL, elevated. Will "
            "schedule 3-hour GTT to rule out gestational diabetes. Taking prenatal vitamins and "
            "iron supplement. Mild ankle swelling, no headaches or visual changes. Fetal heart "
            "rate 145."
        ),
        gold=[
            ("Glucose tolerance test", "test", "present"),
            ("GTT", "test", "present"),
            ("gestational diabetes", "condition", "possible"),
            ("prenatal vitamins", "medication", "present"),
            ("iron supplement", "medication", "present"),
            ("ankle swelling", "condition", "present"),
            ("headaches", "condition", "negated"),
            ("visual changes", "condition", "negated"),
            ("Fetal heart rate", "test", "present"),
        ],
        ignore=["ankle"],
    ),
    # 10 procedure report
    dict(
        id="colonoscopy",
        text=(
            "Colonoscopy report. Indication: screening, family history of colon cancer "
            "(father). Findings: two 4 mm polyps in the sigmoid colon removed with cold snare "
            "polypectomy. Mild internal hemorrhoids. Recommend repeat colonoscopy in 5 years. "
            "Pathology pending."
        ),
        gold=[
            ("Colonoscopy", "procedure", "present", "*"),
            ("colon cancer", "condition", "family"),
            ("polyps", "condition", "present"),
            ("sigmoid colon", "anatomy", "present"),
            ("cold snare polypectomy", "procedure", "present"),
            ("internal hemorrhoids", "condition", "present"),
        ],
        ignore=["Pathology", "screening"],
    ),
    # 11 skin
    dict(
        id="derm",
        text=(
            "Mole on upper back, 7 mm, irregular border, darker than others. Dermatologist did "
            "a shave biopsy. Result: dysplastic nevus with moderate atypia, no melanoma. Use "
            "sunscreen SPF 50. Next skin check in 6 months."
        ),
        gold=[
            ("Mole", "condition", "present"),
            ("upper back", "anatomy", "present"),
            ("shave biopsy", "procedure", "present"),
            ("dysplastic nevus", "condition", "present"),
            ("melanoma", "condition", "negated"),
            ("skin check", "procedure", "present"),
        ],
        ignore=["sunscreen", "atypia", "skin"],
    ),
    # 12 immunizations and allergies list
    dict(
        id="imm_allergy",
        text=(
            "Immunizations: Tdap 05/2021, MMR x2, influenza vaccine 10/2026, COVID-19 vaccine "
            "(Pfizer) 09/2026.\nAllergies: sulfa drugs (rash), peanuts (anaphylaxis), latex."
        ),
        gold=[
            ("Tdap", "medication", "present"),
            ("MMR", "medication", "present"),
            ("influenza vaccine", "medication", "present"),
            ("COVID-19 vaccine", "medication", "present"),
            ("sulfa drugs", "medication", "present"),
            ("rash", "condition", "present"),
            ("anaphylaxis", "condition", "present"),
        ],
        ignore=["peanuts", "latex", "Pfizer", "Immunizations", "Allergies", "COVID-19"],
    ),
]


# Held-out notes: written after the tagger was built, never used to tune it.
HELDOUT = [
    dict(id="h_med_list", text=(
        "Current medications per patient:\n- Synthroid 88 mcg every morning\n- Losartan 50mg daily\n"
        "- Ozempic 0.5 mg weekly injection\n- Vitamin D3 2000 IU\n- Advil as needed for knee pain\n"
        "Stopped: hydrochlorothiazide (low sodium)."),
        gold=[("Synthroid", "medication", "present"), ("Losartan", "medication", "present"),
              ("Ozempic", "medication", "present"), ("Vitamin D3", "medication", "present"),
              ("Advil", "medication", "present"), ("knee pain", "condition", "present"),
              ("hydrochlorothiazide", "medication", "present"), ("low sodium", "condition", "present")],
        ignore=["sodium"]),
    dict(id="h_mental_health", text=(
        "Follow-up for generalized anxiety disorder and insomnia. Sleeping better on trazodone 50 mg "
        "at night. Escitalopram increased to 15 mg. No suicidal ideation. Her sister has bipolar "
        "disorder. Discussed possible ADHD; will screen next visit."),
        gold=[("generalized anxiety disorder", "condition", "present"), ("insomnia", "condition", "present"),
              ("trazodone", "medication", "present"), ("Escitalopram", "medication", "present"),
              ("suicidal ideation", "condition", "negated"), ("bipolar disorder", "condition", "family"),
              ("ADHD", "condition", "possible")],
        ignore=[]),
    dict(id="h_toddler", text=(
        "Ella (18 months) has had a runny nose and a temp of 38.9 since yesterday, pulling at her left "
        "ear. Gave Calpol at 7pm. Eating less but still drinking. No vomiting, no rash. Nurse line said "
        "probably a viral infection, could be an ear infection, see GP if not better in 2 days."),
        gold=[("runny nose", "condition", "present"), ("Calpol", "medication", "present"),
              ("vomiting", "condition", "negated"), ("rash", "condition", "negated"),
              ("viral infection", "condition", "possible"), ("ear infection", "condition", "possible")],
        ignore=["temp", "left ear", "ear"]),
    dict(id="h_ocr_discharge", text=(
        "DIAGNOSES: 1. NSTEMI  2. TYPE 2 DIABETES MELLITUS  3. HYPERLIPIDEMIA\n"
        "PROCEDURE: CARDIAC CATHETERIZATION WITH DRUG ELUTING STENT TO LAD\n"
        "DISCHARGE MEDS: ASPIRIN 81 MG DAILY, CLOPIDOGREL 75 MG DAILY, METOPROLOL SUCCINATE 25 MG, "
        "ROSUVASTATIN 40 MG, NITROGLYCERIN 0.4 MG SL PRN CHEST PAIN"),
        gold=[("NSTEMI", "condition", "present"), ("TYPE 2 DIABETES MELLITUS", "condition", "present"),
              ("HYPERLIPIDEMIA", "condition", "present"), ("ASPIRIN", "medication", "present"),
              ("CLOPIDOGREL", "medication", "present"), ("METOPROLOL SUCCINATE", "medication", "present"),
              ("ROSUVASTATIN", "medication", "present"), ("NITROGLYCERIN", "medication", "present"),
              ("CHEST PAIN", "condition", "possible")],
        ignore=["DRUG ELUTING STENT", "LAD", "CARDIAC CATHETERIZATION"]),
    dict(id="h_ob", text=(
        "G2P1 at 34 weeks with gestational hypertension, BP 148/94. Started labetalol 200 mg twice "
        "daily. Denies headache or blurred vision. Urine protein negative. Low-dose aspirin since "
        "12 weeks. Previous pregnancy complicated by preeclampsia."),
        gold=[("gestational hypertension", "condition", "present"), ("labetalol", "medication", "present"),
              ("headache", "condition", "negated"), ("blurred vision", "condition", "negated"),
              ("aspirin", "medication", "present"), ("preeclampsia", "condition", "historical")],
        ignore=["Urine protein", "protein"]),
    dict(id="h_grandad", text=(
        "Grandad's tablets got mixed up this week. He takes warfarin for his AF, plus Eliquis was "
        "added by mistake at the hospital, so he had a nosebleed on Tuesday. GP stopped the Eliquis. "
        "INR on Friday was 3.1. He also has gout and uses allopurinol."),
        gold=[("warfarin", "medication", "present"), ("AF", "condition", "present"),
              ("Eliquis", "medication", "present", "*"), ("nosebleed", "condition", "present"),
              ("gout", "condition", "present"), ("allopurinol", "medication", "present")],
        ignore=["INR", "tablets"]),
]


def resolve(doc):
    """Return gold as list of dicts with character offsets; and ignore spans."""
    low = doc["text"].lower()

    def occurrences(m):
        out, i = [], 0
        while (j := low.find(m.lower(), i)) >= 0:
            out.append((j, j + len(m)))
            i = j + 1
        if not out:
            raise ValueError(f"{doc['id']}: {m!r} not found")
        return out

    gold = []
    for g in doc["gold"]:
        mention, label, assertion = g[:3]
        nth = g[3] if len(g) > 3 else 0
        occ = occurrences(mention)
        picks = occ if nth == "*" else [occ[nth]]
        for s, e in picks:
            gold.append(dict(start=s, end=e, text=doc["text"][s:e], label=label, assertion=assertion))
    ign = [se for m in doc["ignore"] for se in occurrences(m)]
    return gold, ign
