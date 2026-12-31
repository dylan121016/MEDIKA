#!/bin/bash
# The interface's shell-bridge flows, in the real app against the repo's server, on throwaway
# vaults with an empty models folder (nothing can load or download).
#
#   macos/tests/flows.sh OUT_DIR [--app PATH/MEDIKA.app]
#
# Phases (scripts in tests/flows/): main (consented demo vault: add menu, open panel,
# attach, paste, drops, folder drops, waiting files, keys, print, Show in Finder,
# openExternal, 800 px, live appearance, then quit during an import), relaunch (imports after
# that quit), firstrun (a file opened before the agreement waits for it), restore ("Restore
# from a backup" at first run). Pictures and JSON reports go to OUT_DIR.
# Never touches /Applications or the real vault; uses a debug build (its own bundle id).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
SRV="$REPO/server"
FIX="$REPO/fixtures/generated"
OUT="$1"; shift
APP=""
[ "${1:-}" = "--app" ] && APP="$2"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-flows.XXXXXX")"
# Files the importers must accept live under the home folder (they refuse system temp folders).
DATA="$HERE/../build/flows-data"
rm -rf "$DATA"; mkdir -p "$DATA"
APP_PID=""
cleanup() {
  [ -n "$APP_PID" ] && kill -TERM "$APP_PID" 2>/dev/null
  pkill -TERM -f "medika serve --vault $WORK" 2>/dev/null
  rm -rf "$WORK" "$DATA"
}
trap cleanup EXIT
export MEDIKA_MODELS_DIR="$WORK/models" MEDIKA_KEYSTORE=file
mkdir -p "$MEDIKA_MODELS_DIR"
[ -n "$APP" ] || APP="$("$HERE/../build.sh" --debug --out "$WORK/build" | tail -1)"
BIN="$APP/Contents/MacOS/MEDIKA"
PASS="correct horse battery staple"

serve_tmp() { # vault: start a server, set READY/BASE/TOKEN
  (cd "$SRV" && exec uv run --all-extras medika serve --vault "$1" >"$WORK/serve.out" 2>/dev/null) &
  for _ in $(seq 1 150); do grep -q MEDIKA_READY "$WORK/serve.out" 2>/dev/null && break; sleep 0.2; done
  READY="$(grep MEDIKA_READY "$WORK/serve.out" | cut -d' ' -f2)"
  BASE="${READY%%\?*}"
  TOKEN="${READY##*token=}"
}
post() { curl -s -X POST -H "X-MEDIKA-Token: $TOKEN" -H "Content-Type: application/json" -d "$2" "${BASE}$1"; }

# Demo vault, past the first run, plus a backup of it for the restore phase.
(cd "$SRV" && uv run --all-extras medika demo-seed --vault "$WORK/demo" >/dev/null) || { echo "demo-seed failed"; exit 1; }
serve_tmp "$WORK/demo"
post api/consent '{"accepted": true}' >/dev/null
post api/onboarding '{"done": true}' >/dev/null
curl -s -o "$WORK/backup.medikabackup" -X POST -H "X-MEDIKA-Token: $TOKEN" -H "Content-Type: application/json" \
  -d "{\"passphrase\": \"$PASS\"}" "${BASE}api/vault/export"
pkill -TERM -f "medika serve --vault $WORK/demo"; sleep 1
echo "backup: $(wc -c <"$WORK/backup.medikabackup" | tr -d ' ') bytes"

# A slow import for the quit test: 120 distinct copies of the scanned lab report (OCR each).
mkdir -p "$DATA/slow-import"
for i in $(seq 1 120); do
  { cat "$FIX/pdf/scanned_lab_report.pdf"; printf '\n%% copy %s\n' "$i"; } >"$DATA/slow-import/scan-$i.pdf"
done
cp "$FIX/pdf/labcorp_like_lab_report.pdf" "$DATA/sample-lab.pdf"
cp "$FIX/pdf/labcorp_like_lab_report.pdf" "$WORK/in-temp-folder.pdf"  # refused by the importers

script() { # phase -> path of the script with fixtures and helpers
  {
    printf 'window.__fixtures = %s;\n' "{\"folder\": \"$FIX/dicom/ct_head_series\", \"folderName\": \"ct_head_series\", \"bigImport\": \"$DATA/slow-import\", \"passphrase\": \"$PASS\"}"
    cat "$HERE/flows/helpers.js" "$HERE/flows/$1.js"
  } >"$WORK/$1.js"
  echo "$WORK/$1.js"
}

