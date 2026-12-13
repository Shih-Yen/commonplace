#!/usr/bin/env bash
# Serve the screenshot demo library (built by scripts/demo/seed_demo.py) on 127.0.0.1.
#
#   scripts/demo/serve_demo.sh [DEMO_ROOT] [--port N]     (default port 8767)
#
# The server only sees the demo folder: its own data/, pdfs/ and config/, a local
# backup folder inside it, and no LLM keys ($0 handoff mode). Your library, PDFs,
# .env and cloud backups are never used. Port 8765 (the live app) is refused.
set -euo pipefail

PORT=8767
DEMO_ROOT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --port) [ $# -ge 2 ] || { echo "--port needs a value" >&2; exit 1; }; PORT="$2"; shift 2 ;;
    --port=*) PORT="${1#--port=}"; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) DEMO_ROOT="$1"; shift ;;
  esac
done

die() { echo "serve-demo: $*" >&2; exit 1; }
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
MAIN="$(git -C "$REPO" worktree list --porcelain | awk '/^worktree /{print substr($0, 10); exit}')"
if [ -x "$REPO/.venv/bin/python" ]; then PY="$REPO/.venv/bin/python"
elif [ -n "$MAIN" ] && [ -x "$MAIN/.venv/bin/python" ]; then PY="$MAIN/.venv/bin/python"
else die "no Python venv found (.venv here or in the main checkout)"; fi

DEMO_ROOT="${DEMO_ROOT:-$("$PY" -c 'import tempfile; print(tempfile.gettempdir())')/commonplace-demo}"
DEMO_ROOT="$(cd "$DEMO_ROOT" 2>/dev/null && pwd -P)" || die "no demo library at that path; build it with scripts/demo/seed_demo.py"
[ -f "$DEMO_ROOT/.commonplace-demo" ] || die "$DEMO_ROOT was not made by scripts/demo/seed_demo.py"
[ -d "$DEMO_ROOT/frontend/dist" ] || die "frontend/dist is missing: run 'npm run build' in $REPO/frontend"

case "$PORT" in ''|*[!0-9]*) die "port must be a number: $PORT" ;; esac
[ "$PORT" != "8765" ] || die "refusing port 8765: that is the live Commonplace server"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then die "port $PORT is already in use"; fi

export RF_ROOT_DIR="$DEMO_ROOT"
export RF_DB_PATH="$DEMO_ROOT/data/research.db"
export RF_CLOUD_BACKUP_DIR="$DEMO_ROOT/cloud-backup"
unset RF_ICLOUD_BACKUP_DIR RF_OLD_VAULT_DIR ANTHROPIC_API_KEY OPENAI_API_KEY GEMINI_API_KEY OLLAMA_URL RF_ASK_PROVIDER
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}"

echo "Commonplace demo: http://127.0.0.1:$PORT  (library $DEMO_ROOT; Ctrl-C to stop)"
cd "$REPO"
exec "$PY" -m uvicorn backend.api.main:app --host 127.0.0.1 --port "$PORT" --log-level warning
