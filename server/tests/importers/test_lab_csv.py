"""Portable lab tables on the real import queue. No model or network required."""
import pytest
from imp_helpers import records, run

from medika.brain.context import build_context
from medika.contracts import RecordQuery, ReviewRequest
from medika.importers.base import ImportProblem
from medika.importers.labcsv import parse


SHEET = """Test,Result,Units,Collected,Range,Flag,LOINC,Lab,Patient,Date of Birth
"Ferritin, serum",12,ng/mL,2025-01-02,15-150,L,2276-4,North,Ada May,1986-04-23
Ferritin,38,ng/mL,2026-01-02,15-150,N,2276-4,North,Ada May,1986-04-23
Glucose,<5,mmol/L,2026-01-02,,,,North,Ada May,1986-04-23
Urine protein,Not detected,,2026-01-02,,N,,North,Ada May,1986-04-23
"""


def test_names_ranges_and_limits():
    table = parse(SHEET)
    assert table.patient.name == "Ada May" and table.patient.birth_date == "1986-04-23"
    a, b, limit, word = table.rows
    assert a.title == "Ferritin, serum" and a.value_num == 12 and a.flag == "low"
    assert a.code == "2276-4" and a.code_system == "LOINC" and a.provider == "North"
    assert b.ref_low == 15 and b.ref_high == 150 and b.flag == "normal"
    assert limit.value_num is None and limit.value_text == "<5" and limit.unit == "mmol/L"
    assert word.value_num is None and word.value_text == "Not detected"
    assert all(row.held for row in table.rows)


@pytest.mark.parametrize("sep", [";", "\t", ","])
def test_header_aliases_and_offsets(sep):
    text = ("\ufeffComponent|Test Result|Unit of Measure|Specimen Date|Reference Low|Reference High\r\n"
            "Example marker|0.000021|g/L|2026-01-04T22:15:00-08:00|0.000002|0.00031").replace("|", sep)
    row = parse(text).rows[0]
    assert row.occurred_at.startswith("2026-01-04")
    assert row.value_num == 0.000021 and row.ref_low == 0.000002 and row.ref_high == 0.00031


def test_ambiguous_numbers_do_not_silently_turn_into_something_else():
    rows = parse("Test;Value;Unit;Date\nGlucose;5,3;mmol/L;2025-02-01\nMarker;1,300;g/L;").rows
    assert rows[0].value_num == 5.3
    assert rows[1].value_num is None and rows[1].value_text == "1,300" and rows[1].occurred_at is None
    assert rows[1].detail["review_reason"]


@pytest.mark.parametrize("csv,why", [
    ("Test,Result,Date\nA,1,02/03/2026", "YYYY-MM-DD"),
    ("Test,Result,Date\nA,1,2026-02-30", "YYYY-MM-DD"),
    ("Test,Result,Date,Patient\nA,1,2026-01-01,Ada\nB,2,2026-01-02,Ben", "one person"),
    ("Test,Result,Date,Patient ID\nA,1,2026-01-01,34\nB,2,2026-01-02,55", "one person"),
    ("Test,Result,Date\nA,1,2024-01-01\nB,2,2026-01-02,3", "column"),
    ("Test,Result,Value,Unit\nA,1,2,g/L", "column"),
    ("Test,Result,Unit\nA,=1+3,g/L", "formula"),
    ("Test,Result,Unit\nA,1E999,g/L", "number"),
    ("Test,Result,Unit,Low,High\nA,1,g/L,5,2", "range"),
    ("Test,Result,Unit\nA,3,g/L\nB,,g/L", "result"),
])
def test_fail_without_partial_imports(csv, why):
    with pytest.raises(ImportProblem, match=why):
        parse(csv)


def test_not_every_csv_is_a_lab():
    assert parse("Item,Count,Date\nSalad,1,2025-01-01") is None
    assert parse("Name,Value\nfirst,1") is None


