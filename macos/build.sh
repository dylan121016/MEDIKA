#!/bin/bash
# Build Haven.app: the native Mac shell (Swift, AppKit, WKWebView).
#
#   macos/build.sh [--out DIR] [--launcher PATH] [--debug]
#
#   --out DIR         where Haven.app goes (default: macos/build)
#   --launcher PATH   the installer's server launcher (also spelled --server); written into
#                     Haven.app/Contents/Resources/haven.conf. Without it the app uses
#                     ~/Library/Application Support/Haven/bin/haven.
#   --debug           debug build: Reload menu, unoptimised, bundle id org.haven.mac.debug
#
# Needs only the Command Line Tools (swiftc, codesign, iconutil). No Xcode project.
# Prints the path of the built app on the last line.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
OUT="$HERE/build"
LAUNCHER=""
DEBUG=0

while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --launcher|--server) LAUNCHER="$2"; shift 2 ;;
    --app-src|--uv) shift 2 ;;  # older installer flags: no longer used, accepted so it still builds
    --debug) DEBUG=1; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "build.sh: unknown option $1" >&2; exit 2 ;;
  esac
done

APP_NAME="Haven"
BUNDLE_ID="org.haven.mac"
MIN_MACOS="14.0"
VERSION="$(grep -E '^__version__' "$REPO/server/haven/__init__.py" 2>/dev/null | head -1 | cut -d'"' -f2)"
VERSION="${VERSION:-0.1.0}"
ARCH="$(uname -m)"

# xcrun sets up the SDK; calling the toolchain's swiftc directly would not find it.
if xcrun --find swiftc >/dev/null 2>&1; then SWIFTC=(xcrun swiftc)
elif command -v swiftc >/dev/null 2>&1; then SWIFTC=(swiftc)
else
  echo "build.sh: swiftc not found. Install the Command Line Tools (xcode-select --install)," >&2
  echo "          or use macos/make-fallback-app.sh for a browser-based app." >&2
  exit 3
fi

mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/haven-build.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

APP="$WORK/$APP_NAME.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/Fonts"

# 1. Compile. One module, Swift 6 language mode.
FLAGS=(-O -whole-module-optimization)
# A debug build has its own bundle id, so it never collides with an installed Haven (single
# instance, preferences, Launch Services).
if [ "$DEBUG" = 1 ]; then FLAGS=(-Onone -g -D DEBUG); BUNDLE_ID="$BUNDLE_ID.debug"; fi
"${SWIFTC[@]}" "${FLAGS[@]}" \
  -swift-version 6 \
  -target "$ARCH-apple-macos$MIN_MACOS" \
  -module-name Haven \
  -framework AppKit -framework WebKit -framework LocalAuthentication -framework CoreText \
  -framework SwiftUI -framework CoreImage -framework Network -framework CryptoKit \
  "$REPO"/companion/Shared/*.swift "$HERE"/Sources/Core/*.swift "$HERE"/Sources/App/*.swift \
  -o "$APP/Contents/MacOS/$APP_NAME"

# 1b. The page-structure reader the server uses for documents (its own module and @main).
DOCREAD_FLAGS=()
[ "$DEBUG" = 1 ] && DOCREAD_FLAGS=(--debug)
# Optional: it needs the macOS 26 SDK. If it does not build here, the app is built without it
# and the server uses its plain reader.
if ! "$HERE/build-docread.sh" "$APP/Contents/Helpers/haven-docread" ${DOCREAD_FLAGS[@]+"${DOCREAD_FLAGS[@]}"} >"$WORK/docread.log" 2>&1; then
  echo "build.sh: haven-docread did not build (needs the macOS 26 SDK); continuing without it" >&2
  sed 's/^/  /' "$WORK/docread.log" | tail -5 >&2
  rm -rf "$APP/Contents/Helpers"
fi

# 2. Resources: icon, the bundled Fraunces (same file as the web interface) and its licence.
if [ ! -f "$HERE/icon/Haven.icns" ]; then
  "$HERE/icon/make-icon.sh" >/dev/null
fi
cp "$HERE/icon/Haven.icns" "$APP/Contents/Resources/Haven.icns"
cp "$HERE"/Resources/Fonts/*.woff2 "$HERE/Resources/Fonts/OFL.txt" "$APP/Contents/Resources/Fonts/"

# 3. Where the server lives (read at launch; written before signing).
if [ -n "$LAUNCHER" ]; then
  case "$LAUNCHER" in /*) ;; *) echo "$(basename "$0"): --launcher needs an absolute path" >&2; exit 2 ;; esac
  {
    echo "# Written by macos/$(basename "$0"). Rebuild the app to change it (editing breaks the signature)."
    echo "launcher=$LAUNCHER"
  } > "$APP/Contents/Resources/haven.conf"
fi

# 4. Info.plist
"$HERE/info-plist.sh" "$APP_NAME" "$BUNDLE_ID" "$VERSION" "$MIN_MACOS" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist" >/dev/null
printf 'APPL????' > "$APP/Contents/PkgInfo"

# 5. Ad-hoc signature (no developer account needed; Gatekeeper treats it as locally built).
codesign --force --deep --sign - "$APP" 2>/dev/null
codesign --verify --strict "$APP"

rm -rf "$OUT/$APP_NAME.app"
mv "$APP" "$OUT/$APP_NAME.app"
echo "$OUT/$APP_NAME.app"
