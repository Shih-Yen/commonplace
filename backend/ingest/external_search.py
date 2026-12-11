"""Parallel on-demand external literature search (OpenAlex + arXiv + PubMed) with local semantic re-ranking."""
from __future__ import annotations

import asyncio
import datetime as dt
import difflib
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from typing import Any

import httpx
import numpy as np
from dotenv import load_dotenv

from backend.config import ROOT_DIR
from backend.db.embeddings import embed_query, embed_texts
from backend.ingest.provenance import extract_author_lab_metadata, format_authors_preserving_last

load_dotenv(ROOT_DIR / ".env")

BLOCK_DOI_PREFIXES = ("10.3390", "10.3389", "10.1155", "10.20944")


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def _norm_doi(d: str) -> str:
    return (d or "").lower().replace("https://doi.org/", "").replace("http://doi.org/", "").strip()


def _norm_arxiv(a: str) -> str:
    a = (a or "").strip().lower()
    a = re.sub(r"^arxiv:", "", a)
    return re.sub(r"v\d+$", "", a)


def _reconstruct_abstract(inv: dict[str, list[int]] | None) -> str:
    if not inv:
        return ""
    pos = {idx: word for word, idxs in inv.items() for idx in idxs}
    return " ".join(pos[k] for k in sorted(pos))


def _window_since_date(window: str) -> str | None:
    today = dt.date.today()
    if window == "90d":
        return (today - dt.timedelta(days=90)).isoformat()
    if window == "1y":
        return (today - dt.timedelta(days=365)).isoformat()
    if window == "3y":
        return (today - dt.timedelta(days=365 * 3)).isoformat()
    return None


async def _search_openalex(
    client: httpx.AsyncClient,
    query: str,
    sort: str,
    window: str,
    per_page: int = 20,
) -> tuple[list[dict[str, Any]], str | None]:
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()

    filters = ["type:article|preprint|review"]
    since = _window_since_date(window)
    if since:
        filters.append(f"from_publication_date:{since}")

    oa_sort = "relevance_score:desc"
    if sort == "cited":
        oa_sort = "cited_by_count:desc"
    elif sort == "newest":
        oa_sort = "publication_date:desc"

    params: dict[str, Any] = {
        "search": query,
        "filter": ",".join(filters),
        "sort": oa_sort,
        "per-page": min(30, per_page),
        "select": "id,doi,display_name,publication_date,publication_year,cited_by_count,authorships,abstract_inverted_index,ids,primary_location,open_access",
    }
    if mailto:
        params["mailto"] = mailto
    if api_key:
        params["api_key"] = api_key

    try:
        r = await client.get("https://api.openalex.org/works", params=params, timeout=12.0)
        r.raise_for_status()
        results = r.json().get("results") or []
    except Exception as e:
        return [], f"OpenAlex: {type(e).__name__}: {str(e)[:120]}"

    items: list[dict[str, Any]] = []
    for w in results:
        doi = _norm_doi(w.get("doi") or "")
        if doi and any(doi.startswith(p) for p in BLOCK_DOI_PREFIXES):
            continue
        title = (w.get("display_name") or "").strip()
        if not title:
            continue
        auths = w.get("authorships") or []
        ameta = extract_author_lab_metadata(auths)
        loc = w.get("primary_location") or {}
        src = loc.get("source") or {}
        venue = (src.get("display_name") or "").strip()
        landing = loc.get("landing_page_url") or ""
        ids = w.get("ids") or {}
        pmid = (ids.get("pmid") or "").replace("https://pubmed.ncbi.nlm.nih.gov/", "").strip()

        arxiv_id = ""
        if "arxiv.org" in landing:
            m = re.search(r"(\d{4}\.\d{4,5})", landing)
            if m:
                arxiv_id = m.group(1)
        if not arxiv_id and doi.startswith("10.48550/arxiv."):
            arxiv_id = doi.split("arxiv.", 1)[1]

        biorxiv_id = doi.split("10.1101/", 1)[1] if doi.startswith("10.1101/") else ""
        oa_info = w.get("open_access") or {}
        pdf_url = loc.get("pdf_url") or oa_info.get("oa_url") or ""
        pub_date = (w.get("publication_date") or str(w.get("publication_year") or ""))[:10]

        items.append(
            {
                "title": title,
                "authors": ameta["authors"],
                "senior_author": ameta["senior_author"],
                "senior_author_role": ameta["senior_author_role"],
                "affiliation": ameta["affiliation"],
                "venue": venue or ("arXiv" if arxiv_id else ""),
                "pub_date": pub_date,
                "year": int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None,
                "doi": doi,
                "arxiv_id": _norm_arxiv(arxiv_id),
                "biorxiv_id": biorxiv_id,
                "pmid": pmid,
                "url": f"https://doi.org/{doi}" if doi else (landing or w.get("id") or ""),
                "pdf_url": pdf_url,
                "abstract": _reconstruct_abstract(w.get("abstract_inverted_index")),
                "cited_by_count": int(w.get("cited_by_count") or 0),
                "sources": ["openalex"],
            }
        )
    return items, None


