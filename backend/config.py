"""Central configuration and paths for Research Feed v2."""
from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(os.environ.get("RF_ROOT_DIR") or Path(__file__).resolve().parent.parent)
DATA_DIR = ROOT_DIR / "data"
DB_PATH = Path(os.environ.get("RF_DB_PATH", str(DATA_DIR / "research.db")))
BACKUP_DIR = DATA_DIR / "backups"
PDF_DIR = ROOT_DIR / "pdfs"
IMAGES_DIR = PDF_DIR / "images"
CONFIG_DIR = ROOT_DIR / "config"

OLD_VAULT_DIR = Path(os.environ.get("RF_OLD_VAULT_DIR", ""))

# Optional cloud backup directory (defaults to macOS iCloud Drive if present;
# set RF_CLOUD_BACKUP_DIR on Linux/Dropbox/OneDrive/Google Drive or leave unset for local-only backups).
ICLOUD_BACKUP_DIR = Path(
    os.environ.get("RF_CLOUD_BACKUP_DIR")
    or os.environ.get("RF_ICLOUD_BACKUP_DIR")
    or str(Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/Backups/research-feed")
)

EMBED_MODEL_NAME = os.environ.get("RF_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
EMBED_DIM = 384

# Concept tiering & resolution thresholds
CONCEPT_HUB_MIN_PAPERS = 3
CONCEPT_AUTO_REUSE_THRESHOLD = 0.85
CONCEPT_REVIEW_THRESHOLD = 0.72
CONCEPT_MERGE_SUGGEST_THRESHOLD = 0.89
# Hygiene also checks concepts created in the last CONCEPT_NEW_WINDOW_DAYS that still have one paper:
# they were minted below the auto-reuse threshold, so they are the likeliest duplicates. Lowering the
# global threshold instead would flood the review list (about 400 pairs at 0.85).
CONCEPT_NEW_NEAR_MATCH_THRESHOLD = 0.805
CONCEPT_NEW_WINDOW_DAYS = 45
# A concept description is due for a rewrite once this many findings or papers arrived after it.
CONCEPT_OVERVIEW_REFRESH_MIN_NEW = 2
