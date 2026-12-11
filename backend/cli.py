"""CLI (`rf`) for sweeping, ranking, querying, curating, and backing up Commonplace."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

from backend.api.helpers import run_safe_backup
from backend.config import BACKUP_DIR, CONCEPT_OVERVIEW_REFRESH_MIN_NEW, CONFIG_DIR, DATA_DIR, IMAGES_DIR, PDF_DIR
from backend.db.concepts import resolve_concept
from backend.db.embeddings import sync_all_embeddings
from backend.db.schema import get_conn, init_db
from backend.db.search import search_papers
from backend.ingest.convergence import detect_convergence_clusters
from backend.ingest.horizon import run_horizon_scan
from backend.ingest.lab_discovery import detect_lab_pivots, discover_and_store_topic_labs, sweep_pinned_authors
from backend.ingest.ranker import deduplicate_candidates, rank_candidates_dynamically
from backend.ingest.sources import (
    lookup_metadata,
    sweep_arxiv_listings,
    sweep_openalex_journals,
    sweep_openalex_topics,
)
from backend.ingest.writer import save_deep_read, save_digest, save_survey, upsert_papers_batch


def _default_since(conn) -> str:
    row = conn.execute("SELECT MAX(date) FROM digests").fetchone()
    if row and row[0]:
        try:
            d = dt.date.fromisoformat(row[0][:10]) - dt.timedelta(days=1)
            return d.isoformat()
        except ValueError:
            pass
    return (dt.date.today() - dt.timedelta(days=3)).isoformat()


def cmd_init(args: argparse.Namespace) -> None:
    """Initialize a fresh SQLite database and idempotently seed topics, plans, and sources from YAML."""
    import yaml

    for d in (DATA_DIR, BACKUP_DIR, PDF_DIR, IMAGES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    conn = init_db()
    if args.config_dir:
        src_dir = Path(args.config_dir)
    else:
        # Bootstrap gitignored personal config/*.yaml from templates or pathology examples on fresh clones
        seed_dir = CONFIG_DIR / ("templates" if args.template else "examples/pathology")
        if seed_dir.is_dir():
            for fname in ("topics.yaml", "plans.yaml", "sources.yaml"):
                dest = CONFIG_DIR / fname
                cand = seed_dir / fname
                if not dest.exists() and cand.exists():
                    dest.write_text(cand.read_text(encoding="utf-8"), encoding="utf-8")
        src_dir = CONFIG_DIR / "templates" if (args.template and not (CONFIG_DIR / "topics.yaml").exists()) else CONFIG_DIR

    counts = {"topics_added": 0, "plans_added": 0, "sources_added": 0, "config_dir": str(src_dir)}

    topics_file = src_dir / "topics.yaml"
    if topics_file.exists():
        items = yaml.safe_load(topics_file.read_text(encoding="utf-8")) or []
        for idx, t in enumerate(items):
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO topics
                  (slug, name, tier, description, scope_guards, seed_queries_json, color, sort_order, is_active, is_archived)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    t["slug"],
                    t["name"],
                    t.get("tier", "active"),
                    t.get("description", ""),
                    t.get("scope_guards", ""),
                    json.dumps(t.get("seed_queries") or []),
                    t.get("color", "#3b82f6"),
                    int(t.get("sort_order", idx + 1)),
                    1 if t.get("is_active", True) and not t.get("archived") else 0,
                    1 if t.get("archived") else 0,
                ),
            )
            counts["topics_added"] += cur.rowcount

    plans_file = src_dir / "plans.yaml"
    if plans_file.exists():
        items = yaml.safe_load(plans_file.read_text(encoding="utf-8")) or []
        for p in items:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO research_plans (slug, name, description, color, is_active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    p["slug"],
                    p["name"],
                    p.get("description", ""),
                    p.get("color", "#6366f1"),
                    1 if p.get("is_active", True) else 0,
                ),
            )
            counts["plans_added"] += cur.rowcount

    sources_file = src_dir / "sources.yaml"
    if sources_file.exists():
        items = yaml.safe_load(sources_file.read_text(encoding="utf-8")) or []
        for s in items:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO sources (name, kind, category, url, openalex_id, notes, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    s["name"],
                    s["kind"],
                    s.get("category", ""),
                    s.get("url", ""),
                    s.get("openalex_id", ""),
                    s.get("notes", ""),
                    1 if s.get("is_active", True) else 0,
                ),
            )
            counts["sources_added"] += cur.rowcount

    conn.commit()
    if not args.no_embed:
        counts["embeddings"] = sync_all_embeddings(conn)
    print(json.dumps({"ok": True, **counts}, indent=2))


def cmd_inbox_done(args: argparse.Namespace) -> None:
    conn = get_conn()
    paper_id = None
    if args.paper_slug:
        r = conn.execute("SELECT id FROM papers WHERE slug = ?", (args.paper_slug,)).fetchone()
        if r:
            paper_id = r["id"]
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    cur = conn.execute(
        "UPDATE inbox_items SET status = 'processed', paper_id = COALESCE(?, paper_id), processed_at = ? WHERE id = ?",
        (paper_id, now, args.id),
    )
    conn.commit()
    print(json.dumps({"ok": cur.rowcount > 0, "id": args.id, "paper_id": paper_id}))


def cmd_stats(_args: argparse.Namespace) -> None:
    conn = get_conn()
    p = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    dr = dict(conn.execute("SELECT deep_read_status, COUNT(*) FROM papers GROUP BY deep_read_status").fetchall())
    c = dict(conn.execute("SELECT tier, COUNT(*) FROM concepts GROUP BY tier").fetchall())
    d = conn.execute("SELECT COUNT(*) FROM digests").fetchone()[0]
    m = conn.execute("SELECT COUNT(*) FROM concept_merge_suggestions WHERE status = 'pending'").fetchone()[0]
    t = conn.execute("SELECT COUNT(*) FROM topics WHERE is_active = 1").fetchone()[0]
    print(json.dumps({"papers": p, "deep_read": dr, "concepts": c, "digests": d, "active_topics": t, "merge_suggestions": m}, indent=2))


def cmd_search(args: argparse.Namespace) -> None:
    conn = get_conn()
    filters = {
        "topic": args.topic,
        "confidence": args.confidence,
        "has_code": True if args.has_code else None,
        "deep_read_status": args.deep_read,
    }
    res = search_papers(conn, query=args.query, filters=filters, mode=args.mode, limit=args.limit)
    if args.json:
        print(json.dumps(res, indent=2))
        return
    print(f"Found {res['total']} matches ({res['mode']}):\n")
    for i, item in enumerate(res["items"], start=1):
        sc = item.get("search_score", {})
        sem = f" sem={sc.get('semantic')}" if sc else ""
        print(f"{i:2d}. [{item['slug']}] {item['title']} ({item['venue']}, {(item['pub_date'] or '')[:4]}){sem}")
        if item.get("key_takeaway"):
            print(f"    Takeaway: {item['key_takeaway']}")


def cmd_sweep(args: argparse.Namespace) -> None:
    conn = init_db()
    since = args.since or _default_since(conn)
    routes = [r.strip() for r in args.sources.split(",") if r.strip()]
    raw_cands = []
    counts = {}

    if "journals" in routes:
        j = sweep_openalex_journals(conn, since=since)
        counts["openalex_journals"] = len(j)
        raw_cands.extend(j)
    if "topics" in routes:
        t = sweep_openalex_topics(conn, since=since)
        counts["openalex_topics_preprints"] = len(t)
        raw_cands.extend(t)
    if "arxiv" in routes:
        a = sweep_arxiv_listings()
        counts["arxiv_listings"] = len(a)
        raw_cands.extend(a)
    if "authors" in routes:
        au = sweep_pinned_authors(conn, since=since)
        counts["pinned_authors"] = len(au)
        raw_cands.extend(au)

    fresh, dupes = deduplicate_candidates(conn, raw_cands)
    ranked = rank_candidates_dynamically(conn, fresh, top_k=args.top, min_topic_sim=args.min_sim)

    payload = {
        "since": since,
        "window_end": time.strftime("%Y-%m-%d"),
        "route_counts": counts,
        "raw_total": len(raw_cands),
        "deduped_new": len(fresh),
        "duplicates_skipped": len(dupes),
        "shortlist_count": len(ranked),
        "duplicates_sample": dupes[:30],
        "shortlist": ranked,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in payload.items() if k not in ("shortlist", "duplicates_sample")}, indent=2))
    else:
        print(json.dumps(payload, indent=2))


def cmd_lookup(args: argparse.Namespace) -> None:
    conn = get_conn()
    meta = lookup_metadata(args.identifier)
    if not meta:
        print(json.dumps({"found": False, "identifier": args.identifier}))
        return
    fresh, dupes = deduplicate_candidates(conn, [meta])
    print(json.dumps({"found": True, "already_in_db": bool(dupes), "duplicate_info": dupes[0] if dupes else None, "metadata": meta}, indent=2))


def cmd_resolve_concept(args: argparse.Namespace) -> None:
    conn = get_conn()
    res = resolve_concept(conn, args.name, description=args.desc, top_k=args.top_k)
    print(json.dumps(res, indent=2))


def cmd_dedup(args: argparse.Namespace) -> None:
    conn = get_conn()
    raw = sys.stdin.read() if args.stdin else Path(args.candidates).read_text(encoding="utf-8")
    cands = json.loads(raw)
    fresh, dupes = deduplicate_candidates(conn, cands)
    print(json.dumps({"new": fresh, "duplicates": dupes, "stats": {"total": len(cands), "new": len(fresh), "duplicates": len(dupes)}}, indent=2))


def cmd_upsert_papers(args: argparse.Namespace) -> None:
    conn = init_db()
    raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    items = json.loads(raw)
    if isinstance(items, dict):
        items = [items]
    print(json.dumps(upsert_papers_batch(conn, items), indent=2))


def cmd_save_digest(args: argparse.Namespace) -> None:
    conn = init_db()
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    print(json.dumps(save_digest(conn, data), indent=2))


def cmd_save_deep_read(args: argparse.Namespace) -> None:
    conn = init_db()
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    print(json.dumps(save_deep_read(conn, args.slug, data), indent=2))


def cmd_save_deep_reads_dir(args: argparse.Namespace) -> None:
    conn = init_db()
    target = Path(args.dir)
    saved, errors = [], []
    for f in sorted(target.glob("dr_*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            slug = (data.get("slug") or f.stem.removeprefix("dr_")).strip()
            res = save_deep_read(conn, slug, data)
            saved.append({"slug": slug, "file": f.name, **res})
        except Exception as e:
            errors.append({"file": f.name, "error": str(e)})
    print(json.dumps({"ok": len(errors) == 0, "saved": len(saved), "errors": errors, "items": saved}, indent=2))


def cmd_defer_paper(args: argparse.Namespace) -> None:
    conn = get_conn()
    row = conn.execute("SELECT id, pdf_path FROM papers WHERE slug = ?", (args.slug,)).fetchone()
    if not row:
        print(json.dumps({"ok": False, "error": "Paper not found"}))
        return
    if row["pdf_path"]:
        print(json.dumps({"ok": False, "error": "Paper already has local PDF; do not defer"}))
        return
    clean_reason = " ".join((args.reason or "").split())[:220]
    conn.execute(
        "UPDATE papers SET deep_read_status = 'deferred', deferred_reason = ?, updated_at = datetime('now') WHERE id = ?",
        (clean_reason, row["id"]),
    )
    conn.commit()
    print(json.dumps({"ok": True, "slug": args.slug, "status": "deferred"}))


def cmd_queue(args: argparse.Namespace) -> None:
    conn = get_conn()
    rows = conn.execute(
        """
        SELECT slug, title, authors, venue, pub_date, date_added, doi, arxiv_id, url, pdf_path, confidence, is_starred
        FROM papers
        WHERE deep_read_status = 'pending' AND COALESCE(is_archived, 0) = 0
        ORDER BY is_starred DESC, (pdf_path != '') DESC,
                 CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                 date_added ASC
        LIMIT ?
        """,
        (args.limit,),
    ).fetchall()
    print(json.dumps([dict(r) for r in rows], indent=2))


# Channels where a paper is added directly by the user, without an agent sweep writing its notes.
IMPORT_CHANNELS = ("browser-import", "external-search", "reader-citation")


def cmd_queue_imports(args: argparse.Namespace) -> None:
    """Queue deep reads for imported papers that never got one (browser extension, External
    Search, reader references), so they get the AI summary and assessment like Quick Inbox saves.

    Skips downvoted papers, non-papers and anything already queued, deferred or deep-read.
    Never stars papers (starring is a taste signal; new imports are starred when saved).
    """
    conn = init_db()
    try:
        marks = ",".join("?" for _ in IMPORT_CHANNELS)
        rows = conn.execute(
            f"""
            SELECT id, slug, source_channel FROM papers
            WHERE source_channel IN ({marks}) AND deep_read_status = 'none'
              AND COALESCE(user_feedback, 0) >= 0 AND COALESCE(is_non_paper, 0) = 0
              AND COALESCE(is_archived, 0) = 0
            ORDER BY date_added ASC
            """,
            IMPORT_CHANNELS,
        ).fetchall()
        if rows and not args.dry_run:
            conn.executemany(
                "UPDATE papers SET deep_read_status = 'pending', deferred_reason = '', updated_at = datetime('now') WHERE id = ?",
                [(r["id"],) for r in rows],
            )
            conn.commit()
        print(json.dumps({
            "ok": True,
            "dry_run": bool(args.dry_run),
            "queued": len(rows),
            "papers": [{"slug": r["slug"], "source_channel": r["source_channel"]} for r in rows],
        }))
    finally:
        conn.close()


def cmd_check_retractions(args: argparse.Namespace) -> None:
    """Check starred, plan-linked and collected papers (or --all) for retractions via OpenAlex."""
    from backend.ingest.retractions import check_retractions, papers_in_scope

    conn = init_db()
    try:
        scope = "all" if args.all else "key"
        if args.dry_run:
            rows = papers_in_scope(conn, scope, args.limit or None)
            print(json.dumps({"ok": True, "dry_run": True, "scope": scope, "would_check": len(rows)}))
            return
        print(json.dumps(check_retractions(conn, scope=scope, limit=args.limit or None)))
    finally:
        conn.close()


def cmd_repair_metadata(args: argparse.Namespace) -> None:
    """Store metadata fix suggestions from Crossref / arXiv / DBLP (apply them in Queue & Health)."""
    from backend.ingest.metadata_repair import scan

    conn = init_db()
    try:
        print(json.dumps(scan(conn, limit=args.limit, slug=args.slug or None)))
    finally:
        conn.close()


def cmd_primer_queue(args: argparse.Namespace) -> None:
    """Topics waiting for a primer from the daily agent run (oldest request first)."""
    from backend.ingest.primers import queued_primers

    conn = init_db()
    try:
        print(json.dumps(queued_primers(conn, limit=args.limit), indent=2))
    finally:
        conn.close()


def cmd_primer_context(args: argparse.Namespace) -> None:
    """Instructions, topic definition and citable library papers for writing one primer."""
    from backend.ingest.primers import PRIMER_GUIDE, PrimerError, primer_context

    conn = init_db()
    try:
        print(PRIMER_GUIDE + "\n\n" + primer_context(conn, args.slug))
    except PrimerError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    finally:
        conn.close()


def cmd_save_primer(args: argparse.Namespace) -> None:
    """Save a primer written by the agent (Markdown file)."""
    from backend.ingest.primers import PrimerError, save_primer

    text = Path(args.file).read_text(encoding="utf-8")
    conn = init_db()
    try:
        saved = save_primer(conn, args.slug, text, source=args.source, model=args.model)
        print(json.dumps({
            "ok": True,
            "slug": args.slug,
            "chars": len(saved["primer_md"]),
            "unlinked_slugs": saved["unlinked_slugs"],
        }))
    except PrimerError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    finally:
        conn.close()


def cmd_queue_primers(args: argparse.Namespace) -> None:
    """Queue primers for the daily agent run: one topic, or every active topic without one."""
    from backend.ingest.primers import PrimerError, queue_missing_primers, queue_primer

    conn = init_db()
    try:
        if args.slug:
            queue_primer(conn, args.slug)
            print(json.dumps({"ok": True, "queued": [args.slug]}))
        elif args.all_missing:
            print(json.dumps({"ok": True, "queued": queue_missing_primers(conn)}))
        else:
            print(json.dumps({"ok": False, "error": "Pass --slug <topic> or --all-missing."}))
            sys.exit(2)
    except PrimerError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    finally:
        conn.close()


def cmd_inbox_list(_args: argparse.Namespace) -> None:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM inbox_items WHERE status = 'pending' ORDER BY id ASC").fetchall()
    print(json.dumps([dict(r) for r in rows], indent=2))


def cmd_log_run(args: argparse.Namespace) -> None:
    conn = init_db()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        """
        INSERT INTO runs (task_name, started_at, finished_at, status, window_start, window_end, papers_added, papers_updated, summary)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (args.task, now, now, args.status, args.window_start, args.window_end, args.added, args.updated, args.summary),
    )
    conn.commit()
    print(json.dumps({"ok": True, "task": args.task, "status": args.status}))


