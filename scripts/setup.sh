#!/usr/bin/env bash
# Commonplace — One-command bootstrap for a fresh clone.
# Usage:
#   ./scripts/setup.sh              # Seed with worked medical-AI example topics/sources
#   ./scripts/setup.sh --template   # Seed with minimal domain-neutral starter topics/sources
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

USE_TEMPLATE=0
INIT_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --template) USE_TEMPLATE=1; INIT_ARGS+=("--template") ;;
    --no-embed) INIT_ARGS+=("--no-embed") ;;
    *) echo "Unknown argument: $arg" >&2; exit 1 ;;
  esac
done

echo "==> 1/5 Creating Python virtualenv (.venv) & installing backend dependencies"
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Error: python3 not found. Install Python 3.11+ first." >&2
  exit 1
fi
if [ ! -d ".venv" ]; then
  "$PYTHON_BIN" -m venv .venv
fi
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r backend/requirements.txt

echo "==> 2/5 Installing pre-built Mozilla PDF.js viewer & building frontend (frontend/dist)"
if ! command -v npm >/dev/null 2>&1; then
  echo "Error: npm not found. Install Node.js 20+ first." >&2
  exit 1
fi
chmod +x scripts/install-pdfjs.sh 2>/dev/null || true
./scripts/install-pdfjs.sh
npm --prefix frontend ci
npm --prefix frontend run build

echo "==> 3/5 Preparing .env and personal config/*.yaml"
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created .env from .env.example (edit OPENALEX_MAILTO and any optional keys)."
else
  echo ".env already exists; leaving untouched."
fi

SEED_CFG_DIR="config/examples/pathology"
if [ "$USE_TEMPLATE" -eq 1 ]; then
  SEED_CFG_DIR="config/templates"
fi
for fname in topics.yaml plans.yaml sources.yaml; do
  if [ ! -f "config/$fname" ] && [ -f "$SEED_CFG_DIR/$fname" ]; then
    cp "$SEED_CFG_DIR/$fname" "config/$fname"
    echo "Created local gitignored config/$fname from $SEED_CFG_DIR/$fname"
  fi
done

echo "==> 4/5 Initializing SQLite database & local ONNX embeddings"
chmod +x rf scripts/backup.sh scripts/setup.sh scripts/install-service.sh 2>/dev/null || true
./rf init "${INIT_ARGS[@]}"

echo "==> 5/5 Done!"
echo ""
echo "Start the web GUI:"
echo "  PYTHONPATH=\"$ROOT_DIR\" \"$ROOT_DIR/.venv/bin/uvicorn\" backend.api.main:app --host 127.0.0.1 --port 8765"
echo "Then open: http://127.0.0.1:8765"
echo ""
echo "Optional: install background auto-start service (macOS launchd / Linux systemd):"
echo "  ./scripts/install-service.sh"
echo ""
echo "Optional: configure scheduled AI agent automations (daily feed, inbox sweep, deep-read sweep):"
echo "  See automations/README.md"
