"""The Rivera demo family for the README: every screen has something real to show."""

from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from medika.contracts import RecordQuery
from medika.db.demo import ASSETS, seed
from medika.db.testing import temp_vault


def test_demo_is_fast_complete_and_nothing_waits(tmp_path: Path) -> None:
    v = temp_vault(tmp_path)
    t = time.monotonic()
    result = seed(v, quiet=True)
    assert time.monotonic() - t < 5.0
    people = {m.name.split()[0]: m for m in v.list_members()}
    assert set(people) == {"Elena", "Daniel", "Lucy", "Rosa"}
    assert v.list_members(include_archived=True) == v.list_members()  # nobody archived
    assert v.list_records(RecordQuery(held=True)).items == []  # nothing waiting for review
    assert all(r.reviewed for r in v.list_records(RecordQuery(limit=500)).items)
    assert v.list_imports() == []
    # files, each with a preview; the documents and scans point at them
    files = v.list_files()
    assert len(files) == result["files"] == 8 and all(f.has_preview for f in files)
    assert not any(f.kind == "dicom" for f in files)  # real pictures only, no synthetic phantom
    for kind in ("document", "imaging"):
        for r in v.list_records(RecordQuery(kinds=[kind], limit=50)).items:
            assert r.file_id and v.get_file(r.file_id).has_preview, r.title
    rosa = people["Rosa"].id
    imaging = {r.title: r for r in v.list_records(RecordQuery(member_id=rosa, kinds=["imaging"])).items}
    assert set(imaging) == {"CT head", "Chest X-ray"}
    every_scan = v.list_records(RecordQuery(kinds=["imaging"], limit=50)).items
    assert {v.get_member(r.member_id).name.split()[0] for r in every_scan} == {"Rosa", "Daniel", "Elena", "Lucy"}
    for r in every_scan:  # a short plain report, marked as part of the fictional sample
        assert "Fictional sample report" in r.detail["report"]
        assert v.read_file(r.file_id)[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xdb")
    # Daniel's newest results point at the lab report they were read from
    daniel = people["Daniel"].id
    ldl = v.lab_series(daniel, key="ldl")[0]
    newest = v.get_record(ldl.latest.record_id)
    assert newest.file_id and v.get_file(newest.file_id).original_name.startswith("Lab report")
    assert "LDL Cholesterol" in (v.file_text(newest.file_id) or "")
    # Lucy: the whole childhood schedule, growth since 2, an asthma action plan, the card
    lucy = people["Lucy"].id
    vaccines = v.list_records(RecordQuery(member_id=lucy, kinds=["immunization"], limit=100)).items
    titles = {r.title for r in vaccines}
    for name in ("Hepatitis B vaccine (dose 3)", "Rotavirus vaccine (dose 3)", "Hib vaccine (dose 4)",
                 "Polio vaccine IPV (dose 4)", "Hepatitis A vaccine (dose 2)", "DTaP (dose 5)", "MMR (dose 2)"):
        assert name in titles
    assert sum(1 for r in vaccines if r.file_id) == 18  # those on the card link to its photo
    heights = v.lab_series(lucy, kinds=["vital"], key="height")[0]
    assert heights.count >= 8 and heights.points[0].value < heights.points[-1].value
    assert v.search_records("asthma action plan", member_id=lucy)[0].title == "Asthma action plan"
    # Elena: daily Apple Health data for six months and more
    elena = people["Elena"].id
    trends = {s.key: s for s in v.lab_series(elena, kinds=["vital"])}
    for key in ("steps", "resting_heart_rate", "sleep_hours", "weight", "blood_pressure"):
        assert key in trends and trends[key].count >= 25, key
    assert trends["steps"].count >= 180
    assert date.fromisoformat(trends["steps"].points[0].date) <= date.today() - timedelta(days=183)
    # visits: one upcoming with questions, one past with questions and notes
    visits = v.list_visits()
    upcoming = [x for x in visits if x.visit_date and x.visit_date >= date.today().isoformat()]
    past = [x for x in visits if x.visit_date and x.visit_date < date.today().isoformat()]
    assert any(x.questions for x in upcoming) and any(x.questions and x.after_notes for x in past)
    # allergies with reactions; a stopped medicine
    allergies = v.list_records(RecordQuery(kinds=["allergy"])).items
    assert len(allergies) >= 2 and all(a.detail.get("reaction") for a in allergies)
    assert v.list_records(RecordQuery(kinds=["medication"], status="stopped")).items
    # again: nothing new
    again = seed(v, quiet=True)
    assert again["created"] == 0 and len(v.list_files()) == 8
    v.close()


def test_demo_files_open_in_the_viewer(client: TestClient, app) -> None:
    v = app.state.services.vault
    seed(v, quiet=True)
    for f in v.list_files():
        assert client.get(f"/api/files/{f.id}").status_code == 200
        r = client.get(f"/api/files/{f.id}/preview")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_demo_assets_stay_small() -> None:
    total = sum(p.stat().st_size for p in ASSETS.iterdir() if p.is_file())
    assert total < 3 * 1024 * 1024


def test_sample_images_carry_no_metadata() -> None:
    from PIL import Image

    for p in ASSETS.iterdir():
        if p.suffix.lower() in (".jpg", ".png"):
            im = Image.open(p)
            assert not im.getexif(), p.name  # no EXIF (camera, dates, names)
            assert "comment" not in im.info and "exif" not in im.info, p.name
            assert max(im.size) <= 1200, p.name
