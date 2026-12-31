"""Report reading stays bound to one visible person, file and collection of saved results."""
import io
import json

import pytest
from PIL import Image

from medika.contracts import MemberCreate, RecordIn
from medika.db.demo import _pdf_bytes
from medika.importers import pdf_pages
from test_file_pages import KEY, LINE, make_pdf


@pytest.fixture
def example(app):
    v = app.state.services.vault
    person = v.create_member(MemberCreate(name="Maya Example"))
    original = v.add_file(make_pdf(), original_name="Results.pdf", kind="pdf", mime="application/pdf")

    def add(*, title="Ferritin", number=38, date="2025-02-07", detail=None, file=original,
            source="pdf", mid=person.id, held=False):
        return v.upsert_record(RecordIn(
            member_id=mid, kind="lab", title=title, file_id=file.id if file else None,
            occurred_at=date, value_num=number, unit="ng/mL", held=held, source=source,
            detail=detail if detail is not None else {
                "source_page": 2, "evidence": LINE, "comment": "Do not share this note"},
        )).record

    return v, person.id, original, add


def url(mid, file):
    return f"/api/members/{mid}/labs?file_id={file.id}"


def test_includes_same_test_history_but_only_the_selected_files_evidence(client, example):
    v, mid, file, add = example
    older = v.add_file(_pdf_bytes([("h1", "Last year")]), kind="pdf")
    other = v.create_member(MemberCreate(name="Pat Example"))
    anchor = add()
    prior = add(file=older, number=24, date="2024-09-16", detail={"evidence": "Private unrelated page"})
    add(file=older, title="Unrelated")
    add(title="Still waiting", held=True)
    add(title="From an archive", source="fhir")
    add(mid=other.id, title="Other person's lab")
    add(title="An unrelated test", source="manual", file=None)

    ordinary = client.get(f"/api/members/{mid}/labs")
    assert LINE not in ordinary.text
    response = client.get(url(mid, file))
    assert response.status_code == 200
    [series] = response.json()
    [past, now] = series["points"]
    assert now["record_id"] == anchor.id and past["record_id"] == prior.id
    assert not past.get("location") and now["file_id"] == file.id
    assert now["location"]["page"] == 2 and now["location"]["line"] == LINE
    assert not any(term in response.text for term in ("Do not share", "Private unrelated", "Other person"))
    assert [s["title"] for s in client.get(url(other.id, file)).json()] == ["Other person's lab"]
    assert client.get(url(mid, file) + "&kind=vital").status_code == 400
    assert client.get(url(mid, file) + "&kind=lab&kind=vital").status_code == 400


def test_hidden_or_switched_profiles_never_yield_page_details(client, example, monkeypatch):
    v, mid, file, add = example
    add()
    other = v.create_member(MemberCreate(name="Second person"))
    add(mid=other.id)
    v.set_lock(other.id, "4192")
    assert client.get(url(mid, file)).status_code == 423
    v.unlock(other.id, "4192")
    v.set_lock(mid, "1192")
    assert client.get(url(mid, file)).status_code == 423
    v.unlock(mid, "1192")
    series = v.lab_series

    def interrupt(*args, **kwargs):
        result = series(*args, **kwargs)
        v.lock_again(mid)
        v.unlock(mid, "1192")
        return result

    monkeypatch.setattr(v, "lab_series", interrupt)
    blocked = client.get(url(mid, file))
    assert blocked.status_code == 423 and LINE not in blocked.text


