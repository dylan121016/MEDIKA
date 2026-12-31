"""Foundation: the app boots, auth holds, status and consent work, the schema creates,
every API route in design §7 is declared, and the fakes behave like the contracts say."""

from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika import cli, config, db
from medika.app import WEBDIST, create_app
from medika.db.testing import accept_consent
from medika.contracts import (
    ANSWER_CARD_FENCE,
    AnswerCard,
    ChatMessage,
    ModelClient,
    ModelManager,
    SSEEvent,
    ToolSpec,
)
from medika.events import EventHub
from medika.sse import _frames
from medika.testing import (
    CANNED_ANSWER,
    CANNED_CARD,
    TEST_TOKEN,
    FakeModelClient,
    FakeModelManager,
)


def _is_error(body: dict, code: str) -> None:
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


# ---------------------------------------------------------------- boot and auth


def test_app_boots_on_temp_home(client: TestClient, medika_home: Path) -> None:
    assert config.vault_dir() == medika_home
    assert medika_home.is_dir()
    assert stat.S_IMODE(medika_home.stat().st_mode) == 0o700
    assert client.get("/api/status").status_code == 200


def test_401_without_token(anon: TestClient) -> None:
    r = anon.get("/api/status")
    assert r.status_code == 401
    _is_error(r.json(), "unauthorized")
    assert "default-src 'self'" in r.headers["content-security-policy"]

    assert anon.get("/api/status", headers={"X-MEDIKA-Token": "wrong"}).status_code == 401
    assert anon.get("/api/status?token=" + TEST_TOKEN).status_code == 401  # query only for pages
    page = anon.get("/")
    assert page.status_code == 401
    assert "text/html" in page.headers["content-type"]


def test_first_page_load_sets_cookie_and_strips_token(anon: TestClient) -> None:
    r = anon.get(f"/timeline?token={TEST_TOKEN}&month=2026-01")
    assert r.status_code == 303
    root, rest = r.headers["location"].split("/timeline")
    assert root.startswith("/_medika/") and rest == "?month=2026-01"
    assert TEST_TOKEN not in r.headers["location"]
    assert r.headers["cache-control"] == "no-store"
    cookie = r.headers["set-cookie"]
    assert f"Path={root}/" in cookie and TEST_TOKEN not in cookie
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()
    assert anon.get(root + "/api/status").status_code == 200
    assert anon.get(root + "/api/status").headers["cache-control"] == "no-store"
    assert anon.get("/api/status").status_code == 401
    assert anon.get("/?token=wrong").status_code == 401

    # A browser credential is neither the launch secret nor a general API token.
    browser_key = anon.cookies[config.TOKEN_COOKIE]
    anon.cookies.clear()
    assert anon.get(root + "/api/status").status_code == 401
    assert anon.get("/api/status", headers={config.TOKEN_HEADER: browser_key}).status_code == 401
    anon.cookies.set(config.TOKEN_COOKIE, TEST_TOKEN)
    assert anon.get(root + "/api/status").status_code == 401
    assert anon.get("/api/status").status_code == 401


def test_browser_requests_check_origin_and_fetch_site(anon: TestClient) -> None:
    root = anon.get("/?token=" + TEST_TOKEN).headers["location"]
    url = root + "api/status"
    for fields in ({"origin": "null"}, {"origin": "http://testserver:9000"},
                   {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}):
        assert anon.get(url, headers=fields).status_code == 401
    same = {"sec-fetch-site": "same-origin", "origin": "http://testserver"}
    assert anon.get(url, headers=same).status_code == 200
    assert anon.get(root, headers={"sec-fetch-site": "none"}).status_code == 200
    assert anon.get(root + "api/status?token=" + TEST_TOKEN, headers={"cookie": ""}).status_code == 401
    # Reopening the launch link keeps the first tab working.
    assert anon.get("/?token=" + TEST_TOKEN).headers["location"] == root
    assert anon.get(url).status_code == 200


def test_security_headers(client: TestClient) -> None:
    r = client.get("/api/status")
    assert r.headers["content-security-policy"].startswith("default-src 'self'")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


# ---------------------------------------------------------------- status and consent


