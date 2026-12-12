"""Concept upkeep: keep concept descriptions current and the concept pool tidy.

A concept's description (`concepts.overview`) is written when the concept is created; deep reads
then append dated findings (`- [[paper]] (YYYY-MM-DD): ...`) to its page. Without this module
nothing ever revisited the description, so 1,750 migrated descriptions stayed frozen.

- `concept_queue` lists concepts whose description is missing or has fallen behind: at least
  CONCEPT_OVERVIEW_REFRESH_MIN_NEW findings or papers added after it was written. The daily
  deep-read agent rewrites a few per run (`rf concept-queue`, `rf concept-context`,
  `rf save-concept-overview`); the replaced text is kept for a one-step revert.
- `run_hygiene` refreshes tiers and merge suggestions and logs a `concept-hygiene` run; the daily
  run calls it with `--if-older-than 7`, so it runs weekly.
- `prune_candidates` / `delete_concepts` handle concepts with no papers. Deletion is explicit only.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime
from typing import Any

from backend.config import CONCEPT_OVERVIEW_REFRESH_MIN_NEW
from backend.db.concepts import compute_merge_suggestions, refresh_concept_counts_and_tiers, write_overview

MIN_OVERVIEW_CHARS = 60
MAX_OVERVIEW_CHARS = 4000

FINDING_RE = re.compile(r"^- \[\[([^\]|\\#]+)[^\]]*\]\] \((\d{4}-\d{2}-\d{2})\):[ \t]*(.*)$", re.M)
_WIKI = re.compile(r"\[\[([^\]|\\#]+?)(?:\.md)?(?:\\?\|([^\]]*))?\]\]")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|!\[\[[^\]]*\]\]")
# Junk left by the vault migration: README pages, probes and scratch notes.
_JUNK_SLUG = re.compile(r"^(_|readme$)|(^|[-_])(probe|tmp|scratch|test)([-_]|$)", re.I)

CONCEPT_GUIDE = """\
Rewrite the description of the concept below for a researcher's personal library.

Rules:
- 80-200 words of plain prose. A long existing description may stay up to about 350 words.
  No title, headings or bullet lists.
- Open with a plain-language definition that stands on its own: the first sentence is what
  concept cards show.
- Then say what the papers in this library show about it: key results with numbers, where
  papers agree or disagree, and the main open question.
- Revise, do not start over: keep what is still accurate in the current description, keep its
  distinctive insights, and fold in the newer findings.
- Use only the findings and papers listed here; add no outside facts.
- Cite papers as [[paper-slug]] and related concepts as [[concepts/concept-slug|Name]], using only
  slugs listed below. Unknown links are removed when you save.

Write the text to a file and save it with:
  rf save-concept-overview --slug <concept-slug> --file <file>
"""


class ConceptUpkeepError(RuntimeError):
    pass


def _concept(conn: sqlite3.Connection, slug: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM concepts WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise ConceptUpkeepError(f"Concept '{slug}' not found.")
    return row


def findings(body_md: str) -> list[dict[str, str]]:
    """Dated findings that deep reads appended to a concept page, in page order."""
    return [
        {"paper": m.group(1).strip(), "date": m.group(2), "text": m.group(3).strip()}
        for m in FINDING_RE.finditer(body_md or "")
    ]


def overview_status(row: sqlite3.Row, min_new: int = CONCEPT_OVERVIEW_REFRESH_MIN_NEW) -> dict[str, Any]:
    """How far a concept's description has fallen behind its findings and papers."""
    since = (row["overview_updated_at"] or row["created_at"] or "")[:10]
    found = findings(row["body_md"])
    new_findings = len({f["paper"] for f in found if f["date"] > since})  # papers, not lines
    new_papers = max(0, int(row["paper_count"] or 0) - int(row["overview_paper_count"] or 0))
    new = max(new_findings, new_papers)
    missing = not (row["overview"] or "").strip()
    due = (missing and int(row["paper_count"] or 0) > 0) or new >= min_new
    return {
        "due": due,
        "reason": "missing" if missing else ("new_evidence" if due else ""),
        "written_at": "" if missing else (row["overview_updated_at"] or ""),
        "new_findings": new_findings,
        "new_papers": new_papers,
        "has_previous": bool((row["overview_prev"] or "").strip()),
    }


