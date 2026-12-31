"""``ModelManager``: which model runs, when it loads and unloads, downloads and status.

Policies (design §3, §13 L2/L3):

- **At most one llama-server at a time.** Variants of the main model replace each other,
  and the clerk never sits beside the doctor (L3): asking for the other one waits for the
  request in flight, stops the running server and starts the other.
- **One request at a time, fair queue.** Requests for the same role are served in arrival
  order. Requests for the main model (people waiting on an answer) go ahead of clerk work,
  and while someone has used the main model in the last ``clerk_hold`` seconds the clerk is
  not swapped back in, so a conversation in the middle of an import doesn't thrash.
- **Idle unload.** The main model unloads after Settings' ``keep_loaded_minutes`` (default
  30) without use; the clerk after ``clerk_idle`` seconds. Never mid-request.
- **Crashes.** An unexpected exit is restarted automatically once (within
  ``restart_window``); a second crash is reported, and the next request tries again.
- **Memory pressure (L2).** While a main model with a lighter installed fallback runs and
  no one picked a model by hand, ``PressurePolicy`` watches the kernel's pressure level and
  swap growth; when it fires, the fallback is remembered (meta ``doctor_fallback``) and used
  from the next request (or right away if idle).
- **Choice.** Settings → Advanced can pin a main model (``Settings.doctor_model``, through
  ``PUT /api/settings``); otherwise ``catalog.choose`` picks from the memory tier and what
  is installed. A change of that choice clears the pressure fallback.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import shutil
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from medika import config
from medika.config import ModelSpec
from medika.contracts import ModelRole, ModelStatus, Vault
from medika.errors import BadRequest, Conflict, MEDIKAError, ModelUnavailable, NotFound
from medika.events import EventHub
from medika.runtime import catalog
from medika.runtime.client import LlamaClient
from medika.runtime.download import Downloader, Progress, remove_partials
from medika.runtime.memory import MemorySample, PressurePolicy, sample_memory
from medika.runtime.server import (
    COULD_NOT_START,
    NOT_INSTALLED,
    LlamaProcess,
    clear_stale_run_files,
    find_llama_server,
)

log = logging.getLogger(__name__)

NOT_READY = "MEDIKA is still getting ready. Please finish setting up first."
FALLBACK_NOTE = "Using this lighter version for now because memory was tight."
META_CLERK_ON = "use_document_reader"  # L11: Settings field / meta key, default off
META_SKIPPED = "followups_skipped"  # comma-separated ids the person removed: not re-fetched
FOLLOWUP_RESERVE = 20 * 10**9  # optional downloads always leave this much disk free
NO_SPACE_NOTE = "Skipped for now: not enough free disk space."
SKIPPED_NOTE = "Skipped. You can download it here at any time."
_UNSET = object()
META_OVERRIDE = "doctor_model"
META_FALLBACK = "doctor_fallback"
META_FALLBACK_AT = "doctor_fallback_at"  # unix time; the fallback lapses after FALLBACK_HOURS
FALLBACK_HOURS = 24  # then the better model gets another chance (pressure may have passed)


@dataclass(order=True)
class _Waiter:
    priority: int
    seq: int
    role: str = field(compare=False)
    future: asyncio.Future = field(compare=False)


@dataclass
class Lease:
    """What a request holds while it talks to llama-server."""

    manager: LlamaModelManager
    role: ModelRole
    process: LlamaProcess

    async def recover(self) -> None:
        """The server died under us: restart it if an automatic restart is allowed."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.process.wait(), 5)
        if not self.manager._auto_restart_allowed():
            raise ModelUnavailable(COULD_NOT_START)
        self.manager._note_auto_restart()
        self.process = await self.manager._ensure(self.role)


