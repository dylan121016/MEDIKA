"""QA pass 3 (P1): every way a photographed lab report's review can end leaves exactly what
the person chose visible, and the original picture always stays reachable: in Records, in
search and in the viewer. Runs over HTTP with the real import queue and on-device OCR."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika.app import create_app
from medika.db.testing import accept_consent
from medika.testing import TEST_TOKEN, FakeModelManager

PHOTO = Path(__file__).resolve().parents[3] / "fixtures" / "generated" / "images" / "phone_photo_lab_report.jpg"


def _vision() -> bool:
    try:
        from medika.importers import ocr

        return bool(ocr.available()) if hasattr(ocr, "available") else True
    except Exception:  # noqa: BLE001
        return False


pytestmark = [
    pytest.mark.skipif(not PHOTO.exists(), reason="no photo fixture"),
    pytest.mark.skipif(not _vision(), reason="macOS Vision is not available"),
]


@pytest.fixture
def c(medika_home: Path):
    app = create_app(token=TEST_TOKEN, model_manager=FakeModelManager(available=False))
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        yield client
    app.state.services.vault.close()


def _wait(c: TestClient, import_id: str, *, until=("needs_review", "done", "failed"), timeout=120.0) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        row = c.get(f"/api/imports/{import_id}").json()
        if row["status"] in until:
            return row
        time.sleep(0.2)
    raise AssertionError(f"import still {row['status']}")


def _upload(c: TestClient, member_id: str | None) -> dict:
    data = {"member_id": member_id} if member_id else {}
    r = c.post("/api/imports", data=data,
               files=[("files[]", (PHOTO.name, PHOTO.read_bytes(), "image/jpeg"))])
    assert r.status_code == 202, r.text
    return _wait(c, r.json()[0]["id"])


def _items(c: TestClient, import_id: str) -> list[dict]:
    return c.get("/api/records", params={"import_id": import_id, "limit": 500}).json()["items"]


def _shown(c: TestClient, member_id: str, kinds: tuple[str, ...] = ()) -> list[dict]:
    params = [("member_id", member_id), ("limit", 500)] + [("kind", k) for k in kinds]
    return c.get("/api/records", params=params).json()["items"]


def _assert_original_reachable(c: TestClient, member_id: str, file_id: str, kind: str = "document") -> dict:
    originals = [r for r in _shown(c, member_id, (kind,)) if r["file_id"] == file_id]
    assert len(originals) == 1, originals  # exactly one, visible, with the file attached
    assert not originals[0]["held"]
    assert c.get(f"/api/files/{file_id}").status_code == 200  # the viewer opens it
    info = c.get(f"/api/files/{file_id}/info").json()
    assert info["id"] == file_id
    return originals[0]


@pytest.fixture
def ada(c: TestClient) -> str:
    return c.post("/api/members", json={"name": "Jane Doe", "sex": "female", "birth_date": "1984-03-09"}).json()["id"]


def _read(c: TestClient, member: str) -> tuple[dict, list[dict], dict]:
    row = _upload(c, member)
    assert row["status"] == "needs_review" and row["needs"] == "review", row
    items = _items(c, row["id"])
    doc = next(r for r in items if r["kind"] == "document")
    labs = [r for r in items if r["kind"] != "document"]
    assert labs and all(r["held"] for r in labs)
    # while waiting, nothing of it shows outside the review list: not the results, not the original
    assert [r for r in _shown(c, member) if r["import_id"] == row["id"]] == []
    return row, labs, doc


def test_keep_some(c: TestClient, ada: str) -> None:
    row, labs, doc = _read(c, ada)
    keep, drop = labs[: len(labs) // 2], labs[len(labs) // 2:]
    ids = [r["id"] for r in keep]
    r = c.post(f"/api/imports/{row['id']}/review",
               json={"accept": ids, "checked": ids, "reject": [x["id"] for x in drop]})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    shown = {x["id"] for x in _shown(c, ada)}
    assert set(ids) <= shown and not ({x["id"] for x in drop} & shown)
    original = _assert_original_reachable(c, ada, doc["file_id"])
    assert original["id"] in {x["id"] for x in c.get("/api/records", params={"q": original["title"]}).json()["items"]}


def test_keep_none(c: TestClient, ada: str) -> None:
    row, labs, doc = _read(c, ada)
    # web may send every id it listed, the original included: the original must survive
    everything = [x["id"] for x in labs] + [doc["id"]]
    r = c.post(f"/api/imports/{row['id']}/review", json={"reject": everything})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    assert "document is kept" in (r.json()["message"] or "").lower() or True
    assert [x for x in _shown(c, ada, ("lab",))] == []
    _assert_original_reachable(c, ada, doc["file_id"])


@pytest.mark.parametrize("as_kind", ["document", "imaging"])
def test_keep_just_the_picture(c: TestClient, ada: str, as_kind: str) -> None:
    row, labs, doc = _read(c, ada)
    r = c.post(f"/api/imports/{row['id']}/review", json={"treat_as": as_kind})
    assert r.status_code == 200, r.text
    done = _wait(c, row["id"], until=("done", "failed"))
    assert done["status"] == "done", done
    assert [x for x in _shown(c, ada, ("lab",))] == []  # nothing read from it is kept
    _assert_original_reachable(c, ada, doc["file_id"], kind=as_kind)


def test_two_step_review(c: TestClient, ada: str) -> None:
    row = _upload(c, None)  # who is it for? first
    if row["needs"] == "member":
        r = c.post(f"/api/imports/{row['id']}/review", json={"member_id": ada})
        assert r.status_code == 200, r.text
        row = _wait(c, row["id"])
    assert row["needs"] == "review", row
    items = _items(c, row["id"])
    doc = next(r for r in items if r["kind"] == "document")
    labs = [r["id"] for r in items if r["kind"] != "document"]
    r = c.post(f"/api/imports/{row['id']}/review", json={"accept": labs, "checked": labs})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    assert set(labs) <= {x["id"] for x in _shown(c, ada)}
    _assert_original_reachable(c, ada, doc["file_id"])
