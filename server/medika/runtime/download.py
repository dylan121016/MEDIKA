"""Parallel, resumable, checksum-verified model downloads from Hugging Face (design L8).

How one file is fetched:

1. Ask ``<endpoint>/<repo>/resolve/<revision or main>/<file>`` without following the
   redirect. Hugging Face answers 302/307 with ``x-linked-size`` and ``x-linked-etag``: the
   sha256 for LFS files, the git blob sha1 for small plain files (the specialists' JSON).
   If missing, fall back to the tree API (``lfs.oid``, else ``oid``).
2. Split the file into 32 MiB chunks and fetch them over 16 connections with ``Range``
   requests, writing each at its offset in ``<file>.part``. Every range goes through the
   ``resolve`` URL again (redirects followed), because the CDN URL is signed and expires.
   A range must come back 206 with a matching ``Content-Range``.
3. Finished chunks are recorded in ``<file>.state`` (JSON: sha256, size, chunk size, done
   offsets), so a stopped download resumes where it was. The lead's ``pdl.py`` state files
   (a bare list of offsets, same chunk size) are accepted too.
4. When every chunk is in, hash the whole file in a worker thread (sha256, or git's
   ``sha1("blob <size>\\0" + data)`` for plain files) and compare. Only then is ``.part``
   renamed to the real name.

Every outbound request is counted in ``medika.events.network`` (the offline proof).

Free disk space is checked before anything is fetched. Progress is reported through a
callback; messages never name models ("12.3 of 51.7 GB · about 9 minutes left").
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from medika.config import ModelFile, ModelSpec
from medika.errors import MEDIKAError
from medika.events import network
from medika.runtime import catalog

log = logging.getLogger(__name__)

ENV_HF_ENDPOINT = "MEDIKA_HF_ENDPOINT"  # tests point this at a local fake
DEFAULT_ENDPOINT = "https://huggingface.co"
CHUNK = 32 * 1024 * 1024  # same as docs/reference/pdl.py, so its state files resume
CONNECTIONS = 16
RETRIES = 8
DISK_MARGIN = 1 * 10**9
USER_AGENT = "medika-model-download/1"

_SHA = re.compile(r"^[0-9a-f]{64}$")  # sha256 (LFS)
_GIT_SHA = re.compile(r"^[0-9a-f]{40}$")  # git blob sha1 (plain files)
_CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")


class DownloadError(MEDIKAError):
    status, code = 502, "download_failed"


class NotEnoughSpace(MEDIKAError):
    status, code = 507, "not_enough_space"


@dataclass
class Progress:
    done: int = 0
    total: int = 0
    phase: str = "downloading"  # downloading | checking
    rate: float = 0.0  # bytes per second, smoothed
    started: float = field(default_factory=time.monotonic)

    @property
    def fraction(self) -> float:
        return 0.0 if not self.total else min(1.0, self.done / self.total)

    def message(self) -> str:
        if self.phase == "checking":
            return "Checking the download…"
        if self.total >= 1e9:
            text = f"{self.done / 1e9:.1f} of {self.total / 1e9:.1f} GB"
        else:
            text = f"{max(0, round(self.done / 1e6))} of {round(self.total / 1e6)} MB"
        if self.rate > 0 and self.done < self.total:
            text += f" · {eta_words((self.total - self.done) / self.rate)}"
        return text


def eta_words(seconds: float) -> str:
    if seconds < 90:
        return "about a minute left"
    minutes = round(seconds / 60)
    if minutes < 90:
        return f"about {minutes} minutes left"
    hours = seconds / 3600
    return f"about {hours:.0f} hours left" if hours >= 1.5 else "about an hour left"


def endpoint() -> str:
    return os.environ.get(ENV_HF_ENDPOINT, DEFAULT_ENDPOINT).rstrip("/")


def resolve_url(repo: str, name: str, revision: str | None = None) -> str:
    return f"{endpoint()}/{repo}/resolve/{revision or 'main'}/{name}"


async def _count_request(request: httpx.Request) -> None:
    network.count_outbound()


def gb_words(n: int) -> str:
    return f"{n / 1e9:.1f} GB"


class Downloader:
    """Fetch every missing file of one catalogue model into its family folder."""

    def __init__(
        self,
        spec: ModelSpec,
        *,
        models: Path | None = None,
        on_progress: Callable[[Progress], None] | None = None,
        connections: int = CONNECTIONS,
        chunk: int = CHUNK,
    ) -> None:
        self.spec = spec
        self.models = models
        self.on_progress = on_progress or (lambda p: None)
        self.connections = connections
        self.chunk = chunk
        self.progress = Progress()
        self._cancel = asyncio.Event()
        self._rate_mark = (time.monotonic(), 0)

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def dest(self) -> Path:
        return catalog.family_dir(self.spec, self.models)

    def _missing(self) -> list[ModelFile]:
        return [
            f for f in self.spec.files
            if not catalog.file_installed(self.spec, f.name, f.bytes, self.models)
        ]

    # ------------------------------------------------------------ public

    async def run(self) -> None:
        missing = self._missing()
        self.progress.total = sum(f.bytes for f in self.spec.files)
        self.progress.done = self.progress.total - sum(f.bytes for f in missing)
        if not missing:
            self._report(force=True)
            return
        self.dest.mkdir(parents=True, exist_ok=True)
        already = sum(self._partial_bytes(f) for f in missing)
        self.progress.done += already
        self._rate_mark = (time.monotonic(), self.progress.done)
        self.check_space(sum(f.bytes for f in missing) - already)
        self._report(force=True)
        headers = {"User-Agent": USER_AGENT}
        limits = httpx.Limits(max_connections=self.connections + 2)
        timeout = httpx.Timeout(connect=20.0, read=60.0, write=60.0, pool=60.0)
        async with httpx.AsyncClient(
            headers=headers, limits=limits, timeout=timeout, http2=False,
            event_hooks={"request": [_count_request]},  # every request, redirects included
        ) as http:
            for f in missing:
                if self._cancel.is_set():
                    raise asyncio.CancelledError
                await self._fetch_file(http, f)
        self._report(force=True)

    def check_space(self, need: int) -> None:
        free = shutil.disk_usage(self.dest).free
        if need + DISK_MARGIN > free:
            raise NotEnoughSpace(
                f"MEDIKA needs about {gb_words(need + DISK_MARGIN)} of free space for this and "
                f"there is {gb_words(free)}. Free up some space and try again."
            )

    # ------------------------------------------------------------ one file

    def _paths(self, f: ModelFile) -> tuple[Path, Path, Path]:
        final = self.dest / f.name
        return final, final.with_name(f.name + ".part"), final.with_name(f.name + ".state")

    def _partial_bytes(self, f: ModelFile) -> int:
        _, part, state = self._paths(f)
        done = self._load_state(f, part, state, sha=None)
        return sum(min(self.chunk, f.bytes - off) for off in done)

    def _load_state(self, f: ModelFile, part: Path, state: Path, sha: str | None) -> set[int]:
        """Offsets already written. Discards a state that belongs to another file."""
        if not (part.exists() and state.exists()):
            return set()
        try:
            raw = json.loads(state.read_text())
        except (OSError, ValueError):
            return set()
        try:
            if part.stat().st_size != f.bytes:
                return set()
        except OSError:
            return set()
        if isinstance(raw, list):  # docs/reference/pdl.py format
            offsets = raw
        elif isinstance(raw, dict):
            if raw.get("size") != f.bytes or raw.get("chunk") != self.chunk:
                return set()
            saved = raw.get("digest") or raw.get("sha256")
            if sha and saved and saved != sha:
                return set()
            offsets = raw.get("done", [])
        else:
            return set()
        return {o for o in offsets if isinstance(o, int) and 0 <= o < f.bytes and o % self.chunk == 0}

    def _save_state(self, state: Path, f: ModelFile, sha: str, done: set[int]) -> None:
        tmp = state.with_name(state.name + ".tmp")
        tmp.write_text(json.dumps(
            {"digest": sha, "size": f.bytes, "chunk": self.chunk, "done": sorted(done)}
        ))
        tmp.replace(state)

    async def file_meta(self, http: httpx.AsyncClient, f: ModelFile) -> str:
        """The file's digest from Hugging Face (sha256 for LFS files, git blob sha1 for plain
        files) and a size check against the catalogue."""
        url = resolve_url(self.spec.hf_repo, f.name, self.spec.revision)
        sha = size = None
        try:
            r = await http.head(url, follow_redirects=False)
            etag = (r.headers.get("x-linked-etag") or r.headers.get("etag") or "").strip('"')
            etag = etag.removeprefix("W/").strip('"')
            if _SHA.match(etag) or _GIT_SHA.match(etag):
                sha = etag
            if r.headers.get("x-linked-size"):
                size = int(r.headers["x-linked-size"])
        except httpx.HTTPError as exc:
            log.info("HEAD %s failed: %r", url, exc)
        if sha is None:
            tree = f"{endpoint()}/api/models/{self.spec.hf_repo}/tree/{self.spec.revision or 'main'}"
            try:
                r = await http.get(tree)
                r.raise_for_status()
                for item in r.json():
                    if item.get("path") == f.name:
                        lfs = item.get("lfs") or {}
                        sha = lfs.get("oid") or item.get("oid")
                        size = lfs.get("size", item.get("size", size))
            except (httpx.HTTPError, ValueError) as exc:
                raise DownloadError(
                    "MEDIKA could not reach the download server. Check the internet "
                    "connection and try again."
                ) from exc
        if not sha or not (_SHA.match(sha) or _GIT_SHA.match(sha)):
            raise DownloadError("The download server did not say how to check this file.")
        if size is not None and size != f.bytes:
            log.error("%s: server size %s != catalogue %s", f.name, size, f.bytes)
            raise DownloadError("This download changed on the server. Please update MEDIKA.")
        return sha

    async def _fetch_file(self, http: httpx.AsyncClient, f: ModelFile) -> None:
        final, part, state = self._paths(f)
        sha = await self.file_meta(http, f)
        done = self._load_state(f, part, state, sha)
        if not done or not part.exists():
            done = set()
            with open(part, "wb") as fh:
                fh.truncate(f.bytes)
        self._save_state(state, f, sha, done)
        todo = [o for o in range(0, f.bytes, self.chunk) if o not in done]
        queue: asyncio.Queue[int] = asyncio.Queue()
        for o in todo:
            queue.put_nowait(o)
        fd = os.open(part, os.O_RDWR)
        failure: list[BaseException] = []
        try:
            async def worker() -> None:
                while not queue.empty() and not failure and not self._cancel.is_set():
                    off = queue.get_nowait()
                    try:
                        await self._fetch_range(http, f, fd, off)
                    except BaseException as exc:  # noqa: BLE001
                        failure.append(exc)
                        return
                    done.add(off)
                    self._save_state(state, f, sha, done)

            workers = [asyncio.create_task(worker()) for _ in range(min(self.connections, len(todo)) or 1)]
            try:
                await asyncio.gather(*workers)
            except asyncio.CancelledError:
                for w in workers:
                    w.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                raise
            os.fsync(fd)
        finally:
            os.close(fd)
        if failure:
            exc = failure[0]
            if isinstance(exc, (MEDIKAError, asyncio.CancelledError)):
                raise exc
            raise DownloadError(
                "The download stopped. Check the internet connection and try again; "
                "it will pick up where it left off."
            ) from exc
        if self._cancel.is_set():
            raise asyncio.CancelledError
        # Verify before the file gets its real name.
        self.progress.phase = "checking"
        self._report(force=True)
        hasher = sha256_file if len(sha) == 64 else git_blob_sha1
        actual = await asyncio.to_thread(hasher, part)
        self.progress.phase = "downloading"
        if actual != sha:
            log.error("%s: digest %s, expected %s", f.name, actual, sha)
            for p in (part, state):
                with contextlib.suppress(OSError):
                    p.unlink()
            raise DownloadError("The download was damaged on the way. Please try again.")
        part.replace(final)
        with contextlib.suppress(OSError):
            state.unlink()
        log.info("downloaded and verified %s", final)

    async def _fetch_range(self, http: httpx.AsyncClient, f: ModelFile, fd: int, off: int) -> None:
        end = min(off + self.chunk, f.bytes) - 1
        url = resolve_url(self.spec.hf_repo, f.name, self.spec.revision)
        delay = 1.0
        for attempt in range(RETRIES):
            if self._cancel.is_set():
                raise asyncio.CancelledError
            written = 0
            try:
                async with http.stream(
                    "GET", url, headers={"Range": f"bytes={off}-{end}"}, follow_redirects=True
                ) as r:
                    whole = off == 0 and end == f.bytes - 1
                    if r.status_code == 200 and whole:
                        pass  # a small file sent whole is fine
                    elif r.status_code != 206:
                        raise _RangeError(f"status {r.status_code}")
                    else:
                        m = _CONTENT_RANGE.match(r.headers.get("content-range", ""))
                        if not m or (int(m[1]), int(m[2]), int(m[3])) != (off, end, f.bytes):
                            raise _RangeError(f"content-range {r.headers.get('content-range')!r}")
                    buf = bytearray()
                    async for piece in r.aiter_bytes(1024 * 1024):
                        buf += piece
                        if len(buf) >= 4 * 1024 * 1024:
                            await asyncio.to_thread(os.pwrite, fd, bytes(buf), off + written)
                            written += len(buf)
                            self._advance(len(buf))
                            buf.clear()
                        if self._cancel.is_set():
                            raise asyncio.CancelledError
                    if buf:
                        await asyncio.to_thread(os.pwrite, fd, bytes(buf), off + written)
                        written += len(buf)
                        self._advance(len(buf))
                if written != end - off + 1:
                    raise _RangeError(f"short read {written} of {end - off + 1}")
                return
            except (httpx.HTTPError, _RangeError, OSError) as exc:
                self._advance(-written)
                if attempt == RETRIES - 1:
                    raise
                log.info("range %d of %s failed (%r); retrying", off, f.name, exc)
                await asyncio.sleep(min(30.0, delay))
                delay *= 2
            except BaseException:
                self._advance(-written)
                raise

    # ------------------------------------------------------------ progress

    def _advance(self, n: int) -> None:
        self.progress.done += n
        self._report()

    _last_report = 0.0

    def _report(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_report < 0.5:
            return
        t0, d0 = self._rate_mark
        if now - t0 >= 2.0:
            inst = (self.progress.done - d0) / (now - t0)
            self.progress.rate = inst if self.progress.rate == 0 else 0.7 * self.progress.rate + 0.3 * inst
            self._rate_mark = (now, self.progress.done)
        self._last_report = now
        self.on_progress(self.progress)


class _RangeError(Exception):
    pass


def sha256_file(path: Path, block: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(block):
            h.update(chunk)
    return h.hexdigest()


def git_blob_sha1(path: Path, block: int = 8 * 1024 * 1024) -> str:
    """git's object id for a file: sha1 of ``blob <size>\\0`` + content."""
    h = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    with open(path, "rb") as fh:
        while chunk := fh.read(block):
            h.update(chunk)
    return h.hexdigest()


def remove_partials(spec: ModelSpec, models: Path | None = None) -> None:
    d = catalog.family_dir(spec, models)
    for f in spec.files:
        for suffix in (".part", ".state", ".state.tmp"):
            p = d / (f.name + suffix)
            if p.exists() and not p.is_symlink():
                p.unlink()
