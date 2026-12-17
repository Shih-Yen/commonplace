"""Local ONNX embeddings (fastembed) stored in SQLite for zero-cost semantic search."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Iterable

import numpy as np

from backend.config import EMBED_DIM, EMBED_MODEL_NAME

_MODEL = None


def get_embedder():
    global _MODEL
    if _MODEL is None:
        from fastembed import TextEmbedding

        _MODEL = TextEmbedding(model_name=EMBED_MODEL_NAME)
    return _MODEL


def embed_texts(texts: list[str], batch_size: int = 64) -> np.ndarray:
    if not texts:
        return np.zeros((0, EMBED_DIM), dtype=np.float32)
    model = get_embedder()
    vecs = list(model.embed(texts, batch_size=batch_size))
    arr = np.asarray(vecs, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


def embed_query(query: str) -> np.ndarray:
    # BGE retrieval prefix improves query-to-passage matching
    q = f"Represent this sentence for searching relevant passages: {query.strip()}"
    return embed_texts([q])[0]


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def pinned_questions(conn: sqlite3.Connection, paper_ids: list[int] | None = None) -> dict[int, list[str]]:
    """Questions of each paper's pinned Ask Q&As (oldest first), for its embedding text."""
    sql = "SELECT paper_id, question FROM paper_ask_exchanges WHERE is_pinned = 1 AND is_discarded = 0"
    args: tuple = ()
    if paper_ids is not None:
        sql += f" AND paper_id IN ({','.join('?' * len(paper_ids))})"
        args = tuple(paper_ids)
    out: dict[int, list[str]] = {}
    try:
        for r in conn.execute(sql + " ORDER BY id", args).fetchall():
            out.setdefault(r[0], []).append(r[1])
    except sqlite3.OperationalError:  # a database that predates Ask history
        return {}
    return out


def paper_embed_text(row: sqlite3.Row, pinned: list[str] | None = None) -> str:
    claims = " ".join(json.loads(row["key_claims_json"] or "[]")[:6])
    tags = ", ".join(json.loads(row["tags_json"] or "[]"))
    datasets = ", ".join(json.loads(row["datasets_json"] or "[]"))
    parts = [
        f"Title: {row['title'] or ''}",
        f"Venue: {row['venue'] or ''} ({(row['pub_date'] or '')[:4]})",
        f"Takeaway: {row['key_takeaway'] or ''}" if row["key_takeaway"] else "",
        f"Lemma: {row['lemma'] or ''}" if row["lemma"] else "",
        f"Plan implication: {row['plan_implication'] or ''}" if row["plan_implication"] else "",
        f"Summary: {(row['summary'] or row['abstract'] or '')[:1400]}",
        f"Claims: {claims[:900]}" if claims else "",
        f"Datasets: {datasets}" if datasets else "",
        f"Tags: {tags}" if tags else "",
        f"Pinned questions: {' | '.join(pinned)[:600]}" if pinned else "",
        f"Notes: {row['user_notes']}" if row["user_notes"] else "",
    ]
    return "\n".join(p for p in parts if p).strip()[:3200]


def concept_embed_text(row: sqlite3.Row) -> str:
    aliases = ", ".join(json.loads(row["aliases_json"] or "[]"))
    parts = [
        f"Concept: {row['canonical_name'] or ''}",
        f"Aliases: {aliases}" if aliases else "",
        f"Overview: {(row['overview'] or '')[:1200]}",
        f"Open questions: {(row['open_questions'] or '')[:400]}" if row["open_questions"] else "",
    ]
    return "\n".join(p for p in parts if p).strip()[:2000]


def topic_embed_text(row: sqlite3.Row) -> str:
    queries = ", ".join(json.loads(row["seed_queries_json"] or "[]"))
    parts = [
        f"Topic: {row['name'] or ''}",
        f"Description: {row['description'] or ''}",
        f"Queries: {queries}" if queries else "",
    ]
    return "\n".join(p for p in parts if p).strip()[:2000]


def survey_embed_text(row: sqlite3.Row) -> str:
    parts = [
        f"Survey: {row['title'] or ''}",
        f"Question: {row['question'] or ''}",
        (row["body_md"] or "")[:2000],
    ]
    return "\n".join(p for p in parts if p).strip()[:2500]


