#!/usr/bin/env bash
# Isolated Commonplace test server (default port 8766), run from a git worktree.
#
# Never touches the live 8765 server, the main checkout's data/research.db or
# pdfs/, your .env keys, or the iCloud backup folder:
#   * refuses port 8765 and refuses to run from the main checkout;
#   * snapshots the live DB read-only into <worktree>/data/test.db (SQLite backup API);
#   * clones pdfs/ copy-on-write (APFS `cp -c`), never a symlink, so in-place
#     annotated saves only change the clone;
#   * points RF_CLOUD_BACKUP_DIR at a worktree folder and unsets LLM keys ($0 mode);
#   * verifies /api/health reports the worktree DB and root, else stops the server.
#
# Design: docs/plans/paperdesk-overhaul.md §6.2.
set -euo pipefail

PORT=8766
FRESH_DB=0
KEEP_LLM_ENV=0
CLONE_PDFS=1
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: scripts/test-server.sh [options]

  --port N         Port to serve on (default 8766; 8765 is always refused)
  --fresh-db       Re-snapshot data/test.db from the main checkout's live DB
  --keep-llm-env   Keep ANTHROPIC/OPENAI/GEMINI/OLLAMA/RF_ASK_PROVIDER from the shell
                   (default: unset, so Ask runs in $0 handoff mode)
  --no-pdfs        Do not clone pdfs/ (the reader will show missing files)
  --dry-run        Run the safety checks and print the plan; change nothing
  -h, --help       Show this help

Environment: RF_DB_PATH overrides the test DB path (must be outside the main checkout).
EOF
}

die() { echo "test-server: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --port) [ $# -ge 2 ] || die "--port needs a value"; PORT="$2"; shift 2 ;;
    --port=*) PORT="${1#--port=}"; shift ;;
    --fresh-db) FRESH_DB=1; shift ;;
    --keep-llm-env) KEEP_LLM_ENV=1; shift ;;
    --no-pdfs) CLONE_PDFS=0; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
done

# 1. Port: never the live server's port, and not one already in use.
case "$PORT" in ''|*[!0-9]*) die "port must be a number: $PORT" ;; esac
[ "$PORT" != "8765" ] || die "refusing port 8765: that is the live Commonplace server"
if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  die "port $PORT is already in use"
fi

# 2. Location: a linked worktree, never the main checkout the live service runs from.
WT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "run this inside a git worktree of the repo"
MAIN="$(git worktree list --porcelain | awk '/^worktree /{print substr($0, 10); exit}')"
[ -n "$MAIN" ] || die "could not find the main checkout via git worktree list"

if [ -x "$WT/.venv/bin/python" ]; then
  PY="$WT/.venv/bin/python"
elif [ -x "$MAIN/.venv/bin/python" ]; then
  PY="$MAIN/.venv/bin/python"
else
  die "no Python venv found (.venv in the worktree or the main checkout)"
