#!/usr/bin/env bash
# Install whatsapp-brief into every agent that supports Agent Skills on this Mac.
# Usage: ./install.sh [--claude] [--antigravity] [--hermes] [--all] [--copy]
#   No flags = auto-detect installed agents. Default is a symlink, so `git pull` updates every agent at once.
set -euo pipefail

NAME="whatsapp-brief"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="link"; WANT=()

for a in "$@"; do
  case "$a" in
    --claude) WANT+=(claude) ;;
    --antigravity) WANT+=(antigravity) ;;
    --hermes) WANT+=(hermes) ;;
    --all) WANT=(claude antigravity hermes) ;;
    --copy) MODE="copy" ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 1 ;;
  esac
done

if [ ${#WANT[@]} -eq 0 ]; then
  [ -d "$HOME/.claude" ] && WANT+=(claude)
  [ -d "$HOME/.gemini" ] && WANT+=(antigravity)
  [ -d "$HOME/.hermes" ] && WANT+=(hermes)
fi
[ ${#WANT[@]} -eq 0 ] && { echo "No agent found. Use --claude, --antigravity or --hermes."; exit 1; }

dest_for() {
  case "$1" in
    claude) echo "$HOME/.claude/skills/$NAME" ;;
    antigravity) echo "$HOME/.gemini/config/skills/$NAME" ;;   # shared by the Antigravity app and CLI
    hermes) echo "$HOME/.hermes/skills/productivity/$NAME" ;;
  esac
}

for agent in "${WANT[@]}"; do
  d="$(dest_for "$agent")"
  mkdir -p "$(dirname "$d")"
  if [ -e "$d" ] || [ -L "$d" ]; then
    if [ "$(cd "$d" 2>/dev/null && pwd -P)" = "$(cd "$SRC" && pwd -P)" ]; then
      echo "✓ $agent: already installed → $d"; continue
    fi
    echo "! $agent: $d already exists; leaving it alone (remove it to reinstall)"; continue
  fi
  if [ "$MODE" = "copy" ]; then mkdir -p "$d" && rsync -a --exclude .git "$SRC/" "$d/"; else ln -s "$SRC" "$d"; fi
  echo "✓ $agent: installed ($MODE) → $d"
done

[ "$(uname)" = "Darwin" ] || echo "Note: this skill needs macOS (WhatsApp Desktop's local database)."
command -v cua-driver >/dev/null || echo "Note: cua-driver not found. Reading works; sending needs it (https://github.com/trycua/cua)."
echo "Next: grant Full Disk Access to the app that runs your agent (System Settings → Privacy & Security), then ask: \"summarize my WhatsApp\"."
