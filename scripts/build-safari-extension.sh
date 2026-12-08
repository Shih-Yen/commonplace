#!/usr/bin/env bash
# Convert the cross-browser Manifest V3 extension/ folder into a native macOS Safari Web Extension project.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR="${1:-$ROOT_DIR/data/safari-extension}"

if ! command -v xcrun >/dev/null 2>&1; then
  echo "Error: Xcode Command Line Tools / Xcode required for safari-web-extension-converter." >&2
  exit 1
fi

mkdir -p "$(dirname "$OUT_DIR")"
xcrun safari-web-extension-converter "$ROOT_DIR/extension" \
  --project-location "$OUT_DIR" \
  --app-name "Commonplace PDF Catcher" \
  --bundle-identifier "local.commonplace.pdf-catcher" \
  --macos-only \
  --no-prompt \
  --force

echo ""
echo "Safari Web Extension Xcode project generated at: $OUT_DIR"
echo "Open the .xcodeproj in Xcode, press Run (Cmd+R), then enable the extension in Safari -> Settings -> Extensions."
