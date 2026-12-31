"""A report is an explicit projection of selected labs, never a vault export."""

import csv
import io
import json
from uuid import UUID

import pytest

from medika.contracts import MemberCreate, RecordIn
from medika.importers import labcsv


@pytest.fixture
def family(app, client):
    vault = app.state.services.vault
    member = vault.create_member(MemberCreate(name="Casey Example", birth_date="1980-02-03", sex="female"))
    other = vault.create_member(MemberCreate(name="Someone Else"))

    def add(**kw):
        data = dict(member_id=member.id, title="LDL Cholesterol", code_system="LOINC", code="13457-7",
                    value_num=4.05, occurred_at="2025-01-05T23:01:20-08:00", unit="mmol/L",
                    kind="lab", provider="Personal Clinic", source="fhir", summary="Private memo",
                    detail={"irrelevant": "Account 0361", "printed_result": "superseded"})
        data.update(kw)
        return vault.upsert_record(RecordIn(**data)).record

    def post(*ids, **kw):
        return client.post(f"/api/members/{member.id}/lab-report", json={"record_ids": ids, **kw})

    return member, other, add, post


def test_report_is_minimal_and_in_original_units(family):
    owner, other, add, post = family
    ldl = add()
    text = add(title="Trace", code=None, value_num=None, value_text="<0.002", unit="mg/dL",
               occurred_at=None, ref_low=0, ref_high=1, ref_text="0–1")
    add(title="Unselected", value_num=38, code=None)
    r = post(ldl.id, text.id, text.id)
    assert r.status_code == 200, r.text
    assert "no-store" in r.headers["cache-control"]
    assert not any(v in r.text for v in [
        owner.id, other.id, ldl.id, text.id, owner.name, owner.birth_date, "female", "Personal Clinic",
        "Private memo", "Account 0361", "superseded", "Unselected", "23:01",
    ])
    report = r.json()
    assert len(report["readings"]) == 2
    assert report["readings"][0]["value"] == "4.05"
    assert report["readings"][0]["unit"] == "mmol/L"
    assert report["readings"][0]["date"] == "2025-01-05"
    assert report["readings"][0]["reference"] is None  # no typical range
    assert report["readings"][1]["value"] == "<0.002"
    assert report["readings"][1]["date"] is None
    assert report["readings"][1]["reference"] == "0–1"
    table = labcsv.parse(report["csv"])
    assert table and table.patient is None
    assert [(v.title, v.value_num, v.value_text, v.unit, v.provider) for v in table.rows] == [
        ("LDL Cholesterol", 4.05, None, "mmol/L", None), ("Trace", None, "<0.002", "mg/dL", None),
    ]
    bundle = json.loads(report["fhir"])
    assert bundle["resourceType"] == "Bundle" and bundle["type"] == "collection"
    patient, obs, limit = bundle["entry"]
    assert patient["resource"]["resourceType"] == "Patient" and "name" not in patient["resource"]
    for entry in bundle["entry"]:
        assert entry["fullUrl"] == "urn:uuid:" + entry["resource"]["id"]
        assert UUID(entry["resource"]["id"]).version == 4
    assert patient["fullUrl"] != json.loads(post(ldl.id).json()["fhir"])["entry"][0]["fullUrl"]
    for item in (obs, limit):
        assert item["resource"]["subject"] == {"reference": patient["fullUrl"]}
        assert "performer" not in item["resource"]
        assert "interpretation" not in item["resource"]  # don't present a computed flag as an official one
    assert obs["resource"]["valueQuantity"]["value"] == 4.05
    assert obs["resource"]["code"]["coding"][0]["code"] == "13457-7"
    assert "referenceRange" not in obs["resource"]
    assert limit["resource"]["valueQuantity"]["comparator"] == "<"
    assert limit["resource"]["valueQuantity"]["unit"] == "mg/dL"
    assert "effectiveDateTime" not in limit["resource"]


def test_opt_ins_are_independent_and_exclude_dob_and_internal_codes(family):
    owner, _, add, post = family
    record = add(code_system="internal", code="local-id-543", provider="Local Lab")
    named = post(record.id, include_name=True)
    assert owner.name in named.text and "Local Lab" not in named.text and "local-id-543" not in named.text
    assert owner.birth_date not in named.text
    assert json.loads(named.json()["fhir"])["entry"][0]["resource"]["name"] == [{"text": owner.name}]
    labeled = post(record.id, include_provider=True)
    assert owner.name not in labeled.text and "Local Lab" in labeled.text
    assert "Local Lab" in labeled.json()["csv"]
    assert json.loads(labeled.json()["fhir"])["entry"][1]["resource"]["performer"] == [{"display": "Local Lab"}]


