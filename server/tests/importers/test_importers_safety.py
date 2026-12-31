"""Hostile and broken archives: zip-slip, absolute paths, symlinks, bombs, lies, passwords."""

from __future__ import annotations

import shutil
import stat
import zipfile

import pytest
from imp_helpers import GEN, run

from medika.importers import safety
from medika.importers.base import ImportProblem
from medika.importers.registry import plan


def _zip(path, entries):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            if isinstance(name, zipfile.ZipInfo):
                zf.writestr(name, data)
            else:
                zf.writestr(name, data)
    return path


NOTE = b"Notes from the visit: blood pressure fine, come back in a year.\n"


def test_zip_slip_and_absolute_paths_stay_inside(tmp_path):
    z = _zip(tmp_path / "evil.zip", [
        ("../../escaped.txt", NOTE), ("/etc/evil.txt", NOTE), ("C:\\windows\\evil.txt", NOTE),
        ("ok/../../../evil2.txt", NOTE), ("fine/note.txt", NOTE),
    ])
    work = tmp_path / "work"
    work.mkdir()
    units = plan(z, work)
    for u in units:
        assert u.path.resolve().is_relative_to(work.resolve()), u.path
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path.parent / "escaped.txt").exists()
    assert not any("evil2" in str(u.path) and not u.path.resolve().is_relative_to(work) for u in units)
    assert safety.safe_name("../../x") is None
    assert safety.safe_name("/etc/passwd") == "etc/passwd"
    assert safety.safe_name("__MACOSX/._a.pdf") is None


def test_symlink_entries_are_skipped(tmp_path):
    z = tmp_path / "link.zip"
    info = zipfile.ZipInfo("passwd-link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    _zip(z, [(info, "/etc/passwd"), ("note.txt", NOTE)])
    with zipfile.ZipFile(z) as zf:
        names = [e.name for e in safety.entries(zf)]
    assert names == ["note.txt"]


def test_zip_bomb_is_refused(tmp_path):
    z = tmp_path / "bomb.zip"
    with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        with zf.open("zeros.txt", "w") as f:
            block = b"\0" * (1024 * 1024)
            for _ in range(64):
                f.write(block)
    with zipfile.ZipFile(z) as zf, pytest.raises(ImportProblem, match="expands far too much"):
        safety.entries(zf)


def test_too_many_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "MAX_ENTRIES", 10)
    z = _zip(tmp_path / "many.zip", [(f"n{i}.txt", NOTE) for i in range(11)])
    with zipfile.ZipFile(z) as zf, pytest.raises(ImportProblem, match="too many files"):
        safety.entries(zf)


def test_entry_larger_than_it_says_is_stopped(tmp_path):
    z = _zip(tmp_path / "liar.zip", [("a.txt", b"x" * 100_000)])
    with zipfile.ZipFile(z) as zf:
        e = safety.entries(zf)[0]
        e.info.file_size = 10  # a header that lies about the size
        with pytest.raises((ImportProblem, zipfile.BadZipFile)):
            with safety.open_entry(zf, e) as f:
                while f.read(4096):
                    pass


def test_password_protected_zip(tmp_path):
    z = _zip(tmp_path / "locked.zip", [("secret.pdf", b"%PDF-1.4 ...")])
    data = bytearray(z.read_bytes())
    # set the "encrypted" flag bit in the local and central headers
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        i = data.find(sig)
        off = 6 if sig == b"PK\x03\x04" else 8
        data[i + off] |= 0x1
    z.write_bytes(bytes(data))
    with zipfile.ZipFile(z) as zf, pytest.raises(ImportProblem, match="password protected"):
        safety.entries(zf)


def test_nesting_depth_is_limited(tmp_path):
    inner = _zip(tmp_path / "l3.zip", [("note.txt", NOTE)])
    mid = _zip(tmp_path / "l2.zip", [("l3.zip", inner.read_bytes())])
    outer = _zip(tmp_path / "l1.zip", [("l2.zip", mid.read_bytes())])
    work = tmp_path / "w"
    work.mkdir()
    units = plan(outer, work)
    assert any(u.source is None and "too many other zips" in (u.problem or "") for u in units)


async def test_hostile_zip_through_the_queue(queue, jane, tmp_path):
    z = _zip(tmp_path / "evil.zip", [("../../../escaped.md", NOTE), ("note.md", NOTE)])
    rows = await run(queue, z, jane.id)
    assert rows and all(r.status == "done" for r in rows)
    assert not (tmp_path.parent.parent / "escaped.md").exists()


def test_folder_walk_skips_symlinks_and_specials(tmp_path):
    import os

    root = tmp_path / "f"
    root.mkdir()
    (root / "a.txt").write_bytes(NOTE)
    (root / ".hidden").write_bytes(NOTE)
    os.symlink("/etc/hosts", root / "hosts-link")
    os.mkfifo(root / "pipe")
    got = sorted(p.name for p in safety.walk_folder(root))
    assert got == ["a.txt"]


def test_unzipped_apple_health_folder_is_one_import(tmp_path):
    with zipfile.ZipFile(GEN / "apple_health" / "export.zip") as zf:
        zf.extractall(tmp_path / "x")
    work = tmp_path / "w"
    work.mkdir()
    units = plan(tmp_path / "x" / "apple_health_export", work)
    assert [u.source for u in units] == ["apple_health"]
    with zipfile.ZipFile(units[0].path) as zf:
        names = zf.namelist()
    assert "export.xml" in names and not any("export_cda" in n or "workout-routes" in n for n in names)