run() { # phase vault pick
  rm -f "$WORK/$1.json"
  env MEDIKA_DEBUG=1 MEDIKA_SNAPSHOT_DIR="$OUT" MEDIKA_SELFTEST_JS="$(script "$1")" MEDIKA_SELFTEST_OUT="$WORK/$1.json" \
    MEDIKA_PRINT_TO_PDF="$OUT/visit-brief.pdf" MEDIKA_SELFTEST_DOWNLOADS="$WORK" MEDIKA_SELFTEST_PICK="$3" \
    MEDIKA_DEV_SERVER_CMD="cd '$SRV' && exec uv run --all-extras medika serve --vault '$2'" \
    "$BIN" >>"$WORK/app.log" 2>&1 &
  APP_PID=$!
  disown "$APP_PID"
}
wait_report() { # phase
  for _ in $(seq 1 900); do [ -s "$WORK/$1.json" ] && break; sleep 0.2; done
  cp "$WORK/$1.json" "$OUT/$1.json" 2>/dev/null
  echo "== $1"; cat "$WORK/$1.json" 2>/dev/null || echo "(no report)"; echo
}
group_of() { ps -A -o pid=,ppid= | awk -v a="$1" '$2==a{print $1}' | head -1; }
quit_app() {
  kill -TERM "$APP_PID" 2>/dev/null
  for _ in $(seq 1 60); do kill -0 "$APP_PID" 2>/dev/null || break; sleep 0.2; done
  APP_PID=""
}

ONLY="${MEDIKA_FLOWS_ONLY:-}"  # e.g. restore: run just that phase
# main, then quit while the slow import runs, then relaunch
if [ -z "$ONLY" ] || [ "$ONLY" = main ]; then
run main "$WORK/demo" "$WORK/in-temp-folder.pdf:$FIX/images/chest_xray.png"
for _ in $(seq 1 1500); do [ -f "$OUT/openwith-ready.png" ] && break; sleep 0.2; done
open -a "$APP" "$DATA/sample-lab.pdf"   # Open With while the app is running (a Dock drop sends the same event)
wait_report main
GROUP="$(group_of "$APP_PID")"
echo "quit during import: group $GROUP before: $(ps -A -o pgid= | awk -v g="$GROUP" '$1==g' | wc -l | tr -d ' ') processes"
quit_app
sleep 1
echo "quit during import: group after: $(ps -A -o pgid= | awk -v g="$GROUP" '$1==g' | wc -l | tr -d ' ') processes"
run relaunch "$WORK/demo" ""
wait_report relaunch
quit_app
[ -s "$OUT/visit-brief.pdf" ] && echo "visit brief PDF: $(wc -c <"$OUT/visit-brief.pdf" | tr -d ' ') bytes" || echo "visit brief PDF: missing"
fi

# first run: a file opened before the agreement
if [ -z "$ONLY" ] || [ "$ONLY" = firstrun ]; then
run firstrun "$WORK/fresh" ""
for _ in $(seq 1 300); do [ -f "$OUT/firstrun-ready.png" ] && break; sleep 0.2; done
open -a "$APP" "$DATA/sample-lab.pdf"
wait_report firstrun
quit_app
fi

# first run: Restore from a backup
if [ -z "$ONLY" ] || [ "$ONLY" = restore ]; then
run restore "$WORK/fresh2" "$WORK/backup.medikabackup"
wait_report restore
echo "restore notes:"; cat "$WORK/restore.json.notes" 2>/dev/null
cp "$WORK/restore.json.notes" "$OUT/restore.notes" 2>/dev/null
snap_after="$(ls "$OUT" | grep -c restore-result)"
quit_app
serve_tmp "$WORK/fresh2"
echo "after restore, the vault says: status $(curl -s -H "X-MEDIKA-Token: $TOKEN" "${BASE}api/status")"
echo "after restore, members: $(curl -s -H "X-MEDIKA-Token: $TOKEN" "${BASE}api/members" | head -c 300)"
pkill -TERM -f "medika serve --vault $WORK/fresh2"; sleep 1
fi
grep -h "MEDIKA refused" "$WORK/app.log" | sed 's/.*MEDIKA refused: //' | sort | uniq -c