async def test_real_queue_review_dedupe_and_profile(queue, vault, jane, tmp_path):
    path = tmp_path / "labs.csv"
    path.write_text("Test,Result,Units,Date,Range,Lab\nFerritin,12,ng/mL,2025-06-09,15-150,North\n"
                    "Ferritin,38,ng/mL,2026-01-04,15-150,North\n")
    [row] = await run(queue, path, jane.id)
    assert row.status == "needs_review" and row.needs == "review", row.message
    assert not vault.lab_series(jane.id) and not build_context(vault, jane.id, "Ferritin").facts
    pending = vault.list_records(RecordQuery(import_id=row.id, held=True)).items
    labs = [r for r in pending if r.kind == "lab"]
    assert len(labs) == 2 and all(r.file_id and r.provider == "North" for r in labs)
    assert {r.detail["csv_row"] for r in labs} == {2, 3}
    ids = [r.id for r in pending]
    done = await queue.review(row.id, ReviewRequest(accept=ids, checked=ids))
    assert done.status == "done"
    assert [p.value for p in vault.lab_series(jane.id)[0].points] == [12, 38]
    [again] = await run(queue, path, jane.id)
    assert again.status == "done"
    assert len(records(vault, jane.id, kinds=["lab"])) == 2


async def test_mixed_people_never_written_even_with_explicit_recipient(queue, vault, jane, tmp_path):
    path = tmp_path / "labs.tsv"
    path.write_text(SHEET.replace("Ada May", "Alex Lee", 1).replace('"Ferritin, serum"', 'Ferritin').replace(",", "\t"))
    [row] = await run(queue, path, jane.id)
    assert row.status == "failed" and "one person" in row.message, row.message
    assert not vault.list_records(RecordQuery(import_id=row.id)).items


async def test_rejected_csv_value_cannot_reappear_in_a_document_excerpt(queue, vault, jane, tmp_path):
    path = tmp_path / "results.tsv"
    path.write_text("Test\tResult\tUnits\tDate\tFlag\nHidden marker\t56371\tng/mL\t2024-10-10\tH\n"
                    "Ferritin\t27\tng/mL\t2026-01-01\t")
    [row] = await run(queue, path, jane.id)
    assert row.needs == "review", row.message
    pending = vault.list_records(RecordQuery(import_id=row.id, held=True)).items
    keep = [r.id for r in pending if r.title != "Hidden marker"]
    drop = [r.id for r in pending if r.title == "Hidden marker"]
    assert len(drop) == 1
    done = await queue.review(row.id, ReviewRequest(accept=keep, reject=drop, checked=keep))
    assert done.status == "done"
    assert not vault.file_text(row.file_id)
    assert "56371" not in build_context(vault, jane.id, "Lab results from a spreadsheet Hidden marker").text
    assert len(vault.lab_series(jane.id)) == 1


async def test_textual_ranges_and_strict_boundaries_are_respected(queue, vault, jane, tmp_path):
    path = tmp_path / "labs.csv"
    path.write_text("Test,Result,Units,Date,Range\nExample,10,g/L,2025-06-09,<10\n"
                    "Glucose,114,mg/dL,2026-01-04,See report for interpretation\n")
    [row] = await run(queue, path, jane.id)
    pending = vault.list_records(RecordQuery(import_id=row.id, held=True)).items
    ids = [r.id for r in pending]
    await queue.review(row.id, ReviewRequest(accept=ids, checked=ids))
    glucose, example = vault.lab_series(jane.id)
    assert example.latest.flag == "high" and example.latest.ref_text == "<10"
    assert glucose.latest.flag is None and glucose.latest.range_source == "record"
    assert glucose.ref_high is None


@pytest.mark.parametrize("status", ["pending", "preliminary", "cancelled", "entered-in-error", "draft"])
def test_unfinished_status_is_not_ignored(status):
    with pytest.raises(ImportProblem, match="result status"):
        parse(f"Test,Result,Units,Result Status\nFerritin,24,ng/mL,{status}")
