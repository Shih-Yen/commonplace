"""Phase 2: Per-topic PI / Lab Hall-of-Fame discovery, pinned-author recall, and Lab Pivot Radar.

Canonicalizes all researchers by exact OpenAlex Author ID (A...) to eliminate author-name
fragmentation and common-name collisions.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sqlite3
import time
from collections import defaultdict
from typing import Any

import httpx
import numpy as np
from dotenv import load_dotenv

from backend.config import ROOT_DIR
from backend.db.embeddings import embed_query, embed_texts, load_embedding_matrix
from backend.ingest.provenance import _clean_institution_name, classify_venue_tier
from backend.ingest.ranker import deduplicate_candidates
from backend.ingest.sources import _oa_work_to_candidate, _reconstruct_abstract

load_dotenv(ROOT_DIR / ".env")

CAUTION_DOI_PREFIXES = ("10.3390/", "10.3389/", "10.1155/", "10.20944/", "10.7759/", "10.1038/s41598-")
CONF_ABSTRACT_PREFIX_RE = re.compile(r"^(?:\d+[A-Z]{1,4}|[A-Z]{1,4}\d{2,5}|Abstract\s+\d+|P\d{2,4})\b")
OA_WORK_SELECT = (
    "id,doi,display_name,publication_date,publication_year,cited_by_count,type,"
    "authorships,abstract_inverted_index,ids,primary_location,open_access"
)


def _oa_params(extra: dict[str, Any]) -> dict[str, Any]:
    params = dict(extra)
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if mailto:
        params["mailto"] = mailto
    if api_key:
        params["api_key"] = api_key
    return params


def _short_aid(raw_id: str) -> str:
    return (raw_id or "").strip().split("/")[-1]


def _is_caution_work(w: dict[str, Any]) -> bool:
    doi = (w.get("doi") or "").replace("https://doi.org/", "").replace("http://doi.org/", "").lower().strip()
    if doi and any(doi.startswith(p) for p in CAUTION_DOI_PREFIXES):
        return True
    loc = w.get("primary_location") or {}
    venue = ((loc.get("source") or {}).get("display_name") or "").strip()
    vt = classify_venue_tier(venue=venue, doi=doi)
    return vt["source_type"] == "caution_venue"


def _author_position_roles(authorships: list[dict[str, Any]]) -> list[tuple[str, str, str, list[str]]]:
    """Return list of (author_id, display_name, role, institutions) for key positions on a paper.

    role in {'corresponding', 'last', 'co_senior', 'first', 'middle'}.
    """
    n = len(authorships)
    out: list[tuple[str, str, str, list[str]]] = []
    for idx, au in enumerate(authorships):
        aobj = au.get("author") or {}
        aid = _short_aid(aobj.get("id") or "")
        name = (aobj.get("display_name") or "").strip()
        if not aid or not aid.startswith("A") or not name:
            continue
        insts = [
            _clean_institution_name(i.get("display_name") or "")
            for i in (au.get("institutions") or [])
            if i.get("display_name")
        ]
        insts = [i for i in insts if i]

        is_corr = bool(au.get("is_corresponding"))
        if is_corr and (idx >= max(0, n - 3) or n <= 3):
            role = "corresponding"
        elif idx == n - 1:
            role = "last"
        elif n >= 5 and idx == n - 2:
            role = "co_senior"
        elif idx == 0:
            role = "first"
        elif is_corr:
            role = "corresponding"
        else:
            role = "middle"
        out.append((aid, name, role, insts))
    return out


CORE_STOPWORDS = {
    "and", "for", "the", "with", "from", "via", "into", "using", "based", "toward", "towards",
    "models", "model", "ai", "ml", "llm", "llms", "clinical", "medical", "medicine", "health",
    "biomedical", "imaging", "images", "image", "data", "learning", "research", "science",
    "foundation", "multimodal", "hypothesis", "methods", "theory", "deployment", "evaluation",
    "governance", "broader", "frontier", "policy", "funding", "meta", "core", "active",
    "systems", "system", "architectures", "architecture", "generative", "analysis",
}


def _extract_core_tokens(topic_name: str) -> list[str]:
    """Extract distinctive stems from a topic's name to prevent broad application tails hijacking OpenAlex search."""
    raw = re.findall(r"[a-z0-9]+", (topic_name or "").lower())
    out: list[str] = []
    for tok in raw:
        if len(tok) < 4 or tok in CORE_STOPWORDS:
            continue
        if tok not in out:
            out.append(tok)
    return out


