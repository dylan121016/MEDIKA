"""Vault HTTP API: status, settings, members, passcodes, records, labs, timeline, files,
export / restore / erase. Uses the real vault on the test's temporary MEDIKA_HOME."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from medika import config
from medika.app import create_app
from medika.contracts import ImportCreate, MemberCreate, RecordIn
from medika.testing import TEST_TOKEN


def _err(r, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code


@pytest.fixture
def svc(app):
    return app.state.services


@pytest.fixture
def ada(client: TestClient) -> dict:
    r = client.post("/api/members", json={"name": "Ada", "birth_date": "1980-05-01", "sex": "female"})
    assert r.status_code == 201
    return r.json()


def test_status_reports_vault(client: TestClient) -> None:
    body = client.get("/api/status").json()
    assert body["vault"]["encrypted"] is True  # SQLCipher is a core dependency
    assert body["vault"]["filevault"] in (True, False, None)


def test_settings_round_trip(client: TestClient) -> None:
    s = client.get("/api/settings").json()
    assert s["emergency_number"] == "120" and s["units"] == "metric"
    s = client.put("/api/settings", json={"emergency_number": "999", "country": "gb", "units": "metric"}).json()
    assert (s["emergency_number"], s["country"], s["units"]) == ("999", "GB", "metric")
    assert client.get("/api/settings").json()["country"] == "GB"
    _err(client.put("/api/settings", json={"country": "Britain"}), 400, "bad_request")
    _err(client.put("/api/settings", json={"nope": 1}), 422, "invalid_request")


def test_usage(client: TestClient, ada: dict) -> None:
    u = client.get("/api/vault/usage").json()
    assert u["records"] == 0 and u["db_bytes"] > 0 and isinstance(u["listening"], list)


def test_members_api(client: TestClient, ada: dict) -> None:
    assert [m["name"] for m in client.get("/api/members").json()] == ["Ada"]
    r = client.patch(f"/api/members/{ada['id']}", json={"relation": "me"})
    assert r.json()["relation"] == "me"
    _err(client.get("/api/members/nope"), 404, "not_found")
    _err(client.post("/api/members", json={"name": ""}), 422, "invalid_request")
    ov = client.get(f"/api/members/{ada['id']}/overview").json()
    assert ov["member"]["id"] == ada["id"] and ov["age"] >= 46
    assert client.delete(f"/api/members/{ada['id']}").status_code == 204
    assert client.get("/api/members").json() == []
    assert len(client.get("/api/members?include_archived=true").json()) == 1


def test_records_api(client: TestClient, ada: dict) -> None:
    r = client.post("/api/records", json={
        "member_id": ada["id"], "kind": "lab", "title": "LDL Cholesterol", "value_num": 162,
        "unit": "mg/dL", "occurred_at": "2024-01-05",
    })
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["source"] == "manual" and rec["flag"] == "high" and rec["reviewed"] is True
    client.post("/api/records", json={
        "member_id": ada["id"], "kind": "lab", "title": "LDL Chol Calc", "value_num": 3.4,
        "unit": "mmol/L", "occurred_at": "2025-01-05",
    })
    page = client.get("/api/records", params={"member_id": ada["id"], "q": "what's my LDL?"}).json()
    assert len(page["items"]) == 2 and page["items"][0]["occurred_at"] == "2025-01-05"
    page = client.get("/api/records", params=[("kind", "lab"), ("kind", "vital"), ("limit", 1)]).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    labs = client.get(f"/api/members/{ada['id']}/labs").json()
    assert labs[0]["key"] == "ldl" and labs[0]["count"] == 2 and labs[0]["unit"] == "mmol/L"  # CN setting (metric)
    assert client.get(f"/api/members/{ada['id']}/labs?kind=vital").json() == []
    tl = client.get(f"/api/members/{ada['id']}/timeline", params={"kinds": "lab,vital"}).json()
    assert [m["month"] for m in tl] == ["2025-01", "2024-01"]
    _err(client.get(f"/api/members/{ada['id']}/timeline", params={"kinds": "lab,potion"}), 400, "bad_request")
    patched = client.patch(f"/api/records/{rec['id']}", json={"value_num": 90}).json()
    assert patched["flag"] == "normal"
    assert client.delete(f"/api/records/{rec['id']}").status_code == 204
    _err(client.get(f"/api/records/{rec['id']}"), 404, "not_found")


def test_files_api(client: TestClient, svc, ada: dict) -> None:
    v = svc.vault
    pdf = v.add_file(b"%PDF-1.4 hello", original_name="Quest labs.pdf")
    html = v.add_file(b"<html><script>alert(1)</script></html>", original_name="x.html", mime="text/html")
    v.set_file_preview(pdf.id, b"\x89PNG fake")
    r = client.get(f"/api/files/{pdf.id}")
    assert r.status_code == 200 and r.content == b"%PDF-1.4 hello"
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    r = client.get(f"/api/files/{html.id}")
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")
    r = client.get(f"/api/files/{pdf.id}/preview")
    assert r.status_code == 200 and r.content == b"\x89PNG fake" and r.headers["content-type"] == "image/png"
    r = client.get(f"/api/files/{html.id}/preview")
    assert r.status_code == 204 and r.headers["x-medika-preview"] == "none"
    _err(client.get("/api/files/..%2F..%2Fmedika.db"), 404, "not_found")
    _err(client.get("/api/files/nope"), 404, "not_found")


def test_passcode_api(app, client: TestClient, svc, ada: dict) -> None:
    rid = svc.vault.upsert_record(RecordIn(
        member_id=ada["id"], kind="lab", title="TSH", value_num=2, unit="mIU/L", source="manual",
    )).record.id
    f = svc.vault.add_file(b"%PDF private")
    svc.vault.upsert_record(RecordIn(member_id=ada["id"], kind="document", title="Doc", source="pdf", file_id=f.id))
    r = client.put(f"/api/members/{ada['id']}/lock", json={"passcode": "2468"})
    assert r.json() == {"member_id": ada["id"], "locked": True, "unlocked": False}
    m = client.get(f"/api/members/{ada['id']}").json()
    assert m["locked"] is True and m["unlocked"] is False  # the member itself is still listed
    _err(client.get(f"/api/records/{rid}"), 423, "locked")
    _err(client.get(f"/api/members/{ada['id']}/overview"), 423, "locked")
    _err(client.get(f"/api/members/{ada['id']}/labs"), 423, "locked")
    _err(client.get(f"/api/files/{f.id}"), 423, "locked")
    assert client.get("/api/records").json()["items"] == []  # whole-family list skips them
    _err(client.post(f"/api/members/{ada['id']}/unlock", json={"passcode": "1111"}), 403, "wrong_passcode")
    assert client.post(f"/api/members/{ada['id']}/unlock", json={"passcode": "2468"}).json()["unlocked"]
    assert client.get(f"/api/records/{rid}").status_code == 200
    # forgotten passcode: the shell gets a nonce after Touch ID, then the page removes the lock
    _err(client.post(f"/api/members/{ada['id']}/lock/reset-nonce"), 403, "forbidden")
    svc.shell_secret = "shell-secret"
    r = client.post(f"/api/members/{ada['id']}/lock/reset-nonce", headers={config.SHELL_HEADER: "shell-secret"})
    nonce = r.json()["nonce"]
    r = client.request("DELETE", f"/api/members/{ada['id']}/lock", json={"reset_nonce": nonce})
    assert r.json()["locked"] is False
    r = client.request("DELETE", f"/api/members/{ada['id']}/lock", json={"reset_nonce": nonce})
    assert r.json()["locked"] is False  # nothing to remove any more


def test_export_restore_erase(client: TestClient, svc, ada: dict) -> None:
    v = svc.vault
    f = v.add_file(b"%PDF-1.4 report", original_name="r.pdf")
    v.set_file_preview(f.id, b"\x89PNG p")
    v.upsert_record(RecordIn(member_id=ada["id"], kind="lab", title="Ferritin", value_num=12, unit="ng/mL",
                             source="pdf", file_id=f.id, dedupe_key="fe"))
    client.post("/api/consent", json={"accepted": True})
    _err(client.post("/api/vault/export", json={"passphrase": "short"}), 422, "invalid_request")
    r = client.post("/api/vault/export", json={"passphrase": "correct horse battery"})
    assert r.status_code == 200
    blob = r.content
    assert blob.startswith(b"MEDIKABK1\n") and b"Ferritin" not in blob and b"%PDF" not in blob
    assert ".medikabackup" in r.headers["content-disposition"]
    assert not any((v.home / "run" / "transfer").rglob("*.medikabackup"))  # cleaned up

    _err(client.post("/api/vault/erase", json={"confirm": "yes"}), 422, "invalid_request")
    assert client.post("/api/vault/erase", json={"confirm": "erase"}).status_code == 204
    assert client.get("/api/status").json()["consent_accepted"] is False
    # A fresh MEDIKA: only the agreement and a first-run restore are open (consent gate).
    _err(client.get("/api/members"), 403, "consent_required")
    _err(client.post("/api/vault/erase", json={"confirm": "erase"}), 403, "consent_required")
    files = {"file": ("b.medikabackup", blob, "application/octet-stream")}
    _err(client.post("/api/vault/restore", files=files, data={"passphrase": "wrong passphrase"}), 400, "wrong_passphrase")
    _err(client.post("/api/vault/restore", files=files), 400, "wrong_passphrase")
    r = client.post("/api/vault/restore", files=files, data={"passphrase": "correct horse battery"})
    assert r.status_code == 204, r.text
    # the backup brought back its own consent, so everything is open again
    assert client.get("/api/status").json()["consent_accepted"] is True
    assert [m["name"] for m in client.get("/api/members").json()] == ["Ada"]
    assert client.get(f"/api/files/{f.id}").content == b"%PDF-1.4 report"
    assert client.get(f"/api/files/{f.id}/preview").content == b"\x89PNG p"
    assert client.get("/api/records", params={"q": "ferritin"}).json()["items"][0]["title"] == "Ferritin"
    assert client.get("/api/status").json()["consent_accepted"] is True

    bad = {"file": ("x.zip", b"not a zip", "application/zip")}
    _err(client.post("/api/vault/restore", files=bad), 400, "bad_request")


def test_plain_zip_backup_round_trip(tmp_path, svc, ada: dict) -> None:
    v = svc.vault
    v.upsert_record(RecordIn(member_id=ada["id"], kind="note", title="Hello", source="text", dedupe_key="n"))
    dest = v.export_zip(tmp_path / "b.zip")
    with zipfile.ZipFile(dest) as zf:
        names = set(zf.namelist())
        assert {"manifest.json", "db/records.jsonl", "db/members.jsonl"} <= names
    v.erase()
    v.restore_zip(dest)
    assert v.search_records("hello")[0].title == "Hello"


def test_restore_survives_app_restart(medika_home, svc, ada: dict) -> None:
    app = create_app(token=TEST_TOKEN)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert [m["name"] for m in c.get("/api/members").json()] == ["Ada"]
        assert c.get("/api/status").json()["vault"]["encrypted"] is True
    app.state.services.vault.close()


def test_fhir_export(client: TestClient, svc) -> None:
    from medika.db.demo import seed

    seed(svc.vault, quiet=True)
    rosa = next(m for m in client.get("/api/members").json() if m["name"] == "Rosa Delgado")
    r = client.get(f"/api/members/{rosa['id']}/fhir")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/fhir+json")
    assert "attachment" in r.headers["content-disposition"]
    bundle = r.json()
    assert bundle["resourceType"] == "Bundle" and bundle["type"] == "collection"
    kinds = {e["resource"]["resourceType"] for e in bundle["entry"]}
    assert {"Patient", "Observation", "Condition", "MedicationStatement", "AllergyIntolerance",
            "Immunization", "Encounter"} <= kinds
    bp = next(e["resource"] for e in bundle["entry"]
              if e["resource"]["resourceType"] == "Observation" and e["resource"]["code"].get("text") == "Blood pressure")
    assert [c["code"]["coding"][0]["code"] for c in bp["component"]] == ["8480-6", "8462-4"]
    egfr = [e["resource"] for e in bundle["entry"]
            if e["resource"]["resourceType"] == "Observation"
            and e["resource"]["code"]["coding"][0]["code"] == "98979-8"][-1]  # the newest
    assert egfr["valueQuantity"]["unit"] == "mL/min/1.73m2" and egfr["interpretation"][0]["coding"][0]["code"] == "L"
    patient_ref = bundle["entry"][0]["fullUrl"]
    assert patient_ref.startswith("urn:uuid:") and bp["subject"]["reference"] == patient_ref


def test_demo_seed_is_idempotent_and_consistent(svc) -> None:
    from datetime import date

    from medika.db.demo import seed, whole_years
    from medika.knowledge.calculators import egfr_ckd_epi_2021

    v = svc.vault
    first = seed(v, quiet=True)
    again = seed(v, quiet=True)
    assert first["created"] == first["records"] and again["created"] == 0
    assert len(v.list_members()) == 4 and len(v.list_visits()) == 3
    people = {m.name: m for m in v.list_members()}
    daniel = people["Daniel Rivera"]
    ldl = v.lab_series(daniel.id, key="ldl")[0]
    values = [p.value for p in ldl.points]
    assert ldl.count == 7 and max(values) == values[2] and values[-1] < 100  # rose, then improved
    assert v.overview(daniel.id).age == 41 and v.overview(people["Lucy Rivera"].id).age == 9
    rosa = people["Rosa Delgado"]
    assert v.overview(rosa.id).age == 72
    # Use the stored ORIGINAL mg/dL value: metric display converts creatinine to umol/L,
    # but the CKD-EPI calculator expects mg/dL. The record keeps value_num in mg/dL.
    creat = {p.date: v.get_record(p.record_id).value_num
             for p in v.lab_series(rosa.id, key="creatinine")[0].points}
    for p in v.lab_series(rosa.id, key="egfr")[0].points:
        rec = v.get_record(p.record_id)
        age = whole_years(date.fromisoformat(rosa.birth_date), date.fromisoformat(p.date))
        assert egfr_ckd_epi_2021(creat[p.date], age, "female") == p.value
        assert 45 <= p.value <= 59 or p.date < "2024"  # stage 3a in recent years
        assert rec.detail["equation"] == "CKD-EPI 2021"
    bp = v.lab_series(rosa.id, kinds=("vital",), key="blood_pressure")[0]
    assert bp.count == 26 and bp.latest.value2 is not None


def test_restore_refuses_crafted_paths(tmp_path, svc) -> None:
    import json as _json

    from medika.errors import BadRequest

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("manifest.json", _json.dumps({"format": "medika-backup", "schema_version": 1}))
        row = {"id": "../../../escape", "sha256": "../../outside", "kind": "pdf", "created_at": "t"}
        zf.writestr("db/files.jsonl", _json.dumps(row) + "\n")
        zf.writestr("files/../../outside", b"x")
        zf.writestr("previews/../../../escape.png", b"x")
    with pytest.raises(BadRequest):
        svc.vault.restore_zip(evil)
    assert not any(p.name in ("escape.png", "outside") for p in tmp_path.rglob("*"))


def test_settings_doctor_model(client: TestClient) -> None:
    assert client.put("/api/settings", json={"doctor_model": "medgemma-2-26b-q8_0"}).json()["doctor_model"] == "medgemma-2-26b-q8_0"
    _err(client.put("/api/settings", json={"doctor_model": "gpt-9"}), 400, "bad_request")
    assert client.put("/api/settings", json={"doctor_model": None}).json()["doctor_model"] is None


def test_message_import_ids_through_the_api(client: TestClient, svc, ada: dict) -> None:
    if svc.brain is None:
        pytest.skip("brain not built")
    imp = svc.vault.create_import(ImportCreate(source="pdf", member_id=ada["id"], label="lab_report.pdf"))
    conv = client.post("/api/conversations", json={"member_id": ada["id"]}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages",
                    json={"content": "What does my new lab report show?", "import_ids": [imp.id, "unknown"]})
    assert r.status_code == 200
    msgs = client.get(f"/api/conversations/{conv['id']}").json()["messages"]
    user = [m for m in msgs if m["role"] == "user"]
    assert user and user[0]["import_ids"] == [imp.id]
    assert all(m["import_ids"] == [] for m in msgs if m["role"] == "assistant")
    assert svc.vault._staged_imports == {}


def test_display_fields_over_http(client: TestClient, ada: dict) -> None:
    client.put("/api/settings", json={"units": "us"})
    client.post("/api/records", json={"member_id": ada["id"], "kind": "lab", "title": "BUN",
                                      "value_num": 18, "unit": "mg/dL", "occurred_at": "2025-01-01"})
    item = client.get("/api/records", params={"member_id": ada["id"]}).json()["items"][0]
    assert (item["display_name"], item["display_unit"]) == ("Kidney waste (BUN)", "mg/dL")
    ov = client.get(f"/api/members/{ada['id']}/overview").json()
    assert ov["recent_labs"][0]["display_name"] == "Kidney waste (BUN)"
    s = client.get(f"/api/members/{ada['id']}/labs").json()[0]
    assert s["title"] == "Kidney waste (BUN)" and s["display_unit"] == "mg/dL" and "note" in s
    assert "note" in s["latest"]
    # read-only: a PATCH carrying them is refused rather than silently ignored
    r = client.patch(f"/api/records/{item['id']}", json={"display_name": "x"})
    assert r.status_code == 422


def test_possibility_common_can_be_unknown() -> None:
    from medika.contracts import AnswerCard, Possibility

    assert Possibility(name="Cold").common is None
    card = AnswerCard.model_validate({"kind": "symptom", "care": "self_care", "care_reason": "x",
                                      "possibilities": [{"name": "Cold", "common": None},
                                                        {"name": "Flu", "common": True}]})
    assert [p.common for p in card.possibilities] == [None, True]


def test_first_run_restore_rules(medika_home, tmp_path) -> None:
    """Restore is open before the agreement only on a fresh vault; a backup without consent
    still leads to Welcome's agreement step."""
    from medika.db.testing import accept_consent

    # a backup made from a vault that never accepted the agreement
    src = create_app(token=TEST_TOKEN, vault_dir=tmp_path / "other")
    sv = src.state.services.vault
    sv.create_member(MemberCreate(name="Zoe"))
    plain_backup = sv.export_zip(tmp_path / "noconsent.medikabackup", passphrase="a passphrase here")
    accept_consent(sv)
    consented = sv.export_zip(tmp_path / "consent.medikabackup", passphrase="a passphrase here")
    sv.close()

    app = create_app(token=TEST_TOKEN)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        def restore(path):
            return c.post("/api/vault/restore", data={"passphrase": "a passphrase here"},
                          files={"file": ("b.medikabackup", path.read_bytes(), "application/octet-stream")})

        assert restore(plain_backup).status_code == 204  # fresh: allowed before consent
        status = c.get("/api/status").json()
        assert status["consent_accepted"] is False  # no consent in it: Welcome asks
        _err(c.get("/api/members"), 403, "consent_required")
        _err(restore(consented), 403, "consent_required")  # not fresh any more: agreement first
        c.post("/api/consent", json={"accepted": True})
        assert [m["name"] for m in c.get("/api/members").json()] == ["Zoe"]
    app.state.services.vault.close()


