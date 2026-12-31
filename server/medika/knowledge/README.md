# medika/knowledge

**Owner:** brain builder. Pure functions and bundled public data; no model calls, no network
except the explicit `medika knowledge build` step.

| File | What |
|---|---|
| `labs.py` | 123 labs and vitals: names, LOINC codes, printed synonyms, units and conversions, reference ranges by age and sex, critical thresholds, a one-line "what this measures". `canonical`, `reference_range`, `flag`, `convert`, `describe_direction`. Sources: `docs/sources.md`. |
| `calculators.py` | Age, BMI (with CDC child percentile), eGFR 2021 CKD-EPI, LDL (NIH/Sampson, Friedewald), non-HDL, 10-year ASCVD risk (pooled cohort equations, shown as something to discuss), MAP, blood-pressure category, corrected calcium, anion gap, fever thresholds by age, trends. `CALCULATORS` is the only set a model may call. |
| `growth.py` | CDC BMI-for-age percentile (LMS, 2 to 20 years), bundled `data/cdc_bmiagerev.csv`. |
| `references.py` | MedlinePlus health-topic summaries (US public domain): a bundled seed of 142 topics, and `medika knowledge build` to download and index all ~1,000 English topics into `<vault>/knowledge/medlineplus.db`. Show "Source: MedlinePlus, National Library of Medicine." wherever a reference appears. |

**Licences:** LOINC codes need the Regenstrief notice in About and licences
(`docs/sources.md`). MedlinePlus encyclopedia (A.D.A.M.) pages are copyrighted and must never
be indexed; only health-topic summaries are used.
