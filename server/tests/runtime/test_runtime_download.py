"""Downloads against a local fake of Hugging Face (302 + x-linked-etag, ranged CDN)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from rt_helpers import StubVault, await_for

from medika import config
from medika.app import create_app
from medika.db.testing import accept_consent
from medika.config import ModelFile, ModelSpec
from medika.runtime import download as dl
from medika.runtime.download import Downloader, DownloadError, NotEnoughSpace
from medika.runtime.manager import LlamaModelManager
from medika.testing import TEST_TOKEN

CHUNK = 64 * 1024


class FakeHF:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.sha = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
        self.plain: set[str] = set()  # served like HF's non-LFS files: git blob sha1, 307
        self.paths: list[str] = []
        self.ranges: list[tuple[str, int]] = []
        self.fail_next = 0
        self.cut_next = 0
        self.no_etag = False
        self.delay = 0.0
        self.allow: int | None = None  # serve this many ranges, then hold the rest at the gate
        self.gate = threading.Event()
        self.served = 0
        hf = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _resolve(self, head: bool):
                hf.paths.append(self.path)
                name = self.path.rsplit("/", 1)[-1]
                if name not in hf.files:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(307 if name in hf.plain else 302)
                self.send_header("Location", f"/cdn/{name}?sig=abc")
                if not hf.no_etag:
                    self.send_header("x-linked-etag", f'"{hf.digest(name)}"')
                self.send_header("x-linked-size", str(len(hf.files[name])))
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_HEAD(self):
                self._resolve(True)

            def do_GET(self):
                if "/resolve/" in self.path:
                    return self._resolve(False)
                if self.path.startswith("/api/models/"):
                    hf.paths.append(self.path)
                    body = json.dumps([
                        {"path": n, "size": len(b), "oid": hf.git_sha(n)}
                        if n in hf.plain else
                        {"path": n, "size": len(b), "oid": hf.git_sha(n),
                         "lfs": {"oid": hf.sha[n], "size": len(b)}}
                        for n, b in hf.files.items()
                    ]).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                name = self.path.split("/cdn/", 1)[1].split("?", 1)[0]
                data = hf.files[name]
                m = re.match(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
                start, end = int(m[1]), int(m[2])
                hf.ranges.append((name, start))
                time.sleep(hf.delay)
                if hf.allow is not None:
                    if hf.served >= hf.allow:
                        hf.gate.wait(60)  # held until the test opens the gate
                        self.send_response(503)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    hf.served += 1
                if hf.fail_next > 0:
                    hf.fail_next -= 1
                    self.send_response(500)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = data[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if hf.cut_next > 0:
                    hf.cut_next -= 1
                    self.wfile.write(body[: len(body) // 2])
                    self.close_connection = True
                    return
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def git_sha(self, name: str) -> str:
        data = self.files[name]
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

    def digest(self, name: str) -> str:
        return self.git_sha(name) if name in self.plain else self.sha[name]

    def close(self):
        self.server.shutdown()


WEIGHTS = os.urandom(10 * CHUNK + 1234)
MMPROJ = os.urandom(3 * CHUNK)
SPEC = ModelSpec(
    id="dl-q4_k_m", name="DL", role="doctor", hf_repo="test/dl",
    files=(ModelFile("dl.gguf", len(WEIGHTS)), ModelFile("mmproj-dl.gguf", len(MMPROJ), "mmproj")),
    main_file="dl.gguf", family="dl", quant="Q4_K_M", context=32768, licence="test",
)


@pytest.fixture
def hf(monkeypatch):
    server = FakeHF({"dl.gguf": WEIGHTS, "mmproj-dl.gguf": MMPROJ})
    monkeypatch.setenv("MEDIKA_HF_ENDPOINT", server.url)
    monkeypatch.setattr(dl, "RETRIES", 4)
    yield server
    server.close()


def final(name: str) -> Path:
    return config.models_dir() / "dl" / name


async def test_download_verifies_and_renames(hf, medika_home):
    seen = []
    d = Downloader(SPEC, chunk=CHUNK, connections=4, on_progress=lambda p: seen.append(p.fraction))
    await d.run()
    assert final("dl.gguf").read_bytes() == WEIGHTS
    assert final("mmproj-dl.gguf").read_bytes() == MMPROJ
    assert not list((config.models_dir() / "dl").glob("*.part"))
    assert not list((config.models_dir() / "dl").glob("*.state"))
    assert len(hf.ranges) == 11 + 3
    assert seen[-1] == 1.0
    # nothing to do the second time
    hf.ranges.clear()
    await Downloader(SPEC, chunk=CHUNK).run()
    assert hf.ranges == []


async def test_cancel_and_resume_fetches_only_what_is_missing(hf, medika_home):
    # Deterministic under load: the server serves 4 ranges, then holds every other request
    # at a gate, so the cancel always lands with the file part-done (however slow the Mac).
    hf.allow = 4
    d = Downloader(SPEC, chunk=CHUNK, connections=2)
    task = asyncio.create_task(d.run())
    state_file = final("dl.gguf.state")

    def four_saved() -> bool:
        try:
            return len(json.loads(state_file.read_text())["done"]) >= 4
        except (OSError, ValueError, KeyError):
            return False

    assert await await_for(four_saved, timeout=60), "the first ranges never finished"
    d.cancel()
    task.cancel()  # what the manager does: stop waiting on held requests too
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 30)
    hf.gate.set()
    hf.allow = None
    part = final("dl.gguf.part")
    state = json.loads(state_file.read_text())
    assert part.exists() and part.stat().st_size == len(WEIGHTS)
    assert state["digest"] == hf.sha["dl.gguf"] and len(state["done"]) == 4
    done_before = set(state["done"])
    hf.ranges.clear()
    await Downloader(SPEC, chunk=CHUNK, connections=4).run()
    fetched = {off for name, off in hf.ranges if name == "dl.gguf"}
    assert fetched.isdisjoint(done_before)
    assert len(fetched) == 11 - len(done_before)
    assert final("dl.gguf").read_bytes() == WEIGHTS


async def test_resumes_the_leads_pdl_state_format(hf, medika_home):
    d = config.models_dir() / "dl"
    d.mkdir(parents=True)
    part = d / "dl.gguf.part"
    with open(part, "wb") as fh:
        fh.truncate(len(WEIGHTS))
        fh.seek(0)
        fh.write(WEIGHTS[: 3 * CHUNK])
    (d / "dl.gguf.state").write_text(json.dumps([0, CHUNK, 2 * CHUNK]))  # pdl.py: bare list
    await Downloader(SPEC, chunk=CHUNK).run()
    assert {off for name, off in hf.ranges if name == "dl.gguf"} == set(range(3 * CHUNK, len(WEIGHTS), CHUNK))
    assert final("dl.gguf").read_bytes() == WEIGHTS


async def test_damaged_download_is_thrown_away(hf, medika_home):
    hf.sha["dl.gguf"] = "0" * 64
    with pytest.raises(DownloadError, match="damaged"):
        await Downloader(SPEC, chunk=CHUNK).run()
    assert not final("dl.gguf").exists()
    assert not final("dl.gguf.part").exists() and not final("dl.gguf.state").exists()


async def test_retries_errors_and_short_reads(hf, medika_home, monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    hf.fail_next = 2
    hf.cut_next = 1
    await Downloader(SPEC, chunk=CHUNK, connections=1).run()
    assert final("dl.gguf").read_bytes() == WEIGHTS


_real_sleep = asyncio.sleep


async def _fast_sleep(delay, result=None):
    return await _real_sleep(0, result)


async def test_sha_from_tree_api_when_header_missing(hf, medika_home):
    hf.no_etag = True
    await Downloader(SPEC, chunk=CHUNK).run()
    assert final("dl.gguf").read_bytes() == WEIGHTS


async def test_checks_disk_space_first(hf, medika_home, monkeypatch):
    class Usage:
        free = 1000

    monkeypatch.setattr(dl.shutil, "disk_usage", lambda p: Usage)
    with pytest.raises(NotEnoughSpace, match="free space"):
        await Downloader(SPEC, chunk=CHUNK).run()
    assert hf.ranges == []


async def test_size_change_on_server_is_refused(hf, medika_home):
    hf.files["dl.gguf"] = WEIGHTS + b"x"
    hf.sha["dl.gguf"] = hashlib.sha256(hf.files["dl.gguf"]).hexdigest()
    with pytest.raises(DownloadError, match="changed"):
        await Downloader(SPEC, chunk=CHUNK).run()


async def test_plain_files_pinned_revision_and_outbound_count(hf, medika_home):
    from medika.events import network

    hf.plain = {"mmproj-dl.gguf"}  # stands in for a specialist's small JSON file
    pinned = ModelSpec(**{**SPEC.__dict__, "revision": "abc123"})
    before = network.outbound_since_launch
    await Downloader(pinned, chunk=CHUNK).run()
    assert final("mmproj-dl.gguf").read_bytes() == MMPROJ
    assert all("/resolve/abc123/" in p for p in hf.paths)
    # one HEAD per file (redirect not followed) + each range GET and its redirect hop
    assert network.outbound_since_launch - before == 2 + 2 * (11 + 3)


async def test_plain_file_digest_from_tree_api_and_damage(hf, medika_home):
    hf.plain = {"mmproj-dl.gguf"}
    hf.no_etag = True
    await Downloader(SPEC, chunk=CHUNK).run()
    assert final("mmproj-dl.gguf").read_bytes() == MMPROJ
    assert any("/tree/main" in p for p in hf.paths)
    final("mmproj-dl.gguf").unlink()
    hf.files["mmproj-dl.gguf"] = os.urandom(len(MMPROJ))  # served bytes no longer match
    hf.no_etag = False
    good = hf.git_sha
    hf.git_sha = lambda n: "0" * 40 if n == "mmproj-dl.gguf" else good(n)
    with pytest.raises(DownloadError, match="damaged"):
        await Downloader(SPEC, chunk=CHUNK).run()


def test_progress_words():
    p = dl.Progress(done=12_300_000_000, total=51_700_000_000, rate=50e6)
    assert p.message() == "12.3 of 51.7 GB · about 13 minutes left"
    assert dl.Progress(done=12_000_000, total=430_900_000).message() == "12 of 431 MB"
    assert dl.eta_words(30) == "about a minute left"
    assert dl.eta_words(4 * 3600) == "about 4 hours left"


# ---------------------------------------------------------------- through the API


SMALL = ModelSpec(
    id="dl-small", name="DL small", role="doctor", hf_repo="test/dl",
    files=(ModelFile("dl.gguf", len(WEIGHTS)), ModelFile("mmproj-dl.gguf", len(MMPROJ), "mmproj")),
    main_file="dl.gguf", family="dl", quant="Q4_K_M", context=32768, licence="test",
)


@pytest.fixture
def api(hf, medika_home, monkeypatch):
    from medika.config import MemoryTier

    monkeypatch.setattr(config, "MODEL_CATALOGUE", (SMALL,))
    monkeypatch.setattr(config, "MEMORY_TIERS", (
        MemoryTier("all", 0, None, doctor="dl-small", fallback=None, clerk=None,
                   clerk_policy="none", clerk_by_default=False, resident_gb=1),
    ))
    manager = LlamaModelManager(medika_home, StubVault(), memory_gb=16)
    app = create_app(token=TEST_TOKEN, model_manager=manager)
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        yield c


def test_models_api_download_cancel_delete(api):
    r = api.get("/api/models")
    assert r.status_code == 200
    assert [(m["id"], m["state"], m["recommended"]) for m in r.json()] == [
        ("dl-small", "missing", True)]
    assert api.get("/api/status").json()["ready"] is False

    r = api.post("/api/models/dl-small/download")
    assert r.status_code == 202 and r.json()["state"] == "downloading"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        st = api.get("/api/models").json()[0]
        if st["state"] == "ready":
            break
        time.sleep(0.05)
    assert st["state"] == "ready", st
    assert api.get("/api/status").json()["ready"] is True

    assert api.post("/api/models/nope/download").status_code == 404
    assert api.post("/api/models/dl-small/cancel").json()["state"] == "ready"
    assert api.delete("/api/models/dl-small").status_code == 204
    assert api.get("/api/models").json()[0]["state"] == "missing"
    assert not final("dl.gguf").exists()


def test_models_events_stream_starts_with_current_state(api):
    with api.stream("GET", "/api/models/events") as r:
        assert r.status_code == 200
        lines = []
        for line in r.iter_lines():
            lines.append(line)
            if line.startswith("data:"):
                break
    assert lines[0] == "event: model"
    assert json.loads(lines[1][5:])["id"] == "dl-small"
