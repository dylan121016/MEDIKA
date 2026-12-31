"""A tiny in-process broadcast hub for long-lived SSE streams (models, imports).

Owner: foundation. Producers call ``hub.publish(item)`` from the event loop thread (or
``hub.publish_threadsafe(item)`` from a worker thread). Each listener gets its own bounded
queue; a slow listener drops its oldest items rather than slowing producers.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator


class EventHub[T]:
    def __init__(self, maxsize: int = 256) -> None:
        self._maxsize = maxsize
        self._queues: set[asyncio.Queue[T | None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def publish(self, item: T) -> None:
        for q in list(self._queues):
            if q.full():
                q.get_nowait()  # drop the oldest for this slow listener
            q.put_nowait(item)

    def publish_threadsafe(self, item: T) -> None:
        if self._loop is None:
            return  # nobody has ever listened
        self._loop.call_soon_threadsafe(self.publish, item)

    async def subscribe(self) -> AsyncIterator[T]:
        self._loop = asyncio.get_running_loop()
        q: asyncio.Queue[T | None] = asyncio.Queue(self._maxsize)
        self._queues.add(q)
        try:
            while True:
                item = await q.get()
                if item is None:
                    return
                yield item
        finally:
            self._queues.discard(q)

    def close(self) -> None:
        """End every subscription."""
        for q in list(self._queues):
            if q.full():
                q.get_nowait()
            q.put_nowait(None)

    @property
    def listeners(self) -> int:
        return len(self._queues)


class NetworkLedger:
    """What MEDIKA listens on and how many outbound connections it made this launch, for the
    offline proof in Settings (``GET /api/vault/usage``). Thread-safe; in memory only.

    - ``medika serve`` registers its own address; runtime registers each llama-server's.
    - Runtime calls ``count_outbound()`` once per outbound connection it opens (model
      downloads, update checks). Nothing else in MEDIKA may open outbound connections.
    """

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self._listening: set[str] = set()
        self._outbound = 0

    def listen(self, address: str) -> None:
        with self._lock:
            self._listening.add(address)

    def unlisten(self, address: str) -> None:
        with self._lock:
            self._listening.discard(address)

    def count_outbound(self, n: int = 1) -> None:
        with self._lock:
            self._outbound += n

    @property
    def listening(self) -> list[str]:
        with self._lock:
            return sorted(self._listening)

    @property
    def outbound_since_launch(self) -> int:
        with self._lock:
            return self._outbound

    def reset(self) -> None:
        """For tests."""
        with self._lock:
            self._listening.clear()
            self._outbound = 0


network = NetworkLedger()  # the one ledger for this process
