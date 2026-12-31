"""LlamaModelManager + LlamaClient against the fake llama-server."""

from __future__ import annotations

from medika.db.testing import accept_consent

import asyncio
import os
import signal
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from rt_helpers import StubVault, await_for, install, pid_alive, wait_for

from medika import config
from medika.contracts import ChatMessage, ModelClient, ModelManager, ToolSpec
from medika.errors import BadRequest, ModelUnavailable
from medika.runtime import build_model_manager
from medika.runtime.manager import META_FALLBACK, META_OVERRIDE, LlamaModelManager
from medika.runtime.memory import MemorySample, PressurePolicy

USER = [ChatMessage(role="user", content="How are my results?")]
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def make(home: Path, vault, **kw) -> LlamaModelManager:
    kw.setdefault("tick", 0.05)
    kw.setdefault("memory_gb", 64)
    kw.setdefault("startup_timeout", 15)
    return LlamaModelManager(home, vault, **kw)


@pytest.fixture
def xl(catalogue, models_dir):
    install("fam-bf16")
    install("fam-q8_0")
    return models_dir


async def test_factory_is_cheap_and_satisfies_protocol(medika_home, vault):
    m = build_model_manager(medika_home, vault)
    assert isinstance(m, ModelManager)
    assert m._monitor_task is None and m._current is None
    assert not config.run_dir(medika_home).exists()
    await m.aclose()


