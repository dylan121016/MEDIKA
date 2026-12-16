#!/bin/bash
# Build a minimal Haven.app for Macs without Swift: its executable is a shell script that
# starts Haven's local server and opens it in the default browser. Same icon and name.
#
#   macos/make-fallback-app.sh [--out DIR] [--launcher PATH]
#
# Same flags as build.sh. Prints the path of the app on the last line.
# Limits compared with the native app: no Touch ID passcode reset, no native menus or print
# dialog (the browser's are used), and the server keeps running after the browser tab is
# closed; opening Haven again reuses it.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
OUT="$HERE/build"
LAUNCHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --launcher|--server) LAUNCHER="$2"; shift 2 ;;
    --app-src|--uv) shift 2 ;;  # older installer flags: no longer used, accepted so it still builds
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "make-fallback-app.sh: unknown option $1" >&2; exit 2 ;;
  esac
done

APP_NAME="MEDIKA"
BUNDLE_ID="com.medika.app"
# The data vault keeps its original directory name for backwards compatibility.
VAULT_NAME="Haven"
VERSION="$(grep -E '^__version__' "$REPO/server/haven/__init__.py" 2>/dev/null | head -1 | cut -d'"' -f2)"
VERSION="${VERSION:-0.1.0}"

mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/haven-fallback.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
APP="$WORK/$APP_NAME.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cp "$HERE/icon/Haven.icns" "$APP/Contents/Resources/Haven.icns"
if [ -n "$LAUNCHER" ]; then
  case "$LAUNCHER" in /*) ;; *) echo "$(basename "$0"): --launcher needs an absolute path" >&2; exit 2 ;; esac
  {
    echo "# Written by macos/$(basename "$0"). Rebuild the app to change it (editing breaks the signature)."
    echo "launcher=$LAUNCHER"
  } > "$APP/Contents/Resources/haven.conf"
fi
"$HERE/info-plist.sh" "$APP_NAME" "$BUNDLE_ID" "$VERSION" "11.0" fallback > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist" >/dev/null
printf 'APPL????' > "$APP/Contents/PkgInfo"

cat > "$APP/Contents/MacOS/$APP_NAME" <<'LAUNCHER'
#!/bin/bash
# MEDIKA, browser edition: start the local server and open it in the default browser.
set -u
CONTENTS="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$CONTENTS/Resources/haven.conf"
conf_get() {
  [ -f "$CONF" ] || return 0
  grep -E "^[[:space:]]*$1[[:space:]]*=" "$CONF" | head -1 | cut -d= -f2- | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
}
alert() { /usr/bin/osascript -e "display alert \"$1\" message \"$2\" as critical" >/dev/null 2>&1; }

VAULT="${HAVEN_HOME:-$HOME/Library/Application Support/Haven}"
RUN="$VAULT/run"
LOGS="$VAULT/logs"
umask 077
mkdir -p "$RUN" "$LOGS"
URLFILE="$RUN/browser.url"   # the address with the access key: private to this user
PIDFILE="$RUN/browser.pid"
OUTFILE="$RUN/browser-server.out"
LOG="$LOGS/browser-server.log"

# Already running: open it again.
if [ -s "$URLFILE" ] && [ -s "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  open "$(cat "$URLFILE")"
  exit 0
fi
rm -f "$URLFILE" "$PIDFILE"

PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
export PATH PYTHONUNBUFFERED=1 NO_COLOR=1 UV_NO_PROGRESS=1

if [ -n "${HAVEN_DEV_SERVER_CMD:-}" ]; then
  CMD=(/bin/sh -c "$HAVEN_DEV_SERVER_CMD")
else
  LAUNCHER="$(conf_get launcher)"
  [ -n "$LAUNCHER" ] || LAUNCHER="$(conf_get server)"
  [ -n "$LAUNCHER" ] || LAUNCHER="$HOME/Library/Application Support/Haven/bin/haven"
  if [ ! -x "$LAUNCHER" ]; then
    alert "MEDIKA can’t find its files" "Installing MEDIKA again will put them back. Your records are safe."
    exit 1
  fi
  CMD=("$LAUNCHER" serve)
fi
DIR="$HOME"

: > "$OUTFILE"
(cd "$DIR" && exec nohup "${CMD[@]}" </dev/null >"$OUTFILE" 2>>"$LOG") &
PID=$!
echo "$PID" > "$PIDFILE"

URL=""
i=0
while [ $i -lt 1800 ]; do   # up to 180 seconds (the first start can be slow)
  URL="$(grep -m1 '^HAVEN_READY ' "$OUTFILE" 2>/dev/null | cut -d' ' -f2)"
  [ -n "$URL" ] && break
  kill -0 "$PID" 2>/dev/null || break
  sleep 0.1
  i=$((i + 1))
done

if [ -z "$URL" ]; then
  kill "$PID" 2>/dev/null
  rm -f "$PIDFILE"
  alert "MEDIKA couldn’t start" "Something stopped MEDIKA from opening. Your records are safe. Details are in $LOG"
  exit 1
fi
printf '%s\n' "$URL" > "$URLFILE"
open "$URL"
LAUNCHER
chmod 755 "$APP/Contents/MacOS/$APP_NAME"

codesign --force --deep --sign - "$APP" 2>/dev/null || true
rm -rf "$OUT/$APP_NAME.app"
mv "$APP" "$OUT/$APP_NAME.app"
echo "$OUT/$APP_NAME.app"
