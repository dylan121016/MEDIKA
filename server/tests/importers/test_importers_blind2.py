"""Fixes from specialists' second blind set (docs/specialists.md §8 "Second blind re-test")."""

from __future__ import annotations

import pytest
from imp_helpers import records

from medika.contracts import MemberCreate
from medika.importers import build_import_queue, labtext
from medika.importers.clerk import _hedged_in_text, _printed_date, _stopped_in_text
from medika.importers.common import choose_range
from medika.importers.image import _readable
from medika.testing import FakeModelClient, FakeModelManager


def test_age_bands_as_labels():
    hb = "1-2 y: 10.5-13.5 / 2-6 у: 11.5-13.5 / 6-12 y: 11.5-15.5"  # OCR's Cyrillic "у"
    assert (choose_range(hb, age=5.5).low, choose_range(hb, age=5.5).high) == (11.5, 13.5)
    assert choose_range("1-9 y: 145-420 / 10-15 y: 130-560 / Adult: 40-130", age=5.5).high == 420
    assert choose_range("1-2 y: 10.5-13.5", age=5.5).low is None  # one band, not theirs
    assert choose_range(hb).low is None


def test_dates_as_printed():
    log = "11/20 148/92 pulse 75\n11/21 139/85 pulse 67\n"
    assert _printed_date("2024-11-20", log, ref="2026-12-08") == ("2026-11-20", "11/20", "no_year")
    assert _printed_date("11-21", log, ref="2026-12-08")[2] == "no_year"
    assert _printed_date("2026-11-24", log)[2] == "not_found"
    cum = "Test (units)   06/10/2026   09/02/2026   11/30/2026"
    assert _printed_date("2025-09-02", cum) == ("2026-09-02", "09/02/2026", "ok")


@pytest.mark.parametrize(("name", "line", "want"), [
    ("Metformin", "Metformin 500 mg twice daily - DO NOT take until your kidney blood test", True),
    ("Ibuprofen", "Ibuprofen 400 mg as needed - please leave this one out from now on;", True),
    ("Warfarin", "Warfarin 5 mg daily - hold for 2 days before surgery", True),
    ("Apixaban", "Apixaban 5 mg twice daily - do not take with ibuprofen", False),
    ("Amlodipine", "Amlodipine 5 mg daily - keep taking", False),
    ("albuterol", "Medicines you take:   albuterol inhaler when needed", False),
])
def test_more_ways_to_say_stop(name, line, want):
    assert _stopped_in_text(name, line) is want


@pytest.mark.parametrize(("name", "text", "want"), [
    ("early angina", "Chest discomfort on day 2: we cannot entirely exclude early angina,\nso a test", True),
    ("Changing pigmented lesion", "CLINICAL HISTORY: Changing pigmented lesion;\nrule out melanoma.", True),
    ("Seborrheic keratosis", "FINAL DIAGNOSIS:\nSeborrheic keratosis, irritated type.", False),
    ("Acute kidney injury", "Acute kidney injury from dehydration. Kidney function is improving.", False),
])
def test_hedges_and_reasons_for_a_test(name, text, want):
    assert _hedged_in_text(name, text) is want


def test_names_skip_headings_and_ids():
    h = labtext.parse_header("New Patient Health Questionnaire - Maple Grove Clinic\n"
                             "Name: Rowan Ashby Date of birth: 06/03/1995\n")
    assert h.patient == "Rowan Ashby"
    assert labtext.parse_header("Patient: Lucinda Farrow DOB 03/17/1966 Received 11/21/2026 Page 1 of 2").patient \
        == "Lucinda Farrow"
    assert labtext.parse_header("Patient ID: 000111222\nPatient Information\nDOE, JANE\n").patient == "DOE, JANE"


def test_readable_photos_are_paper():
    assert _readable(["Dad's blood pressure - morning", "11/20 148/92 pulse 75", "11/21 139/85 pulse 67",
                         "11/22 152/95 pulse 73", "(forgot 11/24)"])
    assert not _readable(["R", "DOE^JOHN", "DOB 01/02/1960", "120 kV 5 mAs"])


CARD = ("ALLERGY ALERT CARD\nName: Beatrix Nnamdi Born 02/14/1987\nI am allergic to:\n"
        "Penicillin - hives, throat swelling\nSulfa drugs - rash\nShellfish - anaphylaxis (EpiPen)\n"
        "Latex - itching\nGross size 0.8 x 0.6 cm\nCholesterol panel:\nTest   Result   Goal\nHDL cholesterol   >40\n"
        "LDL cholesterol   139 mg/dL   <100\nPotassium   4.6 mmol/L\nBP log\n11/20 148/92\n11/21 139/85\n")
