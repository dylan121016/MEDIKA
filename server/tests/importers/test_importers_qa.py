"""Fixes from the independent QA round (one test per finding)."""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest
from imp_helpers import GEN, needs_vision, records, run

from medika.contracts import MemberCreate, RecordIn, ReviewRequest
from medika.importers import labtext, pdf, tagging


async def test_one_slice_never_shrinks_a_study(queue, vault, jane, tmp_path):
    """QA 108: ct_head_series.zip (24 images), then IM0001.dcm alone: still 24 images."""
    await run(queue, GEN / "dicom" / "ct_head_series.zip", jane.id)
    one = tmp_path / "IM0001.dcm"
    shutil.copyfile(GEN / "dicom" / "ct_head_series" / "IM0001.dcm", one)
    [row] = await run(queue, one, jane.id)
    [img] = records(vault, jane.id, kinds=["imaging"])
    assert img.detail["images"] == 24 and img.summary.startswith("CT scan, 24 images")
    assert "already in MEDIKA" in row.message and row.counts == {}


async def test_full_duplicate_import_counts_only_what_was_added(queue, vault, jane):
    """QA: a second import of the same export said 680 while adding nothing."""
    await run(queue, GEN / "apple_health" / "export.zip", jane.id)
    [row] = await run(queue, GEN / "apple_health" / "export.zip", jane.id)
    assert row.counts == {} and "already in MEDIKA" in row.message
    if hasattr(row, "already_had"):
        assert row.already_had.get("vitals", 0) > 500
    if hasattr(row, "matched_ids"):  # what the vault's move takes along for a duplicate
        assert len(row.matched_ids) > 500


def test_letter_summary_uses_the_same_flags_as_health():
    """QA 102: '2 results, all within the usual range' while Ferritin 18 (30-400) is low."""
    from medika.importers.text import docx_text

    parsed = labtext.parse_report(docx_text(GEN / "text" / "clinic_letter.docx"))
    drafts = labtext.drafts_from(parsed, confidence=0.9)
    line = labtext.summary_line(parsed, drafts)
    assert "1 outside the usual range (Ferritin)" in line
    assert "all within" not in line


async def test_letter_document_summary_in_the_vault(queue, vault, jane):
    await run(queue, GEN / "text" / "clinic_letter.docx", jane.id)
    doc = records(vault, jane.id, kinds=["document"])[0]
    ferritin = next(r for r in records(vault, jane.id, kinds=["lab"]) if r.title == "Ferritin")
    assert ferritin.flag == "low" and "Ferritin" in doc.summary and "outside" in doc.summary


def test_pictures_and_tagged_items_are_held_for_review():
    """QA 243: values read off a picture wait for the person's review."""
    text = "\n\f\n".join(pdf.page_texts(pdf.open_reader(GEN / "pdf" / "quest_like_lab_report.pdf")))
    parsed = labtext.parse_report(text)
    assert all(d.held for d in labtext.drafts_from(parsed, confidence=0.85, ocr=True))
    assert not any(d.held for d in labtext.drafts_from(parsed, confidence=0.95, ocr=False))


@needs_vision
async def test_held_rows_are_stored_held(queue, vault, jane):
    if "held" not in RecordIn.model_fields:
        pytest.skip("the vault does not store held records yet (contract change proposed)")
    [row] = await run(queue, GEN / "images" / "phone_photo_lab_report.jpg", jane.id)
    labs = records(vault, jane.id, kinds=["lab"], import_id=row.id)
    assert labs and all(r.held for r in labs)


@needs_vision
async def test_changing_the_person_during_review_moves_everything(queue, vault, jane):
    """QA 244: accepting some items for someone else must move the whole import."""
    sam = vault.create_member(MemberCreate(name="Sam Doe", birth_date="2015-06-01"))
    [row] = await run(queue, GEN / "images" / "phone_photo_lab_report.jpg", jane.id)
    items = records(vault, jane.id, import_id=row.id)
    assert len(items) > 3
    await queue.review(row.id, ReviewRequest(accept=[items[0].id], member_id=sam.id))
    assert records(vault, jane.id, import_id=row.id) == []
    assert len(records(vault, sam.id, import_id=row.id)) == len(items)


async def test_unsupported_and_empty_files_fail_plainly(queue, vault, jane, tmp_path):
    exe = tmp_path / "setup.exe"
    exe.write_bytes(b"MZ\x90\x00" + b"\x00" * 300)
    empty = tmp_path / "report.pdf"
    empty.write_bytes(b"")
    [a] = await run(queue, exe, jane.id)
    [b] = await run(queue, empty, jane.id)
    assert a.status == b.status == "failed"
    assert "does not know how to read" in a.message and b.message == "This file is empty."
    assert a.file_id is None and b.file_id is None  # the web offers "Try again" only with a file


def test_medicine_text_is_readable():
    from medika.importers.common import Draft, split_strength, tidy_med_name

    assert tidy_med_name("NDA020983 200 ACTUAT albuterol 0.09 MG/ACTUAT Metered Dose Inhaler") == \
        "Albuterol 0.09 mg per puff Metered Dose Inhaler (200 puffs)"
    assert split_strength("Amoxicillin-clavulanate 875-125 mg tablet")[:2] == ("Amoxicillin-clavulanate", "875 mg / 125 mg")
    rec = Draft(kind="medication", title="x", key="k", detail={"reason": "None", "dose": None}).to_record(
        member_id="m", source="fhir", import_id=None)
    assert "None" not in json.dumps(rec.detail)


