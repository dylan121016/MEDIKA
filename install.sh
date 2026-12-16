#!/bin/bash
# haven. installer for Apple-silicon Macs.
#
#   curl -fsSL https://raw.githubusercontent.com/dylan121016/MEDIKA/main/install.sh | bash -s -- --no-models
#   bash install.sh [--lite] [--small] [--no-models] [--quality q4|q8|best]
#
# Works on a Mac with nothing preinstalled: no Homebrew, Python, Node or Xcode needed. It
# installs everything into ~/Library/Application Support/MEDIKA and the app into
# /Applications (or ~/Applications), never uses sudo, and is safe to run again to update.
#
# Options
#   --lite            never offer the optional lighter version (main model and helpers only)
#   --small           use the small version even on a big Mac
#   --no-models       use records first and choose a medical model in the app later
#   --quality LEVEL   select a 26B model (q4, q8, best). Use --small for compact E4B
#
# Environment
#   HAVEN_SRC=/path/to/clone   install from a local copy instead of GitHub (offline, dev)
#   HAVEN_HOME=DIR             where MEDIKA keeps everything (default ~/Library/Application Support/MEDIKA)
#   HAVEN_APP_DIR=DIR          where Haven.app goes (default /Applications, else ~/Applications)
#   HAVEN_QWEN_DIR=DIR         existing Qwen4 GGUF files to link instead of downloading
#   HAVEN_NO_HOMEBREW=1        ignore Homebrew's uv and llama-server (testing)
#   HAVEN_NO_SWIFT=1           build the browser edition of the app even if Swift is present
#   HAVEN_SKIP_REFERENCES=1    don't fetch the public reference texts (MedlinePlus, FDA labels)
#   HAVEN_SKIP_MEDICINES=1     don't fetch the medicine reference only
#
# Gatekeeper: files fetched with curl carry no quarantine flag, and the app is signed
# ad hoc on this Mac (codesign -s -), so macOS opens it without the "unidentified
# developer" prompt. Nothing here is notarised; read the script before you run it.

set -euo pipefail

# ------------------------------------------------------------------ settings

HAVEN_REPO_OWNER="${HAVEN_REPO_OWNER:-dylan121016}"  # GitHub account that hosts the MEDIKA repo
HAVEN_REPO_NAME="${HAVEN_REPO_NAME:-MEDIKA}"
HAVEN_BRANCH="${HAVEN_BRANCH:-main}"

# llama.cpp release used when Homebrew's llama-server is absent or older. Pinned: every
# measurement in docs/architecture.md was made on build 12977. Override both together.
LLAMA_BUILD="${HAVEN_LLAMA_BUILD:-b12977}"
LLAMA_SHA256="${HAVEN_LLAMA_SHA256:-3eca6041c3a4e1a42c56136c34b88c55f5dc52028b8947f3e688548de1d7b1c9}"
LLAMA_MIN_BUILD=12977

UV_VERSION="0.13.13"
PYTHON_VERSION="3.12"
MIN_MACOS=14
APP_NAME="MEDIKA"
# The data vault lives under the MEDIKA name. Older installs used "Haven";
# migrate_legacy_vault moves their records and Keychain key across on upgrade.
VAULT_NAME="MEDIKA"

# ------------------------------------------------------------------ output

