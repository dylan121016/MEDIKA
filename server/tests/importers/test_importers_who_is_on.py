"""who_is_on: who a picture names, for brain's chat attachments (no model, never raises)."""

from __future__ import annotations

import time

from imp_helpers import GEN, needs_vision

from medika.importers.image import who_is_on


def _page(tmp_path, lines, name="page.png", rotate=0):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1300, 900), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(lines):
        for j, part in enumerate(line.split("   ")):  # "Label   value": two columns, as printed
            d.text((70 + j * 420, 70 + i * 80), part, fill="black", font=font)
    if rotate:
        img = img.rotate(rotate, expand=True)
    p = tmp_path / name
    img.save(p)
    return p


@needs_vision
def test_a_named_page(tmp_path):
    p = _page(tmp_path, ["Northside Clinical Laboratory", "Patient   Jane Q Doe", "Date of birth   03/09/1984",
                         "Sex   Female", "Glucose   92 mg/dL   65-99"])
    t0 = time.monotonic()
    hint, has_text = who_is_on(p)
    assert time.monotonic() - t0 < 3.0  # about a second on this Mac
    assert has_text and hint.name == "Jane Q Doe" and hint.birth_date == "1984-03-09" and hint.sex == "female"
    hint2, _ = who_is_on(p.read_bytes())  # bytes work the same
    assert hint2.name == "Jane Q Doe"


@needs_vision
def test_a_named_page_photographed_sideways(tmp_path):
    p = _page(tmp_path, ["Riverside Clinic letter", "Patient: Marta Hollis", "DOB: 02/11/1979",
                         "Please book a follow-up visit."], rotate=90)
    hint, has_text = who_is_on(p)
    assert has_text and hint is not None and hint.name == "Marta Hollis"


@needs_vision
def test_an_unnamed_page(tmp_path):
    p = _page(tmp_path, ["Maple Grove Clinic", "Your blood pressure today was a little high.",
                         "Please check it again at home this week.", "Bring the readings to your next visit."])
    hint, has_text = who_is_on(p)
    assert has_text and (hint is None or (hint.name is None and hint.birth_date is None))


@needs_vision
def test_a_photo_with_no_document_text():
    assert who_is_on(GEN / "images" / "skin_photo.jpg") == (None, False)


def test_never_raises():
    assert who_is_on(b"not a picture") == (None, False)
    assert who_is_on("/nonexistent/file.jpg") == (None, False)
