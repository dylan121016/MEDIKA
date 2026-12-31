"""Run the nine documents through MEDIKA's real import pipeline (OCR, layout readers, then the
model step in clerk.py) with one model served by a llama-server we start ourselves.

usage: <installed venv python> harness.py RUN_NAME [MODEL_KEY]
MODEL_KEY: qwen (the optional document reader) | medgemma-q8 (the main helper) | none
Code is imported read-only from the installed snapshot. MEDIKA_HOME is a fresh temp folder.
"""
import asyncio, contextlib, json, os, secrets, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

# Blind re-test: the CURRENT repository code (run with `uv run --all-extras` in server/).
APP = Path(__file__).parent / "app"  # frozen copy of server/medika taken right before the run (see app/FROZEN_AT)
MODELS = Path.home() / "Library/Application Support/MEDIKA/models"
HERE = Path(__file__).parent
sys.path.insert(0, str(APP))
run_name, model_key = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "none")
home = Path(tempfile.mkdtemp(prefix="medika-clerk-eval-"))
os.environ["MEDIKA_HOME"] = str(home)
os.environ["MEDIKA_KEYSTORE"] = "file"
os.environ["MEDIKA_MODELS_DIR"] = str(home / "models")  # nothing of the real vault is touched

from medika.contracts import MemberCreate, RecordQuery  # noqa: E402
from medika.db.vault import open_vault  # noqa: E402
from medika.importers import build_import_queue, clerk  # noqa: E402
from medika.runtime.client import LlamaClient  # noqa: E402

SPECS = {
    "qwen": dict(id="qwen4-35b-a3b-q4_k_m", main=MODELS / "qwen4-35b-a3b/Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
                 mmproj=MODELS / "qwen4-35b-a3b/mmproj-Qwen4-35B-A3B-Q8_0.gguf"),
    "medgemma-q8": dict(id="medgemma-2-26b-q8_0", main=MODELS / "medgemma-2-26b/medgemma-2-26B-A4B-it-Q8_0.gguf",
                        mmproj=MODELS / "medgemma-2-26b/mmproj-medgemma-2-26B-A4B-it-Q8_0.gguf"),
}
LLAMA = "/opt/homebrew/bin/llama-server"


def free_pct() -> int:
    out = subprocess.run(["memory_pressure"], capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[-1].split(":")[-1].strip().rstrip("%"))


