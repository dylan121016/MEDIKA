#!/bin/bash
# Rebuild macos/icon/MEDIKA.icns (containing the MEDIKA "M." artwork) and icon-1024.png
# from make-icon.swift (Command Line Tools only). The filename stays "MEDIKA.icns" because
# Info.plist's CFBundleIconFile references it; only the artwork is rebranded.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-icon.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
if xcrun --find swiftc >/dev/null 2>&1; then SWIFTC=(xcrun swiftc); else SWIFTC=(swiftc); fi
"${SWIFTC[@]}" -O "$HERE/make-icon.swift" -o "$WORK/make-icon" -framework AppKit -framework CoreText
"$WORK/make-icon" "$HERE/../Resources/Fonts/Inter.woff2" "$WORK/png" >/dev/null
SET="$WORK/MEDIKA.iconset"
mkdir -p "$SET"
for s in 16 32 128 256 512; do
  cp "$WORK/png/icon_$s.png" "$SET/icon_${s}x${s}.png"
  d=$((s * 2))
  cp "$WORK/png/icon_$d.png" "$SET/icon_${s}x${s}@2x.png"
done
iconutil -c icns "$SET" -o "$HERE/MEDIKA.icns"
cp "$WORK/png/icon_1024.png" "$HERE/icon-1024.png"
echo "$HERE/MEDIKA.icns"
