"""Original pages, including protected, rotated and partially empty reports."""
import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from medika.api import records
from medika.contracts import MemberCreate, RecordIn
from medika.db.demo import _pdf_bytes
from medika.importers import labtext, pdf, pdf_pages

LINE = "Ferritin   38   ng/mL   15 - 150"
KEY = "private Ω test"


def make_pdf(password=None, rotated=False, repeat=False):
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=800)
    lines = [("h1", "Blood tests"), ("", LINE)]
    if repeat:
        lines.append(("", LINE))
    page = writer.add_page(PdfReader(io.BytesIO(_pdf_bytes(lines))).pages[0])
    if rotated:
        page.rotate(90)
    if password:
        writer.encrypt(password, algorithm="AES-256")
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


@pytest.fixture
def saved(app):
    vault = app.state.services.vault
    member = vault.create_member(MemberCreate(name="Jamie Example"))

    def add(data):
        file = vault.add_file(data, original_name="Results.pdf", mime="application/pdf")
        vault.upsert_record(RecordIn(member_id=member.id, kind="document", title="Results",
                                     file_id=file.id, source="pdf"))
        return f"/api/files/{file.id}/page"

    return vault, member.id, add


@pytest.mark.parametrize("rotated", [False, True])
def test_numbered_render_can_only_mark_the_matching_line(client, saved, rotated):
    _, _, add = saved
    url = add(make_pdf(rotated=rotated))
    first = client.post(url, json={"page": 1, "line": LINE})
    assert first.status_code == 200 and first.headers["X-MEDIKA-Pages"] == "2"
    assert "X-MEDIKA-Mark" not in first.headers
    second = client.post(url, json={"page": 2, "line": LINE})
    assert second.status_code == 200 and second.content != first.content
    assert second.headers["Content-Type"] == "image/png" and "no-store" in second.headers["Cache-Control"]
    image = Image.open(io.BytesIO(second.content))
    assert (image.width > image.height) == rotated
    x, y, w, h = map(float, second.headers["X-MEDIKA-Mark"].split(","))
    assert 0 <= x < x + w <= 1 and 0 <= y < y + h <= 1 and (h > w) == rotated
    hit = image.crop((x * image.width, y * image.height, (x + w) * image.width, (y + h) * image.height))
    assert hit.getextrema()[0][0] < 50  # the marked area actually contains ink
    duplicate = client.post(add(make_pdf(repeat=True)), json={"page": 2, "line": LINE})
    assert duplicate.status_code == 200 and "X-MEDIKA-Mark" not in duplicate.headers


def test_password_is_request_scoped_and_never_echoed(saved, client):
    _, _, add = saved
    url = add(make_pdf(password=KEY))
    for secret in (None, "not correct"):
        response = client.post(url, json={"page": 2, "password": secret})
        assert response.status_code == 400 and response.json()["error"]["code"] == "needs_password"
        assert not secret or secret not in response.text
    assert client.post(url, json={"page": 2, "password": KEY}).status_code == 200
    assert client.post(url, json={"page": 2}).status_code == 400
    for secret in (KEY * 110, KEY + "\0"):
        response = client.post(url, json={"page": 2, "password": secret})
        assert 400 <= response.status_code < 500 and KEY not in response.text


def test_no_render_on_locked_or_changed_session(saved, client, monkeypatch):
    vault, mid, add = saved
    url = add(make_pdf(password=KEY))
    vault.set_lock(mid, "2468")
    assert client.post(url, json={"page": 1}).status_code == 423
    vault.unlock(mid, "2468")
    render = pdf_pages.render_png

    def while_open(*args):
        value = render(*args)
        vault.lock_again(mid)
        vault.unlock(mid, "2468")
        return value

    monkeypatch.setattr(pdf_pages, "render_png", while_open)
    assert client.post(url, json={"page": 2, "password": KEY}).status_code == 423


