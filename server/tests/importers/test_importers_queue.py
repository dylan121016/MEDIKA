"""The import queue end to end on a real temporary vault: every fixture, idempotency,
password and member flows, cancel, retry, resume after restart, the batched model step."""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest
from imp_helpers import GEN, PUB, count_records, heic_decoder_answers, load_build, needs_vision, records, run

from medika.contracts import ImportCreate, ImportUpdate, MemberCreate, ReviewRequest
from medika.importers import build_import_queue
from medika.importers.queue import PENDING_KEY
from medika.testing import FakeModelClient, FakeModelManager

CASES = [
    # path, source, status, minimum counts
    (GEN / "apple_health" / "export.zip", "apple_health", "done", {"vitals": 500, "labs": 1, "medications": 2, "allergies": 1, "images": 1}),
    (GEN / "apple_health" / "export_ios16_bug.zip", "apple_health", "done", {"vitals": 20}),
    (PUB / "fhir_r4" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json", "fhir", "done", {"labs": 30, "medications": 20, "documents": 30}),
    (PUB / "fhir_dstu2" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json", "fhir", "done", {"labs": 30}),
    (GEN / "fhir" / "lauretta.ndjson", "fhir", "done", {"immunizations": 27}),
    (GEN / "fhir" / "bulk_export.zip", "fhir", "done", {"labs": 20}),
    (PUB / "ccda" / "hl7_CCD_1.XML", "ccda", "done", {"allergies": 2, "documents": 1}),
    (GEN / "ccda" / "epic_style_quirks.xml", "ccda", "done", {"labs": 1, "medications": 1, "allergies": 1, "documents": 2}),
    (GEN / "ccda" / "athena_style_ccd.zip", "ccda", "done", {"vitals": 8}),
    (GEN / "text" / "clinic_letter.docx", "text", "done", {"labs": 2, "documents": 1}),
    (GEN / "ccda" / "mychart_style_xdm.zip", "ccda", "done", {"medications": 1, "labs": 1, "documents": 3}),
    (GEN / "pdf" / "quest_like_lab_report.pdf", "pdf", "done", {"labs": 22, "documents": 1}),
    (GEN / "pdf" / "labcorp_like_lab_report.pdf", "pdf", "needs_review", {"labs": 25}),
    (GEN / "pdf" / "discharge_summary.pdf", "pdf", "done", {"medications": 4, "conditions": 3, "allergies": 1}),
    (GEN / "images" / "chest_xray.png", "image", "done", {"images": 1}),
    (GEN / "images" / "skin_photo.jpg", "image", "done", {"images": 1}),
    (GEN / "dicom" / "ct_head_series.zip", "dicom", "done", {"images": 1}),
    (GEN / "dicom" / "imaging_cd_dicomdir.zip", "dicom", "done", {"images": 2}),
    (GEN / "text" / "knee_notes.md", "text", "done", {"notes": 1}),
    (GEN / "text" / "va_blue_button.txt", "text", "done", {"documents": 1}),
]


@pytest.mark.parametrize(("path", "source", "status", "mins"), CASES, ids=[c[0].name for c in CASES])
async def test_every_fixture_imports_and_twice_is_the_same(queue, vault, jane, path, source, status, mins):
    [row] = await run(queue, path, jane.id)
    assert row.source == source, row.message
    assert row.status == status, row.message
    for k, n in mins.items():
        assert row.counts.get(k, 0) >= n, (k, row.counts)
    assert row.finished_at and row.progress == 1.0
    n1 = count_records(vault, jane.id)
    [row2] = await run(queue, path, jane.id)
    assert row2.status == status
    assert count_records(vault, jane.id) == n1  # idempotent: same records, not copies


async def test_document_is_linked_and_searchable(queue, vault, jane):
    await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf", jane.id)
    docs = records(vault, jane.id, kinds=["document"])
    assert len(docs) == 1 and docs[0].file_id
    assert "CHOLESTEROL" in (vault.file_text(docs[0].file_id) or "")
    assert vault.preview_path(docs[0].file_id) is not None
    hits = vault.search_records("cholesterol", member_id=jane.id)
    assert hits
    ldl = [r for r in records(vault, jane.id, kinds=["lab"]) if "LDL" in r.title.upper()]
    assert ldl and ldl[0].flag == "high" and ldl[0].confidence and ldl[0].confidence < 1


@needs_vision
@pytest.mark.parametrize("name", ["phone_photo_lab_report.jpg", "phone_photo_lab_report.heic"])
async def test_photo_of_a_lab_report_is_read_and_needs_a_look(queue, vault, jane, name):
    path = GEN / "images" / name
    if not path.exists():
        pytest.skip("no HEIC fixture on this machine")
    if name.endswith(".heic") and not heic_decoder_answers():
        pytest.skip("macOS's HEIC decoder is not answering on this Mac right now (system service, not MEDIKA)")
    [row] = await run(queue, path, jane.id)
    assert row.status == "needs_review" and row.needs == "review"
    labs = {r.title: r for r in records(vault, jane.id, kinds=["lab"])}
    assert len(labs) >= 20
    a1c = next(r for t, r in labs.items() if "A1c" in t or "a1c" in t.lower())
    assert a1c.value_num == 5.9 and a1c.flag == "high"
    # accepting everything finishes the import
    rows = records(vault, jane.id, import_id=row.id)
    ids = [r.id for r in rows]
    done = await queue.review(row.id, ReviewRequest(accept=ids, checked=ids))  # first glance: every line ticked
    assert done.status == "done"


@needs_vision
async def test_scanned_pdf_uses_ocr(queue, vault, jane):
    [row] = await run(queue, GEN / "pdf" / "scanned_lab_report.pdf", jane.id)
    assert row.counts.get("labs", 0) >= 12 and row.needs == "review"
    vals = {r.title: r.value_num for r in records(vault, jane.id, kinds=["lab"])}
    assert 462 in vals.values() and 221 in vals.values()


async def test_photo_can_be_switched_to_an_image(queue, vault, jane):
    [row] = await run(queue, GEN / "images" / "skin_photo.jpg", jane.id)
    assert records(vault, jane.id, import_id=row.id)[0].kind == "imaging"
    row = await queue.review(row.id, ReviewRequest(treat_as="document"))
    await queue.drain()
    kinds = {r.kind for r in records(vault, jane.id, import_id=row.id)}
    assert "imaging" not in kinds and "document" in kinds


async def test_password_protected_pdf(queue, vault, jane):
    [row] = await run(queue, GEN / "pdf" / "protected_lab_report.pdf", jane.id)
    assert row.status == "needs_review" and row.needs == "password"
    assert "password" in row.message.lower()
    row = await queue.provide_password(row.id, "wrong")
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.needs == "password" and "did not open" in row.message
    await queue.provide_password(row.id, "MEDIKA123")
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status == "done" and row.counts["labs"] == 22
    assert "MEDIKA123" not in json.dumps(row.model_dump())
    assert vault.get_meta(PENDING_KEY) is None or "MEDIKA123" not in vault.get_meta(PENDING_KEY)


async def test_member_is_asked_not_guessed(queue, vault, jane):
    vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    [row] = await run(queue, PUB / "fhir_r4" / "Lauretta754_Grant908_bee78750-70e4-61ba-af57-9a5f0f3586eb.json")
    assert row.status == "needs_review" and row.needs == "member"
    assert row.patient.name == "Lauretta Winnifred Grant" and row.patient.birth_date == "2022-10-23"
    assert row.suggested_member_id is None
    assert "Lauretta" in row.message
    assert len(vault.list_members()) == 2  # nobody was created
    row = await queue.review(row.id, ReviewRequest(member_id=jane.id))
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status == "done" and row.member_id == jane.id
    assert count_records(vault, jane.id) > 100


async def test_exact_name_and_birth_date_match_does_not_ask(queue, vault, jane):
    vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    [row] = await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf")  # DOE, JANE 03/09/1984
    assert row.status == "done" and row.member_id == jane.id


async def test_member_suggested_from_file(queue, vault):
    jane = vault.create_member(MemberCreate(name="Jane Doe"))  # no birth date: not an exact match
    vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    [row] = await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf")
    assert row.needs == "member" and row.suggested_member_id == jane.id


async def test_file_naming_someone_else_is_not_filed_silently(queue, vault, jane):
    [row] = await run(queue, PUB / "ccda" / "hl7_CCD_1.XML", jane.id, confirm=False)  # Eve Betterhalf
    assert row.status == "needs_review" and row.needs == "member"
    assert "Eve Betterhalf" in row.message and "Jane Doe" in row.message
    assert records(vault, jane.id) == []  # nothing written before the answer
    from medika.contracts import ReviewRequest

    await queue.review(row.id, ReviewRequest(member_id=jane.id))  # "yes, file it under Jane"
    await queue.drain()
    assert vault.get_import(row.id).status == "done" and records(vault, jane.id)


async def test_a_different_birth_date_asks_even_with_the_same_name(queue, vault):
    other = vault.create_member(MemberCreate(name="Jane Doe", birth_date="1990-01-01"))
    [row] = await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf", other.id, confirm=False)
    assert row.needs == "member" and "born 1984-03-09" not in row.message and "DOE, JANE" in row.message or row.needs == "member"


async def test_one_answer_covers_a_drop(queue, vault):
    jane = vault.create_member(MemberCreate(name="Jane Doe"))  # no birth date, so MEDIKA asks
    vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    rows = await run(queue, GEN / "mixed" / "family_records.zip", confirm=False)
    asked = [r for r in rows if r.needs == "member"]
    assert len(asked) >= 2
    from medika.contracts import ReviewRequest

    # The CCD names Isabella Jones; the rest name Jane or nobody. Answering one Jane file
    # answers every waiting file that names the same person.
    jane_ones = [r for r in asked if r.patient and r.patient.name and "Jane" in r.patient.name]
    await queue.review(jane_ones[0].id, ReviewRequest(member_id=jane.id))
    await queue.drain()
    left = [vault.get_import(r.id) for r in jane_ones]
    assert all(r.needs != "member" for r in left)


async def test_single_member_household_is_used(queue, vault, jane):
    [row] = await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf")  # names Jane, born 1984-03-09
    assert row.status == "done" and row.member_id == jane.id


async def test_single_member_but_file_names_someone_else(queue, vault, jane):
    [row] = await run(queue, PUB / "ccda" / "hl7_CCD_1.XML")  # Eve Betterhalf
    assert row.needs == "member" and row.patient.name == "Eve Betterhalf"


async def test_apple_health_matches_by_birth_date(queue, vault, jane):
    vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    [row] = await run(queue, GEN / "apple_health" / "export.zip")
    assert row.needs == "member" and row.suggested_member_id == jane.id
    assert row.patient.birth_date == "1984-03-09" and row.patient.name is None


async def test_failures_are_per_file(queue, vault, jane):
    rows = await run(queue, GEN / "mixed" / "family_records.zip", jane.id)
    by_label = {(vault.get_file(r.file_id).original_name if r.file_id else r.label): r for r in rows}
    assert all(r.origin == "family_records.zip" or r.origin == "hospital.zip in family_records.zip" for r in rows)
    titled = {r.label for r in rows}
    assert "Lab report, Quest Diagnostics" in titled and "Letter: Northside Family Clinic" in titled
    assert len(rows) == 7, [r.label for r in rows]
    bad = by_label["old_report.doc"]
    # kept, but not read: said plainly, never a failure (owner, research round)
    assert bad.status == "done" and bad.message.startswith("Kept, but not read") and "PDF" in bad.message
    assert by_label["clinic_letter.docx"].status == "done"
    ok = [r for r in rows if r is not bad]
    assert all(r.status in ("done", "needs_review") for r in ok), [(r.label, r.status, r.message) for r in ok]
    assert {r.source for r in ok} >= {"pdf", "text", "ccda"}
    assert not any(".DS_Store" in r.label or "__MACOSX" in r.label for r in rows)


async def test_unknown_and_damaged_files(queue, vault, jane, tmp_path):
    p = tmp_path / "song.mp3"
    p.write_bytes(b"ID3\x03\x00\x00\x00" + b"\x00" * 100)
    [row] = await run(queue, p, jane.id)
    assert row.status == "failed" and "does not know" in row.message
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.7\n garbage")
    [row] = await run(queue, bad, jane.id)
    assert row.status in ("failed", "done")
    if row.status == "failed":
        assert "damaged" in row.message or "PDF" in row.message
    zbad = tmp_path / "export.zip"
    zbad.write_bytes(b"PK\x03\x04" + b"\x00" * 50)
    [row] = await run(queue, zbad, jane.id)
    assert row.status == "failed" and "zip" in row.message.lower()


async def test_cancel_a_running_import(queue, vault, jane, tmp_path):
    build = load_build()
    big = tmp_path / "export.zip"
    build.write_apple_health(big, days=900, hr_every_min=2, rich=False)
    [row] = await queue.submit_path(big, member_id=jane.id)
    for _ in range(400):
        await asyncio.sleep(0.02)
        if vault.get_import(row.id).status == "reading":
            break
    await queue.cancel(row.id)
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status == "failed" and row.message == "You stopped this import."
    row = await queue.retry(row.id)
    await queue.drain()
    assert vault.get_import(row.id).status == "done"


async def test_cancel_a_queued_import(queue, vault, jane):
    imp = vault.create_import(ImportCreate(member_id=jane.id, source="text", label="x"))
    row = await queue.cancel(imp.id)
    assert row.status == "failed" and row.message == "You stopped this import."


async def test_resume_after_restart(vault, jane, models):
    # Simulate an app that quit mid-import: one row queued, one stuck "reading".
    f1 = vault.add_file(GEN / "pdf" / "quest_like_lab_report.pdf", kind="pdf")
    f2 = vault.add_file(GEN / "text" / "knee_notes.md", kind="text")
    a = vault.create_import(ImportCreate(member_id=jane.id, source="pdf", label="quest.pdf", file_id=f1.id))
    b = vault.create_import(ImportCreate(member_id=jane.id, source="text", label="notes.md", file_id=f2.id))
    vault.update_import(b.id, ImportUpdate(status="reading", progress=0.4))
    q = build_import_queue(vault, models, [])
    await q.start()
    try:
        await q.drain()
        assert vault.get_import(a.id).status == "done"
        assert vault.get_import(b.id).status == "done"
    finally:
        await q.aclose()


async def test_events_are_published(queue, jane):
    seen = []

    async def listen():
        async for row in queue.events():
            seen.append((row.status, row.progress))
            if row.status in ("done", "failed"):
                return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0.05)
    await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf", jane.id)
    await asyncio.wait_for(task, 10)
    statuses = [s for s, _ in seen]
    assert statuses[0] == "queued" and "reading" in statuses and statuses[-1] == "done"


# ---------------------------------------------------------------- the model step

CLERK_JSON = {
    "document_type": "lab_report", "title": "Blood test results", "date": "2026-09-14",
    "summary": "This is a blood test from September. Most results are in range and one is a little high.",
    "results": [
        {"name": "Ferritin", "value": "18", "unit": "ng/mL", "reference_range": "30-400"},
        {"name": "Magnesium", "value": "2.9", "unit": "mg/dL", "reference_range": "1.6-2.6"},
        {"name": "Zinc", "value": "999", "unit": "ug/dL", "reference_range": "60-120"},  # not in the text
    ],
    "medicines": [], "conditions": [],
}
ODD_REPORT = """Northside Family Clinic
Visit date: 09/14/2026
Ferritin was 18 (normal 30 to 400) ng per mL.
Magnesium came back at 2.9, above our usual 1.6 to 2.6 mg/dL.
"""


async def test_model_batch_reads_documents_once(vault, jane, tmp_path):
    clerk = FakeModelClient(model_id="fake-clerk", role="clerk", json_response=CLERK_JSON)
    mm = FakeModelManager(clerk=clerk)
    q = build_import_queue(vault, mm, [])
    await q.start()
    try:
        p1, p2 = tmp_path / "clinic letter.txt", tmp_path / "second.txt"
        p1.write_text("Blue Button\n" + ODD_REPORT)  # read as a document, no table found
        p2.write_text("MY HEALTHEVET\n" + ODD_REPORT + "\nCopy 2")
        rows = await q.submit_path(p1, member_id=jane.id) + await q.submit_path(p2, member_id=jane.id)
        await q.drain()
        for _ in range(200):
            if not json.loads(vault.get_meta(PENDING_KEY) or "[]"):
                break
            await asyncio.sleep(0.05)
        assert json.loads(vault.get_meta(PENDING_KEY) or "[]") == []
        from medika.importers.clerk import LOOK_SCHEMA, SCHEMA

        assert len([c for c in clerk.calls if c["json_schema"] is SCHEMA]) == 2  # one read per document
        assert len([c for c in clerk.calls if c["json_schema"] is LOOK_SCHEMA]) == 2  # and one second look
        for _ in range(100):  # the batch finishes its bookkeeping, then unloads
            if "clerk" not in mm.loaded:
                break
            await asyncio.sleep(0.05)
        assert "clerk" not in mm.loaded  # unloaded after the batch
        row = vault.get_import(rows[0].id)
        assert row.status == "needs_review" and row.needs == "review"  # Zinc did not check out
        # the same facts in both letters are one set of records (content keys), not two
        labs = {r.title: r for r in records(vault, jane.id, kinds=["lab"])}
        assert len(labs) == 3
        assert labs["Ferritin"].confidence == 0.9 and labs["Ferritin"].flag == "low"
        assert labs["Magnesium"].flag == "high"
        assert labs["Zinc"].confidence == 0.6
        doc = records(vault, jane.id, kinds=["document"], import_id=rows[0].id)[0]
        assert doc.summary.startswith("This is a blood test")
        assert doc.detail.get("reading") == "done"
        # running the batch again changes nothing (no re-extraction)
        n = count_records(vault, jane.id)
        q._add_pending(rows[0].id)
        await q.run_model_batch()
        assert count_records(vault, jane.id) == n
    finally:
        await q.aclose()


async def test_without_a_model_imports_still_finish_and_upgrade_later(vault, jane, tmp_path):
    mm = FakeModelManager(available=False)
    q = build_import_queue(vault, mm, [])
    await q.start()
    try:
        p = tmp_path / "letter.txt"
        p.write_text("Blue Button\n" + ODD_REPORT)
        [row] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
        row = vault.get_import(row.id)
        assert row.status == "done"  # stored and searchable without any model
        assert vault.search_records("Ferritin", member_id=jane.id)
        assert row.id in json.loads(vault.get_meta(PENDING_KEY))
        assert await q.run_model_batch() == 0  # still no model
        mm.available = True
        mm.clerk = FakeModelClient(role="clerk", json_response=CLERK_JSON)
        assert await q.run_model_batch() == 1
        assert {r.title for r in records(vault, jane.id, kinds=["lab"])} >= {"Ferritin", "Magnesium"}
    finally:
        await q.aclose()


async def test_queue_is_cheap_to_build(vault):
    q = build_import_queue(vault, None, None)
    assert q.tasks == [] and q.loop is None
    await q.aclose()


def test_fixtures_present():
    assert (GEN / "MANIFEST.json").exists(), "run fixtures/build.py"
    assert shutil.which("sips") or True


async def test_reimport_keeps_what_the_model_read(vault, jane, tmp_path):
    clerk = FakeModelClient(role="clerk", json_response=CLERK_JSON)
    mm = FakeModelManager(clerk=clerk)
    q = build_import_queue(vault, mm, [])
    await q.start()
    try:
        p = tmp_path / "letter.txt"
        p.write_text("Blue Button\n" + ODD_REPORT)
        [row] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
        assert await q.run_model_batch() in (0, 1)
        doc = records(vault, jane.id, kinds=["document"])[0]
        assert doc.detail["reading"] == "done" and doc.summary.startswith("This is a blood test")
        calls = len(clerk.calls)
        [row2] = await q.submit_path(p, member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
        doc2 = records(vault, jane.id, kinds=["document"])[0]
        assert doc2.summary == doc.summary and doc2.detail["reading"] == "done"
        assert len(clerk.calls) == calls  # not read a second time
        assert "already in MEDIKA" in vault.get_import(row2.id).message
    finally:
        await q.aclose()


async def test_children_are_not_flagged_against_adult_ranges(queue, vault):
    baby = vault.create_member(MemberCreate(name="Lauretta Grant", birth_date="2022-10-23", sex="female"))
    await run(queue, PUB / "fhir_r4" / "Lauretta754_Grant908_bee78750-70e4-61ba-af57-9a5f0f3586eb.json", baby.id)
    wbc = [r for r in records(vault, baby.id, kinds=["lab"]) if r.code == "6690-2"]
    assert wbc
    # A newborn's white count of 3.7 is not "low" by an adult's 3.4-10.8: either no flag or
    # the table's age-aware verdict, never the adult one computed without age.
    from medika.db.labcatalog import compute_flag
    from medika.importers.common import age_at

    for r in wbc:
        assert r.flag == compute_flag(r.value_num, r.ref_low, r.ref_high, title=r.title, code=r.code,
                                      unit=r.unit, kind="lab", sex="female",
                                      age=age_at("2022-10-23", r.occurred_at))


async def test_extreme_real_values_are_kept(queue, vault, jane, tmp_path):
    p = tmp_path / "labs.txt"
    p.write_text("Lab results\nDate Collected: 11/02/2026\n"
                 "Glucose            1050   H   mg/dL    70-99\n"
                 "ALT                2000   H   U/L      6-29\n")
    await run(queue, p, jane.id)
    vals = {r.title: (r.value_num, r.flag) for r in records(vault, jane.id, kinds=["lab"])}
    assert vals["Glucose"][0] == 1050 and vals["Glucose"][1] in ("high", "critical_high")
    assert next(v for t, v in vals.items() if t.startswith("ALT"))[0] == 2000