def test_status(client: TestClient, fake_models: FakeModelManager) -> None:
    body = client.get("/api/status").json()
    assert body["app"] == config.APP_NAME == "MEDIKA"
    assert body["version"] == config.VERSION
    assert body["consent_accepted"] is True  # the shared `app` fixture accepts it (consent gate)
    assert body["onboarding_done"] is False
    assert isinstance(body["vault"]["encrypted"], bool)  # SQLCipher when available
    assert body["memory_gb"] > 0
    assert body["ready"] is True
    assert "models" not in body  # model details live only under /api/models


def test_status_without_model_manager(medika_home: Path) -> None:
    app = create_app(token=TEST_TOKEN)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        r = c.get("/api/status")
        assert r.status_code == 200 and isinstance(r.json()["ready"], bool)


def test_consent_round_trip(client: TestClient) -> None:
    r = client.post("/api/consent", json={"accepted": True})
    assert r.status_code == 200
    first = r.json()
    assert first["consent_accepted"] is True and first["accepted_at"].endswith("Z")
    assert client.get("/api/status").json()["consent_accepted"] is True

    again = client.post("/api/consent", json={"accepted": True}).json()
    assert again["accepted_at"] == first["accepted_at"]  # the first acceptance is kept

    r = client.post("/api/consent", json={"accepted": False})
    assert r.status_code == 400
    _is_error(r.json(), "consent_required")

    r = client.post("/api/consent", json={})
    assert r.status_code == 422
    _is_error(r.json(), "invalid_request")


def test_onboarding_round_trip(client: TestClient) -> None:
    assert client.post("/api/onboarding", json={"done": True}).json()["onboarding_done"] is True
    assert client.get("/api/status").json()["onboarding_done"] is True
    assert client.post("/api/onboarding", json={"done": False}).json()["onboarding_done"] is False


def test_consent_survives_restart(medika_home: Path) -> None:
    for _ in range(2):
        app = create_app(token=TEST_TOKEN)
        with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
            c.post("/api/consent", json={"accepted": True})
    app = create_app(token=TEST_TOKEN)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.get("/api/status").json()["consent_accepted"] is True


# ---------------------------------------------------------------- schema


EXPECTED_TABLES = {
    "meta", "members", "files", "imports", "records", "records_fts",
    "conversations", "messages", "visits",
}


