"""In-corpus Convergence Detector: discovers multi-group emerging themes across recent papers."""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import time
from collections import Counter
from typing import Any

import numpy as np

from backend.db.embeddings import load_embedding_matrix

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "using", "based", "model", "models",
    "learning", "deep", "clinical", "medical", "data", "analysis", "study", "across", "via",
    "into", "under", "over", "than", "when", "only", "more", "most", "show", "shows", "found",
    "paper", "method", "methods", "approach", "framework", "system", "systems", "results",
    "evaluation", "performance", "prediction", "predict", "patient", "patients", "disease",
    "images", "image", "imaging", "clinical", "healthcare", "large", "language", "llm", "llms",
    "foundation", "benchmark", "benchmarks", "high", "low", "two", "three", "four", "one",
    "not", "are", "was", "were", "can", "may", "but", "their", "its", "all", "new", "use",
    "used", "also", "have", "has", "been", "between", "through", "without", "within", "both",
    "does", "which", "while", "where", "each", "such", "other", "than", "after", "before",
}


def _senior_author_key(authors_str: str) -> str:
    """Extract normalized last name of the senior (last) author to gauge group independence."""
    if not authors_str:
        return "unknown"
    parts = [p.strip() for p in re.split(r",|;|·", authors_str) if p.strip() and "et al" not in p.lower()]
    if not parts:
        return "unknown"
    last = re.sub(r"\([^)]*\)", "", parts[-1]).strip()
    toks = re.findall(r"[a-zA-Z]{2,}", last)
    return toks[-1].lower() if toks else "unknown"


def _distinguishing_terms(texts: list[str], corpus_df: Counter, n_docs: int, top_k: int = 6) -> list[str]:
    tf = Counter()
    for t in texts:
        toks = [w for w in re.findall(r"[a-z][a-z0-9\-]{2,}", t.lower()) if w not in STOPWORDS and not w.isdigit()]
        tf.update(set(toks))  # document frequency within cluster
    scored = []
    for w, c_df in tf.items():
        if c_df < 2:
            continue
        idf = np.log((n_docs + 1) / (corpus_df.get(w, 1) + 1)) + 1.0
        scored.append((c_df * idf, w))
    scored.sort(reverse=True)
    return [w for _, w in scored[:top_k]]


