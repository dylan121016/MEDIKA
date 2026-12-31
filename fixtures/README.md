# Test fixtures

Synthetic and public sample health files for MEDIKA's importer tests. **No real person's data.**
Nothing here ships in the app.

- `generated/`: made by `build.py` (deterministic; rebuild with
  `cd server && uv run --all-extras python ../fixtures/build.py`). Every generated document
  carries the line "SAMPLE - SYNTHETIC TEST DATA - NOT A REAL REPORT". The patient in them,
  "Jane Q Doe", born 1984-03-09, is made up. `generated/MANIFEST.json` lists each file.
- `public/`: fetched public samples, with source and licence for every file in
  `public/SOURCES.json`.
- The large Apple Health export (520 MB of `export.xml`) is not kept here. Tests stream one
  into a temporary folder (`MEDIKA_BIG_TESTS=1`), or make one with
  `uv run --all-extras python ../fixtures/build.py --big /tmp/big.zip --mb 520`.

## Generated (licence: same as MEDIKA, MIT)

| File | What it is |
|---|---|
| `apple_health/export.zip` | A full Apple Health export: `apple_health_export/export.xml` with a DOCTYPE block of the same shape as Apple's (written for MEDIKA; Apple's own text is not copied), `Me`, 46 days of heart rate, steps from an iPhone *and* a Watch (overlapping), distance, energy, HRV with `HeartRateVariabilityMetadataList`, oxygen saturation as fractions, breathing rate, sleep stages from the Watch plus in-bed from the iPhone, blood pressure as `Correlation` plus the duplicate top-level records, weight in lb, height, BMI, temperature in °F, glucose, VO2 max, workouts with `WorkoutStatistics`/`WorkoutEvent`/`WorkoutRoute`, `ActivitySummary`, an exact duplicate sample, types MEDIKA ignores, dates in `yyyy-MM-dd HH:mm:ss Z` across the 2026-11-01 DST change, `ClinicalRecord` entries with `clinical-records/*.json` (DSTU2 and R4 resources), `electrocardiograms/ecg_2026-11-10.csv` (30 s at 512 Hz), `export_cda.xml` and `workout-routes/*.gpx`. `export.facts.json` holds the numbers tests check. |
| `apple_health/export_ios16_bug.zip` | A small export with a malformed DOCTYPE block like iOS 16.0's, the `WorkoutStatistics` duplicate `startDate` bug, a stray control character, and a capitalised `Export.xml` (as localised exports name it). |
| `pdf/quest_like_lab_report.pdf` | A lab report laid out like Quest's (Test Name / In Range / Out Of Range / Reference Range / Lab, units inside the range column, "> OR =", a range on the next line). |
| `pdf/labcorp_like_lab_report.pdf` | A lab report laid out like Labcorp's: the classic TESTS/RESULT/FLAG/UNITS/REFERENCE INTERVAL table and the newer "Current Result and Flag / Previous Result and Date" table. |
| `pdf/discharge_summary.pdf` | A hospital discharge summary: diagnoses, allergies, labs, discharge medicines, follow-up. |
| `pdf/protected_lab_report.pdf` | The Quest-style report encrypted with AES-256. Password: `MEDIKA123`. |
| `pdf/scanned_lab_report.pdf` | The Labcorp-style report printed and scanned: image only, tilted, speckled, no text layer. |
| `images/phone_photo_lab_report.jpg` | A phone photo of the Quest-style report on a table: perspective, uneven light, blur, stored sideways with EXIF orientation 6. |
| `images/phone_photo_lab_report.heic` | The same photo as HEIC (made with macOS `sips`). |
| `images/chest_xray.png` | The public CC0 chest X-ray below, as a 1024 px PNG. |
| `images/skin_photo.jpg` | A drawn stand-in for a skin photo (no text). |
| `dicom/ct_head_series/`, `dicom/ct_head_series.zip` | A synthetic 24-slice CT series made with pydicom (window, rescale, positions). |
| `dicom/imaging_cd_dicomdir.zip` | An imaging CD: a DICOMDIR written with pydicom's `FileSet` over the CT series and a synthetic two-view chest X-ray (MONOCHROME1) of a second made-up person, plus viewer files that must be ignored. |
| `fhir/lauretta.ndjson`, `fhir/bulk_export.zip` | NDJSON and a bulk-export-style zip (one NDJSON per type) cut from the public Synthea bundle. |
| `ccda/epic_style_quirks.xml` | A synthetic C-CDA reproducing the structural quirks of Epic output: no XML declaration, Epic template ids, a `nullFlavor` "Not on file" problem, medicine and allergy names only in the narrative, a pathology report as a text value, a free-text progress note. |
| `ccda/mychart_style_xdm.zip` | A MyChart / kp.org style IHE XDM download: `INDEX.HTM`, `README.TXT`, `METADATA.XML`, `! My Health Summary.PDF`, a stylesheet and the C-CDA above. |
| `ccda/mychart_xdm_password.zip` | The same download encrypted with AES-256 (`pyzipper`). Password: `MEDIKA123`. |
| `ccda/athena_style_ccd.zip` | An athenahealth style zip: a CCD (the public HL7 CCD 2), a stylesheet and a page. |
| `ccda/oracle_visit/` | An Oracle Health style pair: a visit summary as PDF and as C-CDA XML. |
| `text/clinic_letter.docx` | A Word letter from a clinic (built with the standard library): paragraphs and a results table. |
| `text/va_blue_button.txt`, `text/knee_notes.md` | A VA Blue Button style text report and a Markdown note, both made up. |
| `mixed/family_records.zip` | A PDF, a photo, a note, a CCD, a Word letter, an old binary `.doc` (refused with a plain reason), a nested zip with the discharge summary, and `__MACOSX`/`.DS_Store` junk. |

The lab layouts imitate the column structure of common US lab reports so the parsers meet
realistic tables. They are not copies of any real report.

Not kept here, on purpose (no clean licence of their own): copies of pydicom's test images
(tests read them from the installed package with `pydicom.data.get_testdata_file`), Epic's
own C-CDA output (replaced by `generated/ccda/epic_style_quirks.xml`), and Apple's DTD text
(replaced by our own DOCTYPE block in `build.py`).

## Public samples (`public/`)

| Folder | Source | Licence |
|---|---|---|
| `fhir_r4/` (3 patients) | Synthea sample data (synthetichealth.github.io/synthea-sample-data) | Synthetic data, public domain per the Synthea project; Synthea itself Apache-2.0 |
| `fhir_dstu2/` (1 Synthea patient) | Synthea DSTU2 sample data | As above |
| `fhir_dstu2/hl7_examples/` | HL7 FHIR DSTU2 specification examples (hl7.org/fhir/DSTU2) | CC0 (FHIR specification) |
| `ccda/hl7_CCD_1.XML`, `ccda/hl7_CCD_2.xml` | HL7 `C-CDA-Examples` on GitHub | CC0-1.0 |
| `ccda/synthea_*.xml` | Synthea C-CDA sample data (same patient as the FHIR files) | Synthetic, public domain |
| `xray/normal_pa_chest_radiograph.jpg` | Wikimedia Commons, "Normal posteroanterior (PA) chest radiograph (X-ray).jpg" by Mikael Häggström | CC0-1.0. This is a **real, de-identified radiograph of a real person** (a 21-year-old, per the Commons page), released by the author into the public domain. It is the only image here that is not synthetic. |
| `apple_health/format_notes.txt` | Notes on the export format and its known bugs, written for MEDIKA from public sources (cited inside) | MIT |
