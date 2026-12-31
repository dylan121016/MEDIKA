"""Fixes from specialists' blind re-test of picture reading (docs/specialists.md §8)."""

from __future__ import annotations

import pytest
from imp_helpers import GEN, needs_vision, records

from medika.contracts import MemberCreate, ReviewRequest
from medika.importers import build_import_queue, labtext
from medika.importers.common import choose_range, latin_lookalikes, value_and_flag
from medika.testing import FakeModelClient, FakeModelManager


def test_ranges_by_sex_and_age():
    hb = "Male: 13.5-17.5 / Female: 12.0-15.5 / Child 6-12 y: 11.5-15.5"
    r = choose_range(hb, sex="female", age=12.3)
    assert (r.low, r.high) == (11.5, 15.5)
    assert (choose_range(hb, sex="female", age=40).low, choose_range(hb, sex="male", age=40).high) == (12.0, 17.5)
    none = choose_range(hb)
    assert none.low is None and none.high is None and none.text == hb  # nothing to choose by
    alp = choose_range("Adult: 40-130 / Child 2-15 y: 100-390", sex="female", age=12)
    assert (alp.low, alp.high) == (100, 390)  # never the age bracket 2-15
    cr = choose_range("Male 0.74-1.35 / Female 0.59-1.04 / Child 0.3-0.7", sex="female", age=12)
    assert (cr.low, cr.high) == (0.3, 0.7)


def test_values_with_flag_letters():
    assert value_and_flag("6.8 H") == (6.8, None, "high")
    assert value_and_flag("5.9H") == (5.9, None, "high")
    assert value_and_flag("61 L") == (61.0, None, "low")
    assert value_and_flag("Negative") == (None, "Negative", None)


def test_ocr_lookalike_letters():
    assert latin_lookalikes("ТРО antibodies 34 IU/mL") == "TPO antibodies 34 IU/mL"
    assert latin_lookalikes("Привет мир") == "Привет мир"


def test_headers_are_not_patient_names():
    h = labtext.parse_header("PATIENT MEDICATION PROFILE\nPrinted 11/02/2026\n")
    assert h.patient is None


def test_stopped_lines_in_a_medicine_list():
    text = ("Discharge Medications:\n1. Metformin 500 mg twice daily\n"
            "2. Glipizide 5 mg daily STOP - low sugars\n3. Naproxen 500 mg STOP - do not take with apixaban\n")
    drafts = labtext.drafts_from(labtext.parse_report("Discharge Summary\n" + text), confidence=0.9)
    status = {d.title: d.status for d in drafts if d.kind == "medication"}
    assert status == {"Metformin": "active", "Glipizide": "stopped", "Naproxen": "stopped"}


RECON = {
    "document_type": "discharge_summary", "title": "Discharge medicines", "summary": "Medicines at discharge.",
    "results": [
        {"name": "Hemoglobin", "value": "13.1", "unit": "g/dL",
         "reference_range": "Male: 13.5-17.5 / Female: 12.0-15.5 / Child 6-12 y: 11.5-15.5"},
        {"name": "Potassium", "value": "5.9 H", "unit": "mmol/L", "reference_range": "3.5-5.1",
         "note": "hemolyzed! repeat 4.4"},
        {"name": "Glucose", "value": "6.8 H", "unit": "mmol/L", "reference_range": "3.9-5.5"},
    ],
    "medicines": [
        {"name": "Glipizide", "strength": "5 mg", "how_often": "daily", "status": "unknown"},
        {"name": "Naproxen", "strength": "500 mg", "how_often": "twice daily", "status": "stopped"},
        {"name": "Amoxicilina / Amoxicillin", "strength": "500 mg", "how_often": "three times a day", "status": "new"},
    ],
    "conditions": [{"name": "diabetes", "certainty": "diagnosed"},
                   {"name": "primary hypothyroidism", "certainty": "diagnosed"},
                   {"name": "type 2 diabetes", "certainty": "family"}],
    "vaccinations": [],
}
TEXT = ("Blue Button\nHemoglobin 13.1 g/dL. Potassium 5.9 H mmol/L, hemolyzed! repeat 4.4. Glucose 6.8 H.\n"
        "Comment: HbA1c consistent with diabetes range; repeat to confirm.\n"
        "Pattern suggests primary hypothyroidism. Clinical correlation advised.\n"
        "Glipizide 5 mg daily   STOP - low sugars\nNaproxen 500 mg twice daily   STOP - do not take with apixaban\n"
        "Amoxicilina / Amoxicillin 500 mg three times a day   NEW\nMother: type 2 diabetes.\n")


