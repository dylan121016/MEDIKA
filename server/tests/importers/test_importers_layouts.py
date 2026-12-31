"""What patients actually download, layout by layout (docs/sources.md, "What portals and
devices hand you"): synthetic files with the real structure and names, through the queue.
Each drop shows as one row (one import, or several sharing the drop as origin), wrapper and
viewer files are skipped quietly, repeats inside one download are stored once, printable
copies beside the structured record are kept but never read, protected archives ask for the
password once, and files nothing reads are kept and said so plainly."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest
from imp_helpers import GEN, PUB, records, run

from medika.contracts import ImportCreate  # noqa: F401  (kept for readers following the fixtures)

CCD = (GEN / "ccda" / "epic_style_quirks.xml").read_bytes()  # a synthetic C-CDA "Summary of Care"
CCD2 = (PUB / "ccda" / "hl7_CCD_1.XML").read_bytes()  # another vendor's CCD (public HL7 sample)
LAB_PDF = (GEN / "pdf" / "quest_like_lab_report.pdf").read_bytes()  # 22 results if it were read
DICOM_DIR = GEN / "dicom" / "imaging_cd_dicomdir.zip"


def _zip(path: Path, entries: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


def _folder(path: Path, entries: dict[str, bytes | str]) -> Path:
    for name, data in entries.items():
        p = path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def _drop_rows(rows):
    """What the person sees: one row per drop (an import, or imports sharing the origin)."""
    return {r.origin or r.id for r in rows}


def _labs(vault, member_id):
    return [r for r in records(vault, member_id, kinds=["lab"])]


def _facts(vault, member_id):
    return [r for r in records(vault, member_id) if r.kind not in ("document", "imaging", "note")]


# ---- Epic MyChart / Kaiser Permanente: "Download my record" / health summary (IHE XDM)
EPIC = {
    "INDEX.HTM": "<html><body><a href='IHE_XDM/SUBSET01/DOC0001.XML'>Open</a></body></html>",
    "README.TXT": "This archive contains your health information in XDM format.",
    "! My Health Summary.PDF": LAB_PDF,  # a readable copy of the same record (Duke's guide)
    "IHE_XDM/SUBSET01/METADATA.XML": "<SubmitObjectsRequest/>",
    "IHE_XDM/SUBSET01/STYLE.XSL": "<xsl:stylesheet/>",
    "IHE_XDM/SUBSET01/DOC0001.XML": CCD,
    "IHE_XDM/SUBSET01/DOC0002.XML": CCD,  # the same summary again (one per visit)
    "IHE_XDM/SUBSET01/DOC0003.XML": CCD,
}


@pytest.mark.parametrize("name", ["HealthSummary_Mar_14_2026.zip", "HealthSummary20261208-2.zip", "MyChart.zip"])
async def test_epic_xdm_zip(queue, vault, jane, tmp_path, name):
    rows = await run(queue, _zip(tmp_path / name, EPIC), jane.id)
    assert len(rows) == 1 and rows[0].status == "done", [(r.label, r.status, r.message) for r in rows]
    docs = [r for r in records(vault, jane.id) if r.kind == "document"]
    assert any((d.detail or {}).get("copy_of_structured_record") for d in docs)  # the PDF, kept as a copy
    assert len(_labs(vault, jane.id)) < 5  # the PDF's 22 results were never read in again
    keys = [(r.kind, r.title, r.occurred_at) for r in _facts(vault, jane.id)]
    assert len(keys) == len(set(keys))


async def test_epic_download_unzipped_or_dragged_out_is_the_same(queue, vault, jane, tmp_path):
    [z] = await run(queue, _zip(tmp_path / "HealthSummary.zip", EPIC), jane.id)
    want = sorted((r.kind, r.title) for r in _facts(vault, jane.id))
    from medika.contracts import MemberCreate

    for i, how in enumerate(("folder",)):
        other = vault.create_member(MemberCreate(name=f"Jane Doe {i}", birth_date="1984-03-09", sex="female"))
        rows = await run(queue, _folder(tmp_path / "HealthSummary", EPIC), other.id)
        assert len(rows) == 1, [(r.label, r.source, r.origin) for r in rows]
        assert sorted((r.kind, r.title) for r in _facts(vault, other.id)) == want


def test_epic_files_dragged_out_and_dropped_together_over_http(client, tmp_path):
    from test_importers_api import _wait

    m = client.post("/api/members", json={"name": "Jane Doe", "birth_date": "1984-03-09", "sex": "female"}).json()
    parts = [("DOC0001.XML", CCD), ("DOC0002.XML", CCD), ("! My Health Summary.PDF", LAB_PDF)]
    files = [("files[]", (n, d, "application/octet-stream")) for n, d in parts]
    rows = client.post("/api/imports", files=files, data={"member_id": m["id"]}).json()
    assert len(rows) == 1, [r["label"] for r in rows]  # one record, as the zip would be
    row = _wait(client, [rows[0]["id"]])[rows[0]["id"]]
    if row["needs"] == "member":
        client.post(f"/api/imports/{row['id']}/review", json={"member_id": m["id"]})
        row = _wait(client, [row["id"]])[row["id"]]
    labs = client.get("/api/records", params={"member_id": m["id"], "kind": "lab", "limit": 200}).json()["items"]
    assert len(labs) < 5  # the PDF beside them is a copy, not read


async def test_epic_with_a_password_asks_once(queue, vault, jane):
    [row] = await run(queue, GEN / "ccda" / "mychart_xdm_password.zip", jane.id)
    assert row.needs == "password"
    await queue.provide_password(row.id, "MEDIKA123")
    await queue.drain()
    row = vault.get_import(row.id)
    assert row.status in ("done", "needs_review") and row.needs != "password"


# ---- Oracle Health (Cerner) "Download" -> a PDF plus a C-CDA XML; athenahealth -> a zip with a CCD
async def test_oracle_pdf_plus_xml(queue, vault, jane, tmp_path):
    rows = await run(queue, _folder(tmp_path / "Download", {"Health_Record.pdf": LAB_PDF, "Health_Record.xml": CCD}),
                     jane.id)
    assert len(_drop_rows(rows)) == 1 and len(rows) == 1
    assert len(_labs(vault, jane.id)) < 5


async def test_athena_zip(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "health_record.zip", {
        "HealthRecord/ContinuityOfCareDocument_2026-12-01.xml": CCD,
        "HealthRecord/CDA.xsl": "<xsl:stylesheet/>", "HealthRecord/index.html": "<html></html>"}), jane.id)
    assert len(rows) == 1 and rows[0].source == "ccda"


# ---- eClinicalWorks / healow: one visit's XML; the web portal's "readable" HTML on its own
async def test_ecw_visit_xml_and_readable_html(queue, vault, jane, tmp_path):
    [x] = await run(queue, _folder(tmp_path / "v", {"VisitSummary_2026-11-03.xml": CCD}) / "VisitSummary_2026-11-03.xml",
                    jane.id)
    assert x.source == "ccda" and x.status == "done"
    [h] = await run(queue, _folder(tmp_path / "h", {"PHR_Readable.html": "<html><body>Problems</body></html>"})
                    / "PHR_Readable.html", jane.id)
    assert h.status == "done" and h.message.startswith("Kept, but not read")


# ---- FollowMyHealth / Veradigm EHI export: FHIR R4 JSON plus documents
async def test_fhir_ehi_export_with_documents(queue, vault, jane, tmp_path):
    bundle = (PUB / "fhir_r4").glob("*.json").__next__().read_bytes()
    rows = await run(queue, _zip(tmp_path / "EHI_Export.zip", {
        "FHIR/Patient.json": bundle, "Documents/Discharge_Letter.pdf": LAB_PDF, "README.txt": "Veradigm EHI export"}),
        jane.id)
    assert {r.source for r in rows} >= {"fhir", "pdf"}
    assert _drop_rows(rows) == {"EHI_Export.zip"}  # one drop, one row
    assert not [r for r in rows if r.status == "failed"]


# ---- NextGen PxP: a zip of clinical-summary PDFs
async def test_nextgen_zip_of_pdfs(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "ClinicalSummaries.zip", {
        "ClinicalSummary_2026-10-01.pdf": LAB_PDF, "ClinicalSummary_2026-11-01.pdf": LAB_PDF + b"\n%second"}),
        jane.id)
    assert all(r.source == "pdf" for r in rows) and _drop_rows(rows) == {"ClinicalSummaries.zip"}


# ---- MEDITECH EHI export: ACCOUNTS_INDEX.html, a CCDA folder, FHIR JSON, PDFs and images
async def test_meditech_ehi_zip(queue, vault, jane, tmp_path):
    bundle = (PUB / "fhir_r4").glob("*.json").__next__().read_bytes()
    photo = (GEN / "images" / "skin_photo.jpg").read_bytes()
    rows = await run(queue, _zip(tmp_path / "MedicalRecord.zip", {
        "ACCOUNTS_INDEX.html": "<html></html>", "CCDA/Account1.xml": CCD, "CCDA/Account2.xml": CCD,
        "FHIR/Bundle.json": bundle, "PDF/Discharge.pdf": LAB_PDF, "Images/wound.jpg": photo,
        "Viewer/viewer.exe": b"MZ" + b"\x00" * 64, "autorun.inf": "[autorun]"}), jane.id)
    assert len([r for r in rows if r.source == "ccda"]) == 1  # both accounts' C-CDAs: one record
    assert _drop_rows(rows) == {"MedicalRecord.zip"}
    assert not any(r.label in ("ACCOUNTS_INDEX.html", "viewer.exe", "autorun.inf") for r in rows)
    assert not [r for r in rows if r.status == "failed"]


# ---- Apple Health: export.zip, and the folder Safari unzips it into
async def test_apple_health_zip_and_folder(queue, vault, jane, tmp_path):
    [z] = await run(queue, GEN / "apple_health" / "export.zip", jane.id)
    assert z.source == "apple_health"
    with zipfile.ZipFile(GEN / "apple_health" / "export.zip") as zf:
        zf.extractall(tmp_path / "unzipped")
    folder = next(p for p in (tmp_path / "unzipped").iterdir() if p.is_dir())
    rows = await run(queue, folder, jane.id)
    assert len(rows) == 1 and rows[0].source == "apple_health"


# ---- Radiology discs (IHE PDI): DICOMDIR, images, a viewer, autorun, an index page, a report
async def test_imaging_disc_folder(queue, vault, jane, tmp_path):
    disc = tmp_path / "CD"
    with zipfile.ZipFile(DICOM_DIR) as zf:
        zf.extractall(disc)
    _folder(disc, {"IHE_PDI/INDEX.HTM": "<html></html>", "README.TXT": "Insert the disc to view",
                   "AUTORUN.INF": "[autorun]\nopen=VIEWER\\viewer.exe", "VIEWER/viewer.exe": b"MZ" + b"\x00" * 64,
                   "VIEWER/lib/core.dll": b"MZ", "REPORT.PDF": LAB_PDF})
    rows = await run(queue, disc, jane.id)
    assert {r.source for r in rows} == {"dicom", "pdf"}, [(r.label, r.source) for r in rows]
    assert len(rows) == 2 and _drop_rows(rows) == {"the CD folder"}, [(r.label, r.origin) for r in rows]


# ---- anything nothing reads: kept and said so, never failed
async def test_unknown_files_are_kept_not_failed(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "records.zip", {
        "summary.xml": CCD, "notes/visit.rtf": "{\\rtf1 visit notes}", "export.dat": b"\x00\x01binary"}), jane.id)
    kept = [r for r in rows if (r.message or "").startswith("Kept, but not read")]
    assert kept and not [r for r in rows if r.status == "failed"]
    assert _drop_rows(rows) == {"records.zip"}


def _unused():  # keep json/shutil imports meaningful for readers extending the fixtures
    return json, shutil


# ---- Epic's current summary zip (care-coordinator / mychartMarkdown listings) and the 2015 layout
EPIC_NOW = {
    "INDEX.HTM": "<html></html>",
    "README - Open for Instructions.TXT": "\r\nThis zip contains your health summary.\r\n",
    "HTML/IMAGES/LucyLogo.png": (GEN / "images" / "chest_xray.png").read_bytes(),
    "HTML/IMAGES/PageTop.png": (GEN / "images" / "chest_xray.png").read_bytes()[:-10] + b"x" * 10,
    "HTML/STYLE/lucy.css": "body{}", "HTML/STYLE/lucy_colors.css": "body{}",
    "IHE_XDM/ALEX1/METADATA.XML": "<SubmitObjectsRequest/>", "IHE_XDM/ALEX1/STYLE.XSL": "<xsl:stylesheet/>",
    "IHE_XDM/ALEX1/DOC0001.XML": CCD, "IHE_XDM/ALEX1/DOC0002.XML": CCD, "IHE_XDM/ALEX1/DOC0003.XML": CCD,
    "1 of 1 - My Health Summary.PDF": LAB_PDF,
}


async def test_epic_current_layout_never_reads_the_viewer_pictures(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "HealthSummary20261208.zip", EPIC_NOW), jane.id)
    assert len(rows) == 1 and rows[0].source == "ccda", [(r.label, r.source) for r in rows]
    assert not [r for r in records(vault, jane.id) if r.kind == "imaging"]  # the logo is not an X-ray
    assert len(_labs(vault, jane.id)) < 5


async def test_epic_2015_layout(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "HealthSummary20150113.zip", {
        "MachineReadable_XDMFormat/IHE_XDM/DAVID1/DOC0001.XML": CCD,
        "MachineReadable_XDMFormat/IHE_XDM/DAVID1/METADATA.XML": "<SubmitObjectsRequest/>",
        "MachineReadable_XDMFormat/IHE_XDM/DAVID1/STYLE.XSL": "<xsl:stylesheet/>",
        "My Health Summary.pdf": LAB_PDF}), jane.id)
    assert len(rows) == 1 and len(_labs(vault, jane.id)) < 5


async def test_a_proxys_download_with_two_people_is_one_drop_two_records(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "HealthSummary.zip", {
        "INDEX.HTM": "<html></html>", "IHE_XDM/ALEX1/DOC0001.XML": CCD, "IHE_XDM/SAM1/DOC0001.XML": CCD2}), jane.id)
    assert len([r for r in rows if r.source == "ccda"]) == 2 and _drop_rows(rows) == {"HealthSummary.zip"}


# ---- FollowMyHealth full export (Veradigm EHI guide; yourphr #1088): copies beside each CCD
async def test_followmyhealth_copies_and_placeholders_are_not_records(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "3f2a9c1e-guid.zip", {
        "Summary of Care_3f2a.xml": CCD, "Summary of Care_3f2a.html": "<html>copy</html>",
        "Summary of Care_3f2a.txt": "Summary of Care (text copy)",
        "Lab Report.pdf_7b1d": LAB_PDF, "Missing_9c.txt": "Content not available"}), jane.id)
    assert not any(r.source == "text" for r in rows), [(r.label, r.source) for r in rows]
    assert not [r for r in rows if r.status == "failed"]


def test_va_ccd_and_blue_button_pdf_dropped_together_both_count(client):
    """VA's guide says drop the CCD and the Blue Button report together: the report is not a
    copy of the CCD (it has more), so it is read on its own."""
    from test_importers_api import _wait

    m = client.post("/api/members", json={"name": "Jane Doe", "birth_date": "1984-03-09", "sex": "female"}).json()
    files = [("files[]", ("VA-Continuity-of-care-document-Jane-Doe.xml", CCD, "application/xml")),
             ("files[]", ("VA-Blue-Button-report-Jane-Doe-12-1-2026_0915am.pdf", LAB_PDF, "application/pdf"))]
    rows = client.post("/api/imports", files=files, data={"member_id": m["id"]}).json()
    assert sorted(r["source"] for r in rows) == ["ccda", "pdf"]
    _wait(client, [r["id"] for r in rows])


# ---- a printable copy added on its own, before or after the structured record (lead: people
# drop the XML today and the PDF next week, or only the PDF first)
COPY_PDF = (GEN / "ccda" / "oracle_visit" / "Visit_Summary.pdf").read_bytes()  # Peanuts, Atorvastatin 10 mg


@pytest.mark.parametrize("order", ["xml_first", "pdf_first"])
async def test_a_copy_added_separately_never_duplicates(queue, vault, jane, tmp_path, order):
    xml = _folder(tmp_path / "x", {"Health_Record.xml": CCD}) / "Health_Record.xml"
    pdf = _folder(tmp_path / "p", {"Health_Record.pdf": COPY_PDF}) / "Health_Record.pdf"
    for path in ((xml, pdf) if order == "xml_first" else (pdf, xml)):
        await run(queue, path, jane.id)
    facts = [r for r in records(vault, jane.id) if r.kind in ("medication", "allergy", "condition", "lab")]
    by = {}
    for r in facts:
        by.setdefault((r.kind, r.title.split()[0].lower()), []).append(r)
    dupes = {k: [(r.title, r.source, (r.detail or {}).get("same_as")) for r in v] for k, v in by.items()
             if len(v) > 1 and not any((r.detail or {}).get("same_as") for r in v)}
    assert not dupes, dupes


# ---- Apple Health exported on a phone set to another language: the main file is translated
async def test_apple_export_named_in_another_language(queue, vault, jane, tmp_path):
    src = zipfile.ZipFile(GEN / "apple_health" / "export.zip")
    out = tmp_path / "export.zip"
    with zipfile.ZipFile(out, "w", allowZip64=True) as z:  # ZIP64 as large exports are
        for e in src.infolist():
            name = e.filename.replace("/export.xml", "/eksport.xml")
            z.writestr(name, src.read(e))
    [row] = await run(queue, out, jane.id)
    assert row.source == "apple_health" and row.status == "done" and row.counts.get("vitals", 0) > 100


# ---- Android Health Connect: one SQLite database in a zip (kept, said plainly)
async def test_health_connect_export_is_kept_not_read(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "Health Connect.zip",
                                 {"health_connect_export.db": b"SQLite format 3\x00" + b"\x00" * 200}), jane.id)
    assert len(rows) == 1 and rows[0].status == "done" and rows[0].message.startswith("Kept, but not read")


# ---- VA Blue Button text, Medicare's "Download my data" text, the old VA summary in C32 form
VA_TEXT = ("VA Blue Button report\r\n\r\n1. Lab and test results\r\n______________\r\n"
           "Hemoglobin A1c 6.1 %   NOV 18,2025@08:41:46\r\n----------------\r\n2. Medications\r\n______________\r\n"
           "METFORMIN HCL 500MG TAB   Status: Active\r\n")
MEDICARE = ("--------------------------------\r\nDemographic\r\n--------------------------------\r\n"
            "Source: MyMedicare.gov\r\nName: JANE DOE\r\n\r\n--------------------------------\r\nClaim Summary\r\n"
            "--------------------------------\r\nClaim Number: 1234567890\r\nProvider Billing Amount: * Not Available *\r\n")


async def test_va_and_medicare_text_files(queue, vault, jane, tmp_path):
    [va] = await run(queue, _folder(tmp_path / "va", {"VA-Blue-Button-report-Jane-Doe-12-1-2026_0915am.txt": VA_TEXT})
                     / "VA-Blue-Button-report-Jane-Doe-12-1-2026_0915am.txt", jane.id)
    assert va.status in ("done", "needs_review") and va.source == "text"
    [mc] = await run(queue, _folder(tmp_path / "mc", {"MyMedicare_claims.txt": MEDICARE}) / "MyMedicare_claims.txt",
                     jane.id)
    assert mc.status == "done"  # kept as a note; claims are not read as records
    assert not [r for r in records(vault, jane.id, import_id=mc.id) if r.kind in ("medication", "condition", "lab")]


async def test_old_va_summary_in_c32_form(queue, vault, jane, tmp_path):
    c32 = CCD.replace(b'<?xml version="1.0" encoding="UTF-8"?>', b"", 1)  # no declaration, as VA's samples
    c32 = b'<?xml-stylesheet type="text/xsl" href="CCD.xsl"?>\r\n' + c32
    [row] = await run(queue, _folder(tmp_path / "v", {"mhv_VA_CCD_DOE_20130909_0602.xml": c32})
                      / "mhv_VA_CCD_DOE_20130909_0602.xml", jane.id)
    assert row.source == "ccda" and row.status == "done"


# ---- imaging discs: names in any case, ";1" suffixes; an encrypted disc said plainly
async def test_disc_with_lowercase_and_iso_suffix_names(queue, vault, jane, tmp_path):
    disc = tmp_path / "cd"
    with zipfile.ZipFile(DICOM_DIR) as zf:
        for e in zf.infolist():
            name = e.filename.lower()
            if name.startswith("pt000000/") and not name.endswith("/"):
                name += ";1"
            target = disc / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(e))
    rows = await run(queue, disc, jane.id)
    assert [r.source for r in rows] == ["dicom"] and rows[0].status == "done", [(r.label, r.message) for r in rows]


async def test_an_encrypted_disc_is_said_plainly(queue, vault, jane, tmp_path):
    cms = bytes.fromhex("3080060 92a864886f70d010703".replace(" ", "")) + b"\x00" * 300
    files = {"DICOMDIR": cms, **{f"DICOM/IM{i:06d}": cms for i in range(30)}, "README.TXT": "Encrypted disc"}
    rows = await run(queue, _folder(tmp_path / "disc", files), jane.id)
    assert len(rows) == 1 and rows[0].status == "failed", [(r.label, r.status, r.message) for r in rows]
    assert "encrypted" in rows[0].message.lower()


async def test_an_encrypted_disc_in_a_zip_is_said_plainly(queue, vault, jane, tmp_path):
    cms = bytes.fromhex("308006092a864886f70d010703") + b"\x00" * 300
    rows = await run(queue, _zip(tmp_path / "IMAGES_DOE.zip", {"DICOMDIR": cms, "DICOM/IM000001": cms}), jane.id)
    assert len(rows) == 1 and "encrypted" in rows[0].message.lower()


async def test_two_peoples_records_each_ask_whose_they_are(queue, vault, jane, tmp_path):
    # Jane's summary and a stranger's (Eve Betterhalf) in one proxy download, dropped for Jane:
    # hers goes in, the other stops and asks who it is for.
    rows = await run(queue, _zip(tmp_path / "HealthSummary.zip", {
        "IHE_XDM/ALEX1/DOC0001.XML": CCD, "IHE_XDM/SAM1/DOC0001.XML": CCD2}), jane.id, confirm=False)
    people = [r for r in rows if r.source == "ccda"]
    assert len(people) == 2
    by = {r.patient.name: r for r in people}
    assert by["Jane Q Doe"].status == "done"
    eve = by["Eve Betterhalf"]
    assert eve.needs == "member" and "Eve Betterhalf" in eve.message
    assert not records(vault, jane.id, import_id=eve.id)


# ---- MEDITECH: one folder per visit account (SM..._<Last>_<First>/), mixed case and spaces
async def test_meditech_per_account_folders(queue, vault, jane, tmp_path):
    rows = await run(queue, _zip(tmp_path / "EHI_Export.zip", {
        "ACCOUNTS_INDEX.HTML": "<html></html>", "README": "Open ACCOUNTS_INDEX.HTML",
        "SM0001234567_Doe_Jane/Visit Summary.xml": CCD, "SM0007654321_Doe_Jane/Visit Summary.xml": CCD,
        "Ambulatory Results/Result 1.pdf": COPY_PDF}), jane.id)
    assert [r.source for r in rows if r.source == "ccda"] == ["ccda"], [(r.label, r.source) for r in rows]
    assert not any(r.label.upper() in ("ACCOUNTS_INDEX.HTML", "README") for r in rows)