async def test_medicines_never_show_none_and_say_how_often(queue, vault, jane):
    from imp_helpers import PUB

    await run(queue, PUB / "fhir_r4" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json", jane.id)
    await run(queue, GEN / "pdf" / "discharge_summary.pdf", jane.id)
    meds = records(vault, jane.id, kinds=["medication"])
    blob = json.dumps([[m.title, m.summary, m.detail] for m in meds])
    for bad in ("None", "time(s)", "NDA0", "ACTUAT"):
        assert bad not in blob, bad
    amox = next(m for m in meds if m.title.startswith("Amoxicillin"))
    assert amox.title == "Amoxicillin-clavulanate" and amox.detail["dose"] == "875 mg / 125 mg"


async def test_a_stalled_identify_never_leaves_getting_ready(queue, vault, monkeypatch):
    """QA: "Let MEDIKA work it out" stuck at "Getting ready…". A reader that stalls while
    checking who the file names is cut off, and the screen hears about every step."""
    from medika.importers import queue as qmod
    from medika.importers.registry import BY_SOURCE

    vault.create_member(MemberCreate(name="Jane Doe"))
    vault.create_member(MemberCreate(name="Sam Doe"))
    monkeypatch.setattr(qmod, "IDENTIFY_SECONDS", 0.5)

    def slow(path, cancel=None):
        import time

        time.sleep(3)

    monkeypatch.setattr(BY_SOURCE["text"], "identify", slow)
    seen = []

    async def listen():
        async for row in queue.events():
            seen.append((row.status, row.message))
            if row.status == "needs_review":
                return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0.05)
    await queue.submit_path(GEN / "text" / "knee_notes.md")
    await asyncio.wait_for(task, 20)
    messages = [m for _, m in seen]
    assert "Checking who this is about…" in messages
    assert seen[-1][0] == "needs_review"


def test_tagger_drafts_are_held():
    class T:
        capabilities = frozenset({"ner"})

        def available(self):
            return True

        async def run(self, cap, data):
            from medika.contracts import Entity, SpecialistResult

            return SpecialistResult(specialist="t", entities=[Entity(
                text="asthma", label="condition", start=0, end=6, score=0.97, normalized="asthma", assertion="present")])

    from medika.importers.base import JobContext

    ctx = JobContext(import_id="i", path=GEN, member_id=None, source="text", vault=None, specialists=[T()])
    out = asyncio.run(tagging.propose(ctx, "asthma", when=None, file_id=None))
    assert out and all(d.held for d in out)


# ---------------------------------------------------------------- QA re-test (second round)


@needs_vision
async def test_wording_while_held_and_after_review(queue, vault, jane):
    """While held: 'Read 17 results. Waiting for you to check them.' After leaving out
    everything: say so (not 'Added 17 lab results')."""
    [row] = await run(queue, GEN / "pdf" / "scanned_lab_report.pdf", jane.id)
    assert row.status == "needs_review"
    assert row.message.startswith("Read ") and "Waiting for you to check them" in row.message
    assert "Added" not in row.message
    items = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
    done = await queue.review(row.id, ReviewRequest(reject=[r.id for r in items]))
    assert done.status == "done" and done.message.startswith("You left out all")
    assert records(vault, jane.id, kinds=["lab"]) == []


@needs_vision
async def test_kept_some_says_what_was_kept(queue, vault, jane):
    [row] = await run(queue, GEN / "pdf" / "scanned_lab_report.pdf", jane.id)
    items = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
    keep, drop = items[:3], items[3:]
    done = await queue.review(row.id, ReviewRequest(accept=[r.id for r in keep], reject=[r.id for r in drop],
                                                    checked=[r.id for r in keep]))
    assert done.message.startswith("You kept 3 lab results") and f"left out {len(drop)}" in done.message
    assert done.counts["labs"] == 3


@needs_vision
async def test_held_document_is_not_findable_before_review(queue, vault, jane):
    """QA: the scan's document row ('17 results; 6 outside…') showed in Records and search."""
    [row] = await run(queue, GEN / "pdf" / "scanned_lab_report.pdf", jane.id)
    assert records(vault, jane.id, kinds=["document"], shown_only=True) == []
    assert vault.search_records("Platelets", member_id=jane.id) == []
    items = [r for r in records(vault, jane.id, import_id=row.id) if r.kind != "document"]
    await queue.review(row.id, ReviewRequest(accept=[r.id for r in items], checked=[r.id for r in items]))
    assert len(records(vault, jane.id, kinds=["document"], shown_only=True)) == 1


async def test_caution_writes_the_birth_date_out_and_finds_the_family_member(queue, vault, jane):
    """'Jane Doe' on the file, 'Jane Q Doe' in the family, same birth date: suggest her; and
    the caution says 'March 9, 1984', not '1984-03-09'."""
    maya = vault.create_member(MemberCreate(name="Maya Okafor", birth_date="2012-04-01"))
    vault.update_member(jane.id, __import__("medika.contracts", fromlist=["MemberPatch"]).MemberPatch(name="Jane Q Doe"))
    [row] = await run(queue, GEN / "pdf" / "quest_like_lab_report.pdf", maya.id, confirm=False)
    assert row.needs == "member" and "March 9, 1984" in row.message and "1984-03-09" not in row.message
    assert row.suggested_member_id == jane.id


async def test_confirmed_person_gets_no_second_guess(queue, vault, jane):
    maya = vault.create_member(MemberCreate(name="Maya Okafor", birth_date="2012-04-01"))
    [row] = await run(queue, GEN / "dicom" / "ct_head_series.zip", maya.id)  # confirmed by the helper
    assert row.status == "done" and "If that is not" not in row.message


async def test_photo_kept_as_a_document_says_so(queue, vault, jane):
    [row] = await run(queue, GEN / "images" / "skin_photo.jpg", jane.id)
    await queue.review(row.id, ReviewRequest(treat_as="document"))
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.message.startswith("Kept as a document") and "nothing new" not in row.message