async def test_what_a_person_would_accept(vault, tmp_path):
    girl = vault.create_member(MemberCreate(name="Lucia Moreno", birth_date="2014-06-01", sex="female"))
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=RECON)), [])
    await q.start()
    try:
        p = tmp_path / "recon.txt"
        p.write_text(TEXT)
        [row] = await q.submit_path(p, member_id=girl.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    recs = {(r.kind, r.title): r for r in records(vault, girl.id)}
    meds = {t: r for (k, t), r in recs.items() if k == "medication"}
    # The model's status stands; where the printed line seems to disagree it is flagged.
    assert meds["Naproxen"].status == "stopped"
    assert meds["Glipizide"].status == "active" and meds["Glipizide"].held
    assert "stop" in meds["Glipizide"].detail["review_reason"]
    assert "Amoxicillin" in meds and meds["Amoxicillin"].status == "active"
    # The model called both "diagnosed" but the page only suggests them: saved, flagged.
    conds = {t: r for (k, t), r in recs.items() if k == "condition"}
    assert set(conds) == {"diabetes", "primary hypothyroidism"}
    assert all(c.held and "possible" in c.detail["review_reason"] for c in conds.values())
    doc = next(r for r in records(vault, girl.id) if r.kind == "document")
    assert doc.detail["family_history"] == ["type 2 diabetes"]  # the mother's, never hers
    labs = {t: r for (k, t), r in recs.items() if k == "lab"}
    hb = next(r for t, r in labs.items() if t.lower().startswith("h"))
    assert (hb.ref_low, hb.ref_high) == (11.5, 15.5) and hb.flag == "normal"
    k = next(r for t, r in labs.items() if t.startswith("Potassium"))
    assert k.value_num == 5.9 and k.held and "repeat 4.4" in k.detail["review_reason"]
    glu = next(r for t, r in labs.items() if t.startswith("Glucose"))
    assert glu.value_num == 6.8 and glu.flag == "high"


@needs_vision
@pytest.mark.parametrize("turn", [90, 180, 270])
async def test_sideways_photo_is_read_as_a_document(queue, vault, jane, tmp_path, turn):
    from PIL import Image, ImageOps


    src = ImageOps.exif_transpose(Image.open(GEN / "images" / "phone_photo_lab_report.jpg")).convert("RGB")
    p = tmp_path / "sideways.jpg"
    src.rotate(turn, expand=True).save(p, "JPEG", quality=90)  # no EXIF: really turned
    rows = await queue.submit_path(p, member_id=jane.id)
    await queue.drain()
    row = vault.get_import(rows[0].id)
    if row.needs == "member":
        await queue.review(row.id, ReviewRequest(member_id=jane.id))
        await queue.drain()
        row = vault.get_import(row.id)
    kinds = {r.kind for r in records(vault, jane.id, import_id=row.id)}
    assert "document" in kinds and "imaging" not in kinds
    doc = next(r for r in records(vault, jane.id, import_id=row.id) if r.kind == "document")
    assert doc.detail.get("turned") == (360 - turn) % 360 and "rotate" not in doc.detail


@pytest.mark.parametrize("hedge", ["consistent with", "suggests", "rule out", "possible"])
def test_hedged_sentences(hedge):
    from medika.importers.clerk import _hedged_in_text

    assert _hedged_in_text("diabetes", f"Comment: result {hedge} diabetes. Repeat.")
    assert not _hedged_in_text("diabetes", "Diagnosis: type 2 diabetes, on metformin.")


def test_only_the_medicines_own_line_can_stop_it():
    from medika.importers.clerk import _stopped_in_text

    t = ("Glipizide   5 mg   once daily   STOP - low sugars\n"
         "Naproxen   500 mg   twice daily   STOP - do not take with apixaban\n"
         "Apixaban   5 mg   twice daily   NEW\n4400100   LOSARTAN 50 MG   ONCE DAILY   30   3   11/02/26\n")
    assert _stopped_in_text("Glipizide", t) is True and _stopped_in_text("Naproxen", t) is True
    assert _stopped_in_text("Apixaban", t) is False and _stopped_in_text("Losartan", t) is False
    assert _stopped_in_text("Metformin", t) is None


def test_a_diagnosis_under_its_heading_is_not_possible():
    from medika.importers.clerk import _hedged_in_text

    t = ("Diagnóstico / Diagnosis:\nOtitis media aguda / Acute otitis media (oído derecho / right ear)\n"
         "Comment: HbA1c consistent with diabetes range; repeat to confirm.\n")
    assert not _hedged_in_text("Otitis media aguda / Acute otitis media", t)
    assert _hedged_in_text("diabetes", t)


@pytest.mark.parametrize(("text", "want"), [
    ("Glipizide 5 mg daily\nNotes: STOP glipizide - low sugars", True),
    ("Glipizide 5 mg daily\n   STOP - low sugars", True),
    ("Glipizide 5 mg daily x 5 days then stop", False),
    ("Naproxen 500 mg STOP - do not take with apixaban\nGlipizide 5 mg daily", False),
])
def test_stop_wording(text, want):
    from medika.importers.clerk import _stopped_in_text

    assert _stopped_in_text("Glipizide", text) is want


@pytest.mark.parametrize(("name", "text", "want"), [
    ("Borderline personality disorder", "Diagnosis: Borderline personality disorder.", False),
    ("Hypertension", "Hypertension, likely essential.", False),
    ("Type 2 diabetes", "Type 2 diabetes with possible neuropathy.", False),
    ("pneumonia", "Rule out pneumonia. Chest film done.\nDiagnosis: pneumonia", False),
    ("asthma", "Asthma? On inhaler.", True),
])
def test_hedges_only_before_the_name(name, text, want):
    from medika.importers.clerk import _hedged_in_text

    assert _hedged_in_text(name, text) is want


async def test_model_stop_the_print_does_not_show_is_held(vault):
    member = vault.create_member(MemberCreate(name="Gerald Fairweather", birth_date="1952-02-17"))
    answer = {"document_type": "medication_list", "title": "Medicines", "summary": "", "results": [],
              "medicines": [{"name": "Losartan", "strength": "50 mg", "how_often": "once daily", "status": "stopped"}],
              "conditions": [], "vaccinations": []}
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=answer)), [])
    await q.start()
    try:
        import tempfile
        from pathlib import Path

        p = Path(tempfile.mkdtemp()) / "meds.txt"
        p.write_text("Blue Button\nPATIENT MEDICATION PROFILE\nPatient: Gerald Fairweather\n"
                     "LOSARTAN 50 MG ONCE DAILY 30 3\n")
        await q.submit_path(p, member_id=member.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    [los] = [r for r in records(vault, member.id) if r.kind == "medication"]
    assert los.status == "stopped" and los.held and "still being taken" in los.detail["review_reason"]


def test_ocr_rows_are_not_dropped_on_number_alone():
    from types import SimpleNamespace as NS

    from medika.importers.clerk import _said_by_model

    model = [NS(value_num=100.0, unit="mg/dL", title="Glucose"), NS(value_num=6.1, unit="%", title="HbA1c")]
    assert _said_by_model(NS(name="HbAic", value_num=6.1, unit=None), model)
    assert not _said_by_model(NS(name="Chloride", value_num=100.0, unit="mmol/L"), model)


async def _flagged_import(vault, tmp_path):
    girl = vault.create_member(MemberCreate(name="Lucia Moreno", birth_date="2014-06-01", sex="female"))
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=RECON)), [])
    await q.start()
    p = tmp_path / "recon.txt"
    p.write_text(TEXT)
    [row] = await q.submit_path(p, member_id=girl.id)
    await q.drain()
    await q.run_model_batch()
    held = [r for r in records(vault, girl.id, import_id=row.id) if r.held and r.kind != "document"]
    flagged = {r.id for r in held if (r.detail or {}).get("review_reason")}
    assert flagged and vault.get_import(row.id).status == "needs_review"
    return q, girl, row, held, flagged


