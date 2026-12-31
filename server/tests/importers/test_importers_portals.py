"""What people actually download from portals: XDM zips (MyChart, kp.org), password-protected
zips, Safari's unzipped folders, athenahealth and Oracle Health downloads, Word letters,
pydicom's own sample images, and free-text tagging by the specialists' tagger."""

from __future__ import annotations

import shutil
import zipfile

import pytest
from imp_helpers import GEN, PUB, records, run

from medika.contracts import Entity, MemberCreate, SpecialistResult
from medika.importers import build_import_queue
from medika.testing import FakeModelManager


async def test_mychart_xdm_zip_is_one_import_and_the_pdf_is_not_reread(queue, vault, jane):
    [row] = await run(queue, GEN / "ccda" / "mychart_style_xdm.zip", jane.id)
    assert row.source == "ccda" and row.status == "done", row.message
    docs = records(vault, jane.id, kinds=["document"])
    titles = {d.title for d in docs}
    assert "My Health Summary" in titles  # the printable copy is kept as a document
    pdf_doc = next(d for d in docs if d.title == "My Health Summary")
    assert pdf_doc.detail.get("copy_of_structured_record") and vault.file_text(pdf_doc.file_id)
    labs = records(vault, jane.id, kinds=["lab"])
    assert len(labs) == 1 and labs[0].value_num == 131  # only from the CDA, not the PDF
    assert not any("README" in d.title or "INDEX" in d.title for d in docs)


async def test_password_protected_zip(queue, vault, jane):
    [row] = await run(queue, GEN / "ccda" / "mychart_xdm_password.zip", jane.id)
    assert row.status == "needs_review" and row.needs == "password" and "zip" in row.message
    await queue.provide_password(row.id, "nope")
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.needs == "password" and "did not open" in row.message
    await queue.provide_password(row.id, "MEDIKA123")
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status == "done", row.message
    assert row.counts.get("labs") == 1 and row.counts.get("medications") == 1
    # nothing decrypted is left behind in the staging folder
    staging = vault.home / "run" / "imports"
    assert not staging.exists() or not any(staging.iterdir())


async def test_safari_unzipped_xdm_folder(queue, vault, jane, tmp_path):
    folder = tmp_path / "HealthSummary_Nov_05_2026"
    with zipfile.ZipFile(GEN / "ccda" / "mychart_style_xdm.zip") as zf:
        zf.extractall(folder)
    rows = await run(queue, folder, jane.id)
    assert [r.source for r in rows] == ["ccda"] and rows[0].status == "done"
    assert len(records(vault, jane.id, kinds=["lab"])) == 1


async def test_folder_of_fhir_files_is_one_import(queue, vault, jane, tmp_path):
    folder = tmp_path / "fhir"
    with zipfile.ZipFile(GEN / "fhir" / "bulk_export.zip") as zf:
        zf.extractall(folder)
    rows = await run(queue, folder, jane.id)
    assert [r.source for r in rows] == ["fhir"] and rows[0].counts["immunizations"] == 27


async def test_oracle_pdf_and_xml_land_sensibly(queue, vault, jane):
    a = await run(queue, GEN / "ccda" / "oracle_visit" / "Visit_Summary.xml", jane.id)
    b = await run(queue, GEN / "ccda" / "oracle_visit" / "Visit_Summary.pdf", jane.id)
    assert a[0].source == "ccda" and b[0].source == "pdf"
    assert a[0].status == b[0].status == "done"


async def test_athena_zip(queue, vault, jane):
    rows = await run(queue, GEN / "ccda" / "athena_style_ccd.zip", jane.id)
    assert [r.source for r in rows] == ["ccda"]  # the stylesheet and page are wrapping


async def test_word_letter(queue, vault, jane):
    [row] = await run(queue, GEN / "text" / "clinic_letter.docx", jane.id)
    assert row.source == "text" and row.status == "done"
    labs = {r.title: r for r in records(vault, jane.id, kinds=["lab"])}
    assert labs["Ferritin"].value_num == 18 and labs["Ferritin"].flag == "low"
    doc = records(vault, jane.id, kinds=["document"])[0]
    assert doc.title == "Northside Family Clinic" and doc.occurred_at == "2026-11-05"


