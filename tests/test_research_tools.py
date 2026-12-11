"""v1.2.0 research tools: advanced fielded search, the synthesis packet and topic primers."""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest

from backend.db.advanced_search import AdvancedQueryError, describe_advanced, parse_advanced

REPO_ROOT = Path(__file__).resolve().parents[1]


def _adv(client: Any, rows: list[dict[str, str]], **params: Any) -> set[str]:
    r = client.get("/api/papers", params={"adv": json.dumps(rows), "limit": 200, **params})
    assert r.status_code == 200, r.text
    return {p["slug"] for p in r.json()["items"]}


# --------------------------------------------------------------------------------------------
# Advanced fielded search
# --------------------------------------------------------------------------------------------
def test_advanced_search_fields_and_boolean_rows(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tag = uuid.uuid4().hex[:8]
    a = make_paper(title=f"Glioma atlas {tag}", authors=f"Zed Q{tag}, Ann Other", pub_date="2019-05-01", venue="Nature Methods")
    b = make_paper(title=f"Glioma model {tag}", authors=f"Zed Q{tag}", pub_date="2023-02-01", venue="Cell")
    c = make_paper(title=f"Liver atlas {tag}", authors="Someone Else", pub_date="2023-07-01", venue="Nature Methods",
                   doi=f"10.9999/adv.{tag}")
    db.execute("UPDATE papers SET affiliation = ? WHERE slug = ?", (f"Institute {tag}", a["slug"]))
    db.execute("UPDATE papers SET user_notes = ? WHERE slug = ?", (f"remember-{tag}", b["slug"]))
    db.commit()

    # Field-scoped: the tag is in the authors of a and b only.
    assert _adv(client, [{"op": "and", "field": "author", "value": f"Q{tag}"}]) == {a["slug"], b["slug"]}
    # AND with a year range; NOT; OR.
    rows = [{"op": "and", "field": "author", "value": f"Q{tag}"}, {"op": "and", "field": "year", "value": "2020-2024"}]
    assert _adv(client, rows) == {b["slug"]}
    rows = [{"op": "and", "field": "title", "value": tag}, {"op": "not", "field": "venue", "value": "Cell"}]
    assert _adv(client, rows) == {a["slug"], c["slug"]}
    rows = [{"op": "and", "field": "affiliation", "value": f"Institute {tag}"}, {"op": "or", "field": "identifier", "value": f"https://doi.org/10.9999/adv.{tag}"}]
    assert _adv(client, rows) == {a["slug"], c["slug"]}
    # A quoted phrase is one term; words are ANDed within a row.
    assert _adv(client, [{"op": "and", "field": "title", "value": f'"liver atlas" {tag}'}]) == {c["slug"]}
    assert _adv(client, [{"op": "and", "field": "title", "value": f'"atlas liver" {tag}'}]) == set()
    # Year forms.
    assert _adv(client, [{"op": "and", "field": "title", "value": tag}, {"op": "and", "field": "year", "value": "<2020"}]) == {a["slug"]}
    assert _adv(client, [{"op": "and", "field": "title", "value": tag}, {"op": "and", "field": "year", "value": ">=2023"}]) == {b["slug"], c["slug"]}
    # Notes cover the paper's notes and its PDF highlights; LIKE wildcards are literal.
    assert _adv(client, [{"op": "and", "field": "notes", "value": f"remember-{tag}"}]) == {b["slug"]}
    db.execute(
        "INSERT INTO paper_pdfs (paper_id, file_path, annotations_text) VALUES (?, ?, ?)",
        (c["id"], f"pdfs/{c['slug']}.pdf", f"highlighted passage hl{tag}"),
    )
    db.commit()
    assert _adv(client, [{"op": "and", "field": "notes", "value": f"hl{tag}"}]) == {c["slug"]}
    assert _adv(client, [{"op": "and", "field": "any", "value": f"hl{tag}"}]) == {c["slug"]}
    assert _adv(client, [{"op": "and", "field": "title", "value": f"%{tag}"}]) == set()
    # Advanced rows combine with the normal filters and the keyword box.
    assert _adv(client, [{"op": "and", "field": "title", "value": tag}], venue="Cell") == {b["slug"]}
    r = client.get("/api/papers", params={"q": "glioma", "mode": "keyword", "adv": json.dumps([{"field": "title", "value": tag}])})
    assert r.status_code == 200, r.text
    assert {p["slug"] for p in r.json()["items"]} <= {a["slug"], b["slug"]}


def test_advanced_search_validation(client: Any) -> None:
    bad = [
        "not json",
        json.dumps({"field": "title"}),
        json.dumps([{"field": "color", "value": "red"}]),
        json.dumps([{"field": "title", "value": "x", "op": "xor"}]),
        json.dumps([{"field": "year", "value": "recent"}]),
        json.dumps([{"field": "title", "value": "x" * 201}]),
        json.dumps([{"field": "title", "value": f"t{i}"} for i in range(13)]),
    ]
    for raw in bad:
        r = client.get("/api/papers", params={"adv": raw})
        assert r.status_code == 400, (raw[:40], r.text)
        assert r.json()["detail"]
    assert client.post("/api/ask", json={"question": "anything", "filters": {"adv": "not json"}}).status_code in (400, 422)
    # Empty rows are dropped; an all-empty query is no filter.
    assert parse_advanced(json.dumps([{"field": "title", "value": "  "}])) == []
    rows = parse_advanced([{"field": "author", "value": "mahmood"}, {"op": "not", "field": "year", "value": "<2015"}])
    assert describe_advanced(rows) == "Author: mahmood NOT Year: <2015"
    with pytest.raises(AdvancedQueryError):
        parse_advanced([{"field": "year", "value": "20-20"}])
    fields = client.get("/api/advanced-search/fields").json()
    assert {"any", "title", "author", "year", "notes", "identifier"} <= {f["id"] for f in fields["fields"]}


def test_export_honors_library_filters(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    """Regression: the citation export ignored the archived/stale/retracted/advanced filters."""
    tag = uuid.uuid4().hex[:8]
    keep = make_paper(title=f"Exported keep {tag}")
    gone = make_paper(title=f"Exported archived {tag}")
    db.execute("UPDATE papers SET is_archived = 1 WHERE slug = ?", (gone["slug"],))
    db.commit()
    adv = json.dumps([{"field": "title", "value": tag}])
    r = client.get("/api/export/citations", params={"fmt": "csljson", "adv": adv})
    assert r.status_code == 200, r.text
    titles = {item["title"] for item in r.json()}
    assert titles == {keep["title"]}
    r = client.get("/api/export/citations", params={"fmt": "csljson", "adv": adv, "archived": "only"})
    assert {item["title"] for item in r.json()} == {gone["title"]}
    assert client.get("/api/export/citations", params={"fmt": "bib", "adv": "[["}).status_code == 400


# --------------------------------------------------------------------------------------------
# Synthesis packet
# --------------------------------------------------------------------------------------------
def test_synthesis_packet_matches_bibtex_and_carries_notes(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tag = uuid.uuid4().hex[:8]
    read = make_paper(title=f"Packet deep read {tag}", authors="Grace Hopper, Ada Lovelace, Alan Turing, Kurt Godel",
                      pub_date="2021-03-01")
    plain = make_paper(title=f"Packet abstract only {tag}", authors="Grace Hopper", pub_date="2022-03-01",
                       abstract=f"Only an abstract {tag}.")
    db.execute(
        """UPDATE papers SET deep_read_status = 'complete', key_takeaway = ?, lemma = ?, key_claims_json = ?,
           limitations = ?, plan_implication = ?, user_notes = ? WHERE slug = ?""",
        (f"Takeaway {tag}", f"Lemma {tag}", json.dumps([f"Claim one {tag}", f"Claim two {tag}"]), f"Small cohort {tag}",
         f"Use it for plan {tag}", f"My note {tag}\nsecond line", read["slug"]),
    )
    db.execute(
        "INSERT INTO paper_pdfs (paper_id, file_path, annotations_json) VALUES (?, ?, ?)",
        (read["id"], f"pdfs/{read['slug']}.pdf",
         json.dumps([{"page": 4, "quote": f"quoted passage {tag}", "note": f"why it matters {tag}"}, {"page": 5}])),
    )
    db.commit()

    adv = json.dumps([{"field": "title", "value": f"Packet {tag}"}])
    r = client.get("/api/export/packet", params={"adv": adv})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.headers["x-export-count"] == "2"
    assert "content-disposition" not in r.headers
    text = r.text
    assert text.startswith("# Synthesis packet — Advanced search")

    bib = client.get("/api/export/citations", params={"fmt": "bib", "adv": adv}).text
    bib_keys = re.findall(r"@\w+\{([^,]+),", bib)
    packet_keys = re.findall(r"^### \d+\. .*\[@([^\]]+)\]$", text, flags=re.M)
    assert packet_keys == bib_keys and len(bib_keys) == 2

    assert text.index(f"Packet deep read {tag}") < text.index(f"Packet abstract only {tag}")  # oldest first, like .bib
    for piece in (f"Takeaway {tag}", f"Lemma {tag}", f"Claim two {tag}", f"Small cohort {tag}", f"Use it for plan {tag}",
                  f"> My note {tag}", "> second line", f"quoted passage {tag}", f"why it matters {tag}", "p. 4", "et al."):
        assert piece in text, piece
    assert "Abstract (no deep read yet)" in text and f"Only an abstract {tag}." in text
    assert "## BibTeX" not in text

    r = client.get("/api/export/packet", params={"adv": adv, "bibtex": "true", "download": "true"})
    assert "## BibTeX" in r.text and bib_keys[0] in r.text.split("## BibTeX", 1)[1]
    assert re.search(r'attachment; filename="[^"]*packet\.md"', r.headers["content-disposition"])

    one = client.get("/api/export/packet", params={"slug": read["slug"]})
    assert one.status_code == 200 and one.headers["x-export-count"] == "1"
    assert one.text.startswith("# Synthesis packet — Paper")

    empty = client.get("/api/export/packet", params={"adv": json.dumps([{"field": "title", "value": f"none-{tag}"}])})
    assert empty.status_code == 200 and "No papers match" in empty.text


def test_synthesis_packet_is_capped(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any) -> None:
    import backend.api.main as main

    tag = uuid.uuid4().hex[:8]
    for i in range(3):
        make_paper(title=f"Capped {tag} {i}", pub_date=f"202{i}-01-01")
    monkeypatch.setattr(main, "MAX_PACKET_PAPERS", 2)
    r = client.get("/api/export/packet", params={"adv": json.dumps([{"field": "title", "value": f"Capped {tag}"}])})
    assert r.status_code == 200 and r.headers["x-export-count"] == "2"
    assert "First 2 of 3 papers" in r.text


# --------------------------------------------------------------------------------------------
# Topic primers
# --------------------------------------------------------------------------------------------
PRIMER_TEXT = """# Title the app does not need

## In two minutes
Spatial omics measures molecules in place, so tissue architecture becomes data. The field is moving because
imaging and sequencing now reach single-cell resolution across whole sections, at a cost labs can afford.

## Mental models
- Resolution trades against coverage.

## Start here in your library
- [[{known}]] — the clearest entry point.
- [[made-up-slug-{tag}]] — this one is not in the library.

## Explainers worth your time
- [Alive explainer](https://alive.example.org/post) — lab blog.
- [Dead explainer](https://dead.example.org/gone) — gone.
- [Local trick](http://127.0.0.1/secret) — never kept.
"""


def _topic(client: Any, tag: str) -> str:
    r = client.post("/api/topics", json={"name": f"Primer Topic {tag}", "description": f"Spatial omics {tag}"})
    assert r.status_code == 200, r.text
    return r.json()["slug"]


def test_new_topics_are_queued_and_primers_save(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    p = client.get(f"/api/topics/{slug}/primer").json()
    assert p["status"] == "queued" and p["queued"] and p["primer_md"] == ""
    listed = next(t for t in client.get("/api/topics").json() if t["slug"] == slug)
    assert listed["primer_status"] == "queued" and listed["primer_queued"] is True

    from backend.ingest.primers import PrimerError, primer_context, queued_primers, save_primer

    assert slug in {q["slug"] for q in queued_primers(db, limit=500)}
    paper = make_paper(title=f"Primer anchor {tag}", topics=[slug])
    ctx = primer_context(db, slug)
    assert f"[[{paper['slug']}]]" in ctx and f"Spatial omics {tag}" in ctx

    with pytest.raises(PrimerError):
        save_primer(db, slug, "too short")
    saved = save_primer(db, slug, PRIMER_TEXT.format(known=paper["slug"], tag=tag), source="agent")
    assert saved["status"] == "ready" and not saved["queued"]
    assert saved["unlinked_slugs"] == [f"made-up-slug-{tag}"]
    assert f"[[{paper['slug']}]]" in saved["primer_md"] and "[[made-up" not in saved["primer_md"]
    assert not saved["primer_md"].startswith("# ")
    assert slug not in {q["slug"] for q in queued_primers(db, limit=500)}

    # Refresh: queued again but the old primer stays readable; cancel goes back to ready.
    r = client.post(f"/api/topics/{slug}/primer/queue").json()
    assert r["status"] == "ready" and r["queued"]
    assert next(q for q in queued_primers(db, limit=500) if q["slug"] == slug)["refresh"] is True
    r = client.delete(f"/api/topics/{slug}/primer/queue").json()
    assert r["status"] == "ready" and not r["queued"] and r["primer_md"]

    prompt = client.get(f"/api/topics/{slug}/primer-prompt").json()["prompt"]
    assert f"rf primer-context --slug {slug}" in prompt and "rf save-primer" in prompt
    assert client.get("/api/topics/no-such-topic/primer").status_code == 404


def test_cancel_without_primer_and_queue_missing(client: Any, db: Any) -> None:
    from backend.ingest.primers import queue_missing_primers

    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    r = client.delete(f"/api/topics/{slug}/primer/queue").json()
    assert r["status"] == "none" and not r["queued"]
    assert slug in queue_missing_primers(db)
    assert client.get(f"/api/topics/{slug}/primer").json()["status"] == "queued"
    assert slug not in queue_missing_primers(db)  # already queued


def test_promoted_signal_carries_its_primer(client: Any, db: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    brief = "## What is emerging\n" + ("A grounded paragraph about the signal. " * 12)
    for i, (brief_md, expect) in enumerate(((brief, "ready"), ("", "queued"))):
        pslug = f"signal-{tag}-{i}"
        db.execute(
            "INSERT INTO topic_proposals (slug, title, brief_md, suggested_topic_slug) VALUES (?, ?, ?, ?)",
            (pslug, f"Signal {tag} {i}", brief_md, f"signal-topic-{tag}-{i}"),
        )
        db.commit()
        pid = db.execute("SELECT id FROM topic_proposals WHERE slug = ?", (pslug,)).fetchone()[0]
        r = client.patch(f"/api/proposals/{pid}", json={"status": "approved", "create_topic": True})
        assert r.status_code == 200, r.text
        tslug = r.json().get("created_topic") or f"signal-topic-{tag}-{i}"
        primer = client.get(f"/api/topics/{tslug}/primer").json()
        assert primer["status"] == expect, (i, primer)
        if expect == "ready":
            assert primer["source"] == "emerging-signal" and "What is emerging" in primer["primer_md"]


def test_primer_cli(client: Any, db: Any, tmp_path: Path) -> None:
    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    env_run = lambda *args: subprocess.run(  # noqa: E731
        [sys.executable, "-m", "backend.cli", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=120
    )
    out = env_run("primer-queue", "--limit", "500")
    assert out.returncode == 0, out.stderr
    assert slug in {q["slug"] for q in json.loads(out.stdout)}
    ctx = env_run("primer-context", "--slug", slug)
    assert ctx.returncode == 0 and "## In two minutes" in ctx.stdout and f"Topic: Primer Topic {tag}" in ctx.stdout
    f = tmp_path / "primer.md"
    f.write_text(PRIMER_TEXT.format(known="no-such-paper", tag=tag), encoding="utf-8")
    saved = env_run("save-primer", "--slug", slug, "--file", str(f), "--model", "test-agent")
    assert saved.returncode == 0, saved.stdout + saved.stderr
    assert json.loads(saved.stdout)["ok"] is True
    primer = client.get(f"/api/topics/{slug}/primer").json()
    assert primer["status"] == "ready" and primer["source"] == "agent" and primer["model"] == "test-agent"
    bad = env_run("save-primer", "--slug", f"missing-{tag}", "--file", str(f))
    assert bad.returncode == 1 and json.loads(bad.stdout)["ok"] is False
    assert env_run("queue-primers").returncode == 2
    again = env_run("queue-primers", "--slug", slug)
    assert again.returncode == 0 and client.get(f"/api/topics/{slug}/primer").json()["queued"] is True


def test_model_patterns() -> None:
    from backend.ingest.primers import pick_model, wildcard_regex

    assert wildcard_regex("claude-opus-5-5") is None
    models = ["gpt-6-sol", "gpt-6.1-sol", "gpt-6.2-sol-2026-10-01", "gpt-6.2-sol", "gpt-6.3-sol-preview", "gpt-6.2-sol-mini", "gpt-6-luna"]
    assert pick_model("gpt-6.x-sol", models) == "gpt-6.2-sol"
    assert pick_model("gpt-6.x-sol", ["gpt-6.3-sol-preview", "gpt-6-luna"]) == "gpt-6.3-sol-preview"
    assert pick_model("gpt-6.x-sol", ["gpt-6-luna"]) is None
    assert pick_model("gemini-x-neon", ["gemini-4-neon", "gemini-4.5-neon", "gemini-4.5-flash"]) == "gemini-4.5-neon"


def _clear_primer_env(monkeypatch: Any) -> None:
    for var in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "RF_PRIMER_PROVIDER",
                "RF_PRIMER_OPENAI_MODEL", "RF_PRIMER_GEMINI_MODEL", "RF_PRIMER_ANTHROPIC_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_synthesize_without_a_key_is_a_clear_400(client: Any, monkeypatch: Any) -> None:
    _clear_primer_env(monkeypatch)
    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    st = client.get("/api/primers/status").json()
    assert st["available"] is False and st["provider"] is None
    r = client.post(f"/api/topics/{slug}/primer/synthesize", json={"provider": "auto"})
    assert r.status_code == 400 and "daily agent run" in r.json()["detail"]
    assert client.post("/api/topics/no-such-topic/primer/synthesize", json={}).status_code == 404


def test_synthesize_now_with_mocked_openai(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any) -> None:
    """Resolves gpt-6.x-sol, retries without web search when the tool is refused, unlinks dead links."""
    from backend.db.schema import get_conn
    from backend.ingest.primers import synthesize_primer

    _clear_primer_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    st = client.get("/api/primers/status").json()
    assert st["provider"] == "openai" and st["model"] == "gpt-6.x-sol"

    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    paper = make_paper(title=f"Synth anchor {tag}", topics=[slug])
    answer = PRIMER_TEXT.format(known=paper["slug"], tag=tag)
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.openai.com/v1/models":
            assert request.headers["authorization"] == "Bearer sk-test"
            return httpx.Response(200, json={"data": [{"id": "gpt-6.1-sol"}, {"id": "gpt-6.2-sol"}, {"id": "gpt-6-luna"}]})
        if url == "https://api.openai.com/v1/responses":
            body = json.loads(request.content)
            calls.append(body)
            if body.get("tools"):
                return httpx.Response(400, json={"error": {"message": "web_search is not supported"}})
            assert "You have no web access" in body["input"] and f"[[{paper['slug']}]]" in body["input"]
            return httpx.Response(200, json={"output": [{"type": "message", "content": [{"type": "output_text", "text": answer}]}]})
        if url.startswith("https://alive.example.org"):
            return httpx.Response(403)  # bot wall: kept
        if url.startswith("https://dead.example.org"):
            return httpx.Response(404)
        raise AssertionError(f"unexpected request {url}")

    result = asyncio.run(synthesize_primer(get_conn, slug, transport=httpx.MockTransport(handler)))
    assert [c["model"] for c in calls] == ["gpt-6.2-sol", "gpt-6.2-sol"]
    assert calls[0]["tools"] == [{"type": "web_search"}]
    assert result["web_search"] is False
    assert result["source"] == "api" and result["model"] == "openai gpt-6.2-sol"
    assert sorted(result["dead_links_removed"]) == ["http://127.0.0.1/secret", "https://dead.example.org/gone"]
    md = result["primer_md"]
    assert "[Alive explainer](https://alive.example.org/post)" in md
    assert "Dead explainer" in md and "dead.example.org" not in md and "127.0.0.1" not in md
    assert result["unlinked_slugs"] == [f"made-up-slug-{tag}"]
    assert client.get(f"/api/topics/{slug}/primer").json()["status"] == "ready"


def test_synthesize_falls_back_to_gemini_and_records_errors(client: Any, db: Any, monkeypatch: Any) -> None:
    from backend.db.schema import get_conn
    from backend.ingest.primers import PrimerError, synthesize_primer

    _clear_primer_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    tag = uuid.uuid4().hex[:8]
    slug = _topic(client, tag)
    long_text = "## In two minutes\n" + ("Grounded sentence about the topic. " * 20)

    def gemini_ok(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.openai.com/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gpt-6-luna"}]})  # no sol model on this account
        if url.startswith("https://generativelanguage.googleapis.com/v1beta/models?"):
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-4-neon", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-4.5-neon", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-5-neon-embed", "supportedGenerationMethods": ["embedContent"]},
            ]})
        if url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-4.5-neon:generateContent":
            body = json.loads(request.content)
            assert body["tools"] == [{"google_search": {}}] and request.headers["x-goog-api-key"] == "gm-test"
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": long_text}]}}]})
        raise AssertionError(f"unexpected request {url}")

    result = asyncio.run(synthesize_primer(get_conn, slug, transport=httpx.MockTransport(gemini_ok)))
    assert result["model"] == "gemini gemini-4.5-neon" and result["web_search"] is True

    slug2 = _topic(client, tag + "b")

    def all_fail(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/models") or "/models?" in str(request.url):
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        raise AssertionError("no generation call expected")

    with pytest.raises(PrimerError) as e:
        asyncio.run(synthesize_primer(get_conn, slug2, transport=httpx.MockTransport(all_fail)))
    assert "openai" in str(e.value) and "gemini" in str(e.value)
    primer = client.get(f"/api/topics/{slug2}/primer").json()
    assert primer["status"] == "queued" and "Could not list" in primer["last_error"]


def test_packet_text_drops_figure_embeds_and_wiki_links() -> None:
    from backend.api.packet import _prose

    raw = r"![Fig 1 — overview](pdfs/images/x/fig1.png) Main point, see [[other-paper]] and [[concepts/y\|Y concept]]."
    assert _prose(raw) == "Main point, see other-paper and Y concept."
