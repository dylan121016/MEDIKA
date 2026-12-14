"""A stand-in for llama-server in tests. Standard library only.

Accepts llama-server's flags (only --port, --api-key-file, -m, -c matter) and serves:

- ``GET /health``: 503 for ``FAKE_LLAMA_LOAD_SECONDS`` after start, then 200 (no auth).
- ``GET /props``: ``{"default_generation_settings": {"n_ctx": <-c>}}`` (auth).
- ``POST /v1/chat/completions`` with ``stream: true`` (auth: ``Bearer <key>``). The reply
  depends on the request:
    * ``response_format`` → content ``{"ok": true}``
    * ``tools`` and the last message is from the user → one tool call, arguments split
      across two deltas
    * last user text contains ``__slow__`` → 60 text pieces, 20 ms apart
    * ``__length__`` with thinking on → reasoning only, ``finish_reason: length``
    * otherwise → reasoning (when thinking is on), then ``Hello from <model>.``

Environment:
    FAKE_LLAMA_LOG         append JSON lines: start / request / done / disconnect / stop
    FAKE_LLAMA_LOAD_SECONDS  seconds of 503 on /health (default 0.3)
    FAKE_LLAMA_FAIL_START  exit 1 at once
    FAKE_LLAMA_CRASH_ONCE  path: if it exists when a request arrives, delete it and exit 3
"""

import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ARGS = sys.argv[1:]


def arg(name, default=None):
    if name in ARGS:
        return ARGS[ARGS.index(name) + 1]
    return default


PORT = int(arg("--port", "0"))
KEY_FILE = arg("--api-key-file")
KEY = open(KEY_FILE).read().strip() if KEY_FILE else None
MODEL = os.path.basename(arg("-m", "model.gguf"))
N_CTX = int(arg("-c", "4096"))
LOG = os.environ.get("FAKE_LLAMA_LOG")
LOAD = float(os.environ.get("FAKE_LLAMA_LOAD_SECONDS", "0.3"))
CRASH_ONCE = os.environ.get("FAKE_LLAMA_CRASH_ONCE")
STARTED = time.monotonic()
_log_lock = threading.Lock()


def log(event, **kw):
    if not LOG:
        return
    with _log_lock, open(LOG, "a") as f:
        f.write(json.dumps({"event": event, "pid": os.getpid(), "t": time.time(), **kw}) + "\n")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        if KEY and self.headers.get("Authorization") != f"Bearer {KEY}":
            self._json(401, {"error": {"message": "Invalid API Key"}})
            return False
        return True

    def do_GET(self):
        if self.path in ("/health", "/v1/health"):
            if time.monotonic() - STARTED < LOAD:
                return self._json(503, {"error": {"message": "Loading model"}})
            return self._json(200, {"status": "ok"})
        if self.path == "/props":
            if self._authed():
                self._json(200, {"default_generation_settings": {"n_ctx": N_CTX}})
            return
        self._json(404, {"error": {"message": "not found"}})

    def _chunk(self, obj):
        data = f"data: {json.dumps(obj)}\n\n".encode()
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self._json(404, {"error": {"message": "not found"}})
        if not self._authed():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        log("request", body=body)
        if CRASH_ONCE and os.path.exists(CRASH_ONCE):
            os.unlink(CRASH_ONCE)
            log("crash")
            os._exit(3)
        thinking = (body.get("chat_template_kwargs") or {}).get("enable_thinking", True)
        last = body["messages"][-1]
        text = last["content"] if isinstance(last["content"], str) else " ".join(
            p.get("text", "") for p in last["content"] if p.get("type") == "text"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def delta(d, finish=None):
            return {"choices": [{"index": 0, "delta": d, "finish_reason": finish}]}

        finish = "stop"
        try:
            if body.get("response_format"):
                self._chunk(delta({"content": '{"ok": '}))
                self._chunk(delta({"content": "true}"}))
            elif body.get("tools") and last["role"] == "user":
                name = body["tools"][0]["function"]["name"]
                self._chunk(delta({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                                   "function": {"name": name, "arguments": '{"q": '}}]}))
                self._chunk(delta({"tool_calls": [{"index": 0, "function": {"arguments": '"ldl"}'}}]}))
                finish = "tool_calls"
            elif "__slow__" in text:
                for i in range(60):
                    self._chunk(delta({"content": f"w{i} "}))
                    time.sleep(0.02)
            elif "__length__" in text and thinking:
                self._chunk(delta({"reasoning_content": "thinking a lot"}))
                finish = "length"
            else:
                if thinking:
                    self._chunk(delta({"reasoning_content": "Let me think."}))
                self._chunk(delta({"content": "Hello from "}))
                self._chunk(delta({"content": f"{MODEL}."}))
            self._chunk(delta({}, finish))
            self._chunk({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}})
            data = b"data: [DONE]\n\n"
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n0\r\n\r\n")
            self.wfile.flush()
            log("done")
        except (BrokenPipeError, ConnectionResetError):
            log("disconnect")


def main():
    if os.environ.get("FAKE_LLAMA_FAIL_START"):
        print("error: failed to load model", file=sys.stderr)
        sys.exit(1)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True

    def stop(signum, frame):
        log("stop", signal=signum)
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log("start", args=ARGS, ppid=os.getppid())
    print(f"fake llama-server listening on {PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