def concept_queue(
    conn: sqlite3.Connection, limit: int = 5, min_new: int = CONCEPT_OVERVIEW_REFRESH_MIN_NEW
) -> dict[str, Any]:
    """Concepts whose description is missing or behind, most urgent first."""
    rows = conn.execute(
        """
        SELECT id, slug, canonical_name, tier, paper_count, overview, overview_updated_at,
               overview_paper_count, overview_prev, created_at, body_md
        FROM concepts WHERE paper_count > 0 AND COALESCE(is_hidden, 0) = 0
        """
    ).fetchall()
    due: list[dict[str, Any]] = []
    for r in rows:
        st = overview_status(r, min_new)
        if st["due"]:
            due.append(
                {
                    "slug": r["slug"],
                    "name": r["canonical_name"],
                    "tier": r["tier"],
                    "paper_count": r["paper_count"],
                    "reason": st["reason"],
                    "new_findings": st["new_findings"],
                    "new_papers": st["new_papers"],
                    "written_at": st["written_at"],
                }
            )
    due.sort(
        key=lambda d: (
            d["reason"] != "missing",
            -max(d["new_findings"], d["new_papers"]),
            -d["paper_count"],
            d["slug"],
        )
    )
    return {
        "total": len(due),
        "missing": sum(1 for d in due if d["reason"] == "missing"),
        "items": due[: max(0, limit)],
    }


def _plain(text: str, limit: int) -> str:
    t = _IMAGE.sub(" ", text or "")
    t = _WIKI.sub(lambda m: (m.group(2) or m.group(1)).strip(), t)
    t = re.sub(r"^\s*(-{3,}|\*{3,})\s*$", " ", t, flags=re.M)  # horizontal rules
    t = re.sub(r"\]\]|\[\[|⭐", " ", t)  # stray link brackets left in migrated text
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[: limit - 1].rsplit(" ", 1)[0] + "…"


def _gist(*texts: str, limit: int = 320) -> str:
    """The first of `texts` that still says something after cleanup (migrated takeaways can be stubs)."""
    for t in texts:
        g = _plain(t or "", limit)
        if len(g) >= 60:
            return g
    return ""


