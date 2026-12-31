"""The import API over HTTP, and a real end-to-end import of every fixture on a temp vault."""

from __future__ import annotations

import json
import os
import time

import pytest
from imp_helpers import GEN, PUB, heic_decoder_answers

FIXTURES = [
    GEN / "apple_health" / "export.zip",
    PUB / "fhir_r4" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json",
    PUB / "fhir_dstu2" / "Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.json",
    GEN / "fhir" / "lauretta.ndjson",
    GEN / "fhir" / "bulk_export.zip",
    PUB / "ccda" / "hl7_CCD_1.XML",
    PUB / "ccda" / "hl7_CCD_2.xml",
    GEN / "ccda" / "epic_style_quirks.xml",
    GEN / "ccda" / "athena_style_ccd.zip",
    GEN / "ccda" / "oracle_visit" / "Visit_Summary.pdf",
    GEN / "ccda" / "oracle_visit" / "Visit_Summary.xml",
    GEN / "text" / "clinic_letter.docx",
    GEN / "apple_health" / "export_ios16_bug.zip",
    PUB / "fhir_dstu2" / "hl7_examples" / "patient-example.json",
    PUB / "ccda" / "synthea_Dan465_Hansen121_9e595b7f-07ad-3536-e45f-a7acc2eebf1e.xml",
    GEN / "ccda" / "mychart_style_xdm.zip",
    GEN / "pdf" / "quest_like_lab_report.pdf",
    GEN / "pdf" / "labcorp_like_lab_report.pdf",
    GEN / "pdf" / "discharge_summary.pdf",
    GEN / "pdf" / "protected_lab_report.pdf",
    GEN / "pdf" / "scanned_lab_report.pdf",
    GEN / "images" / "phone_photo_lab_report.jpg",
    GEN / "images" / "phone_photo_lab_report.heic",
    GEN / "images" / "chest_xray.png",
    GEN / "images" / "skin_photo.jpg",
    GEN / "dicom" / "ct_head_series.zip",
    GEN / "dicom" / "imaging_cd_dicomdir.zip",
    GEN / "text" / "knee_notes.md",
    GEN / "text" / "va_blue_button.txt",
    GEN / "mixed" / "family_records.zip",
]


def _wait(client, ids, timeout=900):
    end = time.monotonic() + timeout
    rows = {}
    while time.monotonic() < end:
        rows = {i: client.get(f"/api/imports/{i}").json() for i in ids}
        if all(r["status"] not in ("queued", "reading") for r in rows.values()):
            return rows
        time.sleep(0.1)
    raise AssertionError(f"imports still running: {rows}")


@pytest.fixture
def member(client):
    r = client.post("/api/members", json={"name": "Jane Doe", "birth_date": "1984-03-09", "sex": "female"})
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_upload_and_status(client, member):
    path = GEN / "pdf" / "quest_like_lab_report.pdf"
    with open(path, "rb") as f:
        r = client.post("/api/imports", files=[("files[]", (path.name, f, "application/pdf"))],
                        data={"member_id": member["id"]})
    assert r.status_code == 202, r.text
    [imp] = r.json()
    assert imp["status"] == "queued" and imp["source"] == "pdf" and imp["label"] == path.name
    row = _wait(client, [imp["id"]])[imp["id"]]
    assert row["status"] == "done" and row["counts"]["labs"] == 22
    assert any(i["id"] == imp["id"] for i in client.get("/api/imports").json())


def test_upload_unknown_member(client):
    path = GEN / "text" / "knee_notes.md"
    with open(path, "rb") as f:
        r = client.post("/api/imports", files=[("files[]", (path.name, f, "text/markdown"))],
                        data={"member_id": "nope"})
    assert r.status_code == 404


