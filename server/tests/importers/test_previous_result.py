"""A dated previous-result column may contribute a reading only after review."""
import pytest
from imp_helpers import GEN, records, run

from medika.contracts import ReviewRequest
from medika.importers import labtext

HEADER = "Test   Current Result and Flag    Previous Result and Date    Units    Reference Interval"
LINE = "Glucose 01   102 High   95    05/12/2026   mg/dL   70-99"


def parse(line=LINE, heading=HEADER, collected="11/02/2026", name="Labcorp", **kw):
    text = f"{name}\nDate Collected: {collected}\n{heading}\n{line}"
    return labtext.drafts_from(labtext.parse_report(text), confidence=0.95, **kw)


def test_no_flags_or_ranges_borrowed_in_either_direction():
    current, earlier = parse()
    assert current.held and earlier.held
    assert (current.occurred_at, current.value_num, current.flag) == ("2026-11-02", 102, "high")
    assert (earlier.occurred_at, earlier.value_num, earlier.unit) == ("2026-05-12", 95, "mg/dL")
    assert earlier.flag is earlier.ref_low is earlier.ref_high is earlier.ref_text is None
    assert earlier.detail["printed_date"] == "05/12/2026"
    assert earlier.detail["printed_result"] == "95"
    assert earlier.key != current.key
    current, earlier = parse("Glucose    94    109 H   2025-06-18   mg/dL   70-99")
    assert current.flag == "normal" and earlier.flag == "high"
    assert earlier.detail["source_page"] == 1 and "109 H" in earlier.detail["evidence"]
    _, earlier = parse("Glucose    94    <74   2025-06-18   mg/dL   70-99")
    assert earlier.value_text == "<74" and earlier.value_num is None


@pytest.mark.parametrize("day", ["11/02/2026", "12/05/2026", "02/29/2025", "01/02/22", "2027-01-01"])
def test_bad_or_not_earlier_date_not_offered(day):
    current, = parse(LINE.replace("05/12/2026", day))
    assert current.value_num == 102


@pytest.mark.parametrize("line", [
    "BUN 01   14   05/12/2026   mg/dL   6-24",
    "BUN 01   14   2026-05-12   mg/dL   6-24",
    "BUN 01   14   High   2026-05-12   mg/dL   6-24",
    "BUN 01   14   15   06/12/2026   16   05/12/2026   mg/dL   6-24",
    "BUN 01   14   12   06/12/2026   6-24",
    "BUN 01   14   12   13   06/12/2026   mg/dL   6-24",
])
def test_no_shift_in_missing_or_damaged_columns(line):
    assert not parse(line)


def test_unlabeled_or_unclear_dates_and_ocr_stay_out_of_history():
    for drafts in (parse(heading="Test  Result  Units  Range"), parse(heading=HEADER + "\f"),
                   parse(collected="Unknown"), parse(name="Some lab"), parse(ocr=True),
                   parse(birth_date="2026-06-04"), parse(LINE.replace("95", "1,234"))):
        current, = drafts
        assert current.value_num == 102


async def test_labcorp_history_needs_own_confirmation(queue, vault, jane):
    [job] = await run(queue, GEN / "pdf" / "labcorp_like_lab_report.pdf", jane.id)
    assert job.status == "needs_review" and job.needs == "review"
    labs = records(vault, jane.id, kinds=["lab"])
    assert len(labs) == 25 and all(r.held for r in labs)
    previous = [r for r in labs if r.detail.get("column") == "previous"]
    assert len(previous) == 6 and all(r.detail["review_reason"] for r in previous)
    assert not records(vault, jane.id, shown_only=True, kinds=["lab"])
    waiting = await queue.review(job.id, ReviewRequest(accept=[r.id for r in labs]))
    assert waiting.status == "needs_review"
    now = records(vault, jane.id, shown_only=True, kinds=["lab"])
    assert len(now) == 19 and not any(r.detail.get("column") == "previous" for r in now)
    glucose = next(r for r in previous if r.title == "Glucose")
    done = await queue.review(job.id, ReviewRequest(
        accept=[glucose.id], checked=[glucose.id], reject=[r.id for r in previous if r.id != glucose.id]))
    assert done.status == "done" and done.counts["labs"] == 20
    now = records(vault, jane.id, shown_only=True, kinds=["lab"])
    assert sorted((r.occurred_at, r.value_num) for r in now if r.title == "Glucose") == [
        ("2026-05-12", 95), ("2026-11-02", 102)]
    assert {r.file_id for r in now} == {job.file_id}
    assert len(now) == 20


async def test_readding_a_reviewed_report_respects_choices(queue, vault, jane):
    path = GEN / "pdf" / "labcorp_like_lab_report.pdf"
    [job] = await run(queue, path, jane.id)
    labs = records(vault, jane.id, kinds=["lab"])
    now = [r.id for r in labs if r.detail.get("column") != "previous"]
    previous = [r.id for r in labs if r.detail.get("column") == "previous"]
    assert now and previous
    done = await queue.review(job.id, ReviewRequest(accept=now, reject=previous))
    assert done.status == "done"
    [repeat] = await run(queue, path, jane.id)
    assert repeat.status == "done", (repeat.counts, repeat.message)
    assert sorted(now) == sorted(r.id for r in records(vault, jane.id, kinds=["lab"]))
    assert sorted(now) == sorted(r.id for r in records(vault, jane.id, shown_only=True, kinds=["lab"]))