def discover_topic_labs(
    conn: sqlite3.Connection,
    field_queries: list[str],
    local_paper_ids: list[int] | None = None,
    local_sql_where: str = "",
    topic_anchor_vec: np.ndarray | None = None,
    topic_name: str = "",
    min_field_sim: float = 0.72,
    since_year: int = 2022,
    top_pis: int = 20,
    top_rising: int = 8,
) -> dict[str, Any]:
    """Hybrid Hall-of-Fame discovery combining Local Library taste + embedding-gated OpenAlex Field Authority."""
    # --- 1. Local Library Signal ---
    if local_paper_ids is not None:
        if local_paper_ids:
            ph = ",".join("?" for _ in local_paper_ids)
            local_rows = conn.execute(
                f"""
                SELECT id, slug, title, doi, arxiv_id, is_starred, confidence, pub_date
                FROM papers
                WHERE id IN ({ph}) AND (doi != '' OR arxiv_id != '')
                """,
                local_paper_ids,
            ).fetchall()
        else:
            local_rows = []
    elif local_sql_where:
        local_rows = conn.execute(
            f"""
            SELECT id, slug, title, doi, arxiv_id, is_starred, confidence, pub_date
            FROM papers
            WHERE ({local_sql_where}) AND (doi != '' OR arxiv_id != '')
            """
        ).fetchall()
    else:
        local_rows = []

    doi_to_local: dict[str, dict[str, Any]] = {}
    for r in local_rows:
        d = (r["doi"] or "").replace("https://doi.org/", "").replace("http://doi.org/", "").strip().lower()
        if not d and r["arxiv_id"]:
            aid = re.sub(r"v\d+$", "", (r["arxiv_id"] or "").replace("arXiv:", "").strip())
            if aid:
                d = f"10.48550/arxiv.{aid.lower()}"
        if d:
            doi_to_local[d] = dict(r)

    works_by_wid: dict[str, dict[str, Any]] = {}
    local_wids: set[str] = set()
    oa_only_wids: list[str] = []

    with httpx.Client(timeout=18.0) as client:
        # Batch-resolve local papers into exact OpenAlex works (cap at 280 most relevant/recent if huge topic)
        doi_list = list(doi_to_local.keys())[:280]
        for i in range(0, len(doi_list), 35):
            batch = doi_list[i : i + 35]
            flt = "|".join(f"https://doi.org/{d}" for d in batch)
            try:
                resp = client.get(
                    "https://api.openalex.org/works",
                    params=_oa_params({"filter": f"doi:{flt}", "per-page": 50, "select": OA_WORK_SELECT}),
                )
                if resp.status_code != 200:
                    continue
                for w in resp.json().get("results") or []:
                    wid = _short_aid(w.get("id") or "")
                    if not wid or _is_caution_work(w):
                        continue
                    wd = (w.get("doi") or "").replace("https://doi.org/", "").replace("http://doi.org/", "").strip().lower()
                    w["_local"] = doi_to_local.get(wd)
                    works_by_wid[wid] = w
                    local_wids.add(wid)
            except Exception:
                continue

        # --- 2. OpenAlex Field-Authority Scan (Top-Cited 2022+ AND Recent 2025+) ---
        for q in field_queries[:5]:
            for flt, sort_by, per_page in [
                (f"from_publication_date:{since_year}-01-01,type:article|preprint|review", "cited_by_count:desc", 50),
                ("from_publication_date:2025-01-01,type:article|preprint|review", "cited_by_count:desc", 40),
                ("from_publication_date:2025-06-01,type:article|preprint|review", "relevance_score:desc", 35),
            ]:
                try:
                    resp = client.get(
                        "https://api.openalex.org/works",
                        params=_oa_params(
                            {
                                "search": q,
                                "filter": flt,
                                "sort": sort_by,
                                "per-page": per_page,
                                "select": OA_WORK_SELECT,
                            }
                        ),
                    )
                    if resp.status_code != 200:
                        continue
                    for w in resp.json().get("results") or []:
                        wid = _short_aid(w.get("id") or "")
                        if not wid or _is_caution_work(w):
                            continue
                        if wid not in works_by_wid:
                            works_by_wid[wid] = w
                            oa_only_wids.append(wid)
                        works_by_wid[wid]["_in_field_scan"] = True
                except Exception:
                    continue
                time.sleep(0.08)

        # --- 2b. Dual Core-Anchor Relevance Gate on OpenAlex-only works ---
        # Prevents broad application tails (e.g., "...and applications in cancer pathology") from
        # pulling unrelated mega-cited clinical/pathology papers into niche topics like Weight-Space Programming.
        filtered_out_drift = 0
        if oa_only_wids and (topic_anchor_vec is not None or field_queries or topic_name):
            anchor = topic_anchor_vec if topic_anchor_vec is not None else embed_query(" ; ".join(field_queries[:5]))
            name_anchor = embed_query(topic_name) if topic_name else None
            core_tokens = _extract_core_tokens(topic_name)
            is_niche = bool(topic_name) and (len(local_rows) < 80)

            texts = []
            for wid in oa_only_wids:
                w = works_by_wid[wid]
                ab = _reconstruct_abstract(w.get("abstract_inverted_index"))[:500]
                texts.append(f"{w.get('display_name') or ''}. {ab}")
            vecs = embed_texts(texts)
            sims = vecs @ anchor
            name_sims = (vecs @ name_anchor) if name_anchor is not None else sims

            for wid, txt, sc, nsc in zip(oa_only_wids, texts, sims, name_sims):
                t_low = txt.lower()
                # Check if at least one distinctive core stem from topic_name appears in title/abstract
                has_core_tok = (not core_tokens) or any(tok[:6] in t_low for tok in core_tokens)
                keep = float(sc) >= min_field_sim
                if keep and is_niche:
                    # For focused/niche topics, require BOTH topic-name proximity OR explicit core token
                    keep = (has_core_tok and float(nsc) >= 0.70) or float(nsc) >= 0.80
                elif keep and name_anchor is not None:
                    keep = has_core_tok or float(nsc) >= 0.75
                if not keep:
                    works_by_wid.pop(wid, None)
                    filtered_out_drift += 1

        # --- 3. Aggregate by OpenAlex Author ID ---
        stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "author_id": "",
                "name": "",
                "affiliations": defaultdict(int),
                "total_works": 0,
                "senior_works": 0.0,
                "strict_senior_works": 0,
                "first_works": 0,
                "senior_cites": 0,
                "first_cites": 0,
                "recent_senior_works": 0.0,
                "local_count": 0,
                "local_starred": 0,
                "local_score": 0.0,
                "signature_papers": [],
                "first_signature_papers": [],
            }
        )

        for wid, w in works_by_wid.items():
            auths = w.get("authorships") or []
            if not auths or len(auths) > 80:
                continue
            cites = int(w.get("cited_by_count") or 0)
            year = int(w.get("publication_year") or 0)
            title = (w.get("display_name") or "").strip()
            loc = w.get("primary_location") or {}
            venue = ((loc.get("source") or {}).get("display_name") or "").strip() or "arXiv"
            local_meta = w.get("_local")
            is_recent = year >= 2025

            for aid, name, role, insts in _author_position_roles(auths):
                if role == "middle":
                    continue
                st = stats[aid]
                st["author_id"] = aid
                if len(name) > len(st["name"]):
                    st["name"] = name
                for ins in insts:
                    st["affiliations"][ins] += 1
                st["total_works"] += 1

                if role in ("corresponding", "last", "co_senior"):
                    wt = 1.0 if role in ("corresponding", "last") else 0.6
                    st["senior_works"] += wt
                    if role in ("corresponding", "last"):
                        st["strict_senior_works"] += 1
                    st["senior_cites"] += int(cites * wt)
                    if is_recent:
                        st["recent_senior_works"] += wt
                    if local_meta:
                        st["local_count"] += 1
                        if local_meta.get("is_starred"):
                            st["local_starred"] += 1
                        lwt = 1.0 + (1.5 if local_meta.get("is_starred") else 0.0) + (
                            0.75 if local_meta.get("confidence") == "high" else 0.0
                        )
                        st["local_score"] += lwt * wt
                    st["signature_papers"].append(
                        {"title": title, "year": year, "venue": venue, "cites": cites, "role": role, "in_lib": bool(local_meta)}
                    )
                elif role == "first":
                    st["first_works"] += 1
                    st["first_cites"] += cites
                    if local_meta:
                        st["local_count"] += 1
                        if local_meta.get("is_starred"):
                            st["local_starred"] += 1
                    st["first_signature_papers"].append(
                        {"title": title, "year": year, "venue": venue, "cites": cites, "role": "first", "in_lib": bool(local_meta)}
                    )

        # --- 4. Score & Split: Lab PIs vs Rising First Authors ---
        pi_candidates: list[dict[str, Any]] = []
        rising_candidates: list[dict[str, Any]] = []

        for aid, st in stats.items():
            total = st["total_works"]
            senior_ratio = st["senior_works"] / max(1, total)
            top_affil = max(st["affiliations"].items(), key=lambda x: x[1])[0] if st["affiliations"] else ""

            if (
                (st["strict_senior_works"] >= 2 or (st["strict_senior_works"] >= 1 and st["senior_cites"] >= 100))
                and senior_ratio >= 0.45
            ):
                pi_score = (
                    2.4 * math.log1p(st["senior_cites"])
                    + 3.0 * min(st["senior_works"], 12.0)
                    + 2.2 * min(st["recent_senior_works"], 6.0)
                    + 2.0 * min(st["local_score"], 10.0)
                )
                sigs = sorted(st["signature_papers"], key=lambda x: (x["cites"], x["year"]), reverse=True)[:3]
                pi_candidates.append(
                    {
                        "author_id": aid,
                        "name": st["name"],
                        "affiliation": top_affil,
                        "role": "pi",
                        "pi_score": round(pi_score, 2),
                        "senior_works": round(st["senior_works"], 1),
                        "strict_senior_works": st["strict_senior_works"],
                        "senior_ratio": round(senior_ratio, 2),
                        "field_cites": st["senior_cites"],
                        "recent_2025_2026": round(st["recent_senior_works"], 1),
                        "local_count": st["local_count"],
                        "local_starred": st["local_starred"],
                        "signature_papers": sigs,
                    }
                )
            elif st["first_works"] >= 2 or (st["first_works"] >= 1 and st["first_cites"] >= 150):
                r_score = (
                    2.4 * math.log1p(st["first_cites"])
                    + 2.5 * min(st["first_works"], 8)
                    + 1.5 * st["local_count"]
                )
                sigs = sorted(st["first_signature_papers"], key=lambda x: (x["cites"], x["year"]), reverse=True)[:2]
                rising_candidates.append(
                    {
                        "author_id": aid,
                        "name": st["name"],
                        "affiliation": top_affil,
                        "role": "rising",
                        "pi_score": round(r_score, 2),
                        "senior_works": float(st["first_works"]),
                        "field_cites": st["first_cites"],
                        "recent_2025_2026": 0.0,
                        "local_count": st["local_count"],
                        "local_starred": st["local_starred"],
                        "signature_papers": sigs,
                    }
                )

        pi_candidates.sort(key=lambda x: x["pi_score"], reverse=True)
        rising_candidates.sort(key=lambda x: x["pi_score"], reverse=True)
        top_pi_list = pi_candidates[:top_pis]
        top_rising_list = rising_candidates[:top_rising]

        # Batch-enrich OpenAlex h_index + canonical affiliation
        all_aids = list(dict.fromkeys([x["author_id"] for x in top_pi_list + top_rising_list]))
        if all_aids:
            try:
                resp = client.get(
                    "https://api.openalex.org/authors",
                    params=_oa_params(
                        {
                            "filter": "ids.openalex:" + "|".join(f"https://openalex.org/{a}" for a in all_aids),
                            "per-page": 50,
                            "select": "id,display_name,works_count,cited_by_count,summary_stats,last_known_institutions",
                        }
                    ),
                )
                if resp.status_code == 200:
                    amap = {_short_aid(a.get("id") or ""): a for a in (resp.json().get("results") or [])}
                    for item in top_pi_list + top_rising_list:
                        a = amap.get(item["author_id"])
                        if not a:
                            continue
                        item["h_index"] = int((a.get("summary_stats") or {}).get("h_index") or 0)
                        item["total_oa_works"] = int(a.get("works_count") or 0)
                        if not item["affiliation"]:
                            insts = a.get("last_known_institutions") or []
                            if insts and insts[0].get("display_name"):
                                item["affiliation"] = _clean_institution_name(insts[0]["display_name"])
            except Exception:
                pass

    return {
        "local_papers_matched": len(local_rows),
        "local_resolved_openalex": len(local_wids),
        "filtered_out_drift": filtered_out_drift,
        "total_unique_works_analyzed": len(works_by_wid),
        "top_pis": top_pi_list,
        "rising_first_authors": top_rising_list,
    }