def concept_context(conn: sqlite3.Connection, slug: str, max_papers: int = 20) -> str:
    """Everything the agent needs to rewrite one description, as Markdown."""
    c = _concept(conn, slug)
    st = overview_status(c)
    since = (c["overview_updated_at"] or c["created_at"] or "")[:10]
    aliases = ", ".join(json.loads(c["aliases_json"] or "[]"))
    out = [
        f"# Concept: {c['canonical_name']}",
        f"slug: {c['slug']} · tier: {c['tier']} · {c['paper_count']} papers"
        + (f" · also called: {aliases}" if aliases else ""),
        "",
        "## Current description" + ("" if st["reason"] == "missing" else f" (written {since or 'unknown'})"),
        (c["overview"] or "").strip() or "(none yet)",
        "",
    ]
    found = list({(f["paper"], f["text"]): f for f in findings(c["body_md"])}.values())
    newer = [f for f in found if f["date"] > since]
    older = [f for f in found if f["date"] <= since]
    if newer:
        out.append(f"## Findings added since the description was written ({len(newer)})")
        out += [f"- [[{f['paper']}]] ({f['date']}): {f['text']}" for f in reversed(newer)]
        out.append("")
    if older:
        out.append("## Earlier findings")
        out += [f"- [[{f['paper']}]] ({f['date']}): {f['text']}" for f in list(reversed(older))[:15]]
        out.append("")

    papers = conn.execute(
        """
        SELECT p.slug, p.title, p.venue, substr(p.pub_date, 1, 4) AS year, p.deep_read_status,
               p.key_takeaway, p.summary, p.abstract, pc.contribution_note
        FROM paper_concepts pc JOIN papers p ON p.id = pc.paper_id
        WHERE pc.concept_id = ?
        ORDER BY (p.deep_read_status = 'complete') DESC, p.is_starred DESC,
                 CASE p.confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, p.pub_date DESC
        LIMIT ?
        """,
        (c["id"], max_papers),
    ).fetchall()
    out.append(f"## Linked papers ({len(papers)} of {c['paper_count']}, deep-read first)")
    for p in papers:
        where = ", ".join(x for x in [p["venue"] or "", p["year"] or ""] if x)
        gist = _gist(p["key_takeaway"], p["summary"], p["abstract"])
        line = f"- [[{p['slug']}]] {p['title']}" + (f" ({where})" if where else "")
        if p["deep_read_status"] == "complete":
            line += " · deep-read"
        if p["contribution_note"]:
            line += f"\n  Role here: {_plain(p['contribution_note'], 200)}"
        if gist:
            line += f"\n  Gist: {gist}"
        out.append(line)
    out.append("")

    related = conn.execute(
        """
        SELECT c2.slug, c2.canonical_name, COUNT(DISTINCT pc2.paper_id) AS shared
        FROM paper_concepts pc1
        JOIN paper_concepts pc2 ON pc2.paper_id = pc1.paper_id AND pc2.concept_id != pc1.concept_id
        JOIN concepts c2 ON c2.id = pc2.concept_id AND COALESCE(c2.is_hidden, 0) = 0
        WHERE pc1.concept_id = ?
        GROUP BY c2.id ORDER BY shared DESC, c2.paper_count DESC LIMIT 8
        """,
        (c["id"],),
    ).fetchall()
    if related:
        out.append("## Related concepts (shared papers)")
        out += [f"- [[concepts/{r['slug']}|{r['canonical_name']}]] · {r['shared']} shared" for r in related]
        out.append("")
    if st["due"]:
        why = "it has none" if st["reason"] == "missing" else (
            f"{st['new_findings']} findings and {st['new_papers']} papers arrived after it was written"
        )
        out.append(f"Due for a rewrite because {why}.")
    return "\n".join(out).strip() + "\n"


def clean_overview(conn: sqlite3.Connection, text: str) -> tuple[str, list[str]]:
    """Drop a leading title or `## Overview` heading and unlink slugs that are not in the library."""
    lines = (text or "").strip().splitlines()
    while lines and (not lines[0].strip() or re.match(r"^#{1,3}\s", lines[0])):
        lines.pop(0)
    body = "\n".join(lines).strip()

    paper_refs: set[str] = set()
    concept_refs: set[str] = set()
    for m in _WIKI.finditer(body):
        target = m.group(1).strip()
        (concept_refs if target.startswith("concepts/") else paper_refs).add(target.removeprefix("concepts/"))

    def known(table: str, slugs: set[str]) -> set[str]:
        if not slugs:
            return set()
        ph = ",".join("?" for _ in slugs)
        return {r[0] for r in conn.execute(f"SELECT slug FROM {table} WHERE slug IN ({ph})", list(slugs))}

    ok_papers, ok_concepts = known("papers", paper_refs), known("concepts", concept_refs)
    missing = sorted((paper_refs - ok_papers) | {f"concepts/{s}" for s in concept_refs - ok_concepts})

    def fix(m: re.Match[str]) -> str:
        target, label = m.group(1).strip(), (m.group(2) or "").strip()
        if target.startswith("concepts/"):
            if target.removeprefix("concepts/") in ok_concepts:
                return m.group(0)
            return label or target.removeprefix("concepts/")
        return m.group(0) if target in ok_papers else (label or target)

    return _WIKI.sub(fix, body), missing


def save_concept_overview(conn: sqlite3.Connection, slug: str, text: str) -> dict[str, Any]:
    c = _concept(conn, slug)
    body, unknown = clean_overview(conn, text)
    if len(body) < MIN_OVERVIEW_CHARS:
        raise ConceptUpkeepError(f"Description too short ({len(body)} characters; need {MIN_OVERVIEW_CHARS}+).")
    if len(body) > MAX_OVERVIEW_CHARS:
        raise ConceptUpkeepError(f"Description too long ({len(body)} characters; limit {MAX_OVERVIEW_CHARS}).")
    write_overview(conn, c["id"], body)
    conn.commit()
    return {"ok": True, "slug": slug, "chars": len(body), "unlinked_slugs": unknown,
            "previous_kept": bool((c["overview"] or "").strip())}


