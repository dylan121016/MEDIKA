"""QA pass 3 over HTTP: whatever the review outcome, the original is kept, visible and
opens, the import is done, and the message tells the whole story."""

from __future__ import annotations

import time

import pytest
from imp_helpers import GEN
from test_importers_api import _wait, member  # noqa: F401

from medika.testing import FakeModelClient, FakeModelManager

ANS = {"document_type": "lab_report", "title": "Lab results", "summary": "Blood test.", "date": "",
       "results": [], "medicines": [], "conditions": [], "vaccinations": [], "allergies": [], "procedures": []}


@pytest.fixture
def fake_models():
    return FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=ANS))


def _upload(client, member, path, mime):
    with open(path, "rb") as f:
        r = client.post("/api/imports", files=[("files[]", (path.name, f, mime))], data={"member_id": member["id"]})
    [imp] = r.json()
    return _wait(client, [imp["id"]])[imp["id"]]


def _waiting(client, imp_id):
    return client.get("/api/records", params={"import_id": imp_id, "reviewed": "false", "limit": 200}).json()["items"]


def _mine(client, member):
    return client.get("/api/records", params={"member_id": member["id"], "limit": 500}).json()["items"]


def _original_opens(client, recs):
    [orig] = [r for r in recs if r["kind"] in ("document", "imaging")]
    assert not orig["held"]
    assert client.get(f"/api/files/{orig['file_id']}").status_code == 200
    return orig


def test_leave_everything_out_keeps_the_document(client, member):
    row = _upload(client, member, GEN / "pdf" / "scanned_lab_report.pdf", "application/pdf")
    items = _waiting(client, row["id"])
    read = [i for i in items if i["kind"] != "document"]
    assert row["status"] == "needs_review" and len(read) == 17
    r = client.post(f"/api/imports/{row['id']}/review",
                    json={"accept": [], "reject": [i["id"] for i in items], "member_id": member["id"]})
    assert r.status_code == 200
    out = client.get(f"/api/imports/{row['id']}").json()
    assert out["status"] == "done" and out["message"] == "You left out all 17 items MEDIKA read. The document is kept."
    recs = _mine(client, member)
    assert [r["kind"] for r in recs] == ["document"]
    orig = _original_opens(client, recs)
    assert "Nothing read from it was added" in (orig["summary"] or "")


def test_keep_just_the_picture(client, member):
    row = _upload(client, member, GEN / "images" / "phone_photo_lab_report.jpg", "image/jpeg")
    items = _waiting(client, row["id"])
    assert row["status"] == "needs_review" and any(i["kind"] == "document" for i in items)
    r = client.post(f"/api/imports/{row['id']}/review", json={
        "accept": [], "reject": [i["id"] for i in items], "member_id": member["id"], "treat_as": "document"})
    assert r.status_code == 200
    time.sleep(0.5)  # nothing should be read again
    out = _wait(client, [row["id"]])[row["id"]]
    assert out["status"] == "done" and out["message"].startswith("Kept the picture itself.")
    assert "Please check" not in out["message"]
    recs = _mine(client, member)
    assert [r["kind"] for r in recs] == ["document"]
    _original_opens(client, recs)


def test_review_in_two_steps_is_described_whole(client, member):
    row = _upload(client, member, GEN / "pdf" / "scanned_lab_report.pdf", "application/pdf")
    read = [i for i in _waiting(client, row["id"]) if i["kind"] != "document"]
    first, rest = read[:15], read[15:]
    client.post(f"/api/imports/{row['id']}/review", json={"accept": [i["id"] for i in first], "reject": [rest[0]["id"]],
                                                          "checked": [i["id"] for i in first]})
    mid = client.get(f"/api/imports/{row['id']}").json()
    assert mid["status"] == "needs_review"
    client.post(f"/api/imports/{row['id']}/review", json={"accept": [], "reject": [rest[1]["id"]]})
    out = client.get(f"/api/imports/{row['id']}").json()
    assert out["status"] == "done"
    assert out["message"] == "You kept 15 lab results and left out 2."
    assert out["counts"]["labs"] == 15
    orig = _original_opens(client, _mine(client, member))
    assert orig["summary"].startswith("15 results")


