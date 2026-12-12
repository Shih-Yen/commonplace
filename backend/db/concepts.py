"""Embedding-first concept resolution, tiering, and atomic duplicate merging."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

import numpy as np

from backend.config import (
    CONCEPT_AUTO_REUSE_THRESHOLD,
    CONCEPT_HUB_MIN_PAPERS,
    CONCEPT_MERGE_SUGGEST_THRESHOLD,
    CONCEPT_NEW_NEAR_MATCH_THRESHOLD,
    CONCEPT_NEW_WINDOW_DAYS,
    CONCEPT_REVIEW_THRESHOLD,
)
from backend.db.embeddings import embed_single_concept, embed_texts, load_embedding_matrix
from backend.db.schema import sync_concept_fts


def _norm_tokens(text: str) -> set[str]:
    stop = {"for", "of", "in", "on", "to", "the", "a", "an", "and", "vs", "with", "from", "by", "as"}
    toks = re.findall(r"[a-z0-9]+", text.lower())
    return {t for t in toks if t not in stop and len(t) > 1}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)[:80]


def refresh_concept_counts_and_tiers(conn: sqlite3.Connection, concept_ids: list[int] | None = None) -> None:
    if concept_ids:
        ph = ",".join("?" for _ in concept_ids)
        rows = conn.execute(f"SELECT id FROM concepts WHERE id IN ({ph})", concept_ids).fetchall()
    else:
        rows = conn.execute("SELECT id FROM concepts").fetchall()

    for (cid,) in rows:
        cnt = conn.execute("SELECT COUNT(*) FROM paper_concepts WHERE concept_id = ?", (cid,)).fetchone()[0]
        if cnt >= CONCEPT_HUB_MIN_PAPERS:
            tier = "hub"
        elif cnt >= 1:
            tier = "minor"
        else:
            tier = "archive"
        conn.execute("UPDATE concepts SET paper_count = ?, tier = ? WHERE id = ?", (cnt, tier, cid))
    conn.commit()


def resolve_concept(
    conn: sqlite3.Connection,
    candidate_name: str,
    description: str = "",
    top_k: int = 5,
) -> dict[str, Any]:
    """Embedding-gated concept resolver to prevent synonym fragmentation."""
    cand_slug = _slugify(candidate_name)
    cand_norm = candidate_name.strip().lower()
    cand_tokens = _norm_tokens(candidate_name)

    # 1. Exact slug / canonical_name / alias match
    all_concepts = conn.execute(
        "SELECT id, slug, canonical_name, aliases_json, tier, paper_count, overview FROM concepts"
    ).fetchall()
    by_id = {r["id"]: r for r in all_concepts}

    for r in all_concepts:
        aliases = [a.lower() for a in json.loads(r["aliases_json"] or "[]")]
        if (
            r["slug"] == cand_slug
            or r["canonical_name"].strip().lower() == cand_norm
            or cand_norm in aliases
            or cand_slug in {_slugify(a) for a in aliases}
        ):
            return {
                "decision": "reuse",
                "reason": "exact_or_alias_match",
                "matched_concept": {
                    "id": r["id"],
                    "slug": r["slug"],
                    "canonical_name": r["canonical_name"],
                    "tier": r["tier"],
                    "paper_count": r["paper_count"],
                    "similarity": 1.0,
                },
                "candidates": [],
            }

    # 2. Embedding + token-overlap ranking
    emb_ids, mat = load_embedding_matrix(conn, "concept", "main")
    matches: list[dict[str, Any]] = []
    if len(emb_ids) > 0:
        q_text = f"Concept: {candidate_name}\nOverview: {description}" if description else f"Concept: {candidate_name}"
        qvec = embed_texts([q_text])[0]
        sims = mat @ qvec
        top_idx = sims.argsort()[::-1][: max(top_k * 3, 15)]
        for idx in top_idx:
            cid = emb_ids[int(idx)]
            r = by_id.get(cid)
            if not r:
                continue
            cos = float(sims[int(idx)])
            r_tokens = _norm_tokens(r["canonical_name"])
            union = cand_tokens | r_tokens
            jacc = len(cand_tokens & r_tokens) / len(union) if union else 0.0
            # Boost exact token-set permutations (e.g. "game dynamics for multicalibration" vs "multicalibration game dynamics")
            combined = max(cos, 0.96 if (jacc >= 0.85 and len(cand_tokens) >= 2) else cos + 0.08 * jacc)
            matches.append(
                {
                    "id": r["id"],
                    "slug": r["slug"],
                    "canonical_name": r["canonical_name"],
                    "tier": r["tier"],
                    "paper_count": r["paper_count"],
                    "similarity": round(min(combined, 1.0), 4),
                    "cosine": round(cos, 4),
                    "token_jaccard": round(jacc, 3),
                }
            )
        matches.sort(key=lambda m: (m["similarity"], m["paper_count"]), reverse=True)
        matches = matches[:top_k]

    if matches and matches[0]["similarity"] >= CONCEPT_AUTO_REUSE_THRESHOLD:
        return {
            "decision": "reuse",
            "reason": "high_semantic_or_token_overlap",
            "matched_concept": matches[0],
            "candidates": matches,
        }
    if matches and matches[0]["similarity"] >= CONCEPT_REVIEW_THRESHOLD:
        return {
            "decision": "review",
            "reason": "borderline_similarity",
            "matched_concept": matches[0],
            "candidates": matches,
        }
    return {
        "decision": "new_candidate",
        "reason": "distinct_concept",
        "matched_concept": None,
        "candidates": matches,
    }


def _vault_import_finished_utc(conn: sqlite3.Connection) -> str:
    """When the last vault import finished, as UTC 'YYYY-MM-DD HH:MM:SS' ('' if there was none).

    Runs are logged in local time; concepts.created_at is SQLite datetime('now'), which is UTC.
    """
    row = conn.execute("SELECT MAX(finished_at) FROM runs WHERE task_name = 'vault-migration'").fetchone()
    if not row or not row[0]:
        return ""
    try:
        local = datetime.fromisoformat(str(row[0])[:19].replace(" ", "T"))
    except ValueError:
        return ""
    return local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def compute_merge_suggestions(
    conn: sqlite3.Connection,
    threshold: float = CONCEPT_MERGE_SUGGEST_THRESHOLD,
    max_suggestions: int = 300,
    near_match_threshold: float = CONCEPT_NEW_NEAR_MATCH_THRESHOLD,
) -> int:
    """Pairwise embedding + token-permutation pass to surface duplicate concepts."""
    emb_ids, mat = load_embedding_matrix(conn, "concept", "main")
    if len(emb_ids) < 2:
        return 0

    meta = {
        r["id"]: {
            "name": r["canonical_name"],
            "count": r["paper_count"],
            "tokens": _norm_tokens(r["canonical_name"]),
        }
        for r in conn.execute("SELECT id, canonical_name, paper_count FROM concepts").fetchall()
    }

    # Dismissed pairs stay dismissed
    dismissed = {
        (r[0], r[1])
        for r in conn.execute(
            "SELECT source_concept_id, target_concept_id FROM concept_merge_suggestions WHERE status = 'dismissed'"
        ).fetchall()
    }
    dismissed |= {(b, a) for a, b in dismissed}

    sims = mat @ mat.T
    np.fill_diagonal(sims, -1.0)

    # Upper triangle indices above threshold
    i_idx, j_idx = np.where(np.triu(sims, k=1) >= threshold)
    pairs: list[tuple[float, int, int, str]] = []
    for i, j in zip(i_idx.tolist(), j_idx.tolist()):
        id_a, id_b = emb_ids[i], emb_ids[j]
        if (id_a, id_b) in dismissed or id_a not in meta or id_b not in meta:
            continue
        sim = float(sims[i, j])
        ta, tb = meta[id_a]["tokens"], meta[id_b]["tokens"]
        jacc = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
        reason = "token_permutation" if (jacc >= 0.75 and len(ta) >= 2) else "embedding_similarity"
        # Target is the one with more linked papers (tiebreak: shorter name)
        if (meta[id_a]["count"], -len(meta[id_a]["name"])) >= (meta[id_b]["count"], -len(meta[id_b]["name"])):
            target_id, source_id = id_a, id_b
        else:
            target_id, source_id = id_b, id_a
        pairs.append((sim, source_id, target_id, reason))

    # Also catch pure word-order / alias permutations even if overview text diluted cosine slightly
    id_list = [cid for cid in meta if len(meta[cid]["tokens"]) >= 2]
    token_buckets: dict[tuple[str, ...], list[int]] = {}
    for cid in id_list:
        key = tuple(sorted(meta[cid]["tokens"]))
        token_buckets.setdefault(key, []).append(cid)
    seen_pairs = {(s, t) for _, s, t, _ in pairs} | {(t, s) for _, s, t, _ in pairs}
    for bucket in token_buckets.values():
        if len(bucket) < 2:
            continue
        bucket.sort(key=lambda cid: (meta[cid]["count"], -len(meta[cid]["name"])), reverse=True)
        target_id = bucket[0]
        for source_id in bucket[1:]:
            if (source_id, target_id) in dismissed or (source_id, target_id) in seen_pairs:
                continue
            pairs.append((0.97, source_id, target_id, "token_permutation"))
            seen_pairs.add((source_id, target_id))

    # New concepts that still have a single paper and sit close to another concept. They were minted
    # below the auto-reuse threshold (often by the daily feed, which does not adjudicate), so they are
    # the likeliest duplicates; the global threshold above misses them.
    # Concepts brought in by a vault import are not "new": that pool has its own backlog of
    # near-duplicates, hundreds of pairs at this level, which would bury the fresh ones.
    young = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM concepts WHERE paper_count <= 1 AND created_at >= datetime('now', ?) AND created_at > ?",
            (f"-{int(CONCEPT_NEW_WINDOW_DAYS)} days", _vault_import_finished_utc(conn)),
        ).fetchall()
    ]
    if young:
        pos = {cid: i for i, cid in enumerate(emb_ids)}
        for cid in young:
            i = pos.get(cid)
            if i is None:
                continue
            j = int(sims[i].argmax())
            sim = float(sims[i, j])
            other = emb_ids[j]
            if sim < near_match_threshold or other not in meta or cid not in meta:
                continue
            # Fold the new concept into the established one, unless that one has fewer papers.
            if meta[other]["count"] >= meta[cid]["count"]:
                target_id, source_id = other, cid
            else:
                target_id, source_id = cid, other
            if (source_id, target_id) in dismissed or (source_id, target_id) in seen_pairs:
                continue
            pairs.append((sim, source_id, target_id, "new_concept_near_match"))
            seen_pairs.add((source_id, target_id))
            seen_pairs.add((target_id, source_id))

    pairs.sort(key=lambda x: x[0], reverse=True)
    pairs = pairs[:max_suggestions]

    conn.execute("DELETE FROM concept_merge_suggestions WHERE status = 'pending'")
    conn.executemany(
        """
        INSERT OR IGNORE INTO concept_merge_suggestions
            (source_concept_id, target_concept_id, similarity, reason, status)
        VALUES (?, ?, ?, ?, 'pending')
        """,
        [(s, t, round(sim, 4), reason) for sim, s, t, reason in pairs],
    )
    conn.commit()
    return len(pairs)


_OVERVIEW_HEADING = re.compile(r"^##[ \t]+overview[ \t]*$", re.I | re.M)
# A section ends at the next H1/H2 heading or at the first dated finding line a deep read appended.
_SECTION_END = re.compile(r"^(#{1,2}\s|- \[\[[^\]]+\]\] \(\d{4}-\d{2}-\d{2}\):)", re.M)


def replace_overview_section(body_md: str, name: str, overview: str) -> str:
    """Put `overview` into the page's `## Overview` section, adding the section if there is none."""
    overview = overview.strip()
    body = body_md or ""
    if not body.strip():
        return f"# {name}\n\n## Overview\n\n{overview}\n"
    m = _OVERVIEW_HEADING.search(body)
    if m:
        rest = body[m.end():]
        end = _SECTION_END.search(rest)
        tail = rest[end.start():] if end else ""
        return body[: m.end()] + f"\n\n{overview}\n\n" + tail.lstrip("\n")
    title = re.match(r"^#\s+.*$", body, re.M)
    if title and not body[: title.start()].strip():
        return body[: title.end()] + f"\n\n## Overview\n\n{overview}\n\n" + body[title.end():].lstrip("\n")
    return f"## Overview\n\n{overview}\n\n" + body.lstrip("\n")