async def test_spawn_args_health_wait_and_chat(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    statuses = []
    sub = asyncio.create_task(_collect(m, statuses))
    await asyncio.sleep(0)
    try:
        client = await m.ensure_loaded("doctor")
        assert isinstance(client, ModelClient)
        assert client.model_id == "fam-bf16" and client.vision
        start = fake_llama.starts()[-1]
        args = start["args"]
        assert args[args.index("--host") + 1] == "127.0.0.1"
        assert args[args.index("-c") + 1] == "32768"
        assert args[args.index("-np") + 1] == "1"
        assert args[args.index("-ngl") + 1] == "999"
        assert "--jinja" in args and "--no-webui" in args
        assert args[args.index("--mmproj") + 1].endswith("mmproj-fam-BF16.gguf")
        assert "--api-key" not in args  # the key is in a file, never in `ps`
        key_file = Path(args[args.index("--api-key-file") + 1])
        assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
        assert m._current.n_ctx == 32768
        await asyncio.sleep(0.05)  # let the listener drain
        assert {s.state for s in statuses if s.id == "fam-bf16"} >= {"loading", "loaded"}
        assert next(s for s in m.status() if s.id == "fam-bf16").state == "loaded"
        assert {s.id for s in m.status() if s.recommended} == {"fam-bf16", "helper-x", "helper-y"}
        from medika.events import network
        assert m._current.address in network.listening  # offline proof lists it

        r = await client.chat(USER)
        assert r.content == "Hello from fam-BF16.gguf." and r.reasoning == "Let me think."
        assert r.finish_reason == "stop" and r.model == "fam-bf16"
        assert r.usage.prompt_tokens == 11
        body = fake_llama.requests()[-1]
        assert body["chat_template_kwargs"] == {"enable_thinking": True}
        assert body["max_tokens"] == 2048 + 2048  # thinking room on top

        r = await client.chat(USER, thinking=False, max_tokens=300)
        body = fake_llama.requests()[-1]
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["reasoning_effort"] == "none" and body["max_tokens"] == 300
        assert r.reasoning is None
    finally:
        addr = m._current.address if m._current else None
        await m.aclose()
        sub.cancel()
    assert not key_file.exists()
    from medika.events import network
    assert addr not in network.listening
    assert await await_for(lambda: not pid_alive(start["pid"]))


async def _collect(m, out):
    async for s in m.events():
        out.append(s)


async def test_json_schema_forces_thinking_off(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        r = await client.chat(USER, json_schema={"type": "object"}, thinking=True)
        assert r.content == '{"ok": true}'
        body = fake_llama.requests()[-1]
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["response_format"]["type"] == "json_schema"
    finally:
        await m.aclose()


async def test_tools_images_and_streaming(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        tool = ToolSpec(name="search_records", description="Search", parameters={"type": "object"})
        r = await client.chat(USER, tools=[tool])
        assert r.finish_reason == "tool_calls"
        assert [(c.name, c.arguments) for c in r.tool_calls] == [("search_records", {"q": "ldl"})]
        assert fake_llama.requests()[-1]["tools"][0]["function"]["name"] == "search_records"

        kinds = [c.kind async for c in client.stream(USER, images=[PNG])]
        assert kinds[0] == "reasoning" and kinds[-1] == "done" and "text" in kinds
        content = fake_llama.requests()[-1]["messages"][-1]["content"]
        assert content[0] == {"type": "text", "text": "How are my results?"}
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
        with pytest.raises(BadRequest):
            await client.chat(USER, images=[b"not a picture"])
    finally:
        await m.aclose()


async def test_reasoning_that_eats_the_budget_is_retried_without_thinking(
    medika_home, vault, xl, fake_llama
):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        r = await client.chat([ChatMessage(role="user", content="__length__")])
        assert r.content == "Hello from fam-BF16.gguf."
        bodies = fake_llama.requests()
        assert [b["chat_template_kwargs"]["enable_thinking"] for b in bodies[-2:]] == [True, False]
    finally:
        await m.aclose()


async def test_closing_a_stream_stops_generation(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        stream = client.stream([ChatMessage(role="user", content="__slow__")], thinking=False)
        got = 0
        async for chunk in stream:
            if chunk.kind == "text":
                got += 1
                if got == 3:
                    break
        await stream.aclose()
        assert await await_for(lambda: fake_llama.events("disconnect"), timeout=5)
        assert not m._busy  # the queue was released
        t0 = time.monotonic()
        r = await client.chat(USER, thinking=False)
        assert r.content and time.monotonic() - t0 < 2
    finally:
        await m.aclose()


async def test_one_request_at_a_time_in_arrival_order(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        order: list[str] = []

        async def ask(tag: str, slow: bool):
            text = "__slow__" if slow else tag
            async for c in client.stream([ChatMessage(role="user", content=text)], thinking=False):
                if c.kind == "done":
                    order.append(tag)

        first = asyncio.create_task(ask("first", True))
        await asyncio.sleep(0.2)
        rest = [asyncio.create_task(ask(t, False)) for t in ("a", "b", "c")]
        await asyncio.gather(first, *rest)
        assert order == ["first", "a", "b", "c"]
        # never overlapped: each request's "done" was logged before the next "request"
        kinds = [e["event"] for e in fake_llama.events() if e["event"] in ("request", "done")]
        assert kinds == ["request", "done"] * 4
    finally:
        await m.aclose()


async def test_crash_restarts_once_then_reports(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault, restart_window=600)
    try:
        await m.ensure_loaded("doctor")
        pid1 = fake_llama.last_pid()
        os.kill(pid1, signal.SIGKILL)
        assert await await_for(lambda: len(fake_llama.starts()) == 2 and m._current is not None
                               and m._current.alive and m._current.ready_at)
        pid2 = fake_llama.last_pid()
        assert pid2 != pid1
        os.kill(pid2, signal.SIGKILL)
        assert await await_for(lambda: next(s for s in m.status() if s.id == "fam-bf16").message == "Stopped unexpectedly.")
        assert next(s for s in m.status() if s.id == "fam-bf16").state == "ready"  # still usable
        await asyncio.sleep(0.5)
        assert len(fake_llama.starts()) == 2  # no second automatic restart
        # a new request (a person asking again) does start it
        client = await m.ensure_loaded("doctor")
        assert (await client.chat(USER)).content
        assert len(fake_llama.starts()) == 3
    finally:
        await m.aclose()


async def test_crash_during_a_request_is_retried(medika_home, vault, xl, fake_llama, tmp_path, monkeypatch):
    flag = tmp_path / "crash-once"
    flag.write_text("1")
    monkeypatch.setenv("FAKE_LLAMA_CRASH_ONCE", str(flag))
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        r = await client.chat(USER)
        assert r.content == "Hello from fam-BF16.gguf."
        assert len(fake_llama.starts()) == 2 and fake_llama.events("crash")
    finally:
        await m.aclose()


async def test_start_failure_is_plain_and_retryable(medika_home, vault, xl, fake_llama, monkeypatch):
    monkeypatch.setenv("FAKE_LLAMA_FAIL_START", "1")
    m = make(medika_home, vault)
    try:
        with pytest.raises(ModelUnavailable) as exc:
            await m.ensure_loaded("doctor")
        assert "model" not in exc.value.message.lower()
        st = next(s for s in m.status() if s.id == "fam-bf16")
        assert st.state == "ready" and st.message  # installed: still offered, with the reason
        monkeypatch.delenv("FAKE_LLAMA_FAIL_START")
        await m.ensure_loaded("doctor")
        assert next(s for s in m.status() if s.id == "fam-bf16").state == "loaded"
    finally:
        await m.aclose()


async def test_nothing_installed_or_no_binary(medika_home, vault, catalogue, models_dir, monkeypatch):
    m = make(medika_home, vault)
    with pytest.raises(ModelUnavailable, match="getting ready"):
        await m.ensure_loaded("doctor")
    install("fam-q8_0")
    monkeypatch.setenv("MEDIKA_LLAMA_SERVER", str(models_dir / "nope"))
    with pytest.raises(ModelUnavailable, match="installer"):
        await m.ensure_loaded("doctor")
    with pytest.raises(ModelUnavailable):
        await m.ensure_loaded("specialist")
    await m.aclose()


async def test_idle_unload_and_transparent_reload(medika_home, xl, fake_llama):
    vault = StubVault(keep_loaded_minutes=0)
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        await client.chat(USER)
        pid = fake_llama.last_pid()
        assert await await_for(lambda: m._current is None, timeout=5)
        assert await await_for(lambda: not pid_alive(pid))
        assert next(s for s in m.status() if s.id == "fam-bf16").state == "ready"
        # the same client keeps working: it reloads
        assert (await client.chat(USER)).content
        assert len(fake_llama.starts()) == 2
    finally:
        await m.aclose()


async def test_idle_unload_waits_for_settings_time(medika_home, xl, fake_llama):
    vault = StubVault(keep_loaded_minutes=30)
    m = make(medika_home, vault)
    try:
        await m.ensure_loaded("doctor")
        await asyncio.sleep(0.4)
        assert m._current is not None and m._current.alive
        m.clock = lambda: time.monotonic() + 31 * 60  # half an hour later
        assert await await_for(lambda: m._current is None, timeout=5)
    finally:
        await m.aclose()


async def test_shutdown_during_idle_unload_finishes_closing_the_supervisor(
    medika_home, xl, fake_llama, monkeypatch
):
    m = make(medika_home, StubVault(keep_loaded_minutes=30))
    proc = None
    try:
        await m.ensure_loaded("doctor")
        proc = m._current
        stop = proc.stop
        in_stop = asyncio.Event()

        async def interrupt_once():
            if not in_stop.is_set():
                proc.stopping = True
                in_stop.set()
                await asyncio.Future()  # aclose cancels the idle monitor at this point
            await stop()

        monkeypatch.setattr(proc, "stop", interrupt_once)
        m.clock = lambda: time.monotonic() + 31 * 60
        await asyncio.wait_for(in_stop.wait(), 5)
        await asyncio.wait_for(m.aclose(), 10)
        assert not proc.alive
        assert proc.proc.stdin.is_closing()
        assert not proc.key_file.exists() and not proc.pid_file.exists()
    finally:
        await m.aclose()
        if proc is not None and proc.alive:
            await stop()


async def test_clerk_swaps_with_the_doctor(medika_home, vault, xl, fake_llama):
    install("clerk-q4_k_m")
    vault.meta["use_document_reader"] = "1"  # L11: only when the person turned it on
    m = make(medika_home, vault, clerk_hold=0.0)
    try:
        doctor = await m.ensure_loaded("doctor")
        await doctor.chat(USER)
        clerk = await m.ensure_loaded("clerk")
        assert clerk.model_id == "clerk-q4_k_m"
        r = await clerk.chat(USER, json_schema={"type": "object"})
        assert r.content == '{"ok": true}' and r.model == "clerk-q4_k_m"
        starts = fake_llama.starts()
        assert [Path(s["args"][s["args"].index("-m") + 1]).name for s in starts] == [
            "fam-BF16.gguf", "clerk-00001-of-00002.gguf"]
        assert not pid_alive(starts[0]["pid"])  # never side by side
        assert (await doctor.chat(USER)).model == "fam-bf16"  # doctor back on next use
        assert not pid_alive(starts[1]["pid"])
    finally:
        await m.aclose()


async def test_clerk_without_clerk_model_uses_the_doctor(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        clerk = await m.ensure_loaded("clerk")
        assert clerk.model_id == "fam-bf16"
        await clerk.chat(USER)
        assert len(fake_llama.starts()) == 1
    finally:
        await m.aclose()


async def test_people_go_ahead_of_clerk_work(medika_home, vault, xl, fake_llama):
    install("clerk-q4_k_m")
    vault.meta["use_document_reader"] = "1"  # L11
    m = make(medika_home, vault, clerk_hold=0.6)
    try:
        doctor = await m.ensure_loaded("doctor")
        clerk_handle = m  # noqa: F841
        from medika.runtime.client import LlamaClient

        clerk = LlamaClient(m, "clerk")
        order = []

        async def run(client, tag, text="hi"):
            await client.chat([ChatMessage(role="user", content=text)], thinking=False)
            order.append(tag)

        slow = asyncio.create_task(run(doctor, "doctor-slow", "__slow__"))
        await asyncio.sleep(0.2)
        c1 = asyncio.create_task(run(clerk, "clerk"))
        await asyncio.sleep(0.05)
        d2 = asyncio.create_task(run(doctor, "doctor-2"))
        await asyncio.gather(slow, c1, d2)
        assert order == ["doctor-slow", "doctor-2", "clerk"]
        # and the clerk waited for the hold after the last doctor use before swapping
        assert len(fake_llama.starts()) == 2
    finally:
        await m.aclose()


# ---------------------------------------------------------------- memory pressure (L2)


class FakeSampler:
    def __init__(self) -> None:
        self.level = 1
        self.swap = 5 * 1024**3

    def __call__(self, now: float) -> MemorySample:
        return MemorySample(t=now, level=self.level, swap_used=self.swap)


async def test_pressure_falls_back_to_the_lighter_model(medika_home, vault, xl, fake_llama):
    sampler = FakeSampler()
    m = make(medika_home, vault, sampler=sampler, pressure_interval=0.05,
             policy=PressurePolicy(warn_seconds=0.3))
    try:
        client = await m.ensure_loaded("doctor")
        assert client.model_id == "fam-bf16"
        await asyncio.sleep(0.3)
        assert m._current is not None  # calm: nothing happens
        sampler.level = 2
        assert await await_for(lambda: vault.meta.get(META_FALLBACK) == "fam-q8_0", timeout=5)
        assert await await_for(lambda: m._current is None, timeout=5)  # unloaded while idle
        r = await client.chat(USER)
        assert r.model == "fam-q8_0" and "fam-Q8_0" in r.content
        st = next(s for s in m.status() if s.id == "fam-q8_0")
        assert st.state == "loaded" and "memory" in (st.message or "")
        # a day later the better model gets another chance
        m.wall_clock = lambda: time.time() + 25 * 3600
        assert m.choice().doctor == "fam-bf16"
        assert META_FALLBACK not in vault.meta
        m.wall_clock = time.time
        vault.meta[META_FALLBACK] = "fam-q8_0"
        vault.meta["doctor_fallback_at"] = str(int(time.time()))
        assert m.choice().doctor == "fam-q8_0"
        st = next(s for s in m.status() if s.id == "fam-q8_0")
        assert st.message and "memory" in st.message  # read-only state for Advanced
        # the person choosing a model (PUT /api/settings) clears the fallback
        vault.meta[META_OVERRIDE] = "fam-bf16"
        assert m.choice().doctor == "fam-bf16" and META_FALLBACK not in vault.meta
        del vault.meta[META_OVERRIDE]
        assert m.choice().doctor == "fam-bf16"
    finally:
        await m.aclose()


async def test_pressure_never_overrides_a_choice_or_without_a_lighter_copy(
    medika_home, vault, catalogue, models_dir, fake_llama
):
    install("fam-bf16")
    sampler = FakeSampler()
    sampler.level = 4
    m = make(medika_home, vault, sampler=sampler, pressure_interval=0.05,
             policy=PressurePolicy(critical_samples=1))
    try:
        await m.ensure_loaded("doctor")  # no Q8_0 on disk: nothing to fall back to
        await asyncio.sleep(0.4)
        assert META_FALLBACK not in vault.meta and m._current is not None
        install("fam-q8_0")
        vault.meta[META_OVERRIDE] = "fam-bf16"  # pinned by hand in Settings
        await m.unload("doctor")
        await m.ensure_loaded("doctor")
        await asyncio.sleep(0.4)
        assert META_FALLBACK not in vault.meta and m._current.spec.id == "fam-bf16"
    finally:
        await m.aclose()


async def test_preference_switches_model_on_next_use(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        vault.meta[META_OVERRIDE] = "fam-q8_0"  # Settings.doctor_model
        assert m.choice().reason == "chosen in Settings"
        assert (await client.chat(USER)).model == "fam-q8_0"
        assert {s.id for s in m.status() if s.recommended} == {"fam-q8_0", "helper-x", "helper-y"}
        vault.meta[META_OVERRIDE] = "fam-q4_k_m"  # not downloaded: ignored
        assert m.choice().doctor == "fam-bf16"
        vault.meta[META_OVERRIDE] = "clerk-q4_k_m"  # not a main model: ignored
        assert m.choice().doctor == "fam-bf16"
        assert {s.id for s in m.status() if s.recommended} == {"fam-bf16", "helper-x", "helper-y"}
    finally:
        await m.aclose()


# ---------------------------------------------------------------- processes


async def test_never_touches_a_llama_server_it_did_not_start(medika_home, vault, xl, fake_llama, tmp_path):
    foreign = subprocess.Popen(
        [str(fake_llama.path), "--port", "0", "-m", "other.gguf"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        assert wait_for(lambda: len(fake_llama.starts()) == 1)
        run = config.run_dir(medika_home)
        run.mkdir(parents=True)
        (run / "fam-bf16.pid").write_text(f'{{"pid": {foreign.pid}}}')  # stale, pointing at it
        m = make(medika_home, vault)
        await m.ensure_loaded("doctor")
        await m.unload("doctor")
        await m.aclose()
        assert foreign.poll() is None and pid_alive(foreign.pid)
    finally:
        foreign.terminate()
        foreign.wait(5)


HOLDER = textwrap.dedent("""
    import asyncio, sys
    sys.path.insert(0, {tests!r})
    from medika import config
    from rt_helpers import CATALOGUE, TIERS, StubVault
    config.MODEL_CATALOGUE = CATALOGUE
    config.MEMORY_TIERS = TIERS
    from medika.runtime.manager import LlamaModelManager
    async def main():
        m = LlamaModelManager(config.vault_dir(), StubVault(), memory_gb=64)
        await m.ensure_loaded("doctor")
        print("LOADED", flush=True)
        await asyncio.sleep(3600)
    asyncio.run(main())
""")


def test_no_orphans_when_medika_is_killed(medika_home, xl, fake_llama):
    script = HOLDER.format(tests=str(Path(__file__).parent))
    proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "LOADED"
        llama_pid = fake_llama.last_pid()
        assert pid_alive(llama_pid)
        proc.send_signal(signal.SIGKILL)  # no cleanup code runs in MEDIKA
        proc.wait(5)
        assert wait_for(lambda: not pid_alive(llama_pid), timeout=15), "llama-server orphaned"
        assert fake_llama.events("stop")  # it was asked to stop (SIGTERM), not left running
    finally:
        if proc.poll() is None:
            proc.kill()


# ---------------------------------------------------------------- delete safety


async def test_delete_keeps_a_shared_projector(medika_home, vault, catalogue, models_dir):
    install("fam-q4_k_m")
    install("fam-q8_0")
    m = make(medika_home, vault)
    await m.delete("fam-q4_k_m")
    fam = models_dir / "fam"
    assert not (fam / "fam-Q4_K_M.gguf").exists()
    assert (fam / "mmproj-fam-Q8_0.gguf").exists()  # Q8_0 still needs it
    states = {s.id: s.state for s in m.status()}
    assert states["fam-q4_k_m"] == "missing" and states["fam-q8_0"] == "ready"
    await m.delete("fam-q8_0")
    assert not fam.exists()
    await m.aclose()


async def test_delete_unlinks_but_never_follows_links(medika_home, vault, catalogue, models_dir, tmp_path):
    from medika.runtime import catalog

    src = tmp_path / "other-project"
    src.mkdir()
    spec = config.model_spec("clerk-q4_k_m")
    for f in spec.files:
        (src / f.name).write_bytes(b"x" * f.bytes)
    catalog.link_qwen(src, "clerk-q4_k_m")
    m = make(medika_home, vault)
    await m.delete("clerk-q4_k_m")
    assert not (models_dir / "clerk").exists()
    assert sorted(p.name for p in src.iterdir()) == sorted(f.name for f in spec.files)

    # a family folder that is itself a link to somewhere else: refused, not deleted
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (models_dir / "small").symlink_to(outside)
    for f in config.model_spec("small-q4_k_m").files:
        (outside / f.name).write_bytes(b"x" * f.bytes)
    await m.delete("small-q4_k_m")
    assert sorted(p.name for p in outside.iterdir()) == ["mmproj-small.gguf", "small.gguf"]
    await m.aclose()


async def test_delete_stops_the_running_model_first(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        await m.ensure_loaded("doctor")
        pid = fake_llama.last_pid()
        await m.delete("fam-bf16")
        assert not pid_alive(pid) and m._current is None
        assert (await m.ensure_loaded("doctor")).model_id == "fam-q8_0"
    finally:
        await m.aclose()


def test_status_stays_ready_after_a_failed_start(medika_home, catalogue, models_dir, fake_llama, monkeypatch):
    """/api/status.ready must not drop to false because one start failed."""
    from fastapi.testclient import TestClient

    from medika.app import create_app
    from medika.testing import TEST_TOKEN

    install("fam-q8_0")
    monkeypatch.setenv("FAKE_LLAMA_FAIL_START", "1")
    manager = make(medika_home, StubVault())
    app = create_app(token=TEST_TOKEN, model_manager=manager)
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.get("/api/status").json()["ready"] is True
        with pytest.raises(ModelUnavailable):
            c.portal.call(manager.ensure_loaded, "doctor")
        assert c.get("/api/status").json()["ready"] is True
        st = next(m for m in c.get("/api/models").json() if m["id"] == "fam-q8_0")
        assert st["state"] == "ready" and "trouble" in st["message"]


# ---------------------------------------------------------------- specialists are never served


async def test_specialists_are_listed_and_managed_but_never_started(
    medika_home, vault, xl, fake_llama, monkeypatch
):
    install("helper-x")
    m = make(medika_home, vault)
    try:
        st = next(s for s in m.status() if s.id == "helper-x")
        assert st.role == "specialist" and st.state == "ready" and st.recommended
        with pytest.raises(ModelUnavailable):
            await m.ensure_loaded("specialist")
        # even if something resolved a role to a specialist, no llama-server starts for it
        monkeypatch.setattr(m, "model_for", lambda role: "helper-x")
        with pytest.raises(ModelUnavailable):
            await m.ensure_loaded("doctor")
        assert fake_llama.starts() == []
        await m.delete("helper-x")
        assert next(s for s in m.status() if s.id == "helper-x").state == "missing"
        assert not (config.models_dir() / "specialists" / "helper-x").exists()
    finally:
        await m.aclose()


# ---------------------------------------------------------------- follow-up downloads


class Recorder:
    def __init__(self, m):
        self.calls = []
        self.real = m.download

    async def __call__(self, model_id):
        self.calls.append(model_id)


async def test_followups_fallback_then_clerk_skips_removed_and_short_disk(
    medika_home, vault, catalogue, models_dir, monkeypatch
):
    from medika.runtime import manager as mgr
    from medika.runtime.manager import META_SKIPPED, NO_SPACE_NOTE, SKIPPED_NOTE

    install("fam-bf16")
    install("helper-x")
    m = make(medika_home, vault)
    rec = Recorder(m)
    monkeypatch.setattr(m, "download", rec)
    st = await m.start_followups(confirm=True)
    assert rec.calls == ["fam-q8_0"]  # L11: the lighter version only, never the clerk
    assert [s.id for s in st] == ["fam-q8_0"]
    assert all(s.optional_followup and not s.recommended for s in st)
    assert not next(s for s in m.status() if s.id == "fam-bf16").optional_followup
    assert not next(s for s in m.status() if s.id == "clerk-q4_k_m").optional_followup

    # the person removes the lighter version: not fetched again until asked for by hand
    install("fam-q8_0")
    monkeypatch.setattr(m, "download", rec.real)
    await m.delete("fam-q8_0")
    assert vault.meta[META_SKIPPED] == "fam-q8_0"
    assert next(s for s in m.status() if s.id == "fam-q8_0").message == SKIPPED_NOTE
    monkeypatch.setattr(m, "download", rec)
    rec.calls.clear()
    await m.start_followups(confirm=True)
    assert rec.calls == []  # removed by the person
    del vault.meta[META_SKIPPED]

    # short disk: skipped for now, with a plain note
    import shutil as _sh

    class Tiny:
        free = 10

    monkeypatch.setattr(mgr.shutil, "disk_usage", lambda p: Tiny)
    await m.start_followups(confirm=True)
    assert rec.calls == []
    assert next(s for s in m.status() if s.id == "fam-q8_0").message == NO_SPACE_NOTE
    monkeypatch.setattr(mgr.shutil, "disk_usage", _sh.disk_usage)

    # --lite: never any follow-up
    from medika.runtime import catalog

    catalog.write_install_choice(medika_home, catalog.InstallChoice(lite=True))
    assert await m.start_followups(confirm=True) == []
    await m.aclose()


async def test_asking_for_a_skipped_followup_unskips_it(medika_home, vault, catalogue, models_dir):
    from medika.runtime.manager import META_SKIPPED

    vault.meta[META_SKIPPED] = "clerk-q4_k_m,fam-q8_0"
    m = make(medika_home, vault)
    m._download_lock = asyncio.Lock()
    await m._download_lock.acquire()  # keep the real download queued, not running
    try:
        await m.download("clerk-q4_k_m")
        assert vault.meta[META_SKIPPED] == "fam-q8_0"
    finally:
        m._download_lock.release()
        await m.aclose()


def test_followups_endpoint(medika_home, catalogue, models_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from medika.app import create_app
    from medika.testing import TEST_TOKEN

    install("fam-bf16")
    manager = make(medika_home, StubVault())
    calls = []

    async def fake_download(model_id):
        calls.append(model_id)

    monkeypatch.setattr(manager, "download", fake_download)
    app = create_app(token=TEST_TOKEN, model_manager=manager)
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        # L9: a stray call cannot fetch anything
        assert c.post("/api/models/followups/start").status_code == 422  # no body
        r = c.post("/api/models/followups/start", json={})
        assert r.status_code == 400 and r.json()["error"]["code"] == "confirm_required"
        assert c.post("/api/models/followups/start", json={"ids": ["fam-bf16"]}).status_code == 400
        assert calls == []
        # L11: the clerk is not an optional extra any more
        assert c.post("/api/models/followups/start", json={"ids": ["clerk-q4_k_m"]}).status_code == 400
        r = c.post("/api/models/followups/start", json={"ids": ["fam-q8_0"]})
        assert r.status_code == 202 and [s["id"] for s in r.json()] == ["fam-q8_0"]
        assert calls == ["fam-q8_0"]
        r = c.post("/api/models/followups/start", json={"confirm": True})
        assert r.status_code == 202 and [s["id"] for s in r.json()] == ["fam-q8_0"]
    assert calls == ["fam-q8_0", "fam-q8_0"]


def test_followups_refused_before_the_main_model(medika_home, catalogue, models_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from medika.app import create_app
    from medika.testing import TEST_TOKEN

    manager = make(medika_home, StubVault())
    calls = []

    async def fake_download(model_id):
        calls.append(model_id)

    monkeypatch.setattr(manager, "download", fake_download)
    app = create_app(token=TEST_TOKEN, model_manager=manager)
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        r = c.post("/api/models/followups/start", json={"confirm": True})
        assert r.status_code == 409 and r.json()["error"]["code"] == "main_model_missing"
    assert calls == []


async def test_a_known_existing_clerk_is_linked_not_downloaded(
    medika_home, vault, catalogue, models_dir, tmp_path, monkeypatch
):
    from medika.events import network
    from medika.runtime import catalog

    monkeypatch.delenv("MEDIKA_QWEN_DIR", raising=False)
    src = tmp_path / "other-project" / "clerk"
    src.mkdir(parents=True)
    spec = config.model_spec("clerk-q4_k_m")
    for f in spec.files:
        (src / f.name).write_bytes(b"x" * f.bytes)
    catalog.write_install_choice(medika_home, catalog.InstallChoice(qwen_dir=str(src)))
    monkeypatch.setenv("MEDIKA_HF_ENDPOINT", "http://127.0.0.1:9")  # would fail if used
    install("fam-bf16")
    m = make(medika_home, vault)
    before = network.outbound_since_launch
    await m.download("clerk-q4_k_m")  # chosen in Settings → Advanced (L11)
    assert next(s for s in m.status() if s.id == "clerk-q4_k_m").state == "ready"
    assert all((models_dir / "clerk" / f.name).is_symlink() for f in spec.files)
    assert network.outbound_since_launch == before and not m._downloads
    assert sorted(p.name for p in src.iterdir()) == sorted(f.name for f in spec.files)
    await m.aclose()


def test_not_now_marks_an_optional_download_skipped(medika_home, catalogue, models_dir, monkeypatch):
    """Web's "Not now" = DELETE on each optional extra; ModelStatus.skipped hides it."""
    from fastapi.testclient import TestClient

    from medika.app import create_app
    from medika.testing import TEST_TOKEN

    install("fam-bf16")
    vault = StubVault()
    manager = make(medika_home, vault)
    started = []

    async def fake_run(spec):  # no network: stand in for the real download task
        started.append(spec.id)

    monkeypatch.setattr(manager, "_run_download", fake_run)
    app = create_app(token=TEST_TOKEN, model_manager=manager)
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        def flags():
            return {m["id"]: (m["optional_followup"], m["skipped"]) for m in c.get("/api/models").json()}

        assert flags()["fam-q8_0"] == (True, False)
        assert flags()["clerk-q4_k_m"] == (False, False)  # L11: never an offered extra
        assert c.delete("/api/models/fam-q8_0").status_code == 204  # "Not now"
        assert flags()["fam-q8_0"] == (True, True)
        assert c.delete("/api/models/clerk-q4_k_m").status_code == 204
        assert flags()["clerk-q4_k_m"] == (False, False)
        # deleting something that is not an optional extra never marks it skipped
        install("small-q4_k_m")
        assert c.delete("/api/models/small-q4_k_m").status_code == 204
        assert flags()["small-q4_k_m"] == (False, False)
        # "add all" skips them; asking for one by hand clears its flag
        r = c.post("/api/models/followups/start", json={"confirm": True})
        assert r.status_code == 202 and r.json() == [] and started == []
        assert c.post("/api/models/fam-q8_0/download").status_code == 202
        assert flags()["fam-q8_0"] == (True, False)


async def test_thinking_budget_is_sent_only_when_thinking(medika_home, vault, xl, fake_llama):
    m = make(medika_home, vault)
    try:
        client = await m.ensure_loaded("doctor")
        await client.chat(USER, thinking_budget=512)
        assert fake_llama.requests()[-1]["thinking_budget_tokens"] == 512
        [c async for c in client.stream(USER, thinking_budget=128)]
        assert fake_llama.requests()[-1]["thinking_budget_tokens"] == 128
        await client.chat(USER)  # no budget asked: none sent
        assert "thinking_budget_tokens" not in fake_llama.requests()[-1]
        await client.chat(USER, thinking=False, thinking_budget=512)  # no thinking: no budget
        assert "thinking_budget_tokens" not in fake_llama.requests()[-1]
        await client.chat(USER, json_schema={"type": "object"}, thinking_budget=512)
        assert "thinking_budget_tokens" not in fake_llama.requests()[-1]
    finally:
        await m.aclose()


async def test_import_reads_and_asks_share_one_server(medika_home, vault, xl, fake_llama):
    """QA: four pictures plus an Ask must not reload the model. With the separate reader on
    disk but off (L11), import reads ("clerk") and Asks ("doctor") run on the same server:
    one start, no swap, no unload between them."""
    from medika.runtime.client import LlamaClient

    install("clerk-q4_k_m")  # on disk, not turned on
    m = make(medika_home, vault, clerk_hold=0.5)
    try:
        doctor, clerk = LlamaClient(m, "doctor"), LlamaClient(m, "clerk")

        async def read(i):
            return await clerk.chat([ChatMessage(role="user", content=f"picture {i}")],
                                    json_schema={"type": "object"})

        jobs = [asyncio.create_task(read(i)) for i in range(4)]
        await asyncio.sleep(0.05)
        jobs.append(asyncio.create_task(doctor.chat(USER, thinking=False)))
        jobs += [asyncio.create_task(read(i)) for i in range(4, 6)]
        results = await asyncio.gather(*jobs)
        assert all(r.model == "fam-bf16" for r in results)
        assert len(fake_llama.starts()) == 1 and not fake_llama.events("stop")
        assert m._current is not None and m._current.alive
    finally:
        await m.aclose()


async def test_fake_client_accepts_thinking_budget():
    from medika.testing import FakeModelClient

    fake = FakeModelClient()
    await fake.chat(USER, thinking_budget=512)
    [c async for c in fake.stream(USER, thinking_budget=128)]
    await fake.chat(USER, thinking=False, thinking_budget=512)
    assert [c["thinking_budget"] for c in fake.calls] == [512, 128, None]


async def test_local_health_and_private_prompts_ignore_environment_proxies(medika_home, vault, xl, fake_llama, monkeypatch):
    # Even configuration from a developer shell must not send a bearer token
    # or health information to a proxy. The trap only counts connections.
    contacts = []

    async def trap(reader, writer):
        contacts.append(True)
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(trap, "127.0.0.1", 0) as proxy:
        address = f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.setenv(var, address)
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)
        m = make(medika_home, vault, startup_timeout=4)
        try:
            client = await m.ensure_loaded("doctor")
            reply = await client.chat(USER)
            assert "Hello" in reply.content
        finally:
            await m.aclose()
            assert contacts == []
