"""Concept upkeep: descriptions for new concepts, the refresh queue, weekly hygiene, pruning."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _upsert(items: list[dict[str, Any]]) -> dict[str, Any]:
    from backend.db.schema import get_conn
    from backend.ingest.writer import upsert_papers_batch

    conn = get_conn()
    try:
        return upsert_papers_batch(conn, items)
    finally:
        conn.close()


def _paper(tag: str, n: int, concepts: list[Any]) -> dict[str, Any]:
    return {
        "slug": f"cu-paper-{tag}-{n}",
        "title": f"Concept upkeep paper {tag} {n}",
        "authors": "Ada Lovelace",
        "pub_date": "2026-03-01",
        "doi": f"10.5555/cu.{tag}.{n}",
        "abstract": "A synthetic abstract long enough to serve as a gist for the concept context output.",
        "concepts": concepts,
    }


def _concept_row(db: Any, slug: str) -> Any:
    return db.execute("SELECT * FROM concepts WHERE slug = ?", (slug,)).fetchone()


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "backend.cli", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=120
    )


# --------------------------------------------------------------------------------------------
# New concepts must be described
# --------------------------------------------------------------------------------------------
def test_new_concept_without_description_is_reported_then_filled(client: Any, db: Any) -> None:
    from backend.ingest.concept_upkeep import concept_queue

    tag = uuid.uuid4().hex[:8]
    name = f"Quasi Widget Theory {tag}"
    slug = f"quasi-widget-theory-{tag}"
    res = _upsert([_paper(tag, 1, [{"name": name, "note": "introduces it"}])])
    assert res["concepts_missing_overview"] == [slug]
    assert res["new_concepts"][0]["has_overview"] is False and "save-concept-overview" in res["note"]
    due = {d["slug"]: d for d in concept_queue(db, limit=1000)["items"]}
    assert due[slug]["reason"] == "missing" and due[slug]["written_at"] == ""

    # A later save that passes a description for the (now existing) concept fills it in.
    res2 = _upsert([_paper(tag, 2, [{"name": name, "overview": "Widgets that are almost, but not quite, widgets."}])])
    assert "concepts_missing_overview" not in res2 and "new_concepts" not in res2
    row = _concept_row(db, slug)
    assert row["overview"].startswith("Widgets that are almost") and row["overview_updated_at"]
    assert "## Overview\n\nWidgets that are almost" in row["body_md"]
    assert slug not in {d["slug"] for d in concept_queue(db, limit=1000)["items"]}


def test_new_concept_with_description_counts_its_first_paper(client: Any, db: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    res = _upsert([_paper(tag, 1, [{"name": f"Gizmo Calculus {tag}", "overview": "A calculus of gizmos."}])])
    assert res["new_concepts"][0]["has_overview"] is True and "concepts_missing_overview" not in res
    row = _concept_row(db, f"gizmo-calculus-{tag}")
    assert row["overview_paper_count"] == 1 and row["overview_updated_at"] and row["paper_count"] == 1


# --------------------------------------------------------------------------------------------
# Refresh queue, context, save and revert
# --------------------------------------------------------------------------------------------
def test_description_refresh_cycle(client: Any, db: Any) -> None:
    from backend.ingest.concept_upkeep import (
        ConceptUpkeepError,
        concept_context,
        concept_queue,
        revert_concept_overview,
        save_concept_overview,
    )

    tag = uuid.uuid4().hex[:8]
    name, slug = f"Sprocket Dynamics {tag}", f"sprocket-dynamics-{tag}"
    other = f"Cog Theory {tag}"
    _upsert([_paper(tag, 1, [{"name": name, "overview": "How sprockets move."}, {"name": other, "overview": "Cogs."}])])
    assert slug not in {d["slug"] for d in concept_queue(db, limit=1000)["items"]}
    _upsert([_paper(tag, 2, [name])])
    assert slug not in {d["slug"] for d in concept_queue(db, limit=1000)["items"]}  # one new paper is not enough
    _upsert([_paper(tag, 3, [name])])
    due = {d["slug"]: d for d in concept_queue(db, limit=1000)["items"]}
    assert due[slug]["reason"] == "new_evidence" and due[slug]["new_papers"] == 2

    ctx = concept_context(db, slug)
    assert f"# Concept: {name}" in ctx and "How sprockets move." in ctx
    assert f"[[cu-paper-{tag}-1]]" in ctx and f"[[concepts/cog-theory-{tag}|{other}]]" in ctx
    assert "Due for a rewrite" in ctx

    # A finding appended by a deep read must survive the Overview rewrite.
    db.execute(
        "UPDATE concepts SET body_md = body_md || ? WHERE slug = ?",
        (f"\n\n- [[cu-paper-{tag}-3]] (2099-01-01): Sprockets spin **3x** faster.", slug),
    )
    db.commit()
    text = (
        "# Sprocket Dynamics\n\n## Overview\n\n"
        f"Sprocket dynamics studies how sprockets move under load, as in [[cu-paper-{tag}-2]] and "
        f"[[cu-paper-{tag}-3]]; it borrows from [[concepts/cog-theory-{tag}|cog theory]] and from "
        f"[[no-such-paper-{tag}]] and [[concepts/no-such-concept-{tag}|Ghost]]."
    )
    saved = save_concept_overview(db, slug, text)
    assert saved["previous_kept"] is True
    assert sorted(saved["unlinked_slugs"]) == sorted([f"no-such-paper-{tag}", f"concepts/no-such-concept-{tag}"])
    row = _concept_row(db, slug)
    assert row["overview"].startswith("Sprocket dynamics studies") and "[[no-such-paper" not in row["overview"]
    assert "Ghost" in row["overview"] and f"[[concepts/cog-theory-{tag}|cog theory]]" in row["overview"]
    assert row["overview_prev"] == "How sprockets move." and row["overview_paper_count"] == 3
    assert row["body_md"].count("## Overview") == 1 and "How sprockets move." not in row["body_md"]
    assert "Sprockets spin **3x** faster." in row["body_md"]
    assert slug not in {d["slug"] for d in concept_queue(db, limit=1000)["items"]}

    detail = client.get(f"/api/concepts/{slug}").json()
    assert detail["overview_status"]["due"] is False and detail["overview_status"]["has_previous"] is True

    revert_concept_overview(db, slug)
    assert _concept_row(db, slug)["overview"] == "How sprockets move."
    with pytest.raises(ConceptUpkeepError):
        save_concept_overview(db, slug, "Too short.")
    with pytest.raises(ConceptUpkeepError):
        save_concept_overview(db, f"missing-{tag}", "x" * 100)


def test_repeat_deep_read_replaces_its_finding(client: Any, db: Any) -> None:
    from backend.ingest.concept_upkeep import findings
    from backend.ingest.writer import save_deep_read

    tag = uuid.uuid4().hex[:8]
    name, slug = f"Flux Capacitance {tag}", f"flux-capacitance-{tag}"
    _upsert([_paper(tag, 1, [{"name": name, "overview": "Storing flux."}])])
    pslug = f"cu-paper-{tag}-1"
    for result in ("first result", "second result"):
        save_deep_read(db, pslug, {"body_md": "x", "concepts": [{"name": name, "append_findings": result}]})
    found = findings(_concept_row(db, slug)["body_md"])
    assert [f["text"] for f in found] == ["second result"] and found[0]["paper"] == pslug


def test_patch_overview_goes_through_writer(client: Any, db: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    _upsert([_paper(tag, 1, [{"name": f"Doohickey Law {tag}", "overview": "Old text."}])])
    slug = f"doohickey-law-{tag}"
    r = client.patch(f"/api/concepts/{slug}", json={"overview": "New text written by hand."})
    assert r.status_code == 200
    row = _concept_row(db, slug)
    assert row["overview"] == "New text written by hand." and row["overview_prev"] == "Old text."
    assert "## Overview\n\nNew text written by hand." in row["body_md"]


# --------------------------------------------------------------------------------------------
# Hygiene: new-concept near matches, vault-import cutoff, weekly skip
# --------------------------------------------------------------------------------------------
def _insert_concept(db: Any, slug: str, created_at: str, papers: list[int]) -> int:
    cur = db.execute(
        "INSERT INTO concepts (slug, canonical_name, overview, created_at) VALUES (?, ?, 'x', ?)",
        (slug, slug.replace("-", " ").title(), created_at),
    )
    cid = int(cur.lastrowid)
    for pid in papers:
        db.execute("INSERT INTO paper_concepts (paper_id, concept_id) VALUES (?, ?)", (pid, cid))
    db.commit()
    return cid


def _unit(v: list[float]) -> np.ndarray:
    a = np.zeros(8, dtype=np.float32)
    a[: len(v)] = v
    return a / np.linalg.norm(a)


def test_hygiene_flags_new_near_duplicates_only(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import backend.db.concepts as concepts_mod
    from backend.ingest.concept_upkeep import last_hygiene_run, run_hygiene

    tag = uuid.uuid4().hex[:8]
    p = [make_paper()["id"] for _ in range(4)]
    db.execute("DELETE FROM concept_merge_suggestions")
    # A vault import finished an hour ago (logged in local time); the hub and an imported singleton predate it.
    finished_local = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    db.execute(
        "INSERT INTO runs (task_name, started_at, finished_at, summary) VALUES ('vault-migration', ?, ?, 'test')",
        (finished_local, finished_local),
    )
    old_utc = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    hub = _insert_concept(db, f"hub-{tag}", old_utc, p[:3])
    young = _insert_concept(db, f"young-{tag}", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), [p[3]])
    imported = _insert_concept(db, f"imported-{tag}", old_utc, [p[0]])
    far = _insert_concept(db, f"far-{tag}", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), [p[1]])

    vecs = {
        hub: _unit([1, 0, 0]),
        young: _unit([1, 0.7, 0]),  # cos to hub ~0.82: below the global 0.89, above the new-concept 0.805
        imported: _unit([1, 0, 0.7]),  # equally close, but it came from the import
        far: _unit([0, 0, 0, 1]),
    }
    ids = list(vecs)
    monkeypatch.setattr(concepts_mod, "load_embedding_matrix", lambda *_a, **_k: (ids, np.stack([vecs[i] for i in ids])))

    res = run_hygiene(db)
    assert res["skipped"] is False and res["by_reason"] == {"new_concept_near_match": 1}
    s = db.execute("SELECT * FROM concept_merge_suggestions WHERE status = 'pending'").fetchall()
    assert [(r["source_concept_id"], r["target_concept_id"], r["reason"]) for r in s] == [
        (young, hub, "new_concept_near_match")
    ]
    assert last_hygiene_run(db) == res["ran_at"]
    assert client.get("/api/concepts/upkeep").json()["merge_suggestions_pending"] == 1

    # Skipped while the last run is recent; a dismissed pair stays dismissed on the next run.
    assert run_hygiene(db, if_older_than_days=7)["skipped"] is True
    db.execute("UPDATE concept_merge_suggestions SET status = 'dismissed'")
    db.commit()
    assert run_hygiene(db)["merge_suggestions"] == 0
    db.execute("DELETE FROM runs WHERE task_name = 'vault-migration'")
    db.commit()


def test_resolve_many(client: Any, db: Any) -> None:
    from backend.ingest.concept_upkeep import resolve_many

    tag = uuid.uuid4().hex[:8]
    _upsert([_paper(tag, 1, [{"name": f"Whatsit Geometry {tag}", "overview": "Geometry of whatsits."}])])
    out = resolve_many(db, [f"whatsit geometry {tag}", {"name": f"Brand New Idea {tag}", "desc": "d"}, {"name": ""}])
    assert [o["decision"] for o in out] == ["reuse", "new_candidate"]
    assert out[0]["use_name"] == f"Whatsit Geometry {tag}" and out[0]["matched"]["slug"] == f"whatsit-geometry-{tag}"
    assert out[1]["use_name"] == f"Brand New Idea {tag}" and out[1]["candidates"] == []


def test_vault_import_cutoff_is_converted_to_utc(db: Any) -> None:
    from backend.db.concepts import _vault_import_finished_utc

    db.execute("DELETE FROM runs WHERE task_name = 'vault-migration'")
    assert _vault_import_finished_utc(db) == ""
    local = datetime(2026, 12, 1, 13, 31, 5)
    db.execute(
        "INSERT INTO runs (task_name, started_at, finished_at) VALUES ('vault-migration', ?, ?)",
        (local.isoformat(), local.isoformat()),
    )
    expected = local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    assert _vault_import_finished_utc(db) == expected
    db.execute("DELETE FROM runs WHERE task_name = 'vault-migration'")
    db.commit()


# --------------------------------------------------------------------------------------------
# Concepts without papers
# --------------------------------------------------------------------------------------------
def test_prune_candidates_and_guarded_delete(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    from backend.ingest.concept_upkeep import delete_concepts, prune_candidates

    tag = uuid.uuid4().hex[:8]
    now = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    pid = make_paper()["id"]
    db.execute("INSERT INTO concepts (slug, canonical_name, overview) VALUES (?, 'Readme', 'Folder notes')", (f"__probe_{tag}",))
    db.execute("INSERT INTO concepts (slug, canonical_name, overview) VALUES (?, 'Kept', 'A real idea')", (f"kept-{tag}",))
    db.execute("INSERT INTO concepts (slug, canonical_name) VALUES (?, 'Bare')", (f"bare-{tag}",))
    db.execute("INSERT INTO concepts (slug, canonical_name, user_notes) VALUES (?, 'Noted', 'mine')", (f"noted-{tag}",))
    db.execute("INSERT INTO concepts (slug, canonical_name) VALUES (?, 'Linked')", (f"linked-{tag}",))
    db.execute(
        "INSERT INTO concepts (slug, canonical_name, body_md) VALUES (?, 'Linker', ?)",
        (f"linker-{tag}", f"See [[concepts/linked-{tag}|Linked]]."),
    )
    _insert_concept(db, f"busy-{tag}", now, [pid])
    db.commit()

    cands = {c["slug"]: c for c in prune_candidates(db)}
    assert cands[f"__probe_{tag}"]["suggestion"] == "delete"
    assert cands[f"bare-{tag}"]["suggestion"] == "delete"
    assert cands[f"kept-{tag}"]["suggestion"] == "keep"
    assert cands[f"noted-{tag}"]["suggestion"] == "keep" and cands[f"noted-{tag}"]["has_notes"] is True
    assert cands[f"linked-{tag}"]["suggestion"] == "keep" and cands[f"linked-{tag}"]["inbound_links"] == 1
    assert f"busy-{tag}" not in cands

    out = delete_concepts(db, [f"__probe_{tag}", f"noted-{tag}", f"busy-{tag}", f"missing-{tag}"])
    assert out["deleted"] == [f"__probe_{tag}"]
    assert {r["slug"]: r["reason"] for r in out["refused"]} == {
        f"noted-{tag}": "has your notes",
        f"busy-{tag}": "has papers",
        f"missing-{tag}": "not found",
    }
    assert _concept_row(db, f"__probe_{tag}") is None


# --------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------
def test_concept_upkeep_cli(client: Any, db: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    _upsert([_paper(tag, 1, [{"name": f"Thingamajig Flow {tag}", "note": "n"}])])
    slug = f"thingamajig-flow-{tag}"

    q = _cli("concept-queue", "--limit", "1000")
    assert q.returncode == 0, q.stderr
    assert slug in {d["slug"] for d in json.loads(q.stdout)["items"]}
    ctx = _cli("concept-context", "--slug", slug)
    assert ctx.returncode == 0 and "Rewrite the description" in ctx.stdout and "(none yet)" in ctx.stdout
    assert _cli("concept-context", "--slug", f"missing-{tag}").returncode == 1
    assert _cli("save-concept-overview", "--slug", slug).returncode == 2
    assert _cli("save-concept-overview", "--slug", slug, "--revert").returncode == 1  # nothing to restore

    prune = _cli("prune-concepts")
    assert prune.returncode == 0 and json.loads(prune.stdout)["dry_run"] is True
    assert _cli("prune-concepts", "--apply").returncode == 2

    first = _cli("hygiene")
    assert first.returncode == 0, first.stderr
    assert json.loads(first.stdout)["skipped"] is False
    again = _cli("hygiene", "--if-older-than", "7")
    assert again.returncode == 0 and json.loads(again.stdout)["skipped"] is True

