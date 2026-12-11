"""Custom collections: create, rename, recolor and delete (Roadmap: Customizable Workflow Collections / Tags)."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Callable

from backend.db.schema import init_db


def _facet(client: Any, slug: str) -> dict[str, Any] | None:
    return next((c for c in client.get("/api/facets").json()["collections"] if c["slug"] == slug), None)


def _in_collection(client: Any, slug: str) -> set[str]:
    r = client.get("/api/papers", params={"collection": slug, "limit": 200})
    assert r.status_code == 200, r.text
    return {p["slug"] for p in r.json()["items"]}


def test_create_rename_recolor_and_delete(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tag = uuid.uuid4().hex[:6]
    r = client.post("/api/collections", json={"name": f"  Grant  2027 {tag} ", "color": "#8B5CF6"})
    assert r.status_code == 200, r.text
    col = r.json()
    assert col["name"] == f"Grant 2027 {tag}" and col["color"] == "#8b5cf6"
    slug = col["slug"]
    assert slug == f"grant-2027-{tag}"

    # Same name in another case, an empty name and a bad color are refused.
    assert client.post("/api/collections", json={"name": f"grant 2027 {tag.upper()}"}).status_code == 409
    assert client.post("/api/collections", json={"name": "   "}).status_code == 400
    assert client.post("/api/collections", json={"name": f"Red {tag}", "color": "red"}).status_code == 400

    p = make_paper(title=f"Collected Paper {tag}")
    assert client.patch(f"/api/papers/{p['slug']}", json={"collection_slugs": [slug]}).status_code == 200
    assert p["slug"] in _in_collection(client, slug)

    # Renaming keeps the slug, so filters and exports keep working.
    r = client.patch(f"/api/collections/{slug}", json={"name": f"Renewal {tag}", "color": "#14b8a6"})
    assert r.status_code == 200, r.text
    assert (r.json()["slug"], r.json()["name"], r.json()["color"]) == (slug, f"Renewal {tag}", "#14b8a6")
    facet = _facet(client, slug)
    assert facet and facet["name"] == f"Renewal {tag}" and facet["paper_count"] == 1
    assert p["slug"] in _in_collection(client, slug)
    detail = client.get(f"/api/papers/{p['slug']}").json()
    assert [c["name"] for c in detail["collections"]] == [f"Renewal {tag}"]

    # Renaming onto another collection's name is refused.
    other = client.post("/api/collections", json={"name": f"Other {tag}"}).json()
    assert client.patch(f"/api/collections/{slug}", json={"name": f"other {tag}"}).status_code == 409
    assert client.patch(f"/api/collections/{slug}", json={"color": "#12345"}).status_code == 400
    assert client.patch("/api/collections/no-such-collection", json={"name": "x"}).status_code == 404

    # Delete needs ?confirm=<slug>; the paper stays, it only leaves the collection.
    assert client.delete(f"/api/collections/{slug}").status_code == 400
    r = client.delete(f"/api/collections/{slug}", params={"confirm": slug})
    assert r.status_code == 200, r.text
    assert r.json()["papers_unlinked"] == 1
    assert _facet(client, slug) is None
    assert db.execute("SELECT COUNT(*) FROM papers WHERE slug = ?", (p["slug"],)).fetchone()[0] == 1
    assert client.get(f"/api/papers/{p['slug']}").json()["collections"] == []
    assert client.delete(f"/api/collections/{slug}", params={"confirm": slug}).status_code == 404
    assert client.delete(f"/api/collections/{other['slug']}", params={"confirm": other["slug"]}).status_code == 200


def test_names_without_latin_letters_and_slug_clashes_get_a_slug(client: Any) -> None:
    tag = uuid.uuid4().hex[:6]
    first = client.post("/api/collections", json={"name": f"待讀 {tag}"}).json()
    assert first["slug"] == tag  # the Latin part of the name
    only_cjk = client.post("/api/collections", json={"name": "待讀清單"}).json()
    assert only_cjk["slug"].startswith("collection")
    # "Must-Read!" and "Must Read" slugify alike but are different names: the second gets a suffix.
    a = client.post("/api/collections", json={"name": f"Must-Read! {tag}"}).json()
    b = client.post("/api/collections", json={"name": f"Must Read {tag}"}).json()
    assert a["slug"] == f"must-read-{tag}" and b["slug"] == f"must-read-{tag}-2"
    for c in (first, only_cjk, a, b):
        assert client.delete(f"/api/collections/{c['slug']}", params={"confirm": c["slug"]}).status_code == 200


def test_deleted_default_collection_stays_deleted(tmp_path: Path) -> None:
    db_path = tmp_path / "defaults.db"
    conn = init_db(db_path)
    slugs = {r[0] for r in conn.execute("SELECT slug FROM collections")}
    assert slugs == {"cite-in-grant", "baseline", "must-read"}
    conn.execute("DELETE FROM collections WHERE slug = 'must-read'")
    conn.execute("UPDATE collections SET name = 'Grant Renewal' WHERE slug = 'cite-in-grant'")
    conn.commit()
    conn.close()

    conn = init_db(db_path)  # a restart must not bring the default back or undo the rename
    rows = dict(conn.execute("SELECT slug, name FROM collections").fetchall())
    conn.close()
    assert rows == {"cite-in-grant": "Grant Renewal", "baseline": "Baselines & Benchmarks"}