def _upsert_researcher(conn: sqlite3.Connection, item: dict[str, Any]) -> int:
    aid = _short_aid(item["author_id"])
    conn.execute(
        """
        INSERT INTO researchers (openalex_author_id, name, affiliation, h_index, works_count, updated_at)
        VALUES (?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(openalex_author_id) DO UPDATE SET
            name = COALESCE(NULLIF(excluded.name, ''), researchers.name),
            affiliation = COALESCE(NULLIF(excluded.affiliation, ''), researchers.affiliation),
            h_index = CASE WHEN excluded.h_index > 0 THEN excluded.h_index ELSE researchers.h_index END,
            works_count = CASE WHEN excluded.works_count > 0 THEN excluded.works_count ELSE researchers.works_count END,
            updated_at = datetime('now')
        """,
        (
            aid,
            item.get("name") or aid,
            item.get("affiliation") or "",
            int(item.get("h_index") or 0),
            int(item.get("total_oa_works") or item.get("works_count") or 0),
        ),
    )
    return int(conn.execute("SELECT id FROM researchers WHERE openalex_author_id = ?", (aid,)).fetchone()[0])


def discover_and_store_topic_labs(
    conn: sqlite3.Connection,
    topic_slug: str,
    custom_queries: list[str] | None = None,
    min_field_sim: float = 0.72,
) -> dict[str, Any]:
    """Run hybrid Hall-of-Fame discovery for a Topic and upsert into SQLite, preserving user pins/mutes."""
    trow = conn.execute("SELECT * FROM topics WHERE slug = ?", (topic_slug,)).fetchone()
    if not trow:
        raise ValueError(f"Topic '{topic_slug}' not found")
    tid = trow["id"]

    # Local paper IDs linked to this topic (ordered by starred + high confidence + recency)
    pids = [
        r[0]
        for r in conn.execute(
            """
            SELECT p.id FROM paper_topics pt
            JOIN papers p ON p.id = pt.paper_id
            WHERE pt.topic_id = ?
            ORDER BY p.is_starred DESC, (p.confidence = 'high') DESC, p.pub_date DESC
            LIMIT 280
            """,
            (tid,),
        ).fetchall()
    ]

    queries = list(custom_queries) if custom_queries else json.loads(trow["seed_queries_json"] or "[]")
    if not custom_queries:
        # Prepend exact quoted topic name for narrow/active topics so OpenAlex surfaces core literature first
        if trow["tier"] == "active" and trow["name"] and trow["name"] not in queries:
            queries = [f'"{trow["name"]}"', trow["name"], *queries[:2]]
    if not queries:
        queries = [trow["name"]]

    # Load topic embedding for strict domain relevance gating
    erow = conn.execute(
        "SELECT vector FROM embeddings WHERE entity_type = 'topic' AND entity_id = ? AND field = 'main'",
        (tid,),
    ).fetchone()
    anchor_vec = np.frombuffer(erow["vector"], dtype=np.float32) if erow else None
    if custom_queries:
        anchor_vec = embed_query(" ; ".join(custom_queries))

    res = discover_topic_labs(
        conn,
        field_queries=queries,
        local_paper_ids=pids,
        topic_anchor_vec=anchor_vec,
        topic_name="" if custom_queries else trow["name"],
        min_field_sim=min_field_sim,
        top_pis=18,
        top_rising=6,
    )

    # Clear stale unpinned/unmuted suggestions before storing fresh suggestions
    conn.execute("DELETE FROM topic_researchers WHERE topic_id = ? AND status = 'suggested'", (tid,))

    for entry in res["top_pis"] + res["rising_first_authors"]:
        rid = _upsert_researcher(conn, entry)
        existing = conn.execute(
            "SELECT status FROM topic_researchers WHERE topic_id = ? AND researcher_id = ?",
            (tid, rid),
        ).fetchone()
        keep_status = existing["status"] if existing else "suggested"
        conn.execute(
            """
            INSERT INTO topic_researchers (
                topic_id, researcher_id, role, status, pi_score, field_works,
                field_cites, recent_works, local_count, local_starred,
                signature_papers_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(topic_id, researcher_id) DO UPDATE SET
                role = CASE WHEN topic_researchers.status = 'pinned' THEN topic_researchers.role ELSE excluded.role END,
                pi_score = excluded.pi_score,
                field_works = excluded.field_works,
                field_cites = excluded.field_cites,
                recent_works = excluded.recent_works,
                local_count = excluded.local_count,
                local_starred = excluded.local_starred,
                signature_papers_json = excluded.signature_papers_json,
                updated_at = datetime('now')
            """,
            (
                tid,
                rid,
                entry.get("role", "pi"),
                keep_status,
                float(entry.get("pi_score") or 0.0),
                float(entry.get("senior_works") or 0.0),
                int(entry.get("field_cites") or 0),
                float(entry.get("recent_2025_2026") or 0.0),
                int(entry.get("local_count") or 0),
                int(entry.get("local_starred") or 0),
                json.dumps(entry.get("signature_papers") or []),
            ),
        )
    conn.commit()
    return {
        "topic_slug": topic_slug,
        "local_papers_matched": res["local_papers_matched"],
        "filtered_out_drift": res["filtered_out_drift"],
        "total_unique_works_analyzed": res["total_unique_works_analyzed"],
        "pis_discovered": len(res["top_pis"]),
        "rising_discovered": len(res["rising_first_authors"]),
    }