def cmd_backup(_args: argparse.Namespace) -> None:
    res = run_safe_backup(sync_pdfs_to_icloud=True)
    print(json.dumps(res, indent=2))


def cmd_embed(_args: argparse.Namespace) -> None:
    conn = init_db()
    print(json.dumps(sync_all_embeddings(conn), indent=2))


def cmd_hygiene(args: argparse.Namespace) -> None:
    """Refresh concept tiers and merge suggestions; --if-older-than N skips it if it ran recently."""
    from backend.ingest.concept_upkeep import run_hygiene

    conn = init_db()
    try:
        print(json.dumps(run_hygiene(conn, if_older_than_days=args.if_older_than), indent=2))
    finally:
        conn.close()


def cmd_concept_queue(args: argparse.Namespace) -> None:
    """Concepts whose description is missing or has fallen behind its findings (JSON)."""
    from backend.ingest.concept_upkeep import concept_queue

    conn = init_db()
    try:
        print(json.dumps(concept_queue(conn, limit=args.limit, min_new=args.min_new), indent=2))
    finally:
        conn.close()


def cmd_concept_context(args: argparse.Namespace) -> None:
    """Instructions, current description, findings and papers for rewriting one description."""
    from backend.ingest.concept_upkeep import CONCEPT_GUIDE, ConceptUpkeepError, concept_context

    conn = init_db()
    try:
        print(CONCEPT_GUIDE + "\n" + concept_context(conn, args.slug))
    except ConceptUpkeepError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    finally:
        conn.close()


