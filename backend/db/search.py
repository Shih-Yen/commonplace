"""Hybrid SQL facet + FTS5 (BM25) + dense vector (RRF) search engine."""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from backend.db.advanced_search import advanced_sql, parse_advanced
from backend.db.embeddings import embed_query, load_embedding_matrix
from backend.ingest.provenance import classify_venue_tier


def _sanitize_fts_query(q: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", q.strip())
    if not tokens:
        return ""
    # Quote each token to avoid FTS5 syntax errors on hyphens/operators
    return " OR ".join(f'"{t}"' for t in tokens[:16])


def _paper_filter_sql(filters: dict[str, Any]) -> tuple[str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    if filters.get("topic"):
        clauses.append(
            "EXISTS (SELECT 1 FROM paper_topics pt JOIN topics t ON t.id = pt.topic_id WHERE pt.paper_id = p.id AND t.slug = ?)"
        )
        params.append(filters["topic"])

    if filters.get("plan"):
        clauses.append(
            "EXISTS (SELECT 1 FROM paper_plans pp JOIN research_plans rp ON rp.id = pp.plan_id WHERE pp.paper_id = p.id AND rp.slug = ?)"
        )
        params.append(filters["plan"])

    if filters.get("concept"):
        clauses.append(
            "EXISTS (SELECT 1 FROM paper_concepts pc JOIN concepts c ON c.id = pc.concept_id WHERE pc.paper_id = p.id AND c.slug = ?)"
        )
        params.append(filters["concept"])

    if filters.get("collection"):
        clauses.append(
            "EXISTS (SELECT 1 FROM paper_collections pc JOIN collections col ON col.id = pc.collection_id WHERE pc.paper_id = p.id AND col.slug = ?)"
        )
        params.append(filters["collection"])

    if filters.get("confidence"):
        clauses.append("p.confidence = ?")
        params.append(filters["confidence"])

    if filters.get("modality"):
        clauses.append("LOWER(p.modality) LIKE ?")
        params.append(f"%{filters['modality'].lower()}%")

    if filters.get("dataset"):
        clauses.append("LOWER(p.datasets_json) LIKE ?")
        params.append(f"%{filters['dataset'].lower()}%")

    if filters.get("venue"):
        clauses.append("LOWER(p.venue) LIKE ?")
        params.append(f"%{filters['venue'].lower()}%")

    if filters.get("source_channel"):
        clauses.append("p.source_channel = ?")
        params.append(filters["source_channel"])

    if filters.get("deep_read_status"):
        status = filters["deep_read_status"]
        if status == "any_done":
            clauses.append("p.deep_read_status = 'complete'")
        else:
            clauses.append("p.deep_read_status = ?")
            params.append(status)

    if filters.get("is_read") is not None:
        clauses.append("p.is_read = ?")
        params.append(1 if filters["is_read"] else 0)

    if filters.get("is_starred") is not None:
        clauses.append("p.is_starred = ?")
        params.append(1 if filters["is_starred"] else 0)

    if filters.get("has_code") is not None:
        clauses.append("p.has_code = ?")
        params.append(1 if filters["has_code"] else 0)

    if filters.get("has_pdf") is not None:
        if filters["has_pdf"]:
            clauses.append("p.pdf_path != ''")
        else:
            clauses.append("p.pdf_path = ''")

    if filters.get("year_min"):
        clauses.append("substr(p.pub_date, 1, 4) >= ?")
        params.append(str(filters["year_min"]))

    if filters.get("year_max"):
        clauses.append("substr(p.pub_date, 1, 4) <= ?")
        params.append(str(filters["year_max"]))

    if filters.get("hide_downvoted", True):
        clauses.append("p.user_feedback >= 0")

    # "Stale gems": deep reads you never opened, and papers starred 60+ days ago still unread.
    stale = filters.get("stale")
    deep_unread = "(p.deep_read_status = 'complete' AND p.is_read = 0)"
    starred_unread = (
        "(p.is_starred = 1 AND p.is_read = 0 AND "
        "COALESCE(NULLIF(p.starred_at, ''), p.date_added) <= datetime('now', '-60 days'))"
    )
    if stale == "deep":
        clauses.append(deep_unread)
    elif stale == "starred":
        clauses.append(starred_unread)
    elif stale:
        clauses.append(f"({deep_unread} OR {starred_unread})")

    if filters.get("retracted"):
        clauses.append("p.retraction_status = 'retracted'")

    # Archived papers: hidden unless asked for ("only" = just archived, "include" = both).
    archived = filters.get("archived") or "hide"
    if archived == "only":
        clauses.append("COALESCE(p.is_archived, 0) = 1")
    elif archived != "include":
        clauses.append("COALESCE(p.is_archived, 0) = 0")

    # Fielded advanced search rows (JSON); raises AdvancedQueryError for a bad query.
    if filters.get("adv"):
        adv_sql, adv_params = advanced_sql(parse_advanced(filters["adv"]))
        if adv_sql:
            clauses.append(adv_sql)
            params.extend(adv_params)

    return " AND ".join(clauses), params


def _hydrate_papers(conn: sqlite3.Connection, ids: list[int], scores: dict[int, dict] | None = None) -> list[dict[str, Any]]:
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(f"SELECT * FROM papers WHERE id IN ({placeholders})", ids).fetchall()
    by_id = {r["id"]: r for r in rows}

    # Fetch topics, plans, collections, concept count in batch
    topic_map: dict[int, list[dict]] = {i: [] for i in ids}
    for r in conn.execute(
        f"""
        SELECT pt.paper_id, t.slug, t.name, t.color, pt.is_primary
        FROM paper_topics pt JOIN topics t ON t.id = pt.topic_id
        WHERE pt.paper_id IN ({placeholders})
        ORDER BY pt.is_primary DESC, t.sort_order ASC
        """,
        ids,
    ).fetchall():
        topic_map[r["paper_id"]].append(
            {"slug": r["slug"], "name": r["name"], "color": r["color"], "is_primary": bool(r["is_primary"])}
        )

    plan_map: dict[int, list[dict]] = {i: [] for i in ids}
    for r in conn.execute(
        f"""
        SELECT pp.paper_id, rp.slug, rp.name, rp.color
        FROM paper_plans pp JOIN research_plans rp ON rp.id = pp.plan_id
        WHERE pp.paper_id IN ({placeholders})
        """,
        ids,
    ).fetchall():
        plan_map[r["paper_id"]].append({"slug": r["slug"], "name": r["name"], "color": r["color"]})

    col_map: dict[int, list[dict]] = {i: [] for i in ids}
    for r in conn.execute(
        f"""
        SELECT pc.paper_id, c.slug, c.name, c.color
        FROM paper_collections pc JOIN collections c ON c.id = pc.collection_id
        WHERE pc.paper_id IN ({placeholders})
        """,
        ids,
    ).fetchall():
        col_map[r["paper_id"]].append({"slug": r["slug"], "name": r["name"], "color": r["color"]})

    concept_counts = {
        r[0]: r[1]
        for r in conn.execute(
            f"SELECT paper_id, COUNT(*) FROM paper_concepts WHERE paper_id IN ({placeholders}) GROUP BY paper_id",
            ids,
        ).fetchall()
    }

    out = []
    for pid in ids:
        r = by_id.get(pid)
        if not r:
            continue
        vt = classify_venue_tier(
            venue=r["venue"] or "",
            doi=r["doi"] or "",
            arxiv_id=r["arxiv_id"] or "",
            biorxiv_id=r["biorxiv_id"] or "",
            is_non_paper=bool(r["is_non_paper"]),
        )
        item = {
            "id": r["id"],
            "slug": r["slug"],
            "title": r["title"],
            "authors": r["authors"],
            "senior_author": r["senior_author"] if "senior_author" in r.keys() else "",
            "senior_author_role": r["senior_author_role"] if "senior_author_role" in r.keys() else "",
            "affiliation": r["affiliation"] if "affiliation" in r.keys() else "",
            "venue": r["venue"],
            "source_type": vt["source_type"],
            "venue_tier": vt["venue_tier"],
            "pub_date": r["pub_date"],
            "date_added": r["date_added"],
            "doi": r["doi"],
            "arxiv_id": r["arxiv_id"],
            "url": r["url"],
            "code_url": r["code_url"],
            "has_code": bool(r["has_code"]),
            "pdf_path": r["pdf_path"],
            "figures": json.loads(r["figures_json"] or "[]"),
            "confidence": r["confidence"],
            "confidence_reason": r["confidence_reason"],
            "is_archived": bool(r["is_archived"]) if "is_archived" in r.keys() else False,
            "retraction_status": r["retraction_status"] if "retraction_status" in r.keys() else "",
            "summary": r["summary"] or r["abstract"],
            "key_takeaway": r["key_takeaway"],
            "lemma": r["lemma"],
            "plan_implication": r["plan_implication"],
            "modality": r["modality"],
            "datasets": json.loads(r["datasets_json"] or "[]"),
            "tags": json.loads(r["tags_json"] or "[]"),
            "is_read": bool(r["is_read"]),
            "is_starred": bool(r["is_starred"]),
            "user_feedback": r["user_feedback"],
            "deep_read_status": r["deep_read_status"],
            "deep_read_date": r["deep_read_date"],
            "deferred_reason": r["deferred_reason"],
            "source_channel": r["source_channel"],
            "has_notes": bool((r["user_notes"] or "").strip()),
            "topics": topic_map.get(pid, []),
            "plans": plan_map.get(pid, []),
            "collections": col_map.get(pid, []),
            "concept_count": concept_counts.get(pid, 0),
        }
        if scores and pid in scores:
            item["search_score"] = scores[pid]
        out.append(item)
    return out


def search_papers(
    conn: sqlite3.Connection,
    query: str = "",
    filters: dict[str, Any] | None = None,
    mode: str = "hybrid",
    sort: str = "relevance",
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    filters = filters or {}
    where_sql, params = _paper_filter_sql(filters)

    # Filtered candidate IDs
    order_col = {
        "date_added": "p.date_added DESC, p.id DESC",
        "pub_date": "p.pub_date DESC, p.id DESC",
        "title": "p.title ASC",
        "starred": "p.is_starred DESC, p.date_added DESC",
    }.get(sort, "p.date_added DESC, p.id DESC")

    q = (query or "").strip()
    if not q:
        total = conn.execute(f"SELECT COUNT(*) FROM papers p WHERE {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT p.id FROM papers p WHERE {where_sql} ORDER BY {order_col} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        ids = [r[0] for r in rows]
        return {"total": total, "items": _hydrate_papers(conn, ids), "mode": "filter"}

    allowed_ids = [
        r[0] for r in conn.execute(f"SELECT p.id FROM papers p WHERE {where_sql}", params).fetchall()
    ]
    if not allowed_ids:
        return {"total": 0, "items": [], "mode": mode}
    allowed_set = set(allowed_ids)

    # 1. BM25 via FTS5
    bm25_ranks: dict[int, int] = {}
    bm25_raw: dict[int, float] = {}
    if mode in ("hybrid", "keyword"):
        fts_q = _sanitize_fts_query(q)
        if fts_q:
            try:
                fts_rows = conn.execute(
                    """
                    SELECT paper_id, bm25(papers_fts, 0, 0, 6.0, 2.0, 2.0, 2.0, 3.0, 4.0, 5.0, 5.0, 4.0, 2.0, 3.0, 3.0, 3.0) AS rank
                    FROM papers_fts
                    WHERE papers_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT 400
                    """,
                    (fts_q,),
                ).fetchall()
                rank_idx = 0
                for r in fts_rows:
                    pid = int(r["paper_id"])
                    if pid in allowed_set:
                        rank_idx += 1
                        bm25_ranks[pid] = rank_idx
                        bm25_raw[pid] = float(-r["rank"])
            except sqlite3.OperationalError:
                pass

    # 2. Dense semantic search via local ONNX embeddings
    vec_ranks: dict[int, int] = {}
    vec_cos: dict[int, float] = {}
    if mode in ("hybrid", "semantic"):
        emb_ids, mat = load_embedding_matrix(conn, "paper", "main", allowed_ids=allowed_set)
        if len(emb_ids) > 0:
            qvec = embed_query(q)
            sims = mat @ qvec
            top_k = min(400, len(emb_ids))
            top_idx = sims.argsort()[::-1][:top_k]
            for rank_idx, idx in enumerate(top_idx, start=1):
                pid = emb_ids[int(idx)]
                sim = float(sims[int(idx)])
                if sim >= 0.30:
                    vec_ranks[pid] = rank_idx
                    vec_cos[pid] = sim

    # 3. Reciprocal Rank Fusion
    k = 60.0
    candidate_ids = set(bm25_ranks.keys()) | set(vec_ranks.keys())
    scored: list[tuple[float, int]] = []
    score_meta: dict[int, dict[str, Any]] = {}
    for pid in candidate_ids:
        rrf = 0.0
        if pid in vec_ranks:
            rrf += 1.15 / (k + vec_ranks[pid])
        if pid in bm25_ranks:
            rrf += 1.0 / (k + bm25_ranks[pid])
        scored.append((rrf, pid))
        score_meta[pid] = {
            "rrf": round(rrf, 5),
            "semantic": round(vec_cos.get(pid, 0.0), 3),
            "bm25_rank": bm25_ranks.get(pid),
        }

    scored.sort(key=lambda x: x[0], reverse=True)
    total = len(scored)
    page_ids = [pid for _, pid in scored[offset : offset + limit]]
    return {"total": total, "items": _hydrate_papers(conn, page_ids, scores=score_meta), "mode": mode}


def search_concepts(
    conn: sqlite3.Connection,
    query: str = "",
    tier: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    clauses = ["1=1"]
    params: list[Any] = []
    # Hidden concepts are only listed when asked for (tier="hidden"), whatever their tier.
    if tier == "hidden":
        clauses.append("COALESCE(is_hidden, 0) = 1")
    else:
        clauses.append("COALESCE(is_hidden, 0) = 0")
        if tier and tier != "all":
            clauses.append("tier = ?")
            params.append(tier)
    where_sql = " AND ".join(clauses)
    q = (query or "").strip()

    if not q:
        total = conn.execute(f"SELECT COUNT(*) FROM concepts WHERE {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM concepts WHERE {where_sql} ORDER BY paper_count DESC, canonical_name ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return {"total": total, "items": [_concept_summary(r) for r in rows]}

    allowed_ids = [r[0] for r in conn.execute(f"SELECT id FROM concepts WHERE {where_sql}", params).fetchall()]
    allowed_set = set(allowed_ids)
    if not allowed_set:
        return {"total": 0, "items": []}

    bm25_ranks: dict[int, int] = {}
    fts_q = _sanitize_fts_query(q)
    if fts_q:
        try:
            rank_idx = 0
            for r in conn.execute(
                "SELECT concept_id FROM concepts_fts WHERE concepts_fts MATCH ? ORDER BY bm25(concepts_fts) LIMIT 200",
                (fts_q,),
            ).fetchall():
                cid = int(r[0])
                if cid in allowed_set:
                    rank_idx += 1
                    bm25_ranks[cid] = rank_idx
        except sqlite3.OperationalError:
            pass

    vec_ranks: dict[int, int] = {}
    vec_cos: dict[int, float] = {}
    emb_ids, mat = load_embedding_matrix(conn, "concept", "main", allowed_ids=allowed_set)
    if len(emb_ids) > 0:
        qvec = embed_query(q)
        sims = mat @ qvec
        top_idx = sims.argsort()[::-1][: min(200, len(emb_ids))]
        for r_i, idx in enumerate(top_idx, start=1):
            sim = float(sims[int(idx)])
            if sim >= 0.35:
                cid = emb_ids[int(idx)]
                vec_ranks[cid] = r_i
                vec_cos[cid] = sim

    cand = set(bm25_ranks) | set(vec_ranks)
    scored = []
    for cid in cand:
        rrf = (1.15 / (60.0 + vec_ranks[cid]) if cid in vec_ranks else 0.0) + (
            1.0 / (60.0 + bm25_ranks[cid]) if cid in bm25_ranks else 0.0
        )
        scored.append((rrf, cid))
    scored.sort(reverse=True)
    page_ids = [cid for _, cid in scored[offset : offset + limit]]
    if not page_ids:
        return {"total": 0, "items": []}
    ph = ",".join("?" for _ in page_ids)
    by_id = {
        r["id"]: _concept_summary(r, sim=vec_cos.get(r["id"]))
        for r in conn.execute(f"SELECT * FROM concepts WHERE id IN ({ph})", page_ids).fetchall()
    }
    return {"total": len(scored), "items": [by_id[i] for i in page_ids if i in by_id]}


def _concept_summary(r: sqlite3.Row, sim: float | None = None) -> dict[str, Any]:
    out = {
        "id": r["id"],
        "slug": r["slug"],
        "canonical_name": r["canonical_name"],
        "aliases": json.loads(r["aliases_json"] or "[]"),
        "tier": r["tier"],
        "overview": r["overview"],
        "paper_count": r["paper_count"],
        "has_notes": bool((r["user_notes"] or "").strip()),
        "updated_at": r["updated_at"],
    }
    if sim is not None:
        out["similarity"] = round(sim, 3)
    return out
