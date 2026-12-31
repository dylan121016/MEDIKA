#!/bin/bash
# Build medika-docread, the page-structure reader (Apple Vision RecognizeDocumentsRequest; it
# needs macOS 26 at run time and exits 3 on older systems).
#   macos/build-docread.sh OUTFILE [--debug]
# build.sh uses this for MEDIKA.app/Contents/Helpers/medika-docread. install.sh can use it for
# ~/Library/Application Support/MEDIKA/bin/medika-docread when there is no app; skip it when
# swiftc is missing (the server then uses plain Vision).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUTFILE="${1:?usage: build-docread.sh OUTFILE [--debug]}"
MIN_MACOS="14.0"
FLAGS=(-O -whole-module-optimization)
[ "${2:-}" = "--debug" ] && FLAGS=(-Onone -g)
if xcrun --find swiftc >/dev/null 2>&1; then SWIFTC=(xcrun swiftc)
elif command -v swiftc >/dev/null 2>&1; then SWIFTC=(swiftc)
else echo "build-docread.sh: swiftc not found" >&2; exit 3; fi
mkdir -p "$(dirname "$OUTFILE")"
"${SWIFTC[@]}" "${FLAGS[@]}" -swift-version 6 -parse-as-library \
  -target "$(uname -m)-apple-macos$MIN_MACOS" -module-name MEDIKADocRead \
  "$HERE/Sources/DocRead/medika-docread.swift" -o "$OUTFILE"
echo "$OUTFILE"