ANSWER = {
    "document_type": "allergy_card", "title": "Allergy card", "summary": "Allergies.", "date": "2024-11-21",
    "results": [{"name": "HDL cholesterol", "value": "", "unit": "", "reference_range": ">40", "date": "",
                 "evidence": "HDL cholesterol >40"},
                {"name": "LDL cholesterol", "value": "139", "unit": "mg/dL", "reference_range": "<100", "date": "",
                 "evidence": "LDL cholesterol 139 mg/dL <100"},
                {"name": "blood pressure", "value": "148/92", "unit": "mmHg", "reference_range": "", "date": "11-20",
                 "evidence": "11/20 148/92"},
                {"name": "blood pressure", "value": "139/85", "unit": "mmHg", "reference_range": "", "date": "2024-11-21",
                 "evidence": "11/21 139/85"},
                {"name": "Potassium", "value": "5.0", "unit": "mmol/L", "reference_range": "3.5-5.1", "date": "",
                 "evidence": "Potassium 4.6 mmol/L"},
                {"name": "Gross size", "value": "0.8 x 0.6 cm", "unit": "", "reference_range": "", "date": "",
                 "evidence": "Gross size 0.8 x 0.6 cm"}],
    "medicines": [{"name": "EpiPen", "strength": "", "how_often": "", "status": "taking", "as_needed": True,
                   "evidence": "Shellfish - anaphylaxis (EpiPen)"}],
    "conditions": [{"name": "Sulfa drugs allergy", "certainty": "stated", "evidence": "Sulfa drugs - rash"},
                   {"name": "angina", "certainty": "possible", "evidence": "cannot exclude angina"}],
    "vaccinations": [],
    "allergies": [{"substance": "Penicillin", "reaction": "hives, throat swelling",
                   "evidence": "Penicillin - hives, throat swelling"},
                  {"substance": "Shellfish", "reaction": "anaphylaxis", "evidence": "Shellfish - anaphylaxis (EpiPen)"},
                  {"substance": "Latex", "reaction": "itching", "evidence": "Latex - itching"},
                  {"substance": "Peanuts", "reaction": "", "evidence": "Peanuts - swelling"}],
}