def cmd_save_concept_overview(args: argparse.Namespace) -> None:
    """Save a concept description from a file, or --revert to the text it replaced."""
    from backend.ingest.concept_upkeep import ConceptUpkeepError, revert_concept_overview, save_concept_overview

    conn = init_db()
    try:
        if args.revert:
            res = revert_concept_overview(conn, args.slug)
        elif args.file:
            res = save_concept_overview(conn, args.slug, Path(args.file).read_text(encoding="utf-8"))
        else:
            print(json.dumps({"ok": False, "error": "Pass --file <file> or --revert."}))
            sys.exit(2)
        print(json.dumps(res))
    except ConceptUpkeepError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    finally:
        conn.close()


def cmd_prune_concepts(args: argparse.Namespace) -> None:
    """List concepts with no papers (dry run), or delete the ones named with --apply."""
    from backend.ingest.concept_upkeep import delete_concepts, prune_candidates

    conn = init_db()
    try:
        cands = prune_candidates(conn)
        if not args.apply:
            print(json.dumps({
                "dry_run": True,
                "total": len(cands),
                "suggest_delete": [c["slug"] for c in cands if c["suggestion"] == "delete"],
                "items": cands,
            }, indent=2))
            return
        slugs = list(args.slug or [])
        if args.suggested:
            slugs += [c["slug"] for c in cands if c["suggestion"] == "delete"]
        if not slugs:
            print(json.dumps({"ok": False, "error": "With --apply, name concepts with --slug or pass --suggested."}))
            sys.exit(2)
        print(json.dumps(delete_concepts(conn, slugs), indent=2))
    finally:
        conn.close()


