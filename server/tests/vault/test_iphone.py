"""iPhone imports are Mac-confirmed, bounded, profile-scoped and atomic."""
import json

import pytest

from medika import config
from medika.contracts import RecordPatch, RecordQuery
from medika.importers import iphone

AUTH = {config.SHELL_HEADER: "only-the-native-app"}

READINGS = [
    {"kind": "lab", "date": "2025-02-07", "value": 12, "title": "Ferritin", "code": "2276-4",
     "unit": "ng/mL", "low": 15, "high": 150, "flag": "low"},
    {"kind": "lab", "date": "2026-01-02", "text": "<5", "title": "Glucose", "unit": "mmol/L"},
    {"kind": "bloodPressure", "date": "2026-01-03T08:00:00-08:00", "value": 119, "diastolic": 79},
    {"kind": "steps", "date": "2026-01-03", "value": 8123},
]


@pytest.fixture
def pairing(app, client):
    app.state.services.shell_secret = AUTH[config.SHELL_HEADER]
    person = client.post("/api/members", json={"name": "River", "birth_date": "1990-04-06"}).json()
    return app.state.services.vault, person["id"]


def url(mid):
    return f"/api/imports/iphone?member_id={mid}"


def packet(readings=READINGS):
    return {"version": 1, "readings": readings}


def test_browser_cannot_submit_or_choose_another_person(pairing, client):
    v, mid = pairing
    assert client.post(url(mid), json=packet()).status_code == 403
    assert client.post(url(mid), json=packet(), headers={config.SHELL_HEADER: "wrong"}).status_code == 403
    assert client.post(url("missing"), json=packet(), headers=AUTH).status_code == 404
    assert client.post(url(mid), json={**packet(), "member_id": "other"}, headers=AUTH).status_code == 400
    assert not v.list_imports() and not v.lab_series(mid)
    assert client.put(f"/api/members/{mid}/lock", json={"passcode": "1234"}).is_success
    assert client.post(url(mid), json=packet(), headers=AUTH).status_code == 423


def test_reviewed_transfer_is_immediately_visible_with_sources(pairing, client):
    v, mid = pairing
    result = client.post(url(mid), json=packet(), headers=AUTH)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["counts"] == {"labs": 2, "vitals": 2}
    assert data["source"] == "apple_health" and data["status"] == "done" and data["file_id"] is None
    glucose, iron = v.lab_series(mid)
    assert iron.latest.flag == "low" and iron.ref_high == 150
    assert glucose.latest.value is None and glucose.latest.text == "<5" and glucose.latest.original_unit == "mmol/L"
    assert v.get_record(iron.latest.record_id).import_id == data["id"]
    bp = next(s for s in v.lab_series(mid, kinds=["vital"]) if s.key == "blood_pressure")
    assert (bp.latest.value, bp.latest.value2, bp.latest.date) == (119, 79, "2026-01-03")
    assert len(v.list_records(RecordQuery(member_id=mid)).items) == 4


def test_revision_reaches_the_record_and_report_without_silently_replacing_it(pairing, client):
    v, mid = pairing
    assert client.post(url(mid), json=packet([READINGS[0]]), headers=AUTH).is_success
    result = {**READINGS[0], "value": 13, "revision": "corrected"}
    assert client.post(url(mid), json=packet([result]), headers=AUTH).is_success
    series, = v.lab_series(mid)
    assert len(series.points) == 2
    revised, = [p for p in series.points if p.revision == "corrected"]
    assert revised.value == 13
    assert v.get_record(revised.record_id).detail["fhir_status"] == "corrected"
    preview = client.post(f"/api/members/{mid}/lab-report", json={"record_ids": [revised.record_id]})
    assert preview.json()["readings"][0]["revision"] == "corrected"


def test_daily_refresh_is_idempotent_and_respects_edits(pairing, client):
    v, mid = pairing
    def send(value):
        readings = [*READINGS[:-1], {**READINGS[-1], "value": value}]
        return client.post(url(mid), json=packet(readings), headers=AUTH).json()

    first = send(2702)
    assert send(2702)["already_had"] == first["counts"]
    assert "Updated 1 daily measurement" in send(8911)["message"]
    items = v.list_records(RecordQuery(member_id=mid)).items
    assert len(items) == 4
    steps = next(r for r in items if r.title == "Steps")
    assert steps.value_num == 8911
    v.update_record(steps.id, RecordPatch(value_num=8710, reviewed=True))
    send(9430)
    assert v.get_record(steps.id).value_num == 8710


@pytest.mark.parametrize("bad", [
    {"kind": "lab", "title": "X", "text": "<5", "value": 5},
    {"kind": "lab", "title": "X", "value": 0, "member_id": "not permitted"},
    {"kind": "lab", "title": "X", "value": 0, "low": 3, "high": 2},
    {"kind": "lab", "title": "X", "value": 0, "file_id": "untrusted"},
    {"kind": "lab", "title": "X", "value": 0, "date": "2026-02-29"},
    {"kind": "lab", "title": "X", "value": "123"},
    {"kind": "lab", "title": "X", "value": 5, "revision": "preliminary"},
    {"kind": "steps", "date": "2026-02-01", "value": 3, "revision": "amended"},
    {"kind": "lab", "title": "X\n## heading", "value": 1},
    {"kind": "bloodPressure", "date": "2026-02-01", "value": 122},
    {"kind": "steps", "date": "2026-02-01", "value": 42, "unit": "mg"},
    {"kind": "sleep", "date": "2026-02-01", "value": -1},
    {"kind": "note", "date": "2026-02-01", "text": "outside schema"},
])
def test_rejects_invalid_data_before_writing(pairing, client, bad):
    v, mid = pairing
    response = client.post(url(mid), json=packet([*READINGS, bad]), headers=AUTH)
    assert response.status_code == 400 and "Ferritin" not in response.text
    assert not v.list_imports() and not v.lab_series(mid)


def test_packet_size_and_version_limits(pairing, client):
    v, mid = pairing
    for payload in [
        b"x" * (iphone.MAX_BYTES + 1), b"{}", b'{"version":2,"readings":[]}',
        json.dumps(packet([READINGS[-1]] * 5001)).encode(),
        json.dumps(packet([READINGS[-1], {**READINGS[-1], "value": 674}])).encode(),
    ]:
        assert client.post(url(mid), content=payload, headers=AUTH).status_code == 400
    assert not v.list_imports()


def test_transaction_rolls_back_if_access_changes(pairing, monkeypatch):
    from medika.errors import MemberLocked

    v, mid = pairing
    changes = []
    original = v._upsert
    def observe_save(*args):
        changes.append("write")
        return original(*args)

    def check_access(person):
        if changes:
            raise MemberLocked("Locked during the transfer.")

    with monkeypatch.context() as mock:
        mock.setattr(v, "_upsert", observe_save)
        mock.setattr(v, "check_access", check_access)
        readings = iphone.records(json.dumps(packet()).encode(), mid)
        with pytest.raises(MemberLocked):
            v.import_iphone(mid, readings)
    assert changes and not v.list_imports() and not v.list_records(RecordQuery(member_id=mid)).items
