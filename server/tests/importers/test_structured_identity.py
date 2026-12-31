"""Do not join different people's records, even in one structured download."""
import json
import zipfile

import pytest
from imp_helpers import records, run

from medika.importers import fhir
from medika.importers.base import ImportProblem


def person(pid="pt1", given="Jordan", dob="1985-09-25"):
    return {"resourceType": "Patient", "id": pid, "birthDate": dob,
            "name": [{"family": "Kendall", "given": [given]}]}


def result(subject="Patient/pt1", status="final"):
    return {"resourceType": "Observation", "status": status,
            "code": {"text": "Ferritin", "coding": [{"system": "http://loinc.org", "code": "2276-4"}]},
            "subject": {"reference": subject} if isinstance(subject, str) else subject,
            "valueQuantity": {"value": 41, "unit": "ng/mL"}, "effectiveDateTime": "2025-12-04"}


@pytest.mark.parametrize("data", [
    [person(), person("pt2"), result()],
    [person(), person(given="Chris"), result()],
    [person(), person(dob="1994-09-25"), result()],
    [result("Patient/pt1"), result("Patient/pt2")],
    [person(), result("Patient/pt2")],
    [result("https://one.invalid/Patient/pt1"), result("https://two.invalid/Patient/pt1")],
    [result("urn:uuid:abc"), result("urn:uuid:def")],
    [result({"identifier": {"system": "urn:test", "value": "a"}}),
     result({"identifier": {"system": "urn:test", "value": "b"}})],
    [person(), {"resourceType": "Immunization", "patient": {"reference": "Patient/pt2"}}],
    [person(), result("Group/people")],
    [person(), {**result("#subject"), "contained": [person("subject", given="Sasha")]}],
])
def test_fhir_identity_checked_across_the_packet(data):
    with pytest.raises(ImportProblem):
        fhir.map_resources(data)


def test_absolute_relative_historical_and_urn_patient_links_can_refer_to_one_person():
    patient = {**person(), "_fullUrl": "urn:uuid:abc"}
    rows = [result("Patient/pt1"), result("https://lab.invalid/r4/Patient/pt1/_history/1"),
            result("urn:uuid:abc"), patient]
    mapped = fhir.map_resources(rows)
    assert mapped.patient.name == "Jordan Kendall"
    assert len(mapped.drafts) == 3


@pytest.mark.parametrize("suffix", [".json", ".ndjson", ".zip"])
async def test_all_resources_checked_before_any_records_are_saved(queue, vault, jane, tmp_path, suffix):
    path = tmp_path / ("export" + suffix)
    if suffix == ".zip":
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("patients.json", json.dumps(person()))
            z.writestr("results.json", json.dumps([result(), result("Patient/pt2")]))
    else:
        data = [person(), result(), result("Patient/pt2")]
        if suffix == ".json":
            path.write_text(json.dumps({"resourceType": "Bundle", "type": "collection",
                                        "entry": [{"resource": r} for r in data]}))
        else:
            path.write_text("\n".join(map(json.dumps, data)))
    [imp] = await run(queue, path, jane.id, confirm=False)
    assert imp.status == "failed" and not imp.file_id and imp.patient is None
    assert not records(vault, jane.id)


def target(name="Jordan", number="1"):
    return f"""<recordTarget><patientRole>
        <id root="1.2.3.4" extension="{number}"/>
        <patient><name><given>{name}</given><family>Kendall</family></name>
        <birthTime value="19850925"/></patient>
    </patientRole></recordTarget>"""


def cda(*targets):
    return f'<ClinicalDocument xmlns="urn:hl7-org:v3"><title>Visit</title>{"".join(targets)}</ClinicalDocument>'


@pytest.mark.parametrize("other", [target("Terry"), target("Jordan", "2")])
@pytest.mark.parametrize("package", [True, False])
async def test_ccda_checks_every_target_in_every_document(queue, vault, jane, tmp_path, other, package):
    if package:
        path = tmp_path / "summaries.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a.xml", cda(target()))
            z.writestr("b.xml", cda(other))
    else:
        path = tmp_path / "summary.xml"
        path.write_text(cda(target(), other))
    [imp] = await run(queue, path, jane.id, confirm=False)
    assert imp.status == "failed" and imp.file_id is None
    assert not records(vault, jane.id)