def _upsert_batch(
    conn: sqlite3.Connection,
    entity_type: str,
    field: str,
    items: list[tuple[int, str]],
    batch_size: int = 64,
) -> int:
    existing = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT entity_id, text_hash FROM embeddings WHERE entity_type = ? AND field = ? AND model = ?",
            (entity_type, field, EMBED_MODEL_NAME),
        ).fetchall()
    }
    to_embed: list[tuple[int, str, str]] = []
    for eid, txt in items:
        if not txt.strip():
            continue
        h = text_hash(txt)
        if existing.get(eid) != h:
            to_embed.append((eid, txt, h))

    if not to_embed:
        return 0

    vecs = embed_texts([t for _, t, _ in to_embed], batch_size=batch_size)
    rows = [
        (
            entity_type,
            eid,
            field,
            EMBED_MODEL_NAME,
            int(vecs.shape[1]),
            vecs[i].astype(np.float32).tobytes(),
            h,
        )
        for i, (eid, _, h) in enumerate(to_embed)
    ]
    conn.executemany(
        """
        INSERT INTO embeddings (entity_type, entity_id, field, model, dim, vector, text_hash, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(entity_type, entity_id, field) DO UPDATE SET
            model=excluded.model,
            dim=excluded.dim,
            vector=excluded.vector,
            text_hash=excluded.text_hash,
            updated_at=datetime('now')
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def embed_single_paper(conn: sqlite3.Connection, paper_id: int) -> int:
    row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if not row:
        return 0
    pinned = pinned_questions(conn, [paper_id]).get(paper_id)
    return _upsert_batch(conn, "paper", "main", [(row["id"], paper_embed_text(row, pinned))])


def embed_single_concept(conn: sqlite3.Connection, concept_id: int) -> int:
    row = conn.execute("SELECT * FROM concepts WHERE id = ?", (concept_id,)).fetchone()
    if not row:
        return 0
    return _upsert_batch(conn, "concept", "main", [(row["id"], concept_embed_text(row))])


def embed_single_topic(conn: sqlite3.Connection, topic_id: int) -> int:
    row = conn.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone()
    if not row:
        return 0
    return _upsert_batch(conn, "topic", "main", [(row["id"], topic_embed_text(row))])


def embed_single_survey(conn: sqlite3.Connection, survey_id: int) -> int:
    row = conn.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    if not row:
        return 0
    return _upsert_batch(conn, "survey", "main", [(row["id"], survey_embed_text(row))])


def sync_all_embeddings(conn: sqlite3.Connection, batch_size: int = 64) -> dict[str, int]:
    papers = conn.execute("SELECT * FROM papers").fetchall()
    pinned = pinned_questions(conn)
    n_p = _upsert_batch(
        conn, "paper", "main", [(r["id"], paper_embed_text(r, pinned.get(r["id"]))) for r in papers], batch_size=batch_size
    )

    concepts = conn.execute("SELECT * FROM concepts").fetchall()
    n_c = _upsert_batch(
        conn, "concept", "main", [(r["id"], concept_embed_text(r)) for r in concepts], batch_size=batch_size
    )

    topics = conn.execute("SELECT * FROM topics").fetchall()
    n_t = _upsert_batch(
        conn, "topic", "main", [(r["id"], topic_embed_text(r)) for r in topics], batch_size=batch_size
    )

    surveys = conn.execute("SELECT * FROM surveys").fetchall()
    n_s = _upsert_batch(
        conn, "survey", "main", [(r["id"], survey_embed_text(r)) for r in surveys], batch_size=batch_size
    )
    return {"papers": n_p, "concepts": n_c, "topics": n_t, "surveys": n_s}


def load_embedding_matrix(
    conn: sqlite3.Connection,
    entity_type: str,
    field: str = "main",
    allowed_ids: Iterable[int] | None = None,
) -> tuple[list[int], np.ndarray]:
    if allowed_ids is not None:
        id_set = set(allowed_ids)
        if not id_set:
            return [], np.zeros((0, EMBED_DIM), dtype=np.float32)
    else:
        id_set = None

    rows = conn.execute(
        "SELECT entity_id, vector, dim FROM embeddings WHERE entity_type = ? AND field = ? AND model = ?",
        (entity_type, field, EMBED_MODEL_NAME),
    ).fetchall()

    ids: list[int] = []
    vecs: list[np.ndarray] = []
    for r in rows:
        eid = r["entity_id"]
        if id_set is not None and eid not in id_set:
            continue
        ids.append(eid)
        vecs.append(np.frombuffer(r["vector"], dtype=np.float32))

    if not vecs:
        return [], np.zeros((0, EMBED_DIM), dtype=np.float32)
    return ids, np.vstack(vecs)
