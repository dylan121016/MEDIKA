#!/bin/bash
# Runs exclusively against synthetic readings. No access to a personal vault.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d "${TMPDIR:-/tmp}/medika-companion.XXXXXX")
trap 'rm -rf "$work"' EXIT
xcrun swiftc -swift-version 6 -D LINK_TESTS -target "$(uname -m)-apple-macos14.0" -parse-as-library \
  Shared/*.swift MEDIKA/{LabObservation,ReadingWindow,Review,VisitStorage}.swift ../macos/Sources/Core/*.swift ../macos/Sources/App/{Theme,ReceiveHealth,SendVisit}.swift \
  Tests/*.swift -o "$work/protocol"

"$work/protocol"
if [ "${1:-}" = "--vault" ]; then
  cd ../server
  PYTHONPATH=. uv run --all-extras python ../companion/Tests/vault.py "$work/protocol"
fi