def test_imaging_cd_folder_skips_the_viewer(tmp_path):

    cd = tmp_path / "CD"
    with zipfile.ZipFile(GEN / "dicom" / "imaging_cd_dicomdir.zip") as zf:
        zf.extractall(cd)
    assert (cd / "DICOMDIR").exists()
    (cd / "VIEWER" / "toolbar.png").write_bytes((GEN / "images" / "skin_photo.jpg").read_bytes())
    (cd / "VIEWER" / "LICENSE.TXT").write_text("Viewer licence text. " * 20)
    (cd / "AUTORUN.INF").write_text("[autorun]\nopen=viewer.exe\n")
    (cd / "REPORT.PDF").write_bytes((GEN / "pdf" / "quest_like_lab_report.pdf").read_bytes())
    work = tmp_path / "w"
    work.mkdir()
    units = plan(cd, work)
    assert [u.source for u in units] == ["dicom", "pdf"]


def test_family_folder_with_an_imaging_cd_inside_keeps_everything_else(tmp_path):
    """Found by dropping a mixed folder on the installed app: one imaging disc in a
    subfolder made MEDIKA skip every other record in the folder."""
    root = tmp_path / "Family records"
    cd = root / "Mum knee scan"
    with zipfile.ZipFile(GEN / "dicom" / "imaging_cd_dicomdir.zip") as zf:
        zf.extractall(cd)
    (cd / "VIEWER" / "toolbar.png").write_bytes((GEN / "images" / "skin_photo.jpg").read_bytes())
    (root / "letter.docx").write_bytes((GEN / "text" / "clinic_letter.docx").read_bytes())
    (root / "notes.md").write_bytes((GEN / "text" / "knee_notes.md").read_bytes())
    (root / "labs.pdf").write_bytes((GEN / "pdf" / "quest_like_lab_report.pdf").read_bytes())
    (root / "photo.jpg").write_bytes((GEN / "images" / "phone_photo_lab_report.jpg").read_bytes())
    work = tmp_path / "w"
    work.mkdir()
    units = plan(root, work)
    assert sorted(u.source for u in units) == ["dicom", "image", "pdf", "text", "text"]


def _slices(n: int):
    return sorted((GEN / "dicom" / "ct_head_series").glob("*.dcm"))[:n]


def _plan(root, tmp_path):
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    return plan(root, work)


def test_two_discs_side_by_side_are_two_imports(tmp_path):
    root = tmp_path / "Family"
    for name in ("Mum knee", "Dad chest"):
        with zipfile.ZipFile(GEN / "dicom" / "imaging_cd_dicomdir.zip") as zf:
            zf.extractall(root / name)
    (root / "notes.md").write_bytes((GEN / "text" / "knee_notes.md").read_bytes())
    units = _plan(root, tmp_path)
    dicom = [u for u in units if u.source == "dicom"]
    assert sorted(u.label for u in dicom) == ["Dad chest", "Mum knee"]
    assert all(u.origin == "the Family folder" for u in dicom)
    assert [u.label for u in units if u.source == "text"] == ["notes.md"]


def test_nested_disc_counts_once(tmp_path):
    root = tmp_path / "CD"
    with zipfile.ZipFile(GEN / "dicom" / "imaging_cd_dicomdir.zip") as zf:
        zf.extractall(root)
        zf.extractall(root / "EXTRA" / "OLDDISC")
    units = _plan(root, tmp_path)
    assert [u.source for u in units] == ["dicom"]


def test_scattered_slices_never_hide_other_files(tmp_path):
    root = tmp_path / "Family"
    (root / "Scans").mkdir(parents=True)
    for p in _slices(3):
        shutil.copyfile(p, root / "Scans" / p.name)
    shutil.copyfile(_slices(4)[3], root / "loose.dcm")
    (root / "notes.md").write_bytes((GEN / "text" / "knee_notes.md").read_bytes())
    (root / "icon.png").write_bytes((GEN / "images" / "skin_photo.jpg").read_bytes())
    units = _plan(root, tmp_path)
    assert sorted(u.source for u in units) == ["dicom", "dicom", "image", "text"]
    labels = {u.label for u in units if u.source == "dicom"}
    assert labels == {"Scans", "Family"}


def test_disc_without_dicomdir_found_by_its_images(tmp_path):
    root = tmp_path / "Family"
    disc = root / "Imaging CD"
    (disc / "DICOM").mkdir(parents=True)
    for p in _slices(24):
        shutil.copyfile(p, disc / "DICOM" / p.name)
    (disc / "VIEWER").mkdir()
    (disc / "VIEWER" / "logo.png").write_bytes((GEN / "images" / "skin_photo.jpg").read_bytes())
    (disc / "LICENSE.TXT").write_text("viewer licence")
    (disc / "Radiology report.pdf").write_bytes((GEN / "pdf" / "quest_like_lab_report.pdf").read_bytes())
    (root / "letter.docx").write_bytes((GEN / "text" / "clinic_letter.docx").read_bytes())
    # 24 loose slices at the top would make the dropped folder itself a disc; it is not here
    units = _plan(root, tmp_path)
    assert sorted(u.source for u in units) == ["dicom", "pdf", "text"]
    assert next(u for u in units if u.source == "dicom").label == "Imaging CD"


def test_labels_are_file_names_with_a_separate_origin(tmp_path):
    units = _plan(GEN / "mixed" / "family_records.zip", tmp_path)
    labels = {u.label: u.origin for u in units}
    assert labels["quest_like_lab_report.pdf"] == "family_records.zip"
    assert labels["discharge_summary.pdf"] == "hospital.zip in family_records.zip"
    assert not any("(" in u.label for u in units)
