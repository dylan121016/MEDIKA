# Sources

Where MEDIKA's medical reference data comes from, its licence, and how it was checked.

## Offline guides and care notes

The [reading guides](../server/medika/knowledge/guides.py) and [care notes](../server/medika/knowledge/care.py) are short original explanations linked to public sources. They are readable offline. Opening an external link is optional. Every chart value comes from the selected profile. A guide does not set a patient's reference interval or treatment target. The iPhone dictionary is generated from the [same catalog](../companion/glossary.py).

For context, see [how to understand results and differences between labs](https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/) and [recognizing medical emergencies](https://medlineplus.gov/ency/article/001927.htm).

| Topic | Source checked in December 2026 |
| --- | --- |
| A1c and daily glucose | [MedlinePlus](https://medlineplus.gov/lab-tests/hemoglobin-a1c-hba1c-test/) |
| Timing and blood sugar | [MedlinePlus](https://medlineplus.gov/lab-tests/blood-glucose-test/) |
| Reading a cholesterol panel | [MedlinePlus](https://medlineplus.gov/lab-tests/cholesterol-levels/) |
| Meals and triglycerides | [MedlinePlus](https://medlineplus.gov/lab-tests/triglycerides-test/) |
| Understanding iron stores | [MedlinePlus](https://medlineplus.gov/lab-tests/ferritin-blood-test/) |
| Iron in storage and in transit | [MedlinePlus](https://medlineplus.gov/lab-tests/iron-tests/) |
| The protein that carries oxygen | [MedlinePlus](https://medlineplus.gov/lab-tests/hemoglobin-test/) |
| Counting red blood cells | [MedlinePlus](https://medlineplus.gov/lab-tests/red-blood-cell-rbc-count/) |
| How much space red cells take up | [MedlinePlus](https://medlineplus.gov/lab-tests/hematocrit-test/) |
| Putting a blood count together | [MedlinePlus](https://medlineplus.gov/lab-tests/complete-blood-count-cbc/) |
| Percentages and absolute counts | [MedlinePlus](https://medlineplus.gov/lab-tests/blood-differential/) |
| How to read eGFR | [MedlinePlus](https://medlineplus.gov/lab-tests/estimated-glomerular-filtration-rate-egfr-and-gfr-tests/) |
| Creatinine and kidney filtration | [MedlinePlus](https://medlineplus.gov/lab-tests/creatinine-test/) |
| Protein in a urine sample | [MedlinePlus](https://medlineplus.gov/lab-tests/microalbumin-creatinine-ratio/) |
| The thyroid signal | [MedlinePlus](https://medlineplus.gov/lab-tests/tsh-thyroid-stimulating-hormone-test/) |
| Free and total thyroid hormone | [MedlinePlus](https://medlineplus.gov/lab-tests/thyroxine-t4-test/) |
| Reading liver tests as a group | [MedlinePlus](https://medlineplus.gov/lab-tests/liver-function-tests/) |
| Fluid balance and electrolytes | [MedlinePlus](https://medlineplus.gov/lab-tests/electrolyte-panel/) |
| Total and ionized calcium | [MedlinePlus](https://medlineplus.gov/lab-tests/calcium-blood-test/) |
| A signal of inflammation | [MedlinePlus](https://medlineplus.gov/lab-tests/c-reactive-protein-crp-test/) |
| Vitamin D and bone health | [MedlinePlus](https://medlineplus.gov/lab-tests/vitamin-d-test/) |
| B vitamins and red cells | [MedlinePlus](https://medlineplus.gov/lab-tests/vitamin-b-test/) |
| Iron supplements and food | [MedlinePlus](https://medlineplus.gov/ency/article/007478.htm) |
| Ferrous sulfate and drinks | [NHS](https://www.nhs.uk/medicines/ferrous-sulfate/how-and-when-to-take-ferrous-sulfate/) |
| Pain medicines and the kidneys | [NIDDK](https://www.niddk.nih.gov/health-information/kidney-disease/keeping-kidneys-safe) |
| Missed or delayed medicines | [NHS Specialist Pharmacy Service](https://sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines/) |
| Swollen ankles, feet and legs | [NHS](https://www.nhs.uk/conditions/oedema/) |
| Ibuprofen for children | [MedlinePlus](https://medlineplus.gov/ency/patientinstructions/000772.htm) |
| Acetaminophen for children | [MedlinePlus](https://medlineplus.gov/ency/patientinstructions/000783.htm) |
| Fever in children | [NHS](https://www.nhs.uk/symptoms/fever-in-children/) |
| Nausea in early pregnancy | [NHS](https://www.nhs.uk/pregnancy/common-symptoms/vomiting-and-morning-sickness/) |
| Urgent warning signs during and after pregnancy | [CDC](https://www.cdc.gov/hearher/maternal-warning-signs/index.html) |

## Data exchanged with other apps

The selective report uses an [HL7 FHIR R4 collection Bundle](https://hl7.org/fhir/R4/bundle.html) with [Observation](https://hl7.org/fhir/R4/observation.html) entries. A snapshot alone cannot establish that a laboratory has finalized a result. The reader checks [patient references](https://hl7.org/fhir/R4/references.html) and preserves relevant [status information](https://hl7.org/fhir/R4/codesystem-observation-status.html). See the [HL7 v2 field sources](importing.md#hl7-v2-lab-reports) for the separate file reader. CSV exports use [formula-injection precautions](https://owasp.org/www-community/attacks/CSV_Injection). Treat third-party spreadsheet contents as untrusted.

For Apple imports see [Accessing Health Records](https://developer.apple.com/documentation/healthkit/accessing-health-records) and the [companion data boundary](security.md#iphone-transfers).

## MedlinePlus health topics

Used by `server/medika/knowledge/references.py` (offline reference texts cited in answers as
`[[ref:medlineplus:<slug>]]`).

- **What:** the MedlinePlus health-topics XML from the U.S. National Library of Medicine.
  Listed at <https://medlineplus.gov/xml.html>; the file names are dated and change daily:
  `https://medlineplus.gov/xml/mplus_topics_YYYY-MM-DD.xml` and the compressed
  `https://medlineplus.gov/xml/mplus_topics_compressed_YYYY-MM-DD.zip`. `medika knowledge
  build` reads the listing page and takes the newest zip (falls back to the newest XML).
- **Measured 2026-12-07** (file dated 2026-12-05): zip 4.6 MB, XML 30.1 MB, 2,033 topics
  (1,017 English, 1,016 Spanish). The built FTS5 index (`<vault>/knowledge/medlineplus.db`)
  is 3.8 MB with 1,017 English topics; download plus build took 0.6 s on this Mac and line.
- **What we keep:** for each English topic only its title, URL, "also called" and "see
  reference" names, and the `full-summary` text (HTML stripped). One topic (Eczema) ships an
  empty summary; its page description (`meta-desc`) stands in. Linked sites (`<site>`),
  which include copyrighted A.D.A.M. encyclopedia articles, are never kept.
- **Bundled seed:** `server/medika/knowledge/data/medlineplus_seed.json`, 142 topics chosen
  for a family app (fever, coughs and colds, children's illnesses, labs, heart and diabetes,
  injuries and first aid, mental health, pregnancy, older adults, medicines), from the
  2026-12-05 file, 0.41 MB. Used until the full index is built.
- **Licence, verified 2026-12-07** on
  <https://medlineplus.gov/about/using/usingcontent/>: "Works produced by the federal
  government are not copyrighted under U.S. law. You may reproduce, redistribute, and link
  freely to non-copyrighted content, including on social media. MedlinePlus information that
  is in the public domain includes the following areas, in both English and Spanish: …
  Summaries on health topic pages …" The same page lists as copyrighted: A.D.A.M. Medical
  Encyclopedia content, ASHP drug monographs, Natural Medicines herb monographs, and most
  images. MEDIKA keeps none of those.
- **Attribution** (requested by NLM): "Source: MedlinePlus, National Library of Medicine."
  (`references.ATTRIBUTION`). The interface should show it wherever a MedlinePlus reference
  is shown.
- **Download etiquette:** User-Agent `MEDIKA/0.1 (+offline health reference index)`, no
  personal data, started only by the user (installer or `medika knowledge build`).

## CDC growth charts

Used by `server/medika/knowledge/growth.py` (children's BMI-for-age percentile).

- **What:** CDC 2000 growth charts, BMI-for-age LMS parameters, ages 2 to 20 years,
  `https://www.cdc.gov/growthcharts/data/zscore/bmiagerev.csv` (linked from
  <https://www.cdc.gov/growthcharts/percentile_data_files.htm>). Downloaded 2026-12-07
  (server Last-Modified 2024-05-07), shipped unchanged as
  `server/medika/knowledge/data/cdc_bmiagerev.csv` (sha256
  `cbeea0e8d500ee15c652f3fdc45bcd02cb9c15d4d1e86f4d8048bbfea8d166e5`; 219 rows per sex, ages
  24, 24.5, 25.5 … 240.5 months; Sex 1 = male, 2 = female; the header row repeats before the
  female rows).
- **Licence:** a U.S. government work (CDC National Center for Health Statistics), public
  domain.
- **Method:** z = ((BMI/M)^L − 1)/(L·S) (ln(BMI/M)/S when L = 0), percentile = Φ(z), with
  L, M, S interpolated linearly between rows. Categories as the CDC defines them: under 5th
  underweight, 5th to under 85th healthy weight, 85th to under 95th overweight, 95th and over
  obesity. Checked against the file's own published P3–P97 columns for every row of both
  sexes (largest difference under 0.05 percentile points; `tests/brain/test_growth.py`).
- **Limit:** above the 97th percentile the LMS curves are imprecise; the CDC's 2022 extended
  BMI charts express severe obesity as a percentage of the 95th percentile (120% or more), so
  `growth.percent_of_95th` is provided. The extended-chart parameters themselves are not
  bundled.

## Lab and vital reference ranges

Used by `server/medika/knowledge/labs.py` (123 labs and vitals: names, LOINC codes, synonyms,
units, reference ranges by age and sex, critical thresholds). Every number below was read
from the page named, accessed 2026-12-07; the text MEDIKA shows ("what this measures") is our
own wording, never copied. Labs differ: the range printed on a person's own report always
wins over this table (`labs.flag` prefers `ref_low`/`ref_high`).

**Encyclopedia pages are copyrighted.** The MedlinePlus Medical Encyclopedia
(`medlineplus.gov/ency/...`) is A.D.A.M. content. Its footer forbids copying, indexing and
any AI use of the content. We only read the published numeric reference intervals there
(facts, cited below) and wrote nothing of its text into MEDIKA; no encyclopedia text may be
bundled, indexed or shown. Pages under `medlineplus.gov/lab-tests/` and health-topic pages
are NLM works (public domain).

Conventions in the table: limits are inclusive, written the way US labs print them ("under
100" is stored as 0–99 with the words "Under 100 mg/dL"). Adult bands start at 18 so a child
never receives an adult range unless a source gives one for children. When age is unknown,
adult bands apply. Critical thresholds are applied inclusively (≤ low, ≥ high), which is the
form the Iowa hematology list uses and one unit more cautious than its "less than / greater
than" chemistry columns.

| Key | Source | URL | What was taken |
|---|---|---|---|
| mp-cbc | MedlinePlus Encyclopedia, CBC blood test | https://medlineplus.gov/ency/article/003642.htm | MCV 80–100 fL |
| mp-wbc | MedlinePlus Encyclopedia, WBC count | https://medlineplus.gov/ency/article/003643.htm | WBC 4.5–11.0 ×10³/µL (adult) |
| mp-rbc | MedlinePlus Encyclopedia, RBC count | https://medlineplus.gov/ency/article/003644.htm | RBC M 4.2–5.7, F 3.8–5.1 ×10⁶/µL |
| mp-hgb | MedlinePlus Encyclopedia, Hemoglobin | https://medlineplus.gov/ency/article/003645.htm | M 13.8–17.2, F 12.1–15.1, newborn 14–24, infant 9.5–14 g/dL |
| mp-hct | MedlinePlus Encyclopedia, Hematocrit | https://medlineplus.gov/ency/article/003646.htm | M 37–48, F 34–43, newborn 45–61, infant 32–42 % |
| mp-indices | MedlinePlus Encyclopedia, RBC indices | https://medlineplus.gov/ency/article/003648.htm | MCH F 26–33, M 27–33 pg; MCHC 32–36 g/dL |
| mp-plt | MedlinePlus Encyclopedia, Platelet count | https://medlineplus.gov/ency/article/003647.htm | 150–400 ×10³/µL |
| mp-diff | MedlinePlus Encyclopedia, Blood differential | https://medlineplus.gov/ency/article/003657.htm | Neutrophils 40–60, lymphocytes 20–40, monocytes 2–8, eosinophils 1–4, basophils 0.5–1, bands 0–3 % |
| mp-eos | MedlinePlus Encyclopedia, Eosinophil count | https://medlineplus.gov/ency/article/003649.htm | Under 500 cells/µL |
| mp-cmp | MedlinePlus Encyclopedia, Comprehensive metabolic panel | https://medlineplus.gov/ency/article/003468.htm | Total protein 6.0–8.3 g/dL (wider of the two MedlinePlus ranges; the total-protein page says 6.5–8.1) |
| mp-glucose | MedlinePlus Encyclopedia, Blood sugar test | https://medlineplus.gov/ency/article/003482.htm | Fasting 70–99 mg/dL; random usually ≤125 |
| mp-bun | MedlinePlus Encyclopedia, BUN | https://medlineplus.gov/ency/article/003474.htm | 6–20 mg/dL |
| mp-creat | MedlinePlus Encyclopedia, Creatinine blood test | https://medlineplus.gov/ency/article/003475.htm | M 0.7–1.3, F 0.5–0.95 mg/dL |
| mp-na | MedlinePlus Encyclopedia, Sodium blood test | https://medlineplus.gov/ency/article/003481.htm | 135–145 mEq/L |
| mp-k | MedlinePlus Encyclopedia, Potassium test | https://medlineplus.gov/ency/article/003484.htm | 3.7–5.2 mEq/L |
| mp-cl | MedlinePlus Encyclopedia, Chloride test | https://medlineplus.gov/ency/article/003485.htm | 98–107 mEq/L |
| mp-co2 | MedlinePlus Encyclopedia, CO2 blood test | https://medlineplus.gov/ency/article/003469.htm | 23–29 mEq/L |
| mp-ca | MedlinePlus Encyclopedia, Calcium blood test | https://medlineplus.gov/ency/article/003477.htm | 8.8–10.3 mg/dL |
| mp-ica | MedlinePlus Encyclopedia, Calcium ionized | https://medlineplus.gov/ency/article/003486.htm | Children 4.8–5.3, adults 4.8–5.6 mg/dL |
| mp-alb | MedlinePlus Encyclopedia, Albumin | https://medlineplus.gov/ency/article/003480.htm | 3.4–5.4 g/dL |
| mp-bili | MedlinePlus Encyclopedia, Bilirubin | https://medlineplus.gov/ency/article/003479.htm | Total 0.1–1.2, direct under 0.3 mg/dL |
| mp-alp | MedlinePlus Encyclopedia, ALP | https://medlineplus.gov/ency/article/003470.htm | 40–129 U/L; higher in growing children and pregnancy |
| mp-alt | MedlinePlus Encyclopedia, ALT | https://medlineplus.gov/ency/article/003473.htm | 4–36 U/L |
| mp-ast | MedlinePlus Encyclopedia, AST | https://medlineplus.gov/ency/article/003472.htm | 8–33 U/L |
| mp-ggt | MedlinePlus Encyclopedia, GGT | https://medlineplus.gov/ency/article/003458.htm | 5–40 U/L |
| mp-lipids | MedlinePlus Lab Tests, Cholesterol levels (NLM, public domain) | https://medlineplus.gov/lab-tests/cholesterol-levels/ | Age ≤19: total <170, non-HDL <120, LDL <110, HDL >45; age ≥20: total <200, non-HDL <130, LDL <100, HDL ≥40 men / ≥50 women (≥60 best) |
| nhlbi-chol | NHLBI, Blood cholesterol: diagnosis | https://www.nhlbi.nih.gov/health/blood-cholesterol/diagnosis | Non-HDL <130; HDL ≥40 men, ≥50 women |
| mp-tg | MedlinePlus Encyclopedia, Triglyceride level | https://medlineplus.gov/ency/article/003493.htm | <150 normal; 150–199 borderline; 200–499 high; ≥500 very high |
| mp-vldl | MedlinePlus Encyclopedia, VLDL test | https://medlineplus.gov/ency/article/003494.htm | 2–30 mg/dL |
| mp-a1c | MedlinePlus Encyclopedia, A1C test | https://medlineplus.gov/ency/article/003640.htm | <5.7 normal; 5.7–6.4 prediabetes; ≥6.5 diabetes; many aim <7 |
| niddk-a1c | NIDDK, The A1C test and diabetes | https://www.niddk.nih.gov/health-information/diagnostic-tests/a1c-test | Normal below 5.7% |
| mp-tsh | MedlinePlus Encyclopedia, TSH test | https://medlineplus.gov/ency/article/003684.htm | 0.4–4.8 µU/mL |
| mp-ft4 | MedlinePlus Encyclopedia, Free T4 | https://medlineplus.gov/ency/article/003517.htm | 0.8–1.9 ng/dL (10.3–24.5 pmol/L) |
| mp-t3 | MedlinePlus Encyclopedia, T3 test | https://medlineplus.gov/ency/article/003687.htm | Total 78–158 ng/dL; free 210–440 pg/dL (2.1–4.4 pg/mL); age-specific under 20 |
| mp-tpo | MedlinePlus Encyclopedia, Thyroid peroxidase antibody | https://medlineplus.gov/ency/article/003556.htm | Negative is normal (no number) |
| mp-iron | MedlinePlus Encyclopedia, Serum iron / TIBC | https://medlineplus.gov/ency/article/003488.htm | Iron M 59–158, F 37–145 µg/dL; TIBC M 171–505, F 149–492; saturation M 20–50, F 15–45 % |
| mp-ferritin | MedlinePlus Encyclopedia, Ferritin | https://medlineplus.gov/ency/article/003490.htm | M 30–400, F 13–150 ng/mL |
| mp-b12 | MedlinePlus Encyclopedia, Vitamin B12 level | https://medlineplus.gov/ency/article/003705.htm | 299–1054 pg/mL |
| mp-folate | MedlinePlus Encyclopedia, Folic acid test | https://medlineplus.gov/ency/article/003686.htm | 2.7–17.0 ng/mL |
| mp-vitd | MedlinePlus Encyclopedia, 25-hydroxy vitamin D | https://medlineplus.gov/ency/article/003569.htm | Many experts recommend 30–80 ng/mL |
| mp-mg | MedlinePlus Encyclopedia, Magnesium | https://medlineplus.gov/ency/article/003487.htm | 1.7–2.2 mg/dL |
| mp-phos | MedlinePlus Encyclopedia, Phosphorus | https://medlineplus.gov/ency/article/003478.htm | Adults 2.8–4.5, children 4.0–7.0 mg/dL |
| mp-urate | MedlinePlus Encyclopedia, Uric acid | https://medlineplus.gov/ency/article/003476.htm | F 3.0–7.1, M 4.0–8.6 mg/dL |
| mp-crp | MedlinePlus Encyclopedia, C-reactive protein | https://medlineplus.gov/ency/article/003356.htm | Most healthy adults under 0.3 mg/dL (3 mg/L) |
| aha-cdc-hscrp | CDC/AHA 2003 statement as summarised by Cleveland Clinic J Med and AHA hsCRP toolkit | https://www.ccjm.org/content/ccjom/70/7/634.full.pdf ; https://professional.heart.org/en/-/media/PHD-Files/Education/hsCRP-Toolkit-for-Professionals.pdf | <1 low, 1–3 average, >3 mg/L higher risk; >10 suggests other inflammation (read via search summary, PDFs not opened) |
| mp-esr | MedlinePlus Encyclopedia, ESR | https://medlineplus.gov/ency/article/003638.htm | Men <50 y under 15, ≥50 under 20; women <50 under 20, ≥50 under 30; newborn 0–2; newborn to puberty 3–13 mm/h |
| mp-pt | MedlinePlus Encyclopedia, Prothrombin time | https://medlineplus.gov/ency/article/003652.htm | PT 11–13.5 s; INR 0.8–1.1; on warfarin usually 2.0–3.0 |
| mp-ptt | MedlinePlus Encyclopedia, PTT | https://medlineplus.gov/ency/article/003653.htm | 25–35 s |
| mp-sg | MedlinePlus Encyclopedia, Urine specific gravity | https://medlineplus.gov/ency/article/003587.htm | 1.005–1.030 |
| mp-uph | MedlinePlus Encyclopedia, Urine pH | https://medlineplus.gov/ency/article/003583.htm | 4.6–8.0 |
| mp-uacr | MedlinePlus Encyclopedia, Microalbuminuria test | https://medlineplus.gov/ency/article/003591.htm | Under 30 mg/g creatinine |
| nci-psa | National Cancer Institute, PSA test fact sheet | https://www.cancer.gov/types/prostate/psa-fact-sheet | Above 4.0 ng/mL generally considered abnormal; some use 2.5 (younger) or 5 (older) |
| mp-amylase | MedlinePlus Encyclopedia, Amylase | https://medlineplus.gov/ency/article/003464.htm | 40–140 U/L |
| mp-lipase | MedlinePlus Encyclopedia, Lipase | https://medlineplus.gov/ency/article/003465.htm | 0–160 U/L |
| mp-ck | MedlinePlus Encyclopedia, Creatine phosphokinase | https://medlineplus.gov/ency/article/003503.htm | Gives 10–120 mcg/L (mass units), so no U/L band is stored |
| mp-ldh | MedlinePlus Encyclopedia, Lactate dehydrogenase | https://medlineplus.gov/ency/article/003471.htm | 125–220 IU/L |
| mp-troponin | MedlinePlus Encyclopedia, Troponin test | https://medlineplus.gov/ency/article/007452.htm | No single number; labs set their own cutoffs (so no band) |
| mp-bnp | MedlinePlus Encyclopedia, BNP | https://medlineplus.gov/ency/article/007509.htm | Under 100 pg/mL suggests no heart failure |
| mp-lead | MedlinePlus Encyclopedia, Lead levels | https://medlineplus.gov/ency/article/003360.htm | Adults under 10, children under 3.5 µg/dL (CDC reference value) |
| mp-testo | MedlinePlus Encyclopedia, Testosterone | https://medlineplus.gov/ency/article/003707.htm | M 17–50: 249–836, M >50: 193–740, F 17–50: 8.4–48.1, F >50: 2.9–40.1 ng/dL |
| mp-e2 | MedlinePlus Encyclopedia, Estradiol | https://medlineplus.gov/ency/article/003711.htm | M 10–50; F premenopausal 30–400, postmenopausal 0–30 pg/mL (female bands not stored: menopause status unknown) |
| mp-cortisol | MedlinePlus Encyclopedia, Cortisol | https://medlineplus.gov/ency/article/003693.htm | 8 am: 5–25 µg/dL |
| mp-pth | MedlinePlus Encyclopedia, PTH | https://medlineplus.gov/ency/article/003690.htm | 10–65 pg/mL |
| mp-pulse | MedlinePlus Encyclopedia, Pulse | https://medlineplus.gov/ency/article/003399.htm | 0–1 mo 70–190; 1–11 mo 80–160; 1–2 y 80–130; 3–4 y 80–120; 5–6 y 75–115; 7–9 y 70–110; ≥10 y 60–100 |
| openstax-resp | OpenStax, Clinical Nursing Skills §15.6 Respiration (CC BY 4.0) | https://openstax.org/books/clinical-nursing-skills/pages/15-6-respiration | Infant 30–60, toddler 20–30, preschool 20–25, school age 14–22, adolescent 12–18, adult 12–20 breaths/min (age cut-offs between stages are ours) |
| mp-fever | MedlinePlus health topic, Fever (NLM) | https://medlineplus.gov/fever.html | Normal usually around 98.6 °F (37 °C) |
| aap-fever | American Academy of Pediatrics, HealthyChildren.org, Fever and your baby | https://www.healthychildren.org/English/health-issues/conditions/fever/Pages/Fever-and-Your-Baby.aspx | 100.4 °F (38 °C) or higher is a fever |
| mp-hypothermia | MedlinePlus health topic, Hypothermia (NLM) | https://medlineplus.gov/hypothermia.html | Below 95 °F (35 °C) is a medical emergency |
| mp-pulseox | MedlinePlus Lab Tests, Pulse oximetry (NLM) | https://medlineplus.gov/lab-tests/pulse-oximetry/ | Normal 95–100 % |
| aha-bp | American Heart Association, Understanding blood pressure readings | https://www.heart.org/en/health-topics/high-blood-pressure/understanding-blood-pressure-readings | Normal <120 and <80; elevated 120–129 and <80; stage 1 130–139 or 80–89; stage 2 ≥140 or ≥90; severe >180 and/or >120 |
| nhlbi-bmi | NHLBI, BMI calculator | https://www.nhlbi.nih.gov/health/educational/lose_wt/BMI/bmicalc.htm | Underweight <18.5; healthy 18.5–24.9; overweight 25–29.9; obesity ≥30 |
| niddk-gfr | NIDDK, GFR reporting and NKDEP explaining GFR | https://www.niddk.nih.gov/health-information/professionals/clinical-tools-patient-management/kidney-disease/laboratory-evaluation/glomerular-filtration-rate/reporting | eGFR ≥60 reported as "≥60"; under 60 suggests decreased kidney function (read via search summary) |
| iowa-critical | University of Iowa Health Care, Laboratory Services Handbook: Critical laboratory tests and values | https://www.healthcare.uiowa.edu/path_handbook/Appendix/Common/UN_CRIT_LAB_VAL.html | Glucose <50 / >450 (over 1 month); calcium 6.0/13.0; CO2 10/50; magnesium 1.0/4.7; potassium (over 16 y) 2.8/6.2; sodium 120/160; ionized calcium 3.2/5.9 mg/dL; hemoglobin ≤6 / ≥22 (adult); hematocrit ≤18 / ≥55; platelets ≤10 / ≥1000 ×10³/µL; WBC ≤1.0 / ≥50.0; INR ≥4.0; fibrinogen ≤80 mg/dL. Other hospital lists differ (Mayo: potassium 2.5/6.0, hemoglobin 6/20). |
| loinc | LOINC codes, verified one by one against the NLM Clinical Tables LOINC API | https://clinicaltables.nlm.nih.gov/api/loinc_items/v3/search?terms=<code>&df=LOINC_NUM,LONG_COMMON_NAME&sf=LOINC_NUM | Code exists and its long common name matches the entry. Used as the only source for entries with no verified range. |

Not verified, so stored **without a range** (flag uses the printed range only): RDW, MPV,
absolute neutrophil/lymphocyte/monocyte/basophil counts, reticulocytes, BUN/creatinine
ratio, anion gap, globulin, A/G ratio, cholesterol/HDL ratio, apolipoprotein B, Lp(a),
insulin, total T4, free PSA, CK (in U/L), troponins, NT-proBNP, fibrinogen (critical only),
D-dimer, prolactin, FSH, LH, DHEA-S, homocysteine, procalcitonin, eAG, and children's ranges
for most chemistry and blood counts. Unit conversion factors are derived from molar masses
(documented next to each constant in `labs.py`) and cross-checked against the paired
conventional/SI values printed on the pages above.

### LOINC

This material contains content from LOINC (http://loinc.org). LOINC is copyright ©
Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC)
Committee and is available at no cost under the license at http://loinc.org/license.
LOINC® is a registered United States trademark of Regenstrief Institute, Inc.

Licence condition (from the LOINC licence review, loinc.org/files/meetings/fall-2020/
20201013_LOINC_license_review.pdf, read via search summary; loinc.org itself blocked
automated access on 2026-12-07): under LOINC License 5.0 this notice is required when LOINC
is incorporated into a product, which `labs.py` does; it is not required merely for using
codes in patient results. The notice must stay in this file and should appear in the app's
About and licences screen. The year in the notice follows the LOINC release; check
loinc.org/license by hand before a public release.

## Calculators (`medika/knowledge/calculators.py`)

Checked against the published worked examples where one exists (tests/brain/test_calculators.py).

| Key | What | Source |
|---|---|---|
| ckd-epi-2021 | eGFR, 2021 CKD-EPI creatinine equation (race-free): 142 × min(Scr/κ,1)^α × max(Scr/κ,1)^−1.200 × 0.9938^age × 1.012 (female); κ 0.7/0.9, α −0.241/−0.302. Tested against the NKF's eight published implementation test cases. | Inker LA et al. N Engl J Med 2021;385:1737–49; https://www.kidney.org/ckd-epi-creatinine-equation-2021-0 and the NKF test-case sheet (kidney.org, "example IT ticket: implement 2021 CKD-EPI equation"), fetched 2026-12-07 |
| kdigo-g | eGFR categories G1–G5 | KDIGO 2012 Clinical Practice Guideline for the Evaluation and Management of CKD |
| (none) | 10-year cardiovascular risk is **not** calculated: the 2013 Pooled Cohort Equations need race, which MEDIKA does not collect and should not guess, and the race-free AHA PREVENT equations could not be verified against published test cases here. Answers say the doctor can estimate it. | Lead decision, 2026-12-07 |
| friedewald | LDL = TC − HDL − TG/5, not valid at TG ≥ 400 mg/dL | Friedewald WT et al. Clin Chem 1972;18:499–502 |
| sampson-nih | LDL, NIH equation 2, used only below TG 800 mg/dL (the CDC/NHANES reading; the paper says ≤800); used when no measured LDL exists | Sampson M et al. JAMA Cardiol 2020;5:540–548; coefficients confirmed at https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/P_TRIGLY.htm (fetched 2026-12-07) |
| bp-2017 | Adult blood pressure categories (normal, elevated, stage 1, stage 2, severe) | Whelton PK et al. 2017 ACC/AHA High Blood Pressure Guideline. Hypertension 2018;71:e13–e115 |
| corrected-ca | Ca + 0.8 × (4.0 − albumin) | Payne RB et al. BMJ 1973;4:643–646 (the common clinical form) |
| fever-aap | Fever is 38.0 °C / 100.4 °F or more. Under 3 months: any fever, doctor now. 3–6 months: 38.3 °C / 101 °F or more, call. 6–24 months: 39.4 °C / 103 °F or more, call. Any child above 40 °C / 104 °F (AAP says "repeatedly"; MEDIKA acts on one reading), more than 24 h under 2 years, more than 72 h from 2 years: call. Adults: 40.6 °C / 105 °F or more, care now; staying at or above 39.4 °C / 103 °F, or longer than 48–72 h (48 h used), call. | AAP healthychildren.org "When to Call the Pediatrician: Fever" and "Fever and Your Baby"; MedlinePlus "Fever" (used as a fact source only; that encyclopedia page is A.D.A.M. content and is never indexed or quoted). All fetched and quoted by an independent check, 2026-12-07. |
| bmi | BMI and adult categories; children 2–20 use the CDC percentile (section "CDC growth charts") | CDC "About Adult BMI" and "About Child and Teen BMI" |

**Not done, on purpose:** the Martin-Hopkins LDL estimate needs its published 180-cell factor
table, which I could not fetch and verify here, so the NIH (Sampson) equation is used instead
(it performs as well or better at high triglycerides and is what Labcorp prints as "LDL Chol
Calc (NIH)"). Weight-based medicine dose tables are out of scope (design §5 rule 6).

## Emergency and crisis numbers (`medika/brain/redflags.py` `COUNTRY_NUMBERS`)

Every number below was confirmed on the official page by an independent check on 2026-12-07
(988lifeline.org, 988.ca, samaritans.org (UK and Ireland), nhs.uk, 112.ie, lifeline.org.au,
1737.org.nz, dghs.mohfw.gov.in (Tele-MANAS 14416 / 1800-89-14416), mha.gov.in (112),
poison.org (1-800-222-1222)). Settings' emergency number always wins.

| Country | Emergency | Crisis line for thoughts of suicide or self-harm | Official page |
|---|---|---|---|
| US | 911 | 988 Suicide & Crisis Lifeline (call or text) | 988lifeline.org |
| CA | 911 | 9-8-8 Suicide Crisis Helpline | 988.ca |
| GB / UK | 999 | Samaritans 116 123 | samaritans.org |
| IE | 112 | Samaritans 116 123 | samaritans.org |
| AU | 000 | Lifeline 13 11 14 | lifeline.org.au |
| NZ | 111 | 1737 Need to talk? | 1737.org.nz |
| IN | 112 | Tele-MANAS 14416 | telemanas.mohfw.gov.in |
| other | 112 | (the emergency number) | |

US Poison Control 1-800-222-1222 (poisonhelp.hrsa.gov) appears in the overdose and
double-dose steps.

## Red-flag rules (`medika/brain/redflags.py`)

The emergency categories follow design §5 safety rule 2. The step wording is first aid in
plain words, written to match common public guidance (AHA heart attack and stroke warning
signs; NHS and AAP pages on anaphylaxis, seizures, head injury, burns, choking, fever in
babies and meningitis rash). Steps never give a medicine dose (design §5 rule 6): for a suspected heart attack they say
"The call handler may tell you to chew an aspirin; follow what they say."
Measured precision and recall: docs/brain-eval.md.

Added later by the brain builder (2026-12-07), from the vault builder's title list:

| mp-cystatin-c | MedlinePlus lab test, Cystatin C Test | https://medlineplus.gov/lab-tests/cystatin-c-test/ | plain-words line only; no range or LOINC shipped (not verified), the report's range is used |

**Resting pulse 50 to 59 in adults** (brain builder, 2026-12-08): the same mp-pulse source gives
adults 60 to 100 and "well-trained athletes" 40 to 60, so an adult resting or heart rate of
50 to 59 is not flagged; it carries the note "A little below the usual range, common in active
people." (`labs.range_note`). Below 50 is still flagged low. Children keep their age bands.

## Children's reference ranges (brain builder, 2026-12-08)

Age-banded ranges from birth to 18 for the tests a family sees on a child's report, in
`server/medika/knowledge/labs_children.py` (merged into `labs.LABS` at import). Every band was
read from the laboratory's public page on 2026-12-08 by an independent fetch; the quote shows
one band as printed. Bands start inclusive and end exclusive ("1 to 5 y" = from the 1st to
the 6th birthday); a source band running past 18 stops at 18, where the adult band begins.
Mayo Clinic Laboratories, Seattle Children's and the CALIPER papers were preferred but could
not be fetched (HTTP 403, paywall or a browser check), so none of their numbers are used.

| Key | Source | URL | Quote |
|---|---|---|---|
| ohsu-cbc | CBC with Differential | OHSU Lab Services (Oregon Health & Science University) | https://www.ohsu.edu/lab-services/cbc-differential | "12 to 18 years 13.0 to 16.0 12.0 to 16.0" |
| labcorp-ferritin | 004598: Ferritin Information | Labcorp | https://www.labcorp.com/tests/004598/ferritin | "1 to 5 y 20−64 20−71" |
| ohsu-creatinine | Creatinine, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/creatinine-plasma | "13 to 18 years 0.46 to 0.81 mg/dL 0.46 to 0.81 mg/dL" |
| ohsu-alt | Alanine Aminotransferase, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/alanine-aminotransferase-plasma | "0 up to 1 Years: less than or equal to 30 U/L" |
| ohsu-ast | Aspartate Aminotransferase, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/aspartate-aminotransferase-plasma | "1 Years up to 7 Years: less than or equal to 40 U/L" |
| ohsu-alp | Alkaline Phosphatase, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/alkaline-phosphatase-plasma | "3 up to 11 125 to 445 U/L 125 to 445 U/L" |
| ohsu-tsh | Thyroid Stimulating Hormone | OHSU Lab Services | https://www.ohsu.edu/lab-services/thyroid-stimulating-hormone | "0.80 to 6.26" |
| ohsu-vitd | Vitamin D, 25-Hydroxy | OHSU Lab Services | https://www.ohsu.edu/lab-services/vitamin-d-25-hydroxy | "Optimum level: 20 to 80 ng/mL" |
| mlabs-sodium | Sodium, Serum | MLabs (Michigan Medicine Laboratories) | https://mlabs.umich.edu/tests/sodium-serum | "0-11 years: 132 - 145 mmol/L, 12-150 years: 136 - 146 mmol/L." |
| mlabs-potassium | Potassium, Serum | MLabs (Michigan Medicine Laboratories) | https://mlabs.umich.edu/tests/potassium-serum | "<1 year: 3.6 - 5.5 mmol/L" |
| labcorp-calcium | 001016: Calcium Information | Labcorp | https://www.labcorp.com/tests/001016/calcium | "2 to 11 y 9.1−10.5 9.1−10.5" |
| ohsu-phos | Phosphorus, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/phosphorus-plasma | "0 Days up to 7 Days 4.2 to 8.5 mg/dL" |
| ohsu-glucose | Glucose, Plasma | OHSU Lab Services | https://www.ohsu.edu/lab-services/glucose-plasma | "Up to 1 Day 40 to 60 mg/dL" |
| ohsu-a1c | Hemoglobin A1C | OHSU Lab Services | https://www.ohsu.edu/lab-services/hemoglobin-a1c | "5.6% or less." |
| labcorp-glucose | 001818: Glucose, Plasma Information | Labcorp | https://www.labcorp.com/tests/001818/glucose | "70−99 mg/dL" |
| cdc-blrv | CDC Updates Blood Lead Reference Value | CDC Lead Prevention (page dated Aug. 25, 2026) | https://www.cdc.gov/lead-prevention/php/news-features/updates-blood-lead-reference-value.html | "It now indicates that 2.5% of U.S. children aged 1–5 years have BLLs at or above 3.5 μg/dL." |

What each test uses, and what was decided:
- **Hemoglobin, hematocrit, MCV, white cells, platelets**: ohsu-cbc. Sex-specific from 12 for
  hemoglobin and hematocrit. In the first month of life the MedlinePlus newborn band already in
  the table is kept: OHSU gives 10 to 18 g/dL and MedlinePlus 14 to 24, so they disagree. From 6
  months to 1 year, OHSU's narrower band (10.5 to 13.5) replaces MedlinePlus's 9.5 to 14.
- **Ferritin**: labcorp-ferritin, by sex. Its lower limits are the lab's iron-deficiency
  thresholds (20 ng/mL in young children, 30 from 12), not statistical limits; this is said in the
  range note.
- **Creatinine**: ohsu-creatinine, no sex split before 18 (none found).
- **ALT, AST**: OHSU upper limits only (no lower limit, no sex split); method-specific, so a
  printed range on the report always wins.
- **Alkaline phosphatase**: ohsu-alp, by sex from 11 (puberty). Assays differ a lot (UW Medicine's
  table differs), so the report's own range wins.
- **TSH**: ohsu-tsh (mIU/L = µIU/mL).
- **Vitamin D**: ohsu-vitd interpretive cut-offs for under 18 (20 to 80 ng/mL; below 20 low); the
  adult 30 to 80 band now starts at 18.
- **Sodium, potassium**: mlabs-sodium / mlabs-potassium (Michigan Medicine). The old all-ages
  sodium band now applies from 18.
- **Calcium**: labcorp-calcium.
- **Phosphorus**: ohsu-phos age bands replace MedlinePlus's single "children 4.0 to 7.0"; they
  disagree for teenagers (OHSU 12 to 14 y: 2.5 to 5.0), and the explicitly age-banded source wins.
- **Glucose, HbA1c**: unchanged. The table's 70 to 99 mg/dL and "5.6% or less" already apply at all
  ages and agree with OHSU (from 30 days, and from 28 days for HbA1c). OHSU does not say whether its
  glucose range is fasting.
- **Lead**: unchanged (under 18: below 3.5 µg/dL). The CDC reference value is defined for ages 1 to
  5 (cdc-blrv); for older children the table keeps the same screening level.

**Left out for lack of a fetchable, age-banded source**: sex-specific creatinine, ALT and AST
before 18; a statistical lower limit for ferritin; finer pubertal hemoglobin bands; a fasting
glucose interval for children; an age-banded HbA1c or vitamin D interval within childhood; a lead
reference value under 1 year. Where nothing applies, `reference_range()` returns None and the
report's own range is used.

## Getting your records (Add a record → How to get your records, `web/src/lib/guides.ts`)

The Android guide follows Google’s [Health Connect backup limitations](https://support.google.com/android/answer/15323271) and [medical records API](https://developer.android.com/health-and-fitness/health-connect/medical-records/read-data). The steps for transferring selected rows refer to the [MEDIKA Android source preview](../android/README.md). Tests exercise Android framework code on the JVM. Device and provider behavior is unverified.

Both the Mac and Android readers compare relative patient references against the service path on REST entries, following [FHIR R4 Bundle reference resolution](https://hl7.org/fhir/R4/bundle.html#references). Neither fetches these addresses. A bare resource may lack a service path. A matching identifier cannot prove who the document belongs to.

The portal entries below were checked on 2026-12-08 against the company’s own help pages. Third-party pages were used only to corroborate. Menus and exports vary by organisation.

| Source | Checked against (fetched 2026-12-08) | Not confirmed from a primary source |
|---|---|---|
| Apple Health | Apple iPhone User Guide (iOS 27), "Share your data in Health on iPhone": https://support.apple.com/guide/iphone/share-your-health-data-iph5ede58c3d/ios ; iPad: https://support.apple.com/guide/ipad/share-your-health-data-ipade9e6b160/ipados ; "Create or open ZIP files": https://support.apple.com/en-us/102532 ; "Mail Drop limits": https://support.apple.com/en-us/108329 | File name export.zip and the Export confirm button (third-party: iPhone Life, iGeeksBlog; and MEDIKA's fixture). Health Records in the export (MEDIKA's reader and fixture cover `clinical-records/`). The redesigned Health app in iOS 27.3 beta may move the menu. |
| Epic MyChart | Wellstar "How Do I Request my Records in MyChart?" (rev. 05/20/2026): https://mychart.wellstar.org/MyChart/en-us/docs/tipsheets/MyChart_Request%20Records.pdf ; Austin Regional Clinic: https://www.austinregionalclinic.com/patient-guide/mychart-tips/download-visit-and-health-summaries ; St. Jude: https://www.stjude.org/care-treatment/patient-families/mychart/user-guide/medical-records-access-sharing.html ; Duke: https://dukemychart-poc.duhs.duke.edu/home/en-US/docs/DownloadingDocumentsInMyChart.pdf ; Yale (Mar 2026): https://campushealth.yale.edu/sites/default/files/2026-03/Guide%20-%20How%20To%20Download%20Records%20from%20MyChart%20-%20Rev%2003-2026%20%281%29.pdf ; https://www.mychart.org/explore | Menu placement differs per hospital. File name pattern (only a 2014 example). |
| Kaiser Permanente | "Help with Downloading Health Summaries" (NorCal, SoCal, national, identical): https://healthy.kaiserpermanente.org/support/help/medical-record/download-health-record ; "Help with Health Summary": https://healthy.kaiserpermanente.org/support/help/medical-record/health-summary ; "Help with MyChart": https://healthy.kaiserpermanente.org/northern-california/support/help-with-mychart | The exact click path to Download My Data, the encryption screen, and whether the KP app can download. The example file name is the owner's real download (HealthSummary_Mar_14_2026.zip). |
| athenahealth | "To download and transmit health records from the Patient Portal": https://help.athenahealth.com/Ohelp/Content/Breakout/Bcom_To_view_download_and_transmit_health_record_on_PP_and_PIC_B.htm | Zip contents; the athenaPatient app. |
| Oracle Health (Cerner) | "Download or Share a Health Record Patient User Guide" (portal 26.09): https://wiki.cerner.com/display/MG2B/Download+or+Share+a+Health+Record+Patient+User+Guide ; legacy (Wellstar, 2018): https://mychart.wellstar.org/mychart/en-us/docs/HowtoDownloadRecordsfromMyHealthRec.pdf | File names and packaging. |
| eClinicalWorks / healow | healow Help Center: https://healowhelp.com/2022/03/27/how-do-i-view-my-visit-summary-on-the-healow-app/ ; https://healowhelp.com/2022/03/27/can-i-print-my-records-from-the-healow-app/ ; web portal (Main Line Health, about 2018): https://www.mainlinehealth.org/-/media/files/pdf/basic-content/patient-services/patient-portals/exportinstructionsecw.pdf?la=en | Current web-portal wording (2018 source). |
| FollowMyHealth | "Importing and Exporting Information" (modified 2026-09-28): https://followmyhealth.my.site.com/support/s/article/importexport-information ; mobile: https://followmyhealth.my.site.com/support/s/article/how-to-export-records-mobile-app | File names. |
| NextGen | Patient Portal guide (Aug 2023): https://www.rsbcihi.org/wp-content/uploads/2023/08/PxP-Portal-Patient-User-Guide-8_2023.pdf ; NextGen Office overview: https://www.community.nextgen.com/mtknowledge/articles/Knowledge/NextGen-Office-Patient-Portal-Overview | Sources disagree on the format (zip of PDFs vs C-CDA); docs.nextgen.com refused access. |
| MEDITECH | SRHC "Download Medical Record" (Mar 2024): https://www.srhc.com/downloads/patients_and_visitors/advance_directives/Download_Medical_Record_Documentation.pdf ; https://www.arh.org/myarhchart ; MEDITECH EHI Export: https://home.meditech.com/en/d/restapiresources/pages/ehiexportold.htm | Contents vary by hospital. |
| VA | "Review Medical Records Online" (updated Nov 17 2026): https://www.va.gov/bluebutton/ ; "About Reviewing Medical Records Online": https://www.va.gov/resources/about-reviewing-medical-records-online/ ; labels and file names from the code VA.gov loads for https://www.va.gov/my-health/medical-records/download/ | The signed-in screen (VA has no public help page for it). |
| Quest Diagnostics | MyQuest FAQ "How do I print a lab test result?": https://myquest.questdiagnostics.com/myquest-faq1/MyQuest/3064.htm ; 3054, 3010 on the same site | File names. |
| Labcorp | MyLabcorp Help Center: https://patient.labcorp.com/help-center/q-and-a/3000/2 ; https://patient.labcorp.com/help-center/q-and-a/3000/4 | File names. |
| Scans and imaging | DICOM "Images on CDs": https://www.dicomstandard.org/using/cds ; Apple USB SuperDrive: https://support.apple.com/en-us/102181 ; PowerShare "Download My Images": https://support.microsoft.com/en-us/powershare/download-my-images ; PowerShare FAQ (45-day limit): https://support.microsoft.com/en-US/powershare/powershare-image-sharing-faqs-for-patients | Ambra and lifeIMAGE download formats (vendor pages did not load; 90 days from a third party). |
| Paper | MEDIKA's own photo reading (no outside source). | |

Not listed in MEDIKA because MEDIKA has no reader made for them (checked 2026-12-08): Medicare
claims downloads, pharmacy prescription histories (CVS, Walgreens), and insurers' explanation
of benefits statements. Their pages: https://www.medicare.gov/providers-services/claims-appeals-complaints/claims/share-your-medicare-claims ,
https://www.cvs.com/retail/help/help-subtopic-view-print-prescription-history ,
https://www.walgreens.com/topic/help/pharmacyhelp/pharmacy_help_main.jsp .

## What portals and devices hand you (importers, 2026-12-09)

What a person actually downloads, from vendor help pages, IHE/HL7/DICOM specifications and
open-source parsers' listings (research round for "correct for all vendors, not
only Kaiser"). Tags: **[R]** read the source, **[S]** search snippet only, **[U]** unconfirmed.
Each layout has a synthetic fixture in `server/tests/importers/test_importers_layouts.py`
(names and structure copied, no real data); the rules they test are in design D183.

| Source | You get | Layout and names | Documents and overlap | Quirks a reader must handle | Wrappers | Password | Sources |
|---|---|---|---|---|---|---|---|
| Epic MyChart, current | zip [R] | `INDEX.HTM`; `README - Open for Instructions.TXT`; `HTML/IMAGES/*.png`, `HTML/STYLE/lucy*.css`; `IHE_XDM/<FIRSTNAME>1/DOC0001.XML…`, `METADATA.XML`, usually `STYLE.XSL`; `<n> of <m> - My Health Summary.PDF` [R] | DOC0001 the summary CCD, DOC0002… one per visit, each repeating the problem, medicine and allergy lists [R]; one IHE_XDM subfolder per person (a proxy's download holds several) | 4-digit `DOC` names, upper case; README with CRLF | viewer page, its pictures and styles, README, the PDF (a readable copy) | optional "encrypt", the person's own password; 7-Zip/Keka needed, so AES likely [R/E] | [Duke](https://dukemychart-poc.duhs.duke.edu/home/en-US/docs/DownloadingDocumentsInMyChart.pdf), [Cleveland Clinic](https://my.clevelandclinic.org/-/scassets/files/org/online-services/cc-health-vault.ashx?la=en), [maisa-parser](https://github.com/tinof/maisa-parser), [care-coordinator](https://github.com/landon9720/care-coordinator), [mychartMarkdown](https://github.com/ericpullen/mychartMarkdown), [IHE ITI-32](https://profiles.ihe.net/ITI/TF/Volume2/ITI-32.html) |
| Epic MyChart, 2015–2019 | zip [R] | 2019: `INDEX.HTM`, `README.TXT`, `IHE_XDM/…/DOC*.XML`, `METADATA.XML`, `! My Health Summary.PDF`; 2015: `MachineReadable_XDMFormat/IHE_XDM/David1/{DOC0001.XML,METADATA.XML,STYLE.XSL}` + `My Health Summary.pdf` [R] | as above | PDF above the XDM folder, not beside it | as above | as above | [maisa-parser](https://github.com/tinof/maisa-parser) |
| Epic visit summary (AVS) | PDF + a machine-readable `.xdm` file [R] | `.xdm` is a zip | one per visit | check the bytes, not the extension | — | optional, the person's own (8+ characters) [R] | [Cleveland Clinic AVS](https://my.clevelandclinic.org/-/scassets/files/org/online-services/cc-mychart.ashx?la=en) |
| Epic Requested Records | password-protected PDF (some sites a zip) [S] | names [U] | a compiled legal record, often scanned | OCR | — | made by the system, shown on screen ("SHOW PASSWORD") [R] | [MUSC](https://mychart.musc.edu/mychart/en-us/docs/Med%20Rec%20Request17.pdf), [St Jude](https://www.stjude.org/care-treatment/patient-families/mychart/user-guide/medical-records-access-sharing.html) |
| Kaiser Permanente (Epic) | zip [R] | `HealthSummaryYYYYMMDD`, a number added for same-day repeats [R] (also seen with underscores: `HealthSummary_Mar_14_2026.zip`); contents as Epic | single visit, a range or all; labs cut at 200 [R, forum] | never rely on the name | as Epic | as Epic | [KP help](https://healthy.kaiserpermanente.org/washington/support/help/medical-record/download-health-record) |
| Oracle Health (Cerner) | two loose files, PDF + C-CDA XML [R] | names [U]; older portals "Download Viewable" (PDF) / "Download Codified" (XML) per visit [R] | CCD; restricted items may be left out [R] | stylesheet line naming an absent `cda.xsl` | — | — | [Oracle](https://docs.oracle.com/en/industries/health/health-patient-portal/hppug/download-or-share-health-record.html), [Cerner wiki](https://wiki.cerner.com/display/MG2B/Download+or+Share+a+Health+Record+Patient+User+Guide), [Wellstar](https://mychart.wellstar.org/mychart/en-us/docs/HowtoDownloadRecordsfromMyHealthRec.pdf) |
| athenahealth | zip named after the practice [R] | contents [U]; a 2016 guide shows `<Name>_AmbulatorySummary_<date>.xml` + PDF [S] | custom range, single date or all time; "all time" can fail [R] | — | PDF, maybe HTML [E] | — | [athena help](https://help.athenahealth.com/Ohelp/Content/Breakout/Bcom_To_view_download_and_transmit_health_record_on_PP_and_PIC_B.htm), [OMC](https://www.myomc.org/post/how-to-download-records-from-the-patient-portal-in-athena) |
| eClinicalWorks / healow | single files [R] | app: one visit's XML or PDF; web portal: "Download PHR (CCD)" (XML) or "(Readable)" (HTML) [R] | one CCD, coded data only [R] | — | the HTML on its own | — | [healow help](https://healowhelp.com/2022/03/27/how-do-i-view-my-visit-summary-on-the-healow-app/), [Main Line Health](https://www.mainlinehealth.org/-/media/files/pdf/basic-content/patient-services/patient-portals/exportinstructionsecw.pdf?la=en) |
| NextGen | zip of PDFs (PxP "Download Selected") [R]; NextGen Office: C-CDA or a zip with a PDF (sources conflict) | names [U] | one summary per visit | 2013 sample XML: no encoding declaration, remote stylesheet, CRLF [R] | — | — | [PxP guide 2023](https://www.rsbcihi.org/wp-content/uploads/2023/08/PxP-Portal-Patient-User-Guide-8_2023.pdf), [NextGen Office](https://www.community.nextgen.com/mtknowledge/articles/Knowledge/NextGen-Office-Patient-Portal-Overview) |
| FollowMyHealth (Veradigm) | HTML or CCD XML or a zip [R]; full EHI export: `<GUID>.zip` [R] | EHI: `<GUID>.json` (FHIR R4), many CCDs each with `.html` and `.txt` copies, PDFs, scans `…_<GUID>_<page>`, some names with the GUID after the extension (`X.pdf_<GUID>`), "Content not available" `.txt` placeholders [R] | one real export: 64 CCDs, 5,701 entries, 1,337 unique [R] | detect type by content; one-line CCD with no XML declaration (2012 sample) [R] | the copies | — | [FMH guide v2](https://veradigm.com/img/legal/onc/VeradigmFMH_EHI_Export_Data_Guide_v2.pdf), [FMH support](https://followmyhealth.my.site.com/support/s/article/importexport-information), [yourphr #1088](https://github.com/jwilleke/yourphr/issues/1088) |
| MEDITECH | zip of the EHI export, emailed when ready [R] | `ACCOUNTS_INDEX.HTML`, `README`, folders such as `Ambulatory Results/`, `Financial EHI/`, `Patient Immunization History/`, `Record_Documents_<Last>_<First>/`, one per visit account (`SM…_<Last>_<First>/`) [R]; files inside [U]; C-CDA, FHIR JSON, PDFs, images | past CCDs plus structured data; can fail to build (amendments, redactions) [R] | spaces and mixed case in names | index page, README | — | [SRHC guide](https://www.srhc.com/downloads/patients_and_visitors/advance_directives/Download_Medical_Record_Documentation.pdf), [MEDITECH test plan](https://home.meditech.com/en/d/regulatoryresources/otherfiles/meditech2025realworldtestingplan6081.pdf), [EHI export](https://home.meditech.com/en/d/restapiresources/pages/ehiexportold.htm) |
| VA.gov Blue Button | PDF or text [R] | `VA-Blue-Button-report-<First>-<Last>-<M>-<D>-<YYYY>_<hhmm><am\|pm>.pdf` [R] | chosen date range and sections | text: numbered sections, dashed separators, dates as `October 31, 2025`, `OCT 31,2025`, `NOV 18,2025@08:41:46` [R] | — | — | [HealthViewer](https://healthviewer.net/blog/how-to-download-your-lab-results-from-the-va/), [parser](https://github.com/DocBear71/veteran-symptom-tracker/blob/main/src/utils/bluebuttonParser.js) |
| VA Health Summary (CCD) | XML (also HTML, PDF) [S] | old: `mhv_VA_CCD_<Last>_<YYYYMMDD>_<NNNN>.xml` [R] | recent labs only | old samples are HITSP C32, not C-CDA [R] | — | — | [amida fixtures](https://github.com/amida-tech/blue-button/tree/master/test/fixtures/sense) |
| Medicare.gov "Download my data" | `.txt` or PDF [R/S] | name [U] | Part A, B, D claims | `Field: value` lines, dashed separators; Blue Button 2.0 is an API for apps, not a file [R] | — | — | [Medicare.gov](https://www.medicare.gov/providers-services/claims-appeals-complaints/claims/share-your-medicare-claims), [CMS sample](https://github.com/amida-tech/blue-button/blob/master/test/fixtures/parser-cms/sample.txt) |
| TRICARE / MHS GENESIS | PDFs, one document type at a time [S] | names [U] | many PDFs | old TRICARE Online closed April 2025 [R] | — | — | [VA notice](https://www.va.gov/pacific-islands-health-care/stories/tricare-online-patient-portal-decommissioning-download-your-health-records-now/) |
| Apple Health | `export.zip` → `apple_health_export/` [R] | main XML named in the phone's language (`export.xml`, `eksport.xml`, `exportar.xml`) [R]; `export_cda.xml`; `workout-routes/*.gpx`; `electrocardiograms/*.csv`; `clinical-records/*.json`, one FHIR resource each [R/S] | Correlation records repeated at top level [R] | iOS 16.0 duplicate attributes and DTD errors; 200 MB–1 GB+; ZIP64 [R/S]; detect the XML by `<HealthData`, not its name | — | — | [healthkit-to-sqlite #11](https://github.com/dogsheep/healthkit-to-sqlite/issues/11), [Apple forums](https://developer.apple.com/forums/thread/714063) |
| Android Health Connect | `Health Connect.zip` (any name) with one `health_connect_export.db` (SQLite) [R] | — | full snapshots | plain zip, not encrypted [R]; health records not exported [R] | — | — | [Google support](https://support.google.com/android/answer/15323271), [AOSP ExportManager](https://android.googlesource.com/platform/packages/modules/HealthFitness/+/refs/heads/main/service/java/com/android/server/healthconnect/exportimport/ExportManager.java) |
| SMART/FHIR bulk data, FHIR Bundles | many `.ndjson` files (one type each), optional manifest; single Bundle `.json` [R] | no naming rule [R] | several files per type; Bundles of type document, searchset, collection [R] | blank lines; `log.ndjson` is not FHIR | — | — | [Bulk Data STU2](https://hl7.org/fhir/uv/bulkdata/STU2/export.html), [Bundle](https://hl7.org/fhir/R4/bundle.html) |
| Quest / Labcorp | one PDF per result (Quest) or per visit (Labcorp) [S] | names [U] | — | text layer [U] | — | [U] | [MyQuest FAQ](https://myquest.questdiagnostics.com/myquest-faq1/MyQuest/3064.htm), [Labcorp](https://www.labcorp.com/patients/results) |
| Imaging disc (IHE PDI) | CD/DVD/USB [R] | `DICOMDIR` at the root (the only required file); images in a subfolder, 8-character names without extension; with web content: `INDEX.HTM`, `README.TXT`, `IHE_PDI/` [R] | DICOMDIR lists every image; several patients possible; reports as encapsulated PDF [R] | case-insensitive names, `;1` suffixes, JPEG/JPEG 2000 on DVD/USB [R]; optional CMS encryption (no `DICM` at byte 128) [R] | viewer launch file, `AUTORUN.INF`, a viewer folder (RadiAnt, InteleViewer) [R/S] | optional encryption [R] | [IHE PDI](https://wiki.ihe.net/index.php/Portable_Data_for_Imaging), [DICOM PS3.10 8.2](https://dicom.nema.org/medical/dicom/current/output/chtml/part10/sect_8.2.html), [DICOM CDs](https://www.dicomstandard.org/using/cds) |
| Imaging portal download | zip [R] | PS3.12 zip: one DICOMDIR at the root [R]; PocketHealth `IMAGES_<lastname>.zip` (+ `SDViewerLITE64.exe` if asked) [R] | — | — | viewer `.exe` and DLLs | [U] | [DICOM PS3.12](https://dicom.nema.org/medical/dicom/current/output/chtml/part12/chapter_V.html) |
| CVS / Walgreens | browser print of the prescription history page; no download [R] | browser-chosen | refills and dates | printed page header and footer | — | — | [CVS](https://www.cvs.com/retail/help/help-subtopic-view-print-prescription-history), [Walgreens](https://www.walgreens.com/topic/help/pharmacyhelp/pharmacy_help_main.jsp) |
| Insurers | EOB PDFs [U]; some portals CSV/XLSX [S]; CARIN Blue Button FHIR only through apps [R] | — | — | — | — | — | [CARIN BB](https://build.fhir.org/ig/HL7/carin-bb/en/CapabilityStatement-c4bb.html) |
| NHS App, Alberta | per-document PDF/DOCX/JPEG (NHS); PDF or spreadsheet report (Alberta) [S] | — | — | — | — | — | [NHS App documents](https://digital.nhs.uk/services/nhs-app/nhs-app-features/documents-in-the-nhs-app) |

**What MEDIKA reads from these.** Every C-CDA in a download (by content, any name) as one
record per person; FHIR JSON/NDJSON; Apple Health (zip or unzipped folder, any language);
PDFs and photos; VA text; DICOM discs, folders and zips. **Kept but not read:** HTML-only
exports, Word/Excel, unknown files, Health Connect's database. **Not read as records:**
Medicare claims text and insurer EOBs (kept as documents or notes), encrypted imaging discs.
