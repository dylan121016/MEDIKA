#!/bin/bash
# Unit tests for the shell's pure rules (Sources/Core), plus the nonce request against the
# stub server. Needs only the Command Line Tools and python3.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-unit.XXXXXX")"
STUB=""
trap '[ -n "$STUB" ] && kill "$STUB" 2>/dev/null; rm -rf "$WORK"' EXIT

if xcrun --find swiftc >/dev/null 2>&1; then SWIFTC=(xcrun swiftc); else SWIFTC=(swiftc); fi
cp "$HERE/PolicyTests.swift" "$WORK/main.swift"
"${SWIFTC[@]}" -swift-version 6 -Onone "$HERE"/../Sources/Core/*.swift "$WORK/main.swift" -o "$WORK/tests"

SECRET="stub-secret-$$-$RANDOM"
MEDIKA_SHELL_SECRET="$SECRET" python3 -I "$HERE/stub_server.py" >"$WORK/stub.out" 2>/dev/null &
STUB=$!
disown "$STUB"
for _ in $(seq 1 50); do grep -q MEDIKA_READY "$WORK/stub.out" 2>/dev/null && break; sleep 0.1; done
STUB_READY="$(grep MEDIKA_READY "$WORK/stub.out" | head -1)" STUB_SECRET="$SECRET" "$WORK/tests"
