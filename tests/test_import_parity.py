"""Imported papers get the Quick Inbox treatment: starred, queued for a deep read, and a $0 deep-read prompt."""
from __future__ import annotations

import argparse
import json
import uuid
from typing import Any, Callable


def _ext_import(client: Any, **extra: Any) -> dict[str, Any]:
    tok = uuid.uuid4().hex[:8]
    body = {
        "request_id": f"req-parity-{tok}",
        "metadata": {"title": f"Parity Import Study {tok}", "authors": "Ada Lovelace", "venue": "arXiv",
                     "abstract": "An abstract that stands in for the summary until the deep read."},
        "topic_slugs": [],
        **extra,
    }
    r = client.post("/api/ext/v1/import", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_extension_import_star_and_queue_flags(client: Any, db: Any) -> None:
    starred = _ext_import(client, queue_deep_read=True, star=True)
    row = db.execute("SELECT is_starred, deep_read_status, is_read FROM papers WHERE slug = ?", (starred["slug"],)).fetchone()
    assert (row["is_starred"], row["deep_read_status"], row["is_read"]) == (1, "pending", 0)

    plain = _ext_import(client, queue_deep_read=False, star=False)
    row = db.execute("SELECT is_starred, deep_read_status FROM papers WHERE slug = ?", (plain["slug"],)).fetchone()
    assert (row["is_starred"], row["deep_read_status"]) == (0, "none")

    cited = _ext_import(client, queue_deep_read=True, star=True, source_channel="reader-citation")
    row = db.execute("SELECT source_channel, is_starred FROM papers WHERE slug = ?", (cited["slug"],)).fetchone()
    assert (row["source_channel"], row["is_starred"]) == ("reader-citation", 1)


def test_external_search_add_and_deep_read_stars(client: Any, db: Any) -> None:
    def add(**flags: Any) -> str:
        tok = uuid.uuid4().hex[:8]
        r = client.post("/api/external/import", json={
            "items": [{"title": f"External Parity Paper {tok}", "authors": "Grace Hopper", "venue": "Nature",
                       "doi": f"10.5555/parity.{tok}", "abstract": "Abstract text."}],
            "topic_slug": "",
            **flags,
        })
        assert r.status_code == 200, r.text
        return r.json()["slugs"][0]

    full = add(queue_deep_read=True, star=True)
    row = db.execute("SELECT is_starred, deep_read_status FROM papers WHERE slug = ?", (full,)).fetchone()
    assert (row["is_starred"], row["deep_read_status"]) == (1, "pending")
    only = add(queue_deep_read=False)  # older clients send no star flag: not starred
    row = db.execute("SELECT is_starred, deep_read_status FROM papers WHERE slug = ?", (only,)).fetchone()
    assert (row["is_starred"], row["deep_read_status"]) == (0, "none")


def test_deep_read_prompt(client: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    from backend.config import ROOT_DIR

    paper = make_paper(title=f"Prompt Paper {uuid.uuid4().hex[:6]}", arxiv_id="2601.00001")
    r = client.get(f"/api/papers/{paper['slug']}/deep-read-prompt")
    assert r.status_code == 200, r.text
    prompt = r.json()["prompt"]
    assert f"slug: {paper['slug']}" in prompt
    assert f"{ROOT_DIR}/skills/deep-read-sweep/SKILL.md" in prompt
    assert f"{ROOT_DIR}/rf save-deep-read --slug {paper['slug']} --file /tmp/rf_dr/dr_{paper['slug']}.json" in prompt
    assert "arXiv: 2601.00001" in prompt
    assert "No local PDF yet" in prompt
    assert "Never set is_read" in prompt
    assert client.get("/api/papers/no-such-paper-xyz/deep-read-prompt").status_code == 404


def test_queue_imports_command(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], capsys: Any) -> None:
    from backend.cli import cmd_queue_imports

    def paper(channel: str, status: str = "none", feedback: int = 0) -> str:
        p = make_paper(title=f"Queue Imports {channel} {uuid.uuid4().hex[:6]}")
        db.execute(
            "UPDATE papers SET source_channel = ?, deep_read_status = ?, user_feedback = ?, is_starred = 0 WHERE id = ?",
            (channel, status, feedback, p["id"]),
        )
        db.commit()
        return p["slug"]

    eligible = [paper("browser-import"), paper("external-search"), paper("reader-citation")]
    skipped = [paper("feed"), paper("external-search", "complete"), paper("external-search", "deferred"),
               paper("browser-import", feedback=-1)]

    cmd_queue_imports(argparse.Namespace(dry_run=True))
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert set(eligible) <= {p["slug"] for p in out["papers"]}
    assert not set(skipped) & {p["slug"] for p in out["papers"]}
    assert db.execute("SELECT deep_read_status FROM papers WHERE slug = ?", (eligible[0],)).fetchone()[0] == "none"

    cmd_queue_imports(argparse.Namespace(dry_run=False))
    capsys.readouterr()
    status = {s: tuple(db.execute("SELECT deep_read_status, is_starred FROM papers WHERE slug = ?", (s,)).fetchone()) for s in eligible + skipped}
    assert all(status[s] == ("pending", 0) for s in eligible)  # queued, never starred
    assert [status[s][0] for s in skipped] == ["none", "complete", "deferred", "none"]
