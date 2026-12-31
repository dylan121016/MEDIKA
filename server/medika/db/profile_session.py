"""Temporary access to passcode-protected profiles, shared by local windows.

Expiry is enforced on the server at access time. Neither background reads
nor a stale keepalive can extend an expired session. The wall clock covers
sleep on platforms whose monotonic clock pauses. Clock rollback fails closed.
"""
from __future__ import annotations

import math
import threading
import time

from medika.contracts import ProfileSessionStatus


def _now() -> tuple[float, float]:
    return time.monotonic(), time.time()


class ProfileSession:
    def __init__(self) -> None:
        self._mutex = threading.RLock()
        self._ids: set[str] = set()
        self._generation = 0
        self._seconds = 0
        self._last = (0.0, 0.0)

    def _remaining(self, now: tuple[float, float]) -> int:
        if not self._ids:
            return 0
        elapsed = (now[0] - self._last[0], now[1] - self._last[1])
        if min(elapsed) < 0 or max(elapsed) >= self._seconds:
            self.clear()
            return 0
        return math.ceil((self._seconds - max(elapsed)) * 1000)

    def status(self, *, activity: bool = False) -> ProfileSessionStatus:
        with self._mutex:
            now = _now()
            remaining = self._remaining(now)
            if remaining and activity:
                self._last = now
                remaining = self._seconds * 1000
            return ProfileSessionStatus(generation=self._generation, remaining_ms=remaining)

    def update_timeout(self, minutes: int) -> None:
        with self._mutex:
            self._remaining(_now())
            self._seconds = minutes * 60
            self._remaining(_now())

    def contains(self, member_id: str) -> bool:
        with self._mutex:
            self._remaining(_now())
            return member_id in self._ids

    def open(self, member_id: str, minutes: int, generation: int) -> bool:
        with self._mutex:
            now = _now()
            self._remaining(now)
            # Relock, erase or a passcode change during verification wins.
            if generation != self._generation:
                return False
            self._ids.add(member_id)
            self._seconds = minutes * 60
            self._last = now
            return True

    def close(self, member_id: str) -> None:
        with self._mutex:
            self._ids.discard(member_id)
            self._generation += 1

    def clear(self) -> None:
        with self._mutex:
            self._ids.clear()
            self._generation += 1
