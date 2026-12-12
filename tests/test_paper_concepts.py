"""A paper's concepts on the paper page: add, remove, create, suggestions (docs/plans/paper-concepts.md).

The schema change (paper_concepts.source, paper_concept_removals) is covered by the v1.0.0 upgrade
test in test_schema.py, which checks an upgraded database against a fresh one.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

import numpy as np


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _upsert(items: list[dict[str, Any]]) -> None:
    from backend.db.schema import get_conn
    from backend.ingest.writer import upsert_papers_batch

    conn = get_conn()
    try:
        upsert_papers_batch(conn, items)
    finally:
        conn.close()


def _paper(slug: str, concepts: list[Any] | None = None) -> dict[str, Any]:
    return {
        "slug": slug,
        "title": f"Paper concepts test {slug}",
        "authors": "Ada Lovelace",
        "pub_date": "2026-03-01",
        "doi": f"10.5555/pc.{slug}",
        "abstract": "A synthetic abstract for the paper-concepts tests.",
        "concepts": concepts or [],
    }


def _concept_id(db: Any, name: str) -> int:
    return int(db.execute("SELECT id FROM concepts WHERE canonical_name = ?", (name,)).fetchone()[0])


def _concept_slug(db: Any, name: str) -> str:
    return db.execute("SELECT slug FROM concepts WHERE canonical_name = ?", (name,)).fetchone()[0]


def _linked(db: Any, paper_slug: str) -> dict[str, str]:
    """concept name -> source, for one paper."""
    rows = db.execute(
        """SELECT c.canonical_name, pc.source FROM paper_concepts pc
           JOIN concepts c ON c.id = pc.concept_id JOIN papers p ON p.id = pc.paper_id
           WHERE p.slug = ?""",
        (paper_slug,),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _removed(db: Any, paper_slug: str, concept_name: str) -> bool:
    return bool(
        db.execute(
            """SELECT 1 FROM paper_concept_removals r JOIN papers p ON p.id = r.paper_id
               JOIN concepts c ON c.id = r.concept_id WHERE p.slug = ? AND c.canonical_name = ?""",
            (paper_slug, concept_name),
        ).fetchone()
    )


def test_add_existing_concept_links_it_as_the_user(client: Any, db: Any) -> None:
    t = _tag()
    name = f"Alpha concept {t}"
    _upsert([_paper(f"pc-a1-{t}", [name]), _paper(f"pc-a2-{t}")])
    assert _linked(db, f"pc-a1-{t}") == {name: "agent"}

    r = client.post(f"/api/papers/pc-a2-{t}/concepts", json={"concept_slug": _concept_slug(db, name)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] is False
    mine = [c for c in body["concepts"] if c["canonical_name"] == name]
    assert mine and mine[0]["source"] == "user" and mine[0]["paper_count"] == 2
    # The paper page reads the same list.
    detail = client.get(f"/api/papers/pc-a2-{t}").json()
    assert [c["source"] for c in detail["concepts"] if c["canonical_name"] == name] == ["user"]


def test_bad_requests(client: Any, db: Any) -> None:
    t = _tag()
    _upsert([_paper(f"pc-bad-{t}")])
    assert client.post(f"/api/papers/pc-bad-{t}/concepts", json={}).status_code == 400
    assert client.post(f"/api/papers/pc-bad-{t}/concepts", json={"name": "x"}).status_code == 400
    assert client.post(f"/api/papers/pc-bad-{t}/concepts", json={"concept_slug": "no-such-concept"}).status_code == 404
    assert client.post("/api/papers/no-such-paper/concepts", json={"name": "Whatever"}).status_code == 404
    assert client.delete(f"/api/papers/pc-bad-{t}/concepts/no-such-concept").status_code == 404


def test_remove_sticks_against_agents_and_drops_the_finding(client: Any, db: Any) -> None:
    from backend.ingest.writer import save_deep_read

    t = _tag()
    keep, gone = f"Keep concept {t}", f"Gone concept {t}"
    slug = f"pc-r-{t}"
    _upsert([_paper(slug, [keep, gone])])
    save_deep_read(db, slug, {"body_md": "x", "concepts": [{"name": gone, "append_findings": "First finding."}]})
    gone_id = _concept_id(db, gone)
    assert f"[[{slug}]]" in db.execute("SELECT body_md FROM concepts WHERE id = ?", (gone_id,)).fetchone()[0]

    r = client.delete(f"/api/papers/{slug}/concepts/{_concept_slug(db, gone)}")
    assert r.status_code == 200, r.text
    assert [c["canonical_name"] for c in r.json()["concepts"]] == [keep]
    assert _removed(db, slug, gone)
    row = db.execute("SELECT body_md, paper_count, tier FROM concepts WHERE id = ?", (gone_id,)).fetchone()
    assert f"[[{slug}]]" not in row["body_md"]
    assert (row["paper_count"], row["tier"]) == (0, "archive")

    # A later save and a later deep read both name the removed concept: it stays off this paper,
    # and the deep read adds no finding for it. Other concepts in the same save still link.
    other = f"Other concept {t}"
    _upsert([_paper(slug, [gone, other])])
    save_deep_read(db, slug, {"body_md": "y", "concepts": [{"name": gone, "append_findings": "Second finding."}]})
    assert set(_linked(db, slug)) == {keep, other}
    assert "Second finding" not in db.execute("SELECT body_md FROM concepts WHERE id = ?", (gone_id,)).fetchone()[0]

    # Adding it back yourself clears the removal.
    r = client.post(f"/api/papers/{slug}/concepts", json={"concept_slug": _concept_slug(db, gone)})
    assert r.status_code == 200
    assert _linked(db, slug)[gone] == "user"
    assert not _removed(db, slug, gone)


def test_create_by_name_reuses_exact_names_and_aliases(client: Any, db: Any) -> None:
    from backend.db.schema import sync_concept_fts
    from backend.ingest.concept_upkeep import concept_queue

    t = _tag()
    slug = f"pc-c-{t}"
    _upsert([_paper(slug), _paper(f"pc-c2-{t}", [f"Uncertainty quantification {t}"])])
    uq_id = _concept_id(db, f"Uncertainty quantification {t}")
    db.execute("UPDATE concepts SET aliases_json = ? WHERE id = ?", (json.dumps([f"UQ {t}"]), uq_id))
    db.commit()
    sync_concept_fts(db, uq_id)
    db.commit()

    # An alias, typed in another case, reuses the concept.
    r = client.post(f"/api/papers/{slug}/concepts", json={"name": f"  uq {t} "})
    assert r.status_code == 200, r.text
    assert r.json()["created"] is False
    assert r.json()["concept_slug"] == _concept_slug(db, f"Uncertainty quantification {t}")

    # A new name makes a minor concept with a name only; the daily run is asked to describe it.
    new = f"Brand new concept {t}"
    r = client.post(f"/api/papers/{slug}/concepts", json={"name": new})
    assert r.status_code == 200 and r.json()["created"] is True
    row = db.execute("SELECT slug, tier, overview, paper_count FROM concepts WHERE canonical_name = ?", (new,)).fetchone()
    assert (row["tier"], row["overview"], row["paper_count"]) == ("minor", "", 1)
    queued = {d["slug"]: d["reason"] for d in concept_queue(db, limit=10_000)["items"]}
    assert queued.get(row["slug"]) == "missing"

    # Naming it again does not make a second one.
    r = client.post(f"/api/papers/pc-c2-{t}/concepts", json={"name": new.upper()})
    assert r.json()["created"] is False
    assert db.execute("SELECT COUNT(*) FROM concepts WHERE lower(canonical_name) = lower(?)", (new,)).fetchone()[0] == 1


def test_merge_carries_removals_to_the_target(client: Any, db: Any) -> None:
    from backend.db.concepts import merge_concepts

    t = _tag()
    src, tgt = f"Merge source {t}", f"Merge target {t}"
    p1, p2, p3 = f"pc-m1-{t}", f"pc-m2-{t}", f"pc-m3-{t}"
    _upsert([_paper(p1, [src]), _paper(p2, [src, tgt]), _paper(p3, [src, tgt])])
    src_slug, tgt_slug = _concept_slug(db, src), _concept_slug(db, tgt)
    assert client.delete(f"/api/papers/{p1}/concepts/{src_slug}").status_code == 200  # p1: removal moves
    assert client.delete(f"/api/papers/{p2}/concepts/{src_slug}").status_code == 200  # p2: linked to target
    assert client.delete(f"/api/papers/{p3}/concepts/{tgt_slug}").status_code == 200  # p3: relinked via source

    merge_concepts(db, _concept_id(db, src), _concept_id(db, tgt))

    assert _removed(db, p1, tgt) and tgt not in _linked(db, p1)
    assert not _removed(db, p2, tgt) and tgt in _linked(db, p2)
    assert not _removed(db, p3, tgt) and tgt in _linked(db, p3)
    assert db.execute(
        "SELECT COUNT(*) FROM paper_concept_removals WHERE concept_id NOT IN (SELECT id FROM concepts)"
    ).fetchone()[0] == 0


def _set_vector(db: Any, paper_slug: str, vec: np.ndarray) -> None:
    pid = db.execute("SELECT id FROM papers WHERE slug = ?", (paper_slug,)).fetchone()[0]
    db.execute(
        "UPDATE embeddings SET vector = ? WHERE entity_type = 'paper' AND field = 'main' AND entity_id = ?",
        (vec.astype(np.float32).tobytes(), pid),
    )
    db.commit()


def test_suggestions_come_from_similar_papers_and_skip_what_does_not_fit(client: Any, db: Any) -> None:
    from backend.config import EMBED_DIM

    t = _tag()
    alpha, beta, gamma, delta = (f"{w} suggestion {t}" for w in ("Alpha", "Beta", "Gamma", "Delta"))
    target = f"pc-s-{t}"
    nbrs = [f"pc-sn{i}-{t}" for i in range(4)]
    _upsert(
        [
            _paper(target, [delta]),
            _paper(nbrs[0], [alpha, beta, gamma, delta]),
            _paper(nbrs[1], [alpha, gamma]),
            _paper(nbrs[2], [alpha]),
            _paper(nbrs[3], [gamma]),
        ]
    )
    # Make the four neighbours the target's nearest papers.
    rng = np.random.default_rng(7)
    base = rng.standard_normal(EMBED_DIM)
    _set_vector(db, target, base)
    for s in nbrs:
        _set_vector(db, s, base + 0.05 * rng.standard_normal(EMBED_DIM))
    # Gamma was on the paper once and the user removed it.
    assert client.post(f"/api/papers/{target}/concepts", json={"concept_slug": _concept_slug(db, gamma)}).status_code == 200
    assert client.delete(f"/api/papers/{target}/concepts/{_concept_slug(db, gamma)}").status_code == 200

    res = client.get(f"/api/papers/{target}/concept-options").json()
    names = [o["canonical_name"] for o in res["options"]]
    assert names and names[0] == alpha
    assert re.fullmatch(r"in 3 of \d+ similar papers", res["options"][0]["why"])
    assert beta not in names  # only one paper carries it
    assert gamma not in names  # removed from this paper
    assert delta not in names  # already on it
    assert res["create"] is None


def test_typing_searches_the_bank_and_explains_matches(client: Any, db: Any) -> None:
    from backend.db.schema import sync_concept_fts

    t = _tag()
    slug, other = f"pc-t-{t}", f"pc-t2-{t}"
    name = f"Conformal prediction zeta{t}"
    _upsert([_paper(slug), _paper(other, [name])])
    cid = _concept_id(db, name)
    db.execute("UPDATE concepts SET aliases_json = ? WHERE id = ?", (json.dumps([f"CP zeta{t}"]), cid))
    db.commit()
    sync_concept_fts(db, cid)
    db.commit()

    res = client.get(f"/api/papers/{slug}/concept-options", params={"q": f"CP zeta{t}"}).json()
    first = res["options"][0]
    assert first["canonical_name"] == name and first["exact"] is True
    assert first["why"] == f"alias: CP zeta{t}"
    assert res["create"] is None  # an exact alias is never offered as a new concept

    res = client.get(f"/api/papers/{slug}/concept-options", params={"q": f"zeta{t}"}).json()
    assert name in [o["canonical_name"] for o in res["options"]]
    assert res["create"] == f"zeta{t}"

    # Once it is on the paper, the box says so instead of listing it.
    client.post(f"/api/papers/{slug}/concepts", json={"concept_slug": _concept_slug(db, name)})
    res = client.get(f"/api/papers/{slug}/concept-options", params={"q": name}).json()
    assert name not in [o["canonical_name"] for o in res["options"]]
    assert res["already_linked"] == name and res["create"] is None