def add_researcher_by_name(conn: sqlite3.Connection, topic_slug: str, query: str) -> dict[str, Any]:
    """Resolve a PI by name (or exact OpenAlex Author ID) and pin them to a Topic."""
    trow = conn.execute("SELECT id FROM topics WHERE slug = ?", (topic_slug,)).fetchone()
    if not trow:
        raise ValueError(f"Topic '{topic_slug}' not found")
    tid = trow["id"]

    q = (query or "").strip()
    if not q:
        raise ValueError("Researcher name or OpenAlex ID required")

    with httpx.Client(timeout=10.0) as client:
        if re.match(r"^(?:https?://openalex\.org/)?A\d+$", q, re.I):
            aid = _short_aid(q).upper()
            r = client.get(
                f"https://api.openalex.org/authors/{aid}",
                params=_oa_params({"select": "id,display_name,works_count,cited_by_count,summary_stats,last_known_institutions"}),
            )
            if r.status_code != 200:
                raise ValueError(f"OpenAlex author '{aid}' not found")
            best = r.json()
        else:
            r = client.get(
                "https://api.openalex.org/authors",
                params=_oa_params(
                    {
                        "search": q,
                        "per-page": 5,
                        "select": "id,display_name,works_count,cited_by_count,summary_stats,last_known_institutions",
                    }
                ),
            )
            if r.status_code != 200:
                raise ValueError("OpenAlex author lookup failed")
            results = r.json().get("results") or []
            if not results:
                raise ValueError(f"No OpenAlex researcher found matching '{q}'")
            best = max(results, key=lambda x: int(x.get("cited_by_count") or 0))

    aid = _short_aid(best.get("id") or "")
    insts = best.get("last_known_institutions") or []
    affil = _clean_institution_name(insts[0]["display_name"]) if (insts and insts[0].get("display_name")) else ""
    stats = best.get("summary_stats") or {}

    rid = _upsert_researcher(
        conn,
        {
            "author_id": aid,
            "name": best.get("display_name") or q,
            "affiliation": affil,
            "h_index": int(stats.get("h_index") or 0),
            "works_count": int(best.get("works_count") or 0),
        },
    )
    conn.execute(
        """
        INSERT INTO topic_researchers (topic_id, researcher_id, role, status, updated_at)
        VALUES (?, ?, 'pi', 'pinned', datetime('now'))
        ON CONFLICT(topic_id, researcher_id) DO UPDATE SET status = 'pinned', updated_at = datetime('now')
        """,
        (tid, rid),
    )
    conn.commit()
    return {
        "ok": True,
        "researcher_id": rid,
        "openalex_author_id": aid,
        "name": best.get("display_name") or q,
        "affiliation": affil,
        "h_index": int(stats.get("h_index") or 0),
    }