def test_page_request_is_strict_and_size_bounded(saved, client, monkeypatch):
    _, _, add = saved
    url = add(make_pdf())
    for page in (False, True, 0, -1, "2", 1.25, 3, 2**42):
        assert 400 <= client.post(url, json={"page": page}).status_code < 500
    for data in (b"Not a document", b"%PDF-failed"):
        assert client.post(add(data), json={"page": 1}).status_code == 400
    monkeypatch.setattr(records, "_PAGE_MAX_BYTES", 32)
    assert client.post(url, json={"page": 1}).status_code == 400


def test_tall_page_and_parallel_imports_are_bounded():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100000)
    buf = io.BytesIO()
    writer.write(buf)
    normal = make_pdf()

    def view(i):
        if i % 2:
            return pdf.render_preview(buf.getvalue())
        return pdf_pages.render_png(normal, 2, None, LINE)[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        images = list(pool.map(view, range(8)))
    assert len(set(images)) == 2
    assert all(max(Image.open(io.BytesIO(data)).size) <= 3200 for data in images)


def test_report_layout_keeps_page_breaks_and_does_not_borrow_the_next_pages_range():
    text = "\f\nBlood panel\nGlucose    90    mg/dL\n\f\nReference range: 12-50\n" + LINE
    rows = labtext.parse_rows(text)
    assert [row.page for row in rows] == [2, 3]
    assert rows[0].low is None
    drafts = labtext.drafts_from(labtext.parse_report(text), confidence=0.95)
    assert [d.detail["source_page"] for d in drafts] == [2, 3]


@pytest.mark.parametrize("result, bounds, expected, lo, hi", [
    (".5", ".4 - 1.5", .5, .4, 1.5),
    (",5", ",4 - 1,5", .5, .4, 1.5),
    ("1,35", "0,4 - 1,5", 1.35, .4, 1.5),
    ("•.05", "<.5", .05, None, .5),
    ("0.055", ".005 - .050", .055, .005, .05),
])
def test_decimal_marks_are_never_stripped_from_the_result_or_range(result, bounds, expected, lo, hi):
    row, = labtext.parse_rows(f"Creatinine    {result}    mg/dL    {bounds}")
    assert (row.value_num, row.low, row.high) == (expected, lo, hi)


@pytest.mark.parametrize("result", ["<.5", "≤.5", ">=.05", ">0.01"])
def test_censored_values_and_combined_unit_cells(result):
    row, = labtext.parse_rows(f"CRP   {result} mg/L   <.5")
    assert row.value_num is None and row.value_text == result
    assert row.high == .5 and row.unit == "mg/L"
    normal, = labtext.parse_rows("Ferritin   38 ng/mL   15 - 150")
    assert normal.value_num == 38 and normal.unit == "ng/mL"


def test_ambiguous_separators_wait_for_a_person():
    doc = labtext.parse_report("Creatinine   1,235   mg/dL   0.4 - 1.5")
    result, = labtext.drafts_from(doc, confidence=.95)
    assert result.held and result.value_num is None and result.value_text == "1,235"
    assert result.detail["review_reason"]


@pytest.mark.parametrize("lean", [False, True])
def test_sample_report_every_line_round_trips_and_highlights_on_its_own_page(lean, monkeypatch):
    import sys
    from datetime import date

    from medika.db import demo_report

    if lean:
        monkeypatch.setitem(sys.modules, "reportlab.pdfgen.canvas", None)
    data, _ = demo_report.report("Riverside Clinical Lab", date(1984, 7, 24), date(2025, 11, 27), _pdf_bytes)
    parsed = labtext.parse_report(pdf.quick_text(data))
    assert parsed.header.patient == "Daniel Rivera" and parsed.header.collected == "2025-11-27"
    assert len(parsed.rows) == len(demo_report.EVIDENCE) == 8
    for page, (_, rows) in enumerate(demo_report.PANELS, 1):
        for key, title, value, unit, interval, flag in rows:
            row, = [r for r in parsed.rows if r.name == title]
            assert (row.value_num, row.unit, row.flag, row.page) == (float(value), unit, flag.lower() or None, page)
            evidence = demo_report.EVIDENCE[key]
            assert evidence["source_page"] == page and interval in evidence["evidence"]
            _, count, mark = pdf_pages.render_png(data, page, None, evidence["evidence"])
            assert count == 2 and mark and all(0 <= x <= 1 for x in mark)
