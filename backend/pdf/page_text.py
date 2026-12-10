"""Page-tagged PDF text cache, offline token budgeting, and citation verification."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

_PAGE_CITE_RE = re.compile(r"(?:\[p\.\s*(\d{1,5})\]|\bp\.\s*(\d{1,5})\b)", re.I)


def ensure_pdf_page_text(
    conn: sqlite3.Connection,
    *,
    pdf_id: int,
    pdf_path: Path,
    content_sha256: str,
) -> list[tuple[int, str]]:
    """Return cached [(page_num, text), ...] for `content_sha256`, or extract and store via PyMuPDF."""
    if content_sha256:
        rows = conn.execute(
            """
            SELECT page, text
            FROM pdf_page_text
            WHERE pdf_id = ? AND content_sha256 = ?
            ORDER BY page ASC
            """,
            (pdf_id, content_sha256),
        ).fetchall()
        if rows:
            return [(int(r["page"]), r["text"] or "") for r in rows]

    doc = fitz.open(str(pdf_path))
    pages: list[tuple[int, str]] = []
    try:
        for i in range(len(doc)):
            txt = " ".join((doc[i].get_text("text") or "").split())
            pages.append((i + 1, txt))
    finally:
        doc.close()

    conn.execute("DELETE FROM pdf_page_text WHERE pdf_id = ?", (pdf_id,))
    conn.executemany(
        "INSERT INTO pdf_page_text (pdf_id, page, content_sha256, text) VALUES (?, ?, ?, ?)",
        [(pdf_id, pno, content_sha256, txt) for pno, txt in pages],
    )
    conn.commit()
    return pages


def estimate_tokens(text: str) -> int:
    """Offline conservative token estimate (~0.3 ASCII, ~0.6 CJK, 1.0 other, x1.2 safety margin)."""
    ascii_n = 0
    cjk_n = 0
    other_n = 0
    for ch in text or "":
        code = ord(ch)
        if code < 128:
            ascii_n += 1
        elif 0x2E80 <= code <= 0x9FFF or 0xAC00 <= code <= 0xD7AF or 0xF900 <= code <= 0xFAFF:
            cjk_n += 1
        else:
            other_n += 1
    raw = 0.3 * ascii_n + 0.6 * cjk_n + 1.0 * other_n
    return int(raw * 1.2)


def find_unverifiable_pages(answer: str, allowed_pages: set[int]) -> list[int]:
    """Return sorted page numbers cited in `answer` that were absent from `allowed_pages`."""
    bad: set[int] = set()
    for m in _PAGE_CITE_RE.finditer(answer or ""):
        num_str = m.group(1) or m.group(2)
        if not num_str:
            continue
        pno = int(num_str)
        if pno not in allowed_pages:
            bad.add(pno)
    return sorted(bad)
