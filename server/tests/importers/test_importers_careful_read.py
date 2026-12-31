"""QA pass 4: a picture is not reviewable until the careful read lands, when a model is
installed; the first glance is always flagged; every way the careful read can fail ends in
a reviewable row; a review page opened before the read landed cannot be submitted."""

from __future__ import annotations

import asyncio

import pytest
from imp_helpers import GEN, needs_vision, records

from medika.contracts import ReviewRequest
from medika.errors import Conflict, ModelUnavailable
from medika.importers import build_import_queue
from medika.testing import FakeModelClient, FakeModelManager

READ = {"document_type": "lab_report", "title": "Lab results", "summary": "Blood test.", "date": "",
        "results": [{"name": "Glucose", "value": "92", "unit": "mg/dL", "reference_range": "65-99", "date": "",
                     "evidence": "GLUCOSE 92 65-99 mg/dL"}],
        "medicines": [], "conditions": [], "vaccinations": [], "allergies": [], "procedures": [],
        "symptoms_or_reasons": []}


async def _queue(vault, manager):
    q = build_import_queue(vault, manager, [])
    await q.start()
    return q


async def _until(cond, timeout=30.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition never came true")


@needs_vision
async def test_a_picture_waits_for_the_careful_read(vault, jane):
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ, delay=1.5)))
    try:
        [row] = await q.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
        await q.drain()
        row = vault.get_import(row.id)
        assert row.status == "reading" and row.needs is None
        assert row.message.startswith("Reading the picture carefully")
        first = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
        assert first and all("simple text reader" in r.detail["review_reason"] for r in first)
        with pytest.raises(Conflict):  # nothing from the first glance can be ticked yet
            await q.review(row.id, ReviewRequest(accept=[first[0].id], checked=[first[0].id]))
        await _until(lambda: vault.get_import(row.id).status == "needs_review")
        doc = next(r for r in records(vault, jane.id, import_id=row.id) if r.kind == "document")
        assert doc.detail["reading"] == "done"
    finally:
        await q.aclose()


@needs_vision
async def test_no_model_installed_offers_the_first_glance_flagged(queue, vault, jane):
    [row] = await queue.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status == "needs_review" and row.needs == "review"
    items = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
    assert items and all(r.kind in ("lab", "allergy") for r in items)  # never medicines or conditions
    assert all(r.detail["review_reason"] == "Read by the simple text reader only. Check every line." for r in items)


@needs_vision
async def test_when_the_model_cannot_load_the_first_glance_is_offered(vault, jane):
    class Failing(FakeModelManager):
        async def ensure_loaded(self, role):
            raise ModelUnavailable("not now")

    q = await _queue(vault, Failing(clerk=FakeModelClient(role="clerk", json_response=READ)))
    try:
        [row] = await q.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
        row = vault.get_import(row.id)
        assert row.status == "needs_review" and "could not read the picture carefully" in row.message
    finally:
        await q.aclose()


@needs_vision
async def test_stopping_the_careful_read_offers_the_first_glance(vault, jane):
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ, delay=5)))
    try:
        [row] = await q.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
        await q.drain()
        assert vault.get_import(row.id).status == "reading"
        row = await q.cancel(row.id)
        assert row.status == "needs_review" and "You stopped the careful read" in row.message
    finally:
        await q.aclose()


@needs_vision
async def test_a_stale_review_page_gets_409_over_http(client, tmp_path):
    from test_importers_api import _wait

    r = client.post("/api/members", json={"name": "Jane Doe", "birth_date": "1984-03-09", "sex": "female"})
    member = r.json()
    with open(GEN / "pdf" / "scanned_lab_report.pdf", "rb") as f:
        [imp] = client.post("/api/imports", files=[("files[]", ("scan.pdf", f, "application/pdf"))],
                            data={"member_id": member["id"]}).json()
    _wait(client, [imp["id"]])
    import time

    for _ in range(200):  # the careful read lands (the test manager reads straight away)
        if client.get(f"/api/imports/{imp['id']}").json()["status"] == "needs_review":
            break
        time.sleep(0.05)
    got = client.get(f"/api/imports/{imp['id']}")
    tag = got.headers["etag"]
    items = client.get("/api/records", params={"import_id": imp["id"], "reviewed": "false"}).json()["items"]
    # something changes what the page shows (here: one item is left out from another tab)
    one = next(i for i in items if i["kind"] != "document")
    assert client.post(f"/api/imports/{imp['id']}/review", json={"reject": [one["id"]]}).status_code == 200
    stale = client.post(f"/api/imports/{imp['id']}/review", headers={"If-Match": tag},
                        json={"accept": [i["id"] for i in items if i["kind"] != "document"]})
    assert stale.status_code == 409
    assert stale.json()["import"]["id"] == imp["id"] and stale.headers["etag"] != tag
    # an id that is no longer waiting is a 409 too, with nothing applied
    gone = client.post(f"/api/imports/{imp['id']}/review", json={"accept": [one["id"]]})
    assert gone.status_code == 409


