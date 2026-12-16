#!/bin/bash
# Remove MEDIKA from this Mac.
#
#   bash uninstall.sh              asks before removing your family's records and the downloads
#   bash uninstall.sh --keep-data  removes the app only; keeps records and downloads
#   bash uninstall.sh --yes        removes everything, records included, without asking
#
# Always removed: MEDIKA.app, and MEDIKA's own code, Python, llama.cpp copy and caches under
# HAVEN_HOME (the install this script belongs to, else ~/Library/Application Support/MEDIKA;
# MEDIKA.app in $HAVEN_APP_DIR if set, else /Applications and ~/Applications). Asked about separately: the
# family's health records (the vault, with its Keychain key) and the downloaded models.
# Linked copies of models from elsewhere (HAVEN_QWEN_DIR) are unlinked, never deleted.

set -euo pipefail

APP_NAME="MEDIKA"
DEFAULT_HOME="$HOME/Library/Application Support/$APP_NAME"
# Fixed keychain service (kept from the old name so existing vault keys stay reachable).
KEYCHAIN_SERVICE="Haven vault key"

# Which MEDIKA: $HAVEN_HOME if set; else the install this script belongs to (installed as
# <HAVEN_HOME>/app/uninstall.sh); else the default place.
here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd -P || true)"
if [ -z "${HAVEN_HOME:-}" ] && [ "$(basename "${here:-x}")" = "app" ] && [ -x "$(dirname "$here")/bin/haven" ]; then
  HAVEN_HOME="$(dirname "$here")"
fi
HAVEN_HOME="${HAVEN_HOME:-$DEFAULT_HOME}"
# KEYCHAIN_SERVICE is set above (fixed to the legacy string; see server/haven/config.py).

MODE=ask
case "${1:-}" in
  "") ;;
  --keep-data) MODE=keep ;;
  --yes) MODE=all ;;
  -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "uninstall.sh: unknown option $1 (try --help)" >&2; exit 2 ;;
esac

say() { printf '%s\n' "$*" >&2; }

# Answer from the terminal even when this script arrives on a pipe. No terminal: "no".
ask() {
  local answer=""
  if { exec 3</dev/tty; } 2>/dev/null; then
    printf '%s [y/N] ' "$1" >/dev/tty
    read -r answer <&3 || answer=""
    exec 3<&-
  fi
  case "$answer" in y|Y|yes|YES|Yes) return 0 ;; *) return 1 ;; esac
}

size_of() { du -sh "$@" 2>/dev/null | tail -1 | awk '{print $1}'; }

say ""
say "Removing MEDIKA from this Mac."

say "  MEDIKA's folder: $HAVEN_HOME"

# 1. Stop MEDIKA if it is running (only processes started from this MEDIKA's own folder).
if pgrep -f "$HAVEN_HOME/venv/bin/haven" >/dev/null 2>&1; then
  if [ "$HAVEN_HOME" = "$DEFAULT_HOME" ]; then
    osascript -e "tell application \"$APP_NAME\" to quit" >/dev/null 2>&1 || true
    sleep 2
  fi
  pkill -TERM -f "$HAVEN_HOME/venv/bin/haven" 2>/dev/null || true
  sleep 1
  say "  Stopped MEDIKA."
fi

# 2. The app: only in $HAVEN_APP_DIR when it is set, else the two usual places.
if [ -n "${HAVEN_APP_DIR:-}" ]; then APP_DIRS=("$HAVEN_APP_DIR")
else APP_DIRS=(/Applications "$HOME/Applications"); fi
for dir in "${APP_DIRS[@]}"; do
  if [ -d "$dir/$APP_NAME.app" ]; then
    rm -rf "$dir/$APP_NAME.app"
    say "  Removed $dir/$APP_NAME.app"
  fi
done

# 3. MEDIKA's own software (never the records or models).
if [ -d "$HAVEN_HOME" ]; then
  # knowledge/ is public reference text (MedlinePlus), never family data.
  for part in app app.new app.old venv runtime tools cache bin run logs install.json knowledge; do
    if [ -e "$HAVEN_HOME/$part" ] || [ -L "$HAVEN_HOME/$part" ]; then
      rm -rf "${HAVEN_HOME:?}/$part"
    fi
  done
  say "  Removed MEDIKA's program files from $HAVEN_HOME"
fi

# 4. The family's records.
VAULT_ITEMS=()
for item in haven.db haven.db-wal haven.db-shm haven.db-journal vault.key files previews; do
  if [ -e "$HAVEN_HOME/$item" ]; then VAULT_ITEMS+=("$HAVEN_HOME/$item"); fi
done
if [ "${#VAULT_ITEMS[@]}" -gt 0 ]; then
  remove=0
  if [ "$MODE" = all ]; then remove=1
  elif [ "$MODE" = ask ] && ask "Also delete your family's health records ($(size_of "${VAULT_ITEMS[@]}"))? This cannot be undone."; then remove=1
  fi
  if [ "$remove" = 1 ]; then
    # The Keychain account is derived from the vault's real path (keys.py).
    real_home="$(cd "$HAVEN_HOME" && pwd -P)"
    account="vault-$(printf '%s' "$real_home" | shasum -a 256 | cut -c1-16)"
    rm -rf "${VAULT_ITEMS[@]}"
    security delete-generic-password -s "$KEYCHAIN_SERVICE" -a "$account" >/dev/null 2>&1 || true
    say "  Deleted the health records and their key."
  else
    say "  Kept your health records in $HAVEN_HOME"
  fi
fi

# 5. Downloaded models. rm -rf removes links without following them.
if [ -d "$HAVEN_HOME/models" ]; then
  remove=0
  if [ "$MODE" = all ]; then remove=1
  elif [ "$MODE" = ask ] && ask "Also delete the downloads MEDIKA uses to answer ($(size_of "$HAVEN_HOME/models"))?"; then remove=1
  fi
  if [ "$remove" = 1 ]; then
    rm -rf "${HAVEN_HOME:?}/models"
    say "  Deleted the downloads."
  else
    say "  Kept the downloads in $HAVEN_HOME/models"
  fi
fi

# Nothing of the family's left: remove the folder (and the vault's Spotlight opt-out marker).
if [ -d "$HAVEN_HOME" ] && [ -z "$(ls -A "$HAVEN_HOME" | grep -v -e '^\.metadata_never_index$' -e '^\.DS_Store$' || true)" ]; then
  rm -f "$HAVEN_HOME/.metadata_never_index" "$HAVEN_HOME/.DS_Store"
  rmdir "$HAVEN_HOME" 2>/dev/null || true
fi
say "Done."
