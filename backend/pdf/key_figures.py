"""A paper's key figures, chosen from the caption-anchored figure catalog.

Key figures are the images shown on the paper page (``papers.figures_json``). They come
from the same caption-anchored detection the reader's Figures tab uses (``pdf_figures``),
so a PDF is analysed once. ``papers.key_figures_json`` records where the current set
came from:

* ``{"source": "auto", "items": [...]}``: picked here; refreshed when the primary PDF
  changes or on ``cli refigure``.
* ``{"source": "user", "items": [...]}``: chosen in the reader. Automatic refreshes
  never replace it; replacing the primary PDF's content or "Reset to automatic" does.
* ``""`` (legacy): set before this module existed. A set that looks like the old
  automatic capture (at most two ``figN.ext`` files) counts as automatic; anything else
  is hand-curated (for example by a deep-read session) and is kept.

Items are ``{"pdf_id", "page", "label"}``, the ``pdf_figures`` primary key.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from backend.config import IMAGES_DIR, ROOT_DIR
from backend.pdf.catalog import _row_to_figure_dict, sync_pdf_figures

AUTO_MAX = 2
USER_MAX = 4
# Caption-anchored crops thinner than this are usually partial (a caption strip or one row).
MIN_W_PT = 150.0
MIN_H_PT = 80.0

_MAIN_FIGURE = re.compile(r"^Figure (\d+)$")
# The only files this module writes (and deletes) in pdfs/images/<slug>/.
_KEY_FILE = re.compile(r"^key\d+_[a-z0-9_]+\.png$")
# Names the legacy automatic capture used. Such sets count as automatic, but the files are
# never deleted: deep-read notes often embed them (![...](pdfs/images/<slug>/fig1.png)).
_LEGACY_AUTO_FILE = re.compile(r"^fig\d+\.[a-z0-9]+$", re.IGNORECASE)


def _size_pt(fig: dict[str, Any]) -> tuple[float, float]:
    bbox = fig.get("bbox") or []
    if len(bbox) != 4:
        return 0.0, 0.0
    return abs(float(bbox[2]) - float(bbox[0])), abs(float(bbox[3]) - float(bbox[1]))


def rank_key_figures(figures: list[dict[str, Any]], max_figs: int = AUTO_MAX) -> list[dict[str, Any]]:
    """Pick key figures: main-text figures by number (Figure 1 is usually the overview),
    then supplementary / extended-data figures, then tables.

    The first occurrence of a label wins (appendices often restart numbering or repeat a
    caption as "(continued)"), and crops thinner than MIN_W_PT x MIN_H_PT are skipped.
    """
    seen: set[str] = set()
    main: list[tuple[int, dict[str, Any]]] = []
    other: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    for fig in sorted(figures, key=lambda f: (int(f.get("page") or 0), str(f.get("label") or ""))):
        label = str(fig.get("label") or "")
        if not label or label in seen or not fig.get("image_path"):
            continue
        w, h = _size_pt(fig)
        if w and h and (w < MIN_W_PT or h < MIN_H_PT):
            continue
        seen.add(label)
        m = _MAIN_FIGURE.match(label)
        if fig.get("kind") == "table":
            tables.append(fig)
        elif m:
            main.append((int(m.group(1)), fig))
        else:
            other.append(fig)
    ordered = [f for _, f in sorted(main, key=lambda t: t[0])] + other + tables
    return ordered[:max_figs]


def parse_state(raw: str | None) -> dict[str, Any]:
    """papers.key_figures_json -> {"source": "auto"|"user"|"", "items": [...]}."""
    try:
        data = json.loads(raw or "")
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("source") not in ("auto", "user"):
        return {"source": "", "items": []}
    items = [
        {"pdf_id": int(i["pdf_id"]), "page": int(i["page"]), "label": str(i["label"])}
        for i in data.get("items") or []
        if isinstance(i, dict) and {"pdf_id", "page", "label"} <= i.keys()
    ]
    return {"source": data["source"], "items": items}


def looks_automatic(figures: list[str], slug: str) -> bool:
    """True for an empty set or one the legacy automatic capture could have written."""
    if not figures:
        return True
    if len(figures) > AUTO_MAX:
        return False
    prefix = f"pdfs/images/{slug}/"
    for path in figures:
        name = path[len(prefix):] if path.startswith(prefix) else ""
        if not name or "/" in name or not (_LEGACY_AUTO_FILE.match(name) or _KEY_FILE.match(name)):
            return False
    return True


def public_state(conn: sqlite3.Connection, paper_id: int, slug: str) -> dict[str, Any]:
    """State for the reader: source is "auto", "user", "curated" or "legacy" (old automatic capture)."""
    row = conn.execute("SELECT figures_json, key_figures_json FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if not row:
        return {"source": "", "items": [], "max": USER_MAX}
    state = parse_state(row["key_figures_json"])
    if not state["source"]:
        current = json.loads(row["figures_json"] or "[]")
        state["source"] = "legacy" if looks_automatic(current, slug) else "curated"
    state["max"] = USER_MAX
    return state


def clear_key_images(slug: str) -> None:
    """Delete the keyN_*.png files this module wrote. Never other images, legacy figN files
    included: notes and deep reads may embed them."""
    d = IMAGES_DIR / slug
    if not d.is_dir():
        return
    for p in d.iterdir():
        if p.is_file() and _KEY_FILE.match(p.name):
            p.unlink(missing_ok=True)


def write_key_images(slug: str, picks: list[dict[str, Any]]) -> list[str]:
    """Copy catalog crops to stable pdfs/images/<slug>/key<N>_<label>.png files (old key files removed)."""
    out_dir = IMAGES_DIR / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    clear_key_images(slug)
    saved: list[str] = []
    for idx, fig in enumerate(picks, start=1):
        src = ROOT_DIR / str(fig.get("image_path") or "")
        if not src.is_file():
            continue
        safe = re.sub(r"[^a-z0-9]+", "_", str(fig.get("label") or "figure").lower()).strip("_") or "figure"
        name = f"key{idx}_{safe}.png"
        shutil.copy2(src, out_dir / name)
        saved.append(f"pdfs/images/{slug}/{name}")
    return saved


def _items(picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"pdf_id": int(f["pdf_id"]), "page": int(f["page"]), "label": str(f["label"])} for f in picks]


def _store(conn: sqlite3.Connection, paper_id: int, figures: list[str], source: str, picks: list[dict[str, Any]]) -> None:
    conn.execute(
        "UPDATE papers SET figures_json = ?, key_figures_json = ?, updated_at = datetime('now') WHERE id = ?",
        (json.dumps(figures), json.dumps({"source": source, "items": _items(picks)}), paper_id),
    )
    conn.commit()


def refresh_key_figures(
    conn: sqlite3.Connection,
    *,
    paper_id: int,
    slug: str,
    pdf_id: int,
    pdf_path: Path,
    refresh_catalog: bool = False,
    force: bool = False,
    include_curated: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Re-pick automatic key figures from the primary PDF's caption-anchored catalog.

    Without ``force``, user picks are kept, and hand-curated legacy sets are kept unless
    ``include_curated``. ``force`` (new primary PDF content) replaces either. When nothing
    caption-anchored is found the current set is kept, except under ``force`` where it
    is cleared: never fall back to raw embedded images (they are often single tiles).
    Returns {"status": "updated"|"cleared"|"kept_user"|"kept_curated"|"none"|"would_update", "figures": [...]}.
    """
    row = conn.execute("SELECT figures_json, key_figures_json FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if not row:
        return {"status": "none", "figures": []}
    current = json.loads(row["figures_json"] or "[]")
    state = parse_state(row["key_figures_json"])
    if not force:
        if state["source"] == "user":
            return {"status": "kept_user", "figures": current}
        if not state["source"] and not include_curated and not looks_automatic(current, slug):
            return {"status": "kept_curated", "figures": current}
    if dry_run:
        return {"status": "would_update", "figures": current}

    figs = sync_pdf_figures(conn, pdf_id=pdf_id, slug=slug, pdf_path=pdf_path, refresh=refresh_catalog)
    picks = rank_key_figures([f for f in figs if int(f["pdf_id"]) == int(pdf_id)])
    if not picks:
        if force:
            clear_key_images(slug)
            _store(conn, paper_id, [], "auto", [])
            return {"status": "cleared", "figures": []}
        return {"status": "none", "figures": current}
    saved = write_key_images(slug, picks)
    _store(conn, paper_id, saved, "auto", picks)
    return {"status": "updated", "figures": saved}


def set_user_key_figures(
    conn: sqlite3.Connection, *, paper_id: int, slug: str, items: list[dict[str, Any]]
) -> list[str]:
    """Store the reader's choice (in the given order, at most USER_MAX). Raises ValueError
    for a figure that is not in this paper's catalog."""
    if len(items) > USER_MAX:
        raise ValueError(f"Choose at most {USER_MAX} key figures")
    picks: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()
    for it in items:
        key = (int(it["pdf_id"]), int(it["page"]), str(it["label"]))
        if key in seen:
            continue
        seen.add(key)
        r = conn.execute(
            """
            SELECT f.*, pp.label AS pdf_label, pp.is_primary
            FROM pdf_figures f JOIN paper_pdfs pp ON pp.id = f.pdf_id
            WHERE f.pdf_id = ? AND f.page = ? AND f.label = ? AND pp.paper_id = ?
            """,
            (*key, paper_id),
        ).fetchone()
        if not r:
            raise ValueError(f"{key[2]} (p.{key[1]}) is not a detected figure of this paper")
        picks.append(_row_to_figure_dict(r))
    saved = write_key_images(slug, picks)
    _store(conn, paper_id, saved, "user", picks)
    return saved
