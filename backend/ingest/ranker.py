"""Two-stage deduplication and dynamic embedding-based candidate ranker."""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from typing import Any

import numpy as np

from backend.db.embeddings import embed_texts, load_embedding_matrix
from backend.ingest.provenance import classify_venue_tier, enrich_shortlist_provenance


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def deduplicate_candidates(
    conn: sqlite3.Connection, candidates: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deduplicate candidates both against SQLite `papers` and within the batch itself."""
    existing = conn.execute("SELECT slug, title, doi, arxiv_id, biorxiv_id, url FROM papers").fetchall()
    by_doi = {r["doi"].lower(): r["slug"] for r in existing if r["doi"]}
    by_arxiv = {r["arxiv_id"].lower(): r["slug"] for r in existing if r["arxiv_id"]}
    by_bio = {r["biorxiv_id"].lower(): r["slug"] for r in existing if r["biorxiv_id"]}
    by_url = {r["url"].rstrip("/").lower(): r["slug"] for r in existing if r["url"]}
    existing_titles = [(_norm_title(r["title"]), r["slug"]) for r in existing]

    seen_doi: set[str] = set()
    seen_arx: set[str] = set()
    seen_title: set[str] = set()

    fresh: list[dict[str, Any]] = []
    dupes: list[dict[str, Any]] = []

    for c in candidates:
        doi = (c.get("doi") or "").replace("https://doi.org/", "").lower().strip()
        aid = (c.get("arxiv_id") or "").lower().strip()
        bid = (c.get("biorxiv_id") or "").lower().strip()
        url = (c.get("url") or "").rstrip("/").lower().strip()
        nt = _norm_title(c.get("title", ""))

        # Intra-batch dedup
        if (doi and doi in seen_doi) or (aid and aid in seen_arx) or (nt and nt in seen_title):
            continue

        matched_slug, matched_by = None, None
        if doi and doi in by_doi:
            matched_slug, matched_by = by_doi[doi], "doi"
        elif aid and aid in by_arxiv:
            matched_slug, matched_by = by_arxiv[aid], "arxiv_id"
        elif bid and bid in by_bio:
            matched_slug, matched_by = by_bio[bid], "biorxiv_id"
        elif url and url in by_url:
            matched_slug, matched_by = by_url[url], "url"
        elif len(nt) > 15:
            for et, eslug in existing_titles:
                if abs(len(nt) - len(et)) <= 16 and difflib.SequenceMatcher(None, nt, et).ratio() >= 0.88:
                    matched_slug, matched_by = eslug, "fuzzy_title"
                    break

        if matched_slug:
            dupes.append({"title": c.get("title"), "matched_slug": matched_slug, "matched_by": matched_by})
            continue

        if doi:
            seen_doi.add(doi)
        if aid:
            seen_arx.add(aid)
        if nt:
            seen_title.add(nt)
        fresh.append(c)

    return fresh, dupes


def rank_candidates_dynamically(
    conn: sqlite3.Connection,
    candidates: list[dict[str, Any]],
    top_k: int = 50,
    min_topic_sim: float = 0.64,
) -> list[dict[str, Any]]:
    """Rank deduplicated candidates against active Topics + starred taste + downvote penalty."""
    if not candidates:
        return []

    # 1. Load active topic embeddings
    topics = conn.execute(
        "SELECT id, slug, name, tier FROM topics WHERE is_active = 1 ORDER BY sort_order ASC"
    ).fetchall()
    topic_by_id = {r["id"]: dict(r) for r in topics}
    t_ids, t_mat = load_embedding_matrix(conn, "topic", "main", allowed_ids=topic_by_id.keys())
    if len(t_ids) == 0:
        return candidates[:top_k]

    # 2. Load positive taste centroid (recent starred papers) and negative centroid (downvoted papers)
    pos_ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM papers WHERE is_starred = 1 OR user_feedback > 0 ORDER BY date_added DESC LIMIT 120"
        ).fetchall()
    ]
    neg_ids = [
        r[0] for r in conn.execute("SELECT id FROM papers WHERE user_feedback < 0 LIMIT 120").fetchall()
    ]
    _, pos_mat = load_embedding_matrix(conn, "paper", "main", allowed_ids=pos_ids) if pos_ids else ([], np.zeros((0, 384)))
    _, neg_mat = load_embedding_matrix(conn, "paper", "main", allowed_ids=neg_ids) if neg_ids else ([], np.zeros((0, 384)))

    pos_centroid = None
    if len(pos_mat) > 0:
        c = pos_mat.mean(axis=0)
        pos_centroid = c / (np.linalg.norm(c) or 1.0)

    # 3. Curated journals & tracked researchers from `sources` table for confidence heuristics
    curated_journals = {
        r[0].lower()
        for r in conn.execute("SELECT name FROM sources WHERE is_active = 1 AND kind = 'journal'").fetchall()
    }
    tracked_researchers = [
        r[0].lower()
        for r in conn.execute(
            """
            SELECT DISTINCT r.name FROM researchers r
            JOIN topic_researchers tr ON tr.researcher_id = r.id
            WHERE tr.status = 'pinned' AND r.is_active = 1
            UNION
            SELECT name FROM sources WHERE is_active = 1 AND kind = 'researcher'
            """
        ).fetchall()
    ]

    # 4. Embed all candidates locally via fastembed
    texts = [
        f"Title: {c.get('title', '')}\nVenue: {c.get('venue', '')}\nAbstract: {(c.get('abstract') or '')[:1400]}"
        for c in candidates
    ]
    c_mat = embed_texts(texts, batch_size=64)

    # 5. Score candidates against topics + taste
    topic_sims = c_mat @ t_mat.T  # shape (N_cands, N_topics)
    pos_sims = (c_mat @ pos_centroid) if pos_centroid is not None else np.zeros(len(candidates))
    neg_max = (c_mat @ neg_mat.T).max(axis=1) if len(neg_mat) > 0 else np.zeros(len(candidates))

    tier_weight = {"core": 0.05, "active": 0.03, "watch": 0.01, "broader": 0.0}
    ranked: list[dict[str, Any]] = []

    for i, cand in enumerate(candidates):
        sims_row = topic_sims[i]
        order = sims_row.argsort()[::-1]
        best_idx = int(order[0])
        best_sim = float(sims_row[best_idx])
        if best_sim < min_topic_sim:
            continue

        matched_topics = []
        best_tier_boost = 0.0
        for tidx in order[:3]:
            s = float(sims_row[int(tidx)])
            if s >= max(min_topic_sim, best_sim - 0.05):
                tmeta = topic_by_id[t_ids[int(tidx)]]
                matched_topics.append({"slug": tmeta["slug"], "name": tmeta["name"], "tier": tmeta["tier"], "sim": round(s, 3)})
                best_tier_boost = max(best_tier_boost, tier_weight.get(tmeta["tier"], 0.0))

        # Heuristic venue tier & confidence pre-score
        vt = classify_venue_tier(
            venue=cand.get("venue") or "",
            doi=cand.get("doi") or "",
            arxiv_id=cand.get("arxiv_id") or "",
            biorxiv_id=cand.get("biorxiv_id") or "",
        )
        venue_l = (cand.get("venue") or "").lower()
        authors_l = (cand.get("authors") or "").lower()
        text_l = f"{cand.get('title', '')} {cand.get('abstract', '')} {cand.get('comment', '')}".lower()
        reasons = []
        conf = "medium"
        venue_boost = 0.0
        if vt["source_type"] == "caution_venue":
            conf = "low"
            venue_boost = -0.09
            reasons.append(f"caution-venue:{cand.get('venue')}")
        elif vt["source_type"] == "peer_reviewed" and vt["venue_tier"] == 1:
            conf = "high"
            venue_boost = 0.04
            reasons.append(f"tier1-peer-reviewed:{cand.get('venue')}")
        elif vt["source_type"] == "peer_reviewed" and vt["venue_tier"] == 2:
            conf = "medium"
            venue_boost = 0.015
            reasons.append(f"tier2-peer-reviewed:{cand.get('venue')}")
        elif any(j in venue_l for j in curated_journals if len(j) > 3):
            conf = "high"
            venue_boost = 0.03
            reasons.append(f"venue:{cand.get('venue')}")
        if any(res in authors_l for res in tracked_researchers if len(res) > 4):
            if conf != "low":
                conf = "high"
            reasons.append("tracked-researcher")
        if re.search(r"github\.com/|huggingface\.co/|code (?:is )?(?:available|released|public)", text_l):
            reasons.append("code-claimed")
        if re.search(r"external validation|multi-?cent(?:er|re)|prospective|randomi[sz]ed", text_l):
            reasons.append("strong-validation")

        taste_boost = 0.12 * float(pos_sims[i])
        neg_penalty = 0.15 * max(0.0, float(neg_max[i]) - 0.78)
        final_score = best_sim + best_tier_boost + venue_boost + taste_boost - neg_penalty

        ranked.append(
            {
                **cand,
                "source_type": vt["source_type"],
                "venue_tier": vt["venue_tier"],
                "rank_score": round(final_score, 4),
                "top_topic_sim": round(best_sim, 3),
                "taste_sim": round(float(pos_sims[i]), 3),
                "matched_topics": matched_topics,
                "draft_confidence": conf,
                "draft_confidence_reason": ", ".join(reasons) or "preprint",
            }
        )

    ranked.sort(key=lambda x: x["rank_score"], reverse=True)
    shortlist = ranked[:top_k]
    return enrich_shortlist_provenance(shortlist, max_preprint_checks=20)
