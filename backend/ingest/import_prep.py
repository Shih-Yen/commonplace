"""Shared candidate preparation for External Search and Browser Extension imports."""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.ingest.provenance import assess_paper_confidence


def load_tracked_researchers(conn: sqlite3.Connection) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            """
            SELECT name FROM sources WHERE is_active = 1 AND kind = 'researcher'
            UNION
            SELECT r.name FROM researchers r
            JOIN topic_researchers tr ON tr.researcher_id = r.id
            WHERE tr.status = 'pinned' AND r.is_active = 1
            """
        ).fetchall()
        if r[0]
    }


def prepare_import_item(
    raw: dict[str, Any],
    *,
    topics: list[str],
    queue_deep_read: bool,
    source_channel: str,
    tracked_researchers: set[str],
) -> dict[str, Any] | None:
    """Normalize an external or resolved page candidate into an upsert_papers_batch payload."""
    title = (raw.get("title") or "").strip()
    if not title:
        return None
    abstract = (raw.get("abstract") or "").strip()
    venue = (raw.get("venue") or "").strip()
    pub_date = (raw.get("pub_date") or "").strip()
    authors = (raw.get("authors") or "").strip()
    url = (raw.get("url") or "").strip()
    doi = (raw.get("doi") or "").strip()
    arxiv_id = (raw.get("arxiv_id") or "").strip()
    biorxiv_id = (raw.get("biorxiv_id") or "").strip()
    assessed = assess_paper_confidence(
        venue=venue,
        authors=authors,
        abstract=abstract,
        doi=doi,
        arxiv_id=arxiv_id,
        biorxiv_id=biorxiv_id,
        cited_by_count=int(raw.get("cited_by_count") or 0),
        tracked_researchers=tracked_researchers,
    )
    body_lines = [f"# {title}"]
    meta_bits = [b for b in [authors, venue, pub_date] if b]
    if meta_bits:
        body_lines.append("*" + " · ".join(meta_bits) + "*")
    if abstract:
        body_lines.append(f"\n## Abstract\n{abstract}")
    return {
        "title": title,
        "authors": assessed.get("authors_full") or authors,
        "senior_author": (raw.get("senior_author") or assessed.get("senior_author") or "").strip(),
        "senior_author_role": (raw.get("senior_author_role") or assessed.get("senior_author_role") or "").strip(),
        "affiliation": (raw.get("affiliation") or assessed.get("affiliation") or "").strip(),
        "venue": venue,
        "pub_date": pub_date,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "biorxiv_id": biorxiv_id,
        "pmid": (raw.get("pmid") or "").strip(),
        "pmcid": (raw.get("pmcid") or "").strip(),
        "url": url,
        "abstract": abstract,
        "summary": abstract[:700] if abstract else "",
        "body_md": "\n".join(body_lines),
        "confidence": assessed["confidence"],
        "confidence_reason": assessed["confidence_reason"],
        "deep_read_status": "pending" if queue_deep_read else "none",
        "source_channel": source_channel,
        "topics": list(dict.fromkeys(t for t in topics if t)),
    }
