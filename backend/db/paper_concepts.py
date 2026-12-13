"""A paper's concepts as the user sees and edits them on the paper page (docs/plans/paper-concepts.md).

- `link_paper_concept` is the one way to link a paper to a concept. Agents (saves, deep reads,
  the vault import) link with source 'agent' and are refused for a concept the user removed from
  that paper; the user links with source 'user', which clears that removal.
- `unlink_paper_concept` removes a link, records the removal and drops the paper's finding line
  from the concept's page.
- `concept_options` feeds the paper page's add box: suggestions from the paper's most similar
  papers when nothing is typed, otherwise a search of the concept bank that says why each concept
  matched (an alias, or a similar meaning), with "create" offered only when no concept has exactly
  that name or alias.

Suggestions are a shortlist and never link anything on their own: an offline test on the library
(experiments/paper_graph/suggest_test.py on the exp/paper-graph branch) found them useful to pick
from but too unreliable to link automatically.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from typing import Any

import numpy as np

from backend.db.concepts import _slugify, refresh_concept_counts_and_tiers
from backend.db.embeddings import embed_single_concept, load_embedding_matrix
from backend.db.schema import sync_concept_fts
from backend.db.search import search_concepts

SUGGEST_NEIGHBOURS = 20      # similar papers whose concepts are suggested
SUGGEST_MIN_PAPERS = 2       # a suggested concept must already have this many papers
SUGGEST_TOP = 5
OPTIONS_LIMIT = 8
NAME_MIN, NAME_MAX = 2, 120


def is_removed(conn: sqlite3.Connection, paper_id: int, concept_id: int) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM paper_concept_removals WHERE paper_id = ? AND concept_id = ?", (paper_id, concept_id)
        ).fetchone()
    )


def is_hidden(conn: sqlite3.Connection, concept_id: int) -> bool:
    row = conn.execute("SELECT COALESCE(is_hidden, 0) FROM concepts WHERE id = ?", (concept_id,)).fetchone()
    return bool(row and row[0])


def link_paper_concept(
    conn: sqlite3.Connection, paper_id: int, concept_id: int, note: str = "", source: str = "agent"
) -> bool:
    """Link a paper to a concept; False if an agent tries to re-link a concept the user removed
    from this paper, or to link a concept the user hid.

    An existing link keeps its note and source. Does not commit or refresh paper counts.
    """
    if source == "user":
        conn.execute(
            "DELETE FROM paper_concept_removals WHERE paper_id = ? AND concept_id = ?", (paper_id, concept_id)
        )
    elif is_removed(conn, paper_id, concept_id) or is_hidden(conn, concept_id):
        return False
    conn.execute(
        "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id, contribution_note, source) VALUES (?, ?, ?, ?)",
        (paper_id, concept_id, note or "", source),
    )
    return True


def _finding_line(paper_slug: str) -> re.Pattern[str]:
    # Matches the line a deep read appends to a concept page (backend/ingest/writer.py).
    return re.compile(
        rf"^- \[\[{re.escape(paper_slug)}(?:\|[^\]]*)?\]\] \(\d{{4}}-\d{{2}}-\d{{2}}\):.*(?:\n|$)", re.M
    )


def unlink_paper_concept(conn: sqlite3.Connection, paper_id: int, concept_id: int) -> bool:
    """Remove a link and remember the removal; True if the paper was linked. Commits."""
    cur = conn.execute("DELETE FROM paper_concepts WHERE paper_id = ? AND concept_id = ?", (paper_id, concept_id))
    conn.execute(
        "INSERT OR REPLACE INTO paper_concept_removals (paper_id, concept_id) VALUES (?, ?)", (paper_id, concept_id)
    )
    prow = conn.execute("SELECT slug FROM papers WHERE id = ?", (paper_id,)).fetchone()
    crow = conn.execute("SELECT body_md FROM concepts WHERE id = ?", (concept_id,)).fetchone()
    if prow and crow and crow["body_md"]:
        body = _finding_line(prow["slug"]).sub("", crow["body_md"])
        if body != crow["body_md"]:
            body = re.sub(r"\n{3,}", "\n\n", body).rstrip() + "\n"
            conn.execute("UPDATE concepts SET body_md = ?, updated_at = datetime('now') WHERE id = ?", (body, concept_id))
            sync_concept_fts(conn, concept_id)
    conn.commit()
    refresh_concept_counts_and_tiers(conn, [concept_id])
    return cur.rowcount > 0


def exact_concept(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """The concept whose slug, name or alias is exactly `name` (case-insensitive), if any."""
    norm = name.strip().lower()
    slug = _slugify(name)
    if not norm:
        return None
    row = conn.execute(
        "SELECT * FROM concepts WHERE lower(canonical_name) = ? OR (slug = ? AND slug != '')", (norm, slug)
    ).fetchone()
    if row:
        return row
    for r in conn.execute("SELECT * FROM concepts WHERE aliases_json NOT IN ('', '[]')"):
        aliases = json.loads(r["aliases_json"] or "[]")
        if any(a.strip().lower() == norm or (slug and _slugify(a) == slug) for a in aliases):
            return r
    return None


def create_concept(conn: sqlite3.Connection, name: str) -> int:
    """A minor concept with a name only; the daily run writes its description (rf concept-queue)."""
    name = name.strip()
    slug = _slugify(name) or "concept-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    base, n = slug, 2
    while conn.execute("SELECT 1 FROM concepts WHERE slug = ?", (slug,)).fetchone():
        slug = f"{base}-{n}"
        n += 1
    cur = conn.execute(
        """
        INSERT INTO concepts (slug, canonical_name, aliases_json, tier, overview, body_md)
        VALUES (?, ?, '[]', 'minor', '', ?)
        """,
        (slug, name, f"# {name}\n"),
    )
    cid = int(cur.lastrowid)
    conn.commit()
    sync_concept_fts(conn, cid)
    embed_single_concept(conn, cid)
    return cid


DESCRIPTION_MAX = 600


def plain_description(text: str, limit: int = DESCRIPTION_MAX) -> str:
    """A concept description as plain text for a hover: wiki links shown as their names, shortened."""
    t = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", text or "")
    # A bare [[concepts/some-idea]] or [[paper-slug]] reads as "some idea" / "paper slug".
    t = re.sub(r"\[\[(?:concepts/)?([^\]]+)\]\]", lambda m: m.group(1).replace("-", " "), t)
    t = re.sub(r"^#+\s*", "", t, flags=re.M)
    t = re.sub(r"\*\*|`", "", t)
    t = re.sub(r"(?<![\w*])\*(\S(?:[^*]*\S)?)\*(?![\w*])", r"\1", t)  # *emphasis*
    t = " ".join(t.split())
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _add_descriptions(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    slugs = [it["slug"] for it in items]
    if not slugs:
        return items
    ph = ",".join("?" for _ in slugs)
    desc = {r[0]: r[1] for r in conn.execute(f"SELECT slug, overview FROM concepts WHERE slug IN ({ph})", slugs)}
    for it in items:
        it["description"] = plain_description(desc.get(it["slug"]) or "")
    return items


def paper_concepts(conn: sqlite3.Connection, paper_id: int) -> list[dict[str, Any]]:
    items = [
        dict(r)
        for r in conn.execute(
            """
            SELECT c.id, c.slug, c.canonical_name, c.tier, c.paper_count, pc.contribution_note,
                   COALESCE(pc.source, 'agent') AS source
            FROM paper_concepts pc JOIN concepts c ON c.id = pc.concept_id
            WHERE pc.paper_id = ? AND COALESCE(c.is_hidden, 0) = 0 ORDER BY c.paper_count DESC
            """,
            (paper_id,),
        )
    ]
    return _add_descriptions(conn, items)


def _excluded(conn: sqlite3.Connection, paper_id: int) -> set[int]:
    linked = {r[0] for r in conn.execute("SELECT concept_id FROM paper_concepts WHERE paper_id = ?", (paper_id,))}
    removed = {
        r[0] for r in conn.execute("SELECT concept_id FROM paper_concept_removals WHERE paper_id = ?", (paper_id,))
    }
    return linked | removed


def suggest_concepts(conn: sqlite3.Connection, paper_id: int, top: int = SUGGEST_TOP) -> list[dict[str, Any]]:
    """Concepts carried by the paper's most similar papers, as a shortlist to pick from."""
    ids, mat = load_embedding_matrix(conn, "paper", "main")
    if paper_id not in ids or len(ids) < 2:
        return []
    links: dict[int, set[int]] = defaultdict(set)
    for pid, cid in conn.execute("SELECT paper_id, concept_id FROM paper_concepts"):
        links[pid].add(cid)
    real = {
        r[0]
        for r in conn.execute(
            "SELECT id FROM papers WHERE COALESCE(is_non_paper, 0) = 0 AND COALESCE(is_archived, 0) = 0"
        )
    }
    mat = mat / (np.linalg.norm(mat, axis=1, keepdims=True) + 1e-9)
    sims = mat @ mat[ids.index(paper_id)]
    pool = [i for i, pid in enumerate(ids) if pid != paper_id and pid in real and links.get(pid)]
    if not pool:
        return []
    pool.sort(key=lambda i: -float(sims[i]))
    nbrs = pool[:SUGGEST_NEIGHBOURS]
    weights = {i: max(float(sims[i]), 0.0) for i in nbrs}
    total = sum(weights.values()) or 1.0
    score: dict[int, float] = defaultdict(float)
    seen: dict[int, int] = defaultdict(int)
    for i in nbrs:
        for cid in links[ids[i]]:
            score[cid] += weights[i] / total
            seen[cid] += 1
    skip = _excluded(conn, paper_id)
    cand = [cid for cid in score if cid not in skip]
    if not cand:
        return []
    ph = ",".join("?" for _ in cand)
    rows = {
        r["id"]: r
        for r in conn.execute(
            f"SELECT id, slug, canonical_name, tier, paper_count FROM concepts WHERE id IN ({ph})"
            " AND COALESCE(is_hidden, 0) = 0",
            cand,
        )
    }
    out = []
    for cid in sorted(cand, key=lambda c: (-score[c], c)):
        r = rows.get(cid)
        if not r or r["tier"] == "archive" or (r["paper_count"] or 0) < SUGGEST_MIN_PAPERS:
            continue
        out.append(
            {
                "slug": r["slug"],
                "canonical_name": r["canonical_name"],
                "paper_count": r["paper_count"],
                "score": round(score[cid], 3),
                "why": f"in {seen[cid]} of {len(nbrs)} similar papers",
            }
        )
        if len(out) >= top:
            break
    return out


