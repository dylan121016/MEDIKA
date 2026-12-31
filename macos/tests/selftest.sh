#!/bin/bash
# End-to-end test of MEDIKA.app against a stub server (no real server, no models).
#
#   macos/tests/selftest.sh [--app PATH/MEDIKA.app] [--keep]
#
# Builds a debug app into a temporary folder unless --app is given, then checks:
#   1. the bridge and navigation rules (selftest.js inside the app, debug-only hook)
#   2. printing a same-origin page (to a PDF, no dialog) and a download (no save panel)
#   3. quit (SIGTERM, handled as a normal quit) stops the server's process group
#   4. a crash (SIGKILL of the app) still stops the server, through the watchdog
#   5. a second launch leaves the first one running and exits
# Never touches /Applications or the real vault; leaves nothing running.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP=""
KEEP=0
while [ $# -gt 0 ]; do
  case "$1" in
    --app) APP="$2"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-selftest.XXXXXX")"
cleanup() {
  [ -n "${APP_PID:-}" ] && kill -KILL "$APP_PID" 2>/dev/null
  [ -f "$WORK/stub.log" ] && for p in $(grep -o '"pid": [0-9]*' "$WORK/stub.log" | cut -d' ' -f2); do kill -KILL "$p" 2>/dev/null; done
  [ "$KEEP" = 1 ] && echo "kept $WORK" || rm -rf "$WORK"
}
trap cleanup EXIT

if [ -z "$APP" ]; then
  APP="$("$HERE/../build.sh" --debug --out "$WORK/build" | tail -1)" || { echo "build failed"; exit 1; }
fi
BIN="$APP/Contents/MacOS/MEDIKA"
PY="$(command -v python3)"
FAILS=0
pass() { echo "ok    $1"; }
fail() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }

stub_pids() { grep -o '"pid": [0-9]*' "$WORK/stub.log" 2>/dev/null | cut -d' ' -f2; }
alive() { kill -0 "$1" 2>/dev/null; }
wait_for() { # seconds, command...
  local n=$(($1 * 10)); shift
  while [ $n -gt 0 ]; do "$@" 2>/dev/null && return 0; sleep 0.1; n=$((n - 1)); done
  return 1
}

launch() { # extra env assignments...
  env MEDIKA_DEBUG=1 MEDIKA_HOME="$WORK/home" \
    MEDIKA_DEV_SERVER_CMD="$PY -I $HERE/stub_server.py --log $WORK/stub.log" \
    "$@" "$BIN" >>"$WORK/app.log" 2>&1 &
  APP_PID=$!
  disown "$APP_PID" 2>/dev/null
}

# ---------------------------------------------------------------- 1 + 2: bridge, print, download
mkdir -p "$WORK/downloads"
launch MEDIKA_SELFTEST_JS="$HERE/selftest.js" MEDIKA_SELFTEST_OUT="$WORK/out.json" \
  MEDIKA_PRINT_TO_PDF="$WORK/print.pdf" MEDIKA_SELFTEST_DOWNLOADS="$WORK/downloads"
printf '%%PDF-1.4\n%% MEDIKA self-test sample\n' >"$WORK/sample-lab.pdf"
if wait_for 40 grep -q '"path": "/download"' "$WORK/stub.log"; then
  sleep 2  # past the blob download
  open -a "$APP" "$WORK/sample-lab.pdf"
