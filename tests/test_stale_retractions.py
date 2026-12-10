"""Stale gems (unread deep reads, old unread stars) and the OpenAlex retraction check."""
from __future__ import annotations

import urllib.parse
import uuid
from typing import Any, Callable


def _slugs(client: Any, **params: Any) -> set[str]:
    r = client.get("/api/papers", params={"limit": 200, "sort": "date_added", **params})
    assert r.status_code == 200, r.text
    return {p["slug"] for p in r.json()["items"]}


def test_stale_gem_filters_and_starred_at(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tok = uuid.uuid4().hex[:6]
    deep_unread = make_paper(title=f"Stale Deep {tok}")
    deep_read = make_paper(title=f"Read Deep {tok}")
    old_star = make_paper(title=f"Old Star {tok}")
    new_star = make_paper(title=f"New Star {tok}")
    db.execute("UPDATE papers SET deep_read_status = 'complete', is_read = 0 WHERE id = ?", (deep_unread["id"],))
    db.execute("UPDATE papers SET deep_read_status = 'complete', is_read = 1 WHERE id = ?", (deep_read["id"],))
    db.execute("UPDATE papers SET is_starred = 1, is_read = 0, date_added = '2025-01-01' WHERE id = ?", (old_star["id"],))
    db.commit()
    assert client.patch(f"/api/papers/{new_star['slug']}", json={"is_starred": True}).status_code == 200
    starred_at = db.execute("SELECT starred_at FROM papers WHERE id = ?", (new_star["id"],)).fetchone()[0]
    assert starred_at  # set on star

    deep = _slugs(client, stale="deep")
    assert deep_unread["slug"] in deep and deep_read["slug"] not in deep
    starred = _slugs(client, stale="starred")
    assert old_star["slug"] in starred and new_star["slug"] not in starred
    assert {deep_unread["slug"], old_star["slug"]} <= _slugs(client, stale="any")

    # Re-starring keeps the original time; unstarring clears it.
    db.execute("UPDATE papers SET starred_at = '2025-02-02 00:00:00' WHERE id = ?", (new_star["id"],))
    db.commit()
    client.patch(f"/api/papers/{new_star['slug']}", json={"is_starred": True})
    assert db.execute("SELECT starred_at FROM papers WHERE id = ?", (new_star["id"],)).fetchone()[0] == "2025-02-02 00:00:00"
    assert new_star["slug"] in _slugs(client, stale="starred")
    client.patch(f"/api/papers/{new_star['slug']}", json={"is_starred": False})
    assert db.execute("SELECT starred_at FROM papers WHERE id = ?", (new_star["id"],)).fetchone()[0] == ""

    uf = client.get("/api/reading/unfinished", params={"limit": 3}).json()
    assert uf["deep_read_unread"]["count"] >= 1 and len(uf["deep_read_unread"]["items"]) <= 3
    assert uf["starred_unread"]["count"] >= 1
    assert "retraction_check" in uf


def test_check_retractions_with_fake_openalex(db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    from backend.ingest.retractions import check_retractions

    tok = uuid.uuid4().hex[:6]
    bad = make_paper(title=f"Retracted One {tok}", doi=f"10.5555/BAD.{tok}")
    good = make_paper(title=f"Fine One {tok}", doi=f"10.5555/good.{tok}")
    missing = make_paper(title=f"Unknown One {tok}", doi=f"10.5555/missing.{tok}")
    outside = make_paper(title=f"Not Key {tok}", doi=f"10.5555/outside.{tok}")
    db.execute("UPDATE papers SET is_starred = 1 WHERE id IN (?, ?, ?)", (bad["id"], good["id"], missing["id"]))
    db.commit()

    seen: list[str] = []

    def fake_fetch(url: str) -> dict[str, Any] | None:
        seen.append(url)
        dois = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["filter"][0].removeprefix("doi:").split("|")
        results = []
        for d in dois:
            if d == f"10.5555/bad.{tok}":
                results.append({"doi": f"https://doi.org/{d}", "is_retracted": True})
            elif d.startswith("10.5555/good."):
                results.append({"doi": f"https://doi.org/{d}", "is_retracted": False})
        return {"results": results}

    res = check_retractions(db, scope="key", fetch=fake_fetch)
    assert res["ok"] and seen
    assert all(f"10.5555/outside.{tok}" not in u for u in seen)
    status = {r["slug"]: (r["retraction_status"], bool(r["retraction_checked_at"])) for r in db.execute(
        "SELECT slug, retraction_status, retraction_checked_at FROM papers WHERE id IN (?, ?, ?, ?)",
        (bad["id"], good["id"], missing["id"], outside["id"]))}
    assert status[bad["slug"]] == ("retracted", True)
    assert status[good["slug"]] == ("ok", True)
    assert status[missing["slug"]] == ("", True)
    assert status[outside["slug"]] == ("", False)
    assert bad["slug"] in {x["slug"] for x in res["newly_retracted"]}

    again = check_retractions(db, scope="key", fetch=fake_fetch)
    assert bad["slug"] not in {x["slug"] for x in again["newly_retracted"]}
    assert bad["slug"] in {x["slug"] for x in again["retracted"]}

    failed = check_retractions(db, scope="key", limit=1, fetch=lambda url: None)
    assert failed["ok"] is False and failed["failed_batches"] == 1
    row = db.execute("SELECT is_read FROM papers WHERE id = ?", (bad["id"],)).fetchone()
    assert row["is_read"] == 0


def test_retracted_filter_and_detail(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    p = make_paper(title=f"Flagged {uuid.uuid4().hex[:6]}")
    db.execute("UPDATE papers SET retraction_status = 'retracted', retraction_checked_at = datetime('now') WHERE id = ?", (p["id"],))
    db.commit()
    assert p["slug"] in _slugs(client, retracted="true")
    assert client.get(f"/api/papers/{p['slug']}").json()["retraction_status"] == "retracted"