def write_overview(conn: sqlite3.Connection, concept_id: int, overview: str) -> None:
    """Set a concept's description, keep the previous text, and mark it current as of now."""
    row = conn.execute(
        "SELECT canonical_name, overview, body_md FROM concepts WHERE id = ?", (concept_id,)
    ).fetchone()
    if not row:
        raise ValueError("Concept not found.")
    old = (row["overview"] or "").strip()
    text = overview.strip()
    conn.execute(
        """
        UPDATE concepts
        SET overview = ?, overview_prev = CASE WHEN ? != '' AND ? != ? THEN ? ELSE overview_prev END,
            overview_updated_at = datetime('now'), overview_paper_count = paper_count,
            body_md = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (text, old, old, text, old, replace_overview_section(row["body_md"] or "", row["canonical_name"], text), concept_id),
    )
    sync_concept_fts(conn, concept_id)
    embed_single_concept(conn, concept_id)


def merge_concepts(conn: sqlite3.Connection, source_id: int, target_id: int) -> dict[str, Any]:
    """Atomically merge source concept into target concept, unioning aliases and links."""
    if source_id == target_id:
        raise ValueError("Cannot merge a concept into itself.")
    src = conn.execute("SELECT * FROM concepts WHERE id = ?", (source_id,)).fetchone()
    tgt = conn.execute("SELECT * FROM concepts WHERE id = ?", (target_id,)).fetchone()
    if not src or not tgt:
        raise ValueError("Source or target concept not found.")

    # 1. Union aliases
    tgt_aliases = list(json.loads(tgt["aliases_json"] or "[]"))
    src_aliases = list(json.loads(src["aliases_json"] or "[]"))
    existing_lower = {tgt["canonical_name"].lower(), *(a.lower() for a in tgt_aliases)}
    for candidate in [src["canonical_name"], src["slug"], *src_aliases]:
        if candidate and candidate.lower() not in existing_lower:
            tgt_aliases.append(candidate)
            existing_lower.add(candidate.lower())

    # 2. Merge prose non-destructively
    new_overview = tgt["overview"] or ""
    if src["overview"] and src["overview"].strip() not in new_overview:
        sep = f"\n\n---\n*Merged from {src['canonical_name']}:*\n\n" if new_overview else ""
        new_overview = new_overview + sep + src["overview"].strip()

    new_open_q = tgt["open_questions"] or ""
    if src["open_questions"] and src["open_questions"].strip() not in new_open_q:
        new_open_q = (new_open_q + "\n\n" + src["open_questions"].strip()).strip()

    new_notes = tgt["user_notes"] or ""
    if src["user_notes"] and src["user_notes"].strip() not in new_notes:
        new_notes = (new_notes + "\n\n" + src["user_notes"].strip()).strip()

    new_body = tgt["body_md"] or ""
    if src["body_md"] and src["body_md"].strip() not in new_body:
        new_body = f"{new_body}\n\n---\n\n## Merged from: {src['canonical_name']}\n\n{src['body_md']}".strip()

    # 3. Reassign paper_concepts
    src_links = conn.execute(
        "SELECT paper_id, contribution_note, COALESCE(source, 'agent') AS source FROM paper_concepts WHERE concept_id = ?",
        (source_id,),
    ).fetchall()
    for link in src_links:
        conn.execute(
            "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id, contribution_note, source) VALUES (?, ?, ?, ?)",
            (link["paper_id"], target_id, link["contribution_note"], link["source"]),
        )
    # 3b. Concepts the user removed from a paper (backend/db/paper_concepts.py): the source's
    # removals move to the target before the source's delete would cascade them away, except
    # for papers now linked to the target; a removal of the target from a paper that is now
    # linked to it through the source is dropped.
    conn.execute(
        """
        INSERT OR IGNORE INTO paper_concept_removals (paper_id, concept_id, removed_at)
        SELECT r.paper_id, ?, r.removed_at FROM paper_concept_removals r
        WHERE r.concept_id = ?
          AND NOT EXISTS (SELECT 1 FROM paper_concepts pc WHERE pc.paper_id = r.paper_id AND pc.concept_id = ?)
        """,
        (target_id, source_id, target_id),
    )
    conn.execute(
        """
        DELETE FROM paper_concept_removals
        WHERE concept_id = ? AND paper_id IN (SELECT paper_id FROM paper_concepts WHERE concept_id = ?)
        """,
        (target_id, target_id),
    )

    # 4. Update target & delete source
    conn.execute(
        """
        UPDATE concepts
        SET aliases_json = ?, overview = ?, open_questions = ?, user_notes = ?, body_md = ?,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (json.dumps(tgt_aliases), new_overview, new_open_q, new_notes, new_body, target_id),
    )
    conn.execute(
        "UPDATE concept_merge_suggestions SET status = 'merged' WHERE (source_concept_id = ? AND target_concept_id = ?) OR (source_concept_id = ? AND target_concept_id = ?)",
        (source_id, target_id, target_id, source_id),
    )
    conn.execute("DELETE FROM embeddings WHERE entity_type = 'concept' AND entity_id = ?", (source_id,))
    conn.execute("DELETE FROM concepts_fts WHERE concept_id = ?", (source_id,))
    conn.execute("DELETE FROM concepts WHERE id = ?", (source_id,))
    conn.commit()

    refresh_concept_counts_and_tiers(conn, [target_id])
    sync_concept_fts(conn, target_id)
    embed_single_concept(conn, target_id)
    conn.commit()

    updated = conn.execute("SELECT id, slug, canonical_name, paper_count, tier FROM concepts WHERE id = ?", (target_id,)).fetchone()
    return dict(updated)
