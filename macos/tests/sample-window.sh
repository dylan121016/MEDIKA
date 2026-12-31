#!/bin/bash
# Fresh native build and disposable homes only. Requires make setup and a built UI.
set -euo pipefail
tests="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$tests/../.." && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/medika-tour.XXXXXX")"
cleanup() {
  if [[ -n "${app_pid:-}" ]] && kill -0 "$app_pid" 2>/dev/null; then
    kill -TERM "$app_pid" || true
    wait "$app_pid" || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
mkdir -p "$work/tmp"
cat > "$work/launch" <<'EOF'
#!/bin/bash
set -eu
cd "$MEDIKA_TEST_ROOT/server"
case "$1" in
  serve|demo) echo "$$" >> "$MEDIKA_TEST_DIR/$1.pids" ;;
  *) exit 2 ;;
esac
export MEDIKA_KEYSTORE=file MEDIKA_HOME="$MEDIKA_TEST_DIR/test-vault" TMPDIR="$MEDIKA_TEST_DIR/tmp"
export MEDIKA_MODELS_DIR="$MEDIKA_HOME/models" MEDIKA_QWEN_DIR="$MEDIKA_HOME/qwen"
unset MEDIKA_ENCRYPT
exec .venv/bin/medika "$@"
EOF
chmod +x "$work/launch"
app="$("$root/macos/build.sh" --debug --out "$work/build" --launcher "$work/launch" | tail -1)"
unset MEDIKA_DEV_SERVER_CMD
export MEDIKA_DEBUG=1 MEDIKA_TEST_DIR="$work" MEDIKA_TEST_ROOT="$root"
export MEDIKA_SELFTEST_JS="$tests/sample-window.js" MEDIKA_SELFTEST_OUT="$work/personal"
"$app/Contents/MacOS/MEDIKA" >"$work/log" 2>&1 &
app_pid=$!
"$root/server/.venv/bin/python" -I - "$work" <<'EOF'
import json
import os
import sys
import time
from pathlib import Path

work = Path(sys.argv[1])

def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False

def wait(check, reason):
    for _ in range(500):
        if check():
            return
        time.sleep(0.1)
    raise SystemExit(reason)

def page(name):
    file = work / name
    wait(file.exists, "No browser test result for " + name)
    data = json.loads(file.read_text())
    assert "error" not in data, data.get("error")
    return data["page"]

main = page("personal")
assert main["window"] == "main" and main["firstRun"]
tour = page("personal.sample")
assert tour["window"] == "tour" and tour["count"] == 5 and tour["port"] != main["port"]
# int() also rejects more than one PID, e.g. a second server on a double click.
sample = int((work / "demo.pids").read_text())
personal = int((work / "serve.pids").read_text())
wait(lambda: not alive(sample), "Sample server outlived the tour")
assert alive(personal)
assert not list((work / "tmp").glob("medika-sample-*"))
print("Two independent native windows. Closing the tour removed its vault and left the main server running.")
EOF