def fetch_researcher_recent_works(
    conn: sqlite3.Connection,
    researcher_id: int,
    days: int = 180,
    senior_only: bool = True,
) -> dict[str, Any]:
    """Fetch a researcher's recent OpenAlex works with library dedup status for 1-click import."""
    rrow = conn.execute("SELECT * FROM researchers WHERE id = ?", (researcher_id,)).fetchone()
    if not rrow:
        raise ValueError("Researcher not found")
    aid = rrow["openalex_author_id"]
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()

    with httpx.Client(timeout=15.0) as client:
        resp = client.get(
            "https://api.openalex.org/works",
            params=_oa_params(
                {
                    "filter": f"authorships.author.id:{aid},from_publication_date:{since},type:article|preprint|review",
                    "sort": "publication_date:desc",
                    "per-page": 40,
                    "select": OA_WORK_SELECT,
                }
            ),
        )
        works = (resp.json().get("results") or []) if resp.status_code == 200 else []

    cands: list[dict[str, Any]] = []
    for w in works:
        if _is_caution_work(w):
            continue
        roles = _author_position_roles(w.get("authorships") or [])
        my_role = next((r for a, _, r, _ in roles if a == aid), "middle")
        if senior_only and my_role not in ("corresponding", "last", "co_senior"):
            continue
        c = _oa_work_to_candidate(w, route="researcher-pull")
        if not c:
            continue
        c["researcher_role"] = my_role
        c["cited_by_count"] = int(w.get("cited_by_count") or 0)
        cands.append(c)

    fresh, dupes = deduplicate_candidates(conn, cands)
    dupe_titles = {(d.get("title") or "").lower() for d in dupes}
    out = []
    for c in cands:
        c["in_library"] = (c.get("title") or "").lower() in dupe_titles
        out.append(c)
    return {
        "researcher": dict(rrow),
        "days": days,
        "total": len(out),
        "new_count": len(fresh),
        "items": out,
    }