def test_numbers_find_measurements(client: TestClient, ada: dict) -> None:
    client.post("/api/records", json={"member_id": ada["id"], "kind": "vital", "title": "Weight",
                                      "value_num": 85.275, "unit": "kg", "occurred_at": "2025-01-01"})
    client.post("/api/records", json={"member_id": ada["id"], "kind": "lab", "title": "Hemoglobin A1c",
                                      "value_num": 5.7, "unit": "%", "occurred_at": "2025-01-01"})

    def titles(q: str) -> list[str]:
        return [r["title"] for r in client.get("/api/records", params={"q": q}).json()["items"]]

    assert titles("188") == ["Weight"]  # 85.3 kg is 188 lb, as the person sees it
    assert titles("188 lb") == ["Weight"]
    assert titles("85.3 kg") == ["Weight"]
    assert "Hemoglobin A1c" in titles("5.7")


def test_index_is_rebuilt_once_when_its_contents_change(tmp_path) -> None:
    from medika.db.testing import temp_vault

    v = temp_vault(tmp_path)
    m = v.create_member(MemberCreate(name="Ada"))
    v.upsert_record(RecordIn(member_id=m.id, kind="vital", title="Weight", value_num=70, unit="kg",
                             source="manual", dedupe_key="w"))
    conn = v._conn()
    conn.execute("DELETE FROM records_fts")  # an index from an older build, without numbers
    v.set_meta("fts_version", "1")
    v.close()
    v = temp_vault(tmp_path)
    assert [r.title for r in v.search_records("70")] == ["Weight"]
    assert v.get_meta("fts_version") == "2"
    v.close()


