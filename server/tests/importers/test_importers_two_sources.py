"""QA's final pass: an Apple Health export and a portal download for one person listed
"Asthma" beside "Mild intermittent asthma" and two Atorvastatin lines. Over HTTP, in both
orders, with the real Apple Health fixture and a portal-style FHIR file."""

from __future__ import annotations

import json

import pytest
from imp_helpers import GEN
from test_importers_api import _wait

PORTAL = {"resourceType": "Bundle", "type": "collection", "entry": [
    {"resource": {"resourceType": "Condition", "id": "c1", "clinicalStatus": {"coding": [{"code": "active"}]},
                  "code": {"text": "Asthma", "coding": [{"system": "http://snomed.info/sct", "code": "195967001",
                                                         "display": "Asthma"}]},
                  "onsetDateTime": "2009-06-15"}},
    {"resource": {"resourceType": "MedicationStatement", "id": "m1", "status": "active",
                  "medicationCodeableConcept": {"text": "Atorvastatin", "coding": [
                      {"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "83367",
                       "display": "atorvastatin"}]},
                  "dosage": [{"text": "once a day"}]}},
]}


def _person(client):
    return client.post("/api/members", json={"name": "Daniel Rivera", "birth_date": "1985-04-10",
                                             "sex": "male"}).json()


def _add(client, member, path, mime):
    with open(path, "rb") as f:
        [imp] = client.post("/api/imports", files=[("files[]", (path.name, f, mime))],
                            data={"member_id": member["id"]}).json()
    row = _wait(client, [imp["id"]])[imp["id"]]
    if row["needs"] == "member":
        client.post(f"/api/imports/{row['id']}/review", json={"member_id": member["id"]})
        row = _wait(client, [imp["id"]])[imp["id"]]
    return row


def _of(client, member, kind):
    return client.get("/api/records", params={"member_id": member["id"], "kind": kind, "limit": 200}).json()["items"]


@pytest.mark.parametrize("order", ["apple_first", "portal_first"])
def test_one_condition_and_one_medicine_across_sources(client, tmp_path, order):
    member = _person(client)
    portal = tmp_path / "portal.json"
    portal.write_text(json.dumps(PORTAL))
    steps = [(GEN / "apple_health" / "export.zip", "application/zip"), (portal, "application/json")]
    for path, mime in (steps if order == "apple_first" else steps[::-1]):
        _add(client, member, path, mime)
    conds = [c for c in _of(client, member, "condition") if "asthma" in c["title"].lower()]
    assert [c["title"] for c in conds] == ["Mild intermittent asthma"], [(c["title"], c["source"]) for c in conds]
    meds = [m for m in _of(client, member, "medication") if "atorvastatin" in m["title"].lower()]
    assert len(meds) == 1, [(m["title"], m["summary"], m["source"]) for m in meds]


def test_the_persons_own_record_is_never_changed_and_a_merge_is_offered(client):
    member = _person(client)
    mine = client.post("/api/records", json={"member_id": member["id"], "kind": "condition", "title": "Asthma",
                                             "status": "active", "occurred_at": "2026-11-03"}).json()
    _add(client, member, GEN / "apple_health" / "export.zip", "application/zip")
    conds = {c["title"]: c for c in _of(client, member, "condition") if "asthma" in c["title"].lower()}
    assert conds["Asthma"]["id"] == mine["id"]  # untouched
    other = conds["Mild intermittent asthma"]
    assert other["detail"]["same_as"] == mine["id"]
    assert other["detail"]["same_as_reason"] == "This may be the same as “Asthma” (since 2026-11-03)."


@pytest.mark.parametrize("coded", [True, False])
async def test_kept_through_review_like_written_directly(vault, coded):
    """QA re-check: Apple Health first, then a portal file whose items were kept through
    "Keep all": two asthma lines and no "Same?" hint."""
    from imp_helpers import records, run

    from medika.contracts import ImportCreate, ImportUpdate, MemberCreate, ReviewRequest
    from medika.importers import build_import_queue
    from medika.importers.base import JobContext, commit_drafts
    from medika.importers.common import Draft, fact_key
    from medika.testing import FakeModelManager

    daniel = vault.create_member(MemberCreate(name="Daniel Rivera", birth_date="1985-04-10", sex="male"))
    q = build_import_queue(vault, FakeModelManager(available=False), [])
    await q.start()
    try:
        await run(q, GEN / "apple_health" / "export.zip", daniel.id)
        apple = [r for r in records(vault, daniel.id, kinds=["condition"]) if "asthma" in r.title.lower()]
        assert [r.title for r in apple] == ["Mild intermittent asthma"]
        # the portal file's items, held for review (as when its import waits for a check)
        imp = vault.create_import(ImportCreate(member_id=daniel.id, source="fhir", label="portal.json"))
        ctx = JobContext(import_id=imp.id, path=__import__("pathlib").Path("portal.json"), member_id=daniel.id,
                         source="fhir", vault=vault)
        asthma = Draft(kind="condition", title="Asthma", status="active",
                       occurred_at="2009-06-15" if coded else "2026-11-03",
                       code_system="SNOMED" if coded else None, code="195967001" if coded else None,
                       held=True, key=fact_key("condition", "195967001" if coded else None, "Asthma", "x"))
        ids = commit_drafts(ctx, [asthma])
        vault.update_import(imp.id, ImportUpdate(status="needs_review", needs="review", message="Waiting."))
        await q.review(imp.id, ReviewRequest(accept=ids))  # "Keep all"
    finally:
        await q.aclose()
    lines = [r for r in records(vault, daniel.id, kinds=["condition"]) if "asthma" in r.title.lower()]
    if coded:  # the same code: one line, as when written directly
        assert [r.title for r in lines] == ["Mild intermittent asthma"]
    else:  # not safe to merge: the kept one says it may be the same
        kept = next(r for r in lines if r.title == "Asthma")
        assert kept.detail["same_as"] == apple[0].id
