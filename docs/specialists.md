# Specialist add-ons: which open medical models MEDIKA uses, and under what terms

MEDIKA's main models are MedGemma 2 (the "doctor") and, on large Macs, Qwen4 (the "clerk");
see `docs/architecture.md` §3. This page covers everything else we considered: the smaller open
medical models and data that could run beside them on a Mac. Each one was either run here
and measured, or ruled out on its licence or its access terms before running. Nothing on
this page is bundled with MEDIKA. Add-ons are downloaded only when the user turns them on in
Settings → Advanced, each under its own licence.

Evaluated 2026-12-07 on an Apple M5 Pro with 64 GB, macOS 27.2, by the specialists builder.

## The short answer

| Add-on | What it does | Verdict | Licence | Download |
|---|---|---|---|---|
| **OpenMed condition and medicine tagger** (`openmed-tagger`) | Finds conditions, symptoms and medicines in notes and scanned text. Says whether each is negated, a relative's, possible or past. Maps medicines to RxNorm. | **In** | Apache-2.0 (both models); RxNorm table public domain | 0.56 GB |
| **OpenMed privacy filter** (`openmed-deid`) | Removes names, addresses, phone numbers, birth dates and record numbers before a summary is shared. Keeps the health details. | **In** | Apache-2.0 | 0.04 GB |
| NVIDIA NV-Reason-CXR-3B | A second reader for chest X-rays | **Out: licence** | NVIDIA OneWay Noncommercial | (8.1 GB, not downloaded) |
| Google HAI-DEF: MedASR, MedSigLIP, Derm Foundation, CXR Foundation, TxGemma | Speech, image encoders, drug-property prediction | **Out: gated** (needs a Hugging Face account) | HAI-DEF terms | not downloaded |
| NVIDIA NV-Reason-CT, NV-Segment-CT/CTMR, NV-Generate | CT reasoning and segmentation, image generation | **Out: not useful at home, too large** | OpenMDW-1.1 / NVIDIA Open Model / non-commercial | not downloaded |
| Whisper large-v3-turbo (voice) | Dictate symptoms, record a visit and summarise it | **Measured, proposed, not built** | MIT | 1.6 GB |
| OpenMed GLiNER2.5 procedures, anatomy, drug models | Procedures, tests, anatomy | **Out: not good enough (procedures, tests), needs PyTorch** | Apache-2.0 | 0.3 GB each |
| **Medicine reference from FDA labels** (`openfda-medicine-labels`) | What the label says about a medicine, and the passages where one medicine's label names another (or its class). | **In** | Public domain (openFDA, CC0) | 6.6 MB, built at install |
| Document reader (Qwen4 35B-A3B, role clerk) | Reads hard documents during import | **Recommend dropping** (§8): no better than the main helper on the same text, 33 GB and a model swap | Apache-2.0 | 33 GB |
| Other chest X-ray readers (CheXagent-2-3b, RAD-DINO, small NIH classifiers) | A second reader beside MedGemma | **Not run; CheXagent is the one candidate** (see §3) | MIT on the card; training data with research-only terms | 12.6 GB |
| Medical embedding models | Better search over records | **Not evaluated; proposal below** | Apache-2.0 candidates | |

## How we tested

We wrote synthetic test sets (every person, date and number invented) and froze each one
before any model ran on it:

- **Notes** (`server/tests/specialists/synthetic_notes.py`): 12 notes written the way family
  records really look (GP follow-up with abbreviations like HTN and T2DM, a child's ear
  infection, a discharge summary, a pharmacy label in capitals, a parent's own words with
  brand names, a lab report, a memory-clinic letter, an emergency note, a prenatal visit, a
  colonoscopy report, a skin biopsy, an immunisation and allergy list). 116 gold mentions:
  48 conditions, 32 medicines, 22 tests, 8 procedures, 6 body parts. Each condition is
  marked present, negated ("denies chest pain"), family ("father had a heart attack"),
  possible ("might be asthma") or historical.
