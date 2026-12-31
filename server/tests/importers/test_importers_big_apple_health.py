"""Streaming a large Apple Health export in constant memory.

Measured as the growth of the child process's peak RSS during the import (baseline taken
after the vault and the importer modules are loaded), so other work on the Mac cannot move
it; the same bound holds for 60 MB and 520 MB, which is what shows memory is flat.

The default run streams a ~60 MB export.xml. Set ``MEDIKA_BIG_TESTS=1`` to stream a 520 MB
one (the size the importer brief asks to prove); both must stay under the same ceiling,
which is what shows memory does not grow with the file.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest
from imp_helpers import load_build

GROWTH_MB = 150  # how much the import may add to the process's peak memory, whatever else runs

CHILD = textwrap.dedent("""
    import asyncio, json, resource, sys, time
    from pathlib import Path
    from medika.contracts import MemberCreate, RecordQuery
    from medika.db.testing import temp_vault
    from medika.importers import build_import_queue

    async def main(path, base):
        v = temp_vault(Path(base))
        m = v.create_member(MemberCreate(name="Jane Doe", birth_date="1984-03-09"))
        q = build_import_queue(v, None, [])
        await q.start()
        import medika.importers.apple_health, medika.importers.fhir, medika.importers.registry  # noqa
        base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024  # bytes on macOS
        t = time.time()
        rows = await q.submit_path(Path(path), member_id=m.id)
        await q.drain(3600)
        row = v.get_import(rows[0].id)
        await q.aclose()
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024
        print(json.dumps({"status": row.status, "counts": row.counts, "message": row.message,
                          "seconds": round(time.time() - t, 1), "peak_rss_mb": round(rss, 1),
                          "baseline_mb": round(base, 1), "growth_mb": round(rss - base, 1)}))

    asyncio.run(main(sys.argv[1], sys.argv[2]))
""")


def _run(tmp_path, mb: int) -> dict:
    build = load_build()
    z = tmp_path / "export.zip"
    facts = build.write_apple_health(z, target_bytes=mb * 1024 * 1024, hr_every_min=1, rich=False, compresslevel=1)
    assert facts["xml_bytes"] >= mb * 1024 * 1024
    out = subprocess.run([sys.executable, "-P", "-c", CHILD, str(z), str(tmp_path / "v")],
                         capture_output=True, text=True, timeout=3600, env={**os.environ, "MEDIKA_HOME": str(tmp_path / "h")})
    assert out.returncode == 0, out.stderr[-3000:]
    res = json.loads(out.stdout.strip().splitlines()[-1])
    res["xml_mb"] = round(facts["xml_bytes"] / 1024 / 1024)
    res["records_in_file"] = facts["records"]
    res["days"] = facts["days"]
    print("\n" + json.dumps(res))
    assert res["status"] == "done", res
    assert res["counts"]["vitals"] >= facts["days"] * 4  # heart rate, steps, distance, energy per day
    assert res["growth_mb"] < GROWTH_MB, res
    return res


def test_stream_60mb_under_ceiling(tmp_path):
    _run(tmp_path, 60)


@pytest.mark.skipif(os.environ.get("MEDIKA_BIG_TESTS") != "1", reason="set MEDIKA_BIG_TESTS=1 for the 520 MB run")
def test_stream_520mb_under_ceiling(tmp_path):
    _run(tmp_path, 520)