def revert_concept_overview(conn: sqlite3.Connection, slug: str) -> dict[str, Any]:
    """Swap the description back to the text it replaced (running it twice swaps again)."""
    c = _concept(conn, slug)
    prev = (c["overview_prev"] or "").strip()
    if not prev:
        raise ConceptUpkeepError(f"Concept '{slug}' has no previous description to restore.")
    write_overview(conn, c["id"], prev)
    conn.commit()
    return {"ok": True, "slug": slug, "chars": len(prev)}


def last_hygiene_run(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT MAX(started_at) FROM runs WHERE task_name = 'concept-hygiene'").fetchone()
    return (row[0] or "") if row else ""


def run_hygiene(conn: sqlite3.Connection, if_older_than_days: float | None = None) -> dict[str, Any]:
    """Refresh concept tiers and merge suggestions, and log the run (skipped if one ran recently)."""
    last = last_hygiene_run(conn)
    if if_older_than_days and last:
        try:
            age = (datetime.now() - datetime.fromisoformat(last[:19].replace(" ", "T"))).total_seconds() / 86400
        except ValueError:
            age = float("inf")
        if age < if_older_than_days:
            return {"ok": True, "skipped": True, "last_run": last, "days_since": round(age, 1)}
    refresh_concept_counts_and_tiers(conn)
    n = compute_merge_suggestions(conn)
    reasons = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT reason, COUNT(*) FROM concept_merge_suggestions WHERE status = 'pending' GROUP BY reason"
        )
    }
    due = concept_queue(conn, limit=0)
    empty = conn.execute("SELECT COUNT(*) FROM concepts WHERE paper_count = 0").fetchone()[0]
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    summary = (
        f"{n} merge suggestions pending; {due['total']} descriptions due ({due['missing']} missing); "
        f"{empty} concepts without papers"
    )
    details = {"merge_suggestions": n, "by_reason": reasons, "descriptions_due": due["total"],
               "descriptions_missing": due["missing"], "concepts_without_papers": empty}
    conn.execute(
        "INSERT INTO runs (task_name, started_at, finished_at, status, summary, details_json) "
        "VALUES ('concept-hygiene', ?, ?, 'ok', ?, ?)",
        (now, now, summary, json.dumps(details)),
    )
    conn.commit()
    return {"ok": True, "skipped": False, "ran_at": now, **details}


def upkeep_status(conn: sqlite3.Connection) -> dict[str, Any]:
    due = concept_queue(conn, limit=0)
    pending = conn.execute("SELECT COUNT(*) FROM concept_merge_suggestions WHERE status = 'pending'").fetchone()[0]
    empty = conn.execute("SELECT COUNT(*) FROM concepts WHERE paper_count = 0").fetchone()[0]
    return {
        "last_hygiene_run": last_hygiene_run(conn),
        "descriptions_due": due["total"],
        "descriptions_missing": due["missing"],
        "merge_suggestions_pending": pending,
        "concepts_without_papers": empty,
    }


def _inbound_refs(conn: sqlite3.Connection, slugs: list[str]) -> dict[str, int]:
    """How many pages link to each concept (`[[concepts/slug]]` or `[[slug]]`)."""
    counts = {s: 0 for s in slugs}
    if not slugs:
        return counts
    alt = "|".join(re.escape(s) for s in sorted(slugs, key=len, reverse=True))
    pat = re.compile(r"\[\[(?:concepts/)?(" + alt + r")(?:\.md)?(?:\]\]|\\?\|)")
    sources = [
        ("SELECT slug, body_md FROM concepts", True),
        ("SELECT '', body_md FROM surveys", False),
        ("SELECT '', body_md FROM papers", False),
        ("SELECT '', primer_md FROM topic_primers", False),
    ]
    for sql, is_concept in sources:
        for owner, text in conn.execute(sql):
            if not text:
                continue
            for s in {m.group(1) for m in pat.finditer(text)}:
                if not (is_concept and owner == s):
                    counts[s] += 1
    return counts


