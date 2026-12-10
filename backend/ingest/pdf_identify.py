"""Extract Page-1 identifiers and title probes from PDF bytes without reading reference lists."""
from __future__ import annotations

import re
from typing import Any

from backend.ingest.page_meta import is_boilerplate_title

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>)\]]+)")
_ARXIV_RE = re.compile(r"(?:arxiv[:\s/]+|abs/|pdf/)(\d{4}\.\d{4,5})", re.I)


def identify_pdf(content: bytes, source_url: str = "") -> dict[str, Any]:
    """Read ONLY Page 1 text + PDF metadata title so bibliography DOIs never pollute matches."""
    page1_text = ""
    meta_title = ""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=content, filetype="pdf")
        if len(doc) > 0:
            page1_text = doc[0].get_text("text")[:4000]
            meta_title = ((doc.metadata or {}).get("title") or "").strip()
        doc.close()
    except Exception:
        pass

    blob = f"{source_url}\n{page1_text}"

    dois: list[str] = []
    seen_dois: set[str] = set()
    for m in _DOI_RE.finditer(blob):
        d = m.group(1).rstrip(".,;:")
        low = d.lower()
        if low not in seen_dois:
            seen_dois.add(low)
            dois.append(d)

    arxiv_ids: list[str] = []
    seen_arx: set[str] = set()
    for m in _ARXIV_RE.finditer(blob):
        aid = m.group(1)
        low = aid.lower()
        if low not in seen_arx:
            seen_arx.add(low)
            arxiv_ids.append(aid)

    first_lines = " ".join(
        ln.strip()
        for ln in page1_text.splitlines()[:8]
        if len(ln.strip()) >= 8 and not is_boilerplate_title(ln.strip())
    )[:220]
    if len(meta_title) >= 18 and not is_boilerplate_title(meta_title):
        title_probe = meta_title
    else:
        title_probe = first_lines

    return {
        "doi": dois[0] if dois else "",
        "dois": dois,
        "arxiv_id": arxiv_ids[0] if arxiv_ids else "",
        "arxiv_ids": arxiv_ids,
        "meta_title": meta_title,
        "title_probe": title_probe,
        "page1_text": page1_text,
    }
