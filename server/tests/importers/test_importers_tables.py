"""The page reader (medika-docread) as structure: lookup, fallbacks, rows, and what the read
does with them (D177). A fake helper stands in for the real one."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from imp_helpers import GEN, needs_vision, records

from medika.importers import build_import_queue, tables
from medika.testing import FakeModelClient, FakeModelManager

# boxes below the page, where no real text is, so the cells keep their own text
PAGE = {"ok": True, "paragraphs": [], "lists": [], "tables": [{"cells": [
    {"row": 0, "col": 0, "text": "Test", "bbox": [0.05, 1.20, 0.25, 0.05]},
    {"row": 0, "col": 1, "text": "06/10/2026", "bbox": [0.30, 1.20, 0.15, 0.05]},
    {"row": 0, "col": 2, "text": "11/09/2026", "bbox": [0.45, 1.20, 0.15, 0.05]},
    {"row": 0, "col": 3, "text": "Range", "bbox": [0.60, 1.20, 0.15, 0.05]},
    {"row": 1, "col": 0, "text": "GLUCOSE", "bbox": [0.05, 1.25, 0.25, 0.05]},
    {"row": 1, "col": 1, "text": "88", "bbox": [0.30, 1.25, 0.15, 0.05]},
    {"row": 1, "col": 2, "text": "92", "bbox": [0.45, 1.25, 0.15, 0.05]},
    {"row": 1, "col": 3, "text": "65-99", "bbox": [0.60, 1.25, 0.15, 0.05]},
]}]}
BANDS = {"ok": True, "tables": [{"cells": [
    {"row": 0, "col": 0, "text": "", "bbox": [0, 0, 0, 0]},
    {"row": 1, "col": 0, "text": "Test", "bbox": [0.0, 0.5, 0.2, 0.05]},
    {"row": 1, "col": 1, "text": "Men", "bbox": [0.2, 0.5, 0.2, 0.05]},
    {"row": 1, "col": 2, "text": "Women", "bbox": [0.4, 0.5, 0.2, 0.05]},
    {"row": 1, "col": 3, "text": "Children under 12", "bbox": [0.6, 0.5, 0.2, 0.05]},
    {"row": 2, "col": 0, "text": "Hemoglobin", "bbox": [0.0, 0.55, 0.2, 0.05]},
    {"row": 2, "col": 1, "text": "13.5-17.5", "bbox": [0.2, 0.55, 0.2, 0.05]},
    {"row": 2, "col": 2, "text": "12.0-15.5", "bbox": [0.4, 0.55, 0.2, 0.05]},
    {"row": 2, "col": 3, "text": "11.5-14.5", "bbox": [0.6, 0.55, 0.2, 0.05]},
]}]}


def _fake(tmp_path, mode: str, page: dict) -> str:
    exe = tmp_path / "medika-docread"
    exe.write_text(f"""#!{sys.executable}
import sys, json, time
mode = {mode!r}
if mode == "old":
    sys.exit(3)
first = True
for line in sys.stdin:
    if mode == "hang":
        time.sleep(60)
    if mode == "slowstart" and first:
        time.sleep(1.5)  # Vision loading
    first = False
    print(json.dumps({page!r}), flush=True)