def test_word_results_units_and_names():
    from medika.importers import labtext
    from medika.importers.clerk import _known_unit, text_flag

    assert text_flag("Positive", "Negative") == "abnormal" and text_flag("Small", "Negative") == "abnormal"
    assert text_flag("Negative", "Negative") == "normal" and text_flag("Yellow", None) is None
    assert _known_unit("Triglycerides", "mg/dI") == ("mg/dl", True)
    assert _known_unit("Triglycerides", "mg/dL") == ("mg/dL", True)
    assert _known_unit("Triglycerides", "mmol/L")[1] is True
    assert _known_unit("Triglycerides", "furlongs")[1] is False
    assert labtext.parse_header("Brookhaven\nOSEI, HARRIET DOB 04/02/1958 Renal panel").patient == "OSEI, HARRIET"


URINE = {"document_type": "lab_report", "title": "Urinalysis", "summary": "Urine test result for Harriet Osei.",
         "date": "",
         "patient_name": "Harriet Osei", "patient_evidence": "Copy for Harriet Osei",
         "results": [{"name": "Protein", "value": "Negative", "unit": "", "reference_range": "Negative", "date": "",
                      "evidence": "Protein Negative Negative", "specimen": "urine"},
                     {"name": "Nitrite", "value": "Positive", "unit": "", "reference_range": "Negative", "date": "",
                      "evidence": "Nitrite Positive Negative", "specimen": "urine"},
                     {"name": "Specific gravity", "value": "1.025", "unit": "", "reference_range": "1.005-1.030",
                      "date": "", "evidence": "Specific gravity 1.025 1.005-1.030", "specimen": "urine"},
                     {"name": "Triglycerides", "value": "175", "unit": "mg/dI", "reference_range": "<150", "date": "",
                      "evidence": "Triglycerides 175 mg/dI <150", "specimen": "blood"}],
         "medicines": [], "conditions": [], "vaccinations": [], "allergies": [], "procedures": [],
         "symptoms_or_reasons": []}


async def test_urinalysis_by_specimen(vault, tmp_path, monkeypatch):
    from medika.contracts import MemberCreate
    from medika.importers import labtext

    jane = vault.create_member(MemberCreate(name="Imani Okeke", birth_date="1990-12-01", sex="female"))
    monkeypatch.setattr(labtext, "parse_rows", lambda text: [])
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=URINE)))
    try:
        p = tmp_path / "ua.txt"
        p.write_text("Blue Button\nURINALYSIS\nImani Okeke | DOB 12/01/1990\nProtein Negative Negative\n"
                     "Nitrite Positive Negative\nSpecific gravity 1.025 1.005-1.030\nTriglycerides 175 mg/dI <150\n"
                     "Copy for Harriet Osei\n")
        [row] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
        row = vault.get_import(row.id)
    finally:
        await q.aclose()
    labs = {r.title: r for r in records(vault, jane.id, kinds=["lab"])}
    assert "Urine protein" in labs and labs["Urine protein"].code is None  # never serum total protein
    nitrite = next(r for t, r in labs.items() if "itrite" in t)
    assert nitrite.flag == "abnormal" and nitrite.value_text == "Positive"
    sg = next(r for t, r in labs.items() if "gravity" in t.lower())
    assert sg.value_num == 1.025 and sg.detail["decimals"] == 3
    assert labs["Triglycerides"].unit.lower() == "mg/dl"
    assert "This page names Harriet Osei" in row.message
    assert not any("name" in (r.detail or {}).get("review_reason", "") for r in labs.values())
    doc = next(r for r in records(vault, jane.id) if r.kind == "document")
    assert "Harriet" not in doc.summary and "Imani" in doc.summary  # one caution for the import, not per line


