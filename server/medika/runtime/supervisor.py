"""Parent-death watchdog for one llama-server. Run as a plain script, never imported:

    python -I supervisor.py -- /path/to/llama-server ARGS...

MEDIKA starts this with a pipe on stdin and keeps the write end open. macOS has no
"kill me when my parent dies" flag, and a process group does not die with a SIGKILLed
parent, so this tiny process watches the pipe instead: when MEDIKA exits for any reason
(including SIGKILL or a crash) the kernel closes the pipe, ``read`` returns EOF, and the
supervisor stops llama-server (SIGTERM, then SIGKILL after a grace period) and exits.

SIGTERM/SIGINT/SIGHUP to the supervisor are forwarded the same way. The supervisor exits
with llama-server's exit status (128 + signal number when it was killed by a signal).
Standard library only, so it starts in a few milliseconds.
"""

import os
import signal
import subprocess
import sys
import threading

GRACE_SECONDS = 10.0


def main() -> int:
    if "--" not in sys.argv:
        print("usage: supervisor.py -- COMMAND [ARGS...]", file=sys.stderr)
        return 2
    cmd = sys.argv[sys.argv.index("--") + 1 :]
    # Windows: no console window for llama-server, and it must inherit our stdout/stderr
    # (the log file) so nothing pops up on screen.
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **flags)  # inherits stdout/stderr
    stopping = threading.Event()

    def stop() -> None:
        if stopping.is_set():
            return
        stopping.set()
        if child.poll() is not None:
            return
        try:
            child.terminate()
            child.wait(GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            child.kill()
        except OSError:
            pass

    def on_signal(signum, frame):  # noqa: ARG001
        threading.Thread(target=stop, daemon=True).start()

    sigs = [signal.SIGTERM, signal.SIGINT]
    if hasattr(signal, "SIGHUP"):  # not on Windows
        sigs.append(signal.SIGHUP)
    for sig in sigs:
        try:
            signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass

    def watch_parent() -> None:
        try:
            while os.read(0, 4096):
                pass
        except OSError:
            pass
        stop()  # EOF: MEDIKA is gone

    threading.Thread(target=watch_parent, daemon=True).start()
    rc = child.wait()
    return 128 - rc if rc < 0 else rc


if __name__ == "__main__":
    sys.exit(main())