def test_uppercase_xml_is_sniffed_by_content():
    from medika.importers.registry import pick

    imp, _ = pick(PUB / "ccda" / "hl7_CCD_1.XML")
    assert imp.source == "ccda"


@pytest.mark.parametrize("name", ["CT_small.dcm", "MR_small.dcm", "JPEG2000.dcm", "SC_rgb_jpeg_dcmtk.dcm",
                                  "SC_rgb_rle_2frame.dcm", "MR_small_jp2klossless.dcm"])
async def test_pydicom_sample_images(queue, vault, jane, tmp_path, name):
    from pydicom.data import get_testdata_file

    src = get_testdata_file(name)
    if src is None:
        pytest.skip(f"{name} is not bundled with this pydicom")
    p = tmp_path / name
    shutil.copyfile(src, p)
    [row] = await run(queue, p, jane.id)
    assert row.source == "dicom" and row.status == "done" and row.counts == {"images": 1}, row.message
    img = records(vault, jane.id, kinds=["imaging"])[0]
    assert vault.preview_path(img.file_id) is not None


# ---------------------------------------------------------------- the tagger


class FakeTagger:
    name = "fake-tagger"
    capabilities = frozenset({"ner"})

    def __init__(self) -> None:
        self.calls = 0

    def available(self) -> bool:
        return True

    async def run(self, capability, data):
        self.calls += 1
        text = data.text or ""
        found = []
        for word, label, assertion, norm, code in (
            ("asthma", "condition", "present", "mild intermittent asthma", None),
            ("albuterol", "medication", "present", "albuterol", "435"),
            ("type 2 diabetes", "condition", "family", "type 2 diabetes", None),
            ("chest pain", "condition", "negated", "chest pain", None),
        ):
            i = text.lower().find(word)
            if i >= 0:
                found.append(Entity(text=text[i:i + len(word)], label=label, start=i, end=i + len(word),
                                    score=0.97, normalized=norm, code_system="RxNorm" if code else None,
                                    code=code, assertion=assertion))
        return SpecialistResult(specialist=self.name, entities=found)


@pytest.mark.parametrize("path", [GEN / "text" / "clinic_letter.docx", GEN / "ccda" / "epic_style_quirks.xml"],
                         ids=["word letter", "C-CDA narrative"])
async def test_tagger_proposes_only_the_persons_own(vault, path):
    me = vault.create_member(MemberCreate(name="Jane Doe", birth_date="1984-03-09", sex="female"))
    tagger = FakeTagger()
    q = build_import_queue(vault, FakeModelManager(available=False), [tagger])
    await q.start()
    try:
        [row] = await run(q, path, me.id)
    finally:
        await q.aclose()
    assert tagger.calls >= 1
    conds = {r.title: r for r in records(vault, me.id, kinds=["condition"])}
    meds = {r.title: r for r in records(vault, me.id, kinds=["medication"])}
    assert "Mild intermittent asthma" in conds
    assert conds["Mild intermittent asthma"].confidence < 1
    assert "Albuterol" in meds and meds["Albuterol"].code == "435"
    assert not any("diabetes" in t.lower() or "chest pain" in t.lower() for t in conds)  # family, negated
    if path.suffix == ".xml":  # a structured record: what its note mentions is offered, not a review (L13)
        assert row.status == "done" and row.counts["suggestions"] == 2
        assert conds["Mild intermittent asthma"].detail["suggestion"] is True
    else:
        assert row.status == "needs_review" and row.needs == "review"