@pytest.mark.parametrize("status", ["preliminary", "registered", "cancelled", "entered-in-error"])
def test_interim_and_invalid_observations_are_not_saved_as_final(status):
    assert fhir.map_resources([result(status=status)]).drafts == []


@pytest.mark.parametrize("status", ["unknown", "amended", "corrected"])
async def test_revised_or_uncertain_observations_wait_for_confirmation(queue, vault, jane, tmp_path, status):
    path = tmp_path / "obs.json"
    path.write_text(json.dumps(result(status=status)))
    [job] = await run(queue, path, jane.id)
    assert job.status == "needs_review" and job.needs == "review"
    [lab] = records(vault, jane.id, kinds=["lab"])
    assert lab.held and lab.detail["fhir_status"] == status
    assert lab.detail["review_reason"] and not records(vault, jane.id, shown_only=True)


@pytest.mark.parametrize("value", [None, "2025", "2025-05"])
def test_issued_timestamp_and_partial_dates_are_not_collection_dates(value):
    data = {**result(), "effectiveDateTime": value, "issued": "2025-12-10T11:30:00Z"}
    [r] = fhir.map_resources([data]).drafts
    assert not r.occurred_at


@pytest.mark.parametrize("ranges", [
    [{"low": {"value": 500, "unit": "mg/dL"}}],
    [{"low": {"value": 15}}, {"low": {"value": 11}}],
    [{"low": {"value": 22}, "appliesTo": [{"text": "Women"}]}],
    [{"low": {"value": 31}, "age": {"low": {"value": 12, "unit": "yr"}}}],
    [{"low": {"value": 150}, "high": {"value": 15}}],
    [{"low": {"value": 150, "comparator": ">"}}],
    [{"low": {"value": 2}, "type": {"coding": [{"code": "therapeutic"}]}}],
])
def test_no_incompatible_first_or_conditional_reference_range(ranges):
    [r] = fhir.map_resources([{**result(), "referenceRange": ranges}]).drafts
    assert r.ref_low is r.ref_high is r.ref_text is None


def test_equivalent_units_and_explicit_final_flag():
    data = {**result(), "referenceRange": [{"low": {"value": 15, "unit": "ng/ml"},
                                             "high": {"value": 150, "unit": "ng/mL"}}],
            "interpretation": [{"coding": [{"code": "H"}]}]}
    [r] = fhir.map_resources([data]).drafts
    assert not r.held and r.ref_low == 15 and r.ref_high == 150 and r.flag == "high"


@pytest.mark.parametrize("units,compare", [("kPa", None), ("mm[Hg]", "<")])
def test_never_invent_a_pressure_pair_from_limits_or_another_unit(units, compare):
    bp = {"resourceType": "Observation", "status": "final", "category": [{"text": "vital-signs"}],
          "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9"}]},
          "component": [{"code": {"coding": [{"system": "http://loinc.org", "code": code}]},
                         "valueQuantity": {"value": value, "unit": units, "comparator": compare}}
                        for code, value in [("8480-6", 120), ("8462-4", 75)]]}
    assert all("systolic" not in r.detail and r.value_text != "120/75" for r in fhir.map_resources([bp]).drafts)


def test_unsupported_modifier_and_explicit_absence_are_respected():
    for field in [{"dataAbsentReason": {"text": "unknown"}},
                  {"modifierExtension": [{"url": "urn:example", "valueBoolean": True}]}]:
        assert fhir.map_resources([{**result(), **field}]).drafts == []