def test_path_import_rules(client, member, medika_home, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_IMPORT_ALLOW", str(tmp_path.parent))  # pytest's folders stand in for ~
    r = client.post("/api/imports/path", json={"path": str(GEN / "dicom" / "ct_head_series"), "member_id": member["id"]})
    assert r.status_code == 202, r.text
    [imp] = r.json()
    assert imp["source"] == "dicom"
    assert _wait(client, [imp["id"]])[imp["id"]]["counts"] == {"images": 1}
    for bad, word in ((str(medika_home), "own storage"), ("relative/path.pdf", "full location"),
                      ("/no/such/file.pdf", "could not be found")):
        r = client.post("/api/imports/path", json={"path": bad})
        assert r.status_code == 400 and word in r.json()["error"]["message"], (bad, r.text)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    r = client.post("/api/imports/path", json={"path": str(fifo)})
    assert r.status_code == 400 and "files and folders" in r.json()["error"]["message"]
    link = tmp_path / "into-vault"
    os.symlink(medika_home, link)
    r = client.post("/api/imports/path", json={"path": str(link)})
    assert r.status_code == 400 and "own storage" in r.json()["error"]["message"]


def test_password_review_cancel_retry(client, member):
    path = str(GEN / "pdf" / "protected_lab_report.pdf")
    [imp] = client.post("/api/imports/path", json={"path": path, "member_id": member["id"]}).json()
    row = _wait(client, [imp["id"]])[imp["id"]]
    assert row["needs"] == "password"
    r = client.post(f"/api/imports/{imp['id']}/password", json={"password": "MEDIKA123"})
    assert r.status_code == 200
    row = _wait(client, [imp["id"]])[imp["id"]]
    assert row["status"] == "done" and row["counts"]["labs"] == 22
    r = client.post(f"/api/imports/{imp['id']}/password", json={"password": "x"})
    assert r.status_code == 400
    r = client.post(f"/api/imports/{imp['id']}/retry")
    assert r.status_code == 200
    # the password was never stored, so reading it again asks again
    assert _wait(client, [imp["id"]])[imp["id"]]["needs"] == "password"
    r = client.post(f"/api/imports/{imp['id']}/cancel")
    assert r.status_code == 200  # nothing to stop: returns the row unchanged
    assert client.get("/api/imports/nope").status_code == 404


def test_member_review_over_http(client, member):
    client.post("/api/members", json={"name": "Sam Doe", "birth_date": "2015-06-01"})
    path = str(PUB / "ccda" / "hl7_CCD_2.xml")
    [imp] = client.post("/api/imports/path", json={"path": path}).json()
    row = _wait(client, [imp["id"]])[imp["id"]]
    assert row["needs"] == "member" and row["patient"]["name"] == "Isabella Jones"
    r = client.post(f"/api/imports/{imp['id']}/review", json={"member_id": member["id"]})
    assert r.status_code == 200
    row = _wait(client, [imp["id"]])[imp["id"]]
    assert row["status"] == "done" and row["member_id"] == member["id"]


def test_events_stream(client, member):
    import threading

    got: list[dict] = []

    def listen():
        with client.stream("GET", "/api/imports/events") as r:
            for line in r.iter_lines():
                if line.startswith("data:"):
                    got.append(json.loads(line[5:]))
                    if got[-1]["status"] in ("done", "failed"):
                        return

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    time.sleep(0.3)
    client.post("/api/imports/path", json={"path": str(GEN / "text" / "knee_notes.md"), "member_id": member["id"]})
    t.join(20)
    assert got and got[-1]["status"] == "done" and got[0]["source"] == "text"


def test_end_to_end_every_fixture(client, member, capsys):
    """A real import of every fixture through HTTP on a temp vault; prints the counts."""
    ids, labels = [], {}
    for p in FIXTURES:
        if not p.exists() or (p.suffix == ".heic" and not heic_decoder_answers()):
            continue  # HEIC needs macOS's decoder service; when it is down that is the Mac, not MEDIKA
        r = client.post("/api/imports/path", json={"path": str(p), "member_id": member["id"]})
        assert r.status_code == 202, (p, r.text)
        for imp in r.json():
            ids.append(imp["id"])
            labels[imp["id"]] = imp["label"]
    rows = _wait(client, ids)
    asked = [i for i, r in rows.items() if r["needs"] == "member"]  # samples naming other people
    for i in asked:
        client.post(f"/api/imports/{i}/review", json={"member_id": member["id"]})
    rows.update(_wait(client, asked))
    pw = [i for i, r in rows.items() if r["needs"] == "password"]
    for i in pw:
        client.post(f"/api/imports/{i}/password", json={"password": "MEDIKA123"})
    rows.update(_wait(client, pw))
    total: dict[str, int] = {}
    lines = []
    for i in ids:
        r = rows[i]
        for k, v in r["counts"].items():
            total[k] = total.get(k, 0) + v
        lines.append(f"{r['label'][:44]:44} {(r.get('origin') or '')[:30]:30} {r['source']:12} {r['status']:12} "
                     f"{r['needs'] or '':6} {json.dumps(r['counts'])}")
    failed = [rows[i] for i in ids if rows[i]["status"] == "failed"]
    with capsys.disabled():
        print("\n" + "\n".join(lines))
        print("TOTAL", json.dumps(total, sort_keys=True))
        recs = client.get("/api/records", params={"member_id": member["id"], "limit": 1}).json()
        print("records page ok:", bool(recs["items"]))
    assert [f["label"] for f in failed] == []  # old_report.doc is kept, but not read: not a failure
    assert total["labs"] > 150 and total["vitals"] > 700 and total["images"] >= 8


def test_path_refuses_folders_holding_the_vault(client, medika_home, monkeypatch):
    monkeypatch.setenv("MEDIKA_IMPORT_ALLOW", str(medika_home.parent.parent))
    r = client.post("/api/imports/path", json={"path": str(medika_home.parent)})
    assert r.status_code == 400 and "holds MEDIKA's own storage" in r.json()["error"]["message"]


def test_dicom_slices_uploaded_together_are_one_study(client, member):
    slices = sorted((GEN / "dicom" / "ct_head_series").glob("*.dcm"))[:3]
    handles = [open(p, "rb") for p in slices]
    try:
        r = client.post("/api/imports", files=[("files[]", (p.name, h, "application/dicom")) for p, h in zip(slices, handles, strict=True)],
                        data={"member_id": member["id"]})
    finally:
        for h in handles:
            h.close()
    assert r.status_code == 202, r.text
    [imp] = r.json()
    assert imp["source"] == "dicom" and imp["label"] == "3 images"
    _wait(client, [imp["id"]])
    recs = client.get("/api/records", params={"member_id": member["id"], "kind": "imaging"}).json()["items"]
    assert len(recs) == 1 and recs[0]["detail"]["images"] == 3


def test_path_refuses_system_locations(client, member):
    """QA: "/etc" queued 278 system files."""
    import pathlib

    for bad in ("/etc", "/System", "/private/var", "/usr/bin", "/Library", str(pathlib.Path.home() / "Library"),
                str(pathlib.Path.home()), "/Volumes/Macintosh HD/etc"):
        if not pathlib.Path(bad).exists():
            continue
        r = client.post("/api/imports/path", json={"path": bad, "member_id": member["id"]})
        assert r.status_code == 400, (bad, r.text)
    assert client.get("/api/imports").json() == []  # nothing was queued


def test_path_caps_the_number_of_files(client, member, tmp_path, monkeypatch):
    from medika.api import imports as api

    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setenv("MEDIKA_IMPORT_ALLOW", str(folder))
    monkeypatch.setattr(api, "MAX_FILES_PER_ADD", 5)
    for i in range(6):
        (folder / f"n{i}.md").write_text("note")
    r = client.post("/api/imports/path", json={"path": str(folder), "member_id": member["id"]})
    assert r.status_code == 400 and "more than 5 files" in r.json()["error"]["message"]


def test_icloud_and_cloud_storage_folders_are_allowed(client, member, tmp_path, monkeypatch):
    """Finder shows iCloud Drive and Dropbox/Google Drive/OneDrive (File Provider) as ordinary
    folders, but they live under ~/Library: drops from them must work; the rest of ~/Library not."""
    home = tmp_path / "home"
    icloud = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Health"
    dropbox = home / "Library" / "CloudStorage" / "Dropbox" / "Medical"
    other = home / "Library" / "Application Support" / "Something"
    for d in (icloud, dropbox, other):
        d.mkdir(parents=True)
        (d / "notes.md").write_bytes((GEN / "text" / "knee_notes.md").read_bytes())
    monkeypatch.setenv("HOME", str(home))
    for ok in (icloud / "notes.md", dropbox):
        r = client.post("/api/imports/path", json={"path": str(ok), "member_id": member["id"]})
        assert r.status_code == 202, (ok, r.text)
    r = client.post("/api/imports/path", json={"path": str(other), "member_id": member["id"]})
    assert r.status_code == 400
    r = client.post("/api/imports/path", json={"path": str(home / "Library" / "Mobile Documents"),
                                               "member_id": member["id"]})
    assert r.status_code == 202  # the iCloud root itself is a fine folder to drop


def test_cloud_placeholders_fail_plainly(client, member, tmp_path, monkeypatch):
    from medika.importers import safety

    home = tmp_path / "home"
    folder = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Labs"
    folder.mkdir(parents=True)
    (folder / ".labs-2025.pdf.icloud").write_bytes(b"bplist00 stub")  # not downloaded (old style)
    (folder / "notes.md").write_bytes((GEN / "text" / "knee_notes.md").read_bytes())
    (folder / "dataless.pdf").write_bytes(b"")  # stands in for an APFS dataless file
    real = safety.is_cloud_placeholder
    monkeypatch.setattr(safety, "is_cloud_placeholder",
                        lambda p: p.name == "dataless.pdf" or real(p))
    monkeypatch.setenv("HOME", str(home))
    rows = client.post("/api/imports/path", json={"path": str(folder), "member_id": member["id"]}).json()
    by = {r["label"]: r for r in rows}
    for name in ("labs-2025.pdf", "dataless.pdf"):
        assert by[name]["status"] == "failed" and "still in iCloud" in by[name]["message"]
        assert by[name]["file_id"] is None
    assert by["notes.md"]["status"] == "queued"
    r = client.post("/api/imports/path", json={"path": str(folder / "dataless.pdf"), "member_id": member["id"]})
    assert r.json()[0]["status"] == "failed" and "Open it once in Finder" in r.json()[0]["message"]


async def test_a_read_that_never_finishes_answers_plainly(queue, jane, monkeypatch):
    import time

    from medika.errors import BadRequest
    from medika.importers import queue as qmod

    monkeypatch.setattr(qmod, "READ_SECONDS", 0.3)
    monkeypatch.setattr(queue, "_create_rows", lambda *a, **k: time.sleep(2) or [])
    with pytest.raises(BadRequest, match="cloud"):
        await queue.submit_path(GEN / "text" / "knee_notes.md", member_id=jane.id)