if [ -t 2 ]; then
  BOLD=$'\033[1m'; DIM=$'\033[2m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RED=$'\033[31m'; RESET=$'\033[0m'
else
  BOLD=""; DIM=""; GREEN=""; YELLOW=""; RED=""; RESET=""
fi
say()  { printf '%s\n' "$*" >&2; }
step() { printf '\n%s%s%s\n' "$BOLD" "$*" "$RESET" >&2; }
ok()   { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*" >&2; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*" >&2; }
die()  { printf '\n%sHaven could not be installed:%s %s\n' "$RED" "$RESET" "$*" >&2; exit 1; }

usage() { sed -n '2,25p' "${BASH_SOURCE[0]:-install.sh}" 2>/dev/null | sed 's/^# \{0,1\}//' >&2 || true; }

# ------------------------------------------------------------------ arguments

LITE=0; SMALL=0; NO_MODELS=0; QUALITY=""

parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --lite) LITE=1 ;;
      --small) SMALL=1 ;;
      --no-models) NO_MODELS=1 ;;
      --quality)
        [ $# -ge 2 ] || die "--quality needs q4, q8 or best."
        QUALITY="$2"; shift ;;
      --quality=*) QUALITY="${1#--quality=}" ;;
      -h|--help) usage; exit 0 ;;
      *) die "unknown option $1 (try --help)" ;;
    esac
    shift
  done
  case "$QUALITY" in ""|q4|q8|best) ;; *) die "--quality must be q4, q8 or best." ;; esac
}

# ------------------------------------------------------------------ checks