async def _read(vault, tmp_path, monkeypatch, client):
    monkeypatch.setattr(labtext, "parse_rows", lambda text: [])  # only the model reads this page
    monkeypatch.setattr(labtext, "parse_lists", lambda text: ([], [], []))
    who = vault.create_member(MemberCreate(name="Beatrix Nnamdi", birth_date="1987-02-14"))
    q = build_import_queue(vault, FakeModelManager(clerk=client), [])
    await q.start()
    try:
        p = tmp_path / "card.txt"
        p.write_text("Blue Button\n" + CARD)
        await q.submit_path(p, member_id=who.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    return [((r.kind, r.title, r.occurred_at), r) for r in records(vault, who.id)], who


async def test_evidence_checks(vault, tmp_path, monkeypatch):
    recs, who = await _read(vault, tmp_path, monkeypatch, FakeModelClient(role="clerk", json_response=ANSWER))
    by = {}
    for (k, t, _), r in recs:
        by.setdefault((k, t), []).append(r)
    assert {t for k, t in by if k == "allergy"} == {"Penicillin", "Sulfa drugs", "Shellfish", "Latex", "Peanuts"}
    [peanuts] = by[("allergy", "Peanuts")]
    assert peanuts.held and "could not find this line" in peanuts.detail["review_reason"]
    [penicillin] = by[("allergy", "Penicillin")]
    assert not penicillin.held and penicillin.detail["evidence"] == "Penicillin - hives, throat swelling"
    [epipen] = by[("medication", "EpiPen")]
    assert epipen.held and "allergy" in epipen.detail["review_reason"] and epipen.detail["as_needed"] is True
    assert ("condition", "angina") not in by  # "possible" is a note on the document, not a condition
    assert not [t for k, t in by if k == "lab" and t.startswith("HDL")]  # hidden value: nothing saved
    [ldl] = by[("lab", "LDL cholesterol")]
    assert not ldl.held
    [k] = by[("lab", "Potassium")]
    assert k.held and "not on the line" in k.detail["review_reason"]  # 5.0 is not on its own line
    bp = by[("lab", "Blood pressure")] if ("lab", "Blood pressure") in by else by[("lab", "blood pressure")]
    assert len(bp) == 2 and all(r.occurred_at is None and r.held and "No year" in r.detail["review_reason"]
                                for r in bp)
    assert {r.detail["printed_date"] for r in bp} == {"11/20", "11/21"}
    [gross] = by[("lab", "Gross size")]
    assert gross.held and "does not know this as a test" in gross.detail["review_reason"]
    doc = next(r for (kk, _, _), r in recs if kk == "document")
    assert doc.detail["possible_conditions"] == ["angina"]
    assert "second_look_seconds" in doc.detail


class LookingClient(FakeModelClient):
    """Extraction answers as given; the second look says no to one row."""

    async def chat(self, messages, **kw):
        from medika.importers.clerk import LOOK_SCHEMA

        if kw.get("json_schema") is LOOK_SCHEMA:
            rows = [ln for ln in messages[-1].content.splitlines() if ln[:1].isdigit() and ". " in ln]
            out = [{"n": int(ln.split(".")[0]), "page_says": "", "verdict": "yes", "why": ""} for ln in rows]
            for o, ln in zip(out, rows):
                if "LDL" in ln:
                    o.update(verdict="no", page_says="LDL cholesterol 193 mg/dL", why="the value is 193")
            from medika.contracts import ChatResult, Usage

            import json

            self.calls.append({"method": "chat", "json_schema": LOOK_SCHEMA, "images": kw.get("images")})
            return ChatResult(content=json.dumps({"rows": out}), finish_reason="stop", model=self.model_id,
                              usage=Usage(prompt_tokens=1, completion_tokens=1))
        return await super().chat(messages, **kw)


async def test_second_look_flags_what_it_reads_differently(vault, tmp_path, monkeypatch):
    recs, who = await _read(vault, tmp_path, monkeypatch, LookingClient(role="clerk", json_response=ANSWER))
    ldl = next(r for (k, t, _), r in recs if t == "LDL cholesterol")
    assert ldl.held and "second look" in ldl.detail["review_reason"] and "193" in ldl.detail["review_reason"]
    assert ldl.detail["second_look"]["verdict"] == "no" and ldl.value_num == 139  # never applied by itself
    pen = next(r for (k, t, _), r in recs if t == "Penicillin")
    assert not pen.held and pen.detail["second_look"]["verdict"] == "yes"


def test_allergy_lists_keep_reactions_apart():
    _, _, allergies = labtext.parse_lists("Allergies:\nPenicillin - hives, throat swelling\nShellfish - anaphylaxis (EpiPen)\n"
                                          "Latex - itching\n")
    assert allergies == [("Penicillin", "hives, throat swelling"), ("Shellfish", "anaphylaxis (EpiPen)"),
                         ("Latex", "itching")]


def test_comma_separated_bands_and_thousands():
    from medika.importers.common import parse_range

    r = choose_range("1-2 y: 10.5-13.5, 2-6 y: 11.5-13.5, 6-12 y: 11.5-15.5", age=5.5)
    assert (r.low, r.high) == (11.5, 13.5)
    assert (parse_range("150,000-400,000").low, parse_range("150,000-400,000").high) == (150000, 400000)


def test_vaccine_cards_and_negatives():
    from medika.importers.clerk import Cleaner

    c = Cleaner(["Ana Lee"])
    r, m, cond, v = c.sort({
        "document_type": "vaccination_record",
        "results": [{"name": "Hepatitis B", "value": "08/07/2024", "unit": "", "reference_range": "", "evidence": "Hepatitis B 08/07/2024"}],
        "medicines": [{"name": "Td", "strength": "", "how_often": "", "status": "taking", "evidence": "Td 08/14/2019"}],
        "vaccinations": [{"name": "Hepatitis B", "date": "", "evidence": "Hepatitis B"}],
        "allergies": [{"substance": "Drug", "reaction": "", "evidence": "No known drug allergies"}],
        "conditions": [],
    })
    assert r == [] and m == [] and c.allergies == []
    assert [(x["name"], x["date"]) for x in v] == [("Hepatitis B", "08/07/2024"), ("Td", None)]


LETTER = ("Blue Button\nMedicines review\nPatient: Ilya Morozov\n"
          "Warfarin 5 mg daily: pause it for 5 days before your colonoscopy on 14 December, then restart the evening after.\n"
          "Simvastatin 20 mg at night: discontinued in October because of the muscle aches.\n"
          "Background: appendicectomy in 2004.\nCollected |1/16/2026\n"
          "Hemoglobin 10.9 g/dL\nREFERENCE INTERVALS  Men  Women  Children under 12\nHemoglobin 13.5-17.5 12.0-15.5 11.5-14.5\n")
LETTER_ANSWER = {
    "document_type": "letter", "title": "Medicines review", "summary": "", "date": "2026-11-16",
    "results": [{"name": "Hemoglobin", "value": "10.9", "unit": "g/dL", "reference_range": "13.5-17.5",
                 "date": "2026-11-16", "evidence": "Hemoglobin 10.9 g/dL"}],
    "medicines": [
        {"name": "Warfarin", "strength": "5 mg", "how_often": "daily", "status": "stopped", "as_needed": False,
         "evidence": "Warfarin 5 mg daily: pause it for 5 days before your colonoscopy on 14 December, then restart"},
        {"name": "Simvastatin", "strength": "20 mg", "how_often": "at night", "status": "stopped", "as_needed": False,
         "evidence": "Simvastatin 20 mg at night: discontinued in October because of the muscle aches."}],
    "conditions": [{"name": "muscle aches", "certainty": "stated",
                    "evidence": "Simvastatin 20 mg at night: discontinued in October because of the muscle aches."}],
    "procedures": [{"name": "appendicectomy", "date": "2004", "evidence": "Background: appendicectomy in 2004."}],
    "symptoms_or_reasons": [{"text": "muscle aches", "evidence": "because of the muscle aches"}],
    "vaccinations": [], "allergies": [],
}


async def test_letters_and_children(vault, tmp_path, monkeypatch):
    monkeypatch.setattr(labtext, "parse_rows", lambda text: [])
    monkeypatch.setattr(labtext, "parse_lists", lambda text: ([], [], []))
    boy = vault.create_member(MemberCreate(name="Ilya Morozov", birth_date="2017-04-18", sex="male"))
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=LETTER_ANSWER)), [])
    await q.start()
    try:
        p = tmp_path / "letter.txt"
        p.write_text(LETTER)
        await q.submit_path(p, member_id=boy.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    recs = {(r.kind, r.title): r for r in records(vault, boy.id)}
    warfarin = recs[("medication", "Warfarin")]
    assert warfarin.held and "only paused" in warfarin.detail["review_reason"]
    assert not recs[("medication", "Simvastatin")].detail.get("review_reason")
    aches = recs[("condition", "muscle aches")]
    assert aches.held and "medicine's line" in aches.detail["review_reason"]
    doc = next(r for (k, _), r in recs.items() if k == "document")
    assert doc.detail["symptoms_or_reasons"] == ["muscle aches"]
    appx = recs[("procedure", "Appendicectomy")]
    assert appx.detail["printed_date"] == "2004" and not appx.detail.get("review_reason")
    hb = recs[("lab", "Hemoglobin")]
    assert hb.occurred_at[:10] == "2026-11-16"  # "|1/16/2026" is OCR for 11/16/2026
    assert hb.ref_low != 13.5 and "child" in hb.detail["review_reason"]  # never the adult men's band


PHOTO_ANSWER = {
    "document_type": "discharge_summary", "title": "Discharge", "summary": "", "date": "",
    "results": [], "vaccinations": [], "allergies": [], "symptoms_or_reasons": [],
    "medicines": [{"name": "Warfarin", "strength": "5 mg", "how_often": "daily", "status": "on_hold", "as_needed": False,
                   "evidence": ""},
                  {"name": "Metformin", "strength": "500 mg", "how_often": "twice daily", "status": "taking",
                   "as_needed": False, "evidence": ""}],
    "conditions": [{"name": "asthma", "certainty": "history", "evidence": ""}],
    "procedures": [{"name": "colonoscopy", "date": "", "evidence": ""}],
}


async def test_from_a_picture_high_stakes_kinds_need_their_own_tick(vault, jane, tmp_path):
    from imp_helpers import GEN, needs_vision  # noqa: F401

    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=PHOTO_ANSWER)), [])
    await q.start()
    try:
        await q.submit_path(GEN / "images" / "phone_photo_lab_report.jpg", member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    recs = {(r.kind, r.title): r for r in records(vault, jane.id)}
    reason = lambda k, t: recs[(k, t)].detail.get("review_reason") or ""  # noqa: E731
    assert "condition Jane had" in reason("condition", "asthma")
    assert "paused for now" in reason("medication", "Warfarin")
    assert "operation or procedure" in reason("procedure", "Colonoscopy")
    assert "MEDIKA thinks" not in reason("medication", "Metformin")  # plainly taking: no extra tick


def test_two_column_name_blocks_are_labelled_names():
    """Web on the real model: "Patient   Elena Rivera" (a label, a wide gap, the name) was
    missed, so MEDIKA asked "This page gives a birth date … Is it Elena Rivera's?"."""
    h = labtext.parse_header("Northside Clinical Laboratory\nPatient   Elena Rivera\nDate of birth   05/02/1988\n")
    assert h.patient == "Elena Rivera" and h.birth_date == "1988-05-02"
    assert labtext.parse_header("PATIENT MEDICATION PROFILE\nPrinted 11/02/2026\n").patient is None
    assert labtext.parse_header("Test Name   Result\nGlucose   92\n").patient is None


def test_a_bare_date_field_dates_the_page():
    """Web: a medicine list printing "Date   12/03/2026" was filed under "No date read"."""
    h = labtext.parse_header("Patient   Elena Rivera\nDate of birth   05/02/1988\nDate   12/03/2026\n")
    assert h.reported == "2026-12-03" and h.birth_date == "1988-05-02"
    assert labtext.parse_header("Date of birth   05/02/1988\n").reported is None
