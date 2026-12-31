#!/bin/bash
# Pictures of every main screen in the real app (WKWebView), light and dark, for checking the
# web interface. Uses the repo's server and built interface on a throwaway demo vault.
#   macos/tests/tour.sh OUT_DIR [--app PATH/MEDIKA.app]
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="$1"; shift
APP=""
[ "${1:-}" = "--app" ] && APP="$2"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-tour.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
# An empty models folder: nothing can load or download during the tour.
export MEDIKA_MODELS_DIR="$WORK/models"
mkdir -p "$MEDIKA_MODELS_DIR"
[ -n "$APP" ] || APP="$("$HERE/../build.sh" --debug --out "$WORK/build" | tail -1)"
BIN="$APP/Contents/MacOS/MEDIKA"

run() { # vault, appearance args...
  local vault="$1"; shift
  env MEDIKA_DEBUG=1 MEDIKA_SNAPSHOT_DIR="$OUT" MEDIKA_SELFTEST_JS="$HERE/tour.js" \
    MEDIKA_SELFTEST_OUT="$WORK/report.json" MEDIKA_KEYSTORE=file \
    MEDIKA_DEV_SERVER_CMD="cd '$REPO/server' && exec uv run --all-extras medika serve --vault '$vault'" \
    "$BIN" "$@" >>"$WORK/app.log" 2>&1 &
  local pid=$!
  disown "$pid"
  for _ in $(seq 1 600); do [ -s "$WORK/report.json" ] && break; sleep 0.2; done
  cat "$WORK/report.json"; echo
  rm -f "$WORK/report.json"
  kill -TERM "$pid"; for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
}

(cd "$REPO/server" && MEDIKA_KEYSTORE=file uv run --all-extras medika demo-seed --vault "$WORK/demo" >/dev/null) || { echo "demo-seed failed"; exit 1; }
# Past the first-run agreement and Welcome on the demo vault (through the API, as the page would).
(cd "$REPO/server" && MEDIKA_KEYSTORE=file exec uv run --all-extras medika serve --vault "$WORK/demo" >"$WORK/serve.out" 2>/dev/null) &
SERVE=$!
for _ in $(seq 1 100); do grep -q MEDIKA_READY "$WORK/serve.out" 2>/dev/null && break; sleep 0.2; done
READY="$(grep MEDIKA_READY "$WORK/serve.out" | cut -d' ' -f2)"
BASE="${READY%%\?*}"; TOKEN="${READY##*token=}"
for step in "consent:{\"accepted\": true}" "onboarding:{\"done\": true}"; do
  curl -s -o /dev/null -X POST -H "X-MEDIKA-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "${step#*:}" "${BASE}api/${step%%:*}"
done
kill -TERM "$SERVE"; pkill -TERM -f "medika serve --vault $WORK/demo"; sleep 1

run "$WORK/demo" -NSRequiresAquaSystemAppearance YES
run "$WORK/demo" -NSRequiresAquaSystemAppearance NO -AppleInterfaceStyle Dark
run "$WORK/fresh" -NSRequiresAquaSystemAppearance YES
run "$WORK/fresh" -NSRequiresAquaSystemAppearance NO -AppleInterfaceStyle Dark
ls "$OUT"
