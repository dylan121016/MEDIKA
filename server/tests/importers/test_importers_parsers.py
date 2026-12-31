"""Pure parsers: no vault, no queue."""

from __future__ import annotations

import json
from collections import Counter

import pytest
from imp_helpers import GEN, PUB

from medika.importers import apple_health, ccda, fhir, labtext
from medika.importers.common import parse_range, parse_when, short_title, tidy_name

# ---------------------------------------------------------------- common


@pytest.mark.parametrize(("raw", "want"), [
    ("2024-01-10 08:00:05 -0800", "2024-01-10T08:00:05-08:00"),
    ("2024-01-10T08:00:05Z", "2024-01-10T08:00:05Z"),
    ("2020-03", "2020-03-01"),
    ("2020", "2020-01-01"),
    ("20200304", "2020-03-04"),
    ("202003040930-0500", "2020-03-04T09:30:00-05:00"),
    ("03/04/2025", "2025-03-04"),
    ("3/4/25", "2025-03-04"),
    ("Mar 4, 2025", "2025-03-04"),
    ("04-Mar-2025", "2025-03-04"),
    ("not a date", None),
    ("2025-02-30", None),
])
def test_parse_when(raw, want):
    assert parse_when(raw) == want


def test_parse_range():
    assert (parse_range("4.0-5.6").low, parse_range("4.0-5.6").high) == (4.0, 5.6)
    assert parse_range("<100").high == 100 and parse_range("<100").low is None
    assert parse_range(">=40").low == 40
    assert parse_range("0.6 to 1.2 mg/dL").high == 1.2
    assert parse_range("Negative").low is None


def test_names_and_titles():
    assert tidy_name("DOE^JANE^Q") == "Jane Q Doe"
    assert tidy_name("DOE, JANE") == "Jane Doe"
    assert tidy_name("Dan465 Hansen121") == "Dan Hansen"
    assert short_title("Cholesterol [Mass/volume] in Serum or Plasma") in ("Cholesterol", "Total cholesterol")


# ---------------------------------------------------------------- FHIR


def _map(path):
    return fhir.map_resources(fhir.iter_path_resources(path))


