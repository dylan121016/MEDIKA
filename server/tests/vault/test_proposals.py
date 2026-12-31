"""QA pass 4 (P1): an unconfirmed read never rewrites a record the person already has. It
becomes a held proposal beside the record; only an explicitly ticked accept applies it, and
the record keeps the old values in its history."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from medika.contracts import ImportCreate, ImportUpdate, RecordIn


@pytest.fixture
def svc(app):
    return app.state.services


def _metformin(member_id: str, import_id: str, *, dose: str, status: str, held: bool, **kw) -> RecordIn:
    return RecordIn(
        member_id=member_id, kind="medication", title="Metformin", status=status, source="pdf",
        import_id=import_id, dedupe_key="med|metformin", held=held, confidence=0.8,
        summary=f"{dose}, twice a day.", detail={"dose": dose, "frequency": "twice a day"}, **kw,
    )


def _setup(client: TestClient, svc):
    v = svc.vault
    rosa = client.post("/api/members", json={"name": "Rosa"}).json()["id"]
    first = v.create_import(ImportCreate(source="pdf", member_id=rosa))
    rec = v.upsert_record(_metformin(rosa, first.id, dose="500 mg", status="stopped", held=True)).record
    v.update_import(first.id, ImportUpdate(status="needs_review", needs="review"))
    r = client.post(f"/api/imports/{first.id}/review", json={"accept": [rec.id], "checked": [rec.id]})
    assert r.status_code == 200, r.text
    before = client.get(f"/api/records/{rec.id}").json()
    assert before["reviewed"] and not before["held"] and before["detail"]["dose"] == "500 mg"
    return v, rosa, rec.id, before


def _discharge_read(v, rosa: str, *, held: bool = True) -> tuple[str, str]:
    sheet = v.create_import(ImportCreate(source="pdf", member_id=rosa, label="discharge.pdf"))
    v.update_import(sheet.id, ImportUpdate(status="reading"))
    if not held:
        v.update_import(sheet.id, ImportUpdate(status="needs_review", needs="review"))
    res = v.upsert_record(_metformin(rosa, sheet.id, dose="1000 mg", status="active", held=held))
    v.update_import(sheet.id, ImportUpdate(status="needs_review", needs="review"))
    return sheet.id, res.record.id


def test_a_held_read_never_rewrites_a_reviewed_record(client: TestClient, svc) -> None:
    v, rosa, rid, before = _setup(client, svc)
    sheet, prop_id = _discharge_read(v, rosa)
    assert prop_id != rid
    assert client.get(f"/api/records/{rid}").json() == before  # byte for byte
    # the proposal waits in the sheet's review list, saying what it would change
    items = client.get("/api/records", params={"import_id": sheet}).json()["items"]
    prop = next(i for i in items if i["id"] == prop_id)
    assert prop["held"] and prop["detail"]["updates"] == rid
    assert prop["detail"]["changes"]["status"] == ["stopped", "active"]
    assert prop["detail"]["changes"]["detail.dose"] == ["500 mg", "1000 mg"]
    # nowhere else: Medicines, search
    shown = client.get("/api/records", params={"member_id": rosa, "kind": "medication"}).json()["items"]
    assert [i["id"] for i in shown] == [rid]
    # "Keep all" (accepted, not ticked one by one) changes nothing
    client.post(f"/api/imports/{sheet}/review", json={"accept": [prop_id]})
    assert client.get(f"/api/records/{rid}").json() == before
    # ticked: the change applies, and the record keeps its history
    r = client.post(f"/api/imports/{sheet}/review", json={"accept": [prop_id], "checked": [prop_id]})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    after = client.get(f"/api/records/{rid}").json()
    assert (after["status"], after["detail"]["dose"]) == ("active", "1000 mg")
    assert after["detail"]["history"][0]["changes"]["detail.dose"] == ["500 mg", "1000 mg"]
    assert client.get(f"/api/records/{prop_id}").status_code == 404  # the proposal is used up


def test_rejecting_the_proposal_leaves_the_record(client: TestClient, svc) -> None:
    v, rosa, rid, before = _setup(client, svc)
    sheet, prop_id = _discharge_read(v, rosa)
    r = client.post(f"/api/imports/{sheet}/review", json={"reject": [prop_id]})
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert client.get(f"/api/records/{rid}").json() == before


def test_unheld_read_in_a_review_import_proposes_too(client: TestClient, svc) -> None:
    v, rosa, rid, before = _setup(client, svc)
    sheet, prop_id = _discharge_read(v, rosa, held=False)
    assert prop_id != rid and client.get(f"/api/records/{rid}").json() == before


def test_same_values_make_no_proposal(client: TestClient, svc) -> None:
    v, rosa, rid, before = _setup(client, svc)
    sheet = v.create_import(ImportCreate(source="pdf", member_id=rosa)).id
    res = v.upsert_record(_metformin(rosa, sheet, dose="500 mg", status="stopped", held=True))
    assert res.record.id == rid and not res.created
    assert client.get(f"/api/records/{rid}").json() == before


def test_a_typed_record_is_protected_from_a_review_import(client: TestClient, svc) -> None:
    v = svc.vault
    rosa = client.post("/api/members", json={"name": "Rosa"}).json()["id"]
    typed = v.upsert_record(RecordIn(member_id=rosa, kind="medication", title="Metformin", status="active",
                                     source="manual", dedupe_key="med|metformin",
                                     detail={"dose": "500 mg"})).record
    before = client.get(f"/api/records/{typed.id}").json()
    sheet = v.create_import(ImportCreate(source="pdf", member_id=rosa))
    v.update_import(sheet.id, ImportUpdate(status="needs_review", needs="review"))
    v.upsert_record(_metformin(rosa, sheet.id, dose="1000 mg", status="active", held=False))
    assert client.get(f"/api/records/{typed.id}").json() == before


def test_importer_wording_kept_and_a_moved_proposal_never_patches_someone_else(client: TestClient, svc) -> None:
    v, rosa, rid, before = _setup(client, svc)
    sheet = v.create_import(ImportCreate(source="pdf", member_id=rosa))
    reason = "MEDIKA already has Metformin as on hold, 500 mg. This page says 1000 mg twice daily. Update it?"
    prop = v.upsert_record(_metformin(rosa, sheet.id, dose="1000 mg", status="active", held=True,
                                      )).record
    assert prop.detail["review_reason"] == "This would change a record you already have."
    rec = _metformin(rosa, sheet.id, dose="1000 mg", status="active", held=True)
    rec.detail["review_reason"] = reason
    prop = v.upsert_record(rec).record
    assert prop.detail["review_reason"] == reason and prop.detail["updates"] == rid
    ben = client.post("/api/members", json={"name": "Ben"}).json()["id"]
    v.update_import(sheet.id, ImportUpdate(status="needs_review", needs="review"))
    client.post(f"/api/imports/{sheet.id}/move", json={"member_id": ben})
    client.post(f"/api/imports/{sheet.id}/review", json={"accept": [prop.id], "checked": [prop.id]})
    assert client.get(f"/api/records/{rid}").json() == before  # Rosa's record untouched
    moved = client.get(f"/api/records/{prop.id}").json()
    assert moved["member_id"] == ben and not moved["held"]