class Server:
    """llama-server with the same flags runtime/server.py uses (context 32768, all layers on
    the GPU, one slot, reasoning split out, API key)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.spec = __import__("types").SimpleNamespace(id=cfg["id"])  # what runtime's client logs
        s = socket.socket(); s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]; s.close()
        self.api_key = secrets.token_urlsafe(32)
        self.key_file = home / "llama.key"; self.key_file.write_text(self.api_key + "\n"); os.chmod(self.key_file, 0o600)
        self.log = open(HERE / "runs" / f"{run_name}-llama.log", "w")
        self.proc = None

    def start(self):
        cmd = [LLAMA, "-m", str(self.cfg["main"]), "--host", "127.0.0.1", "--port", str(self.port),
               "--api-key-file", str(self.key_file), "--jinja", "--reasoning-format", "deepseek",
               "-c", "32768", "-ngl", "999", "-np", "1", "--no-webui", "--alias", self.cfg["id"],
               "--mmproj", str(self.cfg["mmproj"])]
        t0 = time.time()
        self.proc = subprocess.Popen(cmd, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        import httpx
        while time.time() - t0 < 600:
            if self.proc.poll() is not None:
                raise SystemExit("llama-server exited; see log")
            with contextlib.suppress(Exception):
                if httpx.get(f"{self.base_url}/health", timeout=2).status_code == 200:
                    return time.time() - t0
            time.sleep(0.5)
        raise SystemExit("llama-server did not become healthy")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill(); self.proc.wait()

    # the attributes runtime's client reads from a LlamaProcess
    @property
    def base_url(self): return f"http://127.0.0.1:{self.port}"
    @property
    def headers(self): return {"Authorization": f"Bearer {self.api_key}"}
    @property
    def alive(self): return self.proc is not None and self.proc.poll() is None
    @property
    def pid(self): return self.proc.pid if self.proc else None


class Lease:
    def __init__(self, server): self.process = server
    async def recover(self): raise RuntimeError("server died during the evaluation")


class OneModelManager:
    """Just enough of runtime's manager for LlamaClient and the import queue: every role is
    served by the one model we started, as when only that model is installed."""

    def __init__(self, server, model_id):
        self.server, self.model_id = server, model_id

    @contextlib.asynccontextmanager
    async def lease(self, role):
        yield Lease(self.server)

    def model_for(self, role): return self.model_id
    def has_vision(self, role): return True
    async def ensure_loaded(self, role): return LlamaClient(self, role)
    async def unload(self, role): return None
    def status(self): return []


class Sampler(threading.Thread):
    def __init__(self, pid):
        super().__init__(daemon=True); self.pid = pid; self.peak_rss = 0; self.min_free = 100; self.stop_ = False
    def run(self):
        while not self.stop_:
            with contextlib.suppress(Exception):
                rss = int(subprocess.run(["ps", "-o", "rss=", "-p", str(self.pid)], capture_output=True, text=True).stdout.strip() or 0)
                self.peak_rss = max(self.peak_rss, rss)
                lvl = int(subprocess.run(["sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True).stdout.strip())
                self.min_free = min(self.min_free, lvl)
            time.sleep(0.5)


def image_of(p: Path) -> bytes:
    """PNG bytes of the document (first page of a PDF), longest side at most 2000 px."""
    import io
    from PIL import Image
    if p.suffix == ".pdf":
        import pypdfium2
        im = pypdfium2.PdfDocument(str(p))[0].render(scale=1).to_pil()
    else:
        im = Image.open(p)
    im = im.convert("RGB")
    im.thumbnail((2000, 2000))
    buf = io.BytesIO(); im.save(buf, "PNG")
    return buf.getvalue()


async def main():
    out = {"run": run_name, "model": model_key, "docs": {}}
    server = sampler = None
    mgr = None
    if model_key != "none":
        while subprocess.run(["pgrep", "-f", "port 48811"], capture_output=True).stdout.strip() \
                or subprocess.run(["pgrep", "-x", "llama-server"], capture_output=True).stdout.strip():
            print("another model server is running; waiting", flush=True); time.sleep(30)
        while free_pct() < 40:
            print("waiting for memory", free_pct(), flush=True); time.sleep(30)
        out["free_before"] = free_pct()
        server = Server(SPECS[model_key])
        out["load_s"] = round(server.start(), 1)
        sampler = Sampler(server.pid); sampler.start()
        mgr = OneModelManager(server, SPECS[model_key]["id"])
    import contextvars
    timings: dict[str, float] = {}
    raw: dict[str, list] = {}
    current = contextvars.ContextVar("import_id", default=None)
    real_read, real_ask = clerk.read_document, clerk.ask
    lock = asyncio.Lock()  # the queue may start its own batch beside ours: read each once

    async def timed_read(ctx, client):
        async with lock:
            if ctx.import_id in timings:
                return False
            t = time.time(); current.set(ctx.import_id)
            try:
                return await real_read(ctx, client)
            finally:
                timings[ctx.import_id] = time.time() - t

    async def logged_ask(client, text):
        data = await real_ask(client, text)
        raw.setdefault(current.get(), []).append({"via": "text", **data})
        return data
    real_pic = clerk.ask_picture

    async def logged_pic(client, png, ocr_text):
        data = await real_pic(client, png, ocr_text)
        raw.setdefault(current.get(), []).append({"via": "picture", **data})
        return data
    clerk.ask_picture = logged_pic
    clerk.read_document = timed_read
    clerk.ask = logged_ask
    try:
        vault = open_vault(home)
        # one family member per document, named and born as the document's (synthetic) patient
        sys.path.insert(0, str(HERE))
        import json as _j; TRUTH2 = _j.loads((HERE / "truth4.json").read_text())
        members = {k: vault.create_member(MemberCreate(name=v["member"][0], birth_date=v["member"][1], sex=v["member"][2]))
                   for k, v in TRUTH2.items()}
        queue = build_import_queue(vault, mgr, [])
        await queue.start()
        docs = sorted(p for p in (HERE / "docs").iterdir() if p.suffix in (".jpg", ".png", ".pdf"))
        rows = {}
        for p in docs:
            work = home / "in" / p.name
            work.parent.mkdir(exist_ok=True); shutil.copy(p, work)
            who = members[p.stem]
            rows[p.stem] = await queue.submit(work, member_id=who.id)
        await queue.drain(timeout=1800)
        # What a person does next in the app: answer "who is it for?", and mark the sideways
        # photo that was filed as a picture as a document. Both are recorded in the output.
        from medika.contracts import ReviewRequest
        out["user_steps"] = []
        for stem, row in rows.items():
            imp = vault.get_import(row.id)
            if imp.needs == "member":
                out.setdefault("asked", {})[stem] = imp.message
                await queue.review(row.id, ReviewRequest(member_id=members[stem].id))
                out["user_steps"].append(f"{stem}: answered who it is for")
            recs = vault.list_records(RecordQuery(import_id=row.id, limit=50)).items
            if any(r.kind == "imaging" for r in recs) and not any(r.kind == "document" for r in recs):
                with contextlib.suppress(Exception):
                    await queue.review(row.id, ReviewRequest(treat_as="document"))
                    out["user_steps"].append(f"{stem}: chose 'keep as a document'")
        await queue.drain(timeout=1800)
        if mgr is not None:
            await queue.run_model_batch()  # the queue may also start one on its own
            await queue.drain(timeout=1800)
            await asyncio.sleep(2)
        for stem, row in rows.items():
            imp = vault.get_import(row.id)
            recs = vault.list_records(RecordQuery(import_id=row.id, limit=200)).items
            text = vault.file_text(imp.file_id) if imp.file_id else ""
            out["docs"][stem] = {
                "status": imp.status, "message": imp.message, "model_seconds": round(timings.get(row.id, 0), 1),
                "model_raw": raw.get(row.id, []),
                "ocr_text": text,
                "records": [{"kind": r.kind, "title": r.title, "value_num": r.value_num, "value_text": r.value_text,
                             "unit": r.unit, "ref_text": r.ref_text, "ref_low": r.ref_low, "ref_high": r.ref_high,
                             "summary": r.summary, "confidence": r.confidence, "occurred_at": r.occurred_at,
                             "read_from": (r.detail or {}).get("read_from"), "detail": r.detail,
                             "held": getattr(r, "held", None), "status_": r.status, "flag": r.flag,
                             "full": r.model_dump(mode="json")}
                            for r in recs],
            }
        with contextlib.suppress(Exception):
            await queue.aclose()
    finally:
        clerk.read_document, clerk.ask, clerk.ask_picture = real_read, real_ask, real_pic
        if sampler:
            sampler.stop_ = True; time.sleep(0.6)
            out["peak_rss_gb"] = round(sampler.peak_rss / 1024 / 1024, 1)
            out["min_free_pct"] = sampler.min_free
        if server:
            server.stop()
        shutil.rmtree(home, ignore_errors=True)
    json.dump(out, open(HERE / "runs" / f"{run_name}.json", "w"), indent=1, default=str)
    print(json.dumps({k: v for k, v in out.items() if k != "docs"}),
          {k: (v["status"], v["model_seconds"], len(v["records"])) for k, v in out["docs"].items()}, flush=True)

asyncio.run(main())