@needs_vision
async def test_a_burst_of_pictures_loads_the_model_once(vault, jane):
    class Counting(FakeModelManager):
        loads = unloads = 0

        async def ensure_loaded(self, role):
            Counting.loads += 1
            return await super().ensure_loaded(role)

        async def unload(self, role):
            Counting.unloads += 1
            return await super().unload(role)

    q = await _queue(vault, Counting(clerk=FakeModelClient(role="clerk", json_response=READ, delay=0.5)))
    try:
        rows = []
        for name in ("scanned_lab_report.pdf", "scanned_lab_report.pdf", "scanned_lab_report.pdf"):
            import shutil
            import tempfile
            from pathlib import Path

            p = Path(tempfile.mkdtemp()) / name
            shutil.copy(GEN / "pdf" / name, p)
            rows += await q.submit_path(p, member_id=jane.id)
            await asyncio.sleep(0.8)  # dropped one after another, as a person does
        await _until(lambda: all(vault.get_import(r.id).status not in ("queued", "reading") for r in rows), 60)
    finally:
        await q.aclose()
    assert Counting.loads <= 2, (Counting.loads, Counting.unloads)


@needs_vision
async def test_a_later_careful_read_never_undoes_what_was_kept(vault, jane):
    mm = FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ), available=False)
    q = await _queue(vault, mm)
    try:
        [row] = await q.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
        await q.drain()
        assert vault.get_import(row.id).status == "needs_review"  # no model: the first glance is offered
        first = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
        keep = first[:2]
        await q.review(row.id, ReviewRequest(accept=[r.id for r in keep], checked=[r.id for r in keep]))
        mm.available = True  # the model arrives later
        await q.run_model_batch()
        row = vault.get_import(row.id)
    finally:
        await q.aclose()
    now = {r.id: r for r in records(vault, jane.id, import_id=row.id)}
    assert all(k.id in now and not now[k.id].held and now[k.id].value_num == k.value_num for k in keep)
    assert "you already kept are unchanged" in row.message


def _letter(status, dose, how, evidence):
    return {"document_type": "discharge_summary", "title": "Discharge", "summary": "", "date": "2026-11-20",
            "results": [], "vaccinations": [], "allergies": [], "procedures": [], "symptoms_or_reasons": [],
            "conditions": [],
            "medicines": [{"name": "Metformin", "strength": dose, "how_often": how, "status": status,
                           "as_needed": False, "evidence": evidence}]}