def test_schema_creates(medika_home: Path) -> None:
    config.ensure_vault_dir()
    conn = db.open_db(medika_home)
    names = {
        r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert EXPECTED_TABLES <= names
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert db.migrate(conn) == db.SCHEMA_VERSION  # idempotent
    conn.execute("INSERT INTO meta(key, value) VALUES ('probe', '1')")  # opens -wal/-shm
    db_file = config.db_path(medika_home)
    for f in (db_file, db_file.with_name(db_file.name + "-wal"), db_file.with_name(db_file.name + "-shm")):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    # FTS: contentless_delete lets the vault replace a record's row by rowid.
    conn.execute("INSERT INTO records_fts(rowid, title, summary) VALUES (7, 'LDL cholesterol', 'high')")
    hit = conn.execute("SELECT rowid FROM records_fts WHERE records_fts MATCH 'ldl'").fetchall()
    assert [r[0] for r in hit] == [7]
    conn.execute("DELETE FROM records_fts WHERE rowid = 7")
    assert conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH 'ldl'").fetchone()[0] == 0

    # The UNIQUE(member_id, dedupe_key) upsert target exists.
    now = "2026-12-07T00:00:00Z"
    conn.execute(
        "INSERT INTO members(id, name, color, created_at, updated_at) VALUES ('m1','Ada','fern',?,?)",
        (now, now),
    )
    insert = (
        "INSERT INTO records(id, member_id, kind, title, source, dedupe_key, created_at, updated_at) "
        "VALUES (?, 'm1', 'lab', 'LDL', 'manual', 'k1', ?, ?) "
        "ON CONFLICT(member_id, dedupe_key) DO UPDATE SET updated_at = excluded.updated_at"
    )
    conn.execute(insert, ("r1", now, now))
    conn.execute(insert, ("r2", now, now))
    assert conn.execute("SELECT count(*) FROM records").fetchone()[0] == 1
    conn.close()


# ---------------------------------------------------------------- the API surface (design §7)


DESIGN_ENDPOINTS = [
    ("GET", "/api/status"), ("POST", "/api/consent"),
    ("GET", "/api/settings"), ("PUT", "/api/settings"),
    ("POST", "/api/vault/export"), ("POST", "/api/vault/erase"),
    ("POST", "/api/vault/restore"), ("POST", "/api/onboarding"),
    ("GET", "/api/models"), ("POST", "/api/models/{model_id}/download"),
    ("POST", "/api/models/{model_id}/cancel"), ("DELETE", "/api/models/{model_id}"),
    ("GET", "/api/models/events"),
    ("GET", "/api/members"), ("POST", "/api/members"),
    ("GET", "/api/members/{member_id}"), ("PATCH", "/api/members/{member_id}"),
    ("DELETE", "/api/members/{member_id}"), ("GET", "/api/members/{member_id}/overview"),
    ("GET", "/api/records"), ("POST", "/api/records"),
    ("GET", "/api/records/{record_id}"), ("PATCH", "/api/records/{record_id}"),
    ("DELETE", "/api/records/{record_id}"),
    ("GET", "/api/members/{member_id}/labs"), ("GET", "/api/members/{member_id}/timeline"),
    ("GET", "/api/files/{file_id}"), ("GET", "/api/files/{file_id}/preview"),
    ("POST", "/api/imports"), ("POST", "/api/imports/path"), ("GET", "/api/imports"),
    ("GET", "/api/imports/{import_id}"), ("GET", "/api/imports/events"),
    ("POST", "/api/imports/{import_id}/review"),
    ("GET", "/api/conversations"), ("POST", "/api/conversations"),
    ("GET", "/api/conversations/{conversation_id}"),
    ("DELETE", "/api/conversations/{conversation_id}"),
    ("POST", "/api/conversations/{conversation_id}/messages"),
    ("POST", "/api/explain"), ("POST", "/api/upload"),
    ("GET", "/api/visits"), ("POST", "/api/visits"),
    ("GET", "/api/visits/{visit_id}"), ("PATCH", "/api/visits/{visit_id}"),
    ("DELETE", "/api/visits/{visit_id}"), ("POST", "/api/visits/{visit_id}/brief"),
    ("GET", "/api/visits/{visit_id}/brief.html"),
    # lead decisions and approved additions (D28-D38)
    ("PUT", "/api/members/{member_id}/lock"), ("DELETE", "/api/members/{member_id}/lock"),
    ("POST", "/api/members/{member_id}/unlock"),
    ("POST", "/api/members/{member_id}/lock/reset-nonce"),
    ("GET", "/api/suggestions"), ("GET", "/api/references/{reference_id}"),
    ("GET", "/api/vault/usage"), ("POST", "/api/imports/{import_id}/password"),
]


def test_every_design_endpoint_is_declared(app) -> None:
    declared = {
        (method.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        for method in ops
    }
    missing = [e for e in DESIGN_ENDPOINTS if e not in declared]
    assert not missing, missing


def test_stubs_answer_501_with_error_shape(client: TestClient, app) -> None:
    """Whatever is still a stub answers 501 with the standard error shape. The list is
    derived from the live routes, so it shrinks by itself as builders land features."""
    import re

    paths = app.openapi()["paths"]
    stubs = []
    for path, ops in paths.items():
        for method, op in ops.items():
            if method not in ("get", "delete"):
                continue  # no bodies needed; POST/PUT/PATCH would mostly answer 422
            if "text/event-stream" in op.get("responses", {}).get("200", {}).get("content", {}):
                continue  # live streams would never end
            url = re.sub(r"\{[^}]+\}", "01JNOTAREALID0000000000000", path)
            r = client.request(method.upper(), url)
            if r.status_code == 501:
                _is_error(r.json(), "not_implemented")
                stubs.append(f"{method.upper()} {path}")
    print(f"{len(stubs)} GET/DELETE stubs left:", *stubs, sep="\n  ")

    # Streams and multipart stubs keep the same shape until their owners land them.
    for r in (
        client.post("/api/conversations/01JABC/messages", json={"content": "hello"}),
        client.post("/api/imports", files=[("files[]", ("a.txt", b"hi", "text/plain"))]),
    ):
        if r.status_code == 501:
            _is_error(r.json(), "not_implemented")


def test_unknown_api_path_is_404_json(client: TestClient) -> None:
    r = client.get("/api/nope")
    assert r.status_code == 404
    _is_error(r.json(), "not_found")
    r = client.put("/api/status")
    assert r.status_code == 405
    _is_error(r.json(), "method_not_allowed")


def test_web_app_with_index_fallback(client: TestClient) -> None:
    if not (WEBDIST / "index.html").is_file():
        pytest.skip("web not built")
    for path in ("/", "/person/01JABC", "/settings"):
        r = client.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "<div id=\"root\">" in r.text
    assert client.get("/assets/does-not-exist.js").status_code == 404
    assert client.get("/../pyproject.toml").status_code in (401, 404)


# ---------------------------------------------------------------- fakes and SSE


def test_fakes_satisfy_protocols() -> None:
    assert isinstance(FakeModelClient(), ModelClient)
    assert isinstance(FakeModelManager(), ModelManager)


async def test_fake_model_streams() -> None:
    manager = FakeModelManager()
    model = await manager.ensure_loaded("doctor")
    chunks = [c async for c in model.stream([ChatMessage(role="user", content="headache")])]
    kinds = [c.kind for c in chunks]
    assert kinds[0] == "reasoning" and kinds[-1] == "done"
    assert kinds.index("text") > max(i for i, k in enumerate(kinds) if k == "reasoning")
    text = "".join(c.text for c in chunks if c.kind == "text")
    assert text == CANNED_ANSWER
    fence = f"```{ANSWER_CARD_FENCE}\n"
    assert sum(1 for c in chunks if c.kind == "text") > 10  # the fence spans many chunks
    card_json = text.split(fence, 1)[1].rsplit("```", 1)[0]
    assert AnswerCard.model_validate_json(card_json) == CANNED_CARD

    quiet = [c async for c in model.stream([ChatMessage(role="user", content="x")], thinking=False)]
    assert "reasoning" not in {c.kind for c in quiet}


async def test_fake_model_tool_call_then_answer() -> None:
    model = FakeModelClient(tool_arguments={"query": "LDL"})
    tools = [ToolSpec(name="search_records", description="Search", parameters={"type": "object"})]
    msgs = [ChatMessage(role="user", content="How is my LDL?")]
    first = await model.chat(msgs, tools=tools)
    assert first.finish_reason == "tool_calls" and first.content == ""
    call = first.tool_calls[0]
    assert (call.name, call.arguments) == ("search_records", {"query": "LDL"})

    msgs += [
        ChatMessage(role="assistant", tool_calls=[call]),
        ChatMessage(role="tool", tool_call_id=call.id, name=call.name, content="[]"),
    ]
    second = await model.chat(msgs, tools=tools)
    assert second.tool_calls == [] and second.content == CANNED_ANSWER

    streamed = [c async for c in model.stream(msgs[:1], tools=tools)]
    assert [c.kind for c in streamed if c.kind != "reasoning"] == ["tool_call", "done"]


async def test_fake_json_schema_forces_thinking_off() -> None:
    model = FakeModelClient()
    result = await model.chat(
        [ChatMessage(role="user", content="card please")],
        json_schema=AnswerCard.model_json_schema(), thinking=True,
    )
    assert result.reasoning is None and model.calls[-1]["thinking"] is False
    assert AnswerCard.model_validate_json(result.content) == CANNED_CARD


async def test_sse_frames_encode_and_end_with_error_on_failure() -> None:
    async def events():
        yield SSEEvent.status("Reading your records…")
        yield SSEEvent.token("Hello")
        raise RuntimeError("boom")

    frames = [f async for f in _frames(events(), keepalive=5)]
    assert frames[0] == b'event: status\ndata: {"text":"Reading your records\xe2\x80\xa6"}\n\n'
    assert frames[1] == b'event: token\ndata: {"text":"Hello"}\n\n'
    assert frames[2].startswith(b"event: error\ndata: ")
    assert json.loads(frames[2].split(b"data: ", 1)[1])["message"]


async def test_sse_keepalive_and_cleanup() -> None:
    closed = asyncio.Event()

    async def slow():
        try:
            await asyncio.sleep(0.2)
            yield SSEEvent.done("m1")
        finally:
            closed.set()

    frames = [f async for f in _frames(slow(), keepalive=0.05)]
    assert frames[0] == b": ping\n\n"
    assert frames[-1] == b'event: done\ndata: {"message_id":"m1"}\n\n'
    assert closed.is_set()

    closed.clear()
    gen = _frames(slow(), keepalive=0.05)
    assert await anext(gen) == b": ping\n\n"
    await gen.aclose()  # the client went away
    assert closed.is_set()


async def test_event_hub_broadcasts() -> None:
    hub: EventHub[int] = EventHub()
    received: list[int] = []

    async def listen():
        async for item in hub.subscribe():
            received.append(item)

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    hub.publish(1)
    hub.publish(2)
    await asyncio.sleep(0)
    hub.close()
    await asyncio.wait_for(task, 1)
    assert received == [1, 2] and hub.listeners == 0


# ---------------------------------------------------------------- config and cli


def test_memory_tiers() -> None:
    t = config.tier_for
    assert (t(16).doctor, t(16).clerk) == ("medgemma-2-e4b-q4_k_m", None)
    assert (t(36).doctor, t(36).clerk) == ("medgemma-2-26b-q4_k_m", None)
    assert t(48).doctor == "medgemma-2-26b-q8_0" and t(63.9).name == "large"
    assert t(48).clerk_by_default is False and t(48).clerk_policy == "swap"
    xl = t(64)  # L10: Q8_0 at 64 GB; BF16 is the default only from 96 GB
    assert (xl.name, xl.doctor, xl.fallback) == ("xl", "medgemma-2-26b-q8_0", "medgemma-2-26b-q4_k_m")
    # L11: the clerk is a choice in Settings → Advanced only, never installed or offered
    assert xl.clerk == "qwen4-35b-a3b-q4_k_m" and not xl.clerk_by_default and xl.clerk_policy == "swap"
    assert not any(tier.clerk_by_default for tier in config.MEMORY_TIERS)
    assert t(95.9).name == "xl"
    xxl = t(96)
    assert (xxl.name, xxl.doctor, xxl.fallback) == ("xxl", "medgemma-2-26b-bf16", "medgemma-2-26b-q8_0")
    assert all(tier.doctor != "medgemma-2-26b-bf16" for tier in config.MEMORY_TIERS if tier.min_gb < 96)
    lite = t(64, lite=True)
    assert lite.clerk is None and lite.clerk_policy == "none" and lite.doctor == xl.doctor
    assert t(64, small=True).doctor == "medgemma-2-e4b-q4_k_m"
    ids = {s.id for s in config.MODEL_CATALOGUE}
    for tier in config.MEMORY_TIERS:  # every tier names real catalogue entries
        for model_id in (tier.doctor, tier.fallback, tier.clerk):
            assert model_id is None or model_id in ids
        assert (tier.clerk is None) == (tier.clerk_policy == "none")
        assert "PROVISIONAL" not in tier.note
    for spec in config.MODEL_CATALOGUE:
        assert spec.main_file in {f.name for f in spec.files}
        assert (spec.mmproj is not None) == (spec.role != "specialist")
    levels = {s.quant: s.size_gb for s in config.MODEL_CATALOGUE if s.family == "medgemma-2-26b"}
    assert levels == {"Q4_K_M": 17.2, "Q8_0": 27.7, "BF16": 51.7}


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == f"MEDIKA {config.VERSION}"


# ---------------------------------------------------------------- lead decisions L5 and shell


def test_parent_pid_stops_server(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys
    import time

    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    env = {**os.environ, "MEDIKA_HOME": str(tmp_path / "v")}
    server = subprocess.Popen(
        [sys.executable, "-m", "medika.cli", "serve", "--parent-pid", str(parent.pid)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    try:
        assert server.stdout.readline().startswith(config.READY_PREFIX + " http://127.0.0.1:")
        parent.kill()
        parent.wait()
        started = time.monotonic()
        assert server.wait(timeout=10) == 0
        assert time.monotonic() - started < 5
    finally:
        parent.kill()
        server.kill()

    gone = subprocess.run(
        [sys.executable, "-m", "medika.cli", "serve", "--parent-pid", str(parent.pid)],
        capture_output=True, text=True, env=env, timeout=20,
    )
    assert gone.returncode == 1 and config.READY_PREFIX not in gone.stdout


def test_require_shell(medika_home: Path) -> None:
    from fastapi import Depends

    from medika.api.deps import require_shell

    app = create_app(token=TEST_TOKEN, shell_secret="shell-secret")
    accept_consent(app)

    @app.post("/api/test-shell-only", dependencies=[Depends(require_shell)])
    def shell_only() -> dict:
        return {"ok": True}

    app.router.routes.insert(0, app.router.routes.pop())  # ahead of the web catch-all
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        r = c.post("/api/test-shell-only")
        assert r.status_code == 403
        _is_error(r.json(), "forbidden")
        assert c.post("/api/test-shell-only", headers={config.SHELL_HEADER: "nope"}).status_code == 403
        ok = c.post("/api/test-shell-only", headers={config.SHELL_HEADER: "shell-secret"})
        assert ok.json() == {"ok": True}


def test_lock_and_suggestion_shapes() -> None:
    from pydantic import ValidationError

    from medika.contracts import LockRemove, LockSet, Member, Suggestion

    with pytest.raises(ValidationError):
        LockSet(passcode="123")  # at least 4
    assert LockRemove(reset_nonce="n").passcode is None
    m = Member(id="m", name="Ada", color="sage", created_at="t", updated_at="t")
    assert (m.locked, m.unlocked) == (False, False)
    s = Suggestion(text="What does Ada's last iron result mean?", member_id="m", record_id="r")
    assert s.kind == "general"
    with pytest.raises(ValidationError):
        Suggestion(text="x", kind="diagnosis")


def test_reset_nonce_is_shell_only(medika_home: Path) -> None:
    app = create_app(token=TEST_TOKEN, shell_secret="s3")
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.post("/api/members/m1/lock/reset-nonce").status_code == 403
        shell = {config.SHELL_HEADER: "s3"}
        # Past the gate: an unknown member is 404, not 403.
        r = c.post("/api/members/01JNOTAREALID0000000000000/lock/reset-nonce", headers=shell)
        assert r.status_code in (404, 501), r.text
        if r.status_code == 404:  # the vault has landed: a real member gets a nonce
            member = c.post("/api/members", json={"name": "Ada"}).json()
            assert c.post(f"/api/members/{member['id']}/lock/reset-nonce").status_code == 403
            r = c.post(f"/api/members/{member['id']}/lock/reset-nonce", headers=shell)
            assert r.status_code == 200, r.text
            assert r.json()["nonce"] and r.json()["expires_at"]


def test_models_recommended_follow_the_tier() -> None:
    statuses = {m.id: m for m in FakeModelManager(memory_gb=64).status()}
    assert statuses["medgemma-2-26b-q8_0"].recommended  # L10
    bf16 = statuses["medgemma-2-26b-bf16"]
    assert not bf16.recommended and not bf16.optional_followup  # a choice, never pushed
    lighter = statuses["medgemma-2-26b-q4_k_m"]  # the only offered extra (L11)
    assert not lighter.recommended and lighter.optional_followup
    clerk = statuses["qwen4-35b-a3b-q4_k_m"]
    assert not clerk.recommended and not clerk.optional_followup
    assert config.followup_ids(config.tier_for(64)) == ["medgemma-2-26b-q4_k_m"]
    assert config.followup_ids(config.tier_for(96)) == ["medgemma-2-26b-q8_0"]
    assert config.followup_ids(config.tier_for(48)) == ["medgemma-2-26b-q4_k_m"]  # clerk optional
    assert config.followup_ids(config.tier_for(16)) == []
    assert config.followup_ids(config.tier_for(64), lite=True) == []
    specialists = {s.id for s in config.MODEL_CATALOGUE if s.role == "specialist"}
    small = {m.id for m in FakeModelManager(memory_gb=16).status() if m.recommended}
    assert small == {"medgemma-2-e4b-q4_k_m"} | specialists
    chosen = config.recommended_ids(config.tier_for(64), doctor_model="medgemma-2-26b-bf16")
    assert "medgemma-2-26b-bf16" in chosen and "medgemma-2-26b-q8_0" not in chosen


def test_network_ledger() -> None:
    from medika.events import NetworkLedger

    ledger = NetworkLedger()
    ledger.listen("127.0.0.1:5000")
    ledger.listen("127.0.0.1:5000")
    ledger.count_outbound()
    assert ledger.listening == ["127.0.0.1:5000"] and ledger.outbound_since_launch == 1


def test_cli_subcommands_say_kindly_when_missing(capsys: pytest.CaptureFixture[str]) -> None:
    import importlib.util

    for argv, module in (
        (["eval", "--quick"], "medika.brain.eval_cli"),
        (["knowledge", "build", "--dest", "x"], "medika.knowledge.references"),
    ):
        if importlib.util.find_spec(module) is not None:
            continue  # the owner has built it; their tests cover it
        assert cli.main(argv) == 1
        assert "does not include" in capsys.readouterr().err


def test_startup_resumes_import_queue(medika_home: Path) -> None:
    class Queue:
        started = 0
        closed = 0

        async def start(self) -> None:
            Queue.started += 1

        async def aclose(self) -> None:
            Queue.closed += 1

    app = create_app(token=TEST_TOKEN, import_queue=Queue())  # type: ignore[arg-type]
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}):
        assert Queue.started == 1
    assert Queue.closed == 1


def test_import_and_settings_shapes() -> None:
    from medika.contracts import Import, ImportUpdate, LabPoint, PatientHint, ReviewRequest, Settings

    imp = Import(id="i", source="pdf", status="needs_review", created_at="t", needs="member",
                 patient=PatientHint(name="Ada Lovelace", birth_date="2015-12-10"))
    assert imp.suggested_member_id is None and "needs_password" not in Import.model_fields
    assert ImportUpdate(needs=None).model_dump(exclude_unset=True) == {"needs": None}
    assert ReviewRequest(treat_as="imaging").treat_as == "imaging"
    assert LabPoint(date="2026-01-01", value=120, value2=80).value2 == 80
    assert Settings().units == "metric"


def test_real_vault_satisfies_protocol(medika_home: Path) -> None:
    import importlib.util

    from medika.contracts import Vault

    if importlib.util.find_spec("medika.db.vault") is None:
        pytest.skip("vault not built")
    from medika.db.vault import open_vault

    v = open_vault(config.ensure_vault_dir())
    missing = [n for n in dir(Vault) if not n.startswith("_") and n != "home" and not hasattr(v, n)]
    assert not missing and isinstance(v, Vault)


def test_specialists_in_catalogue_match_their_source() -> None:
    from medika.specialists.catalogue import ADDONS

    repos = {r.id: r for a in ADDONS for r in a.repos}
    specs = {s.id: s for s in config.MODEL_CATALOGUE if s.role == "specialist"}
    assert set(specs) == set(repos) == {"openmed-disease-108m", "openmed-pharma-33m", "openmed-pii-33m"}
    for model_id, spec in specs.items():
        repo = repos[model_id]
        assert (spec.hf_repo, spec.revision, spec.licence) == (repo.hf_repo, repo.revision, repo.licence)
        assert [(f.name, f.bytes) for f in spec.files] == [(f.name, f.bytes) for f in repo.files]
        assert spec.family == f"specialists/{model_id}" and spec.main_file == "weights.safetensors"
    assert round(sum(s.size_bytes for s in specs.values()) / 1e9, 1) == 0.6
    for tier in config.MEMORY_TIERS:
        assert set(specs) <= config.recommended_ids(tier)


def test_medicine_shapes_match_the_router() -> None:
    """Until brain imports them from contracts, its local copies must have the same fields."""
    import medika.api.ask as ask
    from medika import contracts

    for name in ("CheckedMedicine", "LabelPassage", "MedicineCheck", "LabelSectionOut", "MedicineLookup"):
        local = getattr(ask, name, None)
        if local is not None:
            assert set(local.model_fields) == set(getattr(contracts, name).model_fields), name
    assert contracts.MedicineCheck(available=False, note=contracts.MEDICINE_NOTE).medicines == []
