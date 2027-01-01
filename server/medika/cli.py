"""Command line: ``medika serve`` and ``medika version``.

``medika serve [--port N] [--token T] [--vault PATH] [--parent-pid PID]``,
``medika knowledge build [--dest DIR]`` (brain), ``medika eval [...]`` (brain),
``medika demo-seed [--vault PATH]`` (vault), ``medika medicines build [--dest FILE]``
(specialists). The last three load their owner's module lazily
and say so kindly when it is not built yet. The shell-only
secret (``X-MEDIKA-Shell``) comes from ``$MEDIKA_SHELL_SECRET`` so it never appears in argv.

``medika serve`` prints exactly one machine-readable line to stdout once it is listening::

    MEDIKA_READY http://127.0.0.1:PORT/?token=TOKEN

The native shell (and ``make dev``) reads that line. Everything else goes to stderr.
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import sys
from pathlib import Path

from medika import config


def _bind(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((config.HOST, port))  # loopback only, always (design §5)
    sock.listen(128)
    sock.set_inheritable(True)
    return sock


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) on Windows calls TerminateProcess: never use it to probe.
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: exists, owned by someone else
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # exists, owned by someone else
        return True
    return True


def _watch_parent(pid: int, server, interval: float = 0.5) -> None:
    """Ask the server to exit as soon as process ``pid`` is gone (the native shell quit or
    crashed). Runs in a daemon thread."""
    import threading
    import time

    def run() -> None:
        while not server.should_exit:
            if not _alive(pid):
                print(f"parent process {pid} is gone; stopping", file=sys.stderr, flush=True)
                server.should_exit = True
                return
            time.sleep(interval)

    threading.Thread(target=run, name="medika-parent-watch", daemon=True).start()


def serve(
    port: int,
    token: str | None,
    vault: str | None,
    log_level: str,
    parent_pid: int | None = None,
) -> int:
    from medika.app import create_app

    if vault:
        os.environ[config.ENV_HOME] = str(Path(vault).expanduser().resolve())
    token = token or secrets.token_urlsafe(32)
    from medika.db import WrongKey
    from medika.db.keys import KeyStoreError
    from medika.db.vault import EncryptionUnavailable, VaultKeyMissing

    # Stable startup failures for the native recovery screen. Keychain
    # command output, secrets and paths do not belong in the launch log.
    try:
        app = create_app(token=token)
    except KeyStoreError:
        print("MEDIKA could not access the encryption key. Check Keychain access and try again.",
              file=sys.stderr)
        return 81
    except EncryptionUnavailable:
        print("Encryption is unavailable. Reinstall MEDIKA to restore the encryption libraries.",
              file=sys.stderr)
        return 82
    except (VaultKeyMissing, WrongKey):
        print("MEDIKA could not unlock this vault. Keep it intact and check the original key and backups.",
              file=sys.stderr)
        return 83
    return _run_server(app, port, log_level, parent_pid)


def demo(*, installed: bool = False, parent_pid: int | None = None) -> int:
    import signal

    from medika.sample import sample_app

    # Uvicorn replays TERM to the previous handler after its graceful
    # shutdown. Its default OS disposition would skip TemporaryDirectory's
    # cleanup. The native watchdog can send the same signal twice.
    def finish(signum, frame):
        signal.signal(signum, signal.SIG_IGN)
        raise SystemExit(0)

    print("MEDIKA sample family. Use fictional data only. Stop with Control-C to remove the temporary vault.",
          file=sys.stderr, flush=True)
    previous = signal.signal(signal.SIGTERM, finish)
    try:
        with sample_app(installed=installed) as app:
            return _run_server(app, 0, "warning", parent_pid)
    finally:
        signal.signal(signal.SIGTERM, previous)


def _run_server(app, port: int, log_level: str, parent_pid: int | None) -> int:
    import uvicorn

    token = app.state.services.token
    sock = _bind(port)
    actual_port = sock.getsockname()[1]
    url = f"http://{config.HOST}:{actual_port}/?{config.TOKEN_QUERY}={token}"
    from medika.events import network

    network.listen(f"{config.HOST}:{actual_port}")

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):  # type: ignore[override]
            await super().startup(sockets=sockets)
            if self.started:
                print(f"{config.READY_PREFIX} {url}", flush=True)

    server = Server(
        uvicorn.Config(
            app, log_level=log_level, access_log=False, server_header=False,
            timeout_graceful_shutdown=5,
        )
    )
    if parent_pid is not None:
        if not _alive(parent_pid):
            print(f"parent process {parent_pid} is not running", file=sys.stderr, flush=True)
            return 1
        _watch_parent(parent_pid, server)
    server.run(sockets=[sock])
    return 0


def _load(module: str, name: str, what: str):
    """Import ``module.name`` lazily. If it is not built yet, say so kindly and return None.
    A module that exists but fails to import raises (that is a real bug)."""
    import importlib

    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name is not None and (module == exc.name or module.startswith(exc.name + ".")):
            print(f"This copy of {config.APP_NAME} does not include {what} yet.", file=sys.stderr)
            return None
        raise
    fn = getattr(mod, name, None)
    if fn is None:
        print(f"This copy of {config.APP_NAME} does not include {what} yet.", file=sys.stderr)
    return fn


def _exit_code(result: object) -> int:
    return result if isinstance(result, int) else 0


def _delegate(module: str, name: str, argv: list[str], what: str) -> int:
    fn = _load(module, name, what)
    return 1 if fn is None else _exit_code(fn(argv))


def demo_seed(vault_dir: str | None) -> int:
    """Fill a vault with the synthetic demo family (medika.db.demo, vault builder)."""
    if vault_dir:
        os.environ[config.ENV_HOME] = str(Path(vault_dir).expanduser().resolve())
    seed = _load("medika.db.demo", "seed", "the demo family")
    open_vault = _load("medika.db.vault", "open_vault", "the vault") if seed else None
    if seed is None or open_vault is None:
        return 1
    return _exit_code(seed(open_vault(config.ensure_vault_dir())))


# Subcommands that hand their arguments to another owner's module unchanged.
_PASSTHROUGH: dict[tuple[str, ...], tuple[str, str, str]] = {
    ("knowledge", "build"): ("medika.knowledge.references", "cli_build", "the reference-text builder"),
    ("eval",): ("medika.brain.eval_cli", "main", "the evaluations"),
    ("medicines", "build"): (
        "medika.specialists.medicine_labels", "cli_build", "the medicine reference builder",
    ),
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for prefix, (module, name, what) in _PASSTHROUGH.items():
        if tuple(argv[: len(prefix)]) == prefix:
            return _delegate(module, name, argv[len(prefix):], what)

    parser = argparse.ArgumentParser(prog="medika", description=config.TAGLINE)
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="run the local server on 127.0.0.1")
    p_serve.add_argument("--port", type=int, default=0, help="port (default: a random free one)")
    p_serve.add_argument("--token", default=None, help="access token (default: random)")
    p_serve.add_argument("--vault", default=None, help=f"vault directory (or ${config.ENV_HOME})")
    p_serve.add_argument("--log-level", default="warning")
    p_serve.add_argument(
        "--parent-pid", type=int, default=None,
        help="exit when this process disappears (the native shell passes its own pid)",
    )

    sub.add_parser("version", help="print the version")

    p_knowledge = sub.add_parser("knowledge", help="bundled reference texts")
    k_sub = p_knowledge.add_subparsers(dest="knowledge_command", required=True)
    k_sub.add_parser("build", help="build the bundled reference texts [--dest DIR]")
    sub.add_parser("eval", help="run the answer-quality evaluations (options: medika eval --help)")
    p_medicines = sub.add_parser("medicines", help="the bundled medicine reference")
    m_sub = p_medicines.add_subparsers(dest="medicines_command", required=True)
    m_sub.add_parser("build", help="download FDA labels into the medicine reference [--dest FILE]")
    p_sample = sub.add_parser("demo", help="explore fictional records in a separate, temporary vault")
    p_sample.add_argument("--installed", action="store_true", help="use installed MedGemma models for sample questions")
    p_sample.add_argument("--parent-pid", type=int, default=None, help=argparse.SUPPRESS)
    p_demo = sub.add_parser("demo-seed", help="fill a vault with the synthetic demo family")
    p_demo.add_argument("--vault", default=None, help=f"vault directory (or ${config.ENV_HOME})")

    args = parser.parse_args(argv)
    if args.command == "version":
        print(f"{config.APP_NAME} {config.VERSION}")
        return 0
    if args.command == "serve":
        return serve(args.port, args.token, args.vault, args.log_level, args.parent_pid)
    if args.command == "demo":
        return demo(installed=args.installed, parent_pid=args.parent_pid)
    if args.command == "demo-seed":
        return demo_seed(args.vault)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