check_platform() {
  [ "$(uname -s)" = "Darwin" ] || die "Haven runs on macOS only."
  if [ "$(uname -m)" != "arm64" ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" != "1" ]; then
    die "Haven needs a Mac with Apple silicon (M1 or later)."
  fi
  local major
  major="$(sw_vers -productVersion | cut -d. -f1)"
  [ "$major" -ge "$MIN_MACOS" ] || die "Haven needs macOS $MIN_MACOS or later (this Mac has $(sw_vers -productVersion))."
  [ "$(id -u)" != "0" ] || die "please run the installer as yourself, not with sudo."
}

# Free space, in decimal GB, on the volume holding $1 (or its nearest existing parent).
free_gb() {
  local d="$1"
  while [ ! -d "$d" ]; do d="$(dirname "$d")"; done
  df -k "$d" | awk 'NR==2 { printf "%d", $4 * 1024 / 1000000000 }'
}

check_disk() {
  local free
  free="$(free_gb "$HAVEN_HOME")"
  [ "$free" -ge 3 ] || die "Haven needs at least 3 GB of free disk space for the app (there is ${free} GB)."
  ok "Disk space: ${free} GB free"
}

# ------------------------------------------------------------------ paths

setup_paths() {
  HAVEN_HOME="${HAVEN_HOME:-$HOME/Library/Application Support/$VAULT_NAME}"
  APP_CODE="$HAVEN_HOME/app"
  VENV="$HAVEN_HOME/venv"
  RUNTIME="$HAVEN_HOME/runtime"
  TOOLS="$HAVEN_HOME/tools"
  CACHE="$HAVEN_HOME/cache"
  BIN="$HAVEN_HOME/bin"
  mkdir -p "$HAVEN_HOME"
  chmod 700 "$HAVEN_HOME"
  mkdir -p "$RUNTIME" "$TOOLS" "$CACHE" "$BIN"
  export HAVEN_HOME
}

# ------------------------------------------------------------------ legacy migration

# Older builds kept everything in ~/Library/Application Support/Haven. When we find such
# a folder on a fresh install, move the user's data across so records stay readable.
# The vault key lives in the login Keychain under an account derived from the vault path
# (sha256 of the resolved path, first 16 hex chars), so it must be re-keyed too.
migrate_legacy_vault() {
  local legacy="$HOME/Library/Application Support/Haven"
  # Only migrate into the default new home, never into a custom HAVEN_HOME.
  local default_new="$HOME/Library/Application Support/MEDIKA"
  [ "$HAVEN_HOME" = "$default_new" ] || return 0
  [ -d "$legacy" ] || return 0
  [ "$legacy" != "$HAVEN_HOME" ] || return 0

  say "Found an older installation at: $legacy"
  say "Moving your records and settings into: $HAVEN_HOME"

  # Move data (never the program files; those get reinstalled fresh below).
  local item
  for item in haven.db haven.db-wal haven.db-shm haven.db-journal vault.key \
              files previews models install.json; do
    if [ -e "$legacy/$item" ] || [ -L "$legacy/$item" ]; then
      # Do not overwrite newer data if a partial migration already happened.
      if [ ! -e "$HAVEN_HOME/$item" ]; then
        mv "$legacy/$item" "$HAVEN_HOME/$item" 2>/dev/null || \
          warn "Could not move $item; you can copy it manually from $legacy"
      fi
    fi
  done

  # Re-key the login Keychain entry from the old vault path to the new one.
  local service="Haven vault key"
  local old_abs new_abs old_acct new_acct key_hex
  old_abs="$(cd "$legacy" 2>/dev/null && pwd -P || printf '%s' "$legacy")"
  new_abs="$(cd "$HAVEN_HOME" 2>/dev/null && pwd -P || printf '%s' "$HAVEN_HOME")"
  old_acct="vault-$(printf '%s' "$old_abs" | shasum -a 256 | cut -c1-16)"
  new_acct="vault-$(printf '%s' "$new_abs" | shasum -a 256 | cut -c1-16)"
  if command -v security >/dev/null 2>&1 && [ "$old_acct" != "$new_acct" ]; then
    key_hex="$(security find-generic-password -s "$service" -a "$old_acct" -w 2>/dev/null || true)"
    if [ -n "$key_hex" ]; then
      if security add-generic-password -U -a "$new_acct" -s "$service" \
           -l "MEDIKA" -D "application password" -w "$key_hex" >/dev/null 2>&1; then
        ok "Moved your encryption key to the new folder."
      else
        warn "Could not move the encryption key automatically; see the migration notes."
      fi
    fi
  fi

  # The old folder now holds only program files; the installer replaces those.
  ok "Records moved. The old folder is left untouched as a backup."
}

# ------------------------------------------------------------------ uv (Python manager)

UV=""

ensure_uv() {
  if [ -x "$TOOLS/uv" ]; then
    UV="$TOOLS/uv"
  elif [ -z "${HAVEN_NO_HOMEBREW:-}" ] && command -v uv >/dev/null 2>&1; then
    UV="$(command -v uv)"
  else
    say "  Getting uv $UV_VERSION (Python manager)…"
    curl -fsSL --retry 3 "https://astral.sh/uv/$UV_VERSION/install.sh" \
      | env UV_UNMANAGED_INSTALL="$TOOLS" INSTALLER_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 \
      || die "could not download uv. Check the internet connection and try again."
    UV="$TOOLS/uv"
  fi
  "$UV" --version >/dev/null 2>&1 || die "uv at $UV does not run."
  ok "uv: $("$UV" --version) ($UV)"
}

# ------------------------------------------------------------------ app code

script_dir() {
  local src="${BASH_SOURCE[0]:-}"
  [ -n "$src" ] && [ -f "$src" ] || return 1
  (cd "$(dirname "$src")" && pwd)
}

fetch_code() {
  local src="" stage="$HAVEN_HOME/app.new" here item
  # Install the Mac runtime, docs, and fixtures used by "haven eval". The developer
  # checkout can also contain private local settings, mobile signing files, test
  # devices, caches and build products. Do not copy the whole checkout.
  local files=(LICENSE DISCLAIMER.md SECURITY.md README.md install.sh uninstall.sh
    server/README.md server/pyproject.toml server/uv.lock server/haven
    server/tests/brain/data server/tests/brain/eval fixtures/generated/images/phone_photo_lab_report.jpg
    macos/build.sh macos/build-docread.sh macos/info-plist.sh macos/make-fallback-app.sh
    macos/Sources macos/Resources macos/icon companion/Shared
    docs/security.md docs/safety.md docs/dependencies.md docs/importing.md docs/sources.md)
  local archive=()
  rm -rf "$stage" "$HAVEN_HOME/app.old"
  mkdir -p "$stage"
  if [ -n "${HAVEN_SRC:-}" ]; then
    src="$HAVEN_SRC"
  elif here="$(script_dir)" && [ -f "$here/server/pyproject.toml" ]; then
    src="$here"
  fi
  if [ -n "$src" ]; then
    [ -f "$src/server/pyproject.toml" ] || die "$src does not look like a copy of Haven."
    /usr/bin/tar -C "$src" \
      --exclude __pycache__ --exclude .DS_Store --exclude '.env*' --exclude '*.db*' \
      --exclude '*.gguf' --exclude '*.p12' --exclude '*.key' \
      -cf - "${files[@]}" | /usr/bin/tar -C "$stage" -xf - || die "could not copy Haven from $src."
    ok "App code copied from $src"
  else
    local url="https://codeload.github.com/$HAVEN_REPO_OWNER/$HAVEN_REPO_NAME/tar.gz/refs/heads/$HAVEN_BRANCH"
    say "  Downloading Haven…"
    for item in "${files[@]}"; do archive+=("*/$item"); done
    curl -fsSL --retry 3 "$url" | /usr/bin/tar -C "$stage" -xzf - --strip-components 1 "${archive[@]}" \
      || die "could not download Haven from $url."
    ok "App code downloaded ($HAVEN_REPO_OWNER/$HAVEN_REPO_NAME@$HAVEN_BRANCH)"
  fi
  [ -f "$stage/server/pyproject.toml" ] || die "the downloaded copy of Haven is incomplete."
  if [ -d "$APP_CODE" ]; then mv "$APP_CODE" "$HAVEN_HOME/app.old"; fi
  mv "$stage" "$APP_CODE"
  rm -rf "$HAVEN_HOME/app.old"
}

# ------------------------------------------------------------------ Python environment

uv_env() {
  env UV_PROJECT_ENVIRONMENT="$VENV" \
      UV_PYTHON_INSTALL_DIR="$RUNTIME/python" \
      UV_CACHE_DIR="$CACHE/uv" \
      UV_PYTHON_PREFERENCE=only-managed \
      UV_NO_CONFIG=1 \
      UV_NO_PROGRESS=1 \
      "$@"
}

sync_python() {
  say "  Setting up Python $PYTHON_VERSION and Haven's libraries…"
  # Core dependencies plus the specialists extra (MLX, about 370 MB). Never `fixtures`
  # (test-data generator) or the dev group.
  (cd "$APP_CODE/server" && uv_env "$UV" sync --frozen --no-dev --extra specialists \
      --python "$PYTHON_VERSION" --quiet) </dev/null \
    || die "could not set up Haven's Python environment (see the messages above)."
  "$VENV/bin/haven" version >/dev/null 2>&1 || die "Haven's server does not start from $VENV."
  ok "Python environment: $("$VENV/bin/python" --version 2>&1) in $VENV"
}

write_launcher() {
  local q
  q="$(printf '%q' "$HAVEN_HOME")"
  cat > "$BIN/haven.tmp" <<EOF
#!/bin/sh
# Haven's server launcher (written by install.sh). The app runs: haven serve
HAVEN_HOME=$q
export HAVEN_HOME
# The page-structure reader: Haven.app passes its own copy; without the app, use the one
# install.sh built here, if any (a missing helper just means plain Vision).
if [ -z "\${HAVEN_DOCREAD:-}" ] && [ -x "\$HAVEN_HOME/bin/haven-docread" ]; then
  HAVEN_DOCREAD="\$HAVEN_HOME/bin/haven-docread"
  export HAVEN_DOCREAD
fi
exec "\$HAVEN_HOME/venv/bin/haven" "\$@"
EOF
  chmod 755 "$BIN/haven.tmp"
  mv "$BIN/haven.tmp" "$BIN/haven"
  ok "Launcher: $BIN/haven"
}

# ------------------------------------------------------------------ reference texts

# Two public, family-free references Haven reads offline. Each is optional (Haven works
# without it), refreshed at most every 30 days, never retried in a loop, and run through
# the installed launcher:
#   haven knowledge build   MedlinePlus health topics → knowledge/medlineplus.db (about 5 MB)
#   haven medicines build   506 FDA drug labels from api.fda.gov
#                           → models/specialists/medicine-labels.sqlite (about 6 MB)
# HAVEN_SKIP_REFERENCES=1 skips both (HAVEN_SKIP_MEDICINES=1 only the second).
build_reference() {  # name ("health topics"), file it writes, launcher arguments...
  local what="$1" file="$2" log
  shift 2
  log="$CACHE/$(echo "$1" | tr -c 'a-z\n' '-').log"
  if [ -f "$file" ] && [ -z "$(find "$file" -mtime +30 2>/dev/null)" ]; then
    ok "Reference, $what: up to date"
    return
  fi
  say "  Getting the $what reference…"
  if "$BIN/haven" "$@" </dev/null >"$log" 2>&1; then
    ok "$(tail -1 "$log" 2>/dev/null | sed "s|$HAVEN_HOME/||" | cut -c1-110)"
  else
    warn "The $what reference was skipped ($(tail -1 "$log" 2>/dev/null | cut -c1-110))."
    warn "Haven works without it. Add it later with: \"$BIN/haven\" $*"
  fi
}

get_references() {
  if [ -n "${HAVEN_SKIP_REFERENCES:-}" ]; then
    say "  Skipped the reference texts (HAVEN_SKIP_REFERENCES)."
    return
  fi
  build_reference "health topics" \
    "$HAVEN_HOME/knowledge/medlineplus.db" knowledge build
  if [ -n "${HAVEN_SKIP_MEDICINES:-}" ]; then
    say "  Skipped the medicine reference (HAVEN_SKIP_MEDICINES)."
  else
    build_reference "medicine" \
      "${HAVEN_MODELS_DIR:-$HAVEN_HOME/models}/specialists/medicine-labels.sqlite" medicines build
  fi
}

# ------------------------------------------------------------------ llama.cpp

llama_build_number() {
  "$1" --version 2>&1 | sed -n 's/.*(build \([0-9][0-9]*\).*/\1/p' | head -1
}

LLAMA=""

ensure_llama() {
  local own="$RUNTIME/llama/llama-server" n p
  if [ -x "$own" ] && [ "$(readlink "$RUNTIME/llama" 2>/dev/null || true)" = "llama-$LLAMA_BUILD" ] \
     && [ -n "$(llama_build_number "$own")" ]; then
    LLAMA="$own"
    ok "llama.cpp: Haven's copy, build $(llama_build_number "$own")"
    return
  fi
  if [ -z "${HAVEN_NO_HOMEBREW:-}" ]; then
    for p in /opt/homebrew/bin/llama-server /usr/local/bin/llama-server; do
      [ -x "$p" ] || continue
      n="$(llama_build_number "$p")"
      if [ -n "$n" ] && [ "$n" -ge "$LLAMA_MIN_BUILD" ]; then
        LLAMA="$p"
        ok "llama.cpp: using Homebrew's copy, build $n ($p)"
        return
      fi
      warn "Homebrew's llama-server is build ${n:-unknown}; Haven needs $LLAMA_MIN_BUILD or later and will use its own."
    done
  fi
  install_llama
}

install_llama() {
  local name="llama-$LLAMA_BUILD-bin-macos-arm64.tar.gz"
  local url="https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_BUILD/$name"
  local tmp="$CACHE/$name" dir="$RUNTIME/llama-$LLAMA_BUILD" got
  say "  Downloading llama.cpp $LLAMA_BUILD (about 17 MB)…"
  curl -fsSL --retry 3 -o "$tmp" "$url" || die "could not download llama.cpp from $url."
  got="$(shasum -a 256 "$tmp" | awk '{print $1}')"
  if [ "$got" != "$LLAMA_SHA256" ]; then
    rm -f "$tmp"
    die "the llama.cpp download did not match its checksum (got $got)."
  fi
  rm -rf "$dir.new"
  mkdir -p "$dir.new"
  /usr/bin/tar -C "$dir.new" -xzf "$tmp" --strip-components 1 || die "could not unpack llama.cpp."
  rm -f "$tmp"
  xattr -dr com.apple.quarantine "$dir.new" 2>/dev/null || true
  [ -n "$(llama_build_number "$dir.new/llama-server")" ] \
    || die "the downloaded llama-server does not run on this Mac."
  rm -rf "$dir"
  mv "$dir.new" "$dir"
  ln -sfn "llama-$LLAMA_BUILD" "$RUNTIME/llama"
  # Remove older builds Haven installed before.
  for p in "$RUNTIME"/llama-b*; do
    [ -e "$p" ] || continue
    [ "$(basename "$p")" = "llama-$LLAMA_BUILD" ] || rm -rf "$p"
  done
  LLAMA="$RUNTIME/llama/llama-server"
  ok "llama.cpp: build $(llama_build_number "$LLAMA") in $RUNTIME/llama"
}

# ------------------------------------------------------------------ Haven.app

APP_PATH=""

apps_dir() {
  if [ -n "${HAVEN_APP_DIR:-}" ]; then
    mkdir -p "$HAVEN_APP_DIR"
    echo "$HAVEN_APP_DIR"
  elif [ -w /Applications ]; then
    echo /Applications
  else
    mkdir -p "$HOME/Applications"
    echo "$HOME/Applications"
  fi
}

has_swift() {
  # On a Mac without developer tools, `xcrun` and `swiftc` are stubs that open an install
  # dialog, so ask xcode-select first. HAVEN_NO_SWIFT=1 pretends there is none (testing).
  [ -z "${HAVEN_NO_SWIFT:-}" ] && xcode-select -p >/dev/null 2>&1 && xcrun --find swiftc >/dev/null 2>&1
}

build_app() {
  local out="$CACHE/app-build" builder="" dest
  local flags
  rm -rf "$out"
  mkdir -p "$out"
  flags=(--out "$out" --launcher "$BIN/haven")  # macos/build.sh and make-fallback-app.sh
  if [ -f "$APP_CODE/macos/build.sh" ] && has_swift; then
    say "  Building the Mac app…"
    if HAVEN_HOME="$HAVEN_HOME" bash "$APP_CODE/macos/build.sh" "${flags[@]}" </dev/null >"$CACHE/app-build.log" 2>&1; then
      builder="native"
    else
      warn "The native app did not build (log: $CACHE/app-build.log); trying the simple app."
    fi
  fi
  if [ -z "$builder" ] && [ -f "$APP_CODE/macos/make-fallback-app.sh" ]; then
    if HAVEN_HOME="$HAVEN_HOME" bash "$APP_CODE/macos/make-fallback-app.sh" "${flags[@]}" </dev/null >>"$CACHE/app-build.log" 2>&1; then
      builder="simple"
    fi
  fi
  if [ -z "$builder" ] || [ ! -d "$out/$APP_NAME.app" ]; then
    warn "Haven.app was not built on this Mac. Start Haven with: \"$BIN/haven\" serve"
    return
  fi
  dest="$(apps_dir)"
  rm -rf "$dest/$APP_NAME.app"
  ditto "$out/$APP_NAME.app" "$dest/$APP_NAME.app"
  xattr -cr "$dest/$APP_NAME.app" 2>/dev/null || true
  codesign --force --deep --sign - "$dest/$APP_NAME.app" >/dev/null 2>&1 \
    || warn "could not sign Haven.app; macOS may ask before opening it."
  rm -rf "$out"
  APP_PATH="$dest/$APP_NAME.app"
  APP_BUILDER="$builder"
  ok "App: $APP_PATH ($builder)"
}

# The page-structure reader for `haven serve` run without the app (and the browser
# edition): copied out of the native app's bundle when it has one (no second compile; it
# keeps its own ad-hoc signature), else built here when Swift is available. Optional:
# without it the server uses plain Vision. The app itself always passes its bundled copy.
APP_BUILDER=""
build_docread() {
  local bundled="$APP_PATH/Contents/Helpers/haven-docread"
  if [ -n "$APP_PATH" ] && [ -x "$bundled" ]; then
    if cp "$bundled" "$BIN/haven-docread.new" && mv "$BIN/haven-docread.new" "$BIN/haven-docread"; then
      ok "Document page reader: $BIN/haven-docread (from the app)"
      return 0
    fi
    rm -f "$BIN/haven-docread.new"
  fi
  [ "$APP_BUILDER" = "native" ] && return 0  # the app was built without it (older SDK)
  if [ ! -f "$APP_CODE/macos/build-docread.sh" ] || ! has_swift; then
    return 0
  fi
  if bash "$APP_CODE/macos/build-docread.sh" "$BIN/haven-docread.new" </dev/null \
       >"$CACHE/docread-build.log" 2>&1; then
    codesign --force --sign - "$BIN/haven-docread.new" >/dev/null 2>&1 || true
    mv "$BIN/haven-docread.new" "$BIN/haven-docread"
    ok "Document page reader: $BIN/haven-docread"
  else
    rm -f "$BIN/haven-docread.new"
    say "  Skipped the document page reader (plain text reading still works)."
  fi
}

# ------------------------------------------------------------------ models

MODELS_OK=1

get_models() {
  # The flags are remembered (HAVEN_HOME/install.json) so the app downloads the same set.
  local args=(install-models)
  [ "$LITE" = 1 ] && args+=(--lite)
  [ "$SMALL" = 1 ] && args+=(--small)
  [ -n "$QUALITY" ] && args+=(--quality "$QUALITY")
  [ -n "${HAVEN_QWEN_DIR:-}" ] && args+=(--qwen-dir "$HAVEN_QWEN_DIR")
  # Sizes are printed before anything downloads; optional extras are only offered (L9).
  if [ "$NO_MODELS" = 1 ]; then
    "$VENV/bin/python" -m haven.runtime "${args[@]}" --record-only </dev/null || true
    say "  Skipped (--no-models). Haven will offer the download when it first opens."
    MODELS_OK=0
    return
  fi
  if ! "$VENV/bin/python" -m haven.runtime "${args[@]}" </dev/null; then
    MODELS_OK=0
    warn "Haven is installed, but getting it ready did not finish."
    warn "Run the installer again to pick up where it left off, or open Haven to finish there."
  fi
}

# ------------------------------------------------------------------ main

main() {
  parse_args "$@"
  printf '\n%shaven.%s  Care begins at home.\n' "$BOLD" "$RESET" >&2

  step "Checking this Mac"
  check_platform
  setup_paths
  migrate_legacy_vault
  ok "macOS $(sw_vers -productVersion), $(sysctl -n hw.memsize | awk '{printf "%d", $1/1073741824}') GB memory"
  check_disk
  if pgrep -f "$VENV/bin/haven" >/dev/null 2>&1; then
    warn "Haven is running. Quit it and open it again after this finishes to use the update."
  fi

  step "Installing Haven"
  ensure_uv
  fetch_code
  sync_python
  write_launcher
  ensure_llama

  step "Getting the reference texts"
  get_references

  step "Installing the app"
  build_app
  build_docread

  step "Getting Haven ready"
  get_models

  step "Done"
  say "  Haven lives in: $HAVEN_HOME"
  [ -n "$APP_PATH" ] && say "  Open it from:   $APP_PATH"
  [ -z "$APP_PATH" ] && say "  Start it with:  \"$BIN/haven\" serve"
  say "  Update:         run this installer again"
  local un="bash $(printf '%q' "$APP_CODE/uninstall.sh")"
  [ -n "${HAVEN_APP_DIR:-}" ] && un="HAVEN_APP_DIR=$(printf '%q' "$HAVEN_APP_DIR") $un"
  say "  Uninstall:      $un"
  say "  ${DIM}Your vault is on this Mac. Haven processes questions and records locally.${RESET}"
  [ "$MODELS_OK" = 1 ] || say "  ${DIM}You can use records right away and download a medical model later in Settings.${RESET}"
}

main "$@"
