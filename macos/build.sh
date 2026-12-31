#!/bin/bash
# Build MEDIKA.app: the native Mac shell (Swift, AppKit, WKWebView).
#
#   macos/build.sh [--out DIR] [--launcher PATH] [--debug]
#
#   --out DIR         where MEDIKA.app goes (default: macos/build)
#   --launcher PATH   the installer's server launcher (also spelled --server); written into
#                     MEDIKA.app/Contents/Resources/medika.conf. Without it the app uses
#                     ~/Library/Application Support/MEDIKA/bin/medika.
#   --debug           debug build: Reload menu, unoptimised, bundle id com.medika.mac.debug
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

APP_NAME="MEDIKA"
BUNDLE_ID="com.medika.app"
MIN_MACOS="14.0"
VERSION="$(grep -E '^__version__' "$REPO/server/medika/__init__.py" 2>/dev/null | head -1 | cut -d'"' -f2)"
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

# Preflight: the three SwiftUI sheets in Sources/App use @State/@ObservedObject,
# which Apple ships as external macros (SwiftUIMacros). The macro plugin binary is
# present only in a full Xcode install, not in Command Line Tools. On a CLT-only
# Mac the compile below fails with "plugin for module 'SwiftUIMacros' not found".
# Detect that up front so the installer can fall back to the browser app cleanly
# with an actionable message instead of a wall of macro errors.
if [ -z "${MEDIKA_FORCE_NATIVE:-}" ]; then
  DEV_DIR="$(xcode-select -p 2>/dev/null || true)"
  case "$DEV_DIR" in
    */Xcode.app/*|*/Xcode.app)
      : ;; # full Xcode: macro plugin is bundled
    *)
      if ! find "${DEV_DIR:-/nonexistent}" /Applications -maxdepth 8 \
           \( -name 'SwiftUIMacros*' -o -name '*SwiftUIMacros*.bundle' \) -print -quit 2>/dev/null | grep -q .; then
        echo "build.sh: SwiftUI macro plugin (SwiftUIMacros) is not available." >&2
        echo "          The native Mac app needs a full Xcode install; Command Line" >&2
        echo "          Tools alone cannot compile the SwiftUI sheets. Install Xcode," >&2
        echo "          or set MEDIKA_FORCE_NATIVE=1 to try anyway. Falling back." >&2
        exit 4
      fi
      ;;
  esac
fi

mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/medika-build.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

APP="$WORK/$APP_NAME.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/Fonts"

# 1. Compile. One module, Swift 6 language mode.
FLAGS=(-O -whole-module-optimization)
# A debug build has its own bundle id, so it never collides with an installed MEDIKA (single
# instance, preferences, Launch Services).
if [ "$DEBUG" = 1 ]; then FLAGS=(-Onone -g -D DEBUG); BUNDLE_ID="$BUNDLE_ID.debug"; fi
"${SWIFTC[@]}" "${FLAGS[@]}" \
  -swift-version 6 \
  -target "$ARCH-apple-macos$MIN_MACOS" \
  -module-name MEDIKA \
  -framework AppKit -framework WebKit -framework LocalAuthentication -framework CoreText \
  -framework SwiftUI -framework CoreImage -framework Network -framework CryptoKit \
  "$REPO"/companion/Shared/*.swift "$HERE"/Sources/Core/*.swift "$HERE"/Sources/App/*.swift \
  -o "$APP/Contents/MacOS/$APP_NAME"

# 1b. The page-structure reader the server uses for documents (its own module and @main).
DOCREAD_FLAGS=()
[ "$DEBUG" = 1 ] && DOCREAD_FLAGS=(--debug)
# Optional: it needs the macOS 26 SDK. If it does not build here, the app is built without it
# and the server uses its plain reader.
if ! "$HERE/build-docread.sh" "$APP/Contents/Helpers/medika-docread" ${DOCREAD_FLAGS[@]+"${DOCREAD_FLAGS[@]}"} >"$WORK/docread.log" 2>&1; then
  echo "build.sh: medika-docread did not build (needs the macOS 26 SDK); continuing without it" >&2
  sed 's/^/  /' "$WORK/docread.log" | tail -5 >&2
  rm -rf "$APP/Contents/Helpers"
fi

# 2. Resources: icon, the bundled Fraunces (same file as the web interface) and its licence.
if [ ! -f "$HERE/icon/MEDIKA.icns" ]; then
  "$HERE/icon/make-icon.sh" >/dev/null
fi
cp "$HERE/icon/MEDIKA.icns" "$APP/Contents/Resources/MEDIKA.icns"
cp "$HERE"/Resources/Fonts/*.woff2 "$HERE/Resources/Fonts/OFL.txt" "$APP/Contents/Resources/Fonts/"

# 3. Where the server lives (read at launch; written before signing).
if [ -n "$LAUNCHER" ]; then
  case "$LAUNCHER" in /*) ;; *) echo "$(basename "$0"): --launcher needs an absolute path" >&2; exit 2 ;; esac
  {
    echo "# Written by macos/$(basename "$0"). Rebuild the app to change it (editing breaks the signature)."
    echo "launcher=$LAUNCHER"
  } > "$APP/Contents/Resources/medika.conf"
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
