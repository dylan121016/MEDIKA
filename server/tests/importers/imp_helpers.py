"""Helpers for the importer tests (imported by the tests and conftest)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from medika.contracts import Import, RecordQuery

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "fixtures"
GEN = FIX / "generated"
PUB = FIX / "public"


def load_build():
    """fixtures/build.py as a module (for the Apple Health writer and hostile-zip helpers)."""
    spec = importlib.util.spec_from_file_location("medika_fixture_build", FIX / "build.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["medika_fixture_build"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


async def run(q, path: Path, member_id: str | None = None, *, confirm: bool = True, **kw) -> list[Import]:
    """Import ``path`` for ``member_id``. Many public samples name other (synthetic) people,
    so MEDIKA asks first; ``confirm`` answers "yes, this person" the way the screen would."""
    from medika.contracts import ReviewRequest

    rows = await q.submit_path(path, member_id=member_id, **kw)
    await q.drain()
    out = [q.vault.get_import(r.id) for r in rows]
    if confirm and member_id:
        asked = [r for r in out if r.needs == "member"]
        for r in asked:
            if q.vault.get_import(r.id).needs == "member":
                await q.review(r.id, ReviewRequest(member_id=member_id))
        if asked:
            await q.drain()
            out = [q.vault.get_import(r.id) for r in rows]
    return out


def count_records(vault, member_id: str, **kw) -> int:
    return len(records(vault, member_id, **kw))


def records(vault, member_id: str, *, shown_only: bool = False, **kw):
    """Every record of the member, including ones held for review (the vault leaves those
    out of ordinary lists), unless ``shown_only``."""
    out = []
    holds = [False] if shown_only or "held" in kw or "import_id" in kw else [False, True]
    for held in holds:
        cursor = None
        while True:
            q = dict(kw)
            if "held" not in q and "import_id" not in q:
                q["held"] = held
            page = vault.list_records(RecordQuery(member_id=member_id, limit=500, cursor=cursor, **q))
            out.extend(page.items)
            cursor = page.next_cursor
            if not cursor:
                break
    return out


def vision_available() -> bool:
    from medika.importers import ocr

    return ocr.available()


needs_vision = pytest.mark.skipif(not vision_available(), reason="macOS Vision is not available")


def wait_until(pred, timeout: float = 30.0) -> None:
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")




_HEIC_OK: bool | None = None


def heic_decoder_answers() -> bool:
    """Whether the system can decode HEIC at all right now (probe once, 20 s)."""
    global _HEIC_OK
    if _HEIC_OK is None:
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            try:
                subprocess.run(["sips", "-s", "format", "jpeg", str(GEN / "images" / "phone_photo_lab_report.heic"),
                                "--out", f"{td}/probe.jpg"], check=True, capture_output=True, timeout=20)
                _HEIC_OK = True
            except (OSError, subprocess.SubprocessError):
                _HEIC_OK = False
    return _HEIC_OK