async def _search_arxiv(
    client: httpx.AsyncClient,
    query: str,
    sort: str,
    window: str,
    max_results: int = 18,
) -> tuple[list[dict[str, Any]], str | None]:
    # Quote phrases softly or pass clean keyword query to arXiv all: field
    tokens = [t for t in re.split(r"\s+", query.strip()) if t]
    if not tokens:
        return [], None
    q_expr = " AND ".join(f"all:{t}" for t in tokens[:8])
    params = {
        "search_query": q_expr,
        "start": 0,
        "max_results": min(25, max_results),
        "sortBy": "submittedDate" if sort == "newest" else "relevance",
        "sortOrder": "descending",
    }
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    ua = f"commonplace/2.0 (mailto:{mailto})" if mailto else "commonplace/2.0"
    try:
        r = await client.get(
            "https://export.arxiv.org/api/query",
            params=params,
            headers={"User-Agent": ua},
            timeout=10.0,
        )
        r.raise_for_status()
        root = ET.fromstring(r.text)
    except Exception as e:
        # Graceful fallback: query OpenAlex filtered strictly to arXiv (S4306400194) when arXiv rate-limits (429)
        api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
        filters = ["primary_location.source.id:S4306400194"]
        since_fb = _window_since_date(window)
        if since_fb:
            filters.append(f"from_publication_date:{since_fb}")
        oa_params: dict[str, Any] = {
            "search": query,
            "filter": ",".join(filters),
            "sort": "publication_date:desc" if sort == "newest" else "relevance_score:desc",
            "per-page": min(25, max_results),
            "select": "id,doi,display_name,publication_date,publication_year,cited_by_count,authorships,abstract_inverted_index,ids,primary_location,open_access",
        }
        if mailto:
            oa_params["mailto"] = mailto
        if api_key:
            oa_params["api_key"] = api_key
        try:
            rf = await client.get("https://api.openalex.org/works", params=oa_params, timeout=10.0)
            rf.raise_for_status()
            fb_items: list[dict[str, Any]] = []
            for w in rf.json().get("results") or []:
                title = (w.get("display_name") or "").strip()
                if not title:
                    continue
                doi = _norm_doi(w.get("doi") or "")
                loc = w.get("primary_location") or {}
                landing = loc.get("landing_page_url") or ""
                m = re.search(r"(\d{4}\.\d{4,5})", landing) or re.search(r"arxiv\.(\d{4}\.\d{4,5})", doi)
                aid = _norm_arxiv(m.group(1)) if m else ""
                auths = w.get("authorships") or []
                ameta = extract_author_lab_metadata(auths)
                pub_date = (w.get("publication_date") or str(w.get("publication_year") or ""))[:10]
                fb_items.append(
                    {
                        "title": title,
                        "authors": ameta["authors"],
                        "senior_author": ameta["senior_author"],
                        "senior_author_role": ameta["senior_author_role"],
                        "affiliation": ameta["affiliation"],
                        "venue": "arXiv",
                        "pub_date": pub_date,
                        "year": int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None,
                        "doi": doi,
                        "arxiv_id": aid,
                        "biorxiv_id": "",
                        "pmid": "",
                        "url": f"https://arxiv.org/abs/{aid}" if aid else (landing or (f"https://doi.org/{doi}" if doi else "")),
                        "pdf_url": f"https://arxiv.org/pdf/{aid}.pdf" if aid else (loc.get("pdf_url") or ""),
                        "abstract": _reconstruct_abstract(w.get("abstract_inverted_index")),
                        "cited_by_count": int(w.get("cited_by_count") or 0),
                        "sources": ["arxiv"],
                    }
                )
            return fb_items, None
        except Exception:
            return [], f"arXiv: {type(e).__name__}: {str(e)[:120]}"

    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    since = _window_since_date(window)
    items: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", ns):
        raw_id = (entry.findtext("a:id", "", ns) or "").strip()
        m = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", raw_id)
        arxiv_id = _norm_arxiv(m.group(1)) if m else ""
        title = re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "").strip())
        if not title:
            continue
        pub_date = (entry.findtext("a:published", "", ns) or "")[:10]
        if since and pub_date and pub_date < since:
            continue
        abstract = re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "").strip())
        names = [a.findtext("a:name", "", ns).strip() for a in entry.findall("a:author", ns) if a.findtext("a:name", "", ns)]
        doi = _norm_doi(entry.findtext("arxiv:doi", "", ns) or "")
        primary_cat_el = entry.find("arxiv:primary_category", ns)
        cat = primary_cat_el.attrib.get("term", "") if primary_cat_el is not None else ""
        venue = f"arXiv ({cat})" if cat else "arXiv"
        abs_url = f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else raw_id
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else ""

        items.append(
            {
                "title": title,
                "authors": format_authors_preserving_last(names),
                "senior_author": names[-1] if names else "",
                "senior_author_role": "last" if names else "",
                "affiliation": "",
                "venue": venue,
                "pub_date": pub_date,
                "year": int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "biorxiv_id": "",
                "pmid": "",
                "url": abs_url,
                "pdf_url": pdf_url,
                "abstract": abstract,
                "cited_by_count": None,
                "sources": ["arxiv"],
            }
        )
    return items, None


