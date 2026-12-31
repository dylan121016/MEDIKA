"""Lead's QA round: locked imports, consent gate, emergency on a locked profile, records held
for review, archive / restore / delete for good, typed "no preview", record and import moves
and deletes, passcode throttle."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika import db
from medika.api.consent import ConsentGate
from medika.app import create_app
from medika.contracts import (
    ImportCreate,
    ImportUpdate,
    MemberCreate,
    RecordIn,
    RecordQuery,
    ReviewRequest,
)
from medika.db import crypto
from medika.db.keys import FileKeyStore
from medika.db.vault import open_vault
from medika.testing import TEST_TOKEN


def _err(r, status: int, code: str) -> dict:
    assert r.status_code == status, r.text
    body = r.json()["error"]
    assert body["code"] == code
    return body


def _lab(member_id: str, title: str, value: float, when: str, key: str, **kw) -> RecordIn:
    return RecordIn(member_id=member_id, kind="lab", title=title, value_num=value, unit="mg/dL",
                    occurred_at=when, source=kw.pop("source", "pdf"), dedupe_key=key, **kw)


@pytest.fixture
def svc(app):
    return app.state.services


@pytest.fixture
def two(svc):
    v = svc.vault
    a = v.create_member(MemberCreate(name="Ada"))
    b = v.create_member(MemberCreate(name="Ben"))
    return v, a, b


# ---------------------------------------------------------------- 1. locked imports


def test_locked_persons_imports_are_hidden(two) -> None:
    v, a, b = two
    mine = v.create_import(ImportCreate(source="pdf", member_id=a.id, label="ada.pdf"))
    theirs = v.create_import(ImportCreate(source="pdf", member_id=b.id, label="ben-secret.pdf"))
    unassigned = v.create_import(ImportCreate(source="pdf", label="who.pdf"))
    v.set_lock(b.id, "1234")
    assert {i.id for i in v.visible_imports()} == {mine.id, unassigned.id}
    assert v.import_visible(mine) and not v.import_visible(v.get_import(theirs.id))
    from medika.errors import MemberLocked

    with pytest.raises(MemberLocked):
        v.get_import_checked(theirs.id)
    assert v.get_import(theirs.id).id == theirs.id  # the import queue itself is not blocked
    v.unlock(b.id, "1234")
    assert {i.id for i in v.visible_imports()} == {mine.id, theirs.id, unassigned.id}


# ---------------------------------------------------------------- 2. consent first


def test_consent_gate(medika_home: Path) -> None:
    app = create_app(token=TEST_TOKEN)
    app.user_middleware.insert(len(app.user_middleware), _middleware(ConsentGate))
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.get("/api/status").status_code == 200
        assert c.get("/api/settings").status_code == 200
        _err(c.post("/api/members", json={"name": "Ada"}), 403, "consent_required")
        _err(c.get("/api/members"), 403, "consent_required")
        _err(c.put("/api/settings", json={"country": "GB"}), 403, "consent_required")
        _err(c.post("/api/records", json={"member_id": "x", "kind": "note", "title": "t"}), 403, "consent_required")
        _err(c.post("/api/imports", files=[("files[]", ("a.txt", b"hi", "text/plain"))]), 403, "consent_required")
        assert c.get("/").status_code in (200, 503)  # the web app itself is never gated
        anon = TestClient(app)
        assert anon.post("/api/members", json={"name": "Ada"}).status_code == 401  # key first
        assert c.post("/api/consent", json={"accepted": True}).status_code == 200
        assert c.post("/api/members", json={"name": "Ada"}).status_code == 201
    app.state.services.vault.close()


def _middleware(cls):
    from starlette.middleware import Middleware

    return Middleware(cls)


# ---------------------------------------------------------------- 3. emergency on a locked profile


def test_emergency_card_still_shows_for_a_locked_profile(client: TestClient, svc) -> None:
    if svc.brain is None:
        pytest.skip("brain not built")
    v = svc.vault
    m = v.create_member(MemberCreate(name="Ben"))
    v.set_lock(m.id, "1234")
    conv = v.create_conversation(__import__("medika.contracts", fromlist=["ConversationCreate"])
                                 .ConversationCreate())
    r = client.post(f"/api/conversations/{conv.id}/messages",
                    json={"content": "He has crushing chest pain and can't breathe", "member_id": m.id})
    assert r.status_code == 200, r.text
    events = [line.split(": ", 1)[1] for line in r.text.splitlines() if line.startswith("event: ")]
    assert events[0] == "emergency"
    assert "context" not in events and "token" not in events
    assert events[-1] == "error"
    last = json.loads([ln for ln in r.text.splitlines() if ln.startswith("data: ")][-1][6:])
    assert "locked" in last["message"].lower()


# ---------------------------------------------------------------- 4. held for review


def test_held_records_stay_out_of_sight_until_confirmed(two) -> None:
    v, a, _ = two
    imp = v.create_import(ImportCreate(source="image", member_id=a.id))
    held = v.upsert_record(_lab(a.id, "LDL Cholesterol", 162, "2025-01-01", "h1",
                                import_id=imp.id, confidence=0.7, held=True)).record
    v.update_import(imp.id, ImportUpdate(status="needs_review", needs="review"))
    assert held.held is True
    assert v.list_records(RecordQuery(member_id=a.id)).items == []
    assert v.search_records("ldl") == []
    assert v.lab_series(a.id) == [] and v.timeline(a.id) == []
    ov = v.overview(a.id)
    assert ov.recent_labs == [] and ov.counts == {}
    assert len(v.fhir_bundle(a.id)["entry"]) == 1  # only the Patient
    # the review list shows them
    assert [r.id for r in v.list_records(RecordQuery(import_id=imp.id)).items] == [held.id]
    assert [r.id for r in v.list_records(RecordQuery(member_id=a.id, held=True)).items] == [held.id]
    assert v.get_record(held.id).held is True  # the review screen can open it
    v.review_import(imp.id, ReviewRequest(accept=[held.id]))
    assert v.get_import(imp.id).status == "done"
    assert [r.title for r in v.search_records("ldl")] == ["LDL Cholesterol"]
    assert v.lab_series(a.id)[0].count == 1


def test_visible_record_never_goes_back_into_review(two) -> None:
    v, a, _ = two
    r = v.upsert_record(_lab(a.id, "TSH", 2.0, "2025-01-01", "t", source="fhir", confidence=1.0)).record
    again = v.upsert_record(_lab(a.id, "TSH", 2.0, "2025-01-01", "t", confidence=0.6, held=True)).record
    assert again.id == r.id and again.held is False
    patched = v.upsert_record(_lab(a.id, "Glucose", 90, "2025-01-01", "g", confidence=0.6, held=True)).record
    from medika.contracts import RecordPatch

    assert v.update_record(patched.id, RecordPatch(reviewed=True)).held is False


def test_v4_vault_gains_held_column(tmp_path: Path) -> None:
    home = tmp_path / "v"
    home.mkdir(mode=0o700)
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    conn = db.connect(home / "medika.db", key)
    db._apply(conn, db._split_sql(db.schema_sql()), 1)
    for n, mig in ((2, db.MIGRATION_2), (3, db.MIGRATION_3), (4, db.MIGRATION_4)):
        db._apply(conn, mig, n)
    now = "2026-12-01T00:00:00Z"
    conn.execute("INSERT INTO members(id, name, color, created_at, updated_at) VALUES ('01M1','Ada','sage',?,?)", (now, now))
    conn.execute(
        "INSERT INTO records(id, member_id, kind, title, source, value_num, dedupe_key, created_at, updated_at) "
        "VALUES ('01R1', '01M1', 'lab', 'TSH', 'pdf', 2.0, 'k', ?, ?)", (now, now))
    conn.close()
    v = open_vault(home, test=True)
    assert db.current_version(v._conn()) == db.SCHEMA_VERSION >= 5
    rec = v.get_record("01R1")
    assert rec.held is False and rec.title == "TSH"
    v.rebuild_search_index()
    assert [r.id for r in v.search_records("tsh")] == ["01R1"]
    v.close()


# ---------------------------------------------------------------- 5. archive, restore, delete for good


def test_archive_restore_and_purge_api(client: TestClient, svc) -> None:
    v = svc.vault
    m = client.post("/api/members", json={"name": "Grandpa"}).json()
    f = v.add_file(b"%PDF grandpa", original_name="g.pdf")
    v.set_file_preview(f.id, b"\x89PNG g")
    v.upsert_record(RecordIn(member_id=m["id"], kind="document", title="Letter", source="pdf",
                             file_id=f.id, dedupe_key="d"))
    assert client.delete(f"/api/members/{m['id']}").status_code == 204
    assert [x["id"] for x in client.get("/api/members/archived").json()] == [m["id"]]
    assert client.get("/api/members").json() == []
    r = client.post(f"/api/members/{m['id']}/restore")
    assert r.status_code == 200 and r.json()["archived_at"] is None
    assert client.get("/api/members/archived").json() == []
    _err(client.delete(f"/api/members/{m['id']}?purge=true"), 400, "confirmation_required")
    _err(client.post(f"/api/members/{m['id']}/purge", json={"confirm": "yes"}), 422, "invalid_request")
    v.set_lock(m["id"], "1234")
    _err(client.post(f"/api/members/{m['id']}/purge", json={"confirm": "delete"}), 423, "locked")
    v.unlock(m["id"], "1234")
    assert client.post(f"/api/members/{m['id']}/purge", json={"confirm": "delete"}).status_code == 204
    _err(client.get(f"/api/members/{m['id']}"), 404, "not_found")
    _err(client.get(f"/api/files/{f.id}"), 404, "not_found")
    assert not any((v.home / "previews").glob("*.png"))


# ---------------------------------------------------------------- 6. typed "no preview"


def test_no_preview_is_a_204_with_a_header(client: TestClient, svc) -> None:
    v = svc.vault
    a = client.post("/api/members", json={"name": "Ada"}).json()
    f = v.add_file(b"plain text notes", original_name="notes.txt")
    v.upsert_record(RecordIn(member_id=a["id"], kind="document", title="Notes", source="text",
                             file_id=f.id, dedupe_key="n"))
    r = client.get(f"/api/files/{f.id}/preview")
    assert r.status_code == 204 and r.headers["x-medika-preview"] == "none" and r.content == b""
    info = client.get(f"/api/files/{f.id}/info").json()
    assert info["has_preview"] is False and info["original_name"] == "notes.txt"


# ---------------------------------------------------------------- 7. moves and deletes


def test_record_move_respects_both_locks_and_delete_cleans_files(client: TestClient, svc) -> None:
    v = svc.vault
    a = client.post("/api/members", json={"name": "Ada"}).json()
    b = client.post("/api/members", json={"name": "Ben"}).json()
    f = v.add_file(b"%PDF shared", original_name="s.pdf")
    v.set_file_preview(f.id, b"\x89PNG s")
    r1 = v.upsert_record(RecordIn(member_id=a["id"], kind="document", title="Doc", source="pdf",
                                  file_id=f.id, dedupe_key="d1")).record
    r2 = v.upsert_record(_lab(a["id"], "Glucose", 90, "2025-01-01", "g1", file_id=f.id)).record
    v.set_lock(b["id"], "1234")
    _err(client.patch(f"/api/records/{r1.id}", json={"member_id": b["id"]}), 423, "locked")
    v.unlock(b["id"], "1234")
    moved = client.patch(f"/api/records/{r1.id}", json={"member_id": b["id"]}).json()
    assert moved["member_id"] == b["id"] and moved["file_id"] == f.id  # the document follows
    v.lock_again(b["id"])
    _err(client.patch(f"/api/records/{r1.id}", json={"member_id": a["id"]}), 423, "locked")
    v.unlock(b["id"], "1234")
    assert client.delete(f"/api/records/{r1.id}").status_code == 204
    assert client.get(f"/api/files/{f.id}/info").status_code == 200  # still used by Glucose
    assert client.delete(f"/api/records/{r2.id}").status_code == 204
    _err(client.get(f"/api/files/{f.id}/info"), 404, "not_found")
    assert not any((v.home / "previews").glob("*.png"))


def test_move_and_delete_a_whole_import(client: TestClient, svc) -> None:
    v = svc.vault
    a = client.post("/api/members", json={"name": "Ada"}).json()
    b = client.post("/api/members", json={"name": "Ben"}).json()
    f = v.add_file(b"%PDF labs", original_name="labs.pdf")
    imp = v.create_import(ImportCreate(source="pdf", member_id=a["id"], file_id=f.id))
    v.update_import(imp.id, ImportUpdate(status="done"))
    ids = v.upsert_records([_lab(a["id"], t, 1, "2025-01-01", t, import_id=imp.id, file_id=f.id)
                            for t in ("Glucose", "TSH")]).ids
    r = client.post(f"/api/imports/{imp.id}/move", json={"member_id": b["id"]})
    body = r.json()
    assert r.status_code == 200 and body["import"]["member_id"] == b["id"]
    assert (body["moved"], body["already_had"], body["message"]) == (2, 0, "Moved 2 records to Ben.")
    assert {v.get_record(i).member_id for i in ids} == {b["id"]}
    _err(client.post(f"/api/imports/{imp.id}/move", json={"member_id": "nope"}), 404, "not_found")
    assert client.delete(f"/api/imports/{imp.id}").status_code == 204
    for i in ids:
        _err(client.get(f"/api/records/{i}"), 404, "not_found")
    _err(client.get(f"/api/files/{f.id}/info"), 404, "not_found")
    # keep the records: only the import goes
    imp2 = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    rid = v.upsert_record(_lab(a["id"], "Ferritin", 30, "2025-01-01", "fe", import_id=imp2.id)).record.id
    assert client.delete(f"/api/imports/{imp2.id}?records=false").status_code == 204
    assert client.get(f"/api/records/{rid}").json()["import_id"] is None


# ---------------------------------------------------------------- 8. passcode throttle


def test_too_many_tries_says_how_long_to_wait(client: TestClient, svc) -> None:
    m = client.post("/api/members", json={"name": "Ada"}).json()
    client.put(f"/api/members/{m['id']}/lock", json={"passcode": "2468"})
    for _ in range(5):
        _err(client.post(f"/api/members/{m['id']}/unlock", json={"passcode": "0000"}), 403, "wrong_passcode")
    body = _err(client.post(f"/api/members/{m['id']}/unlock", json={"passcode": "2468"}), 429, "too_many_tries")
    assert 1 <= body["retry_after_seconds"] <= 30


# ---------------------------------------------------------------- importer fields (v6)


def test_created_ids_already_had_and_batch(two) -> None:
    v, a, _ = two
    v.upsert_record(_lab(a.id, "TSH", 2, "2025-01-01", "t"))
    s = v.upsert_records([_lab(a.id, "TSH", 2, "2025-01-01", "t"), _lab(a.id, "Glucose", 90, "2025-01-01", "g")])
    assert s.created == 1 and s.created_ids == [s.ids[1]] and len(s.ids) == 2
    i1 = v.create_import(ImportCreate(source="pdf", batch_id="B1", origin="family.zip"))
    i2 = v.create_import(ImportCreate(source="pdf", batch_id="B1"))
    assert (i1.batch_id, i2.batch_id, i1.already_had) == ("B1", "B1", {})
    row = v.update_import(i1.id, ImportUpdate(counts={"labs": 42}, already_had={"labs": 40}))
    assert row.counts == {"labs": 42} and row.already_had == {"labs": 40}
    assert v.get_import(i1.id).already_had == {"labs": 40}
    assert v.create_import(ImportCreate(source="image")).batch_id is None


def test_v5_vault_gains_import_fields(tmp_path: Path) -> None:
    home = tmp_path / "v"
    home.mkdir(mode=0o700)
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    conn = db.connect(home / "medika.db", key)
    db._apply(conn, db._split_sql(db.schema_sql()), 1)
    for n, mig in ((2, db.MIGRATION_2), (3, db.MIGRATION_3), (4, db.MIGRATION_4), (5, db.MIGRATION_5)):
        db._apply(conn, mig, n)
    now = "2026-12-01T00:00:00Z"
    conn.execute("INSERT INTO imports(id, source, label, status, counts_json, origin, created_at) "
                 "VALUES ('01I1', 'pdf', 'labs.pdf', 'done', '{\"labs\": 3}', 'a.zip', ?)", (now,))
    conn.close()
    v = open_vault(home, test=True)
    assert db.current_version(v._conn()) == db.SCHEMA_VERSION >= 6
    imp = v.get_import("01I1")
    assert (imp.label, imp.counts, imp.origin, imp.already_had, imp.batch_id) == (
        "labs.pdf", {"labs": 3}, "a.zip", {}, None)
    v.close()


def test_imports_api_hides_a_locked_persons_imports(client: TestClient, svc) -> None:
    if svc.imports is None:
        pytest.skip("importers not built")
    v = svc.vault
    a = v.create_member(MemberCreate(name="Ada"))
    b = v.create_member(MemberCreate(name="Ben"))
    mine = v.create_import(ImportCreate(source="pdf", member_id=a.id, label="ada.pdf"))
    theirs = v.create_import(ImportCreate(source="pdf", member_id=b.id, label="ben-secret.pdf"))
    v.set_lock(b.id, "1234")
    listed = client.get("/api/imports").json()
    assert mine.id in {i["id"] for i in listed} and "ben-secret.pdf" not in json.dumps(listed)
    _err(client.get(f"/api/imports/{theirs.id}"), 423, "locked")
    assert client.get(f"/api/imports/{mine.id}").status_code == 200


# ---------------------------------------------------------------- web's three small ones


def test_relock_closes_an_unlocked_profile(client: TestClient, svc) -> None:
    m = client.post("/api/members", json={"name": "Ada"}).json()
    rid = svc.vault.upsert_record(_lab(m["id"], "TSH", 2, "2025-01-01", "t")).record.id
    client.put(f"/api/members/{m['id']}/lock", json={"passcode": "2468"})
    client.post(f"/api/members/{m['id']}/unlock", json={"passcode": "2468"})
    assert client.get(f"/api/records/{rid}").status_code == 200
    r = client.post(f"/api/members/{m['id']}/relock")
    assert r.status_code == 200 and r.json() == {"member_id": m["id"], "locked": True, "unlocked": False}
    _err(client.get(f"/api/records/{rid}"), 423, "locked")
    other = client.post("/api/members", json={"name": "Ben"}).json()
    assert client.post(f"/api/members/{other['id']}/relock").json()["locked"] is False  # no passcode
    _err(client.post("/api/members/nope/relock"), 404, "not_found")


def test_country_somewhere_else(client: TestClient) -> None:
    s = client.put("/api/settings", json={"country": None, "emergency_number": "117"}).json()
    assert s["country"] is None and s["emergency_number"] == "117"
    assert client.get("/api/settings").json()["country"] is None
    assert client.put("/api/settings", json={"country": "GB"}).json()["country"] == "GB"
    assert client.put("/api/settings", json={"country": "other"}).json()["country"] is None
    assert client.put("/api/settings", json={"country": "us"}).json()["country"] == "US"
    _err(client.put("/api/settings", json={"country": "Narnia"}), 400, "bad_request")


def test_manual_vital_keeps_the_persons_own_name_over_http(client: TestClient) -> None:
    m = client.post("/api/members", json={"name": "Ada"}).json()
    r = client.post("/api/records", json={"member_id": m["id"], "kind": "vital", "title": "Blood sugar",
                                          "value_num": 104, "unit": "mg/dL",
                                          "occurred_at": "2025-01-01T08:00:00Z"})
    assert r.status_code == 201 and r.json()["display_name"] == "Blood sugar"
    got = client.get(f"/api/records/{r.json()['id']}").json()
    assert (got["source"], got["title"], got["display_name"]) == ("manual", "Blood sugar", "Blood sugar")
    listed = client.get("/api/records", params={"member_id": m["id"]}).json()["items"][0]
    assert listed["display_name"] == "Blood sugar"
    trend = client.get(f"/api/members/{m['id']}/labs", params={"kind": "vital"}).json()[0]
    assert trend["title"] == "Blood sugar"



# ---------------------------------------------------------------- QA re-test leftovers


def test_moving_a_duplicate_import_says_nothing_moved(client: TestClient, svc) -> None:
    v = svc.vault
    a = client.post("/api/members", json={"name": "Ada"}).json()
    b = client.post("/api/members", json={"name": "Ben"}).json()
    first = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    v.upsert_record(_lab(a["id"], "TSH", 2, "2025-01-01", "t", import_id=first.id))
    v.upsert_record(_lab(a["id"], "Glucose", 90, "2025-01-01", "g", import_id=first.id))
    # the same file again: every row matched (provenance stays with the first import)
    dup = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    v.update_import(dup.id, ImportUpdate(status="done", already_had={"labs": 2}))
    body = client.post(f"/api/imports/{dup.id}/move", json={"member_id": b["id"]}).json()
    assert body["moved"] == 0 and body["already_had"] == 0
    assert body["message"].startswith("Nothing to move.")
    assert body["import"]["member_id"] == a["id"]  # nothing changed, nothing claimed
    assert {r.member_id for r in v.list_records(RecordQuery()).items} == {a["id"]}
    # partly a duplicate: Ben already has TSH, so only Glucose moves
    v.upsert_record(_lab(b["id"], "TSH", 2, "2025-01-01", "t"))
    body = client.post(f"/api/imports/{first.id}/move", json={"member_id": b["id"]}).json()
    assert (body["moved"], body["already_had"]) == (1, 1)
    assert body["message"] == "Moved 1 record to Ben. 1 was already in Ben's records."


def test_a_documents_original_waits_with_its_review(two) -> None:
    v, a, _ = two
    f = v.add_file(b"\x89PNG photo of a report", original_name="photo.png")
    imp = v.create_import(ImportCreate(source="image", member_id=a.id, file_id=f.id))
    doc = v.upsert_record(RecordIn(member_id=a.id, kind="document", title="Lab report photo",
                                   source="image", import_id=imp.id, file_id=f.id, dedupe_key="doc",
                                   search_text="CHOLESTEROL panel photographed")).record
    lab = v.upsert_record(_lab(a.id, "LDL Cholesterol", 162, "2025-01-01", "l",
                               import_id=imp.id, confidence=0.7, held=True)).record
    assert v.search_records("photographed")  # visible while it is still being read
    v.update_import(imp.id, ImportUpdate(status="needs_review", needs="review"))
    # now nothing of it shows outside the review list: not the results, not the document
    assert v.list_records(RecordQuery(member_id=a.id)).items == []
    assert v.search_records("photographed") == [] and v.search_records("cholesterol") == []
    assert v.timeline(a.id) == [] and v.overview(a.id).counts == {}
    assert {r.id for r in v.list_records(RecordQuery(import_id=imp.id)).items} == {doc.id, lab.id}
    # a document row written after the review began waits too
    late = v.upsert_record(RecordIn(member_id=a.id, kind="imaging", title="Scan", source="image",
                                    import_id=imp.id, dedupe_key="scan")).record
    assert late.held is True
    # the review ends: accepted results and the originals come back; rejected ones go
    v.review_import(imp.id, ReviewRequest(accept=[lab.id]))
    assert v.get_import(imp.id).status == "done"
    assert {r.id for r in v.search_records("photographed")} == {doc.id}
    assert {r.id for r in v.list_records(RecordQuery(member_id=a.id)).items} == {doc.id, lab.id, late.id}


def test_document_without_review_is_not_held(two) -> None:
    v, a, _ = two
    imp = v.create_import(ImportCreate(source="fhir", member_id=a.id))
    doc = v.upsert_record(RecordIn(member_id=a.id, kind="document", title="Letter", source="fhir",
                                   import_id=imp.id, dedupe_key="d")).record
    v.update_import(imp.id, ImportUpdate(status="reading", progress=0.5))
    v.update_import(imp.id, ImportUpdate(status="done"))
    assert v.get_record(doc.id).held is False
    assert [r.id for r in v.list_records(RecordQuery(member_id=a.id)).items] == [doc.id]


def test_duplicate_import_moves_the_records_it_matched(client: TestClient, svc) -> None:
    from medika.contracts import PatientHint

    v = svc.vault
    a = client.post("/api/members", json={"name": "Maya"}).json()
    b = client.post("/api/members", json={"name": "Jane Q Doe"}).json()
    first = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    s = v.upsert_records([_lab(a["id"], t, 1, "2025-01-01", t, import_id=first.id) for t in ("TSH", "Glucose")])
    other = v.upsert_record(_lab(a["id"], "Ferritin", 30, "2025-01-01", "fe")).record  # not matched
    dup = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    v.update_import(dup.id, ImportUpdate(
        status="done", matched_ids=s.ids, message="If that is not Maya, choose who it is for.",
        suggested_member_id=a["id"], patient=PatientHint(name="Maya")))
    assert v.get_import(dup.id).matched_ids == s.ids
    body = client.post(f"/api/imports/{dup.id}/move", json={"member_id": b["id"]}).json()
    assert (body["moved"], body["message"]) == (2, "Moved 2 records to Jane Q Doe.")
    imp = body["import"]
    assert (imp["member_id"], imp["message"], imp["suggested_member_id"], imp["patient"]) == (
        b["id"], "Moved to Jane Q Doe.", None, None)
    assert {v.get_record(i).member_id for i in s.ids} == {b["id"]}
    assert v.get_record(other.id).member_id == a["id"]
    # with nothing matched and nothing of its own, it says so and names the person
    empty = v.create_import(ImportCreate(source="pdf", member_id=a["id"]))
    body = client.post(f"/api/imports/{empty.id}/move", json={"member_id": b["id"]}).json()
    assert body["moved"] == 0 and "already in MEDIKA for Maya." in body["message"]


def test_v6_vault_gains_matched_ids(tmp_path: Path) -> None:
    home = tmp_path / "v"
    home.mkdir(mode=0o700)
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    conn = db.connect(home / "medika.db", key)
    db._apply(conn, db._split_sql(db.schema_sql()), 1)
    for n, mig in ((2, db.MIGRATION_2), (3, db.MIGRATION_3), (4, db.MIGRATION_4),
                   (5, db.MIGRATION_5), (6, db.MIGRATION_6)):
        db._apply(conn, mig, n)
    conn.execute("INSERT INTO imports(id, source, status, batch_id, created_at) "
                 "VALUES ('01I1', 'pdf', 'done', 'B', '2026-12-01T00:00:00Z')")
    conn.close()
    v = open_vault(home, test=True)
    assert db.current_version(v._conn()) == db.SCHEMA_VERSION >= 7
    imp = v.get_import("01I1")
    assert (imp.batch_id, imp.matched_ids) == ("B", [])
    v.close()


def test_move_never_drags_a_confirmed_record_along(client: TestClient, svc) -> None:
    from medika.contracts import RecordPatch

    v = svc.vault
    rosa = client.post("/api/members", json={"name": "Rosa"}).json()["id"]
    ben = client.post("/api/members", json={"name": "Ben"}).json()["id"]
    kept = v.upsert_record(_lab(rosa, "TSH", 2, "2025-01-01", "t")).record
    v.update_record(kept.id, RecordPatch(reviewed=True))  # Rosa confirmed it
    loose = v.upsert_record(_lab(rosa, "Glucose", 90, "2025-01-01", "g")).record
    dup = v.create_import(ImportCreate(source="pdf", member_id=rosa))
    v.update_import(dup.id, ImportUpdate(status="done", matched_ids=[kept.id, loose.id]))
    body = client.post(f"/api/imports/{dup.id}/move", json={"member_id": ben}).json()
    assert body["moved"] == 1
    assert v.get_record(kept.id).member_id == rosa and v.get_record(loose.id).member_id == ben


def test_sex_other_replaces_the_old_stored_value(tmp_path):
    """The third choice for sex is "other"; a vault that stored the old word still opens."""
    from medika import db

    conn = db.open_db(tmp_path)
    conn.execute(
        "INSERT INTO members (id, name, relation, sex, color, created_at, updated_at) "
        "VALUES ('m1', 'Sam', 'Me', 'intersex', 'sage', '2026-01-01T00:00:00Z', "
        "'2026-01-01T00:00:00Z')"
    )
    db.set_meta(conn, "schema_version", "7")
    conn.commit()
    assert db.migrate(conn) == db.SCHEMA_VERSION
    assert conn.execute("SELECT sex FROM members WHERE id = 'm1'").fetchone()[0] == "other"