def sweep_pinned_authors(
    conn: sqlite3.Connection,
    since: str,
    min_topic_sim: float = 0.68,
) -> list[dict[str, Any]]:
    """Buzzword-proof recall route: poll OpenAlex for all pinned Hall-of-Fame PIs (senior/corr positions only)."""
    rows = conn.execute(
        """
        SELECT DISTINCT r.openalex_author_id, r.name
        FROM researchers r
        JOIN topic_researchers tr ON tr.researcher_id = r.id
        JOIN topics t ON t.id = tr.topic_id
        WHERE tr.status = 'pinned' AND r.is_active = 1 AND t.is_active = 1
        """
    ).fetchall()
    if not rows:
        return []

    aids = [r["openalex_author_id"] for r in rows]
    aid_set = set(aids)
    raw: list[dict[str, Any]] = []

    with httpx.Client(timeout=18.0) as client:
        for i in range(0, len(aids), 20):
            batch = aids[i : i + 20]
            flt = f"authorships.author.id:{'|'.join(batch)},from_publication_date:{since},type:article|preprint|review"
            try:
                resp = client.get(
                    "https://api.openalex.org/works",
                    params=_oa_params({"filter": flt, "per-page": 100, "sort": "publication_date:desc", "select": OA_WORK_SELECT}),
                )
                if resp.status_code != 200:
                    continue
                for w in resp.json().get("results") or []:
                    if _is_caution_work(w):
                        continue
                    roles = _author_position_roles(w.get("authorships") or [])
                    matched = [(nm, r) for a, nm, r, _ in roles if a in aid_set and r in ("corresponding", "last", "co_senior")]
                    if not matched:
                        continue
                    c = _oa_work_to_candidate(w, route="pinned-author")
                    if not c or not c.get("abstract") or len(c["abstract"]) < 250:
                        continue
                    if CONF_ABSTRACT_PREFIX_RE.match(c["title"]):
                        continue
                    c["matched_pinned_pi"] = ", ".join(nm for nm, _ in matched)
                    raw.append(c)
            except Exception:
                continue

    if not raw:
        return []

    # Filter out unrelated side-projects (e.g. hydrogel microbots) using active topic embedding envelope
    tids, tmat = load_embedding_matrix(conn, "topic", "main")
    if tids:
        active_ids = {r[0] for r in conn.execute("SELECT id FROM topics WHERE is_active = 1").fetchall()}
        keep_idx = [i for i, tid in enumerate(tids) if tid in active_ids]
        if keep_idx:
            tmat_active = tmat[keep_idx]
            vecs = embed_texts([f"{c['title']}. {c['abstract'][:500]}" for c in raw])
            max_sims = (vecs @ tmat_active.T).max(axis=1)
            raw = [c for c, sc in zip(raw, max_sims) if float(sc) >= min_topic_sim]

    return raw


