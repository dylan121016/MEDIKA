"""The import events stream over real HTTP: every step a row goes through reaches a
listener, including the last one (QA: rows stuck at "Checking who this is about…")."""

from __future__ import annotations

import json
import threading
import time

from imp_helpers import GEN


def _listen(client, got: list, stop: threading.Event, ready: threading.Event):
    try:
        with client.stream("GET", "/api/imports/events") as r:
            ready.set()
            for line in r.iter_lines():
                if line.startswith("data:"):
                    got.append(json.loads(line[5:]))
                if stop.is_set():
                    return
    except Exception:  # the app closing the stream at the end of the test
        return


def test_caution_event_reaches_the_stream(client):
    maya = client.post("/api/members", json={"name": "Maya Doe", "birth_date": "2012-04-01"}).json()
    for name in ("va_blue_button.txt", "knee_notes.md"):
        pass
    files = [GEN / "text" / "va_blue_button.txt", GEN / "ccda" / "epic_style_quirks.xml",
             GEN / "dicom" / "ct_head_series" / "IM0001.dcm"]
    for f in files:
        got: list[dict] = []
        stop, ready = threading.Event(), threading.Event()
        t = threading.Thread(target=_listen, args=(client, got, stop, ready), daemon=True)
        t.start()
        assert ready.wait(10)
        time.sleep(0.2)
        [imp] = client.post("/api/imports/path", json={"path": str(f), "member_id": maya["id"]}).json()
        end = time.monotonic() + 60
        while time.monotonic() < end:
            mine = [e for e in got if e["id"] == imp["id"]]
            if mine and mine[-1]["status"] in ("needs_review", "done", "failed"):
                break
            time.sleep(0.05)
        stop.set()
        mine = [e for e in got if e["id"] == imp["id"]]
        final = client.get(f"/api/imports/{imp['id']}").json()
        assert mine, f.name
        assert mine[-1]["status"] == final["status"] == "needs_review", (f.name, [(e["status"], e["message"]) for e in mine])
        assert mine[-1]["needs"] == "member" and "Maya" in mine[-1]["message"]


def test_a_late_listener_still_sees_the_final_state(client):
    """The page fetched the list, the server moved on, then the page subscribed: the stream
    starts with the current state of recent imports, so nothing stays stuck."""
    maya = client.post("/api/members", json={"name": "Maya Doe", "birth_date": "2012-04-01"}).json()
    [imp] = client.post("/api/imports/path", json={"path": str(GEN / "text" / "va_blue_button.txt"),
                                                   "member_id": maya["id"]}).json()
    end = time.monotonic() + 60
    while client.get(f"/api/imports/{imp['id']}").json()["status"] in ("queued", "reading"):
        assert time.monotonic() < end
        time.sleep(0.05)
    got: list[dict] = []
    stop, ready = threading.Event(), threading.Event()
    t = threading.Thread(target=_listen, args=(client, got, stop, ready), daemon=True)
    t.start()
    end = time.monotonic() + 10
    while not any(e["id"] == imp["id"] for e in got):
        assert time.monotonic() < end, "no snapshot on subscribe"
        time.sleep(0.05)
    stop.set()
    row = next(e for e in got if e["id"] == imp["id"])
    assert row["status"] == "needs_review" and row["needs"] == "member"