def cmd_resolve_concepts(args: argparse.Namespace) -> None:
    """Resolve many candidate concepts at once: JSON list of names or {"name", "desc"} objects."""
    from backend.ingest.concept_upkeep import resolve_many

    raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    entries = json.loads(raw)
    conn = init_db()
    try:
        print(json.dumps(resolve_many(conn, entries if isinstance(entries, list) else [entries]), indent=2))
    finally:
        conn.close()


def cmd_horizon(args: argparse.Namespace) -> None:
    conn = init_db()
    res = run_horizon_scan(conn, days=args.days, out_of_scope_ceiling=args.max_sim)
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps({"counts": res["counts"], "clusters": len(res.get("out_of_scope_clusters", [])), "out": args.out}, indent=2))
    else:
        print(json.dumps(res, indent=2))


def cmd_convergence(args: argparse.Namespace) -> None:
    conn = init_db()
    res = detect_convergence_clusters(
        conn,
        days=args.days,
        sim_thresh=args.sim_thresh,
        min_papers=args.min_papers,
        min_independent_groups=args.min_groups,
    )
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps({"papers_scanned": res["papers_scanned"], "clusters_found": res["clusters_found"], "out": args.out}, indent=2))
    else:
        print(json.dumps(res, indent=2))


def cmd_save_survey(args: argparse.Namespace) -> None:
    conn = init_db()
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    res = save_survey(conn, data)
    print(json.dumps(res, indent=2))


