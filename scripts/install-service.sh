#!/usr/bin/env bash
# Install Commonplace as a background login service (macOS launchd or Linux systemd --user).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${RF_PORT:-8765}"
OS="$(uname -s)"

if [ ! -x "$ROOT_DIR/.venv/bin/uvicorn" ]; then
  echo "Error: .venv/bin/uvicorn not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi

mkdir -p "$ROOT_DIR/data"

if [ "$OS" = "Darwin" ]; then
  LABEL="${RF_SERVICE_LABEL:-local.research-feed}"
  DEST="$HOME/Library/LaunchAgents/${LABEL}.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  sed \
    -e "s|{{LABEL}}|$LABEL|g" \
    -e "s|{{ROOT_DIR}}|$ROOT_DIR|g" \
    -e "s|{{PORT}}|$PORT|g" \
    "$ROOT_DIR/scripts/research-feed.plist.template" > "$DEST"
  launchctl unload "$DEST" 2>/dev/null || true
  launchctl load -w "$DEST"
  echo "Installed & started macOS launchd agent: $DEST"
  echo "Open http://127.0.0.1:${PORT}"
elif [ "$OS" = "Linux" ]; then
  DEST="$HOME/.config/systemd/user/research-feed.service"
  mkdir -p "$HOME/.config/systemd/user"
  sed \
    -e "s|{{ROOT_DIR}}|$ROOT_DIR|g" \
    -e "s|{{PORT}}|$PORT|g" \
    "$ROOT_DIR/scripts/research-feed.service.template" > "$DEST"
  systemctl --user daemon-reload
  systemctl --user enable --now research-feed.service
  echo "Installed & started systemd user service: $DEST"
  echo "Open http://127.0.0.1:${PORT}"
else
  echo "Unsupported OS ($OS). Run manually:" >&2
  echo "  PYTHONPATH=\"$ROOT_DIR\" \"$ROOT_DIR/.venv/bin/uvicorn\" backend.api.main:app --host 127.0.0.1 --port ${PORT}" >&2
  exit 1
fi
