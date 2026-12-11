"""Deterministic SQLite write helpers for daily feed, inbox, LinkedIn, and deep-read workflows."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from typing import Any

from backend.config import CONCEPT_AUTO_REUSE_THRESHOLD
from backend.db.concepts import refresh_concept_counts_and_tiers, resolve_concept, write_overview
from backend.db.embeddings import embed_single_concept, embed_single_paper, embed_single_survey
from backend.db.schema import sync_concept_fts, sync_paper_fts, sync_survey_fts
from backend.ingest.provenance import format_authors_preserving_last, infer_senior_from_authors_str
from backend.migrate.import_vault import _detect_datasets, _detect_modality


def _slugify(text: str, max_len: int = 75) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-"))[:max_len]


def upsert_papers_batch(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Upsert papers from JSON, wire topics/plans/concepts (embedding-gated), and sync FTS + embeddings.
    HARD RULE: Never sets is_read = 1.
    """
    today = time.strftime("%Y-%m-%d")
    added, updated = 0, 0
    slugs: list[str] = []
    touched_concepts: set[int] = set()
    new_concepts: list[dict[str, Any]] = []

    for it in items:
        title = (it.get("title") or "").strip()
        if not title:
            continue
        slug = (it.get("slug") or _slugify(title)).strip()
        doi = (it.get("doi") or "").replace("https://doi.org/", "").replace("http://doi.org/", "").strip()
        arxiv_id = (it.get("arxiv_id") or "").strip()
        biorxiv_id = (it.get("biorxiv_id") or "").strip()
        pmid = (it.get("pmid") or "").strip()

        existing = conn.execute("SELECT id, slug FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not existing and doi:
            existing = conn.execute("SELECT id, slug FROM papers WHERE lower(doi) = lower(?) AND doi != ''", (doi,)).fetchone()
        if not existing and arxiv_id:
            existing = conn.execute("SELECT id, slug FROM papers WHERE lower(arxiv_id) = lower(?) AND arxiv_id != ''", (arxiv_id,)).fetchone()
        if not existing and pmid:
            existing = conn.execute("SELECT id, slug FROM papers WHERE pmid = ? AND pmid != ''", (pmid,)).fetchone()
        if existing:
            slug = existing["slug"]

        authors = it.get("authors") or ""
        if isinstance(authors, list):
            authors = format_authors_preserving_last([str(a) for a in authors])
        senior_author = (it.get("senior_author") or "").strip()
        senior_author_role = (it.get("senior_author_role") or "").strip()
        affiliation = (it.get("affiliation") or "").strip()
        if not senior_author and authors:
            senior_author, inferred_role = infer_senior_from_authors_str(authors)
            if not senior_author_role:
                senior_author_role = inferred_role
        venue = (it.get("venue") or "").strip()
        pub_date = (it.get("pub_date") or it.get("date") or today)[:10]
        date_added = (it.get("date_added") or today)[:10]
        url = (it.get("url") or "").strip()
        code_url = (it.get("code_url") or "").strip()
        has_code = 1 if (code_url or it.get("has_code")) else 0
        pdf_path = (it.get("pdf_path") or "").strip()
        confidence = (it.get("confidence") or "medium").lower()
        confidence_reason = (it.get("confidence_reason") or "").strip()
        abstract = (it.get("abstract") or "").strip()
        summary = (it.get("summary") or abstract).strip()
        key_takeaway = (it.get("key_takeaway") or "").strip()
        lemma = (it.get("lemma") or "").strip()
        plan_implication = (it.get("plan_implication") or "").strip()
        body_md = (it.get("body_md") or summary).strip()
        tags = it.get("tags") or []
        source_channel = (it.get("source_channel") or "feed").strip()
        is_starred = 1 if it.get("is_starred") else 0
        deep_read_status = it.get("deep_read_status") or ("pending" if it.get("queue_deep_read") else "none")
        is_non_paper = 1 if it.get("is_non_paper") else 0

        full_text = f"{title} {venue} {summary} {' '.join(tags)}"
        modality = (it.get("modality") or _detect_modality(full_text)).strip()
        datasets = it.get("datasets") or _detect_datasets(full_text)

        if existing:
            pid = existing["id"]
            conn.execute(
                """
                UPDATE papers SET
                    title = COALESCE(NULLIF(?, ''), title),
                    authors = COALESCE(NULLIF(?, ''), authors),
                    senior_author = COALESCE(NULLIF(?, ''), senior_author),
                    senior_author_role = COALESCE(NULLIF(?, ''), senior_author_role),
                    affiliation = COALESCE(NULLIF(?, ''), affiliation),
                    venue = COALESCE(NULLIF(?, ''), venue),
                    pub_date = COALESCE(NULLIF(?, ''), pub_date),
                    doi = COALESCE(NULLIF(?, ''), doi),
                    arxiv_id = COALESCE(NULLIF(?, ''), arxiv_id),
                    url = COALESCE(NULLIF(?, ''), url),
                    code_url = COALESCE(NULLIF(?, ''), code_url),
                    has_code = MAX(has_code, ?),
                    pdf_path = COALESCE(NULLIF(?, ''), pdf_path),
                    confidence = COALESCE(NULLIF(?, ''), confidence),
                    confidence_reason = COALESCE(NULLIF(?, ''), confidence_reason),
                    abstract = COALESCE(NULLIF(?, ''), abstract),
                    summary = COALESCE(NULLIF(?, ''), summary),
                    key_takeaway = COALESCE(NULLIF(?, ''), key_takeaway),
                    lemma = COALESCE(NULLIF(?, ''), lemma),
                    plan_implication = COALESCE(NULLIF(?, ''), plan_implication),
                    is_starred = MAX(is_starred, ?),
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    title, authors, senior_author, senior_author_role, affiliation,
                    venue, pub_date, doi, arxiv_id, url, code_url, has_code,
                    pdf_path, confidence, confidence_reason, abstract, summary, key_takeaway,
                    lemma, plan_implication, is_starred, pid,
                ),
            )
            updated += 1
        else:
            cur = conn.execute(
                """
                INSERT INTO papers (
                    slug, title, authors, senior_author, senior_author_role, affiliation,
                    venue, pub_date, date_added,
                    doi, arxiv_id, biorxiv_id, pmid, url, code_url, has_code,
                    pdf_path, confidence, confidence_reason, abstract, summary,
                    key_takeaway, lemma, plan_implication, body_md, modality,
                    datasets_json, tags_json, is_read, is_starred,
                    deep_read_status, source_channel, is_non_paper
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    slug, title, authors, senior_author, senior_author_role, affiliation,
                    venue, pub_date, date_added,
                    doi, arxiv_id, biorxiv_id, pmid, url, code_url, has_code,
                    pdf_path, confidence, confidence_reason, abstract, summary,
                    key_takeaway, lemma, plan_implication, body_md, modality,
                    json.dumps(datasets), json.dumps(tags), is_starred,
                    deep_read_status, source_channel, is_non_paper,
                ),
            )
            pid = cur.lastrowid
            added += 1

        # Wire Topics (many-to-many)
        for idx, tslug in enumerate(it.get("topics") or []):
            tr = conn.execute("SELECT id FROM topics WHERE slug = ?", (tslug,)).fetchone()
            if tr:
                conn.execute(
                    "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, ?, 1.0)",
                    (pid, tr["id"], 1 if idx == 0 else 0),
                )

        # Wire optional Research Plans
        for pslug in it.get("plans") or []:
            pr = conn.execute("SELECT id FROM research_plans WHERE slug = ?", (pslug,)).fetchone()
            if pr:
                conn.execute("INSERT OR IGNORE INTO paper_plans (paper_id, plan_id) VALUES (?, ?)", (pid, pr["id"]))

        # Wire Concepts via embedding-gated resolver (prevents synonym duplication!)
        for c_entry in it.get("concepts") or []:
            cname = c_entry["name"] if isinstance(c_entry, dict) else str(c_entry)
            cnote = c_entry.get("note", "") if isinstance(c_entry, dict) else ""
            cdesc = c_entry.get("overview", "") if isinstance(c_entry, dict) else ""
            cid = _link_or_create_concept_gated(conn, cname, cdesc, report=new_concepts)
            if cid:
                conn.execute(
                    "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id, contribution_note) VALUES (?, ?, ?)",
                    (pid, cid, cnote),
                )
                touched_concepts.add(cid)

        sync_paper_fts(conn, pid)
        embed_single_paper(conn, pid)
        slugs.append(slug)

    if touched_concepts:
        refresh_concept_counts_and_tiers(conn, list(touched_concepts))
    conn.commit()
    return {"added": added, "updated": updated, "slugs": slugs, **_concept_report(new_concepts)}


def _concept_report(new_concepts: list[dict[str, Any]]) -> dict[str, Any]:
    """What the agent should know about concepts this save created (see skills/*/SKILL.md)."""
    if not new_concepts:
        return {}
    out: dict[str, Any] = {"new_concepts": new_concepts}
    missing = [c["slug"] for c in new_concepts if not c["has_overview"]]
    if missing:
        out["concepts_missing_overview"] = missing
        out["note"] = (
            "New concepts need a 1-2 sentence description: pass `overview` with each new concept, or run "
            "`rf save-concept-overview --slug <slug> --file <file>` for the ones listed."
        )
    return out


def _link_or_create_concept_gated(
    conn: sqlite3.Connection, name: str, overview: str = "", report: list[dict[str, Any]] | None = None
) -> int | None:
    """Resolve concept through embedding gate before creating a new minor concept.

    A description passed for an existing concept that has none fills it in. Concepts created here are
    appended to `report` (slug, whether they got a description, and the closest existing concept).
    """
    name = name.strip()
    overview = (overview or "").strip()
    if not name:
        return None
    res = resolve_concept(conn, name, description=overview, top_k=3)
    if res["decision"] == "reuse" and res["matched_concept"]:
        cid = res["matched_concept"]["id"]
        # Append phrasing as alias if novel
        row = conn.execute("SELECT canonical_name, aliases_json, overview FROM concepts WHERE id = ?", (cid,)).fetchone()
        if row:
            aliases = list(json.loads(row["aliases_json"] or "[]"))
            if name.lower() != row["canonical_name"].lower() and name.lower() not in {a.lower() for a in aliases}:
                aliases.append(name)
                conn.execute("UPDATE concepts SET aliases_json = ? WHERE id = ?", (json.dumps(aliases), cid))
                sync_concept_fts(conn, cid)
            if overview and not (row["overview"] or "").strip():
                write_overview(conn, cid, overview)
        return cid

    # Only create a new minor concept if clearly distinct (or after caller adjudicated)
    slug = _slugify(name)
    existing = conn.execute("SELECT id, overview FROM concepts WHERE slug = ?", (slug,)).fetchone()
    if existing:
        if overview and not (existing["overview"] or "").strip():
            write_overview(conn, existing["id"], overview)
        return existing["id"]
    cur = conn.execute(
        """
        INSERT INTO concepts (slug, canonical_name, aliases_json, tier, overview, body_md,
                              overview_updated_at, overview_paper_count)
        VALUES (?, ?, '[]', 'minor', ?, ?, CASE WHEN ? != '' THEN datetime('now') ELSE '' END, ?)
        """,
        (
            slug,
            name,
            overview,
            f"# {name}\n\n## Overview\n\n{overview}\n" if overview else f"# {name}\n",
            overview,
            # The description was written from the paper being linked now.
            1 if overview else 0,
        ),
    )
    cid = cur.lastrowid
    conn.commit()
    sync_concept_fts(conn, cid)
    embed_single_concept(conn, cid)
    if report is not None:
        near = res.get("matched_concept") or ((res.get("candidates") or [None])[0])
        report.append(
            {
                "slug": slug,
                "name": name,
                "has_overview": bool(overview),
                "closest_existing": (
                    {"slug": near["slug"], "name": near["canonical_name"], "similarity": near["similarity"]}
                    if near
                    else None
                ),
            }
        )
    return cid


def save_digest(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    """Atomically store a digest (v1 markdown or v2 structured briefing) and its items."""
    date_str = (data.get("date") or time.strftime("%Y-%m-%d"))[:10]
    slug = data.get("slug") or f"research-digest-{date_str}"
    title = data.get("title") or f"Research Digest — {date_str}"
    items = data.get("items") or []
    schema_version = int(
        data.get("schema_version")
        or (2 if (data.get("big_picture") or data.get("spotlights") or any(it.get("tier") or it.get("tldr") for it in items)) else 1)
    )

    conn.execute(
        """
        INSERT INTO digests (
            slug, date, title, covers, is_read, schema_version, counts_line, read_first_md,
            run_character_md, part_b_md, emerging_md, cross_run_md,
            big_picture_json, spotlights_json, landscape_json, emerging_links_json,
            body_md, paper_count
        ) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            title=excluded.title, covers=excluded.covers, schema_version=excluded.schema_version,
            counts_line=excluded.counts_line,
            read_first_md=excluded.read_first_md, run_character_md=excluded.run_character_md,
            part_b_md=excluded.part_b_md, emerging_md=excluded.emerging_md,
            cross_run_md=excluded.cross_run_md,
            big_picture_json=excluded.big_picture_json, spotlights_json=excluded.spotlights_json,
            landscape_json=excluded.landscape_json, emerging_links_json=excluded.emerging_links_json,
            body_md=excluded.body_md, paper_count=excluded.paper_count
        """,
        (
            slug, date_str, title, data.get("covers") or "", schema_version, data.get("counts_line") or "",
            data.get("read_first_md") or "", data.get("run_character_md") or "",
            data.get("part_b_md") or "", data.get("emerging_md") or "",
            data.get("cross_run_md") or "",
            json.dumps(data.get("big_picture") or []),
            json.dumps(data.get("spotlights") or []),
            json.dumps(data.get("landscape") or []),
            json.dumps(data.get("emerging_links") or []),
            data.get("body_md") or "", len(items),
        ),
    )
    did = conn.execute("SELECT id FROM digests WHERE slug = ?", (slug,)).fetchone()[0]
    conn.execute("DELETE FROM digest_items WHERE digest_id = ?", (did,))

    for idx, it in enumerate(items, start=1):
        pslug = it.get("paper_slug") or ""
        pr = conn.execute("SELECT id FROM papers WHERE slug = ?", (pslug,)).fetchone() if pslug else None
        pid = pr["id"] if pr else None
        tier = (it.get("tier") or ("lead" if it.get("is_starred") else "notable")).lower()
        if tier not in {"lead", "notable", "radar"}:
            tier = "notable"
        is_starred = 1 if (it.get("is_starred") or tier == "lead") else 0
        conn.execute(
            """
            INSERT INTO digest_items (
                digest_id, paper_id, paper_slug, item_number, is_starred,
                tier, topic_slug, plan_slug, section_name, headline,
                tldr, key_findings_json, limitation, lemma, plan_connection,
                carry_for_work, excerpt_md
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                did, pid, pslug, it.get("item_number", idx), is_starred,
                tier, it.get("topic_slug") or "", it.get("plan_slug") or "",
                it.get("section_name") or "", it.get("headline") or "",
                it.get("tldr") or "", json.dumps(it.get("key_findings") or []),
                it.get("limitation") or "", it.get("lemma") or "",
                it.get("plan_connection") or it.get("plan_implication") or "",
                it.get("carry_for_work") or "", it.get("excerpt_md") or "",
            ),
        )
        if pid:
            conn.execute(
                """
                UPDATE papers SET
                    key_takeaway = COALESCE(NULLIF(?, ''), key_takeaway),
                    lemma = COALESCE(NULLIF(?, ''), lemma),
                    plan_implication = COALESCE(NULLIF(?, ''), plan_implication),
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    it.get("tldr") or it.get("headline") or "",
                    it.get("lemma") or "",
                    it.get("plan_connection") or it.get("plan_implication") or "",
                    pid,
                ),
            )
            sync_paper_fts(conn, pid)
            embed_single_paper(conn, pid)

    # Optional emerging topic proposals emitted by this digest
    for prop in data.get("emerging_proposals") or []:
        pslug = _slugify(prop.get("title") or "")
        if not pslug:
            continue
        conn.execute(
            """
            INSERT INTO topic_proposals (slug, title, track, proposed_date, summary, brief_md, supporting_paper_slugs_json, independent_group_count, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET
                track=excluded.track,
                summary=excluded.summary,
                brief_md=CASE WHEN excluded.brief_md != '' THEN excluded.brief_md ELSE topic_proposals.brief_md END,
                supporting_paper_slugs_json=excluded.supporting_paper_slugs_json,
                independent_group_count=MAX(topic_proposals.independent_group_count, excluded.independent_group_count),
                updated_at=datetime('now')
            """,
            (
                pslug, prop.get("title"), prop.get("track") or "convergence", date_str, prop.get("summary") or "",
                prop.get("brief_md") or "",
                json.dumps(prop.get("supporting_papers") or []),
                int(prop.get("independent_group_count") or 1),
                prop.get("status") or "pending",
            ),
        )

    conn.commit()
    return {"ok": True, "slug": slug, "items": len(items)}


def save_deep_read(conn: sqlite3.Connection, slug: str, data: dict[str, Any]) -> dict[str, Any]:
    """Promote an entity to a completed deep-read and update concept links via the embedding gate."""
    row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise ValueError(f"Paper '{slug}' not found")
    pid = row["id"]
    today = time.strftime("%Y-%m-%d")

    conn.execute(
        """
        UPDATE papers SET
            summary = COALESCE(NULLIF(?, ''), summary),
            key_claims_json = ?,
            methods = COALESCE(NULLIF(?, ''), methods),
            results = COALESCE(NULLIF(?, ''), results),
            limitations = COALESCE(NULLIF(?, ''), limitations),
            key_takeaway = COALESCE(NULLIF(?, ''), key_takeaway),
            lemma = COALESCE(NULLIF(?, ''), lemma),
            plan_implication = COALESCE(NULLIF(?, ''), plan_implication),
            confidence = COALESCE(NULLIF(?, ''), confidence),
            confidence_reason = COALESCE(NULLIF(?, ''), confidence_reason),
            body_md = ?,
            pdf_path = COALESCE(NULLIF(?, ''), pdf_path),
            figures_json = CASE WHEN ? != '[]' THEN ? ELSE figures_json END,
            -- A different figure set from the deep read replaces any recorded key-figure source
            -- (SET expressions see the old row, so figures_json here is the previous value).
            key_figures_json = CASE WHEN ? != '[]' AND ? != figures_json THEN '' ELSE key_figures_json END,
            deep_read_status = 'complete',
            deep_read_date = ?,
            deferred_reason = '',
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (
            data.get("summary") or "",
            json.dumps(data.get("key_claims") or []),
            data.get("methods") or "",
            data.get("results") or "",
            data.get("limitations") or "",
            data.get("key_takeaway") or "",
            data.get("lemma") or "",
            data.get("plan_implication") or "",
            (data.get("confidence") or "").lower().strip(),
            (data.get("confidence_reason") or "").strip(),
            data.get("body_md") or "",
            data.get("pdf_path") or "",
            json.dumps(data.get("figures") or []),
            json.dumps(data.get("figures") or []),
            json.dumps(data.get("figures") or []),
            json.dumps(data.get("figures") or []),
            today,
            pid,
        ),
    )

    touched_concepts: list[int] = []
    new_concepts: list[dict[str, Any]] = []
    for c_entry in data.get("concepts") or []:
        cname = c_entry["name"] if isinstance(c_entry, dict) else str(c_entry)
        cnote = c_entry.get("note", "") if isinstance(c_entry, dict) else ""
        coverview = c_entry.get("overview", "") if isinstance(c_entry, dict) else ""
        append_md = c_entry.get("append_findings", "") if isinstance(c_entry, dict) else ""
        cid = _link_or_create_concept_gated(conn, cname, coverview, report=new_concepts)
        if cid:
            conn.execute(
                "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id, contribution_note) VALUES (?, ?, ?)",
                (pid, cid, cnote),
            )
            if append_md:
                crow = conn.execute("SELECT body_md FROM concepts WHERE id = ?", (cid,)).fetchone()
                # One finding line per paper: a repeat deep read replaces its earlier line.
                old_line = re.compile(rf"^- \[\[{re.escape(slug)}\]\] \(\d{{4}}-\d{{2}}-\d{{2}}\):.*(?:\n|$)", re.M)
                body = old_line.sub("", crow["body_md"] or "").rstrip()
                new_body = (body + f"\n\n- [[{slug}]] ({today}): {append_md}").strip()
                conn.execute("UPDATE concepts SET body_md = ?, updated_at = datetime('now') WHERE id = ?", (new_body, cid))
                sync_concept_fts(conn, cid)
                embed_single_concept(conn, cid)
            touched_concepts.append(cid)

    if touched_concepts:
        refresh_concept_counts_and_tiers(conn, touched_concepts)
    sync_paper_fts(conn, pid)
    embed_single_paper(conn, pid)
    conn.commit()
    return {
        "ok": True,
        "slug": slug,
        "deep_read_date": today,
        "concepts_linked": len(touched_concepts),
        **_concept_report(new_concepts),
    }


def _extract_cited_paper_slugs(conn: sqlite3.Connection, body_md: str, explicit_slugs: list[str] | None = None) -> list[int]:
    """Resolve explicit paper_slugs plus any [[slug]] or [slug] tokens in body_md against papers.slug."""
    candidates: set[str] = set()
    for s in explicit_slugs or []:
        if s and isinstance(s, str):
            candidates.add(s.strip())
    for m in re.finditer(r"\[\[([a-z0-9][a-z0-9\-]{4,120})(?:\|[^\]]+)?\]\]", body_md or ""):
        candidates.add(m.group(1))
    for m in re.finditer(r"(?<!\[)\[([a-z0-9][a-z0-9\-]{6,120})\](?!\()", body_md or ""):
        candidates.add(m.group(1))
    if not candidates:
        return []
    ph = ",".join("?" for _ in candidates)
    rows = conn.execute(f"SELECT id FROM papers WHERE slug IN ({ph})", list(candidates)).fetchall()
    return [int(r["id"]) for r in rows]


def save_survey(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    """Atomically upsert a living synthesis survey, link cited papers, and refresh FTS5 + ONNX embeddings."""
    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("Survey requires a non-empty 'title'")
    today = time.strftime("%Y-%m-%d")
    date_str = (data.get("date") or today).strip()[:10] or today
    slug = (data.get("slug") or "").strip()
    if not slug:
        slug = f"{_slugify(title, max_len=60)}-{date_str}"

    body_md = data.get("body_md") or ""
    question = (data.get("question") or "").strip()
    category = (data.get("category") or "Synthesis").strip()
    survey_method = (data.get("survey_method") or "agent-curated").strip()
    status = (data.get("status") or "living").strip().lower()
    if status not in {"living", "draft", "archived"}:
        status = "living"
    is_pinned_val = data.get("is_pinned")
    user_notes_val = data.get("user_notes")

    existing = conn.execute("SELECT id, user_notes, is_pinned, status FROM surveys WHERE slug = ?", (slug,)).fetchone()
    if existing:
        sid = int(existing["id"])
        conn.execute(
            """
            UPDATE surveys
            SET title = ?,
                date = ?,
                question = CASE WHEN ? != '' THEN ? ELSE question END,
                category = CASE WHEN ? != '' THEN ? ELSE category END,
                survey_method = CASE WHEN ? != '' THEN ? ELSE survey_method END,
                body_md = ?,
                user_notes = COALESCE(?, user_notes),
                is_pinned = COALESCE(?, is_pinned),
                status = COALESCE(?, status),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                title,
                date_str,
                question,
                question,
                category,
                category,
                survey_method,
                survey_method,
                body_md,
                user_notes_val,
                (1 if is_pinned_val else 0) if is_pinned_val is not None else None,
                status if data.get("status") is not None else None,
                sid,
            ),
        )
        updated = True
    else:
        cur = conn.execute(
            """
            INSERT INTO surveys (slug, title, date, question, category, survey_method, body_md, user_notes, is_pinned, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                slug,
                title,
                date_str,
                question,
                category,
                survey_method,
                body_md,
                user_notes_val or "",
                1 if is_pinned_val else 0,
                status,
            ),
        )
        sid = int(cur.lastrowid)
        updated = False

    paper_ids = _extract_cited_paper_slugs(conn, body_md, data.get("paper_slugs"))
    if paper_ids or data.get("replace_papers"):
        if data.get("replace_papers"):
            conn.execute("DELETE FROM survey_papers WHERE survey_id = ?", (sid,))
        for pid in paper_ids:
            conn.execute("INSERT OR IGNORE INTO survey_papers (survey_id, paper_id) VALUES (?, ?)", (sid, pid))

    sync_survey_fts(conn, sid)
    conn.commit()
    try:
        embed_single_survey(conn, sid)
    except Exception:
        pass
    linked_total = conn.execute("SELECT COUNT(*) FROM survey_papers WHERE survey_id = ?", (sid,)).fetchone()[0]
    return {"ok": True, "id": sid, "slug": slug, "updated": updated, "linked_papers": linked_total}