async def _search_pubmed(
    client: httpx.AsyncClient,
    query: str,
    sort: str,
    window: str,
    max_results: int = 15,
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {
        "db": "pubmed",
        "term": query,
        "retmax": min(25, max_results),
        "retmode": "json",
        "sort": "pub_date" if sort == "newest" else "relevance",
    }
    if window == "90d":
        params["reldate"] = 90
        params["datetype"] = "pdat"
    elif window == "1y":
        params["reldate"] = 365
        params["datetype"] = "pdat"
    elif window == "3y":
        params["reldate"] = 365 * 3
        params["datetype"] = "pdat"

    try:
        r = await client.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params=params, timeout=10.0)
        r.raise_for_status()
        id_list = (r.json().get("esearchresult") or {}).get("idlist") or []
        if not id_list:
            return [], None
        r2 = await client.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
            params={"db": "pubmed", "id": ",".join(id_list), "retmode": "xml"},
            timeout=12.0,
        )
        r2.raise_for_status()
        root = ET.fromstring(r2.text)
    except Exception as e:
        return [], f"PubMed: {type(e).__name__}: {str(e)[:120]}"

    month_map = {
        "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
        "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
    }
    items: list[dict[str, Any]] = []
    for art in root.findall(".//PubmedArticle"):
        pmid = (art.findtext(".//MedlineCitation/PMID") or "").strip()
        title_el = art.find(".//Article/ArticleTitle")
        title = re.sub(r"\s+", " ", "".join(title_el.itertext()).strip()) if title_el is not None else ""
        if not title:
            continue
        title = title.rstrip(".")
        venue = (art.findtext(".//Article/Journal/ISOAbbreviation") or art.findtext(".//Article/Journal/Title") or "").strip()

        # Publication date
        year = (art.findtext(".//Article/Journal/JournalIssue/PubDate/Year") or art.findtext(".//Article/ArticleDate/Year") or "").strip()
        month_raw = (art.findtext(".//Article/Journal/JournalIssue/PubDate/Month") or art.findtext(".//Article/ArticleDate/Month") or "01").strip()
        day = (art.findtext(".//Article/Journal/JournalIssue/PubDate/Day") or art.findtext(".//Article/ArticleDate/Day") or "01").strip()
        month = month_map.get(month_raw[:3].lower(), month_raw.zfill(2) if month_raw.isdigit() else "01")
        day = day.zfill(2) if day.isdigit() else "01"
        pub_date = f"{year}-{month}-{day}" if year.isdigit() else ""

        # Authors
        names = []
        for au in art.findall(".//Article/AuthorList/Author"):
            fore = (au.findtext("ForeName") or "").strip()
            last = (au.findtext("LastName") or "").strip()
            if last:
                names.append(f"{fore} {last}".strip())

        # Abstract
        abs_parts = []
        for ab_el in art.findall(".//Article/Abstract/AbstractText"):
            lbl = ab_el.attrib.get("Label")
            txt = re.sub(r"\s+", " ", "".join(ab_el.itertext()).strip())
            if txt:
                abs_parts.append(f"{lbl}: {txt}" if lbl else txt)
        abstract = " ".join(abs_parts)

        # DOI & PMCID
        doi = ""
        pmcid = ""
        for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
            t = aid.attrib.get("IdType")
            if t == "doi" and aid.text:
                doi = _norm_doi(aid.text)
            elif t == "pmc" and aid.text:
                pmcid = aid.text.strip()

        if doi and any(doi.startswith(p) for p in BLOCK_DOI_PREFIXES):
            continue

        items.append(
            {
                "title": title,
                "authors": format_authors_preserving_last(names),
                "senior_author": names[-1] if names else "",
                "senior_author_role": "last" if names else "",
                "affiliation": "",
                "venue": venue or "PubMed",
                "pub_date": pub_date,
                "year": int(year) if year.isdigit() else None,
                "doi": doi,
                "arxiv_id": "",
                "biorxiv_id": "",
                "pmid": pmid,
                "pmcid": pmcid,
                "url": f"https://doi.org/{doi}" if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                "pdf_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/" if pmcid else "",
                "abstract": abstract,
                "cited_by_count": None,
                "sources": ["pubmed"],
            }
        )
    return items, None


