"""Memory pressure sampling and the BF16 → Q8_0 fallback policy (design §13 L2).

macOS fills free memory with file cache, and the main model's weights are memory-mapped, so
"free pages" and absolute swap are useless signals (on the development Mac swap sat at 11.6 of
13.3 GB used and free pages near zero while everything was fine). The policy therefore looks
only at:

- the kernel's own pressure level (``kern.memorystatus_vm_pressure_level``: 1 normal,
  2 warning, 4 critical), and
- swap *growth* since the model was loaded.

``PressurePolicy`` is a pure object: feed it ``MemorySample``s with your own clock and it
says when to fall back. ``sample_memory()`` reads the real values with ``sysctl`` and
``memory_pressure``.
"""

from __future__ import annotations

import re
import subprocess
from collections import deque
from dataclasses import dataclass

GIB = 1024**3

LEVEL_NORMAL = 1
LEVEL_WARN = 2
LEVEL_CRITICAL = 4


@dataclass(frozen=True)
class MemorySample:
    t: float  # seconds, monotonic
    level: int  # kern.memorystatus_vm_pressure_level
    swap_used: int  # bytes
    free_pct: int | None = None  # `memory_pressure -Q`, for logs only


_SWAP_USED = re.compile(r"used\s*=\s*([\d.]+)([KMGT])", re.I)
_FREE_PCT = re.compile(r"free percentage:\s*(\d+)%")
_UNITS = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def parse_swapusage(text: str) -> int:
    """``vm.swapusage`` → used bytes. ``total = 13312.00M  used = 11638.38M  free = ...``"""
    m = _SWAP_USED.search(text)
    if not m:
        return 0
    return int(float(m.group(1)) * _UNITS[m.group(2).upper()])


def parse_free_pct(text: str) -> int | None:
    m = _FREE_PCT.search(text)
    return int(m.group(1)) if m else None


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=5, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def sample_memory(now: float) -> MemorySample:
    """Read the real pressure level, swap use and free percentage (blocking, ~5 ms)."""
    level_text = _run("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip()
    try:
        level = int(level_text)
    except ValueError:
        level = LEVEL_NORMAL
    swap = parse_swapusage(_run("/usr/sbin/sysctl", "-n", "vm.swapusage"))
    free = parse_free_pct(_run("/usr/bin/memory_pressure", "-Q"))
    return MemorySample(t=now, level=level, swap_used=swap, free_pct=free)


class PressurePolicy:
    """Decides when memory has been tight for long enough to switch to the lighter model.

    Fires (returns a reason) when any of these hold:

    - ``warn_seconds`` of continuous warning-or-worse pressure;
    - ``critical_samples`` consecutive critical samples;
    - swap grew by ``swap_growth`` since the model loaded **and** by ``swap_recent`` within
      the last ``window`` seconds (still growing, not an old step).

    Call ``reset(sample)`` each time the model (re)loads.
    """

    def __init__(
        self,
        *,
        warn_seconds: float = 120.0,
        critical_samples: int = 2,
        swap_growth: int = 2 * GIB,
        swap_recent: int = GIB // 2,
        window: float = 300.0,
    ) -> None:
        self.warn_seconds = warn_seconds
        self.critical_samples = critical_samples
        self.swap_growth = swap_growth
        self.swap_recent = swap_recent
        self.window = window
        self._baseline: MemorySample | None = None
        self._recent: deque[MemorySample] = deque()
        self._warn_since: float | None = None
        self._critical_run = 0

    def reset(self, baseline: MemorySample) -> None:
        self._baseline = baseline
        self._recent = deque([baseline])
        self._warn_since = baseline.t if baseline.level >= LEVEL_WARN else None
        self._critical_run = 1 if baseline.level >= LEVEL_CRITICAL else 0

    def observe(self, s: MemorySample) -> str | None:
        if self._baseline is None:
            self.reset(s)
            return None
        self._recent.append(s)
        while self._recent and s.t - self._recent[0].t > self.window:
            self._recent.popleft()

        if s.level >= LEVEL_WARN:
            if self._warn_since is None:
                self._warn_since = s.t
        else:
            self._warn_since = None
        self._critical_run = self._critical_run + 1 if s.level >= LEVEL_CRITICAL else 0

        if self._critical_run >= self.critical_samples:
            return "critical memory pressure"
        if self._warn_since is not None and s.t - self._warn_since >= self.warn_seconds:
            return f"memory pressure for {int(s.t - self._warn_since)} s"
        grown = s.swap_used - self._baseline.swap_used
        recent = s.swap_used - min(x.swap_used for x in self._recent)
        if grown >= self.swap_growth and recent >= self.swap_recent:
            return f"swap grew {grown / GIB:.1f} GB since loading"
        return None