def test_current_and_legacy_page_coordinates(client, example):
    v, mid, file, add = example
    coords = [0.05, 0.50, 0.85, 0.07]
    add(title="Explicit", detail={"source_page": 9, "box": coords})
    add(title="Legacy", detail={"page": 1, "read_from": "picture", "box": coords})
    add(title="Invalid", detail={"source_page": 0, "page": 1, "read_from": "picture", "box": coords})
    add(title="Long", detail={"source_page": 2, "evidence": "x" * 401, "box": [0.5, 0.1, 1, 1]})
    add(title="OCR", detail={"page": 1, "read_from": "picture", "ocr": True, "box": coords})
    add(title="Ambiguous", detail={"box": coords})
    add(title="Not numbers", detail={"source_page": True, "box": ["x", 0, 1, 0.1]})
    found = {s["title"]: s["latest"]["location"] for s in client.get(url(mid, file)).json()}
    assert found["Explicit"]["page"] == 9 and found["Explicit"]["box"] == coords
    assert found["Legacy"]["page"] == 2 and found["Legacy"]["box"] == coords
    for name in ("Invalid", "OCR", "Ambiguous", "Not numbers"):
        assert not found[name]["page"] and not found[name]["box"]
    assert found["Long"]["page"] == 2 and not found["Long"]["box"] and not found["Long"]["line"]
    photo = v.add_file(b"synthetic thumbnail", kind="image")
    add(title="Photo", file=photo, source="image", detail={"box": coords})
    [result] = client.get(url(mid, photo)).json()
    location = result["latest"]["location"]
    assert location["page"] == 1 and location["box"] == coords


@pytest.mark.parametrize("rotated", [True, False])
def test_marks_only_usable_text_in_one_protected_render(client, example, rotated):
    v, _, _, _ = example
    file = v.add_file(make_pdf(KEY, rotated=rotated), kind="pdf")
    endpoint = f"/api/files/{file.id}/page"
    body = {"page": 2, "lines": [LINE, "", "No such result", "Blood tests"]}
    assert client.post(endpoint, json=body).status_code == 400
    response = client.post(endpoint, json={**body, "password": KEY})
    assert response.status_code == 200
    assert "X-MEDIKA-Mark" not in response.headers and "no-store" in response.headers["Cache-Control"]
    assert LINE not in str(response.headers) and KEY not in str(response.headers)
    first, empty, missing, last = json.loads(response.headers["X-MEDIKA-Marks"])
    assert empty is missing is None
    img = Image.open(io.BytesIO(response.content))
    for x, y, w, h in [first, last]:
        assert (h > w) is rotated and 0 <= x < x + w <= 1 and 0 <= y < y + h <= 1
        ink = img.crop((x * img.width, y * img.height, (x + w) * img.width, (y + h) * img.height))
        assert ink.getextrema()[0][0] < 50
    assert client.post(endpoint, json=body).status_code == 400


def test_no_ambiguous_duplicate_or_unbounded_marks(client, example):
    v, _, file, _ = example
    endpoint = f"/api/files/{file.id}/page"
    response = client.post(endpoint, json={"page": 2, "lines": [LINE, LINE.replace("   ", " ")]})
    assert json.loads(response.headers["X-MEDIKA-Marks"]) == [None, None]
    repeated = v.add_file(make_pdf(repeat=True), kind="pdf")
    response = client.post(f"/api/files/{repeated.id}/page", json={"page": 2, "lines": [LINE]})
    assert json.loads(response.headers["X-MEDIKA-Marks"]) == [None]
    for bad in ({"lines": [LINE] * 49}, {"lines": [KEY * 100]}, {"lines": [True]},
                {"lines": [LINE], "line": LINE}):
        failure = client.post(endpoint, json={"page": 2, **bad})
        assert 400 <= failure.status_code < 500 and KEY not in failure.text and LINE not in failure.text


def test_lock_change_while_finding_marks_drops_the_render(client, example, monkeypatch):
    v, mid, file, add = example
    add()
    v.set_lock(mid, "1192")
    v.unlock(mid, "1192")
    find = pdf_pages._find_line

    def during(*args):
        result = find(*args)
        v.lock_again(mid)
        v.unlock(mid, "1192")
        return result

    monkeypatch.setattr(pdf_pages, "_find_line", during)
    response = client.post(f"/api/files/{file.id}/page", json={"page": 2, "lines": [LINE]})
    assert response.status_code == 423 and LINE not in response.text
