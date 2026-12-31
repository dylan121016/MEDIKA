"""QA pass 5: a careful read that raises must end honestly (the flagged first glance, or a
failed row with "try again"), never a green tick; and every importer module imports and
reads a tiny picture with a fake model, so a NameError can never pass the suite again."""

from __future__ import annotations

import importlib
import logging
import pkgutil
import time

import pytest
from imp_helpers import GEN, needs_vision, records
from test_importers_api import _wait

from medika.testing import FakeModelClient, FakeModelManager


class Exploding(FakeModelClient):
    async def chat(self, messages, **kw):
        raise RuntimeError("the careful read broke")


@pytest.fixture
def fake_models():
    return FakeModelManager(clerk=Exploding(role="clerk"))


def _letter_photo(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1400, 900), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(["Maple Grove Clinic", "Dear Jane, thank you for coming in today.",
                              "We talked about your sleep and your walking plan.",
                              "Please book a follow-up visit in three months.", "Best wishes, Dr. Lee"]):
        d.text((80, 80 + i * 90), line, fill="black", font=font)
    p = tmp_path / "letter.png"
    img.save(p)
    return p


def _member(client):
    return client.post("/api/members", json={"name": "Jane Doe", "birth_date": "1984-03-09", "sex": "female"}).json()


def _settle(client, imp_id, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        row = client.get(f"/api/imports/{imp_id}").json()
        if row["status"] in ("needs_review", "done", "failed"):
            return row
        time.sleep(0.1)
    return client.get(f"/api/imports/{imp_id}").json()


def _upload(client, member, path, mime):
    with open(path, "rb") as f:
        [imp] = client.post("/api/imports", files=[("files[]", (path.name, f, mime))],
                            data={"member_id": member["id"]}).json()
    _wait(client, [imp["id"]])
    return _settle(client, imp["id"])


@needs_vision
def test_a_failed_read_with_nothing_to_offer_says_so_and_can_be_retried(client, tmp_path, caplog):
    caplog.set_level(logging.ERROR)
    member = _member(client)
    row = _upload(client, member, _letter_photo(tmp_path), "image/png")
    assert row["status"] == "failed", row
    assert row["message"] == ("MEDIKA could not read the picture carefully. Nothing was added from it. "
                              "You can try again.")
    assert "check each item" not in row["message"]
    assert any("model read of" in r.getMessage() and r.exc_info for r in caplog.records)  # traceback logged
    r = client.post(f"/api/imports/{row['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"


@needs_vision
def test_a_failed_read_offers_the_flagged_first_glance(client):
    member = _member(client)
    row = _upload(client, member, GEN / "pdf" / "scanned_lab_report.pdf", "application/pdf")
    assert row["status"] == "needs_review" and row["needs"] == "review"
    assert row["message"].startswith("MEDIKA could not read the picture carefully. Check every line")
    items = client.get("/api/records", params={"import_id": row["id"], "reviewed": "false"}).json()["items"]
    read = [i for i in items if i["kind"] != "document"]
    assert read and all("simple text reader" in i["detail"]["review_reason"] for i in read)


def test_every_importer_module_imports():
    import medika.importers as pkg

    for m in pkgutil.iter_modules(pkg.__path__):
        importlib.import_module(f"medika.importers.{m.name}")


READ = {"document_type": "letter", "title": "Letter", "summary": "A clinic letter.", "date": "",
        "results": [], "medicines": [], "conditions": [], "vaccinations": [], "allergies": [], "procedures": [],
        "symptoms_or_reasons": [], "patient_name": "", "patient_evidence": ""}


@needs_vision
async def test_the_careful_read_runs_end_to_end_on_a_tiny_picture(vault, jane, tmp_path, caplog):
    from medika.importers import build_import_queue

    caplog.set_level(logging.ERROR)
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ)), [])
    await q.start()
    try:
        [row] = await q.submit_path(_letter_photo(tmp_path), member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
        row = vault.get_import(row.id)
    finally:
        await q.aclose()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], [r.getMessage() for r in caplog.records]
    doc = next(r for r in records(vault, jane.id, import_id=row.id) if r.kind == "document")
    assert doc.detail["reading"] == "done" and row.status == "done"