def test_csv_neutralizes_formula_cells_without_rewriting_negative_numbers(family):
    _, _, add, post = family
    rec = add(title=' \t=2+2,"quoted"', value_num=-2.73, unit="＝bad()", code=None,
              provider="@SUM(1,2)", ref_text="+COMMAND()")
    other = add(title="Culture", value_num=None, value_text=" \r-CMD()", code=None, unit=None)
    data = post(rec.id, other.id, include_provider=True).json()
    rows = list(csv.DictReader(io.StringIO(data["csv"])))
    assert len(rows) == 2 and rows[0]["Result"] == "-2.73"
    for field in ("Test", "Units", "Lab", "Reference range"):
        assert rows[0][field].startswith("'")
    assert rows[1]["Result"].startswith("'")
    assert data["readings"][0]["unit"] == "＝bad()"


def test_rejects_invalid_sets_wholesale_without_leaking_the_reason(family, client):
    owner, other, add, post = family
    valid = add()
    assert post().status_code == post(*([valid.id] * 9)).status_code == 422
    assert post(valid.id, include_provider="false").status_code == 422
    assert post(valid.id, include_notes=True).status_code == 422
    unavailable = post("unknown")
    assert unavailable.status_code == 400
    for invalid in (add(member_id=other.id), add(title="Pending", held=True), add(kind="vital", title="Pulse")):
        r = post(valid.id, invalid.id)
        assert r.status_code == 400 and r.json() == unavailable.json()
    client.put(f"/api/members/{owner.id}/lock", json={"passcode": "1234"})
    assert post(valid.id).status_code == 423


def test_revision_labels_follow_the_copy_but_cannot_change_its_fhir_status(family):
    _, _, add, post = family
    revised = add(detail={"fhir_status": "amended"})
    report = post(revised.id).json()
    assert report["readings"][0]["revision"] == "amended"
    row, = labcsv.parse(report["csv"]).rows
    assert row.detail["fhir_status"] == "amended" and row.held
    assert "amended" in row.detail["review_reason"]
    obs = json.loads(report["fhir"])["entry"][1]["resource"]
    assert "amended" in obs["note"][0]["text"] and obs["status"] == "unknown"
    private = add(title="Other", detail={"fhir_status": ["private data"]})
    assert "private data" not in post(private.id).text



@pytest.mark.parametrize("text,number,comparator", [
    ("<5", "5", "<"), ("<5.0", "5.0", "<"), ("≤ 5.00", "5.00", "<="),
    (">0.050", "0.050", ">"), ("≥.0050", "0.0050", ">="),
])
def test_fhir_limit_keeps_the_precision_shown_in_preview(family, text, number, comparator):
    from decimal import Decimal

    _, _, add, post = family
    limit = add(value_num=None, value_text=text)
    report = post(limit.id).json()
    assert report["readings"][0]["value"] == text
    obs = json.loads(report["fhir"], parse_float=Decimal)["entry"][1]["resource"]
    assert str(obs["valueQuantity"]["value"]) == number
    assert obs["valueQuantity"]["comparator"] == comparator


@pytest.mark.parametrize("printed,expected", [
    ("4.0500", "4.0500"), ("4.05", "4.05"), ("4.0500000000000003", "4.05"),
    ("3.2", "4.05"), ("Private Name 4.05", "4.05"), (False, "4.05"), ({"text": "4.05"}, "4.05"),
])
def test_printed_decimal_must_match_the_record_before_export(family, printed, expected):
    from decimal import Decimal

    _, _, add, post = family
    record = add(value_num=4.05, detail={"printed_result": printed})
    report = post(record.id).json()
    assert report["readings"][0]["value"] == expected
    assert next(csv.DictReader(io.StringIO(report["csv"])))["Result"] == expected
    obs = json.loads(report["fhir"], parse_float=Decimal)["entry"][1]["resource"]
    assert str(obs["valueQuantity"]["value"]) == expected