fi
if wait_for 40 test -s "$WORK/out.json"; then pass "self-test ran in the app"; else fail "self-test produced no report"; fi
"$PY" -I - "$WORK/out.json" <<'EOF' || FAILS=$((FAILS + 1))
import json, sys
r = json.load(open(sys.argv[1]))
p = r.get("page", {})
checks = {
    "bridge present": p.get("hasBridge") is True,
    "window.medikaShell injected": p.get("medikaShell", {}).get("platform") == "macos" and p.get("medikaShell", {}).get("version"),
    "<html data-shell=macos>": p.get("dataShell") == "macos",
    "openExternal refuses unlisted https": p.get("extNotListed") is False,
    "openExternal refuses http": p.get("extHttp") is False,
    "openExternal refuses added query": p.get("extWithQuery") is False,
    "openExternal refuses look-alike host": p.get("extLookalike") is False,
    "openExternal refuses javascript:": p.get("extJavascript") is False,
    "openExternal allows a listed licence page": p.get("extListed") is True,
    "openExternal allows DailyMed label (any path, query)": p.get("extDailyMed") is True,
    "openExternal allows MedlinePlus page": p.get("extMedline") is True,
    "openExternal refuses MedlinePlus over http": p.get("extMedlineHttp") is False,
    "openExternal refuses MedlinePlus subdomain": p.get("extMedlineSub") is False,
    "  ...recorded, not opened (self-test)": r.get("openedExternally") == [
        "https://www.apache.org/licenses/LICENSE-2.0",
        "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=abc-123",
        "https://medlineplus.gov/ency/article/003491.htm"],
    "unknown request rejected": str(p.get("unknownType", "")).startswith("rejected"),
    "request without type rejected": str(p.get("noType", "")).startswith("rejected"),
    "revealInFinder refuses relative path": p.get("revealRelative") is False,
    "revealInFinder refuses missing file": p.get("revealMissing") is False,
    "print refuses another origin": p.get("printCrossOrigin") is False,
    "print refuses another port": p.get("printOtherPort") is False,
    "resetPasscode refuses odd member id": str(p.get("resetBadId", "")).startswith("rejected"),
    "openFiles refuses odd member id": str(p.get("openFilesBadMember", "")).startswith("rejected"),
    "report folder available": p.get("medikaShell", {}).get("reportFolder") is True,
    "report folder refuses odd member id": bool(p.get("folderBadMember", {}).get("error")),
    "one-time iPhone transfer available": p.get("medikaShell", {}).get("receiveHealth") is True,
    "receiveHealth refuses odd member id": bool(p.get("receiveBadMember", {}).get("error")),
    "one-time visit transfer available": p.get("medikaShell", {}).get("sendVisit") is True,
    "visit refuses invalid selections": all(isinstance(p.get(key), dict) and p[key].get("error")
        for key in ("visitBadMember", "visitBadRecord", "visitNoRecord", "visitDuplicate",
                    "visitLongQuestion", "visitBadQuestion", "visitTooMany")),
    "no opened files at start": p.get("takeOpenedInitially") == {"paths": []},
    "navigation to https blocked": p.get("navHttpsBlocked") is True,
    "navigation to another port blocked": p.get("navOtherPortBlocked") is True,
    "navigation to data: blocked": p.get("navDataBlocked") is True,
    "window.open returns null": p.get("windowOpenIsNull") is True,
    "target=_blank link stays in app": p.get("stillHereAfterBlankLink") is True,
    "file: navigation blocked": p.get("navFileBlocked") is True,
    "file opened with MEDIKA: no add-record command (that opens the add menu)": p.get("commandsSeen") == [],
    "  ...page not taking files-waiting: shell opens #/add": p.get("hashAfterOpen") == "#/add",
    "  ...medika:files-waiting fired": p.get("filesWaitingEvents", 0) >= 1,
    "  ...takeOpenedFiles returns its path": [x.rsplit("/", 1)[-1] for x in p.get("takeOpenedAfterOpen", {}).get("paths", [])] == ["sample-lab.pdf"],
    "  ...queue empties once taken": p.get("takeOpenedEmptyAgain") == {"paths": []},
    "blob download leaves page in place": p.get("stillHereAfterBlobDownload") is True,
    "bridge refuses iframes": str(p.get("iframeBridge", "")).startswith("rejected"),
    "print same-origin page (relative URL)": p.get("printSameOrigin") is True,
    "print same-origin page (absolute URL)": p.get("printSameOriginAbsolute") is True,
    "download leaves page in place": p.get("stillHereAfterDownload") is True,
    "refused list has no token": not any("token=" in x and "[hidden]" not in x for x in r.get("refused", [])),
}
bad = 0
for name, ok in checks.items():
    print(("ok    " if ok else "FAIL  ") + name)
    bad += 0 if ok else 1
if "error" in r:
    print("FAIL  page script error: " + r["error"]); bad += 1
sys.exit(1 if bad else 0)
EOF
if [ -s "$WORK/print.pdf" ] && head -c 5 "$WORK/print.pdf" | grep -q "%PDF"; then
  if strings "$WORK/print.pdf" | grep -qi "font"; then pass "printed PDF has text ($(wc -c <"$WORK/print.pdf" | tr -d ' ') bytes)"; else fail "printed PDF looks blank"; fi
else fail "no printed PDF"; fi
if [ -f "$WORK/downloads/medika-export-test.zip" ]; then pass "attachment download saved with its suggested name"; else fail "attachment download not saved"; fi
if [ "$(cat "$WORK/downloads/MEDIKA backup test.zip" 2>/dev/null)" = "synthetic backup" ]; then pass "blob download (backup) saved"; else fail "blob download not saved"; fi

if grep -q '"shell_header_ok"' "$WORK/stub.log"; then :; fi

