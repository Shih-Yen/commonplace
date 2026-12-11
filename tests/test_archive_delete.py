"""Archive / delete for papers and topics (Roadmap: Search, Organization & Customization)."""
from __future__ import annotations

import uuid
from typing import Any, Callable


def _list_slugs(client: Any, **params: Any) -> set[str]:
    r = client.get("/api/papers", params={"limit": 200, "sort": "date_added", **params})
    assert r.status_code == 200, r.text
    return {p["slug"] for p in r.json()["items"]}


def test_archive_paper_hides_it_everywhere_but_keeps_it(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    p = make_paper(title=f"Archive Me {uuid.uuid4().hex[:6]}", deep_read_status="pending", is_starred=True)
    assert p["slug"] in _list_slugs(client)

    assert client.patch(f"/api/papers/{p['slug']}", json={"is_archived": True}).status_code == 200
    assert p["slug"] not in _list_slugs(client)
    assert p["slug"] in _list_slugs(client, archived="only")
    assert p["slug"] in _list_slugs(client, archived="include")
    detail = client.get(f"/api/papers/{p['slug']}").json()
    assert detail["is_archived"] is True
    assert p["slug"] not in {x["slug"] for x in client.get("/api/queue").json()["pending"]}
    row = db.execute("SELECT is_archived, is_read, deep_read_status FROM papers WHERE slug = ?", (p["slug"],)).fetchone()
    assert (row["is_archived"], row["is_read"], row["deep_read_status"]) == (1, 0, "pending")

    assert client.patch(f"/api/papers/{p['slug']}", json={"is_archived": False}).status_code == 200
    assert p["slug"] in _list_slugs(client)


def test_delete_paper_requires_confirm_and_removes_files(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]) -> None:
    from backend.config import IMAGES_DIR, ROOT_DIR

    p = make_paper(title=f"Delete Me {uuid.uuid4().hex[:6]}")
    slug = p["slug"]
    assert client.post(f"/api/papers/{slug}/pdf", files={"file": ("main.pdf", make_pdf(), "application/pdf")}).status_code == 200
    assert client.post(f"/api/papers/{slug}/pdf", files={"file": ("supp.pdf", make_pdf("Supp"), "application/pdf")}).status_code == 200
    files = [ROOT_DIR / r["file_path"] for r in db.execute(
        "SELECT file_path FROM paper_pdfs pp JOIN papers p ON p.id = pp.paper_id WHERE p.slug = ?", (slug,))]
    assert len(files) == 2 and all(f.is_file() for f in files)
    img_dir = IMAGES_DIR / slug
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "fig1.png").write_bytes(b"png")
    # A neighbour's files must survive.
    other = make_paper(title=f"Neighbour {uuid.uuid4().hex[:6]}")
    (IMAGES_DIR / other["slug"]).mkdir(parents=True, exist_ok=True)
    (IMAGES_DIR / other["slug"] / "fig1.png").write_bytes(b"png")

    assert client.delete(f"/api/papers/{slug}").status_code == 400
    assert client.delete(f"/api/papers/{slug}", params={"confirm": "wrong"}).status_code == 400
    assert db.execute("SELECT COUNT(*) FROM papers WHERE slug = ?", (slug,)).fetchone()[0] == 1

    r = client.delete(f"/api/papers/{slug}", params={"confirm": slug})
    assert r.status_code == 200, r.text
    assert r.json()["files_removed"] == 2
    assert db.execute("SELECT COUNT(*) FROM papers WHERE slug = ?", (slug,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM papers_fts WHERE slug = ?", (slug,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM embeddings WHERE entity_type = 'paper' AND entity_id = ?", (p["id"],)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM paper_pdfs WHERE paper_id = ?", (p["id"],)).fetchone()[0] == 0
    assert not any(f.exists() for f in files)
    assert not img_dir.exists()
    assert (IMAGES_DIR / other["slug"] / "fig1.png").is_file()
    assert client.delete(f"/api/papers/{slug}", params={"confirm": slug}).status_code == 404


def test_archive_and_delete_topic(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tok = uuid.uuid4().hex[:6]
    slug = f"archive-topic-{tok}"
    r = client.post("/api/topics", json={"name": f"Archive Topic {tok}", "slug": slug, "description": "x"})
    assert r.status_code == 200, r.text
    # A second topic with the same slug is a clean 409 (main.py once lacked `import sqlite3` here).
    assert client.post("/api/topics", json={"name": f"Archive Topic {tok}", "slug": slug}).status_code == 409
    paper = make_paper(title=f"Topic Paper {tok}", topics=[slug])
    tid = db.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()[0]
    db.execute("INSERT OR IGNORE INTO paper_topics (paper_id, topic_id) VALUES (?, ?)", (paper["id"], tid))
    db.commit()

    assert client.patch(f"/api/topics/{slug}", json={"is_archived": True}).status_code == 200
    t = next(x for x in client.get("/api/topics").json() if x["slug"] == slug)
    assert (t["is_archived"], t["is_active"]) == (True, False)
    assert slug not in {x["slug"] for x in client.get("/api/facets").json()["topics"]}
    assert paper["slug"] in _list_slugs(client, topic=slug)  # papers keep the topic

    assert client.patch(f"/api/topics/{slug}", json={"is_archived": False}).status_code == 200
    t = next(x for x in client.get("/api/topics").json() if x["slug"] == slug)
    assert (t["is_archived"], t["is_active"]) == (False, True)

    assert client.delete(f"/api/topics/{slug}").status_code == 400
    r = client.delete(f"/api/topics/{slug}", params={"confirm": slug})
    assert r.status_code == 200, r.text
    assert r.json()["papers_left_without_topic"] == 1
    assert db.execute("SELECT COUNT(*) FROM topics WHERE slug = ?", (slug,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM papers WHERE slug = ?", (paper["slug"],)).fetchone()[0] == 1