async def test_apple_clinical_identity_checked_before_saving_daily_samples(queue, vault, jane, tmp_path):
    path = tmp_path / "Health.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", """<?xml version="1.0" encoding="UTF-8"?>
            <HealthData locale="en_US">
            <Me HKCharacteristicTypeIdentifierDateOfBirth="1985-09-25"/>
            <Record type="HKQuantityTypeIdentifierBodyMass" unit="kg" value="65"
                startDate="2025-12-03 09:20:00 -0700" endDate="2025-12-03 09:20:00 -0700"/>
            </HealthData>""")
        z.writestr("apple_health_export/clinical-records/test.json", json.dumps(person(dob="1985-11-02")))
        z.writestr("apple_health_export/clinical-records/results.json", json.dumps(result()))
    [imp] = await run(queue, path, jane.id)
    assert imp.status == "failed" and not imp.file_id
    assert not records(vault, jane.id)


def collection(*pairs):
    return {"resourceType": "Bundle", "type": "collection",
            "entry": [{"fullUrl": url, "resource": data} for url, data in pairs]}


BASE = "https://one.invalid/service/r4"
SECOND = "https://two.invalid/service/r4"


@pytest.mark.parametrize("other", [SECOND, BASE + "/tenant"])
def test_relative_patient_id_does_not_cross_a_provider_or_tenant(other):
    first = (BASE + "/Observation/a", result())
    second = (other + "/Observation/b", result())
    header = (BASE + "/Patient/pt1", person())
    for pairs in [(first, second), (header, second), (second, header, first),
                  (header, (other + "/Observation/b", {**result(), "_fullUrl": first[0]}))]:
        with pytest.raises(ImportProblem):
            fhir.map_resources(fhir.resources_from_json(collection(*pairs)))


def test_relative_patient_id_resolves_against_matching_restful_entry():
    patient = (BASE + "/Patient/pt1", person())
    labs = (BASE + "/Observation/a", result()), (SECOND + "/Observation/b", result(BASE + "/Patient/pt1"))
    mapped = fhir.map_resources(fhir.resources_from_json(collection(*labs, patient)))
    assert len(mapped.drafts) == 2
    assert mapped.patient.name == "Jordan Kendall"


@pytest.mark.parametrize("rows", [
    [{**person(), "_fullUrl": BASE + "/Patient/different"}, result()],
    [person(), result({"reference": "Patient/pt1", "type": "Device"})],
    [{**person(), "identifier": [{"system": "urn:care", "value": "123"}]},
     result({"reference": "Patient/pt1", "identifier": {"system": "urn:care", "value": "321"}})],
    [result("Patient/pt1"), {"resourceType": "Composition", "subject": {"reference": "Patient/pt2"}}],
    [person(), result("Patient/pt1"), {**result(), "subject": {"reference": ["Patient/pt2"]}}],
])
def test_conflicting_declarations_including_unmapped_resources(rows):
    with pytest.raises(ImportProblem):
        fhir.map_resources(rows)


@pytest.mark.parametrize("kind", ["bundle", "ndjson", "zip", "apple"])
@pytest.mark.parametrize("ambiguity", ["provider", "duplicate"])
async def test_no_partial_import_on_ambiguous_json(queue, vault, jane, tmp_path, kind, ambiguity):
    path = tmp_path / ("report." + {"bundle": "json", "apple": "zip"}.get(kind, kind))
    doc = json.dumps(collection((BASE + "/Patient/pt1", person()),
                                (BASE + "/Observation/a", result()),
                                ((SECOND if ambiguity == "provider" else BASE) + "/Observation/b", result())))
    if ambiguity == "duplicate":
        doc = doc.replace('"reference":', '"refere\\u006ece": "Patient/another", "reference":', 1)
    if kind in ("apple", "zip"):
        folder = "apple_health_export/clinical-records/" if kind == "apple" else ""
        with zipfile.ZipFile(path, "w") as z:
            if folder:
                z.writestr("apple_health_export/export.xml", '<HealthData locale="en_US"></HealthData>')
            z.writestr(folder + "earlier.json", json.dumps(result()))
            z.writestr(folder + "report.json", doc)
    elif kind == "ndjson":
        path.write_text(json.dumps(result()) + "\n" + doc)
    else:
        path.write_text(doc)
    [job] = await run(queue, path, jane.id)
    assert job.status == "failed"
    assert not job.file_id and job.patient is None
    assert not records(vault, jane.id)
    assert not any(s in job.message for s in ("Jordan", "another", "pt1", ".invalid"))