def _why(q: str, name: str, aliases: list[str]) -> str:
    """Why a concept matched the typed text, when its name does not already show it."""
    ql, nl = q.lower(), name.lower()
    if ql in nl:
        return ""
    for a in sorted(aliases, key=lambda a: a.strip().lower() != ql):  # an exact alias first
        if ql in a.lower():
            return f"alias: {a}"
    if any(w in nl for w in re.findall(r"[a-z0-9]{3,}", ql)):
        return ""
    return "similar meaning"


def concept_options(conn: sqlite3.Connection, paper_id: int, q: str = "", limit: int = OPTIONS_LIMIT) -> dict[str, Any]:
    """What the paper page's add box lists: suggestions, or bank matches for the typed text."""
    q = (q or "").strip()
    if not q:
        suggested = _add_descriptions(conn, suggest_concepts(conn, paper_id))
        return {"query": "", "options": suggested, "create": None, "already_linked": None}
    linked = {r[0] for r in conn.execute("SELECT concept_id FROM paper_concepts WHERE paper_id = ?", (paper_id,))}
    exact = exact_concept(conn, q)
    hidden = exact["canonical_name"] if exact and exact["is_hidden"] else None
    options: list[dict[str, Any]] = []
    if exact and exact["id"] not in linked and not hidden:
        aliases = json.loads(exact["aliases_json"] or "[]")
        options.append(
            {
                "slug": exact["slug"],
                "canonical_name": exact["canonical_name"],
                "paper_count": exact["paper_count"],
                "why": "" if exact["canonical_name"].strip().lower() == q.lower() else _why(q, exact["canonical_name"], aliases),
                "exact": True,
            }
        )
    found = search_concepts(conn, query=q, tier="all", limit=limit + len(linked) + 4)
    for it in found["items"]:
        if len(options) >= limit:
            break
        if it["id"] in linked or it["tier"] == "archive" or (exact and it["id"] == exact["id"]):
            continue
        options.append(
            {
                "slug": it["slug"],
                "canonical_name": it["canonical_name"],
                "paper_count": it["paper_count"],
                "why": _why(q, it["canonical_name"], it.get("aliases") or []),
                "exact": False,
            }
        )
    return {
        "query": q,
        "options": _add_descriptions(conn, options),
        "create": None if exact else q,
        "already_linked": exact["canonical_name"] if exact and exact["id"] in linked and not hidden else None,
        # The typed name is a concept you hid: show it again from its concept page to use it.
        "hidden": hidden,
    }