def test_a_photo_of_a_report_already_in_medika(client, member):
    _upload(client, member, GEN / "pdf" / "quest_like_lab_report.pdf", "application/pdf")
    row = _upload(client, member, GEN / "images" / "phone_photo_lab_report.jpg", "image/jpeg")
    assert "already in MEDIKA from the report you added on" in row["message"]


async def test_keep_all_on_a_portal_download_is_not_refused(vault, jane):
    """QA pass 5: a MyChart zip waiting for review (its tagger items held) lists every record
    the import brought in, visible but unreviewed; "Keep all" sent them all and got 409."""
    from imp_helpers import run

    from medika.contracts import ImportUpdate, ReviewRequest
    from medika.importers import build_import_queue

    q = build_import_queue(vault, FakeModelManager(available=False), [])
    await q.start()
    try:
        [row] = await run(q, GEN / "ccda" / "mychart_style_xdm.zip", jane.id)
        vault.update_import(row.id, ImportUpdate(status="needs_review", needs="review"))  # as with held tagger items
        listed = [r.id for r in vault.list_records(__import__("medika.contracts", fromlist=["RecordQuery"]).RecordQuery(
            import_id=row.id, limit=500)).items]
        out = await q.review(row.id, ReviewRequest(accept=listed))
    finally:
        await q.aclose()
    assert out.status == "done"


def test_the_same_condition_and_medicine_from_two_sources_is_one_record(vault, jane):
    from medika.contracts import RecordIn
    from medika.importers.base import JobContext, commit_drafts
    from medika.importers.common import Draft

    vault.upsert_record(RecordIn(member_id=jane.id, kind="condition", title="Asthma", status="active",
                                 occurred_at="2019-03-01", source="apple_health", dedupe_key="c1"))
    vault.upsert_record(RecordIn(member_id=jane.id, kind="medication", title="Albuterol", status="active",
                                 source="apple_health", dedupe_key="m1"))
    vault.upsert_record(RecordIn(member_id=jane.id, kind="condition", title="Diabetes", status="active",
                                 occurred_at="2010-01-01", source="apple_health", dedupe_key="c2"))
    from medika.contracts import ImportCreate

    imp = vault.create_import(ImportCreate(member_id=jane.id, source="ccda", label="mychart.zip"))
    ctx = JobContext(import_id=imp.id, path=__import__("pathlib").Path("x"), member_id=jane.id, source="ccda",
                     vault=vault)
    commit_drafts(ctx, [
        Draft(kind="condition", title="Mild intermittent asthma", status="active", occurred_at="2019-03-01", key="k1"),
        Draft(kind="medication", title="Albuterol", status="active", summary="2 puffs as needed",
              detail={"dose": "90 mcg", "frequency": "as needed"}, key="k2"),
        Draft(kind="condition", title="Gestational diabetes", status="active", occurred_at="2021-06-01", key="k3"),
    ])
    from imp_helpers import records

    titles = sorted(r.title for r in records(vault, jane.id, kinds=["condition"]))
    assert titles == ["Diabetes", "Gestational diabetes", "Mild intermittent asthma"]  # never merged differing onsets
    [alb] = records(vault, jane.id, kinds=["medication"])
    assert alb.detail["dose"] == "90 mcg"


def test_member_confirmed_is_set_when_the_person_says_whose_and_kept(client):
    """Brain reads it: "The page names Jane Doe; you said it is Elena's"."""
    elena = client.post("/api/members", json={"name": "Elena Rivera", "birth_date": "1988-05-02",
                                               "sex": "female"}).json()
    row = _upload(client, elena, GEN / "pdf" / "quest_like_lab_report.pdf", "application/pdf")
    assert row["needs"] == "member" and row["member_confirmed"] is False  # names Jane Doe, not Elena
    r = client.post(f"/api/imports/{row['id']}/review", json={"member_id": elena["id"]})
    assert r.status_code == 200
    done = _wait(client, [row["id"]])[row["id"]]
    for _ in range(50):  # the read (and any careful read) finishes and keeps it
        done = client.get(f"/api/imports/{row['id']}").json()
        if done["status"] not in ("queued", "reading"):
            break
        time.sleep(0.1)
    assert done["member_confirmed"] is True and done["patient"]["name"] == "Jane Doe"
    assert done["status"] in ("done", "needs_review")


def test_member_confirmed_is_false_by_default(client, member):
    row = _upload(client, member, GEN / "pdf" / "quest_like_lab_report.pdf", "application/pdf")
    assert row["member_confirmed"] is False