""")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return str(exe)


@pytest.fixture(autouse=True)
def _fresh():
    tables.close()
    tables._unavailable = False
    yield
    tables.close()
    tables._unavailable = False


def test_lookup_order(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    monkeypatch.delenv("MEDIKA_DOCREAD", raising=False)
    monkeypatch.setenv("MEDIKA_HOME", str(home))
    assert tables.locate() is None  # no helper: today's reader
    fallback = _fake(home / "bin", "ok", PAGE)
    assert tables.locate() == fallback
    env = _fake(tmp_path, "ok", PAGE)
    monkeypatch.setenv("MEDIKA_DOCREAD", env)
    assert tables.locate() == env


def test_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "old", PAGE))
    assert tables.read_page(b"png") is None and tables._unavailable  # macOS before 26: off for the run
    tables._unavailable = False
    (tmp_path / "h").mkdir()
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path / "h", "hang", PAGE))
    assert tables.read_page(b"png", timeout=0.5) is None  # too slow: this page as before
    (tmp_path / "o").mkdir()
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path / "o", "ok", PAGE))
    assert tables.read_page(b"png")["tables"]


def test_rows_columns_and_bands():
    rows = tables.rows_from(PAGE, [("GLUCOSE", (0.06, 1.255, 0.1, 0.04))])
    [r] = rows
    assert r.label == "GLUCOSE" and [c.header for c in r.cells] == ["06/10/2026", "11/09/2026", "Range"]
    cell = tables.value_cell(r, "92")
    assert tables.row_date(r, cell) == "11/09/2026" and tables.range_cell(r).text == "65-99"
    band = tables.rows_from(BANDS, [])
    assert band[0].band  # the header row is the first row of words, not row 0
    assert tables.band_text(band, "Hemoglobin") == "Men: 13.5-17.5 / Women: 12.0-15.5 / Children under 12: 11.5-14.5"
    # Vision's characters win when they differ; the layout's spacing when they agree
    assert tables._reread("IDL cholesterol", (0, 0, 1, 1), [("LDL cholesterol", (0.1, 0.1, 0.5, 0.5))]) == "LDL cholesterol"
    assert tables._reread("162", (0, 0, 1, 1), [("1", (0.1, 0.1, 0.1, 0.5)), ("62", (0.3, 0.1, 0.2, 0.5))]) == "162"


READ = {"document_type": "lab_report", "title": "Lab results", "summary": "", "date": "",
        "results": [{"name": "Glucose", "value": "92", "unit": "mg/dL", "reference_range": "70-140",
                     "date": "2026-06-10", "evidence": "GLUCOSE 88 92", "specimen": "blood"}],
        "medicines": [], "conditions": [], "vaccinations": [], "allergies": [], "procedures": [],
        "symptoms_or_reasons": []}


@needs_vision
async def test_the_row_decides_date_range_and_box(vault, jane, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "ok", PAGE))
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=READ)), [])
    await q.start()
    try:
        [row] = await q.submit_path(GEN / "pdf" / "scanned_lab_report.pdf", member_id=jane.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    glucose = next(r for r in records(vault, jane.id, import_id=row.id, kinds=["lab"]) if r.title == "Glucose"
                   and r.value_num == 92)
    assert glucose.occurred_at[:10] == "2026-11-09"  # its column's date, not the model's
    assert (glucose.ref_low, glucose.ref_high) == (65, 99) and glucose.detail["range_from"] == "range column"
    assert glucose.detail["box"] == [0.45, 1.25, 0.15, 0.05]
    doc = next(r for r in records(vault, jane.id, import_id=row.id) if r.kind == "document")
    assert doc.detail["layout"] == ["used"]  # per page: whether the layout was used


# ---- recorded page-reader and Vision output for a spread of layouts (synthetic documents from
# the nine, blind and blind2 sets; not the sealed sets)
CACHED = json.loads((Path(__file__).parent / "data" / "docread_pages.json").read_text())


def _rows(stem):
    v = CACHED[stem]
    return tables.rows_from(v["docread"], [(t, tuple(b)) for t, b in v["vision"]])


def test_fax_header_is_not_row_0_and_vision_fixes_letters():
    rows = _rows("06_fax_lab")
    assert [r.label for r in rows][:2] == ["Total cholesterol", "LDL cholesterol"]  # the layout read "IDL"
    row, cell = tables.bind(rows, "LDL cholesterol", "162")
    assert cell.header == "RESULT" and cell.text == "162"
    assert tables.range_cell(row).text == "<100"


def test_skewed_photo_keeps_each_row_its_own():
    rows = _rows("01_phone_lab_skewed")
    assert [r.label for r in rows] == ["Hemoglobin", "WBC", "Platelets", "Glucose", "Creatinine", "Potassium"]
    assert tables.bind(rows, "Glucose", "112")[1].header == "Result"
    assert tables.bind(rows, "Glucose", "254") == (None, None)  # Platelets' value never binds to Glucose


def test_date_columns_bind_each_value_to_its_date():
    rows = _rows("c01_cumulative_labs")
    for value, date in (("1.1", "06/10/2026"), ("1.4", "09/02/2026"), ("1.7", "11/30/2026")):
        row, cell = tables.bind(rows, "Creatinine", value)
        assert tables.row_date(row, cell) == date
    row, _ = tables.bind(rows, "Potassium", "5.0")
    assert tables.range_cell(row).text == "3.5-5.1"


def test_inline_bands_choose_by_age_and_sex():
    from medika.importers.common import choose_range

    rows = _rows("b08_age_sex_ranges")
    row, _ = tables.bind(rows, "Hemoglobin", "13.1")
    rr = choose_range(tables.range_cell(row).text, sex="female", age=12.3)
    assert (rr.low, rr.high, rr.band) == (11.5, 15.5, "Child 6-12 y")


def test_word_results_and_si_units():
    rows = _rows("b05_rotated_urinalysis")
    assert tables.bind(rows, "Nitrite", "Positive")[1].text == "Positive"
    assert tables.bind(rows, "Specific gravity", "1.025")[1] is not None
    rows = _rows("b03_si_units_lab")
    row, cell = tables.bind(rows, "HbA1c", "52")
    assert cell.text.startswith("52") and tables.range_cell(row).text == "20-41"


def test_pages_without_usable_tables_fall_back():
    assert _rows("07_card_layout_lab") == [] and _rows("c07_cbc_diff") == []
    assert _rows("c09_thumb_over_lipids") == []  # the row labels are under a thumb: today's line logic
    assert tables.describe([]) == ""


def test_a_table_that_does_not_hold_the_value_never_decides():
    rows = _rows("06_fax_lab")
    # Vision or the model saw a value the layout does not hold for this test: no binding, so
    # the read uses today's line logic instead of flagging or dropping it
    assert tables.bind(rows, "Total cholesterol", "999") == (None, None)
    assert tables.bind(rows, "Vitamin D", "32") == (None, None)


def test_medicine_tables_are_rows_for_the_model():
    text = tables.describe(_rows("b12_med_reconciliation"))
    assert "- Glipizide | Dose: 5 mg | How often: once daily | Status at discharge: STOP - low sugars" in text


def test_one_long_lived_helper_warmed_before_the_first_page(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "slowstart", PAGE))
    monkeypatch.setattr(tables, "PAGE_SECONDS", 0.5)  # once warm, short
    monkeypatch.setattr(tables, "WARM_SECONDS", 5.0)  # while getting ready, longer
    # cold: the first page waits for the warm-up instead of falling back at the short limit
    page, outcome = tables.read_page_outcome(b"png")
    assert outcome == "used" and page["tables"] and tables.is_warm()
    proc = tables._reader.proc
    for _ in range(3):  # the same process serves every later page, fast
        assert tables.read_page_outcome(b"png")[1] == "used"
    assert tables._reader.proc is proc


def test_warm_up_runs_in_the_background(tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "slowstart", PAGE))
    monkeypatch.setattr(tables, "WARM_SECONDS", 5.0)
    tables.warm()
    assert not tables.is_warm()
    for _ in range(100):
        if tables.is_warm():
            break
        time.sleep(0.05)
    assert tables.is_warm()
    t0 = time.monotonic()
    assert tables.read_page_outcome(b"png")[1] == "used" and time.monotonic() - t0 < 1.0


def test_a_dead_helper_is_restarted(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "ok", PAGE))
    assert tables.read_page_outcome(b"png")[1] == "used"
    tables._reader.proc.kill()
    tables._reader.proc.wait()
    assert tables.read_page_outcome(b"png")[1] == "used"


def test_outcomes_say_why_structure_was_not_used(tmp_path, monkeypatch):
    monkeypatch.delenv("MEDIKA_DOCREAD", raising=False)
    monkeypatch.setenv("MEDIKA_HOME", str(tmp_path))
    assert tables.read_page_outcome(b"png") == (None, "not installed")
    monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "old", PAGE))
    assert tables.read_page_outcome(b"png") == (None, "not available (macOS before 26)")


# ---- dates from the layout (lead, after the fourth sealed set): constructed tables only

def _cell(r, c, text, rs=1, cs=1):
    return {"row": r, "col": c, "text": text, "row_span": rs, "col_span": cs,
            "bbox": [0.1 + 0.15 * c, 1.1 + 0.05 * r, 0.15 * cs, 0.05 * rs]}


def test_structure_never_removes_a_date():
    from medika.importers.clerk import _structure_date

    # no date of its own in the table: the page's date stays
    assert _structure_date(None, "2026-11-20", None, None, [], "2026-11-20")[0] == "2026-11-20"
    # a full date for the row replaces (corrects) today's
    assert _structure_date("09/02/2026", "2026-11-30", None, None, [], "2026-11-30")[0] == "2026-09-02"
    # a day without a year that agrees with today's full date: today's full date
    when, _, _, why = _structure_date("11/20", "2026-11-20", None, None, [], "2026-11-20")
    assert when == "2026-11-20" and not why
    # a day without a year that differs: keep today's date, and ask for a check
    when, _, _, why = _structure_date("11/21", "2026-11-20", None, None, [], "2026-11-20")
    assert when == "2026-11-20" and "11/21" in why[0]


def test_spanning_headers_apply_to_every_column_and_row_they_span():
    page = {"ok": True, "tables": [{"cells": [
        _cell(0, 0, ""), _cell(0, 1, "11/30/2026", cs=2), _cell(0, 3, "06/10/2026", cs=2),
        _cell(1, 0, "Test"), _cell(1, 1, "Result"), _cell(1, 2, "Units"), _cell(1, 3, "Result"), _cell(1, 4, "Units"),
        _cell(2, 0, "Glucose", rs=2), _cell(2, 1, "92"), _cell(2, 2, "mg/dL"), _cell(2, 3, "88"), _cell(2, 4, "mg/dL"),
        _cell(3, 1, "101"), _cell(3, 2, "mg/dL"), _cell(3, 3, "97"), _cell(3, 4, "mg/dL"),
    ]}]}
    rows = tables.rows_from(page, [])
    assert [r.label for r in rows] == ["Glucose", "Glucose"]  # the label spans both rows
    for value, date in (("92", "11/30/2026"), ("88", "06/10/2026"), ("101", "11/30/2026"), ("97", "06/10/2026")):
        row, cell = tables.bind(rows, "Glucose", value)
        assert tables.row_date(row, cell) == date, value
        assert cell.header == "Result"


def test_a_table_with_no_dates_leaves_the_page_date():
    page = {"ok": True, "tables": [{"cells": [
        _cell(0, 0, "Test"), _cell(0, 1, "Result"), _cell(0, 2, "Range"),
        _cell(1, 0, "Sodium"), _cell(1, 1, "140"), _cell(1, 2, "135-146"),
    ]}]}
    row, cell = tables.bind(tables.rows_from(page, []), "Sodium", "140")
    assert tables.row_date(row, cell) is None  # "Collected 11/02/2026" above the table still applies


def test_previous_columns_hold_real_results_on_their_date():
    page = {"ok": True, "tables": [{"cells": [
        _cell(0, 0, "Test"), _cell(0, 1, "Current 11/30/2026"), _cell(0, 2, "Previous 06/10/2026"),
        _cell(0, 3, "Reference range"),
        _cell(1, 0, "HbA1c"), _cell(1, 1, "6.1"), _cell(1, 2, "6.4"), _cell(1, 3, "4.0-5.6"),
    ]}]}
    rows = tables.rows_from(page, [])
    row, cell = tables.bind(rows, "HbA1c", "6.4")
    assert tables.row_date(row, cell) == "06/10/2026" and tables.earlier_column(cell)
    row, cell = tables.bind(rows, "HbA1c", "6.1")
    assert tables.row_date(row, cell) == "11/30/2026" and not tables.earlier_column(cell)
    assert tables.range_cell(row).text == "4.0-5.6"


def test_year_less_rows_and_dates_not_mistaken_for_numbers():
    page = {"ok": True, "tables": [{"cells": [
        _cell(0, 0, "Date"), _cell(0, 1, "Glucose"), _cell(0, 2, "Note"),
        _cell(1, 0, "11/20"), _cell(1, 1, "132"), _cell(1, 2, "before breakfast"),
    ]}]}
    rows = tables.rows_from(page, [])
    assert rows and rows[0].label == "11/20" and tables.row_date(rows[0], rows[0].cells[0]) == "11/20"
    assert not tables.is_date("12.0-15.5") and not tables.is_date("4.0-11.0")


@pytest.fixture(scope="module")
def nine_docs(tmp_path_factory):
    import subprocess

    out = tmp_path_factory.mktemp("nine")
    make = Path(__file__).parents[1] / "specialists" / "document_reader" / "make_docs.py"
    subprocess.run([sys.executable, "-P", str(make), str(out)], check=True, capture_output=True, timeout=600)
    return out


LETTER = {"document_type": "letter", "title": "Letter from nephrology", "summary": "A letter.", "date": "",
          "patient_name": "", "patient_evidence": "", "procedures": [], "symptoms_or_reasons": [],
          "results": [{"name": "Hemoglobin A1c", "value": "7.9", "unit": "%", "reference_range": "", "date": "2026-11",
                       "evidence": "His most recent hemoglobin A1c was 7.9%", "specimen": "blood"},
                      {"name": "eGFR", "value": "52", "unit": "mL/min/1.73m2", "reference_range": "", "date": "",
                       "evidence": "his eGFR was 52 mL/min/1.73m2", "specimen": "blood"}],
          "medicines": [], "conditions": [], "vaccinations": [], "allergies": []}


@needs_vision
@pytest.mark.parametrize("reader", [False, True])
async def test_a_table_free_letter_keeps_its_date_with_the_reader_on_or_off(vault, tmp_path, monkeypatch, reader,
                                                                            nine_docs):
    """QA's final pass: 09_letter_prose with the table reader on lost both results' dates."""
    from medika.contracts import MemberCreate

    photo = nine_docs / "09_letter_prose.jpg"
    if reader:
        monkeypatch.setenv("MEDIKA_DOCREAD", _fake(tmp_path, "ok", CACHED["09_letter_prose"]["docread"]))
    else:
        monkeypatch.delenv("MEDIKA_DOCREAD", raising=False)
        monkeypatch.setenv("MEDIKA_HOME", str(tmp_path))
    me = vault.create_member(MemberCreate(name="Gideon Mbeki"))
    q = build_import_queue(vault, FakeModelManager(clerk=FakeModelClient(role="clerk", json_response=LETTER)), [])
    await q.start()
    try:
        [row] = await q.submit_path(photo, member_id=me.id)
        await q.drain()
        await q.run_model_batch()
    finally:
        await q.aclose()
    labs = records(vault, me.id, kinds=["lab"])
    assert len(labs) == 2 and all((r.occurred_at or "")[:10] == "2026-11-25" for r in labs), \
        [(r.title, r.occurred_at, (r.detail or {}).get("review_reason")) for r in labs]
    assert not any("could not find this date" in ((r.detail or {}).get("review_reason") or "") for r in labs)
    doc = next(r for r in records(vault, me.id) if r.kind == "document")
    assert doc.detail["layout"] == (["used (no table on the page)"] if reader else ["not installed"])
