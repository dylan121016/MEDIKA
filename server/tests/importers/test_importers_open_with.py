"""Files opened with MEDIKA from Mail, Messages or an app's temporary copy are added wherever
they are; folders keep the location guard."""

from __future__ import annotations

from test_importers_api import member  # noqa: F401

REPORT = "Blue Button\nPatient: Jane Doe\nGlucose 92 mg/dL 65-99\n"


def _post(client, path, member):
    return client.post("/api/imports/path", json={"path": str(path), "member_id": member["id"]})


def test_a_file_from_mail_downloads_is_added(client, member, tmp_path, monkeypatch):
    home = tmp_path / "home"
    mail = home / "Library" / "Containers" / "com.apple.mail" / "Data" / "Library" / "Mail Downloads" / "A1B2"
    mail.mkdir(parents=True)
    (mail / "report.txt").write_text(REPORT)
    monkeypatch.setenv("HOME", str(home))
    r = _post(client, mail / "report.txt", member)
    assert r.status_code == 202, r.text
    # the folder itself is still refused: it is app data, not the person's own folder
    r = _post(client, mail, member)
    assert r.status_code == 400 and "app data" in r.json()["error"]["message"]


def test_a_temporary_copy_is_added_but_not_its_folder(client, member, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))  # the temp folder is outside home
    (tmp_path / "elsewhere").mkdir()
    tmp = tmp_path / "T" / "com.apple.Preview"
    tmp.mkdir(parents=True)
    (tmp / "scan.txt").write_text(REPORT)
    assert _post(client, tmp / "scan.txt", member).status_code == 202
    assert _post(client, tmp, member).status_code == 400


def test_never_from_medikas_own_storage(client, member, medika_home):
    inside = medika_home / "stray.txt"
    inside.write_text(REPORT)
    r = _post(client, inside, member)
    assert r.status_code == 400 and "own storage" in r.json()["error"]["message"]
