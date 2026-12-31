"""Hand entry and paste share a bounded, local review. No raw document is saved."""
import pytest

from medika.contracts import MemberCreate, RecordPatch, RecordQuery
from medika.errors import BadRequest

TABLE = (
    "Test\tResult\tUnit\tRange\tLOINC\n"
    "Ferritin\t11.00\tng/mL\t15-150\t2276-4\n"
    "Glucose\t<5\tmmol/L\t<6\t\n"
    "Not kept\t349\tU/L\t\t"
)
PANEL = {"table": TABLE, "date": "2025-03-05", "provider": "West"}


@pytest.fixture
def entry(app, client):
    vault = app.state.services.vault
    m = vault.create_member(MemberCreate(name="Kai", birth_date="1989-03-21"))
    return vault, m.id, f"/api/members/{m.id}/lab-entry"


def test_review_then_save_only_checked_readings(entry, client):
    v, mid, path = entry
    preview = client.post(path, json=PANEL)
    assert preview.status_code == 200, preview.text
    first, second, _ = preview.json()
    assert first["date"] == "2025-03-05" and first["value"] == "11.00"
    assert first["reference"] == "15-150" and first["loinc"] == "2276-4"
    assert second["reference"] == "<6" and second["value"] == "<5"
    assert not v.member_records(mid)
    result = client.post(path, json={**PANEL, "keep": [0, 1]})
    assert result.json() == [first, second]
    assert not v.list_imports()
    labs = {r.title: r for r in v.member_records(mid)}
    assert set(labs) == {"Ferritin", "Glucose"}
    assert all(r.reviewed and not r.held and not r.file_id and r.source == "manual" for r in labs.values())
    assert labs["Ferritin"].value_num == 11 and labs["Ferritin"].flag == "low"
    assert labs["Glucose"].value_num is None and labs["Glucose"].value_text == "<5"
    assert all(r.provider == "West" and "Not kept" not in r.model_dump_json() for r in labs.values())
    assert not v.list_records(RecordQuery(q="349")).items


def test_does_not_overwrite_corrections_or_other_people(entry, client):
    v, mid, path = entry
    assert client.post(path, json={**PANEL, "keep": [0]}).is_success
    original, = v.member_records(mid)
    v.update_record(original.id, RecordPatch(value_num=13))
    first, new = client.post(path, json={**PANEL, "keep": [0, 1]}).json()
    assert first["duplicate"] and not new["duplicate"]
    assert len(v.member_records(mid)) == 2 and v.get_record(original.id).value_num == 13
    other = v.create_member(MemberCreate(name="Sid"))
    assert not client.post(path.replace(mid, other.id), json=PANEL).json()[0]["duplicate"]
    assert not v.member_records(other.id)


def test_missing_fields_and_repeated_lines_are_visible(entry, client):
    v, mid, path = entry
    response = client.post(path, json={"table": "Test,Value\nMystery,0.000012\nMystery,0.000012"})
    a, b = response.json()
    assert "unit" in a["note"] and "date" in a["note"]
    assert a["value"] == "0.000012" and not a["duplicate"] and b["duplicate"]
    assert not v.member_records(mid)


@pytest.mark.parametrize("table", [
    "First,Last\nAda,Lo",
    "Test,Result,Patient\nFerritin,11,Someone",
    "Test,Result,Other\nFerritin,11,Something",
    "Test,Result,Date\nFerritin,11,2024-10-01",
    "Test,Result,LOINC\nFerritin,11,4548-4",
    "Test,Result,Flag\nFerritin,11,invalid",
    "Test,Result\nFerritin,=1+3",
    'Test,Result\nFerritin,"a\nline"',
    "Test,Result\nFerritin,1e350",
    "Test,Result\n" + "Value,3\n" * 101,
])
def test_invalid_tables_are_not_partially_saved_or_echoed(table, entry, client):
    v, mid, path = entry
    r = client.post(path, json={**PANEL, "table": table, "keep": [0]})
    assert r.status_code == 400
    assert "Ferritin" not in r.text and "Someone" not in r.text
    assert not v.member_records(mid)


@pytest.mark.parametrize("keep", [[1, 1], [3], [-1], [False], ["2"], []])
def test_choose_only_valid_rows(entry, client, keep):
    v, mid, path = entry
    assert client.post(path, json={**PANEL, "keep": keep}).status_code in (400, 422)
    assert not v.member_records(mid)


def test_recheck_access_after_preview(entry, client):
    v, mid, path = entry
    assert client.post(path, json=PANEL).is_success
    v.set_lock(mid, "9052")
    v.lock_again(mid)
    assert client.post(path, json={**PANEL, "keep": [0]}).status_code == 423
    assert client.post(path, json=PANEL).status_code == 423
    assert not v.list_records(RecordQuery()).items


def test_failed_final_write_rolls_back_the_panel(entry, client, monkeypatch):
    v, mid, path = entry
    original = v._upsert

    def fail_after_first(conn, record, members):
        if record.title == "Glucose":
            raise BadRequest("Test failure")
        return original(conn, record, members)

    monkeypatch.setattr(v, "_upsert", fail_after_first)
    assert client.post(path, json={**PANEL, "keep": [0, 1]}).status_code == 400
    assert not v.member_records(mid)
