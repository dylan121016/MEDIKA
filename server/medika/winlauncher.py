"""MEDIKA for Windows: start the local server and open the default browser.

Run by ``MEDIKA.cmd`` (``runtime\\python\\pythonw.exe -m medika.winlauncher``), so it never
shows a console window. The first run copies the bundled reference data (health topics and
the medicine label reference) into the vault. Closing the browser does not stop the server;
run ``stop-medika.cmd`` to stop it.

    (no arguments)   start (or reuse) the server and open the browser
    --stop           stop the running server
    --seed-only      copy bundled reference data into the vault and print the vault path
    --no-browser     start without opening a browser (used by tests)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from medika import config


def vault_home() -> Path:
    return config.vault_dir()


def seed() -> None:
    """Copy the bundled reference databases into the vault when they are missing."""
    import medika

    windata = Path(medika.__file__).resolve().parent / "windata"
    home = vault_home()
    home.mkdir(parents=True, exist_ok=True)
    copies = [
        (windata / "knowledge" / "medlineplus.db", home / "knowledge" / "medlineplus.db"),
        (windata / "medicine-labels.sqlite",
         home / "models" / "specialists" / "medicine-labels.sqlite"),
    ]
    for src, dest in copies:
        if src.is_file() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)


def _alert(title: str, text: str) -> None:
    """A message box when there is no console (pythonw) to print to."""
    if sys.platform != "win32":
        print(f"{title}: {text}", file=sys.stderr)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, text, "MEDIKA", 0x10)
    except Exception:
        pass


def _log(home: Path, text: str) -> None:
    try:
        logs = home / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / "launcher.log", "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text.rstrip()}\n")
    except OSError:
        pass


def _console_python() -> str:
    """pythonw.exe cannot give us a readable stdout pipe, so the server runs under python.exe
    (still without a console window thanks to CREATE_NO_WINDOW)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        sibling = exe.with_name("python.exe")
        if sibling.exists():
            return str(sibling)
    return str(exe)


def _alive(pid: int) -> bool:
    try:
        from medika.cli import _alive as check

        return check(pid)
    except Exception:
        return False


def _read_state(home: Path) -> tuple[int, str] | None:
    run = home / "run"
    try:
        pid = int((run / "browser.pid").read_text(encoding="utf-8").strip())
        url = (run / "browser.url").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return (pid, url) if url else None


def _clear_state(home: Path) -> None:
    for name in ("browser.pid", "browser.url"):
        try:
            (home / "run" / name).unlink()
        except OSError:
            pass


def _drain(stream) -> None:
    try:
        for _ in stream:
            pass
    except (OSError, ValueError):
        pass


def start(open_browser: bool = True) -> int:
    try:
        seed()
    except OSError as exc:
        _alert("MEDIKA", f"无法准备 MEDIKA 的数据目录：{exc}")
        return 1
    home = vault_home()
    (home / "run").mkdir(parents=True, exist_ok=True)
    (home / "logs").mkdir(parents=True, exist_ok=True)

    state = _read_state(home)
    if state and _alive(state[0]):
        if open_browser:
            webbrowser.open(state[1])
        return 0
    _clear_state(home)

    err_path = home / "logs" / "server.err.log"
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    _log(home, "starting medika serve")
    try:
        err = open(err_path, "ab")
        try:
            proc = subprocess.Popen(
                [_console_python(), "-m", "medika.cli", "serve", "--port", "0"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=flags, cwd=str(home),
            )
        finally:
            err.close()
    except OSError as exc:
        _log(home, f"could not start the server: {exc}")
        _alert("MEDIKA", "MEDIKA 没能启动本地服务。请重新解压安装包后再试。")
        return 1

    url = None
    deadline = time.monotonic() + 120
    assert proc.stdout is not None
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            time.sleep(0.05)
            continue
        line = line.strip()
        if line.startswith(config.READY_PREFIX + " "):
            url = line.split(" ", 1)[1].strip()
            break
    if not url:
        _log(home, "the server did not become ready")
        _alert("MEDIKA", "MEDIKA 没能启动本地服务。请查看日志：\n" + str(err_path))
        try:
            proc.kill()
        except OSError:
            pass
        return 1
    threading.Thread(target=_drain, args=(proc.stdout,), daemon=True).start()

    (home / "run" / "browser.pid").write_text(str(proc.pid), encoding="utf-8")
    (home / "run" / "browser.url").write_text(url, encoding="utf-8")
    _log(home, f"ready pid={proc.pid}")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception as exc:  # pragma: no cover - depends on the desktop shell
            _log(home, f"could not open the browser: {exc}")
            _alert("MEDIKA", f"服务已经启动，但没能自动打开浏览器。请手动打开：\n{url}")
    rc = proc.wait()
    _clear_state(home)
    _log(home, f"server exited ({rc})")
    return rc


def stop() -> int:
    home = vault_home()
    state = _read_state(home)
    if not state or not _alive(state[0]):
        _clear_state(home)
        return 0
    pid = state[0]
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    else:  # pragma: no cover - convenience for development on other systems
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    _clear_state(home)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--seed-only" in args:
        seed()
        print(vault_home())
        return 0
    if "--stop" in args:
        return stop()
    return start(open_browser="--no-browser" not in args)


if __name__ == "__main__":
    sys.exit(main())