def cmd_surveys(args: argparse.Namespace) -> None:
    conn = init_db()
    if args.slug:
        row = conn.execute("SELECT * FROM surveys WHERE slug = ?", (args.slug,)).fetchone()
        if not row:
            print(json.dumps({"ok": False, "error": "Survey not found"}))
            return
        papers = [
            dict(p)
            for p in conn.execute(
                "SELECT p.slug, p.title, p.venue, p.pub_date, p.confidence FROM survey_papers sp JOIN papers p ON p.id = sp.paper_id WHERE sp.survey_id = ? ORDER BY p.pub_date DESC",
                (row["id"],),
            ).fetchall()
        ]
        out = {**dict(row), "is_pinned": bool(row["is_pinned"]), "papers": papers}
        print(json.dumps(out, indent=2))
        return

    if args.q:
        rows = conn.execute(
            """
            SELECT s.slug, s.title, s.date, s.category, s.status, s.is_pinned, s.question,
                   COUNT(sp.paper_id) AS linked_papers_count
            FROM surveys_fts f
            JOIN surveys s ON s.id = f.survey_id
            LEFT JOIN survey_papers sp ON sp.survey_id = s.id
            WHERE surveys_fts MATCH ?
            GROUP BY s.id
            ORDER BY s.is_pinned DESC, s.date DESC
            LIMIT 25
            """,
            (args.q,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT s.slug, s.title, s.date, s.category, s.status, s.is_pinned, s.question,
                   COUNT(sp.paper_id) AS linked_papers_count
            FROM surveys s
            LEFT JOIN survey_papers sp ON sp.survey_id = s.id
            GROUP BY s.id
            ORDER BY s.is_pinned DESC, s.date DESC, s.title ASC
            """
        ).fetchall()
    items = [{**dict(r), "is_pinned": bool(r["is_pinned"])} for r in rows]
    if args.json:
        print(json.dumps({"total": len(items), "items": items}, indent=2))
        return
    print(f"Surveys ({len(items)}):\n")
    for it in items:
        pin = "[PIN] " if it["is_pinned"] else ""
        print(f"- {pin}[{it['slug']}] {it['title']} ({it['category']}, {it['date']}, {it['status']}, {it['linked_papers_count']} papers)")


def cmd_discover_labs(args: argparse.Namespace) -> None:
    conn = init_db()
    custom_q = [args.query] if args.query else None
    res = discover_and_store_topic_labs(conn, args.topic, custom_queries=custom_q)
    print(json.dumps(res, indent=2))


def cmd_lab_pivots(args: argparse.Namespace) -> None:
    conn = init_db()
    pivots = detect_lab_pivots(conn, recent_days=args.days)
    print(json.dumps({"days": args.days, "total": len(pivots), "pivots": pivots}, indent=2))


def cmd_refigure(args: argparse.Namespace) -> None:
    """Re-run caption-anchored figure detection on library PDFs and re-pick automatic key figures.

    Key figures chosen in the reader are always kept; hand-curated sets (for example from
    deep-read sessions) are kept unless --include-curated. --dry-run only reports.
    """
    from collections import Counter

    from backend.config import ROOT_DIR
    from backend.pdf.catalog import sync_pdf_figures
    from backend.pdf.key_figures import refresh_key_figures

    conn = init_db()
    try:
        if args.slug:
            papers = conn.execute("SELECT id, slug FROM papers WHERE slug = ?", (args.slug,)).fetchall()
        elif args.all:
            papers = conn.execute(
                "SELECT DISTINCT p.id, p.slug FROM papers p JOIN paper_pdfs pp ON pp.paper_id = p.id ORDER BY p.id ASC"
            ).fetchall()
        else:
            print("Pass --slug <slug> or --all", file=sys.stderr)
            sys.exit(2)

        processed = 0
        key_figures: Counter[str] = Counter()
        for p in papers:
            prows = conn.execute(
                "SELECT id, file_path, is_primary FROM paper_pdfs WHERE paper_id = ? ORDER BY is_primary DESC, id ASC",
                (p["id"],),
            ).fetchall()
            for pr in prows:
                fpath = ROOT_DIR / pr["file_path"]
                if not fpath.is_file():
                    key_figures["missing_pdf"] += 1
                    continue
                status = ""
                if pr["is_primary"]:
                    status = refresh_key_figures(
                        conn, paper_id=p["id"], slug=p["slug"], pdf_id=pr["id"], pdf_path=fpath,
                        refresh_catalog=True, include_curated=args.include_curated, dry_run=args.dry_run,
                    )["status"]
                    key_figures[status] += 1
                # Key figures that were kept (or a non-primary PDF) still get a fresh catalog for the reader.
                if not args.dry_run and status not in ("updated", "cleared", "none"):
                    sync_pdf_figures(conn, pdf_id=pr["id"], slug=p["slug"], pdf_path=fpath, refresh=True)
                processed += 1
        print(json.dumps({"ok": True, "dry_run": bool(args.dry_run), "pdfs_processed": processed, "key_figures": dict(key_figures)}))
    finally:
        conn.close()

def main() -> None:
    ap = argparse.ArgumentParser(prog="rf", description="Commonplace CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="Initialize fresh SQLite DB and seed topics/plans/sources from YAML")
    init_p.add_argument("--template", action="store_true", help="Seed from minimal domain-neutral config/templates/ instead of config/")
    init_p.add_argument("--config-dir", default="", help="Custom directory containing topics.yaml, plans.yaml, sources.yaml")
    init_p.add_argument("--no-embed", action="store_true", help="Skip initial ONNX embedding computation")
    init_p.set_defaults(func=cmd_init)

    sub.add_parser("stats").set_defaults(func=cmd_stats)

    sp = sub.add_parser("search")
    sp.add_argument("query")
    sp.add_argument("--mode", default="hybrid", choices=["hybrid", "semantic", "keyword"])
    sp.add_argument("--topic", default=None)
    sp.add_argument("--confidence", default=None)
    sp.add_argument("--deep-read", default=None)
    sp.add_argument("--has-code", action="store_true")
    sp.add_argument("--limit", type=int, default=15)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_search)

    sw = sub.add_parser("sweep")
    sw.add_argument("--since", default="")
    sw.add_argument("--sources", default="journals,topics,arxiv,authors")
    sw.add_argument("--top", type=int, default=45)
    sw.add_argument("--min-sim", type=float, default=0.64)
    sw.add_argument("--out", default="")
    sw.set_defaults(func=cmd_sweep)

    lp = sub.add_parser("lookup")
    lp.add_argument("identifier")
    lp.set_defaults(func=cmd_lookup)

    rp = sub.add_parser("resolve-concept")
    rp.add_argument("name")
    rp.add_argument("--desc", default="")
    rp.add_argument("--top-k", type=int, default=5)
    rp.set_defaults(func=cmd_resolve_concept)

    dp = sub.add_parser("dedup")
    dp.add_argument("--stdin", action="store_true")
    dp.add_argument("--candidates", default="")
    dp.set_defaults(func=cmd_dedup)

    up = sub.add_parser("upsert-papers")
    up.add_argument("--file", required=True)
    up.set_defaults(func=cmd_upsert_papers)

    sd = sub.add_parser("save-digest")
    sd.add_argument("--file", required=True)
    sd.set_defaults(func=cmd_save_digest)

    dr = sub.add_parser("save-deep-read")
    dr.add_argument("--slug", required=True)
    dr.add_argument("--file", required=True)
    dr.set_defaults(func=cmd_save_deep_read)

    drd = sub.add_parser("save-deep-reads-dir")
    drd.add_argument("--dir", required=True)
    drd.set_defaults(func=cmd_save_deep_reads_dir)

    df = sub.add_parser("defer-paper")
    df.add_argument("--slug", required=True)
    df.add_argument("--reason", required=True)
    df.set_defaults(func=cmd_defer_paper)

    qp = sub.add_parser("queue")
    qp.add_argument("--limit", type=int, default=10)
    qp.set_defaults(func=cmd_queue)

    qi = sub.add_parser(
        "queue-imports",
        help="Queue deep reads for imported papers (browser, External Search, reader references) that never got one",
    )
    qi.add_argument("--dry-run", action="store_true", help="Only list the papers that would be queued")
    qi.set_defaults(func=cmd_queue_imports)

    cr = sub.add_parser(
        "check-retractions",
        help="Check starred, plan-linked and collected papers for retractions (OpenAlex / Retraction Watch)",
    )
    cr.add_argument("--all", action="store_true", help="Check every paper with a DOI, not just key papers")
    cr.add_argument("--limit", type=int, default=0, help="Check at most N papers (never-checked first)")
    cr.add_argument("--dry-run", action="store_true", help="Only count the papers that would be checked")
    cr.set_defaults(func=cmd_check_retractions)

    rm = sub.add_parser(
        "repair-metadata",
        help="Suggest title / author / DOI / venue fixes from Crossref, arXiv and DBLP (nothing changes until applied)",
    )
    rm.add_argument("--limit", type=int, default=25, help="Papers to check this run (unchecked, broken-looking first)")
    rm.add_argument("--slug", default="", help="Check just this paper (even if checked before)")
    rm.set_defaults(func=cmd_repair_metadata)

    pq = sub.add_parser("primer-queue", help="Topics waiting for a primer from the daily agent run (JSON)")
    pq.add_argument("--limit", type=int, default=2)
    pq.set_defaults(func=cmd_primer_queue)

    pc = sub.add_parser("primer-context", help="Instructions, topic and citable library papers for one primer")
    pc.add_argument("--slug", required=True, help="Topic slug")
    pc.set_defaults(func=cmd_primer_context)

    spr = sub.add_parser("save-primer", help="Save a topic primer written by the agent (Markdown file)")
    spr.add_argument("--slug", required=True, help="Topic slug")
    spr.add_argument("--file", required=True, help="Markdown file with the primer")
    spr.add_argument("--source", default="agent", help="Who wrote it (default: agent)")
    spr.add_argument("--model", default="", help="Optional: the model that wrote it")
    spr.set_defaults(func=cmd_save_primer)

    qpr = sub.add_parser("queue-primers", help="Queue topic primers for the daily agent run")
    qpr.add_argument("--slug", default="", help="Queue (or refresh) this topic")
    qpr.add_argument("--all-missing", action="store_true", help="Queue every active topic without a primer")
    qpr.set_defaults(func=cmd_queue_primers)

    sub.add_parser("inbox-list").set_defaults(func=cmd_inbox_list)

    idn = sub.add_parser("inbox-done", help="Mark a GUI inbox item as processed")
    idn.add_argument("--id", type=int, required=True)
    idn.add_argument("--paper-slug", default="")
    idn.set_defaults(func=cmd_inbox_done)

    lr = sub.add_parser("log-run")
    lr.add_argument("--task", required=True)
    lr.add_argument("--status", default="ok", choices=["ok", "warning", "error"])
    lr.add_argument("--window-start", default="")
    lr.add_argument("--window-end", default="")
    lr.add_argument("--added", type=int, default=0)
    lr.add_argument("--updated", type=int, default=0)
    lr.add_argument("--summary", required=True)
    lr.set_defaults(func=cmd_log_run)

    sub.add_parser("backup").set_defaults(func=cmd_backup)
    sub.add_parser("embed").set_defaults(func=cmd_embed)
    hy = sub.add_parser("hygiene", help="Refresh concept tiers and merge suggestions (logs a concept-hygiene run)")
    hy.add_argument("--if-older-than", type=float, default=None, metavar="DAYS",
                    help="Skip if the last hygiene run is newer than this many days")
    hy.set_defaults(func=cmd_hygiene)

    cq = sub.add_parser("concept-queue", help="Concepts whose description is missing or behind (JSON)")
    cq.add_argument("--limit", type=int, default=5)
    cq.add_argument("--min-new", type=int, default=CONCEPT_OVERVIEW_REFRESH_MIN_NEW,
                    help="Findings or papers added since the description that make it due")
    cq.set_defaults(func=cmd_concept_queue)

    cc = sub.add_parser("concept-context", help="Instructions, findings and papers for rewriting one description")
    cc.add_argument("--slug", required=True, help="Concept slug")
    cc.set_defaults(func=cmd_concept_context)

    sco = sub.add_parser("save-concept-overview", help="Save a concept description written by the agent")
    sco.add_argument("--slug", required=True, help="Concept slug")
    sco.add_argument("--file", default="", help="Text file with the description")
    sco.add_argument("--revert", action="store_true", help="Restore the description this one replaced")
    sco.set_defaults(func=cmd_save_concept_overview)

    prc = sub.add_parser("prune-concepts", help="List concepts with no papers; --apply deletes the ones you name")
    prc.add_argument("--apply", action="store_true")
    prc.add_argument("--slug", action="append", help="Concept to delete (repeatable; needs --apply)")
    prc.add_argument("--suggested", action="store_true", help="With --apply: delete every suggested one")
    prc.set_defaults(func=cmd_prune_concepts)

    rcs = sub.add_parser("resolve-concepts", help="Resolve several candidate concepts at once (JSON file or -)")
    rcs.add_argument("--file", required=True)
    rcs.set_defaults(func=cmd_resolve_concepts)

    hp = sub.add_parser("horizon")
    hp.add_argument("--days", type=int, default=14)
    hp.add_argument("--max-sim", type=float, default=0.73)
    hp.add_argument("--out", default="")
    hp.set_defaults(func=cmd_horizon)

    cp = sub.add_parser("convergence")
    cp.add_argument("--days", type=int, default=60)
    cp.add_argument("--sim-thresh", type=float, default=0.85)
    cp.add_argument("--min-papers", type=int, default=4)
    cp.add_argument("--min-groups", type=int, default=3)
    cp.add_argument("--out", default="")
    cp.set_defaults(func=cmd_convergence)

    ss = sub.add_parser("save-survey", help="Upsert a living synthesis survey JSON, link cited papers, and sync FTS/embeddings")
    ss.add_argument("--file", required=True)
    ss.set_defaults(func=cmd_save_survey)

    sv = sub.add_parser("surveys", help="List, search, or inspect existing living surveys")
    sv.add_argument("--q", default="", help="FTS5 keyword search across survey titles, questions, bodies, and notes")
    sv.add_argument("--slug", default="", help="Return full JSON details + cited papers for one survey")
    sv.add_argument("--json", action="store_true")
    sv.set_defaults(func=cmd_surveys)

    dl = sub.add_parser("discover-labs", help="Discover and store Hall-of-Fame PIs/Labs for a Topic")
    dl.add_argument("--topic", required=True)
    dl.add_argument("--query", default="")
    dl.set_defaults(func=cmd_discover_labs)

    lpv = sub.add_parser("lab-pivots", help="Detect strategic topic pivots among pinned PIs/Labs")
    lpv.add_argument("--days", type=int, default=90)
    lpv.set_defaults(func=cmd_lab_pivots)

    rfg = sub.add_parser("refigure", help="Re-run caption-anchored figure detection on existing library PDFs")
    rfg.add_argument("--slug", default="", help="Target a single paper slug")
    rfg.add_argument("--all", action="store_true", help="Re-analyze all library PDFs")
    rfg.add_argument("--dry-run", action="store_true", help="Only report which papers' key figures would change")
    rfg.add_argument(
        "--include-curated", action="store_true",
        help="Also replace hand-curated key-figure sets (never ones chosen in the reader)",
    )
    rfg.set_defaults(func=cmd_refigure)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
