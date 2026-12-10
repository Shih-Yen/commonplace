"""Dynamic literature fetchers driven by SQLite `topics` and `sources` tables (no hardcoded queries)."""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from dotenv import load_dotenv

from backend.config import ROOT_DIR
from backend.ingest.provenance import extract_author_lab_metadata, format_authors_preserving_last

load_dotenv(ROOT_DIR / ".env")

OA_API_KEY = os.environ.get("OPENALEX_API_KEY", "").strip()
OA_MAILTO = os.environ.get("OPENALEX_MAILTO", "").strip()
BLOCK_DOI_PREFIXES = ("10.3390", "10.3389", "10.1155", "10.20944")  # MDPI, Frontiers, Hindawi, preprints.org
PREPRINT_OA_SOURCES = {"bioRxiv": "S4306402567", "medRxiv": "S3005729997"}

ARXIV_DEFAULT_CATS = [
    "cs.LG", "cs.CV", "cs.AI", "cs.CL", "cs.CY", "cs.HC", "cs.MA",
    "eess.IV", "stat.ML", "stat.ME", "q-bio.QM", "q-bio.GN", "q-bio.NC",
    "q-bio.TO", "physics.med-ph",
]

OA_SELECT = "id,doi,display_name,publication_date,created_date,type,authorships,abstract_inverted_index,ids,primary_location,open_access"


def _http_get_json(url: str, tries: int = 3, timeout: int = 30) -> dict[str, Any] | None:
    ua = f"commonplace/2.0 (mailto:{OA_MAILTO})" if OA_MAILTO else "commonplace/2.0"
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            if attempt == tries - 1:
                print(f"  [WARN] GET failed ({url[:90]}): {e}", file=sys.stderr)
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def _http_get_text(url: str, tries: int = 3, timeout: int = 40) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.4.0"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            if attempt == tries - 1:
                print(f"  [WARN] GET text failed ({url[:90]}): {e}", file=sys.stderr)
                return ""
            time.sleep(2.0 * (attempt + 1))
    return ""


def _reconstruct_abstract(inv: dict[str, list[int]] | None) -> str:
    if not inv:
        return ""
    pos = {idx: word for word, idxs in inv.items() for idx in idxs}
    return " ".join(pos[k] for k in sorted(pos))


def _oa_work_to_candidate(w: dict[str, Any], venue_override: str = "", route: str = "openalex") -> dict[str, Any] | None:
    doi = (w.get("doi") or "").replace("https://doi.org/", "").replace("http://doi.org/", "").strip()
    if doi and any(doi.startswith(p) for p in BLOCK_DOI_PREFIXES):
        return None
    title = (w.get("display_name") or "").strip()
    if not title:
        return None

    auths = w.get("authorships") or []
    ameta = extract_author_lab_metadata(auths)

    ab = _reconstruct_abstract(w.get("abstract_inverted_index"))
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    venue = venue_override or (src.get("display_name") or "").strip()
    landing = loc.get("landing_page_url") or ""
    arxiv_id = ""
    if "arxiv.org" in landing:
        m = re.search(r"(\d{4}\.\d{4,5})", landing)
        if m:
            arxiv_id = m.group(1)
    if not arxiv_id and doi.startswith("10.48550/arXiv."):
        arxiv_id = doi.split("arXiv.", 1)[1]

    biorxiv_id = ""
    if doi.startswith("10.1101/"):
        biorxiv_id = doi.split("10.1101/", 1)[1]

    ids = w.get("ids") or {}
    pmid = (ids.get("pmid") or "").replace("https://pubmed.ncbi.nlm.nih.gov/", "").strip()
    oa_info = w.get("open_access") or {}

    return {
        "title": title,
        "authors": ameta["authors"],
        "author_list": ameta["author_list"],
        "senior_author": ameta["senior_author"],
        "senior_author_role": ameta["senior_author_role"],
        "affiliation": ameta["affiliation"],
        "last_institutions": ameta["last_institutions"],
        "venue": venue,
        "pub_date": (w.get("publication_date") or "")[:10],
        "doi": doi,
        "arxiv_id": arxiv_id,
        "biorxiv_id": biorxiv_id,
        "pmid": pmid,
        "url": f"https://doi.org/{doi}" if doi else (landing or w.get("id") or ""),
        "oa_pdf_url": oa_info.get("oa_url") or "",
        "abstract": ab[:2500],
        "route": route,
    }


