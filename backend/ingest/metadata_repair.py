"""Metadata repair: compare a paper's title, authors, DOI, venue and date with Crossref, arXiv
and DBLP, and store *suggestions* for you to apply or dismiss (nothing changes on its own).

Matching (Roadmap: exact DOI match, or title similarity >= 0.92):
  * a DOI (not an arXiv 10.48550 DOI) -> Crossref record for that DOI;
  * an arXiv ID -> the arXiv record, then Crossref for the published DOI if arXiv lists one;
  * otherwise a title search in Crossref and DBLP, accepted at title similarity >= 0.92.

Requests carry a generic User-Agent (no contact e-mail).
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable

UA = "commonplace/1.2 (metadata repair)"
TITLE_MATCH = 0.92
PREPRINT_VENUE = re.compile(r"\b(arxiv|biorxiv|medrxiv|preprint|ssrn|research square)\b", re.I)

FetchJson = Callable[[str], "dict[str, Any] | None"]
FetchText = Callable[[str], str]


def _get(url: str, tries: int = 2, timeout: int = 20) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def http_json(url: str) -> dict[str, Any] | None:
    raw = _get(url)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def http_text(url: str) -> str:
    raw = _get(url)
    return raw.decode("utf-8", "replace") if raw else ""


# ---- normalising -------------------------------------------------------------------------

def norm_title(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")  # Crossref titles can carry <i>/<sub> markup
    return " ".join(re.sub(r"[^0-9a-z]+", " ", s.lower()).split())


def clean_title(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return " ".join(s.split()).rstrip(".").strip()


def title_similarity(a: str, b: str) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _shouty(s: str) -> bool:
    """Mostly capital letters (e.g. a title stored in ALL CAPS)."""
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.8


def _split_authors(s: str) -> list[str]:
    parts = re.split(r"\s*(?:;|,|\band\b)\s*", s or "")
    return [p for p in (x.strip() for x in parts) if p]


def _norm_doi(doi: str) -> str:
    d = (doi or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "http://dx.doi.org/", "doi:"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d


# ---- sources -----------------------------------------------------------------------------

def _crossref_record(m: dict[str, Any]) -> dict[str, Any]:
    authors = []
    for a in m.get("author") or []:
        name = " ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name") or ""
        if name:
            authors.append(name)
    parts = ((m.get("issued") or {}).get("date-parts") or [[None]])[0]
    date = "-".join(f"{int(p):02d}" if i else str(int(p)) for i, p in enumerate(parts) if p) if parts and parts[0] else ""
    return {
        "title": clean_title(((m.get("title") or [""])[0])),
        "authors": authors,
        "venue": " ".join(((m.get("container-title") or [""])[0]).split()),
        "pub_date": date,
        "doi": _norm_doi(m.get("DOI") or ""),
        "source": "Crossref",
    }


def crossref_by_doi(doi: str, fetch: FetchJson) -> dict[str, Any] | None:
    data = fetch(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}")
    msg = (data or {}).get("message")
    return _crossref_record(msg) if isinstance(msg, dict) and msg.get("title") else None


def crossref_by_title(title: str, fetch: FetchJson) -> list[dict[str, Any]]:
    q = urllib.parse.urlencode({"query.bibliographic": title, "rows": "5"})
    data = fetch(f"https://api.crossref.org/works?{q}")
    items = ((data or {}).get("message") or {}).get("items") or []
    return [_crossref_record(m) for m in items if m.get("title")]


def dblp_by_title(title: str, fetch: FetchJson) -> list[dict[str, Any]]:
    q = urllib.parse.urlencode({"q": title, "format": "json", "h": "5"})
    data = fetch(f"https://dblp.org/search/publ/api?{q}")
    hits = (((data or {}).get("result") or {}).get("hits") or {}).get("hit") or []
    out = []
    for h in hits:
        info = h.get("info") or {}
        raw = (info.get("authors") or {}).get("author") or []
        raw = raw if isinstance(raw, list) else [raw]
        authors = [re.sub(r"\s+\d{4}$", "", (a.get("text") if isinstance(a, dict) else str(a)) or "") for a in raw]
        out.append({
            "title": clean_title(info.get("title") or ""),
            "authors": [a for a in authors if a],
            "venue": info.get("venue") if isinstance(info.get("venue"), str) else "",
            "pub_date": str(info.get("year") or ""),
            "doi": _norm_doi(info.get("doi") or ""),
            "source": "DBLP",
        })
    return out


def arxiv_by_id(aid: str, fetch_text: FetchText) -> dict[str, Any] | None:
    xml_text = fetch_text(f"https://export.arxiv.org/api/query?id_list={urllib.parse.quote(aid)}")
    if not xml_text or "<entry>" not in xml_text:
        return None
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    try:
        entry = ET.fromstring(xml_text).find("a:entry", ns)
    except ET.ParseError:
        return None
    if entry is None:
        return None
    return {
        "title": clean_title(entry.findtext("a:title", "", ns)),
        "authors": [a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns) if a.findtext("a:name", "", ns)],
        "venue": "",
        "pub_date": (entry.findtext("a:published", "", ns) or "")[:10],
        # The DOI of the published version, when the authors added one on arXiv.
        "doi": _norm_doi(entry.findtext("arxiv:doi", "", ns) or ""),
        "source": "arXiv",
    }


def find_record(
    paper: dict[str, Any], fetch_json: FetchJson, fetch_text: FetchText
) -> tuple[dict[str, Any], str, float] | None:
    """Return (record, basis, title similarity) for the best trustworthy match, or None."""
    doi = _norm_doi(paper.get("doi") or "")
    if doi and not doi.startswith("10.48550/"):
        rec = crossref_by_doi(doi, fetch_json)
        if rec:
            return rec, "doi", title_similarity(paper.get("title") or "", rec["title"])
    aid = (paper.get("arxiv_id") or "").strip()
    if not aid and doi.startswith("10.48550/arxiv."):
        aid = doi.split("arxiv.", 1)[1]
    if aid:
        rec = arxiv_by_id(aid, fetch_text)
        if rec:
            if rec["doi"]:
                published = crossref_by_doi(rec["doi"], fetch_json)
                if published and title_similarity(rec["title"], published["title"]) >= TITLE_MATCH:
                    return published, "arxiv-published-doi", title_similarity(paper.get("title") or "", published["title"])
            return rec, "arxiv", title_similarity(paper.get("title") or "", rec["title"])
    title = paper.get("title") or ""
    if len(norm_title(title)) < 12:
        return None
    best: tuple[dict[str, Any], float] | None = None
    for rec in [*crossref_by_title(title, fetch_json), *dblp_by_title(title, fetch_json)]:
        sim = title_similarity(title, rec["title"])
        if sim >= TITLE_MATCH and (best is None or sim > best[1] or (sim == best[1] and rec["doi"] and not best[0]["doi"])):
            best = (rec, sim)
    return (best[0], "title", best[1]) if best else None


# ---- suggestions -------------------------------------------------------------------------

def propose_changes(paper: dict[str, Any], rec: dict[str, Any], basis: str, sim: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(field: str, current: str, proposed: str, note: str = "") -> None:
        if proposed and proposed.strip() != (current or "").strip():
            out.append({"field": field, "current_value": current or "", "proposed_value": proposed.strip(), "note": note})

    cur_title = paper.get("title") or ""
    if rec["title"]:
        if basis != "title" and sim < 0.5:
            add("title", cur_title, rec["title"], "Titles differ a lot: check that the identifier belongs to this paper.")
        elif norm_title(cur_title) != norm_title(rec["title"]) or (_shouty(cur_title) and not _shouty(rec["title"])):
            add("title", cur_title, rec["title"])

    cur_authors = paper.get("authors") or ""
    names = _split_authors(cur_authors)
    if rec["authors"]:
        truncated = re.search(r"\bet al\b|\bothers\b", cur_authors, re.I)
        if not names or truncated or (len(names) < min(3, len(rec["authors"]))):
            add("authors", cur_authors, ", ".join(rec["authors"]))

    cur_doi = _norm_doi(paper.get("doi") or "")
    if rec["doi"] and (not cur_doi or (cur_doi.startswith("10.48550/") and not rec["doi"].startswith("10.48550/"))):
        add("doi", paper.get("doi") or "", rec["doi"], "Published version of the preprint." if cur_doi else "")

    cur_venue = paper.get("venue") or ""
    if rec["venue"] and not PREPRINT_VENUE.search(rec["venue"]) and (not cur_venue or PREPRINT_VENUE.search(cur_venue)):
        add("venue", cur_venue, rec["venue"])

    if rec["pub_date"] and not (paper.get("pub_date") or "").strip():
        add("pub_date", "", rec["pub_date"])

    for s in out:
        s["source"] = rec["source"]
        s["basis"] = basis
        s["similarity"] = round(sim, 3)
    return out


def scan(
    conn: sqlite3.Connection,
    limit: int = 10,
    slug: str | None = None,
    fetch_json: FetchJson | None = None,
    fetch_text: FetchText | None = None,
    pause: float = 0.3,
) -> dict[str, Any]:
    """Check `limit` papers (or one slug) and store new suggestions. Papers that look broken go
    first: no DOI, then no authors or venue, then the rest; each paper is checked once unless
    you ask for its slug."""
    fetch_json = fetch_json or http_json
    fetch_text = fetch_text or http_text
    if slug:
        rows = conn.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM papers
            WHERE metadata_checked_at = '' AND COALESCE(is_archived, 0) = 0 AND COALESCE(is_non_paper, 0) = 0
            ORDER BY (doi = '' AND arxiv_id = '') DESC, (authors = '' OR venue = '') DESC, date_added DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    scanned = suggested = unmatched = 0
    for r in rows:
        paper = dict(r)
        found = find_record(paper, fetch_json, fetch_text)
        if found:
            for s in propose_changes(paper, *found):
                if s["field"] == "doi":
                    other = conn.execute(
                        "SELECT slug FROM papers WHERE LOWER(doi) = ? AND id != ?", (s["proposed_value"].lower(), r["id"])
                    ).fetchone()
                    if other:
                        s["note"] = f"Another paper already has this DOI ({other['slug']}): possibly a duplicate."
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO metadata_suggestions
                        (paper_id, field, current_value, proposed_value, source, basis, similarity, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (r["id"], s["field"], s["current_value"], s["proposed_value"], s["source"], s["basis"], s["similarity"], s["note"]),
                )
                suggested += cur.rowcount
        else:
            unmatched += 1
        conn.execute("UPDATE papers SET metadata_checked_at = datetime('now') WHERE id = ?", (r["id"],))
        conn.commit()
        scanned += 1
        if pause and len(rows) > 1:
            time.sleep(pause)
    return {"ok": True, "scanned": scanned, "suggested": suggested, "unmatched": unmatched}


APPLY_FIELDS = {"title", "authors", "doi", "venue", "pub_date"}


def apply_suggestion(conn: sqlite3.Connection, sid: int) -> dict[str, Any]:
    """Write one pending suggestion to its paper. A DOI already used by another paper is refused."""
    s = conn.execute("SELECT * FROM metadata_suggestions WHERE id = ?", (sid,)).fetchone()
    if not s:
        return {"ok": False, "error": "not_found"}
    if s["status"] != "pending":
        return {"ok": False, "error": f"already {s['status']}"}
    if s["field"] not in APPLY_FIELDS:
        return {"ok": False, "error": "unknown field"}
    value = s["proposed_value"]
    if s["field"] == "doi":
        other = conn.execute(
            "SELECT slug FROM papers WHERE LOWER(doi) = ? AND id != ?", (value.lower(), s["paper_id"])
        ).fetchone()
        if other:
            return {"ok": False, "error": f"DOI already belongs to {other['slug']}"}
    conn.execute(f"UPDATE papers SET {s['field']} = ?, updated_at = datetime('now') WHERE id = ?", (value, s["paper_id"]))
    conn.execute(
        "UPDATE metadata_suggestions SET status = 'applied', decided_at = datetime('now') WHERE id = ?", (sid,)
    )
    # Other pending suggestions for the same field are now moot.
    conn.execute(
        """
        UPDATE metadata_suggestions SET status = 'dismissed', decided_at = datetime('now')
        WHERE paper_id = ? AND field = ? AND status = 'pending' AND id != ?
        """,
        (s["paper_id"], s["field"], sid),
    )
    conn.commit()
    return {"ok": True, "paper_id": s["paper_id"], "field": s["field"], "value": value}