fi
realpath_() { "$PY" -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"; }

WT="$(realpath_ "$WT")"
MAIN="$(realpath_ "$MAIN")"
[ "$WT" != "$MAIN" ] || die "refusing to run from the main checkout ($MAIN); the live service serves from it. Use: git worktree add ../research-feed-pd -b <branch> main"

# 3. Database: a snapshot that lives outside the main checkout.
LIVE_DB="$MAIN/data/research.db"
DB="$(realpath_ "${RF_DB_PATH:-$WT/data/test.db}")"
[ "$DB" != "$(realpath_ "$LIVE_DB")" ] || die "refusing to use the live database: $DB"
case "$DB" in
  "$WT"/*) ;;
  "$MAIN"/*) die "refusing a database inside the main checkout: $DB" ;;
esac

# 5. PDFs: a copy-on-write clone, never a symlink.
PDFS="$WT/pdfs"
[ ! -L "$PDFS" ] || die "$PDFS is a symlink; in-place saves would write into your real PDFs. Remove it."
[ ! -L "$WT/data" ] || die "$WT/data is a symlink; remove it."

CLOUD_DIR="$WT/data/cloud-backup-test"

echo "test-server plan:"
echo "  worktree     $WT"
echo "  main (live)  $MAIN   [read-only: DB snapshot source, pdfs clone source]"
echo "  port         $PORT"
echo "  database     $DB$([ -f "$DB" ] && [ "$FRESH_DB" = 0 ] && echo ' (existing)' || echo ' (snapshot from live)')"
echo "  pdfs         $PDFS$([ -e "$PDFS" ] && echo ' (existing)' || { [ "$CLONE_PDFS" = 1 ] && echo ' (clone from live)' || echo ' (none)'; })"
echo "  cloud backup $CLOUD_DIR"
echo "  LLM env      $([ "$KEEP_LLM_ENV" = 1 ] && echo 'kept from shell' || echo 'unset ($0 handoff mode)')"
echo "  python       $PY"
[ -d "$WT/frontend/dist" ] || echo "  note: frontend/dist missing; API only. Build it, or run: cd frontend && RF_API_PORT=$PORT npm run dev -- --port 5174"
[ ! -f "$WT/.env" ] || echo "  note: $WT/.env exists and will be loaded by the server"

if [ "$DRY_RUN" = 1 ]; then
  echo "dry run: no changes made"
  exit 0
fi

# 4. Snapshot the live DB (read-only source) if needed.
mkdir -p "$(dirname "$DB")" "$CLOUD_DIR"
if [ "$FRESH_DB" = 1 ] || [ ! -f "$DB" ]; then
  if [ -f "$LIVE_DB" ]; then
    echo "Snapshotting $LIVE_DB -> $DB ..."
    rm -f "$DB" "$DB-wal" "$DB-shm" "$DB.tmp"
    "$PY" - "$LIVE_DB" "$DB.tmp" <<'PYEOF'
import pathlib, sqlite3, sys
src = sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PYEOF
    mv "$DB.tmp" "$DB"
  else
    echo "No live DB at $LIVE_DB; the server will create an empty test DB."
  fi
fi

if [ "$CLONE_PDFS" = 1 ] && [ ! -e "$PDFS" ] && [ -d "$MAIN/pdfs" ]; then
  echo "Cloning $MAIN/pdfs -> $PDFS (copy-on-write) ..."
  if [ "$(uname)" = "Darwin" ]; then
    cp -cR "$MAIN/pdfs" "$PDFS" || { rm -rf "$PDFS"; die "copy-on-write clone failed (not APFS?). Re-run with --no-pdfs."; }
  else
    cp -R --reflink=auto "$MAIN/pdfs" "$PDFS" || { rm -rf "$PDFS"; die "clone failed. Re-run with --no-pdfs."; }
  fi
fi
if [ -d "$PDFS" ] && [ -n "$(find "$PDFS" -type l -print -quit)" ]; then
  die "$PDFS contains symlinks; saves through them could reach your real files. Remove them first."
fi

# 6/7. Environment for the server process only.
export RF_ROOT_DIR="$WT"
export RF_DB_PATH="$DB"
export RF_CLOUD_BACKUP_DIR="$CLOUD_DIR"
unset RF_ICLOUD_BACKUP_DIR RF_OLD_VAULT_DIR
if [ "$KEEP_LLM_ENV" = 0 ]; then
  unset ANTHROPIC_API_KEY OPENAI_API_KEY GEMINI_API_KEY OLLAMA_URL RF_ASK_PROVIDER
fi
export PYTHONPATH="$WT${PYTHONPATH:+:$PYTHONPATH}"

# 8. Start in the foreground terminal (never as a launchd/systemd service).
cd "$WT"
"$PY" -m uvicorn backend.api.main:app --host 127.0.0.1 --port "$PORT" &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' INT TERM EXIT

# 9. Confirm isolation before handing over.
HEALTH=""
for _ in $(seq 1 60); do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    die "server exited during startup"
  fi
  HEALTH="$(curl -fsS "http://127.0.0.1:$PORT/api/health" 2>/dev/null || true)"
  [ -n "$HEALTH" ] && break
  sleep 0.5
done
[ -n "$HEALTH" ] || die "server did not answer /api/health on port $PORT"

if ! printf '%s' "$HEALTH" | "$PY" -c '
import json, sys
h = json.load(sys.stdin)
db, root = sys.argv[1], sys.argv[2]
print("  health: db_path=%s root_dir=%s pid=%s" % (h.get("db_path"), h.get("root_dir"), h.get("pid")))
sys.exit(0 if (h.get("db_path") == db and h.get("root_dir") == root) else 1)
' "$DB" "$WT"; then
  die "isolation check failed: the server is not using the worktree DB/root. Stopped it."
fi

echo "Commonplace test server: http://127.0.0.1:$PORT  (Ctrl-C to stop)"
wait "$SERVER_PID"