async def test_keep_all_leaves_flagged_items_waiting(vault, tmp_path):
    q, girl, row, held, flagged = await _flagged_import(vault, tmp_path)
    try:
        await q.review(row.id, ReviewRequest(accept=[r.id for r in held]))  # "Keep all"
    finally:
        await q.aclose()
    after = {r.id: r for r in records(vault, girl.id, import_id=row.id)}
    assert all(after[i].held for i in flagged)  # still waiting for their own tick
    assert all(not after[r.id].held for r in held if r.id not in flagged)
    imp = vault.get_import(row.id)
    assert imp.status == "needs_review" and "closer look" in imp.message


async def test_flagged_items_kept_when_ticked_one_by_one(vault, tmp_path):
    q, girl, row, held, flagged = await _flagged_import(vault, tmp_path)
    try:
        await q.review(row.id, ReviewRequest(accept=[r.id for r in held], checked=sorted(flagged)))
    finally:
        await q.aclose()
    assert not any(r.held for r in records(vault, girl.id, import_id=row.id) if r.kind != "document")
    assert vault.get_import(row.id).status == "done"


async def test_flagged_items_can_always_be_left_out(vault, tmp_path):
    q, girl, row, held, flagged = await _flagged_import(vault, tmp_path)
    try:
        await q.review(row.id, ReviewRequest(accept=[r.id for r in held if r.id not in flagged],
                                             reject=sorted(flagged)))
    finally:
        await q.aclose()
    left = {r.id for r in records(vault, girl.id, import_id=row.id)}
    assert not (flagged & left) and vault.get_import(row.id).status == "done"
