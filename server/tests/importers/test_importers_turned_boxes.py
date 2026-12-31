"""QA's final pass: a turned photo showed sideways in review and its highlight frame landed on
empty space. The preview (/api/files/{id}/preview) is the upright page; items carry no
rotation; `detail.box` is normalised on that upright preview. Tested with real turned photos."""

from __future__ import annotations

import io

import pytest
from imp_helpers import needs_vision, records

from medika.importers import build_import_queue
from medika.testing import FakeModelClient, FakeModelManager

VALUE_XY = (760, 520)  # where "5.4" is printed on the upright page (pixels)
SIZE = (1240, 1600)


def _page():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", SIZE, "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 38)
    except OSError:
        font = ImageFont.load_default()
    lines = [("Brookhaven Medical Center - Results", (80, 120)), ("Patient   Harriet Osei", (80, 200)),
             ("Collected   11/30/2026", (80, 270)), ("Test", (80, 440)), ("Result", (760, 440)),
             ("Potassium", (80, 520)), ("5.4", VALUE_XY), ("Sodium", (80, 600)), ("139", (760, 600)),
             ("Chloride", (80, 680)), ("101", (760, 680))]
    for text, xy in lines:
        d.text(xy, text, fill="black", font=font)
    return img


READ = {"document_type": "lab_report", "title": "Results", "summary": "", "date": "2026-11-30",
        "patient_name": "", "patient_evidence": "", "procedures": [], "symptoms_or_reasons": [],
        "results": [{"name": "Potassium", "value": "5.4", "unit": "mmol/L", "reference_range": "", "date": "",
                     "evidence": "Potassium 5.4", "specimen": "blood"}],
        "medicines": [], "conditions": [], "vaccinations": [], "allergies": []}


@needs_vision
@pytest.mark.parametrize("turn", [90, 180, 270])
async def test_the_box_lands_on_the_value_in_the_upright_preview(vault, tmp_path, turn):
    from PIL import Image

    from medika.contracts import MemberCreate

    harriet = vault.create_member(MemberCreate(name="Harriet Osei"))
    p = tmp_path / f"turned{turn}.jpg"
    _page().rotate(turn, expand=True).save(p, "JPEG", quality=92)  # really turned, no EXIF
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ)), [])
    await q.start()
    try:
        [row] = await q.submit_path(p, member_id=harriet.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    items = records(vault, harriet.id, import_id=row.id)
    k = next(r for r in items if r.kind == "lab" and r.value_num == 5.4)
    assert "rotate" not in k.detail  # nothing for the page to turn
    preview = Image.open(io.BytesIO(b"".join(vault.iter_preview(row.file_id))))
    assert (preview.width < preview.height) == (SIZE[0] < SIZE[1])  # the preview is upright
    x, y, w, h = k.detail["box"]
    cx, cy = (x + w / 2) * preview.width, (y + h / 2) * preview.height
    vx, vy = VALUE_XY[0] / SIZE[0] * preview.width, VALUE_XY[1] / SIZE[1] * preview.height
    assert abs(cx - (vx + 0.02 * preview.width)) < 0.08 * preview.width, (turn, k.detail["box"])
    assert abs(cy - (vy + 0.012 * preview.height)) < 0.03 * preview.height, (turn, k.detail["box"])
    # and the pixels under the box are the printed value (dark), not empty page
    crop = preview.convert("L").crop((int(x * preview.width), int(y * preview.height),
                                      int((x + w) * preview.width), int((y + h) * preview.height)))
    assert crop.getextrema()[0] < 100


# The first pass's text of web's photo turned 90° (pixels turned, no EXIF), read sideways:
# the label column became one line, so "Patient   Date of birth …" gave the name "Date of birth".
SIDEWAYS = ("Reference range   15 - 150   12.0 - 15.5   30 - 100\nUnits   ng/mL   g/dL\nFlag\n"
            "Northside Clinical Laboratory   Elena Rivera   05/02/1988   Female   12/01/2026 08:10\n"
            "Patient   Date of birth Sex   Collected   Reported   Ordered by   Results   Test   Ferritin\n")


def test_a_label_is_never_a_name():
    from medika.importers import labtext

    assert labtext.parse_header(SIDEWAYS).patient is None
    for label in ("Date of birth", "DOB", "Sex", "Collected", "Ordered by", "Patient", "Name", "Date of birth Sex"):
        assert labtext.parse_header(f"Patient   {label}\n").patient is None, label
    assert labtext.parse_header("Patient   Elena Rivera\nDate of birth   05/02/1988\n").patient == "Elena Rivera"


def _two_column_page():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", SIZE, "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 38)
    except OSError:
        font = ImageFont.load_default()
    rows = [("Patient", "Elena Rivera"), ("Date of birth", "05/02/1988"), ("Sex", "Female"),
            ("Collected", "12/01/2026 08:10"), ("Ordered by", "Dr. Priya Shah")]
    d.text((80, 100), "Northside Clinical Laboratory", fill="black", font=font)
    for i, (label, value) in enumerate(rows):
        d.text((80, 220 + i * 70), label, fill="black", font=font)
        d.text((520, 220 + i * 70), value, fill="black", font=font)
    for i, (t, v) in enumerate([("Ferritin", "52"), ("Hemoglobin", "13.4"), ("TSH", "4.9")]):
        d.text((80, 700 + i * 70), t, fill="black", font=font)
        d.text((520, 700 + i * 70), v, fill="black", font=font)
    return img


@needs_vision
@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_first_pass_names_the_patient_on_a_turned_photo(tmp_path, turn):
    from pathlib import Path

    from medika.importers.image import ImageImporter

    p = tmp_path / f"two-col-{turn}.jpg"
    (_two_column_page().rotate(turn, expand=True) if turn else _two_column_page()).save(p, "JPEG", quality=92)
    hint = ImageImporter().identify(Path(p))
    assert hint is not None and hint.name == "Elena Rivera" and hint.birth_date == "1988-05-02", (turn, hint)