def test_file_text_endpoint(client: TestClient, svc, ada: dict) -> None:
    v = svc.vault
    f = v.add_file(b"%PDF report", original_name="r.pdf")
    v.upsert_record(RecordIn(member_id=ada["id"], kind="document", title="Report", source="pdf",
                             file_id=f.id, dedupe_key="doc"))
    _err(client.get(f"/api/files/{f.id}/text"), 404, "not_found")  # no text yet
    v.set_file_text(f.id, "Ferritin 12 ng/mL (low)")
    assert client.get(f"/api/files/{f.id}/text").json() == {"text": "Ferritin 12 ng/mL (low)"}
    assert client.get(f"/api/files/{f.id}/info").json()["has_text"] is True
    _err(client.get("/api/files/nope/text"), 404, "not_found")
    v.set_lock(ada["id"], "1234")
    _err(client.get(f"/api/files/{f.id}/text"), 423, "locked")


def test_save_lab_questions_without_replacing_the_visit(client: TestClient, ada: dict) -> None:
    response = client.post("/api/visits", json={
        "member_id": ada["id"], "title": "Lab review",
        "questions": [" Which lab? ", "", "Which lab?"],
    })
    assert response.status_code == 201
    visit = response.json()
    assert visit["questions"] == ["Which lab?"] and visit["visit_date"] is None
    path = f"/api/visits/{visit['id']}"
    patch = {"add_questions": ["Which lab?", "What changed? ", "What changed?"]}
    for _ in range(2):
        assert client.patch(path, json=patch).json()["questions"] == ["Which lab?", "What changed?"]
    _err(client.patch(path, json={**patch, "questions": []}), 400, "bad_request")
    assert client.get(path).json()["questions"] == ["Which lab?", "What changed?"]
    assert client.put(f"/api/members/{ada['id']}/lock", json={"passcode": "2468"}).is_success
    _err(client.patch(path, json=patch), 423, "locked")
    _err(client.post("/api/visits", json={"member_id": ada["id"], "title": "Private"}), 423, "locked")