def add_concept_to_paper(
    conn: sqlite3.Connection, paper_id: int, concept_slug: str = "", name: str = ""
) -> dict[str, Any]:
    """The user's add: an existing concept by slug, or by name (an exact name/alias reuses it).

    Raises LookupError for an unknown slug and ValueError for a name outside NAME_MIN..NAME_MAX
    characters.
    """
    created = False
    if concept_slug:
        row = conn.execute("SELECT id FROM concepts WHERE slug = ?", (concept_slug,)).fetchone()
        if not row:
            raise LookupError("Concept not found")
        cid = int(row["id"])
    else:
        name = re.sub(r"\s+", " ", name or "").strip()
        if not (NAME_MIN <= len(name) <= NAME_MAX):
            raise ValueError(f"A concept name needs {NAME_MIN}-{NAME_MAX} characters.")
        row = exact_concept(conn, name)
        if row:
            cid = int(row["id"])
        else:
            cid = create_concept(conn, name)
            created = True
    if is_hidden(conn, cid):
        raise ValueError("That concept is hidden. Show it again from its concept page to add it to papers.")
    link_paper_concept(conn, paper_id, cid, source="user")
    conn.commit()
    refresh_concept_counts_and_tiers(conn, [cid])
    slug = conn.execute("SELECT slug FROM concepts WHERE id = ?", (cid,)).fetchone()["slug"]
    return {"concept_slug": slug, "created": created}