- **Held-out notes** (`HELDOUT` in the same file): 6 more notes (a medicine list, a mental
  health follow-up, a toddler's fever, a discharge in capitals, a pregnancy with high blood
  pressure, a grandparent's mixed-up tablets), written **after** the pipeline was built and
  never used to tune it. 43 gold mentions.
- **Assertion sentences** (`heldout_assertion.py`): 32 sentences written after the rules,
  for negation and family history.
- **Privacy** (`synthetic_pii.py`): 7 documents (referral letter, a parent's message, an
  insurance card, a discharge header, a portal message, a family history, brand-name
  medicines next to first names) with 48 identifiers that must go and 28 health words that
  must stay; plus 5 held-out documents (36 identifiers, 15 health words) written after the
  rules were tuned.

Scoring counts a found mention when it overlaps the gold span with the same label
("exact" is also reported). Speed and memory are from the product code path
(`load_specialists` → `run`).

## 1. OpenMed condition and medicine tagger: in

**What runs:** two OpenMed token classifiers through MLX on the GPU, then plain Python:

- `OpenMed/OpenMed-NER-DiseaseDetect-BioClinical-108M-mlx` (431 MB) for conditions.
- `OpenMed/OpenMed-NER-PharmaDetect-ElectraMed-33M-mlx` (133 MB) for medicines.
- Our own rules: lab analytes with a value ("Glucose 128 mg/dL") become label `test` and
  are not called medicines; abbreviations (PRN, BID) and doses are dropped; names RxNorm
  knows ("SERTRALINE", "zyrtec") and vaccines ("Tdap", "flu shot", with CDC CVX codes) are
  added when the tagger missed them; each medicine is mapped to its RxNorm ingredient and
  RxCUI ("Zoloft" → sertraline 36437, "Children's Tylenol" → acetaminophen 161); each
  mention gets an assertion (present, negated, family, possible, historical) from
  NegEx/ConText-style rules.

**Results** (the product pipeline: the real models through `TokenClassifier` and
`build_entities`; `test_real_models.py` runs the same path through `run()` with sockets
blocked):

| | Conditions F1 | Medicines F1 | Assertion right |
|---|---|---|---|
| Notes (12) | 0.97 (P 0.98, R 0.96; exact span 0.90) | 0.98 (P 0.97, R 1.00; exact 0.88) | 46 of 46 found conditions |
| Held-out notes (6) | 0.95 (P 1.00, R 0.91) | 0.98 on first run (P 0.95, R 1.00); 1.00 after one fix* | 20 of 21 |
| Held-out sentences (32) | tagger found 30 | | 30 of 30 |

\* The only false medicine on the held-out notes was the unit "mcg" in "Synthroid 88 mcg"; we then added dose units to the stop list and trimmed trailing strengths, so the 1.00 is no longer held out. The misses on held-out conditions were "low sodium" and "suicidal ideation"; the assertion miss was "PRN chest pain" (read as present, meant as possible).

The medicine numbers on the first set are in-sample for our rules (the vaccine list and the
RxNorm lookup were added after seeing its misses); the held-out notes are the honest figure.
The assertion rules were also written while looking at the first set; on the 32 held-out
sentences they first scored 30/32 (two family-history phrasings, since fixed), and the
end-to-end held-out score above is after that fix.

**Speed and memory:** first use loads both models in 0.3 to 1.0 s; then about 8 ms per
note. Peak GPU memory 0.66 GB with the privacy filter also loaded; process 0.8 GB. The
models unload after 10 minutes idle. No PyTorch, no `transformers`, no network. Long
text is cut into pieces of at most 1,200 characters on line or sentence breaks, and a piece
that still passes the encoders' 512-token limit (number-dense lab tables do) is split again,
so nothing is dropped unread (tested on a 2,800-character lab table with a name at the end).

**Compared with the doctor model.** MedGemma 2 E4B (Q4_K_M, llama-server, JSON schema,
thinking off) on the same notes took about 7 s a note, and on 3 of 12 notes returned no
JSON at all: it spent the whole 2,000-token budget reasoning even with thinking turned off.
On the 9 notes it finished, it was as good on conditions (F1 0.96) and found tests the
tagger does not (test recall 0.95), but it also tagged numbers and names as tests and
anatomy. The tagger is not smarter than the doctor model; it is a thousand times faster,
never fails to answer, needs 0.6 GB instead of 5 to 50 GB, and runs when no large model is
loaded. That is what an importer tagging every note, or the brain indexing records, needs.

**What we tried and left out:**

| Candidate | Result | Why not |
|---|---|---|
| DiseaseDetect-SuperClinical-434M-mlx (1.7 GB) | conditions F1 0.96 | no better than the 108M, four times larger |
| DiseaseDetect-ElectraMed-33M-mlx (131 MB) | conditions F1 0.90 | clearly worse than the 108M |
| PharmaDetect-BioClinical-108M-mlx (431 MB) | medicines F1 0.88 with our rules | same as the 33M, three times larger |
| ZeroShot-NER-Disease-Medium-209M-mlx (GLiNER, any labels) | conditions 0.92; medicines, procedures, tests 0.0 | does not generalise beyond diseases |
| GLiNER2.5-DrugChemical-Small (OpenMed, Apache-2.0) | medicines F1 0.98 with our rules | needs PyTorch (0.8 GB more); the MLX pair reaches the same with RxNorm lookup |
| GLiNER2.5-ProceduresTests-Small | procedures + tests F1 0.50 (tests 0.25) | not good enough; the card itself says lab tests are its weak label |
| GLiNER2.5-Anatomy-Small | anatomy F1 0.77 on 6 mentions | too few mentions to trust; little use at home |
| fastino GLiNER2.5-small, five labels at once | conditions 0.75, tests 0.44 | worse than the specialised models |

**What callers get:** `contracts.Entity` now carries `assertion`, `normalized`,
`code_system` and `code`. ("Denies chest pain" → `condition`, `negated`; "Zoloft" →
`medication`, `sertraline`, RxNorm 36437.) If a future contract dropped `assertion`, the
tagger would fail closed and leave out negated, family and possible mentions rather than
return them looking like facts.

**Portal notes (2026-12-08, from importers' synthetic Epic download).** Three fixes in the
deterministic half, no model change (`conditions.py`):
- One name per common long-term condition in `normalized`: about 40 conditions with their
  abbreviations and everyday wordings ("HTN", "high blood pressure" → hypertension; "T2DM",
  "DM2", "diabetes mellitus, type 2" → type 2 diabetes mellitus; "HLD", "Elevated cholesterol",
  "Hypercholesterolemia" → hyperlipidemia; "GERD" → gastroesophageal reflux disease). Names
  only, no codes (SNOMED CT needs a licence to redistribute). Ambiguous abbreviations ("PE",
  "PAD", "ADD") are left out. Anything else stays the lower-cased text.
- A condition word directly followed by screening, exam, education, test, vaccine and similar
  ("Depression screening: PHQ-2 score 0, negative", "Referred for diabetic eye exam") is
  labelled `test`, not `condition`.
- "high cholesterol", "low potassium" and the like are a condition with its name
  (hyperlipidemia, hypokalemia), not the medicine "cholesterol" (an RxNorm ingredient).

**Limits, plainly:** both models were trained on PubMed abstracts (BC5CDR), not on family
notes; the BC5CDR corpus is listed on Hugging Face with licence "other" and we did not
resolve its terms (the model weights themselves are Apache-2.0); our sets are small (159 gold mentions) and synthetic. Procedures, tests and body
parts are not tagged. Medicines not in RxNorm (UK brands such as Calpol) are found but not
normalised. A person named like a brand (Allegra) can be tagged as a medicine. Scores rank
spans; they are not probabilities.

## 2. OpenMed privacy filter: in

**What runs:** `OpenMed/OpenMed-PII-ClinicalE5-Small-33M-v1-mlx-q8` (38 MB, 8-bit, MLX;
fine-tuned from `intfloat/e5-small-v2` on NVIDIA's Nemotron-PII, CC-BY-4.0), plus rules
(`server/medika/specialists/deid.py`): phone, email, URL, SSN and labelled record numbers
("MRN:", "Member ID", "Rx#", "NPI"); a date next to "DOB" or "born" is a birth date; pieces
of one name are joined ("GUTIERREZ, ELENA M"); every other mention of a found name is
removed too ("Mrs. Okafor", capitalised mentions only, so a person called Will does not
blank "will"). Each returned entity carries its placeholder ("[name]") as text, never the
identifier. Clinical dates, ages under 90, states and countries are kept,
because blanking them ruins a health summary.

**Results** (product code):

| Set | Identifiers removed | Health words wrongly removed |
|---|---|---|
| Documents (7) | 48 of 48 | 1 of 28 ("Jardiance", read as a name) |
| Held-out documents (5) | 36 of 36 | 0 of 15 |

The rules were tuned on the first set (without them the model alone removed 45 of 48 there);
the held-out set was written afterwards and not tuned on. About 2 to 5 ms a document.

**Compared:** `OpenMed-PII-SuperClinical-Small-44M` (566 MB) and `-Base-184M` (736 MB)
reached the same recall with the same rules (the 44M missed one hyphenated surname on the
held-out set). The 33M 8-bit model is 15 to 20 times smaller, so it is the one we use. The
DeBERTa MLX repositories also lack their own tokenizer files and fetch them from the
source repository, which would break offline use; the 33M repository is self-contained.
Not tried: `privacy-filter-nemotron-v2` (2.8 GB; also trained on ai4privacy data, whose
terms we did not check) and the multilingual GLiNER PII model (needs PyTorch).

**Limits:** the filter can miss an unusual identifier; anyone sharing a summary should
still read it first, and the interface should say so. English only.

## 3. NVIDIA models

**NV-Reason-CXR-3B: out, on its licence.** Model card:
<https://huggingface.co/nvidia/NV-Reason-CXR-3B>; licence file:
<https://huggingface.co/nvidia/NV-Reason-CXR-3B/blob/main/LICENSE> (Hugging Face metadata
`license: other`, `license_name: nsclv1`). The card says "NVIDIA OneWay
Non-Commercial License for academic research purposes", and the repository's `LICENSE`,
§3.3, says: "The Work and any derivative works thereof only may be used or intended for use
non-commercially. … As used herein, 'non-commercially' means for research or educational
evaluation purposes only." §6 adds: "'Built with Qwen'. Notice: Qwen is licensed under the Qwen RESEARCH LICENSE
AGREEMENT, Copyright (c) Alibaba Cloud" (base model Qwen2.5-VL-3B-Instruct,
<https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE>). The card also
says: "This model is for research and development only" and "should not be used for
clinical diagnosis or treatment decisions". A family reading its own X-rays at home is neither research nor
educational evaluation, and these terms bind the person using the model, so making the
download optional and user-started does not change that. The card lists MIMIC-CXR, ChestXRay14
and CheXpert as training data. We did not download or run it (8.1 GB); a licence
that rules out the use makes performance moot. The card also lists only NVIDIA GPUs and
Linux as supported.

**NV-Reason-CT (OpenMDW-1.1, <https://huggingface.co/nvidia/NV-Reason-CT>), NV-Segment-CT
(NVIDIA Open Model License, <https://huggingface.co/nvidia/NV-Segment-CT>), NV-Segment-CTMR
(non-commercial, <https://huggingface.co/nvidia/NV-Segment-CTMR>), NV-Generate-CT/MR: out.**
All are in NVIDIA's Clara Medical collection
(<https://huggingface.co/collections/nvidia/clara-medical-68eeb8b2361bb16ca4ad2fb3>), which
on 2026-12-07 held only these and NV-Reason-CXR-3B. OpenMDW is permissive, but these read 3D CT or
MRI volumes for research and segmentation, are 1.7 to 10.7 GB, and are built for CUDA. A
family with an imaging CD gets more from MedGemma looking at the rendered slices with the
radiologist's report beside it. NV-Segment-CT also says "for research purposes and not for
clinical usage".

**Other chest X-ray readers (looked for, not run).** The only licence-clean candidate we
found is **StanfordAIMI/CheXagent-2-3b** (<https://huggingface.co/StanfordAIMI/CheXagent-2-3b>):
the card says `license: mit`, not gated. Against it: 12.6 GB of float32 weights, it needs
PyTorch with `trust_remote_code=True` (custom code from the repository runs on the Mac) and
pins `transformers==4.40.0`, so it cannot live in MEDIKA's MLX-only environment; and its
training data (MIMIC-CXR, CheXpert and others) carries research-only data agreements, which
the MIT weight licence does not settle. It would need its own scratch environment and a
download over our 15 GB budget to measure; that is the lead's call. `microsoft/rad-dino` (MIT)
is an image encoder with no reader on top. The small NIH ChestX-ray14 classifiers on Hugging
Face are personal uploads with unclear provenance, and a list of disease probabilities is
not something to show a family. MedGemma 2 already reads X-rays; a second reader is the
gap, and today there is no clean, Mac-native one.

## 4. Google Health AI Developer Foundations (beyond MedGemma)

MedASR (speech), MedSigLIP (image-text encoder), Derm Foundation, CXR Foundation and
TxGemma are all **gated** on Hugging Face (`gated: auto`): downloading needs a Hugging Face
account and an access token after accepting the terms. MEDIKA promises no account, so these
are out unless Google publishes ungated copies (as `ggml-org` did for MedGemma 2 GGUF).
Separately: Derm and CXR Foundation produce embeddings that need a classifier trained on
top, so they do nothing for a family on their own; TxGemma predicts drug properties for
drug development, not interactions for patients.

## 5. Voice: measured, proposed, not built

Whisper large-v3-turbo (MIT) through MLX transcribed a 36-second synthetic recording of a
carer describing a visit (made with the macOS `say` voice) in 0.6 s warm (2.5 s first run),
peak GPU memory 2.6 GB. It got 12 of 13 medical words right (amlodipine, ibuprofen, eGFR,
paracetamol, atorvastatin, levothyroxine, albumin, creatinine, Shingrix, dizziness; it
wrote "10 mg" for "ten milligrams", which is fine). A text-to-speech voice is far cleaner
than a real consulting room, so this proves speed, not accuracy.

Not built, because: `mlx-whisper` requires PyTorch, numba and SciPy (about 1 GB of
libraries), and the Homebrew `whisper-cli` on this Mac is broken (missing `libggml`), so
neither is a clean dependency yet. Recording also needs microphone permission in the shell
and a recording screen in the web interface. For short dictation the Mac already has
on-device Dictation in every text field (Fn twice, or the microphone key), which already
works in MEDIKA's text boxes, so dictating symptoms gains nothing from Whisper. The case where
it would earn its place is recording a whole visit. Proposal for the lead: for "record a visit and
summarise it", the shell transcribes on device with Apple's speech framework or a bundled
whisper.cpp, and posts the text to the server, which the doctor model summarises. If wanted,
a `transcribe` capability (`SpecialistInput.audio`) can be added to this plug-in interface.

## 6. Data, not models

- **RxNorm (in).** The RxNorm Current Prescribable Content needs no licence and is public
  domain (NLM, "no license required"). We ship a 0.7 MB table built from the 2026-12-07
  release (`server/medika/specialists/data/build_rxnorm.py`): 12,985 ingredient, salt and
  brand names mapped to ingredients and RxCUIs. It is plain data: no download, no model.
- **Drug interactions.** NLM discontinued the RxNav drug interaction API on 2 January 2024.
  DDInter is non-commercial; DrugBank's interaction data is commercial. We built the free
  option instead: the medicine reference from openFDA labels in §7.
- **Embeddings for search (not evaluated).** `OpenMed/GTE-ModernBERT-Biomedical-Embedding-Base-v1`
  (Apache-2.0, 0.6 GB) and `OpenMed/EmbeddingGemma2-BiomedicalEvidence-270M-v2` exist.
  Better retrieval needs vectors stored in the vault and a search change in the brain; the
  tagger's normalised names ("sertraline" for "Zoloft") already give the full-text index
  some of the same benefit. A decision for the vault and brain owners.

## 7. Medicine reference from FDA labels: in

**What it is.** openFDA publishes US drug labels (package inserts and OTC "Drug Facts") as
public domain data (CC0: "the content, data, documentation, code, and related materials on
openFDA is public domain and made available with a Creative Commons CC0 1.0 Universal
dedication", <https://open.fda.gov/license/>). We picked one prescription label and, where
there is one, one OTC label for each of 339 common medicines: the commonly prescribed US
medicines, frequent OTC ones and some combinations, each keyed by its RxNorm ingredient
(`server/medika/specialists/data/medicine_labels.tsv`, 506 labels for 327 ingredients; 12
listed ingredients have no single-ingredient label, for example conjugated estrogens and
vitamin B12). The choice was made from the full openFDA export (1.8 GB, scanned on the
development Mac by `data/select_labels.py`): homeopathic and empty labels excluded; then the
most common route; the most common oral tablet or capsule form, never a liquid while tablets
or capsules exist; immediate release over extended release unless most products are
extended release; a generic label over a branded one; an interactions section, the current
label format, the newest. Where an oral liquid is common (at least 5 labels and 15% of the
oral ones: amoxicillin, children's acetaminophen and ibuprofen, prednisolone and 25 more),
the liquid's label is kept as well (an `alt` row).

The first selection (2026-12-07) preferred NDA labels, which picked branded specialty
products for ordinary tablets: amlodipine got NORLIQVA (an oral solution), lisinopril
Qbrelis (oral solution), atorvastatin ATORVALIQ (oral suspension), metformin Glumetza
(extended release). Fixed 2026-12-08: each now gets a generic immediate-release tablet label.

**Forms beyond tablets (QA, 2026-12-08).** "Epinephrine auto-injector 0.15 mg" was shown the
hospital vial's label ("indicated to increase mean arterial blood pressure in adult patients").
A label's forms now come from its route and the product's own words (auto-injector, pen,
inhaler, nebuliser solution, nasal spray, eye drops, ear drops, patch, cream or ointment,
injection, oral liquid, chewable, capsule, tablet; one label can cover several, e.g.
amoxicillin capsules, tablets and suspension). A record that names a form ("auto-injector",
"HFA inhaler", "nasal spray", "cream", or a brand that implies one: EpiPen, Ventolin, Flonase,
Lantus SoloStar) only ever gets a label for that form; when the reference has none, MEDIKA says
"MEDIKA has no label for this form of epinephrine (auto-injector)" with a DailyMed search link,
and the check of several medicines lists it as not in the reference rather than reading another
form's label. The list keeps one extra label per form families commonly use where the export has
at least 3 of them (oral forms: 5 and 10%): 129 extra labels, 506 in all, 8.8 MB.

**Which label a record gets.** The dose form is read from the medicine as written
("Amoxicillin 250 mg/5 mL suspension" → liquid, "Lisinopril 10 mg tablet" → tablet). The label
for that form comes first. With no form, or a tablet or capsule, the default tablet or capsule
label is used, never a liquid's or an injection's label (acetaminophen's prescription label is
the IV one, so a plain "Tylenol" gets the OTC tablet Drug Facts).

At install, `medika medicines build` downloads just those 405 labels (21 API requests, about
11 s here; openFDA allows 1,000 requests a day without a key), keeps the sections a family
needs (what it is for, boxed warning, who should not take it, warnings, interactions, the
start of side effects, pregnancy, children; OTC: uses, warnings, do not use, ask a doctor or
pharmacist, stop use), and writes a 7.2 MB SQLite file next to the models. Tables of
measurements (pharmacokinetic ratios and the like) are taken out of the section text, where
openFDA runs their cells together ("40 mg SD 1.37 1.16 Diltiazem 240 mg QD …"), and left as a
note ("[Table: … Shown in the full label.]"); tables of sentences ("Clinical Impact: …
Intervention: …") stay. Nothing goes on
the network afterwards, and the requests carry no family data (only the fixed list of label
ids).

**What it answers** (`server/medika/specialists/medicine_labels.py`):

- `lookup_medicine("Lipitor")`: the label sections, after mapping the name to its RxNorm
  ingredient, with the label version, the labeller and a DailyMed link. About 4 ms.
- `interactions_between(["warfarin", "Advil", ...])`: for each pair, the passages in one
  label that name the other medicine, one of its brands, or a class it belongs to
  ("NSAIDs", "strong CYP3A4 inhibitors", "potassium supplements"; 57 classes with their
  label wording, hand-made in `medicine_classes.py`), with the section and the nearest
  heading or table title. Six medicines (15 pairs) take about 75 ms.
- Passages are sentences only. A run of flattened table cells is never quoted: when a
  label names the medicine only in a table, one passage says so ("The digoxin label lists
  clarithromycin in a table (7.2 Pharmacokinetic Drug Interactions). The full label shows
  the table as printed.", `in_table`, with the DailyMed link). Swept every label against
  every medicine (26,878 passages): none quoted with side-by-side ratio columns or dosing
  codes; 46 are table pointers.
- Every result carries "This is what the medicine's label says. It is not a check of your
  medicines and it can be incomplete. Ask your pharmacist before starting, stopping or
  combining medicines." and "Source: FDA drug labels via openFDA (public domain)."
- As a specialist (capability `medicines`), `run` returns the same as plain text for the
  doctor model to quote.

**Rules that keep passages honest:** a passage from a general warnings section must contain
words about taking things together ("concomitant", "with", "avoid", "increase", "risk", ...),
so "symptoms were not relieved by antihistamines" is not an interaction; passages about lab
test interference ("may interfere with the assay") are dropped; passages that say no change
is needed ("No dose adjustment is needed when SINGULAIR is co-administered with ... thyroid
hormones") are kept, marked `says_no_change`, and listed last.

**Results.** 20 well-known interacting pairs and 10 pairs with no known important
interaction (`server/tests/specialists/medicine_pairs.py`), then 12 more interacting pairs
and 5 more non-interacting pairs written after the first run and before any change made
because of it:

| Set | First run | After fixes |
|---|---|---|
| 20 interacting pairs | 20 with passages; 1 only through a lab-assay note (methotrexate and trimethoprim) | 20; methotrexate's label found through "antifolate drugs" |
| 10 non-interacting pairs | 1 false passage (lisinopril: "not relieved by antihistamines") | 0 |
| 12 held-out interacting pairs | 11; levothyroxine and omeprazole missed (an old-format levothyroxine label had been chosen) | 12 |
| 5 held-out non-interacting pairs | 1 passage, which says no dose change is needed (montelukast) | same passage, now marked "no change needed" |

The fixes, all general: prefer the current label format; fold salts RxNorm lists as their own
ingredient ("lithium carbonate" under lithium; the first run had picked a homeopathic
"lithium" product); drop homeopathic and empty labels; add the classes "antifolate",
"sulfonamide antibiotics", "penicillins", "CYP2C19 inhibitors", "CYP2D6 inhibitors"; drop
lab-assay passages; the interaction-words rule; keep "St." inside a sentence. Since the
fixes the held-out pairs are no longer held out. All 47 pairs run in
`tests/specialists/test_medicine_labels.py` against the real reference.

**Reading the passages** (all 32 interacting pairs, top three each): most are the sentence a
pharmacist would point to ("Avoid concomitant use of Plavix with omeprazole or
esomeprazole", "Concomitant administration with tizanidine is contraindicated",
"Concomitant use of opioids with benzodiazepines … may result in profound sedation,
respiratory depression, coma, and death"). Three kinds are weaker:

- table rows that are lists of names ("Nonsteroidal Anti-Inflammatory Agents celecoxib,
  diclofenac, …"), which need their table title to mean anything; we attach it ("Table 3:
  Drugs that Can Increase the Risk of Bleeding");
- a sentence about the matched medicine that drifts into another ("CYP2C19 Substrates (e.g.,
  clopidogrel, citalopram, …) Clopidogrel Clinical Impact: …");
- one-line summaries ("Lithium: Symptoms of lithium toxicity (7.5)").

None of these said the opposite of the truth. The real limits are in the data: labels are
written by manufacturers, are inconsistent between brands and generics, often name a class
rather than a medicine, and say nothing about herbs, food or alcohol unless the label does.
"Neither label names the other" is not "safe together", and the interface and the brain
must never present it that way.

**Not covered:** medicines outside the list (the brain should say so and suggest the
pharmacist); brands RxNorm no longer lists (Coumadin is discontinued and is not in the
prescribable table, so "Coumadin" is not recognised, though "warfarin" and "Jantoven" are);
non-US names (Calpol, paracetamol brands).

## 8. Does the document reader (Qwen4) read hard documents better than the main helper? No

Asked by the lead, measured 2026-12-08. The question: does the optional document reader
(Qwen4 35B-A3B Q4_K_M, 33 GB, role `clerk`) read hard documents better than the main helper
(MedGemma 2 26B Q8_0, the 64 GB default since L10) does on its own?

**How documents are read today.** A photo or scan goes through macOS Vision OCR, then the
layout readers (`labtext.py`, the discharge-list reader). Only when they keep nothing does the
model step run (`importers/clerk.py`): the model gets the **OCR text, never the picture**, and
fills a JSON schema (results, medicines, conditions, summary). With no clerk installed,
`ensure_loaded("clerk")` hands out the main helper and the same function runs. So the same
code path exists for both models, and that is what we measured.

**Set-up.** Nine synthetic documents rendered with Pillow from known truth (all people
invented): a skewed low-contrast phone photo of a lab report, a handwritten-style medicine
list, a curved prescription bottle label, a vaccination card, a two-column discharge summary
scan (image-only PDF), a faxed lipid panel with speckle (image-only PDF), a lab report with
one card per test, a lab photo with glare over one row and the right edge cut off, and a
specialist letter with results and medicines in sentences. 39 printed items in all (23
results, 11 medicines, 5 conditions); the vaccine card adds five vaccines with no place in the
schema, and the row under the glare is not counted.
Each model ran alone in `llama-server` 1.1.1 (build 12977) with runtime's flags (`-c 32768
-ngl 999 -np 1 --jinja --reasoning-format deepseek`, projector loaded, 127.0.0.1, random port,
API key), through runtime's own `LlamaClient` and the real import queue, in a temporary
MEDIKA_HOME, one model at a time, memory 91-92% free before each. Code: a frozen copy of the
repository taken at the start (see the note on the installed snapshot below). Scripts, truth
and result summary: `server/tests/specialists/document_reader/`.

Scoring, per printed item (lab result, medicine, condition): *found* (the output has it),
*right* (and the number is right), *misfiled* (printed, but in the wrong list: a medicine
saved as a lab result), *invented* (matches nothing printed, or a value for the hidden row).

**What the family would end up with** (records saved, all nine documents, 39 printed items):

| | Found | Right | Wrong | Misfiled | Invented |
|---|---|---|---|---|---|
| No model (OCR + layout readers only) | 18 | 17 | 1 | 0 | 2 |
| + document reader (Qwen4) | 29 | 27 | 2 | 11 | 2 |
| + main helper (MedGemma 2 26B Q8) | 29 | 27 | 2 | 11 | 4 |

**The model step alone** (the five documents where the importer called a model; 16 items):

| | Found | Right | Misfiled | Invented | Seconds per document | Peak memory of the model server | Load (warm) |
|---|---|---|---|---|---|---|---|
| Document reader (Qwen4) | 11 | 10 | 11 | 0 | 6.3 | 25.6 GB | 2.6 s |
| Main helper (MedGemma Q8) | 11 | 10 | 11 | 2 | 6.9 | 31.1 GB | 6.1 s |

The two invented items from the main helper: "GSK" (a vaccine maker) as a medicine, and a
lab result "Urine albumin: not repeated" from the sentence "Urine albumin was not repeated".
The document reader invented nothing; both misfiled the same things (see below). Load
times are with the files already in the page cache; memory never fell below 46% free.

**Recommendation: stop offering the document reader.** On the same text it found and got
right exactly the same items, at the same speed. Its one edge, 0 against 2 invented items in
about 30 outputs, is too small to read anything into from nine documents, and both of those
mistakes are better fixed by the prompt and the checks (below) than by a second 33 GB model.
Against it: a 33 GB download, and a swap on every import batch (the main helper unloads,
the reader loads, then the main helper reloads; on a 64 GB Mac the two do not fit together).
Dropping it makes import simpler and faster to start, and frees disk.

**What actually limits reading is OCR, not the model.** We also gave each model the
**picture** with the same instructions and schema (this is not what the importers do today):

| Same schema, picture instead of OCR text | Found | Right | Misfiled | Invented | Seconds per document |
|---|---|---|---|---|---|
| Document reader (Qwen4) | 39 | 38 | 18 | 2 | 12.3 |
| Main helper (MedGemma Q8) | 39 | 39 | 21 | 6 | 9.5 |

Both read all 39 items, including everything OCR lost: the letter's results and medicines
(Vision silently dropped the shaded lines that held them), the two-column discharge (OCR
merged the columns), the fax's LDL ("1 62" in the OCR), aspirin 81 mg ("8l mg" in the OCR),
and the value under the glare (both read AST 38, where OCR read 130). They also returned
more junk: headers and names as medicines ("Test", "Mesa Verde Medical Group - Chemistry",
the patient's name), "QTY: 30" and "REFILLS: 0" as conditions, vaccine names as conditions,
and the main helper put the fax's test names in the medicines list too. So the picture path
needs the same kind of checks the text path has before anything is saved. Proposal for
importers: let the main helper read the picture together with the OCR text, keep only items
whose name or value can be checked against the OCR text or the picture's second read, and
send the rest to review. That is a follow-up for importers, not a reason to keep a second
model; the main helper has vision already.

**Problems found on the way** (both models alike; sent to importers):

1. *Medicines saved as lab results.* From the medicine list and the bottle label both models
   put medicines into `results` ("Metformin = 500"), and the importer saved them as lab
   records next to the medicine records. With the vaccine card and one condition, that is the
   11 misfiled records per run in the table. The schema requires
   `results`; the prompt should say results are measured tests only, and a "result" whose
   name RxNorm knows as a medicine should be filed as a medicine.
2. *Vaccines have nowhere to go.* The schema has no vaccinations list, so the vaccination
   card became lab results ("Influenza = Fluzone HD", "Shingrix 1 = GSK").
3. *Shaded photos lose lines silently.* macOS Vision returned 9 of the letter's 13 lines;
   the four lost lines held every result and medicine and the diabetes diagnosis. Nothing told the user.
4. *Two-column scans.* OCR joins the columns line by line, and the discharge-list reader then
   saved medicines named "Hypertension Amlodipine 5 mg" and "Right lower lobe twice daily for
   5 days"; because it found something, the model was never asked.
5. *Glare.* OCR read the hidden AST value as 130 (true 38) and the layout reader saved it
   (the import was marked for review, but the value is wrong, not uncertain).
6. *The installed snapshot cannot read photos with a model at all.* In the app installed at
   `~/Library/Application Support/MEDIKA/app` (built 2026-12-07 21:25), `importers/common.py`
   turns a missing detail value into the string "None"; the model step then believes every
   photo already has rows, extracts nothing, and crashes on the next line
   (`TypeError: can only concatenate str (not "int") to str` in `clerk.py`), leaving the
   document "pending" for ever. The repository has fixed this (`_jsonable` no longer makes
   "None"); the installed copy needs refreshing. That is why this measurement ran on a frozen
   copy of the repository's code rather than the installed snapshot.

Limits: nine documents, one run each at temperature 0, synthetic renders rather than real
photos; peak memory is the model server's resident size, sampled every 0.5 s; cold-start
load time and the full swap time were not measured.

### Blind re-test of picture reading (2026-12-08, after L11)

After L11 importers rebuilt photo and scan reading: the main helper now reads the picture,
with OCR as a cross-check and code checks, and holds what it reads for review. Importers
developed against the nine documents above, so the lead asked for a blind check. Twelve new
documents were written before reading any of importers' new code (scripts, truth and scored
results in `server/tests/specialists/document_reader/blind/`): a child's vaccine record; a
pharmacy medication profile with refills, NDC numbers and prices; a lab report in SI units
(g/L, mmol/L, µmol/L, mmol/mol); a child's lab report that also names the mother; a photo
turned 90°; a very dark photo; a bilingual Spanish/English discharge; a result table whose
reference ranges differ by sex and age (for a 12-year-old girl); a value struck through with
a handwritten "hemolyzed, repeat 4.4"; a handwritten prednisone taper; an adult vaccination
card with lot numbers and a clinic stamp over the rows; and a discharge medication
reconciliation with continued, changed, new and stopped medicines. 58 printed items: 28
results, 15 medicines, 1 condition, 14 vaccine doses with dates (two of the medicines are
printed as stopped).

Run on a frozen copy of the repository code taken at 02:59, with MedGemma 2 26B Q8_0 alone
in `llama-server` (runtime's flags), the real import queue, and the two steps a person would
take in the app: answering "who is it for?" for the pharmacy printout, and choosing "keep as
a document" for the sideways photo.

| | Found | Right | Wrong | Misfiled | Duplicate | Invented | Wrong or invented and **not** held |
|---|---|---|---|---|---|---|---|
| OCR and layout readers only | 21 | 21 | 0 | 0 | 0 | 0 | 0 |
| Picture reading (current code) | **58** | **56** | 2 | 0 | 2 | 2 | **0** |

Every one of the 62 saved records was held for review; nothing wrong reached the records
the brain uses without the person's check. About 8 s per document (5.4 to 9.7), model server
peak 33.1 GB, memory never below 44% free.

What would still go wrong **if the person accepts the items as shown** (sent to importers):

1. **Stopped medicines saved as active.** The reconciliation's "STOP - low sugars" (glipizide)
   and "STOP - do not take with apixaban" (naproxen) came out as active medicines.
2. **Possible diagnoses saved as conditions.** "HbA1c consistent with diabetes range; repeat
   to confirm" became the active condition "diabetes"; "Pattern suggests primary
   hypothyroidism" became "primary hypothyroidism".
3. **Sex and age ranges.** For the 12-year-old girl, the male adult range was kept for
   haemoglobin (13.5-17.5) and creatinine (0.74-1.35), and the age bracket "2-15 y" was read
   as the alkaline phosphatase range. Recomputed with the importer's `lab_flag`, all three
   would be flagged (haemoglobin low, creatinine low, ALP high) although each is normal for
   her (child ranges 11.5-15.5, 0.3-0.7, 100-390).
4. **Values stored as text with the flag letter.** In the SI-units report five values were
   saved as text ("6.8 H", "52 H", "98 H", "5.9 H", "61 L") with no number, and potassium on
   the annotated page as "5.9H", so they cannot be charted or flagged.
5. **The handwritten note is lost.** Potassium was saved as the printed 5.9 (H), which the
   page strikes through with "hemolyzed! repeat 4.4"; nothing records the note.
6. **Duplicates from OCR misreads.** The OCR row "HbAic" and the picture's "Hemoglobin A1c"
   were both saved, as were "ТРО antibodies" (Cyrillic letters from OCR) and "Thyroid
   peroxidase antibodies (TPO)".
7. **Two problems before any reading.** The pharmacy header "PATIENT MEDICATION PROFILE" was
   taken for a patient name ("This file names Medication Profile, not Gerald Fairweather. Who
   is it for?"), and the photo turned 90° was filed as a picture, not a document, until the
   person said otherwise.

Smaller: the bilingual medicines kept both names as the title ("Amoxicilina / Amoxicillin");
the tagger's RxNorm lookup would give "amoxicillin". On the measures the lead asked for,
the result holds up on documents importers never saw: everything found, two wrong (the
stopped medicines), two invented (the possible diagnoses), and none of them saved without
review. Items 1 to 4 are the ones to fix before relying on "accept all".

### Second blind re-test (2026-12-08, after importers' D161 fixes)

Importers fixed the seven failures above and scored 58/58 on the first blind set, but tuned on
it, so the lead asked for a second fresh set. Twelve new documents, written before reading
importers' D161 changes, tests or run output (scripts, truth and scores in
`server/tests/specialists/document_reader/blind2/`), covering the lead's list: results for
three dates side by side with flag letters glued on ("1.4H"); an insulin pen box with a
pharmacy sticker, photographed **sideways**; a **clean, easy** allergy card (the control); a
paediatric report with **age-banded** ranges ("2-6 y: 11.5-13.5") for a 5-year-old; a
handwritten blood-pressure log ("11/20 148/92 pulse 75", no year); a **two-page** biopsy
report with the diagnosis on page 2; a lab report with a **handwritten correction** (212
struck through, "221 - corrected"); a French prescription photographed **upside down**; a lipid
panel with a fingertip over one result; a discharge sheet with a **hedged diagnosis** ("we
cannot entirely exclude early angina") and **unusual stops** (metformin "DO NOT take until your
kidney blood test is checked", ibuprofen "please leave this one out from now on"); a
new-patient questionnaire with a **family-history** section; and a **faded thermal-paper**
pharmacy receipt. 40 printed items (19 results including one weight, 4 blood-pressure readings, 10
medicines, 3 conditions, 4 allergies). Run on a frozen copy of the repository at 03:43 with MedGemma 2 26B Q8_0 alone
(no other model server running; mine stopped after), real import queue, plus the two steps a
person would take (see 1 below).

| | Found | Right | Wrong | Misfiled | Invented | Bad and **not** held |
|---|---|---|---|---|---|---|
| OCR and layout readers only | 16 | 13 | 3 | 0 | 3 | 0 |
| Picture reading (current code) | 36 | **22** | **14** | 3 | 2 | **0** |

Everything saved was held for review again (all records), about 8 s per document, model
server peak 34.0 GB. **If the person accepted everything as shown, 19 wrong, misfiled or
invented records would be saved** (14 wrong, 3 misfiled, 2 invented), and 3 of the 4
allergies would be missing. On the first blind set that number was 6.

Worked well: the sideways and upside-down photos, the two-page report, the faded receipt, the
handwritten correction (221 saved, not 212), the French prescription, every result on the
clean lab pages, and the family history (no relative's condition was filed as the person's).

Failures, each held for review today:

1. **Allergies have nowhere to go (on the clean control).** The model put the four allergies
   in `conditions` with certainty "possible"; the new rule that drops possible diagnoses then
   dropped three of them. Saved: the condition "Sulfa drugs allergy" and the medicine "EpiPen"
   marked **stopped**. No allergy record at all, from the easiest document in the set.
2. **Columns of dates collapse to one date.** In the three-date table, all six values were
   filed under the newest date (11/30/2026), so the trend would show three readings on one
   day. In the blood-pressure log, all four readings got one date, and the wrong year
   (2024-11-20 for "11/20"; the log is from 2026).
3. **Age bands read as ranges again**, in this layout ("2-6 y: 11.5-13.5"): the saved ranges
   were 1-2, 1-9 and 1-5, so haemoglobin 11.4 was flagged **high** (it is low for a
   5-year-old), and alkaline phosphatase and phosphorus were flagged high (both normal).
4. **Unusual stops kept as active.** Metformin ("DO NOT take until your kidney blood test is
   checked") and ibuprofen ("please leave this one out from now on") were saved as active.
   And the reverse: the questionnaire's "albuterol inhaler when needed" was saved as
   **stopped**.
5. **A hedged diagnosis saved.** "We cannot entirely exclude early angina" became the
   condition "early angina".
6. **A goal read as a result.** Under the fingertip, HDL was saved as ">40", which is the
   printed goal, not a result.
7. **Clinical history filed as a condition**: "Changing pigmented lesion" from the biopsy's
   clinical history.
8. **Before any reading:** the questionnaire's title was taken for the patient's name ("This
   file names Health Questionnaire - Maple Grove Clinic (born June 3, 1995), not Rowan
   Ashby"), and the blood-pressure log photo was filed as a picture until the person chose
   "keep as a document".

Scoring notes, decided after seeing the output and kept in `score3.py` (`POSTHOC`): the
printed pulse readings and the acetaminophen the discharge sheet recommends count as fair
extra records; "EpiPen" and "Changing pigmented lesion" count as misfiled (printed, wrong kind
of record), not invented.

What this says: holding everything for review is doing its job (nothing wrong reached the
records the brain uses unchecked), but "accept all" is not yet safe on documents the code has
not seen: the fixes for the first blind set covered those layouts, not the problems behind
them (dates per column, age bands, how a stop or a hedge is written, allergies). The review
screen should show the date, the range and the status next to each item, since those are
where the errors were.

### Third blind re-test (2026-12-08, the new method, D163)

Importers replaced phrase rules with a general method: every item quotes its printed line,
code checks the value, date and status against that quote, the model classifies conditions
(present, possible, family, ruled out) and medicine status, a second look re-reads the picture
per row, and allergies, per-row dates, status and banded ranges have their own fields. An item
that fails a check is held with `detail.review_reason` and needs its own tick ("Keep all" does
not take it). The lead held this run until importers said "new method in, Q8 free".

Fifteen new documents, 61 items, truth fixed in `truth4.json` (sha256 a16360c6…) before any
image was made and kept out of the repository until the run (now in
`server/tests/specialists/document_reader/blind3/`). Eleven hard: dates as rows instead of
columns; a glucose diary with day and month only; a 9-year-old's results with Men / Women /
Children ranges in a separate sub-table; a GP letter with "discontinued in October", "only on
the days your heartburn flares", "no longer required", "carry on", "in the hay-fever season"
and a warfarin "pause for 5 days … then restart"; a letter with present, possible, resolved,
family and ruled-out conditions and a past operation; an allergy and intolerance table with
reactions and "No known latex allergy"; a sticky note over one value with the right edge cut
off; "Your result / Your target" columns; a letterhead and a nurse that look like names; an
X-ray and ultrasound report; a ward chart with times only. Four clean: a blood count, a
pharmacy label, an after-visit summary, an immunization history. Frozen copy of the repository
at 05:00, MedGemma 2 26B Q8_0 alone, no user steps needed.

Every saved record, scored four ways (records; "right" includes printed extras the truth
left out, listed below):

| | Docs | Items found | Right, no warning | Right, flagged | **Wrong, flagged** | **Wrong, no warning** |
|---|---|---|---|---|---|---|
| Clean documents | 4 | 17 of 17 | 17 | 0 | 0 | **0** |
| Hard documents | 11 | 43 of 44 | 37 | 5 | 11 | **5** |
| OCR and layout readers only (all 15) | 15 | 14 of 61 | | | | 6 |

All records were held for review. **If the person kept everything shown, 5 wrong records
would be saved** (wrong with no warning; the 11 flagged ones each need their own tick). On
the clean documents nothing was wrong. About 18 s per document (8 to 30 s; the second look is
3 to 12 s of it), model server peak 34.7 GB.

Done right this time: the transposed date table (all nine values on their own dates); the
allergies with reactions, with no latex allergy invented; the possible coeliac disease, the
mother's and sister's hypothyroidism and the ruled-out bowel disease, kept in the document's
`possible_conditions`, `family_history` and `ruled_out` lists and not filed as conditions;
resolved childhood asthma saved as resolved; no value invented under the sticky note; no
target saved as a result; the letterhead and nurse not taken for the patient; the stops for
simvastatin and tamsulosin; as-needed omeprazole and cetirizine kept active.

**Wrong with no warning (the 5 that matter):**

1. Warfarin saved as **stopped** from "pause it for 5 days before your colonoscopy … then
   restart the evening after" (a temporary pause).
2. "Colonoscopy" saved as an active **condition** (from the same line).
3. "Muscle aches" saved as an active condition (the reason simvastatin was stopped in October).
4. "Prostate operation" saved as a resolved condition (an operation, not a condition).
5. "Appendicectomy" saved as a resolved condition (same; there is no procedure record).

**Wrong but flagged (11):** the four diary readings and the three paediatric results were kept
without a date and flagged; the diary has no year (flagging is the right call), but the
paediatric report prints "Collected 11/16/2026" and the flag said the date was not on the page.
The X-ray and ultrasound findings also produced four held "results" ("suspicious mass: No",
"hydronephrosis: No", "left kidney cyst: 4 mm", and the X-ray findings sentence as a value),
each flagged as not a known test; the two real findings were also saved correctly as
conditions.

**Wrong inside a flagged item, and not what the flag says:** for the 9-year-old, the adult
male ranges were saved (haemoglobin 13.5-17.5, ferritin 24-336, creatinine 0.74-1.35), so
ferritin 18 and creatinine 0.5 are flagged low although both are normal for a child (7-140,
0.3-0.7). The warning shown is only about the date. The document date was also read as
2026-01-16 instead of 2026-11-16.

Post-hoc scoring decisions, written into `score4.py` (`POSTHOC`): the chart's temperatures and
oxygen saturations, the ferrous fumarate in the letter's plan, and heartburn and hay fever (the
reasons given for two medicines) are printed and fair, so they count as right extras; the
"prostate operation" condition counts as misfiled. Without these the hard-document line would
read 35 right and 23 bad (13 flagged, 10 with no warning).

What this says: the method has moved the errors from silent to flagged. Clean documents came
through perfect; on hard ones, 11 of 16 wrong records carried a warning. The five silent ones share one cause: reasons and context on a
medicine line ("because of the muscle aches", "before your colonoscopy", "now the prostate
operation is done") are being turned into conditions, and a pause read as a stop. Procedures
need their own kind of record, and age-banded ranges in a separate sub-table still go wrong.

## Terms, in one place

| Thing | Licence | Link |
|---|---|---|
| OpenMed DiseaseDetect-BioClinical-108M (MLX) | Apache-2.0 (trained on BC5CDR, PubMed abstracts; corpus licence listed as "other", not resolved) | https://huggingface.co/OpenMed/OpenMed-NER-DiseaseDetect-BioClinical-108M-mlx |
| OpenMed PharmaDetect-ElectraMed-33M (MLX) | Apache-2.0 (trained on BC5CDR, as above) | https://huggingface.co/OpenMed/OpenMed-NER-PharmaDetect-ElectraMed-33M-mlx |
| OpenMed PII-ClinicalE5-Small-33M (MLX, 8-bit) | Apache-2.0 (base e5-small-v2 MIT; data Nemotron-PII CC-BY-4.0) | https://huggingface.co/OpenMed/OpenMed-PII-ClinicalE5-Small-33M-v1-mlx-q8 |
| `openmed` Python package 4.0.0 | Apache-2.0 | https://pypi.org/project/openmed/ |
| `mlx` 0.32 | MIT | https://github.com/ml-explore/mlx |
| `tokenizers` 0.23 | Apache-2.0 | https://github.com/huggingface/tokenizers |
| RxNorm Current Prescribable Content | public domain, no licence required (NLM) | https://www.nlm.nih.gov/research/umls/rxnorm/docs/prescribe.html |
| openFDA drug labels (506, fetched at install) | public domain, CC0 (FDA asks for credit: "Source: FDA drug labels via openFDA") | https://open.fda.gov/license/ |
| CVX vaccine codes (22 used) | public domain (CDC) | https://www2.cdc.gov/vaccines/iis/iisstandards/vaccines.asp?rpt=cvx |

Revisions are pinned in `server/medika/specialists/catalogue.py`, so what runs is what we
measured. This product uses publicly available data from the U.S. National Library of
Medicine (NLM), National Institutes of Health; NLM is not responsible for the product and
does not endorse it.