def detect_convergence_clusters(
    conn: sqlite3.Connection,
    days: int = 60,
    sim_thresh: float = 0.85,
    min_papers: int = 4,
    min_independent_groups: int = 3,
    max_cluster_size: int = 16,
    max_existing_topic_sim: float = 0.88,
) -> dict[str, Any]:
    """Centroid-verified clustering over recent papers to identify tight, independent convergence themes."""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    recent_cutoff = (dt.date.today() - dt.timedelta(days=max(14, days // 2))).isoformat()

    rows = conn.execute(
        """
        SELECT id, slug, title, authors, venue, pub_date, date_added, confidence,
               key_takeaway, lemma, substr(summary, 1, 300) AS summary
        FROM papers
        WHERE date_added >= ? AND is_non_paper = 0
        ORDER BY date_added DESC
        """,
        (cutoff,),
    ).fetchall()
    if len(rows) < min_papers:
        return {"days": days, "papers_scanned": len(rows), "clusters": []}

    by_id = {r["id"]: dict(r) for r in rows}
    pids, mat = load_embedding_matrix(conn, "paper", "main", allowed_ids=by_id.keys())
    if len(pids) < min_papers:
        return {"days": days, "papers_scanned": len(pids), "clusters": []}

    # Active topics for measuring novelty vs existing topics
    topics = conn.execute("SELECT id, slug, name FROM topics WHERE is_active = 1").fetchall()
    t_by_id = {r["id"]: dict(r) for r in topics}
    t_ids, t_mat = load_embedding_matrix(conn, "topic", "main", allowed_ids=t_by_id.keys())

    # Build corpus DF for distinguishing terms
    corpus_df: Counter = Counter()
    paper_texts: dict[int, str] = {}
    for pid in pids:
        p = by_id[pid]
        txt = f"{p['title']} {p['key_takeaway']} {p['lemma']}"
        paper_texts[pid] = txt
        toks = {w for w in re.findall(r"[a-z][a-z0-9\-]{2,}", txt.lower()) if w not in STOPWORDS and not w.isdigit()}
        corpus_df.update(toks)

    # Pairwise similarity matrix
    sims = mat @ mat.T
    np.fill_diagonal(sims, -1.0)

    # Seed clusters from highest-density nodes (number of neighbors >= sim_thresh)
    neighbor_counts = (sims >= sim_thresh).sum(axis=1)
    seed_order = neighbor_counts.argsort()[::-1]

    assigned: set[int] = set()
    raw_clusters: list[dict[str, Any]] = []

    for seed in seed_order.tolist():
        if seed in assigned:
            continue
        if neighbor_counts[seed] < min_papers - 1:
            break

        # Gather unassigned neighbors sorted by similarity to seed
        cand_idx = [j for j in np.where(sims[seed] >= sim_thresh)[0].tolist() if j not in assigned]
        cand_idx.sort(key=lambda j: float(sims[seed, j]), reverse=True)

        members = [seed]
        centroid = mat[seed].copy()

        for j in cand_idx:
            if len(members) >= max_cluster_size:
                break
            c_norm = centroid / (np.linalg.norm(centroid) or 1.0)
            if float(mat[j] @ c_norm) >= sim_thresh:
                members.append(j)
                centroid = mat[members].mean(axis=0)

        if len(members) < min_papers:
            continue

        # Check independence of senior authors
        member_papers = [by_id[pids[m]] for m in members]
        groups = {_senior_author_key(p["authors"]) for p in member_papers}
        groups.discard("unknown")
        indep_count = len(groups) if groups else len(member_papers)
        if indep_count < min_independent_groups:
            continue

        assigned.update(members)

        c_vec = mat[members].mean(axis=0)
        c_vec = c_vec / (np.linalg.norm(c_vec) or 1.0)
        cohesion = float((mat[members] @ c_vec).mean())

        nearest_topic, max_t_sim = "", 0.0
        if len(t_ids) > 0:
            ts = t_mat @ c_vec
            bi = int(ts.argmax())
            nearest_topic = t_by_id[t_ids[bi]]["slug"]
            max_t_sim = float(ts[bi])

        recent_n = sum(1 for p in member_papers if (p["date_added"] or "") >= recent_cutoff)
        terms = _distinguishing_terms([paper_texts[pids[m]] for m in members], corpus_df, len(pids))

        # Order member papers by centrality to cluster centroid
        m_scores = [(float(mat[m] @ c_vec), by_id[pids[m]]) for m in members]
        m_scores.sort(key=lambda x: x[0], reverse=True)

        raw_clusters.append(
            {
                "size": len(members),
                "independent_groups": indep_count,
                "recent_half_count": recent_n,
                "cohesion": round(cohesion, 3),
                "nearest_topic": nearest_topic,
                "nearest_topic_sim": round(max_t_sim, 3),
                "distinguishing_terms": terms,
                "papers": [
                    {
                        "slug": p["slug"],
                        "title": p["title"],
                        "venue": p["venue"],
                        "date_added": p["date_added"],
                        "confidence": p["confidence"],
                        "key_takeaway": p["key_takeaway"],
                        "centrality": round(sc, 3),
                    }
                    for sc, p in m_scores
                ],
            }
        )

    # Sort by independent groups, cohesion, recent velocity, and novelty vs already-named topics
    raw_clusters.sort(
        key=lambda c: (
            c["independent_groups"] * c["cohesion"]
            + 0.35 * c["recent_half_count"]
            - (4.0 if c["nearest_topic_sim"] > max_existing_topic_sim else 0.0)
        ),
        reverse=True,
    )
    return {
        "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "days": days,
        "cutoff": cutoff,
        "papers_scanned": len(pids),
        "sim_thresh": sim_thresh,
        "clusters_found": len(raw_clusters),
        "clusters": raw_clusters[:20],
    }