def test_fhir_r4_synthea_bundle():
    res = _map(PUB / "fhir_r4" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json")
    kinds = Counter(d.kind for d in res.drafts)
    assert res.patient.name == "Dan Hansen" and res.patient.birth_date == "1966-05-08"
    assert res.patient.sex == "male"
    for k in ("lab", "vital", "medication", "condition", "allergy", "immunization", "procedure", "encounter", "document"):
        assert kinds[k] > 0, k
    bp = [d for d in res.drafts if d.title == "Blood pressure"]
    assert bp and all(d.detail["systolic"] and d.detail["diastolic"] for d in bp)
    assert all(d.value_text == f"{d.detail['systolic']:g}/{d.detail['diastolic']:g}" for d in bp)
    assert res.attachments, "clinical notes embedded as base64 become files"
    # A note sent twice (DiagnosticReport + DocumentReference) keeps one key
    keys = Counter(a.draft.key for a in res.attachments)
    assert len({a.data for a in res.attachments}) == len(keys)
    assert "R4" in res.versions


def test_fhir_dstu2_bundle_and_examples():
    res = _map(PUB / "fhir_dstu2" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json")
    assert "DSTU2" in res.versions
    assert Counter(d.kind for d in res.drafts)["medication"] > 0
    ex = PUB / "fhir_dstu2" / "hl7_examples"
    allergy = _map(ex / "allergyintolerance-example.json").drafts[0]
    assert allergy.kind == "allergy" and allergy.title == "Cashew nuts" and "Anaphylactic" in allergy.summary
    glucose = _map(ex / "observation-example-f001-glucose.json").drafts[0]
    assert glucose.value_num == 6.3 and glucose.flag == "high" and glucose.code == "15074-8"
    med = _map(ex / "medicationorder-example-f001-combivent.json").drafts[0]
    assert med.kind == "medication" and med.status == "active"
    assert _map(ex / "patient-example.json").patient.name == "Peter James Chalmers"


def test_fhir_ndjson_and_bulk_zip():
    nd = _map(GEN / "fhir" / "lauretta.ndjson")
    bz = _map(GEN / "fhir" / "bulk_export.zip")
    assert nd.patient.name == "Lauretta Winnifred Grant"
    assert Counter(d.kind for d in nd.drafts)["immunization"] == 27
    assert Counter(d.kind for d in bz.drafts)["lab"] == Counter(d.kind for d in nd.drafts)["lab"]


def test_fhir_lab_flags_and_ranges():
    obs = {
        "resourceType": "Observation", "status": "final",
        "category": [{"coding": [{"code": "laboratory"}]}],
        "code": {"coding": [{"system": "http://loinc.org", "code": "2093-3", "display": "Cholesterol"}]},
        "effectiveDateTime": "2025-01-02T09:00:00-05:00",
        "valueQuantity": {"value": 241, "unit": "mg/dL"},
        "referenceRange": [{"high": {"value": 199}}],
    }
    d = fhir.map_resources([obs]).drafts[0]
    assert d.flag == "high" and d.ref_high == 199 and d.occurred_at == "2025-01-02T09:00:00-05:00"
    obs2 = {**obs, "interpretation": [{"coding": [{"code": "HH"}]}]}
    assert fhir.map_resources([obs2]).drafts[0].flag == "critical_high"
    err = {**obs, "status": "entered-in-error"}
    assert fhir.map_resources([err]).drafts == []
    comparator = {**obs, "valueQuantity": {"value": 5, "comparator": "<", "unit": "mg/L"}}
    d3 = fhir.map_resources([comparator]).drafts[0]
    assert d3.value_num is None and d3.value_text == "<5"


def test_fhir_damaged_file(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text('{"resourceType": "Bundle", "entry": [')
    from medika.importers.base import ImportProblem

    with pytest.raises(ImportProblem):
        list(fhir.iter_path_resources(p))


# ---------------------------------------------------------------- C-CDA


def _cda(name):
    return ccda.map_cda((PUB / "ccda" / name).read_bytes())


def test_ccda_hl7_ccd():
    res = _cda("hl7_CCD_1.XML")
    kinds = Counter(d.kind for d in res.drafts)
    assert res.patient.name == "Eve Betterhalf" and res.patient.birth_date == "1975-05-01"
    assert kinds["allergy"] == 2 and kinds["medication"] == 2 and kinds["immunization"] == 3
    assert {d.title for d in res.drafts if d.kind == "allergy"} == {"Penicillin", "codeine"}
    hb = next(d for d in res.drafts if d.title == "Hemoglobin")
    assert hb.value_num == 13.2 and hb.ref_low == 12.0 and hb.ref_high == 15.5 and hb.flag == "normal"
    pneu = next(d for d in res.drafts if d.title == "Pneumonia")
    assert pneu.status == "resolved"


def test_ccda_vendor_quirks_epic():
    res = ccda.map_cda((GEN / "ccda" / "epic_style_quirks.xml").read_bytes())
    titles = {d.title for d in res.drafts}
    assert "Disease" not in titles  # "Not on file" (nullFlavor) is not a problem
    assert res.patient.name == "Jane Q Doe" and res.patient.birth_date == "1984-03-09"
    med = next(d for d in res.drafts if d.kind == "medication")
    assert med.title == "Atorvastatin 10 mg Tablet" and med.code == "617312"  # name from the narrative
    allergy = next(d for d in res.drafts if d.kind == "allergy")
    assert allergy.title == "Peanuts" and "Hives" in allergy.summary
    ldl = next(d for d in res.drafts if d.kind == "lab")
    assert ldl.value_num == 131 and ldl.flag == "high" and ldl.ref_high == 99
    docs = [d for d in res.drafts if d.kind == "document"]
    assert docs and all(len(d.search_text) > 300 for d in docs)  # pathology text kept searchable
    assert res.free_text and "asthma" in res.free_text[0]


def test_ccda_synthea_and_bp():
    res = _cda("synthea_Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.xml")
    assert res.patient.name == "Dan Hansen"
    assert Counter(d.kind for d in res.drafts)["medication"] == 27
    bp = [d for d in _cda("hl7_CCD_1.XML").drafts if d.title == "Blood pressure"]
    assert [d.value_text for d in bp] == ["132/88", "128/80"]
    assert bp[0].detail == {"systolic": 132.0, "diastolic": 88.0}


def test_ccda_rejects_entities():
    from medika.importers.base import ImportProblem

    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><ClinicalDocument xmlns="urn:hl7-org:v3">&b;</ClinicalDocument>'
    with pytest.raises(ImportProblem):
        ccda.map_cda(evil)


# ---------------------------------------------------------------- lab text


def _pdf_text(name):
    from medika.importers import pdf

    return "\n\f\n".join(pdf.page_texts(pdf.open_reader(GEN / "pdf" / name)))


def test_quest_layout():
    p = labtext.parse_report(_pdf_text("quest_like_lab_report.pdf"))
    rows = {r.name: r for r in p.rows}
    assert p.header.vendor == "quest" and p.header.collected == "2026-11-02"
    assert p.header.patient == "DOE, JANE" and p.header.birth_date == "1984-03-09"
    assert len(p.rows) == 22
    assert rows["CHOLESTEROL, TOTAL"].value_num == 214 and rows["CHOLESTEROL, TOTAL"].flag == "high"
    assert rows["HDL CHOLESTEROL"].low == 50  # "> OR = 50"
    assert rows["LDL-CHOLESTEROL"].high == 100  # range on the next line
    assert rows["HEMOGLOBIN A1c"].unit == "%"
    assert rows["VITAMIN D,25-OH,TOTAL,IA"].flag == "low"


def test_labcorp_layout_both_styles():
    p = labtext.parse_report(_pdf_text("labcorp_like_lab_report.pdf"))
    rows = {r.name: r for r in p.rows}
    assert p.header.vendor == "labcorp" and p.header.reported == "2026-11-04"
    assert rows["Platelets"].value_num == 462 and rows["Platelets"].flag == "high"
    assert rows["Glucose"].value_num == 102  # current, not the previous 95
    assert rows["BUN"].value_num == 16 and rows["Creatinine"].value_num == 0.91
    assert rows["WBC"].unit == "x10E3/uL"


def test_discharge_lists():
    p = labtext.parse_report(_pdf_text("discharge_summary.pdf"))
    assert p.header.kind == "discharge"
    assert len(p.medications) == 4 and labtext.med_name(p.medications[1]) == "Metformin 500 mg"
    assert p.diagnoses[0].startswith("Community-acquired pneumonia")
    assert p.allergies == [("Sulfa drugs", "hives")]


def test_ocr_noise_never_invents_values():
    text = "\n".join([
        "TESTS   RESULT   FLAG   UNITS   REFERENCE INTERVAL   LAB",
        "RBC   4.5zźł   x10E6/uL   3.77-5.28   01",  # unreadable value
        "BUN 01   14   05/12/2026   mg/dL   6-24",  # only the previous result survived
        "Hemoglobin A1c   6.1 .   High   4.8-5.6   01",
        "Platelets   462   •High   x10E3/uL   150-450   01",
    ])
    rows = {r.name: r for r in labtext.parse_rows(text)}
    assert "RBC" not in rows and "BUN" not in rows
    assert rows["Hemoglobin A1c"].value_num == 6.1 and rows["Hemoglobin A1c"].flag == "high"
    assert rows["Platelets"].flag == "high"


def test_address_and_phone_lines_are_not_results():
    text = "Patient Phone:   555-555-0100\nSuite 100   Anytown, CA 90000\nPage 1 of 2\nAge   42   years"
    assert labtext.parse_rows(text) == []


# ---------------------------------------------------------------- Apple Health


def _ah(path):
    drafts = []
    src = apple_health.find_export(path)
    agg = apple_health.Aggregator(drafts.append)
    with src.open_xml() as raw:
        apple_health.Parser(agg).feed_all(apple_health._Filter(raw))
    agg.finish()
    src.close()
    return agg, drafts


def test_apple_health_rollups():
    facts = json.loads((GEN / "apple_health" / "export.facts.json").read_text())
    agg, drafts = _ah(GEN / "apple_health" / "export.zip")
    assert agg.records == facts["records"]
    assert agg.me["HKCharacteristicTypeIdentifierDateOfBirth"] == "1984-03-09"
    by = Counter(d.title for d in drafts)
    assert by["Weight"] == facts["weights"]
    assert by["Blood pressure"] == facts["bp"]  # paired once, not three times
    assert by["Heart rate"] == facts["days"]  # one per day, not 144
    assert by["Sleep"] >= facts["days"] - 1
    bp = next(d for d in drafts if d.title == "Blood pressure")
    assert bp.detail["systolic"] and bp.detail["diastolic"] and bp.value_text.count("/") == 1
    spo2 = next(d for d in drafts if d.title == "Oxygen saturation")
    assert 90 < spo2.value_num <= 100  # 0.97 fractions became percent
    weight = next(d for d in drafts if d.title == "Weight")
    assert weight.unit == "lb" and weight.occurred_at.endswith(("-07:00", "-08:00"))
    sleep = next(d for d in drafts if d.title == "Sleep")
    assert 5 < sleep.value_num < 8 and sleep.detail["deep_hours"] > 0
    # Steps: iPhone and Watch counted the same walking; the busiest source wins, no double count
    steps = [d for d in drafts if d.title == "Steps"]
    assert all(d.detail["sources"] == sorted(["Jane’s iPhone", "Jane’s Apple Watch"]) for d in steps[1:3])
    # ActivitySummary is authoritative for active energy and exercise minutes
    energy = [d for d in drafts if d.title == "Active energy"]
    assert energy and all(d.detail["source"] == "Activity" for d in energy)
    # glucose: a few readings a day stay individual
    assert by["Blood glucose"] == 9
    assert by["Workouts"] > 0


def test_apple_health_dates_keep_local_day():
    _, drafts = _ah(GEN / "apple_health" / "export.zip")
    hr = sorted(d.occurred_at for d in drafts if d.title == "Heart rate")
    assert hr[0] == "2026-10-01" and all(len(x) == 10 for x in hr)


def test_apple_health_ios16_bug_and_localised_name():
    agg, drafts = _ah(GEN / "apple_health" / "export_ios16_bug.zip")
    assert agg.records > 100  # the duplicate startDate and \\x0b did not stop the parser
    assert any(d.title == "Workouts" and "Yoga" in (d.summary or "") for d in drafts)


def test_apple_health_sniff_ignores_export_cda(tmp_path):
    from medika.importers.registry import pick

    imp, score = pick(GEN / "apple_health" / "export.zip")
    assert imp.source == "apple_health" and score > 0.9
    cda = tmp_path / "export_cda.xml"
    cda.write_text(apple_health.__dict__.get("EXPORT_CDA", "") or (GEN.parent / "build.py").read_text().split('EXPORT_CDA = """')[1].split('"""')[0])
    imp2, _ = pick(cda)
    assert imp2 is None or imp2.source != "apple_health"


def test_ecg_parse_and_preview():
    import zipfile

    with zipfile.ZipFile(GEN / "apple_health" / "export.zip") as zf:
        data = zf.read("apple_health_export/electrocardiograms/ecg_2026-11-10.csv")
    d, png = apple_health.parse_ecg(data, "ecg_2026-11-10.csv")
    assert d.value_text == "Sinus Rhythm" and d.occurred_at == "2026-11-10T09:12:30-08:00"
    assert d.detail["sample_rate"] == 512 and d.detail["seconds"] == 30.0
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
