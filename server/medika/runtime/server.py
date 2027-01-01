"""One ``llama-server`` process: find the binary, start it behind the supervisor, wait until
it is healthy, stop it.

Privacy (design §5.2): binds 127.0.0.1 on a random free port, with a random API key passed
in a 0600 file under ``run/`` (``--api-key-file``, so the key never shows in ``ps``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import shutil
import signal
import socket
import sys
import time
from pathlib import Path

import httpx

from medika import config
from medika.config import ModelSpec
from medika.errors import ModelUnavailable
from medika.events import network
from medika.runtime import catalog

log = logging.getLogger(__name__)

ENV_LLAMA_SERVER = "MEDIKA_LLAMA_SERVER"  # explicit binary (tests, development)
ENV_NO_HOMEBREW = "MEDIKA_NO_HOMEBREW"  # ignore Homebrew's copy (installer tests)
HOMEBREW_PATHS = ("/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server")
LLAMA_NAME = "llama-server.exe" if sys.platform == "win32" else "llama-server"
SUPERVISOR = Path(__file__).with_name("supervisor.py")

STARTUP_TIMEOUT = 600.0  # a 50 GB model from a cold disk can take minutes
STOP_GRACE = 10.0

NOT_INSTALLED = "MEDIKA needs to finish installing. Please run the installer again."
COULD_NOT_START = "MEDIKA had trouble getting ready. Please try again in a moment."


def find_llama_server(home: Path | None = None) -> Path | None:
    """MEDIKA's own copy first (``<home>/runtime/llama/llama-server``), then Homebrew, then
    PATH. ``MEDIKA_LLAMA_SERVER`` overrides everything."""
    env = os.environ.get(ENV_LLAMA_SERVER)
    if env:
        p = Path(env).expanduser()
        return p if p.is_file() and os.access(p, os.X_OK) else None
    candidates = [(home or config.vault_dir()) / "runtime" / "llama" / LLAMA_NAME]
    if sys.platform == "darwin" and not os.environ.get(ENV_NO_HOMEBREW):
        candidates += [Path(p) for p in HOMEBREW_PATHS]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c
    found = shutil.which(LLAMA_NAME)
    if found and not (os.environ.get(ENV_NO_HOMEBREW) and found in HOMEBREW_PATHS):
        return Path(found)
    return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((config.HOST, 0))
        return s.getsockname()[1]


def _private_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(p, 0o700)
    return p


class LlamaProcess:
    """A started (or starting) llama-server for one catalogue model."""

    def __init__(
        self,
        spec: ModelSpec,
        binary: Path,
        *,
        home: Path,
        models: Path | None = None,
        extra_args: list[str] | None = None,
    ) -> None:
        self.spec = spec
        self.binary = binary
        self.home = home
        self.models = models
        self.extra_args = extra_args or []
        self.port = 0
        self.api_key = secrets.token_urlsafe(32)
        self.proc: asyncio.subprocess.Process | None = None
        self.started_at = 0.0
        self.ready_at = 0.0
        self.stopping = False  # set before an intentional stop, so exits aren't crashes
        self.vision = False
        self.n_ctx: int | None = None
        run = _private_dir(config.run_dir(home))
        self.key_file = run / f"{spec.id}.key"
        self.pid_file = run / f"{spec.id}.pid"
        self.log_path = _private_dir(config.logs_dir(home)) / f"llama-{spec.id}.log"

    # ------------------------------------------------------------ command line

    def command(self) -> list[str]:
        main = catalog.file_path(self.spec, self.spec.main_file, self.models)
        args = [
            str(self.binary),
            "-m", str(main),
            "--host", config.HOST,
            "--port", str(self.port),
            "--api-key-file", str(self.key_file),
            "--jinja",
            "--reasoning-format", "deepseek",
            "-c", str(self.spec.context),
            "-ngl", "999",  # every layer on the GPU
            "-np", "1",  # one slot: the whole context for one request (we queue the rest)
            "--no-webui",
            "--alias", self.spec.id,
        ]
        mmproj = self.spec.mmproj
        if mmproj and catalog.file_installed(
            self.spec, mmproj, next(f.bytes for f in self.spec.files if f.name == mmproj),
            self.models,
        ):
            args += ["--mmproj", str(catalog.file_path(self.spec, mmproj, self.models))]
            self.vision = True
        return args + self.extra_args

    @property
    def base_url(self) -> str:
        return f"http://{config.HOST}:{self.port}"

    @property
    def address(self) -> str:
        return f"{config.HOST}:{self.port}"

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    # ------------------------------------------------------------ start / stop

    async def start(self, timeout: float = STARTUP_TIMEOUT) -> None:
        """Spawn and wait until ``/health`` says ok. Retries once on a port clash."""
        for attempt in range(3):
            self.port = free_port()
            await self._spawn()
            try:
                await self._wait_healthy(timeout)
                network.listen(self.address)  # Settings' offline proof lists it
                return
            except _EarlyExit as exc:
                # The next spawn replaces self.proc. Finish the old supervisor's
                # pipe now, on the same loop that opened it.
                await self.close_pipe()
                if attempt < 2 and "bind" in exc.tail.lower():
                    continue  # someone took the port between our check and the bind
                raise ModelUnavailable(COULD_NOT_START) from exc

    async def _spawn(self) -> None:
        fd = os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(self.api_key + "\n")
        if self.log_path.exists():
            with contextlib.suppress(OSError):
                self.log_path.replace(self.log_path.with_suffix(".log.1"))
        log_fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        cmd = self.command()
        log.info("starting %s on port %d", self.spec.id, self.port)
        # POSIX: own session/process group so stop() can signal the whole tree.
        # Windows: no console window and a group we can terminate; the supervisor's stdin
        # pipe is its lifeline there too (closing it is how stop() asks it to shut down).
        if sys.platform == "win32":
            extra: dict[str, object] = {
                "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
            }
        else:
            extra = {"start_new_session": True}
        try:
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(SUPERVISOR), "--", *cmd,
                stdin=asyncio.subprocess.PIPE,  # the supervisor's lifeline (see supervisor.py)
                stdout=log_fd, stderr=log_fd,
                close_fds=True,
                **extra,
            )
        finally:
            os.close(log_fd)
        self.started_at = time.monotonic()
        self.stopping = False
        self.pid_file.write_text(json.dumps({
            "pid": self.proc.pid, "model": self.spec.id, "port": self.port,
            "started": time.time(),
        }))
        os.chmod(self.pid_file, 0o600)

    async def _wait_healthy(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        # Even the health check sends the model server’s bearer token.
        # A machine-wide HTTP proxy must never receive a loopback request.
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as http:
            while True:
                if not self.alive:
                    raise _EarlyExit(self.log_tail())
                try:
                    r = await http.get(f"{self.base_url}/health", headers=self.headers)
                    if r.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline:
                    await self.stop()
                    raise ModelUnavailable(COULD_NOT_START)
                await asyncio.sleep(0.25)
            with contextlib.suppress(httpx.HTTPError, ValueError, KeyError, TypeError):
                r = await http.get(f"{self.base_url}/props", headers=self.headers)
                gen = r.json().get("default_generation_settings", {})
                self.n_ctx = gen.get("n_ctx") or r.json().get("n_ctx")
        self.ready_at = time.monotonic()
        log.info(
            "%s ready in %.1f s (n_ctx=%s)", self.spec.id, self.ready_at - self.started_at,
            self.n_ctx,
        )

    async def wait(self) -> int:
        assert self.proc is not None
        return await self.proc.wait()

    async def stop(self, grace: float = STOP_GRACE) -> None:
        """Stop this server (only ever our own process group)."""
        self.stopping = True
        network.unlisten(self.address)
        proc = self.proc
        if proc is not None and proc.returncode is None:
            if sys.platform == "win32":
                # Closing the supervisor's stdin is its stop signal; it terminates
                # llama-server and exits. TerminateProcess is the fallback.
                await self.close_pipe()
                try:
                    await asyncio.wait_for(proc.wait(), grace + 2)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        proc.kill()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(proc.wait(), 5)
            else:
                with contextlib.suppress(ProcessLookupError):
                    proc.send_signal(signal.SIGTERM)  # the supervisor forwards it
                try:
                    await asyncio.wait_for(proc.wait(), grace + 2)
                except TimeoutError:
                    # The supervisor is still alive (not reaped), so its pid is still our
                    # process group's id: this can only reach processes we started.
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(proc.wait(), 5)
        await self.close_pipe()
        for f in (self.key_file, self.pid_file):
            with contextlib.suppress(OSError):
                f.unlink()

    async def close_pipe(self) -> None:
        """Finish closing the supervisor's lifeline before its event loop goes away."""
        writer = self.proc.stdin if self.proc is not None else None
        if writer is not None and not writer.is_closing():
            writer.close()
            with contextlib.suppress(ConnectionError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), timeout=2)

    def log_tail(self, n: int = 4000) -> str:
        try:
            data = self.log_path.read_bytes()
        except OSError:
            return ""
        return data[-n:].decode("utf-8", "replace")


class _EarlyExit(Exception):
    def __init__(self, tail: str) -> None:
        super().__init__("llama-server exited during startup")
        self.tail = tail


def clear_stale_run_files(home: Path) -> None:
    """Remove pid and key files left by a previous launch. Never signals anything: the
    supervisor already stopped those servers when the old MEDIKA went away."""
    run = config.run_dir(home)
    if not run.is_dir():
        return
    for f in list(run.glob("*.pid")) + list(run.glob("*.key")):
        with contextlib.suppress(OSError):
            f.unlink()