class AnalyteTagger(FakeTagger):
    """Behaves like the real tagger on lab text: analyte names come back as medicines."""

    async def run(self, capability, data):
        self.calls += 1
        text = data.text or ""
        found = []
        for word, score in (("Potassium", 0.61), ("POTASSIUM", 0.61), ("Vitamin B12", 0.9), ("Ferritin", 0.92),
                            ("Calcium", 0.95), ("Anytown", 0.7), ("albuterol", 0.94)):
            i = text.find(word)
            if i >= 0:
                found.append(Entity(text=word, label="medication", start=i, end=i + len(word), score=score,
                                    normalized=word.lower(), code_system="RxNorm", code="1", assertion="present"))
        return SpecialistResult(specialist=self.name, entities=found)


@pytest.mark.parametrize("path", [GEN / "pdf" / "quest_like_lab_report.pdf", GEN / "pdf" / "scanned_lab_report.pdf",
                                  GEN / "images" / "phone_photo_lab_report.jpg"],
                         ids=["lab pdf", "scanned lab pdf", "photo of a lab report"])
async def test_lab_reports_never_grow_medicines(vault, path):
    me = vault.create_member(MemberCreate(name="Jane Doe", birth_date="1984-03-09", sex="female"))
    q = build_import_queue(vault, FakeModelManager(available=False), [AnalyteTagger()])
    await q.start()
    try:
        [row] = await run(q, path, me.id)
    finally:
        await q.aclose()
    assert "medications" not in row.counts and "conditions" not in row.counts, row.counts
    assert row.counts.get("labs", 0) >= 15


async def test_test_names_in_a_letter_are_not_medicines(vault):
    me = vault.create_member(MemberCreate(name="Jane Doe", birth_date="1984-03-09", sex="female"))
    q = build_import_queue(vault, FakeModelManager(available=False), [AnalyteTagger()])
    await q.start()
    try:
        await run(q, GEN / "text" / "clinic_letter.docx", me.id)
    finally:
        await q.aclose()
    meds = {r.title for r in records(vault, me.id, kinds=["medication"])}
    assert meds == {"Albuterol"}  # Ferritin and Vitamin B12 are tests in the letter's table


def test_import_titles():
    from medika.importers import labtext, pdf

    text = "\n\f\n".join(pdf.page_texts(pdf.open_reader(GEN / "pdf" / "quest_like_lab_report.pdf")))
    parsed = labtext.parse_report(text)
    assert pdf.import_title(parsed, "Lab results", 1) == "Lab report, Quest Diagnostics"
    assert pdf.import_title(parsed, "Lab results", 2, photo=False) == "Lab report, Quest Diagnostics, 2 pages"
    assert pdf.import_title(parsed, "x", 1, photo=True) == "Photo of a lab report, Quest Diagnostics"


async def test_stalled_heic_decoder_fails_plainly(queue, vault, jane, monkeypatch):
    import subprocess

    from medika.importers import image

    def stalled(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="sips", timeout=90)

    monkeypatch.setattr(image, "_convert", stalled)
    [row] = await run(queue, GEN / "images" / "phone_photo_lab_report.heic", jane.id)
    assert row.status == "failed" and "decoder did not answer" in row.message


async def test_stop_kills_a_stuck_heic_conversion_at_once(queue, vault, jane, monkeypatch, tmp_path):
    """Stop during a stalled HEIC decode: the subprocess is killed and the row says so in
    well under a second, not after the 90 s cut-off."""
    import asyncio
    import time

    from medika.importers import image

    fake = tmp_path / "sips"
    fake.write_text("#!/bin/sh\nsleep 60\n")
    fake.chmod(0o755)
    monkeypatch.setattr(image.shutil, "which", lambda name: str(fake))
    [row] = await queue.submit_path(GEN / "images" / "phone_photo_lab_report.heic", member_id=jane.id)
    for _ in range(400):
        await asyncio.sleep(0.02)
        if row.id in queue.running and vault.get_import(row.id).status == "reading":
            break
    await asyncio.sleep(0.3)
    t = time.monotonic()
    await queue.cancel(row.id)
    await queue.drain(30)
    assert time.monotonic() - t < 5
    assert vault.get_import(row.id).message == "You stopped this import."