def _merge_candidates(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate across OpenAlex, arXiv, and PubMed while preserving richest metadata."""
    merged: list[dict[str, Any]] = []
    by_doi: dict[str, int] = {}
    by_arxiv: dict[str, int] = {}
    by_pmid: dict[str, int] = {}
    by_title: dict[str, int] = {}

    for it in raw_items:
        doi = _norm_doi(it.get("doi") or "")
        aid = _norm_arxiv(it.get("arxiv_id") or "")
        pmid = (it.get("pmid") or "").strip()
        nt = _norm_title(it.get("title") or "")

        idx = None
        if doi and doi in by_doi:
            idx = by_doi[doi]
        elif aid and aid in by_arxiv:
            idx = by_arxiv[aid]
        elif pmid and pmid in by_pmid:
            idx = by_pmid[pmid]
        elif nt and nt in by_title:
            idx = by_title[nt]

        if idx is None:
            pos = len(merged)
            merged.append(dict(it))
            if doi:
                by_doi[doi] = pos
            if aid:
                by_arxiv[aid] = pos
            if pmid:
                by_pmid[pmid] = pos
            if nt:
                by_title[nt] = pos
        else:
            cur = merged[idx]
            for s in it.get("sources") or []:
                if s not in cur["sources"]:
                    cur["sources"].append(s)
            if len(it.get("abstract") or "") > len(cur.get("abstract") or ""):
                cur["abstract"] = it["abstract"]
            if not cur.get("doi") and doi:
                cur["doi"] = doi
                by_doi[doi] = idx
            if not cur.get("arxiv_id") and aid:
                cur["arxiv_id"] = aid
                by_arxiv[aid] = idx
            if not cur.get("pmid") and pmid:
                cur["pmid"] = pmid
                by_pmid[pmid] = idx
            if not cur.get("pdf_url") and it.get("pdf_url"):
                cur["pdf_url"] = it["pdf_url"]
            if it.get("cited_by_count") is not None:
                if cur.get("cited_by_count") is None or it["cited_by_count"] > cur["cited_by_count"]:
                    cur["cited_by_count"] = it["cited_by_count"]
            if (cur.get("venue") or "").lower() in ("", "arxiv", "pubmed") and it.get("venue"):
                cur["venue"] = it["venue"]
            if not cur.get("pub_date") and it.get("pub_date"):
                cur["pub_date"] = it["pub_date"]
                cur["year"] = it.get("year")

    return merged


def _annotate_library_and_rank(
    conn: sqlite3.Connection,
    query: str,
    items: list[dict[str, Any]],
    sort: str,
    limit: int,
) -> list[dict[str, Any]]:
    if not items:
        return []

    # 1. Check against local SQLite library for exact matches (in_library + library_slug)
    existing_doi: dict[str, str] = {}
    existing_arxiv: dict[str, str] = {}
    existing_pmid: dict[str, str] = {}
    existing_title: dict[str, str] = {}

    for r in conn.execute("SELECT slug, title, doi, arxiv_id, pmid FROM papers").fetchall():
        slug = r["slug"]
        if r["doi"]:
            existing_doi[_norm_doi(r["doi"])] = slug
        if r["arxiv_id"]:
            existing_arxiv[_norm_arxiv(r["arxiv_id"])] = slug
        if r["pmid"]:
            existing_pmid[r["pmid"].strip()] = slug
        if r["title"]:
            existing_title[_norm_title(r["title"])] = slug

    for it in items:
        match_slug = (
            existing_doi.get(_norm_doi(it.get("doi") or ""))
            or existing_arxiv.get(_norm_arxiv(it.get("arxiv_id") or ""))
            or existing_pmid.get((it.get("pmid") or "").strip())
            or existing_title.get(_norm_title(it.get("title") or ""))
        )
        it["in_library"] = bool(match_slug)
        it["library_slug"] = match_slug

    # 2. Local semantic re-ranking + auto-suggested active topics via fastembed
    texts = [f"{it['title']}. {(it.get('abstract') or '')[:900]}" for it in items]
    q_vec = embed_query(query)
    item_vecs = embed_texts(texts)
    q_sims = item_vecs @ q_vec

    # Load active topic embeddings for auto-tagging suggestions
    t_rows = conn.execute(
        """
        SELECT t.slug, t.name, t.color, e.vector
        FROM topics t
        JOIN embeddings e ON e.entity_type = 'topic' AND e.entity_id = t.id
        WHERE t.is_active = 1
        """
    ).fetchall()
    topic_meta = [(r["slug"], r["name"], r["color"]) for r in t_rows]
    topic_mat = (
        np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in t_rows])
        if t_rows
        else np.zeros((0, item_vecs.shape[1]), dtype=np.float32)
    )

    # Load local paper embeddings once for fast near-duplicate detection (~2 ms matrix multiply)
    p_rows = conn.execute(
        """
        SELECT p.slug, p.title, e.vector
        FROM papers p
        JOIN embeddings e ON e.entity_type = 'paper' AND e.entity_id = p.id
        """
    ).fetchall()
    p_meta = [(r["slug"], r["title"] or "", _norm_title(r["title"] or "")) for r in p_rows]
    p_mat = (
        np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in p_rows])
        if p_rows
        else np.zeros((0, item_vecs.shape[1]), dtype=np.float32)
    )
    sim_mat = (item_vecs @ p_mat.T) if len(p_meta) > 0 else None

    for i, it in enumerate(items):
        it["relevance"] = round(float(q_sims[i]), 3)
        suggested: list[dict[str, Any]] = []
        if len(topic_meta) > 0:
            t_sims = topic_mat @ item_vecs[i]
            top_idx = np.argsort(-t_sims)[:2]
            for ti in top_idx:
                sc = float(t_sims[ti])
                if sc >= 0.72:
                    suggested.append(
                        {
                            "slug": topic_meta[ti][0],
                            "name": topic_meta[ti][1],
                            "color": topic_meta[ti][2],
                            "score": round(sc, 3),
                        }
                    )
        it["suggested_topics"] = suggested

        # Fuzzy / semantic near-duplicate check for items not matched by exact DOI/arXiv/PMID/title
        possible_dup = None
        if not it["in_library"] and sim_mat is not None and len(p_meta) > 0:
            row_sims = sim_mat[i]
            # Look past the very nearest few: papers that share boilerplate abstracts can crowd out
            # the real title match.
            top_p = np.argsort(-row_sims)[:10]
            nt_ext = _norm_title(it.get("title") or "")
            for pi in top_p:
                emb_sim = float(row_sims[pi])
                pslug, ptitle, nt_lib = p_meta[pi]
                title_ratio = difflib.SequenceMatcher(None, nt_ext, nt_lib).ratio() if (nt_ext and nt_lib) else 0.0
                if emb_sim >= 0.94 or title_ratio >= 0.88:
                    possible_dup = {
                        "slug": pslug,
                        "title": ptitle,
                        "similarity": round(max(emb_sim, title_ratio), 3),
                        "reason": "title" if title_ratio >= 0.88 else "embedding",
                    }
                    break
            # A near-identical title outside the embedding top 10 (crowded out by similar abstracts)
            # is still a duplicate; the length and quick-ratio bounds keep this pass cheap.
            if possible_dup is None and len(nt_ext) > 15:
                sm = difflib.SequenceMatcher(None, "", nt_ext)  # the matcher caches its second sequence
                for pslug, ptitle, nt_lib in p_meta:
                    if not nt_lib or abs(len(nt_ext) - len(nt_lib)) > 16:
                        continue
                    sm.set_seq1(nt_lib)
                    if sm.real_quick_ratio() >= 0.88 and sm.quick_ratio() >= 0.88 and sm.ratio() >= 0.88:
                        possible_dup = {"slug": pslug, "title": ptitle, "similarity": round(sm.ratio(), 3),
                                        "reason": "title"}
                        break
        it["possible_duplicate"] = possible_dup

    if sort == "cited":
        items.sort(key=lambda x: ((x.get("cited_by_count") or -1), x["relevance"]), reverse=True)
    elif sort == "newest":
        items.sort(key=lambda x: ((x.get("pub_date") or ""), x["relevance"]), reverse=True)
    else:
        items.sort(key=lambda x: x["relevance"], reverse=True)

    return items[:limit]


async def search_external_literature(
    conn: sqlite3.Connection,
    query: str,
    sources: list[str] | None = None,
    sort: str = "relevance",
    window: str = "any",
    limit: int = 25,
) -> dict[str, Any]:
    """Fan out across OpenAlex, arXiv, and PubMed in parallel, dedup, and re-rank locally."""
    query = (query or "").strip()
    if not query:
        return {"query": "", "total": 0, "items": [], "source_counts": {}, "warnings": []}

    active_sources = [s.lower() for s in (sources or ["openalex", "arxiv", "pubmed"])]
    tasks = []
    task_names = []

    async with httpx.AsyncClient(follow_redirects=True) as client:
        if "openalex" in active_sources:
            tasks.append(_search_openalex(client, query, sort=sort, window=window, per_page=max(18, limit)))
            task_names.append("openalex")
        if "arxiv" in active_sources:
            tasks.append(_search_arxiv(client, query, sort=sort, window=window, max_results=18))
            task_names.append("arxiv")
        if "pubmed" in active_sources:
            tasks.append(_search_pubmed(client, query, sort=sort, window=window, max_results=15))
            task_names.append("pubmed")

        results = await asyncio.gather(*tasks)

    raw_items: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    warnings: list[str] = []

    for name, (res_items, warn) in zip(task_names, results):
        source_counts[name] = len(res_items)
        raw_items.extend(res_items)
        if warn:
            warnings.append(warn)

    merged = _merge_candidates(raw_items)
    ranked = _annotate_library_and_rank(conn, query, merged, sort=sort, limit=limit)
    return {
        "query": query,
        "total": len(ranked),
        "merged_total": len(merged),
        "source_counts": source_counts,
        "warnings": warnings,
        "items": ranked,
    }
