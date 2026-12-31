"""Tests for the Mac shell's scripts (owner: shell). The Swift app itself is tested by
macos/tests/run-tests.sh (unit, run here when swiftc exists) and macos/tests/selftest.sh
(the real app in a window; opt-in here with MEDIKA_SHELL_GUI_TESTS=1)."""

from __future__ import annotations

import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

MACOS = Path(__file__).resolve().parents[3] / "macos"
STUB = MACOS / "tests" / "stub_server.py"
SCRIPTS = ["build.sh", "build-docread.sh", "make-fallback-app.sh", "info-plist.sh", "icon/make-icon.sh",
           "tests/run-tests.sh", "tests/selftest.sh"]

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")


def has_swiftc() -> bool:
    return subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode == 0


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_is_valid_bash_and_executable(script: str) -> None:
    path = MACOS / script
    assert path.stat().st_mode & stat.S_IXUSR, f"{script} is not executable"
    subprocess.run(["bash", "-n", str(path)], check=True)


@pytest.mark.parametrize("mode", ["native", "fallback"])
def test_info_plist_is_valid(tmp_path: Path, mode: str) -> None:
    out = subprocess.run([str(MACOS / "info-plist.sh"), "MEDIKA", "com.medika.mac", "0.1.0", "14.0", mode],
                         check=True, capture_output=True, text=True).stdout
    plist = tmp_path / "Info.plist"
    plist.write_text(out)
    subprocess.run(["plutil", "-lint", str(plist)], check=True, capture_output=True)
    if mode == "native":
        # Never the default app for PDFs or pictures; localhost-only ATS exception.
        assert out.count("<string>Alternate</string>") == out.count("CFBundleTypeRole")
        assert "NSAllowsLocalNetworking" in out and "NSAllowsArbitraryLoads" not in out
        for uti in ("com.adobe.pdf", "public.image", "public.zip-archive", "public.xml", "public.json", "org.nema.dicom"):
            assert uti in out


def test_build_flags_parse(tmp_path: Path) -> None:
    # --server is the runtime's spelling of --launcher; a relative launcher is refused early.
    for script in ("build.sh", "make-fallback-app.sh"):
        text = (MACOS / script).read_text()
        assert "--launcher|--server)" in text and "launcher=$LAUNCHER" in text
    r = subprocess.run([str(MACOS / "make-fallback-app.sh"), "--out", str(tmp_path), "--launcher", "rel/medika"],
                       capture_output=True, text=True)
    assert r.returncode == 2


def test_icon_and_font_are_committed() -> None:
    assert (MACOS / "icon" / "MEDIKA.icns").stat().st_size > 10_000
    assert (MACOS / "Resources" / "Fonts" / "Fraunces.woff2").is_file()
    # The icon's "M." is drawn in Inter (Notion's sans-serif face).
    assert (MACOS / "Resources" / "Fonts" / "Inter.woff2").is_file()
    assert "SIL Open Font License" in (MACOS / "Resources" / "Fonts" / "OFL.txt").read_text()


@pytest.mark.skipif(not has_swiftc(), reason="needs the Command Line Tools")
def test_swift_unit_tests() -> None:
    r = subprocess.run([str(MACOS / "tests" / "run-tests.sh")], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAIL" not in r.stdout


def test_fallback_app_runs_launcher_and_reuses_server(tmp_path: Path) -> None:
    # A stand-in for the installer's launcher (bin/medika): `launcher serve` starts the stub.
    launcher_script = tmp_path / "medika-launcher"
    launcher_script.write_text(f'#!/bin/sh\n[ "$1" = serve ] || exit 2\nexec {shutil.which("python3")} -I {STUB}\n')
    launcher_script.chmod(0o755)
    out = subprocess.run([str(MACOS / "make-fallback-app.sh"), "--out", str(tmp_path / "out"),
                          "--launcher", str(launcher_script), "--app-src", "/ignored", "--uv", "/ignored"],
                         check=True, capture_output=True, text=True).stdout.strip().splitlines()[-1]
    app = Path(out)
    launcher = app / "Contents" / "MacOS" / "MEDIKA"
    assert launcher.is_file() and os.access(launcher, os.X_OK)
    assert (app / "Contents" / "Resources" / "MEDIKA.icns").is_file()

    # A stand-in `open` records the URL instead of starting a browser.
    fake = tmp_path / "bin"
    fake.mkdir()
    opened = tmp_path / "opened.txt"
    (fake / "open").write_text(f'#!/bin/sh\necho "$1" >> "{opened}"\n')
    (fake / "open").chmod(0o755)
    home = tmp_path / "vault"
    assert (app / "Contents" / "Resources" / "medika.conf").read_text().splitlines()[-1] == f"launcher={launcher_script}"
    env = {k: v for k, v in os.environ.items() if k != "MEDIKA_DEV_SERVER_CMD"}
    env.update({"PATH": f"{fake}:{os.environ['PATH']}", "MEDIKA_HOME": str(home)})
    pidfile = home / "run" / "browser.pid"
    try:
        subprocess.run([str(launcher)], env=env, check=True, timeout=60)
        first = opened.read_text().splitlines()
        assert len(first) == 1 and first[0].startswith("http://127.0.0.1:") and "token=" in first[0]
        urlfile = home / "run" / "browser.url"
        assert stat.S_IMODE(urlfile.stat().st_mode) == 0o600  # holds the access key
        pid = int(pidfile.read_text())
        os.kill(pid, 0)  # still running after the launcher returned

        subprocess.run([str(launcher)], env=env, check=True, timeout=30)
        second = opened.read_text().splitlines()
        assert second == [first[0], first[0]]  # reused, not a second server
        assert int(pidfile.read_text()) == pid
    finally:
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass


@pytest.mark.skipif(os.environ.get("MEDIKA_SHELL_GUI_TESTS") != "1" or not has_swiftc(),
                    reason="opens windows; set MEDIKA_SHELL_GUI_TESTS=1")
def test_app_end_to_end() -> None:
    r = subprocess.run([str(MACOS / "tests" / "selftest.sh")], capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stdout[-4000:]
    time.sleep(0.5)
