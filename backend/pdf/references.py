"""Offline bibliography parser and library matching for Reader v2 citation cards."""
from __future__ import annotations

import json
import re
import sqlite3
import statistics
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF

from backend.ingest.external_search import _norm_arxiv, _norm_doi
from backend.ingest.page_meta import title_key

_REF_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\s+)?(?:References|Bibliography|Works\s+Cited|Literature\s+Cited)\s*$",
    re.I,
)
_STOP_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\s+)?(?:Appendix|Supplementary(?:\s+(?:Materials?|Methods?|Notes?|Figures?|Tables?|Information))?|"
    r"Acknowledgments?|Acknowledgements?|Author\s+Contributions?|Competing\s+Interests?|Conflict\s+of\s+Interest|"
    r"Data\s+Availability|Code\s+Availability|Extended\s+Data)\b",
    re.I,
)
_NUMBERED_START_RE = re.compile(r"^(?:\[(\d{1,4})\]|(\d{1,4})\.)\s+\S")
_AUTHOR_YEAR_START_RE = re.compile(
    r"^[A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’-]{1,32},?\s+(?:[A-Z]\.|et\s+al\.|and\s+|\&\s+|(?:19|20)\d{2}\b)"
)
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>)\]]+)", re.I)
_ARXIV_RE = re.compile(r"(?:arxiv[:\s/]+|abs/|pdf/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)


def _pdf_space_rect(rect: fitz.Rect, page: fitz.Page) -> list[float]:
    try:
        r = rect * ~page.transformation_matrix
        r.normalize()
        return [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]
    except Exception:
        return [round(rect.x0, 1), round(rect.y0, 1), round(rect.x1, 1), round(rect.y1, 1)]


def _extract_page_lines_ordered(page: fitz.Page) -> list[dict[str, Any]]:
    pw = float(page.rect.width)
    ph = float(page.rect.height)
    d = page.get_text("dict", sort=True)
    raw_lines: list[dict[str, Any]] = []
    left_cnt = 0
    right_cnt = 0

    for blk in d.get("blocks") or []:
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines") or []:
            bbox = ln.get("bbox")
            if not bbox:
                continue
            r = fitz.Rect(bbox)
            if r.y1 < 14.0 or r.y0 > ph - 14.0:
                continue
            txt = " ".join("".join(sp.get("text", "") for sp in (ln.get("spans") or [])).split()).strip()
            if not txt or re.fullmatch(r"\d{1,4}", txt):
                continue
            if r.x1 <= 0.52 * pw:
                left_cnt += 1
            elif r.x0 >= 0.48 * pw:
                right_cnt += 1
            raw_lines.append({"text": txt, "rect": r})

    if left_cnt >= 3 and right_cnt >= 3:
        left = [ln for ln in raw_lines if (ln["rect"].x0 + ln["rect"].x1) * 0.5 <= pw * 0.5]
        right = [ln for ln in raw_lines if (ln["rect"].x0 + ln["rect"].x1) * 0.5 > pw * 0.5]
        left.sort(key=lambda l: (l["rect"].y0, l["rect"].x0))
        right.sort(key=lambda l: (l["rect"].y0, l["rect"].x0))
        for ln in left:
            ln["col_id"] = 0
        for ln in right:
            ln["col_id"] = 1
        return left + right

    raw_lines.sort(key=lambda l: (l["rect"].y0, l["rect"].x0))
    for ln in raw_lines:
        ln["col_id"] = 0
    return raw_lines


def _entry_ids_from_text_and_links(text: str, entry_rect: fitz.Rect, links: list[dict[str, Any]]) -> tuple[str, str]:
    blob_parts = [text]
    for lk in links:
        uri = lk.get("uri") or ""
        if not uri:
            continue
        lr = fitz.Rect(lk["from"])
        if lr.intersects(entry_rect + (-2, -2, 2, 2)):
            blob_parts.append(uri)
    blob = "\n".join(blob_parts)

    doi = ""
    m_doi = _DOI_RE.search(blob)
    if m_doi:
        doi = m_doi.group(1).rstrip(".,;:")

    arxiv_id = ""
    m_arx = _ARXIV_RE.search(blob)
    if m_arx:
        arxiv_id = m_arx.group(1)
    elif doi.lower().startswith("10.48550/arxiv."):
        arxiv_id = doi.split("arXiv.", 1)[-1].split("arxiv.", 1)[-1]

    return doi, arxiv_id


def parse_pdf_references(pdf_path: str | Path, *, max_pages: int = 120) -> list[dict[str, Any]]:
    """Parse numbered or author-year bibliography entries from a PDF cleanly offline."""
    doc = fitz.open(str(pdf_path))
    try:
        n_pages = min(len(doc), max_pages)
        in_refs = False
        stop_all = False
        entries: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None

        def _flush_current() -> None:
            nonlocal current
            if not current:
                return
            txt = " ".join(current["lines"]).strip()
            if len(txt) >= 18:
                doi, arxiv_id = _entry_ids_from_text_and_links(txt, current["rect"], current["links"])
                entries.append(
                    {
                        "idx": len(entries) + 1,
                        "label": current["label"],
                        "text": txt[:2000],
                        "doi": doi,
                        "arxiv_id": arxiv_id,
                        "page": current["page"],
                        "bbox": _pdf_space_rect(current["rect"], current["page_obj"]),
                    }
                )
            current = None

        for pidx in range(n_pages):
            if stop_all:
                break
            page = doc[pidx]
            lines = _extract_page_lines_ordered(page)
            if not lines:
                continue
            links = page.get_links() or []

            # Per-column baseline left margin (10th percentile) and line spacing (median dy)
            col_min_x: dict[int, float] = {}
            col_median_dy: dict[int, float] = {}
            for cid in (0, 1):
                c_lines = [ln for ln in lines if ln["col_id"] == cid]
                if not c_lines:
                    continue
                xs = sorted(ln["rect"].x0 for ln in c_lines)
                col_min_x[cid] = xs[max(0, len(xs) // 10)]
                dys = [
                    c_lines[i]["rect"].y0 - c_lines[i - 1]["rect"].y0
                    for i in range(1, len(c_lines))
                    if 0.5 <= (c_lines[i]["rect"].y0 - c_lines[i - 1]["rect"].y0) <= 40.0
                ]
                col_median_dy[cid] = statistics.median(dys) if dys else 11.0

            def _alone_on_yband(target_ln: dict[str, Any]) -> bool:
                tr = target_ln["rect"]
                for other in lines:
                    if other is target_ln:
                        continue
                    if abs(other["rect"].y0 - tr.y0) < 3.0 and abs(other["rect"].x0 - tr.x0) > 4.0:
                        return False
                return True

            for lidx, ln in enumerate(lines):
                txt = ln["text"]
                r: fitz.Rect = ln["rect"]
                cid = int(ln["col_id"])
                col_x0 = col_min_x.get(cid, r.x0)
                med_dy = col_median_dy.get(cid, 11.0)

                if _REF_HEADING_RE.match(txt) and _alone_on_yband(ln):
                    # Check immediate lookahead isn't a multi-cell table sharing y-bands
                    next_col = [o for o in lines[lidx + 1 : lidx + 8] if o["col_id"] == cid]
                    same_y_pairs = sum(
                        1 for k in range(1, len(next_col))
                        if abs(next_col[k]["rect"].y0 - next_col[k - 1]["rect"].y0) < 2.5
                    )
                    if same_y_pairs == 0 and (not in_refs or len(entries) < 3):
                        entries.clear()
                        current = None
                        in_refs = True
                        continue

                if not in_refs:
                    continue

                if _STOP_HEADING_RE.match(txt) and len(txt) <= 80:
                    _flush_current()
                    if len(entries) < 3:
                        # False-positive earlier heading; keep scanning for actual References
                        entries.clear()
                        current = None
                        in_refs = False
                        continue
                    stop_all = True
                    break

                m_num = _NUMBERED_START_RE.match(txt)
                is_unnumbered_start = False
                if not m_num and re.match(r"^[A-Z\u00C0-\u024F]", txt):
                    if current is None:
                        is_unnumbered_start = True
                    elif pidx + 1 == current["page"] and cid == current["col_id"]:
                        hanging = (r.x0 <= col_x0 + 5.0) and (current["last_x0"] > col_x0 + 6.0)
                        para_gap = ((r.y0 - current["last_y"]) > max(13.5, med_dy * 1.28)) and (r.x0 <= col_x0 + 6.0)
                        ay_flush = (r.x0 <= col_x0 + 5.0) and bool(_AUTHOR_YEAR_START_RE.match(txt))
                        is_unnumbered_start = hanging or para_gap or ay_flush
                    else:
                        prev_joined = " ".join(current["lines"]).rstrip()
                        completed_prev = bool(re.search(r"(?:\.|\)|(?:19|20)\d{2})$", prev_joined))
                        is_unnumbered_start = (r.x0 <= col_x0 + 6.0) and (
                            completed_prev or bool(_AUTHOR_YEAR_START_RE.match(txt))
                        )

                if m_num or is_unnumbered_start:
                    _flush_current()
                    lbl = f"[{m_num.group(1)}]" if (m_num and m_num.group(1)) else (f"{m_num.group(2)}." if m_num else "")
                    current = {
                        "label": lbl,
                        "lines": [txt],
                        "rect": fitz.Rect(r),
                        "last_x0": r.x0,
                        "last_y": r.y0,
                        "col_id": cid,
                        "page": pidx + 1,
                        "page_obj": page,
                        "links": links,
                    }
                elif current is not None:
                    current["lines"].append(txt)
                    if current["page"] == pidx + 1:
                        current["rect"] |= r
                    current["last_x0"] = r.x0
                    current["last_y"] = r.y0
                    current["col_id"] = cid

        _flush_current()
        return entries
    finally:
        doc.close()


def sync_pdf_references(
    conn: sqlite3.Connection,
    *,
    pdf_id: int,
    pdf_path: Path,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Parse & match PDF bibliography entries against library papers, caching in `pdf_references`."""
    if not refresh:
        cached = conn.execute(
            """
            SELECT r.*, p.slug AS paper_slug, p.title AS paper_title
            FROM pdf_references r
            LEFT JOIN papers p ON p.id = r.paper_id
            WHERE r.pdf_id = ?
            ORDER BY r.idx ASC
            """,
            (pdf_id,),
        ).fetchall()
        if cached:
            return [_row_to_ref_dict(r) for r in cached]

    entries = parse_pdf_references(pdf_path)

    # Build lookup maps from library
    doi_map: dict[str, int] = {}
    arx_map: dict[str, int] = {}
    title_entries: list[tuple[str, int]] = []
    for pr in conn.execute("SELECT id, doi, arxiv_id, title FROM papers").fetchall():
        if pr["doi"]:
            doi_map[_norm_doi(pr["doi"])] = pr["id"]
        if pr["arxiv_id"]:
            arx_map[_norm_arxiv(pr["arxiv_id"])] = pr["id"]
        tk = title_key(pr["title"] or "")
        if len(tk) >= 25:
            title_entries.append((tk, pr["id"]))

    conn.execute("DELETE FROM pdf_references WHERE pdf_id = ?", (pdf_id,))
    for e in entries:
        matched_pid: int | None = None
        if e["doi"]:
            matched_pid = doi_map.get(_norm_doi(e["doi"]))
        if not matched_pid and e["arxiv_id"]:
            matched_pid = arx_map.get(_norm_arxiv(e["arxiv_id"]))
        if not matched_pid:
            etk = title_key(e["text"])
            for tk, pid in title_entries:
                if tk in etk:
                    matched_pid = pid
                    break

        conn.execute(
            """
            INSERT INTO pdf_references (pdf_id, idx, label, text, doi, arxiv_id, page, bbox_json, paper_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pdf_id,
                int(e["idx"]),
                str(e["label"]),
                str(e["text"]),
                str(e["doi"]),
                str(e["arxiv_id"]),
                int(e["page"]),
                json.dumps(e["bbox"]),
                matched_pid,
            ),
        )
    conn.commit()

    rows = conn.execute(
        """
        SELECT r.*, p.slug AS paper_slug, p.title AS paper_title
        FROM pdf_references r
        LEFT JOIN papers p ON p.id = r.paper_id
        WHERE r.pdf_id = ?
        ORDER BY r.idx ASC
        """,
        (pdf_id,),
    ).fetchall()
    return [_row_to_ref_dict(r) for r in rows]


def _row_to_ref_dict(r: sqlite3.Row) -> dict[str, Any]:
    try:
        bbox = json.loads(r["bbox_json"] or "[]")
    except ValueError:
        bbox = []
    return {
        "pdf_id": r["pdf_id"],
        "idx": r["idx"],
        "label": r["label"] or "",
        "text": r["text"] or "",
        "doi": r["doi"] or "",
        "arxiv_id": r["arxiv_id"] or "",
        "page": r["page"] or 0,
        "bbox": bbox,
        "paper_id": r["paper_id"],
        "paper_slug": r["paper_slug"] if "paper_slug" in r.keys() else None,
        "paper_title": r["paper_title"] if "paper_title" in r.keys() else None,
    }