class LlamaModelManager:
    def __init__(
        self,
        home: Path,
        vault: Vault | None,
        *,
        models: Path | None = None,
        tick: float = 15.0,
        pressure_interval: float = 30.0,
        clerk_idle: float = 60.0,
        clerk_hold: float = 90.0,
        restart_window: float = 600.0,
        policy: PressurePolicy | None = None,
        sampler: Callable[[float], MemorySample] = sample_memory,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        memory_gb: float | None = None,
        startup_timeout: float | None = None,
    ) -> None:
        self.home = home
        self.vault = vault
        self._models = models  # None = config.models_dir() at call time
        self.tick = tick
        self.pressure_interval = pressure_interval
        self.clerk_idle = clerk_idle
        self.clerk_hold = clerk_hold
        self.restart_window = restart_window
        self.policy = policy or PressurePolicy()
        self.sampler = sampler
        self.clock = clock
        self.wall_clock = wall_clock
        self._memory_gb = memory_gb
        self._startup_timeout = startup_timeout

        self._hub: EventHub[ModelStatus] = EventHub()
        self._current: LlamaProcess | None = None
        self._loading: str | None = None
        self._busy = False
        self._waiters: list[_Waiter] = []
        self._seq = itertools.count()
        self._last_used = 0.0
        self._last_doctor_use = 0.0
        self._auto_restarts: deque[float] = deque()
        self._errors: dict[str, str] = {}
        self._downloads: dict[str, tuple[asyncio.Task, Downloader | None]] = {}
        self._dl_status: dict[str, ModelStatus] = {}
        self._download_lock: asyncio.Lock | None = None
        self._followup_notes: dict[str, str] = {}
        self._monitor_task: asyncio.Task | None = None
        self._watchers: set[asyncio.Task] = set()
        self._dispatch_timer: asyncio.TimerHandle | None = None
        self._next_pressure = 0.0
        self._policy_model: str | None = None
        self._policy_baseline_due = False
        self._seen_override: Any = _UNSET
        self._closed = False
        self._started = False

    # ------------------------------------------------------------ settings and choice

    @property
    def models(self) -> Path:
        return self._models or config.models_dir(self.home)

    def memory_gb(self) -> float:
        return config.system_memory_gb() if self._memory_gb is None else self._memory_gb

    def tier(self) -> config.MemoryTier:
        """The memory tier, after the installer's remembered flags (``install.json``)."""
        c = catalog.read_install_choice(self.home)
        return catalog.effective_tier(
            self.memory_gb(), lite=c.lite, small=c.small, quality=c.quality
        )

    def _meta(self, key: str) -> str | None:
        if self.vault is None:
            return None
        try:
            return self.vault.get_meta(key)
        except Exception:  # a locked or missing vault must not stop the models
            log.exception("reading %s failed", key)
            return None

    def _set_meta(self, key: str, value: str | None) -> None:
        if self.vault is not None:
            self.vault.set_meta(key, value)

    def keep_loaded_seconds(self) -> float:
        minutes = config.DEFAULT_KEEP_LOADED_MINUTES
        if self.vault is not None:
            try:
                minutes = self.vault.get_settings().keep_loaded_minutes
            except Exception:
                log.exception("reading settings failed")
        return float(minutes) * 60.0

    def _fallback(self) -> str | None:
        """The memory-pressure fallback, if one was recorded in the last FALLBACK_HOURS."""
        fallback = self._meta(META_FALLBACK)
        if not fallback:
            return None
        try:
            since = float(self._meta(META_FALLBACK_AT) or 0)
        except ValueError:
            since = 0.0
        if self.wall_clock() - since > FALLBACK_HOURS * 3600:
            self._clear_fallback()
            return None
        return fallback

    def _clear_fallback(self) -> None:
        with contextlib.suppress(Exception):
            self._set_meta(META_FALLBACK, None)
            self._set_meta(META_FALLBACK_AT, None)

    def _override(self) -> str | None:
        """``Settings.doctor_model``, if it names a main model in the catalogue."""
        value = None
        if self.vault is not None:
            try:
                value = self.vault.get_settings().doctor_model
            except Exception:
                value = self._meta(META_OVERRIDE)
        valid = any(s.id == value and s.role == "doctor" for s in config.MODEL_CATALOGUE)
        value = value if valid else None
        if value != self._seen_override:
            if self._seen_override is not _UNSET:
                self._clear_fallback()  # the person chose: forget the pressure fallback
            self._seen_override = value
        return value

    def clerk_enabled(self) -> bool:
        """L11: the person turned the separate document reader on (``Settings.
        use_document_reader``, meta ``use_document_reader``). Default off."""
        if self.vault is None:
            return False
        try:
            return bool(self.vault.get_settings().use_document_reader)
        except Exception:  # an unreadable vault: fall back to the raw meta key
            return (self._meta(META_CLERK_ON) or "").strip().lower() in ("1", "true", "yes")

    def choice(self) -> catalog.Choice:
        override = self._override()
        fallback = self._fallback()
        return catalog.choose(
            self.tier(), catalog.installed_ids(self.models), override=override,
            fallback=fallback, memory_gb=self.memory_gb(), clerk_enabled=self.clerk_enabled(),
        )

    def model_for(self, role: str) -> str | None:
        if role not in ("doctor", "clerk"):
            return None
        c = self.choice()
        return c.doctor if role == "doctor" else (c.clerk or c.doctor)

    def has_vision(self, role: str) -> bool:
        mid = self.model_for(role)
        if not mid:
            return False
        cur = self._current
        if cur is not None and cur.spec.id == mid and cur.alive and not cur.stopping:
            return cur.vision
        spec = config.model_spec(mid)
        return bool(spec.mmproj) and catalog.file_installed(
            spec, spec.mmproj, next(f.bytes for f in spec.files if f.kind == "mmproj"),
            self.models,
        )

    # ------------------------------------------------------------ Protocol: status

    def recommended(self) -> list[str]:
        """``ModelStatus.recommended``: the main model (chosen or tier's) and the helpers."""
        return sorted(catalog.recommended(self.tier(), self._override()))

    def followups(self) -> list[str]:
        """``ModelStatus.optional_followup``: fetched in the background after first run."""
        c = catalog.read_install_choice(self.home)
        return catalog.followups(self.tier(), lite=c.lite, override=self._override())

    def status(self) -> list[ModelStatus]:
        rec, follow, skipped = self.recommended(), self.followups(), self._skipped()
        return [self._status_for(s, rec, follow, skipped) for s in config.MODEL_CATALOGUE]

    def _note(self, model_id: str) -> str | None:
        """Read-only pressure-fallback state for Settings → Advanced."""
        return FALLBACK_NOTE if self._fallback() == model_id else None

    def _status_for(
        self, spec: ModelSpec, rec_ids: list[str] | None = None,
        follow_ids: list[str] | None = None, skipped: set[str] | None = None,
    ) -> ModelStatus:
        st = self._raw_status(spec)
        update: dict[str, Any] = {
            "recommended": spec.id in (self.recommended() if rec_ids is None else rec_ids),
            "optional_followup": spec.id in (
                self.followups() if follow_ids is None else follow_ids
            ),
            "skipped": spec.id in (self._skipped() if skipped is None else skipped),
        }
        update["label"], update["note"] = catalog.wording(spec, self.tier(), self.memory_gb())
        if all(getattr(st, k) == v for k, v in update.items()):
            return st
        return st.model_copy(update=update)

    def _raw_status(self, spec: ModelSpec) -> ModelStatus:
        if spec.id in self._dl_status:
            return self._dl_status[spec.id]
        base = dict(role=spec.role, id=spec.id, name=spec.name, size_gb=spec.size_gb)
        cur = self._current
        if self._loading == spec.id:
            return ModelStatus(**base, state="loading", message="Getting ready…")
        if cur is not None and cur.spec.id == spec.id and cur.alive and cur.ready_at and not cur.stopping:
            return ModelStatus(**base, state="loaded", progress=1.0, message=self._note(spec.id))
        installed = catalog.is_installed(spec, self.models)
        if installed:
            # A failed start or crash keeps an installed model "ready" (with the reason), so
            # /api/status stays ready and the next question can try again.
            return ModelStatus(**base, state="ready", progress=1.0,
                               message=self._errors.get(spec.id) or self._note(spec.id))
        if spec.id in self._errors:
            return ModelStatus(**base, state="error", message=self._errors[spec.id])
        note = self._followup_notes.get(spec.id)
        if note is None and spec.id in self._skipped():
            note = SKIPPED_NOTE
        return ModelStatus(**base, state="missing", message=note)

    def _publish(self, model_id: str) -> None:
        self._hub.publish(self._status_for(config.model_spec(model_id)))

    def events(self) -> AsyncIterator[ModelStatus]:
        return self._hub.subscribe()

    # ------------------------------------------------------------ Protocol: loading

    async def ensure_loaded(self, role: ModelRole) -> LlamaClient:
        if role not in ("doctor", "clerk"):
            raise ModelUnavailable("That helper is not available on this Mac.")
        async with self.lease(role):
            pass
        return LlamaClient(self, role)

    async def unload(self, role: ModelRole) -> None:
        mid = self.model_for(role)
        cur = self._current
        if cur is None or cur.spec.id != mid:
            return
        await self._acquire("maint")
        try:
            if self._current is cur:
                await self._stop_current()
        finally:
            self._release()

    @asynccontextmanager
    async def lease(self, role: ModelRole) -> AsyncIterator[Lease]:
        """Hold the model for one request: queued fairly, loaded (or swapped in) first."""
        if role not in ("doctor", "clerk"):
            raise ModelUnavailable("That helper is not available on this Mac.")
        self._start_background()
        await self._acquire(role)
        try:
            proc = await self._ensure(role)
            yield Lease(self, role, proc)
        finally:
            now = self.clock()
            self._last_used = now
            if role == "doctor" or self.model_for("clerk") == self.model_for("doctor"):
                self._last_doctor_use = now
            self._release()

    async def _ensure(self, role: str) -> LlamaProcess:
        """Called with the queue held. Returns a healthy server for ``role``'s model."""
        if self._closed:
            raise ModelUnavailable(NOT_READY)
        mid = self.model_for(role)
        if mid is None:
            raise ModelUnavailable(NOT_READY)
        cur = self._current
        if cur is not None and cur.spec.id == mid and cur.alive and not cur.stopping:
            return cur
        if cur is not None:
            await self._stop_current()
        binary = find_llama_server(self.home)
        if binary is None:
            raise ModelUnavailable(NOT_INSTALLED)
        spec = config.model_spec(mid)
        if spec.role not in ("doctor", "clerk"):  # specialists are MLX helpers, never served
            raise ModelUnavailable("That helper is not available on this Mac.")
        extra = ["--cache-ram", "1024"] if self.memory_gb() < 24 else []
        proc = LlamaProcess(spec, binary, home=self.home, models=self.models, extra_args=extra)
        self._loading = mid
        self._errors.pop(mid, None)
        self._publish(mid)
        try:
            if self._startup_timeout is not None:
                await proc.start(self._startup_timeout)
            else:
                await proc.start()
        except BaseException as exc:
            self._loading = None
            with contextlib.suppress(Exception):
                await proc.stop(grace=2)
            if isinstance(exc, MEDIKAError):
                self._errors[mid] = exc.message
                log.error("could not start %s: %s\n%s", mid, exc.message, proc.log_tail(2000))
            self._publish(mid)
            raise
        self._loading = None
        self._current = proc
        self._last_used = self.clock()
        watcher = asyncio.create_task(self._watch(proc))
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watchers.discard)
        self._reset_policy(proc)
        self._publish(mid)
        return proc

    async def _stop_current(self) -> None:
        cur = self._current
        if cur is None:
            return
        # The idle monitor can be cancelled mid-stop by aclose(). Keep ownership
        # until the process and its lifeline are closed, so shutdown can finish it.
        await cur.stop()
        if self._current is cur:
            self._current = None
        self._publish(cur.spec.id)

    async def _watch(self, proc: LlamaProcess) -> None:
        rc = await proc.wait()
        if proc.stopping or self._closed:
            return
        await proc.close_pipe()
        for f in (proc.key_file, proc.pid_file):
            with contextlib.suppress(OSError):
                f.unlink()
        mid = proc.spec.id
        log.error("%s stopped unexpectedly (exit %s)\n%s", mid, rc, proc.log_tail(2000))
        self._errors[mid] = "Stopped unexpectedly."
        if self._current is proc:
            self._current = None
        self._publish(mid)
        # One automatic restart, if nobody is using the queue right now (a request in
        # flight restarts it itself through Lease.recover).
        if not self._busy and not self._waiters and self._auto_restart_allowed():
            self._note_auto_restart()
            task = asyncio.create_task(self._auto_restart(mid))
            self._watchers.add(task)
            task.add_done_callback(self._watchers.discard)

    async def _auto_restart(self, mid: str) -> None:
        if not await self._try_acquire():
            return
        try:
            role = "doctor" if self.model_for("doctor") == mid else "clerk"
            if self.model_for(role) == mid:
                await self._ensure(role)
                log.info("%s restarted after a crash", mid)
        except MEDIKAError as exc:
            log.error("automatic restart of %s failed: %s", mid, exc.message)
        finally:
            self._release()

    def _auto_restart_allowed(self) -> bool:
        now = self.clock()
        while self._auto_restarts and now - self._auto_restarts[0] > self.restart_window:
            self._auto_restarts.popleft()
        return not self._auto_restarts

    def _note_auto_restart(self) -> None:
        self._auto_restarts.append(self.clock())

    # ------------------------------------------------------------ the queue

    _PRIORITY = {"maint": 0, "doctor": 1, "clerk": 2}

    async def _acquire(self, role: str) -> None:
        if self._closed:
            raise ModelUnavailable(NOT_READY)
        if not self._busy and not self._waiters and self._may_run(role):
            self._busy = True
            return
        fut = asyncio.get_running_loop().create_future()
        w = _Waiter(self._PRIORITY[role], next(self._seq), role, fut)
        self._waiters.append(w)
        self._dispatch()
        try:
            await fut
        except BaseException:
            if w in self._waiters:
                self._waiters.remove(w)
            elif fut.done() and not fut.cancelled() and fut.exception() is None:
                self._release()  # we were granted the queue just as we were cancelled
            raise

    async def _try_acquire(self) -> bool:
        if self._busy or self._waiters or self._closed:
            return False
        self._busy = True
        return True

    def _release(self) -> None:
        self._busy = False
        self._dispatch()

    def _may_run(self, role: str) -> bool:
        """The clerk waits while the main model was used in the last ``clerk_hold`` s."""
        if role != "clerk":
            return True
        doctor, clerk = self.model_for("doctor"), self.model_for("clerk")
        cur = self._current
        if doctor == clerk or cur is None or cur.spec.id != doctor:
            return True
        return self.clock() - self._last_doctor_use >= self.clerk_hold

    def _dispatch(self) -> None:
        if self._busy or not self._waiters:
            return
        self._waiters.sort()
        for w in self._waiters:
            if w.future.done():
                continue
            if self._may_run(w.role):
                self._waiters.remove(w)
                self._busy = True
                w.future.set_result(None)
                return
        # Only held-back clerk work is waiting: look again when the hold ends.
        if self._dispatch_timer is None:
            delay = max(0.05, self.clerk_hold - (self.clock() - self._last_doctor_use))

            def again() -> None:
                self._dispatch_timer = None
                self._dispatch()

            self._dispatch_timer = asyncio.get_running_loop().call_later(delay, again)

    # ------------------------------------------------------------ background work

    def _start_background(self) -> None:
        if self._started or self._closed:
            return
        self._started = True
        clear_stale_run_files(self.home)
        self._monitor_task = asyncio.create_task(self._monitor())

    async def _monitor(self) -> None:
        while not self._closed:
            try:
                await self._idle_check()
                await self._pressure_check()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("model monitor")
            await asyncio.sleep(self.tick)

    async def _idle_check(self) -> None:
        cur = self._current
        if cur is None or not cur.alive or self._busy or self._waiters:
            return
        doctor, clerk = self.model_for("doctor"), self.model_for("clerk")
        is_clerk = cur.spec.id == clerk and clerk != doctor
        limit = self.clerk_idle if is_clerk else self.keep_loaded_seconds()
        if cur.spec.id not in (doctor, clerk):
            limit = 0.0  # no longer the chosen model (quality change, fallback)
        if self.clock() - self._last_used < limit:
            return
        if await self._try_acquire():
            try:
                if self._current is cur:
                    log.info("unloading %s after %.0f s idle", cur.spec.id, self.clock() - self._last_used)
                    await self._stop_current()
            finally:
                self._release()

    # --- memory pressure (L2)

    def _fallback_target(self, current_id: str) -> str | None:
        """The lighter installed model to switch to from ``current_id``, if any."""
        if self._override():
            return None  # the user picked a model by hand: leave it
        spec = config.model_spec(current_id)
        if spec.role != "doctor":
            return None
        installed = catalog.installed_ids(self.models)
        tier = self.tier()
        preferred = catalog.tier_fallback(tier) if tier.doctor == current_id else None
        options = [preferred] if preferred else []
        options += [s.id for s in catalog.variants(spec.family) if catalog.rank(s) < catalog.rank(spec)]
        for mid in options:
            if mid and mid in installed and catalog.rank(config.model_spec(mid)) < catalog.rank(spec):
                return mid
        return None

    def _reset_policy(self, proc: LlamaProcess) -> None:
        """Watch memory only while a model with a lighter installed fallback runs."""
        self._policy_model = None
        if self._fallback_target(proc.spec.id) is None:
            return
        self._policy_model = proc.spec.id
        self._policy_baseline_due = True
        self._next_pressure = 0.0

    async def _pressure_check(self) -> None:
        cur = self._current
        if cur is None or not cur.alive or self._policy_model != cur.spec.id:
            return
        now = self.clock()
        if now < self._next_pressure:
            return
        self._next_pressure = now + self.pressure_interval
        sample = await asyncio.to_thread(self.sampler, now)
        if self._policy_baseline_due:  # first sample after loading is the baseline
            self.policy.reset(sample)
            self._policy_baseline_due = False
            return
        reason = self.policy.observe(sample)
        if reason is None:
            return
        target = self._fallback_target(cur.spec.id)
        if target is None:
            return
        log.warning("memory is tight (%s): switching %s → %s", reason, cur.spec.id, target)
        self._set_meta(META_FALLBACK, target)
        self._set_meta(META_FALLBACK_AT, str(int(self.wall_clock())))
        self._policy_model = None
        self._publish(target)
        if await self._try_acquire():
            try:
                if self._current is cur:
                    await self._stop_current()  # the next request loads the lighter one
            finally:
                self._release()

    # ------------------------------------------------------------ Protocol: downloads

    # --- follow-ups (lead decision): fallback and clerk, in the background, after first run

    def _skipped(self) -> set[str]:
        raw = self._meta(META_SKIPPED) or ""
        return {x for x in raw.split(",") if x}

    def _set_skipped(self, ids: set[str]) -> None:
        with contextlib.suppress(Exception):
            self._set_meta(META_SKIPPED, ",".join(sorted(ids)) or None)

    async def start_followups(
        self, ids: list[str] | None = None, *, confirm: bool = False
    ) -> list[ModelStatus]:
        """Start follow-up downloads the person asked for (L9: MEDIKA never starts a download
        by itself). ``ids`` names which follow-ups; ``confirm=True`` with no ids means every
        follow-up. Neither: ``BadRequest``, nothing fetched. Refused until a main model is on
        disk. Skips what is installed, already downloading, or would leave under
        ``FOLLOWUP_RESERVE`` free; a clerk with a known existing copy is linked, not fetched."""
        follow = self.followups()
        if ids:
            unknown = [m for m in ids if m not in follow]
            if unknown:
                raise BadRequest("Those are not optional downloads for this Mac.")
            wanted = [m for m in follow if m in ids]
        elif confirm:
            skipped = self._skipped()
            wanted = [m for m in follow if m not in skipped]  # the person removed these
        else:
            raise BadRequest("Choose which optional downloads to start.", code="confirm_required")
        if self.choice().doctor is None:
            raise Conflict("MEDIKA needs its main download first.", code="main_model_missing")
        self.models.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.models).free
        planned = 0
        for mid in wanted:
            spec = config.model_spec(mid)
            if mid in self._downloads or catalog.is_installed(spec, self.models):
                continue
            need = catalog.missing_bytes(spec, self.models)
            if planned + need + FOLLOWUP_RESERVE > free:
                self._followup_notes[mid] = NO_SPACE_NOTE
                self._publish(mid)
                continue
            self._followup_notes.pop(mid, None)
            planned += need
            await self.download(mid)
        statuses = self.status()
        return [st for st in statuses if st.id in wanted]

    async def download(self, model_id: str) -> None:
        spec = self._spec(model_id)
        skipped = self._skipped()
        if model_id in skipped:  # asked for by hand: no longer skipped
            self._set_skipped(skipped - {model_id})
        self._followup_notes.pop(model_id, None)
        if model_id in self._downloads:
            return
        if spec.role == "clerk" and not catalog.is_installed(spec, self.models):
            # An existing complete copy the person pointed us at: link it, never re-download.
            if await asyncio.to_thread(catalog.reuse_existing_clerk, self.home, spec.id, self.models):
                log.info("linked the existing copy of %s instead of downloading", spec.id)
        if catalog.is_installed(spec, self.models):
            self._publish(model_id)
            return
        self._dl_status[model_id] = ModelStatus(
            role=spec.role, id=spec.id, name=spec.name, size_gb=spec.size_gb,
            state="downloading", progress=0.0, message="Waiting to start…",
        )
        self._publish(model_id)
        task = asyncio.create_task(self._run_download(spec))
        self._downloads[model_id] = (task, None)

    async def _run_download(self, spec: ModelSpec) -> None:
        if self._download_lock is None:
            self._download_lock = asyncio.Lock()
        base = dict(role=spec.role, id=spec.id, name=spec.name, size_gb=spec.size_gb)

        def on_progress(p: Progress) -> None:
            self._dl_status[spec.id] = ModelStatus(
                **base, state="downloading", progress=round(p.fraction, 4), message=p.message()
            )
            self._publish(spec.id)

        dl = Downloader(spec, models=self.models, on_progress=on_progress)
        try:
            async with self._download_lock:  # one at a time: they share the line anyway
                task = self._downloads[spec.id][0]
                self._downloads[spec.id] = (task, dl)
                await dl.run()
            self._dl_status.pop(spec.id, None)
            self._errors.pop(spec.id, None)
        except asyncio.CancelledError:
            p = dl.progress
            self._dl_status[spec.id] = ModelStatus(
                **base, state="missing", progress=round(p.fraction, 4),
                message="Paused at " + p.message().split(" · ")[0]
                if p.done else None,
            )
        except MEDIKAError as exc:
            self._dl_status.pop(spec.id, None)
            self._errors[spec.id] = exc.message
        except Exception:
            log.exception("download of %s failed", spec.id)
            self._dl_status.pop(spec.id, None)
            self._errors[spec.id] = "The download stopped. Please try again."
        finally:
            self._downloads.pop(spec.id, None)
            self._publish(spec.id)

    async def cancel(self, model_id: str) -> None:
        self._spec(model_id)
        entry = self._downloads.get(model_id)
        if entry is None:
            return
        task, dl = entry
        if dl is not None:
            dl.cancel()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    async def delete(self, model_id: str) -> None:
        """Remove a model's files (and any partial download). Files another installed
        model shares (a projector) stay. Links into other folders are unlinked, never
        followed; nothing outside the models folder is ever deleted."""
        spec = self._spec(model_id)
        await self.cancel(model_id)
        cur = self._current
        if cur is not None and cur.spec.id == model_id:
            await self._acquire("maint")
            try:
                if self._current is cur:
                    await self._stop_current()
            finally:
                self._release()
        remove_partials(spec, self.models)
        root = self.models.resolve()
        family = catalog.family_dir(spec, self.models)
        keep: set[str] = set()
        for other in config.MODEL_CATALOGUE:
            if other.id != spec.id and other.family == spec.family and catalog.is_installed(other, self.models):
                keep.update(f.name for f in other.files)
        for f in spec.files:
            if f.name in keep:
                continue
            p = family / f.name
            if p.is_symlink():
                p.unlink()
            elif p.exists():
                if not p.resolve().is_relative_to(root):
                    log.error("refusing to delete %s: outside %s", p, root)
                    continue
                p.unlink()
        with contextlib.suppress(OSError):
            family.rmdir()  # only if empty
        self._dl_status.pop(model_id, None)
        self._errors.pop(model_id, None)
        if model_id in self.followups():  # removed by the person: don't fetch it again
            self._set_skipped(self._skipped() | {model_id})
        self._publish(model_id)

    def _spec(self, model_id: str) -> ModelSpec:
        try:
            return config.model_spec(model_id)
        except KeyError:
            raise NotFound("There is no such download.") from None

    # ------------------------------------------------------------ shutdown

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._dispatch_timer is not None:
            self._dispatch_timer.cancel()
        for w in self._waiters:
            if not w.future.done():
                w.future.set_exception(ModelUnavailable(NOT_READY))
        self._waiters.clear()
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._monitor_task
        for mid in list(self._downloads):
            await self.cancel(mid)
        tasks = list(self._watchers)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        cur, self._current = self._current, None
        if cur is not None:
            await cur.stop()
        self._hub.close()