async def test_an_unchecked_read_never_changes_what_the_person_has(vault, tmp_path, monkeypatch):
    from medika.contracts import MemberCreate
    from medika.importers import labtext

    monkeypatch.setattr(labtext, "parse_lists", lambda text: ([], [], []))
    rosa = vault.create_member(MemberCreate(name="Rosa Diaz", birth_date="1950-01-01"))
    text = "Blue Button\nDischarge summary 11/20/2026\nMetformin 500 mg twice daily - hold until kidney test\n"
    first = _letter("on_hold", "500 mg", "twice daily", "Metformin 500 mg twice daily - hold until kidney test")
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=first)))
    try:
        p = tmp_path / "a.txt"
        p.write_text(text)
        [a] = await q.submit_path(p, member_id=rosa.id)
        await q.drain()
        await q.run_model_batch()
        held = [r for r in records(vault, rosa.id, import_id=a.id) if r.kind == "medication"]
        if vault.get_import(a.id).status == "needs_review":
            await q.review(a.id, ReviewRequest(accept=[r.id for r in held], checked=[r.id for r in held]))
    finally:
        await q.aclose()
    [mine] = [r for r in records(vault, rosa.id) if r.kind == "medication"]
    assert mine.status == "stopped" and mine.detail["on_hold"] is True and not mine.held

    # a later page, read but not checked, says something else about the same medicine
    later = _letter("taking", "1000 mg", "twice daily", "Metformin 1000 mg twice daily (not on this page)")
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=later)))
    try:
        p = tmp_path / "b.txt"
        p.write_text(text + "Copy 2\n")
        [b] = await q.submit_path(p, member_id=rosa.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    again = vault.get_record(mine.id)
    assert again.status == "stopped" and again.detail.get("dose") == "500 mg"  # untouched
    [prop] = [r for r in records(vault, rosa.id, import_id=b.id) if r.kind == "medication"]
    assert not vault.get_import(b.id).counts.get("medications")  # a proposal is not "added"
    assert prop.held and prop.detail["updates"] == mine.id
    assert prop.detail["review_reason"].startswith(
        "MEDIKA already has Metformin as on hold, 500 mg, twice daily. This page says being taken, 1000 mg, "
        "twice daily. Update it?")


def _scanned_letter(tmp_path, name="scan.pdf"):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(["Riverside General - Discharge Instructions", "Your medicines at home",
                              "Amlodipine 5 mg daily - keep taking", "Metformin 500 mg twice daily - hold",
                              "Follow-up with your clinic in one week."]):
        d.text((90, 120 + i * 80), line, fill="black", font=font)
    p = tmp_path / name
    img.save(p, "PDF", resolution=150)
    return p


@needs_vision
async def test_a_scanned_pdf_with_no_first_glance_also_waits_and_the_queue_words_refresh(vault, jane, tmp_path):
    """QA pass 5: a scanned discharge sheet showed a finished-looking "Added 1 document" row
    for 27 s; and "1 ahead of it" stayed after the one ahead had finished."""
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ, delay=1.0)))
    try:
        rows = []
        for n in ("a.pdf", "b.pdf"):
            rows += await q.submit_path(_scanned_letter(tmp_path, n), member_id=jane.id)
        await q.drain()
        first, second = (vault.get_import(r.id) for r in rows)
        assert first.status == "reading" and second.status == "reading"
        assert "Added" not in first.message and first.message.startswith("Reading the picture carefully")
        assert "1 ahead of it" in second.message
        await _until(lambda: vault.get_import(rows[0].id).status != "reading")
        await _until(lambda: vault.get_import(rows[1].id).status != "reading"
                     or vault.get_import(rows[1].id).message == "Reading the picture carefully… about half a minute.")
    finally:
        await q.aclose()


@needs_vision
async def test_a_stranded_read_is_picked_up_again(vault, jane, tmp_path):
    """QA pass 5: a careful read that failed under an older build left a green-tick row with
    nothing in it; after a restart nothing retried it, and adding the file again said
    "already in MEDIKA"."""
    from medika.contracts import ImportUpdate

    q = await _queue(vault, FakeModelManager(available=False))
    try:
        [row] = await q.submit_path(_scanned_letter(tmp_path), member_id=jane.id)
        await q.drain()
    finally:
        await q.aclose()
    # what an older build left behind: done, nothing read, no longer waiting for a read
    vault.update_import(row.id, ImportUpdate(status="done", needs=None, message="Added 1 document."))
    vault.set_meta(__import__("medika.importers.queue", fromlist=["PENDING_KEY"]).PENDING_KEY, "[]")
    q = await _queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ, delay=0.5)))
    try:
        assert vault.get_import(row.id).status == "reading"  # back in the reading queue at start
        await _until(lambda: vault.get_import(row.id).status not in ("reading", "queued"))
    finally:
        await q.aclose()
    doc = next(r for r in records(vault, jane.id, import_id=row.id) if r.kind == "document")
    assert doc.detail["reading"] == "done"


@needs_vision
async def test_adding_the_same_unread_file_again_reads_it(vault, jane, tmp_path):
    from medika.contracts import ImportUpdate

    q = await _queue(vault, FakeModelManager(available=False))
    try:
        p = _scanned_letter(tmp_path)
        [row] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
        vault.update_import(row.id, ImportUpdate(status="failed", message="MEDIKA could not read the picture."))
        [again] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
    finally:
        await q.aclose()
    assert again.id == row.id  # the earlier import, read again; not a new "already in MEDIKA" row
    assert "already in MEDIKA" not in (vault.get_import(row.id).message or "")
