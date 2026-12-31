"""A stand-in for `medika serve`, for testing the Mac shell without the real server.

Behaves like the real one where the shell cares: binds 127.0.0.1 on a random port, prints
`MEDIKA_READY http://127.0.0.1:PORT/?token=T` once listening, swaps `?token=` for a cookie,
and refuses requests without it. Adds a test page, a printable page, a download, and the
passcode reset-nonce endpoint (which checks the X-MEDIKA-Shell launch secret).

    python3 stub_server.py [--delay SECONDS] [--fail] [--log FILE]

Standard library only.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sys
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

TOKEN = secrets.token_urlsafe(24)
SHELL_SECRET = os.environ.get("MEDIKA_SHELL_SECRET", "")
LOG: str | None = None

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>MEDIKA</title>
<style>
  :root { color-scheme: light dark; }
  body { margin: 0; font: 15px -apple-system, sans-serif; background: #F8F6F0; color: #292D2A; display: flex; height: 100vh; }
  nav { width: 220px; background: #EAE3D5; padding: 52px 16px 16px; box-sizing: border-box; }
  nav p { margin: 0 0 10px; }
  main { flex: 1; padding: 52px 40px; }
  h1 { font-family: Georgia, serif; color: #30483D; font-size: 40px; margin: 0 0 8px; }
  #drop { margin-top: 24px; border: 2px dashed #B9B2A2; border-radius: 18px; padding: 40px; text-align: center; color: #646A64; }
  @media (prefers-color-scheme: dark) { body { background: #1A1C1A; color: #EFEBE2; } nav { background: #2A2C27; } h1 { color: #A9C7B6; } }
</style></head>
<body>
<nav><p>Today</p><p>Ask MEDIKA</p><p>Family</p><p>Records</p></nav>
<main><h1>medika.</h1><p>Stub page served by macos/tests/stub_server.py</p>
<div id="drop">Drop files here</div>
<p><a id="dl" href="/download">Download a test export</a></p>
</main>
</body></html>
"""

PRINT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Visit brief</title></head>
<body style="font: 14px Georgia, serif; padding: 24px"><h1>Visit brief</h1>
<p>This page was printed by the MEDIKA shell test.</p></body></html>"""


def log(event: str, **fields) -> None:
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(json.dumps({"event": event, **fields}) + "\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "stub"

    def log_message(self, fmt, *args):  # keep stderr quiet
        pass

    def _authed(self) -> bool:
        if hmac.compare_digest(self.headers.get("X-MEDIKA-Token", ""), TOKEN):
            return True
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except Exception:
            return False
        return "medika_token" in jar and hmac.compare_digest(jar["medika_token"].value, TOKEN)

    def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        if "token" in query and query["token"][0] == TOKEN:
            self.send_response(303)
            self.send_header("Location", parts.path)
            self.send_header("Set-Cookie", f"medika_token={TOKEN}; HttpOnly; SameSite=Strict; Path=/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._authed():
            log("unauthorized", path=parts.path)
            self._send(401, b"<p>Please open MEDIKA from its app.</p>", "text/html")
            return
        log("get", path=parts.path)
        if parts.path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif parts.path == "/print.html":
            self._send(200, PRINT_PAGE.encode(), "text/html; charset=utf-8")
        elif parts.path == "/frame.html":
            self._send(200, b"<!doctype html><p>frame</p>", "text/html")
        elif parts.path == "/download":
            self._send(200, b"PK\x05\x06" + b"\x00" * 18, "application/zip",
                       {"Content-Disposition": 'attachment; filename="medika-export-test.zip"'})
        else:
            self._send(404, b"not found", "text/plain")

    do_HEAD = do_GET

    def do_DELETE(self):  # noqa: N802
        parts = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        segs = parts.path.strip("/").split("/")
        if not self._authed():
            self._send(401, b'{"error":{"code":"unauthorized"}}', "application/json")
            return
        if len(segs) == 4 and segs[:2] == ["api", "members"] and segs[3] == "lock":
            ok = body.get("reset_nonce") == "nonce-" + segs[2]
            log("remove-lock", member=segs[2], nonce_ok=ok)
            self._send(200 if ok else 403, b"{}", "application/json")
            return
        self._send(404, b"{}", "application/json")

    def do_POST(self):  # noqa: N802
        parts = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        if not self._authed():
            self._send(401, b'{"error":{"code":"unauthorized"}}', "application/json")
            return
        segs = parts.path.strip("/").split("/")
        body = {}
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                body = {}
        if parts.path == "/api/imports/path":
            log("import-path", path=body.get("path"), member_id=body.get("member_id"))
            self._send(202, b"[]", "application/json")
            return
        if len(segs) == 5 and segs[:2] == ["api", "members"] and segs[3:] == ["lock", "reset-nonce"]:
            given = self.headers.get("X-MEDIKA-Shell", "")
            ok = bool(SHELL_SECRET) and hmac.compare_digest(given, SHELL_SECRET)
            log("reset-nonce", member=segs[2], shell_header_ok=ok)
            if ok:
                self._send(200, json.dumps({"nonce": "nonce-" + segs[2]}).encode(), "application/json")
            else:
                self._send(403, b'{"error":{"code":"forbidden"}}', "application/json")
            return
        self._send(404, b'{"error":{"code":"not_found"}}', "application/json")


def main() -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=0.0)
    ap.add_argument("--fail", action="store_true")
    ap.add_argument("--log", default=os.environ.get("STUB_LOG"))
    args = ap.parse_args()
    LOG = args.log
    log("start", pid=os.getpid(), has_shell_secret=bool(SHELL_SECRET),
        docread=os.environ.get("MEDIKA_DOCREAD"))
    if args.fail:
        print("stub: failing on purpose (token=should-not-appear-anywhere)", file=sys.stderr, flush=True)
        return 3
    time.sleep(args.delay)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    print(f"MEDIKA_READY http://127.0.0.1:{port}/?token={TOKEN}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
