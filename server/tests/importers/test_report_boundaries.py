"""A single file must never merge different patients or date every result from its first page."""
from __future__ import annotations

import io

import pytest
from imp_helpers import records, run
from pypdf import PdfReader, PdfWriter

from medika.contracts import ReviewRequest
from medika.db.demo import _pdf_bytes
from medika.errors import NotFound
from medika.importers import labtext
from medika.importers.base import ImportProblem

NAME = "Jordan Kendall"
DOB = "1985-09-25"
FIRST = "2025-01-26"
SECOND = "2026-03-25"


def report(name=NAME, dob=DOB, date=FIRST, value=38):
    return "\n".join(line for line in (
        "County laboratory",
        f"Patient: {name}" if name else "",
        f"DOB: {dob}" if dob else "",
        f"Collected: {date}" if date else "",
        "Test   Result   Unit   Reference Range",
        f"Ferritin   {value}   ng/mL   15 - 150",
    ) if line)


def pdf(path, *pages, password=None):
    doc = PdfWriter()
    for text in pages:
        source = _pdf_bytes([("", s) for s in text.splitlines()])
        doc.add_page(PdfReader(io.BytesIO(source)).pages[0])
    if password:
        doc.encrypt(password, algorithm="AES-256")
    doc.write(path)
    return path


@pytest.mark.parametrize("second", [
    report("Sasha Kendall"), report("Jordan Reilly"), report(dob="1984-09-25"),
    report("Reilly, Sasha", dob=None), report(name=None, dob="1985-09-18"),
    report("Sasha Kendall").replace("Patient:", "Patient Name:"),
])
@pytest.mark.parametrize("separator", ["\n", "\n\f\n"])
def test_conflicting_identity_never_produces_a_report(second, separator):
    with pytest.raises(ImportProblem, match="one person"):
        labtext.parse_report(report() + separator + second)


def test_repeated_name_different_order_initials_and_partial_headers_are_allowed():
    text = "\n\f\n".join([report(), report("Kendall, Jordan C", dob="09/25/1985"),
                          report(None, None, None), "Physician Name: Chris Lab\nName: Office Lab"])
    rows = labtext.drafts_from(labtext.parse_report(text), confidence=.95)
    assert len(rows) == 3
    assert all(r.occurred_at == FIRST and not r.held for r in rows)


def test_never_choose_between_collection_dates_printed_on_one_page():
    with pytest.raises(ImportProblem, match="collection date"):
        labtext.parse_report(report() + "\n" + report(date=SECOND, value=48))


def test_no_inherited_date_on_undated_page_in_a_packet():
    text = "\n\f\n".join([report(), report(date=None, value=66), report(date=SECOND, value=82)])
    parsed = labtext.parse_report(text)
    rows = labtext.drafts_from(parsed, confidence=.95)
    assert [(r.value_num, r.occurred_at) for r in rows] == [(38, FIRST), (66, None), (82, SECOND)]
    assert [r.detail["source_page"] for r in rows] == [1, 2, 3]
    assert all(r.held and r.detail["review_reason"] for r in rows)
    assert not parsed.header.collected and not parsed.header.reported


async def test_conflict_on_page_three_fails_before_assignment_and_discards_copy(queue, vault, tmp_path):
    path = pdf(tmp_path / "combined.pdf", report(), report(), report(name="Sasha Kendall"))
    [initial] = await queue.submit_path(path)
    await queue.drain()
    job = vault.get_import(initial.id)
    assert job.status == "failed" and not job.file_id
    assert "one person" in job.message and "Kendall" not in job.message
    assert not job.patient and not job.member_id and not job.counts
    assert initial.file_id and path.exists()
    with pytest.raises(NotFound):
        vault.get_file(initial.file_id)


async def test_password_cannot_bypass_check(queue, vault, jane, tmp_path):
    path = pdf(tmp_path / "locked.pdf", report(), report(name="Sasha Kendall"), password="sample")
    [job] = await run(queue, path, jane.id)
    assert job.needs == "password"
    await queue.provide_password(job.id, "sample")
    await queue.drain()
    job = vault.get_import(job.id)
    assert job.status == "failed" and not job.file_id
    assert not records(vault, jane.id)


async def test_separate_dates_in_one_pdf_need_individual_confirmation(queue, vault, jane, tmp_path):
    path = pdf(tmp_path / "packet.pdf", report(date=SECOND, value=66), report())
    [job] = await run(queue, path, jane.id)
    assert job.status == "needs_review" and job.needs == "review"
    labs = records(vault, jane.id, kinds=["lab"])
    assert len(labs) == 2 and all(r.held for r in labs)
    assert not records(vault, jane.id, shown_only=True)
    waiting = await queue.review(job.id, ReviewRequest(accept=[r.id for r in labs]))
    assert waiting.status == "needs_review"
    assert not records(vault, jane.id, shown_only=True, kinds=["lab"])
    keep = next(r.id for r in labs if r.value_num == 38)
    done = await queue.review(job.id, ReviewRequest(accept=[keep], checked=[keep],
                                                   reject=[r.id for r in labs if r.id != keep]))
    assert done.status == "done"
    [accepted] = records(vault, jane.id, shown_only=True, kinds=["lab"])
    assert accepted.occurred_at == FIRST and accepted.detail["source_page"] == 2