def detect_lab_pivots(
    conn: sqlite3.Connection,
    author_entries: list[dict[str, Any]] | None = None,
    recent_days: int = 90,
    baseline_since: str = "2024-01-01",
    min_envelope_sim: float = 0.65,
) -> list[dict[str, Any]]:
    """Compare each pinned PI's 2024+ baseline centroid against their newest 90-day senior papers.

    Applies PoC-validated guards: skips conference abstracts (<480 chars or ESMO/ASCO prefixes)
    and requires >= min_envelope_sim against at least one active topic so unrelated lab arms don't fire.
    """
    if author_entries is None:
        author_entries = [
            dict(r)
            for r in conn.execute(
                """
                SELECT DISTINCT r.openalex_author_id AS author_id, r.name, r.affiliation
                FROM researchers r
                JOIN topic_researchers tr ON tr.researcher_id = r.id
                WHERE tr.status = 'pinned' AND r.is_active = 1
                LIMIT 25
                """
            ).fetchall()
        ]
    if not author_entries:
        return []

    # Active topic embedding matrix for biomedical/AI envelope guard
    tids, tmat = load_embedding_matrix(conn, "topic", "main")
    active_ids = {r[0] for r in conn.execute("SELECT id FROM topics WHERE is_active = 1").fetchall()}
    keep_idx = [i for i, tid in enumerate(tids) if tid in active_ids]
    tmat_active = tmat[keep_idx] if keep_idx else None

    cutoff = (dt.date.today() - dt.timedelta(days=recent_days)).isoformat()
    pivots: list[dict[str, Any]] = []

    with httpx.Client(timeout=18.0) as client:
        for ae in author_entries:
            aid = ae["author_id"]
            name = ae["name"]
            try:
                resp = client.get(
                    "https://api.openalex.org/works",
                    params=_oa_params(
                        {
                            "filter": f"authorships.author.id:{aid},from_publication_date:{baseline_since},type:article|preprint|review",
                            "sort": "publication_date:desc",
                            "per-page": 45,
                            "select": OA_WORK_SELECT,
                        }
                    ),
                )
            except Exception:
                continue
            if resp.status_code != 200:
                continue
            works = resp.json().get("results") or []
            baseline_docs: list[dict[str, Any]] = []
            recent_docs: list[dict[str, Any]] = []

            for w in works:
                if _is_caution_work(w):
                    continue
                roles = _author_position_roles(w.get("authorships") or [])
                is_senior = any(a == aid and r in ("corresponding", "last", "co_senior") for a, _, r, _ in roles)
                if not is_senior:
                    continue
                ab = _reconstruct_abstract(w.get("abstract_inverted_index"))
                title = (w.get("display_name") or "").strip()
                pub_date = (w.get("publication_date") or "")[:10]
                # Guard 1: skip short conference abstracts (ESMO/ASCO/etc.)
                if not title or len(ab) < 480 or not pub_date or CONF_ABSTRACT_PREFIX_RE.match(title):
                    continue
                venue = (((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "arXiv").strip()
                doc = {
                    "title": title,
                    "abstract": ab[:600],
                    "pub_date": pub_date,
                    "venue": venue,
                    "doi": (w.get("doi") or "").replace("https://doi.org/", "").strip(),
                }
                if pub_date >= cutoff:
                    recent_docs.append(doc)
                else:
                    baseline_docs.append(doc)

            if len(baseline_docs) < 4 or not recent_docs:
                continue

            base_vecs = embed_texts([f"{d['title']}. {d['abstract']}" for d in baseline_docs])
            centroid = base_vecs.mean(axis=0)
            centroid = centroid / (np.linalg.norm(centroid) + 1e-9)
            base_sims = base_vecs @ centroid
            base_mean = float(base_sims.mean())
            base_std = max(0.03, float(base_sims.std()))

            rec_vecs = embed_texts([f"{d['title']}. {d['abstract']}" for d in recent_docs])
            rec_sims = rec_vecs @ centroid
            env_sims = (rec_vecs @ tmat_active.T).max(axis=1) if tmat_active is not None else np.ones(len(recent_docs))

            # Pick sharpest outlier that passes Guard 2 (within active topic envelope)
            best_cand = None
            for idx, (doc, sim_val, env_val) in enumerate(zip(recent_docs, rec_sims, env_sims)):
                if float(env_val) < min_envelope_sim:
                    continue
                z = (float(sim_val) - base_mean) / base_std
                if z <= -1.0 or (base_mean - float(sim_val)) >= 0.08:
                    if best_cand is None or z < best_cand["z_score"]:
                        best_cand = {
                            "pi": name,
                            "author_id": aid,
                            "affiliation": ae.get("affiliation", ""),
                            "baseline_n": len(baseline_docs),
                            "recent_n": len(recent_docs),
                            "baseline_mean_sim": round(base_mean, 3),
                            "outlier_sim": round(float(sim_val), 3),
                            "envelope_sim": round(float(env_val), 3),
                            "z_score": round(z, 2),
                            "title": doc["title"],
                            "venue": doc["venue"],
                            "pub_date": doc["pub_date"],
                            "doi": doc["doi"],
                        }
            if best_cand:
                pivots.append(best_cand)
            time.sleep(0.08)

    pivots.sort(key=lambda x: x["z_score"])
    return pivots
