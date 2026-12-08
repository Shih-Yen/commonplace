"""Out-of-scope Horizon Scanner (anti-tunnel-vision emerging topic discovery)."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
import urllib.parse
from typing import Any

import numpy as np

from backend.db.embeddings import embed_texts, load_embedding_matrix
from backend.ingest.sources import OA_API_KEY, OA_MAILTO, OA_SELECT, _http_get_json, _oa_work_to_candidate

FLAGSHIP_OPENALEX_IDS = [
    "S137773608",   # Nature
    "S3880285",     # Science
    "S110447773",   # Cell
    "S127827428",   # Nature Methods
    "S106963461",   # Nature Biotechnology
    "S2912241403",  # Nature Machine Intelligence
    "S203256638",   # Nature Medicine
    "S2764624792",  # Nature Biomedical Engineering
    "S62468778",    # NEJM
    "S49861241",    # The Lancet
]


def fetch_hf_daily_papers(limit: int = 40) -> list[dict[str, Any]]:
    """Fetch trending/upvoted papers from HuggingFace Daily Papers (unfiltered external momentum)."""
    data = _http_get_json("https://huggingface.co/api/daily_papers")
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for item in data[:limit]:
        p = item.get("paper") or item
        aid = (p.get("id") or "").strip()
        title = (p.get("title") or "").strip()
        summary = (p.get("summary") or "").strip()
        if not title or not summary:
            continue
        out.append(
            {
                "title": title,
                "abstract": summary[:2000],
                "venue": "HF Daily Papers / arXiv",
                "arxiv_id": aid,
                "url": f"https://arxiv.org/abs/{aid}" if aid else "",
                "pub_date": (p.get("publishedAt") or "")[:10],
                "upvotes": int(p.get("upvotes") or item.get("upvotes") or 0),
                "signal": "hf-daily-papers",
            }
        )
    out.sort(key=lambda x: x["upvotes"], reverse=True)
    return out


def fetch_flagship_recent(days: int = 14, max_items: int = 160) -> list[dict[str, Any]]:
    """Fetch recent articles/reviews from top flagship journals without topic filtering."""
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    sids = "|".join(FLAGSHIP_OPENALEX_IDS)
    q = {
        "filter": f"primary_location.source.id:{sids},from_publication_date:{since},type:article|review",
        "sort": "publication_date:desc",
        "per-page": str(min(200, max_items)),
        "select": OA_SELECT,
    }
    if OA_MAILTO:
        q["mailto"] = OA_MAILTO
    if OA_API_KEY:
        q["api_key"] = OA_API_KEY
    data = _http_get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(q))
    if not data:
        return []
    out = []
    for w in data.get("results") or []:
        c = _oa_work_to_candidate(w, route="flagship-unfiltered")
        if c and c["abstract"] and len(c["abstract"]) > 150:
            c["signal"] = "flagship-excluded-band"
            out.append(c)
    return out


def fetch_tracked_author_pivots(conn: sqlite3.Connection, days: int = 45, max_authors: int = 12) -> list[dict[str, Any]]:
    """Check recent works by tracked researchers to detect pivots outside active topics."""
    authors = [
        r[0]
        for r in conn.execute(
            """
            SELECT DISTINCT r.name FROM researchers r
            JOIN topic_researchers tr ON tr.researcher_id = r.id
            WHERE tr.status = 'pinned' AND r.is_active = 1
            UNION
            SELECT name FROM sources WHERE is_active = 1 AND kind = 'researcher'
            LIMIT ?
            """,
            (max_authors,),
        ).fetchall()
    ]
    if not authors:
        return []
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out = []
    for name in authors:
        q = {
            "search": name,
            "filter": f"from_publication_date:{since},type:article|preprint",
            "per-page": "5",
            "select": OA_SELECT,
            "mailto": OA_MAILTO,
        }
        if OA_API_KEY:
            q["api_key"] = OA_API_KEY
        data = _http_get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(q))
        if not data:
            continue
        for w in data.get("results") or []:
            c = _oa_work_to_candidate(w, route="author-pivot")
            if c and c["abstract"] and name.split()[-1].lower() in (c.get("authors") or "").lower():
                c["signal"] = f"author-pivot:{name}"
                out.append(c)
        time.sleep(0.1)
    return out


def _greedy_cluster(items: list[dict[str, Any]], mat: np.ndarray, sim_thresh: float = 0.72) -> list[dict[str, Any]]:
    """Lightweight cosine clustering over out-of-scope candidates to spot multi-paper surges."""
    if len(items) == 0:
        return []
    sims = mat @ mat.T
    used: set[int] = set()
    clusters: list[dict[str, Any]] = []
    for i in range(len(items)):
        if i in used:
            continue
        members = [i]
        used.add(i)
        for j in range(i + 1, len(items)):
            if j not in used and float(sims[i, j]) >= sim_thresh:
                members.append(j)
                used.add(j)
        if len(members) >= 2:
            clusters.append(
                {
                    "size": len(members),
                    "seed_title": items[i]["title"],
                    "papers": [
                        {
                            "title": items[m]["title"],
                            "venue": items[m]["venue"],
                            "url": items[m]["url"],
                            "pub_date": items[m].get("pub_date", ""),
                            "max_topic_sim": items[m]["max_topic_sim"],
                            "nearest_topic": items[m]["nearest_topic"],
                            "signal": items[m]["signal"],
                        }
                        for m in members[:6]
                    ],
                }
            )
    clusters.sort(key=lambda c: c["size"], reverse=True)
    return clusters


def run_horizon_scan(
    conn: sqlite3.Connection,
    days: int = 14,
    out_of_scope_ceiling: float = 0.73,
    out_of_scope_floor: float = 0.54,
) -> dict[str, Any]:
    """Find high-momentum adjacent papers & clusters sitting OUTSIDE core/active topics (anti-tunnel-vision).
    Compares only against `core`/`active` topics (ignoring catch-all `broader` buckets) and requires
    `floor <= max_sim < ceiling` so completely unrelated domains (e.g. seismology) are excluded while
    genuinely adjacent breakthroughs outside your current topics surface cleanly.
    """
    topics = conn.execute(
        "SELECT id, slug, name FROM topics WHERE is_active = 1 AND tier IN ('core', 'active')"
    ).fetchall()
    t_by_id = {r["id"]: dict(r) for r in topics}
    t_ids, t_mat = load_embedding_matrix(conn, "topic", "main", allowed_ids=t_by_id.keys())

    hf = fetch_hf_daily_papers(limit=35)
    flagship = fetch_flagship_recent(days=days, max_items=120)
    pivots = fetch_tracked_author_pivots(conn, days=max(days, 45), max_authors=10)
    all_items = hf + flagship + pivots
    if not all_items or len(t_ids) == 0:
        return {"total_scanned": len(all_items), "out_of_scope_count": 0, "clusters": [], "highlights": []}

    texts = [f"Title: {x['title']}\nAbstract: {x['abstract'][:1200]}" for x in all_items]
    mat = embed_texts(texts, batch_size=64)
    t_sims = mat @ t_mat.T

    out_items: list[dict[str, Any]] = []
    out_vecs: list[np.ndarray] = []
    for i, item in enumerate(all_items):
        best_idx = int(t_sims[i].argmax())
        max_sim = float(t_sims[i, best_idx])
        nearest = t_by_id[t_ids[best_idx]]["slug"]
        if out_of_scope_floor <= max_sim < out_of_scope_ceiling:
            out_items.append(
                {
                    **item,
                    "max_topic_sim": round(max_sim, 3),
                    "nearest_topic": nearest,
                }
            )
            out_vecs.append(mat[i])

    out_mat = np.vstack(out_vecs) if out_vecs else np.zeros((0, 384), dtype=np.float32)
    clusters = _greedy_cluster(out_items, out_mat, sim_thresh=0.72)

    # Top standalone external momentum highlights (high-upvote HF Daily Papers + tracked author pivots outside scope)
    hf_outside = sorted(
        [x for x in out_items if x["signal"] == "hf-daily-papers"],
        key=lambda x: x.get("upvotes", 0),
        reverse=True,
    )[:10]
    pivot_outside = [x for x in out_items if x["signal"].startswith("author-pivot:")][:8]
    flagship_outside = [x for x in out_items if x["signal"] == "flagship-excluded-band"][:12]

    from backend.ingest.lab_discovery import detect_lab_pivots

    centroid_pivots = detect_lab_pivots(conn, recent_days=max(days, 60))

    return {
        "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "days": days,
        "counts": {
            "hf_daily_scanned": len(hf),
            "flagship_scanned": len(flagship),
            "author_works_scanned": len(pivots),
            "centroid_lab_pivots": len(centroid_pivots),
            "out_of_scope_total": len(out_items),
        },
        "out_of_scope_clusters": clusters[:10],
        "hf_trending_outside_topics": [
            {k: x[k] for k in ("title", "upvotes", "url", "max_topic_sim", "nearest_topic", "pub_date")}
            for x in hf_outside
        ],
        "tracked_author_pivots": [
            {k: x[k] for k in ("title", "authors", "venue", "url", "max_topic_sim", "nearest_topic", "signal")}
            for x in pivot_outside
        ],
        "centroid_lab_pivots": centroid_pivots[:8],
        "flagship_outside_sample": [
            {k: x[k] for k in ("title", "venue", "url", "max_topic_sim", "nearest_topic", "pub_date")}
            for x in flagship_outside
        ],
    }
