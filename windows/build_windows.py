#!/usr/bin/env python3
"""Build the portable MEDIKA folder for Windows x64.

Run on a Windows machine (or the GitHub Actions ``windows-latest`` runner) with Python 3.12:

    python windows/build_windows.py [--out dist] [--keep-cache]

What it does:
1. downloads a relocatable CPython 3.12 runtime (python-build-standalone);
2. downloads the llama.cpp Windows CPU build pinned by ``LLAMA_BUILD`` below;
3. installs MEDIKA and its dependencies into that runtime (so the folder runs anywhere);
4. builds the bundled reference databases (health topics, medicine labels) so the first
   launch works offline;
5. writes the launcher scripts (``MEDIKA.cmd`` / ``stop-medika.cmd``) and zips it all as
   ``dist/MEDIKA-<version>-windows-x64.zip``.

No machine-specific paths end up inside the package: the vault lives in
``%LOCALAPPDATA%\\MEDIKA`` on the PC where it is unpacked.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
VERSION = "0.1.0"

# Pinned downloads (same llama.cpp build as the Mac package: every measurement in
# docs/architecture.md was made on build 12977).
LLAMA_BUILD = "b12977"
PYTHON_RELEASE = "20261215"
PYTHON_FILE = f"cpython-3.12.16+{PYTHON_RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PYTHON_URL = (
    f"https://github.com/astral-sh/python-build-standalone/releases/download/"
    f"{PYTHON_RELEASE}/{PYTHON_FILE}"
)
LLAMA_URL = (
    f"https://github.com/ggml-org/llama.cpp/releases/download/"
    f"{LLAMA_BUILD}/llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip"
)

LAUNCHER_CMD = """@echo off
rem MEDIKA for Windows: start the local server and open it in your browser.
cd /d "%~dp0"
start "" "%~dp0runtime\\python\\pythonw.exe" -m medika.winlauncher
"""

STOP_CMD = """@echo off
rem Stop the MEDIKA server running on this PC.
cd /d "%~dp0"
"%~dp0runtime\\python\\python.exe" -m medika.winlauncher --stop
"""


def say(text: str) -> None:
    print(text, flush=True)


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    say("  $ " + " ".join(cmd))
    return subprocess.run(cmd, check=True, **kwargs)


def download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        say(f"  cached {dest.name}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    say(f"  downloading {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 20)
    tmp.replace(dest)
    say(f"  got {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def extract_python(archive: Path, out: Path) -> Path:
    runtime = out / "runtime"
    if runtime.exists():
        shutil.rmtree(runtime)
    runtime.mkdir(parents=True)
    say("  unpacking Python runtime")
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(runtime, filter="data")
    py_dir = runtime / "python"
    if not (py_dir / "python.exe").exists():
        raise SystemExit("python runtime did not unpack as expected")
    return py_dir


def extract_llama(archive: Path, out: Path) -> Path:
    tmp = out / "_llama_tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(tmp)
    exe = next(tmp.rglob("llama-server.exe"), None)
    if exe is None:
        raise SystemExit("llama-server.exe was not found in the llama.cpp archive")
    src_dir = exe.parent
    dest = out / "runtime" / "llama"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for item in src_dir.iterdir():
        if item.is_file():
            shutil.copy2(item, dest / item.name)
    shutil.rmtree(tmp)
    return dest


def install_medika(py: Path) -> Path:
    say("  installing MEDIKA into the bundled Python")
    # python-build-standalone ships pip; make sure it is there for stripped builds.
    probe = subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True)
    if probe.returncode != 0:
        run([str(py), "-m", "ensurepip", "--default-pip"])
    run([
        str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
        "--no-cache-dir", "--no-compile", str(SERVER),
    ])
    out = subprocess.run(
        [str(py), "-c", "import medika, pathlib; print(pathlib.Path(medika.__file__).parent)"],
        check=True, capture_output=True, text=True,
    )
    site_package = Path(out.stdout.strip())
    if not (site_package / "webdist" / "index.html").exists():
        raise SystemExit("the installed package has no webdist; build web/ and commit it first")
    return site_package


def build_references(py: Path, site_package: Path) -> None:
    """Build the two bundled reference databases inside the package (copied into the vault
    on first launch by medika.winlauncher)."""
    windata = site_package / "windata"
    if windata.exists():
        shutil.rmtree(windata)
    windata.mkdir(parents=True)
    say("  building health topics reference")
    run([str(py), "-m", "medika.cli", "knowledge", "build", "--dest", str(windata / "knowledge")])
    say("  building medicine label reference")
    run([
        str(py), "-m", "medika.cli", "medicines", "build",
        "--dest", str(windata / "medicine-labels.sqlite"),
    ])
    for name in ("knowledge/medlineplus.db", "medicine-labels.sqlite"):
        p = windata / name
        if not p.exists() or p.stat().st_size < 100_000:
            raise SystemExit(f"reference database missing or too small: {name}")
        say(f"    {name}: {p.stat().st_size / 1e6:.1f} MB")


def write_docs(out: Path) -> None:
    for name in ("README.md", "LICENSE", "DISCLAIMER.md", "SECURITY.md"):
        src = ROOT / name
        if src.exists():
            shutil.copy2(src, out / name)
    zh = ROOT / "windows" / "使用说明.txt"
    if zh.exists():
        shutil.copy2(zh, out / "使用说明.txt")
    for name, text in (("MEDIKA.cmd", LAUNCHER_CMD), ("stop-medika.cmd", STOP_CMD)):
        (out / name).write_bytes(text.replace("\n", "\r\n").encode("ascii"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--keep-cache", action="store_true")
    args = ap.parse_args()
    if os.name != "nt":
        raise SystemExit("windows/build_windows.py must run on Windows (use GitHub Actions)")

    cache = Path(tempfile.gettempdir()) / "medika-win-build-cache"
    cache.mkdir(parents=True, exist_ok=True)
    name = f"MEDIKA-{VERSION}-windows-x64"
    out = (args.out / name).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    say("MEDIKA for Windows — building portable package")
    py_archive = download(PYTHON_URL, cache / PYTHON_FILE)
    llama_archive = download(LLAMA_URL, cache / f"llama-{LLAMA_BUILD}-win-cpu-x64.zip")
    py_dir = extract_python(py_archive, out)
    extract_llama(llama_archive, out)
    py = py_dir / "python.exe"

    site_package = install_medika(py)
    build_references(py, site_package)
    write_docs(out)

    say("  smoke check: medika version")
    run([str(py), "-m", "medika.cli", "version"])

    zip_path = args.out.resolve() / f"{name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    say("  zipping")
    shutil.make_archive(str(args.out.resolve() / name), "zip", root_dir=args.out.resolve(), base_dir=name)
    say(f"done: {out}")
    say(f"done: {zip_path} ({zip_path.stat().st_size / 1e6:.1f} MB)")
    if not args.keep_cache:
        shutil.rmtree(cache, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
