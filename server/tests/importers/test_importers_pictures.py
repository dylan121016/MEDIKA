"""L11: photos and scans are read by the main helper looking at the picture, with the OCR
text as a cross-check, and code checks on the answer (specialists' six problems)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from imp_helpers import needs_vision, records

from medika.contracts import MemberCreate
from medika.importers import build_import_queue
from medika.testing import FakeModelClient, FakeModelManager

MAKE = Path(__file__).resolve().parents[1] / "specialists" / "document_reader" / "make_docs.py"


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    out = tmp_path_factory.mktemp("docs")
    subprocess.run([sys.executable, "-P", str(MAKE), str(out)], check=True, capture_output=True, timeout=600)
    return out


GLARE_ANSWER = {
    "document_type": "lab_report", "title": "Blood test results", "date": "2026-11-03",
    "summary": "A blood test. One liver value is a little high.",
    "results": [
        {"name": "Test", "value": "Result", "unit": "", "reference_range": ""},            # header
        {"name": "AST", "value": "38", "unit": "U/L", "reference_range": "0-40"},          # under the glare
        {"name": "ALT", "value": "52", "unit": "U/L", "reference_range": "0-44"},
        {"name": "Metformin", "value": "500", "unit": "mg", "reference_range": ""},        # a medicine
        {"name": "Influenza", "value": "Fluzone HD", "unit": "", "reference_range": ""},  # a vaccine
        {"name": "Sodium", "value": "1380", "unit": "mmol/L", "reference_range": "135-145"},  # misread x10
    ],
    "medicines": [{"name": "Petra Lindqvist", "strength": "", "how_often": ""},             # the person
                  {"name": "Mesa Verde Medical Group - Chemistry", "strength": "", "how_often": ""},
                  {"name": "Ferritin", "strength": "", "how_often": ""}],                  # a test
    "conditions": ["QTY: 30", "Shingrix", "Hypertension"],
    "vaccinations": [{"name": "Shingrix", "date": "2025-01-02"}],
}


@needs_vision
async def test_picture_is_read_with_checks(vault, docs):
    me = vault.create_member(MemberCreate(name="Petra Lindqvist", birth_date="1980-12-02"))
    client = FakeModelClient(role="clerk", json_response=GLARE_ANSWER)
    q = build_import_queue(vault, FakeModelManager(clerk=client), [])
    await q.start()
    try:
        [row] = await q.submit_path(docs / "08_glare_cutoff.jpg", member_id=me.id)
        await q.drain()
        await q.run_model_batch()
        await q.drain()
    finally:
        await q.aclose()
    picture_calls = [c for c in client.calls if c["json_schema"] and c["images"]]
    assert picture_calls, "the model was given the picture"
    assert "Text reader" in picture_calls[0]["messages"][-1].content  # OCR text alongside
    recs = records(vault, me.id, import_id=row.id)
    by = {(r.kind, r.title): r for r in recs}
    labs = {r.title: r for r in recs if r.kind == "lab"}
    ast = next(r for t, r in labs.items() if t.startswith("AST"))
    assert ast.value_num == 38 and ast.held
    assert "130" in ast.detail["review_reason"]  # what OCR saw, shown as the reason
    assert not any(r.value_num == 130 for r in labs.values())  # the OCR misread is gone
    assert all(r.held for r in recs if r.kind != "document")  # everything from a picture waits
    assert ("medication", "Metformin") in by and not any("Metformin" in t for t in labs)
    assert any(k == "immunization" for k, _ in by)
    sodium = next(r for t, r in labs.items() if t.startswith("Sodium"))
    assert "138" in sodium.detail["review_reason"]  # the picture said 1380, OCR 138: shown
    titles = " ".join(t for _, t in by)
    for junk in ("Test", "Petra", "Mesa Verde", "QTY", "Ferritin"):
        assert junk not in titles, junk
    conditions = {t for k, t in by if k == "condition"}
    assert conditions == {"Hypertension"}


@needs_vision
async def test_without_a_model_a_picture_says_lines_may_be_missing(queue, vault, docs):
    me = vault.create_member(MemberCreate(name="Gideon Mbeki"))
    [row] = await queue.submit_path(docs / "09_letter_prose.jpg", member_id=me.id)
    await queue.drain()
    row = vault.get_import(row.id)
    assert "may be missing" in row.message


async def test_text_documents_refile_medicines_and_vaccines(vault, tmp_path):
    me = vault.create_member(MemberCreate(name="Daniela Frost"))
    answer = {"document_type": "medicine_list", "title": "Medicine list", "summary": "A list.",
              "results": [{"name": "Lisinopril", "value": "10", "unit": "mg", "reference_range": ""},
                          {"name": "Zinc", "value": "88", "unit": "ug/dL", "reference_range": "60-120"}],
              "medicines": [], "conditions": [], "vaccinations": [{"name": "Tdap", "date": "2024-05-01"}]}
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=answer)), [])
    await q.start()
    try:
        p = tmp_path / "list.txt"
        p.write_text("Blue Button\nShe takes lisinopril, 10 mg once a day. Her zinc was 88 ug/dL, "
                     "normal being 60 to 120. Tdap was given on 05/01/2024.\n")
        [row] = await q.submit_path(p, member_id=me.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    recs = records(vault, me.id)
    assert {r.title for r in recs if r.kind == "medication"} == {"Lisinopril"}
    assert {r.title for r in recs if r.kind == "lab"} == {"Zinc"}
    assert any(r.kind == "immunization" for r in recs)


def test_a_string_results_count_never_crashes():
    import asyncio

    from medika.contracts import RecordQuery
    from medika.importers import clerk

    class V:
        def list_records(self, q: RecordQuery):
            from types import SimpleNamespace
            return SimpleNamespace(items=[SimpleNamespace(id="d", detail={"reading": "pending", "results": "None"},
                                                          file_id=None, occurred_at=None, title="x")], next_cursor=None)

        def file_text(self, fid):
            return ""

        def update_record(self, *a):
            return None

    from medika.importers.base import JobContext

    ctx = JobContext(import_id="i", path=Path("."), member_id=None, source="text", vault=V())
    assert asyncio.run(clerk.read_document(ctx, FakeModelClient())) is False