def prune_candidates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Concepts with no papers, with a keep/delete suggestion. Nothing is deleted here."""
    rows = conn.execute(
        """
        SELECT c.slug, c.canonical_name, c.overview, c.user_notes, c.created_at
        FROM concepts c
        WHERE NOT EXISTS (SELECT 1 FROM paper_concepts pc WHERE pc.concept_id = c.id)
        ORDER BY c.slug
        """
    ).fetchall()
    refs = _inbound_refs(conn, [r["slug"] for r in rows])
    out = []
    for r in rows:
        junk = bool(_JUNK_SLUG.search(r["slug"]))
        notes = bool((r["user_notes"] or "").strip())
        overview_chars = len((r["overview"] or "").strip())
        if junk and not notes:
            suggestion, why = "delete", "looks like a leftover file or test entry"
        elif notes:
            suggestion, why = "keep", "has your notes"
        elif refs[r["slug"]]:
            suggestion, why = "keep", "other pages link to it"
        elif overview_chars:
            suggestion, why = "keep", "has a description; a matching paper will link to it again"
        else:
            suggestion, why = "delete", "no papers, description, notes or links"
        out.append(
            {
                "slug": r["slug"],
                "name": r["canonical_name"],
                "created_at": r["created_at"],
                "overview_chars": overview_chars,
                "inbound_links": refs[r["slug"]],
                "has_notes": notes,
                "suggestion": suggestion,
                "why": why,
            }
        )
    return out


def delete_concepts(conn: sqlite3.Connection, slugs: list[str]) -> dict[str, Any]:
    """Delete concepts that have no papers and no notes; anything else is refused."""
    deleted, refused = [], []
    for slug in dict.fromkeys(s.strip() for s in slugs if s.strip()):
        row = conn.execute("SELECT id, user_notes FROM concepts WHERE slug = ?", (slug,)).fetchone()
        if not row:
            refused.append({"slug": slug, "reason": "not found"})
            continue
        if conn.execute("SELECT 1 FROM paper_concepts WHERE concept_id = ?", (row["id"],)).fetchone():
            refused.append({"slug": slug, "reason": "has papers"})
            continue
        if (row["user_notes"] or "").strip():
            refused.append({"slug": slug, "reason": "has your notes"})
            continue
        conn.execute("DELETE FROM embeddings WHERE entity_type = 'concept' AND entity_id = ?", (row["id"],))
        conn.execute("DELETE FROM concepts_fts WHERE concept_id = ?", (row["id"],))
        conn.execute(
            "DELETE FROM concept_merge_suggestions WHERE source_concept_id = ? OR target_concept_id = ?",
            (row["id"], row["id"]),
        )
        conn.execute("UPDATE concepts SET parent_id = NULL WHERE parent_id = ?", (row["id"],))
        conn.execute("DELETE FROM concepts WHERE id = ?", (row["id"],))
        deleted.append(slug)
    conn.commit()
    return {"ok": True, "deleted": deleted, "refused": refused}


def resolve_many(conn: sqlite3.Connection, entries: list[Any]) -> list[dict[str, Any]]:
    """Resolve several candidate concept names in one go (loads the embedding model once)."""
    from backend.db.concepts import resolve_concept

    out = []
    for e in entries:
        name = ((e.get("name") or "") if isinstance(e, dict) else str(e or "")).strip()
        desc = (e.get("desc") or e.get("overview") or "") if isinstance(e, dict) else ""
        if not name:
            continue
        res = resolve_concept(conn, name, description=desc, top_k=3)
        m = res.get("matched_concept")
        out.append(
            {
                "name": name,
                "decision": res["decision"],
                "use_name": m["canonical_name"] if res["decision"] == "reuse" and m else name,
                "matched": (
                    {"slug": m["slug"], "name": m["canonical_name"], "similarity": m["similarity"],
                     "paper_count": m["paper_count"]}
                    if m
                    else None
                ),
                "candidates": [
                    {"slug": c["slug"], "name": c["canonical_name"], "similarity": c["similarity"],
                     "paper_count": c["paper_count"]}
                    for c in (res.get("candidates") or [])[:3]
                ] if res["decision"] == "review" else [],
            }
        )
    return out
