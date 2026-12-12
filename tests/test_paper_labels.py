"""The paper page's Topics and Collections rows: add and remove topics and plans (removals stick
against agents, like concepts), hide collections from the paper page, and concept descriptions for
the concept chips and the add box.
"""
from __future__ import annotations

import uuid
from typing import Any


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


def _paper(slug: str, **extra: Any) -> dict[str, Any]:
    return {
        "slug": slug,
        "title": f"Paper labels test {slug}",
        "authors": "Ada Lovelace",
        "pub_date": "2026-03-01",
        "doi": f"10.5555/pl.{slug}",
        "abstract": "A synthetic abstract for the paper-labels tests.",
        **extra,
    }


def _topic(db: Any, slug: str, description: str = "") -> None:
    # Inserted directly: POST /api/topics would also match existing papers to the new topic.
    db.execute("INSERT INTO topics (slug, name, description) VALUES (?, ?, ?)", (slug, f"Topic {slug}", description))
    db.commit()


def _plan(db: Any, slug: str) -> None:
    db.execute("INSERT INTO research_plans (slug, name, description) VALUES (?, ?, ?)", (slug, f"Plan {slug}", "A plan"))
    db.commit()


def _topics(db: Any, paper_slug: str) -> dict[str, int]:
    """topic slug -> is_primary, for one paper."""
    rows = db.execute(
        """SELECT t.slug, pt.is_primary FROM paper_topics pt JOIN topics t ON t.id = pt.topic_id
           JOIN papers p ON p.id = pt.paper_id WHERE p.slug = ?""",
        (paper_slug,),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _plans(db: Any, paper_slug: str) -> set[str]:
    rows = db.execute(
        """SELECT rp.slug FROM paper_plans pp JOIN research_plans rp ON rp.id = pp.plan_id
           JOIN papers p ON p.id = pp.paper_id WHERE p.slug = ?""",
        (paper_slug,),
    ).fetchall()
    return {r[0] for r in rows}


def test_add_and_remove_topics_keeps_one_primary(client: Any, db: Any) -> None:
    t = _tag()
    a, b, paper = f"pl-ta-{t}", f"pl-tb-{t}", f"pl-p1-{t}"
    _topic(db, a, "About alpha things")
    _topic(db, b)
    _upsert([_paper(paper)])

    r = client.post(f"/api/papers/{paper}/topics", json={"topic_slug": a})
    assert r.status_code == 200, r.text
    assert [(x["slug"], x["is_primary"], x["description"]) for x in r.json()["topics"]] == [(a, 1, "About alpha things")]
    client.post(f"/api/papers/{paper}/topics", json={"topic_slug": b})
    assert _topics(db, paper) == {a: 1, b: 0}

    # Removing the primary topic passes "primary" to the one left.
    r = client.delete(f"/api/papers/{paper}/topics/{a}")
    assert r.status_code == 200, r.text
    assert [(x["slug"], x["is_primary"]) for x in r.json()["topics"]] == [(b, 1)]

    assert client.post(f"/api/papers/{paper}/topics", json={"topic_slug": "no-such-topic"}).status_code == 404
    assert client.delete(f"/api/papers/{paper}/topics/{a}").status_code == 404  # no longer on the paper
    assert client.delete(f"/api/papers/no-such-paper-{t}/topics/{b}").status_code == 404
    assert client.get(f"/api/papers/{paper}").json()["topics"][0]["slug"] == b


def test_removed_topics_and_plans_stay_removed_for_agents(client: Any, db: Any) -> None:
    t = _tag()
    topic, plan, paper = f"pl-st-{t}", f"pl-sp-{t}", f"pl-p2-{t}"
    _topic(db, topic)
    _plan(db, plan)
    _upsert([_paper(paper, topics=[topic], plans=[plan])])
    assert _topics(db, paper) == {topic: 1} and _plans(db, paper) == {plan}

    assert client.delete(f"/api/papers/{paper}/topics/{topic}").status_code == 200
    r = client.delete(f"/api/papers/{paper}/plans/{plan}")
    assert r.status_code == 200, r.text
    assert r.json()["plans"] == []

    # The same paper saved again by an agent: the removed topic and plan are not linked again.
    _upsert([_paper(paper, topics=[topic], plans=[plan])])
    assert _topics(db, paper) == {} and _plans(db, paper) == set()

    # Topic matching that picks papers by hand counts as the user's choice and links it.
    pid = db.execute("SELECT id FROM papers WHERE slug = ?", (paper,)).fetchone()[0]
    r = client.post(f"/api/topics/{topic}/backfill", json={"paper_ids": [pid]})
    assert r.status_code == 200 and r.json()["added"] == 1, r.text
    assert topic in _topics(db, paper)

    # Adding the plan back on the paper page clears the removal; later agent saves keep it.
    assert client.post(f"/api/papers/{paper}/plans", json={"plan_slug": plan}).status_code == 200
    assert not db.execute("SELECT 1 FROM paper_plan_removals WHERE paper_id = ?", (pid,)).fetchone()
    _upsert([_paper(paper, plans=[plan])])
    assert _plans(db, paper) == {plan}
    assert client.post(f"/api/papers/{paper}/plans", json={"plan_slug": "no-such-plan"}).status_code == 404


def test_collections_can_be_hidden_from_the_paper_page(client: Any) -> None:
    t = _tag()
    r = client.post("/api/collections", json={"name": f"Hide me {t}"})
    assert r.status_code == 200, r.text
    slug = r.json()["slug"]

    r = client.patch(f"/api/collections/{slug}", json={"is_hidden": True})
    assert r.status_code == 200 and r.json()["is_hidden"] == 1, r.text
    listed = {c["slug"]: c for c in client.get("/api/collections").json()}
    assert listed[slug]["is_hidden"] == 1
    facets = {c["slug"]: c for c in client.get("/api/facets").json()["collections"]}
    assert facets[slug]["is_hidden"] == 1

    assert client.patch(f"/api/collections/{slug}", json={"is_hidden": False}).json()["is_hidden"] == 0


def test_concept_chips_and_options_carry_descriptions(client: Any, db: Any) -> None:
    t = _tag()
    name, paper, other = f"Described concept {t}", f"pl-p3-{t}", f"pl-p4-{t}"
    overview = f"Links to [[concepts/x-{t}|Another idea]] and **bold** words about {t}."
    _upsert([_paper(paper, concepts=[{"name": name, "overview": overview}]), _paper(other)])

    chips = client.get(f"/api/papers/{paper}").json()["concepts"]
    assert chips[0]["description"] == f"Links to Another idea and bold words about {t}."

    res = client.get(f"/api/papers/{other}/concept-options", params={"q": name}).json()
    assert res["options"][0]["canonical_name"] == name
    assert res["options"][0]["description"] == chips[0]["description"]
