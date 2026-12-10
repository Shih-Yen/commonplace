"""SQLite catalog persistence for detected PDF figures & tables."""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from backend.config import IMAGES_DIR, ROOT_DIR
from backend.pdf.figures import RULES_VERSION, detect_figures_isolated


def _row_to_figure_dict(r: sqlite3.Row) -> dict[str, Any]:
    try:
        bbox = json.loads(r["bbox_json"] or "[]")
    except ValueError:
        bbox = []
    img_path = (r["image_path"] or "").lstrip("/")
    return {
        "pdf_id": r["pdf_id"],
        "pdf_label": r["pdf_label"] if "pdf_label" in r.keys() else "",
        "is_primary": bool(r["is_primary"]) if "is_primary" in r.keys() else False,
        "page": r["page"],
        "label": r["label"],
        "kind": r["kind"] or "figure",
        "caption": r["caption"] or "",
        "bbox": bbox,
        "image_path": img_path,
        "image_url": f"/{img_path}" if img_path else "",
        "rules_version": r["rules_version"] or "",
    }


def sync_pdf_figures(
    conn: sqlite3.Connection,
    *,
    pdf_id: int,
    slug: str,
    pdf_path: Path,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Return cached figures for `pdf_id` if current rules_version matches, else detect & persist."""
    if not refresh:
        existing = conn.execute(
            """
            SELECT f.*, pp.label AS pdf_label, pp.is_primary
            FROM pdf_figures f
            JOIN paper_pdfs pp ON pp.id = f.pdf_id
            WHERE f.pdf_id = ? AND f.rules_version = ?
            ORDER BY f.page ASC, f.label ASC
            """,
            (pdf_id, RULES_VERSION),
        ).fetchall()
        if existing and all((ROOT_DIR / r["image_path"]).is_file() for r in existing if r["image_path"]):
            return [_row_to_figure_dict(r) for r in existing]

    cat_rel = f"pdfs/images/{slug}/catalog_{pdf_id}"
    cat_dir = IMAGES_DIR / slug / f"catalog_{pdf_id}"
    if cat_dir.exists():
        shutil.rmtree(cat_dir, ignore_errors=True)
    cat_dir.mkdir(parents=True, exist_ok=True)

    detected = detect_figures_isolated(str(pdf_path), str(cat_dir))
    conn.execute("DELETE FROM pdf_figures WHERE pdf_id = ?", (pdf_id,))
    for item in detected:
        img_rel = f"{cat_rel}/{item['image_filename']}"
        conn.execute(
            """
            INSERT OR REPLACE INTO pdf_figures (pdf_id, page, label, kind, caption, bbox_json, image_path, rules_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pdf_id,
                int(item["page"]),
                str(item["label"]),
                str(item.get("kind") or "figure"),
                str(item.get("caption") or ""),
                json.dumps(item.get("bbox") or []),
                img_rel,
                str(item.get("rules_version") or RULES_VERSION),
            ),
        )
    conn.commit()

    rows = conn.execute(
        """
        SELECT f.*, pp.label AS pdf_label, pp.is_primary
        FROM pdf_figures f
        JOIN paper_pdfs pp ON pp.id = f.pdf_id
        WHERE f.pdf_id = ?
        ORDER BY f.page ASC, f.label ASC
        """,
        (pdf_id,),
    ).fetchall()
    return [_row_to_figure_dict(r) for r in rows]


def list_paper_figures(conn: sqlite3.Connection, paper_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT f.*, pp.label AS pdf_label, pp.is_primary
        FROM pdf_figures f
        JOIN paper_pdfs pp ON pp.id = f.pdf_id
        WHERE pp.paper_id = ?
        ORDER BY pp.is_primary DESC, f.pdf_id ASC, f.page ASC, f.label ASC
        """,
        (paper_id,),
    ).fetchall()
    return [_row_to_figure_dict(r) for r in rows]
