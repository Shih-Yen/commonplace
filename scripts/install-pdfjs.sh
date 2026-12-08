#!/usr/bin/env bash
# Download and install Mozilla's official pre-built PDF.js viewer (legacy build for wide
# Edge / Chrome / Safari / Firefox compatibility) into frontend/public/pdfjs/, and inject
# Commonplace's in-place save bridge (/pdfjs-bridge.js) into web/viewer.html.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PDFJS_VER="${RF_PDFJS_VERSION:-6.5.438}"
DEST="$ROOT_DIR/frontend/public/pdfjs"
ZIP_URL="https://github.com/mozilla/pdf.js/releases/download/v${PDFJS_VER}/pdfjs-${PDFJS_VER}-legacy-dist.zip"
MARKER="$DEST/.version-${PDFJS_VER}"

if [ -f "$MARKER" ] && [ -f "$DEST/web/viewer.html" ]; then
  echo "PDF.js v${PDFJS_VER} already installed at $DEST"
  exit 0
fi

TMP_ZIP="$(mktemp /tmp/pdfjs-XXXXXX.zip)"
trap 'rm -f "$TMP_ZIP"' EXIT

echo "Downloading Mozilla PDF.js v${PDFJS_VER} (pre-built viewer)..."
curl -fSL "$ZIP_URL" -o "$TMP_ZIP"

rm -rf "$DEST"
mkdir -p "$DEST"
unzip -q "$TMP_ZIP" -d "$DEST"

# Inject our tiny in-place save bridge right before </head> in viewer.html
VIEWER_HTML="$DEST/web/viewer.html"
if [ -f "$VIEWER_HTML" ] && ! grep -q "pdfjs-bridge.js" "$VIEWER_HTML"; then
  python3 - "$VIEWER_HTML" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
html = p.read_text(encoding="utf-8")
inject = '  <script src="/pdfjs-bridge.js"></script>\n</head>'
if "</head>" in html:
    html = html.replace("</head>", inject, 1)
else:
    html += '\n<script src="/pdfjs-bridge.js"></script>\n'
p.write_text(html, encoding="utf-8")
PY
fi

touch "$MARKER"
echo "Installed Mozilla PDF.js v${PDFJS_VER} with Commonplace save bridge."