def sweep_openalex_journals(conn: sqlite3.Connection, since: str, max_per_source: int = 80) -> list[dict[str, Any]]:
    """Sweep all active curated journals with OpenAlex IDs from the DB `sources` table."""
    rows = conn.execute(
        "SELECT name, openalex_id FROM sources WHERE is_active = 1 AND openalex_id != '' AND kind = 'journal' ORDER BY name"
    ).fetchall()
    out: list[dict[str, Any]] = []
    # Batch OpenAlex source IDs with pipe `|` (up to 15 per call -> 5x faster than 75 serial calls!)
    batch_size = 15
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        sids = "|".join(r["openalex_id"] for r in batch)
        cursor = "*"
        fetched = 0
        while cursor and fetched < max_per_source * len(batch):
            q = {
                "filter": f"primary_location.source.id:{sids},from_publication_date:{since},type:article|review|preprint",
                "per-page": "200",
                "cursor": cursor,
                "select": OA_SELECT,
            }
            if OA_MAILTO:
                q["mailto"] = OA_MAILTO
            if OA_API_KEY:
                q["api_key"] = OA_API_KEY
            data = _http_get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(q))
            if not data or not data.get("results"):
                break
            for w in data["results"]:
                c = _oa_work_to_candidate(w, route="openalex-journal")
                if c and c["abstract"]:
                    out.append(c)
            fetched += len(data["results"])
            cursor = (data.get("meta") or {}).get("next_cursor")
            if len(data["results"]) < 200:
                break
            time.sleep(0.15)
    return out


def sweep_openalex_topics(conn: sqlite3.Connection, since: str, per_query: int = 20) -> list[dict[str, Any]]:
    """Sweep OpenAlex (all venues + bioRxiv/medRxiv) using seed queries dynamically from active `topics`."""
    topics = conn.execute("SELECT slug, name, seed_queries_json, tier FROM topics WHERE is_active = 1").fetchall()
    queries: list[str] = []
    for t in topics:
        if t["tier"] == "broader":
            continue
        sq = json.loads(t["seed_queries_json"] or "[]")
        if sq:
            queries.extend(sq[:4])
        else:
            # Automatically fall back to topic name if user created a topic with no explicit seed queries!
            queries.append(t["name"])

    # Deduplicate queries while preserving order
    queries = list(dict.fromkeys(q.strip() for q in queries if q.strip()))
    out: list[dict[str, Any]] = []
    preprint_sids = "|".join(PREPRINT_OA_SOURCES.values())

    for query in queries:
        for flt, route, pp in [
            (f"from_publication_date:{since},type:article|preprint|review", "openalex-topic", per_query),
            (f"primary_location.source.id:{preprint_sids},from_publication_date:{since}", "openalex-preprint", 15),
        ]:
            q = {
                "search": query,
                "filter": flt,
                "sort": "relevance_score:desc",
                "per-page": str(pp),
                "select": OA_SELECT,
            }
            if OA_MAILTO:
                q["mailto"] = OA_MAILTO
            if OA_API_KEY:
                q["api_key"] = OA_API_KEY
            data = _http_get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(q))
            if data:
                for w in data.get("results") or []:
                    c = _oa_work_to_candidate(w, route=route)
                    if c and c["abstract"]:
                        c["matched_query"] = query
                        out.append(c)
            time.sleep(0.12)
    return out