# ---------------------------------------------------------------- medika-docread helper
DOCREAD="$APP/Contents/Helpers/medika-docread"
FIXIMG="$HERE/../../fixtures/generated/images/phone_photo_lab_report.jpg"
if [ -x "$DOCREAD" ]; then
  pass "medika-docread bundled in Contents/Helpers"
  codesign --verify --strict "$DOCREAD" 2>/dev/null && pass "  ...signed (ad hoc, with the app)" || fail "  ...not signed"
  grep -q "\"docread\": \"$DOCREAD\"" "$WORK/stub.log" && pass "  ...server got MEDIKA_DOCREAD=<bundle path>" || fail "  ...MEDIKA_DOCREAD not passed to the server"
  if [ -f "$FIXIMG" ]; then
    # Offline: the same read with every network operation denied by the sandbox.
    if command -v sandbox-exec >/dev/null 2>&1; then
      RUNNER=(sandbox-exec -p '(version 1)(allow default)(deny network*)')
    else RUNNER=(); fi
    "${RUNNER[@]+"${RUNNER[@]}"}" "$DOCREAD" "$FIXIMG" >"$WORK/docread.json" 2>"$WORK/docread.err"; rc=$?
    if [ $rc = 0 ] && "$PY" -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d["ok"] and (d["paragraphs"] or d["tables"]) else 1)' "$WORK/docread.json"; then
      pass "  ...reads a page$([ ${#RUNNER[@]} -gt 0 ] && echo " with network denied by sandbox-exec"): $(head -c 50 "$WORK/docread.json")…"
    elif [ $rc = 3 ]; then pass "  ...exit 3 on this macOS (needs 26): the server falls back"
    else fail "  ...page read failed (exit $rc): $(head -c 200 "$WORK/docread.err")"; fi
    printf '%s\n%s\n' "$FIXIMG" "/no/such/page.png" | "$DOCREAD" --serve >"$WORK/serve.jsonl" 2>/dev/null
    [ "$(wc -l <"$WORK/serve.jsonl" | tr -d ' ')" = 2 ] && grep -q '"ok":false' "$WORK/serve.jsonl" \
      && pass "  ...--serve: one JSON line per path, a bad path reported, process keeps going" || fail "  ...--serve output wrong"
  fi
  "$DOCREAD" /no/such/page.png >/dev/null 2>&1; [ $? = 2 ] && pass "  ...missing file exits 2" || fail "  ...missing file exit code"
  if nm -u "$DOCREAD" 2>/dev/null | grep -qiE "_connect$|_socket$|URLSession|NSURLConnection|CFNetwork|_getaddrinfo"; then
    fail "  ...links network symbols"; else pass "  ...links no network symbols"; fi
else
  pass "medika-docread not bundled (no macOS 26 SDK here): the server uses its plain reader"
fi

STUB1="$(stub_pids | tail -1)"
alive "$STUB1" && pass "server running while app runs (pid $STUB1)" || fail "server not running"

# ---------------------------------------------------------------- 3: quit stops the server group
kill -TERM "$APP_PID"
if wait_for 10 sh -c "! kill -0 $APP_PID 2>/dev/null"; then pass "app quit on SIGTERM"; else fail "app did not quit"; fi
if wait_for 5 sh -c "! kill -0 $STUB1 2>/dev/null"; then pass "quit stopped the server"; else fail "server outlived quit"; fi
if pgrep -f "medika-watchdog $HERE" >/dev/null || pgrep -f "stub_server.py --log $WORK" >/dev/null; then
  fail "leftover processes after quit"; else pass "nothing left after quit"; fi

# ---------------------------------------------------------------- 4: crash still stops the server
: >"$WORK/stub.log"
launch
wait_for 20 grep -q '"path": "/"' "$WORK/stub.log" && pass "relaunched and page loaded" || fail "relaunch did not load"
STUB2="$(stub_pids | tail -1)"
kill -KILL "$APP_PID"
if wait_for 5 sh -c "! kill -0 $STUB2 2>/dev/null"; then pass "app crash (SIGKILL) stopped the server"; else fail "server outlived a crash"; fi
sleep 0.5
if pgrep -f "stub_server.py --log $WORK" >/dev/null; then fail "leftover processes after crash"; else pass "nothing left after crash"; fi

# ---------------------------------------------------------------- 5: single instance
: >"$WORK/stub.log"
launch
wait_for 20 grep -q '"path": "/"' "$WORK/stub.log" || fail "launch for single-instance test"
FIRST=$APP_PID
"$BIN" >>"$WORK/app.log" 2>&1 &
SECOND=$!
if wait_for 5 sh -c "! kill -0 $SECOND 2>/dev/null"; then pass "second launch exits"; else fail "second instance kept running"; kill -KILL $SECOND; fi
alive "$FIRST" && pass "first instance still running" || fail "first instance died"
[ "$(stub_pids | wc -l | tr -d ' ')" = 1 ] && pass "only one server started" || fail "second launch started another server"
kill -TERM "$FIRST"; wait_for 10 sh -c "! kill -0 $FIRST 2>/dev/null"
APP_PID=""

echo
if [ "$FAILS" = 0 ]; then echo "all shell checks passed"; else echo "$FAILS check(s) failed (log: $WORK/app.log)"; KEEP=1; fi
exit $((FAILS > 0))