def _clean_html(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def sweep_arxiv_listings(cats: list[str] | None = None, include_replacements: bool = False) -> list[dict[str, Any]]:
    """Broad topic-agnostic recall from arXiv /list/<cat>/new pages (with abstracts)."""
    cats = cats or ARXIV_DEFAULT_CATS
    seen: dict[str, dict[str, Any]] = {}
    for cat in cats:
        page = _http_get_text(f"https://arxiv.org/list/{cat}/new?show=1000")
        if not page or len(page) < 2000:
            continue
        parts = re.split(r"<h3>(New submissions|Cross submissions|Replacement submissions)[^<]*</h3>", page)
        for i in range(1, len(parts), 2):
            sec = parts[i]
            if sec.startswith("Replacement") and not include_replacements:
                continue
            chunk = parts[i + 1]
            for m in re.finditer(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", chunk, re.S):
                dt, dd = m.group(1), m.group(2)
                idm = re.search(r'id="(\d{4}\.\d{4,5})"', dt) or re.search(r"/abs/(\d{4}\.\d{4,5})", dt)
                if not idm:
                    continue
                aid = idm.group(1)
                if aid in seen:
                    continue
                t = re.search(r"list-title[^>]*>(.*?)</div>", dd, re.S)
                title = _clean_html(t.group(1)).replace("Title:", "", 1).strip() if t else ""
                a = re.search(r"list-authors'?>(.*?)</div>", dd, re.S)
                authors = [_clean_html(x) for x in re.findall(r"<a [^>]*>(.*?)</a>", a.group(1), re.S)] if a else []
                c = re.search(r"list-comments[^>]*>(.*?)</div>", dd, re.S)
                comment = _clean_html(c.group(1)).replace("Comments:", "", 1).strip() if c else ""
                j = re.search(r"list-journal-ref[^>]*>(.*?)</div>", dd, re.S)
                jref = _clean_html(j.group(1)).replace("Journal-ref:", "", 1).strip() if j else ""
                p = re.search(r"<p class='mathjax'>(.*?)</p>", dd, re.S)
                abstract = _clean_html(p.group(1)) if p else ""
                if not title or not abstract:
                    continue
                seen[aid] = {
                    "title": title,
                    "authors": format_authors_preserving_last(authors),
                    "author_list": authors,
                    "senior_author": authors[-1] if authors else "",
                    "senior_author_role": "last" if authors else "",
                    "affiliation": "",
                    "last_institutions": [],
                    "venue": jref or "arXiv",
                    "pub_date": time.strftime("%Y-%m-%d"),
                    "doi": f"10.48550/arXiv.{aid}",
                    "arxiv_id": aid,
                    "biorxiv_id": "",
                    "pmid": "",
                    "url": f"https://arxiv.org/abs/{aid}",
                    "oa_pdf_url": f"https://arxiv.org/pdf/{aid}.pdf",
                    "abstract": abstract[:2500],
                    "comment": comment,
                    "route": "arxiv-listing",
                }
        time.sleep(0.4)
    return list(seen.values())


def lookup_metadata(identifier: str) -> dict[str, Any] | None:
    """Resolve a DOI, arXiv ID, or URL to normalized candidate metadata via OpenAlex / arXiv."""
    s = identifier.strip()
    # Extract arXiv ID
    arx = re.search(r"(?:arxiv\.org/(?:abs|pdf)/|arXiv:|^)(\d{4}\.\d{4,5})", s, re.I)
    if arx:
        aid = arx.group(1)
        xml_text = _http_get_text(f"https://export.arxiv.org/api/query?id_list={aid}")
        if xml_text and "<entry>" in xml_text:
            ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            root = ET.fromstring(xml_text)
            entry = root.find("a:entry", ns)
            if entry is not None:
                title = " ".join((entry.findtext("a:title", "", ns) or "").split())
                summary = " ".join((entry.findtext("a:summary", "", ns) or "").split())
                authors = [a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns)]
                pub = (entry.findtext("a:published", "", ns) or "")[:10]
                jref = entry.findtext("arxiv:journal_ref", "", ns) or "arXiv"
                return {
                    "title": title,
                    "authors": ", ".join(a for a in authors[:8] if a),
                    "author_list": [a for a in authors if a],
                    "venue": jref,
                    "pub_date": pub,
                    "doi": f"10.48550/arXiv.{aid}",
                    "arxiv_id": aid,
                    "url": f"https://arxiv.org/abs/{aid}",
                    "oa_pdf_url": f"https://arxiv.org/pdf/{aid}.pdf",
                    "abstract": summary[:2500],
                    "route": "lookup-arxiv",
                }
        # Fallback: OpenAlex by arXiv DOI
        s = f"10.48550/arXiv.{aid}"

    # Extract DOI
    doi_m = re.search(r"(10\.\d{4,9}/[^\s\"'<>]+)", s)
    if doi_m:
        doi = doi_m.group(1).rstrip(".,);]")
        q: dict[str, str] = {}
        if OA_MAILTO:
            q["mailto"] = OA_MAILTO
        if OA_API_KEY:
            q["api_key"] = OA_API_KEY
        qs = ("?" + urllib.parse.urlencode(q)) if q else ""
        url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(doi, safe='/')}{qs}"
        data = _http_get_json(url)
        if data and data.get("display_name"):
            return _oa_work_to_candidate(data, route="lookup-doi")

    # Extract PMCID / PMID via OpenAlex external ID lookup
    pmc_m = re.search(r"(?:pmc/articles/|pmcid[:\s]*)?(PMC\d{4,10})\b", s, re.I)
    if pmc_m:
        pmcid = pmc_m.group(1).upper()
        q = {}
        if OA_MAILTO:
            q["mailto"] = OA_MAILTO
        if OA_API_KEY:
            q["api_key"] = OA_API_KEY
        qs = ("?" + urllib.parse.urlencode(q)) if q else ""
        data = _http_get_json(f"https://api.openalex.org/works/pmcid:{pmcid}{qs}")
        if data and data.get("display_name"):
            return _oa_work_to_candidate(data, route="lookup-pmcid")

    pmid_m = re.search(r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|pmid[:\s]*)(\d{4,10})\b", s, re.I)
    if not pmid_m and s.isdigit() and 4 <= len(s) <= 10:
        pmid_m = re.match(r"^(\d{4,10})$", s)
    if pmid_m:
        pmid = pmid_m.group(1)
        q = {}
        if OA_MAILTO:
            q["mailto"] = OA_MAILTO
        if OA_API_KEY:
            q["api_key"] = OA_API_KEY
        qs = ("?" + urllib.parse.urlencode(q)) if q else ""
        data = _http_get_json(f"https://api.openalex.org/works/pmid:{pmid}{qs}")
        if data and data.get("display_name"):
            return _oa_work_to_candidate(data, route="lookup-pmid")

    # Fallback: OpenAlex title search
    q = {"search": s[:200], "per-page": "3", "select": OA_SELECT}
    if OA_MAILTO:
        q["mailto"] = OA_MAILTO
    if OA_API_KEY:
        q["api_key"] = OA_API_KEY
    data = _http_get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(q))
    if data and data.get("results"):
        return _oa_work_to_candidate(data["results"][0], route="lookup-title")
    return None
